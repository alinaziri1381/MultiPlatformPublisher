from __future__ import annotations

from mpp.platforms.telegram_joiner import link_for, parse_link


def test_parse_public_username_link():
    invite = parse_link("https://t.me/Aria_Autogalery")
    assert invite is not None
    assert invite.kind == "public"
    assert invite.value == "Aria_Autogalery"


def test_parse_private_invite_link():
    invite = parse_link("https://t.me/+AbCdEf12345")
    assert invite is not None
    assert invite.kind == "private"
    assert invite.value == "AbCdEf12345"


def test_parse_joinchat_link():
    invite = parse_link("t.me/joinchat/AbCdEf12345")
    assert invite is not None
    assert invite.kind == "private"


def test_parse_plain_username_and_at_sign():
    assert parse_link("@Aria_Autogalery").value == "Aria_Autogalery"
    assert parse_link("Aria_Autogalery").value == "Aria_Autogalery"


def test_parse_rejects_non_chat_links():
    assert parse_link("https://example.com/group") is None
    assert parse_link("") is None
    assert parse_link("https://t.me/c/2201010057") is None


def test_link_for_supergroup_id():
    assert link_for("-1004363404635") == "https://t.me/c/4363404635"
    assert link_for("@Aria_Autogalery") == "https://t.me/Aria_Autogalery"
    assert link_for("") == ""
