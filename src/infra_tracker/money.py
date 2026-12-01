"""Indian-format money parsing: '₹2,345.67 crore', 'Rs 23.4 cr', 'Rs. 500 lakh', '₹1.2 lakh crore',
'19,79,11,00,000' (plain rupees), Hindi 'करोड़' / 'लाख'. Everything is normalised to rupees."""

from __future__ import annotations

import re

UNITS = {
    "lakh crore": 1e12, "lakh crores": 1e12, "lac crore": 1e12,
    "crore": 1e7, "crores": 1e7, "cr": 1e7, "crs": 1e7, "करोड़": 1e7, "करोड": 1e7,
    "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "लाख": 1e5,
    "billion": 1e9, "bn": 1e9, "अरब": 1e9, "million": 1e6, "mn": 1e6, "thousand": 1e3,
}
_UNIT_ALT = "|".join(sorted((re.escape(u) for u in UNITS), key=len, reverse=True))
_CUR = r"(?:₹|rs\.?|inr|रु\.?|रुपये)"
# currency + number + optional unit  |  number + unit (unit required when no currency marker)
AMOUNT_RE = re.compile(
    rf"(?P<cur>{_CUR})\s*(?P<num>\d{{1,3}}(?:,\d{{2,3}})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(?P<unit>{_UNIT_ALT})?\b\.?"
    rf"|(?P<num2>\d{{1,3}}(?:,\d{{2,3}})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(?P<unit2>{_UNIT_ALT})\b\.?",
    re.I,
)


def to_rupees(number: str | float, unit: str | None) -> float | None:
    try:
        n = float(str(number).replace(",", ""))
    except ValueError:
        return None
    key = (unit or "").strip().rstrip(".")
    mult = UNITS.get(key.lower(), UNITS.get(key, 1.0)) if key else 1.0
    return round(n * mult, 2)


def parse_amounts(text: str, min_rupees: float = 1e5) -> list[dict]:
    """[{amount_inr, raw, unit, start, end}] for money amounts in free text.

    Bare numbers without a currency marker need a unit ('245 crore'); currency-marked numbers
    without a unit are taken as rupees. Amounts below `min_rupees` are ignored (fees, page numbers)."""
    out = []
    for m in AMOUNT_RE.finditer(text or ""):
        num = m.group("num") or m.group("num2")
        unit = m.group("unit") or m.group("unit2")
        val = to_rupees(num, unit)
        if val is None or val < min_rupees:
            continue
        out.append({"amount_inr": val, "raw": m.group(0).strip(), "unit": (unit or "rupees").lower(),
                    "start": m.start(), "end": m.end()})
    return out


def crore(amount_inr: float | None) -> str:
    if amount_inr is None:
        return "—"
    return f"₹{amount_inr / 1e7:,.2f} cr"
