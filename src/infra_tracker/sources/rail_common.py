"""Shared pieces of the rail registry (Indian Railways capacity works, DFCCIL, NHSRCL): config, tables, engine,
polite client, ids, name normalisation.

Rail projects live in the generic `registry_projects` / `registry_project_versions` tables (agency `rail` | `hsr` |
`dfc`, id `rail:<zone>-<slug>`, public id `rail-<zone>-<slug>`). Rail-only data lives in `rail_*` tables:

  rail_facts       every fact observed about a project, one row per (project, field, value, source): the value,
                   where it was read (url, document, quote), whether the quote was found verbatim in the source, and
                   whether the source is official. A project's registry row is resolved from its facts, so every
                   shown value has a source behind it.
  rail_snapshots   one row per rail snapshot (date, facts fingerprint, counts), like registry_snapshots for NHAI.

The SQLite file is shared with other crawlers: every connection here has a 60 s busy timeout, transactions are
short (one document or one project at a time), and the file is backed up before rail tables are first created.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
import unicodedata
from functools import lru_cache
from pathlib import Path

from sqlalchemy import Boolean, Column, Float, Integer, MetaData, String, Table, Text, create_engine, inspect

from .. import config, db

SOURCE = "rail"
AGENCIES = ("rail", "hsr", "dfc")  # registry_projects.agency values owned by the rail registry
LAYER = "rail_registry"
CONFIG_FILE = config.REPO_ROOT / "config" / "rail.toml"
MIN_INTERVAL = 3.0  # seconds between requests to one host
BUSY_TIMEOUT_S = 60

rail_metadata = MetaData()

rail_facts = Table(
    "rail_facts", rail_metadata,
    Column("id", String(64), primary_key=True),  # sha256(project|field|value|source key)[:32]
    Column("project_key", String(120), nullable=False, index=True),  # registry id, e.g. rail:scr-guntur-bibinagar-doubling
    Column("field", String(40), nullable=False, index=True),
    Column("value", Text, nullable=False),  # JSON
    Column("as_of", String(10)),  # date the fact refers to / was published
    Column("source", String(40), nullable=False),  # pib | sansad | nhsrcl | kride | rvnl | ircon | news | osm | wikipedia
    Column("source_kind", String(20), nullable=False),  # official | news | community
    Column("source_url", Text),
    Column("source_title", Text),
    Column("doc_id", String(64)),  # documents.id when the fact comes from a stored document
    Column("evidence", Text),  # the words the fact was read from (quote)
    Column("quote_verified", Boolean),  # the evidence occurs verbatim in the stored source text
    Column("extractor", String(20), nullable=False),  # rule | llm | config
    Column("confidence", Float, nullable=False),
    Column("scope", String(20)),  # project | combined (a figure that covers several projects)
    Column("data", Text),  # JSON extras
    Column("first_seen_at", String(40)),
    Column("last_seen_at", String(40)),
)

rail_snapshots = Table(
    "rail_snapshots", rail_metadata,
    Column("id", String(40), primary_key=True),
    Column("snapshot_date", String(10), nullable=False, index=True),
    Column("taken_at", String(40), nullable=False),
    Column("fingerprint", String(64)),  # of all resolved project rows
    Column("projects", Integer),
    Column("facts", Integer),
    Column("status", String(20), nullable=False),  # ok | unchanged | error
    Column("stats", Text),  # JSON
)


# ---------------------------------------------------------------------------
# engine
# ---------------------------------------------------------------------------

def get_engine(url: str | None = None):
    """An engine on the shared DB with a busy timeout; core + rail tables created if missing (backup first)."""
    url = url or config.DB_URL
    kw = {"connect_args": {"timeout": BUSY_TIMEOUT_S}} if url.startswith("sqlite") else {}
    eng = create_engine(url, future=True, **kw)
    if url.startswith("sqlite:///"):
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    ensure_tables(eng, url)
    return eng


def ensure_tables(eng, url: str | None = None) -> str | None:
    """Create missing core and rail tables. An existing SQLite file is backed up first. Returns the backup path."""
    from . import rail_llm  # noqa: F401 - registers rail_llm_results on rail_metadata
    have = set(inspect(eng).get_table_names())
    missing = [t for t in (*db.metadata.tables, *rail_metadata.tables) if t not in have]
    if not missing:
        return None
    backup = None
    u = url or str(eng.url)
    if have and u.startswith("sqlite:///"):
        backup = db.backup_sqlite(u, label="bak-premigrate-rail")
    db.metadata.create_all(eng)
    rail_metadata.create_all(eng)
    return backup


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

@lru_cache(maxsize=2)
def load_config(path: str | None = None) -> dict:
    p = Path(path) if path else CONFIG_FILE
    with open(p, "rb") as fh:
        return tomllib.load(fh)


# ---------------------------------------------------------------------------
# ids and names
# ---------------------------------------------------------------------------

ZONES = {  # zone code -> name (Indian Railways zones; codes as used in ids)
    "cr": "Central Railway", "er": "Eastern Railway", "ecr": "East Central Railway", "ecor": "East Coast Railway",
    "nr": "Northern Railway", "ncr": "North Central Railway", "ner": "North Eastern Railway",
    "nfr": "Northeast Frontier Railway", "nwr": "North Western Railway", "sr": "Southern Railway",
    "scr": "South Central Railway", "ser": "South Eastern Railway", "secr": "South East Central Railway",
    "swr": "South Western Railway", "wr": "Western Railway", "wcr": "West Central Railway",
    "scor": "South Coast Railway", "kmrc": "Metro Railway Kolkata", "ir": "Indian Railways (zone not published)",
}
_ZONE_WORDS = sorted(((name.lower(), code) for code, name in ZONES.items() if code not in ("ir",)),
                     key=lambda x: -len(x[0]))


def zone_from_text(text: str | None) -> str | None:
    """'... on South Eastern Railway' -> 'ser' (longest zone name first, so 'South East Central' wins)."""
    t = " ".join((text or "").lower().split())
    for name, code in _ZONE_WORDS:
        if name in t:
            return code
    return None


_PUNCT = str.maketrans({"–": "-", "—": "-", "−": "-", "‐": "-", "‑": "-", "’": "'", "‘": "'", "“": '"', "”": '"',
                        "\xa0": " "})


def ascii_fold(s: str) -> str:
    return unicodedata.normalize("NFKD", (s or "").translate(_PUNCT)).encode("ascii", "ignore").decode("ascii")


def slugify(s: str, max_len: int = 60) -> str:
    s = ascii_fold(s).lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    if len(s) > max_len:
        s = s[:max_len].rsplit("-", 1)[0]
    return s


def registry_id(agency: str, zone: str, slug: str) -> str:
    return f"{agency}:{zone}-{slug}"


def public_id(rid: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", rid.lower()).strip("-")


_DASHES = re.compile(r"\s*[–—−‐-]+\s*")


_COMPOUNDS = re.compile(r"(?i)\b(semi|high|rail|road|multi|over|by|cum|non|single|double|broad|metre|meter)-(?=[a-z])")


def clean_name(s: str) -> str:
    """Normalise a project name as printed (dashes between places -> ' – ', spaces, stray punctuation).
    Hyphenated words ('High-Speed', 'Rail-cum-Road', 'Multi-tracking') keep their hyphen."""
    s = " ".join((s or "").replace("\xa0", " ").split())
    s = re.sub(r"\b(\d)\s+(st|nd|rd|th)\b", r"\1\2", s)
    s = _COMPOUNDS.sub(lambda m: m.group(1) + "\x00", s)
    s = re.sub(r"(?i)\x00cum-", "\x00cum\x00", s)
    s = _DASHES.sub(" – ", s).replace("\x00", "-")
    s = re.sub(r"([a-z])(Doubling|New Line|New line|Gauge|Multi|Third|Fourth)\b", r"\1 \2", s)
    s = re.sub(r"\s+([,.;:)])", r"\1", s)
    s = re.sub(r"([(])\s+", r"\1", s)
    return s.strip(" .;:,-–")


# words that describe the work, not a place
_WORK_WORDS = re.compile(
    r"\b(?:construction of|new (?:bg |broad gauge )?(?:rail(?:way)? )?lines?|rail(?:way)? lines?|line|lines|doubling|"
    r"double line|multi[- ]?tracking|multitracking|quadrupling|tripling|3rd|4th|5th|6th|third|fourth|fifth|sixth|"
    r"and|&|with|section|sections|single|railway|rail|project|projects|of|the|between|bg|broad gauge|gauge conversion|"
    r"electrification|including|existing|semi high[- ]speed|high[- ]speed|bypass|by[- ]pass|chord|"
    r"cantt|cantonment|jn|junction|road|halt|cabin|via)\b", re.I)


def place_tokens(name: str) -> list[str]:
    """Place names in a project name, in order: 'Gorakhpur Cantt – Valmiki Nagar doubling' -> ['gorakhpur', 'valmiki nagar']."""
    s = ascii_fold(name or "")
    s = re.sub(r"\([^)]*\)", lambda m: " – " + m.group(0)[1:-1] + " – ", s)  # '(via X)' -> separate part
    s = re.sub(r"(?i)\s+(?:via|to)\s+", " - ", s)
    parts = re.split(r"\s+[–—-]\s+|[–—]|\s*-\s*|,|/|\band\b|&", s)
    out = []
    for p in parts:
        p = _WORK_WORDS.sub(" ", p)
        p = re.sub(r"[^A-Za-z ]+", " ", p)
        p = " ".join(p.lower().split())
        if len(p) >= 3 and p not in out:
            out.append(p)
    return out


# One spelling per place, only for telling whether two projects are the same work (canon_places); never in ids or names
PLACE_SAME = {"bellary": "ballari", "hospet": "hosapete", "chickmagalur": "chikmagalur", "chikkamagaluru": "chikmagalur",
              "baiyyapanahalli": "baiyapannahalli", "baiyappanahalli": "baiyapannahalli", "chennasadra": "channasandra",
              "kamkhya": "kamakhya", "cstm": "csmt", "mughalsarai": "ddu", "pt deen dayal upadhyaya": "ddu",
              "pt deendayal upadhyaya": "ddu", "deen dayal upadhyaya": "ddu", "deen dayal upadhyay": "ddu",
              "allahabad": "prayagraj", "bargad": "bargarh", "shaktigarh": "saktigarh", "new prithala": "pirthala",
              "prithala": "pirthala", "sarighat": "saraighat", "ahmednagar": "ahilyanagar", "vijaywada": "vijayawada",
              "ballarshah": "balharshah", "yesvantpur": "yeshwanthpur", "yeshwantpur": "yeshwanthpur",
              "yeshvanthpur": "yeshwanthpur", "trivandrum": "thiruvananthapuram", "tuticorin": "thoothukudi",
              "thoothukodi": "thoothukudi", "tuticorn": "thoothukudi", "chickmagaluru": "chikmagalur"}
_FUSED = ((re.compile(r"\bto(?=[A-Z][a-z]{2})"), "to "),  # 'Baiyyapanahalli toHosur', 'Yeshwanthpur toChannasandra'
          (re.compile(r"(?i)(?<=[a-z]{4})doubling\b"), " doubling"),  # 'Chennasadradoubling'
          (re.compile(r"(?<=[a-z]{6})new\b"), " new"))  # 'Tiruvannamalainew line'


_NOT_A_PLACE = {"new", "double", "from", "ext", "extension", "upto"}


def unfuse(name: str) -> str:
    """Words a source printed without the space between them: 'Baiyyapanahalli toHosur doubling' -> '... to Hosur ...'."""
    for rx, rep in _FUSED:
        name = rx.sub(rep, name or "")
    return name


def canon_places(name: str) -> frozenset[str]:
    """The set of places a project name joins, one spelling each, order ignored, what follows 'with' / 'including' (a
    bridge, an extension's detail) left out: 'Hosapete – Ballari' = 'Bellary – Hosapete'; 'Baiyyapanahalli toHosur' =
    'Baiyapannahalli to Hosur'; 'Mughalsarai – Allahabad' = 'Pt. Deen Dayal Upadhyaya – Prayagraj'."""
    s = re.split(r"(?i)\s(?:with|including|incl\.?)\s", unfuse(name), maxsplit=1)[0]
    out = set()
    for t in place_tokens(s):
        t = PLACE_SAME.get(t, PLACE_SAME.get(t.replace(" ", ""), t))
        # a name printed without a dash between its places ('Manmad Jalgaon 3rd line') is one token: compare words
        for w in t.split():
            w = PLACE_SAME.get(w, w)
            if w not in _NOT_A_PLACE and len(w) >= 3:
                out.add(w)
    return frozenset(out)


def name_key(name: str, kind: str | None = None) -> str:
    """Matching key for a project: sorted place tokens + coarse kind. Two spellings of one project match."""
    toks = place_tokens(name)
    return "|".join(sorted(t.replace(" ", "") for t in toks)) + (f"#{kind}" if kind else "")


def fact_id(project_key: str, field: str, value, source_key: str) -> str:
    v = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(f"{project_key}|{field}|{v}|{source_key}".encode()).hexdigest()[:32]


def norm_text(s: str) -> str:
    """Whitespace/dash/quote-insensitive form used to verify that a quote occurs in a source."""
    s = ascii_fold(s or "").lower()
    s = re.sub(r"[‘’'`\"“”]", "", s)
    s = re.sub(r"[–—−‐-]", "-", s)
    s = re.sub(r"\b(\d)\s+(st|nd|rd|th)\b", r"\1\2", s)  # '4<sup>th</sup>' stored as '4 th'
    s = re.sub(r"\s*-\s*", "-", s)
    return " ".join(s.split())


def quote_in(quote: str, haystack: str) -> bool:
    q = norm_text(quote)
    return bool(q) and q in norm_text(haystack)


# ---------------------------------------------------------------------------
# opening vs construction progress
# ---------------------------------------------------------------------------
# A section or project counts as open only on explicit wording: "commissioned", "opened for traffic", "CRS
# sanctioned / authorised", "trains started / running", "passenger services". Construction progress never does, even
# with "completed" in it: "Tunnel (10.8 km) 94 % excavation completed", "Tunnel (14.6 km) Completed", "Track Linking:
# Full 18 Km Completed", "physical progress 80 %", "breakthrough achieved".

_OPENED = re.compile(
    r"\bcommissioned\b"
    r"|\bopen(?:ed)?\s+(?:for|to)\s+(?:(?:passenger|goods|freight|public)\b(?:\s+traffic)?|traffic\b)"
    r"|\bCRS\s+(?:has\s+)?(?:sanctioned|authori[sz]ed)\b"
    r"|\bCRS\s+(?:sanction|authori[sz]ation)\s+(?:has\s+been\s+|was\s+)?(?:received|obtained|granted|accorded)\b"
    r"|\b(?:sanction|authori[sz]ation)\s+(?:of|from|by)\s+(?:the\s+)?CRS\s+(?:has\s+been\s+|was\s+)?"
    r"(?:received|obtained|granted|accorded)\b"
    r"|\btrains?\s+(?:services?\s+|operations?\s+)?(?:have\s+|has\s+|are\s+|is\s+)?(?:been\s+)?(?:started|running|plying|commenced)\b"
    r"|\b(?:started|commenced|introduced)\s+(?:the\s+)?(?:train|passenger)\s+(?:services?|operations?)\b"
    r"|\bpassenger\s+(?:train\s+)?services?\b",
    re.I)
# written before the opening words in the same clause: not (yet) open, or only partly
_NOT_YET_BEFORE = re.compile(r"\b(?:not|no|yet|to\s+be|will|shall|would|could\s+be|may\s+be|likely|expected|"
                             r"target(?:ed)?|planned|proposed|scheduled|until|partly|partially|being)\b", re.I)
# written right after them: "passenger services to start …", "commissioned partly", "… awaited"
_NOT_YET_AFTER = re.compile(r"^\W*(?:(?:is|are|was|were|has|have)\s+)?(?:not|yet|to\s+(?:be|start|begin|commence|open|run)|"
                            r"will|shall|would|expected|likely|awaited|pending|planned|proposed|targeted|scheduled|"
                            r"partly|partially)\b", re.I)
# what construction progress is written about (a clause about these is progress, whatever its verb)
PROGRESS_WORDS = re.compile(
    r"excavat|tunnel|\bTBMs?\b|\bbor(?:ing|ed)\b|break[- ]?through|earth\s*work|\bformation\b|\blining\b|"
    r"track\s+(?:linking|laying)|\b(?:major|minor|important)\s+bridges?\b|\bROBs?\b|\bRUBs?\b|\bFOBs?\b|"
    r"station\s+buildings?|land\s+acqui|physical\s+progress|\d\s*%|\bper\s?cent\b",
    re.I)
_CLAUSE_SPLIT = re.compile(r"\.(?=\s|$)|[;|\n]|:\s|,\s|\b(?:and|but|while|whereas)\b", re.I)


def says_opened(text: str | None) -> bool:
    """True when the words say a section / line is open to traffic (explicit wording only, see above).
    'Already Completed and Commissioned.' -> True; 'Tunnel (14.6 km) Completed' -> False;
    'Yet to be commissioned' -> False; 'TBM commissioned' -> False (a machine, not the line)."""
    for clause in _CLAUSE_SPLIT.split(text or ""):
        for m in _OPENED.finditer(clause):
            if _NOT_YET_BEFORE.search(clause[:m.start()]) or _NOT_YET_AFTER.search(clause[m.end():]):
                continue
            if PROGRESS_WORDS.search(clause):
                continue
            return True
    return False


def progress_only(text: str | None) -> bool:
    """True when the words report construction progress and say nothing explicit about opening
    ('94 % excavation completed', 'physical progress of 80% completed')."""
    return bool(PROGRESS_WORDS.search(text or "")) and not says_opened(text)
