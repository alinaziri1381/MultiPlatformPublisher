"""Start the bot service with Windows at login (current user, no admin).

Windows has two supported places for a per-user startup item: the registry
``Run`` key and the Startup folder. A tiny ``.wscript`` launcher is used because
the service is a console program: starting it directly would leave a black
window open, while ``WshShell.Run(..., 0, False)`` starts it hidden and lets the
window log to ``logs/mpp.log`` instead.

Nothing here writes to HKLM and nothing needs elevation; the entry lives only
for the signed-in user and can be removed again with one command.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any

LAUNCHER_NAME = "MultiPlatformPublisher.vbs"
DEFAULT_ARGS = "run --confirm-live"


class AutostartError(ValueError):
    """Autostart cannot be configured on this host."""


def is_supported() -> bool:
    return os.name == "nt"


def startup_dir() -> Path:
    """``%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\Startup``."""
    appdata = os.environ.get("APPDATA") or ""
    if not appdata:
        raise AutostartError("APPDATA is not set; the startup folder is unknown")
    return (
        Path(appdata)
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / "Startup"
    )


def launcher_path() -> Path:
    return startup_dir() / LAUNCHER_NAME


def default_exe() -> Path:
    """The installed ``mpp.exe`` (or this process when it is the frozen app)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve()
    local = os.environ.get("LOCALAPPDATA") or ""
    if local:
        candidate = Path(local) / "MultiPlatformPublisher" / "mpp.exe"
        if candidate.is_file():
            return candidate
    raise AutostartError(
        "mpp.exe نصب‌شده پیدا نشد؛ مسیر آن را با --exe بدهید"
    )


def _vbs_string(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def enable(root: Path, exe: Path | None = None, *, arguments: str = DEFAULT_ARGS) -> dict[str, Any]:
    if not is_supported():
        raise AutostartError("autostart is only implemented for Windows")
    target = Path(exe) if exe is not None else default_exe()
    if not target.is_file():
        raise AutostartError(f"برنامه پیدا نشد: {target}")
    workdir = Path(root).resolve()
    # The exe is quoted so an install path with spaces still starts.
    command = f'"{target}" {arguments}'.strip()
    script = (
        "' MultiPlatformPublisher - starts the bot hidden at Windows login.\n"
        "Set sh = CreateObject(\"WScript.Shell\")\n"
        f"sh.CurrentDirectory = {_vbs_string(str(workdir))}\n"
        f"sh.Run {_vbs_string(command)}, 0, False\n"
    )
    path = launcher_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(script, encoding="utf-8")
    return {
        "enabled": True,
        "path": str(path),
        "exe": str(target),
        "root": str(workdir),
        "arguments": arguments,
    }


def disable() -> dict[str, Any]:
    if not is_supported():
        raise AutostartError("autostart is only implemented for Windows")
    path = launcher_path()
    removed = False
    try:
        path.unlink()
        removed = True
    except FileNotFoundError:
        pass
    return {"enabled": False, "removed": removed, "path": str(path)}


def status() -> dict[str, Any]:
    """Never throws for a missing entry; parses the launcher for reporting."""
    if not is_supported():
        return {"enabled": False, "supported": False, "path": ""}
    path = launcher_path()
    payload: dict[str, Any] = {
        "enabled": path.is_file(),
        "supported": True,
        "path": str(path),
        "exe": "",
        "arguments": "",
    }
    if not path.is_file():
        return payload
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return payload
    match = re.search(r"sh\.Run\s+(\".*?\")\s*,\s*0", text)
    if match:
        command = match.group(1)[1:-1].replace('""', '"').strip()
        if command.startswith('"') and '"' in command[1:]:
            exe, _, rest = command[1:].partition('"')
            payload["exe"] = exe
            payload["arguments"] = rest.strip()
        elif command:
            exe, _, arguments = command.partition(" ")
            payload["exe"] = exe
            payload["arguments"] = arguments.strip()
    return payload
