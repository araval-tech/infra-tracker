"""Citizen files for metro / RRTS lines (contract section "Metro and RRTS"):

    metro/index.json           counts by status / city / kind, late totals, coverage, systems, sources, freshness
    metro/lines.min.json       one compact row per line
    metro/lines/<id>.json      one card per line, in the same shape as the NHAI cards (agency metro | rrts)
    geo/metro.geojson          line geometry (OpenStreetMap, ODbL), one feature per line with a route
    geo/metro-stations.geojson stations (OpenStreetMap, ODbL)

Written by `tracker citizen-export` (with the rest; the main index.json last) or alone by `tracker metro export`.
Read-only on the DB (in-memory copy). Plain text comes from strings/en.json keys; only verified official or news
facts reach plain text; Wikipedia / OSM facts are listed under `metro.unverified`.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .. import config, db, geo, plain, registry
from ..map_category import metro_category
from .. import milestones as MS
from . import metro_catalogue as mc
from . import metro_milestones as mm
from . import metro_names as mn
from . import metro_packages as mp
from . import metro_registry as mr
from . import metro_store as ms

_LOG = __import__("logging").getLogger(__name__)
DIR = "metro"
INDEX = f"{DIR}/index.json"
LINES_MIN = f"{DIR}/lines.min.json"
CARD = DIR + "/lines/{id}.json"
CONTEXT = DIR + "/context/{id}.json"  # streets and locality names around a line mapped station by station
CONTEXT_SRC = config.REPO_ROOT / "data" / "corridors" / "context"
PACKAGES = f"{DIR}/packages.json"  # contract 2.13: contract packages per line (sources/metro_packages.py)
AWARDS = f"{DIR}/awards.json"  # contract 2.9: metro corporations' awarded-tenders pages (sources/metro_corp_tenders.py)
GEO_LINES = "geo/metro.geojson"
GEO_STATIONS = "geo/metro-stations.geojson"
IST = ZoneInfo("Asia/Kolkata")
GEO_MAX_BYTES = 5_000_000
ODBL = {"licence": "ODbL-1.0", "licence_url": "https://opendatacommons.org/licenses/odbl/1-0/",
        "attribution": plain.t("attr.osm"), "source_url": "https://www.openstreetmap.org/copyright"}
MIN_KEYS = ("id", "agency", "system", "city", "state", "name", "corp", "status", "status_text", "open_km",
            "length_km", "stations", "late_by_days", "target", "cost_cr", "cost_scope", "progress_pct", "lon", "lat",
            "bbox", "route", "dq", "parent", "verified")
CARD_KEYS = ("contract_version", "id", "registry_id", "agency", "agency_label", "native_id", "name", "status",
             "data_quality", "plain", "facts", "history", "events", "geometry", "centroid", "bbox", "raw", "source",
             "linked_project", "metro")


def contract_version() -> str:
    from ..citizen_export import CONTRACT_VERSION
    return CONTRACT_VERSION


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# ---------------------------------------------------------------------------
# plain language
# ---------------------------------------------------------------------------

def _src_label(ref: dict | None) -> str:
    if not ref:
        return ""
    key = f"metro.source.{ref['source']}"
    return plain.t(key, date=plain.fmt_date(ref.get("date")) or "") if f"{key}" in plain.strings() else ref["source"]


def _with_src(item: dict, ref: dict | None) -> dict:
    return {**item, "source": ref}


def _target_label(a: dict) -> str:
    """'Mar-2025', or 'Mar-2025 for the whole Bangalore Metro Rail Project Phase 2' when the date is a project's."""
    d = plain.fmt_date(a["target"])
    if a.get("target_scope") == "project" and a.get("target_project"):
        return plain.t("metro.target.of_project", date=d, project=a["target_project"])
    return d


def status_block(a: dict, today: date) -> dict:
    key = a["status"]
    label = plain.t(f"metro.status.{key}")
    long = label
    if key == "partly_open" and not (a.get("open_km") and a.get("length_km")):
        long = plain.t("metro.status.partly_open.unknown_extent") if not a.get("open_km") else long
    if key == "partly_open" and a.get("open_km"):
        long = (plain.t("metro.status.partly_open.km", open_km=plain.fmt_km(a["open_km"]),
                        total_km=plain.fmt_km(a["length_km"])) if a.get("length_km")
                else plain.t("metro.status.partly_open.km_only", open_km=_km_floor(a["open_km"])))
    late, days = a.get("late"), a.get("late_by_days")
    out = {"key": key, "label": label, "label_long": long, "raw": a.get("status_text"), "late": late,
           "late_by_days": days if late else (0 if late is False else None), "late_text": None, "late_caveat": None,
           "source": a.get("status_source")}
    if key in ("approved_not_started", "under_construction", "partly_open"):
        if not a.get("target"):
            out["late_text"] = plain.t("metro.late.no_date")
        elif late:
            by = plain.t("late.by_human", human=plain.human_days(days), days=days) if days >= 30 else \
                plain.plural("late.by_days", days, days=days)
            src = a.get("target_source")
            if a.get("target_derived"):
                tgt = plain.t("metro.late.derived", years=int(_years(a)), sanctioned=plain.fmt_date(
                    (a.get("sanctioned") or [{}])[-1].get("date")), source=_src_label(src))
                out["late_text"] = plain.t("metro.late.full", late_by=by, target=_target_label(a), source=tgt)
            else:
                out["late_text"] = plain.t("metro.late.full", late_by=by, target=_target_label(a),
                                           source=_src_label(src))
            out["late_caveat"] = plain.t("metro.late.caveat")
        elif a.get("target_tier") == "news" and a.get("target_passed"):
            # a date only news gives is shown, never counted late (metro_registry, RC4)
            out["late_text"] = plain.t("metro.late.news_only", target=_target_label(a),
                                       source=_src_label(a.get("target_source")))
        elif a.get("target_passed_extent_unknown"):
            out["late_text"] = plain.t("metro.late.extent_unknown", target=_target_label(a),
                                       source=_src_label(a.get("target_source")))
        else:
            out["late_text"] = plain.t("metro.late.on_time")
    elif key != "fully_open" and a.get("target") and a.get("target_passed"):
        # no confirmed status, or still awaiting approval, with a target date already behind us (2.13)
        out["late_text"] = plain.t("metro.late.passed", target=_target_label(a),
                                   source=_src_label(a.get("target_source")))
    out["target_passed"] = bool(a.get("target_passed")) and key != "fully_open"
    return out


def _years(a: dict) -> float:
    cur = next((p for p in a.get("projects") or [] if p.get("completion_period_years")), {})
    return cur.get("completion_period_years") or 0


def what(a: dict, cat: mc.Catalogue) -> dict:
    km, st = plain.fmt_km(a.get("length_km")), a.get("stations")
    st_txt = f"{int(st)}" if st else None
    if not km:
        return _with_src(plain.item("metro.what.unknown"), None)
    if a["kind"] == "rrts":
        it = plain.item("metro.what.rrts", km=km, stations=st_txt) if st_txt else plain.item("metro.what.rrts_no_stations", km=km)
    elif a.get("parent") and a["parent"] in cat.lines:
        parent = cat.lines[a["parent"]].name.split(":")[0]
        it = plain.item("metro.what.extension", km=km, parent=parent, stations=st_txt) if st_txt else \
            plain.item("metro.what.extension_no_stations", km=km, parent=parent)
    else:
        it = plain.item("metro.what.line", km=km, stations=st_txt) if st_txt else plain.item("metro.what.line_no_stations", km=km)
    out = _with_src(it, a.get("length_source"))
    if a.get("construction_type"):
        out["type"] = plain.item("metro.what.type", type=a["construction_type"].replace(", ", " and "))
    return out


def where(a: dict) -> dict:
    return {**plain.item("metro.where.city", city=a["city"], state=a["state"]), "city": a["city"], "state": a["state"],
            "states": [a["state"]], "districts": [], "constituencies": [], "constituencies_text": None}


def who(a: dict) -> dict:
    main = plain.item("metro.who.corp", corp_long=a["corp_long"] or a["corp"], corp=a["corp"])
    lenders = (a.get("funding") or {}).get("lenders") or []
    extra = [plain.item("metro.who.lenders", lenders=plain.join_list(lenders))] if lenders else []
    return {**main, "corp": a["corp"], "corp_long": a["corp_long"], "funding": a.get("funding"),
            "consultants": [], "unit": None, "mode_key": None, "lines": extra}


def cost(a: dict) -> dict:
    c = a.get("cost")
    if not c:
        return {**plain.item("metro.cost.none"), "cost_cr": None, "amount_inr": None, "basis": None, "scope": None,
                "lineage": []}
    first, last = c["sanctioned"], c["latest"]
    # 2.33: the latest figure leads (the one a reader needs); the first, usually the approval's, is said beside it
    lead = last if c.get("revised") else first
    kl = lambda o: plain.t(f"metro.kind.{o['kind']}") if f"metro.kind.{o['kind']}" in plain.strings() else o["kind"]
    kind = kl(lead)
    if c["scope"] == "line":
        main = plain.item("metro.cost.line", cost=plain.fmt_cr(lead["cost_cr"]), kind=kind,
                          source=_src_label(lead["source"]))
    else:
        km_note = plain.t("metro.cost.shared_km", km=plain.fmt_km(c["project_km"])) if c.get("project_km") else ""
        # an extension's cost is that stretch's, the line is longer (2.33); a shared project's covers this line and others
        main = plain.item("metro.cost.part" if c["scope"] == "part" else "metro.cost.shared",
                          cost=plain.fmt_cr(lead["cost_cr"]), project=c["project_name"],
                          km_note=km_note, kind=kind, source=_src_label(lead["source"]))
    out = {**main, "cost_cr": lead["cost_cr"], "amount_inr": lead["amount_inr"], "basis": lead.get("basis_text"),
           "scope": c["scope"], "project": c["project"], "source": lead["source"], "revision": None,
           "lineage": c.get("lineage") or (next((p["cost_lineage"] for p in a["projects"] if p["key"] == c["project"]), []))}
    if c.get("revised"):
        pct = (last.get("vs_first") or {}).get("pct")
        # "revision" now carries the first figure (the headline is the latest): what it was, and the change since
        out["revision"] = {**plain.item("metro.cost.first", cost=plain.fmt_cr(first["cost_cr"]), kind=kl(first),
                                        source=_src_label(first["source"]),
                                        pct=f"{pct:+.1f}" if pct is not None else "?"),
                           "cost_cr": first["cost_cr"], "pct": pct, "source": first["source"], "first": True}
    return out


def _section(o: dict) -> str:
    if o.get("from") and o.get("to"):
        return plain.t("metro.section", a=o["from"], b=o["to"])
    return plain.t("metro.section.unnamed")


def _done(a: dict) -> bool:
    return a.get("status") == "fully_open"


def when(a: dict) -> dict:
    lines = []
    for s in a.get("sanctioned") or []:
        if not s.get("date"):
            continue
        it = plain.item("metro.when.sanctioned", body=s["body"], date=plain.fmt_date(s["date"])) if s.get("body") \
            else plain.item("metro.when.sanctioned_no_body", date=plain.fmt_date(s["date"]))
        lines.append(_with_src(it, s.get("source")))
    for o in a.get("opened") or []:
        if not o.get("date"):
            if not o.get("fy"):
                continue
            it = plain.item("metro.when.opened_fy", section=_section(o), km=plain.fmt_km(o.get("km")) or "?", fy=o["fy"])
        elif o.get("km"):
            it = plain.item("metro.when.opened_km", section=_section(o), km=plain.fmt_km(o["km"]), date=plain.fmt_date(o["date"]))
        else:
            it = plain.item("metro.when.opened", section=_section(o), date=plain.fmt_date(o["date"]))
        lines.append(_with_src(it, o.get("source")))
    done = a.get("status") == "fully_open"  # RC13: a running line shows no works progress and no "due" date
    if a.get("target") and not done:
        if a.get("target_derived"):
            it = plain.item("metro.when.target_derived", date=plain.fmt_date(a["target"]), years=int(_years(a)),
                            source=_src_label(a.get("target_source")))
        else:
            it = plain.item("metro.when.target_project", date=plain.fmt_date(a["target"]), project=a["target_project"],
                            source=_src_label(a.get("target_source"))) \
                if a.get("target_scope") == "project" and a.get("target_project") else \
                plain.item("metro.when.target", date=plain.fmt_date(a["target"]), source=_src_label(a.get("target_source")))
        lines.append(_with_src(it, a.get("target_source")))
    hist = a.get("target_history") or []
    for prev, cur in zip(hist, hist[1:]):
        if cur.get("moved_by_days"):
            lines.append(_with_src(plain.item("metro.when.target_moved", old=plain.fmt_date(prev["date"]),
                                              new=plain.fmt_date(cur["date"]), delta=plain.human_delta(cur['moved_by_days'])),
                                   cur.get("source")))
    if a.get("progress_pct") is not None and not done:
        if a.get("progress_scope") == "project":
            proj = next((p["name"] for p in a["projects"] if p.get("progress_source") and
                         p["progress_source"].get("fact_id") == (a.get("progress_source") or {}).get("fact_id")), None)
            it = plain.item("metro.when.progress_project", project=proj or (a["projects"][-1]["name"] if a["projects"] else ""),
                            pct=plain.fmt_pct(a["progress_pct"]), date=plain.fmt_date(a.get("progress_as_of")))
        else:
            it = plain.item("metro.when.progress_part", pct=plain.fmt_pct(a["progress_pct"]), part=a["progress_part"],
                            date=plain.fmt_date(a.get("progress_as_of"))) if a.get("progress_part") else \
                plain.item("metro.when.progress", pct=plain.fmt_pct(a["progress_pct"]), date=plain.fmt_date(a.get("progress_as_of")))
        lines.append(_with_src(it, a.get("progress_source")))
    return {"sanctioned": [s.get("date") for s in a.get("sanctioned") or []],
            "first_opened": (a.get("opened") or [{}])[0].get("date"), "scheduled_completion": a.get("target"),
            "progress_pct": a.get("progress_pct"), "progress_as_of": a.get("progress_as_of"), "lines": lines}


def dq_block(a: dict) -> dict:
    flags = []
    for d in a.get("dq") or []:
        flags.append({**plain.item(f"metro.dq.{d['key']}", **d["params"]), "flag": d["key"]})
    return {"flagged": bool(flags), "headline": plain.t("metro.dq.headline") if flags else None, "flags": flags}


# ---------------------------------------------------------------------------
# rows, cards, geo
# ---------------------------------------------------------------------------

def _km_floor(km: float) -> str:
    """km for "at least N km": rounded down, never up (12.7 km is "at least 12.7", not "at least 13")."""
    import math
    return f"{math.floor(km * 10) / 10:.1f}".rstrip("0").rstrip(".") or "0"


def _event_shown(e: dict, a: dict) -> bool:
    """An event the line page lists. Not a target change made by source precedence (an official date in place of a news
    one: nobody re-dated the work), nor a move between dates only news gave while an official date (or MoSPI's) leads:
    the same rule as the change feed (changes_export)."""
    if e.get("event_type") != "scheduled_completion_changed":
        return True
    data = db.loads(e.get("data"), {}) or {}
    if data.get("correction"):
        return False
    return not (data.get("source") == "news" and a.get("target_tier") in ("official", "report"))


def _hist(conn, rid: str) -> list[dict]:
    out = []
    for v in conn.execute(select(db.registry_project_versions).where(db.registry_project_versions.c.registry_id == rid)
                          .order_by(db.registry_project_versions.c.version)).fetchall():
        changes = db.loads(v.changes, []) or []
        head = None
        if v.kind == "baseline":
            head = plain.t("hist.baseline")
        elif v.kind in ("listed", "delisted", "relisted"):
            head = plain.t(f"metro.hist.{v.kind}")
        scope_changed = any(c["field"] == "cost_scope" for c in changes)
        part_changed = next((c for c in changes if c["field"] == "progress_part"), None)

        def text(c):
            if c["field"] == "scheduled_completion_date" and c.get("correction"):
                # an official date in place of a news one: nobody re-dated the work
                return plain.t("metro.hist.target_source", old=plain.fmt_date(c["old"]), new=plain.fmt_date(c["new"]))
            if c["field"] == "physical_pct" and part_changed and c["old"] is not None and c["new"] is not None:
                # one phase's figure in place of the whole line's (or the other way): never a jump
                return plain.t("metro.hist.progress_part", new=plain.fmt_pct(c["new"]), old=plain.fmt_pct(c["old"]),
                               part=part_changed["new"] or plain.t("metro.hist.whole_line"))
            if c["field"] == "cost_inr" and scope_changed and c["old"] and c["new"]:
                # a phase's cost in place of an extension's: two figures for different works, never a rise or a cut
                return plain.t("changes.cost.not_comparable", old=plain.fmt_cr(c["old"] / 1e7),
                               new=plain.fmt_cr(c["new"] / 1e7))
            return mr.change_text(c["field"], c["old"], c["new"])
        out.append({"version": v.version, "kind": v.kind, "snapshot_date": v.snapshot_date, "text": head,
                    "changes": [{**c, "label": plain.t(f"field.{c['field']}") if f"field.{c['field']}" in plain.strings()
                                 else c["field"], "text": text(c)} for c in changes]})
    return out


def _sources_used(a: dict) -> list[dict]:
    seen, out = set(), []

    def add(ref):
        if not ref or not ref.get("url") or ref["url"] in seen:
            return
        seen.add(ref["url"])
        out.append({k: ref.get(k) for k in ("source", "tier", "url", "title", "date")})
    for k in ("status_source", "length_source", "stations_source", "target_source", "progress_source", "open_source"):
        add(a.get(k))
    for s in a.get("sanctioned") or []:
        add(s.get("source"))
    for o in a.get("opened") or []:
        add(o.get("source"))
    for p in a.get("projects") or []:
        for c in p.get("cost_lineage") or []:
            add(c.get("source"))
        for t in p.get("targets") or []:
            add(t.get("source"))
    return out


def card(r: dict, a: dict, hist: list, events: list, stations: list, cat: mc.Catalogue, today: date,
         freshness: dict) -> dict:
    st = status_block(a, today)
    agency = r["agency"]
    g = json.loads(r["geometry"]) if r.get("geometry") else None
    srcs = _sources_used(a)
    return {
        "contract_version": contract_version(), "id": r["public_id"], "registry_id": r["id"], "agency": agency,
        "agency_label": plain.t(f"agency.{agency}"), "agency_long": plain.t(f"agency.{agency}.long"),
        "native_id": r["native_id"], "name": r.get("name"), "package_name": r.get("package_name"),
        "description": r.get("description"),
        "status": st, "data_quality": dq_block(a),
        "plain": {"what": what(a, cat), "where": where(a), "who": who(a), "cost": cost(a), "when": when(a)},
        "facts": {"length_km": a.get("length_km"), "stations": a.get("stations"), "open_km": a.get("open_km"),
                  "open_basis": a.get("open_basis"),  # 2.33: length | sections | figure | osm (measured on the map)
                  "open_tier": a.get("open_tier"),  # 2.33: official | news | osm: who states the open length
                  "construction_type": a.get("construction_type"), "city": a["city"], "state": a["state"],
                  "system": a["system_name"], "corp": a["corp"], "parent": a.get("parent"), "termini": a.get("termini"),
                  # 2.33: a fully open line carries no works progress and no target (the history keeps them)
                  "progress_pct": None if _done(a) else a.get("progress_pct"),
                  "progress_part": None if _done(a) else a.get("progress_part"),  # 2.33: a phase's figure, named
                  "progress_as_of": None if _done(a) else a.get("progress_as_of"),
                  "target": None if _done(a) else a.get("target"), "target_scope": a.get("target_scope"),
                  "target_project": a.get("target_project"), "sanctioned": [s.get("date") for s in a.get("sanctioned") or []]},
        "history": hist,
        "events": sorted(({"id": e["id"], "stage": e["stage"], "event_type": e["event_type"], "date": e.get("event_date"),
                           "date_kind": e["date_kind"], "title": e["title"], "source": e["source"],
                           "source_url": e.get("source_url"),
                           "extra": {k: v for k, v in (db.loads(e.get("data"), {}) or {}).items()
                                     if k in ("field", "old", "new", "delta_days", "delta_inr", "pct", "old_status",
                                              "correction", "opening", "section", "km",
                                              "new_status", "observed_on", "source", "source_title")}}
                          for e in events if _event_shown(e, a)), key=lambda e: (e["date"] or "9999", e["id"])),
        "geometry": g, "centroid": [r["centroid_lon"], r["centroid_lat"]] if r.get("centroid_lon") is not None else None,
        "bbox": r.get("bbox"),
        "raw": {k: v for k, v in a.items() if k not in ("projects",)},
        "source": {"key": mr.SOURCE, "label": plain.t("source.metro"), "url": (srcs[0]["url"] if srcs else None),
                   "layer": r.get("layer"), "snapshot_date": r.get("last_seen"), "first_seen": r.get("first_seen"),
                   "last_seen": r.get("last_seen"), "record_updated": r.get("source_updated_at"),
                   "raw_note": None, "sources": srcs},
        "linked_project": None,
        "metro": {
            "system": a["system"], "system_name": a["system_name"], "city": a["city"], "kind": a["kind"],
            "parent": a.get("parent"), "sections": a.get("opened") or [], "projects": a.get("projects") or [],
            "target_history": a.get("target_history") or [],
            "stations": [{"id": s["id"], "name": s["name"], "name_hi": s.get("name_hi"), "status": s["status"],
                          "lon": s["lon"], "lat": s["lat"]} for s in sorted(stations, key=lambda s: (s["lon"], s["lat"]))],
            "route": {"status": a.get("route"), "label": plain.t(f"metro.route.{a.get('route') or 'none'}"),
                      "source": a.get("route_source"), "osm_ids": a.get("route_osm_ids"),
                      "length_km": a.get("route_length_km"), **(ODBL if a.get("route") != "none" else {}),
                      "osm_data_as_of": (freshness.get("osm") or {}).get("osm_base"),
                      # a drawn corridor (corridor_lines.py): the agency's tender-drawing parts and our estimate
                      **({"corridor": _corridor_block(a["route_corridor"], r.get("native_id"))} if a.get("route_corridor") else {})},
            "unverified": [{**u, "note": plain.t("metro.unverified")} for u in a.get("unverified") or []],
        },
    }


def _corridor_block(c: dict, line_id: str | None = None) -> dict:
    """map.route.corridor: official parts (solid) and estimated parts (dashed), simplified for display. A line mapped
    station by station (corridor_mapped.py) adds finished track (solid), its stations with where each position comes
    from, ramps and depots, its contract packages (ends, length, contractor, box) and the street context file."""
    def parts(xs):
        g = geo.simplify_lines({"type": "MultiLineString", "coordinates": xs}, 2e-5, 6) if xs else None
        return [list(p) for p in geo.line_parts(g)] if g else []
    out = {"official": parts(c.get("official") or []), "estimate": parts(c.get("estimate") or []),
           "osm": parts(c.get("osm") or []),
           "agency": c.get("agency"), "official_km": c.get("official_km"), "sources": c.get("sources") or [],
           "files": c.get("files") or []}
    if not c.get("mapped"):
        # a corridor drawn package by package (Ahmedabad Phase 3), style v2: its stations with where each position
        # comes from (the agency's drawing, our station data, else an estimate from a place's name) and its street
        # context
        conf = {"official": "official", "exact": "osm"}
        out["stations"] = [{"name": s["name"], "lon": round(s["lon"], 5), "lat": round(s["lat"], 5),
                            "conf": conf.get(s.get("confidence"), "estimate"), "km": None, "x": [], "pos": None}
                           for s in c.get("stations") or [] if s.get("lon") is not None]
        if line_id and (CONTEXT_SRC / f"{line_id}.json").exists():
            out["context"] = CONTEXT.format(id=line_id)
        return out
    r5 = lambda v: round(v, 5)  # noqa: E731

    def box(pts):
        xs, ys = [q[0] for q in pts], [q[1] for q in pts]
        return [r5(min(xs)), r5(min(ys)), r5(max(xs)), r5(max(ys))]
    out["track"] = parts(c.get("track") or [])
    # the OpenStreetMap route of the open stretch the drawing replaced (corridor_lines.merge): drawn as open
    out["open"] = parts(c.get("open") or [])
    out["stations"] = [{"name": s["name"], "lon": r5(s["lon"]), "lat": r5(s["lat"]), "conf": s.get("confidence"),
                        "km": s.get("chainage_km"), "x": s.get("interchange") or [],
                        "pos": s.get("position_source")} for s in c.get("stations") or []]
    out["marks"] = [{"id": m.get("id"), "kind": m.get("kind"), "name": m.get("name"), "lon": r5(m["lon"]),
                     "lat": r5(m["lat"]), "km": m.get("chainage_km"), "on_line": m.get("on_line")}
                    for m in c.get("marks") or [] if m.get("kind") in ("ramp", "depot")]  # a package boundary: its tick
    out["packages"] = []
    for k in c.get("packages") or []:
        pts = k.get("coords") or []
        if len(pts) < 2:
            continue
        out["packages"].append({"code": k["code"], "title": k.get("title"), "from": k.get("from"), "to": k.get("to"),
                                "km": k.get("drawn_km"), "record_km": k.get("tender_km"),
                                "contractor": k.get("contractor"), "stations": k.get("stations") or [],
                                "kind": k.get("kind"), "bbox": box(pts),
                                "ends": [[r5(pts[0][0]), r5(pts[0][1])], [r5(pts[-1][0]), r5(pts[-1][1])]],
                                "parts": parts([pts])})
    if line_id and (CONTEXT_SRC / f"{line_id}.json").exists():
        out["context"] = CONTEXT.format(id=line_id)
    return out


def min_row(r: dict, a: dict, c: dict) -> dict:
    st = c["status"]
    cst = a.get("cost") or {}
    return {
        "id": r["public_id"], "agency": r["agency"], "system": a["system"], "city": a["city"], "state": a["state"],
        "cat": metro_category(r["agency"]),  # 2.7: map filter, "metro" | "fast" (Namo Bharat RRTS)
        "name": r.get("name"), "corp": a["corp"], "status": st["key"], "status_text": st["label_long"],
        "open_km": a.get("open_km"), "open_basis": a.get("open_basis"), "open_tier": a.get("open_tier"),  # 2.33
        "length_km": a.get("length_km"), "stations": a.get("stations"),
        "late_by_days": st["late_by_days"], "target": None if _done(a) else a.get("target"),
        "cost_cr": (cst.get("latest") or {}).get("cost_cr"), "cost_scope": cst.get("scope"),
        "progress_pct": None if _done(a) else a.get("progress_pct"), "lon": r.get("centroid_lon"), "lat": r.get("centroid_lat"),
        "progress_part": None if _done(a) else a.get("progress_part"),  # 2.33: the phase a work-done figure covers
        "bbox": r.get("bbox"), "route": a.get("route"), "dq": c["data_quality"]["flagged"], "parent": a.get("parent"),
        "verified": a.get("status") != "not_confirmed",
        "target_passed": st.get("target_passed", False),  # 2.13: the target shown is in the past, line not fully open
        "packages": len(c["metro"].get("packages") or []),  # 2.13: contract packages on the card
        "ms": MS.summary(c.get("milestones")),  # milestone tracker summary (docs/milestones.md)
    }


def lines_geojson(rows: list[dict], cards: dict[str, dict], tol: float = 1e-4, dec: int = 5) -> dict:
    feats = []
    for r in rows:
        if not r.get("geometry"):
            continue
        g = geo.simplify_lines(json.loads(r["geometry"]), tol, dec)
        if g is None:
            continue
        c = cards[r["id"]]
        a = c["raw"]
        feats.append({"type": "Feature", "properties": {
            "id": r["public_id"], "name": r.get("name"), "status": c["status"]["key"],
            "late": 1 if c["status"]["late"] else 0 if c["status"]["late"] is False else None, "agency": r["agency"],
            "cat": metro_category(r["agency"]), "system": a["system"], "city": a["city"], "route": a.get("route")},
            "geometry": g})
    return {"type": "FeatureCollection", **ODBL, "features": feats}


def stations_geojson(stations: list[dict], pid_of: dict[str, str], cat_of: dict[str, str] | None = None) -> dict:
    """`cat` (2.7): "fast" when every line through the station is a fast train (Namo Bharat RRTS), else "metro"."""
    feats = []
    for s in sorted(stations, key=lambda s: s["id"]):
        lines = [pid_of[l] for l in db.loads(s["lines"], []) if l in pid_of]
        if not lines:
            continue
        cats = {(cat_of or {}).get(l, "metro") for l in lines}
        feats.append({"type": "Feature", "id": s["id"], "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]},
                      "properties": {"name": s["name"], "name_hi": s.get("name_hi"), "lines": lines,
                                     "system": s["system"], "status": s["status"],
                                     "cat": "fast" if cats == {"fast"} else "metro"}})
    return {"type": "FeatureCollection", **ODBL, "features": feats}


def _dump(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")


# ---------------------------------------------------------------------------
# contract awards from the metro corporations' own pages (metro_facts field "award", contract 2.9)
# ---------------------------------------------------------------------------

AWARD_WHAT_MAX = 200


def award_rows(conn, cat: mc.Catalogue) -> list[dict]:
    """One row per verified official award fact, newest first: who got which work, when, for how much (when the
    page publishes it), on which line / project / system, with the page it was read from."""
    from .metro_corp_tenders import DOC_SOURCE
    docs = {d["id"]: d for d in ms.docs(conn, DOC_SOURCE)}
    out = []
    for f in conn.execute(select(ms.metro_facts).where(ms.metro_facts.c.field == "award",
                                                       ms.metro_facts.c.verified.is_(True),
                                                       ms.metro_facts.c.tier == "official")).mappings().all():
        v = json.loads(f["value"]) if f["value"] else {}
        kind, _, key = f["subject"].partition(":")
        line = cat.lines.get(key) if kind == "line" else None
        proj = cat.projects.get(key) if kind == "project" else None
        sysk = line.system if line else proj.system if proj else key
        sysm = cat.systems.get(sysk)
        if sysm is None or not v.get("contractor"):
            continue
        d = docs.get(f["doc_id"]) or {}
        what = (v.get("text") or "").strip().strip("“”\"'").strip()
        amount = v.get("amount_inr")
        out.append({
            "id": f["id"], "date": v.get("date"), "date_kind": v.get("date_kind"), "contractor": v["contractor"],
            "what": what if len(what) <= AWARD_WHAT_MAX else what[:AWARD_WHAT_MAX - 1].rstrip() + "…",
            "value_inr": amount, "value_cr": round(amount / 1e7, 2) if amount else None,
            "value_basis": v.get("basis"), "incl_gst": v.get("incl_gst"), "ref_no": v.get("ref_no"),
            "scope": kind, "line": line.public_id(cat) if line else None,
            "project": proj.key if proj else None, "project_name": proj.name if proj else None,
            "project_as_written": v.get("project"), "system": sysm.key, "system_name": sysm.name, "city": sysm.city,
            "corp": sysm.corp,
            "source": {"source": "corp_tenders", "tier": "official", "url": f["source_url"], "title": d.get("title"),
                       "date": (d.get("last_seen_at") or f["published_at"] or "")[:10] or None, "fact_id": f["id"]},
        })
    out.sort(key=lambda r: (r["date"] or "", r["id"]), reverse=True)
    return out


def line_awards(awards: list[dict], public_id: str, a: dict, cat: mc.Catalogue) -> tuple[list[dict], dict]:
    """(awards on this line, {project, system}: how many more are recorded for its projects and its whole system)."""
    own = [x for x in awards if x["line"] == public_id]
    projects = {p["key"] for p in (a.get("projects") or []) if p.get("key")}
    wider = {"project": sum(1 for x in awards if x["scope"] == "project" and x["project"] in projects),
             "system": sum(1 for x in awards if x["scope"] == "system" and x["system"] == a.get("system"))}
    return own, wider


def package_row(p: dict, cat: mc.Catalogue) -> dict:
    """A package (metro_packages) in its exported shape, with plain labels for its kind and status."""
    out = mp.public(p, cat)
    out["kind_label"] = plain.t(f"metro.package.kind.{p['kind']}")
    out["status_label"] = plain.t(f"metro.package.status.{p['status']}")
    return out


def link_awards(awards: list[dict], packages: list[dict]) -> None:
    """Each award row says which lines it is attached to and whether it is a line package (2.13): `lines` (public
    ids; the package's lines, else the single line the row names) and `package` {id, code, kind} or None. Routine
    awards (supplies, AMC, housekeeping ...) keep `package` None and stay at corporation / project level."""
    by_award = {p["award_id"]: p for p in packages if p.get("award_id")}
    for x in awards:
        p = by_award.get(x["id"])
        x["package"] = {"id": p["id"], "code": p["code"], "kind": p["kind"]} if p else None
        x["lines"] = list(p["lines"]) if p and p["lines"] else ([x["line"]] if x.get("line") else [])


def packages_file(packages: list[dict], line_ids: set[str], today: date) -> dict:
    by_line: dict[str, list[str]] = defaultdict(list)
    for p in packages:
        for l in p["lines"]:
            if l in line_ids:
                by_line[l].append(p["id"])
    return {"contract_version": contract_version(), "generated_at": _iso_now(), "today": today.isoformat(),
            "count": len(packages), "kinds": list(mp.KINDS), "statuses": list(mp.STATUSES),
            "by_status": dict(Counter(p["status"] for p in packages)),
            "by_tier": dict(Counter((p.get("source") or {}).get("tier") or "official" for p in packages)),  # 2.28
            "unattached": sum(1 for p in packages if not p["lines"]),
            "by_line": dict(sorted(by_line.items())), "rows": packages}


def awards_file(awards: list[dict], today: date) -> dict:
    by_city = Counter(x["city"] for x in awards)
    pages: dict[str, dict] = {}
    for x in awards:
        u = x["source"]["url"]
        pg = pages.setdefault(u, {"url": u, "title": x["source"]["title"], "read_on": x["source"]["date"],
                                  "corp": x["corp"], "rows": 0, "with_value": 0})
        pg["rows"] += 1
        pg["with_value"] += bool(x["value_inr"])
    return {"contract_version": contract_version(), "generated_at": _iso_now(), "today": today.isoformat(),
            "count": len(awards), "cities": [{"city": c, "count": n} for c, n in sorted(by_city.items())],
            "sources": sorted(pages.values(), key=lambda p: p["url"]), "rows": awards}


def build(eng, today: date | None = None, cat: mc.Catalogue | None = None) -> dict[str, object]:
    """{relative path: object | bytes} for every metro file (empty when no metro lines are in the registry)."""
    cat = cat or mc.cached()
    today = today or datetime.now(IST).date()
    with eng.connect() as conn:
        from sqlalchemy import inspect
        have = set(inspect(conn).get_table_names())
        if "metro_snapshots" not in have:
            return {}
        rows = [registry._row_out(r._mapping) for r in conn.execute(
            select(db.registry_projects).where(db.registry_projects.c.agency.in_(("metro", "rrts")),
                                               db.registry_projects.c.present.is_(True))
            .order_by(db.registry_projects.c.id)).fetchall()]
        if not rows:
            return {}
        ev = defaultdict(list)
        for e in conn.execute(select(db.events).where(db.events.c.item_type == "registry",
                                                      db.events.c.item_id.in_([r["id"] for r in rows]))).mappings().all():
            ev[e["item_id"]].append(dict(e))
        # data.gov.in (OGD) facts linked 1:1 to metro / RRTS lines (sources/datagov.py), with their label and link
        from . import datagov as _dg
        for _rid, _evs in _dg.card_events(conn, {r["public_id"]: r["id"] for r in rows}, with_costs=True).items():
            ev[_rid].extend(_evs)
        hist = {r["id"]: _hist(conn, r["id"]) for r in rows}
        stations = [dict(s) for s in conn.execute(select(ms.metro_stations)).mappings().all()]
        awards = award_rows(conn, cat)
        raw_held: set[str] = set()  # names withheld in a row: withheld in every other row and string too (metro_names)
        packages = [package_row(p, cat) for p in mp.load(conn, cat, raw_held, today)]
        held = mn.Held(mn.raw_names(conn) | raw_held, " ".join([*(l.name for l in cat.lines.values()),
                                                                *(p.name for p in cat.projects.values()),
                                                                *(s["name"] or "" for s in stations)]))
        mn.withhold(packages, awards, held)
        tenders_by_line = mm.linked_tenders(conn, today)
        snaps = conn.execute(select(ms.metro_snapshots.c.snapshot_date).order_by(ms.metro_snapshots.c.snapshot_date)).fetchall()
        osm = conn.execute(select(ms.metro_osm).where(ms.metro_osm.c.status == "ok")
                           .order_by(ms.metro_osm.c.fetched_at.desc()).limit(1)).first()
        src_rows = conn.execute(select(db.source_status).where(db.source_status.c.source.like("metro_%"))).fetchall()
        doc_counts = _doc_counts(conn)
        fact_counts = _fact_counts(conn)
    freshness = {"last_snapshot_date": snaps[-1][0] if snaps else None, "first_snapshot_date": snaps[0][0] if snaps else None,
                 "snapshot_days": len({s[0] for s in snaps}),
                 "osm": {"fetched_at": osm.fetched_at, "osm_base": osm.osm_base, "sha256": osm.sha256} if osm else None}
    freshness["text"] = plain.t("metro.freshness", date=plain.fmt_date(freshness["last_snapshot_date"])) \
        if freshness["last_snapshot_date"] else None
    by_line = defaultdict(list)
    for s in stations:
        for lid in db.loads(s["lines"], []):
            by_line[lid].append(s)
    # a line drawn as a corridor (corridor_lines.py) with no stations on OpenStreetMap: the drawing's stations
    from .. import corridor_lines
    drawn = corridor_lines.load()
    for r in rows:
        lid = r["native_id"]
        if (r.get("attrs") or {}).get("route") == "corridor" and not by_line.get(lid) and drawn.get(lid):
            for s in corridor_lines.as_stations(lid, drawn[lid]):
                s = {**s, "system": (r.get("attrs") or {}).get("system"), "lines": db.dumps([lid])}
                stations.append(s)
                by_line[lid].append(s)
    cards = {}
    files: dict[str, object] = {}
    pid_of = {}
    for r in rows:
        a = r.get("attrs") or {}
        pid_of[a.get("line_id") or r["native_id"]] = r["public_id"]
        c = card(r, a, hist[r["id"]], ev.get(r["id"], []), by_line.get(r["native_id"], []), cat, today, freshness)
        c["metro"]["awards"], c["metro"]["awards_wider"] = line_awards(awards, r["public_id"], a, cat)
        c["metro"]["packages"] = mp.for_line(packages, r["public_id"])  # 2.13: civil / depot / systems / trains
        # where it stands, step by step (milestones.py, mode "metro")
        c["milestones"] = mm.block(a, awards=mm.line_awards_for_ms(a, c["metro"]["awards"], awards),
                                   tenders=tenders_by_line.get(r["public_id"], []))
        cards[r["id"]] = c
        files[CARD.format(id=r["public_id"])] = c
        ctx = ((c["metro"].get("route") or {}).get("corridor") or {}).get("context")
        if ctx and ctx not in files:  # the streets around a line mapped station by station (corridor_mapped.py)
            files[ctx] = json.loads((CONTEXT_SRC / Path(ctx).name).read_text(encoding="utf-8"))
    # style v2: a picture of each contract package of a drawn line, for captions and stories (corridor_style2.py);
    # the card lists them (route.corridor.pictures)
    from .. import corridor_style2 as S2
    with_ctx = {r["native_id"]: cards[r["id"]] for r in rows
                if ((cards[r["id"]]["metro"].get("route") or {}).get("corridor") or {}).get("context")}
    for native, pics in S2.export_pictures(set(with_ctx), CONTEXT_SRC, log=_LOG.info).items():
        names = {}
        for code, png in pics.items():
            rel = S2.PICTURES.format(name=f"{native}-{S2.slug(code)}")
            files[rel] = png
            names[code] = rel
        with_ctx[native]["metro"]["route"]["corridor"]["pictures"] = names
    order = sorted(rows, key=lambda r: ((r.get("attrs") or {}).get("city") or "", r.get("name") or ""))
    mins = [min_row(r, r.get("attrs") or {}, cards[r["id"]]) for r in order]
    files[LINES_MIN] = {"contract_version": contract_version(), "generated_at": _iso_now(), "count": len(mins), "rows": mins}
    data = _dump(lines_geojson(rows, cards))
    if len(data) > GEO_MAX_BYTES:
        data = _dump(lines_geojson(rows, cards, 4e-4, 4))
    files[GEO_LINES] = data
    files[GEO_STATIONS] = _dump(stations_geojson(stations, pid_of, {r["public_id"]: metro_category(r["agency"]) for r in rows}))
    link_awards(awards, packages)
    files[AWARDS] = awards_file(awards, today)
    files[PACKAGES] = packages_file(packages, {m["id"] for m in mins}, today)
    files[INDEX] = build_index(rows, cards, mins, cat, freshness, src_rows, doc_counts, fact_counts,
                               {GEO_LINES: len(files[GEO_LINES]), GEO_STATIONS: len(files[GEO_STATIONS])}, today)
    files[INDEX]["files"]["awards"] = AWARDS
    files[INDEX]["totals"]["awards"] = len(awards)
    files[INDEX]["files"]["packages"] = PACKAGES
    files[INDEX]["totals"]["packages"] = len(packages)
    for rel in [k for k, v in files.items() if not isinstance(v, (bytes, bytearray))]:
        files[rel] = mn.scrub_tree(files[rel], held)
    return files


def _doc_counts(conn) -> dict:
    from sqlalchemy import func
    return dict(conn.execute(select(ms.metro_documents.c.source, func.count()).group_by(ms.metro_documents.c.source)).fetchall())


def _fact_counts(conn) -> dict:
    from sqlalchemy import func
    out = defaultdict(lambda: {"facts": 0, "verified": 0})
    for src, ver, n in conn.execute(select(ms.metro_facts.c.source, ms.metro_facts.c.verified, func.count())
                                    .group_by(ms.metro_facts.c.source, ms.metro_facts.c.verified)).fetchall():
        out[src]["facts"] += n
        if ver:
            out[src]["verified"] += n
    return dict(out)


def build_index(rows, cards, mins, cat, freshness, src_rows, doc_counts, fact_counts, geo_sizes, today) -> dict:
    by_status = Counter(m["status"] for m in mins)
    by_kind = Counter(m["agency"] for m in mins)
    by_city: dict[str, dict] = {}
    for m in mins:
        c = by_city.setdefault(m["city"], {"city": m["city"], "state": m["state"], "lines": 0, "by_status": Counter(),
                                           "late": 0, "open_km": 0.0, "open_km_approx": 0.0, "open_unknown": 0})
        c["lines"] += 1
        c["by_status"][m["status"]] += 1
        c["late"] += 1 if (m["late_by_days"] or 0) > 0 else 0
        # 2.33: the running length is each running line's open km (a fully open line counts its whole length, a
        # partly open one the sections a source says opened: metro_registry.open_length); the part measured on
        # OpenStreetMap or stated only by news (no official figure held) is counted and said ("about"); a running line
        # with no length and no open figure anywhere adds nothing and is counted in open_unknown
        if m["status"] in ("fully_open", "partly_open"):
            c["open_km"] += m["open_km"] or 0
            if m.get("open_basis") == "osm" or m.get("open_tier") == "news":
                c["open_km_approx"] += m["open_km"] or 0
            if not m["open_km"]:
                c["open_unknown"] += 1
    late = [m["late_by_days"] for m in mins if (m["late_by_days"] or 0) > 0]
    attrs = [r.get("attrs") or {} for r in rows]
    cov = {
        "lines": len(rows),
        "sanction_date": sum(1 for a in attrs if any(s.get("date") for s in a.get("sanctioned") or [])),
        "sanction_cost": sum(1 for a in attrs if a.get("cost")),
        "revised_cost": sum(1 for a in attrs if (a.get("cost") or {}).get("revised")),
        "target_date": sum(1 for a in attrs if a.get("target")),
        "progress": sum(1 for a in attrs if a.get("progress_pct") is not None),
        "length": sum(1 for a in attrs if a.get("length_km")),
        "stations": sum(1 for a in attrs if a.get("stations")),
        "geometry": dict(Counter(a.get("route") or "none" for a in attrs)),
    }
    systems = []
    for s in cat.systems.values():
        ms_ = [m for m in mins if m["system"] == s.key]
        if not ms_:
            continue
        systems.append({"key": s.key, "name": s.name, "city": s.city, "state": s.state, "corp": s.corp,
                        "corp_long": s.corp_long, "kind": s.kind, "lines": len(ms_),
                        "by_status": dict(Counter(m["status"] for m in ms_))})
    sources = []
    for r in sorted(src_rows, key=lambda r: r.source):
        sources.append({"key": r.source, "status": r.status, "detail": r.detail, "checked_at": r.checked_at,
                        "documents": doc_counts.get(r.source, 0),
                        "facts": fact_counts.get(ms.doc_source_key(r.source), {}).get("facts", 0),
                        "verified_facts": fact_counts.get(ms.doc_source_key(r.source), {}).get("verified", 0)})
    return {
        "contract_version": contract_version(), "generated_at": _iso_now(), "today": today.isoformat(),
        "freshness": freshness,
        "totals": {"lines": len(mins), "by_kind": dict(by_kind),
                   "by_status": {k: by_status.get(k, 0) for k in mr.STATUS_KEYS},
                   # 2.7: map filter categories (metro; fast = Namo Bharat RRTS), all and with a mapped route
                   "by_cat": dict(Counter(m["cat"] for m in mins)),
                   "by_cat_drawn": dict(Counter(m["cat"] for m in mins if m["route"] and m["route"] != "none"))},
        "late": {"count": len(late), "median_days": statistics.median(late) if late else None,
                 "caveat_key": "metro.late.caveat", "caveat": plain.t("metro.late.caveat")},
        "coverage": cov,
        "statuses": [{"key": k, "label": plain.t(f"metro.status.{k}")} for k in mr.STATUS_KEYS],
        "cities": [{**c, "by_status": dict(c["by_status"]), "open_km": round(c["open_km"], 2),
                    "open_km_approx": round(c["open_km_approx"], 2)}
                   for c in sorted(by_city.values(), key=lambda c: c["city"])],
        "systems": systems, "sources": sources,
        "milestones": {"model": MS.MODEL_VERSION, "mode": mm.MODE, "steps": list(MS.MODES[mm.MODE]),
                       "reached": dict(Counter((m.get("ms") or {}).get("reached") or "none" for m in mins)),
                       "next": dict(Counter((m.get("ms") or {}).get("next") or "none" for m in mins))},
        "geometry": {**ODBL, "note": plain.t("geo.note.metro_osm")},
        "files": {"lines_min": LINES_MIN, "card": CARD, "geo": {"lines": {"path": GEO_LINES, "bytes": geo_sizes[GEO_LINES]},
                                                               "stations": {"path": GEO_STATIONS, "bytes": geo_sizes[GEO_STATIONS]}}},
    }


# ---------------------------------------------------------------------------
# write + check
# ---------------------------------------------------------------------------

def index_entry(files: dict) -> dict:
    """`index.files.metro` of the main index.json."""
    idx = files[INDEX]
    return {"index": INDEX, "lines_min": LINES_MIN, "card": CARD, "awards": AWARDS, "packages": PACKAGES,
            "lines": idx["totals"]["lines"],
            "geo": idx["files"]["geo"], "licence_geometry": ODBL["licence"], "attribution": ODBL["attribution"]}


def build_files(db_path: Path | None = None, today: date | None = None) -> dict[str, object]:
    from .. import export
    if db_path is None:
        db_path = export._sqlite_path(config.DB_URL)
    eng = export.snapshot_engine(db_path)
    ms.metadata.create_all(eng)  # an older DB copy without the metro tables: nothing to export
    return build(eng, today=today)


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _encode(obj) -> bytes:
    if isinstance(obj, (bytes, bytearray)):
        return bytes(obj)
    from .. import export
    return json.dumps(export._clean(plain.annotate(obj)), ensure_ascii=False, separators=(",", ":"),  # 2.19
                      default=str).encode("utf-8")


def remove_stale(out_dir: Path, files: dict) -> int:
    keep = {Path(rel).name for rel in files if rel.startswith(DIR + "/lines/")}
    removed = 0
    for p in (Path(out_dir) / DIR / "lines").glob("*.json"):
        if p.name not in keep:
            p.unlink()
            removed += 1
    return removed


def write(files: dict, out_dir: Path) -> dict:
    sizes = {}
    for rel, obj in files.items():
        if rel == INDEX:
            continue
        data = _encode(obj)
        _write_atomic(out_dir / rel, data)
        sizes[rel] = len(data)
    removed = remove_stale(out_dir, files)
    data = _encode(files[INDEX])
    _write_atomic(out_dir / INDEX, data)
    sizes[INDEX] = len(data)
    return {"sizes": sizes, "removed_cards": removed}


def check(out_dir: Path) -> list[str]:
    import re
    errs = []
    p = Path(out_dir) / INDEX
    if not p.exists():
        return []
    try:
        idx = json.loads(p.read_text(encoding="utf-8"))
        mn = json.loads((Path(out_dir) / LINES_MIN).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"metro: cannot read {exc}"]
    if mn.get("count") != len(mn.get("rows", [])):
        errs.append("metro/lines.min: count does not match rows")
    if sum(idx["totals"]["by_status"].values()) != mn.get("count"):
        errs.append("metro/index totals.by_status does not add up")
    ids = set()
    for r in mn.get("rows", []):
        miss = [k for k in MIN_KEYS if k not in r]
        if miss:
            errs.append(f"metro/lines.min[{r.get('id')}]: missing {miss}")
            break
        if r["status"] not in mr.STATUS_KEYS:
            errs.append(f"metro/lines.min[{r['id']}]: bad status {r['status']!r}")
        if not re.fullmatch(r"(metro|rrts)-[a-z0-9]+(?:-[a-z0-9]+)*", r["id"]):
            errs.append(f"metro/lines.min[{r['id']}]: bad id")
        if r.get("cat") not in ("metro", "fast"):
            errs.append(f"metro/lines.min[{r['id']}]: cat {r.get('cat')!r} is not metro / fast")
        ids.add(r["id"])
    cards = {q.stem for q in (Path(out_dir) / DIR / "lines").glob("*.json")}
    if ids - cards:
        errs.append(f"metro: {len(ids - cards)} lines have no card")
    if cards - ids:
        errs.append(f"metro: {len(cards - ids)} stale cards")
    for pid in sorted(ids)[:: max(1, len(ids) // 40)]:
        c = json.loads((Path(out_dir) / DIR / "lines" / f"{pid}.json").read_text(encoding="utf-8"))
        miss = [k for k in CARD_KEYS if k not in c]
        if miss:
            errs.append(f"metro/lines/{pid}.json: missing {miss}")
        if not isinstance(c.get("milestones"), dict):
            errs.append(f"metro/lines/{pid}.json: no milestones block")
        else:
            errs += [f"metro/lines/{pid}.json: {e}" for e in MS.check(c["milestones"])]
    aw = Path(out_dir) / AWARDS
    if aw.exists():
        try:
            a = json.loads(aw.read_text(encoding="utf-8"))
            if a.get("count") != len(a.get("rows", [])):
                errs.append("metro/awards: count does not match rows")
        except ValueError as exc:
            errs.append(f"metro/awards: {exc}")
    for g in (GEO_LINES, GEO_STATIONS):
        q = Path(out_dir) / g
        if not q.exists():
            errs.append(f"{g}: missing")
        elif q.stat().st_size > GEO_MAX_BYTES:
            errs.append(f"{g}: over {GEO_MAX_BYTES} bytes")
    return errs


def main(out_dir: str | None = None, *, db_path: str | None = None, today: date | None = None) -> dict:
    out = Path(out_dir or config.CITIZEN_OUT)
    files = build_files(Path(db_path) if db_path else None, today=today)
    if not files:
        return {"out": str(out), "lines": 0, "note": "no metro lines in the registry (run `tracker metro snapshot`)"}
    w = write(files, out)
    errs = check(out)
    if errs:
        print("metro contract check failed:\n  " + "\n  ".join(errs[:20]), file=sys.stderr)
    return {"out": str(out), "lines": files[LINES_MIN]["count"], "removed_cards": w["removed_cards"],
            "files": {k: v for k, v in w["sizes"].items() if not k.startswith(DIR + "/lines/")},
            "cards_bytes": sum(v for k, v in w["sizes"].items() if k.startswith(DIR + "/lines/")), "errors": errs}
