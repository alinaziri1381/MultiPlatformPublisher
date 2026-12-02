"""HELP-2026 cooperation system: helpers and their destination tasks.

A helper is a volunteer who adds the owner's bots to destination groups with
their **own** Telegram account. A bot cannot join a group by itself, so the
platform never pretends to do it: it assigns up to five eligible destinations,
the helper performs the join/add manually, and the task is only marked complete
when the bot's presence and permissions were actually verified.

``HELP-2026`` is a manual promotional reference code: it is shown to the helper
and quoted when they contact the owner; the owner decides the discount by hand.
"""

from __future__ import annotations

from typing import Any

from ..database.clock import utcnow
from ..database.models import Bot, Destination, Helper, HelperTask
from ..identity import helper_label

PROMO_CODE = "HELP-2026"
BATCH_SIZE = 5

STATUSES = (
    "waiting",
    "assigned",
    "in_progress",
    "helper_joined",
    "bot_add_attempted",
    "bot_added",
    "verified",
    "failed",
    "needs_review",
)
TERMINAL_OK = "verified"


class HelperError(ValueError):
    """Owner-facing validation error."""


class HelperService:
    def __init__(self, db, state=None, clock=None) -> None:
        self.db = db
        self.state = state
        self.clock = clock or utcnow

    def _audit(self, action: str, target: Any, detail: dict[str, Any] | None = None,
               actor: str = "manager") -> None:
        if self.state is not None:
            self.state.audit(actor, action, "helper", target, detail or {})

    # ------------------------------------------------------------------ helpers

    def register(self, telegram_user_id: str, *, username: str = "", full_name: str = "",
                 actor: str = "system") -> dict[str, Any]:
        telegram_user_id = str(telegram_user_id or "").strip()
        if not telegram_user_id:
            raise HelperError("شناسهٔ تلگرام همکار لازم است")
        with self.db.session() as session:
            helper = (
                session.query(Helper)
                .filter(Helper.telegram_user_id == telegram_user_id)
                .first()
            )
            created = helper is None
            if helper is None:
                helper = Helper(
                    telegram_user_id=telegram_user_id,
                    username=username or None,
                    full_name=full_name or None,
                    promo_code=PROMO_CODE,
                    status="active",
                    active_batch_number=1,
                )
                session.add(helper)
            else:
                helper.last_active_at = self.clock()
                if username:
                    helper.username = username
                if full_name:
                    helper.full_name = full_name
            session.flush()
            row = self._row(helper)
            row["created"] = created
            session.commit()
        self._audit("helper_registered", row["id"], {"telegram_user_id": telegram_user_id},
                    actor=actor)
        return row

    @staticmethod
    def _row(helper: Helper) -> dict[str, Any]:
        return {
            "id": int(helper.id),
            "name": helper_label(helper),
            "telegram_user_id": helper.telegram_user_id,
            "username": helper.username or "",
            "full_name": helper.full_name or "",
            "promo_code": helper.promo_code,
            "completed_tasks_count": int(helper.completed_tasks_count or 0),
            "active_batch_number": int(helper.active_batch_number or 1),
            "status": helper.status,
            "created_at": helper.created_at,
            "last_active_at": helper.last_active_at,
        }

    def list_helpers(self) -> list[dict[str, Any]]:
        with self.db.session() as session:
            return [self._row(row) for row in session.query(Helper).order_by(Helper.id).all()]

    # -------------------------------------------------------------------- tasks

    def assign_batch(self, helper_id: int, *, size: int = BATCH_SIZE,
                     actor: str = "manager", account_id: int | None = None,
                     bot_username: str = "") -> dict[str, Any]:
        """Give a helper up to ``size`` destinations nobody else is working on.

        With ``account_id`` only that bot's own groups are handed out, so a
        customer's sub-bot recruits helpers for its groups, not the owner's.
        """
        size = max(1, min(int(size), BATCH_SIZE))
        with self.db.session() as session:
            helper = session.get(Helper, int(helper_id))
            if helper is None:
                raise HelperError("همکار پیدا نشد")
            if helper.status != "active":
                raise HelperError("این همکار فعال نیست")
            taken = {
                int(row[0])
                for row in session.query(HelperTask.destination_id)
                .filter(HelperTask.status != "failed")
                .all()
            }
            query = session.query(Destination).filter(Destination.enabled.is_(True))
            if account_id:
                # A customer's sub-bot recruits for its own groups only.
                query = query.filter(
                    Destination.assigned_account_id == int(account_id)
                )
            else:
                # The owner's HELP-2026 list is explicit: never hand a normal
                # forwarding destination to a volunteer by accident.
                query = query.filter(Destination.helper_pool.is_(True))
            candidates = query.order_by(Destination.id).all()
            picked = [
                destination for destination in candidates
                if int(destination.id) not in taken
            ][:size]
            if not picked:
                return {"ok": False, "reason": "no eligible destination left", "tasks": []}
            batch = int(helper.active_batch_number or 1)
            account_ids = {
                int(item.assigned_account_id) for item in picked
                if item.assigned_account_id
            }
            bot_names = {
                int(bot.account_id): bot.username
                for bot in session.query(Bot)
                .filter(Bot.account_id.in_(account_ids)).all()
            } if account_ids else {}
            tasks = []
            for destination in picked:
                task = HelperTask(
                    helper_id=helper.id,
                    destination_id=destination.id,
                    batch_number=batch,
                    status="assigned",
                    required_bot_ids_json=destination.required_bot_ids_json or "[]",
                    assigned_at=self.clock(),
                )
                session.add(task)
                session.flush()
                tasks.append(
                    {
                        "id": int(task.id),
                        "destination_id": int(destination.id),
                        "title": destination.title or destination.external_id,
                        "invite_link": destination.invite_link or "",
                        "bot_username": bot_names.get(
                            int(destination.assigned_account_id or 0), ""
                        ) or (bot_username or ""),
                        "status": task.status,
                    }
                )
            session.commit()
        self._audit("helper_batch_assigned", helper_id,
                    {"batch": batch, "tasks": len(tasks)}, actor=actor)
        return {
            "ok": True,
            "helper_id": helper_id,
            "batch_number": batch,
            "size": len(tasks),
            "tasks": tasks,
        }

    def set_task_status(self, task_id: int, status: str, *, error: str = "",
                        actor: str = "manager") -> dict[str, Any]:
        if status not in STATUSES:
            raise HelperError(f"وضعیت نامعتبر است؛ مجاز: {', '.join(STATUSES)}")
        with self.db.session() as session:
            task = session.get(HelperTask, int(task_id))
            if task is None:
                raise HelperError("وظیفه پیدا نشد")
            previous = task.status
            task.status = status
            # An open task keeps the reason of the last failed check, so the
            # volunteer sees why the bot was not confirmed yet.
            task.last_error = (str(error or "").strip()[:300] or None)
            if status == "verified":
                task.verified_at = self.clock()
                helper = session.get(Helper, int(task.helper_id))
                if helper is not None:
                    helper.completed_tasks_count = int(helper.completed_tasks_count or 0) + 1
                    pending = (
                        session.query(HelperTask)
                        .filter(HelperTask.helper_id == helper.id,
                                HelperTask.status.notin_((TERMINAL_OK, "failed")))
                        .count()
                    )
                    if pending == 0:
                        helper.active_batch_number = int(helper.active_batch_number or 1) + 1
            session.commit()
        self._audit("helper_task_status", task_id,
                    {"previous": previous, "now": status, "error": error}, actor=actor)
        return {"id": int(task_id), "status": status, "previous": previous}

    def tasks(self, *, helper_id: int | None = None, status: str | None = None,
              limit: int = 200) -> list[dict[str, Any]]:
        with self.db.session() as session:
            query = session.query(HelperTask, Destination, Helper).join(
                Destination, HelperTask.destination_id == Destination.id
            ).join(Helper, HelperTask.helper_id == Helper.id)
            if helper_id is not None:
                query = query.filter(HelperTask.helper_id == int(helper_id))
            if status:
                query = query.filter(HelperTask.status == status)
            rows = query.order_by(HelperTask.id.desc()).limit(limit).all()
            bot_names = {
                int(bot.account_id): bot.username
                for bot in session.query(Bot).filter(Bot.account_id.isnot(None)).all()
            }
            return [
                {
                    "id": int(task.id),
                    "helper_id": int(helper.id),
                    "helper": helper_label(helper),
                    "destination_id": int(destination.id),
                    "account_id": int(destination.assigned_account_id or 0),
                    "destination": destination.title or destination.external_id,
                    "external_id": destination.external_id,
                    "invite_link": destination.invite_link or "",
                    "bot_username": bot_names.get(
                        int(destination.assigned_account_id or 0), ""
                    ),
                    "batch_number": int(task.batch_number or 1),
                    "status": task.status,
                    "assigned_at": task.assigned_at,
                    "verified_at": task.verified_at,
                    "last_error": task.last_error or "",
                }
                for task, destination, helper in rows
            ]

    def open_tasks(self, helper_id: int,
                   *, account_id: int | None = None) -> list[dict[str, Any]]:
        """Tasks a helper can still act on (verified/failed are closed)."""
        open_statuses = {"assigned", "in_progress", "helper_joined", "bot_add_attempted"}
        return [
            row for row in self.tasks(helper_id=helper_id)
            if row["status"] in open_statuses
            and (not account_id or row["account_id"] == int(account_id))
        ]

    def mark_task(self, telegram_user_id: str, task_id: int, *,
                  status: str = "bot_add_attempted", actor: str = "helper") -> dict[str, Any]:
        """A helper reports progress; only their own task can change."""
        if status not in {"helper_joined", "bot_add_attempted"}:
            raise HelperError("وضعیت نامعتبر است")
        with self.db.session() as session:
            task = session.get(HelperTask, int(task_id))
            helper = session.get(Helper, int(task.helper_id)) if task is not None else None
            if (
                task is None
                or helper is None
                or helper.telegram_user_id != str(telegram_user_id)
            ):
                raise HelperError("وظیفه پیدا نشد")
        return self.set_task_status(task_id, status, actor=actor)

    def verify(self, checker, task_id: int) -> dict[str, Any]:
        """Ask the platform whether our bot is really inside the destination.

        Only a positive answer closes the task. "Not there" keeps it open so
        the volunteer can fix it and press done again, and an inconclusive
        answer (no checker, network/429, unknown chat) never closes it either:
        a false "verified" would hand out a discount for nothing.
        """
        with self.db.session() as session:
            task = session.get(HelperTask, int(task_id))
            if task is None:
                raise HelperError("وظیفه پیدا نشد")
            previous = task.status
            destination_id = int(task.destination_id)
        if previous == TERMINAL_OK:
            return {
                "id": int(task_id), "status": previous, "previous": previous,
                "verified": True, "pending": False, "error": "",
            }
        checker_fn = getattr(checker, "verify_destination_group", None)
        if checker_fn is None:
            raise HelperError("بررسی عضویت ربات در دسترس نیست")
        result = checker_fn(destination_id=destination_id) or {}
        verdict = str(result.get("status") or "")
        error = str(result.get("error") or "")
        if verdict in {"permitted", "active"}:
            row = self.set_task_status(int(task_id), "verified", actor="system")
            return {
                **row, "verified": True, "pending": False, "checked": True,
                "error": "",
            }
        message = error or (
            "ربات هنوز در این گروه دیده نمی‌شود"
            if verdict in {"missing_bot", "denied"}
            else "پاسخ بررسی عضویت مشخص نبود"
        )
        # A missing bot stays an open claim; an unreadable answer does not even
        # move the status forward.
        status = "bot_add_attempted" if verdict in {"missing_bot", "denied"} else previous
        self.set_task_status(int(task_id), status, error=message, actor="system")
        return {
            "id": int(task_id),
            "status": status,
            "previous": previous,
            "verified": False,
            "pending": True,
            "checked": verdict in {"missing_bot", "denied"},
            "error": message,
        }

    def submit_claim(self, telegram_user_id: str, task_id: int, *, checker=None,
                     account_id: int | None = None,
                     bot_username: str = "") -> dict[str, Any]:
        """A volunteer pressed «انجام شد»: record it, verify, then continue.

        The next five groups are handed out only when every task of this batch
        is confirmed. When no group is left to add, ``exhausted`` is true and
        the caller shows the reference code.
        """
        self.mark_task(telegram_user_id, int(task_id), actor="helper")
        with self.db.session() as session:
            task = session.get(HelperTask, int(task_id))
            if task is None:
                raise HelperError("وظیفه پیدا نشد")
            helper_id = int(task.helper_id)
            destination = session.get(Destination, int(task.destination_id))
            title = (
                (destination.title or destination.external_id)
                if destination is not None else ""
            )
            helper = session.get(Helper, helper_id)
            promo = (helper.promo_code if helper is not None else "") or PROMO_CODE
        try:
            outcome = self.verify(checker, int(task_id))
        except HelperError as exc:
            outcome = {"verified": False, "pending": True, "error": str(exc)}
        open_tasks = self.open_tasks(helper_id, account_id=account_id)
        result: dict[str, Any] = {
            "helper_id": helper_id,
            "task_id": int(task_id),
            "task_title": title,
            "promo_code": promo,
            "verified": bool(outcome.get("verified")),
            "pending": bool(outcome.get("pending")),
            "checked": bool(outcome.get("checked")),
            "error": str(outcome.get("error") or ""),
            "open_count": len(open_tasks),
            "batch_number": 0,
            "tasks": [],
            "exhausted": False,
        }
        if result["verified"] and not open_tasks:
            batch = self.assign_batch(
                helper_id, actor="helper", account_id=account_id,
                bot_username=bot_username,
            )
            if batch.get("ok"):
                # Re-read them so the rows carry the same keys (destination,
                # invite_link, bot_username) the message builder uses.
                result["tasks"] = self.open_tasks(
                    helper_id, account_id=account_id
                )
                result["batch_number"] = int(batch.get("batch_number") or 0)
            else:
                result["exhausted"] = True
        return result
