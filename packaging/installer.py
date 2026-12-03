"""Installer for MultiPlatformPublisher (Windows, no administrator rights).

Build (payload = the PyInstaller folder produced by packaging/mpp.spec):

    python -m PyInstaller --noconfirm --clean --onefile --windowed \
        --name MPP-Setup-3.0.0 --distpath dist --workpath build/installer \
        --add-data "dist/MPP;payload" packaging/installer.py

Installs into %LOCALAPPDATA%\\MultiPlatformPublisher by default: application
files, shortcuts, and an uninstaller. ``config/`` and ``data/`` are created by
the app on first start inside the installation folder, so an install never
touches the developer copy of the project.
"""

from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
from datetime import datetime
from pathlib import Path

APP_NAME = "MultiPlatformPublisher"
VERSION = "3.0.0"
SHORTCUT_NAME = "MultiPlatformPublisher"


def payload_dir() -> Path:
    bundle = getattr(sys, "_MEIPASS", "")
    if not bundle:
        raise SystemExit("this installer must be built with PyInstaller")
    return Path(bundle) / "payload"


def default_target() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_NAME


def _arg(name: str, default: str = "") -> str:
    argv = sys.argv[1:]
    for i, item in enumerate(argv):
        if item == name and i + 1 < len(argv):
            return argv[i + 1]
        if item.startswith(name + "="):
            return item.split("=", 1)[1]
    return default


def _flag(name: str) -> bool:
    return name in sys.argv[1:]


def _powershell(script: str) -> None:
    """Run a PowerShell script from a temp file (safe with spaces/Unicode)."""
    handle = tempfile.NamedTemporaryFile(  # noqa: SIM115 - closed before use
        "w", suffix=".ps1", delete=False, encoding="utf-8-sig"
    )
    handle.write(script)
    handle.close()
    try:
        subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                handle.name,
            ],
            capture_output=True,
            timeout=120,
            check=False,
        )
    finally:
        try:
            os.unlink(handle.name)
        except OSError:
            pass


def create_shortcuts(target: Path, desktop: bool = True, start_menu: bool = True) -> list[str]:
    exe = target / f"{APP_NAME}.exe"
    created: list[str] = []
    links: list[Path] = []
    if desktop:
        links.append(Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop" / f"{SHORTCUT_NAME}.lnk")
    if start_menu:
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            folder = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            links.append(folder / f"{SHORTCUT_NAME}.lnk")
            links.append(folder / f"{SHORTCUT_NAME} (CLI).lnk")
            # Start with Windows: the engine (bot polling included) runs beside
            # the window, so signing in brings the bots back without a click.
            links.append(folder / "Startup" / f"{SHORTCUT_NAME}.lnk")
    for link in links:
        link.parent.mkdir(parents=True, exist_ok=True)
        cli = link.stem.endswith("(CLI)")
        target_exe = (target / "mpp.exe") if cli else exe
        if cli:
            script = (
                "$ws = New-Object -ComObject WScript.Shell\n"
                f'$s = $ws.CreateShortcut("{link}")\n'
                f'$s.TargetPath = "{target_exe}"\n'
                f'$s.WorkingDirectory = "{target}"\n'
                f'$s.IconLocation = "{target_exe},0"\n'
                f'$s.Description = "MultiPlatformPublisher {VERSION} command line"\n'
                "$s.Save()\n"
            )
        else:
            script = (
                "$ws = New-Object -ComObject WScript.Shell\n"
                f'$s = $ws.CreateShortcut("{link}")\n'
                f'$s.TargetPath = "{exe}"\n'
                f'$s.WorkingDirectory = "{target}"\n'
                f'$s.IconLocation = "{exe},0"\n'
                f'$s.Description = "MultiPlatformPublisher {VERSION}"\n'
                "$s.Save()\n"
            )
        _powershell(script)
        if link.exists():
            created.append(str(link))
    return created


def write_uninstaller(target: Path) -> Path:
    uninstall = target / "Uninstall.bat"
    uninstall.write_text(
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        f'taskkill /IM "{APP_NAME}.exe" /F >nul 2>&1\r\n'
        f'taskkill /IM "mpp.exe" /F >nul 2>&1\r\n'
        'del /q "%USERPROFILE%\\Desktop\\MultiPlatformPublisher.lnk" >nul 2>&1\r\n'
        'del /q "%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\MultiPlatformPublisher*.lnk" >nul 2>&1\r\n'
        f'rmdir /s /q "{target}" >nul 2>&1\r\n'
        'del "%~f0" >nul 2>&1\r\n',
        encoding="utf-8",
    )
    return uninstall


def _migrate_security_defaults(target: Path) -> None:
    """Turn off the plaintext fallback in an existing config, with a backup.

    The key itself is migrated by the application: on Windows it is re-wrapped
    with DPAPI on the next start (a copy of the old key is kept under
    data/backups), so already-encrypted credentials stay readable.
    """
    path = target / "config" / "settings.toml"
    if not path.is_file():
        return
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return
    pattern = re.compile(r"(?m)^(\s*allow_plaintext_fallback\s*=\s*)true\s*$")
    if not pattern.search(text):
        return
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(f"settings.toml.pre-security-{stamp}.bak")
    try:
        shutil.copy2(path, backup)
        path.write_text(pattern.sub(r"\1false", text), encoding="utf-8")
    except OSError:
        return


def install(
    target: Path,
    desktop: bool = True,
    start_menu: bool = True,
    progress=None,
) -> dict:
    source = payload_dir()
    if not source.exists():
        raise RuntimeError("installer payload is missing (rebuild the setup exe)")

    target.mkdir(parents=True, exist_ok=True)
    items = sorted(source.iterdir())
    total = max(1, len(items))
    for index, item in enumerate(items, start=1):
        destination = target / item.name
        if item.is_dir():
            shutil.copytree(item, destination, dirs_exist_ok=True)
        else:
            shutil.copy2(item, destination)
        if progress is not None:
            progress(index / total)

    # The full example config travels with the installer and is copied next to
    # the exe, so the first `mpp init` creates a complete settings.toml.
    bundle = Path(getattr(sys, "_MEIPASS", ""))
    example = next(
        (
            candidate
            for candidate in (
                bundle / "example" / "settings.example.toml",
                source / "_internal" / "config" / "settings.example.toml",
                source / "config" / "settings.example.toml",
            )
            if candidate.is_file()
        ),
        None,
    )
    if example is not None:
        config_dir = target / "config"
        config_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(example, config_dir / "settings.example.toml")

    # Keep the shortcut icon next to the exe (an ASCII path), so a freshly
    # installed app already has the logo the desktop shortcut points at.
    # A tunnel core shipped in the payload is copied next to the exe, where
    # the engine looks for tools/xray/xray.exe or tools/sing-box/sing-box.exe.
    bundled_tools = source / "_internal" / "tools"
    if bundled_tools.is_dir():
        shutil.copytree(bundled_tools, target / "tools", dirs_exist_ok=True)

    _migrate_security_defaults(target)

    bundled_icon = source / "_internal" / "mpp" / "admin" / "assets" / "app.ico"
    if bundled_icon.is_file():
        shutil.copy2(bundled_icon, target / "app.ico")
        bundled_png = bundled_icon.with_name("app.png")
        if bundled_png.is_file():
            shutil.copy2(bundled_png, target / "app.png")

    write_uninstaller(target)
    (target / "VERSION.txt").write_text(
        f"{APP_NAME} {VERSION}\ninstalled: {target}\n", encoding="utf-8"
    )
    links = create_shortcuts(target, desktop=desktop, start_menu=start_menu)
    return {"target": str(target), "shortcuts": links}


def launch(target: Path) -> None:
    exe = target / f"{APP_NAME}.exe"
    if exe.exists():
        subprocess.Popen([str(exe)], cwd=str(target), close_fds=True)


# --------------------------------------------------------------------- UI


def run_ui() -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title(f"نصب {APP_NAME} {VERSION}")
    root.geometry("640x330")
    root.configure(bg="#0b1220")
    root.resizable(False, False)

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("TButton", padding=8)

    frame = tk.Frame(root, bg="#0b1220", padx=22, pady=18)
    frame.pack(fill="both", expand=True)

    title = tk.Label(
        frame,
        text=f"{APP_NAME} {VERSION}",
        bg="#0b1220",
        fg="#38bdf8",
        font=("Segoe UI", 16, "bold"),
        anchor="e",
    )
    title.pack(fill="x")

    subtitle = tk.Label(
        frame,
        text="نصب روی این ویندوز (بدون نیاز به دسترسی مدیر)",
        bg="#0b1220",
        fg="#93a4bf",
        font=("Segoe UI", 10),
        anchor="e",
    )
    subtitle.pack(fill="x", pady=(2, 14))

    row = tk.Frame(frame, bg="#0b1220")
    row.pack(fill="x")
    target_var = tk.StringVar(value=str(default_target()))
    entry = tk.Entry(
        row,
        textvariable=target_var,
        font=("Consolas", 9),
        bg="#111c2e",
        fg="#e6edf7",
        insertbackground="#e6edf7",
        relief="flat",
    )
    entry.pack(side="left", fill="x", expand=True, ipady=6)

    def browse() -> None:
        chosen = filedialog.askdirectory(initialdir=str(Path(target_var.get()).parent))
        if chosen:
            target_var.set(str(Path(chosen) / APP_NAME))

    tk.Button(
        row,
        text="انتخاب پوشه",
        command=browse,
        bg="#16233a",
        fg="#e6edf7",
        relief="flat",
        padx=10,
    ).pack(side="left", padx=(8, 0))

    desktop_var = tk.BooleanVar(value=True)
    start_menu_var = tk.BooleanVar(value=True)
    run_var = tk.BooleanVar(value=True)
    for text, var in (
        ("میان‌بر روی دسکتاپ ساخته شود", desktop_var),
        ("میان‌بر در منوی Start ساخته شود", start_menu_var),
        ("بعد از نصب برنامه اجرا شود", run_var),
    ):
        tk.Checkbutton(
            frame,
            text=text,
            variable=var,
            bg="#0b1220",
            fg="#e6edf7",
            activebackground="#0b1220",
            activeforeground="#38bdf8",
            selectcolor="#16233a",
            anchor="e",
            font=("Segoe UI", 10),
        ).pack(fill="x", pady=2)

    progress = ttk.Progressbar(frame, mode="determinate", maximum=100)
    progress.pack(fill="x", pady=(14, 4))
    status = tk.Label(
        frame, text="", bg="#0b1220", fg="#93a4bf", anchor="e", font=("Segoe UI", 9)
    )
    status.pack(fill="x")

    events: queue.Queue[tuple[str, object]] = queue.Queue()

    def worker(target: Path) -> None:
        try:
            result = install(
                target,
                desktop=desktop_var.get(),
                start_menu=start_menu_var.get(),
                progress=lambda ratio: events.put(("progress", ratio)),
            )
            events.put(("done", result))
        except Exception:  # noqa: BLE001 - shown in the dialog
            events.put(("error", traceback.format_exc()))

    install_button = None

    def start() -> None:
        target = Path(target_var.get().strip() or str(default_target()))
        install_button.config(state="disabled")
        status.config(text="در حال نصب...")
        threading.Thread(target=worker, args=(target,), daemon=True).start()

    install_button = tk.Button(
        frame,
        text="نصب",
        command=start,
        bg="#38bdf8",
        fg="#0b1220",
        activebackground="#0ea5e9",
        relief="flat",
        font=("Segoe UI", 11, "bold"),
        padx=30,
        pady=6,
    )
    install_button.pack(pady=(10, 0), anchor="e")

    def poll() -> None:
        try:
            while True:
                kind, value = events.get_nowait()
                if kind == "progress":
                    progress["value"] = float(value) * 100
                    status.config(text=f"کپی فایل‌ها: {float(value) * 100:.0f}%")
                elif kind == "done":
                    result = dict(value)  # type: ignore[arg-type]
                    status.config(text="نصب کامل شد.")
                    progress["value"] = 100
                    shortcuts = len(result.get("shortcuts") or [])
                    messagebox.showinfo(
                        "نصب کامل شد",
                        f"{APP_NAME} در این مسیر نصب شد:\n{result['target']}\n"
                        f"میان‌برها: {shortcuts}\n\n"
                        "اولین اجرا فایل‌های config/ و data/ را در همین پوشه می‌سازد.",
                    )
                    if run_var.get():
                        launch(Path(str(result["target"])))
                        root.after(400, root.destroy)
                elif kind == "error":
                    status.config(text="نصب ناموفق بود.")
                    install_button.config(state="normal")
                    messagebox.showerror("خطا در نصب", str(value)[-1500:])
        except queue.Empty:
            pass
        if root.winfo_exists():
            root.after(120, poll)

    root.after(120, poll)
    root.mainloop()
    return 0


def main() -> int:
    silent = _flag("--silent") or _flag("/S")
    if silent:
        target = Path(_arg("--dir", str(default_target())))
        try:
            result = install(
                target,
                desktop=not _flag("--no-shortcuts"),
                start_menu=not _flag("--no-shortcuts"),
            )
        except Exception:  # noqa: BLE001
            print(traceback.format_exc(), file=sys.stderr)
            return 1
        for link in result["shortcuts"]:
            print(f"shortcut: {link}")
        print(f"installed: {result['target']}")
        return 0
    return run_ui()


if __name__ == "__main__":
    raise SystemExit(main())
