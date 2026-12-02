#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Phase 0 VPN isolation probe (Windows).

Answers one question only: when this machine sends a packet to a Telegram
data-center IP, which interface does Windows actually choose?

The script is read-only. It does not change routes, adapters, DNS or firewall
rules. Run it once with the VPN connected and once with it disconnected.

Usage:
    python scripts/phase0_vpn_probe.py
    python scripts/phase0_vpn_probe.py --proxy socks5://10.8.0.1:1080 --json report.json
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import platform
import shutil
import socket
import struct
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

# A few well-known Telegram DC addresses. The probe reports the chosen route
# for each; it does not require them to be reachable.
DEFAULT_DC_IPS = ("149.154.167.51", "149.154.175.53", "91.108.56.130")

VPN_KEYWORDS = ("tap", "wintun", "openvpn", "wireguard", "vpn")


def _powershell() -> str:
    ps = shutil.which("powershell") or shutil.which("pwsh")
    if not ps:
        raise RuntimeError("PowerShell not found")
    return ps


def ps_json(command: str) -> object:
    ps = _powershell()
    cmd = [ps, "-NoProfile", "-NonInteractive", "-Command", command]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"PowerShell exit {proc.returncode}")
    raw = proc.stdout.strip()
    return json.loads(raw) if raw else []


def list_adapters() -> list[dict]:
    data = ps_json(
        "Get-NetAdapter -IncludeHidden | Select-Object Name,InterfaceDescription,"
        "Status,ifIndex | ConvertTo-Json -Compress"
    )
    if isinstance(data, dict):
        data = [data]
    return data


def find_route(ip: str) -> dict:
    data = ps_json(
        f"Find-NetRoute -RemoteIPAddress {ip} | Select-Object "
        "IPAddress,InterfaceIndex,InterfaceAlias,NextHop | ConvertTo-Json -Compress"
    )
    if isinstance(data, list):
        data = data[0] if data else {}
    return data


def default_routes() -> list[dict]:
    data = ps_json(
        "Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Select-Object "
        "InterfaceAlias,InterfaceIndex,NextHop,RouteMetric | ConvertTo-Json -Compress"
    )
    if isinstance(data, dict):
        data = [data]
    return data


def socks5_connect(proxy: str, dst_host: str, dst_port: int, timeout: float = 10.0) -> dict:
    """Perform a real SOCKS5 CONNECT to dst_host:dst_port through proxy.

    Supports username/password and no-auth. Returns a small result dict.
    """
    parsed = urlparse(proxy if "://" in proxy else f"socks5://{proxy}")
    if parsed.scheme not in ("socks5", "socks5h"):
        raise ValueError(f"unsupported proxy scheme: {parsed.scheme}")
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 1080
    user = parsed.username
    password = parsed.password

    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.settimeout(timeout)

        methods = b"\x00" if not user else b"\x00\x02"
        sock.sendall(b"\x05" + bytes([len(methods)]) + methods)
        version, method = sock.recv(2)
        if version != 5:
            raise RuntimeError(f"not a SOCKS5 proxy (version={version})")

        if method == 0x02:
            if not user:
                raise RuntimeError("proxy requires username/password")
            raw = user.encode() + b"\x00" + (password or "").encode()
            sock.sendall(b"\x01" + bytes([len(user)]) + user.encode()
                         + bytes([len(password or "")]) + (password or "").encode())
            if sock.recv(2)[1] != 0x00:
                raise RuntimeError("SOCKS5 authentication failed")
        elif method != 0x00:
            raise RuntimeError(f"no acceptable SOCKS5 auth method (0x{method:02x})")

        try:
            packed = ipaddress.IPv4Address(dst_host).packed
            sock.sendall(b"\x05\x01\x00\x01" + packed + struct.pack("!H", dst_port))
        except ipaddress.AddressValueError:
            host_bytes = dst_host.encode("idna")
            sock.sendall(b"\x05\x01\x00\x03" + bytes([len(host_bytes)]) + host_bytes
                         + struct.pack("!H", dst_port))

        version, reply, _reserved, atyp = sock.recv(4)
        if version != 5:
            raise RuntimeError(f"bad SOCKS5 reply version: {version}")
        if atyp == 1:
            sock.recv(4 + 2)
        elif atyp == 3:
            length = sock.recv(1)[0]
            sock.recv(length + 2)
        elif atyp == 4:
            sock.recv(16 + 2)

    return {"ok": reply == 0x00, "reply_code": reply, "proxy": f"{host}:{port}"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 0 VPN isolation probe (read-only)")
    parser.add_argument("--dc-ip", action="append", default=None,
                        help="Telegram DC IP to test (repeatable)")
    parser.add_argument("--proxy", default=None,
                        help="SOCKS5 proxy to test, e.g. socks5://10.8.0.1:1080")
    parser.add_argument("--json", dest="json_path", help="write the report to this JSON file")
    args = parser.parse_args()

    if platform.system() != "Windows":
        print("This probe is Windows-only. Run it on the target machine.")
        return 2

    dc_ips = args.dc_ip or list(DEFAULT_DC_IPS)
    adapters = list_adapters()
    vpn_adapters = [
        a for a in adapters
        if any(k in f"{a.get('Name', '')} {a.get('InterfaceDescription', '')}".lower()
               for k in VPN_KEYWORDS)
    ]
    vpn_indexes = {a.get("ifIndex") for a in vpn_adapters}
    routes = {ip: find_route(ip) for ip in dc_ips}

    results = []
    for ip, route in routes.items():
        idx = route.get("InterfaceIndex")
        verdict = "unknown"
        if idx is not None:
            verdict = "via_vpn" if idx in vpn_indexes else "via_physical"
        results.append({
            "dc_ip": ip,
            "interface": route.get("InterfaceAlias"),
            "interface_index": idx,
            "next_hop": route.get("NextHop"),
            "verdict": verdict,
        })

    proxy_result = None
    if args.proxy:
        probe_ip = dc_ips[0]
        try:
            proxy_result = socks5_connect(args.proxy, probe_ip, 443)
        except Exception as exc:  # noqa: BLE001 - report, do not crash
            proxy_result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "host": platform.node(),
        "read_only": True,
        "adapters": adapters,
        "vpn_like_adapters": vpn_adapters,
        "default_routes": default_routes(),
        "dc_routes": results,
        "proxy_probe": proxy_result,
        "interpretation": (
            "via_vpn = Windows routes that DC through a VPN-like adapter; "
            "via_physical = traffic would leak outside the tunnel; "
            "unknown = no route found."
        ),
    }

    print(json.dumps(report, indent=2, ensure_ascii=False))
    if args.json_path:
        path = Path(args.json_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"JSON report written to {path}", file=sys.stderr)

    leaked = [r["dc_ip"] for r in results if r["verdict"] == "via_physical"]
    return 1 if leaked else 0


if __name__ == "__main__":
    raise SystemExit(main())
