"""Content moderation before anything reaches Telegram.

The engine runs **before** a message is queued or sent, so a violating post
never costs an API call. It has no AI dependency: the policy is a set of
owner-editable rules in ``moderation_rules`` (keyword / regex / media-name)
plus a media heuristic, so the verdict is explainable and testable.

Uncertain cases never go out silently: the rule's action decides between
``block`` and ``hold_for_review``, and both are recorded. Every decision is
stored in ``moderation_events`` with the content hash (never the content), the
customer's strike counter is incremented, and at the configured threshold the
customer is suspended automatically.
"""

from __future__ import annotations

import hashlib
import mimetypes
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..database.clock import utcnow
from ..database.models import Customer, ModerationEvent, ModerationRule

# Text normalization: Persian/Arabic look-alikes and invisible characters.
_CHAR_MAP = str.maketrans(
    {
        "ي": "ی",
        "ك": "ک",
        "ۀ": "ه",
        "ة": "ه",
        "\u200c": " ",  # ZWNJ
        "\u200d": "",
        "\u200f": "",
        "\u200e": "",
    }
)

HOLD = "hold_for_review"
BLOCK = "block"
ALLOW = "allow"

ACTION_RANK = {ALLOW: 0, HOLD: 1, BLOCK: 2}

# Media that can never be published through this platform by policy.
FORBIDDEN_MIME_PREFIXES = ("application/x-msdownload", "application/x-executable")


def normalize(text: str) -> str:
    return (text or "").translate(_CHAR_MAP).lower()


def content_hash(text: str = "", names: Iterable[str] = ()) -> str:
    digest = hashlib.sha256()
    digest.update(normalize(text).encode("utf-8"))
    for name in sorted(names):
        digest.update(name.lower().encode("utf-8"))
    return digest.hexdigest()


@dataclass
class Verdict:
    classification: str = "clean"
    action: str = ALLOW
    category: str = ""
    rule: str = ""
    confidence: float = 1.0
    reason_fa: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def allowed(self) -> bool:
        return self.action == ALLOW

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "classification": self.classification,
            "action": self.action,
            "category": self.category,
            "rule": self.rule,
            "confidence": self.confidence,
            "reason_fa": self.reason_fa,
            **self.details,
        }


class ModerationEngine:
    def __init__(self, db, state=None, clock=None, *, strike_limit: int = 3) -> None:
        self.db = db
        self.state = state
        self.clock = clock or utcnow
        self.strike_limit = max(1, int(strike_limit))

    # ------------------------------------------------------------------ rules

    def rules(self, *, enabled_only: bool = False) -> list[dict[str, Any]]:
        with self.db.session() as session:
            query = session.query(ModerationRule).order_by(ModerationRule.id)
            if enabled_only:
                query = query.filter(ModerationRule.enabled.is_(True))
            return [
                {
                    "id": int(row.id),
                    "name": row.name,
                    "rule_type": row.rule_type,
                    "pattern": row.pattern,
                    "category": row.category,
                    "severity": row.severity,
                    "action": row.action,
                    "enabled": bool(row.enabled),
                }
                for row in query.all()
            ]

    def add_rule(self, name: str, pattern: str, *, rule_type: str = "keyword",
                 category: str = "prohibited", severity: str = "high",
                 action: str = BLOCK, actor: str = "manager") -> dict[str, Any]:
        name = (name or "").strip() or "قاعدهٔ جدید"
        pattern = (pattern or "").strip()
        if not pattern:
            raise ValueError("الگوی قاعده نمی‌تواند خالی باشد")
        if action not in (BLOCK, HOLD):
            raise ValueError("اقدام قاعده باید block یا hold_for_review باشد")
        if rule_type not in ("keyword", "regex", "media_name", "media_mime"):
            raise ValueError("نوع قاعده پشتیبانی نمی‌شود")
        with self.db.session() as session:
            row = ModerationRule(
                name=name[:128],
                rule_type=rule_type,
                pattern=pattern,
                category=category[:64],
                severity=severity[:16],
                action=action,
                enabled=True,
            )
            session.add(row)
            session.flush()
            rule_id = int(row.id)
            session.commit()
        if self.state is not None:
            self.state.audit(actor, "moderation_rule_added", "moderation_rule", rule_id,
                             {"name": name, "action": action})
        return {"id": rule_id, "name": name, "action": action}

    def toggle_rule(self, rule_id: int, enabled: bool, *, actor: str = "manager") -> bool:
        with self.db.session() as session:
            rule = session.get(ModerationRule, int(rule_id))
            if rule is None:
                return False
            rule.enabled = bool(enabled)
            session.commit()
        if self.state is not None:
            self.state.audit(actor, "moderation_rule_toggled", "moderation_rule", rule_id,
                             {"enabled": bool(enabled)})
        return True

    # --------------------------------------------------------------- inspection

    def inspect(self, *, text: str = "", media: Iterable[Any] = (), customer_id: int | None = None,
                message_id: int | None = None, policy: str = BLOCK) -> dict[str, Any]:
        """Classify one message; never sends anything itself."""
        names: list[str] = []
        mimes: list[str] = []
        for item in media or ():
            if isinstance(item, Path):
                names.append(item.name)
                mimes.append(mimetypes.guess_type(item.name)[0] or "")
            elif isinstance(item, (tuple, list)) and item:
                names.append(str(item[0]))
                mimes.append(str(item[1]) if len(item) > 1 else "")
            elif isinstance(item, dict):
                names.append(str(item.get("path") or item.get("name") or ""))
                mimes.append(str(item.get("mime") or ""))
            elif item:
                names.append(str(item))

        verdict = self._classify(text, names, mimes, policy)
        if not verdict.allowed:
            self._record(verdict, text, names, customer_id, message_id)
        return verdict.to_dict()

    def _classify(self, text: str, names: list[str], mimes: list[str],
                  policy: str) -> Verdict:
        haystack = normalize(text)
        verdict = Verdict()
        bad_mime = next(
            (mime for mime in mimes if mime.startswith(FORBIDDEN_MIME_PREFIXES)), None
        )
        if bad_mime:
            return Verdict(
                classification="prohibited_media",
                action=BLOCK,
                category="prohibited",
                rule="media-mime",
                confidence=1.0,
                reason_fa="فایل اجرایی/نامعتبر برای انتشار مجاز نیست",
            )
        for rule in self.rules(enabled_only=True):
            action = rule["action"]
            matched = False
            kind = rule["rule_type"]
            pattern = rule["pattern"]
            try:
                if kind == "keyword":
                    terms = [term.strip() for term in pattern.split("|") if term.strip()]
                    matched = any(normalize(term) in haystack for term in terms)
                elif kind == "regex":
                    matched = re.search(pattern, text or "", re.IGNORECASE) is not None
                elif kind == "media_name":
                    matched = any(
                        re.search(pattern, name, re.IGNORECASE) for name in names if name
                    )
                elif kind == "media_mime":
                    matched = any(
                        re.search(pattern, mime, re.IGNORECASE) for mime in mimes if mime
                    )
            except re.error:
                # A broken owner regex must not crash a send or block everything.
                continue
            if not matched:
                continue
            if ACTION_RANK[action] > ACTION_RANK[verdict.action]:
                verdict = Verdict(
                    classification=rule["category"],
                    action=action,
                    category=rule["category"],
                    rule=rule["name"],
                    confidence=0.9 if action == HOLD else 1.0,
                    reason_fa=(
                        "محتوای مشکوک برای بازبینی مدیر نگه داشته شد"
                        if action == HOLD
                        else "محتوا به‌دلیل نقض قواعد پلتفرم مسدود شد"
                    ),
                )
        if verdict.action == BLOCK and policy == HOLD:
            # Uncertain classifications may be configured to hold for review
            # instead of blocking, but never to go out silently.
            verdict.action = HOLD
            verdict.reason_fa = "محتوا برای بازبینی مدیر نگه داشته شد"
        return verdict

    # ------------------------------------------------------------------ events

    def _record(self, verdict: Verdict, text: str, names: list[str],
                customer_id: int | None, message_id: int | None) -> None:
        digest = content_hash(text, names)
        strikes = 0
        with self.db.session() as session:
            session.add(
                ModerationEvent(
                    customer_id=customer_id,
                    message_id=message_id,
                    classification=verdict.classification,
                    action_taken=verdict.action,
                    category=verdict.category,
                    rule_triggered=verdict.rule,
                    confidence=float(verdict.confidence),
                    content_sha256=digest,
                    admin_notified=True,
                    reviewed=False,
                )
            )
            if customer_id is not None:
                customer = session.get(Customer, int(customer_id))
                if customer is not None:
                    strikes = int(customer.moderation_strikes or 0) + 1
                    customer.moderation_strikes = strikes
                    if strikes >= self.strike_limit and customer.status == "active":
                        customer.status = "suspended"
            session.commit()
        if self.state is not None:
            self.state.audit(
                "system",
                "moderation_blocked",
                "customer" if customer_id else "message",
                customer_id or (message_id or ""),
                {"category": verdict.category, "rule": verdict.rule, "strikes": strikes,
                 "action": verdict.action},
            )
        verdict.details.update({"content_sha256": digest, "strikes": strikes})

    def events(self, limit: int = 100, *, unreviewed_only: bool = False) -> list[dict[str, Any]]:
        with self.db.session() as session:
            query = session.query(ModerationEvent).order_by(ModerationEvent.id.desc())
            if unreviewed_only:
                query = query.filter(ModerationEvent.reviewed.is_(False))
            return [
                {
                    "id": int(row.id),
                    "customer_id": row.customer_id,
                    "message_id": row.message_id,
                    "classification": row.classification,
                    "action_taken": row.action_taken,
                    "category": row.category,
                    "rule_triggered": row.rule_triggered,
                    "confidence": float(row.confidence or 1.0),
                    "content_sha256": row.content_sha256,
                    "admin_notified": bool(row.admin_notified),
                    "reviewed": bool(row.reviewed),
                    "created_at": row.created_at,
                }
                for row in query.limit(limit).all()
            ]

    def review(self, event_id: int, *, actor: str = "manager") -> bool:
        with self.db.session() as session:
            event = session.get(ModerationEvent, int(event_id))
            if event is None:
                return False
            event.reviewed = True
            session.commit()
        if self.state is not None:
            self.state.audit(actor, "moderation_reviewed", "moderation_event", event_id, {})
        return True
