"""Every group/channel of the owner's personal Telegram account.

Two sources, one row shape:

* live account scan (Telethon) — the real list of groups and channels the
  logged-in account belongs to, with a usable link (`t.me/<username>`, and a
  freshly created invite link for a private chat when the account is an admin);
* a Telegram Desktop JSON export (`result.json`) — offline, read-only, works
  without logging in. The export carries no usernames, so any `t.me` link is
  taken from the chat's own messages and the account bio.

Secrets policy: nothing here prints or logs a phone number, login code, api
hash or session string. A row only carries public titles, ids and links.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# A public t.me link or an invite link (t.me/+hash, t.me/joinchat/hash).
_LINK_RE = re.compile(
    r"(?:https?://)?(?:www\.)?t(?:elegram)?\.me/"
    r"(?:(?P<invite>joinchat/|\+)(?P<hash>[A-Za-z0-9_-]{8,})"
    r"|(?P<username>[A-Za-z][A-Za-z0-9_]{3,}))",
    re.IGNORECASE,
)

# Export chat type -> (kind, is_supergroup_like)
EXPORT_KINDS: dict[str, tuple[str, bool]] = {
    "public_supergroup": ("group", True),
    "private_supergroup": ("group", True),
    "public_channel": ("channel", True),
    "private_channel": ("channel", True),
    "public_group": ("group", False),
    "private_group": ("group", False),
}

KIND_FA = {"group": "گروه", "channel": "کانال", "chat": "گفتگو"}

# Export files can be hundreds of megabytes; only the chat list is needed.
MAX_EXPORT_BYTES = 400 * 1024 * 1024
# Per chat: how many messages are searched for a t.me link.
MESSAGE_SCAN_LIMIT = 250


class ExportError(ValueError):
    """The file is not a usable Telegram Desktop JSON export."""


def mask_phone(value: str) -> str:
    digits = "".join(ch for ch in (value or "") if ch.isdigit() or ch == "+")
    if len(digits) < 6:
        return "***" if digits else ""
    return f"{digits[:4]}***{digits[-2:]}"


def message_text(value: Any) -> str:
    """Telegram export text is a string or a list of entity fragments."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or ""))
        return "".join(parts)
    return ""


def links_in(text: str) -> tuple[list[str], list[str]]:
    """(public links, invite links) found in one blob of text."""
    public: list[str] = []
    invite: list[str] = []
    for match in _LINK_RE.finditer(text or ""):
        token = match.group("hash")
        if match.group("invite"):
            link = f"https://t.me/+{token}"
            if link not in invite:
                invite.append(link)
        else:
            name = match.group("username")
            if name.lower() in {"joinchat", "c", "s", "addstickers", "share"}:
                continue
            link = f"https://t.me/{name}"
            if link not in public:
                public.append(link)
    return public, invite


def is_public_link(link: str) -> bool:
    """A link anyone can open (t.me/c/... only works for existing members)."""
    return bool(link) and "/c/" not in link


def summarize(rows: Iterable[dict[str, Any]]) -> dict[str, int]:
    counts = {"total": 0, "group": 0, "channel": 0, "with_link": 0, "public": 0}
    for row in rows:
        counts["total"] += 1
        kind = str(row.get("kind") or "group")
        counts[kind] = counts.get(kind, 0) + 1
        if row.get("link"):
            counts["with_link"] += 1
        if is_public_link(str(row.get("link") or "")):
            counts["public"] += 1
    return counts


def filter_rows(rows: Iterable[dict[str, Any]], *, needle: str = "",
                include_left: bool = False) -> list[dict[str, Any]]:
    """The rows the page shows for one search text and the left-chats box.

    One definition for the filter and the summary, so the count above the
    table can never disagree with the table itself.
    """
    text = (needle or "").strip().casefold()
    shown: list[dict[str, Any]] = []
    for row in rows:
        if not include_left and row.get("left"):
            continue
        if text and not any(
            text in str(row.get(field) or "").casefold()
            for field in ("title", "link", "external_id")
        ):
            continue
        shown.append(row)
    return shown


def chat_external_id(chat_id: int, is_supergroup: bool) -> str:
    """Bot API id for a chat (the export stores the bare id)."""
    return f"-100{chat_id}" if is_supergroup else f"-{chat_id}"


def _export_chat_row(chat: dict[str, Any], *, left: bool) -> dict[str, Any] | None:
    chat_id = chat.get("id")
    if not isinstance(chat_id, int) or isinstance(chat_id, bool):
        return None
    chat_type = str(chat.get("type") or "")
    mapping = EXPORT_KINDS.get(chat_type)
    if mapping is None:
        return None
    kind, is_supergroup = mapping
    title = str(chat.get("name") or chat.get("title") or "").strip() or f"chat {chat_id}"
    username = str(chat.get("username") or "").strip().lstrip("@")

    public: list[str] = []
    invite: list[str] = []
    for message in (chat.get("messages") or [])[-MESSAGE_SCAN_LIMIT:]:
        if not isinstance(message, dict):
            continue
        found_public, found_invite = links_in(message_text(message.get("text")))
        public += [link for link in found_public if link not in public]
        invite += [link for link in found_invite if link not in invite]

    if username:
        link = f"https://t.me/{username}"
        note = "عمومی"
    elif public:
        link = public[0]
        note = "لینک از متن پیام‌ها"
    elif is_supergroup:
        link = f"https://t.me/c/{chat_id}"
        note = "خصوصی — برای اعضا؛ با ورود به اکانت لینک دعوت بساز"
    else:
        link = ""
        note = "گروه خصوصی بدون یوزرنیم"

    return {
        "title": title,
        "kind": kind,
        "external_id": chat_external_id(chat_id, is_supergroup),
        "link": link,
        "username": username,
        "extra_links": public[1:] + invite,
        "members": 0,
        "note": note + (" — خروج از گروه" if left else ""),
        "left": left,
        "source": "export",
    }


def read_export(path: str | Path) -> dict[str, Any]:
    """Parse a Telegram Desktop JSON export into group/channel rows."""
    file = Path(path)
    if not file.exists():
        raise ExportError(f"فایل اکسپورت پیدا نشد: {file}")
    if file.stat().st_size > MAX_EXPORT_BYTES:
        raise ExportError("فایل اکسپورت بسیار بزرگ است؛ فقط فهرست گفتگوها را خروجی بگیرید")
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ExportError(f"خواندن فایل اکسپورت ممکن نشد: {exc}") from exc
    if not isinstance(data, dict):
        raise ExportError("ساختار فایل اکسپورت معتبر نیست")

    personal = data.get("personal_information") or {}
    bio = str(personal.get("bio") or "")
    bio_public, bio_invite = links_in(bio)

    rows: dict[str, dict[str, Any]] = {}
    for section, left in (("chats", False), ("left_chats", True)):
        block = data.get(section) or {}
        chats = block.get("list") if isinstance(block, dict) else block
        for chat in chats or []:
            if not isinstance(chat, dict):
                continue
            row = _export_chat_row(chat, left=left)
            if row is None:
                continue
            previous = rows.get(row["external_id"])
            if previous is not None and not left:
                continue  # a chat listed in both sections stays "joined"
            rows[row["external_id"]] = row

    result = sorted(rows.values(), key=lambda row: row["title"].casefold())
    counts = summarize(result)
    return {
        "ok": True,
        "source": "export",
        "path": str(file),
        "rows": result,
        "counts": counts,
        "account": {
            "name": " ".join(
                part
                for part in (
                    str(personal.get("first_name") or ""),
                    str(personal.get("last_name") or ""),
                )
                if part
            ).strip(),
            "username": str(personal.get("username") or "").lstrip("@"),
            "phone_masked": mask_phone(str(personal.get("phone_number") or "")),
            "bio": bio,
        },
        "bio_links": bio_public + bio_invite,
    }


async def _scan(config, *, limit: int = 0, include_channels: bool = True,
                create_invites: bool = False) -> dict[str, Any]:
    from .telegram_session import _describe, build_client

    client = build_client(config)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            from .telegram_session import SessionNotConfigured

            raise SessionNotConfigured("سشن اکانت شخصی مجاز نیست؛ اول با شماره وارد شوید")
        account = await _describe(client)
        rows: list[dict[str, Any]] = []
        async for dialog in client.iter_dialogs(limit=limit or None):
            entity = dialog.entity
            broadcast = bool(getattr(entity, "broadcast", False))
            megagroup = bool(getattr(entity, "megagroup", False))
            is_group = bool(getattr(dialog, "is_group", False) or megagroup or broadcast)
            if not is_group:
                continue
            if broadcast and not include_channels:
                continue
            chat_id = int(getattr(entity, "id", 0) or 0)
            username = str(getattr(entity, "username", "") or "")
            is_supergroup = megagroup or broadcast
            if username:
                link, note = f"https://t.me/{username}", "عمومی"
            elif is_supergroup:
                link, note = f"https://t.me/c/{chat_id}", "خصوصی — فقط اعضا"
            else:
                link, note = "", "گروه خصوصی بدون یوزرنیم"
            if create_invites and not username and is_supergroup:
                from telethon.tl.functions.messages import ExportChatInviteRequest

                try:
                    link = str(await client(ExportChatInviteRequest(entity)))
                    note = "لینک دعوت ساخته شد"
                except Exception as exc:  # noqa: BLE001 - needs admin rights
                    note = f"ساخت لینک دعوت نشد: {type(exc).__name__}"
            rows.append(
                {
                    "title": str(getattr(dialog, "title", "") or ""),
                    "kind": "channel" if broadcast else "group",
                    "external_id": chat_external_id(chat_id, is_supergroup),
                    "link": link,
                    "username": username,
                    "extra_links": [],
                    "members": int(getattr(entity, "participants_count", 0) or 0),
                    "note": note,
                    "left": False,
                    "source": "account",
                }
            )
        rows.sort(key=lambda row: row["title"].casefold())
    finally:
        try:
            await client.disconnect()
        except Exception:
            log.debug("account scan client did not disconnect cleanly", exc_info=True)

    counts = summarize(rows)
    return {
        "ok": True,
        "source": "account",
        "rows": rows,
        "counts": counts,
        "account": {
            "name": account.get("name", ""),
            "username": account.get("username", ""),
            "phone_masked": account.get("phone_masked", ""),
        },
        "bio_links": [],
    }


def scan_account(config, *, limit: int = 0, include_channels: bool = True,
                 create_invites: bool = False) -> dict[str, Any]:
    """Log in with the stored personal session and list every group/channel."""
    from .telegram_session import SessionNotConfigured, _require_config

    try:
        _require_config(config)  # fail closed without api_id/api_hash
    except SessionNotConfigured as exc:
        raise SessionNotConfigured(
            "ورود به اکانت نیاز به شناسهٔ اپلیکیشن تلگرام دارد و این یک تنظیم یک‌بارهٔ "
            "مالک است (نه مشتری): فعال‌سازی در پنل «اعتبارنامه‌های API» یا با "
            "`python -m mpp credentials add --label app --api-id … --api-hash …` "
            "(جفت را از my.telegram.org → API development tools بگیر). پس از آن، "
            "هر مشتری فقط شماره و کد تأیید را وارد می‌کند."
        ) from exc
    return asyncio.run(
        _scan(
            config,
            limit=limit,
            include_channels=include_channels,
            create_invites=create_invites,
        )
    )


def rows_to_lines(rows: Iterable[dict[str, Any]], *, with_link_only: bool = True) -> list[str]:
    """`title | external_id | link` lines `App.import_destinations` understands."""
    lines: list[str] = []
    for row in rows:
        link = str(row.get("link") or "").strip()
        if with_link_only and not link:
            continue
        external_id = str(row.get("external_id") or "").strip()
        if not external_id and not link:
            continue
        # A pipe inside the title would split the import line wrongly.
        title = " ".join(str(row.get("title") or "").split()).replace("|", " ")
        lines.append(f"{title} | {external_id or link} | {link}".strip(" |"))
    return lines


def rows_to_csv(rows: Iterable[dict[str, Any]]) -> str:
    """CSV text (written with a BOM by the caller so Excel shows Persian)."""
    import csv
    import io

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["عنوان", "نوع", "شناسه", "لینک", "اعضا", "یادداشت", "منبع"])
    for row in rows:
        writer.writerow(
            [
                row.get("title", ""),
                KIND_FA.get(str(row.get("kind")), str(row.get("kind") or "")),
                row.get("external_id", ""),
                row.get("link", ""),
                row.get("members", 0) or "",
                row.get("note", ""),
                "اکانت" if row.get("source") == "account" else "اکسپورت",
            ]
        )
    return buffer.getvalue()
