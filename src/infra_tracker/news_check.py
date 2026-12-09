"""The mechanical check of a news draft: every number and every date in it must be in the facts it was written from.

Runs before the checker prompt (news_ai.run_write). Deterministic, no model:
  numbers  every figure written with digits ("1,465", "4.85", "18", "2028") must be a number the facts give, in any
           of the ways the facts write it (commas or none; ₹ bn / mn / tn / lakh crore given as crore and back; a
           percentage with or without the sign). Numbers that are part of a date are checked as dates
  dates    every date ("20 November 2026", "13 January", "November 2026", "2026-11-20") must be a date the facts give:
           the same day and month (and year, when the draft names one); a month and year must be the month of a fact
           or be written in the facts; a year alone must appear in the facts
  privacy  the draft must not carry the withheld-name marker ("[name withheld]")
The answer is a list of problems {text, why}; empty means the draft passed.
"""
from __future__ import annotations

import json
import re
from typing import Iterable

from . import names

MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"), 1)}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
MONTHS["sept"] = 9
_MON = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DATE_PATTERNS = (
    # 20 November 2026, 20th Nov, 2026, 20-Nov-2026, 20 November
    re.compile(rf"(?i)\b(\d{{1,2}})(?:st|nd|rd|th)?[\s\-.]+({_MON})\.?(?:[\s\-.,]+(\d{{4}}))?\b"),
    # November 20, 2026 / November 20
    re.compile(rf"(?i)\b({_MON})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?"),
    # November 2026
    re.compile(rf"(?i)\b({_MON})\.?,?\s+(\d{{4}})\b"),
    # 2026-11-20 / 2026-11
    re.compile(r"\b(\d{4})-(\d{2})(?:-(\d{2}))?\b"),
    # 20.11.2026 / 20/11/2026 / 20-11-2026
    re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b"),
)
_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\w])")
_SCALE = re.compile(r"(?i)(\d[\d,]*(?:\.\d+)?)\s*(lakh crore|trillion|tn|billion|bn|million|mn|crore|cr|lakh)\b")
_TO_CRORE = {"lakh crore": 1e5, "trillion": 1e5, "tn": 1e5, "billion": 100.0, "bn": 100.0, "million": 0.1,
             "mn": 0.1, "crore": 1.0, "cr": 1.0, "lakh": 0.01}


def _norm(n: str) -> str:
    s = n.replace(",", "")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return (s.lstrip("0") or "0") if "." not in s else (s.lstrip("0") if not s.startswith("0.") else s) or "0"


def _strings(obj) -> Iterable[str]:
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        yield str(obj)


def _month(s: str) -> int:
    return MONTHS[s.lower().rstrip(".")[:3]]


def find_dates(text: str) -> list[tuple[int | None, int | None, int | None, int, int]]:
    """[(year, month, day, start, end)] for every date expression in `text`."""
    out, taken = [], []

    def free(a, b):
        return all(b <= x or a >= y for x, y in taken)

    for i, rx in enumerate(_DATE_PATTERNS):
        for m in rx.finditer(text):
            if not free(m.start(), m.end()):
                continue
            g = m.groups()
            try:
                if i == 0:
                    y, mo, d = (int(g[2]) if g[2] else None), _month(g[1]), int(g[0])
                elif i == 1:
                    y, mo, d = (int(g[2]) if g[2] else None), _month(g[0]), int(g[1])
                elif i == 2:
                    y, mo, d = int(g[1]), _month(g[0]), None
                elif i == 3:
                    y, mo, d = int(g[0]), int(g[1]), (int(g[2]) if g[2] else None)
                else:
                    y, mo, d = int(g[2]), int(g[1]), int(g[0])
            except (KeyError, ValueError):
                continue
            if not (1 <= mo <= 12) or (d is not None and not 1 <= d <= 31):
                continue
            taken.append((m.start(), m.end()))
            out.append((y, mo, d, m.start(), m.end()))
    return out


class Corpus:
    def __init__(self, texts: Iterable[str]):
        self.text = "\n".join(t for t in texts if t)
        self.numbers: set[str] = set()
        self.dates: set[tuple] = set()  # (y, m, d) with None for an unknown part
        self.years: set[int] = set()
        for y, mo, d, _a, _b in find_dates(self.text):
            self.dates.add((y, mo, d))
            if y:
                self.years.add(y)
        for m in _NUM.finditer(self.text):
            self.numbers.add(_norm(m.group(1)))
            v = m.group(1).replace(",", "")
            if re.fullmatch(r"(19|20)\d\d", v):
                self.years.add(int(v))
        # an amount in bn / mn / tn / lakh crore is also given in crore (and the other way round)
        for m in _SCALE.finditer(self.text):
            try:
                v = float(m.group(1).replace(",", "")) * _TO_CRORE[m.group(2).lower()]
            except (ValueError, KeyError):
                continue
            for x in (v, v / 100, v * 10, v / 1e5):  # crore, bn, mn, lakh crore
                for nd in (0, 1, 2):
                    self.numbers.add(_norm(f"{round(x, nd):.{nd}f}"))
        # percentages written as "-0.0" / "+16.2"
        self.numbers |= {n.lstrip("+-") for n in list(self.numbers)}

    def has_number(self, n: str) -> bool:
        k = _norm(n)
        if k in self.numbers:
            return True
        try:  # "1,465.00" written "1,465"; "4.85" written "4.9"? no: only trailing zeros are free
            f = float(k)
        except ValueError:
            return False
        return any(abs(float(x) - f) < 1e-9 for x in self.numbers if re.fullmatch(r"\d+(\.\d+)?", x))

    def has_date(self, y, mo, d) -> bool:
        for (fy, fm, fd) in self.dates:
            if fm != mo:
                continue
            if d is not None and fd != d:
                continue
            if y is not None and fy is not None and fy != y:
                continue
            if y is not None and fy is None and y not in self.years:
                continue
            return True
        return False


def corpus(facts_payload: dict) -> Corpus:
    """Every string of the writer's input (our facts, research facts, conflicts, sources, dates)."""
    return Corpus(_strings(facts_payload))


def article_texts(article: dict) -> list[tuple[str, str]]:
    """(where, text) for every text of a draft a reader sees."""
    out = [("headline", article.get("headline") or ""), ("dek", article.get("dek") or ""),
           ("lede", article.get("lede") or "")]
    for i, s in enumerate(article.get("sections") or [], 1):
        out.append((f"section {i} subhead", s.get("subhead") or ""))
        for j, p in enumerate(s.get("paragraphs") or [], 1):
            out.append((f"section {i} paragraph {j}", p))
    for k in article.get("key_facts") or []:
        out.append(("key fact", f"{k.get('label', '')}: {k.get('value', '')}"))
    for e in article.get("timeline") or []:
        out.append(("timeline", f"{e.get('date', '')}: {e.get('event', '')}"))
    pic = article.get("picture") or {}
    out.append(("picture", " ".join([pic.get("title") or "", *(pic.get("labels") or []), pic.get("caption") or ""])))
    return out


def check_article(article: dict, facts: Corpus) -> list[dict]:
    problems: list[dict] = []
    seen = set()

    def bad(where, text, why):
        k = (text, why)
        if k not in seen:
            seen.add(k)
            problems.append({"where": where, "text": text, "why": why})

    for where, text in article_texts(article):
        if names.MARKER in text or "name withheld" in text.lower():
            bad(where, text[:120], "the withheld-name marker must never be shown")
        spans = []
        for y, mo, d, a, b in find_dates(text):
            spans.append((a, b))
            if not facts.has_date(y, mo, d):
                bad(where, text[a:b], "date not in the facts")
        for m in _NUM.finditer(text):
            if any(a <= m.start() < b for a, b in spans):
                continue
            n = m.group(1)
            v = n.replace(",", "")
            if re.fullmatch(r"(19|20)\d\d", v):
                if int(v) not in facts.years:
                    bad(where, n, "year not in the facts")
                continue
            if not facts.has_number(n):
                ctx = text[max(0, m.start() - 30): m.end() + 30]
                bad(where, ctx.strip(), f"number {n} not in the facts")
    return problems


def summary(problems: list[dict]) -> str:
    return json.dumps(problems[:10], ensure_ascii=False)
