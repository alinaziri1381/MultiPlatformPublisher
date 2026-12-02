"""Single-instance guards.

``SingleInstance`` is the legacy OS-level mutex/flock. The GUI uses
``GuiInstance`` instead: a JSON lock file that names the process **and** the
local HTTP port it serves, so a second start can tell a live window from a
leftover zombie process:

* live (PID alive + instance endpoint answers) -> the running window is
  brought to the front, and the caller shows "برنامه از قبل باز است";
* zombie (PID alive but the endpoint does not answer, or the PID is dead)
  -> the stale lock is removed (an unresponsive app process of ours is
  terminated) and this process becomes the primary one.

The lock is owner-only and contains a focus token, never the dashboard
session token: knowing it only allows focusing a local window.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Self

log = logging.getLogger(__name__)

INSTANCE_HEADER = "X-MPP-Instance"
PING_PATH = "/api/instance/ping"
FOCUS_PATH = "/api/instance/focus"
# Env override used by tests and by a portable copy of the application.
LOCK_PATH_ENV = "MPP_GUI_LOCK_PATH"
OUR_PROCESS_NAMES = (
    "multiplatformpublisher.exe",
    "mpp.exe",
    "python.exe",
    "pythonw.exe",
    "py.exe",
)


class SingleInstanceError(RuntimeError):
    pass


class SingleInstance:
    """One running instance per machine (Windows named mutex or POSIX flock)."""

    def __init__(self, name: str, lock_path: Path | None = None) -> None:
        self.name = name
        self.lock_path = lock_path
        self._handle = None
        self._lock_file = None

    def acquire(self) -> bool:
        if os.name == "nt":
            return self._acquire_windows()
        return self._acquire_posix()

    def _acquire_windows(self) -> bool:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        k32.CreateMutexW.restype = wintypes.HANDLE
        handle = k32.CreateMutexW(None, True, self.name)
        if not handle:
            raise SingleInstanceError(f"CreateMutexW failed: {ctypes.get_last_error()}")
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            k32.CloseHandle(handle)
            return False
        self._handle = handle
        return True

    def _acquire_posix(self) -> bool:
        import fcntl

        if self.lock_path is None:
            raise SingleInstanceError("lock_path is required on POSIX")
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        # Held open on purpose: the flock lives as long as this handle.
        fh = open(self.lock_path, "a+")  # noqa: SIM115
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        self._lock_file = fh
        return True

    def release(self) -> None:
        if self._handle is not None and os.name == "nt":
            import ctypes

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            k32.CloseHandle(self._handle)
            self._handle = None
        if self._lock_file is not None:
            import fcntl

            try:
                fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_UN)
            finally:
                self._lock_file.close()
                self._lock_file = None

    def __enter__(self) -> Self:
        if not self.acquire():
            raise SingleInstanceError("another instance is already running")
        return self

    def __exit__(self, *exc) -> None:
        self.release()


# --------------------------------------------------------------------- helpers


def pid_alive(pid: int) -> bool:
    """True when ``pid`` names a running process (never signals it)."""
    if pid <= 0:
        return False
    if os.name == "nt":  # os.kill(pid, 0) would terminate the process on Windows
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def process_name(pid: int) -> str:
    """Executable file name for ``pid`` ('' when it cannot be read)."""
    if pid <= 0:
        return ""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return ""
        try:
            size = wintypes.DWORD(4096)
            buffer = ctypes.create_unicode_buffer(size.value)
            if not kernel32.QueryFullProcessImageNameW(
                handle, 0, buffer, ctypes.byref(size)
            ):
                return ""
            return Path(buffer.value).name.lower()
        finally:
            kernel32.CloseHandle(handle)
    try:
        return Path(os.readlink(f"/proc/{int(pid)}/exe")).name.lower()
    except OSError:
        return ""


def looks_like_our_process(pid: int) -> bool:
    """Guard against PID reuse: only ever terminate our own application."""
    name = process_name(pid)
    return bool(name) and name in OUR_PROCESS_NAMES


def terminate_process(pid: int, timeout: float = 4.0) -> bool:
    """Terminate exactly ``pid`` (and its tree) and wait for it to disappear."""
    if pid <= 0 or pid == os.getpid():
        return False
    if not looks_like_our_process(pid):
        log.warning("not terminating pid %s: it is not an MPP process", pid)
        return False
    try:
        if os.name == "nt":
            import subprocess

            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            os.kill(pid, 15)
    except OSError as exc:
        log.warning("could not terminate pid %s: %s", pid, exc)
        return False
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not pid_alive(pid):
            return True
        time.sleep(0.15)
    if os.name != "nt":
        try:
            os.kill(pid, 9)
        except OSError:
            pass
    return not pid_alive(pid)


# ------------------------------------------------------------------- GUI guard


@dataclass
class AcquireResult:
    """Outcome of ``GuiInstance.acquire``.

    status: ``acquired`` (no previous lock), ``recovered`` (a stale lock was
    reclaimed) or ``already-running`` (the live window was focused).
    """

    status: str
    record: dict[str, Any]
    message: str = ""

    @property
    def is_primary(self) -> bool:
        return self.status in ("acquired", "recovered")


class GuiInstance:
    """PID + port + token lock for the one command-center window."""

    def __init__(
        self,
        lock_path: Path,
        *,
        token: str = "",
        pid: int | None = None,
        probe_timeout: float = 1.0,
        startup_grace: float = 6.0,
        terminate: Callable[[int], bool] | None = None,
    ) -> None:
        raw = os.environ.get(LOCK_PATH_ENV, "").strip()
        self.path = Path(raw) if raw else Path(lock_path)
        self.pid = int(pid if pid is not None else os.getpid())
        self.token = token or secrets.token_urlsafe(24)
        self.probe_timeout = probe_timeout
        self.startup_grace = startup_grace
        self._terminate = terminate or terminate_process
        self.record: dict[str, Any] = {}

    # ------------------------------------------------------------------ files

    def _read(self) -> dict[str, Any] | None:
        try:
            raw = self.path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            return None
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict):
            return None
        try:
            data["pid"] = int(data.get("pid") or 0)
            data["port"] = int(data.get("port") or 0)
        except (TypeError, ValueError):
            return None
        data["token"] = str(data.get("token") or "")
        data["url"] = str(data.get("url") or "")
        return data

    def _write(self, port: int = 0, url: str = "") -> dict[str, Any]:
        record = {
            "pid": self.pid,
            "port": int(port),
            "url": url,
            "token": self.token,
            "started_at": datetime.now().isoformat(timespec="seconds"),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        try:
            tmp.chmod(0o600)
        except OSError:  # pragma: no cover - Windows ACLs decide there
            pass
        # Windows refuses to replace a file another process is reading (the
        # second instance probes this lock), so retry briefly instead of
        # crashing the running window.
        for attempt in range(40):
            try:
                os.replace(tmp, self.path)
                break
            except PermissionError:
                if attempt == 39:
                    raise
                time.sleep(0.025)
        self.record = record
        return record

    def update(self, port: int, url: str) -> dict[str, Any]:
        """Record the actual port once the local server has bound."""
        if not self.record:
            return self._write(port=port, url=url)
        self.record.update({"port": int(port), "url": url})
        return self._write(port=port, url=url)

    def release(self) -> None:
        """Remove the lock only when this process owns it."""
        current = self._read()
        if current is not None and current.get("pid") != self.pid:
            return
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:  # pragma: no cover - platform dependent
            log.warning("could not remove the GUI lock: %s", exc)

    # ----------------------------------------------------------------- probes

    def _request(self, path: str, method: str = "GET") -> dict[str, Any] | None:
        record = self._read()
        if not record or not record.get("port"):
            return None
        url = f"http://127.0.0.1:{int(record['port'])}{path}"
        request = urllib.request.Request(
            url, method=method, headers={INSTANCE_HEADER: str(record.get("token") or "")}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.probe_timeout) as response:
                if response.status != 200:
                    return None
                payload = json.loads(response.read(1200) or b"{}")
        except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
            return None
        if not isinstance(payload, dict) or payload.get("app") != "mpp-gui":
            return None
        try:
            if int(payload.get("pid") or 0) != int(record.get("pid") or 0):
                return None
        except (TypeError, ValueError):
            return None
        return payload

    def probe(self) -> dict[str, Any] | None:
        """Live-instance handshake; None when the lock is a zombie."""
        return self._request(PING_PATH)

    def focus(self) -> dict[str, Any] | None:
        """Ask the live instance to bring its window to the front."""
        return self._request(FOCUS_PATH, method="POST")

    # ---------------------------------------------------------------- acquire

    def acquire(self, port: int = 0, url: str = "") -> AcquireResult:
        previous = self._read()
        if previous and previous.get("pid") and previous.get("pid") != self.pid:
            old_pid = int(previous["pid"])
            if pid_alive(old_pid):
                if self.probe() is not None:
                    # It is genuinely serving: focus it instead of exiting
                    # without feedback.
                    self._request_for(previous, FOCUS_PATH, method="POST")
                    log.info("command center already running (pid %s); focused", old_pid)
                    return AcquireResult(
                        "already-running", previous, "برنامه از قبل باز است"
                    )
                # A process that is still starting also looks unreachable for a
                # moment; wait before declaring it dead.
                if self._wait_until_ready(old_pid):
                    self._request_for(previous, FOCUS_PATH, method="POST")
                    return AcquireResult(
                        "already-running", previous, "برنامه از قبل باز است"
                    )
                if pid_alive(old_pid):
                    if self._terminate(old_pid):
                        log.warning(
                            "reclaimed stale GUI lock: pid %s did not answer on "
                            "port %s and was terminated",
                            old_pid,
                            previous.get("port"),
                        )
                    else:
                        log.warning(
                            "stale GUI lock pid %s is unresponsive and could not "
                            "be terminated; taking over the lock",
                            old_pid,
                        )
            else:
                log.warning(
                    "clearing dead GUI lock (pid %s is not running)", old_pid
                )
            self.record = self._write(port=port, url=url)
            return AcquireResult(
                "recovered" if previous else "acquired", self.record
            )
        self.record = self._write(port=port, url=url)
        return AcquireResult("acquired", self.record)

    def _wait_until_ready(self, pid: int) -> bool:
        deadline = time.monotonic() + max(0.0, self.startup_grace)
        while time.monotonic() < deadline:
            time.sleep(0.4)
            if self.probe() is not None:
                return True
            if not pid_alive(pid):
                return False
        return self.probe() is not None

    def _request_for(
        self, record: dict[str, Any], path: str, method: str = "GET"
    ) -> dict[str, Any] | None:
        """Send one control request using an explicit record (not the file)."""
        port = int(record.get("port") or 0)
        if not port:
            return None
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            method=method,
            headers={INSTANCE_HEADER: str(record.get("token") or "")},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.probe_timeout) as response:
                payload = json.loads(response.read(1200) or b"{}")
        except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
            return None
        return payload if isinstance(payload, dict) else None


__all__ = [
    "INSTANCE_HEADER",
    "LOCK_PATH_ENV",
    "AcquireResult",
    "GuiInstance",
    "SingleInstance",
    "SingleInstanceError",
    "looks_like_our_process",
    "pid_alive",
    "process_name",
    "terminate_process",
]
