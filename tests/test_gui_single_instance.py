from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from mpp.security.single_instance import (
    INSTANCE_HEADER,
    AcquireResult,
    GuiInstance,
    looks_like_our_process,
    pid_alive,
)


def _record(path: Path, pid: int, port: int, token: str = "tok") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"pid": pid, "port": port, "token": token, "url": "", "started_at": ""}),
        encoding="utf-8",
    )


def test_first_start_acquires_and_releases(tmp_path):
    lock = tmp_path / "gui.lock"
    guard = GuiInstance(lock)
    result = guard.acquire()
    assert isinstance(result, AcquireResult)
    assert result.status == "acquired"
    assert result.is_primary
    data = json.loads(lock.read_text(encoding="utf-8"))
    assert data["pid"] == os.getpid()
    assert data["token"] == guard.token
    guard.release()
    assert not lock.exists()


def test_update_records_the_real_port(tmp_path):
    lock = tmp_path / "gui.lock"
    guard = GuiInstance(lock)
    guard.acquire()
    guard.update(5389, "http://127.0.0.1:5389/")
    data = json.loads(lock.read_text(encoding="utf-8"))
    assert data["port"] == 5389
    assert data["url"] == "http://127.0.0.1:5389/"


def test_release_keeps_a_foreign_lock(tmp_path):
    lock = tmp_path / "gui.lock"
    _record(lock, pid=999_999, port=1)
    GuiInstance(lock).release()
    assert lock.exists()


def test_dead_pid_lock_is_reclaimed(tmp_path):
    lock = tmp_path / "gui.lock"
    _record(lock, pid=999_999, port=1)
    killed: list[int] = []
    guard = GuiInstance(lock, startup_grace=0.0, terminate=lambda pid: killed.append(pid) or True)
    result = guard.acquire()
    assert result.status == "recovered"
    assert result.is_primary
    assert killed == []
    assert json.loads(lock.read_text(encoding="utf-8"))["pid"] == os.getpid()


def test_zombie_process_is_replaced(tmp_path):
    """PID alive but no server: the stale lock is reclaimed and it is killed."""
    lock = tmp_path / "gui.lock"
    child = __import__("subprocess").Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
    )
    try:
        _record(lock, pid=child.pid, port=1, token="stale")
        killed: list[int] = []
        guard = GuiInstance(
            lock,
            probe_timeout=0.2,
            startup_grace=0.0,
            terminate=lambda pid: killed.append(pid) or True,
        )
        result = guard.acquire()
        assert result.status == "recovered"
        assert killed == [child.pid]
        assert json.loads(lock.read_text(encoding="utf-8"))["token"] == guard.token
    finally:
        child.kill()
        child.wait(timeout=10)


class _LiveInstance:
    """A tiny instance endpoint that records the focus request."""

    def __init__(self, pid: int, token: str = "live-token") -> None:
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        self.pid = pid
        self.token = token
        self.focus_calls = 0
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, payload: dict) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                if self.path != "/api/instance/ping":
                    self.send_response(404)
                    self.end_headers()
                    return
                if self.headers.get(INSTANCE_HEADER) != owner.token:
                    self.send_response(403)
                    self.end_headers()
                    return
                self._send({"app": "mpp-gui", "pid": owner.pid, "port": owner.port})

            def do_POST(self) -> None:
                if self.path != "/api/instance/focus":
                    self.send_response(404)
                    self.end_headers()
                    return
                if self.headers.get(INSTANCE_HEADER) != owner.token:
                    self.send_response(403)
                    self.end_headers()
                    return
                owner.focus_calls += 1
                self._send({"ok": True, "focused": True})

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = int(self.server.server_address[1])
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def test_live_instance_is_focused_instead_of_exiting(tmp_path):
    child = __import__("subprocess").Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
    )
    live = _LiveInstance(pid=child.pid)
    try:
        lock = tmp_path / "gui.lock"
        _record(lock, pid=child.pid, port=live.port, token=live.token)
        guard = GuiInstance(lock, probe_timeout=1.0, startup_grace=0.0)
        result = guard.acquire()
        assert result.status == "already-running"
        assert result.is_primary is False
        assert result.message == "برنامه از قبل باز است"
        assert live.focus_calls == 1
        # The lock still belongs to the live instance.
        assert json.loads(lock.read_text(encoding="utf-8"))["pid"] == child.pid
    finally:
        live.close()
        child.kill()
        child.wait(timeout=10)


def test_lock_path_env_override(tmp_path, monkeypatch):
    lock = tmp_path / "from-env.lock"
    monkeypatch.setenv("MPP_GUI_LOCK_PATH", str(lock))
    guard = GuiInstance(tmp_path / "ignored.lock")
    guard.acquire()
    assert lock.exists()


def test_our_process_detection():
    assert pid_alive(os.getpid()) is True
    assert pid_alive(0) is False
    assert looks_like_our_process(os.getpid()) is True


def test_instance_endpoints_require_the_focus_token(app):
    from mpp.dashboard import DashboardServer

    server = DashboardServer(app, host="127.0.0.1", port=0)
    server.instance_token = "focus-token"
    calls: list[int] = []

    def _focus() -> dict:
        calls.append(1)
        return {"focused": True}

    server.on_focus = _focus
    base = server.start_background().rstrip("/")
    try:
        bad = urllib.request.Request(
            base + "/api/instance/ping", headers={INSTANCE_HEADER: "wrong"}
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(bad, timeout=3)
        assert error.value.code == 403

        ping = urllib.request.Request(
            base + "/api/instance/ping", headers={INSTANCE_HEADER: "focus-token"}
        )
        payload = json.loads(urllib.request.urlopen(ping, timeout=3).read())
        assert payload["app"] == "mpp-gui"
        assert payload["pid"] == os.getpid()
        assert payload["port"] == server.actual_port

        focus = urllib.request.Request(
            base + "/api/instance/focus",
            method="POST",
            headers={INSTANCE_HEADER: "focus-token"},
        )
        payload = json.loads(urllib.request.urlopen(focus, timeout=3).read())
        assert payload == {"ok": True, "focused": True}
        assert calls == [1]
    finally:
        server.shutdown()


_HELPER = """
import json, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

lock = Path(sys.argv[1])
stop = Path(sys.argv[2])
os.environ["MPP_GUI_LOCK_PATH"] = str(lock)

from mpp.security import GuiInstance

guard = GuiInstance(lock)
guard.acquire()

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"app": "mpp-gui", "pid": os.getpid(), "port": port}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass

server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
port = int(server.server_address[1])
threading.Thread(target=server.serve_forever, daemon=True).start()
guard.update(port, f"http://127.0.0.1:{port}/")

while not stop.exists():
    time.sleep(0.05)

server.shutdown()
server.server_close()
guard.release()
"""


def test_close_leaves_no_process_and_restart_works(tmp_path):
    """Run -> close -> zero leftover process -> immediate second run succeeds."""
    import subprocess

    lock = tmp_path / "gui.lock"
    stop = tmp_path / "stop.flag"
    script = tmp_path / "helper.py"
    script.write_text(_HELPER, encoding="utf-8")
    env = dict(os.environ)
    env["MPP_GUI_LOCK_PATH"] = str(lock)
    root = Path(__file__).resolve().parents[1]
    env["PYTHONPATH"] = str(root)
    process = subprocess.Popen(
        [sys.executable, str(script), str(lock), str(stop)],
        cwd=str(root),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        # A full-suite run with a live bot process can starve the helper's
        # interpreter for several seconds; the assertion is readiness, not speed.
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if lock.exists():
                try:
                    if GuiInstance(lock).probe() is not None:
                        break
                except Exception:  # noqa: BLE001,S110 - still starting
                    pass
            time.sleep(0.1)
        else:  # pragma: no cover - diagnostic only
            try:
                _out, err = process.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                _out, err = process.communicate(timeout=5)
            pytest.fail(
                "helper instance never became ready "
                f"(exit={process.poll()}, lock={lock.exists()}, stderr={err[-800:]})"
            )
        stop.write_text("stop", encoding="utf-8")
        process.wait(timeout=20)
        assert process.returncode == 0
        assert pid_alive(process.pid) is False
        # Immediate restart: the lock must not block it.
        again = GuiInstance(lock, startup_grace=0.0)
        result = again.acquire()
        assert result.status == "acquired"
        again.release()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
