from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from ..database.clock import utcnow
from ..database.models import Account, Destination, Link, LinkMembership

JOIN_COOLDOWN_SECONDS = 20 * 60  # Max 1 join per 20 minutes per account


@dataclass(frozen=True)
class JoinDecision:
    allowed: bool
    code: str
    wait_seconds: int = 0
    reason: str = ""


@dataclass(frozen=True)
class PromotionResult:
    ok: bool
    destination_id: int | None
    permission: str
    enabled: bool
    code: str
    reason: str


class JoinGovernor:
    """Enforces safe community-membership & destination-promotion rules.

    Rules enforced in code:
    1. Max 1 join per 20 minutes per account (JoinScheduler rate limit).
    2. Never send test messages to probe posting permissions; permission is
       queried solely through adapter API fields (permitted|denied|unknown),
       and `unknown` is NEVER treated as `permitted`.
    3. Auto/system-joined groups NEVER become publishing destinations without
       explicit PM approval (`approved_by_pm=True`).
    4. Only memberships with `Link.joined_by_system == True` may ever be left
       by the system; pre-existing user memberships are strictly protected.
    """

    def __init__(self, db, state_manager=None, cooldown_seconds: int = JOIN_COOLDOWN_SECONDS) -> None:
        self.db = db
        self.state = state_manager
        self.cooldown_seconds = cooldown_seconds

    def check_join_quota(self, account_id: int) -> JoinDecision:
        now = utcnow()
        cutoff = now - timedelta(seconds=self.cooldown_seconds)
        with self.db.session() as session:
            account = session.get(Account, account_id)
            if account is None or not account.enabled:
                return JoinDecision(False, "ACCOUNT_UNAVAILABLE", 0, "account missing or disabled")

            recent = (
                session.query(LinkMembership)
                .filter(
                    LinkMembership.account_id == account_id,
                    LinkMembership.joined_at.is_not(None),
                    LinkMembership.joined_at > cutoff,
                )
                .order_by(LinkMembership.joined_at.desc())
                .first()
            )
            if recent is not None and recent.joined_at is not None:
                elapsed = (now - recent.joined_at).total_seconds()
                wait = max(1, int(self.cooldown_seconds - elapsed))
                return JoinDecision(
                    False,
                    "JOIN_RATE_LIMITED",
                    wait_seconds=wait,
                    reason=f"max 1 join per {self.cooldown_seconds // 60} minutes per account",
                )
        return JoinDecision(True, "OK")

    def record_system_join(self, link_id: int, account_id: int,
                           chat_id: str | None = None, title: str = "") -> JoinDecision:
        quota = self.check_join_quota(account_id)
        if not quota.allowed:
            return quota

        now = utcnow()
        with self.db.session() as session:
            link = session.get(Link, link_id)
            if link is None:
                return JoinDecision(False, "LINK_NOT_FOUND", 0, "link does not exist")
            if link.status not in {"approved_manual", "approved_join"}:
                return JoinDecision(
                    False, "PM_APPROVAL_REQUIRED", 0,
                    "link must be explicitly approved by PM before joining",
                )

            membership = (
                session.query(LinkMembership)
                .filter(
                    LinkMembership.link_id == link_id,
                    LinkMembership.account_id == account_id,
                )
                .first()
            )
            if membership is None:
                membership = LinkMembership(link_id=link_id, account_id=account_id)
                session.add(membership)
            membership.status = "joined_by_system"
            membership.joined_at = now
            membership.left_at = None

            link.joined_by_system = True
            link.status = "joined_by_system"
            if chat_id:
                link.chat_id = chat_id
            if title:
                link.title = title
            link.updated_at = now
            session.commit()

        if self.state is not None:
            self.state.audit("system", "join_group", "link", link_id, {"account_id": account_id})
        return JoinDecision(True, "JOINED")

    def can_leave(self, link_id: int) -> tuple[bool, str]:
        with self.db.session() as session:
            link = session.get(Link, link_id)
            if link is None:
                return False, "LINK_NOT_FOUND"
            if not link.joined_by_system:
                return False, "PREEXISTING_MEMBERSHIP_PROTECTED"
            return True, "OK"

    def record_system_leave(self, link_id: int, account_id: int) -> tuple[bool, str]:
        allowed, code = self.can_leave(link_id)
        if not allowed:
            return False, code

        now = utcnow()
        with self.db.session() as session:
            link = session.get(Link, link_id)
            membership = (
                session.query(LinkMembership)
                .filter(
                    LinkMembership.link_id == link_id,
                    LinkMembership.account_id == account_id,
                )
                .first()
            )
            if membership is None:
                return False, "MEMBERSHIP_NOT_FOUND"
            membership.status = "left_by_system"
            membership.left_at = now
            link.status = "left_by_system"
            link.updated_at = now
            session.commit()

        if self.state is not None:
            self.state.audit("system", "leave_group", "link", link_id, {"account_id": account_id})
        return True, "LEFT"

    async def promote_to_destination(
        self,
        link_id: int,
        *,
        platform: str,
        external_id: str,
        assigned_account_id: int,
        approved_by_pm: bool,
        adapter=None,
        title: str = "",
        kind: str = "group",
    ) -> PromotionResult:
        """Promote a cataloged link to a Destination ONLY with PM approval + API permission."""
        if not approved_by_pm:
            return PromotionResult(
                ok=False,
                destination_id=None,
                permission="unknown",
                enabled=False,
                code="PM_APPROVAL_REQUIRED",
                reason="joined communities never become destinations without explicit PM approval",
            )

        permission = "unknown"
        if adapter is not None:
            # Strictly read-only API field inspection; NEVER sends a test message.
            permission = await adapter.check_permission(external_id)

        enabled = permission == "permitted"
        with self.db.session() as session:
            link = session.get(Link, link_id)
            if link is None:
                return PromotionResult(
                    False, None, permission, False, "LINK_NOT_FOUND", "link not found"
                )
            existing = (
                session.query(Destination)
                .filter(
                    Destination.platform == platform,
                    Destination.external_id == external_id,
                )
                .first()
            )
            if existing is None:
                destination = Destination(
                    platform=platform,
                    external_id=external_id,
                    title=title or link.title or external_id,
                    kind=kind,
                    assigned_account_id=assigned_account_id,
                    enabled=enabled,
                )
                session.add(destination)
                session.flush()
                dest_id = destination.id
            else:
                dest_id = existing.id
                if not enabled:
                    existing.enabled = False
            link.status = "promoted" if enabled else "needs_permission_review"
            link.updated_at = utcnow()
            session.commit()

        if self.state is not None:
            self.state.audit(
                "manager",
                "promote_link_to_destination",
                "destination",
                dest_id,
                {"link_id": link_id, "permission": permission, "enabled": enabled},
            )

        if not enabled:
            code = "PERMISSION_DENIED" if permission == "denied" else "PERMISSION_UNKNOWN"
            return PromotionResult(
                ok=False,
                destination_id=dest_id,
                permission=permission,
                enabled=False,
                code=code,
                reason=f"API permission is '{permission}' (unknown != permitted); destination created disabled",
            )

        return PromotionResult(
            ok=True,
            destination_id=dest_id,
            permission="permitted",
            enabled=True,
            code="PROMOTED",
            reason="destination verified via API fields and enabled",
        )
