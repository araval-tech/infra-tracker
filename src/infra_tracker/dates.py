"""Date parsing helpers. All dates are stored as ISO strings (IST wall-clock, no tz)."""

from __future__ import annotations

import re
from datetime import date, datetime
from email.utils import parsedate_to_datetime

from dateutil import parser as dparser

_CPPP_FORMATS = ("%d-%b-%Y %I:%M %p", "%d-%b-%Y %H:%M", "%d-%b-%Y")


def parse_cppp(value: str | None) -> str | None:
    """'07-Nov-2026 03:55 PM' -> '2026-11-07T15:55'. Returns None for NA/blank."""
    if not value:
        return None
    v = re.sub(r"\s+", " ", value).strip()
    if not v or v.upper() in {"NA", "N/A", "-"}:
        return None
    for fmt in _CPPP_FORMATS:
        try:
            dt = datetime.strptime(v, fmt)
            return dt.strftime("%Y-%m-%dT%H:%M") if " " in v else dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def parse_rfc822(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return parsedate_to_datetime(value).strftime("%Y-%m-%dT%H:%M")
    except (TypeError, ValueError):
        return None


def parse_loose(value: str | None, dayfirst: bool = True) -> str | None:
    if not value:
        return None
    try:
        dt = dparser.parse(value, dayfirst=dayfirst, fuzzy=False)
    except (ValueError, OverflowError):
        return None
    return dt.strftime("%Y-%m-%d")


_MONTH_ONLY = re.compile(r"\d{4}-\d{2}")
PRECISIONS = ("month", "day", "datetime")


class PreciseDate(date):
    """A date that remembers how precise its source string was.

    Month-only values ('2027-03') become the first of the month with precision 'month', so they sort,
    compare and subtract like any date while callers can still tell (and show) that only the month is known."""

    precision: str

    def __new__(cls, year: int, month: int, day: int = 1, precision: str = "day"):
        obj = super().__new__(cls, year, month, day)
        obj.precision = precision if precision in PRECISIONS else "day"
        return obj

    def __repr__(self) -> str:
        return f"PreciseDate({self.iso()!r}, {self.precision!r})"

    def __reduce__(self):
        return (PreciseDate, (self.year, self.month, self.day, self.precision))

    def iso(self) -> str:
        """ISO string at the source precision: 'YYYY-MM' for month precision, else 'YYYY-MM-DD'."""
        return f"{self.year:04d}-{self.month:02d}" if self.precision == "month" else self.isoformat()

    def shifted(self, days: int) -> "PreciseDate":
        """self + days, keeping the precision (a month-only date stays month-only)."""
        d = date.fromordinal(self.toordinal() + days)
        return PreciseDate(d.year, d.month, 1 if self.precision == "month" else d.day, self.precision)


def precision(iso: str | None) -> str | None:
    """'month' for 'YYYY-MM', 'datetime' when a time is present, 'day' otherwise; None when not a date."""
    d = to_date(iso)
    return d.precision if d is not None else None


def to_date(iso: str | None) -> PreciseDate | None:
    """ISO date, datetime or month-only string -> PreciseDate (None when unparseable)."""
    if not iso:
        return None
    iso = iso.strip()
    if _MONTH_ONLY.fullmatch(iso):
        y, m = int(iso[:4]), int(iso[5:7])
        return PreciseDate(y, m, 1, "month") if 1 <= m <= 12 else None
    try:
        dt = datetime.fromisoformat(iso)
        return PreciseDate(dt.year, dt.month, dt.day, "datetime" if "T" in iso or " " in iso.strip() else "day")
    except ValueError:
        try:
            d = date.fromisoformat(iso[:10])
            return PreciseDate(d.year, d.month, d.day, "day")
        except ValueError:
            return None


def days_between(a: str | None, b: str | None) -> int | None:
    """a - b in days (month-only values count from the 1st); None when either is not a date."""
    da, dbb = to_date(a), to_date(b)
    if da is None or dbb is None:
        return None
    return (da - dbb).days


def day(iso: str | None) -> str | None:
    """'2026-06-03T15:34' -> '2026-06-03'; month-only '2024-03' is kept as is."""
    d = to_date(iso)
    return d.iso() if d else None


def fmt(iso: str | None) -> str:
    """Human format: '18 Dec 2025' (keeps time if present; 'Mar 2024' for month precision)."""
    if not iso:
        return "—"
    d = to_date(iso)
    if d is None:
        return iso
    if d.precision == "month":
        return d.strftime("%b %Y")
    if d.precision == "datetime":
        return datetime.fromisoformat(iso.strip()).strftime("%d %b %Y %H:%M")
    return d.strftime("%d %b %Y")


MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|january|february|march|april|june|july|august|september|october|november|december"
_DATE_PATTERNS = [
    # 12-Nov-2026, 12 Nov 2026, 12th November, 2026
    re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?[\s\-./]+({MONTHS})[a-z]*[\s\-.,/]+(\d{{4}})\b", re.I),
    # November 12, 2026
    re.compile(rf"\b({MONTHS})[a-z]*\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I),
    # 12.11.2026 / 12/11/2026
    re.compile(r"\b(\d{1,2})[./](\d{1,2})[./](20\d{2})\b"),
]
_MONTH_YEAR = re.compile(rf"\b({MONTHS})[a-z]*[\s,\-]+(20\d{{2}})\b", re.I)


def find_dates(text: str) -> list[tuple[str, int, int]]:
    """Return [(iso_date, start, end)] for explicit dates found in free text."""
    out: list[tuple[str, int, int]] = []
    for i, pat in enumerate(_DATE_PATTERNS):
        for m in pat.finditer(text):
            try:
                if i == 0:
                    dt = dparser.parse(f"{m.group(1)} {m.group(2)} {m.group(3)}", dayfirst=True)
                elif i == 1:
                    dt = dparser.parse(f"{m.group(2)} {m.group(1)} {m.group(3)}", dayfirst=True)
                else:
                    dt = datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            except (ValueError, OverflowError):
                continue
            if 1990 <= dt.year <= 2045:
                out.append((dt.strftime("%Y-%m-%d"), m.start(), m.end()))
    # month-year only (e.g. "by March 2027") when not part of a full date
    for m in _MONTH_YEAR.finditer(text):
        if any(s <= m.start() < e for _, s, e in out):
            continue
        try:
            dt = dparser.parse(f"1 {m.group(1)} {m.group(2)}")
        except (ValueError, OverflowError):
            continue
        out.append((dt.strftime("%Y-%m"), m.start(), m.end()))
    out.sort(key=lambda t: t[1])
    return out
