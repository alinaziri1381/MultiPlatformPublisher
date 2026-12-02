"""Isolated live acceptance test for the Telegram Bot API path.

This command exists for one narrow job: prove that the real wire works against
a dedicated test channel/group before the owner trusts the forwarder with
customer groups. It never touches the queue, the scheduler or the routing
tables, and it refuses any target that is already a source or destination.

Safety model
------------
* ``[canary] enabled = true`` and two exact ids are required.
* ``--confirm-live`` is required for any network call.
* A target that matches *any* row in ``sources`` or ``destinations`` is refused,
  even if the owner typed it by mistake.
* The channel and group must differ.
* No automatic FloodWait trigger is attempted; the adapter's 429 classifier is
  exercised with a synthetic error instead.
"""

from __future__ import annotations

import contextlib
import struct
import tempfile
import time
import zlib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .core.delivery_manager import SendRequest
from .database.models import Destination, Source
from .platforms.proxy import redact_proxy_url
from .platforms.telegram_bot import TelegramAPIError

if TYPE_CHECKING:
    from .app import App
    from .config import AppConfig


class CanaryError(RuntimeError):
    """The canary cannot run safely (configuration or target guard)."""


@dataclass
class CanaryCheck:
    name: str
    status: str
    detail: str = ""
    latency_ms: int = 0
    data: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "detail": self.detail,
            "latency_ms": self.latency_ms,
            "data": self.data,
        }


def _norm(value: str) -> str:
    return str(value or "").strip().lower()


def validate_targets(
    config: AppConfig, db, channel_id: str, group_id: str
) -> tuple[str, str]:
    """Return the normalized targets or raise before any network call."""
    canary = config.canary
    channel = str(channel_id or canary.channel_id or "").strip()
    group = str(group_id or canary.group_id or "").strip()

    if not canary.enabled:
        raise CanaryError(
            "canary is disabled; set [canary] enabled = true with dedicated test ids"
        )
    if not channel or not group:
        raise CanaryError("both a test channel and a test group are required")
    if _norm(channel) == _norm(group):
        raise CanaryError("the test channel and test group must be different chats")
    if _norm(channel) != _norm(canary.channel_id) or _norm(group) != _norm(canary.group_id):
        raise CanaryError(
            "targets must exactly match [canary] channel_id and group_id; "
            "command-line overrides are not allowed"
        )

    wanted = {_norm(channel), _norm(group)}
    with db.session() as session:
        source_ids = {_norm(row.external_id) for row in session.query(Source).all()}
        destination_ids = {
            _norm(row.external_id) for row in session.query(Destination).all()
        }
    conflicts = sorted(wanted & (source_ids | destination_ids))
    if conflicts:
        raise CanaryError(
            "refusing live canary: target is a real source/destination: "
            + ", ".join(conflicts)
        )
    return channel, group


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    body = kind + payload
    return struct.pack("!I", len(payload)) + body + struct.pack(
        "!I", zlib.crc32(body) & 0xFFFFFFFF
    )


def _tiny_png(width: int = 32, height: int = 32) -> bytes:
    """A valid solid PNG without Pillow, so the canary has no extra dependency."""
    raw = b"".join(b"\x00" + b"\x20\x80\xe0" * width for _ in range(height))
    header = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(raw, 9))
        + _png_chunk(b"IEND", b"")
    )


class CanaryRunner:
    """Run the live scenarios without enqueueing or publishing customer content."""

    def __init__(
        self,
        app: App,
        *,
        channel_id: str = "",
        group_id: str = "",
    ) -> None:
        self.app = app
        self.channel_id = channel_id
        self.group_id = group_id
        self.checks: list[CanaryCheck] = []

    def plan(self) -> dict[str, Any]:
        canary = self.app.config.canary
        configured = bool(canary.channel_id and canary.group_id)
        status = "PASS" if canary.enabled and configured else "BLOCKED"
        detail = (
            "ready: live run needs --confirm-live"
            if status == "PASS"
            else "set [canary] enabled, channel_id and group_id first"
        )
        scenarios = [
            "getMe / proxy / TLS",
            "channel admin access",
            "group posting permission",
            "sendMessage to the test channel",
            "sendMediaGroup (2 images) to the test channel",
            "forwardMessage from the test channel to the test group",
            "429 FloodWait classifier (synthetic, no real trigger)",
        ]
        checks = [CanaryCheck("configuration", status, detail)]
        checks += [
            CanaryCheck(name, "PLAN", "not executed in plan mode")
            for name in scenarios
        ]
        return {
            "mode": "plan",
            "ok": status == "PASS",
            "targets": {
                "channel": canary.channel_id or "(unset)",
                "group": canary.group_id or "(unset)",
            },
            "checks": [check.as_dict() for check in checks],
            "started_at": datetime.now().isoformat(timespec="seconds"),
        }

    async def run(self, *, confirm_live: bool = False) -> dict[str, Any]:
        if not confirm_live:
            return self.plan()

        channel, group = validate_targets(
            self.app.config, self.app.db, self.channel_id, self.group_id
        )
        self.channel_id, self.group_id = channel, group

        adapter = self.app.adapters.get("telegram:bot")
        if adapter is None or not getattr(adapter, "enabled", False):
            raise CanaryError("manager bot is not configured or has no token")

        started = datetime.now().isoformat(timespec="seconds")
        sent: dict[str, str] = {}
        # _timed records a FAIL and returns None when the wire is unavailable;
        # no later scenario can succeed without a working transport.
        me = await self._timed("getMe / proxy / TLS", adapter.get_me)
        if me:
            bot_id = int(me.get("id") or 0)
            self._add(
                "getMe / proxy / TLS", "PASS",
                f"connected as @{me.get('username') or bot_id}",
                {
                    "bot_id": bot_id,
                    "username": me.get("username") or "",
                    "api_base": adapter.api_base,
                    "proxy_configured": bool(adapter.proxy_url),
                    "proxy": redact_proxy_url(adapter.proxy_url),
                    "wire_ready": bool(adapter.wire_ready()),
                },
            )

            channel_verdict, reason = await adapter.check_source_access(channel)
            self._record(
                "channel admin access", channel_verdict == "permitted",
                f"{channel_verdict} {reason}".strip(),
            )

            group_verdict = await adapter.check_permission(group)
            self._record(
                "group posting permission", group_verdict == "permitted", group_verdict
            )

            text_result = await self._send(
                SendRequest(
                    text="MPP canary — text delivery check",
                    caption="",
                    media_path=None,
                    mime_type="",
                    destination_platform="telegram",
                    destination_external_id=channel,
                    operation_type="channel_post",
                )
            )
            if text_result.status == "published" and text_result.remote_id:
                sent["text"] = text_result.remote_id
                self._add(
                    "sendMessage to the test channel", "PASS",
                    f"message_id={text_result.remote_id}",
                    {"message_id": text_result.remote_id},
                )
            else:
                self._add(
                    "sendMessage to the test channel", "FAIL",
                    text_result.error_text or text_result.status,
                    {"error_code": text_result.error_code or ""},
                )

            with tempfile.TemporaryDirectory(prefix="mpp-canary-") as folder:
                paths = []
                for index in range(2):
                    path = Path(folder) / f"canary-{index}.png"
                    path.write_bytes(_tiny_png())
                    paths.append(path)
                album = await self._send(
                    SendRequest(
                        text="",
                        caption="MPP canary — album delivery check",
                        media_path=None,
                        mime_type="",
                        destination_platform="telegram",
                        destination_external_id=channel,
                        operation_type="channel_post",
                        media_paths=tuple(paths),
                        media_mime_types=("image/png", "image/png"),
                    )
                )
            if album.status == "published" and album.remote_id:
                sent["album"] = album.remote_id
                self._add(
                    "sendMediaGroup (2 images) to the test channel", "PASS",
                    f"message_ids={album.remote_id}",
                    {"message_ids": album.remote_id},
                )
            else:
                self._add(
                    "sendMediaGroup (2 images) to the test channel", "FAIL",
                    album.error_text or album.status,
                    {"error_code": album.error_code or ""},
                )

            if "text" in sent:
                forwarded = await self._send(
                    SendRequest(
                        text="",
                        caption="",
                        media_path=None,
                        mime_type="",
                        destination_platform="telegram",
                        destination_external_id=group,
                        operation_type="forward",
                        source_ref=channel,
                        source_message_ids=(int(sent["text"]),),
                    )
                )
                self._record(
                    "forwardMessage from the test channel to the test group",
                    forwarded.status == "published",
                    f"message_id={forwarded.remote_id}"
                    if forwarded.status == "published"
                    else (forwarded.error_text or forwarded.status),
                )
            else:
                self._add(
                    "forwardMessage from the test channel to the test group",
                    "SKIP", "the text message was not published",
                )

            synthetic = adapter._error_result(
                TelegramAPIError(
                    "Too Many Requests: retry after 7", 429, {"retry_after": 7}
                )
            )
            self._record(
                "429 FloodWait classifier (synthetic, no real trigger)",
                synthetic.error_code == "FLOOD_WAIT" and synthetic.retry_after == 7,
                f"code={synthetic.error_code} retry_after={synthetic.retry_after}",
            )
        self._audit(sent, started)
        return self._report(channel, group, started, sent)

    def _report(
        self, channel: str, group: str, started: str, sent: dict[str, str]
    ) -> dict[str, Any]:
        return {
            "mode": "live",
            "ok": bool(self.checks) and all(c.status != "FAIL" for c in self.checks),
            "targets": {"channel": channel, "group": group},
            "sent": sent,
            "checks": [check.as_dict() for check in self.checks],
            "started_at": started,
            "finished_at": datetime.now().isoformat(timespec="seconds"),
        }

    async def _timed(self, name: str, call):
        started = time.perf_counter()
        try:
            result = await call()
        except Exception as exc:  # noqa: BLE001 - report any transport failure
            self._last_latency = int((time.perf_counter() - started) * 1000)
            self._add(name, "FAIL", f"{type(exc).__name__}: {exc}")
            return None
        self._last_latency = int((time.perf_counter() - started) * 1000)
        return result

    async def _send(self, request: SendRequest):
        adapter = self.app.adapters["telegram:bot"]
        started = time.perf_counter()
        try:
            return await adapter.send(request)
        finally:
            self._last_latency = int((time.perf_counter() - started) * 1000)

    def _record(self, name: str, ok: bool, detail: str) -> None:
        self._add(name, "PASS" if ok else "FAIL", detail)

    def _add(
        self, name: str, status: str, detail: str = "", data: dict[str, Any] | None = None
    ) -> None:
        self.checks.append(
            CanaryCheck(
                name=name,
                status=status,
                detail=detail,
                latency_ms=int(getattr(self, "_last_latency", 0)),
                data=data or {},
            )
        )
        self._last_latency = 0

    def _audit(self, sent: dict[str, str], started: str) -> None:
        state = getattr(self.app, "state", None)
        if state is None:
            return
        with contextlib.suppress(Exception):
            state.audit(
                "system", "canary_test", "canary",
                f"{self.channel_id}->{self.group_id}",
                {
                    "ok": bool(self.checks)
                    and all(check.status != "FAIL" for check in self.checks),
                    "checks": [
                        {"name": check.name, "status": check.status}
                        for check in self.checks
                    ],
                    "sent": sent,
                    "started_at": started,
                },
            )


def report_text(report: dict[str, Any]) -> str:
    """Human-readable report; never prints a token or full proxy credentials."""
    lines = [
        f"canary mode: {report.get('mode')}",
        (
            f"targets: channel={report.get('targets', {}).get('channel')} "
            f"group={report.get('targets', {}).get('group')}"
        ),
        "",
    ]
    for check in report.get("checks") or []:
        icon = {"PASS": "✅", "FAIL": "❌", "SKIP": "⏭", "PLAN": "•"}.get(
            check.get("status"), "•"
        )
        lines.append(
            f"{icon} {check.get('name')}: {check.get('status')}"
            + (f" ({check.get('latency_ms')} ms)" if check.get("latency_ms") else "")
        )
        if check.get("detail"):
            lines.append(f"   {check.get('detail')}")
    lines += ["", "result: " + ("PASS" if report.get("ok") else "FAIL")]
    return "\n".join(lines)


__all__ = ["CanaryCheck", "CanaryError", "CanaryRunner", "report_text", "validate_targets"]
