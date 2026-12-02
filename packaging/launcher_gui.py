"""Desktop entry point of the installed Windows build.

The frozen app keeps ``config/``, ``data/`` and ``logs/`` next to
``MultiPlatformPublisher.exe`` (see ``mpp.config.PROJECT_ROOT``), so an
installation in ``%LOCALAPPDATA%`` is self-contained and writable without
administrator rights.
"""

from __future__ import annotations

import os
import shutil
import sys
import traceback
from pathlib import Path


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def _example_config(root: Path) -> Path | None:
    candidates = [root / "config" / "settings.example.toml"]
    bundle = getattr(sys, "_MEIPASS", "")
    if bundle:
        candidates.append(Path(bundle) / "config" / "settings.example.toml")
    candidates.append(app_root() / "config" / "settings.example.toml")
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def _ensure_tools(root: Path) -> None:
    """Copy a bundled tunnel core (xray/sing-box) next to the exe once.

    The engine looks for tools/xray/xray.exe relative to the application root,
    while PyInstaller stores bundled data under ``_internal``.
    """
    bundle = Path(getattr(sys, "_MEIPASS", "")) / "tools"
    target = root / "tools"
    if not bundle.is_dir():
        return
    try:
        for source in bundle.iterdir():
            destination = target / source.name
            if source.is_dir():
                if destination.is_dir() and any(destination.rglob("*.exe")):
                    continue
                shutil.copytree(source, destination, dirs_exist_ok=True)
            elif not destination.exists():
                target.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
    except OSError:  # a read-only install dir must not stop the app
        pass


def _fatal(message: str) -> None:
    try:
        (app_root() / "logs").mkdir(parents=True, exist_ok=True)
        (app_root() / "logs" / "startup-error.log").write_text(message, encoding="utf-8")
    except OSError:
        pass
    try:
        import tkinter as tk
        from tkinter import messagebox

        window = tk.Tk()
        window.withdraw()
        messagebox.showerror("MultiPlatformPublisher", message)
        window.destroy()
    except Exception:  # noqa: BLE001,S110 - no console in a windowed build
        pass


def main() -> int:
    root = app_root()
    os.environ.setdefault("MPP_ROOT", str(root))
    _ensure_tools(root)
    try:
        from mpp.admin.desktop import launch
        from mpp.app import App
        from mpp.config import load_config

        cfg_path = root / "config" / "settings.toml"
        if not cfg_path.exists():
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            example = _example_config(root)
            if example is not None:
                cfg_path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")

        config = load_config(cfg_path, root=root)
        app = App(config)
        app.init_defaults()
        try:
            launch(app)
        finally:
            app.close()
    except Exception:  # noqa: BLE001 - report instead of a silent crash
        _fatal("برنامه اجرا نشد:\n\n" + traceback.format_exc())
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
