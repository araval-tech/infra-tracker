"""Metro / RRTS storage: own tables (prefixed metro_), a busy-timeout engine, documents and facts.

Lines themselves live in the shared registry tables (`registry_projects` + `registry_project_versions`, agency
`metro` / `rrts`), like NHAI's projects. These tables hold what the lines are resolved from:

  metro_documents   every source document read for metro (PIB release, Parliament answer text, corporation page,
                    news article, Wikipedia page); raw bytes are in the raw store (fetches.path, sha256)
  metro_facts       one row per sourced fact: subject (line:<id> | project:<key> | system:<key>), field, value,
                    the exact quote, whether that quote was found in the stored source (`verified`), tier
                    (official | news | wikipedia | osm) and who extracted it (rule | llm)
  metro_snapshots   one row per daily registry snapshot
  metro_osm         one row per OpenStreetMap read: the metro scan of a local extract (its path and sha256; until
                    9 December 2026 an Overpass response stored in the raw store)
  metro_stations    stations from OpenStreetMap (ODbL), assigned to lines

The shared SQLite file is used by other jobs at the same time: the engine waits up to 60 s for a lock, writes are
short transactions, and the file is backed up before these tables are first created.
"""

from __future__ import annotations

import hashlib
import json
import re

from sqlalchemy import (Boolean, Column, Float, Integer, MetaData, String, Table, Text, create_engine, event,
                        inspect, select)
from sqlalchemy.engine import Engine

from .. import config, db

BUSY_TIMEOUT_S = 60
TIERS = ("official", "news", "wikipedia", "osm")
TIER_RANK = {"official": 0, "news": 1, "wikipedia": 2, "osm": 3}
SOURCE_TIER = {"pib": "official", "sansad": "official", "corp": "official", "news": "news", "wikipedia": "wikipedia",
               "osm": "osm", "corp_tenders": "official",  # corp_tenders: awards pages (sources/metro_corp_tenders.py)
               "mospi": "official"}  # MoSPI's Flash Report rows (sources/mospi_transit.py; not stored here, read live)

metadata = MetaData()

metro_documents = Table(
    "metro_documents", metadata,
    Column("id", String(64), primary_key=True),  # sha256(source|key)
    Column("source", String(40), nullable=False, index=True),  # metro_pib | metro_sansad | metro_corp | metro_news | metro_wiki
    Column("kind", String(40)),  # cabinet_release | release | parliament_answer | corp_page | news | wikipedia
    Column("url", Text, nullable=False),
    Column("title", Text),
    Column("published_at", String(40)),
    Column("body", Text),
    Column("meta", Text),  # JSON
    Column("content_hash", String(64)),
    Column("fetch_id", String(40)),
    Column("sha256", String(64)),  # of the stored original
    Column("first_seen_at", String(40)),
    Column("last_seen_at", String(40)),
    Column("rule_extracted_at", String(40)),
    Column("llm_extracted_at", String(40)),
)

metro_facts = Table(
    "metro_facts", metadata,
    Column("id", String(64), primary_key=True),
    Column("subject", String(140), nullable=False, index=True),  # line:<id> | project:<key> | system:<key>
    Column("field", String(40), nullable=False),
    Column("value", Text, nullable=False),  # JSON {number, unit, date, text, kind, from, to, km, ...}
    Column("as_of", String(10)),  # date the figure is stated as of (else the document date)
    Column("doc_id", String(64), index=True),
    Column("source", String(40), nullable=False),  # pib | sansad | corp | news | wikipedia | osm
    Column("tier", String(20), nullable=False),  # official | news | wikipedia | osm
    Column("source_url", Text),
    Column("source_title", Text),
    Column("published_at", String(40)),
    Column("quote", Text),
    Column("verified", Boolean, nullable=False, default=False),  # quote (and its figure) found in the stored source
    Column("mapping", String(20)),  # how the subject was chosen: title | pattern | llm+alias | catalogue
    Column("extractor", String(20), nullable=False),  # rule | llm
    Column("model", String(60)),
    Column("confidence", Float, nullable=False, default=0.5),
    Column("name_as_written", Text),
    Column("note", Text),
    Column("first_seen_run", String(40)),
    Column("last_seen_run", String(40)),
    Column("created_at", String(40)),
)

metro_snapshots = Table(
    "metro_snapshots", metadata,
    Column("id", String(40), primary_key=True),
    Column("run_id", String(40)),
    Column("snapshot_date", String(10), nullable=False, index=True),
    Column("created_at", String(40), nullable=False),
    Column("lines", Integer),
    Column("facts", Integer),
    Column("sha256", String(64)),  # of the resolved registry rows (tracked fields)
    Column("stats", Text),  # JSON
)

metro_osm = Table(
    "metro_osm", metadata,
    Column("id", String(40), primary_key=True),  # = fetches.id of the stored original response
    Column("fetched_at", String(40), nullable=False),
    Column("endpoint", Text),
    Column("query_sha", String(64)),
    Column("sha256", String(64)),
    Column("bytes", Integer),
    Column("path", Text),
    Column("osm_base", String(40)),  # the data timestamp of the extract (formerly: of the Overpass instance)
    Column("elements", Integer),
    Column("status", String(20), nullable=False),  # ok | error
    Column("stats", Text),
)

metro_line_geoms = Table(
    "metro_line_geoms", metadata,
    Column("line_id", String(80), primary_key=True),
    Column("source", String(30), nullable=False),  # osm_route | osm_construction
    Column("osm_ids", Text),  # JSON list of relation / way ids used
    Column("geometry", Text),  # GeoJSON MultiLineString, simplified for display (~20 m)
    Column("length_km", Float),  # of the merged geometry (de-duplicated ways), for a sanity check only
    Column("points", Integer),
    Column("geom_sha", String(64)),
    Column("snapshot_id", String(40)),
    Column("updated_at", String(40)),
)

metro_stations = Table(
    "metro_stations", metadata,
    Column("id", String(60), primary_key=True),  # osm:<type>/<id>
    Column("name", Text),
    Column("name_hi", Text),
    Column("system", String(40), index=True),
    Column("lines", Text),  # JSON list of line ids
    Column("lon", Float),
    Column("lat", Float),
    Column("status", String(20)),  # open | construction | proposed
    Column("snapshot_id", String(40)),
    Column("tags", Text),  # JSON subset: railway, station, network, operator, ref, wikidata, start_date
)


# ---------------------------------------------------------------------------
# engine + migration
# ---------------------------------------------------------------------------

def _busy(dbapi_conn, _rec):
    try:
        dbapi_conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_S * 1000}")
    except Exception:  # noqa: BLE001  (non-sqlite drivers)
        pass


def engine(url: str | None = None) -> Engine:
    """An engine on the shared DB that waits up to 60 s for locks; shared and metro tables ensured."""
    url = url or config.DB_URL
    kw = {"connect_args": {"timeout": BUSY_TIMEOUT_S}} if url.startswith("sqlite") else {}
    eng = create_engine(url, future=True, **kw)
    if url.startswith("sqlite"):
        event.listen(eng, "connect", _busy)
    if url.startswith("sqlite:///"):
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    db.migrate(eng, url)  # shared tables (backs up first when it adds any)
    ensure_tables(eng, url)
    return eng


def ensure_tables(eng: Engine, url: str | None = None) -> str | None:
    """Create missing metro_ tables; an existing SQLite file is backed up first. Returns the backup path."""
    have = set(inspect(eng).get_table_names())
    missing = [t for t in metadata.tables if t not in have]
    if not missing:
        return None
    backup = None
    u = url or str(eng.url)
    if u.startswith("sqlite:///") and have:
        backup = db.backup_sqlite(u, label="bak-premigrate-metro")
    metadata.create_all(eng)
    return backup


# ---------------------------------------------------------------------------
# documents
# ---------------------------------------------------------------------------

def doc_id(source: str, key: str) -> str:
    return hashlib.sha256(f"{source}|{key}".encode()).hexdigest()


def redact(s: str | None) -> str | None:
    """Phone numbers and e-mail addresses out of free text (same rules as the NHAI Data Lake ingest)."""
    if not s:
        return s
    from .nhai_datalake import _EMAIL, _PHONE_IN_TEXT
    return _EMAIL.sub("[e-mail removed]", _PHONE_IN_TEXT.sub("[number removed]", s))


def store_doc(eng: Engine, *, source: str, kind: str, key: str, url: str, title: str | None,
              published_at: str | None, body: str, meta: dict | None = None, fetch_id: str | None = None,
              sha256: str | None = None) -> tuple[str, str]:
    """Upsert a document. Returns (doc_id, 'new' | 'updated' | 'same'). Phone numbers and e-mail addresses are cut
    out of the stored text (corporation pages list officers' contacts); nothing downstream ever sees them."""
    did = doc_id(source, key)
    body, title = redact(body), redact(title)
    chash = hashlib.sha256(f"{title}\n{body}".encode()).hexdigest()
    now = db.now_iso()
    with eng.begin() as conn:
        ex = conn.execute(select(metro_documents.c.content_hash).where(metro_documents.c.id == did)).first()
        if ex is None:
            conn.execute(metro_documents.insert().values(
                id=did, source=source, kind=kind, url=url, title=title, published_at=published_at, body=body,
                meta=db.dumps(meta or {}), content_hash=chash, fetch_id=fetch_id, sha256=sha256,
                first_seen_at=now, last_seen_at=now))
            return did, "new"
        if ex.content_hash != chash:
            conn.execute(metro_documents.update().where(metro_documents.c.id == did).values(
                kind=kind, title=title, published_at=published_at, body=body, meta=db.dumps(meta or {}),
                content_hash=chash, fetch_id=fetch_id, sha256=sha256, last_seen_at=now, rule_extracted_at=None))
            return did, "updated"
        conn.execute(metro_documents.update().where(metro_documents.c.id == did).values(last_seen_at=now))
        return did, "same"


def have_doc(eng: Engine, source: str, key: str) -> bool:
    with eng.connect() as conn:
        return conn.execute(select(metro_documents.c.id).where(
            metro_documents.c.id == doc_id(source, key))).first() is not None


def docs(conn, source: str | None = None) -> list[dict]:
    q = select(metro_documents)
    if source:
        q = q.where(metro_documents.c.source == source)
    out = []
    for r in conn.execute(q.order_by(metro_documents.c.published_at, metro_documents.c.id)).mappings().all():
        d = dict(r)
        d["meta"] = db.loads(d["meta"], {}) or {}
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# facts
# ---------------------------------------------------------------------------

def canon_value(v: dict) -> str:
    return json.dumps({k: v[k] for k in sorted(v) if v[k] not in (None, "", [], {})}, ensure_ascii=False,
                      sort_keys=True, default=str)


def fact_id(subject: str, field: str, value: dict, doc: str | None, extractor: str) -> str:
    return hashlib.sha256(f"{subject}|{field}|{canon_value(value)}|{doc}|{extractor}".encode()).hexdigest()[:32]


def replace_doc_facts(conn, doc: dict, extractor: str, facts: list[dict], run_id: str | None) -> dict:
    """Facts derived from one document by one extractor are derived data: replace them as a set.
    Each fact: {subject, field, value, quote, verified, as_of?, mapping, confidence, model?, name_as_written?, note?}.
    Returns {kept, new, removed}."""
    src = doc_source_key(doc["source"])
    tier = SOURCE_TIER.get(src, "news")
    old = {r.id: r for r in conn.execute(select(metro_facts.c.id, metro_facts.c.first_seen_run).where(
        metro_facts.c.doc_id == doc["id"], metro_facts.c.extractor == extractor)).fetchall()}
    seen = set()
    stats = {"kept": 0, "new": 0, "removed": 0}
    now = db.now_iso()
    for f in facts:
        fid = fact_id(f["subject"], f["field"], f["value"], doc["id"], extractor)
        if fid in seen:
            continue
        seen.add(fid)
        row = {"id": fid, "subject": f["subject"], "field": f["field"], "value": canon_value(f["value"]),
               "as_of": (f.get("as_of") or (doc.get("published_at") or "")[:10]) or None, "doc_id": doc["id"],
               "source": src, "tier": tier, "source_url": doc.get("url"), "source_title": (doc.get("title") or "")[:500],
               "published_at": doc.get("published_at"), "quote": (f.get("quote") or "")[:1500],
               "verified": bool(f.get("verified")), "mapping": f.get("mapping"), "extractor": extractor,
               "model": f.get("model"), "confidence": round(float(f.get("confidence", 0.5)), 3),
               "name_as_written": (f.get("name_as_written") or "")[:300] or None, "note": f.get("note"),
               "last_seen_run": run_id, "created_at": now}
        if fid in old:
            upd = {k: v for k, v in row.items() if k not in ("id", "created_at")}
            conn.execute(metro_facts.update().where(metro_facts.c.id == fid).values(**upd))
            stats["kept"] += 1
        else:
            conn.execute(metro_facts.insert().values(**row, first_seen_run=run_id))
            stats["new"] += 1
    for fid in old:
        if fid not in seen:
            conn.execute(metro_facts.delete().where(metro_facts.c.id == fid))
            stats["removed"] += 1
    return stats


def doc_source_key(source: str) -> str:
    """metro_pib -> pib, metro_sansad -> sansad, metro_corp -> corp, metro_news -> news, metro_wiki -> wikipedia."""
    s = re.sub(r"^metro_", "", source or "")
    return {"wiki": "wikipedia"}.get(s, s)


def load_facts(conn) -> list[dict]:
    out = []
    for r in conn.execute(select(metro_facts)).mappings().all():
        d = dict(r)
        d["value"] = json.loads(d["value"]) if d["value"] else {}
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# HTTP: the shared polite client, with at least 2 s between requests to one host for every metro source
# ---------------------------------------------------------------------------

MIN_INTERVAL_S = 2.0


def client(source: str, run_id: str | None, eng: Engine, **kw):
    """PoliteClient (UA infra-tracker/0.1, robots.txt, raw store, no header overrides) with a >= 2 s per-host gap."""
    import time

    from ..http import PoliteClient

    class _MetroClient(PoliteClient):
        def _throttle(self, host: str) -> None:
            interval = max(MIN_INTERVAL_S, config.HOST_MIN_INTERVAL.get(host, config.DEFAULT_MIN_INTERVAL))
            last = self._last.get(host)
            if last is not None:
                wait = interval - (time.monotonic() - last)
                if wait > 0:
                    self._sleep(wait)
            self._last[host] = time.monotonic()

    return _MetroClient(source, run_id, engine=eng, **kw)


def set_status(eng: Engine, source: str, status: str, detail: str) -> None:
    with eng.begin() as conn:
        db.set_source_status(conn, source, status, detail[:2000])
