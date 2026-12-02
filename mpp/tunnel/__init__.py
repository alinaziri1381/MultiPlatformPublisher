"""Local tunnel client integration (Xray / sing-box / MTProto).

The project never runs a remote server, a subscription or a V2Ray panel. It
connects to a loopback listener that the owner's own tunnel client exposes, or
runs the owner-supplied core binary as a child process.

Secret handling: the imported configuration is written once to
``config/proxy/`` (owner-only, git-ignored) and is never logged, printed or
echoed by any command. Only the detected type, the local listener address and
the core state are reported.
"""

from __future__ import annotations

from .core import TunnelManager, tunnel_status
from .importer import import_tunnel_config
from .store import detect_kind, mtproto_endpoint, proxy_store_dir

__all__ = [
    "TunnelManager",
    "tunnel_status",
    "import_tunnel_config",
    "detect_kind",
    "mtproto_endpoint",
    "proxy_store_dir",
]
