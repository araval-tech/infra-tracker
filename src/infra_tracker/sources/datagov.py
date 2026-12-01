"""data.gov.in (Open Government Data platform, OGD): project-level tables as an official source.

Where. There is no central project API: every dataset ("resource") is its own table. Many are the annexure tables of
Parliament answers published as clean rows ("Project-wise Details of Ongoing Projects being implemented by NHAI in
…", "Project-wise Details of Sanctioned Delhi Metro Projects", railway "projects taken up" per state). Two calls:

    GET https://api.data.gov.in/lists?format=json&filters[title]=<word>&limit=100&offset=N&sort[updated]=desc
        -> {total, records: [{index_name, title, desc, org, sector, source, updated, field, ...}]}
    GET https://api.data.gov.in/resource/<index_name>?format=json&limit=100&offset=N
        -> {title, total, records, field, ...}

Access. A registered key (config/datagov.toml `key_file`, mode 0600) is read at run time only and sent as the
`api-key` query parameter. It is never printed, logged, written to the DB or the raw store, or left in a stored URL
or an error message (`scrub`; responses are stored through `store_content` under a key-free URL). No fallback key.
www.data.gov.in's robots.txt disallows everything: only api.data.gov.in is ever requested (`guard_url`). One
identity (infra-tracker/0.1), >= 2 s between requests, the catalogue searches at most weekly, a dataset re-read only
when its `updated` value changes. No captcha, no login, no other headers.

Pipeline (rules only, never an LLM):
  discover   one catalogue search per keyword (config). Every hit is stored in `datagov_catalogue` with a decision:
             keep = a highway / rail / metro table with one project (phase, stretch, package, corridor, line) per row;
             everything else is `skip` with its reason. Land-acquisition / plot-level tables and tables about people
             are skipped and NEVER fetched (`never_fetch`, also re-checked against the dataset's own columns).
  fetch      kept datasets -> cleaned rows in the raw store (JSON) and `datagov_rows`. Value-level redaction: phone
             numbers and e-mails cut, names after honorifics cut, person columns dropped, a contractor cell without a
             company word withheld (it may be a proprietor's own name).
  map        columns by their header (the Parliament-annexure rules of sansad_annexures + three cost kinds):
             project name, state, NH, length, cost (sanctioned / awarded / revised), dates (sanction, award,
             appointed, scheduled / revised completion, actual completion), physical progress %, status.
  link       highways: award_link.Index (NHAI / MoRTH / NHIDCL), accepted links only; metro / RRTS: the metro
             catalogue (one line named, or a project of one line); rail: the rail layer's place tokens (every place
             of both names agrees, kinds and lengths compatible). Only a confident 1:1 match is published: a record
             matched by two rows of one table is held. No project record is ever created.
  publish    enrich_events / enrich_costs, extractor and source `datagov`, with the Parliament-answer convention
             (official tier: 0.85 for a link score >= 0.85, else 0.7; costs 0.1 lower). A fact a Parliament answer
             already gave us (same project, event type, date / same amount) is not published again (`duplicate`).
             Rows that match nothing stay in `datagov_held` with the reason (count in `tracker datagov status`).

Source link ("a source behind every fact"; `dataset_link`). The catalogue gives no page address for a dataset; the
API's only keyless page is its description (`/swagger/<index_name>`: title, columns, licence, no rows; kept as
data.reference); data.gov.in's title search returns unrelated datasets and a /resource/<slug> guessed from the title
is "not found" (both tried by hand). So a dataset's facts are published only when it has a real link: (a) the
catalogue's own page address if it ever gives one, or (b) the Parliament answer we hold whose annexure the table is
(same house, same date as in the dataset's title, >= 60 % of the table's project names in its text; of twin
answers of that day, the fuller one). Every other dataset's linked rows are kept with state `withheld` (why: no_source_link) and nothing
of them reaches enrich_events / enrich_costs or any export. `fetch_answers` reads the Rajya Sabha answers of the
dates in the kept datasets' titles (the house's own search API, which ends at session 267, 04-Apr-2025).
"""

from __future__ import annotations

import json
import re
import tomllib
from collections import Counter, defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import BigInteger, Column, Float, Integer, MetaData, String, Table, Text, inspect, select

from .. import config, db
from .. import sansad_annexures as AX
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from . import award_store as S

SOURCE = "datagov"
CONFIG = config.REPO_ROOT / "config" / "datagov.toml"
ROAD_AGENCIES = ("NHAI", "MoRTH", "NHIDCL")
RAIL_AGENCIES = ("rail", "hsr", "dfc")
HIGH, LOW = 0.85, 0.7  # the Parliament-annexure convention (sansad_annexures.build)

datagov_metadata = MetaData()

datagov_catalogue = Table(
    "datagov_catalogue", datagov_metadata,
    Column("index_name", String(80), primary_key=True),
    Column("title", Text, nullable=False),
    Column("org", Text),  # JSON list (publishing body: "Rajya Sabha", a ministry, a state department)
    Column("sector", Text),  # JSON list
    Column("catalog_uuid", String(80)),
    Column("updated", BigInteger),  # the catalogue's own change stamp; a dataset is re-read when it changes
    Column("updated_date", String(30)),
    Column("created_date", String(30)),
    Column("fields", Text),  # JSON list of column titles
    Column("keywords", Text),  # JSON list: the searches that found it
    Column("domain", String(10)),  # highway | rail | metro | NULL
    Column("decision", String(10), nullable=False),  # keep | skip
    Column("reason", Text),
    Column("unit", String(60)),  # "<unit>-wise" of the title
    Column("as_on", String(10)),  # "as on / till <date>" in the title
    Column("question", Text),  # JSON {house, type, date}: "(in reply to Unstarred Question on 12 March, 2026)"
    Column("public_url", Text),  # only when the catalogue row itself gives a page address
    # the clickable source of every fact from this dataset (`dataset_link`): page (the catalogue's own address) |
    # parliament (the Rajya Sabha / Lok Sabha answer we hold whose annexure this table is) | none (facts withheld)
    Column("link_kind", String(12)),
    Column("link_url", Text),
    Column("link_label", Text),
    Column("link_doc_id", String(64)),
    Column("first_seen_at", String(40)),
    Column("last_seen_at", String(40)),
    Column("fetched_updated", BigInteger),  # `updated` of the copy we hold
    Column("fetched_at", String(40)),
    Column("fetch_status", String(20)),  # ok | error | too_large | refused
    Column("fetch_error", Text),
    Column("total_rows", Integer),
    Column("sha256", String(64)),
    Column("path", Text),  # raw store path of the cleaned copy
)

datagov_rows = Table(
    "datagov_rows", datagov_metadata,
    Column("id", String(40), primary_key=True),  # sid(index_name, row_no)
    Column("index_name", String(80), nullable=False, index=True),
    Column("row_no", Integer, nullable=False),
    Column("domain", String(10)),
    Column("cells", Text, nullable=False),  # JSON [[column title, value], ...] (redacted)
    Column("name", Text),
    Column("fields", Text),  # JSON: mapped values
    Column("entity_id", String(160), index=True),
    Column("entity_kind", String(20)),
    Column("link_score", Float),
    Column("link_reasons", Text),
    Column("state", String(12)),  # published | duplicate | no_facts | held | withheld (no source link)
    Column("why", Text),
    Column("updated_at", String(40)),
)

datagov_held = Table(
    "datagov_held", datagov_metadata,
    Column("id", String(40), primary_key=True),  # the row's id
    Column("index_name", String(80), nullable=False, index=True),
    Column("dataset_title", Text),
    Column("domain", String(10)),
    Column("row_no", Integer),
    Column("name", Text),
    Column("reason", Text, nullable=False),
    Column("candidate", String(160)),  # the best record considered, if any
    Column("score", Float),
    Column("fields", Text),
    Column("updated_at", String(40)),
)

datagov_meta = Table(
    "datagov_meta", datagov_metadata,
    Column("key", String(40), primary_key=True),
    Column("value", Text),
)


def ensure_tables(eng) -> None:
    S.ensure_tables(eng)
    have = set(inspect(eng).get_table_names())
    if any(t not in have for t in datagov_metadata.tables):
        datagov_metadata.create_all(eng)
    cols = {c["name"] for c in inspect(eng).get_columns("datagov_catalogue")}
    add = [c for c in ("link_kind", "link_url", "link_label", "link_doc_id") if c not in cols]
    if add:  # columns added after the table first shipped
        from sqlalchemy import text
        with eng.begin() as conn:
            for c in add:
                conn.execute(text(f"ALTER TABLE datagov_catalogue ADD COLUMN {c} TEXT"))


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

@lru_cache(maxsize=4)
def _load(path: str) -> dict:
    with open(path, "rb") as fh:
        cfg = tomllib.load(fh)
    cfg["_domains"] = [(k, re.compile(cfg["domains"][k])) for k in ("metro", "highway", "rail")]
    cfg["_project_units"] = re.compile(cfg["keep"]["project_units"])
    cfg["_aggregate_units"] = re.compile(cfg["keep"]["aggregate_units"])
    cfg["_land"] = re.compile(cfg["skip"]["land"])
    cfg["_personal"] = re.compile(cfg["skip"]["personal"])
    cfg["_not_works"] = re.compile(cfg["skip"]["not_works"])
    cfg["_out_of_scope"] = re.compile(cfg["skip"]["out_of_scope"])
    cfg["_title_completed"] = re.compile(cfg["status"]["title_completed"])
    cfg["_title_mixed"] = re.compile(cfg["status"]["title_mixed"])
    for kw in cfg["discovery"]["keywords"]:
        if not re.fullmatch(r"[A-Za-z0-9]+", kw):
            raise ValueError(f"config/datagov.toml: keyword {kw!r} must be one word (the API does not filter phrases)")
    return cfg


def load_config(path: str | Path | None = None) -> dict:
    return _load(str(path or CONFIG))


# ---------------------------------------------------------------------------
# the key and the API (the key never leaves this section)
# ---------------------------------------------------------------------------

class KeyMissing(Exception):
    pass


_KEY_PARAM = re.compile(r"(api[-_]?key\s*[=:]\s*)[^&\s\"',}]+", re.I)


def scrub(text, key: str | None = None) -> str:
    """Any `api-key=…` value (and the key itself, wherever it appears) replaced by [redacted]."""
    s = _KEY_PARAM.sub(r"\1[redacted]", str(text))
    if key:
        s = s.replace(key, "[redacted]")
    return s


def read_key(path: str) -> str:
    """The key from its file. Errors name the file only; nothing here ever returns the key in a message."""
    p = Path(path).expanduser()
    try:
        key = p.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise KeyMissing(f"data.gov.in API key file not readable: {path} ({type(exc).__name__})") from None
    if not key or not re.fullmatch(r"[A-Za-z0-9]{20,120}", key):
        raise KeyMissing(f"data.gov.in API key file {path} does not hold a key")
    return key


def guard_url(url: str, host: str = "api.data.gov.in") -> None:
    """Only the API host: www.data.gov.in (robots.txt: Disallow /) and every other host are refused in code."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc.lower() != host:
        raise ValueError(f"datagov: only https://{host} is read, not {parts.netloc or url}")


class Api:
    """The two API calls. `http` is anything with .get(url, params=) -> object with .text (PoliteClient by default,
    built with store=False: the raw response and its URL, which carries the key, are never stored)."""

    def __init__(self, eng, cfg: dict, run_id: str | None = None, *, http=None, key: str | None = None):
        import logging

        self.cfg = cfg
        self.host = cfg["api"]["host"]
        self._key = key if key is not None else read_key(cfg["api"]["key_file"])
        logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx logs request URLs at INFO
        self.store = PoliteClient(SOURCE, run_id, engine=eng, store=False, timeout=90)
        self.http = http or self.store
        self.requests = 0

    def close(self) -> None:
        self.store.close()

    def __repr__(self) -> str:  # never the key
        return f"<datagov.Api {self.host}>"

    def _get(self, path: str, params: dict) -> dict:
        url = f"https://{self.host}{path}"
        guard_url(url, self.host)
        try:
            f = self.http.get(url, params={**params, "format": "json", "api-key": self._key})
        except RobotsDisallowed as exc:
            raise RobotsDisallowed(scrub(exc, self._key)) from None
        except Blocked as exc:
            raise Blocked(scrub(exc, self._key)) from None
        except FetchError as exc:
            raise FetchError(scrub(exc, self._key)) from None
        self.requests += 1
        text = scrub(f.text, self._key) if self._key in f.text else f.text
        try:
            d = json.loads(text)
        except ValueError:
            raise FetchError(f"not JSON from {url}: {scrub(text[:120], self._key)!r}") from None
        if not isinstance(d, dict):
            raise FetchError(f"unexpected JSON from {url}")
        return d

    def lists(self, word: str, limit: int, offset: int) -> dict:
        return self._get("/lists", {"filters[title]": word, "limit": str(limit), "offset": str(offset),
                                    "sort[updated]": "desc"})

    def resource(self, index_name: str, limit: int, offset: int) -> dict:
        if not re.fullmatch(r"[A-Za-z0-9-]{8,80}", index_name or ""):
            raise ValueError("datagov: bad index_name")
        return self._get(f"/resource/{index_name}", {"limit": str(limit), "offset": str(offset)})


def reference_url(index_name: str, host: str = "api.data.gov.in") -> str:
    """The dataset's key-free reference (what the raw store and the tables keep)."""
    return f"https://{host}/resource/{index_name}"


# ---------------------------------------------------------------------------
# catalogue rows -> keep / skip
# ---------------------------------------------------------------------------

_TECH_FIELDS = {"document_id", "resource_uuid", "_id", "id"}
_UNIT = re.compile(r"^\s*([A-Za-z][A-Za-z/&\s]{1,40}?)\s*[-‐‑–—?]\s*wise\b|^\s*([A-Za-z/]+)\s*wise\b", re.I)
_QUESTION = re.compile(r"in\s+re\w{2,4}\s+to\s+(?:the\s+)?(?:(unstarred|starred)\s+)?question\s+(?:no\.?\s*\d+\s+)?"
                       r"(?:dated|on|of)?\s*([^)]{6,30})", re.I)
_AS_ON = re.compile(r"(?:as\s+on|as\s+of|till|upto|up\s+to|until)\s+([^)]{6,24})", re.I)

# column kinds on top of the Parliament-annexure rules (tested first, after its sno / reason / expenditure rules)
_PRE_RULES = [
    ("personal", re.compile(r"name\s+of\s+(?:the\s+)?(?:member|mp|mla|officer|official|employee|person|owner|"
                            r"proprietor|contact|nodal|engineer|incharge|in-charge)|\b(?:mobile|phone|telephone|e-?mail|"
                            r"aadhaar|address|designation)\b", re.I), None),
    ("contractor", re.compile(r"contractor|concessionaire|executing\s+agenc|agency\s+name|name\s+of\s+(?:the\s+)?agency|"
                              r"\bfirm\b|awarded\s+to|developer", re.I), None),
    ("sched", re.compile(r"(?:original|initial|stipulated|contractual)[^|]{0,30}(?:date|target|complet|commission)",
                         re.I), re.compile(r"cost|/\s*revis")),
    ("cost_revised", re.compile(r"revis\w*[^|]{0,40}(?:cost|estimate)|(?:cost|estimate)[^|]{0,20}revis|anticipated\s+cost|"
                                r"completion\s+cost|latest\s+cost|updated\s+cost", re.I), re.compile(r"per\s+km", re.I)),
    ("cost_awarded", re.compile(r"award\w*\s+(?:cost|value|amount|price)|bid\s+(?:project\s+)?(?:cost|price)|"
                                r"contract\s+(?:price|value|cost|amount)|cost\s+of\s+award|\bbpc\b", re.I),
     re.compile(r"per\s+km", re.I)),
    ("cost_sanctioned", re.compile(r"(?:sanction\w*|santion\w*|approved|estimated|original|project|capital|total|civil|"
                                   r"completion)\s+(?:project\s+)?(?:cost|amount|estimate)|^tpc\b|\btpc\b|^cost\b|"
                                   r"\bcost\b[^|]{0,30}(?:cr|crore)|outlay", re.I),
     re.compile(r"per\s+km|expenditure|incurred|spent|released", re.I)),
]
_NAME_EXTRA = re.compile(r"name\s+of|project|corridor|stretch|section|\blines?\b|\bphase|package|\bworks?\b|"
                         r"particular|description|detail|scheme|route|expressway|highway|bypass|tunnel|bridge", re.I)
_NAME_NOT = re.compile(r"\bno\.?\s+of\b|\bnos?\b\.?|numbers?\b|kilomet|total|count|year|month|date|status|remark|cost|length|km\b|"
                       r"amount|fund|expenditure|progress|district|constituency|state\b|zone|%|percent|type|"
                       r"category|mode\b|lane|ridership|population", re.I)
_FACT_KINDS = {"sched", "revised", "sched_revised", "actual", "status", "progress", "cost_sanctioned", "cost_awarded",
               "cost_revised", "award", "start", "sanction_date"}
_STRONG_KINDS = _FACT_KINDS - {"cost_sanctioned", "cost_awarded", "cost_revised"}
_AX_KINDS = {"sno", "reason", "expenditure", "sched_revised", "actual", "revised", "sched", "sanction_date", "award",
             "start", "progress", "length_done", "length", "nh", "state", "status", "name"}


def field_kinds(names: list[str]) -> list[str | None]:
    """A kind per column title (None = not read). The first column of a kind is the one read; further name-like
    columns become `name_extra` (a package / section beside the project) and join the text that is linked."""
    kinds: list[str | None] = []
    ax = {k: (rx, nx) for k, rx, nx in AX._RULES}
    for n in names:
        t = " ".join((n or "").lower().replace("_", " ").split())
        kind = None
        if t and not re.fullmatch(r"[\d.,%\s-]+", t):
            for k in ("sno", "reason", "expenditure"):
                if ax[k][0].search(t):
                    kind = k
                    break
            if kind is None:
                for k, rx, nx in _PRE_RULES:
                    if rx.search(t) and not (nx and nx.search(t)):
                        kind = k
                        break
            if kind is None:
                for k, rx, nx in AX._RULES:
                    if k in ("sno", "reason", "expenditure"):
                        continue
                    if rx.search(t) and not (nx and nx.search(t)):
                        kind = "cost_sanctioned" if k == "cost" else k
                        break
            if kind is None and _NAME_EXTRA.search(t) and not _NAME_NOT.search(t):
                kind = "name"
        kinds.append(kind)
    seen: set[str] = set()
    for i, k in enumerate(kinds):
        if k == "name" and "name" in seen:
            kinds[i] = "name_extra"
        elif k in seen and k not in ("sno", "personal", "name_extra"):
            kinds[i] = None
        elif k:
            seen.add(k)
    return kinds


def _field_names(rec: dict) -> list[str]:
    out = []
    for f in rec.get("field") or []:
        if not isinstance(f, dict):
            continue
        fid, name = str(f.get("id") or ""), " ".join(str(f.get("name") or f.get("id") or "").split())
        if fid.lower() in _TECH_FIELDS or name.lower() in _TECH_FIELDS:
            continue
        out.append(name)
    return out


def domain_of(title: str, cfg: dict) -> str | None:
    for k, rx in cfg["_domains"]:
        if rx.search(title or ""):
            return k
    return None


def title_dates(title: str) -> tuple[str | None, dict | None]:
    """(as-on date, {type, date} of the Parliament question) printed in a dataset title."""
    as_on = None
    m = _AS_ON.search(title or "")
    if m:
        ds = AX.cell_dates(m.group(1))
        as_on = ds[0] if ds else None
    q = None
    m = _QUESTION.search(title or "")
    if m:
        ds = [d for d in AX.cell_dates(m.group(2)) if len(d) == 10]
        q = {"type": (m.group(1) or "").lower() or None, "date": ds[0] if ds else None}
    return as_on, q


def title_status(title: str, domain: str | None, cfg: dict) -> str | None:
    """"completed" when the title says every row of the table is finished (highways and rail only)."""
    head = (title or "").split("(")[0]
    if domain in ("highway", "rail") and cfg["_title_completed"].search(head) and not cfg["_title_mixed"].search(head):
        return "completed"
    return None


def never_fetch(title: str, names: list[str], cfg: dict) -> str | None:
    """The reason a dataset must not be requested at all: land / plot-level material (title or any column), tables
    about people (title). A person column inside a project table is dropped when the rows are cleaned."""
    blob = " | ".join([title or "", *names])
    if cfg["_land"].search(blob):
        return "land acquisition / plot-level material (never fetched)"
    if cfg["_personal"].search(title or ""):
        return "a table about people (never fetched)"
    return None


def public_url_of(rec: dict) -> str | None:
    """A page address only when the catalogue row itself gives one (it does not, as of 2026-11): never built from
    the title."""
    for k in ("url", "resource_url", "page_url", "node_alias", "path", "slug"):
        v = rec.get(k)
        if isinstance(v, str) and v.strip():
            v = v.strip()
            if v.startswith("https://www.data.gov.in/") or v.startswith("https://data.gov.in/"):
                return v
            if re.fullmatch(r"/?resource/[a-z0-9-]{6,200}", v):
                return "https://www.data.gov.in/" + v.lstrip("/")
            if k == "slug" and re.fullmatch(r"[a-z0-9-]{6,200}", v):
                return f"https://www.data.gov.in/resource/{v}"
    return None


def classify(rec: dict, cfg: dict) -> dict:
    """keep / skip for one catalogue record, with the reason, the domain and the title's unit and dates."""
    title = " ".join(str(rec.get("title") or "").split())
    names = _field_names(rec)
    m = _UNIT.match(title)
    unit = " ".join((m.group(1) or m.group(2)).split()).lower() if m else None
    as_on, q = title_dates(title)
    out = {"domain": None, "decision": "skip", "reason": None, "unit": unit, "as_on": as_on, "question": q}
    why = never_fetch(title, names, cfg)
    if why:
        out["domain"] = domain_of(title, cfg)
        out["reason"] = why
        return out
    dom = domain_of(title, cfg)
    out["domain"] = dom
    if dom is None:
        out["reason"] = "not a highway / rail / metro table"
        return out
    if cfg["_out_of_scope"].search(title):
        out["reason"] = "not highway / rail / metro works (services, amenities, recruitment, other schemes)"
        return out
    kinds = field_kinds(names)
    have = {k for k in kinds if k}
    done = title_status(title, dom, cfg)
    if "name" not in have:
        out["reason"] = (f"{unit or 'no'}-wise table without a project-name column (columns: "
                         f"{', '.join(names)[:160]})")
        if unit and cfg["_aggregate_units"].search(unit):
            out["reason"] = f"aggregate ({unit}-wise), not project-level"
        return out
    if not have & _FACT_KINDS and not done:
        out["reason"] = "no date / cost / status / progress column to read"
        return out
    if cfg["_not_works"].search(title) and not have & _STRONG_KINDS and not done:
        out["reason"] = "funds / operations / services table, not works with dates or status"
        return out
    out["decision"] = "keep"
    out["reason"] = ("project-level: " + (f"{unit}-wise" if unit else "name column") + "; columns "
                     + ", ".join(sorted(have - {"sno", "name_extra"})) + ("; title: all completed" if done else ""))
    return out


# ---------------------------------------------------------------------------
# discover (catalogue searches, at most weekly)
# ---------------------------------------------------------------------------

def _meta_get(conn, key: str) -> str | None:
    r = conn.execute(select(datagov_meta.c.value).where(datagov_meta.c.key == key)).first()
    return r[0] if r else None


def _meta_set(conn, key: str, value: str) -> None:
    db.upsert(conn, datagov_meta, {"key": key, "value": value}, ["key"], ["value"])


def _age_days(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds() / 86400
    except ValueError:
        return None


def store_catalogue(eng, found: dict[str, tuple[dict, set[str]]], cfg: dict) -> dict:
    """Upsert the catalogue rows of one discovery pass ({index_name: (record, keywords)})."""
    now = db.now_iso()
    st: Counter = Counter()
    with eng.begin() as conn:
        old = {r["index_name"]: dict(r) for r in conn.execute(select(datagov_catalogue)).mappings()}
        for ix, (rec, kws) in found.items():
            c = classify(rec, cfg)
            prev = old.get(ix) or {}
            row = {"index_name": ix, "title": " ".join(str(rec.get("title") or "").split())[:1000],
                   "org": db.dumps(rec.get("org") or []), "sector": db.dumps(rec.get("sector") or []),
                   "catalog_uuid": str(rec.get("catalog_uuid") or "")[:80] or None,
                   "updated": _int(rec.get("updated")), "updated_date": str(rec.get("updated_date") or "")[:30] or None,
                   "created_date": str(rec.get("created_date") or "")[:30] or None,
                   "fields": db.dumps(_field_names(rec)),
                   "keywords": db.dumps(sorted(set(kws) | set(db.loads(prev.get("keywords"), []) or []))),
                   "domain": c["domain"], "decision": c["decision"], "reason": c["reason"], "unit": c["unit"],
                   "as_on": c["as_on"], "question": db.dumps(_question(c["question"], rec)),
                   "public_url": public_url_of(rec), "first_seen_at": prev.get("first_seen_at") or now,
                   "last_seen_at": now}
            db.upsert(conn, datagov_catalogue, row, ["index_name"], [k for k in row if k not in ("index_name",
                                                                                               "first_seen_at")])
            st["new" if not prev else "seen"] += 1
            st[c["decision"]] += 1
    return dict(st)


def reclassify(eng, cfg: dict | None = None) -> dict:
    """Re-decide keep / skip for every stored catalogue row from its stored title and columns (no network): rule or
    config changes apply to the catalogue we hold."""
    cfg = cfg or load_config()
    st: Counter = Counter()
    with eng.begin() as conn:
        for r in conn.execute(select(datagov_catalogue)).mappings().all():
            names = db.loads(r["fields"], []) or []
            c = classify({"title": r["title"], "field": [{"id": n, "name": n} for n in names]}, cfg)
            st[c["decision"]] += 1
            if (c["decision"], c["reason"], c["domain"]) != (r["decision"], r["reason"], r["domain"]):
                st["changed"] += 1
                conn.execute(datagov_catalogue.update().where(datagov_catalogue.c.index_name == r["index_name"]).values(
                    decision=c["decision"], reason=c["reason"], domain=c["domain"], unit=c["unit"], as_on=c["as_on"]))
            if c["decision"] != "keep":
                conn.execute(datagov_rows.delete().where(datagov_rows.c.index_name == r["index_name"]))
    return dict(st)


def _question(q: dict | None, rec: dict) -> dict | None:
    orgs = [str(o) for o in (rec.get("org") or [])]
    house = next((o for o in orgs if o in ("Rajya Sabha", "Lok Sabha")), None)
    if not q and not house:
        return None
    return {"house": house, **(q or {})}


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def discover(eng, api: Api, cfg: dict, *, force: bool = False, log=print) -> dict:
    with eng.connect() as conn:
        last = _meta_get(conn, "catalogue_read_at")
    age = _age_days(last)
    if not force and age is not None and age < float(cfg["api"]["catalogue_refresh_days"]):
        return {"catalogue": "fresh", "catalogue_read_at": last}
    limit = int(cfg["api"]["page_size"])
    found: dict[str, tuple[dict, set[str]]] = {}
    per_kw, unfiltered, errors = {}, [], []
    for kw in cfg["discovery"]["keywords"]:
        offset = n = 0
        while True:
            try:
                d = api.lists(kw, limit, offset)
            except FetchError as exc:
                errors.append(f"{kw}: {scrub(exc)[:160]}")
                break
            total = _int(d.get("total")) or 0
            if total > int(cfg["api"]["max_keyword_hits"]):
                unfiltered.append(kw)  # the API ignored the filter and lists its whole catalogue
                break
            recs = [r for r in (d.get("records") or []) if isinstance(r, dict) and r.get("index_name")]
            for r in recs:
                found.setdefault(str(r["index_name"]), (r, set()))[1].add(kw)
            n += len(recs)
            offset += limit
            if not recs or offset >= total:
                break
        per_kw[kw] = n
    st = store_catalogue(eng, found, cfg)
    if found and not errors:
        with eng.begin() as conn:
            _meta_set(conn, "catalogue_read_at", db.now_iso())
    out = {"catalogue": "read", "searches": len(per_kw), "hits": sum(per_kw.values()), "datasets": len(found), **st}
    if unfiltered:
        out["unfiltered_keywords"] = unfiltered
    if errors:
        out["errors"] = errors[:5]
    log(f"[datagov] catalogue: {out}")
    return out


# ---------------------------------------------------------------------------
# fetch a dataset -> cleaned rows
# ---------------------------------------------------------------------------

def clean_value(v, kind: str | None) -> str:
    """One cell as kept: text, phone numbers / e-mails cut, names after honorifics cut; a contractor cell without a
    company word withheld; a person column never kept."""
    from .nhidcl_status import contractor_of
    from .tmrg import redact_people

    if v is None or kind == "personal":
        return ""
    if isinstance(v, float) and v == int(v) and abs(v) < 1e15:
        v = int(v)
    s = " ".join(str(v).replace("\xa0", " ").split())
    if s.upper() in ("NA", "N/A", "N.A.", "NIL", "-", "--", "NULL", "NONE"):
        return ""
    s = redact_people(s) or ""
    if kind == "contractor":
        who, _withheld = contractor_of(s)
        return who or ""
    return s


def clean_records(fields: list[dict], records: list[dict]) -> tuple[list[str], list[str | None], list[list[str]]]:
    """(column titles, kinds, rows of cells): technical and person columns dropped, values redacted."""
    cols = []
    for f in fields or []:
        if not isinstance(f, dict):
            continue
        fid, name = str(f.get("id") or ""), " ".join(str(f.get("name") or f.get("id") or "").split())
        if fid.lower() in _TECH_FIELDS or name.lower() in _TECH_FIELDS:
            continue
        cols.append((fid, name))
    kinds = field_kinds([n for _, n in cols])
    keep = [i for i, k in enumerate(kinds) if k != "personal"]
    rows = []
    for r in records or []:
        if not isinstance(r, dict):
            continue
        cells = [clean_value(r.get(cols[i][0]), kinds[i]) for i in keep]
        if any(cells):
            rows.append(cells)
    return [cols[i][1] for i in keep], [kinds[i] for i in keep], rows


def fetch_dataset(eng, api: Api, cat: dict, cfg: dict, log=print) -> str:
    """Read one kept dataset (all pages), store the cleaned copy and its rows. Returns ok | error | refused | too_large."""
    ix = cat["index_name"]
    names = db.loads(cat.get("fields"), []) or []
    why = never_fetch(cat["title"], names, cfg)
    if why or cat.get("decision") != "keep":
        return "refused"
    limit = int(cfg["api"]["page_size"])
    now = db.now_iso()

    def mark(status: str, error: str | None = None, **kw) -> str:
        with eng.begin() as conn:
            conn.execute(datagov_catalogue.update().where(datagov_catalogue.c.index_name == ix).values(
                fetch_status=status, fetch_error=error, fetched_at=now, **kw))
        return status

    records: list[dict] = []
    fields: list[dict] = []
    offset, total = 0, None
    try:
        while True:
            d = api.resource(ix, limit, offset)
            if offset == 0:
                fields = [f for f in (d.get("field") or []) if isinstance(f, dict)]
                total = _int(d.get("total")) or 0
                live = never_fetch(str(d.get("title") or cat["title"]), [str(f.get("name") or "") for f in fields], cfg)
                if live:
                    with eng.begin() as conn:
                        conn.execute(datagov_catalogue.update().where(datagov_catalogue.c.index_name == ix).values(
                            decision="skip", reason=live))
                    return mark("refused", live)
                if total > int(cfg["api"]["max_dataset_rows"]):
                    return mark("too_large", f"{total} rows", total_rows=total)
            recs = [r for r in (d.get("records") or []) if isinstance(r, dict)]
            records.extend(recs)
            offset += limit
            if not recs or offset >= (total or 0):
                break
    except (FetchError, RobotsDisallowed, ValueError) as exc:
        log(f"[datagov] {ix}: {scrub(exc)[:200]}")
        return mark("error", scrub(exc)[:500])
    headers, kinds, rows = clean_records(fields, records)
    body = json.dumps({"index_name": ix, "title": cat["title"], "org": db.loads(cat.get("org"), []),
                       "updated": cat.get("updated"), "updated_date": cat.get("updated_date"), "total": total,
                       "columns": headers, "kinds": kinds, "rows": rows}, ensure_ascii=False, sort_keys=True).encode()
    f = api.store.store_content(reference_url(ix, api.host), body, content_type="application/json", ext="json",
                                engine=eng)
    store_rows(eng, cat, headers, rows)
    return mark("ok", None, fetched_updated=cat.get("updated"), total_rows=len(rows), sha256=f.sha256, path=f.path)


def store_rows(eng, cat: dict, headers: list[str], rows: list[list[str]]) -> None:
    now = db.now_iso()
    ix = cat["index_name"]
    with eng.begin() as conn:
        conn.execute(datagov_rows.delete().where(datagov_rows.c.index_name == ix))
        batch = [{"id": S.sid(SOURCE, ix, n), "index_name": ix, "row_no": n, "domain": cat.get("domain"),
                  "cells": db.dumps([[h, c] for h, c in zip(headers, cells)]), "updated_at": now}
                 for n, cells in enumerate(rows, 1)]
        for i in range(0, len(batch), 400):
            conn.execute(datagov_rows.insert(), batch[i:i + 400])


def fetch_kept(eng, api: Api, cfg: dict, *, force: bool = False, max_datasets: int | None = None, log=print) -> dict:
    with eng.connect() as conn:
        cats = [dict(r) for r in conn.execute(select(datagov_catalogue).where(
            datagov_catalogue.c.decision == "keep").order_by(datagov_catalogue.c.updated.desc())).mappings()]
    todo = [c for c in cats if force or c.get("fetch_status") != "ok" or c.get("fetched_updated") != c.get("updated")]
    todo = [c for c in todo if force or c.get("fetch_status") not in ("too_large", "refused")
            or c.get("fetched_updated") != c.get("updated")]
    cap = max_datasets if max_datasets is not None else int(cfg["api"]["max_fetch_per_run"])
    st: Counter = Counter()
    for c in todo[:cap]:
        st[fetch_dataset(eng, api, c, cfg, log=log)] += 1
    out = {"kept": len(cats), "to_fetch": len(todo), **{f"fetch_{k}": v for k, v in st.items()}}
    log(f"[datagov] datasets: {out}")
    return out


# ---------------------------------------------------------------------------
# a row -> mapped fields
# ---------------------------------------------------------------------------

_ISO = re.compile(r"(?<!\d)(20\d{2}|19\d{2})-(\d{2})-(\d{2})(?:T[\d:.]+Z?)?(?!\d)")
_TOTAL_ROW = re.compile(r"^\W*(?:grand\s+)?(?:sub[\s-]*)?total\b|^\W*(?:all\s+india|overall)\b", re.I)


_DATE_KINDS = {"sched", "revised", "sched_revised", "actual", "award", "start", "sanction_date"}
_LEN_IN_NAME = re.compile(r"\(\s*(\d{1,4}(?:\.\d+)?)\s*k\.?m\.?s?\s*\)", re.I)


def excel_serial(s: str) -> str | None:
    """'45626' -> '30-11-2024': a date column exported from a spreadsheet as its serial day number (1990-2064)."""
    if not re.fullmatch(r"\d{5}(?:\.0+)?", (s or "").strip()):
        return None
    n = int(float(s))
    if not 32874 <= n <= 60000:
        return None
    from datetime import date
    return date.fromordinal(date(1899, 12, 30).toordinal() + n).strftime("%d-%m-%Y")


def _cell(s: str, kind: str | None = None) -> str:
    """A cell as the date reader expects it: ISO dates / timestamps and (date columns only) serial day numbers
    become DD-MM-YYYY."""
    if kind in _DATE_KINDS:
        d = excel_serial(s)
        if d:
            return d
    return _ISO.sub(lambda m: f"{m.group(3)}-{m.group(2)}-{m.group(1)}", s or "")


def _crore(header: str, cell: str, title: str) -> float | None:
    """A cost cell in ₹ crore, the unit read from the column title, the cell or the dataset title (else None)."""
    v = AX.cell_number(cell)
    if v is None or v <= 0:
        return None
    for text in (f"{header} {cell}", title):
        t = text.lower()
        if re.search(r"lakh\s+crore", t):
            return v * 1e5
        if re.search(r"\bcr\b|cr\.|crore|crs\b", t):
            return v
        if re.search(r"lakh|lac\b|lacs\b", t):
            return v / 100
        if re.search(r"million|billion|thousand|usd|\$", t):
            return None
    return None


def map_row(headers: list[str], cells: list[str], title: str, doc_date: str | None) -> dict:
    """The mapped fields of one row: sansad_annexures.parse_row for name / NH / state / length / dates / progress /
    status, plus the three cost kinds and the contractor."""
    kinds = field_kinds(headers)
    cells = [_cell(c, k) for c, k in zip(cells, kinds)]
    f = AX.parse_row([k if k in _AX_KINDS else None for k in kinds], headers, cells, doc_date)
    extra = [c for k, c in zip(kinds, cells) if k == "name_extra" and c]
    f["name"] = " ".join(x for x in [f.get("name") or "", *extra] if x).strip()
    if not f.get("length_km"):
        m = _LEN_IN_NAME.search(f["name"])  # "Chopan - Chunar doubling (102 Km)"
        if m and 0 < float(m.group(1)) < 2500:
            f["length_km"] = float(m.group(1))
    f.pop("cost_cr", None)
    f.pop("cost_header", None)
    for k, h, c in zip(kinds, headers, cells):
        if k in ("cost_sanctioned", "cost_awarded", "cost_revised") and c:
            v = _crore(h, c, title)
            if v and 0.05 <= v <= 5e5:
                f[k + "_cr"], f[k + "_header"] = round(v, 4), h
        elif k == "contractor" and c:
            f["contractor"] = c
    f = strict_status(f)
    if f.get("cost_revised_cr") and f.get("cost_sanctioned_cr") and f["cost_revised_cr"] == f["cost_sanctioned_cr"]:
        f.pop("cost_revised_cr"), f.pop("cost_revised_header")  # a "revised" column repeating the sanctioned cost
    return f


_STATUS_BLOCK = re.compile(r"survey|\bdpr\b|estimate|alignment|\bland\b|tender|\bbids?\b|section|phase|\bpart|\bkm\b|"
                           r"\d\s*km|out\s+of|portion|stretch|balance|remaining|except|approval|clearance|study|"
                           r"\bfls\b|design|earth\s*work|bridges?|proposal|sanction|budget|subject\s+to", re.I)
_STATUS_CERT = re.compile(r"\bp?cc\s+issued|\bpcod\b|completion\s+certificate\s+issued|open(?:ed)?\s+(?:to|for)\s+traffic", re.I)


def strict_status(f: dict) -> dict:
    """The status read from a free-text cell is kept only when the cell is short and plain. "Final location survey
    completed and alignment approval taken up" is not a completed project; a long remark is not a status."""
    text = f.get("status_text") or ""
    st = f.get("status")
    if not st:
        return f
    if st == "completed":
        ok = bool(_STATUS_CERT.search(text)) or (len(text) <= 80 and not _STATUS_BLOCK.search(text))
    else:
        ok = len(text) <= 120 and not (st == "under_construction" and re.search(
            r"subject\s+to|included\s+in\s+(?:the\s+)?budget|survey|\bdpr\b|proposal|yet\s+to", text, re.I))
    if not ok:
        f["status"], f["status_unread"] = None, st
    return f


def row_quote(pairs: list[list[str]]) -> str:
    """The row as stored; a serial day number in a date column is followed by the date it stands for."""
    kinds = field_kinds([h for h, _ in pairs])
    out = []
    for (_h, c), k in zip(pairs, kinds):
        d = excel_serial(c) if k in _DATE_KINDS else None
        out.append(f"{c} [= {d}]" if d else re.sub(r"(?<=\d{4}-\d{2}-\d{2})T[\d:.]+Z?", "", c))
    return "| " + " | ".join(out) + " |"


def apply_title_status(f: dict, headers: list[str], done: str | None, doc_date: str | None) -> dict:
    """A table whose title says every row is completed: its plain "date of completion" column is the actual date
    (when not after the table's own date), and a row without a status is a completed one."""
    if done != "completed":
        return f
    kinds = field_kinds(headers)
    sched_hdr = next((h for h, k in zip(headers, kinds) if k == "sched"), "")
    if (f.get("scheduled") and not f.get("actual") and len(f["scheduled"]) == 10
            and not re.search(r"schedul|target|stipulat|original|initial|contract", sched_hdr, re.I)
            and (not doc_date or f["scheduled"] <= doc_date)):
        f["actual"], f["scheduled"] = f["scheduled"], None
    if not f.get("status"):
        f["status"] = "completed"
        f["status_from"] = "title"
    return f


# ---------------------------------------------------------------------------
# linkers (one per domain); each returns (entity public id, score, reasons, why_not, candidate)
# ---------------------------------------------------------------------------

_UPC = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]/\d{5}/\d{5}/[A-Za-z]{2}(?![A-Za-z0-9])")


class Linker:
    def __init__(self, conn):
        from . import metro_catalogue as MC
        from . import rail_common as rc
        from . import rail_registry as RR
        from .award_link import Index

        self.MC, self.rc, self.RR = MC, rc, RR
        self.road = Index.build(conn, agencies=ROAD_AGENCIES)
        try:
            self.cat = MC.cached()
        except Exception:  # noqa: BLE001 - the metro catalogue is another layer's file; without it no metro link
            self.cat = None
        self.reg: dict[str, dict] = {}
        self.by_native: dict[str, str] = {}
        self.rail: list[dict] = []
        for r in conn.execute(select(
                db.registry_projects.c.id, db.registry_projects.c.public_id, db.registry_projects.c.agency,
                db.registry_projects.c.name, db.registry_projects.c.length_km, db.registry_projects.c.states,
                db.registry_projects.c.project_type).where(db.registry_projects.c.present.is_(True))).mappings():
            self.reg[r["public_id"]] = dict(r)
            if r["agency"] == "NHAI" and r["id"].startswith("nhai:"):
                self.by_native[r["id"][5:].upper()] = r["public_id"]
            if r["agency"] in RAIL_AGENCIES:
                self.rail.append({**dict(r), "tokens": rc.place_tokens(r["name"] or ""),
                                  "kind": r["project_type"] or RR.fine_kind(r["name"] or ""),
                                  "state_set": set(db.loads(r["states"], []) or [])})

    # -- highways ----------------------------------------------------------------------------------------------
    def highway(self, f: dict, title: str):
        from .award_link import canon_state, nh_set, states_in

        from .nhai_completed import not_works

        name = f["name"]
        m = _UPC.search(name)
        if m:  # NHAI's own project code printed in the row: the record itself
            hit = self.by_native.get(m.group(0).upper())
            if hit:
                return hit, 1.0, [f"NHAI project code {m.group(0).upper()}"], None, hit
        states = [s for s in [canon_state(f.get("state") or "")] if s] or states_in(f.get("state") or "") \
            or states_in(name)
        if not states:
            ts = states_in(title.split("(")[0])
            states = ts if len(ts) == 1 else []
        cost = f.get("cost_sanctioned_cr") or f.get("cost_awarded_cr")
        lk = self.road.link(name, nh=nh_set(f.get("nh")) if f.get("nh") else None, states=states,
                            length_km=f.get("length_km"), agencies=ROAD_AGENCIES,
                            hints={"loa_date": f.get("award"), "cost_cr": cost})
        cand = lk.entity_id if lk.entity_kind == "project" else None
        if lk.status != "accepted" or lk.entity_kind != "project":
            if lk.entity_kind == "corridor":
                return None, lk.score, lk.reasons, f"names the corridor {lk.entity_id}, not one package", lk.entity_id
            why = lk.unlinked_reason or (f"weak match only ({lk.score:.2f})" if lk.status == "weak" else "no match")
            return None, lk.score, lk.reasons, why, cand
        rec = self.reg.get(lk.entity_id) or {}
        have, mine = rec.get("length_km"), f.get("length_km")
        if mine and have and not 0.75 <= mine / have <= 1.33:
            return None, lk.score, lk.reasons, f"length {mine:g} km differs from the record's {have:g} km", cand
        if bool(not_works(rec.get("name"))) != bool(not_works(name)):
            return None, lk.score, lk.reasons, ("one of the two is a maintenance / O&M / ancillary contract, the "
                                                "other the works"), cand
        close = bool(mine and have and abs(mine - have) <= 0.1 * have)
        named_pkg = (not mine and any(r.startswith("package ") for r in lk.reasons)
                     and any(r.startswith(("NH-", "corridor ")) for r in lk.reasons))
        if lk.score < 0.85 and not close and not named_pkg:
            return None, lk.score, lk.reasons, (f"match not confident enough ({lk.score:.2f}, and the length does "
                                                "not confirm it)"), cand
        return lk.entity_id, lk.score, lk.reasons, None, cand

    # -- metro / RRTS ------------------------------------------------------------------------------------------
    def metro(self, f: dict, title: str):
        cat, MC = self.cat, self.MC
        if cat is None:
            return None, 0.0, [], "metro catalogue not available", None
        name = f["name"]
        systems = cat.systems_in_text(name)
        how = "system named in the row"
        if not systems:
            systems = cat.systems_in_text(title.split("(")[0])
            how = "system named in the dataset title"
            if len(systems) != 1:
                return None, 0.0, [], "no metro system named in the row", None
        lines = [l for l in cat.lines.values() if l.system in systems and MC.line_mentioned(cat, l.id, name)]
        lines = [l for l in lines if not any(o.parent == l.id for o in lines)]
        mine = f.get("length_km")
        if len(lines) == 1:
            pid = lines[0].public_id(cat)
            if pid in self.reg:
                have = self.reg[pid].get("length_km")
                if mine and have and not 0.75 <= mine / have <= 1.33:
                    return None, 0.5, [how], (f"names {lines[0].name}, but {mine:g} km is not the line's "
                                              f"{have:g} km (a section or extension)"), pid
                return pid, 0.9, [how, f"line named: {lines[0].name}"], None, pid
        if len(lines) > 1:
            return None, 0.5, [how], "several lines named: " + ", ".join(l.id for l in lines[:4]), None
        pk = MC.best_project(cat, name, systems)
        if pk:
            pls = [l for l in cat.lines_of_project(pk) if l.public_id(cat) in self.reg]
            if len(pls) == 1:
                pid = pls[0].public_id(cat)
                have = self.reg[pid].get("length_km")
                if not (mine and have and 0.75 <= mine / have <= 1.33):
                    return None, 0.5, [how], (f"project {pk} of one line, but the lengths ({mine} km vs {have} km) "
                                              "do not show it is the whole line"), pid
                return pid, 0.85, [how, f"project of one line: {pk}", f"length {mine:g} km ~ {have:g} km"], None, pid
            return None, 0.5, [how], f"a phase / project of {len(pls)} lines ({pk}), not one line", None
        return None, 0.3, [how], "names the system but no single line or project", None

    # -- rail --------------------------------------------------------------------------------------------------
    def rail_link(self, f: dict, title: str):
        from .award_link import states_in

        rc, RR = self.rc, self.RR
        full = rc.clean_name(f["name"])
        kind = RR.fine_kind(full)
        # a section heading in front of the project ("… falling fully/partly in the State of Bihar - New Lines X-Y")
        name = re.sub(r"^.*?\bfalling\s+(?:fully|partly)[^–-]*[–-]\s*", "", full, flags=re.I)
        name = re.sub(r"^(?:new\s+lines?|doublings?|gauge\s+conversions?|multi-?tracking|railway\s+projects?|"
                      r"projects?)\s*(?:projects?)?\s*[:–-]?\s+(?=[A-Z])", "", name, flags=re.I)
        name = re.sub(r"\s*[#*@$]+\s*$", "", name)
        toks = rc.place_tokens(name)
        if len(toks) < 2:
            return None, 0.0, [], "fewer than two place names in the row", None
        states = set(states_in(f.get("state") or "") or states_in(name))
        hits = []
        for c in self.rail:
            if len(c["tokens"]) != len(toks) or RR.name_match(toks, c["tokens"]) < 1.0:
                continue
            if not RR.kinds_compatible(kind, c["kind"]) or not RR.km_compatible(f.get("length_km"), c["length_km"]):
                continue
            if states and c["state_set"] and not states & c["state_set"]:
                continue
            hits.append(c)
        if len(hits) == 1:
            c = hits[0]
            why = ["places: " + ", ".join(toks[:4])]
            if kind != "unknown" and kind == c["kind"]:
                why.append(f"kind {kind}")
            if f.get("length_km") and c["length_km"]:
                why.append(f"length {f['length_km']:g} km ~ {c['length_km']:g} km")
            exact = kind != "unknown" and kind == c["kind"] and bool(f.get("length_km") and c["length_km"])
            return c["public_id"], 0.9 if exact else 0.8, why, None, c["public_id"]
        if hits:
            return None, 0.5, [], "ambiguous: " + ", ".join(h["public_id"] for h in hits[:3]), None
        return None, 0.0, [], "no rail project of ours has these places, kind and length", None

    def link(self, domain: str, f: dict, title: str):
        if len(f.get("name") or "") < 6 or _TOTAL_ROW.search(f["name"]):
            return None, 0.0, [], "no project name in the row (a total or blank row)", None
        if domain == "highway":
            return self.highway(f, title)
        if domain == "metro":
            return self.metro(f, title)
        if domain == "rail":
            return self.rail_link(f, title)
        return None, 0.0, [], "no domain", None


# ---------------------------------------------------------------------------
# facts Parliament answers already gave us (never published twice)
# ---------------------------------------------------------------------------

def _amount_key(cr: float) -> int:
    return int(round(cr * 10))  # ₹ 0.1 crore


def known_parliament_facts(conn) -> tuple[set, set]:
    """(events {(entity, event type, date)}, costs {(entity, amount in 0.1 cr)}) already held from Parliament answers:
    enrich_events / enrich_costs of source sansad, and the rail / metro layers' own Parliament facts."""
    from .. import enrich_store as es

    ev, cs = set(), set()
    for r in conn.execute(select(es.enrich_events.c.entity_id, es.enrich_events.c.event_type,
                                 es.enrich_events.c.event_date).where(es.enrich_events.c.source == "sansad")):
        if r.event_date:
            ev.add((r.entity_id, r.event_type, r.event_date))
    for r in conn.execute(select(es.enrich_costs.c.entity_id, es.enrich_costs.c.amount_inr)
                          .where(es.enrich_costs.c.source == "sansad")):
        if r.amount_inr:
            cs.add((r.entity_id, _amount_key(r.amount_inr / 1e7)))
    have = set(inspect(conn).get_table_names())
    pid = {r.id: r.public_id for r in conn.execute(select(db.registry_projects.c.id, db.registry_projects.c.public_id))}
    if "rail_facts" in have:
        from .rail_common import rail_facts
        for r in conn.execute(select(rail_facts.c.project_key, rail_facts.c.field, rail_facts.c.value).where(
                rail_facts.c.source.like("%sansad%"))):
            p = pid.get(r.project_key)
            if not p:
                continue
            if r.field.endswith("cost_cr"):
                try:
                    cs.add((p, _amount_key(float(json.loads(r.value)))))
                except (ValueError, TypeError):
                    pass
            elif r.field in ("target_completion", "completion_date", "commissioned_date"):
                for d in AX.cell_dates(str(r.value)) + _ISO_ANY.findall(str(r.value)):
                    ev.add((p, "completion", d))
    if "metro_facts" in have:
        from . import metro_catalogue as MC
        from .metro_store import metro_facts
        try:
            cat = MC.cached()
        except Exception:  # noqa: BLE001
            cat = None
        for r in conn.execute(select(metro_facts.c.subject, metro_facts.c.field, metro_facts.c.value).where(
                metro_facts.c.source == "sansad", metro_facts.c.field.in_(["cost", "target_date", "sanctioned",
                                                                             "opened"]))):
            ids = _metro_subject_ids(cat, r.subject)
            try:
                v = json.loads(r.value)
            except ValueError:
                v = r.value
            nums = [x for x in (v.values() if isinstance(v, dict) else [v]) if isinstance(x, (int, float))]
            dates = _ISO_ANY.findall(json.dumps(v))
            for p in ids:
                if r.field == "cost":
                    cs.update((p, _amount_key(float(n))) for n in nums if n > 0)
                else:
                    et = {"target_date": "completion", "sanctioned": "sanction", "opened": "opened"}[r.field]
                    ev.update((p, et, d) for d in dates)
    return ev, cs


_ISO_ANY = re.compile(r"(?<!\d)(\d{4}-\d{2}(?:-\d{2})?)(?!\d)")


def _metro_subject_ids(cat, subject: str) -> list[str]:
    if cat is None or not subject:
        return []
    kind, _, key = subject.partition(":")
    try:
        if kind == "line" and key in cat.lines:
            return [cat.lines[key].public_id(cat)]
        if kind == "project" and key in cat.projects:
            return [l.public_id(cat) for l in cat.lines_of_project(key)]
    except Exception:  # noqa: BLE001
        return []
    return []


# ---------------------------------------------------------------------------
# link + publish (no network)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# the clickable source of a dataset's facts
# ---------------------------------------------------------------------------

def swagger_url(index_name: str, host: str = "api.data.gov.in") -> str:
    """The API's keyless description of the dataset (title, columns, licence; JSON, no rows): its stable official
    identifier. Kept as data.reference; not the citizen link, because it shows none of the data."""
    return f"https://{host}/swagger/{index_name}"


def _squash(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def parliament_docs(conn) -> list[dict]:
    """Parliament answers we hold (road / rail answers in `documents`, metro answers in `metro_documents`)."""
    out = []
    have = set(inspect(conn).get_table_names())
    tables = [db.documents]
    if "metro_documents" in have:
        from .metro_store import metro_documents
        tables.append(metro_documents)
    for t in tables:
        for r in conn.execute(select(t.c.id, t.c.url, t.c.title, t.c.published_at, t.c.body, t.c.meta).where(
                t.c.source.like("%sansad%"))).mappings():
            meta = db.loads(r["meta"], {}) if isinstance(r["meta"], str) else (r["meta"] or {})
            if not r["url"] or not r["body"]:
                continue
            out.append({"id": r["id"], "url": r["url"], "title": r["title"] or "", "date": (r["published_at"] or "")[:10],
                        "house": meta.get("house"), "number": meta.get("number"), "type": meta.get("type"),
                        "body": _squash(r["body"])})
    return out


def parliament_answer(cat: dict, names: list[str], docs: list[dict]) -> dict | None:
    """The answer this dataset is the annexure of: same house, answered on the date in the dataset's title, and its
    text holds at least 60 % of the table's project names (>= 2). The date is required: the same table is annexed
    to answers of other days with other figures, and a title without a date cannot tell them apart."""
    q = db.loads(cat.get("question"), None) or {}
    keys = [k for k in (_squash(n)[:40] for n in names) if len(k) >= 12]
    if not q.get("date") or len(keys) < 2:
        return None
    scored = []
    for d in docs:
        if d["date"] != q["date"] or (q.get("house") and d["house"] and d["house"] != q["house"]):
            continue
        share = sum(k in d["body"] for k in keys) / len(keys)
        if share >= 0.6:
            scored.append((share, d))
    if not scored:
        return None
    # twin answers of one day often annex the same table: either is a true source of it; the fuller one, then the
    # lower question number, so the choice is stable
    scored.sort(key=lambda x: (-round(x[0], 2), _int(x[1].get("number")) or 10 ** 9, x[1]["id"]))
    return {**scored[0][1], "share": round(scored[0][0], 2)}


def dataset_link(cat: dict, names: list[str], docs: list[dict]) -> dict:
    """{kind, url, label, doc_id}: page (the catalogue's own page address, when it gives one) | parliament (the
    answer we hold) | none. Never the API (it needs the key) and never a made-up page or search address."""
    title = cat["title"]
    if cat.get("public_url"):
        return {"kind": "page", "url": cat["public_url"], "label": f"data.gov.in dataset: {title}", "doc_id": None}
    d = parliament_answer(cat, names, docs)
    if d:
        kind = (d.get("type") or "").strip().capitalize()
        qno = f"{kind} Q.{d['number']}".strip() if d.get("number") else "answer"
        return {"kind": "parliament", "url": d["url"], "doc_id": d["id"],
                "label": f"{d.get('house') or 'Parliament'} {qno} of {d['date']} (table published on data.gov.in: "
                         f"{title})"}
    # no working link: data.gov.in's title search returns unrelated datasets and a /resource/<slug> guessed from the
    # title is "not found" (both tried by hand, 26-Nov-2026), so nothing is linked and the facts are withheld
    return {"kind": "none", "url": None, "label": None, "doc_id": None}


def resolve_links(conn, cats: dict[str, dict], rows: list[dict]) -> dict[str, dict]:
    docs = parliament_docs(conn)
    names: dict[str, list[str]] = defaultdict(list)
    for r in rows:
        pairs = db.loads(r["cells"], []) or []
        kinds = field_kinds([p[0] for p in pairs])
        nm = next((p[1] for p, k in zip(pairs, kinds) if k == "name"), "")
        if nm:
            names[r["index_name"]].append(nm)
    return {ix: dataset_link(c, names.get(ix, []), docs) for ix, c in cats.items()}


def AX_norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def citation(cat: dict) -> str:
    """How a fact from this dataset is cited when no public page address exists."""
    q = db.loads(cat.get("question"), None) or {}
    orgs = [o for o in (db.loads(cat.get("org"), []) or []) if o]
    bits = [f"data.gov.in (Open Government Data): “{cat['title']}”"]
    if orgs:
        bits.append("published by " + ", ".join(orgs[:3]))
    if q.get("date"):
        bits.append(f"from the answer to {(q.get('house') or 'a Parliament')} {(q.get('type') or '').strip()} "
                    f"question of {q['date']}".replace("  ", " "))
    if cat.get("as_on"):
        bits.append(f"as on {cat['as_on']}")
    return "; ".join(bits)


def _events_for(f: dict, doc_date: str | None) -> list[tuple[str, str, str, str, dict]]:
    """(event type, date, date kind, date basis, extra) for one mapped row: the rules of sansad_annexures.build."""
    out = []
    done = f.get("status") == "completed" or bool(f.get("actual"))
    if f.get("actual"):
        out.append(("completion", f["actual"], "actual", "stated", {"which": "actual_completion"}))
    elif f.get("status") == "completed" and doc_date:
        out.append(("completion", doc_date, "reported", "document_date",
                    {"which": "title_completed" if f.get("status_from") == "title" else "status_completed"}))
    if not done:
        if f.get("status") == "terminated":
            pass  # a target date printed beside "under foreclosure / termination" is no longer a plan
        elif f.get("revised"):
            extra = {"which": "revised_completion", "scheduled": f.get("scheduled")}
            if f.get("scheduled"):
                extra["delta_days"] = (AX._end_of(f["revised"]) - AX._end_of(f["scheduled"])).days
            out.append(("completion", f["revised"], "planned", "stated", extra))
        elif f.get("target"):
            out.append(("completion", f["target"], "planned", "stated", {"which": "scheduled_or_revised"}))
        elif f.get("scheduled"):
            out.append(("completion", f["scheduled"], "planned", "stated", {"which": "scheduled_completion"}))
        if f.get("status") == "terminated" and doc_date:
            out.append(("termination", doc_date, "reported", "document_date", {}))
        elif doc_date and (f.get("status") == "under_construction"
                           or (f.get("progress_pct") is not None and 0 < f["progress_pct"] < 100
                               and f.get("status") is None)):
            out.append(("status_under_construction", doc_date, "reported", "document_date", {}))
    if f.get("award"):
        out.append(("award", f["award"], "actual", "stated", {}))
    if f.get("start"):
        out.append(("appointed_date", f["start"], "actual", "stated", {}))
    if f.get("sanction_date"):
        out.append(("sanction", f["sanction_date"], "actual", "stated", {}))
    return out


_COST_KIND = {"cost_sanctioned": "sanctioned", "cost_awarded": "awarded_bid", "cost_revised": "revised"}


def link_and_publish(eng, log=print) -> dict:
    """Map, link and publish every stored row of the kept datasets; rebuild `datagov_held`. No network."""
    from ..costs import classify_basis
    from ..enrich_extract import STAGE, event_title

    ensure_tables(eng)
    cfg = load_config()
    now = db.now_iso()
    with eng.connect() as conn:
        cats = {c["index_name"]: dict(c) for c in conn.execute(select(datagov_catalogue).where(
            datagov_catalogue.c.decision == "keep", datagov_catalogue.c.fetch_status == "ok")).mappings()}
        rows = [dict(r) for r in conn.execute(select(datagov_rows).order_by(
            datagov_rows.c.index_name, datagov_rows.c.row_no)).mappings() if r["index_name"] in cats]
        linker = Linker(conn)
        known_ev, known_cost = known_parliament_facts(conn)
        links = resolve_links(conn, cats, rows)
    # 1. map + link
    work = []
    per_ds: dict[tuple[str, str], list[int]] = defaultdict(list)
    for r in rows:
        cat = cats[r["index_name"]]
        pairs = db.loads(r["cells"], []) or []
        headers, cells = [p[0] for p in pairs], [p[1] for p in pairs]
        q = db.loads(cat.get("question"), None) or {}
        doc_date = cat.get("as_on") if cat.get("as_on") and len(cat["as_on"]) == 10 else q.get("date")
        f = map_row(headers, cells, cat["title"], doc_date)
        f = apply_title_status(f, headers, title_status(cat["title"], cat["domain"], cfg), doc_date)
        ent, score, reasons, why, cand = linker.link(cat["domain"], f, cat["title"])
        w = {"row": r, "cat": cat, "f": f, "pairs": pairs, "doc_date": doc_date, "entity": ent, "score": score,
             "reasons": reasons, "why": why, "candidate": cand}
        if ent:
            per_ds[(r["index_name"], ent)].append(len(work))
        work.append(w)
    for (_ix, ent), idxs in per_ds.items():  # 1:1 only: a record matched by two rows of one table is held
        if len(idxs) > 1:
            for i in idxs:
                work[i].update(entity=None, candidate=ent, why=f"{len(idxs)} rows of this table match {ent} (not 1:1)")
    # an amount printed for two different projects of one table is a copying slip in the source (seen: one cost on
    # both a Lucknow and a Noida metro row): neither row's cost is published from that table
    seen_amt: dict[tuple[str, int], set[str]] = defaultdict(set)
    for w in work:
        for ck in _COST_KIND:
            v = w["f"].get(ck + "_cr")
            if v and abs(v - round(v)) > 1e-6:  # round figures (₹ 700 crore) do coincide; ₹ 5,801.05 crore does not
                seen_amt[(w["row"]["index_name"], _amount_key(w["f"][ck + "_cr"]))].add(AX_norm(w["f"].get("name")))
    repeated = {k for k, names in seen_amt.items() if len(names) > 1}
    # 2. events / costs, newest dataset first so its row wins a tie
    events: dict[tuple, dict] = {}
    costs: dict[tuple, dict] = {}
    st: Counter = Counter()
    withheld_facts: Counter = Counter()
    order = sorted(range(len(work)), key=lambda i: -(work[i]["cat"].get("updated") or 0))
    for i in order:
        w = work[i]
        ent, f, cat, r = w["entity"], w["f"], w["cat"], w["row"]
        if not ent:
            w["state"] = "held"
            continue
        if not links[cat["index_name"]]["url"]:
            # "a source behind every fact": no clickable source for this dataset -> its facts stay in the DB
            # (the row keeps its link and mapped fields) but nothing is published
            n = len(_events_for(f, w["doc_date"])) + sum(bool(f.get(ck + "_cr")) for ck in _COST_KIND)
            w["state"] = "withheld" if n else "no_facts"
            w["why"] = (f"no_source_link: {n} fact(s) withheld, the dataset has no working public link"
                        if n else "linked, but the row gives no date, status or cost we publish")
            withheld_facts[cat["domain"]] += n
            continue
        conf = HIGH if w["score"] >= 0.85 else LOW
        quote = row_quote(w["pairs"])[:1200]
        q = db.loads(cat.get("question"), None) or {}
        cite = citation(cat)
        link = links[cat["index_name"]]
        base = {"dataset_title": cat["title"][:300], "index_name": cat["index_name"], "as_on": cat.get("as_on"),
                "question": q or None, "org": db.loads(cat.get("org"), []), "citation": cite,
                "link_kind": link["kind"],
                "reference": swagger_url(cat["index_name"]), "dataset_updated": cat.get("updated_date"),
                "doc_title": cat["title"][:200], "doc_date": w["doc_date"], "row": r["row_no"],
                "match": w["reasons"][:4], "length_km": f.get("length_km"), "progress_pct": f.get("progress_pct"),
                "status_text": (f.get("status_text") or "")[:200] or None, "tier": "official"}
        n_new = n_dup = 0
        for etype, d_iso, kind, basis, extra in _events_for(f, w["doc_date"]):
            if (ent, etype, d_iso) in known_ev:
                n_dup += 1
                continue
            key = (ent, etype, d_iso, kind)
            if key in events:
                n_dup += 1
                continue
            events[key] = {
                "id": S.sid(SOURCE, ent, etype, d_iso, kind), "entity_id": ent, "entity_kind": "project",
                "event_type": etype, "stage": STAGE[etype], "event_date": d_iso, "date_kind": kind,
                "date_basis": basis, "scope": "whole", "section": None, "title": event_title(etype, kind),
                "quote": quote, "quote_verified": True, "date_verified": basis == "stated", "source": SOURCE,
                "source_url": link["url"], "doc_id": cat["index_name"], "publisher": link["label"][:500],
                "confidence": conf, "extractor": SOURCE, "curated": False, "data": db.dumps({**base, **extra}),
                "first_seen_at": now, "updated_at": now}
            n_new += 1
        for ck, kind in _COST_KIND.items():
            v = f.get(ck + "_cr")
            if not v:
                continue
            if (ent, _amount_key(v)) in known_cost:
                n_dup += 1
                continue
            if (cat["index_name"], _amount_key(v)) in repeated:
                w["cost_note"] = "cost not published: the table prints the same amount for another project"
                continue
            amt = int(round(v * 1e7))
            key = (ent, _amount_key(v))
            if key in costs:
                n_dup += 1
                continue
            hdr = f.get(ck + "_header") or ""
            if kind == "sanctioned" and re.search(r"estimat", hdr, re.I) and not re.search(r"sanction|approv", hdr, re.I):
                kind = "dpr_estimate"  # "Approx. Estimated cost" of a proposal is not a sanctioned cost
            costs[key] = {
                "id": S.sid(SOURCE + "-cost", ent, kind, amt), "entity_id": ent, "entity_kind": "project",
                "item_type": "document", "item_id": cat["index_name"], "cost_kind": kind, "amount_inr": amt,
                "basis": classify_basis(hdr), "as_of_date": w["doc_date"], "incl_gst": None,
                "scope_km": f.get("length_km"), "scope_note": None, "raw_text": f"{v:g} ({hdr})"[:200],
                "source": SOURCE, "source_url": link["url"], "evidence": quote[:800],
                "quote_verified": True, "confidence": round(conf - 0.1, 2), "extractor": SOURCE,
                "data": db.dumps({"publisher": link["label"][:500], "header": hdr, **{k: base[k] for k in (
                    "dataset_title", "index_name", "as_on", "question", "org", "citation", "link_kind",
                    "reference", "doc_title", "tier")}}), "created_at": now}
            n_new += 1
        w["state"] = "published" if n_new else ("duplicate" if n_dup else "no_facts")
        w["counts"] = (n_new, n_dup)
        if n_new and w.get("cost_note"):
            w["why"] = w["cost_note"]
        if not n_new:
            w["why"] = w.get("cost_note") or ("every fact of the row is already held from a Parliament answer" if n_dup else
                        "linked, but the row gives no date, status or cost we publish")
    # 3. store
    held = []
    with eng.begin() as conn:
        for ix, l in links.items():
            conn.execute(datagov_catalogue.update().where(datagov_catalogue.c.index_name == ix).values(
                link_kind=l["kind"], link_url=l["url"], link_label=(l["label"] or "")[:1000] or None,
                link_doc_id=l["doc_id"]))
        for w in work:
            r, f = w["row"], w["f"]
            fields = db.dumps({k: v for k, v in f.items() if v not in (None, "") and k != "name"})
            conn.execute(datagov_rows.update().where(datagov_rows.c.id == r["id"]).values(
                name=(f.get("name") or "")[:600], fields=fields, entity_id=w["entity"],
                entity_kind="project" if w["entity"] else None, link_score=w["score"],
                link_reasons=db.dumps(w["reasons"][:6]), state=w["state"], why=w["why"], updated_at=now))
            st[f"{w['cat']['domain']}_{w['state']}"] += 1
            if w["state"] == "held":
                held.append({"id": r["id"], "index_name": r["index_name"], "dataset_title": w["cat"]["title"][:500],
                             "domain": w["cat"]["domain"], "row_no": r["row_no"], "name": (f.get("name") or "")[:600],
                             "reason": (w["why"] or "not linked")[:500], "candidate": w["candidate"],
                             "score": w["score"], "fields": fields, "updated_at": now})
        conn.execute(datagov_held.delete())
        for i in range(0, len(held), 400):
            conn.execute(datagov_held.insert(), held[i:i + 400])
    pub = S.publish(eng, SOURCE, list(events.values()), list(costs.values()))
    dom_of = {w["entity"]: w["cat"]["domain"] for w in work if w["entity"]}
    out = {"datasets": len(cats), "rows": len(work), "rows_by_state": dict(sorted(st.items())),
           "held": len(held), "published_events": pub["events"], "published_costs": pub["costs"],
           "events_by_domain": dict(Counter(dom_of.get(e["entity_id"]) for e in events.values())),
           "costs_by_domain": dict(Counter(dom_of.get(c["entity_id"]) for c in costs.values())),
           "links_by_kind": dict(Counter(l["kind"] for l in links.values())),
           "withheld_rows_no_source_link": sum(v for k, v in st.items() if k.endswith("_withheld")),
           "withheld_facts_by_domain": dict(withheld_facts)}
    log(f"[datagov] {out}")
    return out


# ---------------------------------------------------------------------------
# Rajya Sabha answers for the dates in the kept datasets' titles (so their tables can be tied to an answer)
# ---------------------------------------------------------------------------

ANSWER_SOURCE = "datagov_sansad"  # documents.source: read by nothing but `parliament_docs` (no other layer's parser)
RS_FIRST_SESSION, RS_LAST_SESSION = 225, 290
# ministry (API `min_name`, often wrong or empty) or question title words, per domain
_RS_DOMAIN = {
    "highway": (re.compile(r"ROAD\s+TRANSPORT", re.I),
                re.compile(r"highway|\bNHs?\b|express\s*way|\broads?\b|bridge|bypass|corridor|flyover|tunnel|"
                           r"bharatmala|\bNHAI\b|\blan(?:e|ing)", re.I)),
    "rail": (re.compile(r"RAILWAY", re.I),
             re.compile(r"\brail|\btrains?\b|\blines?\b|doubling|gauge|freight|station|\bROBs?\b", re.I)),
    "metro": (re.compile(r"HOUSING|URBAN", re.I),
              re.compile(r"metro|rapid|transit|\bRRTS\b|urban\s+transport|mono\s*rail", re.I)),
}


def answer_dates_needed(conn) -> dict[tuple[str, str], list[dict]]:
    """(question date, domain) -> the kept, fetched datasets of that date that no answer is tied to yet."""
    need: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for c in conn.execute(select(datagov_catalogue).where(datagov_catalogue.c.decision == "keep",
                                                          datagov_catalogue.c.fetch_status == "ok")).mappings():
        q = db.loads(c["question"], None) or {}
        if q.get("date") and (q.get("house") in (None, "Rajya Sabha")) and c["link_kind"] not in ("parliament", "page"):
            need[(q["date"], c["domain"])].append(dict(c))
    return need


def _asset_id(url: str) -> str:
    """The answer file's own id in its address (…/assetstore/12/16/17/<id>?…)."""
    return urlsplit(url or "").path.rsplit("/", 1)[-1]


def _rs_page(client, session: int, page: int, size: int) -> dict:
    from ..enrich_sources import RS_API
    f = client.get(RS_API, params={"sessionFrom": session, "sessionTo": session, "searchParam": "", "searchOn": "title",
                                   "matchesOn": "anyWords", "page": page, "size": size})
    try:
        d = json.loads(f.text)
    except ValueError:
        raise FetchError(f"Rajya Sabha search: not JSON (session {session})") from None
    return d if isinstance(d, dict) else {}


def rs_session_ranges(eng, client, *, log=print) -> dict[int, list]:
    """session -> [first answer date, last answer date, questions]. The search lists a session newest first, so two
    one-row requests give its dates. Cached in datagov_meta (a closed session never changes; the three newest known
    and anything beyond are re-asked)."""
    with eng.connect() as conn:
        known = {int(k): v for k, v in (db.loads(_meta_get(conn, "rs_sessions"), {}) or {}).items()}
    full = sorted(s for s, v in known.items() if v[2])
    settled = set(full[:-3]) | {s for s, v in known.items() if not v[2] and full and s < full[-1]}
    empty_run = 0
    for ses in range(RS_FIRST_SESSION, RS_LAST_SESSION + 1):
        if ses in settled:
            continue
        d = _rs_page(client, ses, 1, 1)
        total = _int((d.get("_metadata") or {}).get("totalElements")) or 0
        if not total:
            known[ses] = [None, None, 0]
            empty_run += 1
            if empty_run >= 4 and any(v[2] for v in known.values()) and ses > max(s for s, v in known.items() if v[2]):
                break
            continue
        empty_run = 0
        last = ((d.get("records") or [{}])[0].get("adate") or "")[:10]
        d2 = _rs_page(client, ses, total, 1)
        first = ((d2.get("records") or [{}])[0].get("adate") or "")[:10]
        known[ses] = [min(first, last) or None, max(first, last) or None, total]
    with eng.begin() as conn:
        _meta_set(conn, "rs_sessions", db.dumps({str(k): v for k, v in sorted(known.items())}))
    have = [v for v in known.values() if v[2]]
    log(f"[datagov/answers] Rajya Sabha search holds {len(have)} sessions, "
        f"{min(v[0] for v in have if v[0])} to {max(v[1] for v in have if v[1])}")
    return known


def fetch_answers(eng, *, max_pdfs: int = 700, retry: bool = False, run_id: str = "datagov-answers", log=print) -> dict:
    """Read the Rajya Sabha answers given on the dates named in kept dataset titles (the road, railway and urban
    ministries' answers of that day), and keep the ones whose text carries a dataset's table (documents, source
    `datagov_sansad`). The existing Rajya Sabha search and client (enrich_sources: one identity, >= 2.5 s per host,
    robots checked); bounded to those dates; a (date, domain) pair is tried once. Member names are not stored in
    the metadata. No project is linked here: `link_and_publish` ties datasets to the stored answers."""
    from ..enrich_sources import pdf_text_with_tables, polite, rs_key
    from .docs import doc_id
    from .rail_sansad import strip_names

    ensure_tables(eng)
    with eng.connect() as conn:
        need = answer_dates_needed(conn)
        tried = set(db.loads(_meta_get(conn, "rs_dates_tried"), []) or [])
        read = set(db.loads(_meta_get(conn, "rs_answers_read"), []) or [])  # answers read before (kept or not)
        names: dict[str, list[str]] = defaultdict(list)
        ixs = {c["index_name"] for cs in need.values() for c in cs}
        for r in conn.execute(select(datagov_rows.c.index_name, datagov_rows.c.cells)).mappings():
            if r["index_name"] in ixs:
                pairs = db.loads(r["cells"], []) or []
                kinds = field_kinds([p[0] for p in pairs])
                nm = next((p[1] for p, k in zip(pairs, kinds) if k == "name"), "")
                if nm:
                    names[r["index_name"]].append(nm)
        held_ids = {r[0] for r in conn.execute(select(db.documents.c.id).where(db.documents.c.source.like("%sansad%")))}
    todo = {k: v for k, v in need.items() if retry or f"{k[0]}|{k[1]}" not in tried}
    st: Counter = Counter(dates_needed=len(need), dates_to_try=len(todo))
    if not todo:
        return dict(st)
    dates = {d for d, _ in todo}
    now = db.now_iso()
    try:
        with polite(ANSWER_SOURCE, run_id, eng) as client:
            ranges = rs_session_ranges(eng, client, log=log)
            covered = {d for d in dates if any(v[2] and v[0] and v[0] <= d <= v[1] for v in ranges.values())}
            st["dates_outside_the_search"] = len(dates - covered)
            cands: dict[str, dict] = {}
            for ses, (first, last, total) in sorted(ranges.items()):
                want = {d for d in covered if total and first and first <= d <= last}
                if not want:
                    continue
                page, size = 1, 200
                while (page - 1) * size < total:
                    recs = _rs_page(client, ses, page, size).get("records") or []
                    st["search_pages"] += 1
                    for r in recs:
                        d = (r.get("adate") or "")[:10]
                        if d not in want or not r.get("files"):
                            continue
                        for (qd, dom) in todo:
                            mrx, trx = _RS_DOMAIN[dom]
                            if qd == d and (mrx.search(r.get("min_name") or "") or trx.search(r.get("qtitle") or "")):
                                cands.setdefault(rs_key(r), {**r, "_d": d, "_doms": set()})["_doms"].add(dom)
                    if not recs or min(((r.get("adate") or "9")[:10] for r in recs), default="9") < min(want):
                        break  # newest first: past the earliest date we want in this session
                    page += 1
            st["answers_of_those_days"] = len(cands)
            log(f"[datagov/answers] {len(cands)} answers to read for {len(covered)} dates")
            for key, r in sorted(cands.items(), key=lambda kv: kv[1]["_d"], reverse=True):
                if doc_id("sansad", key) in held_ids or doc_id(ANSWER_SOURCE, key) in held_ids:
                    st["already_held"] += 1
                    continue
                if _asset_id(r["files"]) in read:
                    st["read_before"] += 1
                    continue
                if st["pdfs"] >= max_pdfs:
                    st["stopped_at_cap"] = 1
                    break
                try:
                    pf = client.get(r["files"], ext="pdf")
                except (Blocked, RobotsDisallowed):
                    raise
                except FetchError as exc:
                    st["errors"] += 1
                    log(f"[datagov/answers] {key}: {str(exc)[:100]}")
                    continue
                st["pdfs"] += 1
                read.add(_asset_id(r["files"]))
                if not pf.content.startswith(b"%PDF"):
                    st["errors"] += 1
                    continue
                text = pdf_text_with_tables(pf.content)
                if not text or text.startswith("[pdf text extraction failed"):
                    st["errors"] += 1
                    continue
                body = _squash(text)
                best = 0.0
                for dom in r["_doms"]:
                    for c in todo.get((r["_d"], dom), []):
                        keys = [k for k in (_squash(n)[:40] for n in names.get(c["index_name"], [])) if len(k) >= 12]
                        if len(keys) >= 2:
                            best = max(best, sum(k in body for k in keys) / len(keys))
                if best < 0.6:
                    continue
                qtype = (r.get("qtype") or "").strip()
                with eng.begin() as conn:
                    db.upsert(conn, db.documents, {
                        "id": doc_id(ANSWER_SOURCE, key), "source": ANSWER_SOURCE, "kind": "parliament_question",
                        "url": r["files"], "published_at": r["_d"], "body": S.redact(strip_names(text)),
                        "title": f"Rajya Sabha session {r.get('ses_no')} {qtype.title()} Q.{r.get('qno')}: "
                                 f"{(r.get('qtitle') or '').strip()}",
                        "meta": db.dumps({"house": "Rajya Sabha", "session": r.get("ses_no"), "number": r.get("qno"),
                                          "type": qtype, "ministry": r.get("min_name"), "subject": r.get("qtitle"),
                                          "for": "datagov source link", "table_share": round(best, 2)}),
                        "content_hash": pf.sha256, "fetch_id": pf.id, "first_seen_at": now, "last_seen_at": now},
                        ["id"], ["body", "title", "meta", "content_hash", "fetch_id", "last_seen_at"])
                st["answers_kept"] += 1
            with eng.begin() as conn:
                _meta_set(conn, "rs_answers_read", db.dumps(sorted(read)))
            if not st.get("stopped_at_cap"):
                with eng.begin() as conn:
                    # only dates the search covers: a date beyond its last session is asked again later
                    _meta_set(conn, "rs_dates_tried", db.dumps(sorted(tried | {f"{d}|{dom}" for d, dom in todo
                                                                               if d in covered})))
    except (Blocked, RobotsDisallowed) as exc:
        st["blocked"] = str(exc)[:200]
    except FetchError as exc:
        st["error"] = str(exc)[:200]
    log(f"[datagov/answers] {dict(st)}")
    return dict(st)


# ---------------------------------------------------------------------------
# rail / metro cards: those exports read their own registry events (db.events) and cost lineage, not enrich_events,
# so the facts published for rail / metro records are handed to them in their own shapes
# ---------------------------------------------------------------------------

def card_events(conn, rid_by_pid: dict[str, str], *, with_costs: bool = False) -> dict[str, list[dict]]:
    """registry id -> this source's events for it, shaped like the registry events the rail / metro cards list
    (source `datagov`, the clickable source_url, the label as data.source_title). with_costs: cost figures too, as
    "cost reported" events (the metro card has no cost lineage of its own to put them in)."""
    from .. import enrich_store as es

    out: dict[str, list[dict]] = defaultdict(list)
    if not inspect(conn).has_table(es.enrich_events.name):
        return {}
    for e in conn.execute(select(es.enrich_events).where(es.enrich_events.c.extractor == SOURCE)).mappings():
        rid = rid_by_pid.get(e["entity_id"])
        if not rid or not e["source_url"]:
            continue
        d = db.loads(e["data"], {}) or {}
        out[rid].append({"id": e["id"], "stage": e["stage"], "event_type": f"datagov_{e['event_type']}",
                         "event_date": e["event_date"], "date_kind": e["date_kind"], "title": e["title"],
                         "source": SOURCE, "source_url": e["source_url"],
                         "data": db.dumps({"source": SOURCE, "source_title": e["publisher"], "quote_verified": True,
                                           **({"delta_days": d["delta_days"]} if d.get("delta_days") else {})})})
    if with_costs:
        kinds = {"sanctioned": "sanctioned cost", "awarded_bid": "awarded cost", "revised": "revised / completion cost",
                 "dpr_estimate": "estimated cost"}
        for c in conn.execute(select(es.enrich_costs).where(es.enrich_costs.c.extractor == SOURCE)).mappings():
            rid = rid_by_pid.get(c["entity_id"])
            if not rid or not c["source_url"] or not c["amount_inr"]:
                continue
            d = db.loads(c["data"], {}) or {}
            cr = round(c["amount_inr"] / 1e7, 2)
            out[rid].append({"id": c["id"], "stage": "sanction", "event_type": "datagov_cost",
                             "event_date": c["as_of_date"], "date_kind": "reported",
                             "title": f"Cost reported: ₹{cr:,.2f} crore ({kinds.get(c['cost_kind'], c['cost_kind'])})",
                             "source": SOURCE, "source_url": c["source_url"],
                             "data": db.dumps({"source": SOURCE, "source_title": d.get("publisher"), "cost_cr": cr,
                                               "quote_verified": True})})
    return dict(out)


def card_costs(conn, pids: set[str]) -> dict[str, list[dict]]:
    """public id -> this source's cost figures as cost-lineage rows (the rail card's shape)."""
    from .. import enrich_store as es

    out: dict[str, list[dict]] = defaultdict(list)
    if not inspect(conn).has_table(es.enrich_costs.name):
        return {}
    for c in conn.execute(select(es.enrich_costs).where(es.enrich_costs.c.extractor == SOURCE)).mappings():
        if c["entity_id"] not in pids or not c["source_url"] or not c["amount_inr"]:
            continue
        d = db.loads(c["data"], {}) or {}
        out[c["entity_id"]].append({
            "kind": c["cost_kind"], "amount_inr": c["amount_inr"], "cost_cr": round(c["amount_inr"] / 1e7, 2),
            "basis": c["basis"], "as_of": c["as_of_date"], "source": SOURCE,
            "source_label": d.get("publisher") or f"data.gov.in dataset: {d.get('dataset_title')}",
            "source_url": c["source_url"], "evidence": c["evidence"], "scope_note": c["scope_note"], "combined": False,
            "header": d.get("header"), "list": None, "quote_verified": True})
    return dict(out)


# ---------------------------------------------------------------------------
# run / summary
# ---------------------------------------------------------------------------

def run(eng, *, force: bool = False, max_datasets: int | None = None, run_id: str | None = None, log=print,
        api: Api | None = None, answers: bool = False) -> dict:
    ensure_tables(eng)
    cfg = load_config()
    own = api is None
    try:
        api = api or Api(eng, cfg, run_id)
    except KeyMissing as exc:
        return {"status": "skipped", "error": str(exc)}
    res: dict = {"status": "works"}
    try:
        try:
            res["discover"] = discover(eng, api, cfg, force=force, log=log)
            if res["discover"].get("catalogue") == "fresh":
                res["reclassified"] = reclassify(eng, cfg)
            res["fetch"] = fetch_kept(eng, api, cfg, force=force, max_datasets=max_datasets, log=log)
        except Blocked as exc:
            res.update(status="blocked", error=scrub(exc)[:300])
        except RobotsDisallowed as exc:
            res.update(status="blocked", error=scrub(exc)[:300])
        except FetchError as exc:
            res.update(status="unreachable", error=scrub(exc)[:300])
        res["requests"] = api.requests
    finally:
        if own:
            api.close()
    res["publish"] = link_and_publish(eng, log=log)
    if answers:  # dates of newly kept datasets, each tried once: the Rajya Sabha answers that carry their tables
        res["answers"] = fetch_answers(eng, log=log)
        if res["answers"].get("answers_kept"):
            res["publish"] = link_and_publish(eng, log=log)
    return res


def summary(eng) -> dict:
    from .. import enrich_store as es

    ensure_tables(eng)
    with eng.connect() as conn:
        cats = [dict(r) for r in conn.execute(select(
            datagov_catalogue.c.index_name, datagov_catalogue.c.domain, datagov_catalogue.c.decision,
            datagov_catalogue.c.reason, datagov_catalogue.c.fetch_status, datagov_catalogue.c.total_rows,
            datagov_catalogue.c.updated_date)).mappings()]
        rows = conn.execute(select(datagov_rows.c.domain, datagov_rows.c.state)).all()
        held = conn.execute(select(datagov_held.c.domain, datagov_held.c.reason)).all()
        evs = conn.execute(select(es.enrich_events.c.entity_id, es.enrich_events.c.event_type,
                                  es.enrich_events.c.date_kind).where(es.enrich_events.c.extractor == SOURCE)).all()
        costs = conn.execute(select(es.enrich_costs.c.entity_id, es.enrich_costs.c.cost_kind).where(
            es.enrich_costs.c.extractor == SOURCE)).all()
        dom = {r.entity_id: r.domain for r in conn.execute(select(datagov_rows.c.entity_id, datagov_rows.c.domain).where(
            datagov_rows.c.entity_id.is_not(None)))}
        read_at = _meta_get(conn, "catalogue_read_at")
        link_kinds = Counter(r[0] or "none" for r in conn.execute(select(datagov_catalogue.c.link_kind).where(
            datagov_catalogue.c.decision == "keep")))
        no_link = conn.execute(select(es.enrich_events.c.id).where(es.enrich_events.c.extractor == SOURCE,
                                                                  es.enrich_events.c.source_url.is_(None))).all()

    def short(reason: str | None) -> str:
        r = re.sub(r"\s*\(columns:.*$", "", reason or "")
        r = re.sub(r"^aggregate \(.*?\)", "aggregate (state / year / category-wise)", r)
        r = re.sub(r"^\S+-wise table without", "table without", r)
        return re.sub(r"\d+(?:\.\d+)?", "N", r)[:70]

    kept = [c for c in cats if c["decision"] == "keep"]
    return {
        "catalogue_read_at": read_at, "catalogued": len(cats), "kept": len(kept),
        "kept_by_domain": dict(Counter(c["domain"] for c in kept)),
        "kept_updated_2026": sum((c["updated_date"] or "").startswith("2026") for c in kept),
        "skipped": len(cats) - len(kept),
        "skipped_by_reason": dict(Counter(short(c["reason"]) for c in cats if c["decision"] != "keep").most_common(12)),
        "fetch": dict(Counter(c["fetch_status"] or "pending" for c in kept)),
        "rows_fetched": len(rows),
        "rows_by_domain_state": dict(sorted(Counter(f"{d}/{s or 'unlinked'}" for d, s in rows).items())),
        "held": len(held),
        "held_by_reason": dict(Counter(f"{d}: {short(r)}" for d, r in held).most_common(12)),
        "source_link_by_dataset": dict(link_kinds), "events_without_link": len(no_link),
        "withheld_no_source_link": {"datasets": link_kinds.get("none", 0),
                                    "rows": sum(1 for _d, st_ in rows if st_ == "withheld"),
                                    "rows_by_domain": dict(Counter(d for d, st_ in rows if st_ == "withheld"))},
        "published_events": len(evs), "published_costs": len(costs),
        "events_by_domain": dict(Counter(dom.get(e.entity_id) for e in evs)),
        "costs_by_domain": dict(Counter(dom.get(c.entity_id) for c in costs)),
        "events_by_type": dict(Counter(f"{e.event_type}/{e.date_kind}" for e in evs)),
        "entities_with_new_facts": len({e.entity_id for e in evs} | {c.entity_id for c in costs}),
    }
