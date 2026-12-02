from __future__ import annotations

import pytest

from mpp.database import Destination

EXPORT_LINE = (
    "1. گروه همکاران نمایشگاه خودرو سراسر ایران | -1004363404635 | "
    "https://t.me/c/4363404635"
)


def _sender(app) -> int:
    created = app.bots.add(
        "sender", "123456:AAbbCCddEEffGG", actor="test",
        verification={"ok": True, "username": "sender"},
    )
    return int(created["id"])


def test_three_part_export_line_keeps_title_and_numeric_id():
    parsed = app_parse(EXPORT_LINE)
    assert parsed["external_id"] == "-1004363404635"
    assert parsed["title"] == "گروه همکاران نمایشگاه خودرو سراسر ایران"
    # t.me/c/... only opens for existing members: it is never an invite link.
    assert parsed["invite_link"] == ""


def app_parse(line: str) -> dict:
    from mpp.app import App

    return App._parse_destination_line(line)


def test_numbering_is_stripped_from_the_title():
    parsed = app_parse("25) گروه تست | @test_group")
    assert parsed["title"] == "گروه تست"
    assert parsed["external_id"] == "@test_group"


def test_pool_import_marks_groups_and_keeps_them_out_of_normal_imports(app):
    account_id = _sender(app)
    result = app.import_destinations(EXPORT_LINE, account_id, helper_pool=True)
    assert [row["external_id"] for row in result["imported"]] == ["-1004363404635"]
    rows = app.helper_pool_rows()
    assert len(rows) == 1
    assert rows[0]["title"] == "گروه همکاران نمایشگاه خودرو سراسر ایران"
    assert rows[0]["invite_link"] == ""

    # A normal destination import never lands in the volunteer list.
    app.import_destinations("@normal_group", account_id)
    assert len(app.helper_pool_rows()) == 1


def test_set_helper_pool_toggles_one_group(app):
    account_id = _sender(app)
    destination_id, _ = app.create_destination("@toggle_group", account_id)
    assert app.helper_pool_rows() == []

    assert app.set_destination_helper_pool(destination_id, True) is True
    assert [row["id"] for row in app.helper_pool_rows()] == [destination_id]

    assert app.set_destination_helper_pool(destination_id, False) is True
    assert app.helper_pool_rows() == []


def test_extracted_groups_import_idempotently_with_invite_links(app):
    account_id = _sender(app)
    groups = [
        {
            "external_id": "-1001111111111",
            "title": "گروه اول",
            "link": "https://t.me/+FirstInvite",
            "note": "invite link created",
        },
        {
            "external_id": "-1002222222222",
            "title": "گروه دوم",
            "link": "",
            "note": "private basic group, no username",
        },
    ]
    first = app.import_helper_groups(groups, account_id)
    assert len(first["imported"]) == 2 and first["errors"] == []

    second = app.import_helper_groups(groups, account_id)
    assert second["imported"] == []
    assert len(second["existing"]) == 2

    rows = {row["external_id"]: row for row in app.helper_pool_rows()}
    assert rows["-1001111111111"]["invite_link"] == "https://t.me/+FirstInvite"
    assert rows["-1002222222222"]["invite_link"] == ""


def test_volunteer_message_shows_the_group_id_when_there_is_no_invite(app):
    from mpp.admin.bot import helper_tasks_view
    from mpp.database import Destination

    account_id = _sender(app)
    destination_id, _ = app.create_destination(
        "-1005555555555", account_id, title="گروه بدون لینک", helper_pool=True
    )
    with app.db.session() as session:
        row = session.get(Destination, destination_id)
        assert row is not None and row.invite_link in (None, "")
    helper = app.helpers.register("555000222", actor="test")
    app.helpers.assign_batch(helper["id"], size=1, actor="test")
    tasks = app.helpers.open_tasks(helper["id"])
    text, _markup = helper_tasks_view(tasks, "HELP-2026")
    assert "-1005555555555" in text
    assert "لینک دعوت ثبت نشده" in text


def test_helpers_only_receive_cooperation_groups(app):
    account_id = _sender(app)
    app.create_destination("-1003333333333", account_id, title="عادی")
    app.create_destination(
        "-1004444444444", account_id, title="لیست همکاری", helper_pool=True
    )
    helper = app.helpers.register("555000111", username="helper", actor="test")

    result = app.helpers.assign_batch(helper["id"], size=5, actor="test")

    tasks = result.get("tasks") or []
    assert len(tasks) == 1
    assert tasks[0]["title"] == "لیست همکاری"


def test_pool_rejects_groups_without_a_valid_target(app):
    account_id = _sender(app)
    with app.db.session() as session:
        before = session.query(Destination).count()
    result = app.import_destinations("عنوان بدون لینک", account_id, helper_pool=True)
    assert result["imported"] == []
    assert len(result["errors"]) == 1
    with app.db.session() as session:
        assert session.query(Destination).count() == before


@pytest.mark.parametrize(
    "line",
    [
        "https://t.me/+PublicInvite",
        "@public_group",
        "-1009999999999",
    ],
)
def test_single_target_lines_still_work(app, line):
    account_id = _sender(app)
    result = app.import_destinations(line, account_id, helper_pool=True)
    assert len(result["imported"]) == 1
    assert result["imported"][0]["external_id"]
