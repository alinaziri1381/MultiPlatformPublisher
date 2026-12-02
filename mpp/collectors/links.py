from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from ..database.clock import utcnow
from ..database.models import Link, LinkMembership

log = logging.getLogger(__name__)

_LINK_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/([A-Za-z0-9_+/=-]+)",
    re.IGNORECASE,
)


def normalize_link(raw: str) -> str | None:
    """Normalize a Telegram link. Case is preserved for +hash / joinchat tokens."""
    cleaned = raw.strip().rstrip(".,;:!?)]}>\"'")
    match = _LINK_RE.search(cleaned)
    if not match:
        return None
    path = match.group(1)

    if path.startswith("+"):
        token = path[1:]
        return f"https://t.me/+{token}" if token else None

    if path.lower().startswith("joinchat/"):
        token = path[len("joinchat/"):]
        return f"https://t.me/joinchat/{token}" if token else None

    username = path.split("/")[0].lower()
    if not username:
        return None
    return f"https://t.me/{username}"


def extract_links(text: str) -> list[str]:
    found: list[str] = []
    for match in _LINK_RE.finditer(text or ""):
        normalized = normalize_link(match.group(0))
        if normalized and normalized not in found:
            found.append(normalized)
    return found


@dataclass(frozen=True)
class LinkInfo:
    id: int
    url: str
    status: str
    joined_by_system: bool


class LinkCollector:
    """Catalogs links found in messages. It never joins anything.

    Auto-join is out of scope: joining communities the user does not own is a
    platform-ToS violation. The manager joins manually and records the result.
    """

    def __init__(self, db) -> None:
        self.db = db

    def ingest_message(self, message_id: int, text: str) -> list[int]:
        links = extract_links(text)
        if not links:
            return []
        ids: list[int] = []
        with self.db.session() as session:
            for url in links:
                link = session.query(Link).filter(Link.normalized_url == url).first()
                if link is None:
                    link = Link(
                        normalized_url=url,
                        first_seen_message_id=message_id,
                        status="discovered",
                    )
                    session.add(link)
                    session.flush()
                ids.append(link.id)
            session.commit()
        return ids

    def approve(self, link_id: int, actor: str = "manager") -> bool:
        return self._set_status(link_id, "approved_manual", actor)

    def reject(self, link_id: int, actor: str = "manager") -> bool:
        return self._set_status(link_id, "rejected", actor)

    def _set_status(self, link_id: int, status: str, actor: str) -> bool:
        with self.db.session() as session:
            link = session.get(Link, link_id)
            if link is None:
                return False
            link.status = status
            link.updated_at = utcnow()
            session.commit()
        return True

    def record_manual_join(self, link_id: int, account_id: int) -> bool:
        """Record that the manager joined manually. joined_by_system stays False."""
        with self.db.session() as session:
            link = session.get(Link, link_id)
            if link is None:
                return False
            membership = (
                session.query(LinkMembership)
                .filter(LinkMembership.link_id == link_id, LinkMembership.account_id == account_id)
                .first()
            )
            if membership is None:
                membership = LinkMembership(link_id=link_id, account_id=account_id)
                session.add(membership)
            membership.status = "joined_manually"
            membership.joined_at = utcnow()
            link.status = "joined_manually"
            link.updated_at = utcnow()
            session.commit()
        return True

    def list_pending(self, limit: int = 50) -> list[LinkInfo]:
        with self.db.session() as session:
            rows = (
                session.query(Link)
                .filter(Link.status == "discovered")
                .order_by(Link.id)
                .limit(limit)
                .all()
            )
            return [LinkInfo(r.id, r.normalized_url, r.status, r.joined_by_system) for r in rows]
