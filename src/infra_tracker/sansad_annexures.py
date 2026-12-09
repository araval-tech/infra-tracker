"""Annexure tables of Parliament answers (Lok Sabha and Rajya Sabha, road ministry) -> package lists, revised target
dates, status and costs (`tracker enrich annexures`).

An answer about "highway projects in <state>" or "status of the <corridor>" usually carries a table: one row per
project / package with its length, cost, scheduled and revised (or "likely") completion date, physical progress and
status. The stored answers keep table rows as lines "| cell | cell |" (enrich_sources.docx_text for Word answers,
enrich_sources.pdf_text_with_tables for PDF answers). The sentence rules of enrich_extract cannot read those rows:
the meaning of a cell is in the table's header, not in the row. This module reads the header.

    header      the first row of a table whose cells are column titles; each column is classified from its title
                (COLUMN_RULES): name, nh, state, length, cost, award, start, sanction date, scheduled completion,
                revised / likely completion, a combined "scheduled / revised" column, actual completion, physical
                progress, status. A table that continues on the next page without a header keeps the previous one
                when it has the same number of columns.
    row -> entity   enrich_match (the same gazetteer and `resolve` as every document): the name cell (+ its NH) must
                resolve to exactly one of our projects / corridors, score >= 0.7; a package whose length differs
                from the row's by more than 0.6-1.67x is rejected. Rows that resolve to nothing are still stored (the
                answer's package list), never published.
    published   extractor `sansad_annexure`, source `sansad`, replaced as a set on every run:
                  completion / planned     the revised (likely, expected) date: data.which = "revised_completion",
                                           with the scheduled date and the slip in days when the row gives both;
                                           a row with only a scheduled date: data.which = "scheduled_completion"
                  completion / actual      an "actual date of completion", or "PCC issued w.e.f. <date>"
                  completion / reported    status "Completed" with no date: dated by the answer
                  status_under_construction / reported, termination / reported     from the status cell
                  award, appointed_date / actual    when the table has those columns
                  enrich_costs             the cost column (₹ crore), kind `sanctioned`, basis from the header
                confidence 0.85 (entity score >= 0.85) or 0.7. The quote is the row as stored; it is checked against
                the stored answer, and every date published is one printed in that row.
    stored      sansad_annexure_rows: every parsed row (answer, table, header, cells, parsed fields, entity or none).

Dates: a cell's day-month-year is taken as printed; "February, 2026" / "Sept 2026" stay month dates ("2026-02"): no
day is invented. Member names are not read or stored (the tables do not carry them).
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import date

from sqlalchemy import Column, Float, Integer, MetaData, String, Table, Text, inspect, select

from . import db
from . import enrich_match as M
from . import enrich_store as es

EXTRACTOR = "sansad_annexure"
SOURCE = "sansad"

annex_metadata = MetaData()
annexure_rows = Table(
    "sansad_annexure_rows", annex_metadata,
    Column("id", String(40), primary_key=True),
    Column("doc_id", String(64), nullable=False, index=True),
    Column("doc_date", String(10)),
    Column("house", String(20)),
    Column("table_no", Integer),
    Column("row_no", Integer),
    Column("header", Text),  # JSON list of the header cells
    Column("kinds", Text),  # JSON list: the column kinds (None for unread columns)
    Column("row", Text),  # the row as stored
    Column("name", Text),
    Column("fields", Text),  # JSON: parsed values {length_km, cost_cr, scheduled, revised, actual, progress_pct, ...}
    Column("entity_id", String(160), index=True),
    Column("entity_kind", String(20)),
    Column("score", Float),
    Column("reasons", Text),
    Column("why_not", Text),  # why the row was not linked / published
    Column("updated_at", String(40)),
)


def ensure_tables(eng) -> None:
    es.ensure_tables(eng)
    if "sansad_annexure_rows" not in set(inspect(eng).get_table_names()):
        annex_metadata.create_all(eng)


# ---------------------------------------------------------------------------
# cells: dates, numbers
# ---------------------------------------------------------------------------

_MON = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                    "dec"), 1)}
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|" \
         r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_D_NUM = re.compile(r"(?<![\d.])(\d{1,2})[./-](\d{1,2})[./-](\d{4}|\d{2})(?![\d])")
_D_MON = re.compile(rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?[\s.,-]*{_MONTH}\.?[\s.,'’-]*(\d{{4}}|\d{{2}})(?!\d)", re.I)
_M_YEAR = re.compile(rf"(?<![A-Za-z]){_MONTH}\.?[\s.,'’-]*(\d{{4}}|\d{{2}})(?!\d)", re.I)


def _year(y: str) -> int:
    return int(y) if len(y) == 4 else 2000 + int(y)


def cell_dates(text: str) -> list[str]:
    """Dates printed in a cell, in order: 'YYYY-MM-DD', or 'YYYY-MM' when only a month and year are printed."""
    s = text or ""
    found: list[tuple[int, int, str]] = []
    for m in _D_NUM.finditer(s):
        d, mo, y = int(m.group(1)), int(m.group(2)), _year(m.group(3))
        try:
            found.append((m.start(), m.end(), date(y, mo, d).isoformat()))
        except ValueError:
            continue
    for m in _D_MON.finditer(s):
        try:
            found.append((m.start(), m.end(), date(_year(m.group(3)), _MON[m.group(2)[:3].lower()],
                                                   int(m.group(1))).isoformat()))
        except ValueError:
            continue
    taken = [(a, b) for a, b, _ in found]
    for m in _M_YEAR.finditer(s):
        if any(a <= m.start() < b for a, b in taken):
            continue
        y = _year(m.group(2))
        if 1990 <= y <= 2060:
            found.append((m.start(), m.end(), f"{y:04d}-{_MON[m.group(1)[:3].lower()]:02d}"))
    found.sort()
    out = [iso for _, _, iso in found if "1990" <= iso[:4] <= "2060"]
    return list(dict.fromkeys(out))


def cell_number(text: str) -> float | None:
    m = re.search(r"(?<![\d.])(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)", (text or "").replace("Rs.", " "))
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def _end_of(iso: str) -> date:
    """A date for arithmetic: a month date counts as its last day."""
    if len(iso) == 7:
        y, m = int(iso[:4]), int(iso[5:7])
        nxt = date(y + (m == 12), m % 12 + 1, 1)
        return date.fromordinal(nxt.toordinal() - 1)
    return date.fromisoformat(iso)


# ---------------------------------------------------------------------------
# header -> column kinds
# ---------------------------------------------------------------------------

# first match wins; tested on the lower-cased, whitespace-collapsed header cell
COLUMN_RULES: list[tuple[str, str, str | None]] = [
    ("sno", r"^s(?:r|l)?\.?\s*n(?:o)?\.?$|^sl\.?\s*no|^sr\.?\s*no|^s\.\s*n\.?$|^serial", None),
    ("reason", r"reason|obstacle|bottleneck|issue|constraint", None),
    ("expenditure", r"expenditure|financial\s+progress|released|utili[sz]ed|allocat", None),
    ("sched_revised", r"schedul\w*\s*(?:original\s*)?/?\s*(?:original\s*/\s*)?revis\w*|schedul\w*[^|]{0,40}/\s*(?:likely|revis)"
                      r"|original\s*/\s*revis", None),
    ("actual", r"\bactual\s*(?:date\s+of\s+)?(?:/\s*expected\s+)?complet|date\s+of\s+actual\s+complet|\bactual\s+date|"
               r"date\s+of\s+commissioning|^date\s+of\s+completion\s*/\s*likely", None),
    ("revised", r"(?:revis\w*|likely|expected|anticipated|extended|target\w*|present\s+target|probable|tentative)"
                r"[^|]{0,40}(?:complet|date|pdc)|\bpdc\b|\beot\b", None),
    ("sched", r"schedul\w*[^|]{0,30}complet|original[^|]{0,30}complet|stipulated[^|]{0,30}complet|"
              r"^completion\s+date$|^date\s+of\s+completion$|schedule[d]?\s+date", None),
    ("sanction_date", r"date\s+of\s+sanction|sanction\w*\s+date", None),
    ("award", r"date\s+of\s+award|award\w*\s+date|\bloa\b", None),
    ("start", r"appointed\s+date|date\s+of\s+(?:commence|start)|start\s+date|commencement\s+date|date\s+of\s+appoint", None),
    ("progress", r"physical\s+progress|phy\.?\s+progress|progress\s*\(?\s*%|%\s*(?:of\s+)?progress|^progress|"
                 r"work\s+progress|progress\s+of\s+work", r"financial"),
    ("cost", r"(?:total\s+)?(?:project|capital|civil|sanction\w*|santion\w*|awarded|bid|contract|estimated)\s+cost|"
             r"^tpc|\bcost\b[^|]{0,30}(?:cr|crore)|^cost$|sanction\w*\s+amount", r"per\s+km|expenditure"),
    ("length_done", r"length[^|]{0,30}(?:complet|construct|achiev)|(?:complet|construct)\w*\s+length", None),
    ("length", r"length|\(km\)|in\s+km", r"passing|constituency|complet|construct|awarded|balance"),
    ("nh", r"^(?:new\s+)?n\.?h\.?(?:\s*no\.?| number)?$|^nh\s*no|national\s+highway\s+no", None),
    ("state", r"^(?:name\s+of\s+(?:the\s+)?)?state(?:s)?(?:\s*/\s*uts?)?(?:\(s\))?$", None),
    ("status", r"status|present\s+position|remarks|current\s+stage|stage\s+of", None),
    ("name", r"name\s+of\s+(?:the\s+)?(?:project|work|stretch|section|package|expressway|corridor|road|highway)|"
             r"project\s+name|^projects?$|project\s+stretch|^stretch|^name\s+of\s+work|^work$|corridor\s+name|"
             r"^details$|^description|^particulars|^section$|^package", None),
]
_RULES = [(k, re.compile(p, re.I), re.compile(x, re.I) if x else None) for k, p, x in COLUMN_RULES]
_NEEDS = {"sched", "revised", "sched_revised", "actual", "status", "progress", "cost"}


def split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [" ".join(c.split()) for c in s.split("|")]


def classify_header(cells: list[str]) -> list[str | None] | None:
    """Column kinds for a header row, or None when the row is not a header we can use (it needs a name column and
    at least one of: a completion date, status, progress or cost column)."""
    kinds: list[str | None] = []
    for c in cells:
        t = " ".join(c.lower().split())
        kind = None
        if t and not re.fullmatch(r"[\d.,%\s-]+", t):
            for k, rx, not_rx in _RULES:
                if rx.search(t) and not (not_rx and not_rx.search(t)):
                    kind = k
                    break
        kinds.append(kind)
    seen: set[str] = set()
    for i, k in enumerate(kinds):  # the first column of a kind is the one read (except dates in two "sched" columns)
        if k in seen and k not in ("sno",):
            kinds[i] = None
        elif k:
            seen.add(k)
    if "name" not in seen or not (seen & _NEEDS):
        return None
    return kinds


def tables(body: str) -> list[dict]:
    """[{header, kinds, rows: [(line, cells)]}] for every table of an answer that has a usable header."""
    out: list[dict] = []
    block: list[str] = []
    blocks: list[list[str]] = []
    for ln in (body or "").splitlines():
        if ln.lstrip().startswith("|"):
            block.append(ln.strip())
        else:
            if block:
                blocks.append(block)
                block = []
    if block:
        blocks.append(block)
    prev: dict | None = None
    for b in blocks:
        cur: dict | None = None
        for ln in b:
            cells = split_row(ln)
            kinds = classify_header(cells)
            if kinds is not None:
                cur = {"header": cells, "kinds": kinds, "rows": []}
                out.append(cur)
                continue
            if cur is None and prev is not None and len(cells) == len(prev["header"]):
                cur = {"header": prev["header"], "kinds": prev["kinds"], "rows": [], "continued": True}
                out.append(cur)
            if cur is not None and len(cells) >= len(cur["header"]) - 1 and sum(bool(c) for c in cells) >= 2:
                cur["rows"].append((ln, cells))
        if cur is not None:
            prev = cur
    return [t for t in out if t["rows"]]


# ---------------------------------------------------------------------------
# a row -> parsed fields
# ---------------------------------------------------------------------------

_UC = re.compile(r"under\s+(?:construction|implementation|execution|progress)|in\s+progress|work\s+in\s+progress|"
                 r"ongoing|on-going|being\s+executed|physical\s+progress", re.I)
_DONE = re.compile(r"\bcompleted\b|work\s+completed|open(?:ed)?\s+(?:to|for)\s+traffic|p?cc\s+issued|pcod|"
                   r"completion\s+certificate\s+issued|under\s+o\s*&\s*m|under\s+operation|commissioned", re.I)
_CERT = re.compile(r"(?:\bp?cc\b|pcod|\bcod\b|completion\s+certificate|completed\s+on)\s*(?:issued|granted|achieved)?"
                   r"[^|\d]{0,25}(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})", re.I)
_PART = re.compile(r"\bpkg\b|\bpackage\b|\bphase\b|\bsection\b|\bstretch\b|\bportion\b|\boverlap\w*|\bkm\.?\s*\d|\bch\.?\s*\d|\d\+\d{3}|"
                   r"\bfrom\b.{3,60}\bto\b|\bspur\b|\bconnector\b|\bbypass\b|\bbridge\b|\bflyover\b|\brob\b", re.I)
_NOT_DONE = re.compile(r"to\s+be\s+completed|likely|expected|target|will\s+be|not\s+completed|substantially|partially|"
                       r"partly|except|balance|remaining", re.I)
_TERM = re.compile(r"terminat|foreclos|rescind|contract\s+cancel", re.I)
# a notice is not a termination ("Intention to Terminate notice issued ... Lenders have exercised their right of
# substitution", VME Package X, Lok Sabha 30-Jul-2026; "Termination notice issued", Package VIII, 05-Feb-2026)
_TERM_NOTICE = re.compile(r"intention\s+to\s+terminat|terminat\w*\s+notice|notice\s+(?:of|for)\s+terminat|"
                          r"show[\s-]*cause|cure\s+period|substitution", re.I)
_TERM_FIRM = re.compile(r"(?:contract|agreement)\s+(?:has\s+been\s+|was\s+|is\s+|stands\s+)?terminated|"
                        r"terminated\s+(?:on|due|for|w\.?e\.?f)|stands\s+terminated|foreclos|rescind|contract\s+cancel", re.I)
_NOT_STARTED = re.compile(r"dpr|bids?\s+(?:invited|received|under)|tender|yet\s+to\s+(?:be\s+)?(?:award|start|commence)|"
                          r"not\s+(?:yet\s+)?(?:awarded|started|commenced)|appointed\s+date\s+(?:yet|awaited|not)|"
                          r"alignment|land\s+acquisition\s+in\s+progress|under\s+bidding", re.I)


def status_of(text: str) -> str | None:
    """completed | terminated | under_construction | not_started | None from a status / remarks cell."""
    t = text or ""
    if not t.strip():
        return None
    if _TERM.search(t) and (_TERM_FIRM.search(t) or not _TERM_NOTICE.search(t)):
        return "terminated"
    if _TERM_NOTICE.search(t):
        return "under_construction"  # a notice served while the contract stands
    if _DONE.search(t) and not _NOT_DONE.search(t):
        return "completed"
    if _NOT_STARTED.search(t) and not _UC.search(t):
        return "not_started"
    if _UC.search(t):
        return "under_construction"
    return None


def parse_row(kinds: list[str | None], header: list[str], cells: list[str], doc_date: str | None) -> dict:
    get = {k: (cells[i] if i < len(cells) else "") for i, k in enumerate(kinds) if k}
    hdr = {k: header[i] for i, k in enumerate(kinds) if k and i < len(header)}
    f: dict = {"name": get.get("name") or "", "nh": get.get("nh") or None, "state": get.get("state") or None}
    ln = cell_number(get.get("length", ""))
    f["length_km"] = ln if ln and 0 < ln < 2500 else None
    if get.get("cost"):
        v = cell_number(get["cost"])
        unit = f"{hdr.get('cost', '')} {get['cost']}".lower()
        if v and v > 0 and re.search(r"\bcr\b|cr\.|crore|crs", unit) and not re.search(r"lakh", unit):
            f["cost_cr"], f["cost_header"] = v, hdr.get("cost")
    sched = cell_dates(get.get("sched", ""))
    rev = cell_dates(get.get("revised", ""))
    both = cell_dates(get.get("sched_revised", ""))
    if both and not sched and not rev:
        if len(both) >= 2:
            sched, rev = [both[0]], [both[-1]]
        else:
            f["target"] = both[0]  # one date in a "scheduled / revised" column: the current target
    f["scheduled"] = sched[0] if sched else None
    f["revised"] = rev[-1] if rev else None
    if not rev and re.search(r"as\s+(?:per\s+)?schedule", get.get("revised", ""), re.I) and sched:
        f["revised"] = sched[0]
    act = cell_dates(get.get("actual", ""))
    f["actual"] = act[-1] if act else None
    for k in ("award", "start", "sanction_date"):
        d = cell_dates(get.get(k, ""))
        f[k] = d[0] if d and len(d[0]) == 10 else None
    pm = re.search(r"(\d{1,3}(?:\.\d+)?)\s*%?", get.get("progress", "") or "")
    if not pm:
        pm = re.search(r"physical\s+progress\s*[-–:]*\s*(\d{1,3}(?:\.\d+)?)\s*%", " ".join(cells), re.I)
    if pm and 0 <= float(pm.group(1)) <= 100:
        f["progress_pct"] = float(pm.group(1))
    status_text = " ".join(x for x in (get.get("status"), get.get("revised") if not rev else None,
                                       get.get("sched_revised") if not both else None,
                                       get.get("progress") if not pm else None) if x)
    f["status_text"] = status_text or None
    f["status"] = status_of(status_text)
    # "PCC issued w.e.f. 25.08.2025": provisional completion, dated
    pcc = _CERT.search(" | ".join(cells))
    if pcc and not f["actual"]:
        d = cell_dates(pcc.group(1))
        f["actual"] = d[0] if d else None
        for k in ("target", "revised"):  # the certificate's date sat in the "revised / likely" column
            if f["actual"] and f.get(k) == f["actual"]:
                f[k] = None
    if f.get("revised") and f.get("scheduled") and f["revised"] == f["scheduled"]:
        f["revised"] = None  # "revised" column repeating the scheduled date: no revision
    if f["actual"] and doc_date and _end_of(f["actual"]) > date.fromisoformat(doc_date):
        # "actual / expected (likely) completion date" after the answer's own date: an expected date
        f["revised"], f["actual"] = f["revised"] or f["actual"], None
    elif f["actual"] and len(f["actual"]) == 7 and re.search(r"likely|expected", hdr.get("actual", ""), re.I):
        f["actual"] = None  # a month in a "likely / actual" column: which of the two is not said
    return f


# ---------------------------------------------------------------------------
# rows -> entities -> events / costs
# ---------------------------------------------------------------------------

def _resolve(gaz: M.Gazetteer, f: dict, title: str, doc_states: set[str]) -> tuple[M.Resolved | None, str | None]:
    name = f["name"]
    if len(name) < 8:
        return None, "no project name in the row"
    nh = f.get("nh") or ""
    text = name + (f" on NH-{nh}" if nh and not re.search(r"nh|ne-", nh, re.I) and "NH" not in name.upper() else
                   (f" {nh}" if nh else ""))
    row_states = M.states_in(f.get("state") or "") or M.states_in(name)
    states = row_states or doc_states
    res = M.resolve(gaz, gaz.find(text), text, states)
    if not res:  # the row names a package of the corridor the answer is about ("Package-2", "Vadodara to Padra")
        t2 = f"{text} ({title.split(':', 1)[-1].strip()})"
        res = M.resolve(gaz, gaz.find(t2), t2, states)
        res = [r for r in res if r.kind == "project"]  # the title's corridor alone is not this row
    if not res:
        return None, "no project / corridor of ours matches the name"
    res.sort(key=lambda r: -r.score)
    best = res[0]
    if best.kind == "project":
        conflict = M.project_row_conflict(gaz.entities[best.entity], name, nh, f.get("state") or "")
        if conflict:
            return None, conflict
    if best.score < 0.7:
        return None, f"best match {best.entity} scored only {best.score:.2f}"
    if len(res) > 1 and res[1].score > best.score - 0.15:
        return None, "ambiguous: " + ", ".join(f"{r.entity} ({r.score:.2f})" for r in res[:3])
    if best.scope == "section":
        return None, f"a section of {best.entity}, not the whole"
    if best.kind == "corridor" and _PART.search(name):
        return None, f"a package / part of {best.entity}, not the whole corridor"
    return best, None


def build(conn, docs: list[dict], gaz: M.Gazetteer | None = None, lengths: dict[str, float] | None = None
          ) -> tuple[list[dict], list[dict], list[dict]]:
    """(rows, events, costs) for the given sansad documents ({id, url, title, published_at, body, meta})."""
    from .enrich_extract import STAGE, event_title
    from .costs import classify_basis

    gaz = gaz or M.build(conn)
    if lengths is None:
        lengths = {r.public_id: r.length_km for r in conn.execute(
            select(db.registry_projects.c.public_id, db.registry_projects.c.length_km)) if r.length_km}
    now = db.now_iso()
    rows_out, events, costs = [], {}, {}
    for d in docs:
        body = d.get("body") or ""
        if "|" not in body:
            continue
        meta = db.loads(d["meta"], {}) if isinstance(d.get("meta"), str) else (d.get("meta") or {})
        house = meta.get("house") or "Parliament"
        title = d.get("title") or ""
        doc_date = (d.get("published_at") or "")[:10] or None
        doc_states = M.states_in(f"{title}\n{body[:4000]}")
        norm_body = " ".join(body.split())
        for tno, t in enumerate(tables(body), 1):
            for rno, (line, cells) in enumerate(t["rows"], 1):
                f = parse_row(t["kinds"], t["header"], cells, doc_date)
                ent, why = _resolve(gaz, f, title, doc_states)
                if ent is not None and ent.kind == "corridor":
                    # a row labelled with the corridor's name is often one package of it: the whole corridor only
                    # when the row's length is the corridor's (the sum of its packages we hold)
                    total = sum(lengths.get(m) or 0 for m in gaz.entities[ent.entity].members)
                    if not f.get("length_km") or not total or not 0.6 <= f["length_km"] / total <= 1.6:
                        ent, why = None, (f"names {ent.entity}, but the row's length "
                                          f"({f.get('length_km')} km) is not the corridor's ({total:.0f} km held)")
                if ent is not None and ent.kind == "project" and f.get("length_km") and lengths.get(ent.entity):
                    ratio = f["length_km"] / lengths[ent.entity]
                    if not 0.6 <= ratio <= 1.67:
                        ent, why = None, (f"length {f['length_km']:g} km differs from {ent.entity}'s "
                                          f"{lengths[ent.entity]:g} km")
                quote = " ".join(line.split())[:1200]
                verified = quote in norm_body or " ".join(line.split()) in norm_body
                rid = es_id(d["id"], tno, rno)
                rows_out.append({
                    "id": rid, "doc_id": d["id"], "doc_date": doc_date, "house": house, "table_no": tno, "row_no": rno,
                    "header": db.dumps(t["header"]), "kinds": db.dumps(t["kinds"]), "row": line[:4000],
                    "name": f["name"][:600], "fields": db.dumps({k: v for k, v in f.items() if v not in (None, "")
                                                                 and k != "name"}),
                    "entity_id": ent.entity if ent else None, "entity_kind": ent.kind if ent else None,
                    "score": ent.score if ent else None, "reasons": db.dumps(ent.reasons[:5]) if ent else None,
                    "why_not": why, "updated_at": now})
                if ent is None or not verified:
                    continue
                conf = 0.85 if ent.score >= 0.85 else 0.7
                base_data = {"table": tno, "row": rno, "header": t["header"], "match": ent.reasons[:4],
                             "doc_title": title[:200], "doc_date": doc_date, "length_km": f.get("length_km"),
                             "progress_pct": f.get("progress_pct"), "status_text": (f.get("status_text") or "")[:200] or None}

                def ev(etype, d_iso, kind, basis, extra=None, _ent=ent, _d=d, _quote=quote, _conf=conf, _bd=base_data):
                    if not d_iso:
                        return
                    key = (_ent.entity, etype, d_iso, kind)
                    row = {"id": es_id(EXTRACTOR, _ent.entity, etype, d_iso, kind, _d["id"]),
                           "entity_id": _ent.entity, "entity_kind": _ent.kind, "event_type": etype,
                           "stage": STAGE[etype], "event_date": d_iso, "date_kind": kind, "date_basis": basis,
                           "scope": "whole", "section": None, "title": event_title(etype, kind),
                           "quote": _quote, "quote_verified": True, "date_verified": basis == "stated",
                           "source": SOURCE, "source_url": _d["url"], "doc_id": _d["id"],
                           "publisher": f"{house} answer", "confidence": _conf, "extractor": EXTRACTOR,
                           "curated": False, "data": db.dumps({**_bd, **(extra or {})}),
                           "first_seen_at": now, "updated_at": now}
                    if key not in events or events[key]["confidence"] < row["confidence"]:
                        events[key] = row

                done = f.get("status") == "completed" or bool(f.get("actual"))
                if f.get("actual"):
                    ev("completion", f["actual"], "actual", "stated", {"which": "actual_completion"})
                elif f.get("status") == "completed" and doc_date:
                    ev("completion", doc_date, "reported", "document_date", {"which": "status_completed"})
                if not done:
                    if f.get("revised"):
                        extra = {"which": "revised_completion", "scheduled": f.get("scheduled")}
                        if f.get("scheduled"):
                            extra["delta_days"] = (_end_of(f["revised"]) - _end_of(f["scheduled"])).days
                        ev("completion", f["revised"], "planned", "stated", extra)
                    elif f.get("target"):
                        ev("completion", f["target"], "planned", "stated", {"which": "scheduled_or_revised"})
                    elif f.get("scheduled"):
                        ev("completion", f["scheduled"], "planned", "stated", {"which": "scheduled_completion"})
                    if f.get("status") == "terminated" and doc_date:
                        ev("termination", doc_date, "reported", "document_date")
                    elif doc_date and (f.get("status") == "under_construction"
                                       or (f.get("progress_pct") is not None and 0 < f["progress_pct"] < 100
                                           and f.get("status") is None)):
                        ev("status_under_construction", doc_date, "reported", "document_date")
                if f.get("award"):
                    ev("award", f["award"], "actual", "stated")
                if f.get("start"):
                    ev("appointed_date", f["start"], "actual", "stated")
                if f.get("cost_cr"):
                    amt = int(round(f["cost_cr"] * 1e7))
                    hdr = f.get("cost_header") or ""
                    kind = "awarded_bid" if re.search(r"award|bid|contract", hdr, re.I) else "sanctioned"
                    basis = classify_basis(hdr)
                    cid = es_id(EXTRACTOR + "-cost", ent.entity, kind, amt, d["id"])
                    costs[cid] = {"id": cid, "entity_id": ent.entity, "entity_kind": ent.kind, "item_type": "document",
                                  "item_id": d["id"], "cost_kind": kind, "amount_inr": amt, "basis": basis,
                                  "as_of_date": doc_date, "incl_gst": None, "scope_km": f.get("length_km"),
                                  "scope_note": None, "raw_text": f"{f['cost_cr']:g} ({hdr})"[:200], "source": SOURCE,
                                  "source_url": d["url"], "evidence": quote[:800], "quote_verified": True,
                                  "confidence": conf - 0.1, "extractor": EXTRACTOR,
                                  "data": db.dumps({"publisher": f"{house} answer", "doc_title": title[:200],
                                                    "header": hdr}), "created_at": now}
    return rows_out, list(events.values()), list(costs.values())


def es_id(*parts) -> str:
    import hashlib

    return hashlib.sha256("|".join("" if p is None else str(p) for p in parts).encode()).hexdigest()[:32]


def run(eng, log=print) -> dict:
    """Parse every stored Parliament answer's tables, store the rows, publish the linked rows' events / costs."""
    from .sources import award_store as S

    ensure_tables(eng)
    with eng.connect() as conn:
        docs = [dict(r) for r in conn.execute(select(
            db.documents.c.id, db.documents.c.url, db.documents.c.title, db.documents.c.published_at,
            db.documents.c.body, db.documents.c.meta).where(db.documents.c.source == SOURCE,
                                                            db.documents.c.body.like("%|%"))).mappings()]
        rows, events, costs = build(conn, docs)
    with eng.begin() as conn:
        conn.execute(annexure_rows.delete())
        for i in range(0, len(rows), 400):
            conn.execute(annexure_rows.insert(), rows[i:i + 400])
    pub = S.publish(eng, EXTRACTOR, events, costs)
    st = summary_of(rows, events)
    st.update({"answers_with_tables": len({r["doc_id"] for r in rows}), "published_events": pub["events"],
               "published_costs": pub["costs"]})
    log(f"[sansad/annexures] {st}")
    return st


def summary_of(rows: list[dict], events: list[dict]) -> dict:
    which = Counter()
    revised_entities, house_rev = set(), Counter()
    by_doc_house = {r["doc_id"]: r["house"] for r in rows}
    for e in events:
        data = db.loads(e["data"], {}) or {}
        if e["event_type"] == "completion" and e["date_kind"] == "planned":
            which[data.get("which")] += 1
            if data.get("which") == "revised_completion":
                revised_entities.add(e["entity_id"])
                house_rev[by_doc_house.get(e["doc_id"])] += 1
    return {"rows": len(rows), "rows_linked": sum(bool(r["entity_id"]) for r in rows),
            "rows_by_house": dict(Counter(r["house"] for r in rows)),
            "entities_linked": len({r["entity_id"] for r in rows if r["entity_id"]}),
            "events_by_type": dict(Counter(f"{e['event_type']}/{e['date_kind']}" for e in events)),
            "planned_by_kind": dict(which), "entities_with_revised_target": len(revised_entities),
            "revised_target_events_by_house": dict(house_rev)}
