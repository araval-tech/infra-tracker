"""Data-gap audit (`tracker audit run`): find stale, unreadable or never-matched sources across every project.

Why: citizens found data bugs by browsing (a package open for six months still "being built", re-awards nobody picked
up, a 701 km expressway with no packages, corridors missing whole states, missing tenders). In each case one of our
sources was stale, unreadable or never matched, and nothing flagged it. This module flags that class of problem for
every project, every day, without fixing anything.

Read-only: the database is opened with SQLite's `mode=ro` (no migrations, no writes); configs and the citizen geo files
(app/public/data/geo/places.geojson, states.geojson) are only read. Nothing is fetched. It writes two files:

    data/audit/<YYYY-MM-DD>.json   every finding: check id, rule, entity id, name, severity, evidence (numbers and the
                                   source URLs already in the DB), a suggested next step; plus summary tables
    data/audit/<YYYY-MM-DD>.md     counts per check, headline numbers, source health, top 50 by severity

Checks (each `check_<id>(d: AuditData) -> list[Finding]`; the docstring of each states its rule):

    corridor_completeness   stated length vs packages, chainage holes, package-number gaps, states with no packages,
                            same-NH packages left out, corridors with 0-2 packages but > 100 km
    big_no_packages         state expressways / corridors over ~100 km with no packages
    status_freshness        "being built" while a source says it opened; >= 95 % done and > 6 months overdue (the
                            status the page shows, NHIDCL's register included; pages that already lead with a firm
                            opening or completion left out and listed under "skipped")
    award_vs_datalake       award lists / exchange filings show a re-award, a newer LoA, a termination or another
                            contractor than the Data Lake
    award_list_unmatched    works in NHAI's newest award / under-implementation lists that match no package of ours
    terminated_no_retender  terminated / balance-work packages with no later tender or award in the DB
    tender_coverage         packages with no linked tender; portal / org / corporation tender counts below the listing
    geometry                projects with no line drawn (per project, and by agency and state)
    source_health           last successful fetch, fetches and new rows in 30 days, failures, blocked sources
    nh_coverage             official MoRTH NH list (config/nh_list.toml) vs the NH numbers and km in our records
    held_doc_newer_than_status  rail / metro: the status shown is dated before a held official document that names the
                            project and says something was completed / commissioned / opened (a rule read nothing)
    rail_late_basis         rail: the target a page is late against is impossible (before approval, or a report date
                            set aside) or is not the newest official target (two bases in one late count)
    rail_duplicates         rail: two pages for one work (same places, kind and length)
    metro_open_km           a city's metro running length (the sum of its lines' open km) against the newest official
                            city-wise operational length we hold (MoHUA's answers to Parliament), openings since counted;
                            running lines with no length and no open figure at all
    tender_status           tenders on agencies' own sites stored live after closing; stale portals shown as up
    official_totals         national highway works being built per state against Parliament's count (Lok Sabha)
    builder_value           a joint venture's contract value added in full to more than one partner

Severity is 0-100: roughly 80+ = the site shows something a source in our own DB contradicts; 50-79 = a likely gap
in what we hold; below 50 = coverage information. Several rules hitting one entity in one check are merged into one
finding (highest severity + 5 per extra rule). Items config/rejected_links.toml takes off a project are not read.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import tomllib
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable

from . import config, rejected_links
from . import road_milestones as RM

DL_URL = "https://datalakeg.nhai.gov.in/nhai/MISC/DataLakeGISDashboard"
AUDIT_DIR = config.DATA_DIR / "audit"
GEO_DIR = config.CITIZEN_OUT / "geo"
CONFIG_DIR = config.REPO_ROOT / "config"
DOCS_DIR = config.REPO_ROOT / "docs" / "research"

ROAD_AGENCIES = ("NHAI", "MoRTH", "NHIDCL")
NOT_OPEN = ("under_construction", "awarded_not_started", "approved_not_awarded", "approved_not_started", "sanctioned",
            "not_confirmed", "not_published", "terminated")
OPEN_EVENT_TYPES = ("opened", "opened_trial", "inauguration", "completion")
OFFICIAL_SOURCES = ("pib", "sansad", "curated", "sx_agency", "sx_dipr", "exchange_filing", "nhai_awards", "tender", "nhidcl_status",
                    "corp", "official", "datagov", "mospi_flash")
TOP_N = 50
SKIP_WHY = {"status_freshness": "records whose page already leads with a firm opening or completion (curated, or an "
                                "official source at story confidence: road_milestones.opening_shown)",
            "rejected_links": "projects with stored items taken off them by config/rejected_links.toml (not read)"}


# ---------------------------------------------------------------------------
# model
# ---------------------------------------------------------------------------

@dataclass
class Finding:
    check: str
    rule: str
    entity_id: str
    entity_kind: str
    name: str
    severity: int
    summary: str
    evidence: dict
    next_step: str
    rules: list[str] = field(default_factory=list)

    def __post_init__(self):
        self.severity = int(round(max(0, min(100, self.severity))))

    def as_dict(self) -> dict:
        d = asdict(self)
        d["rules"] = self.rules or [self.rule]
        return d


@dataclass
class AuditData:
    today: date
    registry: dict[str, dict] = field(default_factory=dict)        # registry id -> row (present only)
    versions: dict[str, list[dict]] = field(default_factory=dict)  # registry id -> change versions
    corridors: dict[str, dict] = field(default_factory=dict)       # corridor id -> row + "members"
    approx_routes: dict[str, dict] = field(default_factory=dict)   # registry id -> corridor_routes row
    events: list[dict] = field(default_factory=list)               # enrich_events
    award_items: list[dict] = field(default_factory=list)
    award_docs: dict[str, dict] = field(default_factory=dict)
    award_rows: list[dict] = field(default_factory=list)
    award_rows_latest_unlinked: list[dict] = field(default_factory=list)  # newest list of each kind, not linked
    tender_links: list[dict] = field(default_factory=list)
    tenders: dict[str, dict] = field(default_factory=dict)
    portal_status: list[dict] = field(default_factory=list)
    portal_orgs: list[dict] = field(default_factory=list)
    source_status: list[dict] = field(default_factory=list)
    fetch_stats: dict[str, dict] = field(default_factory=dict)
    new_rows: dict[str, int] = field(default_factory=dict)         # source -> records first seen in the last 30 days
    metro_facts: list[dict] = field(default_factory=list)
    metro_stations: list[dict] = field(default_factory=list)
    metro_geoms: dict[str, dict] = field(default_factory=dict)
    metro_lines: dict[str, dict] = field(default_factory=dict)     # metro registry id -> what the card shows (open km)
    metro_open_docs: list[dict] = field(default_factory=list)      # held metro documents whose title reports an opening
    rail_facts: list[dict] = field(default_factory=list)
    sx_facts: list[dict] = field(default_factory=list)
    sx_lengths: dict[str, float] = field(default_factory=dict)     # sx registry id -> drawn line length (km)
    stated_lengths: dict[str, dict] = field(default_factory=dict)  # corridor id -> {km, listed_as, source, url}
    sx_agencies: list[dict] = field(default_factory=list)
    contractors: list[dict] = field(default_factory=list)
    metro_pages: list[dict] = field(default_factory=list)
    status_refs: dict[str, dict] = field(default_factory=dict)    # rail / metro registry id -> the status shown: date, names
    held_claims: list[dict] = field(default_factory=list)          # completion sentences in held official documents
    official_uc: dict | None = None                                 # Parliament's state-wise NH works under construction
    citizen: dict[str, dict] = field(default_factory=dict)          # citizen export files read (builders/index.json)
    metro_catalogue: object | None = None                          # sources.metro_catalogue.Catalogue (line names)
    nh_list: dict | None = None
    places: dict[str, list] = field(default_factory=dict)        # name key -> [(state, pop, (lon, lat))]
    state_index: object | None = None                              # geo.AreaIndex over state polygons
    failed_steps: list[dict] = field(default_factory=list)
    load_notes: list[str] = field(default_factory=list)
    # check -> entity ids left out because the page already shows what the finding would ask for (status_freshness:
    # an opening or completion it leads with); "rejected_links": stored items config/rejected_links.toml takes off
    skipped: dict[str, list[str]] = field(default_factory=dict)
    db_path: str = ""

    # derived lookups (filled by index())
    by_public: dict[str, dict] = field(default_factory=dict)
    member_of: dict[str, set] = field(default_factory=dict)        # registry id -> corridor ids

    def index(self) -> "AuditData":
        self.by_public = {r["public_id"]: r for r in self.registry.values() if r.get("public_id")}
        self.member_of = defaultdict(set)
        for cid, c in self.corridors.items():
            for m in c.get("members", []):
                self.member_of[m["registry_id"]].add(cid)
        return self


# ---------------------------------------------------------------------------
# small helpers (pure)
# ---------------------------------------------------------------------------

def _loads(s, default=None):
    if s is None or s == "":
        return default
    if isinstance(s, (list, dict)):
        return s
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        return default


def to_date(s) -> date | None:
    """'2023-05-18', '2023-05', '2026-11-25T01:06:09+00:00' -> date (month-only -> the 1st)."""
    if not s:
        return None
    s = str(s).strip()
    m = re.match(r"(\d{4})-(\d{2})(?:-(\d{2}))?", s)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3) or 1))
    except ValueError:
        return None


def months_between(a: date, b: date) -> float:
    return (b - a).days / 30.44


_NH_PLACEHOLDER = re.compile(r"\b(?:tbd|to\s+be\s+(?:declared|decided|notified)|yet\s+to|not\s+(?:yet\s+)?declared|"
                             r"n/?a|nil|none|proposed)\b", re.I)
_NH_TOKEN = re.compile(r"(?:N\.?\s*H\.?|NATIONAL\s+HIGHWAY)?[\s\-.]*(?:NO\.?)?[\s\-.]*0*(\d{1,3})\s*-?\s*([A-Z]{0,3})")
_NE_TOKEN = re.compile(r"(?:NH[\s\-.]*)?NE[\s\-.]*(?:0*(\d{1,2})|([IVX]{1,4}))\s*([A-Z]?)")
_ROMAN_SMALL = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}


def parse_nh(raw: str | None) -> tuple[list[str], list[str], str]:
    """An NH field -> (NH numbers, expressway numbers, status).

    Normalised: "NH", "-", spaces and leading zeros stripped, suffix letters kept upper case ("150-C" -> "150C",
    "NH-148N" -> "148N", "347BG & 753L" -> ["347BG", "753L"]); "NE-4" goes to the expressway list as "NE4"; old
    numbers in brackets or after "Old" are dropped (2010 renumbering). status: ok | missing | placeholder | unparsed."""
    if raw is None or not str(raw).strip():
        return [], [], "missing"
    s = str(raw).upper()
    s = re.sub(r"\((?:[^)]*OLD[^)]*)\)", " ", s)
    s = re.sub(r"\bOLD\s+N\.?H\.?[\s\-.NO]*\d+[A-Z]*", " ", s)
    nhs: list[str] = []
    nes: list[str] = []
    for tok in re.split(r"[,&/;+]|\bAND\b|\s{2,}", s):
        tok = tok.strip(" .()[]")
        if not tok:
            continue
        m = _NE_TOKEN.fullmatch(tok)
        if m and (m.group(1) or m.group(2) in _ROMAN_SMALL):
            nes.append(f"NE{int(m.group(1)) if m.group(1) else _ROMAN_SMALL[m.group(2)]}{m.group(3)}")
            continue
        m = _NH_TOKEN.fullmatch(tok)
        if m and int(m.group(1)) > 0:
            nhs.append(f"{int(m.group(1))}{m.group(2)}")
    nhs = list(dict.fromkeys(nhs))
    nes = list(dict.fromkeys(nes))
    if nhs or nes:
        return nhs, nes, "ok"
    if _NH_PLACEHOLDER.search(str(raw)):
        return [], [], "placeholder"
    return [], [], "unparsed"


# case-sensitive suffix, attached or after a hyphen only: "NH-20 in Jharkhand" is NH 20, "NH-347BG" is 347BG
_NH_IN_NAME = re.compile(r"(?<![A-Za-z])(?:[Nn]\.?\s?[Hh]\.?|[Nn]ational\s+[Hh]ighway)[\s\-.]*(?:[Nn][Oo]\.?\s*)?"
                         r"0*(\d{1,3})(?:-?([A-Z]{1,3}))?(?![A-Za-z0-9])")


def nh_from_name(name: str | None) -> list[str]:
    """NH numbers named in a project name ("... of NH-161 ...", "NH 753L"), old numbers dropped."""
    if not name:
        return []
    s = re.sub(r"\((?:[^)]*old[^)]*)\)", " ", name, flags=re.I)
    s = re.sub(r"\b(?:old|existing)\s+N\.?\s?H\.?[\s\-.]*(?:no\.?\s*)?\d+[A-Z]*", " ", s, flags=re.I)
    out = []
    for m in _NH_IN_NAME.finditer(s):
        if int(m.group(1)) > 0:
            out.append(f"{int(m.group(1))}{m.group(2) or ''}")
    return list(dict.fromkeys(out))


def nh_base(n: str) -> str:
    m = re.match(r"\d+", n)
    return m.group(0) if m else n


STATE_CODES = {"MH": "Maharashtra", "KN": "Karnataka", "KA": "Karnataka", "KAR": "Karnataka", "TS": "Telangana",
               "TG": "Telangana", "AP": "Andhra Pradesh", "TN": "Tamil Nadu", "GJ": "Gujarat", "RJ": "Rajasthan",
               "RAJ": "Rajasthan", "MP": "Madhya Pradesh", "UP": "Uttar Pradesh", "HR": "Haryana", "PB": "Punjab",
               "BR": "Bihar", "JH": "Jharkhand", "OD": "Odisha", "OR": "Odisha", "WB": "West Bengal",
               "CG": "Chhattisgarh", "UK": "Uttarakhand", "HP": "Himachal Pradesh", "JK": "Jammu and Kashmir",
               "AS": "Assam", "KL": "Kerala", "GA": "Goa", "DL": "Delhi"}
STATE_NAMES = sorted({*STATE_CODES.values(), "Arunachal Pradesh", "Manipur", "Meghalaya", "Mizoram", "Nagaland",
                      "Sikkim", "Tripura", "Puducherry", "Ladakh", "Andaman and Nicobar Islands", "Chandigarh"},
                     key=len, reverse=True)
CITY_STATES = ("Delhi", "Chandigarh", "Puducherry")
_BORDER = re.compile(r"\b([A-Z]{2,3})\s*[/\-]\s*([A-Z]{2,3})\s+Border\b|\b([A-Z]{2,3})\s+Border\b")
PLACE_ALIASES = {"bangalore": "bengaluru", "vizag": "visakhapatnam", "vishakhapatnam": "visakhapatnam",
                 "gurgaon": "gurugram", "kadappa": "kadapa", "bhatinda": "bathinda", "calcutta": "kolkata",
                 "bombay": "mumbai", "madras": "chennai", "mysore": "mysuru", "belgaum": "belagavi",
                 "gulbarga": "kalaburagi", "kanyakumari": "kanniyakumari", "trivandrum": "thiruvananthapuram",
                 "cochin": "kochi", "pondicherry": "puducherry", "baroda": "vadodara", "amd": "ahmedabad",
                 "ind": "indore", "hyd": "hyderabad", "muzzafarpur": "muzaffarpur", "raebareilly": "rae bareli",
                 "kkumari": "kanniyakumari", "vijaywada": "vijayawada"}
_KIND_WORDS = re.compile(r"\b(?:economic\s+corridor|national\s+corridor|inter[\s-]*corridor\s+route|feeder\s+route|"
                         r"expressway|corridor|greenfield|brownfield|highway|access[\s-]*controlled|ring\s+road|"
                         r"connectivity\s+roads?|section|spur|phase\s+[ivx\d]+|nh[\s-]*\d+[a-z]*|ne[\s-]*\d+)\b", re.I)


def place_key(s: str) -> str:
    k = re.sub(r"[^a-z ]+", " ", (s or "").lower())
    k = re.sub(r"\s+", " ", k).strip()
    return PLACE_ALIASES.get(k, k)


def name_states(name: str) -> dict[str, str]:
    """States a corridor / section name itself names: border codes ("MH/KN Border" -> Maharashtra, Karnataka) and
    full state names. -> {state: how}."""
    out: dict[str, str] = {}
    for m in _BORDER.finditer(name or ""):
        for code in filter(None, m.groups()):
            st = STATE_CODES.get(code.upper())
            if st:
                out.setdefault(st, f"name: '{m.group(0)}'")
    for st in STATE_NAMES:
        if st in CITY_STATES:  # "Delhi", "Chandigarh", "Puducherry" in a name are cities (endpoints), not states
            continue
        if re.search(r"\b" + re.escape(st) + r"\b", name or "", re.I):
            out.setdefault(st, f"name: '{st}'")
    return out


def endpoints(name: str) -> list[str]:
    """Place names of a corridor name: "Indore–Hyderabad Economic Corridor" -> ["Indore", "Hyderabad"]."""
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", name or "")
    s = _KIND_WORDS.sub(" ", s)
    parts = re.split(r"\s*[–—-]\s*|\s+to\s+|\s+via\s+", s)
    return [p.strip(" ,.") for p in parts if p and p.strip(" ,.") and not _BORDER.search(p)]


def haversine_km(a, b) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def line_states(points: list[tuple[float, float]], index, step_km: float = 5.0) -> dict[str, float]:
    """km of the straight lines between consecutive points that lie in each state (sampled every step_km)."""
    out: Counter = Counter()
    if index is None:
        return {}
    for a, b in zip(points, points[1:]):
        dist = haversine_km(a, b)
        n = max(1, int(dist / step_km))
        for i in range(n):
            t = (i + 0.5) / n
            st = index.lookup([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t])
            if st:
                out[st] += dist / n
    return dict(out)


def alignment_path(ends: list[tuple[float, float]], via: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The places a corridor name names plus its packages' centroids, ordered along the first -> last place: an
    approximate alignment that bends through the packages instead of cutting across a state the road skirts."""
    a, b = ends[0], ends[-1]
    dx, dy = b[0] - a[0], b[1] - a[1]
    n2 = dx * dx + dy * dy or 1e-9

    def t(p):
        return ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n2

    mids = [p for p in list(ends[1:-1]) + list(via or []) if 0.0 < t(p) < 1.0]
    return [a] + sorted(mids, key=t) + [b]


def geom_length_km(geom: dict | None) -> float:
    if not geom:
        return 0.0
    parts = [geom["coordinates"]] if geom.get("type") == "LineString" else geom.get("coordinates") or []
    if geom.get("type") not in ("LineString", "MultiLineString"):
        return 0.0
    return sum(haversine_km(p, q) for part in parts for p, q in zip(part, part[1:]))


_WORKS_EXCLUDE = re.compile(r"strengthen|renewal|\brepair|maintenance|\bIRQP\b|black\s*spot|road\s+safety|toll\s+plaza|"
                            r"\bROB\b|\bRUB\b|flyover|bridge|junction|wayside|\bPR\b|periodic|crash\s+barrier|"
                            r"signage|street\s*light|drain", re.I)


def is_works(row: dict) -> bool:
    """A highway-building package (not a repair, bridge or junction job) of at least 10 km."""
    return bool((row.get("length_km") or 0) >= 10 and not _WORKS_EXCLUDE.search(row.get("name") or ""))


def name_tokens(s: str | None) -> set[str]:
    stop = {"ltd", "limited", "pvt", "private", "the", "and", "m", "s", "ms", "co", "company", "india", "infra",
            "infrastructure", "projects", "project", "construction", "constructions", "engineering", "developers",
            "jv", "joint", "venture", "corporation", "corp", "inc", "llp", "group", "industries", "works"}
    return {t for t in re.findall(r"[a-z]{3,}", (s or "").lower()) if t not in stop}


def _src(url: str | None, label: str | None = None, date_: str | None = None) -> dict | None:
    if not url:
        return None
    d = {"url": url}
    if label:
        d["label"] = label
    if date_:
        d["date"] = date_
    return d


def _sources(*items) -> list[dict]:
    out, seen = [], set()
    for it in items:
        if it and it["url"] not in seen:
            seen.add(it["url"])
            out.append(it)
    return out


def registry_url(r: dict) -> str | None:
    return DL_URL if r.get("agency") in ROAD_AGENCIES else None


def kind_of(r: dict) -> str:
    return {"state_expressway": "state_expressway", "metro_catalogue": "metro_line", "rail_registry": "rail_project"} \
        .get(r.get("layer") or "", "project")


def disp_name(r: dict) -> str:
    return (r.get("name") or r.get("package_name") or r.get("id") or "")[:200]


# ---------------------------------------------------------------------------
# loading (read-only)
# ---------------------------------------------------------------------------

def connect_ro(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True, timeout=60)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def page_status(db_path: str | Path, rows: list[dict], notes: list | None = None) -> int:
    """The status the site shows, not the registry's raw one: NHIDCL's monthly register sets the status of the NHIDCL
    (and merged MoRTH) records it matches (sources/nhidcl_status.apply_overlay, the same read-time overlay
    registry.load_rows applies for the export). Read-only; a failure leaves the raw statuses and is noted."""
    try:
        from sqlalchemy import create_engine
        from .sources.nhidcl_status import apply_overlay
        eng = create_engine(f"sqlite:///file:{Path(db_path).resolve()}?mode=ro&uri=true")
        try:
            with eng.connect() as conn:
                n = apply_overlay(conn, rows)
                try:  # NH numbers MoSPI's Flash Report gives records that publish none (mospi_flash.apply_nh_overlay)
                    from .sources.mospi_flash import apply_nh_overlay
                    apply_nh_overlay(conn, rows)
                except Exception as exc:  # noqa: BLE001
                    if notes is not None:
                        notes.append(f"MoSPI NH overlay not applied ({type(exc).__name__})")
                return n
        finally:
            eng.dispose()
    except Exception as exc:  # noqa: BLE001 - the audit still runs on the registry's own statuses
        if notes is not None:
            notes.append(f"NHIDCL register overlay not applied ({type(exc).__name__}): statuses are the registry's own")
        return 0


def _q(conn, sql: str, params=(), notes: list | None = None) -> list[dict]:
    try:
        return [dict(r) for r in conn.execute(sql, params)]
    except sqlite3.OperationalError as exc:  # a table / column this DB does not have yet
        if notes is not None:
            notes.append(f"skipped query ({exc}): {sql.split('FROM')[1].split()[0] if 'FROM' in sql else sql[:40]}")
        return []


def _toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def load_stated_lengths(cfg: dict) -> dict[str, dict]:
    """[[access_controlled]] rows of config/corridors.toml: MoRTH's listed length per corridor (Lok Sabha annexure)."""
    out = {}
    for row in cfg.get("access_controlled", []) or []:
        m = re.search(r"\|\s*([\d,]+(?:\.\d+)?)\s*km", row.get("listed_as") or "")
        if m and row.get("corridor"):
            out["corridor-" + row["corridor"]] = {"km": float(m.group(1).replace(",", "")),
                                                  "listed_as": row.get("listed_as"), "source": row.get("source"),
                                                  "url": row.get("source_url"),
                                                  "partial": bool(row.get("name_patterns"))}
    return out


def load_places(path: Path) -> dict[str, list[tuple[str, int, tuple[float, float]]]]:
    """GeoNames places of the citizen map (name key -> every (state, population, lon/lat) with that name)."""
    out: dict[str, list[tuple[str, int, tuple[float, float]]]] = defaultdict(list)
    try:
        fc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    for f in fc.get("features", []):
        p = f.get("properties") or {}
        k = place_key(p.get("name") or "")
        if k and p.get("state"):
            out[k].append((p["state"], int(p.get("pop") or 0), tuple(f["geometry"]["coordinates"][:2])))
    return dict(out)


def pick_place(cands: list[tuple[str, int, tuple[float, float]]] | None, near, states: set[str] | None = None,
               max_km: float = 200.0):
    """Which of the places with this name a corridor name means: one in the corridor's own states (most populous),
    else one within max_km of a package of the corridor (`near`: a point or a list of points), else none: a namesake
    elsewhere in India must not invent a state (Manali TN, Bilaspur CG, Hamirpur UP, Pratapgarh RJ)."""
    if not cands:
        return None
    own = [c for c in cands if states and c[0] in states]
    if own:
        return max(own, key=lambda c: c[1])
    pts = [near] if near and not isinstance(near, list) else (near or [])
    if not pts:
        return cands[0] if len(cands) == 1 and not states else None
    best = min(cands, key=lambda c: min(haversine_km(c[2], q) for q in pts))
    return best if min(haversine_km(best[2], q) for q in pts) <= max_km else None


def load_state_index(path: Path):
    from . import geo
    try:
        fc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return geo.AreaIndex((f["properties"]["name"], f["geometry"]) for f in fc.get("features", []))


def parse_daily_logs(log_dir: Path, today: date, days: int = 7) -> list[dict]:
    """FAILED step lines of scripts/daily.sh logs from the last `days` days."""
    out = []
    for p in sorted(log_dir.glob("daily-*.log")):
        d = to_date(p.stem.replace("daily-", ""))
        if not d or (today - d).days > days:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            m = re.match(r"(\S+) (\S+) FAILED \(exit (\d+)", line)
            if m:
                out.append({"log": str(p.relative_to(config.REPO_ROOT)) if p.is_relative_to(config.REPO_ROOT) else str(p),
                            "at": m.group(1), "step": m.group(2), "exit": int(m.group(3))})
    return out


def load(db_path: str | Path, today: date | None = None, *, config_dir: Path = CONFIG_DIR, geo_dir: Path = GEO_DIR,
         log_dir: Path | None = None) -> AuditData:
    """Read everything the checks need from the DB (read-only), configs and the citizen geo files."""
    today = today or date.today()
    d = AuditData(today=today, db_path=str(db_path))
    n = d.load_notes
    cut30 = (today - timedelta(days=30)).isoformat()
    with connect_ro(db_path) as conn:
        for r in _q(conn, """SELECT id, agency, native_id, public_id, layer, name, package_name, length_km, states, nh,
                status_key, status_raw, scheduled_completion_date, appointed_date, loa_date, physical_pct, cost_cr,
                contractor, source_updated_at, (geometry IS NOT NULL) AS has_geom, geom_points, corridor, first_seen,
                last_seen, project_type, mode_key, centroid_lon, centroid_lat, CASE WHEN layer = 'state_expressway' THEN attrs END AS attrs
                FROM registry_projects WHERE present = 1""", notes=n):
            r["states"] = _loads(r["states"], []) or []
            r["attrs"] = _loads(r.get("attrs"), {}) or {}
            d.registry[r["id"]] = r
        page_status(db_path, list(d.registry.values()), n)
        for r in _q(conn, "SELECT id, geometry FROM registry_projects WHERE present = 1 AND layer = 'state_expressway' "
                          "AND geometry IS NOT NULL", notes=n):
            d.sx_lengths[r["id"]] = round(geom_length_km(_loads(r["geometry"])), 1)
        for r in _q(conn, "SELECT registry_id, version, kind, snapshot_date, changes FROM registry_project_versions",
                    notes=n):
            r["changes"] = _loads(r["changes"], []) or []
            d.versions.setdefault(r["registry_id"], []).append(r)
        for r in _q(conn, "SELECT id, name, kind, source, upc_code, parent_id, states, nh, rule FROM corridor_corridors",
                    notes=n):
            r["states"] = _loads(r["states"], []) or []
            r["nh"] = _loads(r["nh"], []) or []
            r["members"] = []
            d.corridors[r["id"]] = r
        for m in _q(conn, "SELECT corridor_id, registry_id, public_id, role, package_label, package_no, km_from, km_to, "
                          "chain, direct FROM corridor_members", notes=n):
            if m["corridor_id"] in d.corridors:
                d.corridors[m["corridor_id"]]["members"].append(m)
        d.approx_routes = {r["registry_id"]: r for r in _q(
            conn, "SELECT registry_id, method, confidence FROM corridor_routes", notes=n)}
        d.events = _q(conn, "SELECT id, entity_id, entity_kind, event_type, stage, event_date, date_kind, scope, section, "
                            "title, source, source_url, publisher, confidence, curated, quote_verified, quote "
                            "FROM enrich_events", notes=n)
        # items a person found to be about another work leave the project, as they leave its page
        rj = rejected_links.Rejections(rejected_links.load(config_dir / "rejected_links.toml"))
        if rj:
            d.skipped["rejected_links"] = sorted({e["entity_id"] for e in d.events if rj.event(e["entity_id"], e)})
            d.events = rj.keep_events(d.events)
        d.award_items = _q(conn, "SELECT id, source, doc_id, company, event_type, event_date, project, package, km_from, "
                                 "km_to, value_cr, balance_work, contractor, entity_id, entity_kind, link_status, "
                                 "unlinked_reason FROM award_items", notes=n)
        d.award_docs = {r["id"]: r for r in _q(
            conn, "SELECT id, source, url, kind, company, report_month, status_as_on, doc_date, status FROM award_documents",
            notes=n)}
        d.award_rows = _q(conn, "SELECT id, doc_id, url, list_kind, report_month, status_as_on, project, nh, length_km, "
                                "loa_date, appointed_date, cost_cr, contractor, balance_work, entity_id, link_status, "
                                "unlinked_reason FROM award_rows WHERE entity_id IS NOT NULL", notes=n)
        d.award_rows_latest_unlinked = _q(conn, """WITH mx AS (SELECT list_kind AS lk, MAX(status_as_on) AS m
                FROM award_rows GROUP BY list_kind)
                SELECT id, doc_id, url, list_kind, report_month, status_as_on, project, nh, length_km, loa_date,
                appointed_date, cost_cr, contractor, states, balance_work, link_status, unlinked_reason
                FROM award_rows JOIN mx ON lk = list_kind AND m = status_as_on
                WHERE entity_id IS NULL OR link_status = 'unlinked'""", notes=n)
        d.tender_links = _q(conn, "SELECT linker, tender_id, project_id, registry_id, status, score "
                                  "FROM tender_project_links", notes=n)
        for r in _q(conn, "SELECT t.tender_id, t.source, t.org, t.title, t.published_at, t.closing_at, t.status, t.last_seen_at, "
                          "t.first_seen_at, m.portal, m.org_unit, m.state, m.sector, m.kind "
                          "FROM tenders t LEFT JOIN tender_meta m ON m.tender_id = t.tender_id", notes=n):
            d.tenders[r["tender_id"]] = r
        d.portal_status = _q(conn, "SELECT * FROM portal_status", notes=n)
        d.portal_orgs = _q(conn, "SELECT portal, org, sub_org, tender_count, decision, sector, listed, kept, first_seen, "
                                 "last_seen FROM portal_orgs", notes=n)
        d.source_status = _q(conn, "SELECT source, status, detail, checked_at FROM source_status", notes=n)
        for r in _q(conn, """SELECT source, COUNT(*) AS fetches, SUM(fetched_at >= :c) AS fetches_30d,
                SUM(fetched_at >= :c AND status BETWEEN 200 AND 299) AS ok_30d,
                SUM(fetched_at >= :c AND (status IS NULL OR status >= 400)) AS errors_30d,
                MAX(CASE WHEN status BETWEEN 200 AND 299 THEN fetched_at END) AS last_ok,
                MAX(fetched_at) AS last_try FROM fetches GROUP BY source""", {"c": cut30}, notes=n):
            d.fetch_stats[r["source"]] = r
        # the metro OpenStreetMap step reads a local extract downloaded by hand (no fetch since 10 December 2026): it is
        # as fresh as that extract's own data date
        for r in _q(conn, "SELECT MAX(osm_base) AS base FROM metro_osm WHERE status = 'ok' "
                          "AND endpoint LIKE 'local extract%'", notes=n):
            if r["base"]:
                d.fetch_stats.setdefault("metro_osm", {})["last_ok"] = r["base"]
        for table, col, src in (("documents", "first_seen_at", "source"), ("tenders", "first_seen_at", "source"),
                                ("award_items", "first_seen_at", "source"), ("metro_documents", "first_seen_at", "source"),
                                ("rail_facts", "first_seen_at", "source"), ("sx_facts", "first_seen_at", "source"),
                                ("metro_facts", "created_at", "source")):
            for r in _q(conn, f"SELECT {src} AS s, COUNT(*) AS n FROM {table} WHERE {col} >= ? GROUP BY {src}", (cut30,),
                        notes=n):
                key = f"{table}:{r['s']}"
                d.new_rows[key] = d.new_rows.get(key, 0) + int(r["n"] or 0)
        for r in _q(conn, "SELECT COUNT(*) AS n FROM award_rows WHERE first_seen_at >= ?", (cut30,), notes=n):
            d.new_rows["award_rows:nhai_awards"] = int(r["n"] or 0)
        for r in _q(conn, "SELECT source, SUM(features) AS n FROM registry_snapshots WHERE fetched_at >= ? "
                          "AND status != 'error' GROUP BY source", (cut30,), notes=n):
            d.new_rows[f"registry_snapshots:{r['source']}"] = int(r["n"] or 0)
        d.metro_facts = _q(conn, "SELECT subject, field, value, as_of, source, tier, source_url, verified FROM metro_facts "
                                 "WHERE field IN ('opened', 'operational_km', 'status')", notes=n)
        d.metro_stations = [dict(r, lines=_loads(r["lines"], []) or []) for r in _q(
            conn, "SELECT id, name, lines, status FROM metro_stations", notes=n)]
        d.metro_geoms = {r["line_id"]: r for r in _q(conn, "SELECT line_id, source, length_km FROM metro_line_geoms",
                                                     notes=n)}
        d.metro_open_docs = [r for r in _q(conn, "SELECT id, source, url, title, published_at FROM metro_documents "
                                                 "WHERE source IN ('metro_news', 'metro_pib', 'metro_sansad')", notes=n)
                             if METRO_OPENING_TITLE.search(r.get("title") or "")
                             and not METRO_NOT_OPENING.search(r.get("title") or "")]
        for r in _q(conn, """SELECT id, public_id, name, status_key, length_km, json_extract(attrs, '$.system') AS system,
                json_extract(attrs, '$.city') AS city, json_extract(attrs, '$.open_km') AS open_km,
                json_extract(attrs, '$.open_basis') AS open_basis, json_extract(attrs, '$.opened') AS opened,
                json_extract(attrs, '$.suspended_km') AS suspended_km, json_extract(attrs, '$.open_tier') AS open_tier,
                json_extract(attrs, '$.status_source.date') AS status_date,
                COALESCE(json_extract(attrs, '$.open_source.as_of'), json_extract(attrs, '$.open_source.date')) AS open_as_of
                FROM registry_projects WHERE present = 1 AND layer = 'metro_catalogue'""", notes=n):
            r["opened"] = _loads(r["opened"], []) or []
            d.metro_lines[r["id"]] = r
        d.rail_facts = _q(conn, "SELECT project_key, field, value, as_of, source, source_url FROM rail_facts WHERE field IN "
                                "('list_status', 'status_hint', 'commissioned_km', 'combined_commissioned_km', "
                                "'target_completion', 'report_date_set_aside')", notes=n)
        d.sx_facts = _q(conn, "SELECT project_key, field, value, as_of, source, source_url FROM sx_facts "
                              "WHERE field != 'mention'", notes=n)
        for r in _q(conn, """SELECT id, json_extract(attrs, '$.status.as_of') AS rail_as_of,
                json_extract(attrs, '$.status.url') AS rail_url, json_extract(attrs, '$.aliases') AS aliases,
                json_extract(attrs, '$.flagship') AS flagship, json_extract(attrs, '$.status_source.date') AS metro_date,
                json_extract(attrs, '$.status_source.as_of') AS metro_as_of,
                json_extract(attrs, '$.status_source.url') AS metro_url, json_extract(attrs, '$.line_id') AS line_id
                FROM registry_projects WHERE present = 1 AND layer IN ('rail_registry', 'metro_catalogue')""", notes=n):
            d.status_refs[r["id"]] = {"as_of": (r["rail_as_of"] or r["metro_date"] or r["metro_as_of"] or "")[:10] or None,
                                      "url": r["rail_url"] or r["metro_url"], "aliases": _loads(r["aliases"], []) or [],
                                      "flagship": r["flagship"], "line_id": r["line_id"]}
        for layer, table, sources in (("rail_registry", "documents", HELD_DOC_SOURCES["rail_registry"]),
                                      ("metro_catalogue", "metro_documents", HELD_DOC_SOURCES["metro_catalogue"])):
            marks = ",".join("?" * len(sources))
            for r in _q(conn, f"SELECT id, source, url, title, published_at, body FROM {table} WHERE source IN ({marks}) "
                              "AND published_at IS NOT NULL", sources, notes=n):
                for text in completion_sentences(r["title"], r["body"], answer_only=r["source"].endswith("sansad"),
                                                 wrapped=r["source"] == "metro_sansad"):
                    d.held_claims.append({"layer": layer, "doc_id": r["id"], "source": r["source"], "url": r["url"],
                                          "title": r["title"], "date": (r["published_at"] or "")[:10], "text": text})
                if r["source"] == "metro_sansad":
                    for row in commissioned_table_rows(r["body"]):
                        d.held_claims.append({"layer": layer, "doc_id": r["id"], "source": r["source"], "url": r["url"],
                                              "title": r["title"], "date": (r["published_at"] or "")[:10], **row})
    from . import official_totals
    with connect_ro(db_path) as conn:
        for r in _q(conn, "SELECT title, url, published_at, body FROM documents WHERE source = 'sansad' AND body LIKE "
                          "'%under-construction National Highway%' ORDER BY published_at DESC", notes=n):
            t = official_totals.parse_uc_table(r["body"] or "")
            if t:
                d.official_uc = {**t, "source": {"title": r["title"], "url": r["url"],
                                                 "date": (r["published_at"] or "")[:10], "label": "Lok Sabha"}}
                break
    root = geo_dir.parent if geo_dir else config.CITIZEN_OUT
    rels = ["builders/index.json", "tenders/index.json"]
    try:
        rels += [s["file"] for s in json.loads((root / "tenders/index.json").read_text(encoding="utf-8")).get("states", [])
                 if s.get("file") and not s.get("split")]
    except (OSError, ValueError):
        pass
    for rel in rels:
        p = root / rel
        if p.exists():
            try:
                d.citizen[rel] = json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                n.append(f"{rel} unreadable")
    try:
        from .sources import metro_catalogue
        d.metro_catalogue = metro_catalogue.cached()
    except Exception as exc:  # noqa: BLE001 - the audit still runs without metro line names
        n.append(f"metro catalogue not loaded ({type(exc).__name__}): held_doc_newer_than_status skips metro lines")
    d.stated_lengths = load_stated_lengths(_toml(config_dir / "corridors.toml"))
    d.sx_agencies = _toml(config_dir / "state_expressways.toml").get("agency", [])
    d.contractors = _toml(config_dir / "contractors.toml").get("company", [])
    d.metro_pages = _toml(config_dir / "metro_tender_pages.toml").get("corp_tender_page", [])
    nh = _toml(config_dir / "nh_list.toml")
    d.nh_list = nh if nh.get("nh") else None
    d.places = load_places(geo_dir / "places.geojson")
    d.state_index = load_state_index(geo_dir / "states.geojson")
    d.failed_steps = parse_daily_logs(log_dir or config.LOG_DIR, today)
    return d.index()


# ---------------------------------------------------------------------------
# shared derived views
# ---------------------------------------------------------------------------

def _links_by_entity(d: AuditData) -> dict[str, list[dict]]:
    """registry id -> tender links (accepted or review), by registry id or public / corridor id."""
    out: dict[str, list[dict]] = defaultdict(list)
    for l in d.tender_links:
        if l.get("status") not in ("accepted", "review"):
            continue
        rid = l.get("registry_id")
        if not rid and l.get("project_id") in d.by_public:
            rid = d.by_public[l["project_id"]]["id"]
        if rid:
            out[rid].append(l)
    return out


def _corridor_tree(d: AuditData, cid: str) -> set[str]:
    """The corridor, its ancestors and all their descendants (one family of corridors)."""
    root = cid
    seen = set()
    while d.corridors.get(root, {}).get("parent_id") in d.corridors and root not in seen:
        seen.add(root)
        root = d.corridors[root]["parent_id"]
    fam = {root}
    changed = True
    while changed:
        changed = False
        for k, c in d.corridors.items():
            if c.get("parent_id") in fam and k not in fam:
                fam.add(k)
                changed = True
    return fam


def _nh_by_registry(d: AuditData) -> dict[str, list[str]]:
    out = {}
    for rid, r in d.registry.items():
        nhs, _, _ = parse_nh(r.get("nh"))
        out[rid] = nhs or nh_from_name(r.get("name"))
    return out


# ---------------------------------------------------------------------------
# checks
# ---------------------------------------------------------------------------

def _group_key(r: dict, nhs: list[str]) -> tuple:
    st = (r.get("states") or ["?"])[0]
    return (nhs[0] if nhs else "-", st)


def check_corridor_completeness(d: AuditData) -> list[Finding]:
    """For each corridor / section (corridor_corridors) over its works packages:
    - length_shortfall: MoRTH's listed length (config/corridors.toml [[access_controlled]]) is more than 25 % above the
      sum of package lengths;
    - chainage_hole: packages of one chain + NH + state, sorted by km, leave a hole of > 3 km (and < 150 km, beyond
      which the chainages are likely different systems); a chain starting above km 5 while package 1 is missing counts;
    - package_number_gap: packages of one NH + state are numbered 2, 3, 4 ... with numbers below the highest missing;
    - state_missing: a state the corridor passes through (named in its name: "MH/KN Border", "Telangana"; or crossed for
      >= 40 km by the straight lines between the places its name names, e.g. Indore -> Hyderabad) holds none of its
      packages; says whether same-NH packages there sit in a sibling section, outside every corridor, or nowhere;
    - nh_outside: highway-building packages (>= 10 km, not repairs / bridges) with the corridor's own NH, in its
      states, that belong to no corridor at all;
    - few_packages: 0-2 works packages but a listed length (or summed length, for expressways / economic corridors)
      over 100 km.
    Package-level rules (holes, gaps) run once per family, on the deepest corridor holding the whole group."""
    out: list[Finding] = []
    nh_of = _nh_by_registry(d)
    by_nh_state: dict[tuple[str, str], list[str]] = defaultdict(list)
    for rid, r in d.registry.items():
        if r.get("agency") in ROAD_AGENCIES:
            for nh in nh_of.get(rid, []):
                for st in r.get("states") or []:
                    by_nh_state[(nh, st)].append(rid)
    depth = {}
    for cid in d.corridors:
        k, dep, seen = cid, 0, set()
        while d.corridors.get(k, {}).get("parent_id") in d.corridors and k not in seen:
            seen.add(k)
            k = d.corridors[k]["parent_id"]
            dep += 1
        depth[cid] = dep

    def deepest_holding(rids: set[str], family: set[str]) -> str:
        best = None
        for cid in family:
            ids = {m["registry_id"] for m in d.corridors[cid]["members"]}
            if rids <= ids and (best is None or depth[cid] > depth[best]):
                best = cid
        return best

    done_groups: set[tuple] = set()
    for cid, c in d.corridors.items():
        members = [m for m in c["members"] if m["registry_id"] in d.registry]
        works = [m for m in members if m.get("role") == "works"] or members
        rows = [d.registry[m["registry_id"]] for m in works]
        n = len(works)
        total = round(sum(r.get("length_km") or 0 for r in rows), 1)
        covered = {s for r in rows for s in r.get("states") or []}
        stated = d.stated_lengths.get(cid)
        family = _corridor_tree(d, cid)
        base_ev = {"packages": n, "package_km": total, "states_with_packages": sorted(covered),
                   "corridor_kind": c.get("kind"), "upc_code": c.get("upc_code")}
        srcs = [_src(DL_URL, "NHAI Data Lake (package lengths)")]
        if stated:
            base_ev["listed_km"] = stated["km"]
            base_ev["listed_as"] = stated["listed_as"]
            srcs.append(_src(stated["url"], stated["source"]))

        def emit(rule, sev, summary, ev, step, entity=cid):
            cc = d.corridors[entity]
            out.append(Finding("corridor_completeness", rule, entity, "corridor", cc["name"], int(min(100, sev)), summary,
                               ev, step))

        # few packages / length shortfall
        long_kind = c.get("kind") in ("expressway", "economic_corridor", "national_corridor", "inter_corridor")
        length_ref = stated["km"] if stated else (total if long_kind else 0)
        if n <= 2 and length_ref > 100:
            emit("few_packages", 60 + (10 if stated else 0) + (10 if n == 0 else 0),
                 f"{n} package(s) for a {length_ref:.0f} km {c.get('kind', 'corridor').replace('_', ' ')}",
                 {**base_ev, "sources": _sources(*srcs)},
                 "List the corridor's packages from NHAI's project list / award lists and add the missing ones "
                 "(corridors.toml include or a new code).")
        if stated and not stated.get("partial") and total < 0.75 * stated["km"]:
            short = stated["km"] - total
            emit("length_shortfall", 45 + 40 * (1 - total / stated["km"]),
                 f"packages add up to {total:.0f} km of the {stated['km']:.0f} km MoRTH lists ({short:.0f} km short)",
                 {**base_ev, "short_km": round(short, 1), "sources": _sources(*srcs)},
                 "Find the packages covering the missing length (other UPC codes, MoRTH / NHIDCL records, state PWD).")

        # package-level rules: groups by NH + state
        groups: dict[tuple, list[dict]] = defaultdict(list)
        for m in works:
            r = d.registry[m["registry_id"]]
            groups[_group_key(r, nh_of.get(r["id"], []))].append(m)
        for gk, ms in groups.items():
            fam_key = (min(family), gk)
            rids = {m["registry_id"] for m in ms}
            holder = deepest_holding(rids, family) or cid
            if (fam_key, "pkg") in done_groups:
                continue
            done_groups.add((fam_key, "pkg"))
            nh_label = f"NH-{gk[0]}" if gk[0] != "-" else "NH not given"
            # package numbers
            nums = sorted({m["package_no"] for m in ms if m.get("package_no")})
            if len(nums) >= 2 or (nums and nums[0] > 1 and len(ms) >= 2):
                missing = [k for k in range(1, max(nums) + 1) if k not in nums]
                if missing and len(missing) <= max(3, 2 * len(nums)):
                    present = [m for m in ms if m.get("package_no")]
                    emit("package_number_gap", 45 + 5 * min(len(missing), 4),
                         f"{nh_label} in {gk[1]}: packages {', '.join(map(str, nums))} held, "
                         f"{', '.join(map(str, missing[:8]))}{'…' if len(missing) > 8 else ''} missing",
                         {**base_ev, "nh": gk[0], "state": gk[1], "numbers_held": nums, "numbers_missing": missing,
                          "held": [{"id": d.registry[m["registry_id"]]["public_id"], "label": m.get("package_label"),
                                    "km": [m.get("km_from"), m.get("km_to")]} for m in present][:12],
                          "sources": _sources(*srcs)},
                         "Look up the missing package numbers in NHAI's award / MIS lists; they may sit under another "
                         "UPC code or not be in the Data Lake at all.", entity=holder)
        # chainage holes: one chainage per chain + NH, across states (a greenfield chainage runs on over borders)
        cgroups: dict[tuple, list[dict]] = defaultdict(list)
        for m in works:
            r = d.registry[m["registry_id"]]
            cgroups[((nh_of.get(r["id"]) or ["-"])[0], m.get("chain") or "main")].append(m)
        for (gnh, chain), ms in cgroups.items():
            fam_key = (min(family), gnh, chain)
            if (fam_key, "km") in done_groups:
                continue
            done_groups.add((fam_key, "km"))
            holder = deepest_holding({m["registry_id"] for m in ms}, family) or cid
            nh_label = f"NH-{gnh}" if gnh != "-" else "NH not given"
            states_g = sorted({s for m in ms for s in d.registry[m["registry_id"]].get("states") or []})
            rs = [(m["km_from"], m["km_to"], m) for m in ms
                  if m.get("km_from") is not None and m.get("km_to") is not None and m["km_to"] > m["km_from"]]
            if rs:
                rs.sort(key=lambda t: t[0])
                holes = []
                end = rs[0][1]
                for a, b, m in rs[1:]:
                    gap = a - end
                    if 3.0 < gap < 150.0:
                        holes.append((round(end, 3), round(a, 3)))
                    end = max(end, b)
                first = rs[0][2]
                lens = sorted(b - a for a, b, _ in rs)
                median = lens[len(lens) // 2]
                lowest = min((m.get("package_no") for _, _, m in rs if m.get("package_no")), default=0)
                # a chain starting above km 0 only counts when lower-numbered packages are missing and would fit
                if rs[0][0] >= 5.0 and (first.get("package_no") or 0) > 1 and lowest > 1 and rs[0][0] <= 100 \
                        and rs[0][0] <= min(3 * median, 1.5 * median * (lowest - 1) + 5):
                    holes.insert(0, (0.0, round(rs[0][0], 3)))
                if holes:
                    hole_km = sum(b - a for a, b in holes)
                    lead_km = holes[0][1] if holes[0][0] == 0.0 else 0.0
                    leading_only = lead_km > 0 and len(holes) == 1
                    no_range = [m for m in ms if m.get("km_from") is None and (m.get("chain") or "main") == chain]
                    no_range_km = sum(d.registry[m["registry_id"]].get("length_km") or 0 for m in no_range)
                    maybe = no_range_km >= 0.7 * hole_km
                    base_sev = (35 + min(20, hole_km / 10)) if leading_only else (40 + min(35, (hole_km - lead_km) / 3))
                    emit("chainage_hole", base_sev - (20 if maybe else 0),
                         f"{nh_label} ({', '.join(states_g)}; {chain} chain): no package covers "
                         + ", ".join(f"km {a:g}–{b:g}" for a, b in holes[:5]) + f" ({hole_km:.0f} km)"
                         + (f"; {len(no_range)} package(s) without a km range ({no_range_km:.0f} km) may fill it"
                            if maybe else ""),
                         {**base_ev, "nh": gnh, "states": states_g, "chain": chain, "holes_km": holes,
                          "hole_km": round(hole_km, 1), "packages_without_km_range": len(no_range),
                          "km_without_range": round(no_range_km, 1),
                          "ranges": [{"id": d.registry[m["registry_id"]]["public_id"], "km": [a, b]} for a, b, m in rs][:20],
                          "sources": _sources(*srcs)},
                         "Find the package(s) for the uncovered chainage (MIS lists, MoRTH PMIS, state PWD) or confirm "
                         "the stretch is not part of this corridor.", entity=holder)

        # states the corridor passes through
        expected: dict[str, str] = dict(name_states(c["name"]))
        pts, names_used = [], []
        near = [(r["centroid_lon"], r["centroid_lat"]) for r in rows if r.get("centroid_lon") is not None]
        for p in endpoints(c["name"]):
            hit = pick_place(d.places.get(place_key(p)), near, covered)
            if hit:
                pts.append(hit[2])
                names_used.append(f"{p} ({hit[0]})")
                if hit[0] not in CITY_STATES:
                    expected.setdefault(hit[0], f"place in name: {p}")
        if len(pts) >= 2:
            km_by_state = line_states(alignment_path(pts, near), d.state_index)
            line_km = sum(km_by_state.values()) or 1
            for st, km in km_by_state.items():
                if km >= 40 and km / line_km >= 0.08:
                    expected.setdefault(st, f"crossed for ~{km:.0f} km by the line {' → '.join(names_used)}")
        missing_states = sorted(s for s in expected if s not in covered)
        if missing_states and n:
            corr_nhs = Counter(nh for r in rows for nh in nh_of.get(r["id"], []))
            main_nhs = [nh for nh, k in corr_nhs.items() if k >= max(1, 0.25 * n)]
            fam_ids = {m["registry_id"] for f in family for m in d.corridors[f]["members"]}
            detail, sev = [], 0
            for st in missing_states:
                same = sorted({rid for nh in main_nhs for rid in by_nh_state.get((nh, st), [])})
                in_family = [d.registry[x]["public_id"] for x in same if x in fam_ids]
                outside = [d.registry[x]["public_id"] for x in same if x not in fam_ids and not d.member_of.get(x)
                           and is_works(d.registry[x])]
                where = "in another section of this corridor" if in_family else (
                    "outside every corridor" if outside else "nowhere in our data")
                detail.append({"state": st, "why_expected": expected[st], "same_nh": main_nhs,
                               "same_nh_in_family": in_family[:10], "same_nh_outside_corridors": outside[:10],
                               "found": where})
                s = 45 if in_family else (55 if outside else 65)
                if expected[st].startswith("name:") and not in_family and not outside:
                    s = 60
                sev = max(sev, s)
            emit("state_missing", sev + 5 * (len(missing_states) - 1),
                 f"no packages in {', '.join(missing_states)} ("
                 + "; ".join(f"{x['state']}: same-NH packages {x['found']}" for x in detail) + ")",
                 {**base_ev, "missing_states": detail, "places_in_name": names_used, "sources": _sources(*srcs)},
                 "Add the corridor's packages in these states (or show the whole NH on this page if they sit in a "
                 "sibling section); if none exist in any source, record the gap.")
        # same-NH packages outside every corridor, in the corridor's states (root corridors of road kinds only)
        if n >= 2 and not c.get("parent_id") and c.get("kind") not in ("stem",):
            corr_nhs = Counter(nh for r in rows for nh in nh_of.get(r["id"], []))
            main_nhs = [nh for nh, k in corr_nhs.items() if k >= 3 or (re.search(r"[A-Z]", nh) and k >= 2)]
            region = covered | set(expected)
            cand = sorted({rid for nh in main_nhs for st in region for rid in by_nh_state.get((nh, st), [])
                           if not d.member_of.get(rid) and is_works(d.registry[rid])})
            if cand:
                km = sum(d.registry[x].get("length_km") or 0 for x in cand)
                emit("nh_outside", 30 + min(25, 3 * len(cand)),
                     f"{len(cand)} package(s) ({km:.0f} km) of NH {', '.join(main_nhs)} in its states belong to no "
                     "corridor",
                     {**base_ev, "nh": main_nhs, "candidates": [
                         {"id": d.registry[x]["public_id"], "name": disp_name(d.registry[x])[:120],
                          "km": d.registry[x].get("length_km"), "status": d.registry[x].get("status_key"),
                          "agency": d.registry[x]["agency"]} for x in cand[:15]],
                      "sources": _sources(*srcs)},
                     "Check whether these packages are part of the corridor (corridors.toml include) or a separate work.")
    return out


def check_big_no_packages(d: AuditData) -> list[Finding]:
    """State expressways (registry layer state_expressway, kind expressway) and corridors with a length over 100 km
    (agency / PIB stated length, else the drawn line's length) and no package records; also an expressway whose agency
    page states more packages than we hold. Built or open ones rank above proposed ones."""
    out: list[Finding] = []
    sx_len_facts: dict[str, list[dict]] = defaultdict(list)
    sx_npk: dict[str, list[dict]] = defaultdict(list)
    for f in d.sx_facts:
        if f["field"] == "length_km":
            sx_len_facts[f["project_key"]].append(f)
        elif f["field"] == "n_packages":
            sx_npk[f["project_key"]].append(f)
    for rid, r in d.registry.items():
        if r.get("layer") != "state_expressway" or (r.get("attrs") or {}).get("kind") == "expressway_package" or "/" in rid:
            continue
        pk = [x for x in d.registry if x.startswith(rid + "/")]
        lf = sorted(sx_len_facts.get(rid, []), key=lambda f: f.get("as_of") or "")
        length, how, srcs = r.get("length_km"), "registry", []
        if lf:
            srcs.append(_src(lf[-1]["source_url"], f"{lf[-1]['source']} (length)", lf[-1].get("as_of")))
        if not length and d.sx_lengths.get(rid):
            length, how = d.sx_lengths[rid], "drawn line"
        stated_n = max((int(_loads(f["value"], 0) or 0) for f in sx_npk.get(rid, [])), default=0)
        built = r.get("status_key") in ("open_to_traffic", "completed", "under_construction", "partly_open")
        ev = {"length_km": length, "length_from": how, "packages_held": len(pk), "packages_stated": stated_n or None,
              "status": r.get("status_key"), "agency": r.get("agency")}
        agency = next((a for a in d.sx_agencies if a.get("key") == r.get("agency")), {})
        if agency and not agency.get("usable"):
            ev["agency_source"] = f"not read: {agency.get('note', '')[:160]}"
        if not pk and (length or 0) >= 100:
            sev = 80 if r.get("status_key") in ("open_to_traffic", "under_construction", "partly_open") else (
                70 if built else 45)
            if how == "drawn line":
                ev["length_note"] = "length of the drawn line; it may count both carriageways"
            out.append(Finding("big_no_packages", "sx_no_packages", r["public_id"], "state_expressway", disp_name(r),
                               sev,
                               f"{length:.0f} km ({how}), {r.get('status_key')}, 0 packages", {**ev, "sources": _sources(*srcs)},
                               f"Get the package list (contractors, chainage, dates) from {r.get('agency')} tenders / "
                               "award notices, contractor filings or PIB, and add them as expressway_package rows."))
        elif stated_n and len(pk) < stated_n:
            nf = sorted(sx_npk[rid], key=lambda f: f.get("as_of") or "")[-1]
            out.append(Finding("big_no_packages", "sx_fewer_packages", r["public_id"], "state_expressway", disp_name(r),
                               55, f"agency lists {stated_n} packages, we hold {len(pk)}",
                               {**ev, "sources": _sources(_src(nf["source_url"], nf["source"], nf.get("as_of")), *srcs)},
                               "Read the agency page's package table again; add the missing packages."))
    for cid, c in d.corridors.items():
        works = [m for m in c["members"] if m["registry_id"] in d.registry]
        st = d.stated_lengths.get(cid)
        if not works and c.get("kind") != "stem" and (st or {}).get("km", 0) >= 100:
            out.append(Finding("big_no_packages", "corridor_no_packages", cid, "corridor", c["name"], 75,
                               f"listed at {st['km']:.0f} km, 0 packages", {"listed_as": st["listed_as"],
                                                                            "sources": _sources(_src(st["url"], st["source"]))},
                               "Find the corridor's packages (UPC code, names) and link them."))
    return out


def _versions_since(d: AuditData, rid: str, fieldname: str) -> str | None:
    """Last snapshot date on which `fieldname` changed for this record (None = never changed since first seen)."""
    last = None
    for v in d.versions.get(rid, []):
        if v.get("kind") == "change" and any(ch.get("field") == fieldname for ch in v["changes"]):
            last = max(last or "", v.get("snapshot_date") or "")
    return last


def check_status_freshness(d: AuditData) -> list[Finding]:
    """A record shown as not open (being built, awarded, approved, sanctioned, no status, terminated) while a source in
    the DB says it opened:
    - opened_evidence: an enrich_events row (PIB, Parliament, news, award / exchange filings, curated corrections) of
      type opened / opened_trial / inauguration / completion, date_kind actual, dated on or before today, for the
      record itself; for state expressways an `opened` fact; for metro lines an `opened` / `operational_km` fact or
      OSM stations tagged open on the line; for rail the newest Parliament list status "completed";
    - corridor_opened: a whole-corridor opening event while a package of it is still "being built" at >= 90 %;
    - event_before_award: an "opened" item dated before the package's own LoA (it describes an earlier work: the
      document is probably linked to the wrong project; e.g. the 2017 Chenani-Nashri tunnel on the 2024 Patnitop job);
    - progress_overdue: "being built" with progress >= 95 % and a scheduled completion more than 6 months past
      (the evidence says how long the progress figure has not changed in our snapshots).
    Official sources (PIB, Parliament, agencies, curated) rank above news; section-only events rank lower.
    The status is the one the page shows (`page_status`: NHIDCL's register for its records). A road record whose page
    already leads with a firm opening or completion (road_milestones.opening_shown: curated, or an official source at
    story confidence) is left out of opened_evidence / progress_overdue / corridor_opened and listed in
    d.skipped["status_freshness"]; event_before_award is still checked."""
    out: list[Finding] = []
    ev_by: dict[str, list[dict]] = defaultdict(list)
    for e in d.events:
        ev_by[e["entity_id"]].append(e)
    today = d.today
    covered: set[str] = set()
    for rid, r in d.registry.items():
        st = r.get("status_key") or "not_published"
        if st not in NOT_OPEN:
            continue
        pub = r.get("public_id") or rid
        kind = kind_of(r)
        hits = []
        for e in ev_by.get(pub, []):
            ed = to_date(e.get("event_date"))
            if e["event_type"] in OPEN_EVENT_TYPES and e.get("date_kind") == "actual" and ed and ed <= today:
                hits.append({"type": e["event_type"], "date": e["event_date"], "scope": e.get("scope"),
                             "section": e.get("section"), "source": e["source"], "url": e.get("source_url"),
                             "title": (e.get("title") or "")[:140]})
        if r.get("layer") == "state_expressway":
            for f in d.sx_facts:
                if f["project_key"] == rid and f["field"] == "opened":
                    hits.append({"type": "opened", "date": _loads(f["value"], f["value"]), "scope": "whole",
                                 "source": f["source"], "url": f.get("source_url")})
        if kind == "metro_line":
            for f in d.metro_facts:
                if f["subject"] == f"line:{r['native_id']}" and f["field"] in ("opened", "operational_km"):
                    v = _loads(f["value"], {}) or {}
                    if f["field"] == "operational_km" and not (v.get("number") or 0) > 0:
                        continue
                    hits.append({"type": f["field"], "date": f.get("as_of"), "scope": "section", "value": v,
                                 "source": f["source"], "url": f.get("source_url")})
            # only stations of this line alone: an interchange station is open for its other line
            open_st = [s["name"] for s in d.metro_stations if s["lines"] == [r["native_id"]] and s["status"] == "open"]
            if open_st:
                hits.append({"type": "osm_stations_open", "date": None, "scope": "section", "count": len(open_st),
                             "stations": open_st[:8], "source": "metro_osm",
                             "url": "https://www.openstreetmap.org/"})
        if kind == "rail_project":
            ls = sorted((f for f in d.rail_facts if f["project_key"] == rid and f["field"] == "list_status"),
                        key=lambda f: f.get("as_of") or "")
            if ls and _loads(ls[-1]["value"]) == "completed" and st in ("under_construction", "sanctioned"):
                hits.append({"type": "completion", "date": ls[-1].get("as_of"), "scope": "whole",
                             "source": ls[-1]["source"], "url": ls[-1].get("source_url"),
                             "title": "newest Parliament answer lists it as completed"})
        name = disp_name(r)
        # an opening dated before the package was even awarded is about another work (a mis-linked document)
        awarded = to_date(r.get("loa_date")) or to_date(r.get("appointed_date"))
        early = [h for h in hits if awarded and to_date(str(h.get("date") or "")) and
                 to_date(str(h["date"])) < awarded]
        hits = [h for h in hits if h not in early]
        if early:
            out.append(Finding("status_freshness", "event_before_award", pub, kind, name, 40,
                               f"{len(early)} 'opened' item(s) dated before this package's LoA {r.get('loa_date')}: "
                               "probably linked to another project",
                               {"loa_date": r.get("loa_date"), "status": st,
                                "events": [{k: h.get(k) for k in ("type", "date", "source", "url", "title")} for h in early[:6]],
                                "sources": _sources(*[_src(h.get("url"), h["source"], str(h.get("date") or ""))
                                                      for h in early[:6]])},
                               "Unlink these documents from this package (they describe an earlier work)."))
        if kind == "project" and any(RM.opening_shown(e, today) for e in ev_by.get(pub, [])):
            # the page already leads with a firm opening or completion (road_milestones.opening_shown): nothing to do
            covered.add(pub)
            continue
        base = {"status": st, "status_raw": r.get("status_raw"), "progress_pct": r.get("physical_pct"),
                "scheduled_completion": r.get("scheduled_completion_date"), "agency": r.get("agency"),
                "snapshot": r.get("last_seen")}
        if hits:
            def score(h):
                s = 85 if h["source"] in OFFICIAL_SOURCES else 70
                if h.get("scope") == "section":
                    s -= 15
                if h["type"] == "osm_stations_open":
                    s = 55
                return s
            sev = max(score(h) for h in hits)
            if st == "not_published":
                sev -= 30
            elif st == "terminated":
                sev -= 15
            if any(h["source"] == "curated" for h in hits):
                base["note"] = "a curated correction already records the opening; the status label still follows the source"
            dates = sorted(str(h["date"]) for h in hits if h.get("date"))
            out.append(Finding("status_freshness", "opened_evidence", pub, kind, name, sev,
                               f"shown as {st} but {len(hits)} source item(s) say it opened"
                               + (f" (earliest {dates[0]})" if dates else ""),
                               {**base, "opened_evidence": hits[:8],
                                "sources": _sources(_src(registry_url(r), "registry status"),
                                                    *[_src(h.get("url"), h["source"], str(h.get("date") or "")) for h in hits[:8]])},
                               "Re-check the status against the opening sources; if confirmed, add a status override / "
                               "correction and tell the agency's data owner."))
        pct = r.get("physical_pct")
        sched = to_date(r.get("scheduled_completion_date"))
        if st == "under_construction" and pct is not None and pct >= 95 and sched and (today - sched).days > 183:
            months = months_between(sched, today)
            last_change = _versions_since(d, rid, "physical_pct")
            out.append(Finding("status_freshness", "progress_overdue", pub, kind, name, 45 + min(35, months),
                               f"being built at {pct:g} % with scheduled completion {r['scheduled_completion_date']} "
                               f"({months:.0f} months ago)",
                               {**base, "months_overdue": round(months, 1),
                                "progress_last_changed": last_change or f"not since first seen {r.get('first_seen')}",
                                "sources": _sources(_src(registry_url(r), "registry progress / schedule"))},
                               "Search PIB / news for the stretch's opening; it is probably open or complete."))
    # corridor-level openings vs packages still being built
    for e in d.events:
        ed = to_date(e.get("event_date"))
        if e.get("entity_kind") != "corridor" or e["event_type"] not in ("opened", "inauguration") \
                or e.get("date_kind") != "actual" or e.get("scope") != "whole" or not ed or ed > today:
            continue
        c = d.corridors.get(e["entity_id"])
        if not c:
            continue
        for m in c["members"]:
            r = d.registry.get(m["registry_id"])
            appointed = to_date(r.get("appointed_date")) if r else None
            if r and r.get("status_key") == "under_construction" and (r.get("physical_pct") or 0) >= 90 \
                    and m.get("role") == "works" and (not appointed or appointed < ed) and r["public_id"] not in covered:
                out.append(Finding("status_freshness", "corridor_opened", r["public_id"], "project", disp_name(r), 50,
                                   f"{c['name']} reported opened ({e['event_date']}, {e['source']}); this package is "
                                   f"still being built at {r['physical_pct']:g} %",
                                   {"status": r["status_key"], "progress_pct": r["physical_pct"], "corridor": c["id"],
                                    "event": {"type": e["event_type"], "date": e["event_date"], "title": e.get("title")},
                                    "sources": _sources(_src(DL_URL, "NHAI Data Lake"),
                                                        _src(e.get("source_url"), e["source"], e["event_date"]))},
                                   "Check whether this package is part of the opened stretch."))
    d.skipped["status_freshness"] = sorted(covered)
    return out


_GREENFIELD = re.compile(r"green\s*field|new\s+alignment|access[\s-]+controlled|expressway", re.I)
_WIDENING = re.compile(r"\b(?:six|eight|6|8)\s*-?\s*lan|widening|\b4\s*(?:to|/)\s*6\b|strengthen|upgradation|up-gradation|"
                       r"rehabilitation|improvement|balance\s+work|\bO\s*&\s*M\b|maintenance|flyover|\bROB\b|\bVUP\b|"
                       r"service\s+road|bridge", re.I)


def check_tolling_vs_status(d: AuditData) -> list[Finding]:
    """A fee plaza is listed on a package (IHMCL's list of NH fee plazas, `tolling` events of sources/ihmcl_plazas.py)
    while the package is shown as being built, awarded or approved. A flag for a person, never a status change:
    - tolled_new_road: the package's name says greenfield / new alignment / expressway: a plaza there means traffic
      is running on the new road (the status is probably stale);
    - tolled_not_open: nothing in the name says which: check;
    - tolled_widening: the name says widening / six-laning / strengthening / a structure: the existing road stays
      tolled while it is worked on, so the plaza says little (listed for completeness, low severity).
    Weak plaza-to-package links score lower; a plaza first listed before the package's own LoA is about the old road."""
    out: list[Finding] = []
    by: dict[str, list[dict]] = defaultdict(list)
    for e in d.events:
        if e["event_type"] == "tolling":
            by[e["entity_id"]].append(e)
    pub_to_rid = {r.get("public_id") or rid: rid for rid, r in d.registry.items()}
    for pub, evs in by.items():
        r = d.registry.get(pub_to_rid.get(pub, ""))
        if not r:
            continue
        st = r.get("status_key") or "not_published"
        if st not in ("under_construction", "awarded_not_started", "approved_not_awarded"):
            continue
        name = disp_name(r)
        text = f"{r.get('name') or ''} {r.get('package_name') or ''} {r.get('project_type') or ''}"
        firm = [e for e in evs if (e.get("confidence") or 0) >= 0.85]
        awarded = to_date(r.get("loa_date")) or to_date(r.get("appointed_date"))
        first = min((str(e.get("event_date")) for e in evs if e.get("event_date")), default=None)
        if _GREENFIELD.search(text) and not _WIDENING.search(text):
            rule, sev = "tolled_new_road", 70
        elif _WIDENING.search(text):
            rule, sev = "tolled_widening", 25
        else:
            rule, sev = "tolled_not_open", 50
        if not firm:
            sev -= 15
        pct = r.get("physical_pct")
        if rule != "tolled_widening" and pct is not None and pct >= 90:
            sev += 10
        if st != "under_construction":
            sev += 5  # tolled, yet not even started in the registry
        plazas = [re.sub(r"^Fee plaza listed on this stretch:\s*", "", e.get("title") or "") for e in evs]
        out.append(Finding(
            "tolling_vs_status", rule, pub, kind_of(r), name, sev,
            f"shown as {st}" + (f" at {pct:g} %" if pct is not None else "") + f" but {len(evs)} fee plaza(s) are "
            f"listed on it ({', '.join(plazas[:3])}{'…' if len(plazas) > 3 else ''}; first listed {first})",
            {"status": st, "status_raw": r.get("status_raw"), "progress_pct": pct, "loa_date": r.get("loa_date"),
             "appointed_date": r.get("appointed_date"), "scheduled_completion": r.get("scheduled_completion_date"),
             "agency": r.get("agency"), "link": "accepted" if firm else "weak",
             "plazas": [{"plaza": p, "first_listed": e.get("event_date"), "confidence": e.get("confidence")}
                        for p, e in zip(plazas[:8], evs[:8])],
             "listed_before_award": bool(awarded and first and to_date(first) and to_date(first) < awarded),
             "sources": _sources(_src(registry_url(r), "registry status"),
                                 *[_src(e.get("source_url"), e["source"], str(e.get("event_date") or "")) for e in evs[:3]])},
            {"tolled_new_road": "Search PIB / news / the fee notification for this stretch's opening; if confirmed, add "
                                "a curated correction (the status label still follows the source).",
             "tolled_not_open": "Check whether the plaza stands on this package's new carriageway or on the existing "
                                "road, then look for an opening source.",
             "tolled_widening": "No action unless another source says the widened road is open: the existing road is "
                                "tolled while it is worked on."}[rule]))
    return out


def _company_names(d: AuditData) -> dict[str, str]:
    return {c["key"]: c.get("name") or c["key"] for c in d.contractors if c.get("key")}


ANCILLARY = re.compile(r"maint[ae]nance|\bO\s*&\s*M\b|operation\s*(?:&|and)?\s*maint|repair|incident\s+management|"
                       r"strengthen|additional\s+structure|road\s+safety|black\s*spot|toll|wayside|renewal|\bIRQP\b|"
                       r"crash|lighting|signage|plantation|horticultur|beautif|underpass|\b[LP]?VUP\b|\bFOB\b|"
                       r"foot\s*over|service\s+road|drain|slope\s+protection|landslide|emergency|restoration|flood|"
                       r"damage|multipurpose\s+facilit|improvement\s+of\s+geometrics|junction|\bROB\b|\bRUB\b|"
                       r"rectification|consultan|supervision|survey|\bDPR\b|annual", re.I)
UNFINISHED = ("terminated", "under_construction", "awarded_not_started", "approved_not_awarded", "not_published")


def check_award_vs_datalake(d: AuditData) -> list[Finding]:
    """Award sources vs the NHAI Data Lake, for packages the award row / filing is linked to (link_status accepted):
    - reaward: an award (NHAI list or company LoA / appointed date) for "balance work", or dated >= 6 months after the
      Data Lake's LoA date, while the Data Lake still shows the old award (or "terminated");
    - l1_retender: a company declared L1 for balance work / a re-tender of the package;
    - termination: a company's termination disclosure the Data Lake does not show;
    - balance_for_award: NHAI's newest balance-for-award list carries "balance work" for a package the Data Lake shows
      as awarded / being built (the contract was terminated and is being re-let);
    - newer_loa_mis: NHAI's newest under-implementation list gives an LoA >= 6 months newer than the Data Lake's;
    - contractor_differs: the newest award (filing company) is not the contractor in NHAI's lists, or NHAI's own lists
      name different contractors (with a newer LoA) for the package over time;
    - balance_after_completion: a "balance work" award for a package the Data Lake calls complete / open.
    Only packages the Data Lake shows as unfinished (terminated, being built, awarded, approved) count as re-awards;
    awards for O&M, repairs, safety, structures, consultancy and the like (ANCILLARY), or linked to such a record, are
    separate works on a finished road and are skipped."""
    out: list[Finding] = []
    names = _company_names(d)
    mis: dict[str, list[dict]] = defaultdict(list)
    for row in d.award_rows:
        if row.get("link_status") == "accepted":
            mis[row["entity_id"]].append(row)

    def dl_ev(r):
        return {"datalake": {"status": r.get("status_key"), "loa_date": r.get("loa_date"),
                             "appointed_date": r.get("appointed_date"), "progress_pct": r.get("physical_pct"),
                             "contractor": r.get("contractor") or None}}

    def doc_url(doc_id):
        return (d.award_docs.get(doc_id) or {}).get("url")

    for it in d.award_items:
        if it.get("link_status") != "accepted" or it.get("entity_kind") != "project":
            continue
        r = d.by_public.get(it["entity_id"])
        if not r:
            continue
        # an appointed date is compared with the Data Lake's appointed date (it naturally follows the LoA by months)
        if it["event_type"] == "appointed_date":
            old, slack = to_date(r.get("appointed_date")), 6
            if not old and to_date(r.get("loa_date")):
                old, slack = to_date(r.get("loa_date")), 18  # no appointed date in the Data Lake: allow the usual lag
        else:
            old, slack = to_date(r.get("loa_date")), 6
        new = to_date(it.get("event_date"))
        who = it.get("contractor") or names.get(it.get("company"), it.get("company")) or "?"
        newer = bool(old and new and months_between(old, new) >= slack)
        # a balance-work award the Data Lake already carries (same date) is not news
        bw_new = bool(it.get("balance_work") and (not old or not new or months_between(old, new) >= 1))
        ev = {**dl_ev(r), "award": {"type": it["event_type"], "date": it.get("event_date"), "who": who,
                                    "value_cr": it.get("value_cr"), "balance_work": bool(it.get("balance_work")),
                                    "source": it["source"], "text": (it.get("project") or "")[:200]},
              "sources": _sources(_src(doc_url(it.get("doc_id")), f"{it['source']} ({who})", it.get("event_date")),
                                  _src(DL_URL, "NHAI Data Lake"))}
        dl_shows = r.get("status_key")
        if ANCILLARY.search(it.get("project") or "") or ANCILLARY.search(disp_name(r)):
            continue
        if it["event_type"] in ("award", "appointed_date") and bw_new and dl_shows not in UNFINISHED:
            out.append(Finding("award_vs_datalake", "balance_after_completion", r["public_id"], "project", disp_name(r),
                               50, f"balance-work {it['event_type']} {it.get('event_date') or '?'} to {who}; "
                               f"Data Lake: {dl_shows}, LoA {r.get('loa_date') or '?'}", ev,
                               "Check whether the package was terminated before completion; the Data Lake may show the "
                               "balance-work contract's completion or be stale."))
        elif it["event_type"] in ("award", "appointed_date") and (bw_new or newer) and dl_shows in UNFINISHED:
            sev = 80 if (bw_new or dl_shows == "terminated") else 70
            out.append(Finding("award_vs_datalake", "reaward", r["public_id"], "project", disp_name(r), sev,
                               f"{it['event_type']} {it.get('event_date') or '?'} to {who}"
                               + (" (balance work)" if it.get("balance_work") else "")
                               + f"; Data Lake: LoA {r.get('loa_date') or '?'}, {dl_shows}", ev,
                               "Record the re-award (event + contractor) and show it; the Data Lake row is stale."))
        elif it["event_type"] == "bid_l1" and (bw_new or newer) and dl_shows in UNFINISHED:
            out.append(Finding("award_vs_datalake", "l1_retender", r["public_id"], "project", disp_name(r), 65,
                               f"{who} declared L1 {it.get('event_date') or '(undated)'}"
                               + (" for balance work" if it.get("balance_work") else "") + f"; Data Lake: {dl_shows}",
                               ev, "Show the re-tender as in progress; watch for the LoA."))
        elif it["event_type"] == "termination" and dl_shows != "terminated":
            out.append(Finding("award_vs_datalake", "termination", r["public_id"], "project", disp_name(r), 75,
                               f"termination disclosed by {who} ({it.get('event_date') or '?'}); Data Lake: {dl_shows}",
                               ev, "Verify the termination and record it; the package will need a re-tender."))
    # NHAI's newest lists
    latest: dict[str, str] = {}
    for doc in d.award_docs.values():
        if doc.get("status") == "ok" and doc.get("kind") in ("balance_for_award", "under_implementation") \
                and doc.get("status_as_on"):
            latest[doc["kind"]] = max(latest.get(doc["kind"], ""), doc["status_as_on"])
    for rid_pub, rows in mis.items():
        r = d.by_public.get(rid_pub)
        if not r or ANCILLARY.search(disp_name(r)):
            continue
        rows = [x for x in rows if not ANCILLARY.search(x.get("project") or "")]
        for row in rows:
            if row["list_kind"] == "balance_for_award" and row.get("balance_work") \
                    and row.get("status_as_on") == latest.get("balance_for_award") \
                    and r.get("status_key") not in ("terminated", "approved_not_awarded"):
                first = min((x["status_as_on"] for x in rows if x["list_kind"] == "balance_for_award"
                             and x.get("balance_work") and x.get("status_as_on")), default=None)
                out.append(Finding("award_vs_datalake", "balance_for_award", r["public_id"], "project", disp_name(r), 75,
                                   f"NHAI's balance-for-award list (as on {row['status_as_on']}, first {first}) re-lets "
                                   f"its balance work; Data Lake: {r.get('status_key')}",
                                   {**dl_ev(r), "list_row": (row.get("project") or "")[:200],
                                    "sources": _sources(_src(row.get("url"), "NHAI MIS balance for award",
                                                             row.get("status_as_on")), _src(DL_URL, "NHAI Data Lake"))},
                                   "Show the package as terminated / re-tendering; find the termination date."))
            if row["list_kind"] == "under_implementation" and row.get("status_as_on") == latest.get("under_implementation") \
                    and r.get("status_key") in UNFINISHED:
                old, new = to_date(r.get("loa_date")), to_date(row.get("loa_date"))
                if old and new and months_between(old, new) >= 6:
                    out.append(Finding("award_vs_datalake", "newer_loa_mis", r["public_id"], "project", disp_name(r), 70,
                                       f"NHAI's under-implementation list: LoA {row['loa_date']} to "
                                       f"{row.get('contractor') or '?'}; Data Lake LoA {r.get('loa_date')}",
                                       {**dl_ev(r), "list_row": {"loa_date": row.get("loa_date"),
                                                                 "contractor": row.get("contractor"),
                                                                 "cost_cr": row.get("cost_cr")},
                                        "sources": _sources(_src(row.get("url"), "NHAI MIS under implementation",
                                                                 row.get("status_as_on")), _src(DL_URL, "NHAI Data Lake"))},
                                       "Record the newer award; the Data Lake LoA is from the earlier contract."))
        # contractors over time in NHAI's own lists (not balance-for-award: its column is the consultant)
        named = sorted(((x.get("status_as_on") or x.get("report_month") or "", x.get("contractor"), x.get("loa_date"),
                         x.get("url")) for x in rows if x["list_kind"] != "balance_for_award" and x.get("contractor")),
                       key=lambda t: t[0])
        distinct = []
        for t in named:
            if not distinct or not (name_tokens(t[1]) & name_tokens(distinct[-1][1])):
                if distinct and (t[2] or "") <= (distinct[-1][2] or ""):
                    continue  # another contractor without a newer LoA: a different work on the same record
                distinct.append(t)
        if len(distinct) >= 2 and r.get("status_key") in UNFINISHED:
            out.append(Finding("award_vs_datalake", "contractor_differs", r["public_id"], "project", disp_name(r), 60,
                               "NHAI's lists name " + " → ".join(f"{t[1]} ({t[0]})" for t in distinct[-3:]),
                               {**dl_ev(r), "contractors": [{"as_of": t[0], "contractor": t[1], "loa": t[2]} for t in distinct],
                                "sources": _sources(*[_src(t[3], "NHAI MIS list", t[0]) for t in distinct[-3:]])},
                               "Confirm the change of contractor (termination + re-award) and record it."))
    # filing company vs NHAI list contractor
    for it in d.award_items:
        if it.get("source") != "exchange_filing" or it.get("link_status") != "accepted" \
                or it["event_type"] not in ("award", "appointed_date") or it.get("entity_kind") != "project":
            continue
        r = d.by_public.get(it["entity_id"])
        rows = [x for x in mis.get(it["entity_id"], []) if x["list_kind"] != "balance_for_award" and x.get("contractor")
                and not ANCILLARY.search(x.get("project") or "")]
        if not r or not rows or ANCILLARY.search(it.get("project") or "") or ANCILLARY.search(disp_name(r)):
            continue
        comp = names.get(it.get("company"), it.get("company") or "")
        last = sorted(rows, key=lambda x: x.get("status_as_on") or "")[-1]
        if not (name_tokens(comp) & name_tokens(last["contractor"])) and (it.get("event_date") or "") > (last.get("loa_date") or ""):
            out.append(Finding("award_vs_datalake", "contractor_differs", r["public_id"], "project", disp_name(r), 65,
                               f"{comp} filed an {it['event_type']} on {it.get('event_date')}; NHAI's list "
                               f"({last.get('status_as_on')}) names {last['contractor']}",
                               {**dl_ev(r), "filing": {"company": comp, "date": it.get("event_date"),
                                                       "balance_work": bool(it.get("balance_work"))},
                                "nhai_list": {"contractor": last["contractor"], "loa_date": last.get("loa_date"),
                                              "as_of": last.get("status_as_on")},
                                "sources": _sources(_src(doc_url(it.get("doc_id")), f"filing ({comp})", it.get("event_date")),
                                                    _src(last.get("url"), "NHAI MIS list", last.get("status_as_on")))},
                               "Record the new contractor; NHAI's lists and the Data Lake still show the old one."))
    return out


NOT_A_PACKAGE = re.compile(r"maint[ae]nance|\bO\s*&\s*M\b|operation\s*(?:&|and)?\s*maint|incident\s+management|"
                           r"consultan|supervision|\bDPR\b|survey|lighting|toll\s+plaza|wayside|plantation|"
                           r"horticultur|annual|repair", re.I)
SPOT_WORK = re.compile(r"black\s*spot|safety|standalone|landslide|remedial|underpass|\b[LP]?VUP\b|\bVOP\b|"
                       r"elevated|structures?\b|flyover|junction|culvert|river\s+cut|erosion|\bROB\b|\bFOB\b", re.I)
HIGHWAY_WORK = re.compile(r"\b[2468]\s*-?\s*L\b|\b(?:two|four|six|eight)[\s-]*lan|laning|green\s*field|widening|"
                          r"upgradation|access[\s-]*controlled", re.I)
_PLACE_WORD = re.compile(r"\b[A-Z][a-z]{3,}\b")
_COMMON = {"Construction", "Four", "Lane", "Lanes", "Laning", "Six", "Eight", "Two", "Strengthening", "Upgradation",
           "Existing", "Highway", "Section", "State", "Gujarat", "Package", "Balance", "Work", "Works", "From", "With",
           "Paved", "Shoulder", "Shoulders", "Development", "Improvement", "Green", "Field", "Greenfield", "Village",
           "District", "Taluka", "Bypass", "Road", "Mode", "Hybrid", "Annuity", "Expressway", "Corridor", "Phase",
           "Rehabilitation", "Widening", "Configuration", "Bridge", "Major", "Minor", "Junction", "Under", "Pass",
           "Flyover", "Including", "Capital", "Total", "Length", "Design", "Chainage", "Near", "Starting", "Ending"}


def check_award_list_unmatched(d: AuditData) -> list[Finding]:
    """NHAI's newest MIS lists (under implementation, awarded not started, awarded in the FY) name a work of at least
    Rs 50 crore or 10 km that is not O&M / repair / consultancy / DPR, and no registry package matched it (no
    candidate, a weak best candidate, or several equally good ones, as with a new upgrade of a finished stretch).
    NHAI says it is building (or about to build) it, but the site has no record of it, so its tender is likely missing
    too. The evidence counts our tenders whose title names the same NH and one of the row's place names."""
    out: list[Finding] = []
    tender_by_nh: dict[str, list[dict]] = defaultdict(list)
    for t in d.tenders.values():
        for n in nh_from_name(t.get("title")):
            tender_by_nh[n].append(t)
    seen: set[str] = set()
    for row in sorted(d.award_rows_latest_unlinked, key=lambda r: r.get("list_kind") != "under_implementation"):
        if row.get("list_kind") not in ("under_implementation", "awarded_not_started", "awarded_in_fy"):
            continue
        text = row.get("project") or ""
        if NOT_A_PACKAGE.search(text) or not ((row.get("cost_cr") or 0) >= 50 or (row.get("length_km") or 0) >= 10):
            continue
        key = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()[:160]
        if key in seen:
            continue
        seen.add(key)
        nhs, _, _ = parse_nh(row.get("nh"))
        nhs = nhs or nh_from_name(text)
        places = {w for w in _PLACE_WORD.findall(text) if w not in _COMMON}
        cands = [t for n in nhs for t in tender_by_nh.get(n, [])
                 if places & set(_PLACE_WORD.findall(t.get("title") or ""))]
        sev = (60 if row["list_kind"] == "under_implementation" else 55) + min(15, (row.get("cost_cr") or 0) / 100)
        if SPOT_WORK.search(text) and not HIGHWAY_WORK.search(text):
            sev -= 15  # a spot job (blackspot, underpass, elevated stretch): a gap, but not a missing highway
        eid = "nhai-mis:" + hashlib.sha1(key.encode()).hexdigest()[:12]
        out.append(Finding("award_list_unmatched", row["list_kind"], eid, "award_row", text[:200], sev,
                           f"NHAI's {row['list_kind'].replace('_', ' ')} list ({row.get('status_as_on')}) has this work"
                           f" (LoA {row.get('loa_date') or '?'}, Rs {row.get('cost_cr') or '?'} cr, "
                           f"{row.get('length_km') or '?'} km, {row.get('contractor') or '?'}); no package of ours "
                           f"matches it ({(row.get('unlinked_reason') or 'unlinked')[:80]})",
                           {"list_row": {k: row.get(k) for k in ("list_kind", "status_as_on", "nh", "length_km", "loa_date",
                                                                 "appointed_date", "cost_cr", "contractor", "states")},
                            "unlinked_reason": row.get("unlinked_reason"),
                            "tenders_same_nh_and_place": [{"id": t["tender_id"], "title": (t.get("title") or "")[:140],
                                                           "published": t.get("published_at")} for t in cands[:5]],
                            "sources": _sources(_src(row.get("url"), f"NHAI MIS {row['list_kind']}",
                                                     row.get("status_as_on")))},
                           "Add the work as a package (it is missing from the Data Lake) or link it to the right one; "
                           "look for its tender on CPPP / NHAI."))
    return out


def check_terminated_no_retender(d: AuditData) -> list[Finding]:
    """Packages the Data Lake shows as terminated, or whose balance work is on NHAI's balance-for-award list, with no
    later tender (tender links), award / L1 (award items) or re-tender / award event in the DB. "Later" means after
    the termination when the snapshots saw it, else after the original LoA. CPPP tenders are held only from
    2026-11, so an older re-tender can be missing: the next step says to look."""
    out: list[Finding] = []
    links = _links_by_entity(d)
    bfa: dict[str, dict] = {}
    for row in d.award_rows:
        if row["list_kind"] == "balance_for_award" and row.get("balance_work") and row.get("link_status") == "accepted":
            prev = bfa.get(row["entity_id"])
            if not prev or (row.get("status_as_on") or "") > (prev.get("status_as_on") or ""):
                bfa[row["entity_id"]] = row
    ev_by: dict[str, list[dict]] = defaultdict(list)
    for e in d.events:
        ev_by[e["entity_id"]].append(e)
    items_by: dict[str, list[dict]] = defaultdict(list)
    for it in d.award_items:
        if it.get("link_status") == "accepted":
            items_by[it["entity_id"]].append(it)
    cands = {rid: r for rid, r in d.registry.items() if r.get("status_key") == "terminated"}
    for pub in bfa:
        r = d.by_public.get(pub)
        if r:
            cands[r["id"]] = r
    for rid, r in cands.items():
        pub = r["public_id"]
        since = None
        for v in d.versions.get(rid, []):
            for ch in v["changes"]:
                if ch.get("field") == "status_key" and ch.get("new") == "terminated":
                    since = v.get("snapshot_date")
        lower = since or r.get("loa_date") or r.get("appointed_date") or "1900-01-01"
        later_tenders = [l["tender_id"] for l in links.get(rid, [])
                         if (d.tenders.get(l["tender_id"], {}).get("published_at") or "9999") >= lower]
        later_items = [f"{it['event_type']} {it.get('event_date') or ''}".strip() for it in items_by.get(pub, [])
                       if it["event_type"] in ("award", "bid_l1", "appointed_date")
                       and (it.get("event_date") or "9999") >= lower]
        later_events = [f"{e['event_type']} {e.get('event_date') or ''}" for e in ev_by.get(pub, [])
                        if e["event_type"] in ("retender", "award", "bid_l1") and (e.get("event_date") or "9999") >= lower]
        if later_tenders or later_items or later_events:
            continue
        b = bfa.get(pub)
        left = 100 - (r.get("physical_pct") or 0)
        sev = 50 + min(15, left / 5) + (10 if r.get("status_key") != "terminated" else 0)
        appointed = to_date(r.get("appointed_date"))
        if appointed:
            sev += min(10, months_between(appointed, d.today) / 12 * 3)
        out.append(Finding("terminated_no_retender", "no_later_tender", pub, "project", disp_name(r), sev,
                           f"{'terminated' if r.get('status_key') == 'terminated' else 'balance work for award'}"
                           f" at {r.get('physical_pct') if r.get('physical_pct') is not None else '?'} %; no tender, "
                           "award or re-tender in our data since " + lower,
                           {"status": r.get("status_key"), "progress_pct": r.get("physical_pct"),
                            "loa_date": r.get("loa_date"), "terminated_seen": since, "length_km": r.get("length_km"),
                            "balance_for_award_row": ({"as_on": b.get("status_as_on"), "text": (b.get("project") or "")[:160]}
                                                      if b else None),
                            "tender_links_any_date": len(links.get(rid, [])),
                            "sources": _sources(_src(DL_URL, "NHAI Data Lake"),
                                                _src(b.get("url"), "NHAI MIS balance for award", b.get("status_as_on")) if b else None)},
                           "Search CPPP / NHAI tenders for 'balance work' of this stretch (title, km range); link it, "
                           "or record that no re-tender has been published."))
    return out


def check_tender_coverage(d: AuditData) -> list[Finding]:
    """- no_tender: a package approved (not awarded), awarded (not started) or being built has no linked tender at all
      (any linker, accepted or in review). Approved ones rank highest: their tender should be live now;
    - org_shortfall: a portal organisation we include lists N tenders on the portal but we hold far fewer live ones
      (held < 80 % and at least 5 fewer); a transport-only org whose kept count is above what we hold;
    - portal_shortfall: a portal / corporation page selected N tenders on its last run (portal_status) but we hold far
      fewer live ones (same thresholds)."""
    out: list[Finding] = []
    links = _links_by_entity(d)
    for rid, r in d.registry.items():
        st = r.get("status_key")
        if st not in ("approved_not_awarded", "awarded_not_started", "under_construction", "approved_not_started"):
            continue
        if links.get(rid):
            continue
        if r.get("layer") == "state_expressway" and (r.get("attrs") or {}).get("kind") == "expressway":
            if any(x.startswith(rid + "/") and links.get(x) for x in d.registry):
                continue
        sev = {"approved_not_awarded": 35, "approved_not_started": 30, "awarded_not_started": 20}.get(st, 12)
        if (r.get("length_km") or 0) >= 50:
            sev += 5
        out.append(Finding("tender_coverage", "no_tender", r["public_id"], kind_of(r), disp_name(r), sev,
                           f"{st}, no tender linked", {"status": st, "agency": r.get("agency"),
                                                       "states": r.get("states"), "length_km": r.get("length_km"),
                                                       "loa_date": r.get("loa_date"),
                                                       "sources": _sources(_src(registry_url(r), "registry"))},
                           "Search the agency's tenders for this work (name, km range); for older awards the tender "
                           "predates our crawl."))
    held: Counter = Counter()
    held_by_source: Counter = Counter()
    for t in d.tenders.values():
        if t.get("status") == "live":
            held[(t.get("portal") or "", t.get("org") or "")] += 1
            held_by_source[t.get("source") or ""] += 1
    # the day each portal's org list was last read (a run that read no list, e.g. maintenance, saw no org)
    checked = {p["portal"]: (p.get("last_ok_at") or p.get("checked_at") or "")[:10] for p in d.portal_status}
    for o in d.portal_orgs:
        if o.get("decision") not in ("include", "transport_only", "umbrella"):
            continue
        if checked.get(o["portal"]) and (o.get("last_seen") or "") < checked[o["portal"]]:
            continue  # the org is no longer on the portal's list: its tenders were delisted with it
        h = held[(o["portal"], o["org"])]
        expect = o.get("tender_count") if o["decision"] == "include" else o.get("kept")
        if expect and h < 0.8 * expect and expect - h >= 5:
            out.append(Finding("tender_coverage", "org_shortfall", f"portal-org:{o['portal']}#{o['org']}", "portal_org",
                               f"{o['org']} ({o['portal']})", 40 + min(30, (expect - h) / 2),
                               f"portal lists {o.get('tender_count')}, we keep {o.get('kept')}, we hold {h} live",
                               {"portal": o["portal"], "decision": o["decision"], "listed": o.get("tender_count"),
                                "kept": o.get("kept"), "held_live": h, "last_seen": o.get("last_seen")},
                               "Re-crawl the org's listing; check paging and the org's include rule."))
    for p in d.portal_status:
        src = {"cppp": "cppp"}.get(p["portal"], p["portal"] if p["portal"] in ("gmrc", "punemetro", "cmrl")
                                   else f"gepnic_{p['portal']}")
        sel = p.get("tenders_selected") or 0
        h = held_by_source[src]
        if sel and h < 0.8 * sel and sel - h >= 5:
            out.append(Finding("tender_coverage", "portal_shortfall", f"portal:{p['portal']}", "portal",
                               p.get("name") or p["portal"], 45 + min(30, (sel - h) / 5),
                               f"last run selected {sel} of {p.get('tenders_total')} listed; we hold {h} live",
                               {"status": p.get("status"), "reason": p.get("reason"), "listed": p.get("tenders_total"),
                                "selected": sel, "held_live": h, "checked_at": p.get("checked_at"),
                                "sources": _sources(_src(p.get("app_url"), "portal"))},
                               "Check the last crawl log for this portal (paging, sessions, delisting)."))
    return out


def check_geometry(d: AuditData) -> list[Finding]:
    """Projects with no line on the map: no geometry from their source, no approximate route (corridor_routes) and,
    for metro lines, no OSM line. One finding per project (ranked by status and length) plus one per agency + state
    with the share and km without a line (10+ projects)."""
    out: list[Finding] = []
    tally: dict[tuple[str, str], dict] = defaultdict(lambda: {"n": 0, "no_line": 0, "km": 0.0, "km_no_line": 0.0,
                                                             "examples": []})
    for rid, r in d.registry.items():
        kind = kind_of(r)
        drawn = bool(r.get("has_geom")) or rid in d.approx_routes or \
            (kind == "metro_line" and r.get("native_id") in d.metro_geoms)
        if r.get("layer") == "state_expressway" and (r.get("attrs") or {}).get("kind") == "expressway_package":
            parent = rid.split("/")[0]
            drawn = drawn or bool(d.registry.get(parent, {}).get("has_geom"))
        st = (r.get("states") or ["(no state)"])[0]
        t = tally[(r.get("agency") or "?", st)]
        t["n"] += 1
        t["km"] += r.get("length_km") or 0
        if drawn:
            continue
        t["no_line"] += 1
        t["km_no_line"] += r.get("length_km") or 0
        if len(t["examples"]) < 5:
            t["examples"].append(r["public_id"])
        sev = 10 + (12 if r.get("status_key") in ("under_construction", "open_to_traffic", "partly_open",
                                                  "partly_commissioned") else 0) \
            + (8 if (r.get("length_km") or 0) >= 50 else 0)
        out.append(Finding("geometry", "no_line", r["public_id"], kind, disp_name(r), sev,
                           f"no line drawn ({r.get('agency')}, {st}, {r.get('status_key')}, "
                           f"{r.get('length_km') or '?'} km)",
                           {"agency": r.get("agency"), "state": st, "status": r.get("status_key"),
                            "length_km": r.get("length_km"), "geom_points": r.get("geom_points"),
                            "sources": _sources(_src(registry_url(r), "registry (no route published)"))},
                           "Draw an approximate route from the km range / end places, or find the alignment "
                           "(OSM, agency KML)."))
    for (agency, st), t in sorted(tally.items()):
        if t["n"] >= 10 and t["no_line"]:
            share = t["no_line"] / t["n"]
            out.append(Finding("geometry", "agency_state", f"agency:{agency}/{st}", "agency", f"{agency} in {st}",
                               20 + 40 * share, f"{t['no_line']} of {t['n']} records ({share:.0%}), "
                               f"{t['km_no_line']:.0f} of {t['km']:.0f} km, have no line",
                               {"agency": agency, "state": st, "records": t["n"], "no_line": t["no_line"],
                                "km": round(t["km"], 1), "km_no_line": round(t["km_no_line"], 1),
                                "examples": t["examples"]},
                               "Prioritise approximate routes for this agency / state."))
    return out


# blocked or unusable sources recorded in docs/research/*.md (not in any config table)
RESEARCH_BLOCKED = [
    ("MMRDA (roads, MTHL)", "mmrda.maharashtra.gov.in", "TLS certificate does not verify (incomplete chain); not fetched "
     "with verification off", "docs/research/state-expressways.md"),
    ("TNRDC", "tnrdc.com", "robots.txt Disallow: /", "docs/research/state-expressways.md"),
    ("Rajasthan DIPR search", "dipr.rajasthan.gov.in", "robots.txt disallows the search", "docs/research/state-expressways.md"),
    ("RSRDC, HSRDC, KRDCL, WBHDCL, Punjab PWD, GSRDC, TN DIPR", "(7 state road agencies)", "unreachable",
     "docs/research/state-expressways.md"),
    ("NSE announcements", "nseindia.com", "terms of use prohibit automated collection", "docs/research/award-sources.md"),
]
CADENCE_DAYS = {"sx_agency": 8, "nhai_awards": 8, "mospi_flash": 8, "metro_wiki": 40, "sx_osm": 35, "rail_osm": 35, "curated": 10_000,
                "enrich_probe": 10_000, "metro_osm": 40}  # metro_osm: the extract's age (a monthly download by hand)


def check_source_health(d: AuditData) -> list[Finding]:
    """Every source with its last successful fetch, fetches / errors / new rows in the last 30 days and last status:
    - failed: last status failed / error, or a daily.sh step FAILED in the last 7 days;
    - stale: last successful fetch older than the source's cadence (2 days; weekly / monthly sources longer);
    - error_rate: >= 20 % of the last 30 days' fetches failed (10+ fetches);
    - no_new_rows: fetched in the last 30 days but no new record (document, tender, fact, award) first seen;
    - stale_content: the source says its content was last modified more than a year ago;
    - maintenance: a tender portal served its maintenance notice on its last run;
    - blocked: blocked / skipped / robots / unsupported in source_status, portal_status, the configs (contractors,
      state-expressway agencies, metro tender pages) or docs/research (MSRDC, MMRDA, MPRDC, BSE, NSE ...)."""
    out: list[Finding] = []
    today = d.today
    st_by = {s["source"]: s for s in d.source_status}
    rows_by: Counter = Counter()
    for k, v in d.new_rows.items():
        rows_by[k.split(":", 1)[1]] += v
    rows_by["gepnic"] = sum(v for k, v in rows_by.items() if k.startswith("gepnic_"))
    names = set(st_by) | set(d.fetch_stats)
    for src in sorted(names):
        s = st_by.get(src, {})
        f = d.fetch_stats.get(src, {})
        last_ok = to_date(f.get("last_ok"))
        ev = {"status": s.get("status"), "detail": (s.get("detail") or "")[:240], "checked_at": s.get("checked_at"),
              "last_ok_fetch": f.get("last_ok"), "fetches_30d": f.get("fetches_30d"), "ok_30d": f.get("ok_30d"),
              "errors_30d": f.get("errors_30d"), "new_rows_30d": rows_by.get(src, 0)}
        status = (s.get("status") or "").lower()
        if status in ("blocked", "skipped", "error", "failed", "unreachable"):
            out.append(Finding("source_health", "blocked" if status in ("blocked", "skipped", "unreachable") else "failed",
                               f"source:{src}", "source", src, 60 if status in ("error", "failed") else 45,
                               f"last status {status}: {(s.get('detail') or '')[:120]}", ev,
                               "Re-check the source by hand; note the verdict in docs/research."))
        cad = CADENCE_DAYS.get(src, 2)
        if last_ok and (today - last_ok).days > cad:
            out.append(Finding("source_health", "stale", f"source:{src}", "source", src,
                               50 + min(25, (today - last_ok).days - cad),
                               f"last successful fetch {f['last_ok'][:10]} ({(today - last_ok).days} days ago)", ev,
                               "Check the source's step in the daily log; re-run it."))
        if (f.get("fetches_30d") or 0) >= 10 and (f.get("errors_30d") or 0) >= 0.2 * f["fetches_30d"]:
            out.append(Finding("source_health", "error_rate", f"source:{src}", "source", src, 45,
                               f"{f['errors_30d']} of {f['fetches_30d']} fetches failed in 30 days", ev,
                               "Look at the failing URLs in `fetches`; fix or record the block."))
        if (f.get("fetches_30d") or 0) > 0 and not rows_by.get(src) and src not in (
                "nhai_dl", "curated", "enrich_probe", "metro_osm", "rail_osm", "sx_osm", "egazette", "mospi", "cag", "bse"):
            out.append(Finding("source_health", "no_new_rows", f"source:{src}", "source", src, 35,
                               f"{f['fetches_30d']} fetches in 30 days, no new record first seen", ev,
                               "Check whether the parser still matches the source's pages."))
        m = re.findall(r"Last-Modified:?\s*(?:[a-z_]+\s+)?(\d{4}-\d{2}-\d{2})", s.get("detail") or "")
        if m and (today - to_date(max(m))).days > 365:
            out.append(Finding("source_health", "stale_content", f"source:{src}", "source", src, 55,
                               f"source content last modified {max(m)}", ev,
                               "Treat this source as a stale snapshot; find a fresher one."))
    for fs in d.failed_steps:
        out.append(Finding("source_health", "failed", f"step:{fs['step']}", "source", f"daily step {fs['step']}", 60,
                           f"daily.sh step {fs['step']} FAILED (exit {fs['exit']}) at {fs['at']}", fs,
                           f"Read {fs['log']} and fix the step."))
    for p in d.portal_status:
        if p.get("status") == "maintenance":
            out.append(Finding("source_health", "maintenance", f"portal:{p['portal']}", "portal",
                               p.get("name") or p["portal"], 40, (p.get("reason") or "portal under maintenance")[:160],
                               {"status": p["status"], "reason": p.get("reason"), "state": p.get("state"),
                                "checked_at": p.get("checked_at"), "last_ok_at": p.get("last_ok_at"),
                                "sources": _sources(_src(p.get("app_url"), "portal"))},
                               "Wait: the portal is tried again by every daily run; the site shows the last-read date."))
        elif p.get("status") in ("robots", "unsupported", "blocked"):
            out.append(Finding("source_health", "blocked", f"portal:{p['portal']}", "portal", p.get("name") or p["portal"],
                               45 if p.get("status") == "robots" else 40,
                               f"{p['status']}: {(p.get('reason') or '')[:140]}",
                               {"status": p["status"], "reason": p.get("reason"), "state": p.get("state"),
                                "last_ok_at": p.get("last_ok_at"), "tenders_listed": p.get("tenders_total"),
                                "sources": _sources(_src(p.get("app_url"), "portal"))},
                               "Find another route to these tenders (agency pages, CPPP) or record the gap on the site."))
    for a in d.sx_agencies:
        if not a.get("usable"):
            held = [r for r in d.registry.values() if r.get("agency") == a.get("key")]
            out.append(Finding("source_health", "blocked", f"agency:{a.get('key')}", "source",
                               a.get("name") or a.get("key"), 50 if held else 35,
                               f"agency site not read: {(a.get('note') or '')[:140]}",
                               {"site": a.get("site"), "records_held": len(held), "config": "config/state_expressways.toml",
                                "sources": _sources(_src(a.get("site"), "agency site"))},
                               "Facts for this agency come only from PIB / news; look for an alternative official page."))
    for c in d.contractors:
        if c.get("enabled") is False:
            out.append(Finding("source_health", "blocked", f"filings:{c.get('key')}", "source", c.get("name") or c["key"], 30,
                               f"filings not read: {(c.get('verdict') or '')[:140]}",
                               {"site": c.get("site"), "config": "config/contractors.toml"},
                               "Awards won by this company reach us only through NHAI's lists."))
    for p in d.metro_pages:
        if str(p.get("status") or "").startswith("covered"):
            continue  # its tenders are held from another portal
        if p.get("enabled") is False or (p.get("status") and not str(p.get("status")).startswith("usable")):
            out.append(Finding("source_health", "blocked", f"metro-page:{p.get('key')}", "source", p.get("name") or p["key"],
                               35, f"tender page not crawled: {p.get('status')}: {(p.get('note') or '')[:120]}",
                               {"site": p.get("site"), "config": "config/metro_tender_pages.toml"},
                               "This corporation's tenders are held only if another portal lists them."))
    for name, host, why, doc in RESEARCH_BLOCKED:
        out.append(Finding("source_health", "blocked", f"research:{host}", "source", name, 35, f"blocked: {why}",
                           {"host": host, "documented_in": doc}, "Re-check periodically; note any change in the doc."))
    return out


def nh_index(d: AuditData, official: set[str] | None = None) -> dict:
    """NH number -> our records (NHAI / MoRTH / NHIDCL). `by_field`: from the NH field;
    `by_name`: from the record's name when its field gives no number (only numbers in the official list, when one is
    given, since names often carry pre-2010 numbers); `by_report`: neither gives one, MoSPI's Flash Report does
    (`nh_report`, page_status); `by_nh`: all three."""
    by_field: dict[str, list[str]] = defaultdict(list)
    by_name: dict[str, list[str]] = defaultdict(list)
    by_report: dict[str, list[str]] = defaultdict(list)
    status_by_agency: dict[str, Counter] = defaultdict(Counter)
    examples: dict[tuple[str, str], list[str]] = defaultdict(list)
    rec_nhs: dict[str, list[str]] = {}
    for rid, r in d.registry.items():
        if r.get("agency") not in ROAD_AGENCIES:  # state expressways are not NHs
            continue
        nhs, nes, status = parse_nh(r.get("nh"))
        status_by_agency[r["agency"]][status] += 1
        if status != "ok" and len(examples[(r["agency"], status)]) < 5:
            examples[(r["agency"], status)].append(f"{r['public_id']}: {r.get('nh')!r}")
        for nh in nhs:
            by_field[nh].append(rid)
        named = []
        if not nhs and not nes:
            named = [n for n in nh_from_name(r.get("name")) if official is None or n in official]
            for nh in named:
                by_name[nh].append(rid)
        reported = []
        if not nhs and not nes and not named:
            reported = list(r.get("nh_report") or [])
            for nh in reported:
                by_report[nh].append(rid)
        rec_nhs[rid] = nhs or named or reported
    by_nh: dict[str, list[str]] = defaultdict(list)
    for src in (by_field, by_name, by_report):
        for k, v in src.items():
            by_nh[k].extend(v)
    return {"by_nh": by_nh, "by_field": by_field, "by_name": by_name, "by_report": by_report, "rec_nhs": rec_nhs,
            "status_by_agency": status_by_agency, "examples": examples}


def _state_share(r: dict) -> dict[str, float]:
    sts = r.get("states") or []
    km = r.get("length_km") or 0
    return {s: km / len(sts) for s in sts} if sts else {}


def official_nhs(nh_list: dict) -> tuple[dict[str, dict], dict[str, float], dict]:
    """config/nh_list.toml -> (NH number -> {number, km, km_basis, route, states [{state, km}], lists}, state -> official
    km, the source used for numbers). Numbers: MoRTH Annual Report 2024-25 Appendix-2 ([[supplement_state]], as on
    31.12.2024) when present, else the 2019 'Details of National Highways' list ([[nh]]); per-NH km and route always
    come from the 2019 list (the newer one gives only state totals). NE-n expressways are kept apart (prefix NE)."""
    old = {str(e["number"]).upper(): e for e in nh_list.get("nh", [])}
    sup = nh_list.get("supplement_state") or []
    out: dict[str, dict] = {}
    state_km: dict[str, float] = {}
    if sup:
        src = nh_list.get("supplement") or {}
        for row in sup:
            state_km[row["state"]] = float(row.get("km") or 0)
            for n in row.get("nh") or []:
                n = str(n).upper()
                e = out.setdefault(n, {"number": n, "states": [], "lists": ["2024-25"]})
                km = next((float(x.get("km") or 0) for x in (old.get(n) or {}).get("states") or []
                           if x["state"] == row["state"]), None)
                e["states"].append({"state": row["state"], "km": km})
        for n, e in out.items():
            o = old.get(n)
            e["km"] = float(o["km"]) if o and o.get("km") is not None else None
            e["km_basis"] = "2019 list" if o else "not in the 2019 list (declared later): km unknown"
            e["route"] = (o or {}).get("route")
            if o:
                e["lists"].append("2019")
    else:
        src = nh_list.get("source") or {}
        for n, o in old.items():
            out[n] = {"number": n, "km": o.get("km"), "km_basis": "2019 list", "route": o.get("route"),
                      "states": o.get("states") or [], "lists": ["2019"]}
            for x in o.get("states") or []:
                state_km[x["state"]] = state_km.get(x["state"], 0) + float(x.get("km") or 0)
    return out, state_km, src


def nh_summary(d: AuditData) -> dict | None:
    """Headline numbers for the NH coverage check (None without config/nh_list.toml)."""
    if not d.nh_list:
        return None
    official, official_state_km, src = official_nhs(d.nh_list)
    idx = nh_index(d, set(official) | {str(e["number"]).upper() for e in d.nh_list.get("nh", [])})
    by_nh = idx["by_nh"]
    numbered = {n: e for n, e in official.items() if not n.startswith("NE")}
    expressways = {n: e for n, e in official.items() if n.startswith("NE")}
    ours_ne = {nh for r in d.registry.values() for nh in parse_nh(r.get("nh"))[1]}
    missing = [e for n, e in numbered.items() if not by_nh.get(n)]
    old_only = [str(e["number"]).upper() for e in d.nh_list.get("nh", [])
                if str(e["number"]).upper() not in official and not str(e["number"]).upper().startswith("NE")]
    ours_km: Counter = Counter()
    ours_km_line: Counter = Counter()
    pair_km: Counter = Counter()       # (nh, state) -> our km
    pair_km_line: Counter = Counter()
    for rid, nhs in idx["rec_nhs"].items():
        r = d.registry[rid]
        if not nhs and not parse_nh(r.get("nh"))[1]:
            continue
        drawn = bool(r.get("has_geom")) or rid in d.approx_routes
        for st, km in _state_share(r).items():
            ours_km[st] += km
            if drawn:
                ours_km_line[st] += km
            for nh in nhs:
                pair_km[(nh, st)] += km / len(nhs)
                if drawn:
                    pair_km_line[(nh, st)] += km / len(nhs)
    # capped coverage: per official NH and state, our km counted up to that NH's official km there (2019 lengths), so
    # overlapping works on one stretch cannot add up beyond the road itself
    cap_off: Counter = Counter()
    cap_ours: Counter = Counter()
    cap_line: Counter = Counter()
    for n, e in numbered.items():
        for x in e["states"]:
            if x.get("km"):
                cap_off[x["state"]] += x["km"]
                cap_ours[x["state"]] += min(x["km"], pair_km.get((n, x["state"]), 0))
                cap_line[x["state"]] += min(x["km"], pair_km_line.get((n, x["state"]), 0))
    per_state = []
    for st in sorted(set(official_state_km) | set(ours_km)):
        off = official_state_km.get(st, 0)
        nhs_here = [e for e in numbered.values() if any(x["state"] == st for x in e["states"])]
        miss_here = [e for e in nhs_here if not by_nh.get(e["number"])]
        per_state.append({"state": st, "official_km": round(off, 1), "our_km": round(ours_km.get(st, 0), 1),
                          "capped_base_km": round(cap_off.get(st, 0), 1), "capped_km": round(cap_ours.get(st, 0), 1),
                          "capped_km_with_line": round(cap_line.get(st, 0), 1),
                          "capped_coverage": round(cap_ours.get(st, 0) / cap_off[st], 3) if cap_off.get(st) else None,
                          "capped_coverage_with_line": round(cap_line.get(st, 0) / cap_off[st], 3) if cap_off.get(st) else None,
                          "our_km_with_line": round(ours_km_line.get(st, 0), 1),
                          "coverage": round(ours_km.get(st, 0) / off, 3) if off else None,
                          "coverage_with_line": round(ours_km_line.get(st, 0) / off, 3) if off else None,
                          "official_nhs": len(nhs_here), "missing_nhs": len(miss_here),
                          "missing_numbers": sorted(e["number"] for e in miss_here)})
    tot_off = sum(official_state_km.values())
    biggest = sorted((e for e in missing if e.get("km")), key=lambda e: -e["km"])[:10]
    return {"source": src, "source_2019": d.nh_list.get("source", {}), "official_total": len(numbered),
            "official_total_stated": (d.nh_list.get("supplement") or {}).get("stated_total_nh"),
            "official_km": round(tot_off, 1), "missing": len(missing),
            "missing_without_km": sum(1 for e in missing if not e.get("km")),
            "missing_km_known": round(sum(e["km"] for e in missing if e.get("km")), 1),
            "only_in_2019_list": old_only,
            "our_distinct_nh": len([k for k in by_nh if not k.startswith("NE")]),
            "our_distinct_nh_field": len([k for k in idx["by_field"] if not k.startswith("NE")]),
            "missing_field_only": sum(1 for n in numbered if not idx["by_field"].get(n)),
            "capped_base_km": round(sum(cap_off.values()), 1), "capped_km": round(sum(cap_ours.values()), 1),
            "capped_km_with_line": round(sum(cap_line.values()), 1),
            "capped_coverage": round(sum(cap_ours.values()) / sum(cap_off.values()), 3) if cap_off else None,
            "capped_coverage_with_line": round(sum(cap_line.values()) / sum(cap_off.values()), 3) if cap_off else None,
            "our_nh_not_official": sorted(k for k in by_nh if not k.startswith("NE") and k not in official),
            "expressways_official": sorted(expressways), "expressways_ours": sorted(ours_ne),
            "our_km": round(sum(ours_km.values()), 1), "our_km_with_line": round(sum(ours_km_line.values()), 1),
            "coverage": round(sum(ours_km.values()) / tot_off, 3) if tot_off else None,
            "coverage_with_line": round(sum(ours_km_line.values()) / tot_off, 3) if tot_off else None,
            "biggest_missing": [{"nh": e["number"], "km": e.get("km"), "route": e.get("route"),
                                 "states": [x["state"] for x in e["states"]]} for e in biggest],
            "missing_list": missing, "per_state": per_state,
            "field_status": {a: dict(c) for a, c in idx["status_by_agency"].items()},
            "field_examples": {f"{a}/{st}": v for (a, st), v in idx["examples"].items()}}


def check_nh_coverage(d: AuditData) -> list[Finding]:
    """Against the official MoRTH list of National Highways (config/nh_list.toml; numbers normalised as in parse_nh:
    no "NH", "-", spaces or leading zeros, suffix letters kept, NE-n expressways apart, post-2010 numbers):
    - nh_missing: an official NH number with zero records (NHAI / MoRTH / NHIDCL / state expressway NH field, or the NH
      named in the record's name when its field is empty), with its states and length;
    - state_km: per state, official NH km vs the km our records cover (package lengths, split equally over a record's
      states) and the km with a line drawn; flagged below 40 %;
    - nh_field_missing: records whose NH field is missing, a placeholder ("TBD", "NH No to be declared") or
      unparseable, by agency."""
    out: list[Finding] = []
    s = nh_summary(d)
    idx = nh_index(d)
    official = set(official_nhs(d.nh_list)[0]) | {str(e["number"]).upper() for e in d.nh_list.get("nh", [])} \
        if d.nh_list else None
    not_official: Counter = Counter()
    not_official_ex: dict[str, list[str]] = defaultdict(list)
    if official:
        for nh, rids in idx["by_field"].items():
            if nh not in official:
                for rid in rids:
                    r = d.registry[rid]
                    if all(n not in official for n in parse_nh(r.get("nh"))[0]):
                        not_official[r["agency"]] += 1
                        if len(not_official_ex[r["agency"]]) < 5:
                            not_official_ex[r["agency"]].append(f"{r['public_id']}: {r.get('nh')!r}")
    for agency, c in idx["status_by_agency"].items():
        c = Counter(c)
        if not_official.get(agency):
            c["not_official"] = not_official[agency]
            c["ok"] -= not_official[agency]
            idx["examples"][(agency, "not_official")] = not_official_ex[agency]
        bad = c.get("missing", 0) + c.get("placeholder", 0) + c.get("unparsed", 0) + c.get("not_official", 0)
        tot = sum(c.values())
        if bad:
            out.append(Finding("nh_coverage", "nh_field_missing", f"agency:{agency}", "agency", agency,
                               25 + 40 * bad / tot, f"{bad} of {tot} records have no usable NH number "
                               f"(missing {c.get('missing', 0)}, placeholder {c.get('placeholder', 0)}, "
                               f"unparsed {c.get('unparsed', 0)}, not an official number {c.get('not_official', 0)})",
                               {"counts": dict(c), "examples": {k: v for k, v in
                                                                ((st, idx["examples"].get((agency, st), [])) for st in
                                                                 ("missing", "placeholder", "unparsed", "not_official"))
                                                                if v}},
                               "Fill the NH from the record's name or UPC / chainage; ask the agency where neither works."))
    if s is None:
        out.append(Finding("nh_coverage", "no_official_list", "config:nh_list.toml", "config", "official NH list", 50,
                           "config/nh_list.toml is missing: NH coverage not checked", {},
                           "Add MoRTH's NH list (number, states, km) to config/nh_list.toml."))
        return out
    src = s["source"]
    srcs = _sources(_src(src.get("url"), src.get("title") or "MoRTH NH list", src.get("as_of")),
                    _src(s["source_2019"].get("url"), s["source_2019"].get("title"), s["source_2019"].get("as_of")))
    tender_nh: Counter = Counter()
    for t in d.tenders.values():
        for n in nh_from_name(t.get("title")):
            tender_nh[n] += 1
    for e in s["missing_list"]:
        km = e.get("km")
        e = {**e, "tenders_naming_it": tender_nh.get(e["number"], 0)}
        out.append(Finding("nh_coverage", "nh_missing", f"nh:{e['number']}", "nh", f"NH-{e['number']}",
                           15 + min(35, (km or 100) / 25),
                           f"official NH ({f'{km:.0f} km' if km else 'km not in the 2019 list'}, "
                           f"{', '.join(x['state'] for x in e.get('states') or [])}) with no record in our data",
                           {"km": km, "km_basis": e.get("km_basis"), "route": e.get("route"), "states": e.get("states"),
                            "lists": e.get("lists"), "tenders_naming_it": e["tenders_naming_it"], "sources": srcs},
                           "Look for this NH's projects in MoRTH PMIS / NHIDCL / state PWD; it may carry an old number "
                           "in our records."))
    for row in s["per_state"]:
        cov = row.get("capped_coverage")
        if row["official_km"] >= 200 and cov is not None and cov < 0.6:
            out.append(Finding("nh_coverage", "state_km", f"state:{row['state']}", "state", row["state"],
                               30 + 40 * (0.6 - cov) / 0.6,
                               f"our records cover {row['capped_km']:.0f} of {row['capped_base_km']:.0f} km of its NHs "
                               f"({cov:.0%}, each NH counted up to its length; with a line "
                               f"{(row['capped_coverage_with_line'] or 0):.0%}); MoRTH 2024: {row['official_km']:.0f} km; "
                               f"{row['missing_nhs']} of {row['official_nhs']} NHs have no record",
                               {**row, "sources": srcs},
                               "Find the state's NH works under MoRTH / state PWD (NH wing) / NHIDCL."))
    return out


# ---------------------------------------------------------------------------
# held_doc_newer_than_status
# ---------------------------------------------------------------------------

HELD_DOC_SOURCES = {"rail_registry": ("rail_pib", "rail_sansad"),
                    "metro_catalogue": ("metro_pib", "metro_sansad", "metro_corp")}
FULLY_OPEN = ("commissioned", "fully_open")
# words that report something done: 'has been completed and commissioned', 'is fully operational', 'PM inaugurates ...'
_DONE_CLAIM = re.compile(
    r"\b(?:(?:has|have|had|was|were|is|are)\s+(?:already\s+|now\s+|also\s+)?(?:been\s+)?(?:fully\s+|partly\s+|partially\s+)?"
    r"(?:completed|commissioned|opened|inaugurated|operationali[sz]ed|operational(?!\s+(?:till|until|up\s*to)\b)|"
    r"dedicated\s+to\s+the\s+nation)"
    r"|(?:fully|already)\s+(?:completed|commissioned|operational)|completed\s+and\s+commissioned"
    r"|inaugurates|dedicates|flag(?:s|ged)\s+off|thrown\s+open)\b", re.I)
# written before those words in the same clause: a question, a plan or a denial, not a report
_NOT_DONE = re.compile(r"\b(?:not|no|yet|to\s+be|will|shall|would|likely|expected|target(?:ed|s)?|planned|proposed|"
                       r"scheduled|whether|if|once|after|until|unless|when|by\s+when)\b", re.I)
# what construction progress is written about: 'tunnel excavation has been completed' is not an opening
_PROGRESS = re.compile(r"excavat|tunnel|\bTBMs?\b|break[- ]?through|earth\s*work|\blining\b|track\s+(?:linking|laying)|"
                       r"\bbridges?\b|\bROBs?\b|\bRUBs?\b|station\s+buildings?|land\s+acqui|\bsurvey|\bDPR\b|"
                       r"detailed\s+project\s+report|feasibility|tender|physical\s+progress|\d\s*%|\bper\s?cent\b", re.I)


# something launched on a line that already runs ('inaugurates the Driverless Train Operations on the Pink Line'): a
# service feature, not an opening
_FEATURE = re.compile(r"driverless|unattended\s+train|\bUTO\b|\bDTO\b|common\s+mobility\s+card|\bNCMC\b|fare\s+collection|"
                      r"\bQR\b|ticket|smart\s*card|mobile\s+app|\bwi-?fi\b|exhibition|\bcoach(?:es)?\b|rolling\s+stock|"
                      r"\btrain\s*sets?\b", re.I)
# a count over the whole country ('metro projects with a total length of 370 kms are operational in 8 cities viz.,
# Delhi (217 kms) ... and Gurugram (Rapid Metro-1.60 km)'): no statement about any one line
_ROUNDUP = re.compile(r"across\s+the\s+country|in\s+the\s+country|nationwide|\b(?:in|across)\s+\d+\s+(?:different\s+|more\s+)?cities\b|"
                      r"\boperational\s+in\s+(?:about\s+|around\s+|over\s+)?\d+\s*(?:different\s*)?$", re.I)


def says_done(text: str | None) -> bool:
    """True when a clause of the text reports completion / commissioning / opening (not a plan, a question,
    construction progress, a service feature of a running line or a country-wide count)."""
    for clause in re.split(r"\.(?=\s|$)|[;\n]", text or ""):
        for m in _DONE_CLAIM.finditer(clause):
            if not _NOT_DONE.search(clause[:m.start()]) and not _PROGRESS.search(clause) \
                    and not _FEATURE.search(clause) and not _ROUNDUP.search(clause.strip()):
                return True
    return False


def completion_sentences(title: str | None, body: str | None, *, answer_only: bool = False, wrapped: bool = False,
                         cap: int = 400) -> list[str]:
    """The sentences of a held document (title included) that report something completed / commissioned / opened.
    A Parliament answer is read from its 'ANSWER' line on: the question's own words are never a report.
    wrapped: the text is a PDF's (a sentence runs over several lines): its lines are joined into paragraphs first,
    the way the metro opening rules read it, so a sentence broken across lines is matched whole."""
    lines = (body or "").splitlines()
    if answer_only:
        start = next((i for i, l in enumerate(lines) if re.match(r"^\s*ANSWER\b", l)), None)
        lines = lines[start:] if start is not None else lines
    if wrapped:
        from .sources.metro_openings import flow
        lines = flow("\n".join(lines)).splitlines()
    out = []
    for line in [title or "", *lines]:
        for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z(])", line):
            sent = " ".join(sent.split())
            if 20 <= len(sent) <= 1200 and says_done(sent):
                out.append(sent)
                if len(out) >= cap:
                    return out
    return out


def commissioned_table_rows(body: str | None) -> list[dict]:
    """Rows of a Parliament answer's tables of commissioned stretches: {text, table, ends}. The completion word of
    such a table is in its heading ('Date of Commission', 'DETAILS OF METRO RAIL PROJECTS OPERATIONALISED IN LAST 5
    YEARS'), never in the row ('Kengeri to Challaghatta, 09.10.2023 2.05'), so no sentence of it passes says_done:
    the rows are claims of their own. `ends` are the two places of the stretch."""
    from .sources import metro_openings as mo
    from .sources import metro_tables as mt
    out = []
    for r in mo.commission_table_rows(body or ""):
        out.append({"text": r["quote"], "table": "Date of Commission", "ends": [r["from"], r["to"]]})
    for tb in mt.split_tables(body or ""):
        if not re.search(r"operationali[sz]ed|opened|commissioned|made operational", tb["title"], re.I):
            continue
        for row in tb["rows"]:
            m = re.search(r"([A-Z][\w .()'/-]{2,60}?)\s+to\s+([A-Z][\w .()'/-]{2,60}?)[ ,]+\d{1,3}(?:\.\d+)?$", row["text"])
            if m:
                out.append({"text": row["raw"][:300], "table": tb["title"][-80:], "ends": [m.group(1), m.group(2)]})
    return out


def _fold(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s.lower()).split())


def _rail_namers(ref: dict, name: str) -> list[Callable[[str, str], bool]]:
    """Tests '(sentence, folded sentence) names this rail project': a flagship by any alias as a whole phrase
    ('WDFC', 'Western DFC'); any other project when every place of one of its names is in the sentence."""
    names = [name, *(ref.get("aliases") or [])]
    if ref.get("flagship"):
        pats = [re.compile(r"(?<![A-Za-z])" + re.escape(a.split(" (")[0]) + r"(?![A-Za-z])", 0 if a.isupper() else re.I)
                for a in names if a and len(a) >= 4]
        return [lambda s, low, pats=pats: any(p.search(s) for p in pats)]
    from .sources import rail_common as rc
    token_sets = []
    for a in names:
        toks = [_fold(t) for t in rc.place_tokens(a or "")]
        toks = [t for t in toks if t]
        if len(toks) >= 2 and toks not in token_sets:
            token_sets.append(toks)
    return [lambda s, low, toks=toks: all(f" {t} " in low for t in toks) for toks in token_sets]


def check_held_doc_newer_than_status(d: AuditData) -> list[Finding]:
    """Rail and metro projects whose shown status is dated before a held official document that names them and reports
    completion / commissioning / opening (PIB releases and Parliament answers of the rail and metro crawls, metro
    corporation pages). The site then shows an older state than a document already in the DB: the document was read
    but no rule turned its sentence into a status (e.g. the Western freight corridor shown '1220 of 1506 km' as of
    Feb-2024 while answers of Apr-2026 and Aug-2026 said 1404 km and then all of it were commissioned).
    - newer_completion_doc: the status has a date and a later document qualifies;
    - undated_status_completion_doc: no status date is shown at all (status not published) and a document qualifies.
    A row of a Parliament answer's table of commissioned stretches (commissioned_table_rows) counts like such a
    sentence: its heading carries the completion word, the row names the line by the two stations of the stretch.
    A document qualifies when one sentence both names the project (rail flagship: an alias; other rail projects: every
    place of one of its names; metro: the line's alias, name or both termini, with its system named in the sentence or
    the document title) and reports something done (says_done).
    Projects already shown fully open are skipped: a later document cannot move them further. A finding does not say
    the status is wrong (the sentence may be about one section or another work on the same route): read the quote."""
    out: list[Finding] = []
    by_layer: dict[str, list[dict]] = defaultdict(list)
    for c in d.held_claims:
        by_layer[c["layer"]].append({**c, "low": f" {_fold(c['text'])} "})
    cat = d.metro_catalogue
    line_mentioned = place_on_line = None
    if cat is not None:
        from .sources.metro_catalogue import line_mentioned, place_on_line
    for rid, r in d.registry.items():
        layer = r.get("layer")
        if layer not in HELD_DOC_SOURCES or (r.get("status_key") or "") in FULLY_OPEN:
            continue
        ref = d.status_refs.get(rid) or {}
        shown = ref.get("as_of")
        claims = [c for c in by_layer.get(layer, []) if not shown or c["date"] > shown]
        if not claims:
            continue
        if layer == "rail_registry":
            namers = _rail_namers(ref, disp_name(r))
            hits = [c for c in claims if any(fn(c["text"], c["low"]) for fn in namers)]
        else:
            line_id = ref.get("line_id") or r.get("native_id")
            line = cat.lines.get(line_id) if cat is not None else None
            # 'Orange Line' is a line of several cities: the sentence or the document's title must name this system
            # a table row already read into an opening of this line (the status may be dated by the older document of
            # the same opening) is not a missed document
            read = {f.get("source_url") for f in d.metro_facts if f.get("subject") == f"line:{line_id}"
                    and f.get("field") == "opened" and f.get("verified")}
            claims = [c for c in claims if not (c.get("ends") and c["url"] in read)]
            # a row of a table of commissioned stretches names the line by its stations: both ends are places of it
            hits = [c for c in claims if line is not None
                    and (line_mentioned(cat, line_id, c["text"])
                         or (c.get("ends") and place_on_line(line, c["ends"][0]) and place_on_line(line, c["ends"][1])))
                    and line.system in cat.systems_in_text(f"{c['title'] or ''} {c['text']}")]
        if not hits:
            continue
        docs: dict[str, dict] = {}
        for c in sorted(hits, key=lambda c: c["date"], reverse=True):
            dd = docs.setdefault(c["doc_id"], {"date": c["date"], "source": c["source"], "title": (c["title"] or "")[:160],
                                               "url": c["url"], "quotes": []})
            if len(dd["quotes"]) < 2:
                dd["quotes"].append(c["text"][:300])
        newest = next(iter(docs.values()))
        pub, kind, st = r.get("public_id") or rid, kind_of(r), r.get("status_key") or "not_published"
        sev = (70 if shown else 45) + (10 if ref.get("flagship") else 0) + min(10, 2 * (len(docs) - 1))
        rule = "newer_completion_doc" if shown else "undated_status_completion_doc"
        out.append(Finding(
            "held_doc_newer_than_status", rule, pub, kind, disp_name(r), sev,
            (f"status '{st}' shown as of {shown}" if shown else f"status '{st}' shown with no date")
            + f"; {len(docs)} newer held document(s) name it with completion wording, newest {newest['date']} "
              f"({newest['source']}: {newest['title'][:90]})",
            {"status": st, "status_as_of": shown, "newest_doc_date": newest["date"], "documents": len(docs),
             "newer_documents": list(docs.values())[:5],
             "sources": _sources(_src(ref.get("url"), "status shown", shown),
                                 *[_src(x["url"], x["source"], x["date"]) for x in list(docs.values())[:5]])},
            "Read the quoted sentence: if it is about this project, add a rule for that wording (never an LLM) to the "
            "rail / metro extractor and re-run the snapshot; if it is about another work, tighten the name match."))
    return out


RAIL_OFFICIAL_TARGET_SOURCES = ("rail_pib", "rail_sansad", "rail_nhsrcl", "rail_kride", "rail_rvnl", "rail_ircon",
                                "mospi_flash", "config")


def check_rail_late_basis(d: AuditData) -> list[Finding]:
    """Rail projects counted late (or not) against the wrong date. Every rail project is measured against one basis: the
    newest official statement of its completion date (rail_registry.current_target: MoSPI's current date of completion
    where the report lists the work, else the newest Cabinet / Parliament target). Until 06-Dec-2026 two bases were
    mixed (12 pages late against 2017-2021 Cabinet promises, 40 against the report), and impossible report dates were
    used (Hathua - Bhatni 'late 11 yr 8 mo' against a revised date before its own start).
    - impossible_target: the target shown is before the project's approval, or is a report date set aside as impossible
      (mospi_transit.current_doc);
    - target_not_newest: a newer official target statement exists than the one the page measures against."""
    out: list[Finding] = []
    by: dict[str, list[dict]] = defaultdict(list)
    for f in d.rail_facts:
        if f["field"] in ("target_completion", "report_date_set_aside"):
            by[f["project_key"]].append({**f, "v": _loads(f["value"], {}) or {}})
    for rid, r in d.registry.items():
        if r.get("layer") != "rail_registry" or (r.get("status_key") or "") in ("commissioned", "announced", "survey", "dpr"):
            continue
        tgt = (r.get("scheduled_completion_date") or "")[:7]
        if not tgt:
            continue
        fs = by.get(rid, [])
        pub, name = r.get("public_id") or rid, disp_name(r)
        aside = {f["v"].get("revised") or f["v"].get("original") for f in fs if f["field"] == "report_date_set_aside"}
        approval = (r.get("loa_date") or "")[:7]
        if tgt in aside or (approval and tgt < approval):
            out.append(Finding("rail_late_basis", "impossible_target", pub, "rail_project", name, 90,
                               f"target {tgt} shown, but it is " + ("a report date set aside as impossible" if tgt in aside
                                                                   else f"before the approval {approval}"),
                               {"target": tgt, "approval": approval or None, "set_aside": sorted(x for x in aside if x)},
                               "Check sources/mospi_transit.current_doc and rail_registry.current_target, re-snapshot."))
            continue
        cur = [f for f in fs if f["field"] == "target_completion" and f["source"] in RAIL_OFFICIAL_TARGET_SOURCES
               and not (f["source"] == "mospi_flash" and f["v"].get("basis") == "original") and f["v"].get("date")]
        if not cur:
            continue
        newest = max(cur, key=lambda f: f.get("as_of") or "")
        if (newest["v"]["date"] or "")[:7] != tgt and not any((f["v"].get("date") or "")[:7] == tgt
                                                            and (f.get("as_of") or "") == (newest.get("as_of") or "")
                                                            for f in cur):
            out.append(Finding("rail_late_basis", "target_not_newest", pub, "rail_project", name, 80,
                               f"late measured against {tgt}; the newest official target is {newest['v']['date']} "
                               f"({newest['source']}, {newest.get('as_of')})",
                               {"target": tgt, "newest": newest["v"]["date"], "newest_source": newest["source"],
                                "newest_as_of": newest.get("as_of"),
                                "sources": _sources(_src(newest.get("source_url"), newest["source"], newest.get("as_of")))},
                               "Re-run `tracker rail snapshot`; if it persists, check rail_registry.current_target."))
    return out


def check_rail_duplicates(d: AuditData) -> list[Finding]:
    """Rail projects shown twice: two present projects naming the same places (rail_common.canon_places: one spelling
    per place, order ignored), the same kind of work (or one not known), lengths within 10 % or 3 km. The reality check
    of 05-Dec-2026 found 23 such groups, 12 with contradicting statuses ('Manmad - Jalgaon 3rd line' being built and
    open); rail_registry.merge_duplicates now merges them, so any left here are new spellings it does not know."""
    from .sources import rail_common as rc
    groups: dict[frozenset, list[dict]] = defaultdict(list)
    for r in d.registry.values():
        if r.get("layer") != "rail_registry":
            continue
        key = rc.canon_places(r.get("name") or "")
        if len(key) >= 2:
            groups[key].append(r)
    out = []
    for key, rs in groups.items():
        for i, a in enumerate(rs):
            for b in rs[i + 1:]:
                ka, kb = a.get("project_type") or "unknown", b.get("project_type") or "unknown"
                if ka != kb and "unknown" not in (ka, kb):
                    continue
                la, lb = a.get("length_km"), b.get("length_km")
                if la and lb and abs(la - lb) > max(3.0, 0.1 * max(la, lb)):
                    continue
                st = {a.get("status_key"), b.get("status_key")}
                out.append(Finding("rail_duplicates", "same_work_two_pages", a.get("public_id") or a["id"],
                                   "rail_project", disp_name(a), 85 if len(st) > 1 else 70,
                                   f"same places and kind as {b.get('public_id')} ({disp_name(b)}); statuses "
                                   f"{a.get('status_key')} / {b.get('status_key')}",
                                   {"other": b.get("public_id"), "places": sorted(key), "km": [la, lb]},
                                   "Add the spelling to rail_common.PLACE_SAME (or merge rule) and re-run the snapshot."))
    return out


# One row of MoHUA's city-wise table can cover several of our systems (LS Unstarred Q.1054 of 05-Feb-2026, Annexure
# I): "Delhi & NCR" is one row for Delhi, Noida, Ghaziabad, Faridabad, Ballabgarh, Bahadurgarh, Greater Noida, Gurugram
# and Sonipat (DMRC, NMRC and the Gurugram metros); Mumbai's 110.6 km is its four metro lines, the Monorail and Navi
# Mumbai Metro Line 1 (80 + 19.54 + 11.1 km).
METRO_OFFICIAL_COVERS = {"delhi-metro": ("noida-metro", "rapid-metro-gurugram", "gurugram-metro"),
                         "mumbai-metro": ("mumbai-monorail", "navi-mumbai-metro")}
METRO_OPEN_TOL_KM = 2.0     # a city's running length may differ from the official figure by this much
METRO_OPEN_TOL_PCT = 0.05   # ... or by this share of it, whichever is larger (rounded figures, measured routes)
METRO_RUNNING = ("fully_open", "partly_open")
# a held document whose title reports an opening ('Bihar CM inaugurates Patna metro extension to Malahi Pakdi'), not a
# plan, a trial, an approval or a foundation stone
METRO_OPENING_TITLE = re.compile(r"\binaugurat|\bopen(?:s|ed)\b|\bthrown open\b|\bflag(?:s|ged)? off\b|\bextended to\b|"
                                 r"\bexpands? to\b|\bservices? (?:begin|began|start|started|commence)", re.I)
METRO_NOT_OPENING = re.compile(r"\bto (?:inaugurate|open|be opened|flag)|\bwill\b|\bset to\b|\bsoon\b|\bby (?:19|20)\d\d\b|"
                               r"\btrial|\bfoundation\b|\bstone\b|\bapprov|\bcabinet\b|\bdpr\b|\btender|\bsurvey|"
                               r"\bdeadline\b|\bdelay|\bawait|\bexpected\b|\blikely\b|\bplan|"
                               r"ridership|\briders\b|footfall|passengers|commuters|\bcrowd|\brush\b|\bfares?\b", re.I)
METRO_OPENING_GRACE_DAYS = 7


def metro_official_km(d: AuditData) -> dict[str, dict]:
    """System key -> the newest official city-wise operational length we hold: a verified official `operational_km`
    fact on the system (MoHUA's city-wise tables in answers to Parliament), with its date and URL."""
    best: dict[str, dict] = {}
    for f in d.metro_facts:
        subj = f.get("subject") or ""
        if f.get("field") != "operational_km" or not subj.startswith("system:") or not f.get("verified") \
                or f.get("tier") != "official":
            continue
        v = f["value"] if isinstance(f.get("value"), dict) else (_loads(f.get("value"), {}) or {})
        if v.get("number") is None:
            continue
        key, dt = subj[len("system:"):], (f.get("as_of") or "")[:10]
        cand = {"km": float(v["number"]), "date": dt, "url": f.get("source_url"), "source": f.get("source")}
        if key not in best or (dt, cand["url"] or "") > (best[key]["date"], best[key]["url"] or ""):
            best[key] = cand
    return best


def _opened_after(line: dict, day: str) -> float:
    """km of a running line that opened after `day`: its sections dated later (a financial year counts from its end);
    a line whose every recorded opening is later counts whole."""
    def when(o):
        fy = re.match(r"(20\d\d)", o.get("fy") or "")
        return (o.get("date") or (f"{int(fy.group(1)) + 1}-03-31" if fy else ""))[:10]
    ops = [o for o in line.get("opened") or [] if when(o)]
    if not ops and (line.get("open_as_of") or "")[:10] > day:
        return float(line.get("open_km") or 0)  # its open figure is dated after the official one (no section listed)
    after = [o for o in ops if when(o) > day]
    if after and any(not o.get("km") for o in after) and (line.get("open_as_of") or "")[:10] > day:
        # a later opening with no km, covered by a later open figure: the figure less what ran before
        return max(0.0, float(line.get("open_km") or 0) - sum(o.get("km") or 0 for o in ops if when(o) <= day))
    if ops and len(after) == len(ops) and not any(not when(o) for o in line.get("opened") or []):
        return float(line.get("open_km") or 0)
    return float(sum(o.get("km") or 0 for o in after))


def metro_open_table(d: AuditData) -> list[dict]:
    """Per official city-wise row (and per city with none): our running length, the official figure and date, km
    opened since, the difference and whether it is within METRO_OPEN_TOL_*."""
    official = metro_official_km(d)
    cover = {s: k for k, extra in METRO_OFFICIAL_COVERS.items() for s in extra}
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in d.metro_lines.values():
        groups[cover.get(r.get("system"), r.get("system"))].append(r)
    cat = d.metro_catalogue
    rows = []
    for key, lines in sorted(groups.items()):
        running = [r for r in lines if r.get("status_key") in METRO_RUNNING]
        if not running and key not in official:
            continue
        ours = round(sum(r.get("open_km") or 0 for r in running), 2)
        approx_l = [r for r in running if r.get("open_basis") == "osm" or r.get("open_tier") == "news"]
        approx = round(sum(r.get("open_km") or 0 for r in approx_l), 2)
        # a line whose services are suspended (on hold, metro_registry: the operator's newer statement) is not running
        # on the site, but an official table of the time may still count it
        susp = round(sum(r.get("suspended_km") or 0 for r in lines if r.get("status_key") == "on_hold"), 2)
        sysm = cat.systems.get(key) if cat is not None else None
        row = {"system": key, "city": sysm.city if sysm else (lines[0].get("city") if lines else key),
               "covers": sorted({r.get("system") for r in lines}), "ours_km": ours, "ours_approx_km": approx,
               "running_lines": len(running), "suspended_km": susp,
               "no_figure": [r.get("public_id") for r in running if not r.get("open_km")],
               "approx_lines": [r.get("public_id") for r in approx_l]}
        off = official.get(key)
        if off:
            since = round(sum(_opened_after(r, off["date"]) for r in running), 2)
            tol = max(METRO_OPEN_TOL_KM, off["km"] * METRO_OPEN_TOL_PCT)
            diff = round(ours - off["km"], 2)
            row.update({"official_km": off["km"], "official_date": off["date"], "official_url": off["url"],
                        "opened_since_km": since, "diff_km": diff, "tolerance_km": round(tol, 2),
                        "within": off["km"] - tol <= ours + susp <= off["km"] + since + tol})
        rows.append(row)
    return rows


def _openings_not_recorded(d: AuditData) -> list[Finding]:
    from urllib.parse import urlparse

    cat = d.metro_catalogue
    if cat is None:
        return []
    city_of = {k: s.city for k, s in cat.systems.items()}
    known: dict[str, str] = defaultdict(str)  # city -> the newest opening, open figure or running status we record
    for r in d.metro_lines.values():
        if r.get("status_key") not in METRO_RUNNING:
            continue
        dates = [(o.get("date") or "")[:10] for o in r.get("opened") or []] + \
            [(r.get("open_as_of") or "")[:10], (r.get("status_date") or "")[:10]]
        c = city_of.get(r.get("system"), r.get("city"))
        known[c] = max([known[c]] + dates)
    by_city: dict[str, list[dict]] = defaultdict(list)
    for doc in d.metro_open_docs:
        for c in {city_of[s] for s in cat.systems_in_text(doc.get("title") or "") if s in city_of}:
            by_city[c].append(doc)
    out = []
    for c, docs in sorted(by_city.items()):
        s = next((k for k, v in city_of.items() if v == c), c)
        k = known.get(c, "")
        since = (to_date(k) + timedelta(days=METRO_OPENING_GRACE_DAYS)).isoformat() if k else ""
        later = sorted((x for x in docs if (x.get("published_at") or "")[:10] > since),
                       key=lambda x: x.get("published_at") or "", reverse=True)
        hosts = {urlparse(x.get("url") or "").hostname for x in later}
        if not later or not (any(x["source"] != "metro_news" for x in later) or len(hosts) >= 2):
            continue
        sysm = cat.systems.get(s)
        out.append(Finding(
            "metro_open_km", "opening_not_recorded", f"metro-city-{s}", "metro_city", c, 75,
            f"{len(later)} held document(s) report an opening after the newest opening we record in "
            f"{c} ({k or 'none'}); newest {(later[0].get('published_at') or '')[:10]}: "
            f"{(later[0].get('title') or '')[:110]}",
            {"known_until": k or None, "documents": [{"date": (x.get("published_at") or "")[:10], "source": x["source"],
                                                       "title": (x.get("title") or "")[:160], "url": x.get("url")}
                                                      for x in later[:6]],
             "sources": _sources(*[_src(x.get("url"), x["source"], (x.get("published_at") or "")[:10]) for x in later[:4]])},
            "Read the documents: if a section opened, add it (date, stretch, km) to config/metro_curated.toml with its "
            "quote, an official source first."))
    return out


def check_metro_open_km(d: AuditData) -> list[Finding]:
    """A city's metro running length (what /metro/ shows: each running line's open km, a fully open line counting its
    whole length, metro_registry.open_length) against the newest official city-wise operational length we hold (MoHUA's
    table in an answer to Parliament: a verified official fact on the system; one row may cover several systems,
    METRO_OFFICIAL_COVERS), allowing max(METRO_OPEN_TOL_KM, METRO_OPEN_TOL_PCT) either way plus the km our sources say
    opened after the official figure's date:
    - below_official: ours is lower (a running line counted short or not at all: a missing length or opening);
    - above_official: ours is higher than the figure plus the openings since (a figure double counted, a section read
      as a line, a city total filed under one line);
    - open_length_unknown: a line shown open with no length and no open figure anywhere (it adds nothing to its city).
    The site's figure for a line measured on OpenStreetMap or stated only by news is approximate: such lines are listed
    in the evidence; an official length for them closes the gap.
    - opening_not_recorded: held documents whose titles report an opening in a city (an official one, or news from two
      publishers) are newer than every opening, open figure and running status we record there (by
      METRO_OPENING_GRACE_DAYS): an opening no fact records, so the city's running length misses it (the Patna
      extension to Malahi Pakri of 02-Jul-2026)."""
    out: list[Finding] = []
    out += _openings_not_recorded(d)
    for row in metro_open_table(d):
        for pid in row["no_figure"]:
            r = next((x for x in d.metro_lines.values() if x.get("public_id") == pid), {})
            out.append(Finding(
                "metro_open_km", "open_length_unknown", pid, "metro", r.get("name") or pid, 60,
                f"shown {r.get('status_key')} with no length and no open length from any source: adds nothing to "
                f"{row['city']}'s running length",
                {"status": r.get("status_key"), "city": row["city"]},
                "Find the line's length (the corporation's page, PIB, Parliament) or the length of the section that "
                "opened, and add it to config/metro_curated.toml with its quote."))
        if "official_km" not in row or row["within"]:
            continue
        below = row["ours_km"] < row["official_km"]
        rule = "below_official" if below else "above_official"
        sev = (80 if row["ours_km"] < row["official_km"] * 0.85 else 65) if below else 60
        out.append(Finding(
            "metro_open_km", rule, f"metro-city-{row['system']}", "metro_city", row["city"], sev,
            f"{row['city']}: {row['ours_km']:g} km running on the site vs {row['official_km']:g} km official "
            f"({row['official_date']}), {row['diff_km']:+g} km; {row['opened_since_km']:g} km opened since by our "
            f"sources; {row['ours_approx_km']:g} km measured on OpenStreetMap or stated only by news",
            {k: row[k] for k in ("covers", "ours_km", "official_km", "official_date", "opened_since_km", "diff_km",
                                 "tolerance_km", "ours_approx_km", "suspended_km", "approx_lines", "no_figure")}
            | {"sources": _sources(_src(row.get("official_url"), "official city-wise length", row["official_date"]))},
            "Compare the city's lines (status, length, sections opened) with the official figure: add the missing "
            "length or opening as a sourced fact, or remove the figure counted twice."))
    return out


def check_tender_status(d: AuditData) -> list[Finding]:
    """Tenders shown open that are not, and portals shown up that are down.
    - site_listed_after_close: a tender on an agency's own website (metro corporation, state department) stored live
      though its closing day passed before the page was last read (05-Dec-2026: 123 of 142 GMRC / Pune Metro rows);
    - stale_portal_shown_up: an enabled GePNIC portal last read STALE_AFTER or more before its last check that the
      export does not treat as down (05-Dec-2026: Rajasthan, Uttarakhand, Ladakh, Arunachal 'blocked')."""
    from . import tender_export as TE
    from .sources.metro_corp_tenders import CorpPortal
    out = []
    try:
        cfg = TE._portals()
    except Exception:  # noqa: BLE001
        return out
    by_source = {p.source: p for p in cfg.portals.values()}
    # what the site shows: the exported state files (the store's rows are closed at the next crawl of the page)
    ix = d.citizen.get("tenders/index.json")
    corp = {k for k, p in cfg.portals.items() if isinstance(p, CorpPortal)}
    read = {p["key"]: p.get("last_read") for p in (ix or {}).get("portals") or []}
    for st in (ix or {}).get("states") or []:
        f = d.citizen.get(st.get("file") or "")
        for r in (f or {}).get("rows") or []:
            day = read.get(r.get("portal")) or ""
            if r.get("portal") in corp and r.get("status") == "live" and r.get("closing_current") and \
                    r["closing_current"][:10] < day:
                out.append(Finding("tender_status", "site_listed_after_close", r["id"], "tender", r.get("title") or "",
                                   80, f"shown live; closing {r['closing_current']} before the page was read ({day})",
                                   {"portal": r["portal"], "closing": r["closing_current"]},
                                   "Check metro_corp_tenders.expired / tender_export.site_closed."))
    from types import SimpleNamespace
    status = {s["portal"]: SimpleNamespace(**s) for s in d.portal_status}
    down = TE.portals_out(cfg, status)
    for k, st in status.items():
        p = cfg.portals.get(k)
        if not p or not p.enabled or k not in TE.gepnic_keys(cfg) or k in down:
            continue
        ok, seen = TE._when(getattr(st, "last_ok_at", None)), TE._when(getattr(st, "checked_at", None))
        if ok and seen and seen - ok >= TE.STALE_AFTER:
            out.append(Finding("tender_status", "stale_portal_shown_up", k, "portal", p.name, 85,
                               f"last read {st.last_ok_at[:10]}, checked {st.checked_at[:10]}, status {st.status}",
                               {"status": st.status}, "Check tender_export.portals_out."))
    return out


def check_official_totals(d: AuditData) -> list[Finding]:
    """Our national highway works being built against Parliament's state-wise count of works under construction (the
    newest stored Lok Sabha table, official_totals.py; Q.752 of 23-Jul-2026: 1,191). Our records hold NHAI in full but
    MoRTH / state PWD works only where MoSPI's report or NHIDCL's register lists them, so ours is lower; the pages say
    so and show Parliament's figure. A state far below it is listed (coverage, not an error), and ours above it is."""
    off = d.official_uc
    if not off:
        return []
    ours = Counter()
    for r in d.registry.values():
        if r.get("agency") in ROAD_AGENCIES and r.get("status_key") == "under_construction":
            for s in r.get("states") or []:
                ours[s] += 1
    out = []
    src = _sources(_src(off["source"]["url"], off["source"]["title"], off["source"]["date"]))
    for state, v in sorted(off["by_state"].items()):
        n = ours.get(state, 0)
        if n > v["n"] * 1.2 + 2:
            out.append(Finding("official_totals", "more_than_official", state, "state", state, 70,
                               f"{n} being built in our records against {v['n']} under construction per Parliament",
                               {"ours": n, "official": v["n"], "sources": src},
                               "Look for duplicates or stale 'being built' records in this state."))
        elif n < 0.5 * v["n"]:
            out.append(Finding("official_totals", "below_half_of_official", state, "state", state, 45,
                               f"{n} being built in our records against {v['n']} under construction per Parliament",
                               {"ours": n, "official": v["n"], "sources": src},
                               "Coverage gap (state PWD / NHIDCL works); the state pages show Parliament's figure."))
    return out


def check_builder_value(d: AuditData) -> list[Finding]:
    """A builder's value counted twice: a joint venture's contract value added in full to more than one partner (05-Dec
    2026: 24 contracts, Rs 11,928 crore). builders_export credits a JV's value only at a published share."""
    b = d.citizen.get("builders/index.json")
    if not b:
        return []
    seen: dict[tuple, list[str]] = defaultdict(list)
    for r in b.get("rows") or []:
        for i in r.get("items") or []:
            own = i["cr_own"] if "cr_own" in i else i.get("cr")  # an export before 2.35 counts every JV in full
            if i.get("jv") and i.get("cr") and own and own >= i["cr"] - 0.01:
                seen[(i.get("agency"), i.get("project"), i.get("cr"), i.get("date"))].append(r["slug"])
    return [Finding("builder_value", "jv_value_counted_in_full", "|".join(v), "builder", k[1] or "", 80,
                    f"joint venture contract of Rs {k[2]} crore counted in full for {len(v)} partners",
                    {"partners": v}, "Check builders_export._row (share / cr_own).")
            for k, v in seen.items() if len(v) > 1]


CHECKS: list[tuple[str, Callable[[AuditData], list[Finding]]]] = [
    ("corridor_completeness", check_corridor_completeness),
    ("big_no_packages", check_big_no_packages),
    ("status_freshness", check_status_freshness),
    ("tolling_vs_status", check_tolling_vs_status),
    ("award_vs_datalake", check_award_vs_datalake),
    ("award_list_unmatched", check_award_list_unmatched),
    ("terminated_no_retender", check_terminated_no_retender),
    ("tender_coverage", check_tender_coverage),
    ("geometry", check_geometry),
    ("source_health", check_source_health),
    ("nh_coverage", check_nh_coverage),
    ("held_doc_newer_than_status", check_held_doc_newer_than_status),
    ("rail_late_basis", check_rail_late_basis),
    ("rail_duplicates", check_rail_duplicates),
    ("metro_open_km", check_metro_open_km),
    ("tender_status", check_tender_status),
    ("official_totals", check_official_totals),
    ("builder_value", check_builder_value),
]


def merge(findings: Iterable[Finding]) -> list[Finding]:
    """One finding per (check, entity): highest severity + 5 per extra distinct rule; evidence kept per rule."""
    groups: dict[tuple[str, str], list[Finding]] = defaultdict(list)
    for f in findings:
        groups[(f.check, f.entity_id)].append(f)
    out = []
    for fs in groups.values():
        if len(fs) == 1:
            out.append(fs[0])
            continue
        fs.sort(key=lambda f: -f.severity)
        top = fs[0]
        rules = list(dict.fromkeys(f.rule for f in fs))
        ev = {"by_rule": {}}
        for f in fs:
            ev["by_rule"].setdefault(f.rule, []).append({k: v for k, v in f.evidence.items() if k != "sources"}
                                                        | {"summary": f.summary})
        ev["sources"] = _sources(*[s for f in fs for s in f.evidence.get("sources", [])])
        out.append(Finding(top.check, top.rule, top.entity_id, top.entity_kind, top.name,
                           int(min(100, top.severity + 5 * (len(rules) - 1))),
                           " | ".join(dict.fromkeys(f.summary for f in fs))[:600], ev, top.next_step, rules))
    out.sort(key=lambda f: (-f.severity, f.check, f.entity_id))
    return out


def run_checks(d: AuditData, only: list[str] | None = None) -> tuple[list[Finding], dict[str, str]]:
    findings, errors = [], {}
    for cid, fn in CHECKS:
        if only and cid not in only:
            continue
        try:
            findings.extend(fn(d))
        except Exception as exc:  # one broken check must not hide the others
            errors[cid] = f"{type(exc).__name__}: {exc}"
    return merge(findings), errors


# ---------------------------------------------------------------------------
# source health table + report writing
# ---------------------------------------------------------------------------

def source_table(d: AuditData) -> list[dict]:
    st_by = {s["source"]: s for s in d.source_status}
    rows_by: Counter = Counter()
    for k, v in d.new_rows.items():
        rows_by[k.split(":", 1)[1]] += v
    out = []
    for src in sorted(set(st_by) | set(d.fetch_stats)):
        s, f = st_by.get(src, {}), d.fetch_stats.get(src, {})
        out.append({"source": src, "status": s.get("status"), "last_ok_fetch": (f.get("last_ok") or "")[:10] or None,
                    "fetches_30d": f.get("fetches_30d") or 0, "errors_30d": f.get("errors_30d") or 0,
                    "new_rows_30d": rows_by.get(src, 0), "checked_at": (s.get("checked_at") or "")[:10] or None})
    return out


def write_reports(d: AuditData, findings: list[Finding], errors: dict, out_dir: Path, top: int = TOP_N) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    day = d.today.isoformat()
    counts = Counter(f.check for f in findings)
    rule_counts = Counter((f.check, r) for f in findings for r in (f.rules or [f.rule]))
    nh = nh_summary(d)
    doc = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "date": day, "db": d.db_path,
           "counts": {c: counts.get(c, 0) for c, _ in CHECKS},
           "rule_counts": {f"{c}.{r}": n for (c, r), n in sorted(rule_counts.items())},
           "errors": errors, "load_notes": d.load_notes,
           "skipped": {k: {"count": len(v), "why": SKIP_WHY.get(k, ""), "entities": v} for k, v in d.skipped.items()},
           "nh_summary": ({k: v for k, v in nh.items() if k != "missing_list"} | {
               "missing_numbers": [e["number"] for e in nh["missing_list"]]}) if nh else None,
           "sources": source_table(d),
           "metro_open_km": metro_open_table(d),
           "findings": [f.as_dict() for f in findings]}
    jp = out_dir / f"{day}.json"
    jp.write_text(json.dumps(doc, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    mp = out_dir / f"{day}.md"
    mp.write_text(render_md(d, findings, counts, rule_counts, errors, nh, top), encoding="utf-8")
    return jp, mp


def _md_cell(s) -> str:
    return str(s if s is not None else "—").replace("|", "/").replace("\n", " ")


def render_md(d: AuditData, findings, counts, rule_counts, errors, nh, top) -> str:
    L = [f"# Data-gap audit {d.today.isoformat()}", "",
         f"Read-only run over `{d.db_path}`; {len(findings)} findings. Full list: `{d.today.isoformat()}.json`.", ""]
    if nh:
        src = nh["source"]
        s19 = nh.get("source_2019") or {}
        L += ["## National highways (official list)", "",
              f"- Official numbers and state km: {src.get('title', 'MoRTH')} (as on {src.get('as_of', '?')}), "
              f"{src.get('url', '')}; per-NH km: {s19.get('title', '—')} (as on {s19.get('as_of', '?')}), {s19.get('url', '')}",
              f"- **Missing NH numbers: {nh['missing']} of {nh['official_total']}** numbered NHs (MoRTH states "
              f"{nh.get('official_total_stated') or '?'} incl. expressways) have no record in our data; "
              f"{nh['missing_without_km']} of them were declared after 2019 (no per-NH km). We hold "
              f"{nh['our_distinct_nh']} distinct NH numbers ({len(nh['our_nh_not_official'])} not in the official list). "
              f"Expressways (NE): official {', '.join(nh['expressways_official']) or '—'}; ours "
              f"{', '.join(nh['expressways_ours']) or '—'}.",
              f"- **km coverage: {nh['our_km']:,.0f} of {nh['official_km']:,.0f} km ({(nh['coverage'] or 0):.0%})**; "
              f"with a line drawn {nh['our_km_with_line']:,.0f} km ({(nh['coverage_with_line'] or 0):.0%}). Record km "
              "are package lengths split equally over a record's states (overlapping works double count).",
              f"- **km coverage, each NH counted up to its own length: {nh['capped_km']:,.0f} of {nh['capped_base_km']:,.0f} km "
              f"({(nh['capped_coverage'] or 0):.0%})**; with a line drawn {nh['capped_km_with_line']:,.0f} km "
              f"({(nh['capped_coverage_with_line'] or 0):.0%}) (2019 per-NH lengths; NHs declared later have none).",
              f"- NH numbers from the NH field only: {nh['our_distinct_nh_field']} distinct, "
              f"{nh['missing_field_only']} official NHs missing.", "",
              "Biggest missing NHs (2019 km):", "", "| NH | km | states | route |", "|---|---:|---|---|"]
        L += [f"| {e['nh']} | {e['km'] or 0:,.0f} | {_md_cell(', '.join(e['states']))} | {_md_cell((e.get('route') or '')[:90])} |"
              for e in nh["biggest_missing"]]
        L += ["", "| state | MoRTH km 2024 | our km (raw) | NH km 2019 | ours, capped | % | with line | % | NHs missing |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for r in sorted(nh["per_state"], key=lambda r: -(r["official_km"] or 0)):
            L.append(f"| {r['state']} | {r['official_km']:,.0f} | {r['our_km']:,.0f} | {r['capped_base_km']:,.0f} | "
                     f"{r['capped_km']:,.0f} | {(r['capped_coverage'] or 0):.0%} | {r['capped_km_with_line']:,.0f} | "
                     f"{(r['capped_coverage_with_line'] or 0):.0%} | {r['missing_nhs']} of {r['official_nhs']} |")
        L.append("")
    mo = metro_open_table(d)
    if any("official_km" in r for r in mo):
        L += ["## Metro running length vs the official city-wise figure", "",
              f"Ours = the sum of the running lines' open km (what /metro/ shows); tolerance max({METRO_OPEN_TOL_KM:g} km, "
              f"{METRO_OPEN_TOL_PCT:.0%}) plus the km our sources say opened after the official date.", "",
              "| city | ours km | of it on the map or news only | suspended | official km | as of | opened since | diff | ok |",
              "|---|---:|---:|---:|---:|---|---:|---:|---|"]
        for r in mo:
            if "official_km" in r:
                L.append(f"| {_md_cell(r['city'])} | {r['ours_km']:g} | {r['ours_approx_km']:g} | {r['suspended_km']:g} | "
                         f"{r['official_km']:g} | "
                         f"{r['official_date']} | {r['opened_since_km']:g} | {r['diff_km']:+g} | "
                         f"{'yes' if r['within'] else '**no**'} |")
        L.append("")
    L += ["## Findings per check", "", "| check | findings | rules |", "|---|---:|---|"]
    for c, _ in CHECKS:
        rs = ", ".join(f"{r} {n}" for (cc, r), n in sorted(rule_counts.items()) if cc == c)
        L.append(f"| {c} | {counts.get(c, 0)} | {rs or '—'} |")
    for k, v in d.skipped.items():
        if v:
            L.append(f"\nLeft out ({k}): {len(v)} {SKIP_WHY.get(k, '')}")
    if errors:
        L += ["", "Checks that failed: " + "; ".join(f"{k}: {v}" for k, v in errors.items())]
    L += ["", f"## Top {top} by severity", "", "| # | sev | check | entity | name | finding |", "|---:|---:|---|---|---|---|"]
    for i, f in enumerate(findings[:top], 1):
        L.append(f"| {i} | {f.severity} | {f.check} | `{f.entity_id}` | {_md_cell(f.name[:70])} | {_md_cell(f.summary[:220])} |")
    L += ["", "## Source health", "", "| source | status | last ok fetch | fetches 30 d | errors 30 d | new rows 30 d |",
          "|---|---|---|---:|---:|---:|"]
    for r in source_table(d):
        L.append(f"| {r['source']} | {_md_cell(r['status'])} | {_md_cell(r['last_ok_fetch'])} | {r['fetches_30d']} | "
                 f"{r['errors_30d']} | {r['new_rows_30d']} |")
    blocked = [f for f in findings if f.check == "source_health" and "blocked" in (f.rules or [f.rule])]
    if blocked:
        L += ["", "Blocked / not read:", ""] + [f"- {f.name}: {f.summary[:160]}" for f in blocked]
    L.append("")
    return "\n".join(L)


def run(db_path: str | Path | None = None, out_dir: Path | None = None, today: date | None = None,
        only: list[str] | None = None, top: int = TOP_N) -> dict:
    path = db_path or (config.DB_URL[len("sqlite:///"):] if config.DB_URL.startswith("sqlite:///") else None)
    if not path:
        raise ValueError("the audit reads a SQLite file; set --db")
    d = load(path, today)
    findings, errors = run_checks(d, only)
    jp, mp = write_reports(d, findings, errors, out_dir or AUDIT_DIR, top)
    return {"json": str(jp), "md": str(mp), "findings": len(findings),
            "counts": dict(Counter(f.check for f in findings)), "errors": errors}


# ---------------------------------------------------------------------------
# CLI: tracker audit run
# ---------------------------------------------------------------------------

def _cli():
    import typer

    app = typer.Typer(add_completion=False, help="Data-gap audit (read-only): stale, unreadable or never-matched sources.")

    @app.command("run")
    def run_cmd(db: str = typer.Option(None, "--db", help="SQLite file (default data/tracker.db)."),
                out: str = typer.Option(None, "--out", help="Output directory (default data/audit)."),
                day: str = typer.Option(None, "--date", help="Audit date YYYY-MM-DD (default today)."),
                check: list[str] = typer.Option(None, "--check", "-c", help="Only these checks (repeatable)."),
                top: int = typer.Option(TOP_N, "--top", help="Findings listed in the .md summary.")):
        """Run every check; write data/audit/<date>.json and .md. Never writes to the DB, never fetches."""
        res = run(db, Path(out) if out else None, to_date(day) if day else None, check or None, top)
        typer.echo(f"{res['findings']} findings -> {res['json']}, {res['md']}")
        for c, _ in CHECKS:
            typer.echo(f"  {c:24} {res['counts'].get(c, 0)}")
        if res["errors"]:
            for k, v in res["errors"].items():
                typer.echo(f"  check {k} failed: {v}")
            raise typer.Exit(1)

    return app


app = _cli()
