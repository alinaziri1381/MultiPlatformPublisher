"""Offline checks for the account-group extractor (no Telegram connection)."""

from __future__ import annotations

import json

from mpp.platforms import account_groups


def _write_export(tmp_path, chats, left=None, bio=""):
    data = {
        "personal_information": {
            "first_name": "Ali",
            "phone_number": "+98 912 000 0000",
            "bio": bio,
        },
        "chats": {"list": chats},
        "left_chats": {"list": left or []},
    }
    path = tmp_path / "result.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_read_export_lists_groups_and_derives_links(tmp_path):
    path = _write_export(
        tmp_path,
        [
            {
                "name": "Public car group",
                "type": "public_supergroup",
                "id": 111,
                "messages": [{"text": "join https://t.me/car_deals now"}],
            },
            {"name": "Private deal room", "type": "private_supergroup",
             "id": 222, "messages": []},
            {"name": "Some bot", "type": "bot_chat", "id": 9, "messages": []},
        ],
        left=[{"name": "Old group", "type": "private_supergroup", "id": 333,
               "messages": []}],
        bio="my channel https://t.me/aria_car1",
    )
    result = account_groups.read_export(path)
    rows = {row["external_id"]: row for row in result["rows"]}
    assert set(rows) == {"-100111", "-100222", "-100333"}
    assert rows["-100111"]["link"] == "https://t.me/car_deals"
    assert rows["-100222"]["link"] == "https://t.me/c/222"
    assert rows["-100333"]["left"] is True
    assert result["counts"]["total"] == 3
    assert result["counts"]["group"] == 3
    assert result["account"]["phone_masked"] == "+989***00"
    assert result["bio_links"] == ["https://t.me/aria_car1"]


def test_read_export_rejects_a_missing_file(tmp_path):
    try:
        account_groups.read_export(tmp_path / "nope.json")
    except account_groups.ExportError as exc:
        assert "پیدا نشد" in str(exc)
    else:  # pragma: no cover - the call must raise
        raise AssertionError("a missing export must raise ExportError")


def test_filter_rows_and_summary_agree_about_left_groups(tmp_path):
    path = _write_export(
        tmp_path,
        [{"name": "Joined", "type": "private_supergroup", "id": 1, "messages": []}],
        left=[{"name": "Left", "type": "private_supergroup", "id": 2, "messages": []}],
    )
    result = account_groups.read_export(path)

    visible = account_groups.filter_rows(result["rows"])
    assert [row["title"] for row in visible] == ["Joined"]
    assert account_groups.summarize(visible)["total"] == 1

    everything = account_groups.filter_rows(result["rows"], include_left=True)
    assert [row["title"] for row in everything] == ["Joined", "Left"]
    assert account_groups.summarize(everything)["total"] == result["counts"]["total"]

    assert account_groups.filter_rows(result["rows"], needle="lef") == []
    assert [
        row["title"]
        for row in account_groups.filter_rows(
            result["rows"], needle="lef", include_left=True
        )
    ] == ["Left"]


def test_rows_to_lines_skip_rows_without_a_target():
    rows = [
        {"title": "A | B", "external_id": "-100111", "link": "https://t.me/a_b"},
        {"title": "no target", "external_id": "", "link": ""},
    ]
    lines = account_groups.rows_to_lines(rows)
    assert len(lines) == 1
    assert lines[0].count("|") == 2
    assert "-100111" in lines[0]


def test_rows_to_csv_has_a_persian_header():
    csv_text = account_groups.rows_to_csv(
        [{"title": "گروه من", "kind": "group", "external_id": "-1001",
          "link": "https://t.me/x", "members": 12, "note": "", "source": "export"}]
    )
    lines = csv_text.splitlines()
    assert lines[0].startswith("عنوان")
    assert "گروه من" in lines[1] and "گروه" in lines[1]
