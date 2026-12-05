"""MoSPI's monthly Flash Report on central sector infrastructure projects costing Rs 150 crore and above (PAIMANA).

    list   POST https://www.mospi.gov.in/api/publications-reports/get-web-publications-report-list
           (the JSON the ministry's "Publications / Reports" page reads; anonymous, no captcha)
    report https://www.mospi.gov.in/uploads/publications_reports/<...>_FlashReport_<Month>_<YYYY>.pdf

The report is generated from the PAIMANA portal (paimana-proj.mospi.gov.in) from what the line ministries enter on
the CRIP portal. Table 6 ("All Ongoing Projects") prints one row per project: name, implementing agency (NHAI / MoRTH
/ NHIDCL for roads), PAIMANA project code, state, approval and start month, original / revised date of commissioning,
original / revised cost, cumulative expenditure and physical progress. Table 3 lists the projects completed in the
month (with the actual month of completion). Three ministries' rows are read: Road Transport & Highways (here),
Railways, and Housing & Urban Affairs' urban public transport (metro / RRTS) (both linked in sources/mospi_transit.py).
Every other ministry (power, coal, telecom ...) is skipped.

Access. robots.txt on www.mospi.gov.in is the site's HTML shell (no rules). The list is one POST; a report PDF is read
only when its URL is new; the list itself at most weekly. MoSPI's copyright policy (2026) allows reproduction and reuse
with prominent attribution, modified data marked as such and never presented as MoSPI's official statistics; the
report's rows are the ministries' own data as entered on CRIP, so the ministry is named too.

Privacy. The tables carry no personal data (no names, phone numbers or e-mail addresses were found); the PDF itself is
not kept: the raw store keeps the parsed rows as JSON (with the PDF's sha256 and URL).

Matching (link_rows). The NHIDCL scorer (state, NH, place names, km range, length, cost) against every NHAI, MoRTH and
NHIDCL record we hold; only a clear 1:1 match is `accepted`. Records (materialise): a MoRTH row (state PWD NH wings)
with no plausible record of ours at all becomes a record of its own (layer `mospi_flash_register`, list-only like
NHIDCL's register-only records); a row with a weak or ambiguous candidate is held, never created, so no duplicate is
made. NHAI and NHIDCL rows never create records (their own registers are held in full: an unmatched row there is a
matching gap, not a new project).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import Column, Float, Integer, MetaData, String, Table, Text, inspect, select

from .. import db, registry
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from . import award_store as S
from .award_link import canon_state, endpoints, km_ranges, nh_in_text, states_in

SOURCE = "mospi_flash"
LAYER = "mospi_flash_register"
LIST_API = "https://www.mospi.gov.in/api/publications-reports/get-web-publications-report-list"
SITE = "https://www.mospi.gov.in/"
PORTAL = "https://paimana-proj.mospi.gov.in"
REFRESH_DAYS = 7
CONFIDENT = 0.85
PUBLISHER = "MoSPI Flash Report"  # + ", <Month YYYY>": the label a page shows beside the fact (the full title: TITLE)
TITLE = "Flash Report on Central Sector Infrastructure Projects (Rs 150 crore and above)"
ROAD_MINISTRY = re.compile(r"^Ministry of Road Transport\s*&\s*Highways$", re.I)
RAIL_MINISTRY = re.compile(r"^Ministry of Railways$", re.I)
URBAN_MINISTRY = re.compile(r"^Ministry of Housing\s*&\s*Urban Affairs$", re.I)
URBAN_TRANSPORT = re.compile(r"urban public transport|\bmetro\b|\brrts\b|rapid transit", re.I)  # the MoHUA sector kept
# 2: the railway and urban public transport rows are kept too (1: road rows only). An edition read by an older parser
# is read again once (crawl), so the new rows appear without waiting for the next edition.
PARSER = 2
ROAD_AGENCIES = ("NHAI", "MoRTH", "NHIDCL")
IST = ZoneInfo("Asia/Kolkata")
_MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"), 1)}

logging.getLogger("pdfminer").setLevel(logging.ERROR)

mospi_metadata = MetaData()

mospi_reports = Table(
    "mospi_reports", mospi_metadata,
    Column("id", String(64), primary_key=True),  # sha256 of the PDF
    Column("url", Text, nullable=False),
    Column("month", String(7)),  # YYYY-MM the report is "as of"
    Column("title", Text),
    Column("published", String(10)),  # the list's publication date
    Column("pdf_bytes", Integer),
    Column("pages", Integer),
    Column("rows", Integer),  # rows kept (the three ministries above)
    Column("raw_path", Text),  # raw store path of the parsed rows (JSON); the PDF is not kept
    Column("text", Text),  # the kept rows, one per line, cells joined by " | " (quote verification)
    Column("stats", Text),
    Column("first_seen_at", String(40)),
    Column("last_checked_at", String(40)),
    Column("parser", Integer),  # PARSER when the edition was read (None: 1)
)

mospi_rows = Table(
    "mospi_rows", mospi_metadata,
    Column("id", String(64), primary_key=True),  # sid(report id, table, code, sl)
    Column("report_id", String(64), nullable=False, index=True),
    Column("month", String(7)),
    Column("tbl", String(12)),  # ongoing | completed
    Column("ministry", String(80)),  # as printed ("Ministry of Railways"); None: a road row read by parser 1
    Column("sector", String(80)),  # the heading under the ministry ("Railways", "Urban Public Transport")
    Column("sl", Integer),
    Column("code", String(20), index=True),  # PAIMANA project code (stable across editions)
    Column("legacy_code", String(40)),
    Column("pmgid", String(40)),
    Column("agency", String(40)),
    Column("state", String(60)),  # the one state, else None (multi-state rows: `states`)
    Column("states", Text),  # JSON list
    Column("state_raw", String(120)),
    Column("name", Text),
    Column("nh", Text),  # JSON list of NH numbers named in the project name
    Column("length_km", Float),  # from a km range or a "N km" length in the name
    Column("approval", String(7)),  # YYYY-MM
    Column("start", String(7)),
    Column("doc_original", String(7)),  # original / target date of commissioning
    Column("doc_revised", String(7)),
    Column("completed", String(7)),  # actual month of completion (table 3)
    Column("cost_original_cr", Float),
    Column("cost_revised_cr", Float),
    Column("expenditure_cr", Float),
    Column("progress_pct", Float),
    Column("quote", Text),  # the row as printed, cells joined by " | "
    Column("registry_id", String(160), index=True),
    Column("entity_id", String(160)),
    Column("match", String(20)),  # accepted | part | weak | unlinked | record | skipped; rail / metro rows also: held
    Column("score", Float),
    Column("reasons", Text),  # JSON list
    Column("unlinked_reason", Text),
    Column("plausible", Text),  # JSON: records that may be this row's project (never created while any)
    Column("nh_fill", String(12)),  # the NH number this row gives its record, which publishes none (nh_fill_check)
    Column("nh_note", Text),  # why a record without an NH number did not take this row's (held rows only)
    Column("updated_at", String(40)),
)


def ensure_tables(eng) -> None:
    from .. import enrich_store as es

    es.ensure_tables(eng)
    have = set(inspect(eng).get_table_names())
    if any(t not in have for t in mospi_metadata.tables):
        mospi_metadata.create_all(eng)
    from sqlalchemy import text
    for t in mospi_metadata.tables.values():  # columns added after the first release of these tables
        cols = {c["name"] for c in inspect(eng).get_columns(t.name)}
        for c in t.columns:
            if c.name not in cols:
                with eng.begin() as conn:
                    conn.execute(text(f'ALTER TABLE {t.name} ADD COLUMN "{c.name}" {c.type.compile(eng.dialect)}'))


def client(eng, run_id: str | None = None) -> PoliteClient:
    # store=False: only the parsed road rows are written to the raw store (store_content), never the 6 MB PDF
    return PoliteClient(SOURCE, run_id, store=False, engine=eng, timeout=120, max_retries=1)


# ---------------------------------------------------------------------------
# the publications list -> Flash Report editions
# ---------------------------------------------------------------------------

LIST_BODY = {"page_no": 1, "page_size": 20, "search_term": "Flash Report", "sort_field": "published_year",
             "sort_order": "DESC", "lang": "en", "data_source": "web"}
_TITLE_MONTH = re.compile(r"flash\s*report.*?\b(" + "|".join(_MONTHS) + r")\b[\s,_-]*(20\d{2})", re.I | re.S)


def month_of(text: str | None) -> str | None:
    """'... Flash Report ... - October 2026' / 'FlashReport_October_2026_(1)_.pdf' -> '2026-10'."""
    m = _TITLE_MONTH.search((text or "").replace("_", " "))
    return f"{int(m.group(2)):04d}-{_MONTHS[m.group(1).lower()]:02d}" if m else None


def editions(payload: dict) -> list[dict]:
    """The list API's JSON -> [{month, url, title, published}], newest month first (one per month: the latest upload)."""
    out: dict[str, dict] = {}
    for it in (payload or {}).get("data") or []:
        f = it.get("file_one") or {}
        path = f.get("path") or ""
        if not path.lower().endswith(".pdf"):
            continue
        title = re.sub(r"<[^>]+>", " ", it.get("title") or it.get("title_en") or "")
        title = " ".join(title.replace("&amp;", "&").split())
        month = month_of(title) or month_of(f.get("filename") or path)
        if not month:
            continue
        url = path if path.startswith("http") else SITE + path.lstrip("/")
        e = {"month": month, "url": url, "title": title, "published": (it.get("published_year") or "")[:10] or None}
        if month not in out or (e["published"] or "") > (out[month]["published"] or ""):
            out[month] = e
    return sorted(out.values(), key=lambda e: e["month"], reverse=True)


# ---------------------------------------------------------------------------
# the PDF -> rows (pdfplumber words with their positions and fonts)
# ---------------------------------------------------------------------------

def page_words(page) -> list[dict]:
    return [{"text": w["text"], "x0": round(w["x0"], 1), "x1": round(w["x1"], 1), "top": round(w["top"], 1),
             "bottom": round(w["bottom"], 1), "font": w.get("fontname") or ""}
            for w in page.extract_words(extra_attrs=["fontname"])]


def _lines(words: list[dict], tol: float = 2.5) -> list[list[dict]]:
    out: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if out and abs(out[-1][0]["top"] - w["top"]) <= tol:
            out[-1].append(w)
        else:
            out.append([w])
    return [sorted(l, key=lambda w: w["x0"]) for l in out]


def _text(ws: list[dict]) -> str:
    return " ".join(w["text"] for w in ws)


_MMYYYY = re.compile(r"^\(?(\d{1,2})/(\d{4})\)?$")
_NUM = re.compile(r"^\(?(-?\d[\d,]*(?:\.\d+)?)\)?$")
_IDS_LINE = re.compile(r"^\([^()]*\)\s*\([^()]*\)$")  # "(-) (-)" / "(OCMS code) (PMGID)": the end of a table-6 row
_CODE_LINE = re.compile(r"^\(?(\d{5,8})\)?$")  # the PAIMANA project code


def page_kind(words: list[dict]) -> str | None:
    """'ongoing' (table 6, All Ongoing Projects), 'completed' (table 3) or None (any other page)."""
    head = _text([w for w in words if w["top"] < 175])
    if re.search(r"\bAll Ongoing Projects\b", head):
        return "ongoing"
    if re.search(r"\bCompleted Projects During Month\b", head):
        return "completed"
    return None


def report_month(words: list[dict]) -> str | None:
    head = _text([w for w in words if w["top"] < 175 and w["x0"] > 700])
    m = re.search(r"\b(" + "|".join(_MONTHS) + r")\s+(20\d{2})\b", head, re.I)
    return f"{int(m.group(2)):04d}-{_MONTHS[m.group(1).lower()]:02d}" if m else None


@dataclass
class Columns:
    name_x1: float  # name / agency / code column ends here (State starts)
    edges: list[tuple[str, float]] = field(default_factory=list)  # (column, left edge), left to right
    body_top: float = 0.0
    body_bottom: float = 1e9


def columns(words: list[dict], kind: str) -> Columns | None:
    """Column edges from the page's own header row (the State / Date of Approval / ... headings)."""
    head = [w for w in words if 170 < w["top"] < 300]

    def first(rx: str, cond=lambda w: True) -> dict | None:
        c = [w for w in head if re.fullmatch(rx, w["text"]) and cond(w)]
        return min(c, key=lambda w: (w["top"], w["x0"])) if c else None

    state = first(r"State")
    approval = first(r"Approval")
    if not (state and approval):
        return None
    appr = min((w for w in head if abs(w["top"] - approval["top"]) < 2 and w["x0"] < approval["x0"]
                and w["x0"] > state["x1"]), key=lambda w: w["x0"], default=approval)
    if kind == "completed":
        doc = first(r"Actual", lambda w: w["x0"] > approval["x1"])
    else:
        doc = first(r"Orig[i]?nal/Target", lambda w: w["x0"] > approval["x1"])
    cost = first(r"Orig[i]?nal", lambda w: doc is not None and w["x0"] > doc["x1"] + 5)
    cum = first(r"Cumulative")
    if not (doc and cost and cum):
        return None
    # names wrap well before the State column; a long state name ("Jammu and Kashmir") starts left of its heading
    name_x1 = state["x0"] - (30 if kind == "ongoing" else 45)
    edges = [("state", name_x1), ("approval", appr["x0"] - 8), ("doc", doc["x0"] - 10),
             ("cost", cost["x0"] - 8), ("expenditure", cum["x0"] - 6)]
    if kind == "ongoing":
        phys = first(r"Physical")
        if not phys:
            return None
        edges.append(("progress", phys["x0"] - 6))
    heads = [w for w in head if w["text"] in ("(PMGID)", "Crore", "MM/YYYY", "(%)")]
    body_top = max((w["bottom"] for w in heads), default=250) + 2
    foot = [w for w in words if w["text"] == "Project" and w["x0"] < 100 and w["top"] > 1300]
    return Columns(name_x1, edges, body_top, min((w["top"] for w in foot), default=1e9) - 2)


def _col(w: dict, cols: Columns) -> str:
    c = "sl" if w["x0"] < 80 else "name"
    for name, x in cols.edges:
        if w["x0"] >= x:
            c = name
    return c


def kept(ministry: str | None, sector: str | None) -> bool:
    """The rows read: the road ministry's, the railway ministry's, and MoHUA's urban public transport (metro / RRTS)."""
    if not ministry:
        return False
    if ROAD_MINISTRY.search(ministry) or RAIL_MINISTRY.search(ministry):
        return True
    return bool(URBAN_MINISTRY.search(ministry) and sector and URBAN_TRANSPORT.search(sector))


def is_road(r: dict) -> bool:
    """A road ministry row (rows read by parser 1 carry no ministry: they are all road rows)."""
    return not r.get("ministry") or bool(ROAD_MINISTRY.search(r["ministry"]))


def parse_pages(pages: list[list[dict]], *, keep=kept) -> dict:
    """Pages of words -> {month, rows: [raw row dicts], stats}. Rows of table 6 and table 3 under the kept ministries
    (keep(ministry, sector))."""
    rows: list[dict] = []
    stats: Counter = Counter()
    month = None
    ministry = sector = None
    last_kind = None
    for words in pages:
        kind = page_kind(words)
        month = month or report_month(words)
        if kind != last_kind:  # a new table: its rows carry their own ministry headings
            ministry = sector = None
            last_kind = kind
        if kind is None:
            continue
        cols = columns(words, kind)
        if cols is None:
            stats["page_no_header"] += 1
            continue
        stats[f"pages_{kind}"] += 1
        body = [w for w in words if cols.body_top <= w["top"] < cols.body_bottom]
        name_ws = [w for w in body if 80 <= w["x0"] < cols.name_x1]
        lines = _lines(name_ws)
        # group the name-column lines into records: name lines .. (Agency) .. code .. [ids line]
        recs: list[dict] = []
        cur: list[list[dict]] = []
        for ln in lines:
            t = _text(ln)
            cur.append(ln)
            end = bool(_IDS_LINE.match(t)) if kind == "ongoing" else bool(_CODE_LINE.match(t))
            if kind == "completed" and end:
                # a bare number is only the code after the agency line
                end = any(re.match(r"^\(.*\)$", _text(x)) and "BoldOblique" in x[0]["font"] for x in cur[:-1])
            if end:
                recs.append({"lines": cur})
                cur = []
        if cur:
            for ln in cur:  # trailing headers (ministry / sector of the next page's first row)
                t = _text(ln)
                if re.match(r"^Total\s*\(", t):
                    continue
                if re.match(r"^(Ministry|Department) of\b", t):
                    ministry, sector = t, None
                else:
                    sector = t
            stats["trailing_lines"] += len(cur)
        for rec in recs:
            lns = rec["lines"]
            ai = next((i for i, l in enumerate(lns) if "Oblique" in l[0]["font"] and _text(l).startswith("(")), None)
            if ai is None:
                stats["no_agency_line"] += 1
                continue
            # header lines (ministry, sector, "Total (n)") sit above the name, set apart by a wider gap
            name_lines = lns[:ai]
            start = 0
            for i in range(1, len(name_lines)):
                if name_lines[i][0]["top"] - name_lines[i - 1][0]["top"] > 14.5:
                    start = i
            for hl in name_lines[:start]:
                t = _text(hl)
                if re.match(r"^Total\s*\(", t):
                    continue
                if re.match(r"^(Ministry|Department|Cabinet|NITI)\b", t):
                    ministry, sector = t, None
                else:
                    sector = t
            name_lines = name_lines[start:]
            agency_lines = [lns[ai]]
            j = ai + 1
            while j < len(lns) and not _CODE_LINE.match(_text(lns[j])) and not _IDS_LINE.match(_text(lns[j])):
                agency_lines.append(lns[j])  # an agency name wrapped over two lines
                j += 1
            code_t = _text(lns[j]) if j < len(lns) else ""
            ids_t = _text(lns[j + 1]) if j + 1 < len(lns) else ""
            if not keep(ministry, sector):
                stats["rows_other_ministry"] += 1
                continue
            top = name_lines[0][0]["top"] if name_lines else lns[ai][0]["top"]
            bottom = lns[-1][0]["bottom"]
            cells: dict[str, list[dict]] = defaultdict(list)
            for w in body:
                mid = (w["top"] + w["bottom"]) / 2
                if top - 3 <= mid <= bottom + 3:
                    c = _col(w, cols)
                    if c != "name":
                        cells[c].append(w)
            # words after the agency's closing bracket on its line belong to the State column ("(NHAI) (Puducherry,")
            ag_t = " ".join(_text(l) for l in agency_lines)
            am = re.match(r"\(([^()]*)\)\s*(.*)$", ag_t)
            agency = am.group(1) if am else ag_t.strip("() ")
            spill = am.group(2).split() if am and am.group(2) else []
            cm = _CODE_LINE.match(code_t)
            ids = re.findall(r"\(([^()]*)\)", ids_t) if kind == "ongoing" else []
            rows.append({
                "tbl": kind, "ministry": ministry, "sector": sector,
                "sl": _text(cells["sl"]),
                "name": " ".join(_text(l) for l in name_lines),
                "agency": agency,
                "code": cm.group(1) if cm else None,
                "legacy_code": ids[0] if ids else None, "pmgid": ids[1] if len(ids) > 1 else None,
                **{c: [w["text"] for w in sorted(cells[c], key=lambda w: (w["top"], w["x0"]))]
                   for c in ("state", "approval", "doc", "cost", "expenditure", "progress")},
            })
            if spill:
                rows[-1]["state"] = spill + rows[-1]["state"]
            stats[f"rows_{kind}"] += 1
    return {"month": month, "rows": rows, "stats": dict(stats)}


def parse_pdf(content: bytes) -> dict:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(content)) as pdf:
        pages = [page_words(p) for p in pdf.pages]
        n = len(pdf.pages)
    out = parse_pages(pages)
    out["pages"] = n
    return out


# ---------------------------------------------------------------------------
# raw row -> normalised row
# ---------------------------------------------------------------------------

def _ym(tok: str | None) -> str | None:
    m = _MMYYYY.match(tok or "")
    if not m or not 1 <= int(m.group(1)) <= 12:
        return None
    return f"{int(m.group(2)):04d}-{int(m.group(1)):02d}"


def _num(tok: str | None) -> float | None:
    m = _NUM.match((tok or "").strip())
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def _split(toks: list[str]) -> tuple[list[str], list[str]]:
    """Cell tokens -> (plain values, parenthesised values), in print order."""
    plain, par = [], []
    for t in toks:
        (par if t.startswith("(") else plain).append(t)
    return plain, par


_AGENCY = {"nhai": "NHAI", "national highways authority of india": "NHAI", "morth": "MoRTH",
           "ministry of road transport & highways": "MoRTH", "ministry of road transport and highways": "MoRTH",
           "nhidcl": "NHIDCL"}


def length_of(name: str) -> float | None:
    """Length in km from the name: the km ranges printed (summed when disjoint), else a 'total length N km'."""
    rs = km_ranges(name)
    if rs:
        rs = sorted(rs)
        tot, lo, hi = 0.0, None, None
        for a, b in rs:
            if hi is None or a > hi:
                if hi is not None:
                    tot += hi - lo
                lo, hi = a, b
            else:
                hi = max(hi, b)
        tot += hi - lo
        return round(tot, 3) if 0.2 <= tot <= 1500 else None
    m = re.search(r"(?:total\s+)?length\s*(?:of\s*)?(?:about\s*)?[:=-]?\s*(\d+(?:\.\d+)?)\s*km", name, re.I)
    if m:
        v = float(m.group(1))
        return v if 0.2 <= v <= 1500 else None
    return None


_NH_MENTION = re.compile(r"(?<![A-Za-z])(?:N\.?\s?H\.?|National\s+Highway)(?:\s*No\.?)?[\s\-.:]*0*(\d{1,3})"
                         r"(?:([A-Z]{1,3})(?![A-Za-z])|[\s-](?!(?:NH|NE|SH|KM)\b)([A-Z]{1,2})(?![A-Za-z]))?", re.I)
_OLD_BEFORE = re.compile(r"(?:\bold\b|\(\s*old)[\s\-.:]*$", re.I)
_LINK_BEFORE = re.compile(r"(?:junction|\bjn\.?|crossing|connecting|connectivity|link(?:ing)?|meeting|joining|"
                          r"intersection)\b[^,;()]{0,50}$|\b(?:from|to|upto|up\s+to)\s*$", re.I)
_NEW_AFTER = re.compile(r"^\s*[(,]?\s*(?:as\s+per\s+)?new\s+N\.?\s?H", re.I)
_LINK_AFTER = re.compile(r"^\s*(?:junction|jn\b)", re.I)


def report_nhs(name: str | None, *, with_old: bool = False) -> list[str]:
    """The NH numbers a report row's name gives for the road worked on, normalised ("NH-347 C" -> 347C, "NH 131 A" ->
    131A, "NH-58 in" -> 58). Dropped: old numbers ("old NH-06", "(Old NH-119)", "NH-60 new NH-14" keeps 14) unless
    with_old, and roads the work only meets ("junction with NH-20", "connecting NH-107", "NH- 61Junction")."""
    from .. import nh as NH

    s = name or ""
    found: list[tuple[str, bool]] = []
    ms = list(_NH_MENTION.finditer(s))
    prev_link_end = None
    for k, m in enumerate(ms):
        sep = m.group(3) if m.group(3) and m.group(3).isupper() and m.group(3) not in ("NH", "NE", "SH", "KM") else ""
        suffix = m.group(2) or sep
        if m.group(2) and not m.group(2).isupper():
            suffix = ""  # "NH-58in": lower case is a word, not a suffix
        end = m.end() if suffix else m.end(1)
        n = NH.norm(m.group(1) + suffix)
        if not n:
            continue
        before, after = s[max(0, m.start() - 70):m.start()], s[end:]
        chained = prev_link_end is not None and len(s[prev_link_end:m.start()]) <= 16  # "connecting NH-107/old-109 to NH-07"
        if _LINK_BEFORE.search(before) or _LINK_AFTER.match(after) or chained:
            prev_link_end = end
            continue
        prev_link_end = None
        old = bool(_OLD_BEFORE.search(before)) or bool(_NEW_AFTER.match(after)) or (
            k + 1 < len(ms) and re.search(r"\bnew\s*$", s[end:ms[k + 1].start()], re.I) is not None
            and len(s[end:ms[k + 1].start()]) < 60)
        if old and not with_old:
            continue
        if n not in [x for x, _ in found]:
            found.append((n, old))
    return [n for n, _ in found]


nh_numbers = report_nhs  # the name the first version used


def normalise(raw: dict, month: str | None) -> dict:
    name = " ".join((raw.get("name") or "").split())
    state_raw = " ".join(raw.get("state") or [])
    state = canon_state(state_raw) or canon_state(state_raw.replace("&", "and"))
    states = [state] if state else states_in(state_raw)
    if len(states) == 1:
        state = states[0]
    a_plain, a_par = _split(raw.get("approval") or [])
    d_plain, d_par = _split(raw.get("doc") or [])
    c_plain, c_par = _split(raw.get("cost") or [])
    if raw["tbl"] == "completed":
        completed = _ym(d_plain[0]) if d_plain else None
        doc_original = _ym(d_par[0]) if d_par else None
        doc_revised = _ym(d_par[1]) if len(d_par) > 1 else None
    else:
        completed = None
        doc_original = _ym(d_plain[0]) if d_plain else None
        doc_revised = _ym(d_par[0]) if d_par else None
    ag = " ".join((raw.get("agency") or "").split())
    out = {
        "tbl": raw["tbl"], "ministry": raw.get("ministry"), "sector": raw.get("sector"),
        "sl": int(raw["sl"]) if str(raw.get("sl") or "").isdigit() else None,
        "code": raw.get("code"), "legacy_code": None if (raw.get("legacy_code") or "-") == "-" else raw["legacy_code"],
        "pmgid": None if (raw.get("pmgid") or "-") == "-" else raw["pmgid"],
        "agency": _AGENCY.get(ag.lower(), ag), "state": state, "states": states, "state_raw": state_raw or None,
        "name": name,
        "nh": nh_numbers(name), "length_km": length_of(name),
        "approval": _ym(a_plain[0]) if a_plain else None, "start": _ym(a_par[0]) if a_par else None,
        "doc_original": doc_original, "doc_revised": doc_revised, "completed": completed,
        "cost_original_cr": _num(c_plain[0]) if c_plain else None,
        "cost_revised_cr": _num(c_par[0]) if c_par else None,
        "expenditure_cr": _num((raw.get("expenditure") or [None])[0]),
        "progress_pct": _num((raw.get("progress") or [None])[0]),
        "month": month,
    }
    if out["cost_revised_cr"] is not None and out["cost_revised_cr"] <= 0:
        out["cost_revised_cr"] = None
    if out["progress_pct"] is not None and not 0 <= out["progress_pct"] <= 100:
        out["progress_pct"] = None
    out["quote"] = quote_of(out)
    return out


def _fm(ym: str | None) -> str:
    return f"{ym[5:7]}/{ym[:4]}" if ym else "-"


def quote_of(r: dict) -> str:
    """The row as printed, cells joined by ' | ' (dates MM/YYYY and amounts as in the report)."""
    def amt(v):
        return f"{v:g}" if v is not None else "-"
    cells = [str(r.get("sl") or ""), f"{r['name']} ({r['agency']}) ({r.get('code') or '-'})", r.get("state_raw") or ""]
    if r["tbl"] == "completed":
        cells += [f"{_fm(r['approval'])} ({_fm(r['start'])})",
                  f"{_fm(r['completed'])} ({_fm(r['doc_original'])}) ({_fm(r['doc_revised'])})"]
    else:
        cells += [f"{_fm(r['approval'])} ({_fm(r['start'])})", f"{_fm(r['doc_original'])} ({_fm(r['doc_revised'])})"]
    cells += [f"{amt(r['cost_original_cr'])} ({amt(r['cost_revised_cr'])})", amt(r["expenditure_cr"])]
    if r["tbl"] == "ongoing":
        cells.append(amt(r["progress_pct"]))
    return " | ".join(cells)


# ---------------------------------------------------------------------------
# crawl + store
# ---------------------------------------------------------------------------

def _age_days(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        t = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).total_seconds() / 86400


def ingest(eng, cl: PoliteClient | None, ed: dict, content: bytes, log=print) -> dict:
    """One edition's PDF -> mospi_reports + mospi_rows (the kept ministries' rows). Idempotent per PDF hash."""
    sha = hashlib.sha256(content).hexdigest()
    parsed = parse_pdf(content)
    month = parsed.get("month") or ed.get("month")
    rows = [normalise(r, month) for r in parsed["rows"]]  # the kept ministries' rows (other agencies: skipped later)
    text = "\n".join(r["quote"] for r in rows)
    raw_path = None
    if cl is not None:
        blob = json.dumps({"url": ed["url"], "pdf_sha256": sha, "month": month, "stats": parsed["stats"],
                           "rows": rows}, ensure_ascii=False, sort_keys=True).encode()
        f = cl.store_content(ed["url"] + "#rows", blob, content_type="application/json", ext="json", compress=True)
        raw_path = f.path
    now = db.now_iso()
    with eng.begin() as conn:
        conn.execute(mospi_rows.delete().where(mospi_rows.c.report_id == sha))
        conn.execute(mospi_reports.delete().where(mospi_reports.c.id == sha))
        conn.execute(mospi_reports.insert().values(
            id=sha, url=ed["url"], month=month, title=ed.get("title"), published=ed.get("published"),
            pdf_bytes=len(content), pages=parsed.get("pages"), rows=len(rows), raw_path=raw_path, text=text,
            stats=db.dumps(parsed["stats"]), first_seen_at=now, last_checked_at=now, parser=PARSER))
        seen = set()
        for r in rows:
            rid = S.sid(sha, r["tbl"], r.get("code") or "", r.get("sl") or "", r["name"][:80])
            if rid in seen:
                continue
            seen.add(rid)
            conn.execute(mospi_rows.insert().values(
                id=rid, report_id=sha, **{k: r.get(k) for k in (
                    "month", "tbl", "ministry", "sector", "sl", "code", "legacy_code", "pmgid", "agency", "state", "state_raw", "name",
                    "length_km", "approval", "start", "doc_original", "doc_revised", "completed", "cost_original_cr",
                    "cost_revised_cr", "expenditure_cr", "progress_pct", "quote")},
                nh=db.dumps(r["nh"]), states=db.dumps(r.get("states") or []), updated_at=now))
    by = Counter("road" if is_road(r) else "rail" if RAIL_MINISTRY.search(r["ministry"]) else "urban transport"
                 for r in rows)
    log(f"[mospi] {month}: {len(rows)} rows {dict(by)} ({parsed['stats']})")
    return {"month": month, "rows": len(rows), **parsed["stats"]}


def crawl(eng, *, force: bool = False, run_id: str | None = None, log=print) -> dict:
    """The publications list (at most weekly) -> the newest Flash Report PDF when its URL is new -> link, records,
    publish."""
    ensure_tables(eng)
    st: Counter = Counter()
    res: dict = {"status": "works"}
    with eng.connect() as conn:
        known = {r.url: dict(r._mapping) for r in conn.execute(select(mospi_reports))}
    last = max((k["last_checked_at"] or "" for k in known.values()), default=None)
    age = _age_days(last)
    newest = max(known.values(), key=lambda k: (k.get("month") or "", k.get("first_seen_at") or ""), default=None)
    reread = newest is not None and (newest.get("parser") or 1) < PARSER
    if force or age is None or age >= REFRESH_DAYS or reread:
        cl = client(eng, run_id)
        try:
            try:
                f = cl.post(LIST_API, json=LIST_BODY)
                eds = editions(json.loads(f.content))
                st["list_read"] += 1
            except (FetchError, Blocked, RobotsDisallowed, ValueError) as exc:
                log(f"[mospi] list failed: {exc}")
                eds = []
                res = {"status": "unreachable", "error": str(exc)[:300]}
            res["editions"] = [e["month"] for e in eds[:3]]
            for ed in eds[:1]:  # the newest edition only; earlier ones are history we do not need
                # read by an older parser: fetched once more, to keep the rows it did not read
                if ed["url"] in known and not force and (known[ed["url"]].get("parser") or 1) >= PARSER:
                    with eng.begin() as conn:
                        conn.execute(mospi_reports.update().where(mospi_reports.c.url == ed["url"]).values(
                            last_checked_at=db.now_iso()))
                    st["pdf_known"] += 1
                    continue
                try:
                    p = cl.get(ed["url"])
                except (FetchError, Blocked, RobotsDisallowed) as exc:
                    log(f"[mospi] {ed['url']}: {exc}")
                    st["pdf_failed"] += 1
                    continue
                if not p.content.startswith(b"%PDF"):
                    st["pdf_not_pdf"] += 1
                    continue
                res.update(ingest(eng, cl, ed, p.content, log=log))
                st["pdf_parsed"] += 1
            res["requests"] = cl.request_count
        finally:
            cl.close()
    else:
        st["list_fresh"] += 1
    res.update(dict(st))
    res.update(link_and_publish(eng, log=log))
    return res


def latest_report(conn) -> dict | None:
    r = conn.execute(select(mospi_reports).order_by(mospi_reports.c.month.desc(),
                                                    mospi_reports.c.first_seen_at.desc()).limit(1)).mappings().first()
    return dict(r) if r else None


# ---------------------------------------------------------------------------
# linking
# ---------------------------------------------------------------------------

def build_records(conn) -> list:
    """Every NHAI, MoRTH and NHIDCL record (any layer except this source's own) as nhidcl_status.Rec."""
    from . import nhidcl_status as N
    from .award_link import nh_set

    out = []
    q = select(db.registry_projects).where(db.registry_projects.c.agency.in_(list(ROAD_AGENCIES)),
                                           db.registry_projects.c.layer != LAYER,
                                           db.registry_projects.c.present.is_(True))
    for r in conn.execute(q).mappings():
        attrs = db.loads(r["attrs"], {}) or {}
        name = r["name"] or ""
        full = " ".join(filter(None, [attrs.get("name"), attrs.get("chainage"), r["description"], r["package_name"]]))
        ends = [e for e in endpoints(name) if e.lower() not in N._STATE_WORDS
                and not all(w.lower() in N._STATE_WORDS for w in e.split())]
        out.append(N.Rec(r["id"], r["public_id"], name, f"{name} {full}",
                         nh_set(r["nh"]) | nh_set(r["nh_old"]) | nh_in_text(f"{name} {full}"),
                         db.loads(r["states"], []) or [], r["length_km"], r["cost_cr"], r["contractor"],
                         km_ranges(f"{name} {attrs.get('chainage') or ''} {r['package_name'] or ''}"), ends,
                         [N._end_re(e) for e in ends],
                         bool(N._STUDY.search(f"{name} {attrs.get('name') or ''}")) and not r["contractor"]))
    return out


def own_by_code(conn) -> dict[str, dict]:
    out = {}
    for r in conn.execute(select(db.registry_projects).where(db.registry_projects.c.layer == LAYER)).mappings():
        a = db.loads(r["attrs"], {}) or {}
        if a.get("paimana_code"):
            out[str(a["paimana_code"])] = {"registry_id": r["id"], "public_id": r["public_id"],
                                           "month": a.get("report_month"), "present": bool(r["present"])}
    return out


def _score_row(r: dict) -> dict:
    """A flash row in the shape nhidcl_status.score reads (original cost as the TPC, revised cost as the other)."""
    return {"state": r.get("state"), "name": r.get("name") or "", "nh_raw": "", "length_km": r.get("length_km"),
            "tpc_cr": r.get("cost_original_cr"), "awarded_cr": r.get("cost_revised_cr"), "contractor": None}


_IDENTITY = re.compile(r"^(?:places?:|km overlap|TPC |awarded )")


def _nh_all(name: str) -> set[str]:
    """Every NH number the name prints for the road worked on, old ones included (for agreement checks)."""
    return set(report_nhs(name, with_old=True))


def _base(nhs: set[str]) -> set[str]:
    return {m.group(0) for n in nhs if (m := re.match(r"\d+", n))}


def _nh_compatible(row_nh: set[str], rec, why: list[str] | None = None) -> bool:
    """No NH disagreement: either side without a number, a shared base number (352 / 352A: the names are loose about
    suffixes), or a strong identity (two places of the record's name, or overlapping km ranges: renumbered NHs)."""
    if not row_nh or not rec.nh or _base(row_nh) & _base(rec.nh):
        return True
    return any(w.startswith("places:") or w.startswith("km overlap") for w in why or [])


def plausible(row: dict, cands: list) -> list[dict]:
    """Records that may be this row's project: score >= 0.40 with identity evidence (a place of the record's name, an
    overlapping km range or the same cost) and no NH disagreement. Best first, at most 3."""
    from . import nhidcl_status as N

    sr, nhs, out = _score_row(row), _nh_all(row.get("name") or ""), []
    for rec in cands:
        sc, why, _ = N.score(sr, rec)
        if sc >= N.WEAK and _nh_compatible(nhs, rec, why) and any(_IDENTITY.match(w) for w in why):
            out.append({"id": rec.public_id, "registry_id": rec.registry_id, "score": sc, "why": why[:4]})
    return sorted(out, key=lambda x: (-x["score"], x["id"]))[:3]


# A record that publishes no NH number takes the one the report gives its work (nh_fill), only on an unambiguous
# match: one record, the same agency (a row the report files under MoRTH may be an NHAI or NHIDCL record: they build
# for the ministry) and state, two places of the record's name in the row's (or its one place and
# overlapping km), the same cost within 10 % and, where both give one, a length within 0.67-1.5 x.
BUILD_FOR_MORTH = ("NHAI", "NHIDCL")  # the report files their works for the ministry under "MoRTH" too
FILL_COST_TOL = 0.10
FILL_LEN = (0.67, 1.5)
MIN_RECORD_COST_CR = 15.0  # the report lists works of Rs 150 crore and above: a record cost ten times smaller is no crore


def record_fields(conn) -> dict[str, dict]:
    """registry id -> the record's own fields the NH fill reads (NHAI / MoRTH / NHIDCL, present)."""
    from .. import nh as NH

    q = select(db.registry_projects.c.id, db.registry_projects.c.public_id, db.registry_projects.c.agency,
               db.registry_projects.c.name, db.registry_projects.c.nh, db.registry_projects.c.nh_old,
               db.registry_projects.c.states, db.registry_projects.c.length_km, db.registry_projects.c.cost_cr,
               db.registry_projects.c.description, db.registry_projects.c.attrs) \
        .where(db.registry_projects.c.agency.in_(list(ROAD_AGENCIES)), db.registry_projects.c.present.is_(True))
    out = {}
    for r in conn.execute(q).mappings():
        a = db.loads(r["attrs"], {}) or {}
        text = " ".join(filter(None, [a.get("name"), a.get("chainage"), r["description"]]))
        out[r["id"]] = {**{k: r[k] for k in ("id", "public_id", "agency", "name", "nh", "nh_old", "length_km",
                                             "cost_cr")},
                        "states": db.loads(r["states"], []) or [],
                        "text_nh": [x["nh"] for x in NH.from_name(text) if not x["old"]] + report_nhs(text)}
    return out


def record_has_nh(rec: dict) -> list[str]:
    """NH numbers the record already gives: its field (current or old) or its own name."""
    from .. import nh as NH

    out = NH.numbers(rec.get("nh")) + NH.numbers(rec.get("nh_old"))
    return out + [x["nh"] for x in NH.from_name(rec.get("name"))]


def nh_fill_check(row: dict, rec: dict, why: list[str]) -> tuple[str | None, str | None]:
    """(NH number, None) when the record takes the row's NH number, else (None, the reason it does not)."""
    if record_has_nh(rec):
        return None, None  # the record has a number of its own: never replaced
    nhs = report_nhs(row.get("name"))
    if not nhs:
        return None, "the report names no NH number for the work"
    if len(nhs) > 1:
        return None, f"the report names several NH numbers ({', '.join(nhs)})"
    if row.get("agency") != rec.get("agency") and not (row.get("agency") == "MoRTH" and rec.get("agency") in BUILD_FOR_MORTH):
        return None, f"agency differs (report {row.get('agency')}, record {rec.get('agency')})"
    rs = db.loads(row.get("states"), []) or ([row["state"]] if row.get("state") else [])
    if not rs or not rec.get("states") or not set(rs) <= set(rec["states"]):
        return None, f"state differs (report {', '.join(rs) or '-'}, record {', '.join(rec.get('states') or []) or '-'})"
    places = next((w[len("places:"):].split(",") for w in why if w.startswith("places:")), [])
    km = any(w.startswith("km overlap") for w in why)
    own_text = nhs[0] in (rec.get("text_nh") or [])  # the record's own full description names the same NH
    if not (len(places) >= 2 or (places and km) or own_text):
        return None, "the names share fewer than two places"
    rc = rec.get("cost_cr")
    if not rc or rc < MIN_RECORD_COST_CR:
        return None, f"the record publishes no usable cost ({rc if rc else 'none'})"
    vals = [v for v in (row.get("cost_original_cr"), row.get("cost_revised_cr")) if v]
    if not vals or min(abs(v - rc) / rc for v in vals) > FILL_COST_TOL:
        return None, f"cost differs (report {' / '.join(f'{v:g}' for v in vals) or '-'} cr, record {rc:g} cr)"
    ln, rl = row.get("length_km"), rec.get("length_km")
    if ln and rl and not FILL_LEN[0] <= ln / rl <= FILL_LEN[1]:
        return None, f"length differs (report {ln:g} km, record {rl:g} km)"
    return nhs[0], None


def link_rows(eng, log=print) -> dict:
    """Link the stored road rows: a record of this source's own layer by PAIMANA code; else the scored 1:1 match
    against our NHAI / MoRTH / NHIDCL records (accepted / part / weak / unlinked). A match whose NH numbers disagree
    with the record's is only `weak`. Unmatched rows list their `plausible` records (materialise never creates a
    record for a row that has one)."""
    from . import nhidcl_status as N

    with eng.connect() as conn:
        recs = build_records(conn)
        rows = [dict(r) for r in conn.execute(select(mospi_rows)).mappings() if is_road(r)]  # rail / metro: mospi_transit
        own = own_by_code(conn)
        raw = record_fields(conn)
    by_id = {r.registry_id: r for r in recs}
    by_state: dict[str, list] = defaultdict(list)
    for rec in recs:
        for s in rec.states or ["?"]:
            by_state[s].append(rec)
    st: Counter = Counter()
    cache: dict[tuple, tuple] = {}
    decided: list[tuple] = []

    def _fill(r: dict, m, plaus: list[dict]) -> tuple[str | None, str | None, str | None]:
        """(target record, NH number to give it, why a record without a number does not take it)."""
        if m.status == "accepted":
            target, why = m.registry_id, m.reasons
        elif m.status in ("unlinked", "weak") and len(plaus) == 1:
            target = plaus[0]["registry_id"]
            why = N.score(_score_row(r), by_id[target])[1] if target in by_id else []
        else:
            bare = [p["id"] for p in plaus if p["registry_id"] in raw and not record_has_nh(raw[p["registry_id"]])]
            note = (f"{len(plaus)} plausible records ({', '.join(p['id'] for p in plaus)})"
                    if bare and len(plaus) > 1 else None)
            return None, None, note
        rec = raw.get(target)
        if rec is None:
            return target, None, None
        fill, note = nh_fill_check(r, rec, why)
        return target, fill, note

    with eng.begin() as conn:
        for r in rows:
            plaus: list[dict] = []
            if r["agency"] not in ROAD_AGENCIES:
                m = N.Match(None, None, "skipped", 0.0, [], f"agency {r['agency']!r} is not a road agency we hold")
            elif r.get("code") in own:
                o = own[r["code"]]
                m = N.Match(o["registry_id"], o["public_id"], "record", 1.0, [f"PAIMANA code {r['code']}"])
            else:
                key = (r["name"], r["state"], r["states"], r["cost_original_cr"], r["cost_revised_cr"])
                if key not in cache:
                    sts = db.loads(r.get("states"), []) or ([r["state"]] if r.get("state") else [])
                    cands = list({id(x): x for s in sts for x in by_state.get(s, [])}.values()) if sts else recs
                    m = N.match_row(_score_row(r), cands)
                    rec = by_id.get(m.registry_id or "")
                    if m.status in ("accepted", "part") and rec and not _nh_compatible(_nh_all(r["name"]), rec,
                                                                                         m.reasons):
                        m = N.Match(m.registry_id, m.entity_id, "weak", m.score, m.reasons,
                                    "NH numbers differ from the record's; not published")
                    if m.status in ("unlinked", "weak"):
                        plaus = plausible(r, cands)
                    cache[key] = (m, plaus)
                m, plaus = cache[key]
            decided.append((r, m, plaus, *_fill(r, m, plaus)))
        # two rows giving one record different numbers: neither does
        by_rec: dict[tuple, set] = defaultdict(set)
        for r, m, plaus, target, fill, note in decided:
            if fill:
                by_rec[(r["report_id"], target)].add(fill)
        for r, m, plaus, target, fill, note in decided:
            nums = by_rec.get((r["report_id"], target)) or set()
            if fill and len(nums) > 1:
                fill, note = None, f"rows of the report give this record different NH numbers ({', '.join(sorted(nums))})"
            if fill and m.status in ("unlinked", "weak"):  # a held row attached to the one record it plausibly is
                rec = raw[target]
                m = N.Match(target, rec["public_id"], "attached", plaus[0]["score"],
                            [f"attached: the one plausible record; NH-{fill} from the report", *plaus[0]["why"]])
            st[m.status] += 1
            st["nh_fill"] += bool(fill)
            conn.execute(mospi_rows.update().where(mospi_rows.c.id == r["id"]).values(
                registry_id=m.registry_id, entity_id=m.entity_id, match=m.status, score=m.score,
                reasons=db.dumps(m.reasons), unlinked_reason=m.unlinked_reason,
                plausible=db.dumps(plaus) if plaus else None, nh=db.dumps(report_nhs(r.get("name"))),
                nh_fill=fill, nh_note=note, updated_at=db.now_iso()))
    log(f"[mospi] linked rows: {dict(st)}")
    return {f"rows_{k}": v for k, v in st.items()}


def creatable(r: dict) -> bool:
    """A row that gets a record of its own: a MoRTH work (state PWD NH wing) of table 6 that matched none of our
    records and has no plausible one either, with a state and an NH number."""
    return (r["tbl"] == "ongoing" and r["agency"] == "MoRTH" and r.get("match") in ("unlinked", "weak")
            and not db.loads(r.get("plausible"), []) and bool(r.get("state") or db.loads(r.get("states"), []))
            and bool(db.loads(r.get("nh"), [])))


# ---------------------------------------------------------------------------
# records of this source's own (layer mospi_flash_register)
# ---------------------------------------------------------------------------

def _status_of(r: dict) -> tuple[str, str]:
    p = r.get("progress_pct")
    if r["tbl"] == "completed":
        return "completed", "Completed (MoSPI flash report)"
    if p is not None and p >= 100:
        return "under_construction", "Ongoing, 100 % physical progress"
    if p is not None and p > 0:
        return "under_construction", f"Ongoing, {p:g} % physical progress"
    return "under_construction" if r.get("start") else "awarded_not_started", "Ongoing"


def record_row(r: dict, rep: dict, native_id: str) -> dict:
    from .nhidcl_records import _lanes, _mode, _scheme, short_name

    full = r["name"]
    name = short_name(full)
    nhs = db.loads(r.get("nh"), []) or []
    lanes, lanes_raw = _lanes(full)
    cost = r.get("cost_revised_cr") or r.get("cost_original_cr")
    status_key, status_raw = _status_of(r)
    attrs = {"paimana_code": r.get("code"), "legacy_ocms_code": r.get("legacy_code"), "pmgid": r.get("pmgid"),
             "approval_month": r.get("approval"), "start_month": r.get("start"),
             "doc_original": r.get("doc_original"), "doc_revised": r.get("doc_revised"),
             "cost_original_cr": r.get("cost_original_cr"), "cost_revised_cr": r.get("cost_revised_cr"),
             "expenditure_cr": r.get("expenditure_cr"), "report_url": rep["url"], "report_month": rep.get("month"),
             "report_sl": r.get("sl"), "implementing_agency_as_printed": r.get("agency")}
    return {
        "agency": r["agency"], "native_id": native_id, "name": name, "package_name": None,
        "description": full if full != name else None, "length_km": r.get("length_km"),
        "lanes_raw": lanes_raw, "lanes": lanes, "mode_raw": _mode(full), "scheme": _scheme(full), "phase": None,
        "piu": None, "ro": None, "states": db.loads(r.get("states"), []) or ([r["state"]] if r.get("state") else []),
        "state_source": "source" if r.get("state") or r.get("states") else None, "nh": ",".join(nhs) or None, "nh_old": None,
        "status_raw": status_raw, "_status_key": status_key,
        "scheduled_completion_date": r.get("doc_revised") or r.get("doc_original"), "appointed_date": None,
        "loa_date": None, "physical_pct": r.get("progress_pct"), "financial_pct": None,
        "cost_inr": registry.crore_to_inr(cost) if cost else None,
        "cost_basis": "total_project_cost" if cost else None,
        "districts": [], "constituencies": [],
        "field_type": "Greenfield" if re.search(r"green\s?field", full, re.I) else None, "project_type": None,
        "corridor": None, "contractor": None, "consultants": {}, "status_codes": {},
        "source_updated_at": rep.get("month"), "_text": full,
        "attrs": {k: v for k, v in attrs.items() if v not in (None, "", [])},
    }


def materialise(eng, *, today: date | None = None, log=print) -> dict:
    """Create / update this source's records from the newest edition (rows that `creatable` allows), mark the ones
    the newest edition no longer lists as delisted. Idempotent per edition."""
    today = today or datetime.now(IST).date()
    snap = today.isoformat()
    st: Counter = Counter()
    with eng.begin() as conn:
        rep = latest_report(conn)
        if not rep:
            return {}
        latest = [dict(r) for r in conn.execute(select(mospi_rows).where(mospi_rows.c.report_id == rep["id"]))
                  .mappings()]
        own = own_by_code(conn)
        had_layer = bool(own)
        used_public = {r.public_id for r in conn.execute(select(db.registry_projects.c.public_id))}
        want = {}
        for r in latest:
            if r.get("code") and (r["code"] in own or creatable(r)) and r["tbl"] == "ongoing":
                want[r["code"]] = r
        for code, r in sorted(want.items()):
            have = own.get(code)
            native = f"paimana-{code}"
            rid = registry.registry_id(r["agency"], native) if not have else have["registry_id"]
            prev = None
            if have:
                prev = registry._row_out(conn.execute(select(db.registry_projects).where(
                    db.registry_projects.c.id == have["registry_id"])).mappings().first())
                if have["present"] and (have["month"] or "") >= (rep.get("month") or ""):
                    st["unchanged"] += 1
                    continue
            row = registry.derive(record_row(r, rep, native), today)
            tr = registry.tracked(row)
            fp = registry.fingerprint(tr)
            common = {**row, "id": rid, "layer": LAYER, "last_seen": snap, "last_snapshot_id": rep["id"][:40],
                      "present": True, "fingerprint": fp, "updated_at": db.now_iso()}
            if prev is None:
                pid = registry.public_id(rid)
                if pid in used_public:
                    pid = f"{pid}-{S.sid(rid)[:6]}"
                used_public.add(pid)
                kind = "listed" if had_layer else "baseline"
                conn.execute(db.registry_projects.insert().values(**registry._db_row({
                    **common, "public_id": pid, "version": 1, "first_seen": snap})))
                registry._write_version(conn, rid, 1, kind, snap, rep["id"][:40], tr, [])
                if kind == "listed":
                    _event(conn, rid, registry._presence_event(rid, r["agency"], "listed", row, snap), rep)
                st["created"] += 1
                continue
            old = {k: prev.get(k) for k in registry.TRACKED}
            changes = registry.diff(old, tr) if prev.get("fingerprint") != fp else []
            real = [c for c in changes if c["field"] != "source_updated_at"]
            relisted = not prev.get("present", True)
            version = prev.get("version") or 1
            if real or relisted:
                version += 1
                registry._write_version(conn, rid, version, "relisted" if relisted else "change", snap,
                                        rep["id"][:40], tr, changes)
                st["relisted" if relisted else "updated"] += 1
                for ch in real:
                    for ev in registry.events_for_change(rid, r["agency"], ch, snap, row):
                        _event(conn, rid, ev, rep)
            else:
                st["unchanged"] += 1
            upd = registry._db_row({**common, "version": version})
            upd.pop("id", None)
            conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == rid).values(**upd))
        latest_codes = {r["code"] for r in latest if r.get("code")}
        for code, have in own.items():
            if code in latest_codes or not have["present"] or (have["month"] or "") >= (rep.get("month") or ""):
                continue
            prev = registry._row_out(conn.execute(select(db.registry_projects).where(
                db.registry_projects.c.id == have["registry_id"])).mappings().first())
            version = (prev.get("version") or 1) + 1
            registry._write_version(conn, prev["id"], version, "delisted", snap, rep["id"][:40],
                                    {k: prev.get(k) for k in registry.TRACKED}, [])
            conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == prev["id"]).values(
                present=False, version=version, updated_at=db.now_iso()))
            _event(conn, prev["id"], registry._presence_event(prev["id"], prev["agency"], "delisted", prev, snap), rep)
            st["delisted"] += 1
    log(f"[mospi] records of our own: {dict(st)}")
    return {f"records_{k}": v for k, v in st.items()}


def _event(conn, rid: str, kw: dict, rep: dict) -> None:
    from .base import emit_event

    kw = dict(kw)
    kw.update(source=SOURCE, source_url=rep["url"], extractor=SOURCE,
              evidence=f"{kw.get('evidence') or ''}".replace(
                  "NHAI Data Lake", f"MoSPI Flash Report ({month_label(rep.get('month'))})"))
    kw["data"] = {**(kw.get("data") or {}), "report_month": rep.get("month")}
    emit_event(conn, None, **kw)


# ---------------------------------------------------------------------------
# publishing (accepted 1:1 links only)
# ---------------------------------------------------------------------------

def month_label(ym: str | None) -> str | None:
    """'2026-10' -> 'October 2026' (the edition's own wording)."""
    if not ym:
        return None
    names = {v: k.title() for k, v in _MONTHS.items()}
    return f"{names[int(ym[5:7])]} {ym[:4]}"


def _qnorm(s: str) -> str:
    return " ".join((s or "").split()).lower()


def _title(etype: str, kind: str) -> str:
    try:
        from ..enrich_extract import event_title
        return event_title(etype, kind)
    except Exception:  # noqa: BLE001 - titles are another module's; never fail publishing on them
        return etype.replace("_", " ")


def build_publication(rows: list[dict], rep: dict, history: dict[str, list[dict]] | None = None) -> tuple[list, list]:
    """Events and cost figures for the accepted rows (and this source's own records) of one edition."""
    text = _qnorm(rep.get("text") or "")
    month = rep.get("month")
    url = rep["url"]
    publisher = f"{PUBLISHER}, {month_label(month)}" if month else PUBLISHER
    now = db.now_iso()
    events, costs = [], []
    for r in rows:
        if r.get("match") not in ("accepted", "attached", "record") or not r.get("entity_id") or not is_road(r):
            continue  # rail / metro rows reach their pages through the rail and metro registries (mospi_transit)
        quote = r.get("quote") or ""
        qv = bool(quote) and _qnorm(quote) in text
        if not qv:
            continue
        data = {"paimana_code": r.get("code"), "sl": r.get("sl"), "table": r["tbl"], "agency": r["agency"],
                "approval": r.get("approval"), "start": r.get("start"), "doc_original": r.get("doc_original"),
                "doc_revised": r.get("doc_revised"), "cost_original_cr": r.get("cost_original_cr"),
                "cost_revised_cr": r.get("cost_revised_cr"), "expenditure_cr": r.get("expenditure_cr"),
                "physical_pct": r.get("progress_pct"), "status_as_on": month,
                "doc_title": f"{TITLE}, {month_label(month)}" if month else TITLE,
                "doc_date": month, "link_score": r.get("score"),
                "link_reasons": db.loads(r.get("reasons"), []) or []}

        def ev(etype, d, kind, basis, extra=None):
            events.append({
                "id": S.sid(SOURCE, r["entity_id"], etype, kind, d, r.get("code") or r["name"][:60]),
                "entity_id": r["entity_id"], "entity_kind": "project", "event_type": etype,
                "stage": S.stage_of(etype), "event_date": d, "date_kind": kind, "date_basis": basis, "scope": "whole",
                "section": None, "title": _title(etype, kind), "quote": quote[:1200], "quote_verified": qv,
                "date_verified": basis == "document_date" or (bool(d) and _fm(d) in quote), "source": SOURCE,
                "source_url": url, "doc_id": rep["id"], "publisher": publisher, "confidence": CONFIDENT,
                "extractor": SOURCE, "curated": False, "data": db.dumps({**data, **(extra or {})}),
                "first_seen_at": now, "updated_at": now})

        if r.get("approval"):
            ev("sanction", r["approval"], "actual", "stated")
        if r["tbl"] == "completed" and r.get("completed"):
            ev("completion", r["completed"], "actual", "stated")
        elif r["tbl"] == "ongoing":
            planned = r.get("doc_revised") or r.get("doc_original")
            if planned:
                extra = {"which": "revised_doc" if r.get("doc_revised") else "original_doc"}
                older = sorted((p for p in (history or {}).get(r.get("code") or "", [])
                                if (p.get("month") or "") < (month or "")), key=lambda p: p.get("month") or "")
                if older:  # the slip against the previous edition we hold
                    pv = older[-1].get("doc_revised") or older[-1].get("doc_original")
                    if pv and pv != planned:
                        extra.update(previous=pv, previous_as_on=older[-1].get("month"))
                ev("completion", planned, "planned", "stated", extra)
            if month and r.get("start"):
                ev("status_under_construction", month, "reported", "document_date")
        for kind, v, lab in (("sanctioned", r.get("cost_original_cr"), "Original Cost (in Rs. Crore)"),
                             ("revised", r.get("cost_revised_cr"), "Revised Cost (in Rs. Crore)")):
            if not v or v <= 0:
                continue
            if kind == "revised" and r.get("cost_original_cr") and abs(v - r["cost_original_cr"]) < 0.005:
                continue
            amt = int(round(v * 1e7))
            costs.append({"id": S.sid(SOURCE + "-cost", r["entity_id"], kind, amt, month), "entity_id": r["entity_id"],
                          "entity_kind": "project", "item_type": "document", "item_id": rep["id"],
                          "cost_kind": kind, "amount_inr": amt, "basis": "total_project_cost", "as_of_date": month,
                          "incl_gst": None, "scope_km": r.get("length_km"), "scope_note": None,
                          "raw_text": f"{v:g} ({lab})", "source": SOURCE, "source_url": url, "evidence": quote[:800],
                          "quote_verified": qv, "confidence": CONFIDENT, "extractor": SOURCE,
                          "data": db.dumps({"publisher": publisher, "paimana_code": r.get("code"),
                                            "status_as_on": month}), "created_at": now})
    return events, costs


def link_and_publish(eng, log=print) -> dict:
    """link_rows -> materialise -> link again (rows of new records) -> replace this source's events / costs. Then the
    railway and metro rows (mospi_transit.link: read by the rail and metro registries on their next snapshot)."""
    from .. import enrich_store as es
    from . import mospi_transit

    ensure_tables(eng)
    out = link_rows(eng, log=log)
    out.update(materialise(eng, log=log))
    out.update(link_rows(eng, log=lambda *_: None))
    out.update(mospi_transit.link(eng, log=log))
    with eng.connect() as conn:
        rep = latest_report(conn)
        if not rep:
            return out
        rows = [dict(r) for r in conn.execute(select(mospi_rows).where(mospi_rows.c.report_id == rep["id"]))
                .mappings()]
        older = [dict(r) for r in conn.execute(select(mospi_rows).where(mospi_rows.c.report_id != rep["id"]))
                 .mappings()]
    hist: dict[str, list[dict]] = defaultdict(list)
    for o in older:
        if o.get("code"):
            hist[o["code"]].append(o)
    events, costs = build_publication(rows, rep, hist)
    with eng.begin() as conn:
        conn.execute(es.enrich_events.delete().where(es.enrich_events.c.extractor == SOURCE,
                                                     es.enrich_events.c.curated.is_(False)))
        conn.execute(es.enrich_costs.delete().where(es.enrich_costs.c.extractor == SOURCE))
        seen = set()
        for e in events:
            if e["id"] not in seen:
                seen.add(e["id"])
                conn.execute(es.enrich_events.insert().values(**e))
        seen = set()
        for c in costs:
            if c["id"] not in seen:
                seen.add(c["id"])
                conn.execute(es.enrich_costs.insert().values(**c))
    out.update({"events": len({e['id'] for e in events}), "costs": len({c['id'] for c in costs}),
                "records_published": len({e["entity_id"] for e in events})})
    log(f"[mospi] published {out['events']} events, {out['costs']} costs on {out['records_published']} records")
    return out


def nh_fills(conn) -> dict[str, dict]:
    """registry id -> the NH number the newest edition gives the record (nh_fill), with its provenance."""
    from sqlalchemy import inspect as _inspect

    if not _inspect(conn).has_table("mospi_rows"):
        return {}
    rep = latest_report(conn)
    if not rep:
        return {}
    out: dict[str, dict] = {}
    for x in conn.execute(select(mospi_rows).where(mospi_rows.c.report_id == rep["id"],
                                                   mospi_rows.c.nh_fill.is_not(None))).mappings():
        out.setdefault(x["registry_id"], {"nh": x["nh_fill"], "source": SOURCE,
                                          "label": f"{PUBLISHER}, {month_label(rep.get('month'))}",
                                          "url": rep["url"], "as_on": rep.get("month"), "code": x["code"],
                                          "sl": x["sl"], "quote": x["quote"]})
    return out


def apply_nh_overlay(conn, rows: list[dict]) -> int:
    """registry.load_rows / audit hook: a record that publishes no NH number gets the one MoSPI's newest Flash Report
    gives its work (`nh_report`, provenance in `nh_source`). The record's own `nh` field is never changed or read
    over; a record with a number of its own (field or name) takes none. Returns how many rows took one."""
    from .. import nh as NH

    fills = nh_fills(conn)
    n = 0
    for r in rows:
        f = fills.get(r.get("id"))
        if not f or NH.numbers(r.get("nh")) or NH.numbers(r.get("nh_old")) or NH.from_name(r.get("name")):
            continue
        r["nh_report"] = [f["nh"]]
        r["nh_source"] = f
        n += 1
    return n


def summary(eng) -> dict:
    with eng.connect() as conn:
        rep = latest_report(conn)
        if not rep:
            return {"reports": 0}
        rows = [dict(r) for r in conn.execute(select(mospi_rows).where(mospi_rows.c.report_id == rep["id"]))
                .mappings()]
        own = conn.execute(select(db.registry_projects.c.id, db.registry_projects.c.present, db.registry_projects.c.nh)
                           .where(db.registry_projects.c.layer == LAYER)).all()
    from . import mospi_transit
    transit = [r for r in rows if not is_road(r)]
    rows = [r for r in rows if is_road(r)]
    by = Counter((r["tbl"], r["agency"], r["match"]) for r in rows)
    fills = {r["registry_id"] for r in rows if r.get("nh_fill")}
    return {"reports": 1, "month": rep["month"], "url": rep["url"], "road_rows": len(rows),
            "by_table_agency_match": {"/".join(map(str, k)): v for k, v in sorted(by.items())},
            **mospi_transit.summary_of(transit),
            "records_own": sum(1 for r in own if r.present), "records_delisted": sum(1 for r in own if not r.present),
            "records_given_an_nh_number": len(fills),
            "rows_held_for_nh": dict(Counter(re.sub(r"\s*\(.*$", "", r["nh_note"]) for r in rows
                                             if r.get("nh_note"))),
            "nh_numbers_on_own_records": len({n for r in own if r.present for n in (r.nh or "").split(",") if n})}
