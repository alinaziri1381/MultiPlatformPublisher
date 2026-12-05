"""Persian formatting helpers for the studio app (no third-party deps)."""

from __future__ import annotations

from datetime import datetime, timedelta

_FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
_JALALI_MONTHS = (
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
)


def fa_digits(value: object) -> str:
    text = str(value)
    return text.translate(str.maketrans("0123456789", _FA_DIGITS))


def fa_int(value: object) -> str:
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        return fa_digits(value if value not in (None, "") else "—")
    return fa_digits(f"{number:,}")


def fa_money(value: object, *, unit: str = "تومان") -> str:
    if value in (None, ""):
        return "—"
    return f"{fa_int(value)} {unit}"


def _gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """Standard arithmetic conversion (1921-2121 range)."""
    g_days = (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)
    gy2 = gy + 1 if gm > 2 else gy
    days = (
        355666
        + 365 * gy
        + (gy2 + 3) // 4
        - (gy2 + 99) // 100
        + (gy2 + 399) // 400
        + gd
        + g_days[gm - 1]
    )
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30
    return jy, jm, jd


def jalali(dt: datetime) -> str:
    jy, jm, jd = _gregorian_to_jalali(dt.year, dt.month, dt.day)
    return f"{fa_digits(jd)} {_JALALI_MONTHS[jm - 1]} {fa_digits(jy)}"


def clock(dt: datetime) -> str:
    return fa_digits(f"{dt.hour:02d}:{dt.minute:02d}")


def parse_iso(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    text = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo else parsed


def timestamp(value: object, *, with_time: bool = True) -> str:
    dt = parse_iso(value)
    if dt is None:
        return "—"
    return f"{jalali(dt)} · {clock(dt)}" if with_time else jalali(dt)


def since(value: object) -> str:
    dt = parse_iso(value)
    if dt is None:
        return "—"
    delta = datetime.now() - dt
    if delta < timedelta(minutes=1):
        return "همین حالا"
    if delta < timedelta(hours=1):
        return f"{fa_digits(int(delta.total_seconds() // 60))} دقیقه پیش"
    if delta < timedelta(days=1):
        return f"{fa_digits(int(delta.total_seconds() // 3600))} ساعت پیش"
    return f"{fa_digits(delta.days)} روز پیش"


def duration(seconds: object) -> str:
    try:
        total = int(float(seconds or 0))
    except (TypeError, ValueError):
        return "—"
    if total <= 0:
        return "—"
    if total < 60:
        return f"{fa_digits(total)} ثانیه"
    if total < 3600:
        return f"{fa_digits(total // 60)} دقیقه"
    return f"{fa_digits(total // 3600)} ساعت"


def truncate(value: object, limit: int = 80) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
