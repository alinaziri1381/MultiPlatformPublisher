#!/usr/bin/env python3
"""Phase 0 environment audit for MultiPlatformPublisher.

Windows-first. Windows-only probes are skipped on other operating systems so
the script can be developed and smoke-tested anywhere.

Usage:
    python scripts/phase0_env_audit.py
    python scripts/phase0_env_audit.py --json docs/phase-0/env_report.json
    python scripts/phase0_env_audit.py --check-egress
    python scripts/phase0_env_audit.py --allow-non-windows   # dev/CI only

Exit code 0 = no hard failure, 1 = at least one hard failure.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MUTEX_NAME = "Global\\MultiPlatformPublisher_Phase0_Probe"

_MUTEX_CHILD = "\n".join(
    [
        "import ctypes, sys",
        "k = ctypes.WinDLL('kernel32', use_last_error=True)",
        "k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]",
        "k.CreateMutexW.restype = ctypes.c_void_p",
        f"h = k.CreateMutexW(None, 0, r'{MUTEX_NAME}')",
        "exists = ctypes.get_last_error() == 183",
        "if h:",
        "    k.CloseHandle(h)",
        "sys.exit(0 if exists else 1)",
    ]
)

OPTIONAL_MODULES = (
    "telethon",
    "aiogram",
    "aiohttp_socks",
    "python_socks",
    "PIL",
    "sqlalchemy",
    "alembic",
    "cryptography",
    "psutil",
    "openpyxl",
)

VPN_KEYWORDS = ("tap", "wintun", "openvpn", "wireguard", "vpn")


def result(check: str, ok: bool | None, **extra: Any) -> dict[str, Any]:
    return {"check": check, "ok": ok, **extra}


def windows_only(func: Callable[[], dict[str, Any]]) -> Callable[[], dict[str, Any]]:
    """Run a check only on Windows; report a skip elsewhere."""

    def wrapper() -> dict[str, Any]:
        if os.name != "nt":
            return result(func.__name__, None, note="skipped: not Windows")
        try:
            return func()
        except Exception as exc:  # noqa: BLE001 - the audit must not crash
            return result(func.__name__, False, error=f"{type(exc).__name__}: {exc}")

    wrapper.__name__ = func.__name__
    return wrapper


def check_os(allow_non_windows: bool = False) -> dict[str, Any]:
    is_windows = platform.system() == "Windows"
    build: int | None = None
    try:
        build = int(platform.version().split(".")[2])
    except (IndexError, ValueError):
        pass
    ok = is_windows and build is not None and build >= 10240
    severity = "critical"
    if not ok and allow_non_windows:
        severity = "warning"
    return result(
        "check_os",
        ok,
        severity=severity,
        system=platform.system(),
        release=platform.release(),
        version=platform.version(),
        build=build,
        machine=platform.machine(),
        note="Windows 10 (build >= 10240) / Windows 11 (build >= 22000) required",
    )


def check_python() -> dict[str, Any]:
    v = sys.version_info
    return result(
        "check_python",
        (v.major, v.minor) >= (3, 11),
        severity="critical",
        version=platform.python_version(),
        implementation=platform.python_implementation(),
        note="Python 3.11+ required",
    )


@windows_only
def check_admin_rights() -> dict[str, Any]:
    import ctypes

    is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    return result(
        "check_admin_rights",
        True,
        severity="info",
        is_admin=is_admin,
        note="admin is not needed at runtime; only for OpenVPN/route setup",
    )


def check_disk_space() -> dict[str, Any]:
    usage = shutil.disk_usage(Path.home())
    return result(
        "check_disk_space",
        usage.free >= 5 * 10**9,
        severity="critical",
        free_gb=round(usage.free / 1e9, 1),
        total_gb=round(usage.total / 1e9, 1),
        note=">= 5 GB free required",
    )


def check_sqlite_wal() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="mpp_phase0_") as tmp:
        path = Path(tmp) / "probe.db"
        con = sqlite3.connect(path)
        try:
            con.execute("PRAGMA journal_mode=WAL")
            journal = con.execute("PRAGMA journal_mode").fetchone()[0]
            con.execute("PRAGMA foreign_keys=ON")
            fk = con.execute("PRAGMA foreign_keys").fetchone()[0]
            con.execute("PRAGMA busy_timeout=10000")
            busy = con.execute("PRAGMA busy_timeout").fetchone()[0]
            con.execute("PRAGMA synchronous=NORMAL")
            sync = con.execute("PRAGMA synchronous").fetchone()[0]
            con.execute("CREATE TABLE probe(id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
            con.commit()
            version = sqlite3.sqlite_version
        finally:
            con.close()
    return result(
        "check_sqlite_wal",
        str(journal).lower() == "wal" and int(fk) == 1 and int(busy) == 10000,
        severity="critical",
        sqlite_version=version,
        journal_mode=journal,
        foreign_keys=int(fk),
        busy_timeout_ms=int(busy),
        synchronous=sync,
    )


@windows_only
def check_dpapi() -> dict[str, Any]:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    def blob(data: bytes) -> tuple[DATA_BLOB, Any]:
        buf = ctypes.create_string_buffer(data, len(data))
        return DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte))), buf

    plaintext = b"MultiPlatformPublisher-phase0-dpapi-probe"
    src, _src_buf = blob(plaintext)
    out = DATA_BLOB()
    if not crypt32.CryptProtectData(
        ctypes.byref(src), "phase0", None, None, None, 0, ctypes.byref(out)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        encrypted = ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)

    src2, _src2_buf = blob(encrypted)
    out2 = DATA_BLOB()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(src2), None, None, None, None, 0, ctypes.byref(out2)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        decrypted = ctypes.string_at(out2.pbData, out2.cbData)
    finally:
        kernel32.LocalFree(out2.pbData)

    return result(
        "check_dpapi",
        decrypted == plaintext,
        severity="critical",
        note="DPAPI round-trip; used to protect the AES-256-GCM master key",
    )


@windows_only
def check_mutex() -> dict[str, Any]:
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.ReleaseMutex.argtypes = [wintypes.HANDLE]
    k32.ReleaseMutex.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    handle = k32.CreateMutexW(None, True, MUTEX_NAME)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    already_exists = ctypes.get_last_error() == 183
    child_detected = False
    try:
        proc = subprocess.run(
            [sys.executable, "-c", _MUTEX_CHILD],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        child_detected = proc.returncode == 0
    finally:
        # Ownership may not be ours when the mutex already existed.
        with contextlib.suppress(Exception):
            k32.ReleaseMutex(handle)
        k32.CloseHandle(handle)

    return result(
        "check_mutex",
        child_detected,
        severity="critical",
        mutex_name=MUTEX_NAME,
        already_exists_before_probe=already_exists,
        child_detected_mutex=child_detected,
        note="second process must observe ERROR_ALREADY_EXISTS (183)",
    )


@windows_only
def check_vpn_adapters() -> dict[str, Any]:
    ps = shutil.which("powershell") or shutil.which("pwsh")
    if not ps:
        return result("check_vpn_adapters", False, severity="info", error="PowerShell not found")
    cmd = [
        ps,
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        (
            "Get-NetAdapter -IncludeHidden | Select-Object "
            "Name,InterfaceDescription,Status,ifIndex | ConvertTo-Json -Compress"
        ),
    ]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, timeout=60, check=False
    )
    if proc.returncode != 0:
        return result(
            "check_vpn_adapters",
            False,
            severity="info",
            error=proc.stderr.strip()[:400],
        )
    raw = proc.stdout.strip()
    if not raw:
        return result("check_vpn_adapters", True, severity="info", adapters=[], vpn_like=[])
    adapters = json.loads(raw)
    if isinstance(adapters, dict):
        adapters = [adapters]
    vpn_like = [
        a
        for a in adapters
        if any(
            keyword in f"{a.get('Name', '')} {a.get('InterfaceDescription', '')}".lower()
            for keyword in VPN_KEYWORDS
        )
    ]
    return result(
        "check_vpn_adapters",
        True,
        severity="info",
        adapters=adapters,
        vpn_like=vpn_like,
        note="informational; a TAP/Wintun adapter is only a precondition for route-based isolation",
    )


def check_optional_modules() -> dict[str, Any]:
    modules = {name: importlib.util.find_spec(name) is not None for name in OPTIONAL_MODULES}
    missing = [name for name, found in modules.items() if not found]
    return result(
        "check_optional_modules",
        True,
        severity="info",
        modules=modules,
        missing=missing,
        note="informational; installed during Phase 1",
    )


def check_egress_ip() -> dict[str, Any]:
    import urllib.request

    errors: list[str] = []
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip"):
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                ip = resp.read().decode("utf-8", "replace").strip()
            return result(
                "check_egress_ip",
                True,
                severity="info",
                ip=ip,
                source=url,
                note="run once with VPN up and once with VPN down to compare",
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{url}: {exc}")
    return result("check_egress_ip", False, severity="warning", error="; ".join(errors))


def run_audit(check_egress: bool, allow_non_windows: bool) -> dict[str, Any]:
    checks: list[dict[str, Any]] = [
        check_os(allow_non_windows),
        check_python(),
        check_admin_rights(),
        check_disk_space(),
        check_sqlite_wal(),
        check_dpapi(),
        check_mutex(),
        check_vpn_adapters(),
        check_optional_modules(),
    ]
    if check_egress:
        checks.append(check_egress_ip())

    hard_failures = [
        c["check"]
        for c in checks
        if c["ok"] is False and c.get("severity", "critical") == "critical"
    ]
    warnings = [c["check"] for c in checks if c["ok"] is False and c.get("severity") == "warning"]
    skipped = [c["check"] for c in checks if c["ok"] is None]

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "host": platform.node(),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "machine": platform.machine(),
        },
        "python": platform.python_version(),
        "checks": checks,
        "summary": {
            "total": len(checks),
            "hard_failures": hard_failures,
            "warnings": warnings,
            "skipped": skipped,
        },
    }


def print_report(report: dict[str, Any]) -> None:
    label = {True: "PASS", False: "FAIL", None: "SKIP"}
    print(f"Phase 0 environment audit - {report['generated_at']}")
    print(f"Host: {report['host']} | {report['platform']['system']} "
          f"{report['platform']['release']} | Python {report['python']}")
    print("-" * 72)
    for check in report["checks"]:
        status = label[check["ok"]]
        line = f"[{status:4}] {check['check']}"
        if check["ok"] is None:
            line += f"  ({check.get('note', 'skipped')})"
        elif check["ok"] is False:
            line += f"  ({check.get('error', check.get('note', 'failed'))})"
        print(line)
        for key in ("version", "build", "free_gb", "journal_mode", "foreign_keys",
                    "busy_timeout_ms", "mutex_name", "already_exists_before_probe",
                    "child_detected_mutex", "ip"):
            if key in check:
                print(f"         {key}: {check[key]}")
    print("-" * 72)
    summary = report["summary"]
    print(f"total={summary['total']}  hard_failures={summary['hard_failures']}  "
          f"warnings={summary['warnings']}  skipped={summary['skipped']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 0 environment audit")
    parser.add_argument("--json", dest="json_path", help="write the full report to this JSON file")
    parser.add_argument("--check-egress", action="store_true", help="also probe the public egress IP")
    parser.add_argument(
        "--allow-non-windows",
        action="store_true",
        help="treat a non-Windows OS as a warning instead of a hard failure (dev/CI)",
    )
    args = parser.parse_args()

    report = run_audit(args.check_egress, args.allow_non_windows)
    print_report(report)

    if args.json_path:
        path = Path(args.json_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"JSON report written to {path}")

    return 1 if report["summary"]["hard_failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
