"""Citizen export for the state & city roads layers (contract 2.15): data only, no per-project files (the Cloudflare
Pages build is close to its 20,000-file limit, so cards are bundled one file per state / city).

    state-city/index.json        the "state & city roads" grouping: the three layers (state_expressway = sx/,
                                 state_highway = sh/, city_road = cr/) with their files, map category and counts, totals
                                 by state and by city, and facts a state-highway / city source holds about a state
                                 expressway (`sx_cross`, matched by the sx config's own name patterns)
    sh/index.json, cr/index.json freshness, totals (kind, status, state / city, agency), coverage, the agency survey
                                 (read or not, why), sources, lateness, files
    sh/projects.min.json,        one row per programme / package / work: id, layer, kind, parent, agency, name, status,
    cr/projects.min.json         stage, late_by_days, state(s), city, SH numbers, length, ₹ cost and its basis, US$ lender
                                 amounts, progress, dates, centroid / bbox, route (exact | approximate | None), cat,
                                 tenders (linked count)
    sh/cards/<state>.json,       every row's card in the highway card shape ({status, data_quality, plain{what, where,
    cr/cards/<city>.json         who, cost, when}}) plus sources (every fact with its quote and whether the quote was
                                 found verbatim), history, events, cost lineage, like-for-like cost comparisons,
                                 packages / parent, lender block, geometry info, linked tenders
    geo/state_highways.geojson,  lines: OSM state-highway ways (whole or cut between the places named) and approximate
    geo/city_roads.geojson       place-to-place lines; properties {id, name, status, late, agency, kind, cat: "sh" |
                                 "city", approximate, method}

Evidence rule (app/DESIGN.md): a field, status or cost rests only on a lender record, the agency's own page / PDF or a
curated correction, each with its quote checked; a fact whose quote was not found is listed (quote_verified false) but
never shown as a value.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import select

from .. import db, geo, milestones, plain
from .. import road_milestones as RM
from ..map_category import CITY_ROAD, STATE_HIGHWAY
from . import sh_common as hc
from . import sh_plain as hp

DIRS = {hc.SH: "sh", hc.CR: "cr"}
GEO = {hc.SH: "geo/state_highways.geojson", hc.CR: "geo/city_roads.geojson"}
CAT = {hc.SH: STATE_HIGHWAY, hc.CR: CITY_ROAD}
GROUP = "state-city/index.json"
GEO_MAX_BYTES = 3_000_000
MIN_KEYS = ("id", "layer", "kind", "parent", "agency", "agency_label", "name", "status", "stage", "late_by_days", "state",
            "states", "city", "districts", "sh_numbers", "length_km", "cost_cr", "cost_basis_key", "lender_usd_m",
            "progress_pct", "scheduled_completion", "completed", "lon", "lat", "bbox", "route", "approximate", "cat",
            "tenders", "cards", "ms")
CARD_KEYS = ("id", "registry_id", "layer", "kind", "name", "agency", "agency_label", "status", "data_quality", "plain",
             "sources", "history", "events", "cost_lineage", "cost_comparisons", "geometry_info", "tenders", "parent",
             "packages", "lender", "milestones")


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _r(v, n=2):
    return None if v is None else round(v, n)


def slug(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "unknown").lower()).strip("-") or "unknown"


def load(conn, layer: str) -> list[dict]:
    from ..registry import _row_out
    rows = conn.execute(select(db.registry_projects).where(db.registry_projects.c.layer == layer,
                                                           db.registry_projects.c.present.is_(True))
                        .order_by(db.registry_projects.c.id)).fetchall()
    return [_row_out(r._mapping) for r in rows]


def _facts(conn, layer: str) -> dict[str, list[dict]]:
    out = defaultdict(list)
    for f in conn.execute(select(hc.sh_facts).where(hc.sh_facts.c.layer == layer)).mappings().all():
        d = dict(f)
        d["value"] = db.loads(d["value"])
        d["data"] = db.loads(d.get("data"), {}) or {}
        out[d["project_key"]].append(d)
    return out


def sources_block(facts: list[dict], agency: str) -> list[dict]:
    by_doc: dict[str, dict] = {}
    for f in sorted(facts, key=lambda f: (f.get("as_of") or "", f["id"]), reverse=True):
        if f["field"] in ("package",):
            continue
        key = f.get("doc_id") or f.get("source_url") or f["source"]
        d = by_doc.setdefault(key, {"source": f["source"], "tier": f["tier"], "label": hp.source_label(f["source"], agency),
                                    "url": f.get("source_url"), "title": f.get("source_title"),
                                    "official": f["tier"] in hc.OFFICIAL_TIERS, "facts": []})
        d["facts"].append({"field": f["field"], "value": f["value"], "as_of": f.get("as_of"), "quote": f.get("evidence"),
                           "quote_verified": f.get("quote_verified")})
    return list(by_doc.values())


def cost_lineage(conn, rid: str, agency: str) -> list[dict]:
    out = []
    for c in conn.execute(select(db.costs).where(db.costs.c.item_type == "registry", db.costs.c.item_id == rid)
                          .order_by(db.costs.c.as_of_date)).mappings().all():
        data = db.loads(c["data"], {}) or {}
        if data.get("layer") not in (None, hc.SH, hc.CR):
            continue
        out.append({"kind": c["cost_kind"], "cost_cr": _r(c["amount_inr"] / 1e7) if c["amount_inr"] else None,
                    "basis": c["basis"], "basis_key": data.get("basis_key"), "label": data.get("label"),
                    "as_of": c["as_of_date"], "source": c["source"], "source_label": hp.source_label(c["source"], agency),
                    "source_url": c["source_url"], "evidence": c["evidence"], "quote_verified": data.get("quote_verified")})
    return out


def comparisons_out(cmps: list[dict]) -> list[dict]:
    out = []
    for c in cmps:
        a, b = c["a"], c["b"]
        if c["comparable"]:
            text = hp.item("sh.cmp.comparable", a=hp.fmt_cr(a["cost_cr"]), b=hp.fmt_cr(b["cost_cr"]),
                           pct=f"{c.get('pct'):+.1f}" if c.get("pct") is not None else "?")
        else:
            text = hp.item("sh.cmp.not_comparable", a=hp.fmt_cr(a["cost_cr"]), b=hp.fmt_cr(b["cost_cr"]),
                           a_label=a.get("label") or a["basis_key"], b_label=b.get("label") or b["basis_key"])
        out.append({"comparable": c["comparable"], "pct": c.get("pct"), "why": c.get("why"),
                    "a": {k: a.get(k) for k in ("cost_cr", "basis_key", "kind", "label", "source", "url", "as_of")},
                    "b": {k: b.get(k) for k in ("cost_cr", "basis_key", "kind", "label", "source", "url", "as_of")}, **text})
    return out


def _verified(data: dict) -> bool | None:
    """False only when the event's quote was checked against its stored source and not found; None when no check ran
    (a first listing, a change between snapshots, a hand-entered fact whose page is not stored); True when it was found."""
    qv = data.get("quote_verified")
    return False if qv is False else True if qv is True else None


def _event_out(e: dict, agency: str) -> dict:
    data = db.loads(e.get("data"), {}) if isinstance(e.get("data"), str) else (e.get("data") or {})
    return {"id": e["id"], "stage": e["stage"], "event_type": e["event_type"], "date": e.get("event_date"),
            "date_kind": e["date_kind"], "title": e["title"], "source": e["source"],
            "source_label": hp.source_label(e["source"], agency), "source_url": e.get("source_url"),
            "evidence": e.get("evidence"), "confidence": e.get("confidence"), "verified": _verified(data),
            "extra": {k: data[k] for k in ("field", "old", "new", "delta_days", "delta_inr", "pct", "old_status", "new_status",
                                           "observed_on", "cost_cr", "basis_key", "tier", "quote_verified") if k in data}}


def history(conn, rid: str) -> list[dict]:
    out = []
    for v in conn.execute(select(db.registry_project_versions).where(db.registry_project_versions.c.registry_id == rid)
                          .order_by(db.registry_project_versions.c.version)).fetchall():
        changes = db.loads(v.changes, []) or []
        head = plain.t("hist.baseline") if v.kind == "baseline" else hp.t("sh.hist.listed") if v.kind == "listed" else None
        out.append({"version": v.version, "kind": v.kind, "snapshot_date": v.snapshot_date, "text": head,
                    "changes": [{**c, "text": hp.change_text(c["field"], c["old"], c["new"])} for c in changes]})
    return out


def geometry_info(r: dict) -> dict:
    gi = (r.get("attrs") or {}).get("geometry") or None
    if not gi or not r.get("geometry"):
        return {"approximate": None, "text": hp.t("sh.geometry.none")}
    key = {"osm_sh_whole": "sh.geometry.osm_sh", "osm_sh_clipped": "sh.geometry.osm_sh", "osm_named": "sh.geometry.osm_named"}.get(
        gi.get("method"), "sh.geometry.approximate")
    attribution = plain.t("attr.osm_odbl") if "OpenStreetMap" in (gi.get("source") or "") else plain.t("attr.geonames")
    return {**{k: gi.get(k) for k in ("approximate", "method", "note", "places", "sh")}, "text": hp.t(key),
            "attribution": attribution}


def area_of(layer: str, r: dict) -> str:
    """The file a row's card goes in: its state (state highways) or city (city roads)."""
    a = r.get("attrs") or {}
    if layer == hc.CR:
        return a.get("city") or (r.get("districts") or [None])[0] or (r.get("states") or ["unknown"])[0]
    return (r.get("states") or ["unknown"])[0]


def ms_block(r: dict, today: date, tenders: list[dict] | None = None) -> dict:
    """Where it stands (road_milestones, contract 2.16): the row's resolved facts and its accepted tender links."""
    rows = [{"id": t["tender_id"], "tender_id": t["tender_id"], "title": t.get("title"), "org": t.get("org"),
             "published": (t.get("published_at") or "")[:10] or None, "closing_current": t.get("closing_at"),
             "status": "live" if t.get("tender_status") == "live" else "closed", "url": t.get("url"),
             "est_cost_cr": t.get("value_cr")}
            for t in tenders or [] if t.get("status") == "accepted"]
    return RM.state_block(r, lambda s: hp.source_label(s, r["agency"]), today=today, tenders=rows)


def own_tenders(r: dict, portal_urls: dict[str, str]) -> list[dict]:
    """The tender(s) a tender-derived record is made from, in the shape of the linked-tender rows (status accepted)."""
    a = r.get("attrs") or {}
    out = []
    for t in a.get("tenders_own") or []:
        out.append({"tender_id": t["tender_id"], "title": t.get("title"), "org": t.get("org"),
                    "published_at": t.get("published_at"), "closing_at": t.get("closing_at"),
                    "tender_status": "live" if t.get("tender_status") == "tender_out" else "closed",
                    "state": t.get("tender_status"), "value_cr": t.get("value_cr"), "currency": "INR" if t.get("value_cr") else None,
                    "portal": t.get("portal"), "url": portal_urls.get(t.get("portal") or "") or None,
                    "score": 1.0, "status": "accepted", "reasons": [plain.t("sh.tender.reason_own")]})
    return out


def tender_sources(own: list[dict]) -> list[dict]:
    """Sources block entries for a tender-derived record: the tender portal's public page, per tender."""
    return [{"source": "tenders", "tier": "tender", "label": hp.t("sh.source.tender"), "url": t.get("url"),
             "title": t.get("title"), "official": True,
             "facts": [{"field": "tender", "value": t["tender_id"], "tender_id": t["tender_id"],
                        "as_of": t.get("published_at"), "quote": t.get("title"),
                        "quote_verified": None}]} for t in own]


def min_row(layer: str, r: dict, c: dict, n_tenders: int) -> dict:
    a = r.get("attrs") or {}
    st = c["status"]
    gi = a.get("geometry") or {}
    has = bool(r.get("geometry"))
    lender = a.get("lender") or {}
    return {
        "id": r["public_id"], "layer": layer, "kind": a.get("kind"),
        "parent": hc.public_id(a["parent"]) if a.get("parent") else None, "agency": r["agency"],
        "agency_label": (a.get("agency_name") if a.get("from_tender") else None) or hp.agency_label(r["agency"]),
        "name": r.get("name"), "package_name": r.get("package_name"),
        "status": st["key"], "stage": a.get("stage"), "status_label": st["label"],
        "late_by_days": st["late_by_days"] if st["late"] else (0 if st["late"] is False else None),
        "state": (r.get("states") or [None])[0], "states": r.get("states") or [], "city": a.get("city"),
        "districts": r.get("districts") or [], "sh_numbers": a.get("sh_numbers") or [], "structure": a.get("structure"),
        "length_km": _r(r.get("length_km"), 3), "cost_cr": _r(r.get("cost_cr")), "cost_basis_key": a.get("cost_basis_key"),
        "lender_usd_m": {k: v.get("usd_m") for k, v in (lender.get("amounts_usd_m") or {}).items()} or None,
        "lenders": lender.get("lenders") or [], "progress_pct": _r(r.get("physical_pct")),
        "scheduled_completion": r.get("scheduled_completion_date"), "completed": a.get("actual_completion"),
        "closing_original": a.get("closing_original"), "closing_extension_days": a.get("closing_extension_days"),
        "done_vs_target_days": a.get("done_vs_target_days"),
        "lon": r.get("centroid_lon"), "lat": r.get("centroid_lat"), "bbox": r.get("bbox"),
        "route": ("approximate" if gi.get("approximate") else "exact") if has else None,
        "approximate": bool(gi.get("approximate")) if has else None, "cat": CAT[layer], "tenders": n_tenders,
        "cards": f"{DIRS[layer]}/cards/{slug(area_of(layer, r))}.json", "dq": c["data_quality"]["flagged"],
        # contract 2.18: what a list page and a project page need without opening the card
        "slug": r["public_id"], "district": (r.get("districts") or [None])[0],
        "currency": "INR" if r.get("cost_cr") is not None else None,
        "approved": a.get("approved_date"), "awarded": r.get("loa_date"), "started": r.get("appointed_date"),
        "from_tender": bool(a.get("from_tender")), "tender_status": a.get("tender_status"),
        "tender_published": a.get("tender_published"), "tender_closing": a.get("tender_closing"),
        "curated_entry": bool(a.get("curated_entry")),
        "source_url": c.get("source_url"),
    }


def card(layer: str, r: dict, c: dict, facts: list[dict], hist, events, lineage, pkgs, tenders,
         today: date | None = None) -> dict:
    a = r.get("attrs") or {}
    ag = r["agency"]
    return {
        "milestones": ms_block(r, today or date.today(), tenders),
        "id": r["public_id"], "registry_id": r["id"], "layer": layer, "kind": a.get("kind"), "name": r.get("name"),
        "package_name": r.get("package_name"), "agency": ag,
        "agency_label": (a.get("agency_name") if a.get("from_tender") else None) or hp.agency_label(ag),
        "agency_long": a.get("agency_name"), "status": c["status"], "data_quality": c["data_quality"],
        "plain": {k: c[k] for k in ("what", "where", "who", "cost", "when")},
        "facts": {"length_km": r.get("length_km"), "sh_numbers": a.get("sh_numbers") or [], "structure": a.get("structure"),
                  "road_type": a.get("road_type"), "division": a.get("division"), "constituency": a.get("constituency"),
                  "city": a.get("city"), "connectivity": a.get("connectivity"), "contractor": r.get("contractor"),
                  "status_raw": r.get("status_raw")},
        "sources": sources_block(facts, ag), "history": hist,
        "events": sorted((_event_out(e, ag) for e in events), key=lambda e: (e["date"] or "9999", e["id"])),
        "cost_lineage": lineage, "cost_comparisons": comparisons_out(a.get("cost_comparisons") or []),
        "geometry_info": geometry_info(r),
        "tenders": tenders,
        "slug": r["public_id"], "state": (r.get("states") or [None])[0], "states": r.get("states") or [],
        "districts": r.get("districts") or [], "district": (r.get("districts") or [None])[0],
        "from_tender": bool(a.get("from_tender")), "tender_status": a.get("tender_status"),
        "curated_entry": bool(a.get("curated_entry")),
        "dates": {"approved": a.get("approved_date"), "awarded": r.get("loa_date"), "started": r.get("appointed_date"),
                  "scheduled_completion": r.get("scheduled_completion_date"), "completed": a.get("actual_completion"),
                  "tender_published": a.get("tender_published"), "tender_closing": a.get("tender_closing")},
        "cost": {"amount_cr": _r(r.get("cost_cr")), "currency": "INR" if r.get("cost_cr") is not None else None,
                 "basis_key": a.get("cost_basis_key"),
                 "usd": [{"usd_m": v.get("usd_m"), "what": k, "currency": "USD", "lender": v.get("lender")}
                         for k, v in ((a.get("lender") or {}).get("amounts_usd_m") or {}).items()]},
        "length": {"km": _r(r.get("length_km"), 3), "basis": a.get("length_basis"), "km_from": a.get("km_from"),
                   "km_to": a.get("km_to")},
        "centroid": [r.get("centroid_lon"), r.get("centroid_lat")] if r.get("centroid_lon") is not None else None,
        "bbox": r.get("bbox"),
        "parent": {"id": hc.public_id(a["parent"]), "name": r.get("corridor")} if a.get("parent") else None,
        "packages": pkgs, "lender": a.get("lender"),
        "record": {"first_seen": r.get("first_seen"), "last_seen": r.get("last_seen"), "updated": r.get("source_updated_at")},
    }


def features(layer: str, rows: list[dict], cards: dict[str, dict], tolerance: float, decimals: int) -> list[dict]:
    feats = []
    for r in rows:
        if not r.get("geometry"):
            continue
        gi = (r.get("attrs") or {}).get("geometry") or {}
        g = json.loads(r["geometry"])
        if gi.get("method") != "place_line":
            g = geo.simplify_lines(g, tolerance, decimals)
        if g is None:
            continue
        st = cards[r["id"]]["status"]
        feats.append({"type": "Feature", "properties": {
            "id": r["public_id"], "name": r.get("name"), "status": st["key"],
            "late": 1 if st["late"] else 0 if st["late"] is False else None, "agency": r["agency"],
            "kind": (r.get("attrs") or {}).get("kind"), "cat": CAT[layer], "approximate": bool(gi.get("approximate")),
            "method": gi.get("method")}, "geometry": g})
    return feats


def attribution(rows: list[dict]) -> list[str]:
    srcs = {(((r.get("attrs") or {}).get("geometry") or {}).get("source") or "") for r in rows if r.get("geometry")}
    out = []
    if any("OpenStreetMap" in s for s in srcs):
        out.append(plain.t("attr.sh_lines"))
    if any("GeoNames" in s for s in srcs):
        out.append(plain.t("attr.sh_places"))
    return out


def build_layer(eng, layer: str, today: date, contract_version: str) -> dict:
    """{relative path: obj | bytes} for one layer plus '_entry' (for the grouping / main index)."""
    from . import sh_tenders as st_
    cfg = hc.load_config(layer)
    ags = hc.agencies(cfg)
    with eng.connect() as conn:
        try:
            rows = load(conn, layer)
            facts = _facts(conn, layer)
        except Exception:  # noqa: BLE001 - sh tables missing on a fresh DB: no section
            return {}
        if not rows:
            return {}
        ids = {r["id"] for r in rows}
        ev = defaultdict(list)
        for e in conn.execute(select(db.events).where(db.events.c.item_type == "registry",
                                                      db.events.c.item_id.in_(ids))).mappings().all():
            ev[e["item_id"]].append(dict(e))
        hist = {r["id"]: history(conn, r["id"]) for r in rows}
        lineage = {r["id"]: cost_lineage(conn, r["id"], r["agency"]) for r in rows}
        try:
            tl = st_.links_for(conn, layer)
        except Exception:  # noqa: BLE001
            tl = {}
        snaps = conn.execute(select(hc.sh_snapshots).where(hc.sh_snapshots.c.layer == layer)
                             .order_by(hc.sh_snapshots.c.taken_at)).fetchall()
    d = DIRS[layer]
    from . import sh_tender_works as tw
    purls = tw.portal_urls()
    cards_plain = {r["id"]: hp.card(r, today, usable=bool((ags.get(r["agency"]) or {}).get("usable"))) for r in rows}
    by_parent = defaultdict(list)
    for r in rows:
        p = (r.get("attrs") or {}).get("parent")
        if p:
            by_parent[p].append(r)
    by_area: dict[str, list] = defaultdict(list)
    mins = []
    ms_blocks: list[dict] = []
    for r in rows:
        c = cards_plain[r["id"]]
        pk = [{"id": p["public_id"], "name": p["name"], "package_name": p.get("package_name"), "status": p["status_key"],
               "length_km": p.get("length_km"), "cost_cr": p.get("cost_cr"), "contractor": p.get("contractor")}
              for p in sorted(by_parent.get(r["id"], []), key=lambda p: p["id"])]
        tend = sorted(tl.get(r["id"], []), key=lambda t: (t["status"] != "accepted", -(t["score"] or 0)))[:25]
        own = own_tenders(r, purls)
        if own:  # a record made from a tender: its own tender(s) first, each with the portal's public page
            have = {t["tender_id"] for t in own}
            tend = own + [t for t in tend if t["tender_id"] not in have]
        cd = card(layer, r, c, facts.get(r["id"], []), hist[r["id"]], ev.get(r["id"], []), lineage[r["id"]], pk, tend,
                  today)
        if own:
            cd["sources"] = tender_sources(own) + cd["sources"]
        c["source_url"] = next((s_["url"] for s_ in cd["sources"] if s_.get("url")), None)
        by_area[area_of(layer, r)].append(cd)
        ms_blocks.append(cd["milestones"])
        mins.append({**min_row(layer, r, c, sum(1 for t in tend if t["status"] == "accepted")),
                     "ms": milestones.summary(cd["milestones"])})
    files: dict[str, object] = {}
    for area, cs in sorted(by_area.items()):
        files[f"{d}/cards/{slug(area)}.json"] = {"contract_version": contract_version, "generated_at": _iso_now(),
                                                 "layer": layer, "area": area, "count": len(cs),
                                                 "cards": sorted(cs, key=lambda c: c["id"])}
    order = {a: i for i, a in enumerate(ags)}
    mins.sort(key=lambda m: (m["state"] or "", order.get(m["agency"], 99), m["parent"] or m["id"], m["parent"] is not None, m["id"]))
    files[f"{d}/projects.min.json"] = {"contract_version": contract_version, "generated_at": _iso_now(), "layer": layer,
                                       "count": len(mins), "rows": mins}
    from ..citizen_export import ROUTE_STEPS, fit_geojson
    data, params = fit_geojson(lambda tol, dec: {"type": "FeatureCollection", "features": features(layer, rows, cards_plain, tol, dec),
                                                 "attribution": attribution(rows)}, budget=GEO_MAX_BYTES, steps=ROUTE_STEPS)
    files[GEO[layer]] = data
    n_exact = sum(1 for m in mins if m["route"] == "exact")
    n_approx = sum(1 for m in mins if m["route"] == "approximate")
    geo_entry = {"path": GEO[layer], "bytes": len(data), "features": n_exact + n_approx, "exact": n_exact,
                 "approximate": n_approx, **params, "attribution": attribution(rows), "cat": CAT[layer]}
    files[f"{d}/index.json"] = build_index(layer, rows, cards_plain, mins, today, contract_version, snaps, geo_entry, cfg, tl,
                                           sorted(files_of(files, d)))
    files[f"{d}/index.json"]["milestones"] = RM.coverage(ms_blocks)
    files["_entry"] = {"layer": layer, "index": f"{d}/index.json", "projects_min": f"{d}/projects.min.json",
                       "cards": f"{d}/cards/{{area}}.json", "geo": geo_entry, "rows": len(mins),
                       "by_kind": dict(Counter(m["kind"] for m in mins)), "map_category": CAT[layer]}
    files["_mins"] = mins
    return files


def files_of(files: dict, d: str) -> list[str]:
    return [k for k in files if k.startswith(f"{d}/cards/")]


def build_index(layer, rows, cards, mins, today, contract_version, snaps, geo_entry, cfg, tl, card_files) -> dict:
    late = [m["late_by_days"] for m in mins if m["late_by_days"] and m["kind"] != "programme"]
    area_key = "by_city" if layer == hc.CR else "by_state"
    areas = defaultdict(lambda: {"rows": 0, "programmes": 0, "packages": 0, "works": 0, "by_status": Counter(),
                                 "with_route": 0, "linked_tenders": 0, "cards": None})
    for m in mins:
        # a city work without one city (a tender for several towns): grouped as its card file is (district, state)
        a = areas[(m["city"] or m.get("district") or m["state"] or "unknown") if layer == hc.CR else m["state"] or "unknown"]
        a["rows"] += 1
        a[{"programme": "programmes", "package": "packages"}.get(m["kind"], "works")] += 1
        a["by_status"][m["status"]] += 1
        a["with_route"] += bool(m["route"])
        a["linked_tenders"] += m["tenders"]
        a["cards"] = m["cards"]
    agencies = []
    for k, a in hc.agencies(cfg).items():
        agencies.append({"key": k, "label": hp.agency_label(k), "long_label": a["name"], "state": a.get("state"),
                         "city": a.get("city"), "site": a["site"], "usable": bool(a.get("usable")), "note": a.get("note"),
                         "rows": sum(1 for m in mins if m["agency"] == k)})
    return {
        "contract_version": contract_version, "generated_at": _iso_now(), "today": today.isoformat(), "layer": layer,
        "label": hp.t("sh.label" if layer == hc.SH else "cr.label"), "map_category": CAT[layer],
        "freshness": {"last_snapshot_date": snaps[-1].snapshot_date if snaps else None,
                      "first_snapshot_date": snaps[0].snapshot_date if snaps else None,
                      "snapshot_days": len({s.snapshot_date for s in snaps})},
        "totals": {"rows": len(mins), "by_kind": dict(Counter(m["kind"] for m in mins)),
                   "by_status": dict(Counter(m["status"] for m in mins)),
                   "by_agency": dict(Counter(m["agency"] for m in mins)),
                   "km": round(sum(m["length_km"] or 0 for m in mins if m["kind"] != "programme"), 1)},
        area_key: {k: {**v, "by_status": dict(v["by_status"])} for k, v in sorted(areas.items())},
        "late": {"count": len(late), "median_days": statistics.median(late) if late else None,
                 "programmes_past_closing": sum(1 for m in mins if m["kind"] == "programme" and m["late_by_days"]),
                 "programmes_closing_extended": sum(1 for m in mins if m["kind"] == "programme" and (m["closing_extension_days"] or 0) > 0),
                 "finished_after_contract_date": sum(1 for m in mins if (m["done_vs_target_days"] or 0) > 0)},
        "coverage": {"with_length": sum(1 for m in mins if m["length_km"]), "with_cost": sum(1 for m in mins if m["cost_cr"]),
                     "with_progress": sum(1 for m in mins if m["progress_pct"] is not None),
                     "with_route": sum(1 for m in mins if m["route"]), "approximate_route": sum(1 for m in mins if m["approximate"]),
                     "with_tenders": sum(1 for m in mins if m["tenders"])},
        "tenders": {"accepted": sum(1 for ls in tl.values() for t in ls if t["status"] == "accepted"),
                    "review": sum(1 for ls in tl.values() for t in ls if t["status"] == "review"),
                    "rows_linked": sum(1 for ls in tl.values() if any(t["status"] == "accepted" for t in ls))},
        "statuses": [{"key": k, "label": plain.t(f"status.{k}")} for k in plain.STATUS_KEYS],
        "agencies": agencies,
        "sources": [{"key": hc.SRC_WB, "label": "World Bank projects API and documents (ISR, restructuring papers)"},
                    {"key": hc.SRC_ADB, "label": "ADB IATI activity file and project pages"},
                    {"key": hc.SRC_AGENCY, "label": "State / city agency websites and PDFs"},
                    {"key": hc.SRC_OSM, "label": "OpenStreetMap (overpass.openstreetmap.fr), lines only"}],
        "files": {"projects_min": f"{DIRS[layer]}/projects.min.json", "cards": card_files, "geo": geo_entry},
        "attribution": attribution(rows),
    }


def sx_cross(eng, sh_rows: dict[str, list[dict]]) -> list[dict]:
    """State-highway / city rows whose name an sx expressway's own aliases match: facts a state source holds about a
    state expressway (the sx registry is not changed; these are listed for it)."""
    from . import state_expressway_common as sxc
    out = []
    try:
        cfg = sxc.load_config()
    except Exception:  # noqa: BLE001
        return out
    for layer, mins in sh_rows.items():
        for m in mins:
            for e in sxc.expressways(cfg):
                if sxc.names_expressway(" ".join(filter(None, [m["name"], m.get("package_name")])), e):
                    out.append({"sx_id": sxc.public_id(sxc.registry_id(e["agency"], e["id"])), "sx_name": e["name"],
                                "layer": layer, "id": m["id"], "name": m["name"], "agency": m["agency"]})
    return out


def augment(result: dict, eng, today: date, contract_version: str) -> dict:
    """Add the state-highway and city-road files and the "state & city roads" grouping to the citizen files (no rows
    are added to projects.min.json and no projects/<id>.json cards: data only)."""
    files = result["files"]
    ix = files["index.json"]
    entries, mins_by, stats = {}, {}, {}
    for layer in (hc.SH, hc.CR):
        lf = build_layer(eng, layer, today, contract_version)
        if not lf:
            continue
        entries[layer] = lf.pop("_entry")
        mins_by[layer] = lf.pop("_mins")
        files.update(lf)
        stats[layer] = {"rows": entries[layer]["rows"], "files": len(lf), **entries[layer]["by_kind"]}
    if not entries:
        return {"layers": 0}
    sx_entry = (ix.get("files") or {}).get("state_expressways")
    sx_rows = []
    if "sx/projects.min.json" in files:
        sx_rows = (files["sx/projects.min.json"] or {}).get("rows") or []
    by_state: dict[str, Counter] = defaultdict(Counter)
    for r in sx_rows:
        if not r.get("parent"):
            for s in r.get("states") or []:
                by_state[s]["state_expressway"] += 1
    by_city: dict[str, Counter] = defaultdict(Counter)
    for layer, mins in mins_by.items():
        for m in mins:
            if m["kind"] == "programme" and layer == hc.SH:
                by_state[m["state"] or "unknown"]["state_highway_programmes"] += 1
            elif layer == hc.SH:
                by_state[m["state"] or "unknown"]["state_highway"] += 1
            else:
                by_state[m["state"] or "unknown"]["city_road"] += 1
                by_city[m["city"] or "unknown"]["city_road"] += 1
    group = {
        "contract_version": contract_version, "generated_at": _iso_now(), "label": hp.t("scr.label"),
        "layers": [
            {"layer": "state_expressway", "key": "sx", "label": plain.t("sx.label") if "sx.label" in plain.strings() else "State expressways",
             "index": "sx/index.json" if sx_entry else None, "projects_min": "sx/projects.min.json" if sx_entry else None,
             "geo": (sx_entry or {}).get("geo", {}).get("path") if sx_entry else None, "map_category": "expressways",
             "rows": len(sx_rows), "note": "also merged into projects.min.json / projects/<id>.json (contract 2.8)"},
            *({"layer": layer, "key": DIRS[layer], "label": hp.t("sh.label" if layer == hc.SH else "cr.label"),
               "index": e["index"], "projects_min": e["projects_min"], "cards": e["cards"], "geo": e["geo"]["path"],
               "map_category": e["map_category"], "rows": e["rows"], "by_kind": e["by_kind"]} for layer, e in entries.items())],
        "by_state": {k: dict(v) for k, v in sorted(by_state.items())},
        "by_city": {k: dict(v) for k, v in sorted(by_city.items())},
        "sx_cross": sx_cross(eng, mins_by),
    }
    files[GROUP] = group
    fi = ix.setdefault("files", {})
    fi["state_city_roads"] = {"index": GROUP, **{DIRS[layer]: e for layer, e in entries.items()},
                              "sx": "sx/index.json" if sx_entry else None}
    for layer, e in entries.items():
        fi.setdefault("geo", {})[{hc.SH: "state_highways", hc.CR: "city_roads"}[layer]] = e["geo"]
    stats["files"] = sum(s["files"] for s in stats.values() if isinstance(s, dict)) + 1
    return stats


def remove_stale(out_dir, result_files: dict) -> int:
    """Card files of a state / city that has no rows any more."""
    n = 0
    out = Path(out_dir)
    for d in DIRS.values():
        for p in (out / d / "cards").glob("*.json") if (out / d / "cards").exists() else []:
            if f"{d}/cards/{p.name}" not in result_files:
                p.unlink()
                n += 1
    return n


def check(out_dir) -> list[str]:
    out = Path(out_dir)
    errs = []
    for layer, d in DIRS.items():
        p = out / d / "projects.min.json"
        if not p.exists():
            continue
        mn = json.loads(p.read_text(encoding="utf-8"))
        ids = set()
        for r in mn.get("rows", []):
            miss = [k for k in MIN_KEYS if k not in r]
            if miss:
                errs.append(f"{d}/projects.min[{r.get('id')}]: missing {miss}")
                break
            if r["status"] not in (*plain.STATUS_KEYS, "partly_open"):  # partly_open: a hand-entered record, part open
                errs.append(f"{d}/projects.min[{r['id']}]: bad status {r['status']!r}")
            if not re.fullmatch(r"[a-z]+-[a-z0-9]+(?:-[a-z0-9]+)*", r["id"]):
                errs.append(f"{d}/projects.min[{r['id']}]: bad id")
            if r["id"] in ids:
                errs.append(f"{d}/projects.min: duplicate id {r['id']}")
            ids.add(r["id"])
            if not (out / r["cards"]).exists():
                errs.append(f"{d}: card file {r['cards']} missing")
        seen = set()
        for cf in (out / d / "cards").glob("*.json"):
            for c in json.loads(cf.read_text(encoding="utf-8")).get("cards", []):
                miss = [k for k in CARD_KEYS if k not in c]
                if miss:
                    errs.append(f"{cf.name}: card {c.get('id')} missing {miss}")
                if c.get("milestones"):  # 2.16
                    errs.extend(f"{cf.name}: card {c.get('id')}: {e}" for e in milestones.check(c["milestones"]))
                seen.add(c["id"])
        if ids - seen:
            errs.append(f"{d}: {len(ids - seen)} rows without a card")
        g = out / GEO[layer]
        if ids and not g.exists():
            errs.append(f"{GEO[layer]}: missing")
        elif g.exists():
            fc = json.loads(g.read_text(encoding="utf-8"))
            if any((f.get("properties") or {}).get("cat") != CAT[layer] or "approximate" not in (f.get("properties") or {})
                   for f in fc.get("features", [])):
                errs.append(f"{GEO[layer]}: a feature without cat / the approximate flag")
    if (out / "sh").exists() and not (out / GROUP).exists():
        errs.append(f"{GROUP}: missing")
    return errs
