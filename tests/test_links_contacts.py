from __future__ import annotations

import csv

from mpp.collectors.links import LinkCollector, extract_links, normalize_link
from mpp.contacts import ContactManager, export_csv, normalize_phone
from tests.conftest import ingest


def test_normalize_preserves_hash_case():
    assert normalize_link("https://t.me/+AbCdEf") == "https://t.me/+AbCdEf"
    assert normalize_link("t.me/joinchat/XyZ123") == "https://t.me/joinchat/XyZ123"
    assert normalize_link("https://t.me/MyChannel") == "https://t.me/mychannel"
    assert normalize_link("not a link") is None


def test_extract_multiple():
    text = "join t.me/+AbCdEf and https://t.me/joinchat/XYZ plus t.me/SomeChannel"
    assert extract_links(text) == [
        "https://t.me/+AbCdEf",
        "https://t.me/joinchat/XYZ",
        "https://t.me/somechannel",
    ]


def test_link_collector_never_auto_joins(app, source_id):
    message_id = ingest(app, source_id, text="see t.me/+AbCdEf", suffix="l1").message_id
    collector = LinkCollector(app.db)
    ids = collector.ingest_message(message_id, "see t.me/+AbCdEf")
    assert len(ids) == 1

    from mpp.database import Link, LinkMembership

    with app.db.session() as session:
        link = session.get(Link, ids[0])
        assert link.status == "discovered"
        assert link.joined_by_system is False
        assert session.query(LinkMembership).count() == 0

    from mpp.database import Account

    with app.db.session() as session:
        account_id = session.query(Account).first().id
    assert collector.record_manual_join(ids[0], account_id) is True
    with app.db.session() as session:
        link = session.get(Link, ids[0])
        assert link.status == "joined_manually"
        assert link.joined_by_system is False
        assert session.query(LinkMembership).count() == 1


def test_normalize_phone():
    assert normalize_phone("+98 912 123 4567") == "989121234567"
    assert normalize_phone("00989121234567") == "989121234567"
    assert normalize_phone("123") is None


def test_contact_add_and_export_formula_guard(app, tmp_path):
    manager = ContactManager(app.db)
    contact_id = manager.add("=CMD()", "+989121234567", tags=["vip"], dnt=True)
    assert contact_id > 0

    rows = manager.list()
    assert len(rows) == 1
    assert rows[0].dnt is True

    target = tmp_path / "contacts.csv"
    export_csv(rows, target)
    with target.open(encoding="utf-8-sig") as handle:
        records = list(csv.reader(handle))
    assert records[1][1] == "'=CMD()"
