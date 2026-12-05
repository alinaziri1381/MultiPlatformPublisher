"""Persian personal-brand hub: content, portfolio, products, orders.

Every table here is additive. The forwarder engine never reads them, so a hub
failure (or an empty hub) cannot stop publishing. The owner edits all of this
from the bot's own admin menu, which is why nothing is hard-coded: skills,
portfolio items, contact links and product facts are rows, not constants.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database.clock import utcnow
from ..database.models import Base


class HubContent(Base):
    """Owner-editable single values (welcome text, intros, GitHub username)."""

    __tablename__ = "hub_content"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class HubSkill(Base):
    """One declared skill inside a category. Never seeded: only the owner adds."""

    __tablename__ = "hub_skills"

    id: Mapped[int] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(String(48), default="other", index=True)
    name: Mapped[str] = mapped_column(String(160), default="")
    note: Mapped[str] = mapped_column(String(300), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class HubTechnology(Base):
    """A language, framework or tool the owner actually uses."""

    __tablename__ = "hub_technologies"

    id: Mapped[int] = mapped_column(primary_key=True)
    group: Mapped[str] = mapped_column(String(64), default="سایر")
    name: Mapped[str] = mapped_column(String(160), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class HubRecord(Base):
    """Education, work experience or an achievement (three kinds, one table)."""

    __tablename__ = "hub_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(24), default="education", index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    organization: Mapped[str] = mapped_column(String(200), default="")
    period: Mapped[str] = mapped_column(String(80), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class HubPortfolio(Base):
    """A real project shown inside the resume (never a made-up case study)."""

    __tablename__ = "hub_portfolio"
    __table_args__ = (Index("ix_hub_portfolio_order", "active", "position"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    problem: Mapped[str] = mapped_column(Text, default="")
    features: Mapped[str] = mapped_column(Text, default="")
    technologies: Mapped[str] = mapped_column(String(400), default="")
    demo_url: Mapped[str] = mapped_column(String(500), default="")
    github_url: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(40), default="تکمیل‌شده")
    cover_file_id: Mapped[str] = mapped_column(String(512), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class HubProduct(Base):
    """A software product of the owner (the forwarder and Takhfifan)."""

    __tablename__ = "hub_products"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(48), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160), default="")
    tagline: Mapped[str] = mapped_column(String(300), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    features: Mapped[str] = mapped_column(Text, default="")
    technologies: Mapped[str] = mapped_column(String(400), default="")
    status: Mapped[str] = mapped_column(String(80), default="")
    demo_url: Mapped[str] = mapped_column(String(500), default="")
    github_url: Mapped[str] = mapped_column(String(500), default="")
    image_file_id: Mapped[str] = mapped_column(String(512), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class HubContactLink(Base):
    """One way to reach the owner. The value is never written in the source."""

    __tablename__ = "hub_contacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(24), default="other")  # telegram|email|website|github|social|phone
    label: Mapped[str] = mapped_column(String(120), default="")
    value: Mapped[str] = mapped_column(String(400), default="")
    url: Mapped[str] = mapped_column(String(500), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class HubRepository(Base):
    """A public GitHub repository, fetched or registered by hand."""

    __tablename__ = "hub_repositories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(String(500), default="")
    languages: Mapped[str] = mapped_column(String(300), default="")
    stars: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(16), default="manual")  # manual|api
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class HubUser(Base):
    """A person who opened the hub bot (notification consent lives here)."""

    __tablename__ = "hub_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_user_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    username: Mapped[str] = mapped_column(String(128), default="")
    full_name: Mapped[str] = mapped_column(String(256), default="")
    notifications: Mapped[bool] = mapped_column(Boolean, default=True)
    # The discount feed has its own switch; the general one above is for hub
    # news and is never touched when this one changes.
    takhfifan_notifications: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class HubOrder(Base):
    """One project request, from submission to delivery."""

    __tablename__ = "hub_orders"
    __table_args__ = (
        Index("ix_hub_orders_status", "status"),
        Index("ix_hub_orders_user", "telegram_user_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    telegram_user_id: Mapped[str] = mapped_column(String(64), index=True)
    chat_id: Mapped[str] = mapped_column(String(64), default="")
    username: Mapped[str] = mapped_column(String(128), default="")
    full_name: Mapped[str] = mapped_column(String(256), default="")
    title: Mapped[str] = mapped_column(String(300), default="")
    category: Mapped[str] = mapped_column(String(48), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    budget_type: Mapped[str] = mapped_column(String(16), default="negotiable")
    budget_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    budget_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="IRR")
    deadline: Mapped[str] = mapped_column(String(200), default="")
    urgency: Mapped[str] = mapped_column(String(16), default="normal")
    attachments_json: Mapped[str] = mapped_column(Text, default="[]")
    contact_pref: Mapped[str] = mapped_column(String(24), default="telegram")
    contact_value: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(32), default="submitted")
    admin_note: Mapped[str] = mapped_column(Text, default="")
    quote_amount: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quote_currency: Mapped[str] = mapped_column(String(8), default="IRR")
    quote_note: Mapped[str] = mapped_column(Text, default="")
    quote_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class HubOrderEvent(Base):
    """Append-only history of one order (status changes, notes, messages)."""

    __tablename__ = "hub_order_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("hub_orders.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16), default="note")
    status: Mapped[str] = mapped_column(String(32), default="")
    actor: Mapped[str] = mapped_column(String(64), default="system")
    text: Mapped[str] = mapped_column(Text, default="")
    visible_to_customer: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class HubDraft(Base):
    """A half-finished conversation flow (order wizard or an admin edit).

    Stored in the database rather than in memory so a restart mid-form loses
    nothing and the person can simply continue.
    """

    __tablename__ = "hub_drafts"

    telegram_user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    step: Mapped[str] = mapped_column(String(64), default="")
    data_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class HubMessage(Base):
    """A message a visitor left for the owner, kept until the owner handles it.

    Both the "ارتباط با من" note and a "همکاری با ما" request land here: a
    bot notification is a convenience, this row is the record. Without it the
    owner's panel could not list, reopen or answer what people sent.
    """

    __tablename__ = "hub_messages"
    __table_args__ = (
        Index("ix_hub_messages_kind_status", "kind", "status", "created_at"),
        Index("ix_hub_messages_user", "telegram_user_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(24), default="contact", index=True)
    telegram_user_id: Mapped[str] = mapped_column(String(64), index=True)
    chat_id: Mapped[str] = mapped_column(String(64), default="")
    username: Mapped[str] = mapped_column(String(128), default="")
    full_name: Mapped[str] = mapped_column(String(256), default="")
    # What kind of cooperation was asked for (empty for a plain note).
    subject: Mapped[str] = mapped_column(String(120), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    contact_value: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(16), default="new")  # new|read|replied
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class HubUsage(Base):
    """How often each section was opened, so the owner sees what people use.

    One row per section; the counter is bumped from the callback router. No
    per-person history is kept: the panel only needs totals.
    """

    __tablename__ = "hub_usage"

    section: Mapped[str] = mapped_column(String(32), primary_key=True)
    hits: Mapped[int] = mapped_column(Integer, default=0)
    last_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class HubDiscount(Base):
    """One discount the Digikala watcher found; stored once per item.

    The feed is polled on a timer, so the same item arrives over and over;
    ``external_id`` is unique and is what keeps a notification exactly once.
    """

    __tablename__ = "hub_discounts"
    __table_args__ = (Index("ix_hub_discounts_found_at", "found_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    external_id: Mapped[str] = mapped_column(String(300), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(400), default="")
    url: Mapped[str] = mapped_column(String(1000), default="")
    price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    old_price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    discount_percent: Mapped[int | None] = mapped_column(Integer, nullable=True)
    found_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# Re-exported so a test can build every table without importing internals.
HUB_MODELS: tuple[type[Base], ...] = (
    HubContent, HubSkill, HubTechnology, HubRecord, HubPortfolio, HubProduct,
    HubContactLink, HubRepository, HubUser, HubOrder, HubOrderEvent, HubDraft,
    HubMessage, HubUsage, HubDiscount,
)

__all__ = [
    "HubContent", "HubSkill", "HubTechnology", "HubRecord", "HubPortfolio",
    "HubProduct", "HubContactLink", "HubRepository", "HubUser", "HubOrder",
    "HubOrderEvent", "HubDraft", "HubMessage", "HubUsage", "HubDiscount",
    "HUB_MODELS", "Base",
]
