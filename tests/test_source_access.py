"""Source access is verified, never assumed, when a source is added."""

from __future__ import annotations

import asyncio

from mpp.admin import AdminBot
from mpp.database import Source


class _Client:
    def __init__(self, error: Exception | None = None, messages=()):
        self.error = error
        self.messages = list(messages)
        self.calls = 0

    async def get_entity(self, entity):
        if self.error is not None:
            raise self.error
        return entity

    async def iter_messages(self, entity, limit=None, min_id=0, max_id=0):
        self.calls += 1
        for message in self.messages:
            yield message


class _AccessAdapter:
    enabled = True

    def __init__(self, verdict=("permitted", ""), error=None):
        self.verdict = verdict
        self.client = _Client(error)
        self.client_calls = 0

    async def check_source_access(self, external_id):
        return self.verdict

    async def _get_client(self):
        self.client_calls += 1
        return self.client


def _bot(app):
    bot = AdminBot("token", [1], app)
    sent: list[str] = []

    async def fake_send(chat_id, text, reply_markup=None, parse_mode=None):
        sent.append(text)

    bot.send = fake_send  # type: ignore[method-assign]
    return bot, sent


def _add_source(bot, text: str) -> None:
    asyncio.run(
        bot.handle_update(
            {"message": {"chat": {"id": 1}, "from": {"id": 1}, "text": text}}
        )
    )


def _source(app, external_id: str) -> Source:
    with app.db.session() as session:
        return (
            session.query(Source)
            .filter(Source.external_id == external_id)
            .one()
        )


def test_new_source_defaults_to_unknown_not_permitted(app):
    source_id, created = app.create_source("@no-check", platform="telegram")

    assert created is True
    assert _source(app, "@no-check").permission_status == "unknown"
    assert source_id


def test_panel_without_session_leaves_source_for_manager_approval(app):
    bot, sent = _bot(app)

    _add_source(bot, "/addsource @unverified کانال تست")

    source = _source(app, "@unverified")
    assert source.permission_status == "unknown"
    assert any("/approvesource" in text for text in sent)
    assert any("تأیید نشد" in text for text in sent)


def test_panel_marks_source_permitted_only_after_live_check(app):
    adapter = _AccessAdapter(("permitted", ""))
    app.adapters["telegram:bot"] = adapter
    bot, sent = _bot(app)

    _add_source(bot, "/addsource @live کانال زنده")

    assert _source(app, "@live").permission_status == "permitted"
    assert any("دسترسی خواندن تأیید شد" in text for text in sent)
    assert adapter.client_calls == 0, "adding a source must not poll it"


def test_denied_source_is_not_collected_until_manager_approves(app):
    adapter = _AccessAdapter(("denied", "ChannelPrivateError: not a member"))
    app.adapters["telegram:bot"] = adapter
    bot, _sent = _bot(app)

    _add_source(bot, "/addsource @closed کانال بسته")
    source = _source(app, "@closed")
    assert source.permission_status == "denied"

    _add_source(bot, f"/approvesource {source.id}")
    assert _source(app, "@closed").permission_status == "permitted"


def test_approve_source_can_also_deny_and_is_audited(app):
    source_id, _created = app.create_source("@manual", platform="telegram")

    assert app.approve_source(source_id, approve=False) is True
    assert _source(app, "@manual").permission_status == "denied"

    assert app.approve_source(source_id, approve=True) is True
    assert _source(app, "@manual").permission_status == "permitted"
    assert app.approve_source(9999, approve=True) is False

    with app.db.session() as session:
        from mpp.database import AuditLog

        actions = {
            row.action
            for row in session.query(AuditLog)
            .filter(AuditLog.target_type == "source", AuditLog.target_id == source_id)
            .all()
        }
    assert {"approve_source", "deny_source"} <= actions
