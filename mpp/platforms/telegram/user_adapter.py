"""Personal-account (kind="user") Telegram sender.

Used for destinations whose account is a personal account: the virtual number
joined the group, so a real forward works even when the group forbids bots or
the bot was never added.

The adapter keeps the project's safety rules:
  * it is only enabled when api_id/api_hash and an authorized session exist;
  * it never prints the phone, code or session contents;
  * it honours FloodWait exactly (returns retry_after to the queue);
  * a real forward is only attempted when a numeric source message id and a
    resolvable source entity exist (otherwise the caller parks the delivery).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...core.error_policy import telegram_error
from ...core.platforms_result import PublishResult
from ..base import BaseAdapter, PreflightResult
from ..proxy import ProxyUnavailable, listener_ready

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..core.delivery_manager import SendRequest

log = logging.getLogger(__name__)


def _flood_seconds(exc: BaseException) -> int | None:
    seconds = getattr(exc, "seconds", None)
    return int(seconds) if seconds else None


def _send_blocked(rights) -> bool:
    """True when a *banned* rights object forbids sending messages.

    Telethon uses the same field name on ChatBannedRights and
    ChannelBannedRights, where ``send_messages=True`` means "banned from
    sending" (the opposite of the Bot API's permission flag).
    """
    return bool(rights is not None and getattr(rights, "send_messages", False))


def _not_participant(exc: BaseException) -> bool:
    name = type(exc).__name__
    return any(
        marker in name
        for marker in (
            "UserNotParticipant",
            "ChannelPrivate",
            "ChannelInvalid",
            "UserBannedInChannel",
        )
    )


def _entity_kind(entity) -> str:
    """'channel' | 'group' | 'supergroup' | 'unknown' for a Telethon entity."""
    name = type(entity).__name__
    if name == "Channel":
        if getattr(entity, "megagroup", False):
            return "supergroup"
        # broadcast=True, or a channel that is neither broadcast nor megagroup
        # (a gigagroup): posting there always needs an admin right.
        return "channel"
    if name in {"Chat", "ChatForbidden"}:
        return "group"
    return "unknown"


class TelegramUserAdapter(BaseAdapter):
    """Send/forward through the logged-in personal account (Telethon)."""

    platform = "telegram"
    supports_forward = True

    def __init__(self, config, *, enabled: bool = True) -> None:
        super().__init__(bool(enabled))
        self.config = config
        self._me: dict[str, Any] | None = None
        proxy_cfg = getattr(config, "proxy", None)
        self.proxy_required = bool(
            proxy_cfg is not None and proxy_cfg.enabled and proxy_cfg.required
        )
        self._proxy_host = getattr(proxy_cfg, "host", "127.0.0.1")
        self._proxy_port = getattr(proxy_cfg, "socks_port", 10808)

    # ------------------------------------------------------------------ wire

    def wire_ready(self) -> bool:
        """False = fail closed (tunnel listener unreachable); never direct."""
        if not self.enabled:
            return False
        return not (
            self.proxy_required
            and not listener_ready(self._proxy_host, self._proxy_port)
        )

    def _session(self) -> Path:
        from ..telegram_session import session_file

        return session_file(self.config)

    def _client(self):
        from ..telegram_session import _client  # one shared, proxy-aware builder

        return _client(self.config)

    # -------------------------------------------------------------- lifecycle

    async def _with_client(self, action):
        client = self._client()
        await client.connect()
        try:
            if not await client.is_user_authorized():
                raise RuntimeError("the personal session is not authorized")
            return await action(client)
        finally:
            await client.disconnect()

    def _run(self, action):
        return self._with_client(action)

    # ------------------------------------------------------------- base hooks

    async def preflight(self, destination_external_id: str, operation_type: str,
                        has_caption: bool = False) -> PreflightResult:
        if not self.enabled:
            return PreflightResult(
                False, "FEATURE_DISABLED",
                "the personal Telegram session is not logged in (run: mpp auth login)",
            )
        if operation_type == "story":
            return PreflightResult(
                False, "STORY_NOT_SUPPORTED", "stories are not sent by this adapter"
            )
        if not self.wire_ready():
            return PreflightResult(
                False, "TUNNEL_DOWN",
                "the local tunnel listener is not reachable; no direct connection is made",
            )
        return PreflightResult(True)

    async def check_permission(self, destination_external_id: str) -> str:
        """Rights to post here, honouring the channel vs group difference.

        In a broadcast *channel* only the owner or an administrator with the
        ``post_messages`` right may publish; plain membership is never enough.
        In a *group* / *supergroup* ordinary membership is sufficient, so an
        admin role is NOT required (only a chat-wide ban on sending or a
        per-member restriction blocks it).
        """
        if not self.enabled or not self.wire_ready():
            return "unknown"

        async def action(client) -> str:
            entity = await client.get_entity(destination_external_id)
            kind = _entity_kind(entity)
            if kind == "unknown":
                return "unknown"
            group_muted = _send_blocked(getattr(entity, "default_banned_rights", None))
            if kind == "group":
                # A basic group has no participant record to query: if the entity
                # resolves, the account is a member, and membership is enough.
                return "denied" if group_muted else "permitted"

            try:
                from telethon.tl.functions.channels import GetParticipantRequest

                result = await client(GetParticipantRequest(entity, "me"))
            except Exception as exc:
                if _not_participant(exc):
                    return "denied"
                raise

            participant = getattr(result, "participant", None)
            if participant is None:
                return "unknown"
            if _send_blocked(getattr(participant, "banned_rights", None)):
                return "denied"

            rights = getattr(participant, "admin_rights", None)
            is_owner = "Creator" in type(participant).__name__

            if kind == "channel":
                if is_owner:
                    return "permitted"
                if rights is None or not getattr(rights, "post_messages", False):
                    return "denied"
                return "permitted"

            # supergroup: a plain member may post; admin rights are optional.
            if is_owner or rights is not None:
                return "permitted"
            return "denied" if group_muted else "permitted"

        try:
            return await self._run(action)
        except Exception as exc:  # noqa: BLE001 - fail closed
            if "not authorized" in str(exc):
                return "denied"
            return "unknown"

    async def check_source_access(self, source_external_id: str) -> tuple[str, str]:
        if not self.enabled or not self.wire_ready():
            return "unknown", "personal session or tunnel is not ready"

        async def action(client) -> tuple[str, str]:
            try:
                entity = await client.get_entity(source_external_id)
            except Exception as exc:  # noqa: BLE001
                return "denied", f"{type(exc).__name__}: source is not resolvable"
            try:
                from telethon.tl.functions.channels import GetParticipantRequest

                await client(GetParticipantRequest(entity, "me"))
                return "permitted", ""
            except Exception:  # noqa: BLE001 - Telethon's participant error varies
                # Not a participant: the account can only read a public channel.
                if getattr(entity, "username", ""):
                    return "permitted", "public source"
                return "denied", "the personal account is not a member of the source"

        try:
            return await self._run(action)
        except Exception as exc:  # noqa: BLE001
            return "unknown", type(exc).__name__

    # ---------------------------------------------------------------- sending

    def _error_result(self, exc: BaseException) -> PublishResult:
        wait = _flood_seconds(exc)
        if wait:
            return PublishResult(
                status="failed",
                error_code="FLOOD_WAIT",
                error_text=f"Telegram FloodWait: {wait}s",
                retry_after=wait,
            )
        name = type(exc).__name__
        code = name.upper()
        if "PERMISSION" in code or "FORBIDDEN" in code or "CHATWRITE" in code:
            return PublishResult(
                status="needs_manager_review",
                error_code="PERMISSION_DENIED",
                error_text=f"{name}: {exc}",
            )
        if "CHANNELPRIVATE" in code or "CHANNELINVALID" in code:
            return PublishResult(
                status="needs_manager_review",
                error_code="BOT_NOT_MEMBER",
                error_text=f"{name}: the account is not a member of this chat",
            )
        generic, status = telegram_error(None, name)
        return PublishResult(status=status, error_code=generic, error_text=f"{name}: {exc}")

    async def forward(self, request: SendRequest) -> PublishResult:
        if not request.source_ref or not request.source_message_ids:
            return PublishResult(
                status="needs_manager_review",
                error_code="FORWARD_SOURCE_MISSING",
                error_text="source channel/message id is required for forwarding",
            )
        ids = [int(value) for value in request.source_message_ids]

        async def action(client):
            from_chat = request.source_ref
            if str(from_chat).lstrip("-").isdigit():
                from_chat = int(from_chat)
            if len(ids) > 1:
                return await client.forward_messages(
                    request.destination_external_id, ids, from_chat
                )
            return await client.forward_messages(
                request.destination_external_id, ids[0], from_chat
            )

        try:
            result = await self._run(action)
        except ProxyUnavailable:
            return PublishResult(
                status="failed", error_code="TUNNEL_DOWN",
                error_text="the local tunnel listener is not reachable",
                retry_after=30,
            )
        except Exception as exc:  # noqa: BLE001 - per-delivery classification
            return self._error_result(exc)

        messages = result if isinstance(result, list) else [result]
        if len(messages) != len(ids):
            return PublishResult(
                status="needs_manager_review",
                error_code="FORWARD_PARTIAL",
                error_text=f"forwarded {len(messages)}/{len(ids)} message(s)",
            )
        remote_id = ",".join(
            str(getattr(item, "id", "") or "") for item in messages
        )
        return PublishResult(status="published", remote_id=remote_id)

    async def send(self, request: SendRequest) -> PublishResult:
        if not request.text.strip() and request.media_path is None and not request.media_paths:
            return PublishResult(
                status="needs_manager_review",
                error_code="EMPTY_MESSAGE",
                error_text="cannot send an empty message",
            )

        async def action(client):
            caption = request.caption or request.text or ""
            paths = request.media_paths or (
                (request.media_path,) if request.media_path is not None else ()
            )
            if len(paths) > 1:
                return await client.send_file(
                    request.destination_external_id,
                    [str(path) for path in paths],
                    caption=caption,
                )
            if len(paths) == 1:
                return await client.send_file(
                    request.destination_external_id, str(paths[0]), caption=caption
                )
            return await client.send_message(
                request.destination_external_id, request.text
            )

        try:
            message = await self._run(action)
        except ProxyUnavailable:
            return PublishResult(
                status="failed", error_code="TUNNEL_DOWN",
                error_text="the local tunnel listener is not reachable",
                retry_after=30,
            )
        except Exception as exc:  # noqa: BLE001 - per-delivery classification
            return self._error_result(exc)
        return PublishResult(
            status="published", remote_id=str(getattr(message, "id", "") or "")
        )


def build_user_adapter(config):
    """Adapter only when a session can actually be authorized (else None)."""
    from ..telegram_session import is_configured, session_file

    if not is_configured(config) or not session_file(config).exists():
        return None
    return TelegramUserAdapter(config)


async def describe_account(config) -> dict[str, Any]:
    """Read-only getMe of the personal account (no phone, no session bytes)."""
    from ..telegram_session import _client, is_configured

    if not is_configured(config):
        raise RuntimeError("api_id/api_hash are not configured")
    client = _client(config)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise RuntimeError("the stored session is not authorized")
        me = await client.get_me()
        return {
            "id": int(getattr(me, "id", 0) or 0),
            "name": " ".join(
                part
                for part in (getattr(me, "first_name", ""), getattr(me, "last_name", ""))
                if part
            ).strip(),
            "username": str(getattr(me, "username", "") or ""),
        }
    finally:
        await client.disconnect()


__all__ = ["TelegramUserAdapter", "build_user_adapter", "describe_account"]
