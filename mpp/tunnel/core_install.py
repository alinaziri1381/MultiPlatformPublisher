"""Download the official Xray-core build into ``tools/xray``.

The tunnel panel hides a one-click install because most owners cannot place a
binary by hand. Nothing runs on its own: the operator presses the button, the
latest release asset for this platform is downloaded over HTTPS from GitHub,
only the ``xray`` binary member is copied out of the archive (never the whole
zip, so no path traversal is possible), the binary is smoke-tested with
``xray version`` and only then moved into ``tools/xray``.

Set ``MPP_TUNNEL_CORE_URL`` to a full https URL to use a mirror. Plain http is
accepted only for a loopback address, which keeps the tests local.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

RELEASE_BASE = "https://github.com/XTLS/Xray-core/releases/latest/download"
MAX_BYTES = 80 * 1024 * 1024
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


class CoreInstallError(RuntimeError):
    """Owner-facing install failure (safe to show in the panel)."""


def asset_for_platform() -> tuple[str, str]:
    """(release asset name, binary file name) for this machine."""
    system = platform.system().lower()
    machine = platform.machine().lower()
    arm = machine in {"arm64", "aarch64"}
    if system == "windows":
        return (
            "Xray-windows-arm64-v8a.zip" if arm else "Xray-windows-64.zip",
            "xray.exe",
        )
    if system == "linux":
        return (
            "Xray-linux-arm64-v8a.zip" if arm else "Xray-linux-64.zip",
            "xray",
        )
    if system == "darwin":
        return (
            "Xray-macOS-arm64-v8a.zip" if arm else "Xray-macOS-64.zip",
            "xray",
        )
    raise CoreInstallError(
        f"نصب خودکار xray برای «{platform.system()}» پشتیبانی نمی‌شود؛ "
        "فایل هسته را دستی در tools/xray بگذارید."
    )


def _check_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme == "https":
        return url
    if parsed.scheme == "http" and (parsed.hostname or "") in LOOPBACK_HOSTS:
        return url
    raise CoreInstallError("آدرس دانلود هسته باید https باشد (یا http روی لوکال‌هاست).")


def _download(url: str, destination: Path,
              opener: Callable[..., Any] | None = None) -> int:
    request = urllib.request.Request(url, headers={"User-Agent": "MPP/3 core installer"})
    open_url = opener or urllib.request.urlopen
    total = 0
    try:
        with open_url(request, timeout=60) as response, destination.open("wb") as handle:
            declared = int(response.headers.get("Content-Length") or 0)
            if declared > MAX_BYTES:
                raise CoreInstallError("حجم فایل دانلودشده از حد مجاز بیشتر است")
            while True:
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_BYTES:
                    raise CoreInstallError("حجم فایل دانلودشده از حد مجاز بیشتر است")
                handle.write(chunk)
    except CoreInstallError:
        raise
    except Exception as exc:  # network failures become a message
        raise CoreInstallError(
            f"دانلود هسته ناموفق بود: {type(exc).__name__}: {exc} "
            "(اتصال به GitHub را بررسی کنید یا MPP_TUNNEL_CORE_URL را تنظیم کنید)"
        ) from exc
    if total == 0:
        raise CoreInstallError("فایل دانلودشده خالی است")
    return total


def _extract_binary(archive: Path, binary_name: str, folder: Path) -> Path:
    """Copy just the xray member out of the zip; ignore every other path."""
    try:
        with zipfile.ZipFile(archive) as bundle:
            member = next(
                (
                    info for info in bundle.infolist()
                    if not info.is_dir()
                    and Path(info.filename.replace("\\", "/")).name == binary_name
                ),
                None,
            )
            if member is None:
                raise CoreInstallError(
                    f"در فایل فشرده، فایل «{binary_name}» پیدا نشد"
                )
            extracted = folder / binary_name
            with bundle.open(member) as source, extracted.open("wb") as target:
                shutil.copyfileobj(source, target, 1 << 20)
    except zipfile.BadZipFile as exc:
        raise CoreInstallError("فایل دانلودشده یک آرشیو معتبر نیست") from exc
    if extracted.stat().st_size == 0:
        raise CoreInstallError("فایل هسته در آرشیو خالی است")
    return extracted


def _probe_version(binary: Path) -> str:
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        result = subprocess.run(
            [str(binary), "version"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
            creationflags=flags,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise CoreInstallError(f"اجرای فایل هسته ممکن نشد: {exc}") from exc
    if result.returncode != 0:
        raise CoreInstallError(
            "فایل دانلودشده اجرا نشد؛ ممکن است آرشیو ناقص یا برای این سیستم نباشد"
        )
    for line in (result.stdout or "").splitlines():
        if line.strip():
            return line.strip()[:120]
    return "xray"


def _place_binary(extracted: Path, target: Path) -> None:
    """Put the verified binary at ``target``, across drives too.

    ``os.replace`` is a rename underneath, and on Windows a rename cannot cross
    a drive boundary: the download lives in ``%TEMP%`` on C: while the project
    may sit on another drive, which failed with WinError 17 and left the tunnel
    without a core. A copy is the correct fallback (the archive is already
    verified and smoke-tested before this point).
    """
    try:
        os.replace(extracted, target)
        return
    except OSError:
        shutil.copy2(extracted, target)
        try:
            extracted.unlink()
        except OSError:  # the temp folder is cleaned up anyway
            pass


def install_xray(
    config,
    *,
    url: str | None = None,
    opener: Callable[..., Any] | None = None,
    probe: Callable[[Path], str] | None = None,
) -> dict[str, Any]:
    """Download, verify and place xray in ``tools/xray``; never raises."""
    try:
        asset, binary_name = asset_for_platform()
        target = config.root / "tools" / "xray" / binary_name
        download_url = _check_url(
            url or os.environ.get("MPP_TUNNEL_CORE_URL", "").strip()
            or f"{RELEASE_BASE}/{asset}"
        )
        probe = probe or _probe_version
        with tempfile.TemporaryDirectory(prefix="mpp-xray-") as temp:
            folder = Path(temp)
            archive = folder / "core.zip"
            size = _download(download_url, archive, opener)
            extracted = _extract_binary(archive, binary_name, folder)
            version = probe(extracted)
            target.parent.mkdir(parents=True, exist_ok=True)
            if os.name != "nt":
                extracted.chmod(0o755)
            _place_binary(extracted, target)
        return {
            "ok": True,
            "error": "",
            "asset": asset,
            "version": version,
            "path": str(target),
            "bytes": size,
        }
    except CoreInstallError as exc:
        return {"ok": False, "error": str(exc)}
    except OSError as exc:
        return {
            "ok": False,
            "error": f"نوشتن فایل هسته ممکن نشد: {type(exc).__name__}: {exc}",
        }
