"""Child-process control for the local tunnel core (Xray / sing-box).

Nothing is downloaded: the owner places the Windows binary in
``tools/xray/xray.exe`` or ``tools/sing-box/sing-box.exe`` (or sets
``proxy.core_path`` / ``MPP_TUNNEL_CORE``). Command failures report the exact
expected path.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..platforms.proxy import listener_ready
from . import store

log = logging.getLogger(__name__)

CORE_SEARCH = (
    ("xray", Path("tools") / "xray" / "xray.exe", store.XRAY_NAME),
    ("sing-box", Path("tools") / "sing-box" / "sing-box.exe", store.SINGBOX_NAME),
)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":  # os.kill(pid, 0) would terminate the process on Windows
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid)
        )
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class TunnelManager:
    def __init__(self, config) -> None:
        self.config = config

    # ------------------------------------------------------------------ paths

    @property
    def folder(self) -> Path:
        return store.proxy_store_dir(self.config)

    @property
    def state_file(self) -> Path:
        return self.folder / store.STATE_NAME

    @property
    def log_file(self) -> Path:
        return self.config.logging.dir / "tunnel.log"

    def locate_core(self) -> tuple[str, Path, Path] | None:
        """(name, binary, config file) for the installed core, else None."""
        override = (
            os.environ.get("MPP_TUNNEL_CORE", "").strip()
            or str(getattr(self.config.proxy, "core_path", "") or "").strip()
        )
        if override:
            binary = Path(override)
            if not binary.is_absolute():
                binary = self.config.root / binary
            name = "sing-box" if "sing-box" in binary.name.lower() else "xray"
            config_name = store.SINGBOX_NAME if name == "sing-box" else store.XRAY_NAME
            return name, binary, self.folder / config_name
        for name, relative, config_name in CORE_SEARCH:
            binary = self.config.root / relative
            if binary.exists():
                return name, binary, self.folder / config_name
        return None

    def expected_core_paths(self) -> list[str]:
        return [str(self.config.root / relative) for _name, relative, _cfg in CORE_SEARCH]

    def install_core(self) -> dict[str, Any]:
        """One-click xray install/update into tools/xray (button in the panel)."""
        if self.running_pid():
            return {
                "ok": False,
                "error": "هستهٔ تونل در حال اجراست؛ اول دکمهٔ «قطع» را بزنید و بعد نصب/به‌روزرسانی کنید.",
            }
        from .core_install import install_xray

        result = install_xray(self.config)
        result["core_found"] = self.locate_core() is not None
        return result

    # ------------------------------------------------------------------ state

    def _read_state(self) -> dict[str, Any]:
        return store.read_json(self.state_file) or {}

    def _write_state(self, payload: dict[str, Any]) -> None:
        store.write_secret_file(self.state_file, json.dumps(payload, indent=2))

    def _clear_state(self) -> None:
        try:
            if self.state_file.exists():
                self.state_file.unlink()
        except OSError:  # pragma: no cover - platform dependent
            pass

    def running_pid(self) -> int | None:
        state = self._read_state()
        try:
            pid = int(state.get("pid") or 0)
        except (TypeError, ValueError):
            return None
        return pid if pid and _pid_alive(pid) else None

    # ---------------------------------------------------------------- actions

    def status(self, probe: bool = True) -> dict[str, Any]:
        """Process/state summary; ``probe=False`` skips the TCP readiness checks.

        The dashboard snapshot must never wait on sockets, so it reads the
        cached/last-known state while a worker refreshes the live probe.
        """
        proxy = self.config.proxy
        found = self.locate_core()
        meta = store.read_meta(self.config)
        pid = self.running_pid()
        socks_ready = listener_ready(proxy.host, int(proxy.socks_port)) if probe else None
        http_ready = listener_ready(proxy.host, int(proxy.http_port)) if probe else None
        http_required = proxy.kind == "http"
        telegram_ready = (http_ready if http_required else socks_ready) if probe else None
        return {
            "enabled": bool(proxy.enabled),
            "required": bool(proxy.required),
            "kind": proxy.kind,
            "imported": bool(meta.get("kind")),
            "imported_kind": meta.get("kind", ""),
            "listener": f"{proxy.host}:{proxy.socks_port}",
            "http_listener": f"{proxy.host}:{proxy.http_port}",
            "listener_ready": (socks_ready or http_ready) if probe else None,
            "socks_ready": socks_ready,
            "http_ready": http_ready,
            "core": found[0] if found else "",
            "core_path": str(found[1]) if found else "",
            "core_found": bool(found),
            "core_expected": self.expected_core_paths(),
            "expected_core_paths": self.expected_core_paths(),
            "http_required": http_required,
            "telegram_ready": telegram_ready,
            "running": bool(pid),
            "pid": pid,
            "guidance": self.guidance(
                socks_ready=socks_ready,
                http_ready=http_ready,
                core_found=bool(found),
                imported=bool(meta.get("kind")),
                probe=probe,
            ),
            "last_test": store.read_json(self.folder / store.LAST_TEST_NAME) or {},
        }

    def guidance(
        self,
        *,
        socks_ready: bool | None = None,
        http_ready: bool | None = None,
        core_found: bool | None = None,
        imported: bool | None = None,
        probe: bool = True,
    ) -> list[str]:
        """Plain Persian next steps; never contains a tunnel secret.

        The HTTP listener is optional for a SOCKS5 tunnel, so an empty
        ``http_ready`` must not read as a failure. A missing core binary must
        say exactly where to put it.
        """
        proxy = self.config.proxy
        notes: list[str] = []
        if not proxy.enabled:
            notes.append(
                "تونل غیرفعال است؛ با فعال‌کردن [proxy] (enabled=true) اتصال "
                "تلگرام از مسیر محلی انجام می‌شود."
            )
        if core_found is None:
            core_found = self.locate_core() is not None
        if not core_found:
            notes.append(
                "هستهٔ تونل (xray/sing-box) پیدا نشد؛ برای اتصال واقعی تلگرام "
                f"فایل xray.exe را در «{self.expected_core_paths()[0]}» کپی کنید "
                "(یا sing-box.exe را در tools\\sing-box\\) و دکمهٔ «اتصال» را بزنید."
            )
        if imported is None:
            imported = bool(store.read_meta(self.config).get("kind"))
        if not imported:
            notes.append(
                "هیچ پروفایل تونلی وارد نشده است؛ با «افزودن پروفایل تونل» یا "
                "«mpp proxy import <file>» پروفایل VLESS/VMess/Trojan را وارد کنید."
            )
        if not proxy.enabled:
            return notes
        if probe and proxy.kind == "socks5":
            if socks_ready:
                notes.append(
                    f"لیسنر SOCKS5 روی {proxy.host}:{int(proxy.socks_port)} آماده است."
                )
                if not http_ready:
                    notes.append(
                        "پورت HTTP فقط برای حالت type=\"http\" لازم است؛ بسته بودن "
                        f"{proxy.host}:{int(proxy.http_port)} در حالت socks5 خطا نیست."
                    )
            elif not core_found:
                notes.append(
                    f"کلاینتی روی {proxy.host}:{int(proxy.socks_port)} گوش نمی‌دهد؛ "
                    "یا کلاینت تونل خود را روشن کنید یا هستهٔ پروژه را نصب کنید."
                )
        elif probe and proxy.kind == "http":
            if not http_ready:
                notes.append(
                    f"لیسنر HTTP روی {proxy.host}:{int(proxy.http_port)} پاسخ "
                    "نمی‌دهد؛ در حالت type=\"http\" اتصال تلگرام برقرار نمی‌شود."
                )
        elif probe and proxy.kind == "mtproto":
            notes.append(
                "پروکسی MTProto فقط برای اکانت شخصی است و Bot API از آن عبور "
                "نمی‌کند؛ برای ربات‌ها یک لیسنر SOCKS5 لازم است."
            )
        return notes

    def start(self) -> dict[str, Any]:
        proxy = self.config.proxy
        if proxy.kind == "mtproto":
            return {
                "started": False,
                "reason": (
                    "the imported tunnel is a Telegram MTProto proxy: there is no "
                    "local core process to start; only the personal account uses it"
                ),
            }
        if listener_ready(proxy.host, int(proxy.socks_port)) or listener_ready(
            proxy.host, int(proxy.http_port)
        ):
            return {
                "started": True,
                "already_running": True,
                "listener": f"{proxy.host}:{proxy.socks_port}",
            }
        found = self.locate_core()
        if found is None:
            return {
                "started": False,
                "reason": (
                    "هستهٔ تونل پیدا نشد؛ برای اتصال واقعی تلگرام فایل xray.exe را "
                    f"در «{self.expected_core_paths()[0]}» کپی کنید (یا sing-box.exe "
                    f"در «{self.expected_core_paths()[1]}») و دوباره تلاش کنید. "
                    "جزئیات: mpp proxy status"
                ),
                "core_found": False,
                "expected_core_paths": self.expected_core_paths(),
                "guidance": self.guidance(probe=False),
            }
        name, binary, config_file = found
        if not binary.exists():
            return {
                "started": False,
                "reason": f"configured core path does not exist: {binary}",
            }
        if not config_file.exists():
            return {
                "started": False,
                "reason": (
                    "پروفایل تونل وارد نشده است؛ با «افزودن پروفایل تونل» یا "
                    "«mpp proxy import <file>» پروفایل را وارد کنید"
                ),
            }
        try:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            log_handle = open(self.log_file, "ab")  # noqa: SIM115 - child owns it
            creationflags = 0
            if os.name == "nt":
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            process = subprocess.Popen(
                [str(binary), "run", "-c", str(config_file)],
                cwd=str(self.config.root),
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except OSError as exc:
            return {"started": False, "reason": f"could not start {name}: {exc}"}

        deadline = time.monotonic() + 15.0
        ready = False
        while time.monotonic() < deadline:
            if listener_ready(proxy.host, int(proxy.socks_port), timeout=0.5) or listener_ready(
                proxy.host, int(proxy.http_port), timeout=0.5
            ):
                ready = True
                break
            if process.poll() is not None:
                break
            time.sleep(0.4)

        if not ready:
            code = process.poll()
            try:
                process.terminate()
            except Exception as exc:  # noqa: BLE001 - already exiting
                log.debug("could not terminate %s: %s", name, exc)
            return {
                "started": False,
                "reason": (
                    f"{name} did not open {proxy.host}:{proxy.socks_port} "
                    f"(exit code: {code}); see {self.log_file}"
                ),
            }

        self._write_state(
            {
                "pid": process.pid,
                "core": name,
                "binary": str(binary),
                "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
        )
        log.info("tunnel core %s started (pid %s)", name, process.pid)
        return {
            "started": True,
            "core": name,
            "pid": process.pid,
            "listener": f"{proxy.host}:{proxy.socks_port}",
        }

    def stop(self) -> dict[str, Any]:
        pid = self.running_pid()
        state = self._read_state()
        self._clear_state()
        if not pid:
            return {"stopped": False, "reason": "no tunnel started by this project is running"}
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:  # pragma: no cover - POSIX path
            try:
                os.kill(pid, 15)
            except OSError:  # already exited between the check and the signal
                pass
        log.info("tunnel core stopped (pid %s)", pid)
        return {"stopped": True, "pid": pid, "core": state.get("core", "")}

    def stop_if_owned(self) -> None:
        """Best-effort cleanup used on engine shutdown."""
        try:
            if self.running_pid():
                self.stop()
        except Exception:  # noqa: BLE001 - shutdown must never raise
            log.warning("could not stop the tunnel core cleanly")


def tunnel_status(config, probe: bool = True) -> dict[str, Any]:
    return TunnelManager(config).status(probe=probe)


def core_help_lines(config) -> list[str]:
    """Exact binary locations for `mpp doctor` (no secrets)."""
    return TunnelManager(config).expected_core_paths()


def which_core(name: str) -> str:
    """PATH lookup helper (reported only, never executed by the app)."""
    return shutil.which(name) or ""
