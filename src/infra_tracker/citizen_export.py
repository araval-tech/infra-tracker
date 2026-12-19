"""Citizen site data (contract v2) -> app/public/data/. Contract: app/public/data/DATA_CONTRACT.md.

    uv run tracker citizen-export                  # -> app/public/data
    uv run python -m infra_tracker.citizen_export --check app/public/data

Files:
    index.json              freshness, national counts, late / data-quality totals, states, constituencies, districts
    projects.min.json       one compact row per project (search, lists, map legend)
    projects/<id>.json      one card per project: plain-language fields, change history, events, raw fields, and for
                            projects linked to a tracker project, the full timeline (tenders, extensions, costs)
    strings.en.json         every citizen-facing string, keyed (the cards carry {key, params, args?, text})
    strings.<lang>.json     the same keys in every other locale file present (hi, bn, mr, te, ta, gu; 2.19)
    geo/nhai.geojson, geo/morth.geojson, geo/nhidcl.geojson   simplified routes (national scale), < 5 MB each
    geo/states.geojson      state / UT boundaries (simplified)
    geo/places.geojson      cities and towns for map labels (GeoNames, CC BY 4.0; only once `tracker places-fetch`
                            has stored the originals in data/originals/geonames/)
    geo/routes.pmtiles      vector tiles of the same layers at detail scale (only when tippecanoe is available)

Read-only: the DB is copied into memory first (export.snapshot_engine). Writes are atomic per file (temp + rename)
and project cards that no longer exist are removed.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select

from . import config, db, export, geo, names, nh, places, plain, registry, stretch_groups

CONTRACT_VERSION = "2.46"  # 2.46: the Railway Board's Pink Book 2024-25 (Works, Machinery & Rolling Stock Programme; the owner's decision of 19-Dec-2026, credited on every page that shows it; sources/pinkbook.py): pinkbook/index.json (edition, credit, the zones' PDFs, totals, counts and money by zone and plan head) and pinkbook/works.json (every itemised work: zone, item, plan head, stage, title, km, sanctioned / spent / outlay in crore exact to the thousand, page, the rail page it is linked to), index.files.pinkbook; rail cards gain pink_book (the linked work's figures, funding lines, PDF and page) and, from it, a cost-lineage row and a sources entry with source rail_pinkbook. 2.45: tender rows from three more agencies' own lists (cmrl_web, hridc_web, brpnnl_web); an agency list's tender detail (source "site") lists its documents as links on the publisher's site (docs [{name, url, kb}], docs_public), and money.value (value_basis approx_cost), money.emd and terms.period_days may come from the NIT it links, read once per document; extensions also from the agency's page against the portal's frozen copy (state_tender_pages.py); tender rows read from FreeTender's open data (CC BY 4.0, the owner's decision of 17-Dec-2026; sources/freetender.py): portal freetender, row / most_extended / history `aggregator` (licence, notice page, the portal it was read from, last read day, not checked against the portal), detail source "aggregator", history outcome closing_passed, totals via_aggregator(_live), index aggregators, portals[] status "aggregator". 2.44: a drawn picture per highway package, highway corridor and rail project (route_pictures.py, the metro pictures' style v2 over the national OpenStreetMap context, picture_context.py): projects/<id>.webp, projects/corridor-<slug>.webp and rail/projects/<id>.webp (lossy WebP, quality 85; published apart from the daily data bundle, as site-pictures-<sha12>.tar), named on the card as picture {path, w, h, basis (nhai | approximate | osm_rail | straight)}; a rail line is drawn along the railway as OpenStreetMap maps it between the stations its name gives (rail_route.py) where that route is believable, else as the registry's straight line. 2.43: news picture kind line_map (news "2.2": the style-v2 map of a metro story's drawn lines, a PNG, in place of the older map / estimated_map; corridor_style2.story_picture). 2.42: links inside the news articles (news "2.1": news/s/<slug>.json links, news/index.json by_builder; news_links.py). 2.41: the maps' style v2: metro/context/<line>.json gains the street map's layers (within ~150 KB gzipped), drawn corridors gain stations and context, metro.route.corridor.pictures names metro/pictures/<line>-<package>.png (corridor_style2.py). 2.40: metro lines mapped station by station (corridor_mapped.py): metro.route.corridor gains track, stations, marks, packages and context (metro/context/<line>.json, the streets and locality names around the line). 2.39: news/ (the news articles the owner approved, contract "news 2.0", news_export.py) and metro routes drawn from data/corridors/ (route "corridor", metro.route.corridor; corridor_lines.py). 2.38 (issue #65): a tender is live only while its closing date has not passed on the run date (no closing date: published in the last 90 days), whatever its source last gave (tender_status.py); every live count follows; project tender history outcome bids_closed (an award, lowest bid or re-tender still comes first), closed = delisted before its closing date. 2.37: title_plain bn mr te ta gu (and hi where tender_titles.py made no checked Hindi title) on by default: tender titles and the names and places the API run left in English translated and judged by headless Claude Code (i18n_cc.py; no API call), only those that pass their check and a verdict that counts; the daily export translates and judges new texts the same way (capped). 2.36: names in the site's other languages (name_i18n.py): i18n/names.<lang>.json {places, names} and i18n/places.<lang>.json (rows name, local, origin strings | lgd | model, ref, kind, state) for hi bn mr te ta gu, index.files.i18n (paths, langs, coverage), geo/places.geojson names for every language, title_plain may gain bn mr te ta gu (and hi where the Hindi rewrite was refused; not exported unless I18N_TITLES=1): only translations that pass their check (numbers, road numbers, codes and names kept, the language's script) and an independent second reading (name_i18n.judge) are exported. 2.35: index.official.nh_under_construction {total, by_state, source} (Parliament's state-wise count of national highway works under construction, official_totals.py); tenders totals / states / districts gain extended_live, states and state files own_portal_not_read {portal, url, why} (config/portals.toml state_portal_not_read); builders items share / cr_own and value jv_n / jv_cr (a joint venture's value counts for a partner only at a published share, config/builders.toml jv_share); corridor cards official_length {km, status, note, listed_as, source, url} (MoRTH's listed length of the whole road; config/corridors.toml access_controlled, none for an entry with name_patterns or part_of_listed); agencies gain MoRTH (records with a published status, sourced_only). Changed in 2.35: a tender on an agency's own site past its closing day when the page was last read is closed; a portal not ok (blocked included) with its last good read STALE_AFTER old is down; the index outage.reason is voted one per down portal; builders value.cr is the builder's own value; a corridor of O&M contracts only has no works rollup (corridor.rollup.om_only); agency buckets: rail survey planned, dropped unknown; in an expressway corridor a "Widening" package reads new only by NHAI's Green Field type, its own name or a [[new_alignment]] entry (map_category.keeps_widening); "N laning of <an existing> Expressway" is what.upgrade. The contract document is docs/data-contract.md, copied to the export as DATA_CONTRACT.md. 2.34: tender rows (tenders/ state and district files, most_extended, project cards' tender history) and tender detail files gain title_plain {en?, hi?}: a readable title per language beside the official `title`, which keeps the official wording with private people's names withheld under today's title_mask rules, the same names in `title` and every `title_plain` language (tender_titles.withhold; the export check fails on different counts of the marker) (tender_titles.py: LLM rewrite checked against the official title, English rewrites of titles written in Hindi not shown, else the rule-based cleanup; absent when the official title is shown as it is). 2.33: metro open_tier (official | news | osm) on cards and rows, city open_km_approx counts km measured on the map or stated only by news; metro cost scope "part" (an extension's cost); the metro cost line leads with the latest figure and plain.cost.revision, when the figure changed, holds the first one (key metro.cost.first, first: true); facts.progress_part and lines.min rows progress_part name the part a work-done figure covers (metro.when.progress_part); line cards list no target change made by source precedence (an official date in place of a news one; history text metro.hist.target_source) nor a news-only move while an official date leads; raw status_since; metro section-opened events are sourced openings (extra opening, section, km). Metro open length: a fully open line's open_km is its whole length (else a sourced open length, else its OpenStreetMap route measured); metro cards facts.open_basis and lines.min rows open_basis (length | sections | figure | osm); index cities[] gain open_km_approx (the part measured on OpenStreetMap) and open_unknown (running lines with no length or open figure) (sources/metro_registry.open_length). 2.32: rail/index.json merged {old id: kept id} (one page per work, rail_registry.merge_duplicates; app/scripts/postbuild.mjs redirects the old addresses); rail statuses survey (listed among surveys taken up) and dropped (not taken forward); rail target basis "original" reads "MoSPI's original date". 2.31: rail and metro cards carry facts from MoSPI's Flash Report: rail sources / events / cost lineage with source "mospi_flash" (target basis "original" / "report"), metro sources with source "mospi", metro.projects[] gain targets_from_report (the phase's target is the report's: no other source gives one) (sources/mospi_transit.py). 2.30: highway rows and cards gain nh_from_report [{nh, source, label, url, as_on}] (the NH number MoSPI's Flash Report gives a record that publishes none; plain.where.nh_note says so; sources/mospi_flash.apply_nh_overlay). 2.29: tenders/index.json, its states[] and the state / district files gain last_read (the day their tenders were last really read) and outage (the portals are down: reason, how many tenders), portals[] gain last_read and outage, portal status "maintenance" (tender_export.portals_out / reading). 2.28: metro packages from stock-exchange filings and The Metro Rail Guy's contract tables beside the official ones: source.tier official / filing / specialist, source.quote, also (the other sources that state the same package), packages.json by_tier (sources/metro_package_sources.py; config/metro_packages.toml). 2.27: rail cards: facts.budget_fy (the Railway Budget a project entered), source facts budget_fy and progress_pct, who line rail.who.budget_fy, event rail_reported_survey. 2.25: package_roster on every corridor card NHAI's or NHIDCL's lists cover (list_rosters.py), `listed` gains under_implementation / completed_list, `why` gains overlaps. 2.24: package_roster totals carry also / parts / table / not_in / unexplained and packages agreement / started / parts / listed completed + listed_by (the builder's word); source kinds audit, appraisal, exchange_filing, rating. 2.23: package_roster on the cards of six roads and their sections: every contract package published sources list, with the record it is or no status data (package_roster.py; config/package_rosters.toml). 2.22: tenders/d/<id>.json, one curated detail file per listed tender (tender_detail.py); the per-project files as served leave out the day's stamps (app/scripts/stable-cards.mjs); stretch groups: wc / grp / lead on the highway min rows, work_class / stretch on the highway cards, work_class on corridor package entries (stretch_groups.py). 2.21: agencies/index.json + builders/index.json, the agency and builder pages (agencies_export.py, builders_export.py; config/agencies.toml, config/builders.toml). 2.20: nh/index.json, every NH number in MoRTH's lists (route, length, states) with the live tenders that name it (nh_export.py). 2.19: structured params for translation: plain fields gain args {param: spec} (dates, durations, lists, nested messages) and count (plural keys), a sibling <name>_i18n beside every other exported string made from the strings file, keyed strings for English that code used to build, strings.<lang>.json for every locale (plain.py Msg / render / annotate). 2.18: tender titles with private names withheld; change-feed tier official / reported (headlines official only); land / clearance steps; tender-derived state-highway and city-road works, curated entries, list-page fields on sh / cr rows. 2.17: no names of individuals (contractor fields withheld, names.py); change-feed tier / headline. 2.16: "where it stands" on roads: milestones (mode road) on highway, state-expressway, state-highway and city-road cards and on corridor cards (a roll-up over the packages), ms on their min rows, index.milestones.road (road_milestones.py); 2.15: state highways + city roads, data only: sh/ cr/ state-city/ geo/state_highways.geojson geo/city_roads.geojson, index.files.state_city_roads (sources/sh_export.py); 2.14: milestones ("where it stands") on rail and metro cards, ms on their min rows, rail statuses announced / dpr, HSR corridors (milestones.py, sources/rail_milestones.py, sources/metro_milestones.py, sources/rail_hsr.py); 2.13: metro contract packages: metro/packages.json, metro.packages on line cards, lines / package on award rows, target_passed (sources/metro_packages.py); 2.12: project cards' tenders = the tender history: past tenders too, NHAI MIS contracts and curated awards of the stretch, work / km / award / outcome, oldest first (tender_history.py); 2.11: nh_numbers / nh_from_name beside the published nh (nh.py); 2.10: changes/recent.json + feeds/ (RSS) for Follow (changes_export.py); 2.9: sourced events gain bid_l1, curated extra {claim, contractor, period_months}, promoted, attached_from (enrich_extract.py / enrich_export.py); 2.8: state-built expressways (UPEIDA, HSIIDC, MSRDC …) merged into the highway rows / cards, sx/ + geo/state_expressways.geojson (sources/state_expressway_export.py); 2.7: map filter flags (map_category.py): expressway / x on highway rows and features, cat on rail and metro; 2.2: tenders/ (tender_export.py); 2.3: rail/ + geo/rail.geojson (sources/rail_export.py); 2.4: metro/ + geo/metro*.geojson (sources/metro_export.py); 2.5: rail/ first exported, with sanction_fy, cost_spread, attribution lists; 2.6: corridors + enriched cards (enrich_export.py)
IST = ZoneInfo("Asia/Kolkata")
GEO_MAX_BYTES = 5_000_000
TIPPECANOE_IMAGE = os.environ.get("TRACKER_TIPPECANOE_IMAGE", "infra-tracker/tippecanoe:2.79.0")
AGENCY_ORDER = ("NHAI", "MoRTH", "NHIDCL")
STATE_LAYER = "tbl_india_state_boundary"
PC_LAYER = "Adv_India_Parliament_Info"
# timeline parts a linked project's card carries (the analyst-only parts stay in web/)
LINKED_KEYS = ("project", "current_stage", "completion", "slip_signals", "stages", "events", "extension_summaries",
               "tenders", "costs", "cost_summary", "cost_lineage", "counts", "last_event_at")


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _slug(s: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def _r(v, n=2):
    return None if v is None else round(v, n)


# ---------------------------------------------------------------------------
# rows
# ---------------------------------------------------------------------------

def _nh_fields(r: dict) -> dict:
    """The NH numbers normalised (nh.py), beside the source field `nh` (kept as published): `nh_numbers` from the
    field, `nh_from_name` [{nh, old}] the old numbers the field gives and the numbers the project's name gives that
    the field lacks ("old": the name or field says old, or the field gives another number), and `nh_from_report`
    [{nh, source, label, url, as_on}] the number MoSPI's Flash Report gives a record that publishes none
    (sources/mospi_flash.apply_nh_overlay)."""
    i = nh.info(r.get("nh"), r.get("name"), r.get("nh_old"))
    out = {"nh_numbers": i["numbers"], "nh_from_name": i["from_name"]}
    if r.get("nh_report") and not i["numbers"] and not i["from_name"]:
        s = r.get("nh_source") or {}
        out["nh_from_report"] = [{"nh": n, "source": s.get("source"), "label": s.get("label"), "url": s.get("url"),
                                  "as_on": s.get("as_on")} for n in r["nh_report"]]
    return out


def _stretch_min(r: dict, sg: dict | None) -> dict:
    """2.22: `wc` (stretch_groups work class) on every highway row; `grp` (the group's lead id) and `lead` on a record
    in a group of two or more records on the same stretch."""
    out = {"wc": sg["wc"] if sg else stretch_groups.work_class(r)}
    if sg and sg.get("grp"):
        out.update({"grp": sg["grp"], "lead": bool(sg.get("lead"))})
    return out


def min_row(r: dict, card: dict, sg: dict | None = None) -> dict:
    st = card["status"]
    return {
        "id": r["public_id"], "agency": r["agency"], "name": r.get("name"),
        "status": st["key"], "late_by_days": st["late_by_days"] if st["late"] else (0 if st["late"] is False else None),
        "state": (r.get("states") or [None])[0], "states": r.get("states") or [],
        "districts": r.get("districts") or [], "constituencies": card["where"]["constituencies"],
        "nh": r.get("nh"), **_nh_fields(r), "length_km": _r(r.get("length_km"), 3), "cost_cr": _r(r.get("cost_cr")),
        "progress_pct": _r(r.get("physical_pct")), "scheduled_completion": r.get("scheduled_completion_date"),
        "lon": r.get("centroid_lon"), "lat": r.get("centroid_lat"), "bbox": r.get("bbox"),
        "dq": card["data_quality"]["flagged"], "route": bool(r.get("geometry")),
        "linked": bool(r.get("linked_project_id")), **_stretch_min(r, sg),
    }


def _event_out(e: dict) -> dict:
    data = db.loads(e.get("data"), {}) if isinstance(e.get("data"), str) else (e.get("data") or {})
    return {"id": e["id"], "stage": export.STAGE_ALIAS.get(e["stage"], e["stage"]), "event_type": e["event_type"],
            "date": e.get("event_date"), "date_kind": e["date_kind"], "title": e["title"], "source": e["source"],
            "source_url": e.get("source_url"),
            "extra": {k: data[k] for k in ("field", "old", "new", "delta_days", "delta_inr", "pct", "old_status",
                                           "new_status", "observed_on") if k in data}}


_RAW_HIDE = {"drone_video_name", "nsv_availability", "alignment_id", "id"}  # internal / not meaningful to readers


def _card_source(r: dict, src_layer: dict) -> dict:
    """Where the record itself comes from: the NHAI Data Lake layer, or (registry.REGISTER_LAYERS: a project only
    NHIDCL's monthly status register or MoSPI's monthly Flash Report lists) that report."""
    src = registry.REGISTER_LAYERS.get(r.get("layer"))
    if src:
        a = r.get("attrs") or {}
        return {"key": src, "label": plain.t(f"source.{src}"), "url": a.get("report_url"),
                "layer": r.get("layer"), "snapshot_date": a.get("report_as_on") or a.get("report_month")
                or r.get("last_seen"), "first_seen": r.get("first_seen"), "last_seen": r.get("last_seen"),
                "record_updated": r.get("source_updated_at"), "raw_note": plain.t(f"source.{src}.copy")}
    return {"key": registry.SOURCE, "label": plain.t("source.nhai_dl"), "url": registry.DASHBOARD_URL,
            "layer": r.get("layer"), "snapshot_date": src_layer.get("snapshot_date") or r.get("last_seen"),
            "first_seen": r.get("first_seen"), "last_seen": r.get("last_seen"),
            "record_updated": r.get("source_updated_at"), "raw_note": plain.t("source.nhai_dl.copy")}


def project_card(r: dict, card: dict, hist: list[dict], events: list[dict], snap_meta: dict, today: date,
                 linked: dict | None, sg: dict | None = None) -> dict:
    agency = r["agency"]
    src_layer = snap_meta.get(r.get("layer"), {})
    plain_fields = {k: card[k] for k in ("what", "where", "who", "cost", "when")}
    for cmp in ((linked or {}).get("cost_comparisons") or {}).get("registry") or []:
        if cmp.get("registry_id") == r["id"] and cmp.get("mode_changed"):
            mc = cmp["mode_changed"]
            plain_fields["who"] = {**plain_fields["who"], "mode_note": plain.item(
                "cmp.mode_changed", registry_source=plain.t("source.nhai_dl"), from_mode=mc["from"], to_mode=mc["to"])}
    return {
        "contract_version": CONTRACT_VERSION,
        "id": r["public_id"], "registry_id": r["id"], "agency": agency,
        "agency_label": plain.t(f"agency.{agency.lower()}"), "agency_long": plain.t(f"agency.{agency.lower()}.long"),
        "native_id": r["native_id"], "name": r.get("name"), "package_name": r.get("package_name"),
        "description": r.get("description"),
        "status": card["status"], "data_quality": card["data_quality"],
        # 2.22: the kind of work, and the other records of the same stretch (stretch_groups.py; absent when alone)
        "work_class": sg["wc"] if sg else stretch_groups.work_class(r),
        **({"stretch": sg["stretch"]} if sg and sg.get("stretch") else {}),
        "plain": plain_fields,
        "facts": {"length_km": r.get("length_km"), "lanes": r.get("lanes"), "lanes_raw": r.get("lanes_raw"),
                  "nh": r.get("nh"), "nh_old": r.get("nh_old"), **_nh_fields(r), "scheme": r.get("scheme"),
                  "phase": r.get("phase"),
                  "field_type": r.get("field_type"), "project_type": r.get("project_type"), "piu": r.get("piu"),
                  "ro": r.get("ro"), "mode_raw": r.get("mode_raw"), "status_raw": r.get("status_raw"),
                  "status_codes": r.get("status_codes") or None, "corridor": r.get("corridor"),
                  "contractor": r.get("contractor"), "contractor_withheld": bool(r.get("contractor_withheld"))},
        "history": hist,
        "events": sorted((_event_out(e) for e in events), key=lambda e: (e["date"] or "9999", e["id"])),
        "geometry": json.loads(r["geometry"]) if r.get("geometry") else None,
        "centroid": [r["centroid_lon"], r["centroid_lat"]] if r.get("centroid_lon") is not None else None,
        "bbox": r.get("bbox"),
        "raw": {k: v for k, v in (r.get("attrs") or {}).items() if k not in _RAW_HIDE},
        "source": _card_source(r, src_layer),
        # NHIDCL records: status / dates / progress / cost from NHIDCL's monthly status report (sources/nhidcl_status)
        **({"status_source": {**r["status_source"],
                              "label": plain.t(f"source.{r['status_source'].get('source') or 'nhidcl_status'}")}}
           if r.get("status_source") else {}),
        "linked_project": linked,
    }


def _linked_projects(eng, db_path: Path | None, today: date, slugs: set[str]) -> dict[str, dict]:
    """Full timeline data of tracker projects that registry rows are linked to (public mode, citizen subset)."""
    if not slugs:
        return {}
    from .timeline import build_timeline
    bundle = export.public_bundle(export.build(db_path, today=today))
    out = {}
    for slug in slugs:
        pj = bundle["projects"].get(slug)
        if pj is None:
            continue
        sub = {k: pj.get(k) for k in LINKED_KEYS}
        try:
            backend = build_timeline(eng, slug)["cost_summary"]
            sub["cost_comparisons"] = {"registry": backend.get("registry_comparisons") or [],
                                       "latest_vs_sanctioned": backend.get("latest_vs_sanctioned"),
                                       "notes": backend.get("warnings") or []}
        except Exception as exc:  # noqa: BLE001
            sub["cost_comparisons"] = {"registry": [], "error": f"{type(exc).__name__}"}
        sub["slug"] = slug
        out[slug] = sub
    return out


# ---------------------------------------------------------------------------
# stretch groups (2.22, stretch_groups.py)
# ---------------------------------------------------------------------------

def stretch_fields(rows: list[dict], cards: dict[str, dict]) -> dict[str, dict]:
    """{registry id: {"wc", and for a record in a group of two or more: "grp" (the lead's id), "lead", "stretch" (the
    card block)}} for the highway rows: stretch_groups over the rows with their card status."""
    recs = [{**r, "status": cards[r["id"]]["status"]["key"]} for r in rows]
    cls = {r["public_id"]: stretch_groups.work_class(r) for r in recs}
    groups = stretch_groups.build_groups(recs, current=stretch_groups.load_current_numbers(), classes=cls)
    member = stretch_groups.by_record(groups)
    info = {r["public_id"]: {"name": r.get("name"), "work_class": cls[r["public_id"]], "status": r["status"],
                             "year": stretch_groups.year_of(r), "agency": r["agency"]} for r in recs}
    out = {}
    for r in recs:
        pid = r["public_id"]
        d = {"wc": cls[pid]}
        g = member.get(pid)
        if g:
            d.update({"grp": g["id"], "lead": pid == g["lead"], "stretch": stretch_groups.stretch_block(pid, g, info)})
        out[r["id"]] = d
    return out


def stretch_stats(sg: dict[str, dict]) -> dict:
    grp = Counter(d["grp"] for d in sg.values() if d.get("grp"))
    return {"groups": len(grp), "records_in_groups": sum(grp.values()),
            "sizes": dict(sorted(Counter(grp.values()).items())),
            "by_work_class": dict(Counter(d["wc"] for d in sg.values()))}


def stamp_work_class(files: dict) -> int:
    """`wc` / `work_class` on the highway rows and cards added after build() (state expressways: every one is
    construction, 2.22; they are not grouped), and `work_class` on the package entries of corridor cards. Returns how
    many rows were stamped."""
    mn = files.get("projects.min.json") or {}
    n = 0
    for row in mn.get("rows") or []:
        if "wc" not in row:
            row["wc"] = "construction"
            n += 1
        card = files.get(f"projects/{row['id']}.json")
        if isinstance(card, dict) and "work_class" not in card:
            card["work_class"] = row["wc"]
    wc = {row["id"]: row["wc"] for row in mn.get("rows") or []}
    for rel, card in files.items():
        if rel.startswith("projects/corridor-") and isinstance(card, dict):
            for p in card.get("packages") or []:
                p["work_class"] = wc.get(p.get("id"))
    return n


# ---------------------------------------------------------------------------
# geometry files
# ---------------------------------------------------------------------------

def _feature(r: dict, st: str, late, geom: dict) -> dict:
    return {"type": "Feature", "properties": {"id": r["public_id"], "name": r.get("name"), "status": st,
                                              "late": 1 if late else 0 if late is False else None,
                                              "agency": r["agency"]}, "geometry": geom}


def agency_geojson(rows: list[dict], cards: dict[str, dict], tolerance: float = geo.NATIONAL_TOLERANCE,
                   decimals: int = geo.NATIONAL_DECIMALS) -> dict:
    feats = []
    for r in rows:
        if not r.get("geometry"):
            continue
        g = geo.simplify_lines(json.loads(r["geometry"]), tolerance, decimals)
        if g is None:
            continue
        st = cards[r["id"]]["status"]
        feats.append(_feature(r, st["key"], st["late"], g))
    return {"type": "FeatureCollection", "features": feats}


def states_geojson(payload: dict | None, tolerance: float = geo.BOUNDARY_TOLERANCE,
                   decimals: int = geo.BOUNDARY_DECIMALS) -> dict:
    from .sources.nhai_datalake import state_name
    feats = []
    for f in (payload or {}).get("features", []):
        props = f.get("properties") or {}
        g = geo.simplify_polygons(f.get("geometry"), tolerance, decimals)
        if g is None:
            continue
        name = state_name(props)
        feats.append({"type": "Feature", "properties": {"name": name, "slug": _slug(name),
                                                        "type": props.get("type")}, "geometry": g})
    feats.sort(key=lambda f: f["properties"]["name"] or "")
    return {"type": "FeatureCollection", "features": feats}


def _dump_geo(obj: dict) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


ROUTE_STEPS = ((geo.NATIONAL_TOLERANCE, geo.NATIONAL_DECIMALS), (2e-3, 4), (4e-3, 3), (8e-3, 3))
BOUNDARY_STEPS = ((geo.BOUNDARY_TOLERANCE, geo.BOUNDARY_DECIMALS), (4e-3, 3), (8e-3, 2))


def fit_geojson(build_fn, budget: int = GEO_MAX_BYTES, steps=ROUTE_STEPS) -> tuple[bytes, dict]:
    """Serialise, coarsening tolerance until under the size budget. Returns (bytes, {tolerance, decimals})."""
    for tol, dec in steps:
        data = _dump_geo(build_fn(tol, dec))
        if len(data) <= budget:
            return data, {"tolerance_deg": tol, "decimals": dec}
    return data, {"tolerance_deg": steps[-1][0], "decimals": steps[-1][1], "over_budget": True}


def tippecanoe_available() -> bool:
    if shutil.which("tippecanoe"):
        return True
    if not shutil.which("docker"):
        return False
    try:
        r = subprocess.run(["docker", "image", "inspect", TIPPECANOE_IMAGE], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def build_pmtiles(layers: dict[str, dict], out_path: Path) -> dict:
    """routes.pmtiles from detail-scale GeoJSON layers ({layer name: FeatureCollection}) with tippecanoe (local
    binary, else the local docker image; the container gets no network)."""
    work = Path(tempfile.mkdtemp(prefix="pmtiles-", dir=config.DATA_DIR))
    try:
        args = []
        for name, fc in layers.items():
            (work / f"{name}.geojson").write_bytes(_dump_geo(fc))
            args += ["-L", f"{name}:/work/{name}.geojson"] if not shutil.which("tippecanoe") else \
                ["-L", f"{name}:{work / (name + '.geojson')}"]
        opts = ["-zg", "-Z2", "--drop-densest-as-needed", "--extend-zooms-if-still-dropping", "--force", "-q",
                "-n", "infra-tracker routes", "-A", "NHAI Data Lake (datalakeg.nhai.gov.in)"]
        if shutil.which("tippecanoe"):
            cmd = ["tippecanoe", "-o", str(work / "routes.pmtiles"), *opts, *args]
        else:
            cmd = ["docker", "run", "--rm", "--network", "none", "--user", f"{os.getuid()}:{os.getgid()}",
                   "-v", f"{work}:/work", TIPPECANOE_IMAGE, "tippecanoe", "-o", "/work/routes.pmtiles", *opts, *args]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if r.returncode != 0 or not (work / "routes.pmtiles").exists():
            return {"ok": False, "error": (r.stderr or r.stdout or "")[-500:]}
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_path.with_suffix(".pmtiles.tmp")
        shutil.copyfile(work / "routes.pmtiles", tmp)
        os.replace(tmp, out_path)
        return {"ok": True, "bytes": out_path.stat().st_size, "layers": list(layers)}
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------------------
# index
# ---------------------------------------------------------------------------

def _freshness(conn) -> dict:
    snaps = conn.execute(select(db.registry_snapshots).where(db.registry_snapshots.c.status != "error")
                         .order_by(db.registry_snapshots.c.fetched_at)).fetchall()
    layers: dict[str, dict] = {}
    for s in snaps:
        layers[s.layer] = {"snapshot_date": s.snapshot_date, "fetched_at": s.fetched_at, "features": s.features,
                           "changed": s.status == "ok"}
    dates = sorted({s.snapshot_date for s in snaps})
    errors = conn.execute(select(db.registry_snapshots.c.layer, db.registry_snapshots.c.fetched_at)
                          .where(db.registry_snapshots.c.status == "error")
                          .order_by(db.registry_snapshots.c.fetched_at.desc()).limit(10)).fetchall()
    attrs = layers.get("adv_upc_wise_alignments_wfs_layers", {})
    if not attrs:  # no snapshot rows (e.g. rows ingested offline): the newest date a record was seen
        from sqlalchemy import func
        seen = conn.execute(select(func.max(db.registry_projects.c.last_seen)).where(
            db.registry_projects.c.agency == "NHAI")).scalar()
        attrs = {"snapshot_date": seen} if seen else {}
    return {"last_snapshot_date": attrs.get("snapshot_date") or (dates[-1] if dates else None),
            "last_snapshot_at": attrs.get("fetched_at"), "first_snapshot_date": dates[0] if dates else None,
            "snapshot_days": len(dates), "layers": layers,
            "recent_errors": [{"layer": e.layer, "at": e.fetched_at} for e in errors],
            "text": plain.t("freshness.snapshot", date=plain.fmt_date(attrs.get("snapshot_date"))) if attrs else None}


def build_index(rows: list[dict], cards: dict[str, dict], pc_states: dict[str, str], freshness: dict, today: date,
                featured: list[str], files: dict) -> dict:
    by_agency = Counter(r["agency"] for r in rows)
    by_status = Counter(cards[r["id"]]["status"]["key"] for r in rows)
    by_agency_status: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        by_agency_status[r["agency"]][cards[r["id"]]["status"]["key"]] += 1
    late_days = [cards[r["id"]]["status"]["late_by_days"] for r in rows if cards[r["id"]]["status"]["late"]]
    uc = [r for r in rows if cards[r["id"]]["status"]["key"] == "under_construction"]
    flags = Counter(f["flag"] for r in rows for f in cards[r["id"]]["data_quality"]["flags"])
    flagged = sum(1 for r in rows if cards[r["id"]]["data_quality"]["flagged"])

    # states
    st_acc: dict[str, dict] = {}
    for r in rows:
        c = cards[r["id"]]
        for s in r.get("states") or []:
            a = st_acc.setdefault(s, {"name": s, "slug": _slug(s), "projects": 0, "by_status": Counter(), "late": 0,
                                      "by_agency": Counter(), "cost_cr": 0.0})
            a["projects"] += 1
            a["by_status"][c["status"]["key"]] += 1
            a["by_agency"][r["agency"]] += 1
            a["late"] += bool(c["status"]["late"])
            if len(r.get("states") or []) == 1:  # multi-state projects' cost cannot be split by state
                a["cost_cr"] += r.get("cost_cr") or 0
    states = [{**a, "by_status": dict(a["by_status"]), "by_agency": dict(a["by_agency"]),
               "cost_cr": round(a["cost_cr"], 2)} for a in sorted(st_acc.values(), key=lambda a: a["name"])]

    # districts: a district's state comes from single-state projects; multi-state projects reuse that mapping
    dist_state: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        if len(r.get("states") or []) == 1:
            for d in r.get("districts") or []:
                dist_state[plain.name_key(d)][r["states"][0]] += 1
    d_acc: dict[tuple, dict] = {}
    for r in rows:
        sts = r.get("states") or []
        for d in r.get("districts") or []:
            if len(sts) == 1:
                st = sts[0]
            else:
                cands = [s for s in dist_state.get(plain.name_key(d), {}) if s in sts] or list(dist_state.get(plain.name_key(d), {}))
                st = cands[0] if len(cands) == 1 else None
            k = (plain.name_key(d), st)
            a = d_acc.setdefault(k, {"name": d, "state": st, "slug": _slug(f"{d} {st or ''}"), "projects": 0, "late": 0})
            a["projects"] += 1
            a["late"] += bool(cards[r["id"]]["status"]["late"])
    districts = sorted(d_acc.values(), key=lambda a: (a["name"], a["state"] or ""))

    # constituencies (state from NHAI's constituency list, else from a single-state project)
    pc_acc: dict[str, dict] = {}
    for r in rows:
        sts = r.get("states") or []
        for name in cards[r["id"]]["where"]["constituencies"]:
            k = plain.name_key(name)
            a = pc_acc.setdefault(k, {"name": name, "key": k, "slug": _slug(name), "state": pc_states.get(k),
                                      "projects": 0, "late": 0, "_states": Counter()})
            a["projects"] += 1
            a["late"] += bool(cards[r["id"]]["status"]["late"])
            if len(sts) == 1:
                a["_states"][sts[0]] += 1
    constituencies = []
    for a in sorted(pc_acc.values(), key=lambda a: a["name"]):
        if a["state"] is None and a["_states"]:
            a["state"] = a["_states"].most_common(1)[0][0]
        a.pop("_states")
        constituencies.append(a)

    agencies = [{"key": a.lower(), "agency": a, "label": plain.t(f"agency.{a.lower()}"),
                 "long_label": plain.t(f"agency.{a.lower()}.long"), "projects": by_agency.get(a, 0),
                 "geo": files["geo"].get(a.lower())} for a in AGENCY_ORDER]
    upd = defaultdict(list)
    for r in rows:
        if r.get("source_updated_at"):
            upd[r["agency"]].append(r["source_updated_at"][:10])
    agency_fresh = {a: {"records_updated_from": min(v), "records_updated_to": max(v)} for a, v in upd.items()}
    return {
        "contract_version": CONTRACT_VERSION, "generated_at": _iso_now(), "today": today.isoformat(),
        "freshness": {"nhai_datalake": freshness, "agencies": agency_fresh},
        "totals": {"projects": len(rows), "by_agency": {a: by_agency.get(a, 0) for a in AGENCY_ORDER},
                   "by_status": {k: by_status.get(k, 0) for k in plain.STATUS_KEYS},
                   "by_agency_status": {a: {k: by_agency_status[a].get(k, 0) for k in plain.STATUS_KEYS}
                                        for a in AGENCY_ORDER}},
        "late": {"count": len(late_days), "median_days": statistics.median(late_days) if late_days else None,
                 "under_construction": len(uc),
                 "under_construction_with_date": sum(1 for r in uc if r.get("scheduled_completion_date")),
                 "on_time": sum(1 for r in uc if cards[r["id"]]["status"]["late"] is False),
                 "caveat_key": "late.caveat", "caveat": plain.t("late.caveat")},
        "data_quality": {"count": flagged, "by_flag": dict(flags.most_common()), "headline_key": "dq.headline",
                         "by_agency": {a: {"count": sum(1 for r in rows if r["agency"] == a
                                                        and cards[r["id"]]["data_quality"]["flagged"]),
                                           "by_flag": dict(Counter(f["flag"] for r in rows if r["agency"] == a
                                                                   for f in cards[r["id"]]["data_quality"]["flags"]))}
                                       for a in AGENCY_ORDER}},
        "statuses": [{"key": k, "label": plain.t(f"status.{k}")} for k in plain.STATUS_KEYS],
        "agencies": agencies,
        "states": states, "constituencies": constituencies, "districts": districts,
        "featured": featured,
        "source": {"key": registry.SOURCE, "label": plain.t("source.nhai_dl"), "long_label": plain.t("source.nhai_dl.long"),
                   "url": registry.DASHBOARD_URL},
        "files": files,
    }


# ---------------------------------------------------------------------------
# build + write
# ---------------------------------------------------------------------------

def build(db_path: Path | None = None, today: date | None = None, *, pmtiles: str = "auto") -> dict:
    """Everything the citizen site reads, as {relative path: bytes | obj}, plus build stats."""
    from .sources.nhai_datalake import load_snapshot

    today = today or datetime.now(IST).date()
    if db_path is None:
        db_path = export._sqlite_path(config.DB_URL)
    eng = export.snapshot_engine(db_path)
    with eng.connect() as conn:
        # NHAI / MoRTH / NHIDCL only: other registries in the same table (rail, metro) export their own sections
        rows = [r for r in registry.load_rows(conn, present_only=True) if r["agency"] in AGENCY_ORDER]
        ev_rows = defaultdict(list)
        for e in conn.execute(select(db.events).where(db.events.c.item_type == "registry")).mappings().all():
            ev_rows[e["item_id"]].append(dict(e))
        freshness = _freshness(conn)
        from . import official_totals
        official = {"nh_under_construction": official_totals.nh_under_construction(conn)}
        snap_meta = freshness["layers"]
        pc_payload = load_snapshot(conn, PC_LAYER)
        states_payload = load_snapshot(conn, STATE_LAYER)
        hist = {r["id"]: registry.history(conn, r["id"]) for r in rows}
    from .sources.nhai_datalake import canon_state
    pc_states = {plain.name_key(f["properties"].get("pc_name")): canon_state(f["properties"].get("st_name"))
                 for f in (pc_payload or {}).get("features", []) if f.get("properties")}
    for r in rows:  # no individual's name leaves the store: a proprietor's own name is withheld (names.py)
        r["contractor"], r["contractor_withheld"] = names.public(r.get("contractor"))
        if isinstance(r.get("consultants"), dict):  # DPR consultant / supervising engineer: firms only
            r["consultants"] = {k: v for k, v in r["consultants"].items() if names.public(v)[0]}
        a = r.get("attrs") or {}
        if r["agency"] != "NHAI":  # the PMIS fields the contractor and the consultants come from
            fix = {k: (names.public(a[k])[0] or (names.PUBLIC_TEXT if names.public(a[k])[1] else None))
                   for k in names.PMIS_NAME_FIELDS if isinstance(a.get(k), str)}
            r["attrs"] = {**a, **fix}
    cards = {r["id"]: plain.card(r, today) for r in rows}
    sg = stretch_fields(rows, cards)  # 2.22: work class + stretch groups
    linked = _linked_projects(eng, db_path, today, {r["linked_project_id"] for r in rows if r.get("linked_project_id")})

    files: dict[str, object] = {}
    stats: dict[str, object] = {"projects": len(rows), "stretch_groups": stretch_stats(sg)}
    by_agency = defaultdict(list)
    for r in rows:
        by_agency[r["agency"]].append(r)
    geo_files: dict[str, dict] = {}
    for a in AGENCY_ORDER:
        if not by_agency.get(a):
            continue
        data, params = fit_geojson(lambda tol, dec, a=a: agency_geojson(by_agency[a], cards, tol, dec))
        path = f"geo/{a.lower()}.geojson"
        files[path] = data
        geo_files[a.lower()] = {"path": path, "bytes": len(data), "features": sum(1 for r in by_agency[a] if r.get("geometry")),
                                **params}
    if states_payload:
        data, params = fit_geojson(lambda tol, dec: states_geojson(states_payload, tol, dec), budget=2_000_000,
                                   steps=BOUNDARY_STEPS)
        files["geo/states.geojson"] = data
        geo_files["states"] = {"path": "geo/states.geojson", "bytes": len(data), "features": 36, **params,
                               "layer": STATE_LAYER}
    fc = places.build_from_originals(places.ORIGINALS, states_geojson(states_payload) if states_payload else None)
    if fc is not None:
        data = _dump_geo(fc)
        files["geo/places.geojson"] = data
        geo_files["places"] = {"path": "geo/places.geojson", "bytes": len(data), "features": len(fc["features"]),
                               "source": "GeoNames", "licence": places.LICENCE, "attribution": places.ATTRIBUTION}
    else:
        print("note: no GeoNames originals in data/originals/geonames (run `tracker places-fetch`); "
              "geo/places.geojson not written", file=sys.stderr)
    pm = None
    if pmtiles == "yes" or (pmtiles == "auto" and tippecanoe_available()):
        layers = {a.lower(): {"type": "FeatureCollection", "features": [
            _feature(r, cards[r["id"]]["status"]["key"], cards[r["id"]]["status"]["late"], json.loads(r["geometry"]))
            for r in by_agency[a] if r.get("geometry")]} for a in AGENCY_ORDER if by_agency.get(a)}
        if states_payload:
            layers["states"] = states_geojson(states_payload, 5e-4, 5)
        pm = {"layers": layers}
    stats["geo"] = geo_files

    featured = [r["public_id"] for r in rows if r.get("linked_project_id")]
    file_index = {"projects_min": "projects.min.json", "strings": "strings.en.json", "project": "projects/{id}.json",
                  "geo": geo_files, "pmtiles": None, "contract": "DATA_CONTRACT.md",
                  "strings_by_locale": {loc: f"strings.{loc}.json" for loc in plain.locales()}}  # 2.19
    min_rows = []
    for r in sorted(rows, key=lambda r: (AGENCY_ORDER.index(r["agency"]), r.get("name") or "", r["id"])):
        c = cards[r["id"]]
        min_rows.append(min_row(r, c, sg.get(r["id"])))
        lk = linked.get(r.get("linked_project_id")) if r.get("linked_project_id") else None
        files[f"projects/{r['public_id']}.json"] = project_card(r, c, hist[r["id"]], ev_rows.get(r["id"], []),
                                                               snap_meta, today, lk, sg.get(r["id"]))
    files["projects.min.json"] = {"contract_version": CONTRACT_VERSION, "generated_at": _iso_now(),
                                  "count": len(min_rows), "rows": min_rows}
    strings_obj = json.loads(plain.STRINGS_FILE.read_text(encoding="utf-8"))
    files["strings.en.json"] = strings_obj
    for loc in plain.locales()[1:]:  # 2.19: every locale file, in the same format as strings.en.json
        files[f"strings.{loc}.json"] = json.loads(plain.STRINGS_FILE.with_name(f"{loc}.json").read_text(encoding="utf-8"))
    index = build_index(rows, cards, pc_states, freshness, today, featured, file_index)
    # 2.35: official totals beside our counts (official_totals.py): Parliament's state-wise count of national highway
    # works under construction; the home page, the state hubs and /highways/<state>/ show it with its source
    index["official"] = official
    files["index.json"] = index
    return {"files": files, "pmtiles": pm, "stats": stats}


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _encode(obj) -> bytes:
    if isinstance(obj, (bytes, bytearray)):
        return bytes(obj)
    # plain.annotate (2.19): args / count on every plain field, <name>_i18n beside every other string with a spec
    return json.dumps(export._clean(plain.annotate(obj)), ensure_ascii=False, separators=(",", ":"),
                      default=str).encode("utf-8")


CONTRACT_DOC = Path(__file__).resolve().parents[2] / "docs" / "data-contract.md"  # in git; served as DATA_CONTRACT.md


def write(result: dict, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    if CONTRACT_DOC.exists():  # the readers' contract, the version this code writes (an installed package has none)
        _write_atomic(out_dir / "DATA_CONTRACT.md", CONTRACT_DOC.read_bytes())
    files = result["files"]
    index = files["index.json"]
    if result.get("pmtiles"):
        pm = build_pmtiles(result["pmtiles"]["layers"], out_dir / "geo" / "routes.pmtiles")
        if pm.get("ok"):
            index["files"]["pmtiles"] = {"path": "geo/routes.pmtiles", "bytes": pm["bytes"], "layers": pm["layers"]}
        else:
            index["files"]["pmtiles"] = None
            print(f"warning: PMTiles not built: {pm.get('error')}", file=sys.stderr)
    elif (out_dir / "geo" / "routes.pmtiles").exists():
        (out_dir / "geo" / "routes.pmtiles").unlink()  # never leave tiles that disagree with the GeoJSON
    sizes = {}
    for rel, obj in files.items():
        if rel == "index.json":
            continue
        data = _encode(obj)
        _write_atomic(out_dir / rel, data)
        sizes[rel] = len(data)
    keep = {Path(rel).name for rel in files if rel.startswith("projects/")}
    removed = 0
    for pattern in ("*.json", "*.webp", "*.png"):   # 2.44: a card's picture goes with it
        for p in (out_dir / "projects").glob(pattern):
            if p.name not in keep:
                p.unlink()
                removed += pattern == "*.json"
    data = _encode(index)  # last: a reader that sees the new index finds every file it names
    _write_atomic(out_dir / "index.json", data)
    sizes["index.json"] = len(data)
    return {"sizes": sizes, "removed_cards": removed, "pmtiles": index["files"]["pmtiles"]}


# ---------------------------------------------------------------------------
# contract check
# ---------------------------------------------------------------------------

INDEX_KEYS = ("contract_version", "generated_at", "today", "freshness", "totals", "late", "data_quality", "statuses",
              "agencies", "states", "constituencies", "districts", "featured", "source", "files")
MIN_KEYS = ("id", "agency", "name", "status", "late_by_days", "state", "states", "districts", "constituencies", "nh",
            "length_km", "cost_cr", "progress_pct", "scheduled_completion", "lon", "lat", "bbox", "dq", "route", "linked",
            "wc")
CARD_KEYS = ("contract_version", "id", "registry_id", "agency", "agency_label", "native_id", "name", "status",
             "data_quality", "plain", "facts", "history", "events", "geometry", "centroid", "bbox", "raw", "source",
             "linked_project", "work_class")
FORBIDDEN_RAW = ("adv_ro_contact_no", "adv_pd_contact_no", "pd_ee_cont", "concessi_1", "dpr_cons_1", "pd_ee_name",
                 "userlogini", "userid", "teamleader", "ae_ie_rep_")


def check_dir(out_dir: Path) -> list[str]:
    import re
    errs: list[str] = []
    try:
        index = json.loads((out_dir / "index.json").read_text(encoding="utf-8"))
        mn = json.loads((out_dir / "projects.min.json").read_text(encoding="utf-8"))
        strings_ = json.loads((out_dir / "strings.en.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"cannot read contract files in {out_dir}: {exc}"]
    errs += [f"index: missing {k}" for k in INDEX_KEYS if k not in index]
    if index.get("contract_version") != CONTRACT_VERSION:
        errs.append(f"index: contract_version {index.get('contract_version')!r} != {CONTRACT_VERSION}")
    if mn.get("count") != len(mn.get("rows", [])):
        errs.append("projects.min: count does not match rows")
    if sum((index.get("totals") or {}).get("by_status", {}).values()) != mn.get("count"):
        errs.append("index.totals.by_status does not add up to the project count")
    ids = set()
    for r in mn.get("rows", []):
        miss = [k for k in MIN_KEYS if k not in r]
        if miss:
            errs.append(f"projects.min[{r.get('id')}]: missing {miss}")
            break
        if r["status"] not in plain.STATUS_KEYS:
            errs.append(f"projects.min[{r['id']}]: bad status {r['status']!r}")
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", r["id"]):
            errs.append(f"projects.min[{r['id']}]: id is not URL-safe")
        if r["id"] in ids:
            errs.append(f"projects.min: duplicate id {r['id']}")
        ids.add(r["id"])
        if f"status.{r['status']}" not in strings_:
            errs.append(f"strings: no label for status {r['status']}")
    # corridor cards (projects/corridor-*.json, contract 2.6) are listed in corridors.min.json, checked by enrich_export
    cards = {p.stem: p for p in (out_dir / "projects").glob("*.json") if not p.stem.startswith("corridor-")}
    missing = ids - set(cards)
    if missing:
        errs.append(f"{len(missing)} projects have no card, e.g. {sorted(missing)[:3]}")
    extra = set(cards) - ids
    if extra:
        errs.append(f"{len(extra)} stale cards, e.g. {sorted(extra)[:3]}")
    for pid in sorted(ids)[:: max(1, len(ids) // 200)] + list(index.get("featured") or []):
        try:
            c = json.loads(cards[pid].read_text(encoding="utf-8"))
        except (KeyError, OSError, ValueError) as exc:
            errs.append(f"projects/{pid}.json: unreadable ({exc})")
            continue
        miss = [k for k in CARD_KEYS if k not in c]
        if miss:
            errs.append(f"projects/{pid}.json: missing {miss}")
        leaked = [k for k in FORBIDDEN_RAW if k in (c.get("raw") or {})]
        if leaked:
            errs.append(f"projects/{pid}.json: contact/personal fields present: {leaked}")
        for k in ("what", "where", "who", "cost", "when"):
            if k not in (c.get("plain") or {}):
                errs.append(f"projects/{pid}.json: plain.{k} missing")
    for pid in index.get("featured") or []:
        c = json.loads(cards[pid].read_text(encoding="utf-8")) if pid in cards else {}
        lp = c.get("linked_project") or {}
        for k in ("tenders", "events", "costs", "cost_summary", "extension_summaries", "cost_comparisons"):
            if k not in lp:
                errs.append(f"projects/{pid}.json: linked_project.{k} missing")
    for key, g in ((index.get("files") or {}).get("geo") or {}).items():
        p = out_dir / g["path"]
        if not p.exists():
            errs.append(f"{g['path']}: missing")
        elif key != "states" and p.stat().st_size > GEO_MAX_BYTES:
            errs.append(f"{g['path']}: {p.stat().st_size} bytes > {GEO_MAX_BYTES}")
    pm = (index.get("files") or {}).get("pmtiles")
    if pm and not (out_dir / pm["path"]).exists():
        errs.append(f"{pm['path']}: named in index but missing")
    return errs


def _i18n_engine(db_path: str | None):
    """The store of translations (name_i18n.py): the database the export reads, opened for writing (a run with a
    budget stores what it translates)."""
    return db.get_engine(f"sqlite:///{db_path}") if db_path else db.get_engine()


def main(out_dir: str, *, pmtiles: str = "auto", db_path: str | None = None, today: date | None = None,
         i18n_budget: float = 0.0, i18n_cc_max: int = 0, i18n_cc_minutes: float = 0.0, i18n_cc_workers: int = 1,
         log=print) -> dict:
    out = Path(out_dir)
    result = build(Path(db_path) if db_path else None, today=today, pmtiles=pmtiles)
    from . import enrich_export  # corridor cards, enriched card fields, corridors.min.json, geo/approx.geojson (2.6)
    enrich_export.augment(result, Path(db_path) if db_path else export._sqlite_path(config.DB_URL),
                          today or datetime.now(IST).date(), CONTRACT_VERSION)
    from . import tender_export  # tenders/ (contract 2.2): written with the rest, the main index.json last
    tender_files = tender_export.build_files(Path(db_path) if db_path else None, today=today)
    if tender_files:
        result["files"].update(tender_files)
        result["files"]["index.json"]["files"]["tenders"] = tender_export.INDEX
    from . import nh_export  # nh/index.json (contract 2.20): MoRTH's NH lists + the live tenders built just above
    nh_files = nh_export.build_files(tender_files, today or datetime.now(IST).date())
    if nh_files:
        result["files"].update(nh_files)
        result["files"]["index.json"]["files"]["nh"] = {"path": nh_export.INDEX, **nh_files[nh_export.INDEX]["totals"]}
    from .sources import rail_export  # rail/ + geo/rail.geojson (contract 2.3)
    rail_files = rail_export.build_files(export.snapshot_engine(Path(db_path) if db_path else export._sqlite_path(config.DB_URL)),
                                         today or datetime.now(IST).date(), CONTRACT_VERSION)
    if rail_files:
        result["files"]["index.json"]["files"]["rail"] = rail_files.pop("_index_entry")
        result["files"].update(rail_files)
    # the Railway Board's Pink Book 2024-25 (contract 2.46): pinkbook/ (every work, by zone and plan head) and the
    # figures of the linked work on each rail card (sources/pinkbook.py); nothing when the book was never fetched
    from .sources import pinkbook
    pb_eng = export.snapshot_engine(Path(db_path) if db_path else export._sqlite_path(config.DB_URL))
    rail_pages = {rel[len("rail/projects/"):-5] for rel in result["files"]
                  if rel.startswith("rail/projects/") and rel.endswith(".json")}
    pb_files = pinkbook.build_files(pb_eng, today or datetime.now(IST).date(), CONTRACT_VERSION, rail_pages)
    pb_stats = pinkbook.attach_rail(result["files"], pb_eng) if rail_files else {}
    if pb_files:
        result["files"].update(pb_files)
        ix = pb_files[pinkbook.INDEX_FILE]
        result["files"]["index.json"]["files"]["pinkbook"] = {
            "path": pinkbook.INDEX_FILE, "works": ix["totals"]["works"], "edition": ix["edition"],
            "linked": ix["totals"]["linked"], "rail_cards": pb_stats.get("rail_cards", 0)}
    from .sources import metro_export  # metro/ + geo/metro.geojson + geo/metro-stations.geojson (contract 2.4)
    metro_files = metro_export.build_files(Path(db_path) if db_path else None, today=today)
    if metro_files:
        result["files"].update(metro_files)
        result["files"]["index.json"]["files"]["metro"] = metro_export.index_entry(metro_files)
    from .sources import state_expressway_export  # state-built expressways: rows / cards / sx/ / geo (contract 2.8)
    sx_stats = state_expressway_export.augment(
        result, export.snapshot_engine(Path(db_path) if db_path else export._sqlite_path(config.DB_URL)),
        today or datetime.now(IST).date(), CONTRACT_VERSION)
    stamp_work_class(result["files"])  # 2.22: state expressway rows / cards, corridor package entries
    # 2.44: a drawn picture of every highway package, corridor and rail project the data allows (route_pictures.py);
    # cached by what each is drawn from, so a day draws only what changed; none without the national context
    from . import route_pictures
    pic_stats = route_pictures.attach(result["files"], log=log)
    from .sources import sh_export  # state highways + city roads + the "state & city roads" grouping (2.15, data only)
    sh_stats = sh_export.augment(
        result, export.snapshot_engine(Path(db_path) if db_path else export._sqlite_path(config.DB_URL)),
        today or datetime.now(IST).date(), CONTRACT_VERSION)
    # agencies/ + builders/ (contract 2.21): from the rows built above and the DB's contract lists
    from . import builders_export, agencies_export
    db_ro = Path(db_path) if db_path else export._sqlite_path(config.DB_URL)
    with sqlite3.connect(f"file:{db_ro}?mode=ro", uri=True) as bconn:
        firm_files = builders_export.build_files(bconn, result["files"], today or datetime.now(IST).date())
        result["files"].update(firm_files)
        result["files"].update(agencies_export.build_files(bconn, result["files"], today or datetime.now(IST).date()))
    result["files"]["index.json"]["files"]["agencies"] = {"path": agencies_export.FILE,
                                                         "agencies": len(result["files"][agencies_export.FILE]["rows"])}
    result["files"]["index.json"]["files"]["builders"] = {"path": builders_export.FILE,
                                                         **result["files"][builders_export.FILE]["totals"]}
    # tenders/d/<id>.json (2.22): the linked project's name, from the lists built above
    if tender_files:
        from . import tender_detail
        pnames = {}
        for rel in ("projects.min.json", "corridors.min.json", "rail/projects.min.json", "metro/lines.min.json"):
            for r in (result["files"].get(rel) or {}).get("rows", []) if isinstance(result["files"].get(rel), dict) else []:
                if r.get("id") and r.get("name"):
                    pnames.setdefault(r["id"], r["name"])
        tender_detail.name_projects(result["files"], pnames)
    from . import package_roster  # package_roster on road cards (contract 2.23); after every count above, so none reads it
    roster_stats = package_roster.attach(result["files"])
    from . import list_rosters  # ... and the corridors without one, from NHAI's and NHIDCL's lists (contract 2.25)
    with sqlite3.connect(f"file:{Path(db_path) if db_path else export._sqlite_path(config.DB_URL)}?mode=ro", uri=True) as raw:
        list_stats = list_rosters.attach(result["files"], raw)
    # the last gate (contract 2.17): no possible individual's name in any contractor field or any other string
    with sqlite3.connect(f"file:{Path(db_path) if db_path else export._sqlite_path(config.DB_URL)}?mode=ro", uri=True) as raw:
        held = names.stored_names(raw)
        protect = "\n".join(r[0] or "" for r in raw.execute(
            "select coalesce(name,'')||' '||coalesce(description,'')||' '||coalesce(corridor,'') from registry_projects"))
    gate = names.gate_files(result["files"], held["structured"], protect)
    from . import changes_export  # changes/recent.json + feeds/ (contract 2.10), from the cards built above
    db_file = Path(db_path) if db_path else export._sqlite_path(config.DB_URL)
    ledger = db_file.parent / changes_export.LEDGER.name  # first-seen dates, beside the DB (never published)
    changes = changes_export.build_files(result["files"], today or datetime.now(IST).date(),
                                         ledger=changes_export.load_ledger(ledger))
    names.gate_files(changes["files"], held["structured"], protect)
    result["files"].update(changes["files"])
    result["files"]["index.json"]["files"]["changes"] = changes["index_entry"]
    # names in the site's other languages (contract 2.36): from the files as they will be written (after every gate
    # above), the checked translations in the store (with a budget, the new texts are translated first; an API
    # failure only leaves them in English) -> i18n/names.<lang>.json, i18n/places.<lang>.json, title_plain bn ... gu
    from . import name_i18n
    i18n_stats = name_i18n.stage(result["files"], _i18n_engine(db_path), budget_usd=i18n_budget,
                                 cc_max=i18n_cc_max, cc_minutes=i18n_cc_minutes, cc_workers=i18n_cc_workers, log=log)
    w = write(result, out)
    changes_export.remove_stale(out, changes)
    errs = check_dir(out)
    errs += state_expressway_export.check(out)
    sh_export.remove_stale(out, result["files"])
    errs += sh_export.check(out)
    if tender_files:
        tender_export.remove_stale(out, tender_files)
        errs += tender_export.check(out)
    if rail_files:
        rail_export.remove_stale(out, result["files"])   # every rail card and picture written (2.44)
        errs += rail_export.check(out)
    if metro_files:
        metro_export.remove_stale(out, metro_files)
        errs += metro_export.check(out)
    errs += pinkbook.check(out)
    errs += enrich_export.check(out)
    errs += route_pictures.check(out)
    errs += changes_export.check(out)
    errs += nh_export.check(out)
    errs += builders_export.check(out) + agencies_export.check(out)
    errs += package_roster.check(out)
    errs += name_i18n.check_dir(out)
    if errs:
        raise export.ContractError("citizen contract check failed:\n  " + "\n  ".join(errs[:30]))
    changes_export.save_ledger(ledger, changes["ledger"])
    total = sum(w["sizes"].values())
    cards = sum(v for k, v in w["sizes"].items() if k.startswith("projects/"))
    return {"out": str(out), "projects": result["stats"]["projects"], "bytes_total": total, "cards_bytes": cards,
            "files": {k: v for k, v in w["sizes"].items() if not k.startswith("projects/")},
            "cards": sum(1 for k in w["sizes"] if k.startswith("projects/")), "removed_cards": w["removed_cards"],
            "pmtiles": w["pmtiles"], "state_expressways": sx_stats, "state_city_roads": sh_stats,
            "package_rosters": roster_stats, "package_lists": list_stats, "names_withheld": gate, "pictures": pic_stats,
            "pink_book": {"works": pb_files[pinkbook.WORKS_FILE]["count"] if pb_files else 0, **pb_stats},
            "i18n": {k: v for k, v in i18n_stats.items() if k != "refused"}}


def _cli(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m infra_tracker.citizen_export", description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=str(config.CITIZEN_OUT))
    ap.add_argument("--db", default=None)
    ap.add_argument("--pmtiles", default="auto", choices=("auto", "yes", "no"))
    ap.add_argument("--check", nargs="?", const="", default=None, metavar="DIR")
    a = ap.parse_args(argv)
    if a.check is not None:
        errs = check_dir(Path(a.check or a.out))
        print("citizen contract check " + ("OK" if not errs else "FAILED:\n  " + "\n  ".join(errs)))
        return 1 if errs else 0
    try:
        print(json.dumps(main(a.out, pmtiles=a.pmtiles, db_path=a.db), indent=1))
    except export.ContractError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
