from __future__ import annotations

import pytest

from mpp.database import Destination


def _sender(app) -> int:
    created = app.bots.add(
        "sender", "123456:AAbbCCddEEffGG", actor="test",
        verification={"ok": True, "username": "sender"},
    )
    return int(created["id"])


def test_bulk_import_accepts_links_and_skips_duplicates(app):
    account_id = _sender(app)
    # `t.me/alpha_group` repeats in the same paste and must not duplicate.
    text = (
        "https://t.me/alpha_group\n"
        "t.me/alpha_group\n"
        "@beta_group | گروه بتا\n"
        "-1001234567890\n"
        "https://t.me/+SecretInvite1\n"
        "https://t.me/joinchat/SecretInvite2\n"
    )
    result = app.import_destinations(text, account_id)
    assert [item["external_id"] for item in result["imported"]] == [
        "@alpha_group",
        "@beta_group",
        "-1001234567890",
        "https://t.me/+SecretInvite1",
        "https://t.me/+SecretInvite2",
    ]
    assert result["errors"] == []
    assert result["existing"] == []

    with app.db.session() as session:
        rows = session.query(Destination).order_by(Destination.id).all()
        by_external = {row.external_id: row for row in rows}
    assert by_external["@beta_group"].title == "گروه بتا"
    assert by_external["@alpha_group"].kind == "group"
    assert by_external["@alpha_group"].assigned_account_id == account_id
    assert by_external["https://t.me/+SecretInvite1"].invite_link == (
        "https://t.me/+SecretInvite1"
    )

    again = app.import_destinations(text, account_id)
    assert again["imported"] == []
    assert len(again["existing"]) == 5


def test_invalid_lines_do_not_stop_the_batch(app):
    account_id = _sender(app)
    result = app.import_destinations(
        "چیز نامعتبر\n@valid_group\nhttp://example.com/not-telegram", account_id
    )
    assert [item["external_id"] for item in result["imported"]] == ["@valid_group"]
    assert [item["line"] for item in result["errors"]] == [1, 3]


def test_import_needs_a_sender_bot(app):
    with pytest.raises(ValueError):
        app.import_destinations("@some_group", None)
