"""Tables of the corridor + enrichment layer (prefix `corridor_` / `enrich_`), kept beside the core schema.

Why separate tables: the shared `events` / `costs` tables are re-assigned to one tracker project per item by the
`tracker link` step (one project per document). Enrichment links one document to many pages (a corridor and its
packages), so its events and cost figures live in `enrich_events` / `enrich_costs`, which use the same model as
`events` / `costs` (stage, date_kind, cost_kind, basis, scope, evidence, confidence, extractor) plus the entity they
belong to. Documents themselves are shared: PIB / Parliament / news pages are stored in `documents` (source `pib`,
`sansad`, `news`) exactly as the seed crawlers store them, so the seed project sees them too.

  corridor_corridors   one row per corridor (parent project): NHAI corridor code, name stem or config override
  corridor_members     corridor -> package (registry row), with package label, km range and role
  corridor_routes      approximate routes for packages without NHAI geometry (always flagged approximate)
  enrich_doc_links     document -> project / corridor (many to many), score, reasons, scope (whole | section)
  enrich_events        sourced lifecycle events per project / corridor (rule | llm | curated | tender)
  enrich_costs         sourced cost figures per project / corridor (the `costs` model)
  enrich_news_plan     the rotating news query plan (one row per entity + query) and when each last ran
  enrich_runs          one row per enrichment run: query counts, documents, events, LLM calls / tokens / $

SQLite is shared with other crawlers: 60 s busy timeout (db.get_engine), short transactions, and the file is backed
up before these tables are first created.
"""

from __future__ import annotations

from sqlalchemy import BigInteger, Boolean, Column, Float, Integer, MetaData, String, Table, Text, inspect

from . import db

enrich_metadata = MetaData()

corridor_corridors = Table(
    "corridor_corridors", enrich_metadata,
    Column("id", String(120), primary_key=True),  # citizen id: corridor-<slug>
    Column("name", Text, nullable=False),
    Column("short_name", Text),
    Column("kind", String(30)),  # expressway | national_corridor | economic_corridor | ... | section | stem
    Column("programme", Text),  # NHAI `phase` (Bharatmala component) of the packages
    Column("source", String(20), nullable=False),  # upc_code | name_stem | config
    Column("upc_code", String(20)),  # NHAI UPC corridor code, e.g. N/01008
    Column("parent_id", String(120)),  # a section corridor's parent corridor (VME -> DME)
    Column("aliases", Text),  # JSON list (search + document matching)
    Column("states", Text),  # JSON list
    Column("nh", Text),  # JSON list
    Column("members", Integer),
    Column("rule", Text),  # how the grouping was decided
    Column("config", Text),  # JSON of the override entry, if any
    Column("updated_at", String(40)),
)

corridor_members = Table(
    "corridor_members", enrich_metadata,
    Column("id", String(300), primary_key=True),  # corridor_id#registry_id
    Column("corridor_id", String(120), nullable=False, index=True),
    Column("registry_id", String(160), nullable=False, index=True),
    Column("public_id", String(160), nullable=False),
    Column("direct", Boolean, nullable=False),  # True: the most specific corridor of the package
    Column("role", String(20)),  # works | om | study | other
    Column("package_label", String(60)),  # "Pkg VIII", "Pkg-10", "Section II"
    Column("package_no", Integer),  # numeric package number for sorting (Roman numerals converted)
    Column("km_from", Float),
    Column("km_to", Float),
    Column("chain", String(20)),  # main | spur (a "km ... of Spur" range is on the spur's own chainage)
    Column("rule", Text),
    Column("updated_at", String(40)),
)

corridor_routes = Table(
    "corridor_routes", enrich_metadata,
    Column("registry_id", String(160), primary_key=True),
    Column("public_id", String(160), nullable=False),
    Column("method", String(30), nullable=False),  # corridor_chainage | corridor_sequence | nh_network | endpoints_geonames
    Column("geometry", Text, nullable=False),  # GeoJSON LineString (approximate)
    Column("confidence", Float),
    Column("note", Text),
    Column("inputs", Text),  # JSON: anchors / places used
    Column("updated_at", String(40)),
)

enrich_doc_links = Table(
    "enrich_doc_links", enrich_metadata,
    Column("id", String(300), primary_key=True),  # entity_id#doc_id
    Column("entity_id", String(160), nullable=False, index=True),  # citizen id (package or corridor)
    Column("entity_kind", String(20), nullable=False),  # project | corridor
    Column("doc_id", String(64), nullable=False, index=True),
    Column("score", Float, nullable=False),
    Column("reasons", Text),  # JSON list
    Column("status", String(20), nullable=False),  # accepted | review | rejected
    Column("matched_by", String(20), nullable=False),  # rule | llm | curated
    Column("scope", String(20)),  # whole | section
    Column("section", Text),
    Column("updated_at", String(40)),
)

enrich_events = Table(
    "enrich_events", enrich_metadata,
    Column("id", String(64), primary_key=True),
    Column("entity_id", String(160), nullable=False, index=True),
    Column("entity_kind", String(20), nullable=False),
    # sanction | foundation_stone | award | appointed_date | opened_trial | opened | inauguration | completion |
    # termination | retender | cost_revision
    Column("event_type", String(40), nullable=False),
    Column("stage", String(40), nullable=False),  # extract.STAGES key
    Column("event_date", String(20)),
    Column("date_kind", String(20), nullable=False),  # actual | planned | reported
    Column("date_basis", String(20)),  # stated (in the quote) | document_date | curated
    Column("scope", String(20)),  # whole | section
    Column("section", Text),
    Column("title", Text, nullable=False),
    Column("quote", Text),
    Column("quote_verified", Boolean),
    Column("date_verified", Boolean),
    Column("source", String(40), nullable=False),  # pib | sansad | news | curated | tender
    Column("source_url", Text),
    Column("doc_id", String(80)),
    Column("publisher", Text),
    Column("confidence", Float, nullable=False),
    Column("extractor", String(20), nullable=False),  # rule | llm | curated | tender
    Column("curated", Boolean, nullable=False, default=False),
    Column("data", Text),
    Column("first_seen_at", String(40)),
    Column("updated_at", String(40)),
)

enrich_costs = Table(
    "enrich_costs", enrich_metadata,
    Column("id", String(64), primary_key=True),
    Column("entity_id", String(160), nullable=False, index=True),
    Column("entity_kind", String(20), nullable=False),
    Column("item_type", String(20), nullable=False),  # document | curated
    Column("item_id", String(80), nullable=False),
    Column("cost_kind", String(40), nullable=False),  # costs.COST_KINDS
    Column("amount_inr", BigInteger),
    Column("basis", String(40), nullable=False),  # costs.BASES
    Column("as_of_date", String(20)),
    Column("incl_gst", Boolean),
    Column("scope_km", Float),
    Column("scope_note", Text),
    Column("raw_text", String(200)),
    Column("source", String(40), nullable=False),
    Column("source_url", Text),
    Column("evidence", Text),
    Column("quote_verified", Boolean),
    Column("confidence", Float, nullable=False),
    Column("extractor", String(20), nullable=False),
    Column("data", Text),
    Column("created_at", String(40)),
)

enrich_news_plan = Table(
    "enrich_news_plan", enrich_metadata,
    Column("id", String(300), primary_key=True),  # entity_id#backend
    Column("entity_id", String(160), nullable=False),
    Column("entity_kind", String(20), nullable=False),
    Column("bucket", String(30), nullable=False),  # corridor | late | under_construction | awaiting_award | recent_completed
    Column("backend", String(20), nullable=False),  # bing | gdelt
    Column("query", Text, nullable=False),
    Column("last_run_at", String(40)),
    Column("last_items", Integer),
    Column("runs", Integer, default=0),
    Column("updated_at", String(40)),
)

enrich_runs = Table(
    "enrich_runs", enrich_metadata,
    Column("id", String(60), primary_key=True),
    Column("kind", String(30), nullable=False),
    Column("started_at", String(40), nullable=False),
    Column("finished_at", String(40)),
    Column("stats", Text),
)


def ensure_tables(eng) -> str | None:
    """Create missing corridor_ / enrich_ tables (and core tables). Backs up an existing SQLite file first."""
    have = set(inspect(eng).get_table_names())
    missing = [t for t in enrich_metadata.tables if t not in have]
    if not missing:
        return None
    backup = None
    url = str(eng.url)
    if have and url.startswith("sqlite:///") and ":memory:" not in url:
        backup = db.backup_sqlite(url, label="bak-premigrate-enrich")
    enrich_metadata.create_all(eng)
    return backup


def get_engine(url: str | None = None):
    """The shared engine (60 s SQLite busy timeout) with the enrichment tables present."""
    eng = db.get_engine(url) if url else db.get_engine()
    ensure_tables(eng)
    return eng


def start_run(eng, kind: str) -> str:
    import time
    rid = f"{kind}-{time.strftime('%Y%m%dT%H%M%S')}"
    with eng.begin() as conn:
        db.upsert(conn, enrich_runs, {"id": rid, "kind": kind, "started_at": db.now_iso(), "stats": "{}"}, ["id"],
                  ["started_at"])
    return rid


def finish_run(eng, rid: str, stats: dict) -> None:
    with eng.begin() as conn:
        conn.execute(enrich_runs.update().where(enrich_runs.c.id == rid).values(
            finished_at=db.now_iso(), stats=db.dumps(stats)))

