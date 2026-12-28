"""Shared pieces of the state-expressway registry (UPEIDA, MSRDC, HSIIDC, ...): config, tables, engine, polite
client, ids, the land-record / contact-data guards, and agency-page text helpers.

State expressways live in the generic `registry_projects` / `registry_project_versions` tables (layer
`state_expressway`, agency = the state body's key, e.g. `UPEIDA`; id `<agency lower>:<slug>` or
`<agency lower>:<slug>/<package>`; public id `<agency lower>-<slug>[-<package>]`). Their own data:

  sx_facts       every fact observed about an expressway or package, one row per (project, field, value, source):
                 the value, where it was read (url, document, quote), whether the quote occurs verbatim in the stored
                 source, the source tier (agency | pib | dipr | news | curated | osm). A registry row is resolved from
                 its facts, so every shown value has a source behind it.
  sx_snapshots   one row per snapshot (date, fingerprint, counts), like rail_snapshots.
  sx_state       small key / value store (PIB backfill done, news rotation cursor).

The SQLite file is shared with other crawlers: 60 s busy timeout, short transactions, and the file is backed up
before these tables are first created.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from functools import lru_cache
from pathlib import Path

from sqlalchemy import Boolean, Column, Float, Integer, MetaData, String, Table, Text, create_engine, inspect, select

from .. import config, db

SOURCE = "state_expressways"
LAYER = "state_expressway"
CONFIG_FILE = config.REPO_ROOT / "config" / "state_expressways.toml"
MIN_INTERVAL = 2.5  # seconds between requests to one host
BUSY_TIMEOUT_S = 60

# source names (documents.source / fetches.source)
SRC_AGENCY = "sx_agency"  # agency pages + progress PDFs (UPEIDA, HSIIDC, ...)
SRC_DIPR = "sx_dipr"  # state information-department releases (Mahasamvad)
SRC_OSM = "sx_osm"  # Overpass responses
SRC_PIB = "pib"  # shared with the enrichment crawler (same keys, never fetched twice)
SRC_NEWS = "news"  # shared with the enrichment crawler

TIERS = ("agency", "pib", "curated", "dipr", "news", "osm", "config")
OFFICIAL_TIERS = ("agency", "pib", "curated")  # may feed the story / top boxes (the evidence rule)

sx_metadata = MetaData()

sx_facts = Table(
    "sx_facts", sx_metadata,
    Column("id", String(64), primary_key=True),
    Column("project_key", String(160), nullable=False, index=True),  # registry id, e.g. upeida:ganga-expressway
    Column("field", String(40), nullable=False, index=True),
    Column("value", Text, nullable=False),  # JSON
    Column("as_of", String(10)),
    Column("source", String(40), nullable=False),  # sx_agency | pib | sx_dipr | news | curated | sx_osm | config
    Column("tier", String(20), nullable=False),  # agency | pib | curated | dipr | news | osm | config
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

sx_snapshots = Table(
    "sx_snapshots", sx_metadata,
    Column("id", String(40), primary_key=True),
    Column("snapshot_date", String(10), nullable=False, index=True),
    Column("taken_at", String(40), nullable=False),
    Column("fingerprint", String(64)),
    Column("projects", Integer),
    Column("facts", Integer),
    Column("status", String(20), nullable=False),  # ok | unchanged | error
    Column("stats", Text),
)

sx_state = Table(
    "sx_state", sx_metadata,
    Column("key", String(80), primary_key=True),
    Column("value", Text),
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
    """Create missing core and sx_* tables; an existing SQLite file is backed up first. Returns the backup path."""
    have = set(inspect(eng).get_table_names())
    missing = [t for t in (*db.metadata.tables, *sx_metadata.tables) if t not in have]
    if not missing:
        return None
    backup = None
    u = url or str(eng.url)
    if have and u.startswith("sqlite:///"):
        backup = db.backup_sqlite(u, label="bak-premigrate-sx")
    db.metadata.create_all(eng)
    sx_metadata.create_all(eng)
    return backup


def get_state(conn, key: str, default=None):
    r = conn.execute(select(sx_state.c.value).where(sx_state.c.key == key)).first()
    return db.loads(r.value, default) if r else default


def set_state(conn, key: str, value) -> None:
    conn.execute(sx_state.delete().where(sx_state.c.key == key))
    conn.execute(sx_state.insert().values(key=key, value=db.dumps(value), updated_at=db.now_iso()))


def polite_client(source: str, run_id: str | None, engine, *, hosts: tuple[str, ...] = (), **kw):
    """PoliteClient (UA infra-tracker/0.1, robots.txt, raw store) with >= MIN_INTERVAL between requests per host."""
    from ..http import PoliteClient
    for h in hosts:
        if config.HOST_MIN_INTERVAL.get(h, 0) < MIN_INTERVAL:
            config.HOST_MIN_INTERVAL[h] = MIN_INTERVAL
    if config.DEFAULT_MIN_INTERVAL < MIN_INTERVAL:
        config.DEFAULT_MIN_INTERVAL = MIN_INTERVAL
    return PoliteClient(source, run_id, engine=engine, **kw)


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

@lru_cache(maxsize=4)
def load_config(path: str | None = None) -> dict:
    p = Path(path) if path else CONFIG_FILE
    with open(p, "rb") as fh:
        cfg = tomllib.load(fh)
    agencies = {a["key"]: a for a in cfg.get("agency", [])}
    for e in cfg.get("expressway", []):
        if e["agency"] not in agencies:
            raise ValueError(f"state_expressways.toml: {e['id']} names unknown agency {e['agency']}")
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", e["id"]):
            raise ValueError(f"state_expressways.toml: bad id {e['id']!r}")
    ids = [e["id"] for e in cfg.get("expressway", [])]
    if len(ids) != len(set(ids)):
        raise ValueError("state_expressways.toml: duplicate expressway ids")
    return cfg


def agencies(cfg: dict) -> dict[str, dict]:
    return {a["key"]: a for a in cfg.get("agency", [])}


def expressways(cfg: dict) -> list[dict]:
    return list(cfg.get("expressway", []))


def settings(cfg: dict) -> dict:
    return cfg.get("settings", {})


# ---------------------------------------------------------------------------
# ids
# ---------------------------------------------------------------------------

def registry_id(agency: str, slug: str, package: str | None = None) -> str:
    return f"{agency.lower()}:{slug}" + (f"/{package}" if package else "")


def public_id(rid: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", rid.lower()).strip("-")


def parent_of(rid: str) -> str | None:
    return rid.split("/", 1)[0] if "/" in rid else None


def fact_id(project_key: str, field: str, value, source_key: str) -> str:
    v = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(f"{project_key}|{field}|{v}|{source_key}".encode()).hexdigest()[:32]


# ---------------------------------------------------------------------------
# guards: land records, contact data
# ---------------------------------------------------------------------------

# land-acquisition / plot / khasra / land-record material: never fetched (checked on the URL and on the link's title)
_LAND = re.compile(r"land|bhoomi|bhumi|bhu[- ]?abhilekh|khasra|khatauni|khata|plot|arbitrat|acqui|\bLA\b|\bLS\b|"
                   r"awardee|compensation|mutation|jamabandi|girdawari|parcel|"
                   r"भूमि|भू-|खसरा|खतौनी|अर्जन|अधिग्रहण|प्रतिकर|मुआवजा", re.I)


def is_land_material(url: str | None, title: str | None = None) -> bool:
    """True for land-acquisition, plot, khasra or land-record pages / layers / PDFs (by URL or link title)."""
    from urllib.parse import unquote
    return bool(_LAND.search(unquote(url or "")) or _LAND.search(title or ""))


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|[\w.+-]+\s*\[\s*at\s*\]\s*[\w-]+(?:\s*\[\s*dot\s*\]\s*[\w-]+)+", re.I)
_LABEL = r"(?:mob(?:ile)?|ph(?:one)?|tel(?:ephone)?|contact(?:\s+no)?|cell|cug(?:\s+no)?|fax|e-?mail(?:\s+id)?)\s*(?:no\.?)?"
_PHONE = re.compile(
    rf"(?:{_LABEL}\s*[:.\-]?\s*)?(?:"
    r"(?<!\d)(?:\+?91[\s-]?|0)?[6-9]\d{9}(?!\d)|"  # mobile
    r"(?<!\d)\+91[\s-]?[6-9]\d{4}[\s-]\d{5}(?!\d)|"  # mobile printed in two groups: +91 75888 70099
    r"(?:(?<!\d)\+?(?:91[\s-]?)?0?\d{2,4}[\s-]\d{6,8}|"  # landline 0522-4004523 / +91-522-4004523
    r"\(\s*0?\d{2,4}\s*\)\s*[-–]?\s*\d{6,8}|"  # (022) 26433826
    r"(?<!\d)(?:\+?91[\s-]?)?0\d{2,4}\s*[-–]\s*\d{6,8})"  # 022- 26417893, '022 -\n26517900'
    r"(?:\s*[,/]\s*\d{3,8}(?!\d))*(?!\d)|"  # and the numbers listed after it: ', 26517956/957'
    r"(?<!\d)1800[\s-]?\d{3,4}[\s-]?\d{4}(?!\d)"  # toll-free: 1800-180-1234, 1800 3070 2232
    r")"
    rf"|{_LABEL}(?:[\s.]*no\.?)?[\s:.\-/]*(?:[6-9]\d{{4}}[\s-]\d{{5}}|\d{{8}})(?!\d)",  # labelled: 'Mob. 75888 70099', 'Tel. No.: - /26400190'
    re.I)
_HONORIFIC_NAME = re.compile(r"\b(?:Shri|Smt|Sri|Kum|Mr|Mrs|Ms|Dr|Er)\.?\s+(?:[A-Z][a-z]+\.?\s*){1,4}")


def redact(text: str) -> tuple[str, int]:
    """Remove phone numbers and e-mail addresses (incl. 'name[at]host[dot]in'), and a personal name (honorific +
    capitalised words) within 120 characters before one of them, e.g. a web manager's name in a page footer.
    Repeated until nothing more is removed: a number that followed another ('Tel. No.: 022-2640xxxx /2640xxxx') sits
    next to its label once the first is gone. Returns (clean text, number of values removed)."""
    total = 0
    for _ in range(4):
        text, n = _redact_once(text)
        total += n
        if not n:
            break
    return text, total


def _redact_once(text: str) -> tuple[str, int]:
    if not text:
        return text, 0
    n = 0
    spans = [(m.start(), m.end()) for m in _EMAIL.finditer(text)] + [(m.start(), m.end()) for m in _PHONE.finditer(text)]
    if not spans:
        return text, 0
    cut = []
    for s, e in spans:
        cut.append((s, e))
        for m in _HONORIFIC_NAME.finditer(text, max(0, s - 120), s):
            cut.append((m.start(), m.end()))
    cut.sort()
    out, last = [], 0
    for s, e in cut:
        if s < last:
            last = max(last, e)
            continue
        out.append(text[last:s])
        last = e
        n += 1
    out.append(text[last:])
    clean = "".join(out)
    clean = re.sub(r"\(\s*(?:[,;/&]\s*)*\)", "", clean)
    clean = re.sub(r"[ \t]{2,}", " ", clean)
    return clean, n


def has_contact_data(text: str) -> bool:
    return bool(_EMAIL.search(text or "") or _PHONE.search(text or ""))


# ---------------------------------------------------------------------------
# text
# ---------------------------------------------------------------------------

_PUNCT = str.maketrans({"–": "-", "—": "-", "−": "-", "‐": "-", "‑": "-", "’": "'", "‘": "'", "“": '"', "”": '"',
                        "\xa0": " "})


def norm_text(s: str) -> str:
    """Whitespace / dash / quote-insensitive form used to check that a quote occurs in its source."""
    s = (s or "").translate(_PUNCT).lower()
    s = re.sub(r"[\"'`]", "", s)
    s = re.sub(r"\s*-\s*", "-", s)
    return " ".join(s.split())


def quote_in(quote: str, haystack: str) -> bool:
    q = norm_text(quote)
    return bool(q) and q in norm_text(haystack)


def alias_res(e: dict) -> tuple[list[re.Pattern], list[re.Pattern]]:
    return ([re.compile(a, re.I) for a in e.get("aliases") or []],
            [re.compile(a, re.I) for a in e.get("not_aliases") or []])


def names_expressway(text: str, e: dict) -> bool:
    """The text (a title) names this expressway: an alias matches and no exclusion does."""
    pos, neg = alias_res(e)
    t = " ".join((text or "").translate(_PUNCT).split())
    return any(p.search(t) for p in pos) and not any(n.search(t) for n in neg)
