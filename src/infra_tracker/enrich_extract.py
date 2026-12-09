"""Sourced lifecycle events and cost figures for every project and corridor (`tracker enrich extract`).

Rule-based first, per passage (sentence / list item / table row) of each PIB release, Parliament answer and news
item: enrich_match finds which project or corridor the passage is about, then event cues (below) with the date
nearest to the cue. Every event keeps the passage as its quote (copied from the stored text, so it is verified by
construction) and says whether its date is stated in the quote or is the document's date.

Event types (stage): sanction (sanction), foundation_stone (construction), award (award), appointed_date
(concession), opened_trial / opened / inauguration / completion (completion), termination (construction),
retender (tender), bid_l1 (tender: a lowest bidder declared, "L1 is not an award"), cost_revision (sanction),
status_under_construction (construction; only used to reconcile).

L1 is not an award: "declared L1", "lowest bidder", "emerged lowest", "L1 bidder" are bid_l1 (matched before the award
rules); in a document that reports an L1, "awarded" without a letter of acceptance / award (LoA) is bid_l1 too
(`l1_context`). Only "awarded" with no L1 talk, LoA, letter of acceptance / award, work order or a signed contract is
an award.

Package attachment (`attach_packages`, after extraction): a corridor event whose passage, section or document names
one stretch by km / chainage or by its end places is copied onto each package it spans (corridors.span_match);
the confidence each match type keeps is in corridors.ATTACH_CAP.

date_kind: `actual` (it happened on that date), `planned` (a target: "will be completed by March 2027") or
`reported` (stated as of the document date). A date after the document date is never `actual`.

The optional LLM step (enrich_llm in this module) only reads candidate documents the rules could not settle
(entity named, event word present, but no dated event, or several projects in one passage); every quote, date and
figure it returns must occur in the stored text, else it is dropped (dates, figures) or down-weighted (quotes).
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from datetime import date, timedelta

from sqlalchemy import select

from . import corridors as C
from . import db, plain
from . import enrich_match as M
from . import enrich_store as es
from .costs import classify_basis, classify_kind, gst_flag
from .dates import find_dates, to_date
from .money import parse_amounts
from .names import redact_people

STAGE = {"sanction": "sanction", "foundation_stone": "construction", "award": "award", "appointed_date": "concession",
         "opened_trial": "completion", "opened": "completion", "inauguration": "completion", "completion": "completion",
         "termination": "construction", "retender": "tender", "bid_l1": "tender", "cost_revision": "sanction",
         "status_under_construction": "construction",
         # a fee plaza listed on the stretch (sources/ihmcl_plazas.py): evidence of tolling, never read from text
         "tolling": "completion",
         # in NHAI's list of approved works still to be awarded (sources/nhai_awards.py), never read from text
         "balance_for_award": "tender",
         # curated-only steps before a sanction (milestones.py: announced, survey, DPR, land, clearances)
         "announcement": "concept_dpr", "survey": "concept_dpr", "dpr_submitted": "concept_dpr",
         "dpr_approved": "concept_dpr", "land_acquisition": "land_clearances", "clearance": "land_clearances",
         "tender_invited": "tender"}
EVENT_TYPES = tuple(STAGE)
CURATED_ONLY = ("announcement", "survey", "dpr_submitted", "dpr_approved", "land_acquisition", "clearance",
                "tender_invited")
# the LLM prompt (LLM_SYSTEM, cached by its text) names these; bid_l1 comes from l1_context on its awards; the
# curated-only milestone types stay out of the prompt (its text, and so its cache, is unchanged)
LLM_EVENT_TYPES = tuple(t for t in EVENT_TYPES
                        if t not in ("bid_l1", "tolling", "balance_for_award") and t not in CURATED_ONLY)

L1 = re.compile(r"\bdeclared\s+(?:as\s+)?(?:the\s+)?(?:l-?1|lowest)\b|"
                r"(?<!second-)(?<!second\s)(?<!2nd\s)(?<!2nd-)(?<!third-)\blowest\s+(?:\(l-?1\)\s+)?bidd?er\b|"
                r"\bemerged\s+(?:as\s+)?(?:the\s+)?(?:l-?1|lowest)\b|\bl-?1\s+(?:bidd?er|bid)\b|\(l-?1\)\s+bidd?er|"
                r"\bl-?1\s+in\s+the\s+(?:bid|tender)", re.I)
# words that make an award an award even in an L1 story
AWARD_STRONG = re.compile(r"letter\s+of\s+(?:award|acceptance)|\bLoA\b|\bwork\s+order\b|"
                          r"(?:concession\s+agreement|contract\s+agreement|contract)\s+(?:was\s+|has\s+been\s+)?signed",
                          re.I)

EVENT_RULES: list[tuple[str, re.Pattern]] = [(k, re.compile(p, re.I)) for k, p in [
    ("opened_trial", r"(?:trial|testing|test)\s+(?:basis|runs?|operations?)|on\s+(?:a\s+)?(?:trial|testing|test)\s+basis|"
                     r"soft[- ]launch|opened\s+(?:partially\s+)?for\s+trials?|for\s+(?:trial|testing|test)\s+purposes?"),
    ("inauguration", r"\binaugurat\w*|\bdedicat\w*\s+(?:\w+\s+){0,4}to\s+the\s+nation|\bdedication\s+of\s+the\b"),
    ("foundation_stone", r"foundation\s+stones?|bhoomi\s*pu[jy]an|ground[- ]?breaking"),
    ("opened", r"\b(?:opened|opens|thrown\s+open|open)\b(?:\s+\w+){0,3}?\s+(?:to|for)\s+(?:the\s+)?(?:general\s+)?"
               r"(?:public|traffic|vehicular|vehicles|commuters|motorists|movement|use)|\bmade\s+operational|"
               r"\bbecame\s+operational|\bnow\s+operational|\bfully\s+operational"),
    ("termination", r"\bterminat(?:ed|ion)\b|\bforeclos\w+|contract\s+(?:was\s+|has\s+been\s+)?(?:cancelled|rescinded)"),
    ("retender", r"\bre-?tender\w*|\bre-?bid\w*|\bfresh\s+(?:tenders?|bids)|bids?\s+(?:afresh|again)|"
                 r"(?:invited|floated|called)\s+(?:\w+\s+){0,2}(?:bids|tenders?)\s+(?:\w+\s+){0,3}balance\s+works?|"
                 r"balance\s+works?\s+(?:\w+\s+){0,4}(?:re-?tendered|tendered|awarded\s+(?:to|afresh))"),
    ("bid_l1", L1.pattern),  # before award: "declared L1 for the project awarded by NHAI" is not an award
    ("award", r"\bawarded\b|letter\s+of\s+(?:award|acceptance)|\bLoA\b|\bwork\s+order\b|"
              r"(?:concession\s+agreement|contract\s+agreement|contract)\s+(?:was\s+|has\s+been\s+)?signed"),
    ("appointed_date", r"\bappointed\s+date\b"),
    ("sanction", r"\b(?:cabinet|ccea|cci)\b[^.|]{0,120}?\bapprov\w*|\bapprov\w*\b[^.|]{0,60}?\b(?:by\s+the\s+)?(?:union\s+)?"
                 r"cabinet|\b(?:was|were|has\s+been|have\s+been|is|are)\s+sanctioned\b|\bsanctioned\s+(?:in|on|during|by)\b|"
                 r"accorded\s+(?:approval|sanction)|in-?principle\s+approval"),
    ("cost_revision", r"revised\s+(?:cost|estimate)|cost\s+(?:was\s+|has\s+been\s+)?revised|cost\s+escalat\w*|"
                      r"escalated\s+(?:cost|to)"),
    ("completion", r"(?:has|have|had)\s+been\s+completed|\bwas\s+completed|\bwere\s+completed|\bstands?\s+completed|"
                   r"\bcompleted\s+(?:on|in|during)\b|\bis\s+completed|\bwork\s+completed|\bfully\s+completed|"
                   r"\bcompletion\s+certificate|\|\s*(?:completed|complete)\s*(?:\(|\|)"),
    ("status_under_construction", r"\bunder\s+(?:construction|implementation)\b|\bwork\s+(?:is\s+)?in\s+progress|"
                                  r"\|\s*(?:in\s+progress|under\s+implementation|ongoing|under\s+construction)\s*\|"),
]]
NEGATED = re.compile(r"\bnot\s+(?:yet\s+)?(?:been\s+)?(?:\w+\s+){0,2}$|\byet\s+to\s+(?:be\s+)?(?:\w+\s+)?$|"
                     r"\bawaiting\s+$|\bpending\s+$|\bbefore\s+(?:the\s+)?$", re.I)
PLANNED = re.compile(r"\bwill\b|\bwould\b|\bto\s+be\s+(?:completed|opened|inaugurated|awarded|thrown|dedicated|declared|"
                     r"fixed|issued|signed)|\blikely\b|"
                     r"\bexpected\b|\btarget\w*\b|\bscheduled\b|\bis\s+set\s+to\b|\bproposed\b|\bplann?ed\b|\bplans?\s+to\b|"
                     r"\bsoon\b|\bshortly\b|\bupcoming\b|\banticipated\b|\bslated\b|\bdeadline\b|"
                     r"\bto\s+(?:inaugurate|open|dedicate|lay|complete|award)\b", re.I)
TODAY = re.compile(r"\btoday\b|\bthis\s+(?:morning|evening)\b|\bon\s+(?:monday|tuesday|wednesday|thursday|friday|"
                   r"saturday|sunday)\b", re.I)
YESTERDAY = re.compile(r"\byesterday\b", re.I)
PAST_DOC_EVENT = re.compile(r"\binaugurat(?:es|ed)\b|\blaid\b|\blays\b|\bdedicat(?:es|ed)\b|\bopened\b|\bthrew\s+open\b|"
                            r"\bapproves\b|\bapproved\b|\bdedication\b", re.I)
NOISE = re.compile(r"crack|collapse|accident|black\s*spot|defect|pothole|damage|distress|sign\s*boards?|"
                   r"fatalit|injur|rectif|subsid|settlement|water\s*logging|bidding\s*/|/\s*bidding|appraisal|"
                   r"\bdpr\s+stage|whether\s+the\s+government|arbitra|\bcited\b|"
                   r"\brail(?:way)?\s+(?:line|project)|semi\s+high-?speed|\bmetro\b|\brrts\b|namo\s+bharat|"
                   r"\bairport\b|\bsemiconductor\b|\btoll\s+(?:collection|plaza|operator|agency)|\bfee\s+plaza|debarred|"
                   r"mega-?projects\s+(?:like|such\s+as)|\bdetails\s+of\b[^|]*\bas\s+under\b|\bas\s+under\s*:?\s*$|^\(?[a-h]\)\s*(?:whether|the\s+details|if\s+so|the\s+steps|"
                   r"the\s+reasons|the\s+status|the\s+number)", re.I)
COMBINED = re.compile(r"projects?\s+(?:worth|totall?ing|costing)|worth\s+(?:over|more\s+than|about|around|nearly)|"
                      r"\bseveral\b|\bmultiple\b|\band\s+other\s+projects\b|\bincluding\b", re.I)


def _id(*parts) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:32]


def _norm(s: str) -> str:
    return " ".join((s or "").split()).lower()


_DM = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b(?![\s,.-]*\d{4})|"
                 r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?![\s,]*\d{4})",
                 re.I)
_MON = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def dates_without_year(passage: str, doc_date: str | None) -> list[tuple[str, int, int]]:
    """'on March 31' / '(31 March)' in a dated document -> the nearest such date to the document date (the same year,
    or the next / previous one when that is closer)."""
    dd = to_date(doc_date)
    if dd is None:
        return []
    out = []
    for m in _DM.finditer(passage):
        day_s, mon_s = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
        best = None
        for y in (dd.year - 1, dd.year, dd.year + 1):
            try:
                d = date(y, _MON[mon_s.lower()[:3]], int(day_s))
            except ValueError:
                continue
            if best is None or abs((d - dd).days) < abs((best - dd).days):
                best = d
        if best is not None and abs((best - dd).days) <= 200:
            out.append((best.isoformat(), m.start(), m.end()))
    return out


# a date joined to the cue by these words is another event's: "received the Letter of Acceptance following the
# announcement made to the exchanges on November 5, 2026" (the L1 announcement), "rose ... on Wednesday, November 11,
# after the company received an LoA" (the share price)
OTHER_EVENT_DATE = re.compile(r"\b(?:following|after|subsequent\s+to|prior\s+to)\b", re.I)


def _date_near(passage: str, pos: int, end: int, doc_date: str | None = None) -> tuple[str | None, str | None, int | None]:
    """(iso, basis, n_dates): a date right after the cue (within 50 characters, same table cell), else the stated
    date nearest to the cue, else None. Day-month dates without a year take the document's year. A date that
    "following" / "after" ties to something else is not the cue's (OTHER_EVENT_DATE)."""
    ds = find_dates(passage) or dates_without_year(passage, doc_date)
    if not ds:
        return None, None, 0
    n_all = len(ds)

    def other(d) -> bool:
        if d[1] >= end:  # cue ... following the announcement ... on DATE (but "open shortly after December 15")
            gap = passage[end:d[1]]
            return bool(OTHER_EVENT_DATE.search(gap)) and not re.search(
                r"\b(?:after|following|prior\s+to)\s*(?:the\s+)?$", gap, re.I)
        return bool(OTHER_EVENT_DATE.search(passage[d[2]:pos]))  # DATE, after the company received ... cue
    ds = [d for d in ds if not other(d)]
    if not ds:
        return None, None, n_all
    after = [d for d in ds if end <= d[1] <= end + 50 and "|" not in passage[end:d[1]]]
    if after:
        return after[0][0], "stated", n_all
    iso, s, e = min(ds, key=lambda d: (abs(d[1] - pos), d[1] < pos))
    return iso, "stated", n_all


HEADLINE_NOW = re.compile(r"\b(?:inaugurates|opens|dedicates|lays|throws\s+open|flags\s+off)\b", re.I)


def events_in(passage: str, *, source: str, doc_date: str | None, kind: str | None = None,
              is_title: bool = False) -> list[dict]:
    """Rule events of one passage: [{event_type, date, date_kind, date_basis, cue, confidence}]."""
    out = []
    seen = set()
    dd = to_date(doc_date)
    if NOISE.search(passage):
        return []  # defects, accidents, questions, multi-stage lists: no milestones to read
    for etype, pat in EVENT_RULES:
        m = pat.search(passage)
        if not m:
            continue
        if NEGATED.search(passage[max(0, m.start() - 40):m.start()]):
            # "not yet completed", "yet to be awarded": no event (a status, not a milestone)
            continue
        if etype == "completion" and seen & {"opened", "inauguration", "opened_trial"}:
            continue
        if etype == "opened" and "opened_trial" in seen:
            continue  # "opened to the public for testing purposes" is the trial opening only
        if etype == "award" and "bid_l1" in seen and not AWARD_STRONG.search(passage):
            continue  # "emerged as the L1 bidder for the project awarded by NHAI": an L1, not an award
        if etype == "status_under_construction" and seen - {"status_under_construction"}:
            continue
        if etype == "retender" and "termination" not in seen and not re.search(r"re-?tender|re-?bid|fresh", passage, re.I) \
                and source != "tender":
            pass
        before = passage[max(0, m.start() - 120):m.end() + 60]
        planned = bool(PLANNED.search(before))
        iso, basis, nd = _date_near(passage, m.start(), m.end(), doc_date)
        date_kind = "planned" if planned else "actual"
        conf = 0.6 if source in ("pib", "sansad") else 0.5
        if iso is None:
            if planned:
                continue  # a plan without a date says nothing checkable
            if nd:  # the passage's dates are other events' ("rose on Wednesday, November 11, after it received ...")
                iso, basis, date_kind = (dd.iso() if dd else None), "document_date", "reported"
                conf -= 0.1
            elif etype == "status_under_construction":
                iso, basis, date_kind = (dd.iso() if dd else None), "document_date", "reported"
            elif source == "pib" and etype in ("inauguration", "foundation_stone", "opened", "opened_trial", "sanction") \
                    and (PAST_DOC_EVENT.search(passage) or TODAY.search(passage)):
                iso, basis = (dd.iso() if dd else None), "document_date"  # a same-day release about the event
            elif source == "news" and is_title and dd and HEADLINE_NOW.search(passage) \
                    and etype in ("inauguration", "foundation_stone", "opened", "opened_trial"):
                iso, basis = dd.iso(), "document_date"  # "PM inaugurates X Expressway": a same-day headline
            elif source in ("news", "pib") and (TODAY.search(passage) or YESTERDAY.search(passage)) and dd:
                iso = (dd - timedelta(days=1)).isoformat() if YESTERDAY.search(passage) else dd.iso()
                basis = "document_date"
            else:
                iso, basis, date_kind = (dd.iso() if dd else None), "document_date", "reported"
                conf -= 0.1
        else:
            conf += 0.1
            if nd and nd > 1:
                conf -= 0.1
        if iso and dd and date_kind == "actual" and to_date(iso) and to_date(iso) > dd + timedelta(days=2):
            if not planned:
                continue  # a future date without a plan word: probably a different milestone in the row
            date_kind = "planned"
        if iso and to_date(iso) and to_date(iso).year < 1995:
            continue
        if etype == "status_under_construction":
            date_kind, iso, basis = "reported", (dd.iso() if dd else iso), ("document_date" if dd else basis)
        if etype == "award" and re.search(r"feasibility|\bdpr\b|consultan|\bstudy\b|survey", passage, re.I):
            continue  # a consultancy / study contract, not the works
        key = (etype, iso, date_kind)
        if key in seen:
            continue
        seen.add(etype)
        out.append({"event_type": etype, "date": iso, "date_kind": date_kind, "date_basis": basis,
                    "cue": m.group(0), "cue_start": m.start(), "confidence": round(max(0.2, min(0.9, conf)), 2)})
    return out


def costs_in(passage: str, *, doc_date: str | None, single_entity: bool) -> list[dict]:
    if not single_entity:
        return []
    out = []
    for a in parse_amounts(passage, min_rupees=1e8):  # >= ₹10 crore
        ctx = passage[max(0, a["start"] - 160): a["end"] + 60]
        kind = classify_kind(ctx)
        if kind == "unspecified":
            kind = classify_kind(passage)
        combined = bool(COMBINED.search(passage[max(0, a["start"] - 60): a["start"]]))
        if combined:
            continue  # "projects worth ₹20,000 crore": not this project's figure
        out.append({"cost_kind": kind, "amount_inr": a["amount_inr"], "basis": classify_basis(ctx),
                    "raw_text": a["raw"], "incl_gst": gst_flag(ctx), "as_of_date": (doc_date or "")[:10] or None,
                    "scope_note": "combined figure: also covers other works" if combined else None})
    return out


# ---------------------------------------------------------------------------
# run over documents
# ---------------------------------------------------------------------------

SOURCES = ("pib", "sansad", "news")


def _doc_rows(conn, doc_ids=None):
    q = select(db.documents.c.id, db.documents.c.source, db.documents.c.kind, db.documents.c.url, db.documents.c.title,
               db.documents.c.published_at, db.documents.c.body, db.documents.c.meta).where(
        db.documents.c.source.in_(SOURCES))
    if doc_ids is not None:
        q = q.where(db.documents.c.id.in_(list(doc_ids)))
    return conn.execute(q).mappings().all()


def extract(eng, *, doc_ids=None, log=print) -> dict:
    """Rule extraction over documents (all, or `doc_ids`); replaces each document's rule rows."""
    es.ensure_tables(eng)
    with eng.connect() as conn:
        gaz = M.build(conn)
        docs = _doc_rows(conn, doc_ids)
    stats = Counter()
    now = db.now_iso()
    batch_links, batch_events, batch_costs, done_ids = [], [], [], []

    def flush():
        if not done_ids:
            return
        with eng.begin() as conn:
            for i in range(0, len(done_ids), 400):
                ids = done_ids[i:i + 400]
                conn.execute(es.enrich_doc_links.delete().where(es.enrich_doc_links.c.doc_id.in_(ids),
                                                                es.enrich_doc_links.c.matched_by == "rule"))
                conn.execute(es.enrich_events.delete().where(es.enrich_events.c.doc_id.in_(ids),
                                                             es.enrich_events.c.extractor == "rule"))
                conn.execute(es.enrich_costs.delete().where(es.enrich_costs.c.item_id.in_(ids),
                                                            es.enrich_costs.c.extractor == "rule"))
            for table, rows in ((es.enrich_doc_links, batch_links), (es.enrich_events, batch_events),
                                (es.enrich_costs, batch_costs)):
                uniq = {r["id"]: r for r in rows}
                for i in range(0, len(uniq), 500):
                    conn.execute(table.insert(), list(uniq.values())[i:i + 500])
        batch_links.clear(), batch_events.clear(), batch_costs.clear(), done_ids.clear()

    for n, d in enumerate(docs, 1):
        res = extract_doc(gaz, d)
        done_ids.append(d["id"])
        for l in res["links"]:
            batch_links.append({**l, "updated_at": now})
        batch_events.extend({**e, "first_seen_at": now, "updated_at": now} for e in res["events"])
        batch_costs.extend({**c, "created_at": now} for c in res["costs"])
        stats["docs"] += 1
        stats["docs_linked"] += bool(res["links"])
        stats["events"] += len(res["events"])
        stats["costs"] += len(res["costs"])
        if n % 300 == 0:
            flush()
            log(f"[enrich/extract] {n} of {len(docs)} documents")
    flush()
    log(f"[enrich/extract] {dict(stats)}")
    return dict(stats)


def usable_doc_date(published_at: str | None, source: str | None) -> str | None:
    """The document's own date, or None when it is a news feed's placeholder. Bing News gives day-precision dates as
    16:00 GMT (midnight UTC+8) and a year-only one as 1 January, i.e. 31 Dec 16:00 GMT: 'Ashoka Buildcon Bags Rs 866 Cr
    Vadodara-Mumbai Expressway Construction Contract' (about the 9-Nov-2026 Letter of Acceptance) came as 'Sun, 31 Dec
    2023 16:00:00 GMT', and an event dated by it read "Contract awarded 31-Dec-2023". Such a date dates nothing."""
    p = published_at or ""
    if source == "news" and re.match(r"\d{4}-(?:12-31T16:00|01-01T00:00)", p):
        return None
    return p[:10] or None


def l1_context(etype: str, quote: str | None, doc_text: str | None, title: str | None = None) -> str:
    """An `award` next to a report of a lowest (L1) bidder (in the title, or within 300 characters of its words),
    whose own words have no letter of acceptance / award, work order or signed contract, is the L1 (`bid_l1`): "NHAI
    has awarded the project to Ashoka Buildcon. The company has emerged as the L1 bidder" (biltrax, 17-Nov-2026) is
    not an award. An L1 elsewhere in a long story ("four rounds of bids ...") leaves its awards alone."""
    if etype != "award" or AWARD_STRONG.search(quote or ""):
        return etype
    q, t = quote or "", doc_text or ""
    if title is None:
        title = t.split("\n", 1)[0]
    pos = t.find(q[:80]) if q else -1
    near = t[max(0, pos - 300):pos + len(q) + 300] if pos >= 0 else q
    return "bid_l1" if L1.search(title or "") or L1.search(near) else etype


def extract_doc(gaz: M.Gazetteer, d) -> dict:
    title, body = d["title"] or "", d["body"] or ""
    meta = db.loads(d["meta"], {}) if isinstance(d["meta"], str) else (d["meta"] or {})
    source = d["source"]
    doc_date = usable_doc_date(d["published_at"], source)
    full = _norm(f"{title}\n{body}")
    doc_states = M.states_in(f"{title}\n{body[:4000]}")
    links: dict[str, dict] = {}
    events: dict[tuple, dict] = {}
    costs: list[dict] = []
    passages = M.passages(title, body, d["kind"])
    focus = _focus(gaz, title, passages, doc_states)
    for p in passages:
        mentions = gaz.find(p)
        res = M.resolve(gaz, mentions, p, doc_states) if mentions else []
        if not res and focus and ANAPHOR.search(p):
            # "At present, the expressway has been opened to the public for testing purposes": the document's subject
            res = [M.Resolved(focus.entity, focus.kind, round(focus.score - 0.1, 2), focus.reasons + ["the document's subject"],
                              start=ANAPHOR.search(p).start())]
        if source == "sansad" and p.startswith("|"):
            res = [r for r in res if r.kind != "project" or not M.project_row_conflict(gaz.entities[r.entity], p)]
        if not res:
            continue
        for r in res:
            lid = f"{r.entity}#{d['id']}"
            prev = links.get(lid)
            if prev is None or r.score > prev["score"]:
                links[lid] = {"id": lid, "entity_id": r.entity, "entity_kind": r.kind, "doc_id": d["id"],
                              "score": r.score, "reasons": db.dumps(r.reasons[:6]),
                              "status": "accepted" if r.score >= 0.6 else "review", "matched_by": "rule",
                              "scope": r.scope, "section": r.section}
        if len(res) > 2:
            continue  # a list of many projects in one passage: links only, events are not attributable
        table_row = p.startswith("|") or bool(re.match(r"^\d{1,3}[.)]?\s", p))
        bundle = bool(re.search(r"development\s+(?:projects|works)|projects?\s+worth|multiple\s+projects", p, re.I))
        found = events_in(p, source=source, doc_date=doc_date, kind=d["kind"], is_title=(p == title))
        for r in res:
            if bundle and r.kind == "project" and r.score < 0.75:
                continue  # "inaugurates development projects worth ₹19,480 crore in Guwahati": not this package
            evs_r = [ev for ev in found if table_row or abs(ev["cue_start"] - r.start) <= 250]
            if len(evs_r) > 1 and not table_row:
                # "inaugurates the X Expressway, lays foundation for other projects": the event nearest the name
                near = min(abs(ev["cue_start"] - r.start) for ev in evs_r)
                evs_r = [ev for ev in evs_r if abs(ev["cue_start"] - r.start) <= near + 40
                         or {ev["event_type"]} <= {"termination", "retender"}]
            for ev in evs_r:
                conf = ev["confidence"] - (0.15 if len(res) > 1 else 0) + (0.05 if r.score >= 0.85 else 0)
                etype = l1_context(ev["event_type"], p, f"{title}\n{body}")
                key = (r.entity, etype, ev["date"], ev["date_kind"])
                quote = _quote(p, ev["cue_start"])
                row = {"id": _id(r.entity, etype, ev["date"], ev["date_kind"], d["id"]),
                       "entity_id": r.entity, "entity_kind": r.kind, "event_type": etype,
                       "stage": STAGE[etype], "event_date": ev["date"], "date_kind": ev["date_kind"],
                       "date_basis": ev["date_basis"], "scope": r.scope, "section": r.section,
                       "title": event_title(etype, ev["date_kind"], r.section),
                       "quote": quote, "quote_verified": _norm(quote).strip(" .…") in full or _norm(p) in full,
                       "date_verified": ev["date_basis"] == "stated", "source": source, "source_url": d["url"],
                       "doc_id": d["id"], "publisher": _publisher(source, meta),
                       "confidence": round(max(0.1, min(0.95, conf)), 2), "extractor": "rule", "curated": False,
                       "data": db.dumps({"cue": ev["cue"], "match": r.reasons[:4], "doc_title": title[:200],
                                         "doc_date": doc_date})}
                if key not in events or events[key]["confidence"] < row["confidence"]:
                    events[key] = row
        for c in costs_in(p, doc_date=doc_date, single_entity=len(res) == 1):
            r = res[0]
            costs.append({"id": _id(r.entity, "cost", round(c["amount_inr"]), c["cost_kind"], c["basis"], d["id"]),
                          "entity_id": r.entity, "entity_kind": r.kind, "item_type": "document", "item_id": d["id"],
                          "cost_kind": c["cost_kind"], "amount_inr": int(round(c["amount_inr"])), "basis": c["basis"],
                          "as_of_date": c["as_of_date"], "incl_gst": c["incl_gst"], "scope_km": None,
                          "scope_note": c["scope_note"] or (f"section: {r.section}" if r.scope == "section" else None),
                          "raw_text": c["raw_text"][:200], "source": source, "source_url": d["url"],
                          "evidence": p[:800], "quote_verified": True,
                          "confidence": (0.6 if source in ("pib", "sansad") else 0.45) * (0.6 if c["scope_note"] else 1.0),
                          "extractor": "rule", "data": db.dumps({"publisher": meta.get("publisher"), "doc_title": title[:200]})})
    # a `reported` event duplicating an `actual` one of the same entity and type from the same document goes
    actual = {(k[0], k[1]) for k in events if k[3] == "actual"}
    kept = [v for k, v in events.items() if not (k[3] == "reported" and (k[0], k[1]) in actual
                                                 and k[1] != "status_under_construction")]
    return {"links": list(links.values()), "events": kept, "costs": costs}


def _publisher(source: str, meta: dict) -> str | None:
    """Shown as the source's label: the news publisher, 'PIB (<ministry>)', or 'Lok Sabha answer'."""
    if source == "news":
        return meta.get("publisher")
    if source == "pib":
        return f"PIB ({meta['ministry']})" if meta.get("ministry") else "PIB"
    if source == "sansad":
        return f"{meta.get('house') or 'Parliament'} answer"
    return None


ANAPHOR = re.compile(r"\b(?:the|this)\s+(?:greenfield\s+|access[- ]controlled\s+)?(?:expressway|highway|corridor|project|"
                     r"stretch|road)\b", re.I)


def _focus(gaz: M.Gazetteer, title: str, passages: list[str], doc_states: set[str]):
    """The one project / corridor a document is about: named in its title (alone), or the only entity named in its
    first three passages. None when the document names several."""
    tres = M.resolve(gaz, gaz.find(title), title, doc_states) if title else []
    if len(tres) == 1 and tres[0].score >= 0.7 and tres[0].scope == "whole":
        return tres[0]
    seen = {}
    for p in passages[1:4]:
        for r in M.resolve(gaz, gaz.find(p), p, doc_states):
            seen.setdefault(r.entity, r)
    if len(seen) == 1:
        r = next(iter(seen.values()))
        if r.score >= 0.7 and r.scope == "whole":
            return r
    return None


def _quote(p: str, pos: int, width: int = 600) -> str:
    if len(p) <= width:
        return p
    a = max(0, pos - width // 2)
    return ("…" if a else "") + p[a:a + width] + ("…" if a + width < len(p) else "")


def planned_label(etype: str) -> str:
    """A planned event's own label: a noun ("Opening to traffic", "Start of work"), not the past-tense label of the
    event that happened (enrich.ev_planned.<type>; the past-tense enrich.ev.<type> when a type has none)."""
    k = f"enrich.ev_planned.{etype}"
    if k in plain.strings():
        return plain.t(k)
    return plain.t(f"enrich.ev.{etype}") if f"enrich.ev.{etype}" in plain.strings() else etype.replace("_", " ")


def event_title(etype: str, date_kind: str, section: str | None = None) -> str:
    if date_kind == "planned":
        t = plain.t("enrich.ev.planned", event=planned_label(etype))
    else:
        t = plain.t(f"enrich.ev.{etype}") if f"enrich.ev.{etype}" in plain.strings() else etype.replace("_", " ")
    if section:
        t = plain.t("enrich.ev.section", event=t, section=section)
    return t


# ---------------------------------------------------------------------------
# curated corrections (config/corrections.toml)
# ---------------------------------------------------------------------------

def load_corrections(path=None) -> list[dict]:
    import tomllib
    from . import config
    p = path or (config.REPO_ROOT / "config" / "corrections.toml")
    if not p.exists():
        return []
    with open(p, "rb") as fh:
        raw = tomllib.load(fh)
    return raw.get("correction", [])


REQUIRED = ("id", "entity", "claim", "event_type", "date", "sources")


def validate_correction(c: dict) -> list[str]:
    # a package record (`package = {...}`, a state expressway's package the agency's pages do not publish) may carry
    # no dated event: its number / stretch / length / contractor / contract value are the facts. So may a cost alone.
    pkg = c.get("package")
    record = pkg is not None or c.get("n_packages") is not None or bool(c.get("costs"))  # facts without a dated event
    need = [k for k in REQUIRED if not (record and k in ("event_type", "date") and not c.get("event_type"))]
    errs = [f"missing {k}" for k in need if not c.get(k)]
    if "n_packages" in c and (isinstance(c["n_packages"], bool) or not isinstance(c["n_packages"], int)
                              or not 0 < c["n_packages"] <= 500):
        errs.append("n_packages must be a whole number of packages")
    if pkg is not None:
        if not isinstance(pkg, dict):
            errs.append("package must be a table {no, stretch, length_km, quote, source_url, publisher}")
        else:
            if "length_km" in pkg and (isinstance(pkg["length_km"], bool) or not isinstance(pkg["length_km"], (int, float))
                                       or not 0 < pkg["length_km"] < 2000):
                errs.append("package.length_km must be a number of km")
            if pkg.get("source_url") and not str(pkg["source_url"]).startswith("http"):
                errs.append("package.source_url must be an http(s) url")
            unknown = set(pkg) - {"no", "stretch", "length_km", "role", "quote", "source_url", "publisher",
                                  "length_quote", "length_source_url", "length_publisher"}
            if unknown:
                errs.append(f"package: unknown keys {sorted(unknown)}")
    if c.get("event_type") and c["event_type"] not in EVENT_TYPES:
        errs.append(f"unknown event_type {c['event_type']!r}")
    if c.get("date") and to_date(str(c["date"])) is None:
        errs.append(f"bad date {c['date']!r}")
    srcs = c.get("sources") or []
    if not isinstance(srcs, list) or not any(isinstance(s, dict) and str(s.get("url", "")).startswith("http") for s in srcs):
        errs.append("needs at least one source with an http(s) url")
    if c.get("date_kind", "actual") not in ("actual", "planned", "reported"):
        errs.append("date_kind must be actual | planned | reported")
    # optional structured fields for one-line verdicts ("Awarded to Ashoka Buildcon, 18 months to build")
    if "contractor" in c and (not isinstance(c["contractor"], str) or not c["contractor"].strip()):
        errs.append("contractor must be a non-empty string")
    if "period_months" in c and (isinstance(c["period_months"], bool) or not isinstance(c["period_months"], int)
                                 or not 0 < c["period_months"] <= 240):
        errs.append("period_months must be a whole number of months (1-240)")
    # optional milestone table (milestones.py): which step this entry fills and how
    if "milestone" in c:
        from . import milestones as M
        ms = c["milestone"]
        steps = {k for v in M.MODES.values() for k in v}
        if not isinstance(ms, dict):
            errs.append("milestone must be a table {step, state, figure, unit, figure_text, tier}")
        else:
            unknown = set(ms) - {"step", "state", "figure", "unit", "figure_text", "tier"}
            if unknown:
                errs.append(f"milestone: unknown keys {sorted(unknown)}")
            if ms.get("step") and ms["step"] not in steps:
                errs.append(f"milestone.step must be one of {sorted(steps)}")
            if ms.get("state") and ms["state"] not in ("done", "partial", "not_yet"):
                errs.append("milestone.state must be done | partial | not_yet")
            if ms.get("tier") and ms["tier"] not in M.TIERS:
                errs.append(f"milestone.tier must be one of {M.TIERS}")
            if "figure" in ms and (isinstance(ms["figure"], bool) or not isinstance(ms["figure"], (int, float))):
                errs.append("milestone.figure must be a number")
    return errs


def curated_packages(corrections: list[dict]) -> set[str]:
    """Entities of curated state-expressway packages ("<expressway public id>-package-N" with a `package` table):
    known before the first `tracker sx snapshot` creates their registry rows."""
    from .sources import state_expressway_common as sc, state_expressway_registry as sr
    pk = [c for c in corrections if c.get("package") is not None and c.get("entity")]
    if not pk:
        return set()
    cfg = sc.load_config()
    return {c["entity"] for c in pk if "/" in (sr.curated_rid(c["entity"], cfg) or "")}


def apply_corrections(eng, corrections: list[dict] | None = None, known: set[str] | None = None, log=print) -> dict:
    """Curated events (and cost figures) from config/corrections.toml -> enrich_events / enrich_costs (extractor
    `curated`). Entries that fail validation or name an unknown entity are skipped and reported."""
    from . import corridors as C
    from .money import to_rupees

    es.ensure_tables(eng)
    corrections = load_corrections() if corrections is None else corrections
    if known is None:
        with eng.connect() as conn:
            known = {r.public_id for r in conn.execute(select(db.registry_projects.c.public_id))}
            known |= {r.id for r in conn.execute(select(es.corridor_corridors.c.id))}
        known |= curated_packages(corrections)
    ok, bad = [], []
    evs, cs = [], []
    now = db.now_iso()
    for c in corrections:
        errs = validate_correction(c)
        ent = str(c.get("entity") or "")
        if ent and ent not in known:
            errs.append(f"unknown entity {ent!r}")
        if errs:
            bad.append({"id": c.get("id"), "errors": errs})
            continue
        kind = "corridor" if ent.startswith(C.ID_PREFIX) else "project"
        iso = to_date(str(c["date"])).iso() if c.get("date") else None
        srcs = c["sources"]
        first = srcs[0]
        if c.get("event_type"):
            evs.append({"id": _id("curated", c["id"]), "entity_id": ent, "entity_kind": kind, "event_type": c["event_type"],
                        "stage": STAGE[c["event_type"]], "event_date": iso, "date_kind": c.get("date_kind", "actual"),
                        "date_basis": "curated", "scope": c.get("scope", "whole"), "section": c.get("section"),
                        "title": event_title(c["event_type"], c.get("date_kind", "actual"), c.get("section")),
                        "quote": c.get("quote") or c["claim"], "quote_verified": None, "date_verified": None,
                        "source": "curated", "source_url": first["url"], "doc_id": None,
                        "publisher": first.get("publisher"), "confidence": float(c.get("confidence", 0.95)),
                        "extractor": "curated", "curated": True,
                        "data": db.dumps({"claim": c["claim"], "sources": srcs, "correction_id": c["id"],
                                          "note": c.get("note"),
                                          **({"contractor": c["contractor"].strip()} if c.get("contractor") else {}),
                                          **({"period_months": c["period_months"]} if c.get("period_months") else {}),
                                          **({"milestone": c["milestone"]} if c.get("milestone") else {})}),
                        "first_seen_at": now, "updated_at": now})
        for f in c.get("costs") or []:
            amt = to_rupees(f.get("amount"), f.get("unit", "crore"))
            if not amt:
                continue
            cs.append({"id": _id("curated-cost", c["id"], amt, f.get("source_url")), "entity_id": ent, "entity_kind": kind,
                       "item_type": "curated", "item_id": c["id"], "cost_kind": f.get("cost_kind", "unspecified"),
                       "amount_inr": int(round(amt)), "basis": f.get("basis", "unknown"),
                       "as_of_date": str(f.get("as_of") or iso or "") or None, "incl_gst": None, "scope_km": f.get("scope_km"),
                       "scope_note": f.get("scope_note"), "raw_text": f"{f.get('amount')} {f.get('unit', 'crore')}",
                       "source": "curated", "source_url": f.get("source_url") or first["url"],
                       "evidence": f.get("quote") or c["claim"], "quote_verified": None, "confidence": 0.9,
                       "extractor": "curated", "data": db.dumps({"publisher": f.get("publisher"), "correction_id": c["id"],
                                                                 "note": f.get("note")}), "created_at": now})
        ok.append(c["id"])
    with eng.begin() as conn:
        conn.execute(es.enrich_events.delete().where(es.enrich_events.c.extractor == "curated"))
        conn.execute(es.enrich_costs.delete().where(es.enrich_costs.c.extractor == "curated"))
        for r in evs:
            conn.execute(es.enrich_events.insert().values(**r))
        for r in cs:
            conn.execute(es.enrich_costs.insert().values(**r))
    log(f"[enrich/corrections] applied {len(ok)}, rejected {len(bad)}" + (f": {bad}" if bad else ""))
    return {"applied": len(ok), "rejected": bad, "events": len(evs), "costs": len(cs)}


# ---------------------------------------------------------------------------
# tenders as events (re-tender / balance work of linked packages and corridors)
# ---------------------------------------------------------------------------

def tender_link_strength(linker: str, reasons: list[str]) -> str:
    """How a tender link names its project: `km` (package number, chainage / km overlap, a corridor's start / end
    point, a corridor named in the title, or the tracker's own project) or `places` (end place names and NH only)."""
    rs = " | ".join(reasons or [])
    if linker in ("corridors", "seed"):
        return "km"
    if re.search(r"(?:^|\| )(?:package |km |chainage overlap|start point|end point)", rs):
        return "km"
    return "places"


def tender_events(eng, log=print) -> dict:
    """A balance-work / risk-and-cost / 2nd-call tender linked to a project or corridor is a `retender` event.

    Maintenance tenders (overlay, SMA, periodic renewal, repair / renewal, O&M: tender_class.is_maintenance) are never
    a re-tender, even "at Risk and Cost of Contractor" (the defects of a finished road redone at the builder's cost).
    Confidence: 0.8 (a tender-portal record) when the link names the package by number, chainage / km or the corridor
    by name; 0.7 when it rests on end place names (and NH) alone, below the story threshold."""
    from .corridors import BALANCE
    from .tender_class import _BUILD_WORDS, is_maintenance, tender_kind
    es.ensure_tables(eng)
    with eng.connect() as conn:
        links = conn.execute(select(db.tender_project_links.c.project_id, db.tender_project_links.c.tender_id,
                                    db.tender_project_links.c.linker, db.tender_project_links.c.reasons)
                             .where(db.tender_project_links.c.status == "accepted")).fetchall()
        ids = {l.tender_id for l in links}
        tenders = {t.tender_id: t for t in conn.execute(select(db.tenders.c.tender_id, db.tenders.c.title,
                                                               db.tenders.c.published_at, db.tenders.c.source)
                                                        .where(db.tenders.c.tender_id.in_(list(ids))))} if ids else {}
    best: dict[str, dict] = {}
    now = db.now_iso()
    from .costs import tender_source_url
    skipped = Counter()
    from .tender_link import SAME_STRETCH
    for l in links:
        t = tenders.get(l.tender_id)
        if t is None or not BALANCE.search(t.title or ""):
            continue
        if SAME_STRETCH in (db.loads(l.reasons, []) or []):
            # accepted only because the record is on the same stretch (tender_link's same-stretch rule): the tender
            # shows in that record's tender history, but it is not a re-tender of that record's own contract
            skipped["same_stretch"] += 1
            continue
        if _CONSULTANCY.search(t.title or ""):
            # the Authority / Independent Engineer's or a design consultant's tender for the balance work ("CS for AE
            # for Balance work ... Pkg VIII, 2nd Call") is not a re-tender of the works (found 09-Dec-2026)
            skipped["consultancy"] += 1
            continue
        if is_maintenance(t.title) or (tender_kind(t.title) == "maintenance" and not _BUILD_WORDS.search(t.title or "")):
            # ("Avenue Plantation ... at Risk and Cost of EPC contractor" too; "Balance Work of widening and
            # Strengthening" is works)
            skipped["maintenance"] += 1
            continue
        kind = "corridor" if l.project_id.startswith("corridor-") else "project"
        how = tender_link_strength(l.linker, db.loads(l.reasons, []) or [])
        conf = 0.8 if how == "km" else 0.7
        rid = _id("tender", l.project_id, l.tender_id)
        if rid in best and best[rid]["confidence"] >= conf:
            continue  # the same tender on the same project by two linkers: the stronger link
        best[rid] = ({"id": rid, "entity_id": l.project_id, "entity_kind": kind,
                     "event_type": "retender", "stage": "tender", "event_date": (t.published_at or "")[:10] or None,
                     "date_kind": "actual", "date_basis": "stated", "scope": "whole", "section": None,
                     "title": event_title("retender", "actual"), "quote": t.title, "quote_verified": True,
                     "date_verified": True, "source": "tender", "source_url": tender_source_url(t.source),
                     "doc_id": None, "publisher": t.source, "confidence": conf, "extractor": "tender", "curated": False,
                     "data": db.dumps({"tender_id": t.tender_id, "linker": l.linker, "match": how}),
                     "first_seen_at": now, "updated_at": now})
    uniq = best
    with eng.begin() as conn:
        conn.execute(es.enrich_events.delete().where(es.enrich_events.c.extractor == "tender"))
        for r in uniq.values():
            conn.execute(es.enrich_events.insert().values(**r))
    log(f"[enrich/tenders] {len(uniq)} re-tender / balance-work events; skipped {dict(skipped)}")
    return {"retender_events": len(uniq), "skipped": dict(skipped)}


# ---------------------------------------------------------------------------
# stored events revisited offline: LLM rows by today's rules; corridor events -> the packages they name
# ---------------------------------------------------------------------------

ATTACH_PREFIX = "att:"
DOC_KM_CAP = 0.75  # km named elsewhere in the document (its one stretch), not in the event's own words
# consultancy tenders for a work (its Authority / Independent Engineer, supervision, design): never a re-tender of it
_CONSULTANCY = re.compile(r"(?i)\bc\.?s\.?\s+for\s+(?:ae|ie)\b|authority'?s?\s+engineer|independent\s+engineer|"
                          r"\bconsultan|supervision\s+consultan|proof\s+check|\bdpr\b|detailed\s+project\s+report")
CONTRACT_STAGE = ("sanction", "award", "bid_l1", "appointed_date", "foundation_stone", "termination", "retender")
WHOLE_ROAD = re.compile(r"\b(?:entire|whole|complete|full(?:-fledged)?|all)\b(?:\s+\w+){0,3}\s+"
                        r"(?:expressway|corridor|highway|project|route|road)", re.I)


def _docs(conn, ids) -> dict:
    ids = [i for i in ids if i]
    out = {}
    for i in range(0, len(ids), 500):
        for d in conn.execute(select(db.documents.c.id, db.documents.c.source, db.documents.c.kind,
                                     db.documents.c.title, db.documents.c.body, db.documents.c.published_at)
                              .where(db.documents.c.id.in_(ids[i:i + 500]))):
            out[d.id] = d
    return out


def revise_llm_events(eng, log=print) -> dict:
    """Stored LLM events re-checked by the current rules, without calling the LLM (its cached answers stand): an award
    in an L1 story becomes `bid_l1` (l1_context), and an event dated only by a news feed's placeholder date
    (usable_doc_date) goes, as enrich_llm drops any date that is neither in the quote nor the document's."""
    es.ensure_tables(eng)
    with eng.connect() as conn:
        rows = conn.execute(select(es.enrich_events).where(es.enrich_events.c.extractor == "llm",
                                                           ~es.enrich_events.c.id.like(ATTACH_PREFIX + "%"))
                            ).mappings().all()
        docs = _docs(conn, {r["doc_id"] for r in rows})
    retyped, dropped = [], []
    for r in rows:
        d = docs.get(r["doc_id"])
        if d is None:
            continue
        if r["date_basis"] == "document_date" and r["event_date"] and usable_doc_date(d.published_at, d.source) is None:
            dropped.append(r["id"])
            continue
        # the LLM's own type (its enum has no bid_l1: an LLM bid_l1 row was an award), re-read by today's rule
        orig = "award" if r["event_type"] == "bid_l1" else r["event_type"]
        t = l1_context(orig, r["quote"], f"{d.title or ''}\n{d.body or ''}")
        if t != r["event_type"]:
            retyped.append((r["id"], t, event_title(t, r["date_kind"], r["section"])))
    with eng.begin() as conn:
        for i in range(0, len(dropped), 400):
            conn.execute(es.enrich_events.delete().where(es.enrich_events.c.id.in_(dropped[i:i + 400])))
        for rid, t, title in retyped:
            conn.execute(es.enrich_events.update().where(es.enrich_events.c.id == rid).values(
                event_type=t, stage=STAGE[t], title=title))
    out = {"llm_retyped": dict(Counter(t for _, t, _ in retyped)), "llm_dropped_placeholder_date": len(dropped)}
    log(f"[enrich/revise] {out}")
    return out


def _span_label(hits: list[dict]) -> str:
    labels = [h.get("label") or h["public_id"] for h in hits]
    nums = [re.match(r"(Pkg|Section)\s+(\d+)$", lb or "") for lb in labels]
    if len(labels) > 2 and all(nums) and len({n.group(1) for n in nums}) == 1:
        ns = [int(n.group(2)) for n in nums]
        if ns == list(range(ns[0], ns[0] + len(ns))):
            return f"{nums[0].group(1)} {ns[0]}–{ns[-1]}"
    return ", ".join(labels)


def attach_packages(eng, log=print) -> dict:
    """Corridor events -> the package(s) they are about (corridors.span_match). For each rule / LLM event of a
    corridor the stretch is read from, in order:
      1. its own words (the quote),
      2. its section name (rule or LLM), when the km range / place names in it are also in the stored document,
      3. the document: when every passage that names a stretch of this corridor names the same package(s).
    Each package gets a copy of the event (id 'att:…', same extractor and source, data.attach {from, how, level,
    cap, packages, reasons}); confidence by match type (corridors.ATTACH_CAP):
      km / chainage in the quote or section    the event's own confidence (an identifier: "Km 128.0 to Km 154.6")
      km / chainage elsewhere in the document  at most 0.75 (DOC_KM_CAP)
      end places (quote, section or document)  at most 0.7, below the story threshold of 0.8
    A package only partly covered gets the copy as a `section` event. The corridor's row stays and, when it said
    `whole`, becomes a `section` event naming the packages. A stretch over every package of the corridor attaches
    nowhere (it is the corridor's). Re-run after extraction and after the LLM step (idempotent)."""
    from . import registry
    es.ensure_tables(eng)
    with eng.connect() as conn:
        cors = C.load(conn)
        rows = {r["id"]: r for r in registry.load_rows(conn, present_only=True)}
        evs = conn.execute(select(es.enrich_events).where(es.enrich_events.c.entity_kind == "corridor",
                                                          es.enrich_events.c.extractor.in_(("rule", "llm")),
                                                          ~es.enrich_events.c.id.like(ATTACH_PREFIX + "%"))
                           ).mappings().all()
        docs = _docs(conn, {e["doc_id"] for e in evs})
        have = {(r.entity_id, r.event_type, r.event_date, r.date_kind, r.doc_id) for r in conn.execute(
            select(es.enrich_events.c.entity_id, es.enrich_events.c.event_type, es.enrich_events.c.event_date,
                   es.enrich_events.c.date_kind, es.enrich_events.c.doc_id).where(
                ~es.enrich_events.c.id.like(ATTACH_PREFIX + "%")))}
    idx = C.span_indexes(cors, rows)
    doc_spans: dict[tuple, list[dict] | None] = {}

    def doc_level(cid: str, d) -> list[dict]:
        key = (cid, d.id)
        if key not in doc_spans:
            sets: dict[frozenset, list[dict]] = {}
            for p in M.passages(d.title or "", d.body or "", d.kind):
                hs = C.span_match(cid, p, cors, idx)
                if not hs:
                    continue
                k = frozenset(h["registry_id"] for h in hs)
                prev = sets.get(k)
                if prev is None or (any(h["how"] == "km" for h in hs) and not any(h["how"] == "km" for h in prev)):
                    sets[k] = hs  # the same packages by km beats by places
            doc_spans[key] = next(iter(sets.values())) if len(sets) == 1 else []  # several stretches: none
        return doc_spans[key]

    out_rows, scope_updates = [], []
    stats = Counter()
    for e in evs:
        cid = e["entity_id"]
        if cid not in cors:
            continue
        d = docs.get(e["doc_id"])
        full = f"{d.title or ''}\n{d.body or ''}" if d is not None else ""
        data = db.loads(e["data"], {}) or {}
        set_by_us = data.get("section_from_attach")
        own_section = e["section"] if e["section"] and e["section"] != set_by_us else None
        hits, level = C.span_match(cid, e["quote"] or "", cors, idx), "quote"
        if not hits and own_section:
            hs = C.span_match(cid, own_section, cors, idx)
            if hs and d is not None:
                fd = C.PlaceFinder(full)
                rng = hs[0]["range"]
                if hs[0]["how"] == "km":
                    ok = any(abs(a - rng[0]) <= C.KM_TOLERANCE and abs(b - rng[1]) <= C.KM_TOLERANCE
                             for a, b in C.km_ranges(full))
                else:
                    ok = all(fd.find(n) is not None for n in hs[0]["places"])
                if ok:
                    hits, level = hs, "section"
        if not hits and d is not None and not own_section and d.source == "news" and \
                not WHOLE_ROAD.search(e["quote"] or ""):
            # a news story's one stretch, named by km: "Shares rose ... after the company received an LoA ... for the
            # Vadodara–Mumbai Expressway" + "The Karvad–Jujuwa section runs from km 128.0 to km 154.6". Not for an event
            # that names its own section, speaks of the whole road, or comes from a PIB release / Parliament answer
            # (they name many projects), and never by place names alone
            hits = [h for h in doc_level(cid, d) if h["how"] == "km"]
            level = "document"
        if not hits:
            if set_by_us:  # attached before, not any more: the corridor row says `whole` again
                scope_updates.append((e["id"], "whole", None, event_title(e["event_type"], e["date_kind"]),
                                      {k: v for k, v in data.items() if k != "section_from_attach"}))
            continue
        how = "km" if all(h["how"] == "km" for h in hits) else "places"
        cap = C.ATTACH_CAP[how]
        if how == "km" and level == "document":
            cap = DOC_KM_CAP
        data = {k: v for k, v in data.items() if k != "section_from_attach"}
        label = _span_label(hits)
        made = 0
        for h in hits:
            pid = h["public_id"]
            if (pid, e["event_type"], e["event_date"], e["date_kind"], e["doc_id"]) in have:
                stats["already_on_package"] += 1
                continue  # the passage named the package itself
            r = rows.get(h["registry_id"]) or {}
            if e["event_type"] in CONTRACT_STAGE and r.get("status_key") in ("completed", "open_to_traffic") and \
                    e["event_date"] and r.get("scheduled_completion_date") and \
                    e["event_date"][:10] > r["scheduled_completion_date"][:10]:
                # "Strengthening of ... from Km 285.002 to Km 330.002: sanctioned 08.01.2026" on a stretch NHAI
                # lists as built in 2008: a new contract on the same road, not this package's
                stats["new_contract_on_built_package"] += 1
                continue
            whole = h["cover"] >= 0.9
            scope, section = ("whole", None) if whole else ("section", f"km {h['range'][0]:g}–{h['range'][1]:g}")
            conf = e["confidence"] if cap is None else min(e["confidence"], cap)
            out_rows.append({**{k: e[k] for k in es.enrich_events.c.keys()},
                             "id": ATTACH_PREFIX + _id(e["id"], pid)[:28], "entity_id": pid, "entity_kind": "project",
                             "scope": scope, "section": section,
                             "title": event_title(e["event_type"], e["date_kind"], section),
                             "confidence": round(conf, 2),
                             "data": db.dumps({**data, "attach": {"from": cid, "how": how, "level": level, "cap": cap,
                                                                  "packages": label, "reasons": h["reasons"][:3]}})})
            stats[f"{how}_{level}"] += 1
            made += 1
        if not made:
            if set_by_us:
                scope_updates.append((e["id"], "whole", None, event_title(e["event_type"], e["date_kind"]), data))
            continue
        if (e["scope"] or "whole") == "whole" or set_by_us:
            scope_updates.append((e["id"], "section", label, event_title(e["event_type"], e["date_kind"], label),
                                  {**data, "section_from_attach": label}))
    uniq = {r["id"]: r for r in out_rows}
    with eng.begin() as conn:
        conn.execute(es.enrich_events.delete().where(es.enrich_events.c.id.like(ATTACH_PREFIX + "%")))
        for r in uniq.values():
            conn.execute(es.enrich_events.insert().values(**r))
        for rid, scope, label, title, dat in scope_updates:
            conn.execute(es.enrich_events.update().where(es.enrich_events.c.id == rid).values(
                scope=scope, section=label, title=title, data=db.dumps(dat)))
    out = {"attached_events": len(uniq), "packages": len({r["entity_id"] for r in uniq.values()}),
           "corridor_events_now_sections": sum(1 for u in scope_updates if u[1] == "section"), **dict(stats)}
    log(f"[enrich/attach] {out}")
    return out


# ---------------------------------------------------------------------------
# LLM (disambiguation + extraction from candidate documents), budget-capped
# ---------------------------------------------------------------------------

LLM_PROMPT_VERSION = "enrich-2026-11-09.1"
LLM_EVENT_SCHEMA = {
    "type": "object",
    "properties": {
        "about": {"type": "array", "items": {"type": "string"},
                  "description": "ids of the candidate projects / corridors the document is really about"},
        "events": {"type": "array", "items": {"type": "object", "properties": {
            "entity": {"type": "string"},
            "event_type": {"type": "string", "enum": list(LLM_EVENT_TYPES)},
            "date": {"type": "string", "description": "YYYY-MM-DD or YYYY-MM as written in the quote; empty if none"},
            "date_kind": {"type": "string", "enum": ["actual", "planned", "reported"]},
            "section": {"type": "string", "description": "the named section if the event is about part of a corridor"},
            "quote": {"type": "string"}}, "required": ["entity", "event_type", "date", "date_kind", "section", "quote"],
            "additionalProperties": False}},
        "costs": {"type": "array", "items": {"type": "object", "properties": {
            "entity": {"type": "string"}, "amount": {"type": "number"},
            "unit": {"type": "string", "enum": ["crore", "lakh crore", "lakh", "rupees"]},
            "cost_kind": {"type": "string", "enum": ["sanctioned", "revised", "anticipated", "final", "awarded_bid",
                                                      "tender_estimate", "unspecified"]},
            "basis_words": {"type": "string", "description": "the words saying what the figure covers, copied; empty if none"},
            "quote": {"type": "string"}}, "required": ["entity", "amount", "unit", "cost_kind", "basis_words", "quote"],
            "additionalProperties": False}},
    },
    "required": ["about", "events", "costs"], "additionalProperties": False,
}
LLM_SYSTEM = (
    "You read one Indian government release, Parliament answer or news article about highways and list dated lifecycle "
    "events for the candidate projects / corridors given (and only those). Event types: sanction, foundation_stone, "
    "award, appointed_date, opened_trial (opened on a trial or testing basis), opened (opened to traffic), inauguration, "
    "completion, termination, retender, cost_revision, status_under_construction. For every event copy an exact quote "
    "(at most 300 characters, contiguous, from the text) that contains the event and, when stated, its date. Use the "
    "date written in the quote; if the quote has no date and the event happened on the document's own date (e.g. "
    "'PM inaugurates ...' in a same-day release) give the document date. date_kind: actual = happened, planned = a "
    "target or promise, reported = a status as of the document date. If an event concerns only one section of a "
    "corridor, name the section. List cost figures only when the text ties them to one candidate; copy the number and "
    "unit as written and the words that say what the figure covers. Never infer or compute anything not written.")


def _llm_candidates(eng, max_docs: int) -> list[dict]:
    """(doc, entity ids) pairs worth an LLM read: linked documents whose passages carry an event word but where the
    rules made no dated event for the entity, or linked several entities in review."""
    with eng.connect() as conn:
        links = conn.execute(select(es.enrich_doc_links)).mappings().all()
        evs = conn.execute(select(es.enrich_events.c.entity_id, es.enrich_events.c.doc_id, es.enrich_events.c.date_basis)
                           .where(es.enrich_events.c.extractor.in_(("rule", "llm")))).fetchall()
        llm_done = {r.doc_id for r in evs}
    stated = {(e.entity_id, e.doc_id) for e in evs if e.date_basis == "stated"}
    by_doc: dict[str, list] = defaultdict(list)
    for l in links:
        by_doc[l["doc_id"]].append(l)
    out = []
    for doc_id, ls in by_doc.items():
        want = [l for l in ls if (l["entity_id"], doc_id) not in stated]
        if not want:
            continue
        pri = max(l["score"] for l in want) + (0.3 if any(l["entity_kind"] == "corridor" for l in want) else 0)
        out.append({"doc_id": doc_id, "entities": [l["entity_id"] for l in sorted(want, key=lambda l: -l["score"])][:6],
                    "priority": pri, "seen": doc_id in llm_done})
    out.sort(key=lambda x: -x["priority"])
    return out[:max_docs]


def _brief(gaz: M.Gazetteer, eid: str) -> str:
    e = gaz.entities.get(eid)
    if e is None:
        return eid
    if e.kind == "corridor":
        return f"{eid}: corridor '{e.name}' ({', '.join(sorted(e.states))}; {len(e.members)} packages)"
    return (f"{eid}: project '{e.name[:160]}' ({', '.join(sorted(e.states))}; NH {'/'.join(sorted(e.nh)) or '?'}; "
            f"NHAI status {e.status_key})")


LLM_DAILY_CALLS = 100  # Claude Code runs a day (the API path's $1 bought about 60-140 calls)


def _llm_user(gaz: M.Gazetteer, c: dict, d: dict) -> tuple[str, str]:
    """(the document's text, the request) for one candidate document."""
    text = f"{d['title']}\n{d['body'] or ''}"
    excerpt = _excerpt(gaz, c["entities"], text)
    user = (f"Prompt version {LLM_PROMPT_VERSION}\nCandidates:\n" + "\n".join(_brief(gaz, e) for e in c["entities"]) +
            f"\n\nDocument source: {d['source']} ({d['kind']}); document date: {d['published_at'] or 'unknown'}\n"
            f"Title: {d['title']}\n\nText:\n{excerpt}")
    return text, user


def enrich_llm(eng, *, budget_usd: float = 1.0, max_calls: int = LLM_DAILY_CALLS, max_docs: int = 400,
               model: str | None = None, llm=None, parallel: int | None = None, minutes: float | None = None,
               log=print) -> dict:
    """Read candidate documents with the model. Headless Claude Code (the default backend, llm.py / claude_cli.py):
    at most `max_calls` runs, `parallel` at a time, none started after `minutes`; the paid API (only with
    TRACKER_LLM_BACKEND=api): until `budget_usd` is spent. Returns calls / tokens / $ (cache hits are free and not
    counted). Never raises for a model failure: what is not read stays pending for a later run."""
    from . import claude_cli
    from .llm import EXTRACT_MODEL, LLM, LLMUnavailable
    from .money import to_rupees

    es.ensure_tables(eng)
    halt = {"reason": None}

    def watch(msg: str) -> None:  # fail fast: the first credit / auth error stops every LLM attempt of this run
        if re.search(r"credit balance|billing|insufficient|authentication|invalid x-api-key|permission", msg, re.I):
            halt["reason"] = msg[:200]
        log(msg)
    cands = _llm_candidates(eng, max_docs)
    pending = {"llm_pending_docs": len(cands), "llm_pending_entities": len({e for c in cands for e in c["entities"]})}
    if llm is None:
        try:
            llm = LLM.from_env(max_calls=100000 if claude_cli.api_enabled() else max_calls, engine=eng, log=watch)
        except LLMUnavailable as exc:
            log(f"[enrich/llm] off: {exc}")
            return {"calls": 0, "cost_usd": 0.0, "note": str(exc)[:200], **pending}
    else:
        llm.log = watch
    model = model or EXTRACT_MODEL
    with eng.connect() as conn:
        gaz = M.build(conn)
    with eng.connect() as conn:
        docs = {d["id"]: d for d in _doc_rows(conn, [c["doc_id"] for c in cands])}
    users = {c["doc_id"]: _llm_user(gaz, c, docs[c["doc_id"]]) for c in cands if c["doc_id"] in docs}
    stats = Counter()
    if llm.uses_cli:  # Claude Code: the uncached requests a few at a time, within the call cap and the time limit
        stats["prefetch"] = llm.prefetch([("enrich_events", model, LLM_SYSTEM, users[c["doc_id"]][1], LLM_EVENT_SCHEMA,
                                           6000) for c in cands if c["doc_id"] in users],
                                         parallel=parallel or claude_cli.PARALLEL,
                                         minutes=claude_cli.STEP_MINUTES if minutes is None else minutes)
        halt["reason"] = halt["reason"] or llm.halt_reason
    not_asked = []
    now = db.now_iso()
    consecutive_failures = 0
    for i, c in enumerate(cands):  # (Claude Code: asked above; every candidate with an answer is read, the rest wait)
        if not llm.uses_cli and llm.tally.cost() >= budget_usd:
            stats["stopped_at_budget"] = 1
            pending = {"llm_pending_docs": len(cands) - i,
                       "llm_pending_entities": len({e for c2 in cands[i:] for e in c2["entities"]})}
            break
        if not llm.uses_cli and (halt["reason"] or consecutive_failures >= 2):
            stats["stopped_on_error"] = 1
            pending = {"llm_pending_docs": len(cands) - i,
                       "llm_pending_entities": len({e for c2 in cands[i:] for e in c2["entities"]})}
            log(f"[enrich/llm] stopped: {halt['reason'] or 'two failed calls in a row'}; "
                f"{pending['llm_pending_docs']} documents left for a later run")
            break
        d = docs.get(c["doc_id"])
        if d is None:
            continue
        text, user = users[c["doc_id"]]
        f0, s0 = llm.tally.failures, llm.tally.skipped
        res = llm.call("enrich_events", model, LLM_SYSTEM, user, LLM_EVENT_SCHEMA, 6000)
        consecutive_failures = consecutive_failures + 1 if llm.tally.failures > f0 else 0
        if llm.tally.skipped > s0:
            not_asked.append(c)
        if not res:
            continue
        stats["docs_read"] += 1
        full = _norm(redact_people(text))  # the response's quotes carry no titled person's name (llm.LLM.call)
        ev_rows, cost_rows = [], []
        for ev in res.get("events", [])[:15]:
            eid = ev.get("entity")
            if eid not in c["entities"] or ev.get("event_type") not in STAGE:
                stats["dropped_entity"] += 1
                continue
            quote = (ev.get("quote") or "").strip()
            qv = bool(quote) and _norm(quote).strip(" .…\"'") in full
            date_s = (ev.get("date") or "").strip()
            iso = to_date(date_s).iso() if re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", date_s) and to_date(date_s) else None
            basis = None
            if iso:
                if any(d_ == iso or d_[:7] == iso for d_, _, _ in find_dates(quote)):
                    basis = "stated"
                elif usable_doc_date(d["published_at"], d["source"]) == iso:
                    basis = "document_date"
                else:
                    stats["dropped_unverified_date"] += 1
                    continue  # a date that is neither in the quote nor the document date
            if not qv:
                stats["dropped_unverified_quote"] += 1
                continue  # every date and figure must be read from words that are in the stored text
            e = gaz.entities.get(eid)
            dk = ev.get("date_kind") if ev.get("date_kind") in ("actual", "planned", "reported") else "reported"
            section = (ev.get("section") or "").strip() or None
            etype = l1_context(ev["event_type"], quote, text)
            ev_rows.append({"id": _id("llm", eid, ev["event_type"], iso, dk, d["id"]), "entity_id": eid,
                            "entity_kind": e.kind if e else "project", "event_type": etype,
                            "stage": STAGE[etype], "event_date": iso, "date_kind": dk, "date_basis": basis,
                            "scope": "section" if section else "whole", "section": section,
                            "title": event_title(etype, dk, section), "quote": quote[:600],
                            "quote_verified": qv, "date_verified": basis == "stated", "source": d["source"],
                            "source_url": d["url"], "doc_id": d["id"],
                            "publisher": _publisher(d["source"], db.loads(d["meta"], {}) or {}),
                            "confidence": 0.75 if qv else 0.35, "extractor": "llm", "curated": False,
                            "data": db.dumps({"model": model, "doc_title": (d["title"] or "")[:200],
                                              "doc_date": (d["published_at"] or "")[:10]}),
                            "first_seen_at": now, "updated_at": now})
        for f in res.get("costs", [])[:10]:
            eid = f.get("entity")
            quote = (f.get("quote") or "").strip()
            if eid not in c["entities"] or not quote or _norm(quote) not in full:
                stats["dropped_cost"] += 1
                continue
            num = f.get("amount")
            if not num or not re.search(re.escape(f"{num:g}".split(".")[0]), quote.replace(",", "")):
                stats["dropped_cost_figure"] += 1
                continue  # the figure must be in the quote
            amt = to_rupees(num, f.get("unit") if f.get("unit") != "rupees" else None)
            if not amt or amt < 1e7:
                continue
            bw = f.get("basis_words") or ""
            basis = classify_basis(bw) if bw and _norm(bw) in _norm(quote) else "unknown"
            e = gaz.entities.get(eid)
            cost_rows.append({"id": _id("llm-cost", eid, round(amt), d["id"]), "entity_id": eid,
                              "entity_kind": e.kind if e else "project", "item_type": "document", "item_id": d["id"],
                              "cost_kind": f.get("cost_kind") or "unspecified", "amount_inr": int(round(amt)),
                              "basis": basis, "as_of_date": (d["published_at"] or "")[:10] or None,
                              "incl_gst": None, "scope_km": None, "scope_note": None,
                              "raw_text": f"{num:g} {f.get('unit')}", "source": d["source"], "source_url": d["url"],
                              "evidence": quote[:800], "quote_verified": True, "confidence": 0.6, "extractor": "llm",
                              "data": db.dumps({"model": model, "basis_words": bw}), "created_at": now})
        with eng.begin() as conn:
            conn.execute(es.enrich_events.delete().where(es.enrich_events.c.doc_id == d["id"],
                                                         es.enrich_events.c.extractor == "llm"))
            conn.execute(es.enrich_costs.delete().where(es.enrich_costs.c.item_id == d["id"],
                                                        es.enrich_costs.c.extractor == "llm"))
            for r in {r["id"]: r for r in ev_rows}.values():
                conn.execute(es.enrich_events.insert().values(**r))
            for r in {r["id"]: r for r in cost_rows}.values():
                conn.execute(es.enrich_costs.insert().values(**r))
        stats["events"] += len(ev_rows)
        stats["costs"] += len(cost_rows)
    else:
        pending = {"llm_pending_docs": 0, "llm_pending_entities": 0}
    if llm.uses_cli:
        pending = {"llm_pending_docs": len(not_asked), "llm_pending_entities": len({e for c in not_asked for e in c["entities"]})}
        if not_asked and (halt["reason"] or (stats["prefetch"].get("stopped") or "").startswith("two failed")):
            stats["stopped_on_error"] = 1
        elif not_asked:
            stats["stopped_at_budget"] = 1  # the call cap or the time limit
    t = llm.tally
    out = {**dict(stats), **pending, "failures": t.failures, "halt_reason": halt["reason"], "calls": t.total_calls, "cache_hits": t.cache_hits,
           "input_tokens": sum(t.input_tokens.values()), "output_tokens": sum(t.output_tokens.values()),
           "cost_usd": round(t.cost(), 4), "by_model": {m: {"calls": t.calls[m], "in": t.input_tokens.get(m, 0),
                                                            "out": t.output_tokens.get(m, 0)} for m in t.calls}}
    if llm.uses_cli:
        out["backend"] = "claude-cli"
        out["claude_seconds"] = t.seconds
    log(f"[enrich/llm] {out}")
    return out


def _excerpt(gaz: M.Gazetteer, eids: list[str], text: str, limit: int = 9000) -> str:
    if len(text) <= limit:
        return text
    parts = [text[:2000]]
    for p in M.passages("", text):
        ms = {m.entity for m in gaz.find(p)}
        if ms & set(eids) or any(gaz.entities[m].kind == "project" and set(gaz.entities[m].corridors) & set(eids)
                                 for m in ms if m in gaz.entities):
            parts.append(p)
        if sum(len(x) for x in parts) > limit:
            break
    return "\n…\n".join(parts)[:limit]
