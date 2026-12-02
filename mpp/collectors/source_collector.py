from __future__ import annotations

import json
import logging
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from ..core.content_engine import IncomingMessage
from ..core.queue_manager import QueueManager
from ..core.routing_engine import RoutingEngine
from ..database.clock import utcnow
from ..database.models import Source, TelegramUpdate
from .links import LinkCollector

log = logging.getLogger(__name__)

# The only publication trigger. It may appear anywhere in the text or caption.
PHONE_EMOJI = "\U0001F4DE"


@dataclass(frozen=True)
class PipelineResult:
    message_id: int
    created: bool
    job_id: int | None
    delivery_ids: tuple[int, ...]
    link_ids: tuple[int, ...]


def ingest_and_enqueue(
    *,
    content,
    links: LinkCollector | None,
    routing: RoutingEngine,
    queue: QueueManager,
    incoming: IncomingMessage,
    run_id: int | None = None,
    priority: int = 0,
) -> PipelineResult:
    """Idempotent end-to-end ingest -> link catalog -> route -> enqueue."""
    ingested = content.ingest(incoming)
    if not ingested.created:
        return PipelineResult(
            message_id=ingested.message_id,
            created=False,
            job_id=None,
            delivery_ids=(),
            link_ids=(),
        )

    discovered_links: list[int] = []
    if links is not None and incoming.text:
        discovered_links = links.ingest_message(ingested.message_id, incoming.text)

    routes = routing.routes_for(ingested.message_id)
    if not routes:
        return PipelineResult(
            message_id=ingested.message_id,
            created=True,
            job_id=None,
            delivery_ids=(),
            link_ids=tuple(discovered_links),
        )

    enqueued = queue.enqueue(
        ingested.message_id, routes, priority=priority, run_id=run_id
    )
    return PipelineResult(
        message_id=ingested.message_id,
        created=True,
        job_id=enqueued.job_id,
        delivery_ids=enqueued.delivery_ids,
        link_ids=tuple(discovered_links),
    )


def group_raw_messages(raw_messages: list[dict]) -> list[dict]:
    """Combine Telegram album parts that share a `grouped_id`/media group.

    Kept platform-neutral and offline-testable; the Bot API collector groups
    durable update rows by `media_group_id` before calling this pipeline.
    The first non-empty caption is preserved byte-for-byte.
    """
    grouped: OrderedDict[str, dict] = OrderedDict()
    standalone_index = 0
    for item in sorted(raw_messages, key=lambda r: int(r.get("id", 0))):
        group_id = item.get("grouped_id")
        if group_id is None:
            standalone_index += 1
            key = f"single:{item.get('id', standalone_index)}"
        else:
            key = f"album:{group_id}"

        if key not in grouped:
            grouped[key] = {
                "id": str(item["id"]),
                "date": item.get("date") or utcnow(),
                "text": item.get("text") or "",
                "media": list(item.get("media") or []),
                "raw": {"ids": [item["id"]], "grouped_id": group_id},
            }
        else:
            entry = grouped[key]
            if not entry["text"] and item.get("text"):
                entry["text"] = item["text"]
            entry["media"].extend(item.get("media") or [])
            entry["raw"]["ids"].append(item["id"])
            entry["id"] = str(max(int(entry["id"]), int(item["id"])))
    return list(grouped.values())


def _post_text(post: dict[str, Any]) -> str:
    """Original text/caption exactly as Telegram delivered it (phone filter)."""
    return str(post.get("text") or post.get("caption") or "")


def _post_date(post: dict[str, Any]) -> datetime:
    stamp = post.get("date")
    try:
        return datetime.fromtimestamp(int(stamp), tz=timezone.utc).replace(tzinfo=None)
    except (TypeError, ValueError, OSError):
        return utcnow()


def _source_variants(chat: dict[str, Any]) -> set[str]:
    chat_id = str(chat.get("id") or "").strip()
    username = str(chat.get("username") or "").strip().lstrip("@")
    variants = {chat_id, f"@{username}" if username else "", username}
    # Telegram's -100 prefix is an API detail; accept the bare channel id too.
    if chat_id.startswith("-100"):
        variants.add(chat_id[4:])
    return {value.lower() for value in variants if value}


class TelegramBotCollector:
    """Collector for channel posts delivered to the manager bot.

    The bot must be an administrator of the source channel. Telegram stores
    channel posts as `channel_post` updates for up to 24 hours, so the poller
    persists every update before confirming its offset. Only posts containing
    the phone emoji (text or caption) are enqueued; all other posts are kept as
    an audited `ignored` row.

    Albums arrive as several updates sharing `media_group_id`. They are grouped
    from the durable table after a short debounce, then forwarded as one unit
    with all original message ids so Telegram keeps the album layout.
    """

    def __init__(self, app, debounce_seconds: float | None = None) -> None:
        self.app = app
        self.debounce_seconds = float(
            debounce_seconds
            if debounce_seconds is not None
            else getattr(app.config.telegram, "album_debounce_seconds", 2.0)
        )

    # ------------------------------------------------------------- ingestion

    def record_update(self, update: dict[str, Any]) -> bool:
        """Persist one channel_post update. Returns True when newly stored."""
        post = update.get("channel_post")
        if not isinstance(post, dict):
            return False
        try:
            update_id = int(update["update_id"])
            message_id = int(post["message_id"])
            chat = post.get("chat") or {}
            chat_id = str(chat.get("id") or "")
        except (KeyError, TypeError, ValueError):
            log.warning("discarding malformed channel_post update")
            return False
        if not chat_id:
            return False

        with self.app.db.session() as session:
            existing = (
                session.query(TelegramUpdate)
                .filter(TelegramUpdate.update_id == update_id)
                .first()
            )
            if existing is not None:
                return False
            source = self._match_source(session, chat)
            row = TelegramUpdate(
                update_id=update_id,
                chat_id=chat_id,
                message_id=str(message_id),
                media_group_id=post.get("media_group_id"),
                source_id=source.id if source is not None else None,
                text=str(post.get("text") or ""),
                caption=str(post.get("caption") or ""),
                message_date=_post_date(post),
                raw_json=json.dumps(update, ensure_ascii=False, default=str),
                status="pending",
                reason="" if source is not None else "UNKNOWN_SOURCE",
                received_at=utcnow(),
            )
            session.add(row)
            session.commit()
        self.app.metrics.incr("bot_channel_posts_received")
        log.info(
            "channel_post stored: update=%s chat=%s message=%s album=%s source=%s",
            update_id, chat_id, message_id, post.get("media_group_id") or "—",
            source.id if source is not None else "unmatched",
        )
        return True

    def _match_source(self, session, chat: dict[str, Any]) -> Source | None:
        variants = _source_variants(chat)
        if not variants:
            return None
        rows = (
            session.query(Source)
            .filter(Source.platform == "telegram")
            .all()
        )
        for source in rows:
            candidate = source.external_id.strip().lower()
            if candidate.startswith("https://t.me/"):
                candidate = candidate[len("https://t.me/"):]
            elif candidate.startswith("t.me/"):
                candidate = candidate[len("t.me/"):]
            candidate = candidate.lstrip("@")
            if candidate and candidate in {v.lstrip("@") for v in variants}:
                return source
        return None

    # -------------------------------------------------------------- process

    def process_pending(self, *, force: bool = False, limit: int = 100) -> int:
        """Group, filter and enqueue durable pending updates.

        `force=True` is used by tests and at shutdown; normal polling waits for
        the album debounce so all parts of a media group arrive first.
        """
        cutoff = utcnow() - timedelta(seconds=self.debounce_seconds)
        with self.app.db.session() as session:
            query = session.query(TelegramUpdate).filter(
                TelegramUpdate.status == "pending"
            )
            if not force:
                query = query.filter(TelegramUpdate.received_at <= cutoff)
            rows = query.order_by(TelegramUpdate.id.asc()).limit(limit).all()
            groups: OrderedDict[tuple[int | None, str], list[TelegramUpdate]] = OrderedDict()
            for row in rows:
                key = (
                    row.source_id,
                    f"album:{row.media_group_id}" if row.media_group_id else f"single:{row.id}",
                )
                groups.setdefault(key, []).append(row)
            snapshot = [
                (
                    key,
                    [
                        {
                            "id": row.id,
                            "source_id": row.source_id,
                            "message_id": row.message_id,
                            "text": row.text,
                            "caption": row.caption,
                            "media_group_id": row.media_group_id,
                            "raw": row.raw_json,
                        }
                        for row in group
                    ],
                )
                for key, group in groups.items()
            ]
            source_ids = {key[0] for key, _parts in snapshot if key[0] is not None}
            sources = {
                source.id: source
                for source in session.query(Source)
                .filter(Source.id.in_(source_ids))
                .all()
            }

            ingested = 0
            for _key, parts in snapshot:
                source_id = parts[0]["source_id"]
                update_row_ids = [part["id"] for part in parts]
                status, reason = self._enqueue_group(parts, sources.get(source_id))
                for row_id in update_row_ids:
                    row = session.get(TelegramUpdate, row_id)
                    if row is None:
                        continue
                    row.status = status
                    row.reason = reason
                    row.processed_at = utcnow()
                if status == "enqueued":
                    ingested += 1
            session.commit()
        return ingested

    def _enqueue_group(self, parts: list[dict[str, Any]], source: Source | None) -> tuple[str, str]:
        if source is None:
            return "ignored", "UNKNOWN_SOURCE"
        if not source.enabled:
            return "ignored", "SOURCE_DISABLED"
        if source.permission_status != "permitted":
            return "ignored", (
                "SOURCE_DENIED" if source.permission_status == "denied"
                else "SOURCE_NOT_PERMITTED"
            )

        texts = [str(part.get("text") or part.get("caption") or "") for part in parts]
        if not any(PHONE_EMOJI in text for text in texts):
            return "ignored", "NO_PHONE_EMOJI"

        message_ids: list[int] = []
        for part in parts:
            try:
                message_ids.append(int(part["message_id"]))
            except (TypeError, ValueError):
                continue
        if not message_ids:
            return "ignored", "INVALID_MESSAGE_ID"
        message_ids = sorted(set(message_ids))
        text = next((value for value in texts if value), "")
        media_group_id = parts[0].get("media_group_id")
        if media_group_id:
            with self.app.db.session() as session:
                already = (
                    session.query(TelegramUpdate.id)
                    .filter(
                        TelegramUpdate.source_id == source.id,
                        TelegramUpdate.media_group_id == media_group_id,
                        TelegramUpdate.status == "enqueued",
                    )
                    .first()
                )
            if already is not None:
                return "duplicate", "ALBUM_PART_ALREADY_ENQUEUED"
        post: dict[str, Any] = {}
        try:
            raw = json.loads(parts[0].get("raw") or "{}")
            post = raw.get("channel_post") or {}
        except (TypeError, ValueError):
            post = {}
        has_protected = bool(post.get("has_protected_content"))

        incoming = IncomingMessage(
            source_id=source.id,
            source_message_id=str(message_ids[-1]),
            date=_post_date(post) if post else utcnow(),
            text=text,
            media=[],
            raw={
                "ids": message_ids,
                "media_group_id": media_group_id,
                "source_chat_id": str((post.get("chat") or {}).get("id") or ""),
                "bot_api": True,
                "has_protected_content": has_protected,
            },
        )
        try:
            result = self.app.ingest_message(incoming)
        except (PermissionError, ValueError) as exc:
            log.warning("source %s rejected update: %s", source.id, exc)
            return "ignored", type(exc).__name__.upper()

        if not result.created:
            return "duplicate", "ALREADY_INGESTED"
        if result.job_id is None:
            # Stored and visible, but deliberately not published: never report
            # it as enqueued (that would look like a successful delivery).
            log.warning(
                "message %s from source %s matched no destination (NO_ROUTE)",
                result.message_id, source.id,
            )
            return "ignored", "NO_ROUTE"
        self.app.metrics.incr("bot_channel_posts_enqueued")
        log.info(
            "phone post enqueued: source=%s ids=%s job=%s deliveries=%s",
            source.id, message_ids, result.job_id, len(result.delivery_ids),
        )
        return "enqueued", "PHONE_EMOJI"

    # ---------------------------------------------------------------- status

    def stats(self) -> dict[str, Any]:
        with self.app.db.session() as session:
            rows = (
                session.query(TelegramUpdate.status)
                .all()
            )
        counts: dict[str, int] = {}
        for (status,) in rows:
            counts[status] = counts.get(status, 0) + 1
        return {
            "updates": counts,
            "pending": counts.get("pending", 0),
            "debounce_seconds": self.debounce_seconds,
            "phone_filter": PHONE_EMOJI,
        }
