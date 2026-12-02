"""Import the owner's tunnel configuration and generate a local core config.

Supported inputs:
  * ``vless://`` / ``vmess://`` / ``trojan://`` / ``ss://`` share links
  * a full Xray (JSON) or sing-box (JSON) configuration
  * ``tg://proxy?server=...&port=...&secret=...`` (Telegram MTProto proxy)

The generated core config always listens on a loopback SOCKS5 port and a
loopback HTTP port, so the Bot API (urllib) and Telethon (PySocks) can both use
the same tunnel. Nothing is downloaded and nothing is sent anywhere.
"""

from __future__ import annotations

import base64
import json
import logging
import urllib.parse
from typing import Any

from . import store

log = logging.getLogger(__name__)

DEFAULT_HOST = "127.0.0.1"


def _b64(text: str) -> str:
    value = (text or "").strip()
    value += "=" * (-len(value) % 4)
    try:
        return base64.urlsafe_b64decode(value).decode("utf-8")
    except Exception:  # noqa: BLE001 - a broken link is a user error
        try:
            return base64.b64decode(value).decode("utf-8")
        except Exception:  # noqa: BLE001
            return ""


def _stream_settings(params: dict[str, str], *, default_sni: str = "") -> dict[str, Any]:
    network = (params.get("type") or params.get("net") or "tcp").strip().lower()
    security = (params.get("security") or params.get("tls") or "none").strip().lower()
    if security in {"tls", "reality"}:
        sni = (params.get("sni") or params.get("host") or default_sni).strip()
        if security == "reality":
            stream: dict[str, Any] = {
                "network": "tcp" if network in {"", "raw"} else network,
                "security": "reality",
                "realitySettings": {
                    "serverName": sni,
                    "fingerprint": (params.get("fp") or "chrome").strip(),
                    "publicKey": (params.get("pbk") or "").strip(),
                    "shortId": (params.get("sid") or "").strip(),
                    "spiderX": (params.get("spx") or "/").strip(),
                },
            }
        else:
            stream = {
                "network": "tcp" if network in {"", "raw"} else network,
                "security": "tls",
                "tlsSettings": {
                    "serverName": sni,
                    "allowInsecure": str(params.get("allowInsecure") or "").lower()
                    in {"1", "true"},
                },
            }
    else:
        stream = {"network": "tcp" if network in {"", "raw"} else network, "security": "none"}

    if network in {"ws", "websocket"}:
        host = (params.get("host") or params.get("sni") or default_sni).strip()
        headers = {"Host": host} if host else {}
        stream["wsSettings"] = {
            "path": (params.get("path") or "/").strip(),
            "headers": headers,
        }
    elif network == "grpc":
        stream["grpcSettings"] = {
            "serviceName": (params.get("serviceName") or params.get("path") or "").strip()
        }
    elif network in {"h2", "http"}:
        host = (params.get("host") or default_sni).strip()
        stream["network"] = "http"
        stream["httpSettings"] = {
            "path": (params.get("path") or "/").strip(),
            "host": [host] if host else [],
        }
    alpn = (params.get("alpn") or "").strip()
    if alpn and "tlsSettings" in stream:
        stream["tlsSettings"]["alpn"] = [item for item in alpn.split(",") if item]
    return stream


def _query(value: str) -> dict[str, str]:
    parsed = urllib.parse.urlparse(value)
    params = {key: values[-1] for key, values in urllib.parse.parse_qs(parsed.query).items()}
    return params


def _host_port(parsed: urllib.parse.ParseResult) -> tuple[str, int]:
    host = parsed.hostname or ""
    try:
        port = int(parsed.port or 443)
    except ValueError:
        port = 443
    return host, port


def _outbound_from_vless(text: str) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(text)
    host, port = _host_port(parsed)
    params = _query(text)
    user_id = urllib.parse.unquote(parsed.username or "")
    if not host or not user_id:
        raise ValueError("vless link is missing its address or id")
    user: dict[str, Any] = {"id": user_id, "encryption": "none"}
    flow = (params.get("flow") or "").strip()
    if flow:
        user["flow"] = flow
    return {
        "tag": "proxy",
        "protocol": "vless",
        "settings": {"vnext": [{"address": host, "port": port, "users": [user]}]},
        "streamSettings": _stream_settings(params, default_sni=host),
    }


def _outbound_from_vmess(text: str) -> dict[str, Any]:
    payload = _b64(text.split("://", 1)[1])
    try:
        data = json.loads(payload)
    except ValueError as exc:
        raise ValueError("vmess link is not valid base64 JSON") from exc
    host = str(data.get("add") or "").strip()
    user_id = str(data.get("id") or "").strip()
    if not host or not user_id:
        raise ValueError("vmess link is missing its address or id")
    params = {
        "type": str(data.get("net") or "tcp"),
        "security": "tls" if str(data.get("tls") or "") in {"tls", "reality"} else "none",
        "sni": str(data.get("sni") or data.get("host") or ""),
        "host": str(data.get("host") or ""),
        "path": str(data.get("path") or "/"),
        "serviceName": str(data.get("path") or ""),
        "fp": str(data.get("fp") or ""),
    }
    return {
        "tag": "proxy",
        "protocol": "vmess",
        "settings": {
            "vnext": [
                {
                    "address": host,
                    "port": int(data.get("port") or 443),
                    "users": [
                        {
                            "id": user_id,
                            "alterId": int(data.get("aid") or 0),
                            "security": str(data.get("scy") or "auto"),
                        }
                    ],
                }
            ]
        },
        "streamSettings": _stream_settings(params, default_sni=host),
    }


def _outbound_from_trojan(text: str) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(text)
    host, port = _host_port(parsed)
    password = urllib.parse.unquote(parsed.username or "")
    if not host or not password:
        raise ValueError("trojan link is missing its address or password")
    params = _query(text)
    params.setdefault("security", "tls")
    return {
        "tag": "proxy",
        "protocol": "trojan",
        "settings": {"servers": [{"address": host, "port": port, "password": password}]},
        "streamSettings": _stream_settings(params, default_sni=host),
    }


def _outbound_from_ss(text: str) -> dict[str, Any]:
    body = text.split("://", 1)[1]
    query = ""
    if "?" in body:
        body, _, query = body.partition("?")
    params = {k: v[-1] for k, v in urllib.parse.parse_qs(query).items()}
    if "@" in body:
        credentials, _, endpoint = body.rpartition("@")
        decoded = _b64(credentials) if ":" not in credentials else credentials
        method, _, password = decoded.partition(":")
        host, _, port_text = endpoint.partition(":")
    else:
        decoded = _b64(body)
        credentials, _, endpoint = decoded.rpartition("@")
        method, _, password = credentials.partition(":")
        host, _, port_text = endpoint.partition(":")
    if not host or not method or not password:
        raise ValueError("ss link is missing its method, password or address")
    return {
        "tag": "proxy",
        "protocol": "shadowsocks",
        "settings": {
            "servers": [
                {
                    "address": host,
                    "port": int(port_text or 8388),
                    "method": method,
                    "password": urlparse_unquote(password),
                }
            ]
        },
        "streamSettings": _stream_settings(params),
    }


def urlparse_unquote(value: str) -> str:
    return urllib.parse.unquote(value or "")


def outbound_for_uri(kind: str, text: str) -> dict[str, Any]:
    if kind == "vless":
        return _outbound_from_vless(text)
    if kind == "vmess":
        return _outbound_from_vmess(text)
    if kind == "trojan":
        return _outbound_from_trojan(text)
    if kind == "ss":
        return _outbound_from_ss(text)
    raise ValueError(f"unsupported link type: {kind}")


def xray_inbounds(host: str, socks_port: int, http_port: int) -> list[dict[str, Any]]:
    return [
        {
            "tag": "socks-in",
            "listen": host,
            "port": int(socks_port),
            "protocol": "socks",
            "settings": {"auth": "noauth", "udp": False},
            "sniffing": {"enabled": True, "destOverride": ["http", "tls"]},
        },
        {
            "tag": "http-in",
            "listen": host,
            "port": int(http_port),
            "protocol": "http",
            "settings": {},
        },
    ]


def build_xray_config(config, kind: str, text: str) -> dict[str, Any]:
    proxy = config.proxy
    if kind in {"vless", "vmess", "trojan", "ss"}:
        outbounds = [
            outbound_for_uri(kind, text),
            {"tag": "direct", "protocol": "freedom"},
            {"tag": "block", "protocol": "blackhole"},
        ]
    else:  # a full Xray config: keep its routing/outbounds untouched
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise ValueError("Xray JSON configuration is not valid JSON") from exc
        if not isinstance(data, dict) or not data.get("outbounds"):
            raise ValueError("Xray JSON configuration has no outbounds")
        data.pop("api", None)
        data.pop("stats", None)
        data.pop("policy", None)
        outbounds = data.get("outbounds")
        if not any(item.get("tag") == "proxy" for item in outbounds if isinstance(item, dict)):
            outbounds.insert(0, dict(outbounds[0], tag="proxy"))
        data["outbounds"] = outbounds
    return {
        "log": {"loglevel": "warning"},
        "inbounds": xray_inbounds(proxy.host, int(proxy.socks_port), int(proxy.http_port)),
        "outbounds": outbounds,
    }


def build_singbox_config(config, text: str) -> dict[str, Any]:
    proxy = config.proxy
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError("sing-box JSON configuration is not valid JSON") from exc
    if not isinstance(data, dict) or not data.get("outbounds"):
        raise ValueError("sing-box JSON configuration has no outbounds")
    data["inbounds"] = [
        {
            "type": "socks",
            "tag": "socks-in",
            "listen": proxy.host,
            "listen_port": int(proxy.socks_port),
        },
        {
            "type": "http",
            "tag": "http-in",
            "listen": proxy.host,
            "listen_port": int(proxy.http_port),
        },
    ]
    data.setdefault("log", {"level": "warn", "timestamp": True})
    return data


def parse_mtproto(text: str) -> dict[str, Any]:
    params = _query(text)
    server = (params.get("server") or "").strip()
    secret = (params.get("secret") or "").strip()
    try:
        port = int(params.get("port") or 0)
    except ValueError:
        port = 0
    if not server or not secret or not port:
        raise ValueError("tg://proxy link is missing server, port or secret")
    return {"server": server, "port": port, "secret": secret}


def import_tunnel_config(config, source: str, *, kind_hint: str = "") -> dict[str, Any]:
    """Detect, validate and store the owner's tunnel configuration.

    The returned dict never contains the configuration itself, only the file
    names, the detected kind and the local listener address.
    """
    text = store.load_source(source)
    if not text:
        return {"ok": False, "error": "empty configuration (give a file path or the link)"}
    kind = (kind_hint or "").strip().lower() or store.detect_kind(text)
    if kind not in store.KINDS:
        return {
            "ok": False,
            "error": (
                "unrecognised configuration; supported: vless://, vmess://, "
                "trojan://, ss://, tg://proxy, Xray JSON, sing-box JSON"
            ),
        }

    folder = store.ensure_store_dir(store.proxy_store_dir(config))
    store.write_secret_file(folder / store.SOURCE_NAME, text)
    generated = ""
    core = ""

    if kind == "mtproto":
        endpoint = parse_mtproto(text)
        store.write_secret_file(
            folder / store.MTPROTO_NAME,
            json.dumps(endpoint, ensure_ascii=False),
        )
        core = "mtproto"
    elif kind == "sing-box-json":
        payload = build_singbox_config(config, text)
        store.write_secret_file(
            folder / store.SINGBOX_NAME,
            json.dumps(payload, ensure_ascii=False, indent=2),
        )
        generated = store.SINGBOX_NAME
        core = "sing-box"
    else:
        payload = build_xray_config(config, kind, text)
        store.write_secret_file(
            folder / store.XRAY_NAME,
            json.dumps(payload, ensure_ascii=False, indent=2),
        )
        generated = store.XRAY_NAME
        core = "xray"

    store.write_meta(
        config,
        {
            "kind": kind,
            "core": core,
            "socks_port": config.proxy.socks_port,
            "http_port": config.proxy.http_port,
        },
    )
    log.info("tunnel configuration imported as %s (core=%s)", kind, core)
    return {
        "ok": True,
        "kind": kind,
        "core": core,
        "generated": generated,
        "listener": f"{config.proxy.host}:{config.proxy.socks_port} "
                    f"(socks5) / {config.proxy.host}:{config.proxy.http_port} (http)",
        "note": (
            "use a SOCKS5 or HTTP listener for the Bot API; "
            "tg://proxy (MTProto) is only used by the personal account"
            if kind == "mtproto"
            else "point proxy.type in config/settings.toml at the listener you use"
        ),
    }
