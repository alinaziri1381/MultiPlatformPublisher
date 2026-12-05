"""An xhttp VLESS link must keep its path/host/mode in the generated config.

Without ``xhttpSettings`` the tunnel core has no route and the server closes
the TLS session, which the app can only report as "telegram unreachable".
"""

from __future__ import annotations

import json

from mpp.tunnel.importer import build_xray_config, outbound_for_uri, xray_inbounds

LINK = (
    "vless://11111111-2222-3333-4444-555555555555@wing.example.net:443"
    "?encryption=none&security=tls&sni=wing.example.net&fp=chrome&alpn=h2"
    "&type=xhttp&host=wing.example.net&path=%2Fballislife&mode=stream-one"
    "#Main%20Server"
)


class _Proxy:
    host = "127.0.0.1"
    socks_port = 10808
    http_port = 10809


class _Config:
    proxy = _Proxy()


def test_xhttp_link_carries_its_route_into_the_core_config() -> None:
    outbound = outbound_for_uri("vless", LINK)
    stream = outbound["streamSettings"]
    assert stream["network"] == "xhttp"
    assert stream["security"] == "tls"
    assert stream["tlsSettings"]["serverName"] == "wing.example.net"
    assert stream["tlsSettings"]["alpn"] == ["h2"]
    assert stream["xhttpSettings"] == {
        "path": "/ballislife",
        "host": "wing.example.net",
        "mode": "stream-one",
    }


def test_built_xray_config_is_valid_json_with_both_inbounds() -> None:
    config = build_xray_config(_Config(), "vless", LINK)
    round_trip = json.loads(json.dumps(config))
    assert [item["tag"] for item in round_trip["inbounds"]] == ["socks-in", "http-in"]
    proxy = next(item for item in round_trip["outbounds"] if item["tag"] == "proxy")
    assert proxy["streamSettings"]["xhttpSettings"]["path"] == "/ballislife"
    assert xray_inbounds("127.0.0.1", 10808, 10809)[0]["port"] == 10808


def test_ws_and_grpc_links_keep_their_own_settings() -> None:
    ws = outbound_for_uri("vless", LINK.replace("type=xhttp", "type=ws").replace("&mode=stream-one", ""))
    assert ws["streamSettings"]["wsSettings"]["path"] == "/ballislife"
    grpc = outbound_for_uri(
        "vless", LINK.replace("type=xhttp", "type=grpc").replace("&mode=stream-one", "&serviceName=svc")
    )
    assert grpc["streamSettings"]["grpcSettings"]["serviceName"] == "svc"


def test_invalid_xhttp_extra_is_ignored_not_fatal() -> None:
    broken = LINK + "&extra=%7Bnot-json"
    settings = outbound_for_uri("vless", broken)["streamSettings"]["xhttpSettings"]
    assert settings["path"] == "/ballislife"
    assert settings["mode"] == "stream-one"
