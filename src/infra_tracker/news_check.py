"""The mechanical check of a news draft: every number and every date in it must be in the facts it was written from.

Runs before the checker prompt (news_ai.run_write). Deterministic, no model:
  numbers  every figure written with digits ("1,465", "4.85", "18", "2028") must be a number the facts give, in any
           of the ways the facts write it (commas or none; rounded to fewer decimals; ₹ bn / mn / tn / lakh crore given
           as crore and back; a percentage with or without the sign); a sum or a difference the facts do not state is
           refused. Numbers that are part of a date are checked as dates
  dates    every date ("20 November 2026", "13 January", "November 2026", "2026-11-20") must be a date the facts give:
           the same day and month (and year, when the draft names one); a month and year must be the month of a fact
           or be written in the facts; a year alone must appear in the facts
  privacy  the draft must not carry the withheld-name marker ("[name withheld]")
  outlets  no news outlet the research read is named or linked anywhere (text, key facts, timeline, sources);
           a reported (unconfirmed) claim is not the headline's main fact; every source is a primary or official
           document or our own page
The answer is a list of problems {text, why}; empty means the draft passed.
"""
from __future__ import annotations

import json
import re
from decimal import ROUND_HALF_UP, Decimal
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
    # 01/2029 (a month and year, as MoSPI's report writes them)
    re.compile(r"(?<![\d./-])(0?[1-9]|1[0-2])/(\d{4})\b"),
)
_NUM = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\w])")
# in the facts a number may be glued to its unit or code ("33kV", "15.4km", "D2C-05")
_NUM_LOOSE = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)")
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
                elif i == 4:
                    y, mo, d = int(g[2]), int(g[1]), int(g[0])
                else:
                    y, mo, d = int(g[1]), int(g[0]), None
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
        for m in _NUM_LOOSE.finditer(self.text):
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
        try:
            f = float(k)
        except ValueError:
            return False
        nd = len(k.split(".")[1]) if "." in k else 0
        for x in self.numbers:
            if not re.fullmatch(r"\d+(\.\d+)?", x):
                continue
            xd = len(x.split(".")[1]) if "." in x else 0
            # the same number, or a fact rounded to fewer decimals ("70.42%" written "70%", "₹4,920.97 crore" written
            # "₹4,921 crore", "km 13.829" written "km 13.8"); never a number made by sums or differences
            if abs(float(x) - f) < 1e-9 or (xd > nd and float(x) >= 1 and abs(float(
                    Decimal(x).quantize(Decimal(1).scaleb(-nd), rounding=ROUND_HALF_UP)) - f) < 1e-9):
                return True
        return False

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
        if s.get("note"):
            out.append((f"section {i} note", s["note"]))
        for j, p in enumerate(s.get("paragraphs") or [], 1):
            out.append((f"section {i} paragraph {j}", p))
        for j, b in enumerate(s.get("bullets") or [], 1):
            out.append((f"section {i} bullet {j}", b))
        for j, row in enumerate(((s.get("table") or {}).get("rows")) or [], 1):
            out.append((f"section {i} table row {j}", " | ".join(str(c) for c in row)))
    if (article.get("sign_off") or {}).get("text"):
        out.append(("sign-off", article["sign_off"]["text"]))
    for k in article.get("key_facts") or []:
        out.append(("key fact", f"{k.get('label', '')}: {k.get('value', '')}"))
    for e in article.get("timeline") or []:
        out.append(("timeline", f"{e.get('date', '')}: {e.get('event', '')}"))
    pic = article.get("picture")
    if pic:
        out.append(("picture", " ".join([pic.get("title") or "", *(pic.get("labels") or []), pic.get("caption") or ""])))
    return out


def check_article(article: dict, facts: Corpus, outlets: Iterable[str] = ()) -> list[dict]:
    problems: list[dict] = []
    seen = set()

    def bad(where, text, why):
        k = (text, why)
        if k not in seen:
            seen.add(k)
            problems.append({"where": where, "text": text, "why": why})

    # news outlets are read, never named or linked (owner, 09-Dec-2026)
    names_rx = [(o, re.compile(r"(?i)(?<![\w.])" + re.escape(o) + r"(?![\w])")) for o in outlets if o and len(o) > 3]
    for where, text in article_texts(article) + [("source", f"{s.get('name', '')} {s.get('url', '')}")
                                                  for s in article.get("sources") or []]:
        for o, rx in names_rx:
            if rx.search(text):
                bad(where, o, "a news outlet is named or linked")
        if where == "headline" and re.search(r"(?i)media reports?|reportedly|according to reports", text):
            bad(where, text[:120], "an unconfirmed (reported) claim as the headline's main fact")
    if ":" in (article.get("headline") or ""):
        bad("headline", article["headline"], "a colon-and-clause headline (house style)")
    if len(article.get("headline") or "") > 90:
        bad("headline", article["headline"], f"a headline of {len(article['headline'])} characters (at most 90)")
    for p in reads_like_a_person(article):
        bad(p["where"], p["text"], p["why"])
    for p in estimates(article):
        bad(p["where"], p["text"], p["why"])
    for i, s in enumerate(article.get("sections") or [], 1):
        for j, p in enumerate(s.get("paragraphs") or [], 1):
            n = sentences(p)
            if n > 3:
                bad(f"section {i} paragraph {j}", p[:100], f"a paragraph of {n} sentences (at most 3)")
    from .news_detect import official_source
    for s in article.get("sources") or []:
        u = s.get("url") or ""
        if u.startswith("http") and not official_source(u, "award") and "kaamchaluhai.in" not in u \
                and s.get("tier") not in ("court", "filing", "tracker"):
            bad("source", u, "a source that is not a primary or official document")
    # the article must keep at least one source the site shows (news_export._sources): 18-Dec-2026 a draft passed with
    # none, its writer having dropped an agency page our host list did not yet know
    shown = [s for s in article.get("sources") or [] if s.get("tier") in ("official", "court", "filing", "tracker")
             and (official_source(s.get("url"), "award") or "kaamchaluhai.in" in (s.get("url") or "")
                  or s.get("tier") in ("court", "filing"))]
    if not shown:
        bad("sources", "", "no source the site can show (an official page, a court record, a company filing or our "
                           "own page)")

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


# reads like a person (owner's review of preview-2026-12-09): brand attributions, lede length, hedges, process talk,
# repeated templated sentences
BRAND = re.compile(r"(?i)kaam chalu hai'?s? (?:records?|reading|count|analysis|builder index|calculation)|"
                   r"\bby our count\b|\bour (?:records?|count|analysis|builder index|calculation|data)\b|"
                   r"kaam chalu hai (?:works out|puts|counts|finds|found)")
HEDGE = re.compile(r"(?i)\breportedly\b|according to (?:media |news )?reports|\breports (?:say|said|suggest)|"
                   r"\bis (?:said|reported) to\b|\bwas reported\b")
PROCESS = re.compile(r"(?i)\b(?:began|begun|started|start) reading\b|\breading (?:this|the) record\b|\brounds? (?:it|this|the "
                     r"length|the figure)\b|\bchainage\b|\bdata ?lake\b|\bsnapshot\b|\bcrawl|\bscrap(?:e|ed|ing)\b|"
                     r"\bdatabase\b|\blook-?ups?\b|\bgeocod|\bnominatim\b|\boverpass\b|\bdata (?:glitch|issue|error)")
LEDE_MAX = 35


def _shape(sentence: str) -> str:
    """A sentence's shape: numbers and capitalised words (names) blanked, so templated repeats compare equal."""
    s = re.sub(r"[₹\d][\d,.]*(?:\s*(?:crore|km|cr|%))?", "#", sentence)
    s = re.sub(r"\b[A-Z][\w'’–-]*(?:\s+[A-Z][\w'’–-]*)*", "N", s)
    return re.sub(r"\s+", " ", s).strip().lower()


# a rough timeline from precedent (owner, 09-Dec-2026): an estimate of when a step could happen must say it is an
# estimate from past projects and show the precedent it rests on (a duration: "46 months", "about 4 years") in its
# section; every number in it is checked against the facts like any other (the precedent lines in our_analysis)
ESTIMATE = re.compile(r"(?i)\b(?:could|would|may|might|likely to)\s+(?:open|start|begin|finish|be (?:ready|done|"
                      r"finished|completed|signed|awarded|open)|run)\b[^.]*\b20[2-6]\d\b")
LABEL = re.compile(r"(?i)\b(?:rough(?:ly)?|estimate[ds]?|if [^.]{0,80}\b(?:pace|follows?|takes?)\b|at (?:the|its|that) pace)")
BASIS = re.compile(r"(?i)\b\d+(?:\.\d+)?\s*(?:–\s*\d+\s*)?(?:months?|years?)\b|\b(?:one|two|three|four|five|six|"
                   r"seven|eight|nine|ten)\s+(?:months?|years?)\b")


def estimates(article: dict) -> list[dict]:
    out = []
    for i, s in enumerate(article.get("sections") or [], 1):
        paras = list(s.get("paragraphs") or []) + list(s.get("bullets") or [])
        text = " ".join(paras)
        for j, p in enumerate(paras, 1):
            for m in ESTIMATE.finditer(p):
                sent = next((x for x in re.split(r"(?<=[.!?])\s+", p) if m.group(0)[:20] in x), p)
                if not LABEL.search(text):
                    out.append({"where": f"section {i} paragraph {j}", "text": sent[:140],
                                "why": "an estimate of when something could happen, not labelled as a rough estimate "
                                       "from past projects"})
                if not BASIS.search(text.replace(m.group(0), "")):
                    out.append({"where": f"section {i} paragraph {j}", "text": sent[:140],
                                "why": "an estimate with no visible basis: show the precedent it rests on (how long "
                                       "comparable projects took, from our_analysis)"})
    return out


def reads_like_a_person(article: dict) -> list[dict]:
    out = []
    body = [("dek", article.get("dek") or ""), ("lede", article.get("lede") or "")]
    for i, s in enumerate(article.get("sections") or [], 1):
        body += [(f"section {i} paragraph {j}", p) for j, p in enumerate(s.get("paragraphs") or [], 1)]
        body += [(f"section {i} bullet {j}", b) for j, b in enumerate(s.get("bullets") or [], 1)]
    text = " ".join(t for _w, t in body)
    n = len(BRAND.findall(text))
    if n > 2:
        out.append({"where": "article", "text": "; ".join(m.group(0) for m in BRAND.finditer(text))[:200],
                    "why": f"{n} brand attributions (\"our records\", \"Kaam Chalu Hai's records show\"): at most 2"})
    lede = article.get("lede") or ""
    if len(lede.split()) > LEDE_MAX:
        out.append({"where": "lede", "text": lede[:120], "why": f"a lede of {len(lede.split())} words (at most {LEDE_MAX})"})
    n = len(HEDGE.findall(text))
    if n > 2:
        out.append({"where": "article", "text": "reportedly / according to reports", "why": f"{n} hedges (at most 2)"})
    if re.search(r"(?i)(?:^|[.!?]\s+)according to (?:media |news )?reports", text):
        out.append({"where": "article", "text": "According to … reports", "why": "a sentence that opens with \"According to reports\""})
    for where, t in body:
        m = PROCESS.search(t)
        if m:
            out.append({"where": where, "text": t[max(0, m.start() - 40): m.end() + 40], "why": "process or database talk"})
    shapes: dict[str, list[str]] = {}
    for _where, t in body:
        for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z₹\d])", t):
            if len(sent.split()) >= 6:
                shapes.setdefault(_shape(sent), []).append(sent)
    for sh, sents in shapes.items():
        if len(sents) > 2:
            out.append({"where": "article", "text": sents[0][:120],
                        "why": f"the same sentence shape {len(sents)} times (templated); put the items in a table"})
    return out


_ABBR = frozenset("no nos rs ltd pvt ch km dr mr mrs ms smt shri sh st vs co sr jr nh sh. govt dept approx etc".split())


def sentences(p: str) -> int:
    """Sentences in a paragraph: an end mark followed by a capital, a digit, ₹ or a quote (or the end), not after an
    abbreviation ("No. 2062", "Ltd. Its")."""
    n = 0
    for m in re.finditer(r"[.!?][\"”’)]*(?=\s+[A-Z₹\d\"“]|\s*$)", p.strip()):
        word = re.search(r"([A-Za-z]+)\.?$", p.strip()[:m.start() + 1])
        if m.group(0).startswith(".") and word and word.group(1).lower() in _ABBR:
            continue
        n += 1
    return n


def summary(problems: list[dict]) -> str:
    return json.dumps(problems[:10], ensure_ascii=False)
