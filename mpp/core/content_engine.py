from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session

from ..database.models import (
    MediaAsset,
    Message,
    MessageMedia,
    Source,
    SourceCheckpoint,
    SourceGap,
)
from ..media.storage import MediaStorage


@dataclass
class IncomingMedia:
    data: bytes
    filename: str = "file.bin"
    mime_type: str = "application/octet-stream"
    width: int = 0
    height: int = 0


@dataclass
class IncomingMessage:
    source_id: int
    source_message_id: str
    date: datetime
    text: str = ""
    media: list[IncomingMedia] = field(default_factory=list)
    raw: dict = field(default_factory=dict)


@dataclass(frozen=True)
class IngestResult:
    message_id: int
    created: bool
    media_count: int


class ContentEngine:
    """Normalizes and stores a message exactly once per (source, external id)."""

    def __init__(self, db, storage: MediaStorage, metrics=None) -> None:
        self.db = db
        self.storage = storage
        self.metrics = metrics

    def ingest(self, incoming: IncomingMessage) -> IngestResult:
        with self.db.session() as session:
            source = session.get(Source, incoming.source_id)
            if source is None:
                raise ValueError(f"source #{incoming.source_id} does not exist")
            if not source.enabled:
                raise PermissionError(f"source #{source.id} is disabled")
            if source.permission_status == "denied":
                raise PermissionError(f"source #{source.id} permission is denied")

            existing = (
                session.query(Message)
                .filter(
                    Message.source_id == incoming.source_id,
                    Message.source_message_id == incoming.source_message_id,
                )
                .first()
            )
            if existing is not None:
                return IngestResult(existing.id, False, existing.media_count)

            message = Message(
                source_id=incoming.source_id,
                source_message_id=incoming.source_message_id,
                date=incoming.date,
                text=incoming.text,
                media_count=len(incoming.media),
                raw_json=json.dumps(incoming.raw, ensure_ascii=False, default=str),
            )
            session.add(message)
            session.flush()

            dedup_hits = 0
            for position, media in enumerate(incoming.media):
                stored = self.storage.put(media.data, media.filename, media.mime_type)
                asset = (
                    session.query(MediaAsset)
                    .filter(MediaAsset.sha256 == stored.sha256)
                    .first()
                )
                if asset is None:
                    asset = MediaAsset(
                        sha256=stored.sha256,
                        size_bytes=stored.size_bytes,
                        mime_type=stored.mime_type,
                        original_name=stored.filename,
                        storage_path=str(stored.path),
                        width=media.width,
                        height=media.height,
                    )
                    session.add(asset)
                    session.flush()
                else:
                    dedup_hits += 1
                session.add(
                    MessageMedia(
                        message_id=message.id,
                        media_asset_id=asset.id,
                        position=position,
                    )
                )

            self._detect_gap(session, incoming)
            self._advance_checkpoint(session, incoming)

            session.commit()
            if self.metrics is not None:
                self.metrics.incr("message_ingested")
                if dedup_hits:
                    self.metrics.incr("media_dedup_hit", float(dedup_hits))
            return IngestResult(message.id, True, len(incoming.media))

    @staticmethod
    def _detect_gap(session: Session, incoming: IncomingMessage) -> None:
        """Record a numeric sequence gap between the checkpoint and this message.

        Only numeric message ids are comparable (Telegram channel ids are
        sequential). Non-numeric mock ids are ignored.
        """
        checkpoint = (
            session.query(SourceCheckpoint)
            .filter(SourceCheckpoint.source_id == incoming.source_id)
            .first()
        )
        if checkpoint is None or not checkpoint.last_message_id:
            return
        try:
            last = int(checkpoint.last_message_id)
            current = int(incoming.source_message_id)
        except (TypeError, ValueError):
            return
        if current <= last + 1:
            return
        gap_size = current - last - 1
        if gap_size <= 0 or gap_size > 1000:
            return
        session.add(
            SourceGap(
                source_id=incoming.source_id,
                after_message_id=str(last),
                before_message_id=str(current),
                gap_size=gap_size,
                status="open",
                note="numeric message-id gap detected during ingest",
            )
        )

    @staticmethod
    def _advance_checkpoint(session: Session, incoming: IncomingMessage) -> None:
        checkpoint = (
            session.query(SourceCheckpoint)
            .filter(SourceCheckpoint.source_id == incoming.source_id)
            .first()
        )
        if checkpoint is None:
            checkpoint = SourceCheckpoint(source_id=incoming.source_id)
            session.add(checkpoint)

        if checkpoint.last_message_date is None or incoming.date >= checkpoint.last_message_date:
            checkpoint.last_message_id = incoming.source_message_id
            checkpoint.last_message_date = incoming.date

    def get_message(self, message_id: int) -> Message | None:
        with self.db.session() as session:
            message = session.get(Message, message_id)
            if message is None:
                return None
            # Touch the relationship while the session is open.
            _ = message.media_assets
            return message
