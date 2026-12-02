"""Installer for MPP Studio (Windows, no administrator rights).

Build (payload = the PyInstaller folder produced by packaging/studio.spec):

    python -m PyInstaller --noconfirm --clean --onefile --windowed \
        --name MPP-Studio-Setup-1.0.0 --distpath dist --workpath build/studio-installer \
        --add-data "dist/MPP-Studio;payload" packaging/studio_installer.py

It reuses the shared installer window and file copy, but installs only the
Studio exe with its own shortcuts, folder and uninstaller.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import installer as base

APP_NAME = "MPP-Studio"
SHORTCUT_NAME = "MPP Studio"
VERSION = "1.0.0"

base.APP_NAME = APP_NAME
base.SHORTCUT_NAME = SHORTCUT_NAME
base.VERSION = VERSION


def default_target() -> Path:
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / APP_NAME


base.default_target = default_target


def create_shortcuts(
    target: Path, desktop: bool = True, start_menu: bool = True
) -> list[str]:
    exe = target / f"{APP_NAME}.exe"
    links: list[Path] = []
    if desktop:
        links.append(
            Path(os.environ.get("USERPROFILE", str(Path.home())))
            / "Desktop"
            / f"{SHORTCUT_NAME}.lnk"
        )
    if start_menu:
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            folder = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            links.append(folder / f"{SHORTCUT_NAME}.lnk")
    created: list[str] = []
    for link in links:
        link.parent.mkdir(parents=True, exist_ok=True)
        script = (
            "$ws = New-Object -ComObject WScript.Shell\n"
            f'$s = $ws.CreateShortcut("{link}")\n'
            f'$s.TargetPath = "{exe}"\n'
            f'$s.WorkingDirectory = "{target}"\n'
            f'$s.IconLocation = "{exe},0"\n'
            f'$s.Description = "MPP Studio {VERSION}"\n'
            "$s.Save()\n"
        )
        base._powershell(script)
        if link.exists():
            created.append(str(link))
    return created


base.create_shortcuts = create_shortcuts


def write_uninstaller(target: Path) -> Path:
    uninstall = target / "Uninstall.bat"
    uninstall.write_text(
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        f'taskkill /IM "{APP_NAME}.exe" /F >nul 2>&1\r\n'
        f'del /q "%USERPROFILE%\\Desktop\\{SHORTCUT_NAME}.lnk" >nul 2>&1\r\n'
        f'del /q "%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\{SHORTCUT_NAME}.lnk"'
        " >nul 2>&1\r\n"
        f'rmdir /s /q "{target}" >nul 2>&1\r\n'
        'del "%~f0" >nul 2>&1\r\n',
        encoding="utf-8",
    )
    return uninstall


base.write_uninstaller = write_uninstaller


def launch(target: Path) -> None:
    exe = target / f"{APP_NAME}.exe"
    if exe.exists():
        subprocess.Popen([str(exe)], cwd=str(target), close_fds=True)


base.launch = launch


if __name__ == "__main__":
    raise SystemExit(base.main())
