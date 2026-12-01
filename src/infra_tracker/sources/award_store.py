"""Contract-award sources: own tables (prefix `award_`) for NHAI's MIS award lists and contractors' exchange filings.

  award_documents   one row per source document: an NHAI MIS list PDF (by URL; sha256 of the last copy read, when it
                    was last checked / changed) or a company's stock-exchange intimation PDF
  award_rows        NHAI list rows with history: one row per (document copy, serial number) with the parsed columns
                    (project, NH, state, length, LoA / appointed date, awarded cost, mode, lanes, contractor, stage)
                    and the registry link (or the reason there is none)
  award_items       facts extracted from a filing (or derived from NHAI rows): event bid_l1 | award | appointed_date |
                    termination, its date and basis, agency, project, NH, state, km range, mode, value and basis,
                    duration, the verified quote, the registry link (or why not). Staging for enrich_events: the
                    publish step copies linked items to enrich_events / enrich_costs (extractor nhai_awards |
                    exchange_filing), unlinked ones stay here with their reason.

Personal data: contractor / consultant COMPANY names are kept; phone numbers and e-mail addresses are removed from
every stored value (`redact`, the NHAI Data Lake rule), and from the text kept for quotes.
"""

from __future__ import annotations

import hashlib
import re

from sqlalchemy import Boolean, Column, Float, Integer, MetaData, String, Table, Text, inspect

from .. import db
from .nhai_datalake import _EMAIL, _EMPTY_PARENS, _PHONE_IN_TEXT

award_metadata = MetaData()

award_documents = Table(
    "award_documents", award_metadata,
    Column("id", String(64), primary_key=True),  # sha256(source|url)
    Column("source", String(30), nullable=False, index=True),  # nhai_awards | exchange_filing
    Column("url", Text, nullable=False),
    Column("kind", String(40)),  # awarded_not_started | awarded_in_fy | balance_for_award | under_implementation | filing
    Column("title", Text),
    Column("company", String(40)),  # contractors.toml key (filings)
    Column("report_month", String(7)),  # NHAI: the month the list reports (YYYY-MM)
    Column("status_as_on", String(10)),  # NHAI: "Status as on 01-Nov-2026" (ISO)
    Column("doc_date", String(10)),  # filing date (from the listing / letter)
    Column("listing_url", Text),
    Column("listing_text", Text),  # the listing entry's own words (filings)
    Column("last_modified", String(40)),  # HTTP Last-Modified of the last copy
    Column("sha256", String(64)),
    Column("fetch_id", String(40)),
    Column("path", Text),  # raw store path of the last copy
    Column("pages", Integer),
    Column("text", Text),  # extracted text (redacted), kept so quotes can be verified offline
    Column("parse", Text),  # JSON: rows parsed / partial / raw, classifier verdict, ...
    Column("first_seen_at", String(40)),
    Column("last_checked_at", String(40)),
    Column("last_changed_at", String(40)),
    Column("status", String(20)),  # ok | error | skipped | not_pdf | scanned
    Column("error", Text),
)

award_rows = Table(
    "award_rows", award_metadata,
    Column("id", String(64), primary_key=True),  # sha256(doc sha|sr_no)
    Column("doc_id", String(64), nullable=False, index=True),
    Column("doc_sha", String(64), nullable=False),
    Column("url", Text, nullable=False),
    Column("list_kind", String(40), nullable=False),
    Column("report_month", String(7)),
    Column("status_as_on", String(10)),
    Column("sr_no", Integer),
    Column("project", Text),
    Column("nh", String(80)),
    Column("length_km", Float),
    Column("loa_date", String(10)),
    Column("appointed_date", String(10)),
    Column("cost_cr", Float),
    Column("mode", String(40)),
    Column("lanes", String(40)),
    Column("contractor", Text),  # concessionaire / contractor (or DPR consultant on balance-for-award lists)
    Column("stage", Text),  # current project stage (awarded-in-FY lists)
    Column("piu", String(80)),
    Column("project_type", Text),
    Column("states", Text),  # JSON list
    Column("balance_work", Boolean),
    Column("km_from", Float),
    Column("km_to", Float),
    Column("package_no", Integer),
    Column("quote", Text),  # the row as printed (redacted)
    Column("parse_quality", String(10)),  # full | partial | raw
    Column("entity_id", String(160), index=True),
    Column("entity_kind", String(20)),
    Column("link_score", Float),
    Column("link_status", String(20)),  # accepted | weak | unlinked
    Column("link_reasons", Text),  # JSON list
    Column("unlinked_reason", Text),
    Column("first_seen_at", String(40)),
    Column("updated_at", String(40)),
)

award_items = Table(
    "award_items", award_metadata,
    Column("id", String(64), primary_key=True),
    Column("source", String(30), nullable=False, index=True),  # nhai_awards | exchange_filing
    Column("doc_id", String(64), nullable=False, index=True),
    Column("company", String(40)),
    Column("event_type", String(30), nullable=False),  # bid_l1 | award | appointed_date | termination
    Column("event_date", String(10)),
    Column("date_basis", String(20)),  # stated | document_date
    Column("agency", String(60)),
    Column("project", Text),
    Column("nh", String(80)),
    Column("states", Text),  # JSON list
    Column("km_from", Float),
    Column("km_to", Float),
    Column("package", String(40)),
    Column("mode", String(20)),  # EPC | HAM | BOT | TOT | Item Rate | ...
    Column("value_cr", Float),
    Column("value_basis", String(40)),  # bid | loa | contract_price | bid_project_cost | balance_work
    Column("incl_gst", Boolean),
    Column("balance_work", Boolean),
    Column("duration_months", Float),
    Column("contractor", Text),
    Column("quote", Text),
    Column("quote_verified", Boolean),
    Column("extractor", String(10)),  # rule | llm
    Column("entity_id", String(160), index=True),
    Column("entity_kind", String(20)),
    Column("link_score", Float),
    Column("link_status", String(20)),  # accepted | weak | unlinked
    Column("link_reasons", Text),
    Column("unlinked_reason", Text),
    Column("data", Text),
    Column("first_seen_at", String(40)),
    Column("updated_at", String(40)),
)


def ensure_tables(eng) -> str | None:
    """Create missing award_ tables (and the enrichment tables they publish to). Backs up an existing SQLite first."""
    from .. import enrich_store as es

    es.ensure_tables(eng)
    have = set(inspect(eng).get_table_names())
    missing = [t for t in award_metadata.tables if t not in have]
    if not missing:
        return None
    backup = None
    url = str(eng.url)
    if have and url.startswith("sqlite:///") and ":memory:" not in url:
        backup = db.backup_sqlite(url, label="bak-premigrate-award")
    award_metadata.create_all(eng)
    return backup


def get_engine(url: str | None = None):
    eng = db.get_engine(url) if url else db.get_engine()
    ensure_tables(eng)
    return eng


def sid(*parts) -> str:
    return hashlib.sha256("|".join("" if p is None else str(p) for p in parts).encode()).hexdigest()[:32]


def doc_key(source: str, url: str) -> str:
    return hashlib.sha256(f"{source}|{url}".encode()).hexdigest()


# a bare e-mail or phone number anywhere in free text; the Data Lake rule plus "Tel./Fax:" style numbers in letterheads
_TEL_LINE = re.compile(r"(?:\b(?:tel|telephone|ph|phone|fax|mob(?:ile)?|cell|contact)\b\.?\s*(?:no\.?)?\s*[:.\-]?\s*)"
                       r"(?:\+?\d[\d\s()/-]{7,}\d)", re.I)
_PLUS91 = re.compile(r"\+\s?91[\s-]?\(?\d{2,5}\)?[\s-]?\d{3,5}[\s-]?\d{3,5}")


def redact(s: str | None) -> str | None:
    """Phone numbers and e-mail addresses removed (value level); everything else unchanged (line breaks kept)."""
    if not s:
        return s
    out = _PLUS91.sub("", _TEL_LINE.sub("", s))
    out = _EMAIL.sub("", _PHONE_IN_TEXT.sub("", out))
    if out == s:
        return s
    out = _EMPTY_PARENS.sub("", out)
    return re.sub(r"[ \t]{2,}", " ", out).strip()


def has_personal(s: str | None) -> bool:
    return bool(s) and bool(_EMAIL.search(s) or _PHONE_IN_TEXT.search(s) or _PLUS91.search(s))


# ---------------------------------------------------------------------------
# publish staged items -> enrich_events / enrich_costs
# ---------------------------------------------------------------------------

CONFIDENT = 0.9  # primary document + confident registry link
WEAK = 0.6  # primary document, weakly linked (<= 0.7 by rule)


def stage_of(event_type: str) -> str:
    """The lifecycle stage of an event type: enrich_extract.STAGE when it knows the type (the UI pass adds bid_l1),
    else the award stage."""
    try:
        from ..enrich_extract import STAGE
    except Exception:  # noqa: BLE001 - the stage map is owned by another module; never fail publishing on it
        STAGE = {}
    return STAGE.get(event_type) or {"bid_l1": "award", "award": "award", "appointed_date": "concession",
                                     "termination": "construction"}.get(event_type, "award")


def event_title(event_type: str, section: str | None = None) -> str:
    from ..enrich_extract import event_title as _t
    return _t(event_type, "actual", section)


def publish(eng, extractor: str, events: list[dict], costs: list[dict]) -> dict:
    """Replace every enrich_events / enrich_costs row of `extractor` with `events` / `costs` (curated = False)."""
    from .. import enrich_store as es

    ev = {r["id"]: r for r in events}
    cs = {r["id"]: r for r in costs}
    with eng.begin() as conn:
        conn.execute(es.enrich_events.delete().where(es.enrich_events.c.extractor == extractor))
        conn.execute(es.enrich_costs.delete().where(es.enrich_costs.c.extractor == extractor))
        for r in ev.values():
            conn.execute(es.enrich_events.insert().values(**r))
        for r in cs.values():
            conn.execute(es.enrich_costs.insert().values(**r))
    return {"events": len(ev), "costs": len(cs)}
