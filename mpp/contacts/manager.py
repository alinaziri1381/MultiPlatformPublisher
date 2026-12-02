from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from ..database.clock import utcnow
from ..database.models import Contact, ContactSource


def normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) < 10 or len(digits) > 15:
        return None
    return digits


@dataclass(frozen=True)
class ContactRow:
    id: int
    display_name: str
    phone: str
    tags: tuple[str, ...]
    dnt: bool


class ContactManager:
    """Manual-only contact registry. No automatic phone extraction exists."""

    def __init__(self, db) -> None:
        self.db = db

    def add(self, display_name: str, phone: str, tags: Iterable[str] = (),
            dnt: bool = False, notes: str = "", source: str = "manual") -> int:
        normalized = normalize_phone(phone)
        if normalized is None:
            raise ValueError(f"invalid phone number: {phone!r}")
        tag_list = list(dict.fromkeys(t.strip() for t in tags if t.strip()))

        with self.db.session() as session:
            existing = (
                session.query(Contact).filter(Contact.normalized_phone == normalized).first()
            )
            if existing is not None:
                raise ValueError("a contact with this phone number already exists")
            contact = Contact(
                display_name=display_name.strip(),
                normalized_phone=normalized,
                tags_json=json.dumps(tag_list, ensure_ascii=False),
                dnt=bool(dnt),
                notes=notes,
            )
            session.add(contact)
            session.flush()
            session.add(ContactSource(contact_id=contact.id, source=source, detail="manual entry"))
            session.commit()
            return contact.id

    def list(self, limit: int = 100, *, exclude_dnt: bool = False) -> list[ContactRow]:
        with self.db.session() as session:
            query = session.query(Contact)
            if exclude_dnt:
                query = query.filter(Contact.dnt.is_(False))
            rows = query.order_by(Contact.id).limit(limit).all()
            return [
                ContactRow(
                    id=r.id,
                    display_name=r.display_name,
                    phone=r.normalized_phone,
                    tags=tuple(_parse_tags(r.tags_json)),
                    dnt=bool(r.dnt),
                )
                for r in rows
            ]

    def set_dnt(self, contact_id: int, value: bool) -> bool:
        with self.db.session() as session:
            contact = session.get(Contact, contact_id)
            if contact is None:
                return False
            contact.dnt = bool(value)
            contact.updated_at = utcnow()
            session.commit()
        return True


def _parse_tags(raw: str) -> list[str]:
    try:
        value = json.loads(raw or "[]")
        return [str(x) for x in value]
    except (TypeError, ValueError):
        return []


def _guard_formula(value: str) -> str:
    if value and value[0] in "=+-@\t\r":
        return "'" + value
    return value


def export_csv(rows: Iterable[ContactRow], path: Path, *, exclude_dnt: bool = False) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["id", "display_name", "phone", "tags", "dnt"])
        for row in rows:
            if exclude_dnt and row.dnt:
                continue
            writer.writerow([
                row.id,
                _guard_formula(row.display_name),
                _guard_formula(row.phone),
                _guard_formula("|".join(row.tags)),
                "yes" if row.dnt else "no",
            ])
            count += 1
    return count


def export_xlsx(rows: Iterable[ContactRow], path: Path, *, exclude_dnt: bool = False) -> int:
    try:
        from openpyxl import Workbook
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("openpyxl is not installed; run: pip install openpyxl") from exc

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "contacts"
    sheet.append(["id", "display_name", "phone", "tags", "dnt"])
    count = 0
    for row in rows:
        if exclude_dnt and row.dnt:
            continue
        excel_row = count + 2
        sheet.cell(row=excel_row, column=1, value=row.id)
        name_cell = sheet.cell(row=excel_row, column=2, value=_guard_formula(row.display_name))
        name_cell.number_format = "@"
        phone_cell = sheet.cell(row=excel_row, column=3, value=str(_guard_formula(row.phone)))
        phone_cell.number_format = "@"  # Force Text format so Excel never shows 9.89E+11
        tags_cell = sheet.cell(row=excel_row, column=4, value=_guard_formula("|".join(row.tags)))
        tags_cell.number_format = "@"
        sheet.cell(row=excel_row, column=5, value="yes" if row.dnt else "no")
        count += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return count
