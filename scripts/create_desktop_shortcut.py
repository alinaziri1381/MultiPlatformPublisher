"""Create the Windows desktop shortcut "MPP Forwarder" with the app icon.

    python scripts/create_desktop_shortcut.py              # installed app (or dist build)
    python scripts/create_desktop_shortcut.py --classic    # open the Tkinter control room
    python scripts/create_desktop_shortcut.py --target "C:\\path\\MultiPlatformPublisher.exe"

The shortcut targets the real executable (never python.exe), carries the icon
from ``assets/app.ico`` (falling back to the copy bundled inside an installed
build) and uses the executable's own folder as the working directory, so
``config/``, ``data/`` and ``logs/`` stay where the app expects them.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "MPP Forwarder"
EXE_NAME = "MultiPlatformPublisher.exe"


def installed_exe() -> Path | None:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    candidate = Path(base) / "MultiPlatformPublisher" / EXE_NAME
    return candidate if candidate.is_file() else None


def resolve_target(explicit: str | None) -> Path:
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise SystemExit(f"target executable not found: {path}")
        return path
    for candidate in (installed_exe(), ROOT / "dist" / "MPP" / EXE_NAME):
        if candidate is not None and candidate.is_file():
            return candidate
    raise SystemExit(
        "no built application found: run\n"
        "  python -m PyInstaller --noconfirm --clean packaging/mpp.spec\n"
        "or pass --target <path to MultiPlatformPublisher.exe>"
    )


def resolve_icon(explicit: str | None, target: Path) -> Path | None:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    candidates += [
        ROOT / "assets" / "app.ico",
        ROOT / "mpp" / "admin" / "assets" / "app.ico",
        target.parent / "_internal" / "mpp" / "admin" / "assets" / "app.ico",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def ascii_safe_icon(icon: Path, target: Path) -> Path:
    """Windows shortcuts are safest with an ASCII icon path.

    The project lives under a Persian folder name, so the icon is copied next
    to the executable (``app.ico``) and the shortcut points at that copy.
    """
    if all(ord(char) < 128 for char in str(icon)):
        return icon
    copy = target.parent / "app.ico"
    try:
        copy.write_bytes(icon.read_bytes())
    except OSError:
        return icon
    return copy


def desktop_dir() -> Path:
    with contextlib.suppress(Exception):
        import ctypes

        buffer = ctypes.create_unicode_buffer(260)
        # CSIDL_DESKTOPDIRECTORY: the real desktop, even when it is redirected.
        ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buffer)
        if buffer.value:
            return Path(buffer.value)
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"


def create_shortcut(
    link: Path, target: Path, icon: Path | None, arguments: str = ""
) -> Path:
    link.parent.mkdir(parents=True, exist_ok=True)
    script = (
        "$ws = New-Object -ComObject WScript.Shell\n"
        f"$s = $ws.CreateShortcut({ps_str(link)})\n"
        f"$s.TargetPath = {ps_str(target)}\n"
        f"$s.WorkingDirectory = {ps_str(target.parent)}\n"
    )
    if icon is not None:
        script += f"$s.IconLocation = {ps_str(str(icon) + ',0')}\n"
    if arguments:
        script += f"$s.Arguments = {ps_str(arguments)}\n"
    script += f"$s.Description = {ps_str(APP_NAME + ' — MultiPlatformPublisher')}\n"
    script += "$s.Save()\n"

    with tempfile.NamedTemporaryFile(
        "w", suffix=".ps1", delete=False, encoding="utf-8-sig"
    ) as handle:
        handle.write(script)
        temp_name = handle.name
    try:
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                temp_name,
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    finally:
        with contextlib.suppress(OSError):
            os.unlink(temp_name)
    if result.returncode != 0 or not link.exists():
        raise SystemExit(
            "shortcut creation failed:\n" + (result.stderr or result.stdout or "unknown error")
        )
    return link


def ps_str(value: object) -> str:
    """A single-quoted PowerShell literal ('' is the only escape needed)."""
    return "'" + str(value).replace("'", "''") + "'"


def main(argv: list[str] | None = None) -> int:
    # The project path contains non-ASCII characters; a cp1252 console would
    # otherwise crash while printing the result of a successful creation.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(description="Create the MPP Forwarder desktop shortcut")
    parser.add_argument("--name", default=APP_NAME, help=f"shortcut name (default: {APP_NAME})")
    parser.add_argument("--target", default=None, help="path to MultiPlatformPublisher.exe")
    parser.add_argument("--icon", default=None, help="path to a .ico file")
    parser.add_argument(
        "--classic", action="store_true", help="open the Tkinter control room instead"
    )
    parser.add_argument(
        "--folder", default=None, help="where to write the .lnk (default: the desktop)"
    )
    args = parser.parse_args(argv)

    if sys.platform != "win32":
        raise SystemExit("this shortcut is for Windows only")

    target = resolve_target(args.target)
    icon = resolve_icon(args.icon, target)
    if icon is not None:
        icon = ascii_safe_icon(icon, target)
    folder = Path(args.folder) if args.folder else desktop_dir()
    link = folder / f"{args.name.strip()}.lnk"
    arguments = "--classic" if args.classic else ""

    create_shortcut(link, target, icon, arguments)
    print(f"shortcut: {link}")
    print(f"target:   {target}")
    print(f"icon:     {icon if icon else 'executable icon'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
