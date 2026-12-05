"""Every share-link transport keeps its own settings after the xhttp refactor.

The importer turns one URI into an Xray outbound. A missing transport block is
not a cosmetic bug: the core connects with an empty route and the server drops
the session, which the app can only report as "telegram unreachable". These
cases pin the output of each transport, so simplifying one branch can never
silently break another.
"""

from __future__ import annotations

import base64
import json

import pytest

from mpp.tunnel.importer import outbound_for_uri

UUID = "11111111-2222-3333-4444-555555555555"


def vless(query: str) -> str:
    return f"vless://{UUID}@wing.example.net:443?{query}"


def stream_of(uri: str, kind: str = "vless") -> dict:
    return outbound_for_uri(kind, uri)["streamSettings"]


def test_plain_vless_stays_tcp_without_security() -> None:
    assert stream_of(vless("encryption=none")) == {"network": "tcp", "security": "none"}


def test_vless_tls_keeps_sni_alpn_and_insecure_flag() -> None:
    stream = stream_of(vless("security=tls&sni=example.org&alpn=h2,http/1.1&allowInsecure=1"))
    assert stream["network"] == "tcp"
    assert stream["security"] == "tls"
    assert stream["tlsSettings"] == {
        "serverName": "example.org",
        "allowInsecure": True,
        "alpn": ["h2", "http/1.1"],
    }


def test_vless_reality_keeps_its_key_material() -> None:
    stream = stream_of(
        vless("security=reality&sni=example.org&pbk=PUBKEY&sid=ab12&spx=%2Fprobe&fp=firefox")
    )
    assert stream["security"] == "reality"
    assert stream["realitySettings"] == {
        "serverName": "example.org",
        "fingerprint": "firefox",
        "publicKey": "PUBKEY",
        "shortId": "ab12",
        "spiderX": "/probe",
    }


def test_ws_keeps_path_and_host_header() -> None:
    stream = stream_of(vless("security=tls&type=ws&host=cdn.example.net&path=%2Fws"))
    assert stream["network"] == "ws"
    assert stream["wsSettings"] == {
        "path": "/ws",
        "headers": {"Host": "cdn.example.net"},
    }


def test_ws_falls_back_to_the_link_address_for_host() -> None:
    stream = stream_of(vless("type=ws&path=%2Fws"))
    assert stream["wsSettings"]["headers"] == {"Host": "wing.example.net"}


def test_grpc_keeps_the_service_name() -> None:
    stream = stream_of(vless("type=grpc&serviceName=svc&path=ignored"))
    assert stream["network"] == "grpc"
    assert stream["grpcSettings"] == {"serviceName": "svc"}


def test_h2_maps_to_the_http_transport() -> None:
    stream = stream_of(vless("security=tls&type=h2&host=cdn.example.net&path=%2Fh2"))
    assert stream["network"] == "http"
    assert stream["httpSettings"] == {"path": "/h2", "host": ["cdn.example.net"]}


def test_xhttp_keeps_path_host_and_mode() -> None:
    stream = stream_of(
        vless("security=tls&type=xhttp&host=wing.example.net&path=%2Fballislife&mode=stream-one")
    )
    assert stream["network"] == "xhttp"
    assert stream["xhttpSettings"] == {
        "path": "/ballislife",
        "host": "wing.example.net",
        "mode": "stream-one",
    }


def test_xhttp_extra_json_is_merged() -> None:
    extra = json.dumps({"scMaxEachPostBytes": 1000000})
    encoded = extra.replace("{", "%7B").replace("}", "%7D").replace('"', "%22")
    stream = stream_of(vless(f"type=xhttp&path=%2Fx&extra={encoded}"))
    assert stream["xhttpSettings"]["scMaxEachPostBytes"] == 1000000
    assert stream["xhttpSettings"]["path"] == "/x"


def test_xhttp_extra_that_is_not_a_dict_is_ignored() -> None:
    stream = stream_of(vless("type=xhttp&path=%2Fx&extra=%5B1%2C2%5D"))
    assert stream["xhttpSettings"] == {"path": "/x", "host": "wing.example.net"}


@pytest.mark.parametrize("query", ["type=xhttp&extra=%7Bbroken", "type=xhttp&extra="])
def test_broken_xhttp_extra_still_yields_a_usable_stream(query: str) -> None:
    stream = stream_of(vless(query))
    assert stream["xhttpSettings"]["path"] == "/"
    assert stream["xhttpSettings"]["host"] == "wing.example.net"


def test_trojan_defaults_to_tls() -> None:
    stream = stream_of("trojan://secret@example.org:8443?sni=example.org#t", kind="trojan")
    assert stream["security"] == "tls"
    assert stream["tlsSettings"]["serverName"] == "example.org"


def test_shadowsocks_has_no_transport_layer() -> None:
    stream = stream_of("ss://YWVzLTI1Ni1nY206cGFzcw@example.org:8388#s", kind="ss")
    assert stream == {"network": "tcp", "security": "none"}


def test_vmess_websocket_is_carried_through_its_json_body() -> None:
    body = {
        "add": "example.net",
        "port": "443",
        "id": UUID,
        "net": "ws",
        "tls": "tls",
        "host": "cdn.example.net",
        "path": "/vm",
    }
    uri = "vmess://" + base64.urlsafe_b64encode(json.dumps(body).encode()).decode()
    stream = stream_of(uri, kind="vmess")
    assert stream["network"] == "ws"
    assert stream["wsSettings"]["path"] == "/vm"
    assert stream["wsSettings"]["headers"] == {"Host": "cdn.example.net"}
