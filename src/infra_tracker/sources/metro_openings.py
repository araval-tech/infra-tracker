"""What official text says is open: whole-line statements and dated section openings. Rules only, never an LLM.

Read from PIB releases, Parliament answers and corporation pages (never news, never Wikipedia). A section never
makes a whole line open: a status "operational" is written only when the words name the whole line or corridor.

  whole line    "The 82.15 Km long ... Delhi-Ghaziabad-Meerut RRTS corridor (which includes 23 km of Meerut metro
                network on same infrastructure) has become fully operational since February, 2026"
                -> status operational + operational_km 82.15 for the corridor; operational_km 23 for the line the
                bracket names (its share of the corridor: a length, not a status)
  a section     "Phase-I in Kochi from Aluva to Petta, covering a length of 25.6 Km ... is fully operational"
                -> operational_km 25.6 {from, to}: the two places are not the line's two ends, so no status
  end to end    "... to allow seamless and end to end travel through Delhi Metro's longest corridor of 59 kilometers
                between Majlis Park and Shiv Vihar" in a release about an opening, both ends of the line named
                -> status operational + operational_km 59
  dedication    title "... dedicates Delhi–Meerut Namo Bharat Corridor to the Nation": status operational when the
                words name the whole corridor (no section / stretch / priority / extension word, no "from A to B")
                and no sentence of the release opens only a section of it. The length opened is taken from the body
                when a sentence states it, never assumed.
                title "... dedicates 'Nagpur Metro Phase I' to the nation" (a project of several lines): a line is
                called operational only when the release also runs trains between that line's two ends
                ("flagged off two metro trains - from Khapri to Automotive Square (Orange Line) and from ...")
  dated section "inaugurated the extended stretch of North-South Metro from Noapara to Dakshineswar (4.1 Km length)
                on 22.02.2021", "a section of 3.0 km from Patliputra Bus Terminal to Bhootnath has been
                operationalised on 06.10.2025" -> opened {date, from, to, km}
  several lines "inaugurated the Namo Bharat Rapid Rail and the Meerut Metro route today" -> one opening per line

Parliament answers are read from their ANSWER line on (a question's own words are never a fact), with the PDF's
wrapped lines joined into paragraphs first. Every fact carries the sentence it was read from; `metro_extract.verify`
then checks that the sentence is in the stored document and carries the figure / date.
"""

from __future__ import annotations

import re

from ..dates import parse_loose
from . import metro_catalogue as mc
from . import metro_extract as mx

SOURCES = ("metro_pib", "metro_sansad", "metro_corp")

_MONTH = (r"(?:january|february|march|april|may|june|july|august|september|october|november|december|"
          r"jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)")
_MONTH_NUM = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10,
              "nov": 11, "dec": 12}
# written before the verb in the same clause: a plan, a question or a denial, not a report
_NOT_YET = re.compile(r"\b(?:not|yet|to\s+be|will|shall|would|likely|expected|targets?|targeted|planned|proposed|"
                      r"scheduled|whether|once|until|unless|by\s+when|if)\b", re.I)
_FULLY = re.compile(r"\b(?:has|have)\s+(?:now\s+|since\s+)?become\s+fully\s+operational\b|"
                    r"\b(?:is|are)\s+(?:now\s+)?fully\s+operational\b|"
                    r"\b(?:has|have)\s+been\s+(?:fully\s+(?:commissioned|operationali[sz]ed)|made\s+fully\s+operational)\b",
                    re.I)
# 'North South Corridor of Lucknow Metro from CCS Airport to Munshi Pulia was completed in March, 2019 and the project
# is currently operational': the whole line only when both of its ends are the two places named
_COMPLETED_RUNNING = re.compile(r"\b(?:was|were|has\s+been|have\s+been)\s+(?:completed|commissioned)\b[^.;]{0,60}?\b(?:and|,)\s+"
                                r"(?:the\s+)?(?:project|corridor|line|it)\s+is\s+(?:currently|presently|now)\s+operational\b", re.I)
# a row of a status table whose cells run over several lines: '6 Navi Mumbai Metro Line- 1 (Belapur-Pendhar) 11.10
# ₹3,064 Fully Operational since November, 2023' (number, name, length, cost, then the words in place of a progress %)
_ROW_FULLY = re.compile(rf"(?<![\d.,])\d{{1,2}}\s+(?P<name>[A-Z][^%₹]{{8,150}}?)\s+(?P<km>\d{{1,3}}(?:\.\d+)?)\s+₹?\s?\d[\d,]*(?:\.\d+)?\s+"
                        rf"(?:\(Revised\)\s+)?Fully\s+Operational\s+since\s+(?P<m>{_MONTH})[a-z]*,?\s+(?P<y>(?:19|20)\d\d)\b", re.I)
_SECTION_DONE = re.compile(r"(?P<a>[A-Z][\w.'’/]*(?:\s+[A-Z][\w.'’/]*){0,4})\s*[-–]\s*(?P<b>[A-Z][\w.'’/]*(?:\s+[A-Z][\w.'’/]*){0,4})\s*"
                           r"\(\s*(?P<km>\d{1,3}(?:\.\d+)?)\s*km\s*\)\s+(?P<verb>(?:has|have)\s+(?:already\s+)?been\s+"
                           r"(?:commissioned|operationali[sz]ed|opened))\b", re.I)
_END_TO_END = re.compile(r"\bend[- ]to[- ]end\s+(?:travel|connectivity|journeys?|services?|operations?|run)\b", re.I)
_SINCE = re.compile(rf"\bsince\s+({_MONTH})[a-z]*,?\s+((?:19|20)\d\d)\b", re.I)
_SECTION_WORD = re.compile(r"\b(?:sections?|stretch(?:es)?|phase|extension|extended|priority|reach|portion|part|link)\b",
                           re.I)
_PAIR = re.compile(r"\b(?:from|between)\s+(?P<a>[A-Z][\w .'’/-]{1,45}?)\s+(?:to|and)\s+(?P<b>[A-Z][\w.'’/-]*(?:\s+[A-Z][\w.'’/-]*){0,4})")
_INCLUDES = re.compile(r"\bincludes?\s+(?P<km>\d{1,3}(?:\.\d+)?)\s*(?:km|kms|kilomet(?:er|re)s?)\s+of\s+(?P<what>[^()]{3,90})",
                       re.I)
_DEDICATES = re.compile(r"\bdedicat(?:es|ed)\s+(?P<obj>[^.;]{3,140}?)\s+to\s+the\s+nation\b", re.I)
_OPEN_VERB = re.compile(r"\binaugurat(?:ed|es)\b|\bflag(?:s|ged)\s+off\b|\bdedicat(?:ed|es)\b|\bopened\b|\bcommissioned\b|"
                        r"\boperationali[sz]ed\b|\bmade\s+operational\b|\bthrown\s+open\b", re.I)
_FULL_DATE = re.compile(rf"(?<![\d.])(?:\d{{1,2}}[./-]\d{{1,2}}[./-](?:19|20)\d\d|\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}[a-z]*,?\s+"
                        rf"(?:19|20)\d\d|{_MONTH}[a-z]*\s+\d{{1,2}}(?:st|nd|rd|th)?,\s*(?:19|20)\d\d)(?![\d])", re.I)
_METRO_WORD = re.compile(r"metro|rrts|namo bharat|rapid|corridor|\bline\b|section|stretch", re.I)
# a work begun, tested or handed over is not a section opened to passengers
_WORKS = re.compile(r"\b(?:construction|civil|tunnell?ing|piling)\s+works?\b|\bworks?\s+(?:on|of|for|at)\b|ground[- ]?breaking|"
                    r"\btrial\b|\btender|\bcontract\b|\bdepot\s+(?:was|has)\b", re.I)
_FOUNDATION = re.compile(r"foundation\s+stone|bhoomi|\blaid\b|\blays\b|\blay\b", re.I)
_PAGE_MARK = re.compile(r"^(?:[.…*\-–—_\s/]+|…?\s*\d+\s*/-|-\s*\d+\s*-|contd\.?.*)$", re.I)
_REPLY_PART = re.compile(r"^\(?[a-z]\)\s*(?:(?:to|&|and)\s*\(?[a-z]\)\s*)?:")


# ---------------------------------------------------------------------------
# text
# ---------------------------------------------------------------------------

def flow(text: str) -> str:
    """A Parliament PDF's wrapped lines as paragraphs: lines are joined until a blank line, a page mark ('…2/-',
    '-2-') or the start of a reply part ('(a):', '(b) to (e):')."""
    paras: list[str] = []
    cur: list[str] = []
    for raw in (text or "").splitlines():
        line = " ".join(raw.split())
        if not line or _PAGE_MARK.match(line):
            if cur:
                paras.append(" ".join(cur))
                cur = []
            continue
        if cur and _REPLY_PART.match(line):
            paras.append(" ".join(cur))
            cur = []
        cur.append(line)
    if cur:
        paras.append(" ".join(cur))
    return "\n".join(paras)


def answer_part(body: str) -> str:
    """A Parliament answer without its question: the text after the 'ANSWER' line ('' when there is none)."""
    lines = (body or "").splitlines()
    start = next((i for i, l in enumerate(lines) if re.match(r"^\s*ANSWER\b", l)), None)
    return "\n".join(lines[start + 1:]) if start is not None else ""


def narrative(doc: dict) -> list[str]:
    """The sentences these rules read (at most 900 characters each; longer runs are table text)."""
    body = doc.get("body") or ""
    if doc.get("source") == "metro_sansad":
        body = flow(answer_part(body))
    return [s for s in mx.sentences(body) if 20 <= len(s) <= 900]


def _no_brackets(s: str) -> str:
    prev = None
    while prev != s:
        prev, s = s, re.sub(r"\([^()]*\)", " ", s)
    return " ".join(s.split())


def _clause_before(s: str, pos: int) -> str:
    return re.split(r"[;:]|\.\s", s[:pos])[-1]


def _lines_named(cat: mc.Catalogue, text: str, systems: list[str]) -> list[mc.Line]:
    return [l for l in cat.lines.values() if l.system in systems and mc.line_mentioned(cat, l.id, text)]


def _alias_hits(line: mc.Line, text: str) -> int:
    t = mc.norm_name(text)
    return sum(1 for a in line.aliases if re.search(a, t))


def _one_line(cat: mc.Catalogue, text: str, systems: list[str]) -> mc.Line | None:
    """The single line a text names; among several, the one more of whose own names it uses ('North-South Metro from
    Noapara to Dakshineswar' is the Blue Line, although Noapara is also an end of the Yellow Line)."""
    cands = _lines_named(cat, text, systems)
    if len(cands) <= 1:
        return cands[0] if cands else None
    scored = sorted(((_alias_hits(l, text), l) for l in cands), key=lambda x: -x[0])
    return scored[0][1] if scored[0][0] > scored[1][0] else None


def ends_named(line: mc.Line, text: str) -> bool:
    """Both ends of the line are written in the text."""
    t = mc.norm_name(text)
    terms = [mc.norm_name(x.split("(")[0]) for x in line.termini if x and x != "several"]
    return len(terms) == 2 and all(x and x in t for x in terms)


def ends_named_loosely(line: mc.Line, a: str, b: str) -> bool:
    """The two places are the line's two ends, written a little differently ('CCS Airport' for 'CCS International
    Airport', 'Munshi Pulia' for 'Munshipulia'): every word of the place is a word of that end, or they are the same
    letters."""
    def same(place: str, end: str) -> bool:
        p, e = mc.norm_name(place), mc.norm_name(end.split("(")[0])
        if not p or not e:
            return False
        return p.replace(" ", "") == e.replace(" ", "") or (len(p) >= 5 and set(p.split()) <= set(e.split()))
    ends = [x for x in line.termini if x and x != "several"]
    return len(ends) == 2 and ((same(a, ends[0]) and same(b, ends[1])) or (same(a, ends[1]) and same(b, ends[0])))


def completed_and_running_facts(doc: dict, cat: mc.Catalogue, sents: list[str], doc_systems: list[str]) -> list[dict]:
    pub = (doc.get("published_at") or "")[:10] or None
    out = []
    for s in sents:
        main = _no_brackets(s)
        m = _COMPLETED_RUNNING.search(main)
        pair = _pair(main[: m.start()]) if m else None
        if not m or pair is None or _NOT_YET.search(_clause_before(main, m.start())):
            continue
        line = _one_line(cat, main[: m.end()], cat.systems_in_text(main) or doc_systems)
        if line is None or not (ends_named(line, main) or ends_named_loosely(line, *pair)):
            continue  # a section completed and running: never the whole line
        out.append(_fact(f"line:{line.id}", "status", {"text": "operational"}, s, as_of=pub, confidence=0.75,
                         note="the whole line is named by its two ends: completed and currently operational"))
    return out


def stretch_of_another_line(cat: mc.Catalogue, line: mc.Line, a: str, b: str) -> bool:
    """Both ends of the stretch are places of another line of the system and not both of this one: 'Baranagar -
    Dakshineshwar (2 km) has been commissioned' under the Pink Line's corridor row is the Blue Line's Dakshineswar
    extension (shared track), never the Pink Line's opening (RC7)."""
    if mc.place_on_line(line, a) and mc.place_on_line(line, b):
        return False
    return any(mc.place_on_line(o, a) and mc.place_on_line(o, b) for o in cat.lines.values()
               if o.system == line.system and o.id != line.id)


def section_commissioned_facts(doc: dict, cat: mc.Catalogue, sents: list[str], doc_systems: list[str]) -> list[dict]:
    """'(iii) New Garia - Belaghata - Dum Dum Airport (32 km): New Garia - Belaghata (9.8 km) has been commissioned and
    balance work ... has been taken up': the open length of a section, for the line the sentence names. Never a status."""
    pub = (doc.get("published_at") or "")[:10] or None
    out = []
    for s in sents:
        for m in _SECTION_DONE.finditer(s):
            if _NOT_YET.search(_clause_before(s, m.start("verb"))):
                continue
            line = _one_line(cat, s[: m.end()], cat.systems_in_text(s) or doc_systems)
            km = float(m.group("km"))
            if line is None or not 0 < km <= 60:
                continue
            a, b = m.group("a").strip(" -–"), m.group("b").strip(" -–")
            if stretch_of_another_line(cat, line, a, b):
                continue
            out.append(_fact(f"line:{line.id}", "operational_km",
                             {"number": km, "from": m.group("a").strip(" -–"), "to": m.group("b").strip(" -–"), "section": True},
                             s, as_of=pub, confidence=0.75, note="a section said to be commissioned, not the whole line"))
    return out


def table_row_fully_operational_facts(doc: dict, cat: mc.Catalogue, doc_systems: list[str]) -> list[dict]:
    """Rows 'Fully Operational since <month>, <year>' of a Parliament status table, for a row that names a whole line."""
    if doc.get("source") != "metro_sansad":
        return []
    from . import metro_tables as mt
    pub = (doc.get("published_at") or "")[:10] or None
    out = []
    text = " ".join(l for l in flow(answer_part(doc.get("body") or "")).splitlines())
    for m in _ROW_FULLY.finditer(text):
        name = " ".join(m.group("name").split())
        line = _one_line(cat, name, cat.systems_in_text(name) or doc_systems)
        if line is None or not mt.whole_line(cat, line.id, name):
            continue
        km = float(m.group("km"))
        since = f"{m.group('y')}-{_MONTH_NUM[m.group('m').lower()[:3]]:02d}"
        if not 0 < km <= 200 or (pub and since > pub[:7]):
            continue
        quote = m.group(0)
        subj = f"line:{line.id}"
        out.append(_fact(subj, "status", {"text": "operational", "since": since}, quote, as_of=pub, confidence=0.75,
                         note="status table row: the line is named, 'Fully Operational since' in place of a progress figure"))
        out.append(_fact(subj, "operational_km", {"number": km}, quote, as_of=pub, confidence=0.75,
                         note="length of the line the table calls fully operational"))
    return out


# a table of commissioned stretches without serial numbers: 'Phase | Stretch | Scheduled Completion Date | Date of
# Commission | Length in (Km)' and rows 'Baiyappanahalli to M.G. Road June, 2012 20.10.2011 6.7'
_COMMISSION_HEAD = re.compile(r"\b(?:stretch|section|reach)\b[^.]{0,160}?\bdate\s+of\s+commission(?:ing)?\b[^.]{0,60}?"
                              r"\blength\b(?:\s+in)?(?:\s*\(\s*km\s*\))?", re.I)
_PLACE = r"[A-Z][A-Za-z.'’]*(?:\s+[A-Z][A-Za-z.'’]*){0,4}"
_COMMISSION_ROW = re.compile(rf"(?P<a>{_PLACE})\s+to\s+(?P<b>{_PLACE}),?\s+(?:(?i:{_MONTH})[a-z]*,?\s+(?:19|20)\d\d\s+)?"
                             rf"(?P<d>\d{{1,2}}\.\d{{1,2}}\.(?:19|20)\d\d)\s+(?P<km>\d{{1,3}}(?:\.\d+)?)(?![\d.])")
_TABLE_END = re.compile(r"\*{3,}|\(\s*[b-z]\s*\)\s*(?:to|&|and|:)|\bannexure\b", re.I)


def commission_table_rows(body: str) -> list[dict]:
    """Rows {from, to, date, km, quote} of the dated tables of commissioned stretches in a Parliament answer."""
    text = " ".join(answer_part(body).split())
    out = []
    for h in _COMMISSION_HEAD.finditer(text):
        tail = text[h.end(): h.end() + 8000]
        end = _TABLE_END.search(tail)
        tail = tail[: end.start()] if end else tail
        for m in _COMMISSION_ROW.finditer(tail):
            d = parse_loose(m.group("d"))
            if d:
                out.append({"from": m.group("a"), "to": m.group("b"), "date": d, "km": float(m.group("km")),
                            "quote": m.group(0)})
    return out


def commission_table_facts(doc: dict, cat: mc.Catalogue, doc_systems: list[str]) -> list[dict]:
    """One opening per row of a 'Date of Commission' table, for the one line both ends of the stretch are places of
    (a row no single line can be read from is skipped). A stretch never makes the whole line open."""
    if doc.get("source") != "metro_sansad":
        return []
    pub = (doc.get("published_at") or "")[:10] or None
    out = []
    for r in commission_table_rows(doc.get("body") or ""):
        lines = mc.section_lines(cat, r["from"], r["to"], doc_systems)
        if len(lines) != 1 or not 0 < r["km"] <= 60 or (pub and r["date"] > pub):
            continue
        out.append(_fact(f"line:{lines[0].id}", "opened",
                         {"date": r["date"], "km": r["km"], "from": r["from"], "to": r["to"], "text": "section opened",
                          "whole": ends_named(lines[0], f"{r['from']} {r['to']}")}, r["quote"], as_of=pub,
                         confidence=0.75, note="table of commissioned stretches (Date of Commission)"))
    return out


def _one_km(text: str, cap: float = 200.0) -> float | None:
    kms = {float(m.group(1)) for m in mx._KM.finditer(text)}
    if len(kms) != 1:
        return None
    km = kms.pop()
    return km if 0 < km <= cap else None


def _pair(text: str) -> tuple[str, str] | None:
    m = _PAIR.search(text)
    if not m:
        return None
    return m.group("a").strip(" -,"), m.group("b").strip(" -,.")


def _fact(subject: str, field: str, value: dict, quote: str, *, as_of: str | None, note: str, confidence: float) -> dict:
    return {"subject": subject, "field": field, "value": value, "quote": " ".join(quote.split())[:600],
            "mapping": "pattern", "confidence": confidence, "as_of": as_of, "note": note, "name_as_written": None,
            "verified": False}


# ---------------------------------------------------------------------------
# whole line / a section "fully operational", "end to end"
# ---------------------------------------------------------------------------

def whole_line_facts(doc: dict, cat: mc.Catalogue, sents: list[str], doc_systems: list[str]) -> list[dict]:
    pub = (doc.get("published_at") or "")[:10] or None
    opening_release = doc.get("source") == "metro_pib" and \
        mx.kind_of_release(doc.get("title") or "", doc.get("body") or "") == "opening"
    out = []
    for s in sents:
        if re.search(r"across the country|in the country|\bin \d+ (?:different )?cities|nationwide", s, re.I):
            continue  # a national round-up, not a statement about one line
        main = _no_brackets(s)
        m = _FULLY.search(main)
        e2e = None if m else (_END_TO_END.search(main) if opening_release else None)
        hit = m or e2e
        if not hit or _NOT_YET.search(_clause_before(main, hit.start())):
            continue
        systems = cat.systems_in_text(main) or doc_systems
        line = _one_line(cat, main, systems)
        if line is None:
            continue
        pair = _pair(main)
        whole = ends_named(line, main) if pair or e2e else not _SECTION_WORD.search(main[: hit.start()])
        if e2e and not whole:
            continue
        km = _one_km(main[: hit.start()]) if m else _one_km(main)
        subj = f"line:{line.id}"
        if whole:
            val = {"text": "operational"}
            ms_ = _SINCE.search(main)
            if ms_:
                val["since"] = f"{ms_.group(2)}-{_MONTH_NUM[ms_.group(1).lower()[:3]]:02d}"
            out.append(_fact(subj, "status", val, s, as_of=pub, confidence=0.8,
                             note="the whole line is named: " + ("end to end between its two ends" if e2e
                                                                 else "fully operational")))
            if km:
                out.append(_fact(subj, "operational_km", {"number": km}, s, as_of=pub, confidence=0.8,
                                 note="length of the line said to be fully operational"))
            # '(which includes 23 km of Meerut metro network on same infrastructure)': that line's share
            for mi in _INCLUDES.finditer(s):
                other = _one_line(cat, mi.group("what"), cat.systems_in_text(mi.group("what")) or doc_systems)
                if other is not None and other.id != line.id:
                    out.append(_fact(f"line:{other.id}", "operational_km",
                                     {"number": float(mi.group("km")), "part_of": line.id}, s, as_of=pub, confidence=0.7,
                                     note=f"its share of the fully operational {line.name}"))
        elif pair and km:
            out.append(_fact(subj, "operational_km", {"number": km, "from": pair[0], "to": pair[1], "section": True}, s,
                             as_of=pub, confidence=0.75, note="a section said to be fully operational, not the whole line"))
    return out


# ---------------------------------------------------------------------------
# openings: dated sections, several lines in one sentence
# ---------------------------------------------------------------------------

def _today_sentence(s: str, i: int, title_today: bool) -> bool:
    """rule_pib's test: the sentence reports an opening of the release's own day."""
    if not mx._OPENING.search(s) or mx._FUTURE.search(s) or mx._HISTORY.search(s):
        return False
    if re.search(r"foundation stone|bhoomi", s, re.I) and not re.search(r"inaugurat|flag", s, re.I):
        return False
    return bool(mx._TODAY_OPEN.search(s) or (title_today and i < 2)) and bool(_METRO_WORD.search(s))


def dated_opening_facts(doc: dict, cat: mc.Catalogue, sents: list[str], doc_systems: list[str]) -> list[dict]:
    """A section opened on a date the sentence itself states (not the document's date)."""
    pub = (doc.get("published_at") or "")[:10] or None
    out = []
    for s in sents:
        dates = {parse_loose(re.sub(r"(?<=\d)(?:st|nd|rd|th)\b", "", d)) for d in _FULL_DATE.findall(s)}
        dates.discard(None)
        if len(dates) != 1 or not _METRO_WORD.search(s):
            continue
        d = dates.pop()
        if pub and d > pub:
            continue
        mv = next((m for m in _OPEN_VERB.finditer(s) if not _NOT_YET.search(_clause_before(s, m.start()))), None)
        if mv is None or mx._FUTURE.search(s) or _FOUNDATION.search(s) or _WORKS.search(s):
            continue
        pair = _pair(s)
        if pair is None or len(_PAIR.findall(s)) != 1:
            continue
        line = _one_line(cat, s, cat.systems_in_text(s) or doc_systems)
        if line is None:
            continue
        km = _one_km(s, cap=60.0)
        mp = _PAIR.search(s)
        # the words from the verb on, when the section and the date follow it (leaves out who inaugurated)
        quote = s[mv.start():] if mv.start() < mp.start() and d[:4] in s[mv.start():] else s
        out.append(_fact(f"line:{line.id}", "opened",
                         {"date": d, "km": km, "from": pair[0], "to": pair[1], "text": "section opened",
                          "whole": ends_named(line, f"{pair[0]} {pair[1]}")}, quote, as_of=pub, confidence=0.7,
                         note="dated by the sentence"))
    return out


def multi_line_opening_facts(doc: dict, cat: mc.Catalogue, sents: list[str], doc_systems: list[str]) -> list[dict]:
    """A release's own-day opening sentence that names more than one line (rule_pib reads the single-line ones)."""
    pub = (doc.get("published_at") or "")[:10] or None
    title = doc.get("title") or ""
    if doc.get("source") != "metro_pib" or not pub or \
            mx.kind_of_release(title, doc.get("body") or "") not in ("opening", "opening_mention"):
        return []
    title_today = bool(mx._OPENING.search(title)) and not mx._FUTURE.search(title)
    out = []
    for i, s in enumerate(sents[:40]):
        if not _today_sentence(s, i, title_today):
            continue
        systems = cat.systems_in_text(s) or doc_systems
        named = _lines_named(cat, s, systems)
        if len(named) < 2:
            continue
        segs = re.split(r"\bfrom\s+(?=[A-Z])", s)[1:]
        if len(segs) >= 2:
            # 'from Khapri to Automotive Square (Orange Line) and from Prajapati Nagar to Lokmanya Nagar (Aqua line)'
            for seg in segs:
                line = _one_line(cat, seg, systems)
                pair = _pair("from " + seg)
                if line is None or pair is None:
                    continue
                out.append(_fact(f"line:{line.id}", "opened",
                                 {"date": pub, "km": None, "from": pair[0], "to": pair[1], "text": "section opened",
                                  "whole": ends_named(line, seg)}, s, as_of=pub, confidence=0.6,
                                 note="dated by the release (inaugurated that day)"))
        elif not _PAIR.search(s) and not _FOUNDATION.search(s) and len(named) <= 3 and \
                len({l.system for l in named}) == len(named):
            # 'inaugurated the Namo Bharat Rapid Rail and the Meerut Metro route today': each system's line by name
            for line in named:
                out.append(_fact(f"line:{line.id}", "opened",
                                 {"date": pub, "km": None, "from": None, "to": None, "text": "section opened"}, s,
                                 as_of=pub, confidence=0.55, note="dated by the release (inaugurated that day)"))
    return out


# ---------------------------------------------------------------------------
# 'dedicates <the whole corridor> to the Nation' in a release's title
# ---------------------------------------------------------------------------

def dedication_facts(doc: dict, cat: mc.Catalogue, sents: list[str], doc_systems: list[str],
                     openings: list[dict]) -> list[dict]:
    pub = (doc.get("published_at") or "")[:10] or None
    title = doc.get("title") or ""
    if doc.get("source") != "metro_pib" or not pub or mx._FUTURE.search(title) or \
            mx.kind_of_release(title, doc.get("body") or "") != "opening":
        return []
    m = _DEDICATES.search(title)
    if not m:
        return []
    obj = m.group("obj")
    if _PAIR.search(obj) or re.search(r"\b(?:sections?|stretch(?:es)?|extension|extended|priority|reach|portion|part|link)\b",
                                      obj, re.I):
        return []  # a section is dedicated: an opening, never the whole line
    pk = mc.best_project(cat, obj, doc_systems)
    if pk:
        lines, by_project = cat.lines_of_project(pk), True
    else:
        if re.search(r"\bphase\b", obj, re.I):
            return []
        one = _one_line(cat, obj, cat.systems_in_text(obj) or doc_systems)
        lines, by_project = ([one] if one else []), False
    title_today = bool(mx._OPENING.search(title))
    out = []
    for line in lines:
        subj = f"line:{line.id}"
        mine = [f for f in openings if f["subject"] == subj and f["field"] == "opened"]
        # does a sentence of the release open only a section of this line?
        section_only = any(f["value"].get("from") and not f["value"].get("whole") for f in mine)
        for i, s in enumerate(sents[:40]):
            if section_only:
                break
            if not _today_sentence(s, i, title_today) or line not in _lines_named(cat, s, cat.systems_in_text(s) or doc_systems):
                continue
            pair = _pair(s)
            if (pair and not ends_named(line, s)) or re.search(r"\b(?:sections?|stretch(?:es)?|extension|priority)\b", s, re.I):
                section_only = True
        if section_only:
            continue
        end_to_end = any(f["value"].get("whole") for f in mine)
        if by_project and len(lines) > 1 and not end_to_end:
            continue  # a project of several lines: this line's own two ends must be named as running
        out.append(_fact(subj, "status", {"text": "operational"}, title, as_of=pub, confidence=0.75,
                         note="the release's title dedicates the whole " + ("project" if by_project and len(lines) > 1
                                                                            else "corridor")
                              + " to the nation" + ("; trains run between the line's two ends" if end_to_end else "")
                              + "; no section named"))
        if not mine:
            out.append(_fact(subj, "opened", {"date": pub, "km": None, "from": None, "to": None,
                                              "text": "dedicated to the nation"}, title, as_of=pub, confidence=0.6,
                             note="dated by the release (inaugurated that day)"))
    return out


# ---------------------------------------------------------------------------
# one document
# ---------------------------------------------------------------------------

def doc_facts(doc: dict, cat: mc.Catalogue) -> list[dict]:
    """Opening / operational facts of one official document (not verified yet: see metro_extract.finalize)."""
    if doc.get("source") not in SOURCES:
        return []
    title, body = doc.get("title") or "", doc.get("body") or ""
    doc_systems = cat.systems_in_text(f"{title}\n{body[:4000]}")
    if not doc_systems:
        return []
    sents = narrative(doc)
    openings = dated_opening_facts(doc, cat, sents, doc_systems) + multi_line_opening_facts(doc, cat, sents, doc_systems)
    return (whole_line_facts(doc, cat, sents, doc_systems) + completed_and_running_facts(doc, cat, sents, doc_systems)
            + section_commissioned_facts(doc, cat, sents, doc_systems)
            + table_row_fully_operational_facts(doc, cat, doc_systems) + commission_table_facts(doc, cat, doc_systems)
            + openings
            + dedication_facts(doc, cat, sents, doc_systems, openings))


def without_repeats(old: list[dict], new: list[dict]) -> list[dict]:
    """rule_pib's openings, minus those the dated rule read from the same sentence (the sentence's own date wins over
    the release's date)."""
    dated = [(f["subject"], mx.squash(f["quote"])) for f in new if f["field"] == "opened"
             and f.get("note") == "dated by the sentence"]
    return [f for f in old if not (f["field"] == "opened" and any(
        f["subject"] == subj and (q in mx.squash(f["quote"]) or mx.squash(f["quote"]) in q) for subj, q in dated))]
