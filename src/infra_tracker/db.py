"""Database schema and helpers.

SQLAlchemy Core on SQLite by default. The schema avoids SQLite-only features
(text primary keys, JSON stored as TEXT, ISO-8601 timestamps as TEXT, upserts via
the dialect's ON CONFLICT), so pointing TRACKER_DB_URL at Postgres should work.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Float,
    Numeric,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    select,
)
from sqlalchemy.engine import Connection, Engine

from . import config

metadata = MetaData()

runs = Table(
    "runs", metadata,
    Column("id", String(40), primary_key=True),
    Column("command", String(40), nullable=False),
    Column("started_at", String(40), nullable=False),
    Column("finished_at", String(40)),
    Column("stats", Text),  # JSON
)

fetches = Table(
    "fetches", metadata,
    Column("id", String(40), primary_key=True),
    Column("run_id", String(40)),
    Column("source", String(40), nullable=False, index=True),
    Column("url", Text, nullable=False),
    Column("method", String(8), nullable=False, default="GET"),
    Column("fetched_at", String(40), nullable=False),
    Column("status", Integer),
    Column("content_type", String(120)),
    Column("bytes", Integer),
    Column("sha256", String(64), index=True),
    Column("path", Text),
    Column("error", Text),
)

source_status = Table(
    "source_status", metadata,
    Column("source", String(40), primary_key=True),
    Column("status", String(20), nullable=False),  # works | partial | gated | skipped | unreachable | blocked
    Column("detail", Text),
    Column("checked_at", String(40), nullable=False),
)

projects = Table(
    "projects", metadata,
    Column("id", String(80), primary_key=True),  # slug
    Column("name", Text, nullable=False),
    Column("state", String(60)),
    Column("agency", String(60)),
    Column("nh_numbers", Text),  # JSON list
    Column("aliases", Text),  # JSON list
    Column("chainage_design", Text),  # JSON [start, end]
    Column("chainage_existing", Text),
    Column("length_km", Float),
    Column("config", Text),  # full JSON config
    Column("updated_at", String(40)),
)

tenders = Table(
    "tenders", metadata,
    Column("tender_id", String(60), primary_key=True),  # e.g. 2026_NHAI_283507_1
    Column("source", String(40), nullable=False),
    Column("org", String(200)),
    Column("org_chain", Text),
    Column("ref_no", Text),
    Column("title", Text),
    Column("published_at", String(40)),
    Column("closing_at", String(40)),
    Column("opening_at", String(40)),
    Column("status", String(20)),  # live | not_listed
    Column("first_seen_at", String(40)),
    Column("last_seen_at", String(40)),
    Column("current_version", Integer),
    Column("detail", Text),  # JSON of the latest parsed detail fields
)

tender_versions = Table(
    "tender_versions", metadata,
    Column("id", String(80), primary_key=True),  # tender_id#version
    Column("tender_id", String(60), nullable=False, index=True),
    Column("version", Integer, nullable=False),
    Column("observed_at", String(40), nullable=False),
    Column("fingerprint", String(64), nullable=False),
    Column("snapshot", Text, nullable=False),  # JSON of tracked fields
    Column("fetch_id", String(40)),
    UniqueConstraint("tender_id", "version"),
)

corrigenda = Table(
    "corrigenda", metadata,
    Column("id", String(120), primary_key=True),  # tender_id#type#no
    Column("tender_id", String(60), nullable=False, index=True),
    Column("corr_type", String(40)),  # Date | Other | ...
    Column("corr_no", Integer, nullable=False),  # 0 = "Details Before Corrigendum"
    Column("title", Text),
    Column("description", Text),
    Column("published_at", String(40)),
    Column("doc_name", Text),
    Column("critical_dates", Text),  # JSON
    Column("fetch_id", String(40)),
)

documents = Table(
    "documents", metadata,
    Column("id", String(64), primary_key=True),  # sha256(source + canonical url / key)
    Column("source", String(40), nullable=False, index=True),
    Column("kind", String(40)),  # press_release | parliament_question | news | ...
    Column("url", Text, nullable=False),
    Column("title", Text),
    Column("published_at", String(40)),
    Column("body", Text),
    Column("meta", Text),  # JSON
    Column("content_hash", String(64)),
    Column("first_seen_at", String(40)),
    Column("last_seen_at", String(40)),
    Column("fetch_id", String(40)),
)

links = Table(
    "links", metadata,
    Column("id", String(160), primary_key=True),  # project#item_type#item_id
    Column("project_id", String(80), nullable=False, index=True),
    Column("item_type", String(20), nullable=False),  # tender | document
    Column("item_id", String(80), nullable=False),
    Column("score", Float, nullable=False),
    Column("reasons", Text),  # JSON list
    Column("status", String(20), nullable=False),  # accepted | review | rejected
    Column("linked_by", String(20), nullable=False),  # rule | llm | manual
    Column("llm_note", Text),
    Column("updated_at", String(40)),
)

events = Table(
    "events", metadata,
    Column("id", String(64), primary_key=True),  # deterministic hash
    Column("project_id", String(80), index=True),  # NULL until linked
    Column("item_type", String(20), nullable=False),
    Column("item_id", String(80), nullable=False, index=True),
    Column("stage", String(40), nullable=False),
    Column("event_type", String(60), nullable=False),
    Column("event_date", String(40)),  # ISO date or datetime
    Column("date_kind", String(20), nullable=False),  # planned | actual | reported
    Column("title", Text, nullable=False),
    Column("source", String(40), nullable=False),
    Column("source_url", Text),
    Column("evidence", Text),
    Column("confidence", Float, nullable=False),
    Column("linked_by", String(20), nullable=False, default="rule"),
    Column("extractor", String(20), nullable=False, default="rule"),  # rule | llm | diff
    Column("data", Text),  # JSON extras (old/new dates etc.)
    Column("first_seen_run", String(40)),
    Column("created_at", String(40)),
)

costs = Table(
    "costs", metadata,
    Column("id", String(64), primary_key=True),  # deterministic hash
    Column("project_id", String(80), index=True),  # NULL until the item is linked
    Column("item_type", String(20), nullable=False),  # tender | document
    Column("item_id", String(80), nullable=False, index=True),
    # dpr_estimate | sanctioned | tender_estimate | emd_derived_estimate | awarded_bid | revised |
    # anticipated | final | land_compensation | balance_work | unspecified
    Column("cost_kind", String(40), nullable=False),
    Column("amount_inr", BigInteger),  # whole rupees (costs.rupees); no float noise
    # total_project_cost | civil_cost | epc_contract | bid_project_cost | land | unknown
    Column("basis", String(40), nullable=False),
    Column("as_of_date", String(40)),
    Column("incl_gst", Boolean),  # NULL = not stated
    Column("scope_km", Float),  # length the figure covers (combined figures cover more than the project)
    Column("scope_note", Text),
    Column("raw_text", String(200)),  # amount as written in the source
    Column("source", String(40), nullable=False),
    Column("source_url", Text),
    Column("evidence", Text),
    Column("confidence", Float, nullable=False),
    Column("extractor", String(20), nullable=False),  # rule | llm | derived
    Column("linked_by", String(20), nullable=False, default="rule"),
    Column("data", Text),  # JSON extras (ratio used, calibration sample, etc.)
    Column("first_seen_run", String(40)),
    Column("created_at", String(40)),
)

llm_cache = Table(
    "llm_cache", metadata,
    Column("key", String(64), primary_key=True),
    Column("purpose", String(40), nullable=False),
    Column("model", String(60), nullable=False),
    Column("response", Text, nullable=False),  # JSON
    Column("input_tokens", Integer),
    Column("output_tokens", Integer),
    Column("created_at", String(40)),
)


# ---------------------------------------------------------------------------
# project registries (NHAI Data Lake: NHAI UPC projects, MoRTH and NHIDCL "link" projects)
# ---------------------------------------------------------------------------

registry_snapshots = Table(
    "registry_snapshots", metadata,
    Column("id", String(40), primary_key=True),  # = fetches.id of the stored (cleaned) response
    Column("run_id", String(40)),
    Column("source", String(40), nullable=False),  # nhai_dl
    Column("layer", String(80), nullable=False, index=True),
    Column("snapshot_date", String(10), nullable=False),  # IST date of the fetch
    Column("fetched_at", String(40), nullable=False),
    Column("url", Text),
    Column("sha256", String(64)),  # of the cleaned response (contact fields and volatile ids removed)
    Column("features", Integer),
    Column("bytes", Integer),
    Column("dropped_fields", Text),  # JSON list of field names removed at ingest (never their values)
    Column("status", String(20), nullable=False),  # ok | error | unchanged
    Column("detail", Text),
    Column("stats", Text),  # JSON: rows normalised, versions, events, geometry sizes
)

registry_projects = Table(
    "registry_projects", metadata,
    Column("id", String(120), primary_key=True),  # "<agency>:<native id>", e.g. nhai:N/05032/01001/TS
    Column("agency", String(20), nullable=False, index=True),  # NHAI | MoRTH | NHIDCL
    Column("native_id", String(80), nullable=False),
    Column("public_id", String(120), nullable=False, unique=True),  # URL-safe: nhai-n-05032-01001-ts
    Column("layer", String(80), nullable=False),
    Column("name", Text),
    Column("package_name", Text),
    Column("description", Text),
    Column("length_km", Float),
    Column("lanes", Integer),
    Column("lanes_raw", String(40)),
    Column("mode_raw", String(60)),
    Column("mode_key", String(30)),  # epc | ham | bot_toll | bot_annuity | omt | tot | item_rate | tbd | unknown
    Column("scheme", Text),
    Column("phase", Text),
    Column("piu", Text),
    Column("ro", Text),
    Column("states", Text),  # JSON list
    Column("state_source", String(20)),  # source | map (point-in-polygon on NHAI's state boundaries)
    Column("nh", String(40)),
    Column("nh_old", String(40)),
    Column("status_raw", Text),
    Column("status_key", String(40)),  # plain status (plain.STATUS_KEYS)
    Column("late_by_days", Integer),  # as of the snapshot date; the export recomputes against its own date
    Column("scheduled_completion_date", String(10)),
    Column("appointed_date", String(10)),
    Column("loa_date", String(10)),
    Column("physical_pct", Float),
    Column("financial_pct", Float),
    Column("cost_inr", BigInteger),  # whole rupees
    Column("cost_cr", Float),
    Column("cost_basis", String(40)),
    Column("districts", Text),  # JSON list
    Column("constituencies", Text),  # JSON list
    Column("field_type", String(30)),
    Column("project_type", Text),
    Column("corridor", Text),
    Column("contractor", Text),
    Column("consultants", Text),  # JSON {dpr, ae_ie}
    Column("status_codes", Text),  # JSON: MoRTH/NHIDCL internal stage codes (no labels published)
    Column("source_updated_at", String(20)),  # MoRTH/NHIDCL updated_da (ISO)
    Column("dq_flags", Text),  # JSON list of data-quality flag keys
    Column("centroid_lon", Float),
    Column("centroid_lat", Float),
    Column("bbox", Text),  # JSON [minLon, minLat, maxLon, maxLat]
    Column("geometry", Text),  # GeoJSON geometry simplified for display (full geometry stays in the raw store)
    Column("geom_points_raw", Integer),
    Column("geom_points", Integer),
    Column("geom_sha", String(64)),
    Column("geom_snapshot_id", String(40)),
    Column("attrs", Text),  # JSON: the record's fields as published, minus contact/personal fields
    Column("fingerprint", String(64)),
    Column("version", Integer, nullable=False, default=1),
    Column("present", Boolean, nullable=False, default=True),
    Column("first_seen", String(10)),
    Column("last_seen", String(10)),
    Column("last_snapshot_id", String(40)),
    Column("linked_project_id", String(80), index=True),
    Column("updated_at", String(40)),
)

registry_project_versions = Table(
    "registry_project_versions", metadata,
    Column("id", String(140), primary_key=True),  # registry_id#version
    Column("registry_id", String(120), nullable=False, index=True),
    Column("version", Integer, nullable=False),
    Column("kind", String(20), nullable=False),  # baseline | change | listed | delisted | relisted
    Column("snapshot_date", String(10), nullable=False),
    Column("observed_at", String(40), nullable=False),
    Column("snapshot_id", String(40)),
    Column("fingerprint", String(64)),
    Column("snapshot", Text, nullable=False),  # JSON of the tracked fields
    Column("changes", Text),  # JSON [{field, old, new}]
    UniqueConstraint("registry_id", "version"),
)


# ---------------------------------------------------------------------------
# GePNIC tender portals (CPPP + state/UT eProcurement): portal status, org selection, tender classification,
# tender -> registry project links. Written by sources/gepnic.py, tender_link.py; read by tender_export.py.
# ---------------------------------------------------------------------------

portal_status = Table(
    "portal_status", metadata,
    Column("portal", String(30), primary_key=True),  # key in config/portals.toml (cppp, rj, tn, ...)
    Column("name", Text),
    Column("state", String(60)),  # NULL for central portals
    Column("app_url", Text),
    Column("status", String(20), nullable=False),  # open | partial | blocked | robots | unreachable | maintenance | unsupported
    Column("reason", Text),
    Column("orgs_total", Integer),
    Column("orgs_selected", Integer),
    Column("tenders_total", Integer),  # sum of the org page's counts
    Column("tenders_selected", Integer),  # rows kept from selected orgs in the last listing
    Column("checked_at", String(40), nullable=False),
    Column("last_ok_at", String(40)),
    Column("run_seconds", Float),
    Column("counts", Text),  # JSON: the last run's listing / detail / history counts
)

portal_orgs = Table(
    "portal_orgs", metadata,
    Column("id", String(400), primary_key=True),  # portal#org or portal#org#sub-org
    Column("portal", String(30), nullable=False, index=True),
    Column("org", Text, nullable=False),  # top-level organisation as the portal lists it
    Column("sub_org", Text),  # second level of the org chain (only under an umbrella org, e.g. "Haryana Government")
    Column("tender_count", Integer),  # the org page's count (sub-org: rows in the umbrella listing)
    Column("decision", String(20), nullable=False),  # include | transport_only | umbrella | exclude
    Column("sector", String(20)),  # default sector of an included org (road | bridge | metro | rail | other_transport)
    Column("rule", Text),  # which rule decided (portal override or global rule id)
    Column("reason", Text),
    Column("listed", Integer),  # rows in the last fetched listing (NULL: listing not fetched)
    Column("kept", Integer),  # rows kept after the transport filter
    Column("first_seen", String(10)),
    Column("last_seen", String(10)),
    Column("updated_at", String(40)),
)

tender_meta = Table(
    "tender_meta", metadata,
    Column("tender_id", String(80), primary_key=True),
    Column("portal", String(30), nullable=False, index=True),
    Column("native_id", String(60)),  # the portal's own Tender ID (tender_id without the portal prefix)
    Column("org_unit", Text),  # the org the selection was decided on (sub-org under an umbrella org)
    Column("org_decision", String(20)),
    Column("sector", String(20), nullable=False),  # road | bridge | metro | rail | other_transport | non_transport
    Column("kind", String(20), nullable=False),  # works | consultancy | om | supply | other
    Column("mode", String(20)),  # EPC | HAM | BOT | DBFOT | TOT | consultancy | item_rate | percentage | ... | other
    Column("state", String(60), index=True),
    Column("state_basis", String(20)),  # portal | pincode | location | title | org_chain
    Column("district", String(80)),
    Column("district_basis", String(20)),  # location | location_town | title | org_chain
    Column("rules_version", String(20)),
    Column("updated_at", String(40)),
)

# Readable tender titles (tender_titles.py): the LLM's rewrite of one official title, per prompt version. Keyed by a
# hash of the title, so a title is sent once; the check runs at export time on what is stored here.
tender_title_rewrites = Table(
    "tender_title_rewrites", metadata,
    Column("title_hash", String(64), primary_key=True),  # sha256 of the official title as stored (tenders.title)
    Column("prompt_version", String(20), primary_key=True),
    Column("model", String(60), nullable=False),
    Column("en", Text),
    Column("hi", Text),
    Column("created_at", String(40)),
    Column("input_tokens", Integer),  # the request's tokens, shared out over its titles
    Column("output_tokens", Integer),
    Column("batch_id", String(80)),  # the Message Batches id when it came from a batch
)

# names in the site's other languages (name_i18n.py, contract 2.36): one row per text, language and prompt version.
# kind: place (a place name), name (a project / line / corridor name), title (a tender title, translated from its
# readable English or Hindi form). origin: model (translated or transliterated by the LLM: checked at export, flagged
# so in the place tables), lgd (a district's local-language name from the Local Government Directory)
name_translations = Table(
    "name_translations", metadata,
    Column("kind", String(10), primary_key=True),
    Column("source_hash", String(64), primary_key=True),  # sha256 of the source text (place: of its letters, lower case, for lgd)
    Column("lang", String(5), primary_key=True),
    Column("prompt_version", String(20), primary_key=True),  # "lgd" for official names
    Column("source", Text),  # the English (or Hindi) text translated
    Column("text", Text),
    Column("origin", String(10), nullable=False),
    Column("ref", Text),  # where an official name comes from
    Column("model", String(60)),
    Column("input_tokens", Integer),  # the request's tokens, shared out over its texts and languages
    Column("output_tokens", Integer),
    Column("batch_id", String(80)),
    Column("created_at", String(40)),
)

# an independent second reading of each checked translation (name_i18n.judge): one row per (kind, source hash, language,
# translation hash, judge version); a model translation is exported only with ok = 1
name_judgements = Table(
    "name_judgements", metadata,
    Column("kind", String(10), primary_key=True),
    Column("source_hash", String(64), primary_key=True),
    Column("lang", String(5), primary_key=True),
    Column("text_hash", String(64), primary_key=True),  # sha256 of the translation judged
    Column("judge_version", String(20), primary_key=True),
    Column("ok", Integer, nullable=False),
    Column("why", Text),
    Column("model", String(60)),
    Column("input_tokens", Integer),
    Column("output_tokens", Integer),
    Column("batch_id", String(80)),
    Column("created_at", String(40)),
)

# Model reviews of tender titles (title_review.py): one row per title text, keyed by a hash of the title as
# title_mask's rules leave it. No name is stored: `masked` holds the reviewed text with each private person's name
# replaced by "[name withheld]", NULL when the review found none.
title_reviews = Table(
    "title_reviews", metadata,
    Column("raw_hash", String(64), primary_key=True),  # sha256 of the title text after title_mask's rules
    Column("masked", Text),  # the reviewed text (names -> the marker); NULL: no private name found
    Column("spans", Integer),  # names the review withheld
    Column("unsure", Integer),  # 1: the reviewer was not sure a withheld word is a private name (withheld anyway)
    Column("status", String(10), nullable=False),  # ok | rejected (the answer failed the check; asked again later)
    Column("attempts", Integer, nullable=False, default=1),
    Column("kind", String(10), nullable=False),  # review | result (the reviewed text itself, marked as reviewed)
    Column("reviewer", String(60), nullable=False),  # claude-code subagents | claude -p <model>
    Column("note", Text),  # why an answer was refused (a reason code, never the text)
    Column("prompt_version", String(20), nullable=False),
    Column("reviewed_at", String(40), nullable=False),
)

tender_project_links = Table(
    "tender_project_links", metadata,
    Column("id", String(300), primary_key=True),  # linker#project_id#tender_id
    Column("linker", String(40), nullable=False, index=True),  # nhai_upc | morth_pmis | metro | rail | ...
    Column("tender_id", String(80), nullable=False, index=True),
    Column("project_id", String(160), nullable=False, index=True),  # citizen project id, e.g. nhai-n-05032-01001-ts
    Column("registry_id", String(160)),  # e.g. nhai:N/05032/01001/TS (NULL for registries without one)
    Column("score", Float, nullable=False),
    Column("reasons", Text),  # JSON list
    Column("status", String(20), nullable=False),  # accepted | review | rejected
    Column("updated_at", String(40)),
)


# News (news_detect.py, news_ai.py, news_store.py): articles about the day's newsworthy events. A story is detected by
# rules from official facts (no model), researched, written and checked by headless Claude Code, drawn by code, and
# stays a draft until the owner approves it (`tracker news approve`); only approved stories are exported.
news_stories = Table(
    "news_stories", metadata,
    Column("id", String(16), primary_key=True),  # sha1 of `key`, 12 hex characters
    Column("key", Text, nullable=False, unique=True),  # the event's dedupe key ("award:<doc>:<item>", "tender:<id>" ...)
    Column("subject", String(200), index=True),  # what the story is about (a tender id, a project id): supersede scope
    Column("type", String(30), nullable=False),  # tender | tender_extended | lowest_bidder | award | cost_revised | ...
    Column("sector", String(10), nullable=False),  # road | metro | rail
    Column("states", Text),  # JSON list of state slugs
    Column("event_date", String(10)),  # the official date: YYYY-MM-DD or YYYY-MM
    Column("facts", Text, nullable=False),  # JSON: {"items": [{k, t, v}], "lines": [the facts as the writer reads them]}
    Column("panel", Text),  # JSON list of fact keys for the image
    Column("sources", Text, nullable=False),  # JSON list of {url, label, publisher, date} (official only)
    Column("projects", Text),  # JSON list of {kind, id, href, name}
    Column("tender", Text),  # JSON {id, href, title} or null
    Column("map", Text),  # JSON geometry for the image or null
    Column("status", String(12), nullable=False),  # draft | approved | rejected | superseded
    Column("status_at", String(40)),
    Column("status_note", Text),  # why rejected / superseded
    Column("slug", String(120)),  # set from the English headline when approved; never changes after
    Column("detector_version", String(20), nullable=False),
    Column("detected_at", String(40), nullable=False),
    Column("digest_date", String(10)),  # the owner's digest that listed it (each draft is listed once)
    Column("updated_at", String(40)),
)

# The background research of a story (news_ai.research: headless Claude Code with WebSearch + WebFetch only): the facts
# found, each with its link, date and tier, the sources that disagree, and what stayed open
news_research = Table(
    "news_research", metadata,
    Column("story_id", String(16), primary_key=True),
    Column("status", String(10), nullable=False),  # ok | failed
    Column("result", Text),  # JSON {facts: [...], conflicts: [...], open_questions: [...]}
    Column("error", Text),
    Column("model", String(40)),
    Column("prompt_hash", String(16), nullable=False),  # config/news/prompts/research.md as used
    Column("input_hash", String(16), nullable=False),  # the story's facts as sent
    Column("seconds", Float),
    Column("researched_at", String(40), nullable=False),
)

# Drafts of a story's article (news_ai.write / check): one row per language and attempt. English first; the other
# languages later. `status` ok = passed the mechanical check and the checker's reading; rejected = failed (sent back to
# the writer once); dropped = failed twice (logged, not shown)
news_articles = Table(
    "news_articles", metadata,
    Column("id", String(40), primary_key=True),  # <story id>:<lang>:<attempt>
    Column("story_id", String(16), nullable=False, index=True),
    Column("lang", String(4), nullable=False),
    Column("attempt", Integer, nullable=False),
    Column("article", Text),  # JSON {headline, dek, lede, sections, key_facts, timeline, picture, sources, size}
    Column("mech_check", Text),  # JSON list of problems the code found (numbers, dates, names)
    Column("check", Text),  # JSON {ok, problems} from the checker prompt
    Column("status", String(10), nullable=False),  # ok | rejected | dropped
    Column("model", String(40)),
    Column("prompt_hash", String(16), nullable=False),
    Column("written_at", String(40), nullable=False),
)

# Every headless `claude -p` call the news pipeline makes (news_ai.spend): the day's count against config/news.toml
# [budget] calls_per_day, so a hard story cannot use up the Claude plan
news_calls = Table(
    "news_calls", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("day", String(10), nullable=False, index=True),  # local date of the call (YYYY-MM-DD)
    Column("kind", String(12), nullable=False),  # research | write | edit | check
    Column("story_id", String(16), nullable=False),
    Column("at", String(40), nullable=False),
)

# Place-name lookups for estimated maps (news_geocode.py): every answer cached, so a name is asked once
geocode_cache = Table(
    "geocode_cache", metadata,
    Column("id", String(40), primary_key=True),  # sha1 of provider + query + area
    Column("provider", String(20), nullable=False),  # overpass | overpass_name
    Column("query", Text, nullable=False),
    Column("area", String(80)),  # the bounding box searched (s,w,n,e)
    Column("results", Text),  # JSON list of {name, lat, lon, kind, osm}
    Column("fetched_at", String(40), nullable=False),
)

# Metro corporations' press-release lists (sources/metro_press.py): title, date and address only (no text kept),
# read as story triggers that cite the release (news_detect.py); behind config/news.toml [press] enabled
news_press = Table(
    "news_press", metadata,
    Column("id", String(32), primary_key=True),  # sha256 of the release address, 32 hex characters
    Column("corp", String(20), nullable=False, index=True),  # config/metro_press.toml key (dmrc, bmrcl ...)
    Column("title", Text, nullable=False),
    Column("published", String(10)),  # YYYY-MM-DD as the list gives it; NULL when the list gives none
    Column("url", Text, nullable=False),  # the release (page or PDF) on the corporation's own site
    Column("list_url", Text),  # the list page it was read from
    Column("lang", String(4)),  # en | hi (the title's language)
    Column("first_seen_at", String(40), nullable=False),
    Column("last_seen_at", String(40), nullable=False),
)


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


def loads(s: str | None, default: Any = None) -> Any:
    if not s:
        return default
    return json.loads(s)


_engine: Engine | None = None


def backup_sqlite(url: str | None = None, label: str = "bak") -> str | None:
    """Copy the SQLite file to <db>.<label>-<timestamp> (consistent copy via the sqlite backup API).
    Returns the backup path, or None when the URL is not a file-backed SQLite database or the file is missing."""
    import sqlite3
    import time
    from pathlib import Path

    url = url or config.DB_URL
    if not url.startswith("sqlite:///"):
        return None
    path = Path(url[len("sqlite:///"):].split("?")[0])
    if not path.exists():
        return None
    target = f"{path}.{label}-{time.strftime('%Y%m%dT%H%M%S')}"
    src = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=120)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    return target


def _missing_tables(eng: Engine) -> list[str]:
    from sqlalchemy import inspect
    have = set(inspect(eng).get_table_names())
    return [t for t in metadata.tables if t not in have]


def migrate(eng: Engine, url: str | None = None) -> str | None:
    """Create missing tables. When an existing SQLite file is about to gain tables, it is backed up first.
    Returns the backup path when one was made."""
    backup = None
    missing = _missing_tables(eng)
    if missing:
        u = url or str(eng.url)
        if u.startswith("sqlite:///"):
            from sqlalchemy import inspect
            if inspect(eng).get_table_names():  # an existing database, not a fresh one
                backup = backup_sqlite(u, label="bak-premigrate")
        metadata.create_all(eng)
    return backup


SQLITE_BUSY_TIMEOUT = 60  # seconds a writer waits for another process's lock (several crawls share one SQLite file)


def _connect_args(url: str) -> dict:
    return {"timeout": SQLITE_BUSY_TIMEOUT} if url.startswith("sqlite") else {}


def get_engine(url: str | None = None) -> Engine:
    global _engine
    if url is not None:
        eng = create_engine(url, future=True, connect_args=_connect_args(url))
        metadata.create_all(eng)
        return eng
    if _engine is None:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        _engine = create_engine(config.DB_URL, future=True, connect_args=_connect_args(config.DB_URL))
        migrate(_engine, config.DB_URL)
        try:  # title_mask.mask applies the stored model reviews of tender titles (title_review.py)
            from . import title_review
            with _engine.connect() as conn:
                title_review.install(conn)
        except Exception:  # noqa: BLE001 - without them the rules alone mask
            pass
    return _engine


def upsert(conn: Connection, table: Table, rows: dict | Iterable[dict], keys: list[str],
           update: list[str] | None = None) -> None:
    """INSERT ... ON CONFLICT (keys) DO UPDATE SET update-cols (or DO NOTHING)."""
    if isinstance(rows, dict):
        rows = [rows]
    rows = list(rows)
    if not rows:
        return
    dialect = conn.engine.dialect.name
    if dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as dialect_insert
    elif dialect in ("postgresql", "postgres"):
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    else:  # pragma: no cover
        raise RuntimeError(f"unsupported dialect {dialect}")
    for row in rows:
        stmt = dialect_insert(table).values(**row)
        if update:
            stmt = stmt.on_conflict_do_update(
                index_elements=keys, set_={c: stmt.excluded[c] for c in update if c in row}
            )
        else:
            stmt = stmt.on_conflict_do_nothing(index_elements=keys)
        conn.execute(stmt)


def insert_if_absent(conn: Connection, table: Table, row: dict, key: str) -> bool:
    """Insert a row unless its primary key exists. Returns True when inserted."""
    exists = conn.execute(select(table.c[key]).where(table.c[key] == row[key])).first()
    if exists:
        return False
    conn.execute(table.insert().values(**row))
    return True


def set_source_status(conn: Connection, source: str, status: str, detail: str) -> None:
    upsert(conn, source_status, {"source": source, "status": status, "detail": detail,
                                 "checked_at": now_iso()}, ["source"], ["status", "detail", "checked_at"])
