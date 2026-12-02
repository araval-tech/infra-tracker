"""Deterministic parsers for the state-highway sources (no LLM). Every parser returns plain dicts whose values come with
the exact words they were read from (`quote`), so the registry can check each quote against the stored text.

  World Bank   wb_project(record)        projects-API record -> status, approval / closing dates, amounts (US$)
               wb_doc_facts(text, meta)  ISR / restructuring-paper text -> key dates (original / revised closing),
                                         disbursed %, closing-date extensions; `wb_excerpt` keeps only those lines
  ADB          iati_activities(xml)      IATI activity file -> {project number: status, dates, title, agency}
               adb_page(html)            project page -> approval / closing (original, revised, actual), project cost,
                                         ADB amount, contract awards / disbursements, the SH subprojects named in its
                                         document titles ("SH-82 and SH-102 Subproject …"); document links are never
                                         followed
  KSHIP        kship_tables(html)        package tables (contract amount, expenditure, contract and actual
                                         completion dates, status) by programme section
               kship_corridors(html)     KSHIP-III corridor list (number, name, length)
  HSRDC        hsrdc_rows(tables)        'All Works' PDF tables -> works (length, administrative approval, agreement
                                         amount, start / completion dates, % done); land columns dropped
  Jharkhand    jhrcd_major(html)         major road projects (length, AA amount in lakh, AA date, % physical,
                                         contractor); jhrcd_sh_list(html) the state highways (number, name, route, km)
"""

from __future__ import annotations

import re
from datetime import date
from html import unescape

from selectolax.lexbor import LexborHTMLParser

from . import sh_common as hc

MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def _norm(s: str | None) -> str:
    return " ".join(unescape(s or "").replace("\xa0", " ").split())


def parse_day(s: str | None) -> str | None:
    """'21-03-2012' / '12.02.2022' / '29-Mar-2019' / '30-Sept-2024' / '15 Nov 2018' -> ISO day; 'Jan-02' /
    'Sep 2025' / 'Dec-2014' -> 'YYYY-MM'. Anything else -> None (never guessed)."""
    t = _norm(s).strip(" .,;")
    if not t:
        return None
    m = re.fullmatch(r"(\d{1,2})[-./](\d{1,2})[-./](\d{2}|\d{4})", t)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y += 2000 if y < 100 else 0
        return _iso(y, mo, d)
    m = re.fullmatch(r"(\d{1,2})[-\s.]([A-Za-z]{3,9})\.?[-\s.,]+(\d{4})", t)
    if m:
        mo = MONTHS.get(m.group(2)[:3].lower())
        return _iso(int(m.group(3)), mo, int(m.group(1))) if mo else None
    m = re.fullmatch(r"([A-Za-z]{3,9})\.?[-\s.,]+(\d{2}|\d{4})", t)
    if m:
        mo = MONTHS.get(m.group(1)[:3].lower())
        y = int(m.group(2))
        y += 2000 if y < 100 else 0
        return f"{y:04d}-{mo:02d}" if mo and 1990 <= y <= 2100 else None
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:[ T].*)?", t)
    if m:
        return _iso(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def _iso(y: int, mo: int | None, d: int) -> str | None:
    try:
        return date(y, mo, d).isoformat() if mo and 1990 <= y <= 2100 else None
    except ValueError:
        return None


def _rows(html: str) -> list[list[str]]:
    tree = LexborHTMLParser(re.sub(r"<!--.*?-->", "", html or "", flags=re.S))
    for bad in tree.css("script, style, noscript"):
        bad.decompose()
    return [[_norm(c.text(separator=" ")) for c in tr.css("td, th")] for tr in tree.css("tr")]


def row_quote(cells: list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def table_text(rows: list[list[str]]) -> str:
    """The stored form of a page's tables: one '| a | b |' line per row (land columns already dropped)."""
    return "\n".join(row_quote(r) for r in rows if any(r))


# ---------------------------------------------------------------------------
# KSHIP
# ---------------------------------------------------------------------------

def _hcol(head: list[str], pat: str) -> int | None:
    for i, h in enumerate(head):
        if re.search(pat, h, re.I):
            return i
    return None


_BUSINESS = re.compile(r"(?i)\b(?:ltd|limited|llp|jv|j\.v\.|pvt|private|company|co\.?|corporation|corpn|associates|"
                       r"infra\w*|constructions?|constn|construct\w*|engineers?|engineering|builders?|buildcon|enterprises?|"
                       r"projects?|industries|developers?|contractors?|consortium|group|inc|gmbh|sa|ag|technologies|"
                       r"agency|works|firm|nigam|board|department|division|undertaking|corp)\b|&")


def clean_contractor(s: str | None) -> str | None:
    """'M/S RNS Infrastructure Ltd., Naveen Complex, 14 M.G.Road, Bangalore-56' -> 'M/S RNS Infrastructure Ltd.'
    (the firm, not its street address). A name with no business word ('K.VenkataRaju, Vijayawada') is an individual's
    name: withheld (None). Empty -> None."""
    t = _norm(s)
    if not t or t in ("-", "--"):
        return None
    m = re.match(r"(.+?(?:\b(?:Ltd|Limited|LLP|JV|Pvt|Company|Co|Corporation|Associates|Infra\w*|Constructions?)\b\.?\)?))"
                 r"(?:,\s*(?:[\w.-]+\s){0,3}(?:\d|Complex|Road|House|Building|Nagar|Opp|Plot|Floor|Apartment|Colony).*)$", t)
    t = m.group(1) if m else t
    # everything after the firm's legal suffix is its address ("Pvt. Ltd. House No. 1704", "(JV) Aishwarya Chambers")
    m2 = re.match(r"(.+?\b(?:Ltd|Limited|LLP|Pvt|Private)\b\.?(?:\s*(?:Ltd|Limited|LLP|Pvt|Private)\b\.?)*"
                  r"(?:\s*\((?:[^()]|\([^()]*\))*\))?|.+?\((?:JV|J\.V\.)\))", t, re.I)
    if m2 and len(m2.group(1)) >= 6:
        t = m2.group(1)
    t, _ = hc.redact(t)
    # a postal address after the firm's name ("…, Behind indoor stadium, Dist- Dumka, Pin- 814101"): cut
    t = re.split(r",\s*(?=(?:[^,]{0,30}\b(?:Behind|Near|Opp\.?|Dist\.?|District|Pin|P\.?O\.?|At\s*&|Plot|House|H\.?\s?No|"
                 r"Road|Street|Lane|Nagar|Colony|Sector|Floor|Bldg|Building)\b|[^,]*\b\d{6}\b))", t, maxsplit=1, flags=re.I)[0]
    t = t.strip(" ,;")
    if not t or not _BUSINESS.search(t):
        return None
    from .. import names  # the shared rule has the last word (a firm word beside a person's name is still a person)
    return t if names.classify(t) != "individual" else None


def quote_cells(cells: list[str], raw: str | None) -> list[str]:
    """The row's cells as quoted / stored: a contractor cell that is withheld (an individual's name) is replaced by
    the constant marker, so the name reaches neither the row's quote nor the page's stored text."""
    from ..names import MARKER
    if not raw or not contractor_withheld(raw):
        return cells
    return [MARKER if c == raw else c for c in cells]


def rewithhold_rows(rows: list[dict]) -> tuple[list[dict], dict[str, str]]:
    """Stored parsed rows (documents.meta.rows) cleaned again, for rows read before the quote was cleaned at parse
    time: in a row that has a contractor field but no company in it, a quoted cell that reads as a bare name (no
    digits, not the row's own name / number / status / division) becomes the marker. -> (rows, {old quote: new})."""
    from ..names import MARKER
    swaps: dict[str, str] = {}

    def fix(q: str, own: set[str]) -> str:
        cells = [c.strip() for c in q.strip().strip("|").split(" | ")]
        out = [MARKER if (c and c not in own and not re.search(r"\d", c) and 4 <= len(c) <= 80 and MARKER not in c
                          and c.lower() not in ("completed", "in progress", "terminated", "ongoing", "total")
                          and contractor_withheld(c)) else c for c in cells]
        return row_quote(out) if out != cells else q

    from .. import names
    for r in rows:
        v = r.get("contractor")
        if isinstance(v, str) and names.classify(v) == "individual":
            # a stored value the names rule now reads as a possible individual: withheld, and cut from the quotes
            for k in ("quote", *range(len(r.get("quotes") or []))):
                q = r["quote"] if k == "quote" else r["quotes"][k]
                if not isinstance(q, str):
                    continue
                cells = [c.strip() for c in q.strip().strip("|").split(" | ")]
                new = row_quote([MARKER if (v in c or (c and clean_contractor(c) is None and c[:12] == v[:12])) else c
                                 for c in cells])
                if new != q and any(v in c or c[:12] == v[:12] for c in cells):
                    swaps[q] = new
                    if k == "quote":
                        r["quote"] = new
                    else:
                        r["quotes"][k] = new
            r["contractor"], r["contractor_withheld"] = None, True
            swaps.setdefault("\x00changed", "")  # the row changed even when no quote did
        if "contractor" not in r or r.get("contractor"):
            continue
        own = {str(r.get(k) or "").strip() for k in ("name", "no", "status", "division", "section", "key")}
        for k in ("quote",):
            if isinstance(r.get(k), str):
                new = fix(r[k], own)
                if new != r[k]:
                    swaps[r[k]] = new
                    r[k] = new
        if isinstance(r.get("quotes"), list):
            for i, q in enumerate(r["quotes"]):
                new = fix(q, own)
                if new != q:
                    swaps[q] = new
                    r["quotes"][i] = new
    return rows, swaps


def names_marker(cell: str) -> str:
    """A contractor cell as quoted: the firm, or the marker when the cell names a possible individual."""
    from ..names import MARKER
    return MARKER if contractor_withheld(re.sub(r"\(\s*\d+\s*%\s*\)", "", cell or "")) else cell


def contractor_withheld(raw: str | None) -> bool:
    """A contractor was named but withheld (an individual's name)."""
    t = _norm(raw)
    return bool(t and t not in ("-", "--") and clean_contractor(t) is None)


_KSHIP_COLS = (
    ("no", r"^(?:package|contract)(?:\.?\s*no\.?)?$|^new\s+package$|^contract\s+package$|^pkg$"),
    ("name", r"description|name\s+of\s+(?:the\s+)?(?:road|work|package|rob)|contract\s+name|^road$"),
    ("contractor", r"contractor|concessionaire"), ("km", r"length"), ("period", r"period|duration"),
    ("contract", r"contract\s+(?:amount|value|price|cost)|^contract\s+price"),
    ("construction", r"construction\s+cost"), ("estimate", r"estimated\s+constn"),
    ("exp", r"expenditure"), ("start", r"starting\s+date"), ("sched", r"completion\s+date\s+as\s+per"),
    ("actual", r"actual\s+date"), ("signed", r"contract\s+(?:signed|agreement)|^agreement$"),
    ("status", r"^status$|present\s+status"))
_LAND_HEAD = re.compile(r"(?i)sy\.?\s*no|survey\s+no|possession|compensation|general\s+award|extent|\bLAQ\b|R\s*&\s*R|"
                        r"acqui|(?<![a-z])land(?![a-z])|court\s+deposit")


def kship_tables(html: str) -> list[dict]:
    """Every package row on a KSHIP works page (one dict per package; later tables only fill fields the first one left
    empty). Table families on kship.in: the detailed tables (| Sl. No. | Package no | Description of Road | Contractor |
    Length | Contract Period | Contract Amount (Rs.in Cr.) | Cumulative Expenditure (As on <month year>) | Starting /
    Completion Date as per Contract | Actual Date of Completion | Status |), and summary tables (| Contract No. |
    Contract Name | Length | Contractor | Contract Price | Present status 'Completed 31-12-2016' / 'Terminated on
    24.07.2014' |, annuity, ROB and co-financing tables). Tables with a land column (survey numbers, possession,
    compensation, awards: the land-acquisition status table on the same page) and the consultants' table are skipped
    whole."""
    by_key: dict[str, dict] = {}
    order: list[str] = []
    section = ""
    head: list[str] | None = None
    skip = False
    exp_as_of = None
    for cells in _rows(html):
        nonempty = [c for c in cells if c]
        if len(nonempty) == 1 and len(cells) <= 2 and not re.fullmatch(r"[\d.,\s]+", nonempty[0]):
            if re.search(r"bank|annuity|projects?|programme|contracts?|packages?|bridge|roads?", nonempty[0], re.I):
                section = re.sub(r"\s*View Work Progress\s*$", "", nonempty[0]).strip()
            continue
        is_head = any(re.search(_KSHIP_COLS[0][1], c, re.I) for c in cells[:3]) and \
            any(re.search(_KSHIP_COLS[1][1], c, re.I) for c in cells)
        if is_head or any(_LAND_HEAD.search(c) for c in cells[:16] if len(c) < 60 and not re.match(r"[A-Z]{1,6}[- ]?\d", c)) \
                and any(re.search(r"package|link", c, re.I) for c in cells[:3]):
            head = list(cells)
            skip = any(_LAND_HEAD.search(c) for c in cells) or any(re.search(r"consultant", c, re.I) for c in cells)
            m = re.search(r"\(As on ([A-Za-z]+\s+\d{4})\)|Upto ([A-Za-z]+\s+\d{4})", " ".join(cells), re.I)
            exp_as_of = parse_day(m.group(1) or m.group(2)) if m else None
            continue
        if head is None or skip:
            continue
        ix = {k: _hcol(head, p) for k, p in _KSHIP_COLS}
        off = len(head) - len(cells)  # rows can be shorter than the header (merged cells)

        def cell(k):
            i = ix.get(k)
            if i is None:
                return None
            j = i - off if off > 0 and (ix.get("no") or 0) > 0 else i
            return cells[j] if 0 <= j < len(cells) else None
        no = (cell("no") or "").strip()
        if not re.fullmatch(r"(?:[A-Z]{1,6}\s*-?\s*\d{1,3}[A-Z]?)(?:\s+ROB\s*-?\s*\d+)?", no, re.I):
            continue
        name = cell("name") or ""
        if not name or re.match(r"total|sub\s*total", name, re.I):
            continue
        status_raw = _norm(cell("status")) or None
        st_date = None
        if status_raw:
            dm = re.search(r"(\d{1,2}[-./]\d{1,2}[-./]\d{4})", status_raw)
            st_date = parse_day(dm.group(1)) if dm else None
        contract = cell("contract")
        key = hc.package_key(re.sub(r"\s+ROB\s*-?\s*", "-rob", no, flags=re.I)) if re.search(r"ROB", no, re.I) and not \
            no.upper().startswith("ROB") else hc.package_key(no)
        rec = {"section": section, "no": no, "key": key, "name": name,
               "contractor": clean_contractor(cell("contractor")), "contractor_withheld": contractor_withheld(cell("contractor")),
               "contractor_role": "concessionaire" if ix.get("contractor") is not None and re.search(
                   "concessionaire", head[ix["contractor"]], re.I) else "contractor",
               "km": hc.num(cell("km")), "period_months": hc.num(cell("period")),
               "contract_cr": hc.num((contract or "").rstrip("*")), "construction_cr": hc.num(cell("construction")),
               "estimate_cr": hc.num(cell("estimate")),
               "contract_raw": contract if contract and hc.num(contract.rstrip("*")) is None else None,
               "expenditure_cr": hc.num(cell("exp")), "expenditure_as_of": exp_as_of if cell("exp") else None,
               "start": parse_day(cell("start")), "scheduled": parse_day(cell("sched")),
               "actual": parse_day(cell("actual")), "signed": parse_day(cell("signed")),
               "status": status_raw, "status_date": st_date,
               "sh_numbers": hc.sh_numbers(name), "quote": row_quote(quote_cells(cells, cell("contractor")))}
        if rec["actual"] is None and st_date and kship_status(status_raw) == "completed":
            rec["actual"] = st_date
        if kship_status(status_raw) == "terminated":
            rec["terminated"] = st_date
        old = by_key.get(key)
        if old is None:
            by_key[key] = rec
            order.append(key)
            continue
        for k, v in rec.items():  # the first table wins; later tables fill gaps (and add their row as evidence)
            if old.get(k) in (None, "", [], False) and v not in (None, "", [], False):
                old[k] = v
        old.setdefault("quotes", []).append(rec["quote"])
    return [by_key[k] for k in order]


def kship_corridors(html: str) -> list[dict]:
    """KSHIP-III corridors: | Sl No | Corridor No | Corridor Name | Length in Km |."""
    out = []
    for cells in _rows(html):
        if len(cells) >= 4 and re.fullmatch(r"\d+", cells[0] or "") and re.fullmatch(r"C[A-Z]{1,3}\s*\d+[A-Z]?", cells[1] or ""):
            out.append({"no": cells[1], "key": hc.package_key(cells[1]), "name": cells[2], "km": hc.num(cells[3]),
                        "quote": row_quote(cells)})
    return out


def kship_status(s: str | None) -> str | None:
    t = (s or "").lower()
    if re.search(r"terminat", t):
        return "terminated"
    if re.search(r"complet|closed", t):
        return "completed"
    if re.search(r"progress|ongoing|under\s+construction|annuity", t):
        return "under_construction"
    return None


# ---------------------------------------------------------------------------
# HSRDC "All Works" PDF
# ---------------------------------------------------------------------------

_ROAD_WORD = re.compile(r"road|lane|ROB|RUB|flyover|bridge|bypass|highway|under\s*pass|elevated|carriageway|chowk|junction", re.I)
_PCT_DONE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%\s*(?:work\s+)?(?:has\s+been\s+)?complet", re.I)


def hsrdc_report_date(url: str) -> str | None:
    m = re.search(r"(\d{2})-(\d{2})-(\d{4})\.pdf$", url or "")
    return _iso(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None


def hsrdc_rows(tables: list[tuple[int, list[list]]]) -> list[dict]:
    """Rows of the 'All Works' tables [(page, rows)], each with its annex kind (in_progress | pipeline). Non-road
    works (civil aviation, medical education, archaeology) are skipped; land columns are dropped."""
    out = []
    for page, rows in tables:
        if not rows:
            continue
        head = [_norm(c) for c in rows[0]]
        if not any(re.search(r"name\s+of\s+work", h, re.I) for h in head):
            continue
        pipeline = any(re.search(r"type\s+of\s+road|utility\s+shifting", h, re.I) for h in head)
        keep = [i for i, h in enumerate(head) if not hc.is_land_column(h)]
        ix = {k: _hcol(head, p) for k, p in (
            ("no", r"^sr"), ("division", r"circle|division"), ("constituency", r"constituency"), ("name", r"name\s+of\s+work"),
            ("type", r"type\s+of\s+road"), ("km", r"length"), ("aa", r"administrative\s+approval"),
            ("agreement", r"agreement"), ("aa_date", r"date\s+of\s+(?:a/a|administrative)|head\s*/\s*date"),
            ("start", r"date\s+of\s+start"), ("end", r"date\s+of\s+completion"), ("remarks", r"remarks"))}
        aa_lakh = bool(ix["aa"] is not None and re.search(r"lac|lakh", head[ix["aa"]], re.I))
        for r in rows[1:]:
            cells = [_norm(c) for c in r]
            if len(cells) < len(head):
                cells += [""] * (len(head) - len(cells))
            def cell(k):
                i = ix.get(k)
                return cells[i] if i is not None and i < len(cells) else ""
            name = cell("name")
            if not name or re.fullmatch(r"total", name, re.I) or not _ROAD_WORD.search(name):
                continue
            if not re.match(r"\d", cell("no") or ""):
                continue
            aa = hc.num(cell("aa"))
            aa_cr = hc.lakh_to_cr(aa) if aa is not None and aa_lakh else aa
            rem = cell("remarks")
            pm = _PCT_DONE.search(rem)
            dm = re.search(r"dated\s+(\d{1,2}[./-]\d{1,2}[./-]\d{4})", cell("aa_date")) or \
                re.search(r"(\d{1,2}[./-]\d{1,2}[./-]\d{4})", cell("aa_date"))
            out.append({
                "page": page, "annex": "pipeline" if pipeline else "in_progress", "no": cell("no").rstrip("."),
                "division": cell("division"), "constituency": cell("constituency"), "name": name,
                "road_type": cell("type") or None, "km": hc.num(cell("km")), "aa_cr": aa_cr,
                "agreement_cr": hc.num(cell("agreement")), "aa_date": parse_day(dm.group(1)) if dm else None,
                "start": parse_day(cell("start")), "scheduled": parse_day(cell("end")),
                "pct": float(pm.group(1)) if pm and float(pm.group(1)) <= 100 else None, "remarks": rem or None,
                "sh_numbers": hc.sh_numbers(name), "quote": row_quote([cells[i] for i in keep if i < len(cells)])})
    return out


# ---------------------------------------------------------------------------
# Jharkhand RCD
# ---------------------------------------------------------------------------

def jhrcd_major(html: str) -> list[dict]:
    """| Circle / Division | Scheme Name | Length (Km) | Administrative Approval Amount (in Lakh) | A Approval Date /
    Ref. No. | % Physical Achievement | Name of Contractor |."""
    out = []
    head = None
    for cells in _rows(html):
        if any(re.search(r"scheme\s+name", c, re.I) for c in cells):
            head = cells
            continue
        if head is None or len(cells) < len(head):
            continue
        ix = {k: _hcol(head, p) for k, p in (("division", r"circle"), ("name", r"scheme"), ("km", r"length"),
                                              ("aa", r"approval\s+amount"), ("aa_ref", r"approval\s+date"),
                                              ("pct", r"physical"), ("contractor", r"contractor"))}
        name = cells[ix["name"]]
        if not name:
            continue
        aa = hc.num(cells[ix["aa"]])
        ref = cells[ix["aa_ref"]] or ""
        dm = re.search(r"(?:d[a]?te?d?\.?|Dt\.?)\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})", ref, re.I) or \
            re.search(r"(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})", ref)
        pct = hc.num(cells[ix["pct"]])
        div = re.sub(r"\s+", " ", cells[ix["division"]])
        dv = re.search(r"Division\s*:\s*(.+)$", div, re.I)
        out.append({"division": dv.group(1).strip() if dv else div, "name": name, "km": hc.num(cells[ix["km"]]),
                    "aa_cr": hc.lakh_to_cr(aa), "aa_lakh": aa, "aa_date": parse_day(dm.group(1)) if dm else None,
                    "pct": pct if pct is not None and 0 <= pct <= 100 else None,
                    "contractor": clean_contractor(re.sub(r"\(\s*\d+\s*%\s*\)", "", cells[ix["contractor"]] or "")),
                    "sh_numbers": hc.sh_numbers(name),
                    "quote": row_quote([names_marker(c) if j == ix["contractor"] else c for j, c in enumerate(cells)])})
    return out


def jhrcd_sh_list(html: str) -> list[dict]:
    """| Sl. No. | Name of Road | Route | Length (in Km) | SH No. |."""
    out = []
    for cells in _rows(html):
        if len(cells) >= 5 and re.fullmatch(r"\d+", cells[0] or "") and re.fullmatch(r"\d{1,3}[A-Z]?", cells[4] or ""):
            out.append({"sh": cells[4].upper(), "name": cells[1], "route": cells[2], "km": hc.num(cells[3]),
                        "quote": row_quote(cells)})
    return out


# ---------------------------------------------------------------------------
# World Bank
# ---------------------------------------------------------------------------

WB_FIELDS = ("id", "project_name", "projectstatusdisplay", "status", "boardapprovaldate", "closingdate",
             "totalcommamt", "curr_project_cost", "curr_total_commitment", "impagency", "borrower", "lendinginstr",
             "p2a_updated_date", "url")
WB_STATUS = {"active": "active", "closed": "closed", "pipeline": "pipeline", "dropped": "dropped"}


def _usd_m(v) -> float | None:
    n = hc.num(str(v).replace(",", "")) if v not in (None, "") else None
    if n is None:
        return None
    return round(n / 1e6, 3) if n > 10000 else round(n, 3)  # curr_total_commitment is already in millions


def wb_project(rec: dict) -> list[dict]:
    """Facts from one projects-API record (already scrubbed to WB_FIELDS)."""
    out = []
    name = rec.get("project_name") or ""
    st = (rec.get("projectstatusdisplay") or rec.get("status") or "").strip()
    q = f"{rec.get('id')} {name}: status {st}"
    if st:
        out.append({"field": "lender_status", "value": WB_STATUS.get(st.lower(), st.lower()), "quote": q, "raw": st})
    ap = parse_day((rec.get("boardapprovaldate") or "")[:10])
    if ap:
        out.append({"field": "approved", "value": ap, "quote": f"board approval {rec.get('boardapprovaldate')}"[:60],
                    "as_of": ap})
    cl = parse_day((rec.get("closingdate") or "")[:10])
    if cl:
        out.append({"field": "closing_current", "value": cl, "quote": f"closing date {rec.get('closingdate')}"[:60]})
    cost = _usd_m(rec.get("curr_project_cost"))
    if cost:
        out.append({"field": "lender_amount", "value": {"what": "total_project_cost", "usd_m": cost, "lender": "World Bank"},
                    "quote": f"curr_project_cost {rec.get('curr_project_cost')}"})
    com = _usd_m(rec.get("totalcommamt"))
    if com:
        out.append({"field": "lender_amount", "value": {"what": "loan", "usd_m": com, "lender": "World Bank"},
                    "quote": f"totalcommamt {rec.get('totalcommamt')}"})
    return out


def wb_record_text(rec: dict) -> str:
    """The stored form of a projects-API record: the whitelisted fields as 'key value' lines (quotes are checked
    against this)."""
    lines = [f"{rec.get('id')} {rec.get('project_name')}: status {rec.get('projectstatusdisplay') or rec.get('status')}"]
    for k in ("boardapprovaldate", "closingdate", "curr_project_cost", "totalcommamt", "impagency"):
        if rec.get(k):
            lines.append(f"{'board approval' if k == 'boardapprovaldate' else 'closing date' if k == 'closingdate' else k} {rec[k]}")
    return "\n".join(lines)


_KEYDATES = re.compile(r"(?P<loan>(?:IBRD|IDA|TF)-?\d{4,6})\s+(?P<status>Effective|Closed|Not Effective|Signed|Approved)\s+"
                       r"(?P<approval>\d{1,2}-[A-Za-z]{3,5}-\d{4})\s+(?P<signing>\d{1,2}-[A-Za-z]{3,5}-\d{4})\s+"
                       r"(?P<effective>\d{1,2}-[A-Za-z]{3,5}-\d{4})\s+(?P<orig>\d{1,2}-[A-Za-z]{3,5}-\d{4})\s+"
                       r"(?P<rev>\d{1,2}-[A-Za-z]{3,5}-\d{4})")
_DISB = re.compile(r"(?P<loan>(?:IBRD|IDA|TF)-?\d{4,6})\s+(?:Effective|Closed|Not Effective|Signed)\s+(?P<orig>[\d,.]+)\s+"
                   r"(?P<rev>[\d,.]+)\s+(?P<canc>[\d,.]+)\s+(?P<disb>[\d,.]+)\s+(?P<undisb>[\d,.]+)\s+(?P<pct>[\d.]+)\s*%")
_EXTEND = re.compile(r"(?:revision|extension|extend\w*)\s+(?:of\s+)?(?:the\s+)?(?:loan\s+|credit\s+|project\s+)?closing\s+date\s+"
                     r"(?:of\s+[^.]{0,40}?)?from\s+(?P<a>[A-Z][a-z]+\s+\d{1,2},\s+\d{4})\s+to\s+(?P<b>[A-Z][a-z]+\s+\d{1,2},\s+\d{4})",
                     re.I)


def _mdy(s: str) -> str | None:
    m = re.fullmatch(r"([A-Za-z]+)\s+(\d{1,2}),\s+(\d{4})", s.strip())
    if not m:
        return None
    mo = MONTHS.get(m.group(1)[:3].lower())
    return _iso(int(m.group(3)), mo, int(m.group(2))) if mo else None


def wb_doc_facts(text: str, docty: str, docdt: str | None) -> list[dict]:
    """ISR: key dates per loan (original / revised closing) and the disbursed share; restructuring paper: closing-date
    extensions ('… from September 30, 2024 to December 31, 2024')."""
    t = " ".join((text or "").split())
    out = []
    for m in _KEYDATES.finditer(t):
        orig, rev = parse_day(m.group("orig").replace("Sept", "Sep")), parse_day(m.group("rev").replace("Sept", "Sep"))
        q = m.group(0)
        if orig:
            out.append({"field": "closing_original", "value": orig, "quote": q, "loan": m.group("loan")})
        if rev:
            out.append({"field": "closing_revised", "value": rev, "quote": q, "loan": m.group("loan"), "as_of": docdt})
        eff = parse_day(m.group("effective").replace("Sept", "Sep"))
        if eff:
            out.append({"field": "effective", "value": eff, "quote": q, "loan": m.group("loan")})
        break  # the first loan is the project's main loan
    for m in _DISB.finditer(t):
        out.append({"field": "disbursed_pct", "value": float(m.group("pct")), "quote": m.group(0), "as_of": docdt,
                    "loan": m.group("loan")})
        break
    for m in _EXTEND.finditer(t):
        a, b = _mdy(m.group("a")), _mdy(m.group("b"))
        if a and b and b > a:
            out.append({"field": "closing_extended", "value": {"from": a, "to": b}, "quote": m.group(0), "as_of": docdt})
    return out


def wb_excerpt(text: str) -> str:
    """The lines of an ISR / restructuring paper that the parser reads (key dates, disbursements, closing-date
    sentences, components with costs): the only part of the document we store (no staff names)."""
    keep = []
    flat = " ".join((text or "").split())
    for pat in (_KEYDATES, _DISB, _EXTEND):
        keep += [m.group(0) for m in pat.finditer(flat)]
    keep += re.findall(r"[A-Z][^:()]{3,80}:\(Cost [\d,.]+\)", flat)
    clean, _ = hc.redact("\n".join(dict.fromkeys(keep)))
    return clean


# ---------------------------------------------------------------------------
# ADB
# ---------------------------------------------------------------------------

IATI_STATUS = {"1": "pipeline", "2": "active", "3": "completing", "4": "closed", "5": "cancelled", "6": "suspended"}


def iati_activities(xml: str) -> dict[str, dict]:
    """{ADB project number ('51180-001'): {identifier, title, status, dates{type: iso}, agencies[]}} for every
    activity in ADB's IATI file (the participating 'Implementing' / 'Accountable' organisations are bodies, not
    persons). Several loans of one project are merged (dates: earliest start, latest end)."""
    out: dict[str, dict] = {}
    for a in re.findall(r"<iati-activity\b.*?</iati-activity>", xml or "", re.S):
        ident = re.search(r"<iati-identifier>\s*(.*?)\s*</iati-identifier>", a, re.S)
        if not ident:
            continue
        m = re.match(r"XM-DAC-46004-(\d{5}-\d{3})", ident.group(1))
        if not m:
            continue
        num_ = m.group(1)
        title = re.search(r"<title>\s*<narrative[^>]*>(.*?)</narrative>", a, re.S)
        st = re.search(r"<activity-status\s+code=\"(\d)\"", a)
        dates = {}
        for dm in re.finditer(r"<activity-date\b([^>]*)/?>", a):
            attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', dm.group(1)))
            if attrs.get("type") and attrs.get("iso-date"):
                dates[{"1": "planned_start", "2": "actual_start", "3": "planned_end", "4": "actual_end"}.get(attrs["type"], attrs["type"])] = attrs["iso-date"][:10]
        orgs = []
        for om in re.finditer(r"<participating-org\b([^>]*)>(.*?)</participating-org>", a, re.S):
            attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', om.group(1)))
            nar = re.search(r"<narrative[^>]*>(.*?)</narrative>", om.group(2), re.S)
            if attrs.get("role") in ("3", "4") and nar:
                orgs.append(_norm(nar.group(1)))
        rec = out.setdefault(num_, {"project": num_, "identifiers": [], "title": None, "status": None, "dates": {},
                                    "agencies": []})
        rec["identifiers"].append(ident.group(1).strip())
        rec["title"] = rec["title"] or (_norm(title.group(1)) if title else None)
        s = IATI_STATUS.get(st.group(1)) if st else None
        rank = ["pipeline", "active", "suspended", "completing", "closed", "cancelled"]
        if s and (rec["status"] is None or rank.index(s) < rank.index(rec["status"])):
            rec["status"] = s  # an active loan keeps the project active
        for k, v in dates.items():
            old = rec["dates"].get(k)
            rec["dates"][k] = v if old is None else (min(old, v) if k.endswith("start") else max(old, v))
        rec["agencies"] = list(dict.fromkeys(rec["agencies"] + [o for o in orgs if len(o) < 160]))
    return out


def iati_text(rec: dict) -> str:
    """The stored form of an IATI activity: one line per fact (quotes are checked against this)."""
    lines = [f"{rec['project']} {rec.get('title')}: IATI status {rec.get('status')}"]
    for k, v in sorted((rec.get("dates") or {}).items()):
        lines.append(f"{rec['project']} {k.replace('_', ' ')} {v}")
    if rec.get("agencies"):
        lines.append(f"{rec['project']} implementing: {'; '.join(rec['agencies'])}")
    return "\n".join(lines)


def iati_facts(rec: dict) -> list[dict]:
    out = []
    p = rec["project"]
    if rec.get("status"):
        out.append({"field": "lender_status", "value": rec["status"], "quote": f"{p} {rec.get('title')}: IATI status {rec['status']}"})
    d = rec.get("dates") or {}
    for k, fld in (("actual_start", "effective"), ("planned_end", "closing_current"), ("actual_end", "closing_actual")):
        if d.get(k):
            out.append({"field": fld, "value": d[k], "quote": f"{p} {k.replace('_', ' ')} {d[k]}", "iati": k})
    return out


_ADB_DATE = r"(\d{1,2}\s+[A-Z][a-z]{2,8}\s+\d{4})"


def adb_page(html: str) -> dict:
    """{title, status, approval, signing, effective, closing{original, revised, actual}, cost_usd_m, adb_usd_m,
    awards{date, usd_m, pct}, disbursements{date, usd_m, pct}, documents[{title, type, date}], subprojects[SH numbers],
    text} from an ADB project page; `text` is the cleaned excerpt that is stored (data sheet rows + document titles,
    never the 'Responsible ADB Officer' / contact block)."""
    rows = _rows(html)
    tree = LexborHTMLParser(html or "")
    h1 = tree.css_first("h1") or tree.css_first("title")
    title = _norm(h1.text()) if h1 else ""
    out = {"title": title, "closing": {}, "documents": [], "subprojects": [], "status": None}
    keep = [title]
    for i, cells in enumerate(rows):
        joined = " | ".join(cells)
        if re.search(r"officer|contact|e-?mail|telephone|phone", joined, re.I):
            continue
        if cells[:4] == ["Approval", "Signing Date", "Effectivity Date", "Closing"] and i + 2 < len(rows):
            vals = rows[i + 2]
            keep += [row_quote(cells), row_quote(rows[i + 1]), row_quote(vals)]
            ds = [parse_day(v) for v in vals]
            if len(ds) >= 6:
                out.update({"approval": ds[0], "signing": ds[1], "effective": ds[2]})
                out["closing"] = {"original": ds[3], "revised": ds[4], "actual": ds[5]}
                out["dates_quote"] = row_quote(vals)
            continue
        if cells and cells[0] == "Project Cost" and len(cells) > 1:
            out["cost_usd_m"] = hc.num(cells[1])
            out["cost_quote"] = row_quote(cells)
            keep.append(out["cost_quote"])
        elif cells and cells[0] == "ADB" and len(cells) > 1 and hc.num(cells[1]) is not None:
            out["adb_usd_m"] = hc.num(cells[1])
            keep.append(row_quote(cells))
        elif cells and cells[0] in ("Cumulative Contract Awards", "Cumulative Disbursements") and len(cells) >= 5:
            k = "awards" if "Award" in cells[0] else "disbursements"
            pct = hc.num(cells[4].rstrip("%"))
            out[k] = {"date": parse_day(cells[1]), "usd_m": hc.num(cells[2]), "pct": pct, "quote": row_quote(cells)}
            keep.append(out[k]["quote"])
        elif len(cells) == 3 and re.fullmatch(r"[A-Z][a-z]{2}\s+\d{4}", cells[2] or ""):
            if not hc.is_land_material(None, cells[0]):
                out["documents"].append({"title": cells[0], "type": cells[1], "date": parse_day(cells[2])})
    m = re.search(r"Project\s+Status\s*</[^>]+>\s*(?:<[^>]+>\s*)*([A-Za-z ]{4,20})<", html or "")
    if m:
        out["status"] = _norm(m.group(1))
    subs = {}
    for d in out["documents"]:
        for n in hc.sh_numbers(d["title"]):
            s = subs.setdefault(n, {"sh": n, "first": d["date"], "last": d["date"], "titles": []})
            s["first"] = min(filter(None, [s["first"], d["date"]]), default=None)
            s["last"] = max(filter(None, [s["last"], d["date"]]), default=None)
            if len(s["titles"]) < 3:
                s["titles"].append(d["title"])
    out["subprojects"] = sorted(subs.values(), key=lambda s: int(re.sub(r"\D", "", s["sh"]) or 0))
    keep += [f"{d['title']} | {d['type']} | {d['date'] or ''}" for d in out["documents"] if re.search(r"\bSH[-\s]?\d", d["title"])]
    clean, _ = hc.redact("\n".join(k for k in keep if k))
    out["text"] = clean
    return out


# ---------------------------------------------------------------------------
# city agencies: RBDCK (Kerala), HMDA (Hyderabad), SMC Bridge Cell (Surat), PMRDA (Pune)
# ---------------------------------------------------------------------------

RBDCK_CATEGORY = {1: "rob", 2: "river_bridge", 3: "flyover", 4: "road", 5: "building"}


def rbdck_listing(html: str) -> list[dict]:
    """| Sl. No. | Project Name (link project-description?project_id=N) | Current Status of Work | Physical Progress |."""
    tree = LexborHTMLParser(re.sub(r"<!--.*?-->", "", html or "", flags=re.S))
    out = []
    for tr in tree.css("tr"):
        tds = tr.css("td")
        if len(tds) < 4:
            continue
        a = tr.css_first("a[href*='project_id=']")
        m = re.search(r"project_id=(\d+)", a.attributes.get("href") or "") if a is not None else None
        if not m:
            continue
        cells = [_norm(td.text(separator=" ")) for td in tds]
        pct = hc.num(cells[3].rstrip("%").strip()) if len(cells) > 3 else None
        out.append({"id": int(m.group(1)), "name": cells[1], "status": cells[2] or None,
                    "pct": pct if pct is not None and 0 <= pct <= 100 else None, "quote": row_quote(cells)})
    return out


_RB_SANCTION = re.compile(r"(?P<kind>Revised Administrative Sanction|Administrative Sanction|Technical Sanction)\s*\|\s*"
                          r"Order Number\s*\|\s*Dated\s*\|\s*Amount\s*\(crores\)\s*\|\s*(?P<order>[^|]*?)\s*\|\s*"
                          r"(?P<date>[\d./-]*)\s*\|\s*(?P<amt>[\d.,]*)", re.I)
_RB_FIELD = re.compile(r"(?P<k>District|LAC|Completion Date|Funding|Category|Length Including Approaches|Length|"
                       r"No of Lanes|Width of ROB|Width)\s*\|\s*(?P<v>[^|]{1,80}?)\s*(?:\||$)", re.I)


_RB_LENGTH = re.compile(r"(?P<n>\d[\d,]*(?:\.\d+)?)\s*(?P<u>km|m)?\.?", re.I)
RB_BARE_METRES = 100  # a bridge or flyover length printed without a unit is in metres, as the list's other lengths are


def rbdck_length(value: str | None, category: str | None = None) -> float | None:
    """Metres printed on a "Length ..." line: "704 m", "370.18m", "2700 M", "1.037 km". A number without a unit counts
    only for a bridge or flyover and only from 100 up (a road's "2.8" could be kilometres). Two lengths
    ("495m +185 m", "2550 & 760") or words ("NOT FINALISED") are no length."""
    m = _RB_LENGTH.fullmatch((value or "").strip())
    n = hc.num(m.group("n")) if m else None
    if not n:
        return None
    unit = (m.group("u") or "").lower()
    if not unit and (category == "road" or n < RB_BARE_METRES):
        return None
    return round(n * 1000, 3) if unit == "km" else n


def rbdck_detail(html: str) -> dict:
    """The detail page's General / Project Details as {sanctions[{kind, order, date, cr}], district, lac,
    completion, funding, category, length_m, lanes, text}; `text` is the stored form (those fields only)."""
    tree = LexborHTMLParser(re.sub(r"<!--.*?-->", "", html or "", flags=re.S))
    for bad in tree.css("script, style, nav, header, footer, noscript"):
        bad.decompose()
    node = tree.css_first("main") or tree.body
    flat = " | ".join(_norm(x) for x in (node.text(separator="\n") if node else "").split("\n") if _norm(x))
    i = flat.find("General Details")
    flat = flat[i:] if i >= 0 else flat
    out = {"sanctions": []}
    lines = []
    for m in _RB_SANCTION.finditer(flat):
        amt = hc.num(m.group("amt"))
        d = parse_day(m.group("date"))
        out["sanctions"].append({"kind": m.group("kind").lower().replace(" ", "_"), "order": m.group("order").strip() or None,
                                 "date": d, "cr": amt})
        lines.append(f"{m.group('kind')}: order {m.group('order').strip()} dated {m.group('date')} amount {m.group('amt')} crore")
    for m in _RB_FIELD.finditer(flat):
        k, v = m.group("k").lower(), m.group("v").strip()
        if not v or v.lower() in ("location", "project details", "general details"):
            continue
        key = {"district": "district", "lac": "lac", "completion date": "completion", "funding": "funding",
               "category": "category", "length including approaches": "length_m", "length": "length_m",
               "no of lanes": "lanes", "width of rob": "width_m", "width": "width_m"}[k]
        if key in out:
            continue
        out[key] = parse_day(v) if key == "completion" else rbdck_length(v) if key == "length_m" else \
            hc.num(v) if key in ("width_m", "lanes") else v
        lines.append(f"{m.group('k')}: {v}")
    clean, _ = hc.redact("\n".join(lines))
    out["text"] = clean
    return out


def hmda_table(html: str, kind: str) -> list[dict]:
    """HMDA flyovers / bridges: | Sl.No. | Name | Connectivity | Length | Width | Project Cost in Crores | Expenditure
    incurred | Completed & Inaugurated |."""
    out = []
    for cells in _rows(html):
        if len(cells) < 8 or not re.fullmatch(r"\d+", cells[0] or ""):
            continue
        lm = re.search(r"([\d.,]+)\s*M", cells[3] or "", re.I)
        out.append({"no": cells[0], "name": cells[1].rstrip("*").strip(), "connectivity": cells[2] or None,
                    "km": round(hc.num(lm.group(1)) / 1000, 3) if lm and hc.num(lm.group(1)) else None,
                    "cost_cr": hc.num(re.sub(r"(?i)\s*crores?", "", cells[5] or "")),
                    "expenditure_cr": hc.num(re.sub(r"(?i)\s*crores?", "", cells[6] or "")),
                    "completed": parse_day(cells[7]), "structure": kind, "quote": row_quote(cells)})
    return out


def _rupees_cr(s: str) -> float | None:
    """'Rs. 62,84,10, 000=00' -> 62.841 (crore)."""
    t = re.sub(r"=\s*\d{2}\s*$", "", s or "")
    digits = re.sub(r"[^\d]", "", t)
    return round(int(digits) / 1e7, 3) if digits and 6 <= len(digits) <= 13 else None


def smc_bridge(text: str) -> dict | None:
    """A Surat Bridge Cell PDF: title (first paragraph), numbered fields 'NN Location :', 'Lane :', 'Year of
    Construction : Started August-2022', 'Cost : Rs. …', the opening note in field 02."""
    t = text or ""
    first = _norm(t.split("01 Location")[0])[:300] if "01 Location" in t else _norm(t[:300])
    f = {}
    for m in re.finditer(r"(?m)^\s*0?(\d{1,2})\s+([A-Za-z/ ]{3,40}?)\s*:\s*(.+)$", t):
        f.setdefault(m.group(2).strip().lower(), _norm(m.group(3)))
    cost = next((v for k, v in f.items() if k.startswith("cost")), None)
    year = next((v for k, v in f.items() if k.startswith("year of construction")), None)
    note = next((v for k, v in f.items() if k.startswith("river")), None)
    if not first:
        return None
    start = None
    if year:
        ym = re.search(r"([A-Za-z]+)[-\s]+(\d{4})", year)
        start = parse_day(f"{ym.group(1)[:3]} {ym.group(2)}") if ym else None
    open_m = re.search(r"open(?:ed)?\s+for\s+traffic\s+(?:dated\s+on|on|dt\.?)?\s*(\d{1,2}[/.-]\d{1,2}[/.-]\d{4})", note or "", re.I)
    lanes = re.search(r"(\d)\s*-?\s*lane", f.get("lane") or "", re.I)
    out = {"name": first, "location": f.get("location"), "lanes": int(lanes.group(1)) if lanes else None,
           "start": start, "start_raw": year, "cost_cr": _rupees_cr(cost or ""), "cost_raw": cost,
           "opened_part": parse_day(open_m.group(1)) if open_m else None, "note": note,
           "partly_open": bool(open_m and re.search(r"one\s+side|part", note or "", re.I))}
    lines = [first] + [f"{k}: {v}" for k, v in f.items() if k in ("location", "lane") or k.startswith(("cost", "year of", "river"))]
    out["text"] = "\n".join(lines)
    return out


_PMRDA_AA = re.compile(r"Administrative\s+Approval\s*[–-]?\s*₹?\s*(?:Rs\.?\s*)?([\d,.]+)\s*Crores?", re.I)
_PMRDA_LEN = re.compile(r"(?:Road\s+)?Length\s*[–-]\s*([\d.]+)\s*km", re.I)
_PMRDA_EST = re.compile(r"estimated\s+project\s+cost\s+is\s+Rs\.?\s*([\d,.]+)\s*Cr", re.I)


def pmrda_projects(html: str) -> list[dict]:
    """PMRDA English project pages: one block per project heading, with 'Administrative Approval – ₹ X Crores (…)'
    (the total only; the land-acquisition component is never kept), 'Road Length – n km', 'Current Project Status'."""
    tree = LexborHTMLParser(re.sub(r"<!--.*?-->", "", html or "", flags=re.S))
    for bad in tree.css("script, style, nav, header, footer, noscript"):
        bad.decompose()
    node = tree.css_first("main") or tree.css_first("article") or tree.body
    if node is None:
        return []
    blocks, cur = [], None
    for n in node.css("h1, h2, h3, h4, p, li"):
        t = _norm(n.text(separator=" "))
        if not t:
            continue
        if n.tag in ("h1", "h2", "h3", "h4"):
            if re.search(r"ROB|bridge|flyover|road|ring|corridor|underpass|elevated", t, re.I) and len(t) < 160:
                cur = {"name": t, "lines": []}
                blocks.append(cur)
            continue
        if cur is not None:
            cur["lines"].append(t)
    out = []
    for b in blocks:
        body = " ".join(b["lines"])
        aa = _PMRDA_AA.search(body)
        est = _PMRDA_EST.search(body)
        ln = _PMRDA_LEN.search(body)
        st = re.search(r"Current\s+(?:Project\s+)?Status\s*[:–-]?\s*(.{10,260}?)(?:\.\s|$)", body, re.I)
        if not (aa or est or ln):
            continue
        status = _norm(st.group(1)) if st else None
        out.append({"name": b["name"], "aa_cr": hc.num(aa.group(1)) if aa else None,
                    "estimate_cr": hc.num(est.group(1)) if est else None, "km": hc.num(ln.group(1)) if ln else None,
                    "status_text": status, "aa_quote": aa.group(0) if aa else None, "est_quote": est.group(0) if est else None,
                    "len_quote": ln.group(0) if ln else None,
                    "quote": "\n".join(filter(None, [b["name"], aa.group(0) if aa else None, est.group(0) if est else None,
                                                     ln.group(0) if ln else None, f"Current Status: {status}" if status else None]))})
    return out


STRUCTURE = re.compile(r"(?i)fly\s?-?over|elevated|sky\s?walk|\bROB\b|\bRUB\b|over\s?bridge|under\s?bridge|under\s?pass|"
                       r"grade\s+separat|bridge|ring\s+road|peripheral|coastal\s+road|sea\s+link|signal[\s-]+free|"
                       r"interchange|tunnel|double[\s-]+decker|corridor|bypass")


def structure_kind(name: str, category: str | None = None) -> str | None:
    c = (category or "").lower()
    if c in ("flyover", "rob", "river_bridge"):
        return c
    s = name or ""
    for key, pat in (("flyover", r"(?i)fly\s?-?over|elevated|double[\s-]+decker|sky\s?walk"),
                     ("rob", r"(?i)\bROB\b|railway\s+over\s?bridge|road\s+over\s+bridge|over\s?bridge"),
                     ("rub", r"(?i)\bRUB\b|under\s?bridge|under\s?pass|subway"),
                     ("bridge", r"(?i)bridge"), ("ring_road", r"(?i)ring\s+road|peripheral"),
                     ("coastal_road", r"(?i)coastal\s+road|sea\s+link"), ("grade_separator", r"(?i)grade\s+separat|interchange"),
                     ("corridor", r"(?i)signal[\s-]+free|corridor|bypass"), ("tunnel", r"(?i)tunnel")):
        if re.search(pat, s):
            return key
    return None
