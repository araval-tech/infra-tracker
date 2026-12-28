"""Citizen export for rail (contract 2.2 `rail/` section): app/public/data/rail/ + app/public/data/geo/rail.geojson.

    rail/index.json            freshness, counts (agency, kind, status, state), late and cost-revision totals,
                               source coverage, file map, attribution
    rail/projects.min.json     one compact row per rail project
    rail/projects/<id>.json    one card per project, the same shape as the NHAI cards (status, data_quality, plain
                               {what, where, who, cost, when}, facts, history, events, geometry, source) plus
                               `sources` (every fact with its source, quote and whether the quote was found verbatim),
                               `cost_lineage` and `geometry_info` (exact | approximate)
    geo/rail.geojson           routes: OSM corridors (`approximate: false`) and approximate station-to-station lines
                               (`approximate: true`)

Called by citizen_export.build (files are returned, written by citizen_export.write); `check(out_dir)` validates.
Ids: `rail-<zone>-<slug>` (zone `ir` when no source names it), `hsr-nhsrcl-…`, `dfc-dfccil-…`.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timezone

from sqlalchemy import func, select

from .. import db, geo, milestones, plain
from ..map_category import rail_category
from . import rail_common as rc
from . import rail_plain as rp

AGENCY_ORDER = ("rail", "hsr", "dfc")
DIR = "rail"
GEO_PATH = "geo/rail.geojson"
GEO_MAX_BYTES = 5_000_000
STATUS_OLD_DAYS = 548  # ~18 months
CARD_KEYS = ("contract_version", "id", "registry_id", "agency", "agency_label", "native_id", "name", "status",
             "data_quality", "plain", "facts", "history", "events", "geometry", "centroid", "bbox", "source", "sources",
             "cost_lineage", "geometry_info", "linked_project", "milestones")
MIN_KEYS = ("id", "agency", "name", "kind", "status", "late_by_days", "state", "states", "districts", "zone",
            "length_km", "cost_cr", "sanctioned_cr", "latest_cr", "revision_pct", "target_completion",
            "commissioned_km", "progress_pct", "lon", "lat", "bbox", "route", "approximate", "ms")


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def _r(v, n=2):
    return None if v is None else round(v, n)


def load(conn) -> list[dict]:
    from ..registry import _row_out
    rows = conn.execute(select(db.registry_projects).where(db.registry_projects.c.agency.in_(rc.AGENCIES),
                                                           db.registry_projects.c.present.is_(True))
                        .order_by(db.registry_projects.c.id)).fetchall()
    out = []
    for r in rows:
        d = _row_out(r._mapping)
        a = d.get("attrs") or {}
        d.update({k: a.get(k) for k in ("kind", "zone", "sections", "progress_items", "states_partly", "commissioned_km",
                                        "sanction_fy", "budget_fy",
                                        "sanction_date", "approving_body", "sanctioned_cost_inr", "latest_cost_inr",
                                        "latest_cost_as_of", "expenditure_inr", "late", "flagship", "dpr_agency",
                                        "length_tentative")})
        d.update({k: a.get(k) for k in ("status", "sanctioned", "combined", "latest_cost", "target", "expenditure",
                                        "combined_estimate", "length")})
        d["target_completion"] = d.get("scheduled_completion_date")
        d["executing_agency"] = d.get("piu")
        d["geometry_info"] = a.get("geometry")
        out.append(d)
    return out


def states_from_route(geom: dict | None, index) -> list[str]:
    """The states a mapped route runs through, by name (the parts of a mapped route come in no set order). Only for a real mapped route (never a straight
    "approximate" line, which can cut across a state the railway does not enter). A state counts when at least two
    points of the line fall in it, so a vertex on a border does not add a neighbour."""
    hits: dict[str, int] = {}
    for part in geo.line_parts(geom):
        for pt in part:
            name = index.lookup(list(pt[:2]))
            if name:
                hits[name] = hits.get(name, 0) + 1
    return sorted(s for s, n in hits.items() if n >= 2)


def fill_states_from_map(conn, rows: list[dict]) -> int:
    """Rows with no state published but a real mapped route get their states from the map (`state_source: "map"`)."""
    todo = [r for r in rows if not r.get("states") and r.get("geometry")
            and (r.get("geometry_info") or {}).get("approximate") is False]
    if not todo:
        return 0
    from .nhai_datalake import load_snapshot, state_name
    payload = load_snapshot(conn, "tbl_india_state_boundary")
    if not payload:
        return 0
    index = geo.AreaIndex([(state_name(f.get("properties") or {}), f.get("geometry")) for f in payload.get("features", [])])
    n = 0
    for r in todo:
        states = states_from_route(json.loads(r["geometry"]) if isinstance(r["geometry"], str) else r["geometry"], index)
        if states:
            r["states"], r["state_source"] = states, "map"
            n += 1
    return n


def expected_opening(facts: list[dict]) -> dict | None:
    """The newest official statement of when trains are expected to start (a `ms` fact on the "sections open" step
    with an `expected` date): shown as the date tile when no completion target is published, so the tile does not
    say "not known" beside a step that gives a date."""
    best = None
    for f in facts:
        v = f.get("value") if isinstance(f.get("value"), dict) else {}
        if f.get("field") != "ms" or v.get("step") != "sections_open" or v.get("state") == "done" or not v.get("expected"):
            continue
        if f.get("quote_verified") is False or not f.get("source_url"):
            continue
        if best is None or (f.get("as_of") or "") > (best.get("as_of") or ""):
            best = f
    if not best:
        return None
    return {"date": best["value"]["expected"], "as_of": best.get("as_of"), "source": best.get("source"),
            "source_label": rp.source_label(best.get("source")), "url": best.get("source_url"),
            "quote": best.get("evidence")}


def recompute_late(r: dict, today: date) -> None:
    """Late against today's date (the snapshot stored it against the snapshot date)."""
    from ..dates import to_date
    t = to_date(r.get("target_completion"))
    if t is None or r.get("status_key") in ("commissioned", "not_published", "dropped", *rp.NOT_APPROVED):
        r["late"], r["late_by_days"] = None, None
        return
    end = date(t.year + (t.month == 12), (t.month % 12) + 1, 1) if t.precision == "month" else t
    days = (today - end).days
    r["late"], r["late_by_days"] = (True, days) if days > 0 else (False, 0)


def dq_flags(r: dict, facts: list[dict], today: date) -> list[dict]:
    out = []
    from ..dates import to_date
    st = r.get("status") or {}
    d = to_date(st.get("as_of"))
    if d and (today - d).days > STATUS_OLD_DAYS and r.get("status_key") not in ("commissioned",):
        out.append({"flag": "status_old", **rp.item("rail.dq.status_old", date=rp.fmt_date(st.get("as_of")))})
    kms = sorted({round(f["value"], 1) for f in facts if f["field"] == "length_km" and f["source_kind"] == "official"
                  and isinstance(f["value"], (int, float))})
    if len(kms) > 1 and kms[-1] > kms[0] * 1.15 + 2:
        out.append({"flag": "length_differs", **rp.item("rail.dq.length_differs", kms=", ".join(rp.fmt_km(k) for k in kms))})
    lists = {f["value"] for f in facts if f["field"] == "list_status"}
    if {"completed", "taken_up"} <= lists and r.get("status_key") == "commissioned":
        newest_taken = max((f["as_of"] or "" for f in facts if f["field"] == "list_status" and f["value"] == "taken_up"), default="")
        newest_done = max((f["as_of"] or "" for f in facts if f["field"] == "list_status" and f["value"] == "completed"), default="")
        if newest_taken and newest_taken >= newest_done:
            out.append({"flag": "lists_conflict", **rp.item("rail.dq.lists_conflict")})
    rep = [f["value"] for f in facts if f["field"] == "reported_cost_cr" and isinstance(f["value"], (int, float)) and f["value"] > 0]
    if rep and max(rep) > 2 * min(rep):
        out.append({"flag": "cost_spread", **rp.item("rail.dq.cost_spread", low=rp.fmt_cr(min(rep)), high=rp.fmt_cr(max(rep)))})
    for f in facts:
        # MoSPI's report printed a date of completion that cannot be one (sources/mospi_transit.current_doc): say so,
        # and that the page does not use it
        if f["field"] != "report_date_set_aside" or not isinstance(f["value"], dict):
            continue
        v = f["value"]
        bad = v.get("revised") or v.get("original")
        ref = {"before_start": v.get("start"), "at_start": v.get("start"),
               "before_approval": v.get("approval")}.get(v.get("why"))
        if bad and ref:
            out.append({"flag": "report_date_set_aside",
                        **rp.item(f"rail.dq.report_date_{v['why']}", date=rp.fmt_date(bad), ref=rp.fmt_date(ref))})
    unv = sum(1 for f in facts if f["source_kind"] == "official" and f["quote_verified"] is False)
    if unv:
        out.append({"flag": "unverified_quotes", **rp.item("rail.dq.unverified_quotes", n=unv)})
    return out


def _facts_by_project(conn) -> dict[str, list[dict]]:
    out = defaultdict(list)
    for f in conn.execute(select(rc.rail_facts)).mappings().all():
        d = dict(f)
        d["value"] = db.loads(d["value"])
        d["data"] = db.loads(d.get("data"), {}) or {}
        out[d["project_key"]].append(d)
    return out


_SHOWN_FIELDS = ("name", "length_km", "states", "districts", "zone", "executing_agency", "approving_body",
                 "sanction_date", "sanction_fy", "budget_fy", "sanctioned_cost_cr", "combined_sanctioned_cost_cr", "combined_reported_cost_cr",
                 "completion_cost_cr",
                 "reported_cost_cr", "revised_cost_cr", "original_cost_cr", "target_completion", "list_status",
                 "section", "commissioned_km", "combined_commissioned_km", "progress_item", "progress_pct", "expenditure_cr", "outlay_cr",
                 "status_text", "milestone", "land_note")


def sources_block(facts: list[dict]) -> list[dict]:
    """Every fact behind the card, newest first, grouped by document."""
    by_doc: dict[str, dict] = {}
    for f in sorted(facts, key=lambda f: (f.get("as_of") or "", f["id"]), reverse=True):
        if f["field"] not in _SHOWN_FIELDS:
            continue
        key = f.get("doc_id") or f.get("source_url") or f["source"]
        d = by_doc.setdefault(key, {"source": f["source"], "label": rp.source_label(f["source"]),
                                    "kind": f["source_kind"], "url": f.get("source_url"), "title": f.get("source_title"),
                                    "date": f.get("as_of"), "facts": []})
        d["facts"].append({"field": f["field"], "value": f["value"], "quote": f.get("evidence"),
                           "quote_verified": f.get("quote_verified"), "scope": f.get("scope"),
                           "unverified": f["source_kind"] not in ("official", "news", "config")})
    return list(by_doc.values())


def cost_lineage(conn, rid: str) -> list[dict]:
    out = []
    for c in conn.execute(select(db.costs).where(db.costs.c.item_type == "registry", db.costs.c.item_id == rid)
                          .order_by(db.costs.c.as_of_date)).mappings().all():
        data = db.loads(c["data"], {}) or {}
        out.append({"kind": c["cost_kind"], "amount_inr": c["amount_inr"], "cost_cr": _r(c["amount_inr"] / 1e7) if c["amount_inr"] else None,
                    "basis": c["basis"], "as_of": c["as_of_date"], "source": c["source"], "source_label": rp.source_label(c["source"]),
                    "source_url": c["source_url"], "evidence": c["evidence"], "scope_note": c["scope_note"],
                    "combined": bool(data.get("combined")), "header": data.get("header"), "list": data.get("list"),
                    "quote_verified": data.get("quote_verified")})
    return out


def _event_out(e: dict) -> dict:
    data = db.loads(e.get("data"), {}) if isinstance(e.get("data"), str) else (e.get("data") or {})
    return {"id": e["id"], "stage": e["stage"], "event_type": e["event_type"], "date": e.get("event_date"),
            "date_kind": e["date_kind"], "title": e["title"], "source": e["source"],
            "source_label": rp.source_label(e["source"]) if e["source"] != "rail" else plain.t("rail.source.config"),
            "source_url": e.get("source_url"),
            "extra": {k: data[k] for k in ("field", "old", "new", "delta_days", "delta_inr", "pct", "old_status", "new_status",
                                           "observed_on", "cost_cr", "previous_cr", "basis", "quote_verified", "source_title")
                      if k in data}}


def history(conn, rid: str) -> list[dict]:
    out = []
    for v in conn.execute(select(db.registry_project_versions).where(db.registry_project_versions.c.registry_id == rid)
                          .order_by(db.registry_project_versions.c.version)).fetchall():
        changes = db.loads(v.changes, []) or []
        head = plain.t("hist.baseline") if v.kind == "baseline" else (plain.t(f"rail.hist.{v.kind}") if v.kind != "change" else None)
        out.append({"version": v.version, "kind": v.kind, "snapshot_date": v.snapshot_date, "text": head,
                    "changes": [{**c, "label": plain.t(f"rail.field.{c['field']}") if f"rail.field.{c['field']}" in plain.strings()
                                 else c["field"], "text": rp.change_text(c["field"], c["old"], c["new"])} for c in changes]})
    return out


def card(r: dict, c: dict, facts: list[dict], hist: list[dict], events: list[dict], lineage: list[dict],
         flags: list[dict], snap: dict, ms: dict | None = None, curated: list[dict] | None = None) -> dict:
    agency = r["agency"]
    gi = r.get("geometry_info") or None
    return {
        "contract_version": snap["contract_version"], "id": r["public_id"], "registry_id": r["id"], "agency": agency,
        "agency_label": plain.t(f"agency.{agency}"), "agency_long": plain.t(f"agency.{agency}.long"),
        "native_id": r["native_id"], "name": r.get("name"), "package_name": None, "description": None,
        "status": c["status"],
        "data_quality": {"flagged": bool(flags), "headline": plain.t("rail.dq.headline") if flags else None, "flags": flags},
        "plain": {k: c[k] for k in ("what", "where", "who", "cost", "when")},
        "facts": {"kind": r.get("kind"), "kind_label": plain.t(f"rail.kind.{r.get('kind') or 'unknown'}"),
                  "length_km": r.get("length_km"), "zone": r.get("zone"), "executing_agency": r.get("executing_agency"),
                  "approving_body": r.get("approving_body"), "sanction_date": r.get("sanction_date"),
                  "sanction_fy": r.get("sanction_fy"), "budget_fy": r.get("budget_fy"),
                  "sanctioned_cost_cr": _r(r["sanctioned_cost_inr"] / 1e7) if r.get("sanctioned_cost_inr") else None,
                  "latest_cost_cr": _r(r["latest_cost_inr"] / 1e7) if r.get("latest_cost_inr") else None,
                  "latest_cost_as_of": r.get("latest_cost_as_of"), "target_completion": r.get("target_completion"),
                  "commissioned_km": r.get("commissioned_km"), "progress_pct": r.get("physical_pct"),
                  "sections": r.get("sections") or [], "progress_items": r.get("progress_items") or {},
                  "states_partly": bool(r.get("states_partly")), "aliases": (r.get("attrs") or {}).get("aliases") or [],
                  "status_key": r.get("status_key"), "dpr_agency": r.get("dpr_agency"),
                  "length_tentative": bool(r.get("length_tentative")),
                  "estimate_combined": c["cost"].get("estimate_combined"),
                  "expected_opening": expected_opening(facts) if not r.get("target_completion") else None},
        "history": hist,
        "events": sorted([*(_event_out(e) for e in events), *(_curated_event_out(e) for e in curated or [])],
                         key=lambda e: (e["date"] or "9999", e["id"])),
        "geometry": json.loads(r["geometry"]) if r.get("geometry") else None,
        "centroid": [r["centroid_lon"], r["centroid_lat"]] if r.get("centroid_lon") is not None else None,
        "bbox": r.get("bbox"),
        "source": {"key": rc.SOURCE, "label": plain.t("rail.source.registry"), "snapshot_date": snap.get("snapshot_date"),
                   "first_seen": r.get("first_seen"), "last_seen": r.get("last_seen"),
                   "record_updated": r.get("source_updated_at"), "note": plain.t("rail.source.registry.note")},
        "sources": sources_block(facts),
        "cost_lineage": lineage,
        "geometry_info": ({**gi, "text": plain.t("rail.geometry.approximate" if gi.get("approximate") else "rail.geometry.exact"),
                           "attribution": _credit(gi.get("source"))}
                          if gi and r.get("geometry")
                          # 2.46: no line traced: its end stations alone, where known (route_traces.overlay_rail)
                          else {"approximate": None, "text": plain.t("rail.geometry.none"),
                                **({k: gi[k] for k in ("method", "ends", "note") if k in gi}
                                   if gi and gi.get("method") == "ends" else {})}),
        "linked_project": None,
        "milestones": ms,
    }


def _curated_event_out(e: dict) -> dict:
    """A sourced correction about this project (config/corrections.toml) as a card event."""
    data = db.loads(e.get("data"), {}) if isinstance(e.get("data"), str) else (e.get("data") or {})
    return {"id": e["id"], "stage": e["stage"], "event_type": e["event_type"], "date": e.get("event_date"),
            "date_kind": e["date_kind"], "title": data.get("claim") or e["title"], "source": "curated",
            "source_label": e.get("publisher") or plain.t("rail.source.curated"), "source_url": e.get("source_url"),
            "extra": {"curated": True, "sources": data.get("sources") or [], "note": data.get("note")}}


def min_row(r: dict, c: dict, ms: dict | None = None) -> dict:
    st = c["status"]
    cost = c["cost"]
    gi = r.get("geometry_info") or {}
    has = bool(r.get("geometry"))
    return {
        "id": r["public_id"], "agency": r["agency"], "name": r.get("name"), "kind": r.get("kind"),
        "cat": rail_category(r["agency"], r.get("kind")),  # 2.7: map filter, "rail" | "fast"
        "status": st["key"], "late_by_days": st["late_by_days"] if st["late"] else (0 if st["late"] is False else None),
        "state": (r.get("states") or [None])[0], "states": r.get("states") or [], "districts": r.get("districts") or [],
        "zone": r.get("zone"), "length_km": _r(r.get("length_km"), 3), "cost_cr": cost["cost_cr"],
        "sanctioned_cr": cost["sanctioned_cr"], "latest_cr": cost["latest_cr"],
        "revision_pct": (cost.get("revision") or {}).get("pct"),
        "revision_comparable": (cost.get("revision") or {}).get("comparable"), "target_completion": r.get("target_completion"),
        "commissioned_km": r.get("commissioned_km"), "progress_pct": r.get("physical_pct"),
        "sanction_date": r.get("sanction_date"), "executing_agency": r.get("executing_agency"),
        "lon": r.get("centroid_lon"), "lat": r.get("centroid_lat"), "bbox": r.get("bbox"),
        "route": ("approximate" if gi.get("approximate") else "exact") if has else None,
        "approximate": bool(gi.get("approximate")) if has else None,
        "ms": milestones.summary(ms),  # where it stands: {mode, reached, next, done, known, total}
    }


def rail_geojson(rows: list[dict], cards: dict[str, dict], tolerance: float, decimals: int) -> dict:
    feats = []
    for r in rows:
        if not r.get("geometry"):
            continue
        g = json.loads(r["geometry"])
        gi = r.get("geometry_info") or {}
        if not gi.get("approximate"):
            g = geo.simplify_lines(g, tolerance, decimals)
        if g is None:
            continue
        st = cards[r["id"]]["status"]
        feats.append({"type": "Feature", "properties": {
            "id": r["public_id"], "name": r.get("name"), "status": st["key"],
            "late": 1 if st["late"] else 0 if st["late"] is False else None, "agency": r["agency"],
            "kind": r.get("kind"), "cat": rail_category(r["agency"], r.get("kind")),
            "approximate": bool(gi.get("approximate"))}, "geometry": g})
    return {"type": "FeatureCollection", "features": feats, "attribution": attribution(rows)}


def _credit(source: str | None) -> str:
    """A card's map credit: OpenStreetMap and / or GeoNames, joined "; " (attr.* strings, 2.19)."""
    parts = [plain.t("attr.osm_odbl") if "OpenStreetMap" in (source or "") else None,
             plain.t("attr.geonames") if "GeoNames" in (source or "") else None]
    parts = [x for x in parts if x]
    if len(parts) == 2:
        return plain.t("attr.join", a=parts[0], b=parts[1])
    return parts[0] if parts else ""


def attribution(rows: list[dict]) -> list[str]:
    srcs = {((r.get("geometry_info") or {}).get("source") or "") for r in rows if r.get("geometry")}
    out = []
    if any("OpenStreetMap" in s for s in srcs):
        out.append(plain.t("attr.rail_lines"))
    if any("GeoNames" in s for s in srcs):
        out.append(plain.t("attr.rail_places"))
    return out


def build_files(eng, today: date, contract_version: str) -> dict:
    """{relative path: obj | bytes} for the rail section, plus '_index_entry' for the main index."""
    with eng.connect() as conn:
        try:
            rows = load(conn)
        except Exception:  # noqa: BLE001 - rail tables missing on a fresh DB: no rail section
            return {}
        if not rows:
            return {}
        # the line along OpenStreetMap's railway where one was traced; never a straight line (route_traces.py)
        from ..route_traces import overlay_rail
        overlay_rail(conn, rows)
        fill_states_from_map(conn, rows)
        facts = _facts_by_project(conn)
        ev = defaultdict(list)
        ids = {r["id"] for r in rows}
        for e in conn.execute(select(db.events).where(db.events.c.item_type == "registry")).mappings().all():
            if e["item_id"] in ids:
                ev[e["item_id"]].append(dict(e))
        snaps = conn.execute(select(rc.rail_snapshots).order_by(rc.rail_snapshots.c.taken_at)).fetchall()
        merged = merged_pages(conn)
        hist = {r["id"]: history(conn, r["id"]) for r in rows}
        lineage = {r["id"]: cost_lineage(conn, r["id"]) for r in rows}
        # data.gov.in (OGD) facts linked 1:1 to rail projects (sources/datagov.py): events + cost figures, each with
        # its own label and source link
        from . import datagov as _dg
        for _rid, _evs in _dg.card_events(conn, {r["public_id"]: r["id"] for r in rows}).items():
            ev[_rid].extend(_evs)
        _dgc = _dg.card_costs(conn, {r["public_id"] for r in rows})
        for r in rows:
            if _dgc.get(r["public_id"]):
                lineage[r["id"]] = sorted(lineage[r["id"]] + _dgc[r["public_id"]], key=lambda c: c.get("as_of") or "")
        from . import rail_milestones as rm
        tlinks = rm.linked_tenders(conn, today)
        cur = rm.curated_events(conn, {r["public_id"] for r in rows})
        doc_counts = dict(conn.execute(select(db.documents.c.source, func.count()).where(
            db.documents.c.source.like("rail_%")).group_by(db.documents.c.source)).fetchall())
        last_fetch = dict(conn.execute(select(db.fetches.c.source, func.max(db.fetches.c.fetched_at)).where(
            db.fetches.c.source.like("rail_%"), db.fetches.c.status == 200).group_by(db.fetches.c.source)).fetchall())
    snap = {"contract_version": contract_version, "snapshot_date": snaps[-1].snapshot_date if snaps else None}
    cards, files, mins = {}, {}, []
    blocks = {}
    for r in rows:
        recompute_late(r, today)
        c = rp.card(r, today)
        cards[r["id"]] = c
        flags = dq_flags(r, facts.get(r["id"], []), today)
        ms = rm.block(r, facts.get(r["id"], []), tenders=tlinks.get(r["public_id"]), curated=cur.get(r["public_id"]))
        blocks[r["id"]] = ms
        files[f"{DIR}/projects/{r['public_id']}.json"] = card(r, c, facts.get(r["id"], []), hist[r["id"]], ev.get(r["id"], []),
                                                            lineage[r["id"]], flags, snap, ms, cur.get(r["public_id"]))
        mins.append({**min_row(r, c, ms), "dq": bool(flags)})
    mins.sort(key=lambda m: (AGENCY_ORDER.index(m["agency"]), m["name"] or "", m["id"]))
    files[f"{DIR}/projects.min.json"] = {"contract_version": contract_version, "generated_at": _iso_now(), "count": len(mins),
                                         "rows": mins}
    # geometry
    from ..citizen_export import ROUTE_STEPS, fit_geojson
    data, params = fit_geojson(lambda tol, dec: rail_geojson(rows, cards, tol, dec), budget=GEO_MAX_BYTES, steps=ROUTE_STEPS)
    files[GEO_PATH] = data
    n_exact = sum(1 for r in rows if r.get("geometry") and not (r.get("geometry_info") or {}).get("approximate"))
    n_approx = sum(1 for r in rows if r.get("geometry") and (r.get("geometry_info") or {}).get("approximate"))
    geo_entry = {"path": GEO_PATH, "bytes": len(data), "features": n_exact + n_approx, "exact": n_exact,
                 "approximate": n_approx, **params, "attribution": attribution(rows)}
    index = build_index(rows, cards, mins, today, contract_version, snaps, doc_counts, last_fetch, geo_entry)
    index["milestones"] = milestone_totals(blocks.values())
    # 2.32: pages of projects found to be the same work as another (rail_registry.merge_duplicates): old id -> kept id,
    # for the site's redirects (app/scripts/postbuild.mjs)
    index["merged"] = {k: v for k, v in merged.items() if v in {r["public_id"] for r in rows}}
    files[f"{DIR}/index.json"] = index
    files["_index_entry"] = {"index": f"{DIR}/index.json", "projects_min": f"{DIR}/projects.min.json",
                             "project": f"{DIR}/projects/{{id}}.json", "geo": geo_entry, "projects": len(rows)}
    return files


def merged_pages(conn) -> dict[str, str]:
    """{public id of a delisted duplicate: public id of the project it was merged into}."""
    rows = conn.execute(select(db.registry_projects.c.id, db.registry_projects.c.public_id, db.registry_projects.c.attrs)
                        .where(db.registry_projects.c.agency.in_(rc.AGENCIES))).fetchall()
    pub = {r.id: r.public_id for r in rows}
    out = {}
    for r in rows:
        into = (db.loads(r.attrs, {}) or {}).get("merged_into")
        if into and pub.get(into) and r.public_id:
            out[r.public_id] = pub[into]
    return dict(sorted(out.items()))


def build_index(rows, cards, mins, today, contract_version, snaps, doc_counts, last_fetch, geo_entry) -> dict:
    by_status = Counter(cards[r["id"]]["status"]["key"] for r in rows)
    late = [cards[r["id"]]["status"]["late_by_days"] for r in rows if cards[r["id"]]["status"]["late"]]
    st_acc: dict[str, dict] = {}
    for r in rows:
        c = cards[r["id"]]
        for s in r.get("states") or []:
            a = st_acc.setdefault(s, {"name": s, "slug": _slug(s), "projects": 0, "by_status": Counter(), "late": 0,
                                      "by_kind": Counter(), "km": 0.0})
            a["projects"] += 1
            a["by_status"][c["status"]["key"]] += 1
            a["by_kind"][r.get("kind") or "unknown"] += 1
            a["late"] += bool(c["status"]["late"])
    states = [{**a, "by_status": dict(a["by_status"]), "by_kind": dict(a["by_kind"]), "km": None}
              for a in sorted(st_acc.values(), key=lambda a: a["name"])]
    revs = [m["revision_pct"] for m in mins if m.get("revision_pct") is not None and m["revision_pct"] > 0]
    coverage = source_coverage(doc_counts, last_fetch)
    return {
        "contract_version": contract_version, "generated_at": _iso_now(), "today": today.isoformat(),
        "freshness": {"last_snapshot_date": snaps[-1].snapshot_date if snaps else None,
                      "first_snapshot_date": snaps[0].snapshot_date if snaps else None,
                      "snapshot_days": len({s.snapshot_date for s in snaps}),
                      "text": plain.t("rail.freshness", date=rp.fmt_date(snaps[-1].snapshot_date)) if snaps else None},
        "totals": {"projects": len(rows), "by_agency": {a: sum(1 for r in rows if r["agency"] == a) for a in AGENCY_ORDER},
                   "by_status": {k: by_status.get(k, 0) for k in rp_status_keys()},
                   "by_kind": dict(Counter(r.get("kind") or "unknown" for r in rows).most_common()),
                   # 2.7: map filter categories (rail = Indian Railways works + DFC; fast = high / semi-high speed)
                   "by_cat": dict(Counter(m["cat"] for m in mins)),
                   "by_cat_drawn": dict(Counter(m["cat"] for m in mins if m["route"]))},
        "late": {"count": len(late), "median_days": statistics.median(late) if late else None,
                 "with_target": sum(1 for r in rows if r.get("target_completion")),
                 "caveat_key": "rail.late.caveat"},
        "costs": {"with_sanctioned": sum(1 for m in mins if m["sanctioned_cr"]), "with_latest": sum(1 for m in mins if m["latest_cr"]),
                  "with_revision": len(revs), "revised_up": sum(1 for x in revs if x > 0),
                  "median_revision_pct": statistics.median(revs) if revs else None},
        "geometry": {"exact": geo_entry["exact"], "approximate": geo_entry["approximate"],
                     "none": len(rows) - geo_entry["features"]},
        "statuses": [{"key": k, "label": plain.t(f"rail.status.{k}")} for k in rp_status_keys()],
        "kinds": [{"key": k, "label": plain.t(f"rail.kind.{k}")} for k in sorted({r.get("kind") or "unknown" for r in rows})],
        "agencies": [{"key": a, "label": plain.t(f"agency.{a}"), "long_label": plain.t(f"agency.{a}.long"),
                      "projects": sum(1 for r in rows if r["agency"] == a)} for a in AGENCY_ORDER],
        "states": states,
        "sources": coverage,
        "files": {"projects_min": f"{DIR}/projects.min.json", "project": f"{DIR}/projects/{{id}}.json", "geo": geo_entry,
                  "strings": "strings.en.json"},
        "attribution": attribution(rows),
    }


def milestone_totals(blocks) -> dict:
    """Per mode: how many projects have reached each step, and which step is next."""
    out: dict[str, dict] = {}
    for b in blocks:
        if not b:
            continue
        m = out.setdefault(b["mode"], {"steps": list(milestones.MODES[b["mode"]]), "projects": 0, "reached": Counter(),
                                       "next": Counter()})
        m["projects"] += 1
        m["reached"][b["reached"] or "none"] += 1
        m["next"][b["next"] or "none"] += 1
    return {k: {**v, "reached": dict(v["reached"]), "next": dict(v["next"])} for k, v in out.items()}


def rp_status_keys():
    from .rail_registry import STATUS_KEYS
    return STATUS_KEYS


COVERAGE = [  # (key, label, status, note) - the static part; counts come from the DB
    ("rail_pib", "PIB (Cabinet / CCEA approvals, Railways releases, explainers)", "works",
     "JSON search endpoint behind PIB Advanced Search; no captcha"),
    ("rail_sansad", "Lok Sabha answers (Ministry of Railways)", "works", "LS JSON API; answers read from the .docx (tables)"),
    ("rail_nhsrcl", "NHSRCL project overview", "partial", "overview page only; media briefs are behind ASP.NET postbacks"),
    ("rail_rvnl", "RVNL projects (in progress / completed)", "works", "JSON endpoints used by RVNL's own site"),
    ("rail_ircon", "IRCON domestic railway projects", "partial", "titles only (executing agency, zone); page is not dated"),
    ("rail_kride", "K-RIDE project pages", "partial", "pages list documents; no status or cost on the pages"),
    ("rail_osm", "OpenStreetMap (Overpass, overpass.kumi.systems)", "works",
     "stations and corridor ways only (ODbL); overpass-api.de disallows /api/ in robots.txt"),
    ("dfccil", "DFCCIL website", "blocked", "robots.txt: Disallow / ; DFC facts come from PIB and Parliament"),
    ("ireps", "IREPS e-tenders", "gated", "robots.txt: Disallow / ; tender search needs login / captcha; not crawled"),
    ("railway_board_budget", "Railway Board budget documents (Pink Book, Demands for Grants)", "not_built",
     "rb.indianrailways.gov.in moved to a new CMS; works-programme PDFs not located from the site's links"),
    ("rail_news", "News (commissioning dates)", "not_built", "not wired for rail yet"),
    ("wikipedia", "Wikipedia (discovery only)", "not_used", "no facts taken"),
]


def source_coverage(doc_counts: dict, last_fetch: dict) -> list[dict]:
    return [{"key": k, "label": label, "status": st, "note": note, "documents": doc_counts.get(k, 0),
             "last_fetched": last_fetch.get(k)} for k, label, st, note in COVERAGE]


def check(out_dir) -> list[str]:
    from pathlib import Path
    out_dir = Path(out_dir)
    errs: list[str] = []
    idx_p = out_dir / DIR / "index.json"
    if not idx_p.exists():
        return []  # no rail section exported (e.g. a DB without rail data)
    try:
        index = json.loads(idx_p.read_text(encoding="utf-8"))
        mn = json.loads((out_dir / DIR / "projects.min.json").read_text(encoding="utf-8"))
        strings_ = json.loads((out_dir / "strings.en.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"rail: cannot read contract files: {exc}"]
    if mn.get("count") != len(mn.get("rows", [])):
        errs.append("rail/projects.min: count does not match rows")
    if sum((index.get("totals") or {}).get("by_status", {}).values()) != mn.get("count"):
        errs.append("rail/index.totals.by_status does not add up to the project count")
    ids = set()
    for r in mn.get("rows", []):
        miss = [k for k in MIN_KEYS if k not in r]
        if miss:
            errs.append(f"rail/projects.min[{r.get('id')}]: missing {miss}")
            break
        if r["status"] not in rp_status_keys():
            errs.append(f"rail/projects.min[{r['id']}]: bad status {r['status']!r}")
        if f"rail.status.{r['status']}" not in strings_:
            errs.append(f"strings: no label for rail status {r['status']}")
        if not re.fullmatch(r"(?:rail|hsr|dfc)-[a-z0-9]+(?:-[a-z0-9]+)*", r["id"]):
            errs.append(f"rail/projects.min[{r['id']}]: id is not rail-<zone>-<slug>")
        if r["id"] in ids:
            errs.append(f"rail/projects.min: duplicate id {r['id']}")
        ids.add(r["id"])
    cards = {p.stem: p for p in (out_dir / DIR / "projects").glob("*.json")}
    if ids - set(cards):
        errs.append(f"rail: {len(ids - set(cards))} projects have no card")
    if set(cards) - ids:
        errs.append(f"rail: {len(set(cards) - ids)} stale cards")
    for pid in sorted(ids)[:: max(1, len(ids) // 100)]:
        c = json.loads(cards[pid].read_text(encoding="utf-8"))
        miss = [k for k in CARD_KEYS if k not in c]
        if miss:
            errs.append(f"rail/projects/{pid}.json: missing {miss}")
        for f in (c.get("sources") or []):
            if not f.get("url") and f.get("source") != "config":
                errs.append(f"rail/projects/{pid}.json: a source without a URL")
                break
        if c.get("milestones"):
            errs.extend(f"rail/projects/{pid}.json: {e}" for e in milestones.check(c["milestones"]))
    g = out_dir / GEO_PATH
    if not g.exists():
        errs.append(f"{GEO_PATH}: missing")
    elif g.stat().st_size > GEO_MAX_BYTES:
        errs.append(f"{GEO_PATH}: {g.stat().st_size} bytes > {GEO_MAX_BYTES}")
    else:
        fc = json.loads(g.read_text(encoding="utf-8"))
        if any("approximate" not in (f.get("properties") or {}) for f in fc.get("features", [])):
            errs.append(f"{GEO_PATH}: a feature without the approximate flag")
        if any((f.get("properties") or {}).get("cat") not in ("rail", "fast") for f in fc.get("features", [])):
            errs.append(f"{GEO_PATH}: a feature without cat rail / fast")
    return errs


def remove_stale(out_dir, files: dict) -> int:
    """Delete rail cards (and their pictures) that are no longer exported (citizen_export.write only prunes the NHAI
    cards)."""
    from pathlib import Path
    keep = {Path(rel).name for rel in files if rel.startswith(f"{DIR}/projects/")}
    n = 0
    for pattern in ("*.json", "*.webp", "*.png"):   # 2.44: a card's picture (route_pictures.py) goes with it
        for p in (Path(out_dir) / DIR / "projects").glob(pattern):
            if p.name not in keep:
                p.unlink()
                n += pattern == "*.json"
    return n
