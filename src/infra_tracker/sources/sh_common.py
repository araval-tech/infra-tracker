"""Shared pieces of the state & city roads framework: state highways (layer `state_highway`, `tracker sh`) and major city
road projects (layer `city_road`, `tracker cr`). Config, tables, engine, polite client, ids, the land-record /
personal-data guards and text helpers. The state-built expressways (`state_expressway`, `tracker sx`) are a sibling
layer with their own modules; the export groups all three as "state & city roads".

Rows live in the generic `registry_projects` / `registry_project_versions` tables (layer `state_highway` or
`city_road`, agency = the state / city body's key, e.g. `KSHIP`, `BSRDCL`, `GHMC`; id `<agency lower>:<slug>` or
`<agency lower>:<slug>/<package>`; public id `<agency lower>-<slug>[-<package>]`). Their own data:

  sh_facts         every fact observed about a row, one per (layer, project, field, value, source): the value, where
                   it was read (url, document, quote), whether the quote occurs verbatim in the stored source, the
                   source tier (agency | lender | pib | curated | dipr | news | osm | config). A row is resolved from
                   its facts, so every shown value has a source behind it. Facts about a state expressway that a
                   state-highway source covers are kept here with layer `state_expressway` and the sx registry id
                   (the sx registry builds its own rows; these are cross-source facts the export attaches).
  sh_snapshots     one row per snapshot and layer (date, fingerprint, counts).
  sh_state         small key / value store (refresh cursors).
  sh_tender_links  tenders (our tenders table) linked to a row: SH number + place / district + chainage, with score
                   and reasons (own table; tender_link.py's links are untouched).

The SQLite file is shared with other crawlers: 60 s busy timeout, short transactions, and the file is backed up before
these tables are first created.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote

from sqlalchemy import Boolean, Column, Float, Integer, MetaData, String, Table, Text, create_engine, inspect, select

from .. import config, db

SH = "state_highway"
CR = "city_road"
SX = "state_expressway"
LAYERS = (SH, CR)
SOURCE = {SH: "state_highways", CR: "city_roads"}  # source_status / runs key
CONFIG_FILE = {SH: config.REPO_ROOT / "config" / "state_highways.toml", CR: config.REPO_ROOT / "config" / "city_roads.toml"}
MIN_INTERVAL = 2.0  # seconds between requests to one host (the task floor is 1.5 s)
BUSY_TIMEOUT_S = 60

# source names (documents.source / fetches.source)
SRC_WB = "sh_wb"  # World Bank projects API records + document texts (cleaned excerpts)
SRC_ADB = "sh_adb"  # ADB IATI activity records + project pages (cleaned excerpts)
SRC_AGENCY = "sh_agency"  # state / city agency pages, PDFs, workbooks (cleaned)
SRC_OSM = "sh_osm"  # Overpass responses

TIERS = ("agency", "lender", "pib", "curated", "dipr", "news", "tender", "osm", "config")
OFFICIAL_TIERS = ("agency", "lender", "pib", "curated")  # may feed a field, the story or a top box (evidence rule)

sh_metadata = MetaData()

sh_facts = Table(
    "sh_facts", sh_metadata,
    Column("id", String(64), primary_key=True),
    Column("layer", String(24), nullable=False, index=True),
    Column("project_key", String(200), nullable=False, index=True),
    Column("field", String(40), nullable=False, index=True),
    Column("value", Text, nullable=False),  # JSON
    Column("as_of", String(10)),
    Column("source", String(40), nullable=False),
    Column("tier", String(20), nullable=False),
    Column("source_url", Text),
    Column("source_title", Text),
    Column("doc_id", String(64)),
    Column("evidence", Text),
    Column("quote_verified", Boolean),
    Column("extractor", String(20), nullable=False),  # rule | config
    Column("confidence", Float, nullable=False),
    Column("data", Text),
    Column("first_seen_at", String(40)),
    Column("last_seen_at", String(40)),
)

sh_snapshots = Table(
    "sh_snapshots", sh_metadata,
    Column("id", String(48), primary_key=True),
    Column("layer", String(24), nullable=False, index=True),
    Column("snapshot_date", String(10), nullable=False, index=True),
    Column("taken_at", String(40), nullable=False),
    Column("fingerprint", String(64)),
    Column("projects", Integer),
    Column("facts", Integer),
    Column("status", String(20), nullable=False),  # ok | unchanged | error
    Column("stats", Text),
)

sh_state = Table(
    "sh_state", sh_metadata,
    Column("key", String(80), primary_key=True),
    Column("value", Text),
    Column("updated_at", String(40)),
)

sh_tender_links = Table(
    "sh_tender_links", sh_metadata,
    Column("id", String(64), primary_key=True),
    Column("layer", String(24), nullable=False, index=True),
    Column("registry_id", String(200), nullable=False, index=True),
    Column("tender_id", String(80), nullable=False, index=True),
    Column("score", Float, nullable=False),
    Column("status", String(12), nullable=False),  # accepted | review
    Column("reasons", Text),  # JSON list
    Column("sh_numbers", Text),  # JSON list the tender and the row share
    Column("updated_at", String(40)),
)


# ---------------------------------------------------------------------------
# engine
# ---------------------------------------------------------------------------

def get_engine(url: str | None = None):
    url = url or config.DB_URL
    kw = {"connect_args": {"timeout": BUSY_TIMEOUT_S}} if url.startswith("sqlite") else {}
    eng = create_engine(url, future=True, **kw)
    if url.startswith("sqlite:///"):
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    ensure_tables(eng, url)
    return eng


def ensure_tables(eng, url: str | None = None) -> str | None:
    """Create missing core and sh_* tables; an existing SQLite file is backed up first. Returns the backup path."""
    have = set(inspect(eng).get_table_names())
    missing = [t for t in (*db.metadata.tables, *sh_metadata.tables) if t not in have]
    if not missing:
        return None
    backup = None
    u = url or str(eng.url)
    if have and u.startswith("sqlite:///"):
        backup = db.backup_sqlite(u, label="bak-premigrate-sh")
    db.metadata.create_all(eng)
    sh_metadata.create_all(eng)
    return backup


def get_state(conn, key: str, default=None):
    r = conn.execute(select(sh_state.c.value).where(sh_state.c.key == key)).first()
    return db.loads(r.value, default) if r else default


def set_state(conn, key: str, value) -> None:
    conn.execute(sh_state.delete().where(sh_state.c.key == key))
    conn.execute(sh_state.insert().values(key=key, value=db.dumps(value), updated_at=db.now_iso()))


def polite_client(source: str, run_id: str | None, engine, *, hosts: tuple[str, ...] = (), **kw):
    """PoliteClient (UA infra-tracker/0.1, robots.txt, no Referer) with >= MIN_INTERVAL between requests per host."""
    from ..http import PoliteClient
    for h in hosts:
        if config.HOST_MIN_INTERVAL.get(h, 0) < MIN_INTERVAL:
            config.HOST_MIN_INTERVAL[h] = MIN_INTERVAL
    if config.DEFAULT_MIN_INTERVAL < MIN_INTERVAL:
        config.DEFAULT_MIN_INTERVAL = MIN_INTERVAL
    return PoliteClient(source, run_id, engine=engine, **kw)


# a bot-challenge interstitial (Cloudflare "Just a moment...", Akamai, ...) is a gate: recorded as blocked, never passed
_CHALLENGE = re.compile(r"<title>\s*Just a moment\.\.\.\s*</title>|cf-chl|challenge-platform|Attention Required!", re.I)


def is_challenge(text: str) -> bool:
    return bool(_CHALLENGE.search((text or "")[:4000]))


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

@lru_cache(maxsize=8)
def load_config(layer: str = SH, path: str | None = None) -> dict:
    p = Path(path) if path else CONFIG_FILE[layer]
    if not p.exists():
        return {"settings": {}, "agency": [], "programme": [], "page": [], "project": []}
    with open(p, "rb") as fh:
        cfg = tomllib.load(fh)
    ags = {a["key"]: a for a in cfg.get("agency", [])}
    ids = []
    for kind in ("programme", "project"):
        for e in cfg.get(kind, []):
            if e["agency"] not in ags:
                raise ValueError(f"{p.name}: {e['id']} names unknown agency {e['agency']}")
            if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", e["id"]):
                raise ValueError(f"{p.name}: bad id {e['id']!r}")
            ids.append(f"{e['agency']}:{e['id']}")
    for pg in cfg.get("page", []):
        if pg["agency"] not in ags:
            raise ValueError(f"{p.name}: page {pg['url']} names unknown agency {pg['agency']}")
    if len(ids) != len(set(ids)):
        raise ValueError(f"{p.name}: duplicate ids")
    return cfg


def agencies(cfg: dict) -> dict[str, dict]:
    return {a["key"]: a for a in cfg.get("agency", [])}


def programmes(cfg: dict) -> list[dict]:
    return list(cfg.get("programme", []))


LENDER_FIELDS = ("length_km", "cost", "actual_completion", "status_hint", "contractor")


def lender_documents(cfg: dict, path: str | None = None) -> list[dict]:
    """config/sh_lender_documents.toml (see its header) for the programmes of this config."""
    p = Path(path) if path else config.REPO_ROOT / "config" / "sh_lender_documents.toml"
    if not p.exists():
        return []
    ids = {x["id"] for x in programmes(cfg)}
    with open(p, "rb") as fh:
        docs = [d for d in tomllib.load(fh).get("document", []) if d["programme"] in ids]
    for d in docs:
        for f in d["fact"]:
            if f["field"] not in LENDER_FIELDS or not f["quote"] or len(f["quote"]) > 400:
                raise ValueError(f"sh_lender_documents.toml: bad fact {f['field']!r} for SH-{f['sh']} of {d['programme']}")
    return docs


def lender_quotes(doc: dict) -> list[str]:
    return list(dict.fromkeys(q for f in doc["fact"] for q in (f["quote"], f.get("also")) if q))


def projects(cfg: dict) -> list[dict]:
    return list(cfg.get("project", []))


def pages(cfg: dict) -> list[dict]:
    return list(cfg.get("page", []))


def settings(cfg: dict) -> dict:
    return cfg.get("settings", {})


# ---------------------------------------------------------------------------
# ids
# ---------------------------------------------------------------------------

def slug(text: str, words: int = 10) -> str:
    """A stable slug from a work's name: ascii words, at most `words` of them."""
    s = re.sub(r"[^a-z0-9]+", " ", (text or "").lower().replace("&", " and "))
    toks = [t for t in s.split() if t not in {"of", "the", "and", "in", "at", "on", "for", "a", "an", "km", "rd"}]
    return "-".join(toks[:words]) or "work"


def registry_id(agency: str, key: str, package: str | None = None) -> str:
    return f"{agency.lower()}:{key}" + (f"/{package}" if package else "")


def public_id(rid: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", rid.lower()).strip("-")


def parent_of(rid: str) -> str | None:
    return rid.split("/", 1)[0] if "/" in rid else None


def fact_id(layer: str, project_key: str, field: str, value, source_key: str) -> str:
    v = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(f"{layer}|{project_key}|{field}|{v}|{source_key}".encode()).hexdigest()[:32]


def package_key(no: str) -> str:
    """'WEP-1' / 'WEP1' -> 'wep-1'; 'AEP3A' -> 'aep-3a'; 'U1' -> 'u-1'; 'SH-82' -> 'sh-82'."""
    s = re.sub(r"[^a-z0-9]+", "", (no or "").lower())
    m = re.fullmatch(r"([a-z]+)(\d+[a-z]?)", s)
    return f"{m.group(1)}-{m.group(2)}" if m else (re.sub(r"[^a-z0-9]+", "-", (no or "").lower()).strip("-") or "package")


# ---------------------------------------------------------------------------
# guards: land records, personal data
# ---------------------------------------------------------------------------

# land-acquisition / plot / khasra / R&R / land-record material: never fetched (URL or link title) and land columns are
# dropped from tables. Word-bounded so state names ("Nagaland", "Andaman and Nicobar Islands") never trip it.
_LAND = re.compile(
    r"(?<![a-z])land(?:s)?(?![a-z])|land[\s_-]*(?:acq|record|bank|pool|allot|compens)|landacq|"
    r"\bbhoomi\b|\bbhumi\b|bhu[\s_-]?abhilekh|khasra|khatauni|\bkhata\b|\bplots?\b|arbitrat|acquisition|"
    r"\bLAQ\b|\bLA\b|\bR\s*&\s*R\b|\bRAP\b|resettlement|rehabilitation\s+(?:and|&)\s+resettlement|\bawardee|"
    r"compensation|mutation|jamabandi|girdawari|\bparcels?\b|"
    r"भूमि|भू-|खसरा|खतौनी|अर्जन|अधिग्रहण|प्रतिकर|मुआवजा", re.I)


def is_land_material(url: str | None, title: str | None = None) -> bool:
    """True for land-acquisition, plot, khasra, R&R or land-record pages / layers / PDFs (by URL or link title)."""
    u = unquote(url or "")
    u = re.sub(r"(?i)nagaland|islands?|highland|landmark|thailand|land\s*port", " ", u)
    t = re.sub(r"(?i)nagaland|islands?|highland|landmark|thailand|land\s*port", " ", title or "")
    return bool(_LAND.search(u) or _LAND.search(t))


def is_land_column(header: str | None) -> bool:
    """A table column about land (area, acquisition, compensation): dropped before anything is stored."""
    return bool(re.search(r"(?i)(?<![a-z])land(?![a-z])|\bLA\b|acqui|compensat|\bR\s*&\s*R\b|resettle", header or ""))


def redact(text: str) -> tuple[str, int]:
    """Phone numbers, e-mail addresses and the personal names next to them removed (the sx guard)."""
    from .state_expressway_common import redact as _redact
    return _redact(text)


def redact_obj(obj):
    """`redact` applied to every string inside a JSON-like value (parsed rows kept in document meta)."""
    if isinstance(obj, str):
        return redact(obj)[0]
    if isinstance(obj, list):
        return [redact_obj(x) for x in obj]
    if isinstance(obj, dict):
        return {k: redact_obj(v) for k, v in obj.items()}
    return obj


_PERSON_FIELDS = re.compile(r"(?i)team|leader|officer|contact|staff|upi|email|phone|mobile|person|manager|author|director|name_of_officer")


def scrub_record(rec: dict, allowed: tuple[str, ...]) -> dict:
    """Only whitelisted keys of a lender record (never staff names / team-leader ids / contacts)."""
    return {k: v for k, v in rec.items() if k in allowed and not _PERSON_FIELDS.search(k)}


# ---------------------------------------------------------------------------
# text
# ---------------------------------------------------------------------------

_PUNCT = str.maketrans({"–": "-", "—": "-", "−": "-", "‐": "-", "‑": "-", "’": "'", "‘": "'", "“": '"', "”": '"',
                        "\xa0": " "})


def norm_text(s: str) -> str:
    s = (s or "").translate(_PUNCT).lower()
    s = re.sub(r"[\"'`]", "", s)
    s = re.sub(r"\s*-\s*", "-", s)
    return " ".join(s.split())


def quote_in(quote: str, haystack: str) -> bool:
    q = norm_text(quote)
    return bool(q) and q in norm_text(haystack)


# "SH-82", "SH 82", "S.H. 82", "SH82", "State Highway No. 82", "State Highway-82", "SH-5A"; not "SH1)" sub-headings
_SH_END = r"(?![A-Za-z\d]|\.\d|\s*(?:mtr|m\b|km\b))"
_SH = re.compile(r"(?<![A-Za-z])(?:[Ss]\.\s?[Hh]\.|SH|Sh)\s?[-–.:]?\s?(?:[Nn]o\.?\s*)?(\d{1,3}[A-Z]?)" + _SH_END + "|"
                 r"\b(?i:state\s+high\s?way)\s*(?:[Nn]o\.?\s*)?[-–:]?\s*(\d{1,3}[A-Z]?)" + _SH_END + "|"
                 r"राज्य\s*(?:राज)?\s*मार्ग\s*(?:संख्या|सं\.?)?\s*[-–:]?\s*(\d{1,3})")


def sh_numbers(text: str) -> list[str]:
    """State-highway numbers named in a text, in order, upper-case ('SH-45 and SH 5a' -> ['45', '5A'])."""
    out = []
    t = text or ""
    for m in _SH.finditer(t):
        if t[m.end():m.end() + 1] == ")" and t[max(0, m.start() - 1):m.start()] != "(":
            continue  # "SH1) Construction of …": a numbered sub-heading, not a state highway
        n = (m.group(1) or m.group(2) or m.group(3) or "").upper().lstrip("0") or "0"
        if n != "0" and n not in out:
            out.append(n)
    return out


def lakh_to_cr(v: float | None) -> float | None:
    return None if v is None else round(v / 100.0, 4)


def num(s: str | None) -> float | None:
    if s is None:
        return None
    t = str(s).replace(",", "").strip()
    m = re.fullmatch(r"[-+]?\d+(?:\.\d+)?", t)
    return float(t) if m else None
