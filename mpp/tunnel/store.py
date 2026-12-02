"""Owner-only storage for the imported tunnel configuration."""

from __future__ import annotations

import json
import logging
import os
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

SOURCE_NAME = "tunnel.source"
META_NAME = "tunnel.meta.json"
XRAY_NAME = "xray.config.json"
SINGBOX_NAME = "singbox.config.json"
MTPROTO_NAME = "mtproto.json"
STATE_NAME = "tunnel.state.json"
LAST_TEST_NAME = "last_test.json"

KINDS = (
    "vless",
    "vmess",
    "trojan",
    "ss",
    "xray-json",
    "sing-box-json",
    "mtproto",
)


def proxy_store_dir(config) -> Path:
    from ..config import AppConfig

    assert isinstance(config, AppConfig)
    raw = Path(str(getattr(config.proxy, "store_dir", "config/proxy") or "config/proxy"))
    return raw if raw.is_absolute() else (config.root / raw)


def ensure_store_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    try:  # owner-only on POSIX; Windows ACLs stay as inherited
        os.chmod(path, stat.S_IRWXU)
    except OSError:  # pragma: no cover - platform dependent
        pass
    return path


def write_secret_file(path: Path, text: str) -> Path:
    """Write a secret file readable only by the current user (UTF-8, no BOM)."""
    ensure_store_dir(path.parent)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    try:
        os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:  # pragma: no cover - platform dependent
        pass
    tmp.replace(path)
    return path


def read_secret_text(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8")


def read_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_meta(config, payload: dict[str, Any]) -> Path:
    """Non-secret metadata: kind, file names, timestamps. Never credentials."""
    meta = {
        "kind": payload.get("kind", ""),
        "core": payload.get("core", ""),
        "imported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "socks_port": int(payload.get("socks_port") or 0),
        "http_port": int(payload.get("http_port") or 0),
    }
    path = proxy_store_dir(config) / META_NAME
    return write_secret_file(path, json.dumps(meta, ensure_ascii=False, indent=2))


def read_meta(config) -> dict[str, Any]:
    return read_json(proxy_store_dir(config) / META_NAME) or {}


def detect_kind(text: str) -> str:
    """Classify the owner's configuration without executing or connecting."""
    value = (text or "").strip()
    lowered = value.lower()
    if lowered.startswith(("vless://",)):
        return "vless"
    if lowered.startswith("vmess://"):
        return "vmess"
    if lowered.startswith("trojan://"):
        return "trojan"
    if lowered.startswith("ss://"):
        return "ss"
    if lowered.startswith("tg://proxy") or "proxy?server=" in lowered:
        return "mtproto"
    if lowered.startswith("{"):
        try:
            data = json.loads(value)
        except ValueError:
            return ""
        if not isinstance(data, dict):
            return ""
        outbounds = data.get("outbounds")
        if not isinstance(outbounds, list) or not outbounds:
            return ""
        first = outbounds[0] if isinstance(outbounds[0], dict) else {}
        # sing-box outbounds carry "type"; Xray outbounds carry "protocol".
        if "protocol" in first or any("protocol" in item for item in outbounds if isinstance(item, dict)):
            return "xray-json"
        if "type" in first:
            return "sing-box-json"
    return ""


def load_source(source: str) -> str:
    """Read the configuration from a path (preferred) or from a literal string."""
    text = (source or "").strip()
    if not text:
        return ""
    candidate = Path(text)
    try:
        if candidate.exists() and candidate.is_file():
            if candidate.stat().st_size > 2 * 1024 * 1024:
                raise ValueError("tunnel configuration file is unexpectedly large")
            return candidate.read_text(encoding="utf-8").strip()
    except OSError:  # unreadable file: the pasted text stays the source
        pass
    return text


def mtproto_endpoint(config) -> tuple[str, int, str] | None:
    """(server, port, secret) of an imported tg://proxy link, or None."""
    data = read_json(proxy_store_dir(config) / MTPROTO_NAME)
    if not data:
        return None
    server = str(data.get("server") or "").strip()
    secret = str(data.get("secret") or "").strip()
    try:
        port = int(data.get("port") or 0)
    except (TypeError, ValueError):
        return None
    if not server or not secret or not port:
        return None
    return server, port, secret


def clear_store(config) -> list[str]:
    """Remove imported files (used by `mpp proxy import --clear`)."""
    removed: list[str] = []
    folder = proxy_store_dir(config)
    for name in (SOURCE_NAME, XRAY_NAME, SINGBOX_NAME, MTPROTO_NAME, META_NAME):
        path = folder / name
        try:
            if path.exists():
                path.unlink()
                removed.append(name)
        except OSError:
            log.warning("could not remove %s", name)
    return removed
