"""Convert a plain helper-group list into the export JSON `mpp import-destinations` reads.

Input line format (as produced by the owner):
    ``12. Some group title | -1001234567890 | https://t.me/c/1234567890``

Output: ``{"chats": {"list": [{"name", "type", "id", "left"}]}}`` with the *bare*
supergroup id, because ``cmd_import_destinations`` rebuilds ``-100<id>`` itself.

The converter never touches the database; it only writes the JSON file.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

LINE = re.compile(r"^\s*(\d+)\.\s*(?P<title>.*?)\s*\|\s*(?P<chat_id>-100\d+)\s*\|\s*(https://t\.me/c/(?P<bare>\d+))\s*$")

BLOCKED_KEYWORDS = [
    "طلا", "دلار", "ارز", "سکه", "تتر", "حباب", "کریپتو", "رمزارز",
    "فارکس", "alpari", "آلپاری", "وام", "سرمایه", "ماساژ", "دعا", "صیغه",
    "بسته بندی", "کار در منزل",
]


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: convert_helper_groups.py <input.txt> <output.json>")
        return 2
    source, target = Path(argv[1]), Path(argv[2])
    lines = source.read_text(encoding="utf-8").splitlines()

    chats: list[dict] = []
    seen: dict[str, str] = {}
    duplicates: list[str] = []
    malformed: list[str] = []
    blocked: list[str] = []
    mismatched: list[str] = []

    for raw in lines:
        if not raw.strip():
            continue
        match = LINE.match(raw)
        if not match:
            malformed.append(raw.strip()[:80])
            continue
        title = match.group("title").strip()
        chat_id = match.group("chat_id")
        if chat_id.lstrip("-")[3:] != match.group("bare"):
            mismatched.append(f"{chat_id} vs t.me/c/{match.group('bare')} ({title[:40]})")
        if chat_id in seen:
            duplicates.append(f"{chat_id} ({title[:40]}) == {seen[chat_id][:40]}")
            continue
        seen[chat_id] = title
        lowered = title.lower()
        if any(word.lower() in lowered for word in BLOCKED_KEYWORDS):
            blocked.append(f"{chat_id} {title[:60]}")
        chats.append(
            {
                "name": title,
                "type": "private_supergroup",
                "id": int(match.group("bare")),
                "left": False,
            }
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps({"chats": {"list": chats}}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )

    print(f"lines={len([l for l in lines if l.strip()])} chats={len(chats)}")
    print(f"malformed={len(malformed)} duplicates={len(duplicates)} id_mismatch={len(mismatched)}")
    print(f"blocked_by_existing_keywords={len(blocked)}")
    for label, rows in (
        ("malformed", malformed),
        ("duplicate", duplicates),
        ("id mismatch", mismatched),
        ("blocked", blocked),
    ):
        for row in rows:
            print(f"  {label}: {row}")
    print(f"written: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
