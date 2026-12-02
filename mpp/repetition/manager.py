"""Message chains / repetition per customer.

A chain belongs to exactly one customer and repeats **inside that customer's
own selected destinations** — the destinations come from
``customer_destinations`` (falling back to ``destinations.customer_id``), so one
customer's messages can never leak into another customer's groups.

Every cycle re-checks the same gates as the engine (kill switch, customer
status, subscription expiry, credit, daily quota) and runs the moderation
engine before anything is queued. A blocked message is skipped and recorded;
the rest of the chain still runs.
"""

from __future__ import annotations

import random
from datetime import timedelta
from typing import Any

from ..core import IncomingMessage, Route
from ..database.clock import utcnow
from ..database.models import (
    Customer,
    CustomerDestination,
    Destination,
    RepetitionChain,
    RepetitionMessage,
    Source,
)

MIN_INTERVAL = 1


class RepetitionError(ValueError):
    """Owner-facing validation error."""


class RepetitionManager:
    def __init__(self, app, state=None, moderation=None, clock=None) -> None:
        self.app = app
        self.db = app.db
        self.state = state if state is not None else getattr(app, "state", None)
        self.clock = clock or utcnow
        self._moderation = moderation

    # ------------------------------------------------------------------ utils

    @property
    def moderation(self):
        if self._moderation is None:
            from ..moderation.engine import ModerationEngine

            self._moderation = ModerationEngine(self.db, self.state)
        return self._moderation

    def _audit(self, action: str, target: Any, detail: dict[str, Any] | None = None,
               actor: str = "manager") -> None:
        if self.state is not None:
            self.state.audit(actor, action, "repetition_chain", target, detail or {})

    def _chain_row(self, chain: RepetitionChain, messages: int = 0) -> dict[str, Any]:
        return {
            "id": int(chain.id),
            "customer_id": int(chain.customer_id),
            "name": chain.name,
            "enabled": bool(chain.enabled),
            "interval_minutes": int(chain.interval_minutes or 15),
            "max_repetitions": chain.max_repetitions,
            "repetitions_completed": int(chain.repetitions_completed or 0),
            "status": chain.status,
            "last_run_at": chain.last_run_at,
            "next_run_at": chain.next_run_at,
            "messages": messages,
        }

    # ----------------------------------------------------------------- chains

    def create_chain(self, customer_id: int, name: str, *, interval_minutes: int = 15,
                     max_repetitions: int | None = None,
                     actor: str = "manager") -> dict[str, Any]:
        if int(interval_minutes) < MIN_INTERVAL:
            raise RepetitionError("فاصلهٔ تکرار باید دست‌کم یک دقیقه باشد")
        if max_repetitions is not None and int(max_repetitions) < 0:
            raise RepetitionError("سقف تکرار نمی‌تواند منفی باشد")
        with self.db.session() as session:
            customer = session.get(Customer, int(customer_id))
            if customer is None:
                raise RepetitionError("مشتری پیدا نشد")
            chain = RepetitionChain(
                customer_id=int(customer_id),
                name=(name or "").strip()[:128] or f"زنجیرهٔ {customer.code}",
                enabled=True,
                interval_minutes=int(interval_minutes),
                max_repetitions=int(max_repetitions) if max_repetitions is not None else None,
                repetitions_completed=0,
                next_run_at=self.clock(),
                status="active",
            )
            session.add(chain)
            session.flush()
            row = self._chain_row(chain)
            session.commit()
        self._audit("chain_created", row["id"],
                    {"customer_id": customer_id, "interval": int(interval_minutes)}, actor=actor)
        return row

    def add_message(self, chain_id: int, *, text: str | None = None,
                    media_path: str | None = None, media_type: str | None = None,
                    actor: str = "manager") -> dict[str, Any]:
        if not (text or media_path):
            raise RepetitionError("پیام زنجیره باید متن یا رسانه داشته باشد")
        with self.db.session() as session:
            chain = session.get(RepetitionChain, int(chain_id))
            if chain is None:
                raise RepetitionError("زنجیره پیدا نشد")
            customer = session.get(Customer, int(chain.customer_id))
            if customer is None:
                raise RepetitionError("مشتری زنجیره پیدا نشد")
            message = RepetitionMessage(
                chain_id=int(chain_id),
                customer_id=int(chain.customer_id),
                text_content=(text or "")[:4096] or None,
                media_path=media_path,
                media_type=media_type,
                enabled=True,
            )
            session.add(message)
            session.flush()
            row = {
                "id": int(message.id),
                "chain_id": int(chain_id),
                "customer_id": int(chain.customer_id),
                "text": message.text_content or "",
                "media_path": message.media_path,
            }
            session.commit()
        self._audit("chain_message_added", chain_id, {"message_id": row["id"]}, actor=actor)
        return row

    def set_chain_enabled(self, chain_id: int, enabled: bool, *,
                          actor: str = "manager") -> bool:
        with self.db.session() as session:
            chain = session.get(RepetitionChain, int(chain_id))
            if chain is None:
                return False
            chain.enabled = bool(enabled)
            chain.status = "active" if enabled else "paused"
            chain.next_run_at = self.clock() if enabled else None
            session.commit()
        self._audit("chain_toggled", chain_id, {"enabled": bool(enabled)}, actor=actor)
        return True

    def set_interval(self, chain_id: int, minutes: int, *, actor: str = "manager") -> bool:
        if int(minutes) < MIN_INTERVAL:
            raise RepetitionError("فاصلهٔ تکرار باید دست‌کم یک دقیقه باشد")
        with self.db.session() as session:
            chain = session.get(RepetitionChain, int(chain_id))
            if chain is None:
                return False
            chain.interval_minutes = int(minutes)
            session.commit()
        self._audit("chain_interval", chain_id, {"interval": int(minutes)}, actor=actor)
        return True

    def list_chains(self, customer_id: int | None = None) -> list[dict[str, Any]]:
        with self.db.session() as session:
            query = session.query(RepetitionChain).order_by(RepetitionChain.id)
            if customer_id is not None:
                query = query.filter(RepetitionChain.customer_id == int(customer_id))
            rows = []
            for chain in query.all():
                count = (
                    session.query(RepetitionMessage)
                    .filter(RepetitionMessage.chain_id == chain.id)
                    .count()
                )
                rows.append(self._chain_row(chain, count))
            return rows

    def messages(self, chain_id: int) -> list[dict[str, Any]]:
        with self.db.session() as session:
            rows = (
                session.query(RepetitionMessage)
                .filter(RepetitionMessage.chain_id == int(chain_id))
                .order_by(RepetitionMessage.id)
                .all()
            )
            return [
                {
                    "id": int(row.id),
                    "text": row.text_content or "",
                    "media_path": row.media_path,
                    "media_type": row.media_type,
                    "enabled": bool(row.enabled),
                    "send_count": int(row.send_count or 0),
                    "last_sent_at": row.last_sent_at,
                }
                for row in rows
            ]

    # ------------------------------------------------------------- destinations

    def customer_destinations(self, customer_id: int) -> list[int]:
        """Only this customer's active groups, capped by the plan limit."""
        with self.db.session() as session:
            customer = session.get(Customer, int(customer_id))
            if customer is None:
                return []
            limit = int(customer.group_limit or 0)
            rows = (
                session.query(CustomerDestination.destination_id)
                .filter(
                    CustomerDestination.customer_id == int(customer_id),
                    CustomerDestination.active.is_(True),
                )
                .order_by(CustomerDestination.id)
                .all()
            )
            ids = [int(row[0]) for row in rows]
            if not ids:
                legacy = (
                    session.query(Destination.id)
                    .filter(Destination.customer_id == int(customer_id),
                            Destination.enabled.is_(True))
                    .order_by(Destination.id)
                    .all()
                )
                ids = [int(row[0]) for row in legacy]
            return ids[:limit] if limit else ids

    # ------------------------------------------------------------------ cycle

    def _block_reason(self, customer: Customer | None) -> str:
        if customer is None:
            return "customer not found"
        if customer.status != "active":
            return f"customer status is '{customer.status}'"
        expires = customer.subscription_expires_at
        if expires is not None and expires < self.clock():
            return "subscription expired"
        if int(customer.balance or 0) <= 0:
            return "no credit left"
        from ..customers.gate import blocked_reason, daily_key

        # A stale daily window must not look exhausted on a new day.
        if customer.daily_limit and str(customer.daily_reset_on or "") != daily_key():
            pass
        else:
            reason = blocked_reason(customer)
            if reason is not None:
                return {
                    "daily": "daily quota exhausted",
                    "quota": "period quota exhausted",
                    "credit": "no credit left",
                    "suspended": "customer suspended",
                }.get(reason, reason)
        return ""

    def run_cycle(self, chain_id: int, *, dry_run: bool = False,
                  actor: str = "system") -> dict[str, Any]:
        """Queue one repetition of a chain for the customer's own groups."""
        with self.db.session() as session:
            chain = session.get(RepetitionChain, int(chain_id))
            if chain is None:
                raise RepetitionError("زنجیره پیدا نشد")
            if not chain.enabled:
                return {"ok": False, "reason": "chain disabled", "queued": 0}
            customer_id = int(chain.customer_id)
            customer = session.get(Customer, customer_id)
            reason = self._block_reason(customer)
            if reason:
                return {"ok": False, "reason": reason, "queued": 0}
            messages = (
                session.query(RepetitionMessage)
                .filter(RepetitionMessage.chain_id == int(chain_id),
                        RepetitionMessage.enabled.is_(True))
                .all()
            )
            if not messages:
                return {"ok": False, "reason": "chain has no messages", "queued": 0}
            interval = int(chain.interval_minutes or 15)
            max_repetitions = chain.max_repetitions
            completed = int(chain.repetitions_completed or 0)
            if max_repetitions is not None and completed >= int(max_repetitions):
                chain.status = "finished"
                chain.enabled = False
                session.commit()
                return {"ok": False, "reason": "max repetitions reached", "queued": 0}
            destination_ids = self.customer_destinations(customer_id)
            if not destination_ids:
                return {"ok": False, "reason": "customer has no active groups", "queued": 0}
            pick = random.SystemRandom().choice(messages)
            payload = {
                "id": int(pick.id),
                "text": pick.text_content or "",
                "media_path": pick.media_path,
                "media_type": pick.media_type,
            }
            source = (
                session.query(Source)
                .filter(Source.platform == "repetition",
                        Source.external_id == f"chain-{chain_id}")
                .first()
            )
            if source is None:
                source = Source(
                    platform="repetition",
                    external_id=f"chain-{chain_id}",
                    title=f"زنجیرهٔ تکرار #{chain_id}",
                    kind="channel",
                    permission_status="permitted",
                )
                session.add(source)
                session.flush()
            source_id = int(source.id)
            session.commit()

        verdict = self.moderation.inspect(
            text=payload["text"],
            media=[payload["media_path"]] if payload["media_path"] else [],
            customer_id=customer_id,
            message_id=payload["id"],
        )
        if not verdict["allowed"]:
            return {
                "ok": False,
                "reason": "moderation",
                "queued": 0,
                "verdict": verdict,
                "customer_id": customer_id,
            }

        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "queued": 0,
                "destinations": len(destination_ids),
                "message_id": payload["id"],
            }

        if self.app.kill_switch is not None and not self.app.kill_switch.is_safe():
            return {"ok": False, "reason": "kill switch engaged", "queued": 0}
        if getattr(self.app.state, "is_global_stop", lambda: False)():
            return {"ok": False, "reason": "global stop", "queued": 0}

        cycle = self.clock().strftime("%Y%m%d%H%M%S")
        result = self.app.content.ingest(
            IncomingMessage(
                source_id=source_id,
                source_message_id=f"chain:{chain_id}:{payload['id']}:{cycle}",
                date=self.clock(),
                text=payload["text"],
                media=[],
                raw={"repetition": {"chain_id": chain_id, "message_id": payload["id"]}},
            )
        )
        routes = [Route(destination_id, "channel_post") for destination_id in destination_ids]
        enqueued = self.app.queue.enqueue(result.message_id, routes)

        with self.db.session() as session:
            chain = session.get(RepetitionChain, int(chain_id))
            if chain is not None:
                chain.repetitions_completed = int(chain.repetitions_completed or 0) + 1
                chain.last_run_at = self.clock()
                chain.next_run_at = self.clock() + timedelta(minutes=interval)
                session.commit()
            message = session.get(RepetitionMessage, payload["id"])
            if message is not None:
                message.send_count = int(message.send_count or 0) + 1
                message.last_sent_at = self.clock()
                session.commit()

        self._audit(
            "chain_cycle", chain_id,
            {"customer_id": customer_id, "destinations": len(destination_ids),
             "message_id": payload["id"]},
            actor=actor,
        )
        return {
            "ok": True,
            "customer_id": customer_id,
            "queued": len(destination_ids),
            "destinations": destination_ids,
            "message_id": payload["id"],
            "deliveries": getattr(enqueued, "deliveries", None),
        }
