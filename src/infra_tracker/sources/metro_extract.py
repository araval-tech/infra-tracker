"""Facts from metro / RRTS documents: deterministic rules first, an optional LLM pass for messy text.

Every fact carries the exact quote it was read from. A quote counts as verified only when it occurs in the stored
copy of the source (compared without whitespace, so PDF line breaks don't matter) AND the figure or date the
fact states occurs inside that quote. LLM facts must also name a catalogue line / project that the quote (or the
row name it gives) actually mentions; otherwise they are dropped.

Fields (value keys in brackets):
  sanctioned        approval of a project [date, body]                      length_km [number]
  stations [number]                 cost [number (₹ crore), kind, basis_text]  progress_pct [number]
  operational_km [number]           target_date [date, text]                  completion_period_years [number]
  opened            a section opened to the public [date, from, to, km, text; whole = the two places are the
                    line's own two ends]; openings a sentence dates itself, several lines in one sentence and whole-line
                    statements are read by metro_openings (rules only)
  operational_km    may carry [from, to, section] (a section said to be fully operational) or [part_of] (a line's share
                    of a corridor it runs on)
  status            [text: operational | partly_operational | under_construction | approved_not_started |
                     awaiting_approval | on_hold | cancelled; since = month stated]
  funding           [lenders list, text]                                      construction_type [text]
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date

from ..dates import parse_loose
from ..money import parse_amounts
from ..names import redact_people
from . import metro_catalogue as mc

FIELDS = ("sanctioned", "length_km", "stations", "cost", "progress_pct", "operational_km", "target_date",
          "completion_period_years", "opened", "status", "funding", "construction_type")
STATUS_WORDS = ("operational", "partly_operational", "under_construction", "approved_not_started",
                "awaiting_approval", "on_hold", "cancelled")
COST_KINDS = ("sanctioned", "revised", "anticipated", "completion", "unspecified")
LENDERS = {
    "JICA": r"\bJICA\b|Japan International Cooperation Agency",
    "ADB": r"\bADB\b|Asian Development Bank",
    "AIIB": r"\bAIIB\b|Asian Infrastructure Investment Bank",
    "EIB": r"\bEIB\b|European Investment Bank",
    "NDB": r"\bNDB\b|New Development Bank",
    "KfW": r"\bKfW\b",
    "AFD": r"\bAFD\b|Agence Fran[cç]aise de D[ée]veloppement|French Development Agency",
    "World Bank": r"World Bank",
}
PROMPT_VERSION = "metro-2026-11-08.1"


# ---------------------------------------------------------------------------
# text helpers and quote verification
# ---------------------------------------------------------------------------

def squash(s: str | None) -> str:
    """Lower case, unicode dashes/quotes folded, every whitespace removed (PDF line breaks vanish)."""
    t = (s or "").lower()
    t = t.translate(str.maketrans({"–": "-", "—": "-", "‑": "-", "’": "'", "‘": "'", "“": '"', "”": '"', "\xa0": " ",
                                   "₹": "rs"}))
    t = t.replace("rs.", "rs")
    return re.sub(r"\s+", "", t)


def quote_in(quote: str | None, text: str | None) -> bool:
    q = squash(quote)
    return bool(q) and len(q) >= 8 and q in squash(text)


_NUM = re.compile(r"(?<![\d])(?<!\d\.)(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\d])")


def numbers_in(s: str | None) -> list[float]:
    out = []
    for m in _NUM.finditer((s or "").replace(" ", " ")):
        try:
            out.append(float(m.group(1).replace(",", "")))
        except ValueError:
            pass
    # PDF text sometimes splits a number ("3 0.07.2026", "1,59,1 09.56"): also read the quote without spaces
    for m in _NUM.finditer(re.sub(r"(?<=\d)\s+(?=[\d,.])", "", s or "")):
        try:
            out.append(float(m.group(1).replace(",", "")))
        except ValueError:
            pass
    return out


def quote_has_number(quote: str, n: float | None, tol: float = 0.006) -> bool:
    if n is None:
        return True
    return any(abs(x - n) <= max(tol, abs(n) * 1e-4) for x in numbers_in(quote))


_MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec"


def quote_has_date(quote: str, iso: str | None) -> bool:
    """The quote states this date (year at least; month and day when the date has them)."""
    if not iso:
        return True
    q = (quote or "").lower()
    y = iso[:4]
    if y not in q and f"{y[2:]}" not in re.sub(r"\D", " ", q).split():
        # fiscal years "2025-26" still contain the first year; a 2-digit year alone is weak but allowed
        if y not in re.sub(r"\s", "", q):
            return False
    if len(iso) >= 7:
        mo = int(iso[5:7])
        mname = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")[mo - 1]
        has_m = re.search(rf"\b{mname}", q) or re.search(rf"(?<!\d)0?{mo}[./-]", q) or re.search(rf"[./-]0?{mo}[./-]\d", q)
        if mname == "sep":
            has_m = has_m or "sept" in q
        if not has_m:
            # "today" in a dated release, "this year" etc.: the document date carries it; accept only full-date facts
            # whose quote says today/yesterday
            return bool(re.search(r"\btoday\b|\bon the occasion\b", q))
    return True


def sentences(text: str) -> list[str]:
    out = []
    for para in (text or "").split("\n"):
        para = para.strip()
        if not para:
            continue
        parts = re.split(r"(?<=[a-z0-9\)\]%])\.\s+(?=[A-Z(])", para)
        out += [p.strip() for p in parts if p.strip()]
    return out


def _window(text: str, start: int, end: int, before: int = 0, after: int = 0) -> str:
    return text[max(0, start - before): min(len(text), end + after)]


# ---------------------------------------------------------------------------
# rules: PIB releases (Cabinet approvals, revised costs, inaugurations)
# ---------------------------------------------------------------------------

_APPROVAL = re.compile(r"(union cabinet|cabinet committee|\bccea\b|\bcabinet\b).{0,160}?(approved|approves|has given (?:its )?approval|gave (?:its )?approval|accorded)", re.I)
_KM = re.compile(r"(\d+(?:\.\d+)?)\s*(?:km|kms|kilomet(?:er|re)s?)\b", re.I)
# a train dressed for an occasion (a festival, a campaign, a heritage run), not a stretch opened to passengers
_SPECIAL_TRAIN = re.compile(r"\b(?:special(?:ly)?|decorated|themed|heritage|commemorat\w*|wrapped)\b[^.]{0,40}?\btrains?\b",
                            re.I)
# '8.60 km comprising of 4 Elevated & 4 Underground stations': one count of each kind, added up (RC11)
_STN_SPLIT = re.compile(r"(\d+)\s+(?:elevated|underground|at[- ]grade)\s*(?:&|and|,|\+)\s*(\d+)\s+(?:elevated|underground|at[- ]grade)\s+"
                        r"(?:metro\s+)?stations", re.I)


def stations_in(s: str):
    """(count, end) of the station count a sentence states: a split count added up, else the first count."""
    sp = _STN_SPLIT.search(s)
    if sp:
        return float(int(sp.group(1)) + int(sp.group(2))), sp.end()
    st = _STN.search(s)
    return (float(st.group(1)), st.end()) if st else (None, None)


_STN = re.compile(r"(\d+)\s*(?:nos?\.?\s*)?(?:metro\s+|elevated\s+|underground\s+|new\s+)?stations", re.I)
_COST_CTX = re.compile(r"(completion|project|estimated|capital|total)\s+cost|outlay|at a cost of|cost of (?:rs|₹|inr)", re.I)
_PERIOD = re.compile(r"(?:completed|completion|commissioned|implemented)\s+(?:with)?in\s+(?:a\s+period\s+of\s+)?(?:approximately\s+|about\s+|around\s+)?(\d+|one|two|three|four|five|six|seven)\s*(?:\(\s*\d\s*\)\s*)?years?", re.I)
_WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
_OPENING = re.compile(r"inaugurat|dedicat\w* .{0,40}(nation|public)|flag(?:s|ged)? off|opened (?:for|to) (?:the )?public|commercial (?:operations?|run)", re.I)
_FUTURE = re.compile(r"\b(to inaugurate|will inaugurate|to dedicate|will dedicate|to visit|will visit|to flag off|will flag off|to be inaugurated)\b", re.I)
_TYPE = re.compile(r"\b(elevated|underground|at[- ]grade)\b", re.I)


def kind_of_release(title: str, body: str) -> str:
    t = f"{title}\n{body[:1500]}"
    if re.search(r"revised cost|revision of (?:the )?cost|revised completion cost", t, re.I) and _APPROVAL.search(t):
        return "cabinet_revision"
    if re.search(r"cabinet approves|\bboost to\b|cabinet (?:nod|clears|okays)", title, re.I) and \
            re.search(r"funding pattern|transfer of|\bland\b|\bmou\b|memorandum|circle office|policy|legal metrology",
                      title, re.I):
        return "other"  # a Cabinet decision about a project, not its sanction
    if _APPROVAL.search(t) and re.search(r"cabinet approves|\bboost to\b|cabinet (?:nod|clears|okays)", title, re.I):
        return "cabinet_approval"
    if _OPENING.search(title) and not _FUTURE.search(title):
        return "opening"
    if _OPENING.search(body[:2500]) and not _FUTURE.search(title):
        return "opening_mention"
    return "other"


def _crore(amount_inr: float) -> float:
    return round(amount_inr / 1e7, 2)


def _fact(subject, field, value, quote, *, mapping, confidence, as_of=None, note=None, name=None):
    return {"subject": subject, "field": field, "value": value, "quote": quote.strip()[:600], "mapping": mapping,
            "confidence": confidence, "as_of": as_of, "note": note, "name_as_written": name, "verified": False}


_TODAY_OPEN = re.compile(r"\btoday\b|\bhas been (?:dedicated|inaugurated|opened|thrown open)|\binaugurates\b|"
                         r"\bdedicates\b|\bflags? off\b|\bflagged off\b|\binaugurated\b.{0,60}\btoday", re.I)
_HISTORY = re.compile(r"\bsince\b|commenced in|\bin (?:19|20)\d\d\b|\bearlier\b|\blast year\b|recall|"
                      r"already|so far|till date|until now|previously|years? ago|privilege|\bhad (?:inaugurated|opened)|"
                      r"driverless|unattended train|common mobility card|\bncmc\b|fare collection|qr ticket", re.I)
_TOTALISH = re.compile(r"total|together|combined|in all|comprising|consist|corridors|spanning|for a length", re.I)


def _cost_quote(s: str, a: dict) -> str:
    """A contiguous quote that surely contains the amount: up to 260 characters before it, the amount itself."""
    start = max(0, a["start"] - 260)
    cut = s.rfind(" ", 0, start) + 1 if start else 0
    return s[cut: a["end"] + 8].strip()


def rule_pib(doc: dict, cat: mc.Catalogue) -> list[dict]:
    """Deterministic facts from one PIB release. Facts land on the project the title (or approval sentence) names,
    and on single lines where a corridor sentence names them."""
    title, body = doc.get("title") or "", doc.get("body") or ""
    pub = (doc.get("published_at") or "")[:10] or None
    kind = kind_of_release(title, body)
    if kind == "other":
        return []
    sents = sentences(body)
    systems = cat.systems_in_text(f"{title}\n{body[:3000]}")
    out: list[dict] = []
    if kind in ("cabinet_approval", "cabinet_revision"):
        appr = next((s for s in sents[:6] if _APPROVAL.search(s)), None)
        proj = mc.best_project(cat, title, systems) or (mc.best_project(cat, appr, systems) if appr else None)
        if proj is None:
            return []
        subj = f"project:{proj}"
        mapping = "title" if mc.best_project(cat, title, systems) else "pattern"
        multi = len(cat.lines_of_project(proj)) > 1
        if appr and kind == "cabinet_approval":
            body_name = ("Cabinet Committee on Economic Affairs" if re.search(r"ccea|economic affairs", appr, re.I)
                         else "Union Cabinet")
            out.append(_fact(subj, "sanctioned", {"date": pub, "body": body_name}, appr[:300], mapping=mapping,
                             confidence=0.9, as_of=pub, note="dated by the release: the Cabinet approved it that day"
                             if re.search(r"\btoday\b", appr, re.I) else "release date"))
        # total length + stations: the approval sentence, else the first sentences (a multi-corridor project's total
        # only from a sentence that says it is a total)
        for s in ([appr] if appr else []) + sents[:4]:
            if not s or re.search(r"active|network will|total network|operationali[sz]ation|will have", s, re.I):
                continue
            km = _KM.search(s)
            if km and (not multi or _TOTALISH.search(s[: km.start()])):
                out.append(_fact(subj, "length_km", {"number": float(km.group(1))}, s[: km.end() + 1][-400:],
                                 mapping=mapping, confidence=0.75, as_of=pub))
                break
        for s in ([appr] if appr else []) + sents[:4]:
            if not s or re.search(r"network will|operational stations|will have", s, re.I):
                continue
            st = _STN.search(s)
            n_st, st_end = stations_in(s)
            if st and (not multi or _TOTALISH.search(s[: st.start()])):
                out.append(_fact(subj, "stations", {"number": n_st}, s[: st_end + 1][-400:],
                                 mapping=mapping, confidence=0.75, as_of=pub))
                break
        # cost
        for s in sents[:14]:
            if not _COST_CTX.search(s) and kind != "cabinet_revision":
                continue
            amts = [a for a in parse_amounts(s, min_rupees=1e9) if a["unit"] in ("crore", "crores", "cr", "lakh crore")]
            if not amts:
                continue
            if kind == "cabinet_revision" or re.search(r"\brevised\b", s, re.I):
                # "revised cost of Rs X crore ... against the original/earlier cost of Rs Y crore"
                for a in amts:
                    ctx = s[max(0, a["start"] - 90): a["start"]].lower()
                    if re.search(r"(share|loan|contribution|equity|grant|assistance|debt)\W*(?:as|of)?\W*(?:rs|₹)?\.?\s*$",
                                 ctx[-45:]):
                        continue  # a partner's share of the cost, not the cost
                    k = "sanctioned" if re.search(r"original|earlier|initial|previous|sanctioned in", ctx) else "revised"
                    out.append(_fact(subj, "cost", {"number": _crore(a["amount_inr"]), "kind": k,
                                                    "basis_text": _basis_text(s)}, _cost_quote(s, a), mapping=mapping,
                                     confidence=0.8, as_of=pub if k == "revised" else None))
            else:
                a = max(amts, key=lambda a: a["amount_inr"])
                out.append(_fact(subj, "cost", {"number": _crore(a["amount_inr"]), "kind": "sanctioned",
                                                "basis_text": _basis_text(s)}, _cost_quote(s, a), mapping=mapping,
                                 confidence=0.85, as_of=pub))
            break
        m = _PERIOD.search(body)
        if m:
            n = m.group(1).lower()
            yrs = _WORDNUM.get(n) or int(n)
            s = _sentence_at(body, m.start())
            q = s if m.group(0) in s else m.group(0)
            out.append(_fact(subj, "completion_period_years", {"number": float(yrs)}, q[:300], mapping=mapping,
                             confidence=0.7, as_of=pub))
        lenders = []
        lend_s = None
        for s in sents:
            hit = [k for k, pat in LENDERS.items() if re.search(pat, s)]
            if hit:
                lenders += [h for h in hit if h not in lenders]
                lend_s = lend_s or s
        if lenders:
            out.append(_fact(subj, "funding", {"lenders": lenders, "text": "multilateral / bilateral loan"},
                             lend_s[:300], mapping=mapping, confidence=0.7, as_of=pub))
        head = " ".join(sents[:3])
        types = sorted({t.lower().replace(" ", "-") for t in _TYPE.findall(head)})
        if types:
            s = next(s for s in sents[:3] if _TYPE.search(s))
            out.append(_fact(subj, "construction_type", {"text": ", ".join(types)}, s[:300], mapping=mapping,
                             confidence=0.6, as_of=pub))
        # corridor-level length / stations for multi-line projects
        if multi:
            out += _corridor_facts(body[:4000], cat.lines_of_project(proj), cat, pub)
    elif kind in ("opening", "opening_mention"):
        if not pub:
            return []
        title_today = bool(_OPENING.search(title)) and not _FUTURE.search(title)
        for i, s in enumerate(sents[:40]):
            if not _OPENING.search(s) or _FUTURE.search(s):
                continue
            if re.search(r"foundation stone|bhoomi", s, re.I) and not re.search(r"inaugurat", s, re.I):
                continue
            if _HISTORY.search(s):
                continue
            # the opening happened on the release date only when the sentence says so, or it is the lead of a
            # release whose title announces the opening
            if not (_TODAY_OPEN.search(s) or (title_today and i < 2)):
                continue
            if not re.search(r"metro|rrts|namo bharat|rapid|corridor|line|section|stretch", s, re.I):
                continue
            if _SPECIAL_TRAIN.search(s):
                continue  # 'a specially decorated Metro train was inaugurated ... on the Blue Line': no section opened
            sys_here = cat.systems_in_text(s) or systems
            cands = [l for l in cat.lines.values() if l.system in sys_here and mc.line_mentioned(cat, l.id, s)]
            if len(cands) != 1:
                continue
            l = cands[0]
            km = _KM.search(s)
            sec = re.search(r"(?:from|between)\s+([A-Z][\w .'-]{2,40}?)\s+(?:to|and)\s+([A-Z][\w .'-]{2,40}?)(?=[\s,.(]|$)", s)
            val = {"date": pub, "km": float(km.group(1)) if km else None,
                   "from": sec.group(1).strip() if sec else None, "to": sec.group(2).strip() if sec else None,
                   "text": "section opened"}
            out.append(_fact(f"line:{l.id}", "opened", val, s[:400], mapping="pattern", confidence=0.6, as_of=pub,
                             note="dated by the release (inaugurated that day)"))
    return out


def _basis_text(s: str) -> str | None:
    m = re.search(r"(total completion cost|completion cost|total project cost|project cost|estimated cost|capital cost|outlay)", s, re.I)
    return m.group(1).lower() if m else None


def _sentence_at(text: str, pos: int) -> str:
    a = max(text.rfind(". ", 0, pos), text.rfind("\n", 0, pos))
    b = min([x for x in (text.find(". ", pos), text.find("\n", pos)) if x != -1] or [len(text)])
    return text[a + 1: b + 1].strip()


def _corridor_facts(text: str, lines: list, cat: mc.Catalogue, pub: str | None) -> list[dict]:
    """'Corridor-1 from JP Nagar 4th Phase to Kempapura ... for a length of 32.15 Km with 22 stations':
    the first length / station count after a line's own name, before the next line's name."""
    out = []
    low = text
    spots = []
    for l in lines:
        best = None
        for a in l.aliases:
            # aliases are written for normalised text; search the raw text case-insensitively, spaces flexible
            pat = a.replace(" ", r"[\s\-–—]*")
            try:
                m = re.search(pat, low, re.I)
            except re.error:
                continue
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), m.end())
        if best:
            spots.append((best[0], best[1], l))
    spots.sort(key=lambda x: x[0])
    for i, (s0, s1, l) in enumerate(spots):
        stop = spots[i + 1][0] if i + 1 < len(spots) else min(len(low), s1 + 160)
        seg = low[s0: min(stop, s1 + 160)]
        km = _KM.search(seg)
        st = _STN.search(seg)
        if km and re.search(r"together|total|combined|in all|both|two |three |corridors", seg[: km.start()], re.I):
            km = None
        if st and re.search(r"together|total|combined|in all|both|two |three |corridors", seg[: st.start()], re.I):
            st = None
        if km:
            out.append(_fact(f"line:{l.id}", "length_km", {"number": float(km.group(1))}, seg[: km.end() + 1][:400],
                             mapping="pattern", confidence=0.6, as_of=pub))
        if st:
            n_st, st_end = stations_in(seg)
            out.append(_fact(f"line:{l.id}", "stations", {"number": n_st}, seg[: max(st_end, st.end()) + 1][:400],
                             mapping="pattern", confidence=0.6, as_of=pub))
    return out


# ---------------------------------------------------------------------------
# verification (rules and LLM alike)
# ---------------------------------------------------------------------------

def verify(fact: dict, text: str) -> bool:
    """Quote occurs in the source, and the fact's figure / date occurs in the quote."""
    q = fact.get("quote") or ""
    # (an LLM quote carries no titled person's name, llm.LLM.call: it is checked against the text without them too)
    if not quote_in(q, text) and not quote_in(q, redact_people(text)):
        return False
    v = fact.get("value") or {}
    f = fact["field"]
    if f == "completion_period_years":
        n = v.get("number")
        words = {v_: k for k, v_ in _WORDNUM.items()}
        return quote_has_number(q, n) or (n is not None and re.search(rf"\b{words.get(int(n), '@')}\b", q, re.I) is not None)
    if f == "stations":
        sp = _STN_SPLIT.search(q)
        return quote_has_number(q, v.get("number")) or bool(
            sp and v.get("number") is not None and int(sp.group(1)) + int(sp.group(2)) == v["number"])
    if f in ("length_km", "progress_pct", "operational_km"):
        return quote_has_number(q, v.get("number"))
    if f == "cost":
        return quote_has_number(q, v.get("number")) or quote_has_number(q, (v.get("number") or 0) * 1e7) or \
            quote_has_number(q, (v.get("number") or 0) / 1e5)
    if f in ("sanctioned", "target_date"):
        d = v.get("date")
        if d and f == "target_date" and re.fullmatch(r"(?:the\s+end\s+of\s+)?\d{4}", (v.get("text") or "").strip(), re.I):
            return d[:4] in q  # "by 2028": the year is the whole statement
        if fact.get("note", "") and "release" in (fact.get("note") or "") and f == "sanctioned":
            return True  # dated by the release itself (approval "today")
        return quote_has_date(q, d) if d else bool(v.get("text"))
    if f == "opened":
        ok = True
        if v.get("fy"):
            ok = ok and v["fy"].split("-")[0] in q
        if v.get("km") is not None:
            ok = ok and quote_has_number(q, v["km"])
        if v.get("date") and "release" not in (fact.get("note") or ""):
            ok = ok and quote_has_date(q, v["date"])
        return ok
    return True


def finalize(facts: list[dict], doc: dict) -> list[dict]:
    text = f"{doc.get('title') or ''}\n{doc.get('body') or ''}"
    for f in facts:
        f["verified"] = verify(f, text)
    return facts


# ---------------------------------------------------------------------------
# LLM pass (reuses llm.LLM: cache, cap, tally)
# ---------------------------------------------------------------------------

LLM_SCHEMA = {
    "type": "object",
    "properties": {
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "a catalogue id from the list, or empty"},
                    "name_as_written": {"type": "string"},
                    "field": {"type": "string", "enum": list(FIELDS)},
                    "number": {"type": "number", "description": "the figure as written (crore for costs); 0 if none"},
                    "date": {"type": "string", "description": "YYYY-MM-DD, YYYY-MM or YYYY; empty if none"},
                    "text": {"type": "string", "description": "status word, approving body, lenders, type, section words"},
                    "cost_kind": {"type": "string", "enum": list(COST_KINDS) + ["none"]},
                    "section_from": {"type": "string"},
                    "section_to": {"type": "string"},
                    "as_of": {"type": "string", "description": "date the figure is stated as of; empty = document date"},
                    "quote": {"type": "string", "description": "exact contiguous copy from the text, <= 300 chars, containing the figure/date"},
                },
                "required": ["target", "name_as_written", "field", "number", "date", "text", "cost_kind",
                             "section_from", "section_to", "as_of", "quote"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["facts"],
    "additionalProperties": False,
}

LLM_SYSTEM = (
    "You extract facts about Indian metro rail and RRTS lines and projects from one official document, corporation "
    "web page or news article. Use only what the text states; never compute, infer or convert. For every fact copy "
    "an exact contiguous quote (at most 300 characters) that contains the figure or date. Map each fact to one id "
    "from the catalogue list given (a line id or a project id) when the text clearly refers to it; leave target "
    "empty otherwise and put the name as written in name_as_written (always fill name_as_written with the project "
    "or line name exactly as the text writes it, e.g. a table row's name). Fields: sanctioned (approval date and "
    "approving body in text), length_km, stations, cost (number in ₹ crore as written; cost_kind sanctioned | revised "
    "| anticipated | completion | unspecified), progress_pct (physical progress percentage; as_of = the date the "
    "table states), operational_km, target_date (stated or expected completion / commissioning date; text = the "
    "words used), completion_period_years, opened (a section opened for passengers: date, section_from, "
    "section_to, number = km if stated), status (text one of operational | partly_operational | under_construction "
    "| approved_not_started | awaiting_approval | on_hold | cancelled), funding (text = lenders or sharing pattern), "
    "construction_type (elevated / underground / at-grade). Dates as YYYY-MM-DD, YYYY-MM or YYYY. Tables: one fact per "
    "cell that matters, quoting the row (name and figures). Skip facts about other countries, and skip money that is "
    "a yearly fund release rather than a project cost."
)

MAX_CHARS = 24000


def catalogue_brief(cat: mc.Catalogue, systems: list[str]) -> str:
    rows = []
    for sk in systems:
        s = cat.systems[sk]
        rows.append(f"# {s.name} ({s.city}; {s.corp})")
        for p in cat.projects.values():
            if p.system == sk:
                rows.append(f"project:{p.key} = {p.name}")
        for l in cat.lines.values():
            if l.system == sk:
                rows.append(f"line:{l.id} = {l.name} ({' – '.join(t for t in l.termini if t != 'several')})")
    return "\n".join(rows)


def llm_user_prompt(doc: dict, cat: mc.Catalogue, systems: list[str]) -> str:
    body = doc.get("body") or ""
    cut = len(body) > MAX_CHARS
    return (f"Catalogue (use these ids as target):\n{catalogue_brief(cat, systems)}\n\n"
            f"Document source: {doc.get('source')} ({doc.get('kind')})\nDocument date: {doc.get('published_at') or 'unknown'}\n"
            f"Title: {doc.get('title')}\nURL: {doc.get('url')}\n\nText" + (" (first part)" if cut else "") +
            f":\n{body[:MAX_CHARS]}")


def llm_extract(llm, doc: dict, cat: mc.Catalogue, max_tokens: int = 16000) -> list[dict] | None:
    """LLM facts for one document, validated. None when the call was not made (cap, no key, error)."""
    systems = cat.systems_in_text(f"{doc.get('title') or ''}\n{(doc.get('body') or '')[:MAX_CHARS]}")
    if not systems:
        return []
    user = llm_user_prompt(doc, cat, systems)
    res = llm.call(f"metro_extract:{PROMPT_VERSION}", llm.extract_model, LLM_SYSTEM, user, LLM_SCHEMA, max_tokens)
    if res is None:
        return None
    return validate_llm(res, doc, cat, systems, model=llm.extract_model)


def validate_llm(res: dict, doc: dict, cat: mc.Catalogue, systems: list[str], model: str | None = None) -> list[dict]:
    text = f"{doc.get('title') or ''}\n{doc.get('body') or ''}"
    out = []
    for it in (res or {}).get("facts", [])[:400]:
        field = it.get("field")
        if field not in FIELDS:
            continue
        target = (it.get("target") or "").strip()
        name = (it.get("name_as_written") or "").strip()
        quote = (it.get("quote") or "").strip()
        # the subject: the LLM's target only when the row name or quote names it; else a pattern match on the name
        subj = None
        mapping = None
        if target.startswith(("line:", "project:")) and cat.subject(target) is not None:
            if mc.subject_mentioned(cat, target, f"{name} {quote}"):
                subj, mapping = target, "llm+alias"
        if subj is None and name:
            pk = mc.best_project(cat, name, systems)
            if pk:
                subj, mapping = f"project:{pk}", "pattern"
        if subj is None:
            continue
        num = it.get("number")
        num = float(num) if isinstance(num, (int, float)) and num else None
        d = (it.get("date") or "").strip()
        d = d if re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", d) else None
        as_of = (it.get("as_of") or "").strip()
        as_of = as_of if re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", as_of) else None
        txt = (it.get("text") or "").strip()
        value: dict
        if field in ("length_km", "stations", "progress_pct", "operational_km", "completion_period_years"):
            if num is None:
                continue
            value = {"number": num}
        elif field == "cost":
            if num is None:
                continue
            k = it.get("cost_kind") if it.get("cost_kind") in COST_KINDS else "unspecified"
            value = {"number": num, "kind": k, "basis_text": txt or None}
        elif field in ("sanctioned", "target_date"):
            if not d:
                continue
            value = {"date": d, "body" if field == "sanctioned" else "text": txt or None}
        elif field == "opened":
            if not d:
                continue
            value = {"date": d, "km": num, "from": it.get("section_from") or None, "to": it.get("section_to") or None,
                     "text": txt or None}
        elif field == "status":
            if txt not in STATUS_WORDS:
                continue
            value = {"text": txt}
        elif field == "funding":
            lenders = [k for k, pat in LENDERS.items() if re.search(pat, f"{txt} {quote}")]
            value = {"lenders": lenders, "text": txt or None}
        else:  # construction_type
            types = sorted({t.lower().replace(" ", "-") for t in _TYPE.findall(f"{txt} {quote}")})
            if not types:
                continue
            value = {"text": ", ".join(types)}
        f = {"subject": subj, "field": field, "value": value, "quote": quote[:600], "mapping": mapping,
             "confidence": 0.8 if mapping == "llm+alias" else 0.7, "as_of": as_of, "name_as_written": name or None,
             "model": model, "note": None}
        f["verified"] = verify(f, text)
        if not f["verified"]:
            f["confidence"] = round(f["confidence"] * 0.5, 2)
        out.append(f)
    return out


def doc_hash(doc: dict) -> str:
    return hashlib.sha256(json.dumps([doc.get("title"), doc.get("body")], ensure_ascii=False).encode()).hexdigest()


def today_iso() -> str:
    return date.today().isoformat()


# ---------------------------------------------------------------------------
# batched LLM pass: several short documents per call (each fact names its document)
# ---------------------------------------------------------------------------

BATCH_CHARS = 26000
DOC_CHARS = 14000

LLM_BATCH_SCHEMA = json.loads(json.dumps(LLM_SCHEMA))
LLM_BATCH_SCHEMA["properties"]["facts"]["items"]["properties"]["doc"] = {
    "type": "integer", "description": "the number of the document the quote is from"}
LLM_BATCH_SCHEMA["properties"]["facts"]["items"]["required"].append("doc")


def batches(docs: list[dict], max_chars: int = BATCH_CHARS, max_docs: int = 6) -> list[list[dict]]:
    out, cur, size = [], [], 0
    for d in docs:
        n = min(len(d.get("body") or ""), DOC_CHARS) + 300
        if cur and (size + n > max_chars or len(cur) >= max_docs):
            out.append(cur)
            cur, size = [], 0
        cur.append(d)
        size += n
    if cur:
        out.append(cur)
    return out


def llm_batch_prompt(docs: list[dict], cat: mc.Catalogue) -> tuple[str, list[list[str]]]:
    per_doc = [cat.systems_in_text(f"{d.get('title') or ''}\n{(d.get('body') or '')[:DOC_CHARS]}") for d in docs]
    systems = sorted({s for ss in per_doc for s in ss})
    parts = [f"Catalogue (use these ids as target):\n{catalogue_brief(cat, systems)}"]
    for i, d in enumerate(docs, 1):
        body = d.get("body") or ""
        parts.append(f"=== Document {i} ===\nSource: {d.get('source')} ({d.get('kind')})\nDate: "
                     f"{d.get('published_at') or 'unknown'}\nTitle: {d.get('title')}\nText"
                     + (" (first part)" if len(body) > DOC_CHARS else "") + f":\n{body[:DOC_CHARS]}")
    return "\n\n".join(parts), per_doc


def llm_extract_batch(llm, docs: list[dict], cat: mc.Catalogue, max_tokens: int = 24000) -> dict[str, list[dict]] | None:
    """{doc id: validated facts} for a batch, or None when the call was not made. A fact whose `doc` number is out of
    range is dropped; quotes are verified against the document they name."""
    user, per_doc = llm_batch_prompt(docs, cat)
    if not any(per_doc):
        return {d["id"]: [] for d in docs}
    system = LLM_SYSTEM + (" Several documents are given, numbered; set doc to the number of the document each "
                           "fact (and its quote) comes from.")
    res = llm.call(f"metro_extract:{PROMPT_VERSION}:batch", llm.extract_model, system, user, LLM_BATCH_SCHEMA, max_tokens)
    if res is None:
        return None
    out = {d["id"]: [] for d in docs}
    by_doc: dict[int, list] = {}
    for it in res.get("facts", []):
        i = it.get("doc")
        if isinstance(i, int) and 1 <= i <= len(docs):
            by_doc.setdefault(i, []).append(it)
    for i, items in by_doc.items():
        d = docs[i - 1]
        out[d["id"]] = validate_llm({"facts": items}, d, cat, per_doc[i - 1] or
                                    sorted({s for ss in per_doc for s in ss}), model=llm.extract_model)
    return out
