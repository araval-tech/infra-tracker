"""NHIDCL's monthly project status register ("Completed and Ongoing Projects details as per PMP Data Lake Portal").

Where: https://www.nhidcl.com/en/current-status links one PDF per month under /sites/default/files/YYYY-MM/, e.g.
    nhidcl-completed_and_ongoing_projects_status_per_pmp_data_lake_portal_30-09-2026.pdf   (25 pages, 409 projects)
Page 1 is a state summary; the rest is one 20-column table per page (Excel printed to PDF, ruled cells):
    Sl | State/UT | PMU | PMP (UPN-ID) | Project Stage | Name of Project | NH (old/new) | Length | Length constructed |
    TPC (Cr) | Awarded Cost (Cr) | Date of Award | Appointed Date | Physical % | Financial % | Scheduled Completion |
    Likely Completion (PMP) | Actual Completion | Contractor | Contractor e-mail
The table is read with pdfplumber (the parser approach of Hisaab's workers/nhidcl_card_review.py, MIT licence,
Copyright (c) 2026 theadiram and Hisaab contributors: header-checked 20-column rows, crore amounts, UPN identity).
Dates are M/D/YYYY in the Sep-2026 edition and D/M/YYYY in earlier ones: the order is decided per document from the
dates themselves (a first part > 12 means D/M), never assumed.

Access: robots.txt allows the page and /sites/default/files/. NHIDCL's copyright policy ("Material featured on this
website may be reproduced free of charge … the source must be prominently acknowledged"; third-party material
excluded) allows these facts with attribution. TLS: the server sends a Sectigo leaf certificate with an unrelated
eMudhra chain, so strict clients fail with "unable to get local issuer certificate". The intermediate the leaf names
in its Authority Information Access field (Sectigo Public Server Authentication CA DV R36, from crt.sectigo.com,
SHA-256 8C:54:C3:34:…:EF:22:E0) is pinned in config/tls/ and added to certifi's roots, and partial chains are refused:
the chain must still end at a root in certifi. Certificate checks are never disabled. One identity
(infra-tracker/0.1), >= 2 s between requests, the page at most weekly, a PDF only when its URL is new or the last copy
is older than a week.

Personal data: the e-mail column is dropped while the table is read and every cell is cleaned of phone numbers / e-mail
addresses (award_store.redact). The PDF itself (it carries contractor e-mail addresses) is NEVER written to disk: the
raw store keeps the cleaned table as JSON (data/raw/nhidcl_status/<date>/<sha>.json), with the PDF's sha256, URL and
Last-Modified as provenance. A contractor cell without a company word (Ltd, Pvt, LLP, JV, Infra, Construction, ...)
might be a proprietor's own name and is withheld.

Matching: rows -> the 224 NHIDCL records of the NHAI GeoServer layer (`nhidcl-<bpid>`, last updated 2016–18, no
status labels) by state, NH, place names, km range, length, cost and contractor (`score`). A 1:1 match (same stretch:
length within 0.6–1.6x or cost within 10 %, and the record is not a DPR / consultancy study) is `accepted`; a row
that is a smaller work on a record's stretch (a bridge, slope protection) is `part` and only stored.

Published (extractor `nhidcl_status`, confidence 0.9, scope whole, accepted 1:1 matches of the latest edition):
  enrich_events  award (Date of Award), appointed_date, completion (actual), completion planned (the "likely
                 completion date as per PMP" = the revised target), termination (stage "Terminated / Foreclosed – to be
                 re-awarded", dated by the report), status_under_construction (ongoing, dated by the report, with
                 progress); between editions: likely-date and TPC changes (cost_revision) with the change in data.
  enrich_costs   TPC (cost_kind sanctioned, basis total_project_cost) and Awarded Cost (awarded_bid, epc_contract or
                 bid_project_cost by the mode words in the name), as of the report date.
Status: registry.load_rows applies `apply_overlay` to NHIDCL records with an accepted match: status, award / appointed /
scheduled dates, progress, TPC, contractor and "record updated" come from the newest report (raw values and the
row's provenance in `status_source`); the stored registry row is never changed, so the NHAI Data Lake diff stays
clean.

Tables (prefix nhidcl_): nhidcl_reports (one row per edition: URL, as-on date, PDF sha256, raw path, counts),
nhidcl_rows (one row per edition x UPN: parsed cells, printed row, registry link and why).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import ssl
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from html import unescape
from pathlib import Path
from urllib.parse import urljoin

from sqlalchemy import Boolean, Column, Float, Integer, MetaData, String, Table, Text, inspect, select

from .. import config, db
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from . import award_store as S
from .award_link import STATES, canon_state, endpoints, km_ranges, nh_in_text, nh_set, _overlap

SOURCE = "nhidcl_status"
REGISTER_LAYER = "nhidcl_status_register"  # records only the register lists (sources/nhidcl_records.py)
PAGE = "https://www.nhidcl.com/en/current-status"
REFRESH_DAYS = 7
TLS_DIR = config.REPO_ROOT / "config" / "tls"
CONFIDENT = 0.9
PUBLISHER = "NHIDCL monthly project status report"

logging.getLogger("pdfminer").setLevel(logging.ERROR)

nhidcl_metadata = MetaData()

nhidcl_reports = Table(
    "nhidcl_reports", nhidcl_metadata,
    Column("id", String(64), primary_key=True),  # sha256 of the PDF
    Column("url", Text, nullable=False),
    Column("as_on", String(10)),  # ISO date the report is "as on"
    Column("title", Text),
    Column("pdf_sha256", String(64), nullable=False),
    Column("pdf_bytes", Integer),
    Column("last_modified", String(40)),
    Column("pages", Integer),
    Column("date_order", String(3)),  # MDY | DMY | ? (decided from the dates)
    Column("rows", Integer),
    Column("raw_path", Text),  # raw store path of the cleaned table (JSON); the PDF itself is never stored
    Column("fetch_id", String(40)),
    Column("text", Text),  # the cleaned rows, one per line, cells joined by " | " (quote verification)
    Column("stats", Text),
    Column("first_seen_at", String(40)),
    Column("last_checked_at", String(40)),
)

nhidcl_rows = Table(
    "nhidcl_rows", nhidcl_metadata,
    Column("id", String(64), primary_key=True),  # sid(report id, upn, sl)
    Column("report_id", String(64), nullable=False, index=True),
    Column("as_on", String(10)),
    Column("sl", Integer),
    Column("upn", String(40), index=True),  # PMP UPN, e.g. DN/09023/02001/SR (stable across editions)
    Column("pmis_id", String(12)),  # NHIDCL PMIS id = the GeoServer record's bpid (printed up to Feb-2026)
    Column("sanction_date", String(10)),
    Column("state_raw", String(80)),
    Column("state", String(60)),
    Column("pmu", String(80)),
    Column("stage_raw", String(80)),
    Column("status_key", String(30)),
    Column("name", Text),
    Column("nh_raw", String(40)),
    Column("length_km", Float),
    Column("constructed_km", Float),
    Column("tpc_cr", Float),
    Column("awarded_cr", Float),
    Column("award_date", String(10)),
    Column("appointed_date", String(10)),
    Column("physical_pct", Float),
    Column("financial_pct", Float),
    Column("scheduled_completion", String(10)),
    Column("likely_completion", String(10)),
    Column("actual_completion", String(10)),
    Column("note", Text),  # non-date words in date cells ("Physically Completed C.C Under Issue", "To be given")
    Column("contractor", Text),  # company name, or None (blank / to be re-awarded / withheld)
    Column("contractor_withheld", Boolean),
    Column("quote", Text),  # the row as printed (cleaned), cells joined by " | "
    Column("registry_id", String(160), index=True),
    Column("entity_id", String(160)),
    Column("match", String(20)),  # accepted | part | weak | unlinked
    Column("score", Float),
    Column("reasons", Text),  # JSON list
    Column("unlinked_reason", Text),
    Column("updated_at", String(40)),
)


def ensure_tables(eng) -> None:
    """Create the nhidcl_ tables (and the enrichment tables they publish to). New empty tables only; back up the
    database by hand before the first run (docs/architecture.md)."""
    from .. import enrich_store as es

    es.ensure_tables(eng)
    have = set(inspect(eng).get_table_names())
    if any(t not in have for t in nhidcl_metadata.tables):
        nhidcl_metadata.create_all(eng)
    from sqlalchemy import text
    for t in nhidcl_metadata.tables.values():  # columns added after the first release of these tables
        cols = {c["name"] for c in inspect(eng).get_columns(t.name)}
        for c in t.columns:
            if c.name not in cols:
                with eng.begin() as conn:
                    conn.execute(text(f'ALTER TABLE {t.name} ADD COLUMN "{c.name}" {c.type.compile(eng.dialect)}'))


# ---------------------------------------------------------------------------
# TLS: certifi roots + the CA-published intermediates in config/tls (AIA completion), full chain to a root
# ---------------------------------------------------------------------------

def ssl_context(tls_dir: Path = TLS_DIR) -> ssl.SSLContext:
    import certifi

    ctx = ssl.create_default_context(cafile=certifi.where())
    for pem in sorted(Path(tls_dir).glob("*.pem")):
        ctx.load_verify_locations(cafile=str(pem))
    ctx.verify_flags &= ~ssl.VERIFY_X509_PARTIAL_CHAIN  # an intermediate is never a trust anchor
    return ctx


def client(eng, run_id: str | None = None) -> PoliteClient:
    import httpx

    # store=False: the PDF carries contractor e-mail addresses, so only the cleaned table is written (store_content)
    return PoliteClient(SOURCE, run_id, store=False, engine=eng, timeout=90,
                        transport=httpx.HTTPTransport(verify=ssl_context(), retries=0))


# ---------------------------------------------------------------------------
# the status page -> report PDF links
# ---------------------------------------------------------------------------

_PDF_HREF = re.compile(r"href=\"([^\"]+?\.pdf)\"", re.I)
_AS_ON = re.compile(r"(?<!\d)(\d{1,2})[-._](\d{1,2})[-._](20\d{2})(?!\d)")


def report_links(html: str, base: str = PAGE) -> list[dict]:
    """PDF links on the status page that are the project status register (not messages / circulars)."""
    out, seen = [], set()
    for m in _PDF_HREF.finditer(html or ""):
        url = urljoin(base, unescape(m.group(1)).strip())
        name = url.rsplit("/", 1)[-1].lower()
        if not re.search(r"project", name) or not re.search(r"status", name):
            continue
        if url in seen:
            continue
        seen.add(url)
        mm = _AS_ON.search(name)
        as_on = f"{mm.group(3)}-{int(mm.group(2)):02d}-{int(mm.group(1)):02d}" if mm else None
        out.append({"url": url, "as_on": as_on})
    return out


# ---------------------------------------------------------------------------
# PDF -> cleaned table
# ---------------------------------------------------------------------------

COLS = [  # key, header pattern (matched on the cleaned header cell); pmis / sanction only in editions up to Feb-2026
    ("sl", r"^sl\b"), ("state", r"^state"), ("pmu", r"^pmu"), ("pmis", r"^pmis"), ("upn", r"pmp|upn"),
    ("stage", r"stage|^project\s+status"),
    ("name", r"name\s+of\s+project"), ("nh", r"^nh\b"), ("length", r"^project\s+length|^length"),
    ("constructed", r"construc"), ("tpc", r"\btpc\b|total\s+project\s+cost"), ("awarded", r"awarded\s+cost"),
    ("sanction_date", r"date\s+of\s+sanction"), ("award_date", r"date\s+of\s+award"), ("appointed", r"appointed"), ("physical", r"physical"),
    ("financial", r"financial"), ("scheduled", r"scheduled"), ("likely", r"likely"), ("actual", r"actual"),
    ("contractor", r"name\s+of\s+the\s+contractor|^contractor$|contractor\s+name"), ("email", r"e-?mail"),
]


def clean(v) -> str:
    return " ".join(str(v or "").split())


def header_map(row: list) -> dict[str, int] | None:
    """A header row -> {column key: index}; None when the row is not the project table's header."""
    cells = [clean(c).lower() for c in row]
    if not any(re.search(r"pmp|upn", c) for c in cells) or not any(re.search(r"name\s+of\s+project", c) for c in cells):
        return None
    out: dict[str, int] = {}
    for key, pat in COLS:
        for i, c in enumerate(cells):
            if i in out.values():
                continue
            if re.search(pat, c):
                out[key] = i
                break
    return out if {"sl", "upn", "stage", "name"} <= set(out) else None


def extract_tables(content: bytes) -> tuple[list[list[str]], dict]:
    """PDF bytes -> (cleaned project rows as lists of cells in COLS order without the e-mail column, meta).

    Cells are whitespace-collapsed and cleaned of phone numbers / e-mail addresses; the e-mail column never leaves
    this function."""
    import pdfplumber

    rows, hmap, meta = [], None, {"pages": 0, "title": None, "as_on": None}
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        meta["pages"] = len(pdf.pages)
        for i, page in enumerate(pdf.pages):
            if i == 0:
                head = page.extract_text() or ""
                m = re.search(r"as\s+on\s+(\d{1,2})[-./](\d{1,2})[-./](20\d{2})", head, re.I)
                if m:
                    meta["as_on"] = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
                meta["title"] = clean(head.splitlines()[0]) if head.strip() else None
            for t in page.extract_tables():
                for r in t:
                    h = header_map(r)
                    if h:
                        hmap = h
                        continue
                    if not hmap or not re.fullmatch(r"\d{1,4}", clean(r[hmap["sl"]] if hmap["sl"] < len(r) else "")):
                        continue
                    rows.append([S.redact(clean(r[hmap[k]])) if k in hmap and hmap[k] < len(r) else ""
                                 for k, _ in COLS if k != "email"])
    return rows, meta


KEYS = [k for k, _ in COLS if k != "email"]
_DATE = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})$")
_DATE_COLS = ("sanction_date", "award_date", "appointed", "scheduled", "likely", "actual")


def date_order(rows: list[list[str]]) -> str:
    """MDY | DMY | ? from the slash dates of the date columns (dash dates are always D-M-Y)."""
    first = second = 0
    for r in rows:
        for k in _DATE_COLS:
            v = r[KEYS.index(k)]
            m = _DATE.match(v)
            if m and "/" in v:
                a, b = int(m.group(1)), int(m.group(2))
                first, second = max(first, a), max(second, b)
    if first > 12 and second <= 12:
        return "DMY"
    if second > 12 and first <= 12:
        return "MDY"
    return "?"


def parse_date(v: str, order: str) -> str | None:
    m = _DATE.match(clean(v))
    if not m:
        return None
    a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if "-" in v or "." in v:
        d, mo = a, b  # 16-03-2024, 28.02.2026
    elif order == "MDY":
        mo, d = a, b
    elif order == "DMY":
        d, mo = a, b
    else:
        return None
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def num(v: str) -> float | None:
    s = clean(v).replace(",", "")
    try:
        return float(s) if re.fullmatch(r"-?\d+(?:\.\d+)?", s) else None
    except ValueError:
        return None


_COMPANY = re.compile(r"\b(?:ltd|limited|pvt|private|llp|jv|j\.v|consortium|infra\w*|construction\w*|constructions?|"
                      r"engineer\w*|builders?|projects?|company|co\.|corporation|enterprises?|associates|industries|"
                      r"agency|agencies|contractors?|group|developers?|tunnelway|exports?|works|structures?|"
                      r"technocrats?|road\w*|highways?|india|inc|gmbh|bridge\w*|services|sons)\b|&\s*co\b|\bco\.\B",
                      re.I)
_NO_CONTRACTOR = re.compile(r"^(?:-+|na|n/?a|nil|to be|not awarded|not appointed|not applicable|unknown)", re.I)


def contractor_of(v: str) -> tuple[str | None, bool]:
    """(company name or None, withheld?). Blank / "to be re-awarded" -> (None, False); a name without a company word
    -> (None, True): it may be a person (a proprietor) and is not stored."""
    from .. import names  # the one rule (company / possible individual / none) shared by every source
    s = clean(v)
    if s and names.MARKER in s:
        return None, True  # withheld at ingest (`withhold_names`)
    if not s or _NO_CONTRACTOR.search(s):
        return None, False
    who, withheld = names.public(s)
    return (who, False) if who else (None, withheld)


def state_of(raw: str) -> str | None:
    s = re.sub(r"\(.*?\)", "", raw or "").strip()
    s = s.replace("&", "and")
    return canon_state(s) or canon_state(raw)


def status_of(stage: str, likely: str, actual: str | None, appointed: str | None) -> str:
    s = clean(stage).lower()
    if re.search(r"physically\s+completed", s):
        return "open_to_traffic"
    if s.startswith("completed"):
        if actual:
            return "completed"
        if re.search(r"physically\s+completed|c\.?\s?c\.?\s+under\s+issue", likely or "", re.I):
            return "open_to_traffic"
        return "completed"
    if re.search(r"terminat|foreclos", s):
        return "terminated"
    if re.search(r"awarded,?\s+not\s+appointed", s):
        return "awarded_not_started"
    if re.search(r"sanctioned\s+not\s+awarded", s):
        return "approved_not_awarded"
    if s.startswith("ongoing") or s.startswith("under construction"):
        return "under_construction" if appointed else "awarded_not_started"
    return "not_published"


def normalise(cells: list[list[str]], order: str) -> list[dict]:
    out = []
    for r in cells:
        g = dict(zip(KEYS, r))
        notes = [g[k] for k in _DATE_COLS if g[k] and g[k] != "-" and not _DATE.match(g[k])]
        dates = {k: parse_date(g[k], order) for k in _DATE_COLS}
        contractor, withheld = contractor_of(g["contractor"])
        out.append({
            "sl": int(g["sl"]), "upn": re.sub(r"\s+", "", g["upn"]) or None, "state_raw": g["state"],
            "pmis_id": g["pmis"] if re.fullmatch(r"\d{3,8}", g["pmis"] or "") else None,
            "sanction_date": dates["sanction_date"],
            "state": state_of(g["state"]), "pmu": g["pmu"], "stage_raw": g["stage"], "name": g["name"],
            "nh_raw": g["nh"], "length_km": num(g["length"]), "constructed_km": num(g["constructed"]),
            "tpc_cr": num(g["tpc"]), "awarded_cr": num(g["awarded"]), "award_date": dates["award_date"],
            "appointed_date": dates["appointed"], "physical_pct": num(g["physical"]),
            "financial_pct": num(g["financial"]), "scheduled_completion": dates["scheduled"],
            "likely_completion": dates["likely"], "actual_completion": dates["actual"],
            "note": "; ".join(dict.fromkeys(notes)) or None, "contractor": contractor, "contractor_withheld": withheld,
            "status_key": status_of(g["stage"], g["likely"], dates["actual"], dates["appointed"]),
            "quote": " | ".join(c for c in r if c),
        })
    return out


def withhold_names(cells: list[list[str]]) -> tuple[list[list[str]], int]:
    """The cleaned table with every possible individual's name withheld (names.clean_list): the contractor cell
    becomes the constant marker and the same name is removed from the row's other cells, before the table is
    written to the raw store, the report's text or a row. -> (cells, names withheld)."""
    from .. import names
    ci, ni = KEYS.index("contractor"), KEYS.index("name")
    rows = [{"contractor": (clean(r[ci]) or None) if not _NO_CONTRACTOR.search(clean(r[ci]) or "") else None,
             "project": r[ni], **{f"c{j}": c for j, c in enumerate(r) if j != ci}} for r in cells]
    rows, _, n = names.clean_list(rows, None, text_keys=tuple(f"c{j}" for j in range(len(KEYS)) if j != ci))
    out = []
    for r, d in zip(cells, rows):
        out.append([(names.MARKER if d["contractor"] == names.MARKER else c) if j == ci else d.get(f"c{j}", c)
                    for j, c in enumerate(r)])
    return out, n


def table_text(cells: list[list[str]]) -> str:
    return "\n".join(" | ".join(c for c in r if c) for r in cells)


# ---------------------------------------------------------------------------
# matching rows -> NHIDCL registry records
# ---------------------------------------------------------------------------

_STUDY = re.compile(r"consultan|\bdpr\b|detailed\s+project\s+report|feasibility", re.I)
_STATE_WORDS = {w.lower() for s in STATES for w in s.split()} | {"nicobar", "andaman", "islands", "ut", "ladakh",
                                                                  "kashmir", "jammu", "north", "east", "ne"}
_GENERIC = {"tunnel", "tunnels", "bridge", "bridges", "creek", "river", "steel", "superstructure", "major", "minor",
            "strait", "approach", "approaches", "valley", "range", "hills", "town", "point", "bypass", "gaon", "nagar",
            "chariali", "charali", "tiniali", "tinali", "junction", "border", "ghat", "bank", "south", "north"}


def _end_re(e: str):
    """A place phrase -> regex: the phrase, or one of its distinctive words (never "Tunnel", "Bridge", "Creek")."""
    words = [w for w in e.split() if len(w) >= 5 and w.lower() not in _GENERIC]
    alts = [re.escape(e)] + [re.escape(w) for w in words]
    return re.compile(r"(?<![A-Za-z])(?:" + "|".join(alts) + r")(?![A-Za-z])", re.I)


_COMPANY_STOP = {"m/s", "ms", "pvt", "private", "ltd", "limited", "llp", "jv", "the", "and", "india", "infra",
                 "infrastructure", "infrastructures", "projects", "project", "construction", "constructions",
                 "engineering", "company", "co", "consortium", "of", "&"}


def _company_tokens(s: str | None) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9]+", (s or "").lower()) if w not in _COMPANY_STOP and len(w) >= 3}


def _compatible_states(a: str | None, b: list[str]) -> bool | None:
    if not a or not b:
        return None
    jk = {"Jammu and Kashmir", "Ladakh"}  # records from before Aug-2019 put Ladakh in J&K
    return a in b or (a in jk and bool(jk & set(b)))


@dataclass
class Rec:
    registry_id: str
    public_id: str
    name: str
    text: str
    nh: set[str]
    states: list[str]
    length_km: float | None
    cost_cr: float | None
    contractor: str | None
    ranges: list[tuple[float, float]]
    ends: list[str]
    end_res: list
    study: bool


@dataclass
class Match:
    registry_id: str | None
    entity_id: str | None
    status: str  # accepted | part | weak | unlinked
    score: float
    reasons: list[str] = field(default_factory=list)
    unlinked_reason: str | None = None


def build_records(conn) -> list[Rec]:
    out = []
    for r in conn.execute(select(db.registry_projects).where(db.registry_projects.c.agency == "NHIDCL",
                                                             db.registry_projects.c.layer != REGISTER_LAYER,
                                                             db.registry_projects.c.present.is_(True))).mappings():
        attrs = db.loads(r["attrs"], {}) or {}
        full = " ".join(filter(None, [attrs.get("name"), attrs.get("chainage"), r["description"]]))
        name = r["name"] or ""
        ends = [e for e in endpoints(name) if e.lower() not in _STATE_WORDS
                and not all(w.lower() in _STATE_WORDS for w in e.split())]
        out.append(Rec(r["id"], r["public_id"], name, f"{name} {full}", nh_set(r["nh"]) | nh_set(r["nh_old"])
                       | nh_in_text(f"{name} {full}"), db.loads(r["states"], []) or [], r["length_km"], r["cost_cr"],
                       r["contractor"], km_ranges(f"{name} {attrs.get('chainage') or ''}"), ends,
                       [_end_re(e) for e in ends],
                       bool(_STUDY.search(f"{name} {attrs.get('name') or ''}")) and not r["contractor"]))
    return out


def _nh_of_row(nh_raw: str, name: str) -> set[str]:
    out = set()
    for part in re.split(r"[/,&]", nh_raw or ""):
        out |= nh_set(part)
    return out | nh_in_text(name)


def score(row: dict, rec: Rec) -> tuple[float, list[str], bool]:
    """(score, reasons, same_stretch). same_stretch: the row is this record's project, not a smaller work on it."""
    s, why = 0.0, []
    st = _compatible_states(row.get("state"), rec.states)
    if st is False:
        return 0.0, ["state differs"], False
    if st:
        s += 0.10
        why.append(f"state {row['state']}")
    name = row.get("name") or ""
    nh = _nh_of_row(row.get("nh_raw") or "", name)
    nh_hit = bool(nh and rec.nh and nh & rec.nh)
    if nh_hit:
        s += 0.25
        why.append("NH-" + "/".join(sorted(nh & rec.nh)))
    hits = [e for e, rx in zip(rec.ends, rec.end_res) if rx.search(name)]
    if len(hits) >= 2 or (hits and len(rec.ends) == 1):
        s += 0.40 if len(hits) >= 2 else 0.30
        why.append("places: " + ", ".join(hits[:3]))
    elif hits:
        s += 0.15
        why.append("place: " + hits[0])
    rr = km_ranges(name)
    if rec.ranges and rr and (nh_hit or hits):
        ov = max(_overlap(a, b) for a in rec.ranges for b in rr)
        if ov >= 0.5:
            s += 0.25
            why.append(f"km overlap {ov:.0%}")
        elif ov == 0.0 and nh_hit:
            s -= 0.25
            why.append("km ranges do not overlap")
    ln, rl = row.get("length_km"), rec.length_km
    ratio = (ln / rl) if ln and rl else None
    if ratio and 0.9 <= ratio <= 1.1:
        s += 0.15
        why.append(f"length {ln:g} km")
    elif ratio and 0.75 <= ratio <= 1.33:
        s += 0.05
    cost_hit = False
    if rec.cost_cr and rec.cost_cr > 0:
        for lab, v in (("TPC", row.get("tpc_cr")), ("awarded", row.get("awarded_cr"))):
            if v and abs(v - rec.cost_cr) <= 0.03 * rec.cost_cr:
                s += 0.30
                why.append(f"{lab} {v:g} cr ~ {rec.cost_cr:g} cr")
                cost_hit = True
                break
            if v and abs(v - rec.cost_cr) <= 0.10 * rec.cost_cr:
                s += 0.10
                why.append(f"{lab} {v:g} cr ~ {rec.cost_cr:g} cr (10 %)")
                cost_hit = True
                break
    ct = _company_tokens(rec.contractor) & _company_tokens(row.get("contractor"))
    if ct:
        s += 0.20
        why.append("contractor " + ", ".join(sorted(ct)[:2]))
    identity = bool(hits) or any(w.startswith("km overlap") for w in why)
    same = identity and not rec.study and (cost_hit or (ratio is not None and 0.6 <= ratio <= 1.6) or
                                           (ratio is None and bool(hits)))
    if not identity:
        s = min(s, ACCEPT - 0.01)  # NH, state, length and cost alone never make a match
    return round(max(0.0, s), 3), why, same


ACCEPT, WEAK, MARGIN = 0.60, 0.40, 0.15


def match_row(row: dict, recs: list[Rec], by_native: dict[str, Rec] | None = None) -> Match:
    pm = row.get("pmis_id")
    if pm and by_native and pm in by_native:  # NHIDCL's own project id = the record's bpid: identity, no scoring
        rec = by_native[pm]
        return Match(rec.registry_id, rec.public_id, "accepted", 1.0, [f"PMIS id {pm} = record bpid"])
    scored = []
    for rec in recs:
        sc, why, same = score(row, rec)
        if sc > 0:
            scored.append((sc, rec, why, same))
    if not scored:
        return Match(None, None, "unlinked", 0.0, [], "no NHIDCL record in that state shares its NH or place names")
    scored.sort(key=lambda x: (-x[0], x[1].registry_id))
    best, rec, why, same = scored[0]
    runner = scored[1][0] if len(scored) > 1 else 0.0
    if best >= ACCEPT and best - runner >= MARGIN - 1e-9:
        if same:
            return Match(rec.registry_id, rec.public_id, "accepted", best, why)
        reason = ("the record is a DPR / consultancy study" if rec.study else
                  "a smaller work on the record's stretch (length / cost differ)")
        return Match(rec.registry_id, rec.public_id, "part", best, why, reason)
    if best >= WEAK and best - runner >= MARGIN - 1e-9:
        return Match(rec.registry_id, rec.public_id, "weak", best, why, "weak match; not published")
    if best >= WEAK:
        tie = ", ".join(f"{r.public_id} ({s:.2f})" for s, r, _, _ in scored[:3])
        return Match(None, None, "unlinked", best, why, "ambiguous: " + tie)
    return Match(None, None, "unlinked", best, why, f"best candidate {rec.public_id} scored only {best:.2f}")


# ---------------------------------------------------------------------------
# crawl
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


def ingest_pdf(eng, cl: PoliteClient, url: str, content: bytes, *, last_modified: str | None = None,
               as_on_hint: str | None = None, log=print) -> dict:
    """Parse one report PDF, store the cleaned table (raw store + nhidcl_reports / nhidcl_rows). Idempotent by sha."""
    sha = hashlib.sha256(content).hexdigest()
    cells, meta = extract_tables(content)
    cells, _ = withhold_names(cells)  # before the raw-store copy, the report text and the rows
    order = date_order(cells)
    rows = normalise(cells, order)
    as_on = meta.get("as_on") or as_on_hint
    clean_doc = {"source": SOURCE, "url": url, "pdf_sha256": sha, "as_on": as_on, "title": meta.get("title"),
                 "columns": KEYS, "date_order": order, "rows": cells,
                 "note": "cleaned table: e-mail column dropped, phone numbers / e-mails removed; PDF not stored"}
    blob = json.dumps(clean_doc, ensure_ascii=False, sort_keys=True).encode()
    f = cl.store_content(url, blob, content_type="application/json", ext="json", compress=True, engine=eng)
    now = db.now_iso()
    stats = {"rows": len(rows), "stages": dict(Counter(r["stage_raw"] for r in rows)),
             "contractor_withheld": sum(r["contractor_withheld"] for r in rows), "date_order": order}
    rep = {"id": sha, "url": url, "as_on": as_on, "title": meta.get("title"), "pdf_sha256": sha,
           "pdf_bytes": len(content), "last_modified": last_modified, "pages": meta.get("pages"), "date_order": order,
           "rows": len(rows), "raw_path": f.path, "fetch_id": f.id, "text": table_text(cells),
           "stats": db.dumps(stats), "first_seen_at": now, "last_checked_at": now}
    with eng.begin() as conn:
        db.upsert(conn, nhidcl_reports, rep, ["id"], [k for k in rep if k not in ("id", "first_seen_at")])
        conn.execute(nhidcl_rows.delete().where(nhidcl_rows.c.report_id == sha))
        for r in rows:
            conn.execute(nhidcl_rows.insert().values(id=S.sid(sha, r["upn"], r["sl"]), report_id=sha, as_on=as_on,
                                                     updated_at=now, **r))
    log(f"[nhidcl] {url.rsplit('/', 1)[-1]}: {len(rows)} rows, as on {as_on}, dates {order}")
    return {"report": sha, "rows": len(rows), "as_on": as_on, "date_order": order}


def rescrub_stored(eng, log=print) -> dict:
    """Re-apply `withhold_names` to every stored cleaned table (after the names rule changes; no network): the
    raw-store copy is rewritten under its new hash (old file deleted), and the report's text and its rows' name /
    note / quote are rebuilt from the cleaned cells. Links and published events are not touched."""
    import gzip

    from .. import config as cfg
    ensure_tables(eng)
    st = {"reports": 0, "rewritten": 0, "names_withheld": 0, "rows_changed": 0}
    with eng.connect() as conn:
        reps = [dict(r._mapping) for r in conn.execute(select(nhidcl_reports))]
    for rep in reps:
        path = cfg.REPO_ROOT / (rep.get("raw_path") or "")
        if not rep.get("raw_path") or not path.exists():
            continue
        st["reports"] += 1
        raw = path.read_bytes()
        data = gzip.decompress(raw) if path.name.endswith(".gz") else raw
        doc = json.loads(data)
        cells, n = withhold_names(doc.get("rows") or [])
        st["names_withheld"] += n
        rows = normalise(cells, doc.get("date_order") or rep.get("date_order") or date_order(cells))
        with eng.begin() as conn:
            if cells != doc.get("rows"):
                doc["rows"] = cells
                blob = json.dumps(doc, ensure_ascii=False, sort_keys=True).encode()
                sha = hashlib.sha256(blob).hexdigest()
                new_path = path.with_name(f"{sha}.json.gz")
                new_path.write_bytes(gzip.compress(blob, mtime=0))
                rel = str(new_path.relative_to(cfg.REPO_ROOT))
                conn.execute(db.fetches.update().where(db.fetches.c.path == rep["raw_path"]).values(
                    sha256=sha, bytes=len(blob), path=rel))
                conn.execute(nhidcl_reports.update().where(nhidcl_reports.c.id == rep["id"]).values(raw_path=rel))
                if new_path != path:
                    path.unlink()
                st["rewritten"] += 1
            conn.execute(nhidcl_reports.update().where(nhidcl_reports.c.id == rep["id"]).values(text=table_text(cells)))
            for r in rows:
                st["rows_changed"] += conn.execute(nhidcl_rows.update().where(
                    nhidcl_rows.c.id == S.sid(rep["id"], r["upn"], r["sl"]),
                    (nhidcl_rows.c.quote != r["quote"]) | (nhidcl_rows.c.name != r["name"])).values(
                    quote=r["quote"], name=r["name"], note=r["note"], contractor=r["contractor"],
                    contractor_withheld=r["contractor_withheld"])).rowcount
    log(f"[nhidcl] re-cleaned stored tables: {st}")
    return st


def crawl(eng, *, force: bool = False, extra_urls: list[str] | None = None, run_id: str | None = None,
          log=print) -> dict:
    """The status page (at most weekly) -> new / stale report PDFs -> cleaned tables -> link + publish."""
    ensure_tables(eng)
    st: Counter = Counter()
    res: dict = {"status": "works"}
    with eng.connect() as conn:
        known = {r.url: dict(r._mapping) for r in conn.execute(select(nhidcl_reports))}
    last = max((k["last_checked_at"] or "" for k in known.values()), default=None)
    cl = client(eng, run_id)
    try:
        links: list[dict] = []
        age = _age_days(last)
        if force or extra_urls or age is None or age >= REFRESH_DAYS:
            try:
                page = cl.get(PAGE)
                links = report_links(page.text)
                st["page_read"] += 1
            except (FetchError, Blocked, RobotsDisallowed) as exc:
                log(f"[nhidcl] status page failed: {exc}")
                res = {"status": "unreachable", "error": str(exc)[:300]}
        else:
            st["page_fresh"] += 1
        for u in extra_urls or []:
            if u not in {l["url"] for l in links}:
                links.append({"url": u, "as_on": (report_links(f'href="{u}"', u) or [{}])[0].get("as_on")})
        res["links"] = [l["url"] for l in links]
        for l in links:
            k = known.get(l["url"])
            if k and not force:  # a new edition gets a new URL; a known URL is only marked as seen
                with eng.begin() as conn:
                    conn.execute(nhidcl_reports.update().where(nhidcl_reports.c.url == l["url"]).values(
                        last_checked_at=db.now_iso()))
                st["pdf_known"] += 1
                continue
            try:
                f = cl.get(l["url"])
            except (FetchError, Blocked, RobotsDisallowed) as exc:
                log(f"[nhidcl] {l['url']}: {exc}")
                st["pdf_failed"] += 1
                continue
            if not f.content.startswith(b"%PDF"):
                st["pdf_not_pdf"] += 1
                continue
            ingest_pdf(eng, cl, l["url"], f.content, last_modified=(f.headers or {}).get("last-modified"),
                       as_on_hint=l.get("as_on"), log=log)
            st["pdf_parsed"] += 1
        res["requests"] = cl.request_count
    finally:
        cl.close()
    res.update(dict(st))
    res.update(link_and_publish(eng, log=log))
    return res


# ---------------------------------------------------------------------------
# link, publish, overlay
# ---------------------------------------------------------------------------

def latest_report(conn) -> dict | None:
    r = conn.execute(select(nhidcl_reports).order_by(nhidcl_reports.c.as_on.desc(),
                                                     nhidcl_reports.c.first_seen_at.desc()).limit(1)).mappings().first()
    return dict(r) if r else None


def link_rows(eng, log=print) -> dict:
    """Link every stored row: PMIS id = a GeoServer record's bpid; the UPN of a register-only record
    (nhidcl_records); the scored 1:1 match against the GeoServer records; else a strict cross-agency match (the row is
    an existing MoRTH / NHAI record's project: `merged`, linked to that record instead of getting its own)."""
    from . import nhidcl_records as NR

    with eng.connect() as conn:
        recs = build_records(conn)
        rows = [dict(r) for r in conn.execute(select(nhidcl_rows)).mappings()]
        own = NR.own_by_upn(conn)
        xrecs = NR.cross_records(conn)
    by_native = {r.registry_id.split(":", 1)[1]: r for r in recs}
    pmis_of = {r["upn"]: r["pmis_id"] for r in rows if r.get("upn") and r.get("pmis_id")}  # carried by UPN
    claimed = {pmis_of[u] for u in pmis_of if pmis_of[u] in by_native}
    fuzzy_recs = [x for x in recs if x.registry_id.split(":", 1)[1] not in claimed]  # an id-matched record is taken
    st = Counter()
    cache: dict[tuple, Match] = {}
    with eng.begin() as conn:
        for r in rows:
            r = {**r, "pmis_id": r.get("pmis_id") or pmis_of.get(r.get("upn"))}
            key = (r["upn"], r["pmis_id"], r["name"], r["state"], r["length_km"], r["tpc_cr"], r["awarded_cr"])
            m = cache.get(key)
            if m is None and r.get("upn") in own and not (r["pmis_id"] and r["pmis_id"] in by_native):
                o = own[r["upn"]]
                m = Match(o["registry_id"], o["public_id"], "accepted", 1.0, [f"UPN {r['upn']} = the register record's key"])
            if m is None:
                m = match_row(r, fuzzy_recs, by_native)
                if m.status in ("unlinked", "weak"):
                    x, _ = NR.cross_match(r, xrecs)
                    if x:
                        m = Match(x["registry_id"], x["public_id"], "accepted", x["score"],
                                  [f"merged: the same project as {x['public_id']}"] + x["reasons"])
                        st["merged"] += 1
            cache[key] = m
            st[m.status] += 1
            conn.execute(nhidcl_rows.update().where(nhidcl_rows.c.id == r["id"]).values(
                registry_id=m.registry_id, entity_id=m.entity_id, match=m.status, score=m.score,
                reasons=db.dumps(m.reasons), unlinked_reason=m.unlinked_reason, updated_at=db.now_iso()))
    return dict(st)


_RANK = {"under_construction": 0, "awarded_not_started": 1, "open_to_traffic": 2, "completed": 2,
         "approved_not_awarded": 3, "terminated": 4, "not_published": 5}


def current_rows(rows: list[dict]) -> dict[str, dict]:
    """registry id -> the row that describes the record today: a live contract before a terminated one, then the
    latest award (a balance-work re-award after the terminated original)."""
    by: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r.get("match") == "accepted" and r.get("registry_id"):
            by[r["registry_id"]].append(r)
    out = {}
    for rid, rs in by.items():
        live = [r for r in rs if r["status_key"] != "terminated"]
        pool = live or rs
        best = max(pool, key=lambda r: (r.get("award_date") or "", -_RANK.get(r["status_key"], 9), -r["sl"]))
        # several live contracts on one record (packages of one stretch): one row cannot speak for the record
        out[rid] = {**best, "_packages": len(live), "_statuses": sorted({r["status_key"] for r in live}),
                    "_upns": [r["upn"] for r in live]} if len(live) > 1 else best
    return out


def _mode_basis(name: str) -> str:
    return "bid_project_cost" if re.search(r"\b(?:HAM|hybrid\s+annuity|BOT|DBFOT|annuity|toll)\b", name or "", re.I) \
        else "epc_contract"


def _printed(iso: str | None, order: str) -> list[str]:
    """How a date is printed in the table (to check it occurs in the quote)."""
    if not iso:
        return []
    y, m, d = iso.split("-")
    md = f"{int(m)}/{int(d)}/{y}" if order == "MDY" else f"{int(d)}/{int(m)}/{y}"
    return [md, f"{d}-{m}-{y}", f"{d}/{m}/{y}", f"{m}/{d}/{y}"]


def _qnorm(s: str) -> str:
    return " ".join((s or "").split()).lower()


def build_publication(rows: list[dict], report: dict, history: dict[str, list[dict]] | None = None) -> tuple[list, list]:
    """Events and cost figures for the accepted 1:1 rows of one report (+ changes against earlier editions)."""
    text = _qnorm(report.get("text") or "")
    order = report.get("date_order") or "?"
    as_on = report.get("as_on")
    url = report["url"]
    publisher = f"{PUBLISHER} (as on {as_on})" if as_on else PUBLISHER
    now = db.now_iso()
    events, costs = [], []
    for r in rows:
        if r.get("match") != "accepted" or not r.get("entity_id"):
            continue
        quote = r["quote"] or ""
        qv = bool(quote) and _qnorm(quote) in text
        if not qv:
            continue
        data = {"upn": r["upn"], "sl": r["sl"], "stage": r["stage_raw"], "status_key": r["status_key"],
                "length_km": r["length_km"], "constructed_km": r["constructed_km"], "tpc_cr": r["tpc_cr"],
                "awarded_cr": r["awarded_cr"], "physical_pct": r["physical_pct"], "financial_pct": r["financial_pct"],
                "scheduled_completion": r["scheduled_completion"], "likely_completion": r["likely_completion"],
                "contractor": r["contractor"], "status_as_on": as_on, "doc_title": publisher, "doc_date": as_on,
                "link_score": r["score"], "link_reasons": db.loads(r.get("reasons"), []) or [], "note": r["note"]}

        def ev(etype, d, kind, basis, extra=None):
            dv = basis == "document_date" or any(p in quote for p in _printed(d, order))
            events.append({
                "id": S.sid(SOURCE, r["entity_id"], etype, kind, d, r["upn"]), "entity_id": r["entity_id"],
                "entity_kind": "project", "event_type": etype, "stage": S.stage_of(etype), "event_date": d,
                "date_kind": kind, "date_basis": basis, "scope": "whole", "section": None,
                "title": _title(etype, kind), "quote": quote[:1200], "quote_verified": qv, "date_verified": dv,
                "source": SOURCE, "source_url": url, "doc_id": report["id"], "publisher": publisher,
                "confidence": CONFIDENT, "extractor": SOURCE, "curated": False,
                "data": db.dumps({**data, **(extra or {})}), "first_seen_at": now, "updated_at": now})

        if r.get("sanction_date"):
            ev("sanction", r["sanction_date"], "actual", "stated")
        if r["award_date"]:
            ev("award", r["award_date"], "actual", "stated")
        if r["appointed_date"]:
            ev("appointed_date", r["appointed_date"], "actual", "stated")
        if r["actual_completion"]:
            ev("completion", r["actual_completion"], "actual", "stated")
        if r["likely_completion"] and r["status_key"] in ("under_construction", "awarded_not_started"):
            ev("completion", r["likely_completion"], "planned", "stated", {"which": "likely_completion"})
        if r["status_key"] == "terminated" and as_on and re.search(r"terminated|foreclosed", r["stage_raw"], re.I):
            ev("termination", as_on, "reported", "document_date")
        if r["status_key"] == "under_construction" and as_on:
            ev("status_under_construction", as_on, "reported", "document_date")
        for prev in (history or {}).get(r["upn"], []):
            if prev.get("likely_completion") and r["likely_completion"] and prev["likely_completion"] != r["likely_completion"]:
                delta = (date.fromisoformat(r["likely_completion"]) - date.fromisoformat(prev["likely_completion"])).days
                ev("completion", r["likely_completion"], "planned", "stated",
                   {"which": "likely_completion", "previous": prev["likely_completion"], "previous_as_on": prev["as_on"],
                    "delta_days": delta})
            if prev.get("tpc_cr") and r["tpc_cr"] and abs(prev["tpc_cr"] - r["tpc_cr"]) >= 0.005 * prev["tpc_cr"] and as_on:
                ev("cost_revision", as_on, "reported", "document_date",
                   {"previous_tpc_cr": prev["tpc_cr"], "previous_as_on": prev["as_on"],
                    "pct": round(100 * (r["tpc_cr"] - prev["tpc_cr"]) / prev["tpc_cr"], 2)})
        for kind, v, basis, lab in (("sanctioned", r["tpc_cr"], "total_project_cost", "TPC (in Crore)"),
                                    ("awarded_bid", r["awarded_cr"], _mode_basis(r["name"]), "Awarded Cost (in Cr.)")):
            if not v or v <= 0:
                continue
            amt = int(round(v * 1e7))
            costs.append({"id": S.sid(SOURCE + "-cost", r["entity_id"], kind, amt, as_on), "entity_id": r["entity_id"],
                          "entity_kind": "project", "item_type": "document", "item_id": report["id"],
                          "cost_kind": kind, "amount_inr": amt, "basis": basis, "as_of_date": as_on, "incl_gst": None,
                          "scope_km": r["length_km"], "scope_note": None, "raw_text": f"{v:g} ({lab})",
                          "source": SOURCE, "source_url": url, "evidence": quote[:800], "quote_verified": qv,
                          "confidence": CONFIDENT, "extractor": SOURCE,
                          "data": db.dumps({"publisher": publisher, "upn": r["upn"], "contractor": r["contractor"],
                                            "status_as_on": as_on}), "created_at": now})
    return events, costs


def sanction_events(eng, pub_rows: list[dict], latest: dict) -> list[dict]:
    """The "Date of Sanction" column is printed only up to the Feb-2026 edition: one `sanction` event per published
    record from the newest edition that prints it for the UPN, quoting that edition's own row (its URL, its text)."""
    if any(r.get("sanction_date") for r in pub_rows):
        return []  # the latest edition prints the column: build_publication has them
    target = {r["upn"]: r for r in pub_rows if r.get("upn") and r.get("entity_id")}
    with eng.connect() as conn:
        reports = {r["id"]: dict(r) for r in conn.execute(select(nhidcl_reports)).mappings()}
        older = [dict(r) for r in conn.execute(select(nhidcl_rows).where(
            nhidcl_rows.c.report_id != latest["id"], nhidcl_rows.c.sanction_date.is_not(None))).mappings()]
    best: dict[str, dict] = {}
    for o in older:
        if o["upn"] in target and (o["upn"] not in best or (o["as_on"] or "") > (best[o["upn"]]["as_on"] or "")):
            best[o["upn"]] = o
    out, now = [], db.now_iso()
    for upn, o in best.items():
        rep = reports.get(o["report_id"])
        quote = o["quote"] or ""
        if not rep or not quote or _qnorm(quote) not in _qnorm(rep.get("text") or ""):
            continue
        cur = target[upn]
        publisher = f"{PUBLISHER} (as on {rep['as_on']})" if rep.get("as_on") else PUBLISHER
        d = o["sanction_date"]
        out.append({
            "id": S.sid(SOURCE, cur["entity_id"], "sanction", "actual", d, upn), "entity_id": cur["entity_id"],
            "entity_kind": "project", "event_type": "sanction", "stage": S.stage_of("sanction"), "event_date": d,
            "date_kind": "actual", "date_basis": "stated", "scope": "whole", "section": None,
            "title": _title("sanction", "actual"), "quote": quote[:1200], "quote_verified": True,
            "date_verified": any(p in quote for p in _printed(d, rep.get("date_order") or "?")),
            "source": SOURCE, "source_url": rep["url"], "doc_id": rep["id"], "publisher": publisher,
            "confidence": CONFIDENT, "extractor": SOURCE, "curated": False,
            "data": db.dumps({"upn": upn, "sl": o["sl"], "status_as_on": rep.get("as_on"), "doc_title": publisher,
                              "doc_date": rep.get("as_on"), "link_score": cur.get("score")}),
            "first_seen_at": now, "updated_at": now})
    return out


def _title(etype: str, kind: str) -> str:
    try:
        from ..enrich_extract import event_title
        return event_title(etype, kind)
    except Exception:  # noqa: BLE001 - titles are another module's; never fail publishing on them
        return etype.replace("_", " ")


def link_and_publish(eng, log=print) -> dict:
    from . import nhidcl_records as NR

    ensure_tables(eng)
    linked = link_rows(eng, log=log)
    records = NR.materialise(eng, log=log)  # rows without a record of ours -> register-only records
    if records.get("created") or records.get("relisted") or records.get("delisted"):
        linked = link_rows(eng, log=log)  # the new records' rows are now `accepted` (UPN = the record's key)
    with eng.connect() as conn:
        rep = latest_report(conn)
        if not rep:
            return {"linked": linked, "published_events": 0, "published_costs": 0}
        rows = [dict(r) for r in conn.execute(select(nhidcl_rows).where(nhidcl_rows.c.report_id == rep["id"])).mappings()]
        older = [dict(r) for r in conn.execute(select(nhidcl_rows).where(nhidcl_rows.c.report_id != rep["id"],
                                                                        nhidcl_rows.c.as_on < (rep["as_on"] or "")))
                 .mappings()]
    hist: dict[str, list[dict]] = defaultdict(list)
    for o in sorted(older, key=lambda o: o["as_on"] or "", reverse=True):
        if o["upn"] and not hist[o["upn"]]:
            hist[o["upn"]].append(o)  # the edition just before the latest
    cur = current_rows(rows)
    pub_rows = [r for r in rows if r.get("match") == "accepted" and cur.get(r["registry_id"], {}).get("id") == r["id"]
                or (r.get("match") == "accepted" and r["status_key"] == "terminated")]
    events, costs = build_publication(pub_rows, rep, hist)
    events += sanction_events(eng, pub_rows, rep)
    pub = S.publish(eng, SOURCE, events, costs)
    st = Counter(r["match"] for r in rows)
    out = {"linked_all_editions": linked, "register_only_records": records, "latest": rep["as_on"],
           "latest_rows": len(rows),
           "latest_by_match": dict(st), "records_with_status": len(cur),
           **{f"published_{k}": v for k, v in pub.items()}}
    log(f"[nhidcl] {out}")
    return out


OVERLAY_FIELDS = ("status_raw", "status_key", "loa_date", "appointed_date", "scheduled_completion_date",
                  "physical_pct", "financial_pct", "cost_cr", "cost_inr", "cost_basis", "contractor",
                  "source_updated_at")


def overlay_values(r: dict, report: dict) -> dict:
    if r.get("_packages", 1) > 1:  # several live contracts: the status only, and only when they agree
        if len(r["_statuses"]) != 1:
            return {}
        return {"status_raw": f"{r['_packages']} contracts: {r['stage_raw']}", "status_key": r["_statuses"][0],
                "source_updated_at": report.get("as_on")}
    vals = {"status_raw": r["stage_raw"], "status_key": r["status_key"], "loa_date": r["award_date"],
            "appointed_date": r["appointed_date"], "scheduled_completion_date": r["scheduled_completion"],
            "physical_pct": r["physical_pct"], "financial_pct": r["financial_pct"],
            "source_updated_at": report.get("as_on")}
    if r["tpc_cr"]:
        vals.update(cost_cr=r["tpc_cr"], cost_inr=int(round(r["tpc_cr"] * 1e7)), cost_basis="total_project_cost")
    if r["contractor"]:
        vals["contractor"] = r["contractor"]
    return {k: v for k, v in vals.items() if v is not None}


def apply_overlay(conn, rows: list[dict]) -> int:
    """registry.load_rows hook: NHIDCL records with an accepted match in the newest report take its status, dates,
    progress, TPC and contractor (when the report is newer than the record). Returns how many rows changed."""
    if not any(r.get("agency") in ("NHIDCL", "MoRTH") for r in rows):
        return 0
    if "nhidcl_reports" not in set(inspect(conn).get_table_names()):
        return 0
    rep = latest_report(conn)
    if not rep:
        return 0
    cur = current_rows([dict(x) for x in conn.execute(select(nhidcl_rows).where(
        nhidcl_rows.c.report_id == rep["id"], nhidcl_rows.c.match == "accepted")).mappings()])
    from ..rejected_links import current as rejected  # rows a person found to be another work (config/rejected_links.toml)
    rj = rejected()
    n = 0
    for r in rows:
        x = cur.get(r.get("id"))
        if not x or r.get("agency") not in ("NHIDCL", "MoRTH"):  # MoRTH: a row merged into its record (link_rows)
            continue
        if rj and rj.nhidcl_row(r.get("public_id"), x, rep.get("url")):
            continue
        if r.get("layer") == REGISTER_LAYER:  # a register-only record: the stored row is the report's row already
            r["status_source"] = {"source": SOURCE, "label": PUBLISHER, "url": rep["url"], "as_on": rep.get("as_on"),
                                  "upn": x["upn"], "sl": x["sl"], "quote": x["quote"], "replaced": {}}
            n += 1
            continue
        if (r.get("source_updated_at") or "")[:10] >= (rep.get("as_on") or ""):
            continue  # the record itself is newer
        vals = overlay_values(x, rep)
        if not vals:
            continue
        r["status_source"] = {"source": SOURCE, "label": PUBLISHER, "url": rep["url"], "as_on": rep.get("as_on"),
                              "upn": x["upn"], "sl": x["sl"], "quote": x["quote"],
                              **({"contracts": x["_upns"]} if x.get("_packages", 1) > 1 else {}),
                              "replaced": {k: r.get(k) for k in vals if r.get(k) != vals[k]}}
        r.update(vals)
        n += 1
    return n


# ---------------------------------------------------------------------------
# status / report
# ---------------------------------------------------------------------------

def summary(eng) -> dict:
    ensure_tables(eng)
    with eng.connect() as conn:
        rep = latest_report(conn)
        if not rep:
            return {"reports": 0}
        rows = [dict(r) for r in conn.execute(select(nhidcl_rows).where(nhidcl_rows.c.report_id == rep["id"])).mappings()]
        reg = [dict(r._mapping) for r in conn.execute(select(db.registry_projects.c.id, db.registry_projects.c.status_key)
                                                       .where(db.registry_projects.c.agency == "NHIDCL",
                                                              db.registry_projects.c.layer != REGISTER_LAYER,
                                                              db.registry_projects.c.present.is_(True)))]
        from . import nhidcl_records as NR
        extra = NR.summary(conn)
        n_reports = conn.execute(select(nhidcl_reports.c.id)).all()
    cur = {k: v for k, v in current_rows(rows).items() if overlay_values(v, rep).get("status_key")}
    moved = Counter(cur[r["id"]]["status_key"] if cur[r["id"]].get("_packages", 1) == 1 else cur[r["id"]]["_statuses"][0]
                    for r in reg if r["id"] in cur and r["status_key"] == "not_published")
    return {"reports": len(n_reports), "latest": rep["as_on"], "url": rep["url"], "rows": len(rows),
            "by_match": dict(Counter(r["match"] for r in rows)), "by_stage": dict(Counter(r["stage_raw"] for r in rows)),
            "registry_records": len(reg), "records_matched": len(cur),
            "records_no_status_before": sum(r["status_key"] == "not_published" for r in reg),
            "records_moved_to_status": sum(moved.values()), "moved_by_status": dict(moved),
            "rows_without_record": sum(r["match"] in ("unlinked", "weak") for r in rows),
            "contractor_withheld": sum(bool(r["contractor_withheld"]) for r in rows),
            "merged_into_other_agency": sorted({r["entity_id"] for r in rows if r["match"] == "accepted"
                                                and not (r["entity_id"] or "").startswith("nhidcl-")}), **extra}
