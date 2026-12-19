"""Citizen export for state-built expressways: rows, cards and route features (standalone; wired by citizen_export).

    build_files(eng, today, contract_version) -> {relative path: obj}
      sx/index.json                 freshness, totals (agency, status, stage), late, cost and geometry counts, the
                                    agency survey (usable / not, why), source coverage, attribution
      sx/projects.min.json          one row per expressway and per package: the highway row keys (projects.min.json)
                                    plus kind, parent, agency_label, stage, expressway / expressway_via ("state_agency")
                                    / expressway_unit (the expressway's own id), route (exact | approximate | None)
      projects/<id>.json            one card per expressway / package in the NHAI card shape (status, data_quality,
                                    plain {what, where, who, cost, when}, facts, history, events, geometry, source …)
                                    plus `sx`: kind, parent, packages, story (evidence-gated), sources (every fact with
                                    its quote and whether the quote was found verbatim), cost_lineage,
                                    cost_comparisons (like-for-like only), geometry_info, possible_matches
      geo/state_expressways.geojson routes: OSM ways (approximate false) and approximate place-to-place lines
                                    (approximate true), each with x: 1 (an expressway) and the agency

Evidence rule (app/DESIGN.md): story sentences and top boxes rest only on the agency's own pages / PDFs, PIB releases
whose title names the expressway, or curated corrections, each with a verified quote. State press releases and news
are listed in the event log as "Possible match, not yet verified" and counted in the story ("held back"); they
never set a field, a status or a cost.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timezone

from sqlalchemy import func, select

from .. import db, geo, milestones, plain
from .. import road_milestones as RM
from . import state_expressway_common as sc
from . import state_expressway_plain as spl

DIR = "sx"
GEO_PATH = "geo/state_expressways.geojson"
GEO_MAX_BYTES = 3_000_000
VIA = "state_agency"
STORY_KEYS = ("what", "where", "status", "when_ready", "late", "cost", "happened", "next")
UNSTATED = {"not_stated", "unknown", "project_cost_land_unstated"}
INHERITED = ("opened", "scheduled_completion", "work_start", "award_date", "status_hint", "progress", "listed")
MIN_KEYS = ("id", "agency", "agency_label", "name", "kind", "parent", "status", "stage", "late_by_days", "state", "states",
            "districts", "constituencies", "nh", "length_km", "cost_cr", "progress_pct", "scheduled_completion",
            "opened", "lon", "lat", "bbox", "dq", "route", "approximate", "linked", "expressway", "expressway_via",
            "expressway_unit", "ms")
CARD_KEYS = ("contract_version", "id", "registry_id", "agency", "agency_label", "agency_long", "native_id", "name", "status",
             "data_quality", "plain", "facts", "history", "events", "geometry", "centroid", "bbox", "raw", "source",
             "linked_project", "sx", "milestones")


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _r(v, n=2):
    return None if v is None else round(v, n)


def load(conn) -> list[dict]:
    from ..registry import _row_out
    rows = conn.execute(select(db.registry_projects).where(db.registry_projects.c.layer == sc.LAYER,
                                                           db.registry_projects.c.present.is_(True))
                        .order_by(db.registry_projects.c.id)).fetchall()
    return [_row_out(r._mapping) for r in rows]


def _facts(conn) -> dict[str, list[dict]]:
    out = defaultdict(list)
    for f in conn.execute(select(sc.sx_facts)).mappings().all():
        d = dict(f)
        d["value"] = db.loads(d["value"])
        d["data"] = db.loads(d.get("data"), {}) or {}
        out[d["project_key"]].append(d)
    return out


def gated(f: dict) -> bool:
    """May this fact feed a story sentence / top box? (agency page / PDF, PIB title match, curated; quote checked)."""
    return f["tier"] in sc.OFFICIAL_TIERS and f.get("quote_verified") is not False


def _src(f: dict, agency: str) -> dict:
    return {"source": f["source"], "label": spl.source_label(f["source"], agency), "url": f.get("source_url") or f.get("url")}


def sources_block(facts: list[dict], agency: str) -> list[dict]:
    by_doc: dict[str, dict] = {}
    for f in sorted(facts, key=lambda f: (f.get("as_of") or "", f["id"]), reverse=True):
        if f["field"] in ("package",):
            continue
        key = f.get("doc_id") or f.get("source_url") or f["source"]
        d = by_doc.setdefault(key, {"source": f["source"], "tier": f["tier"], "label": spl.source_label(f["source"], agency),
                                    "url": f.get("source_url"), "title": f.get("source_title"), "date": f.get("as_of"),
                                    "official": f["tier"] in sc.OFFICIAL_TIERS,
                                    "possible_match": f["tier"] in ("dipr", "news"), "facts": []})
        d["facts"].append({"field": f["field"], "value": f["value"], "quote": f.get("evidence"),
                           "quote_verified": f.get("quote_verified")})
    return list(by_doc.values())


def cost_lineage(conn, rid: str, agency: str) -> list[dict]:
    out = []
    for c in conn.execute(select(db.costs).where(db.costs.c.item_type == "registry", db.costs.c.item_id == rid)
                          .order_by(db.costs.c.as_of_date)).mappings().all():
        data = db.loads(c["data"], {}) or {}
        out.append({"kind": c["cost_kind"], "amount_inr": c["amount_inr"], "cost_cr": _r(c["amount_inr"] / 1e7) if c["amount_inr"] else None,
                    "basis": c["basis"], "basis_key": data.get("basis_key"), "basis_text": spl.basis_text(data.get("basis_key")),
                    "approx": bool(data.get("approx")), "as_of": c["as_of_date"], "source": c["source"],
                    "source_label": spl.source_label(c["source"], agency), "source_url": c["source_url"],
                    "evidence": c["evidence"], "scope_note": c["scope_note"], "quote_verified": data.get("quote_verified")})
    return out


def comparisons_out(cmps: list[dict]) -> list[dict]:
    out = []
    for c in cmps:
        a, b = c["a"], c["b"]
        if c["comparable"]:
            text = plain.item("sx.cmp.comparable", a=spl.fmt_cr(a["cost_cr"]), b=spl.fmt_cr(b["cost_cr"]),
                              pct=f"{c.get('pct'):+.1f}" if c.get("pct") is not None else "?")
        elif a["basis_key"] == b["basis_key"]:  # both unstated: we do not know whether they cover the same things
            text = plain.item("sx.cmp.basis_unknown", a=spl.fmt_cr(a["cost_cr"]), b=spl.fmt_cr(b["cost_cr"]))
        elif {a["basis_key"], b["basis_key"]} & UNSTATED:
            text = plain.item("sx.cmp.basis_unknown_one", a=spl.fmt_cr(a["cost_cr"]), b=spl.fmt_cr(b["cost_cr"]),
                              a_basis=spl.basis_text(a["basis_key"]), b_basis=spl.basis_text(b["basis_key"]))
        else:
            text = plain.item("sx.cmp.not_comparable", a=spl.fmt_cr(a["cost_cr"]), b=spl.fmt_cr(b["cost_cr"]),
                              a_basis=spl.basis_text(a["basis_key"]), b_basis=spl.basis_text(b["basis_key"]))
        out.append({"comparable": c["comparable"], "pct": c.get("pct"), "why": c.get("why"),
                    "a": {k: a.get(k) for k in ("cost_cr", "basis_key", "kind", "source", "url", "as_of", "approx")},
                    "b": {k: b.get(k) for k in ("cost_cr", "basis_key", "kind", "source", "url", "as_of", "approx")}, **text})
    return out


def _event_out(e: dict, agency: str) -> dict:
    data = db.loads(e.get("data"), {}) if isinstance(e.get("data"), str) else (e.get("data") or {})
    possible = bool(data.get("possible_match"))
    return {"id": e["id"], "stage": e["stage"], "event_type": e["event_type"], "date": e.get("event_date"),
            "date_kind": e["date_kind"], "title": e["title"], "source": e["source"],
            "source_label": spl.source_label(e["source"], agency), "source_url": e.get("source_url"),
            "evidence": e.get("evidence"), "confidence": e.get("confidence"),
            # False only for a quote that a check did not find (a possible match carries its own tag instead)
            "verified": False if data.get("quote_verified") is False else
            (True if data.get("quote_verified") is True and not possible else None), "possible_match": possible,
            "tag": plain.t("sx.possible_match") if possible else None,
            "extra": {k: data[k] for k in ("field", "old", "new", "delta_days", "delta_inr", "pct", "old_status", "new_status",
                                           "observed_on", "cost_cr", "basis_key", "scope", "section", "tier",
                                           "quote_verified", "source_title") if k in data}}


def history(conn, rid: str) -> list[dict]:
    out = []
    for v in conn.execute(select(db.registry_project_versions).where(db.registry_project_versions.c.registry_id == rid)
                          .order_by(db.registry_project_versions.c.version)).fetchall():
        changes = db.loads(v.changes, []) or []
        head = plain.t("hist.baseline") if v.kind == "baseline" else plain.t("sx.hist.listed") if v.kind == "listed" else None
        out.append({"version": v.version, "kind": v.kind, "snapshot_date": v.snapshot_date, "text": head,
                    "changes": [{**c, "label": plain.t(f"sx.field.{c['field']}") if f"sx.field.{c['field']}" in plain.strings()
                                 else c["field"], "text": spl.change_text(c["field"], c["old"], c["new"])} for c in changes]})
    return out


def _line(key: str, srcs: list[dict] | None = None, **params) -> dict:
    return {**plain.item(key, **params), "sources": srcs or []}


def story(r: dict, c: dict, facts: list[dict], cmps: list[dict], today: date) -> tuple[list[dict], int]:
    """Story sections, each line resting on gated facts only; returns (story, possible matches held back)."""
    a = r.get("attrs") or {}
    ag = r["agency"]
    g = [f for f in facts if gated(f)]
    items: dict[str, list[dict]] = defaultdict(list)

    def srcs(*fields, value=None):
        out = []
        for f in g:
            if f["field"] in fields and (value is None or f["value"] == value):
                s = _src(f, ag)
                if s not in out:
                    out.append(s)
        return out[:4]

    what_src = srcs("length_km", "lanes", "package_no", "contractor") or srcs("listed")
    if what_src:  # the catalogue alone is not a source: without one the section stays a gap
        items["what"].append(_line("sx.story.what", what_src, what=c["what"]["text"]))
    if r.get("districts") and srcs("districts"):
        items["where"].append(_line("sx.story.where", srcs("districts"), where=c["where"]["text"]))
    if c["where"].get("ends") and srcs("start_point", "end_point"):
        items["where"].append(_line("sx.story.where", srcs("start_point", "end_point"), where=c["where"]["ends"]["text"]))
    sf = (a.get("facts") or {}).get("status_fact")
    if sf:
        line_src = [{"source": sf["source"], "label": spl.source_label(sf["source"], ag), "url": sf.get("url")}]
        if sf.get("as_of"):
            items["status"].append(_line("sx.story.status", line_src, status=c["status"]["label"], source=line_src[0]["label"],
                                         date=spl.fmt_date(sf["as_of"])))
        else:
            items["status"].append(_line("sx.story.status_nodate", line_src, status=c["status"]["label"], source=line_src[0]["label"]))
    if a.get("opened_date"):
        items["when_ready"].append(_line("sx.story.opened", srcs("opened", value=a["opened_date"]) or srcs("opened"),
                                         date=spl.fmt_date(a["opened_date"])))
    for s in (a.get("status_extra") or {}).get("sections_opened") or []:
        items["when_ready"].append(_line("sx.story.section_opened", [{"source": s["source"], "label": spl.source_label(s["source"], ag),
                                                                       "url": s.get("url")}],
                                         section=s.get("section") or "?", date=spl.fmt_date(s.get("date"))))
    if r.get("scheduled_completion_date"):
        items["when_ready"].append(_line("sx.story.target", srcs("scheduled_completion"), agency=spl.agency_label(ag),
                                         date=spl.fmt_date(r["scheduled_completion_date"])))
    if c["status"].get("late_text") and r.get("scheduled_completion_date"):
        items["late"].append(_line("sx.story.late", srcs("scheduled_completion", "opened"), late=c["status"]["late_text"]))
    if r.get("physical_pct") is not None:
        items["happened"].append(_line("sx.story.progress", srcs("progress"), pct=spl.fmt_pct(r["physical_pct"]),
                                       agency=spl.agency_label(ag), date=spl.fmt_date(a.get("progress_as_of")) or "?"))
    if r.get("cost_cr") is not None:
        cf = (a.get("facts") or {}).get("cost_fact") or {}
        items["cost"].append(_line("sx.story.cost", [{"source": cf.get("source"), "label": spl.source_label(cf.get("source"), ag),
                                                       "url": cf.get("url")}], cost=spl.fmt_cr(r["cost_cr"]),
                                   approx=plain.t("sx.cost.approx") if (cf.get("value") or {}).get("approx") else "",
                                   basis=spl.basis_text(a.get("cost_basis_key"))))
    shown = [cm for cm in cmps if cm["comparable"] or cm["a"]["basis_key"] != cm["b"]["basis_key"]][:3]
    for cm in shown:
        items["cost"].append(_line("sx.story.cost_pair", [s for s in ({"source": cm["a"]["source"], "label": spl.source_label(cm["a"]["source"], ag),
                                                                       "url": cm["a"]["url"]},
                                                                      {"source": cm["b"]["source"], "label": spl.source_label(cm["b"]["source"], ag),
                                                                       "url": cm["b"]["url"]})], text=cm["text"]))
    for fld, key in (("foundation_stone", "sx.ev.foundation"), ("award_date", "sx.ev.award"), ("work_start", "sx.ev.work_start")):
        fs = [f for f in g if f["field"] == fld and f["value"]]
        if fs:
            f = sorted(fs, key=lambda f: f["value"])[0]
            items["happened"].append(_line("sx.story.happened", [_src(f, ag)],
                                           event=plain.t(key, source=spl.source_label(f["source"], ag)), date=spl.fmt_date(f["value"])))
    if r.get("status_key") in ("under_construction", "awarded_not_started", "approved_not_awarded") and r.get("scheduled_completion_date"):
        items["next"].append(_line("sx.story.next_target", srcs("scheduled_completion"), agency=spl.agency_label(ag),
                                   date=spl.fmt_date(r["scheduled_completion_date"])))
    held = sum(1 for f in facts if f["tier"] in ("dipr", "news") and f["field"] == "mention")
    if held:
        items["happened"].append({**plain.item("sx.story.held_back", n=held), "sources": [], "held_back": True})
    out = []
    for k in STORY_KEYS:
        lines = items.get(k) or [{**plain.item("sx.story.none"), "sources": [], "gap": True}]
        out.append({"key": k, "label": plain.t(f"story.label.{k}"), "lines": lines, "gap": all(l.get("gap") for l in lines)})
    return out, held


def geometry_info(r: dict) -> dict:
    gi = (r.get("attrs") or {}).get("geometry") or None
    if not gi or not r.get("geometry"):
        return {"approximate": None, "text": plain.t("sx.geometry.none")}
    if gi.get("approximate"):
        return {**gi, "text": plain.t("sx.geometry.approximate"), "attribution": plain.t("attr.geonames")
                if "GeoNames" in (gi.get("source") or "") else plain.t("attr.osm_odbl")}
    key = "sx.geometry.construction" if gi.get("osm_status") in ("construction", "proposed") else "sx.geometry.exact"
    return {**gi, "text": plain.t(key), "attribution": plain.t("attr.osm_odbl")}


def ms_block(r: dict, today: date, tenders: list[dict] | None = None) -> dict:
    """Where it stands (road_milestones, contract 2.16): the row's resolved facts, plus its linked tenders."""
    return RM.state_block(r, lambda s: spl.source_label(s, r["agency"]), today=today, tenders=tenders)


def unit_of(r: dict) -> str:
    """The expressway a row counts towards in "N expressways": the expressway itself, or a package's expressway."""
    parent = (r.get("attrs") or {}).get("parent")
    return sc.public_id(parent) if parent else r["public_id"]


def min_row(r: dict, c: dict) -> dict:
    a = r.get("attrs") or {}
    st = c["status"]
    gi = a.get("geometry") or {}
    has = bool(r.get("geometry"))
    return {
        "id": r["public_id"], "agency": r["agency"], "agency_label": spl.agency_label(r["agency"]), "name": r.get("name"),
        "kind": a.get("kind"), "parent": sc.public_id(a["parent"]) if a.get("parent") else None,
        "status": st["key"], "stage": a.get("stage"),
        "late_by_days": st["late_by_days"] if st["late"] else (0 if st["late"] is False else None),
        "state": (r.get("states") or [None])[0], "states": r.get("states") or [], "districts": r.get("districts") or [],
        "constituencies": [], "nh": None, "length_km": _r(r.get("length_km"), 3), "cost_cr": _r(r.get("cost_cr")),
        "progress_pct": _r(r.get("physical_pct")), "scheduled_completion": r.get("scheduled_completion_date"),
        "opened": a.get("opened_date"), "lon": r.get("centroid_lon"), "lat": r.get("centroid_lat"), "bbox": r.get("bbox"),
        "dq": c["data_quality"]["flagged"], "route": ("approximate" if gi.get("approximate") else "exact") if has else None,
        "approximate": bool(gi.get("approximate")) if has else None, "linked": False,
        "expressway": True, "expressway_via": VIA, "expressway_unit": unit_of(r),
    }


def card(r: dict, c: dict, facts: list[dict], hist: list[dict], events: list[dict], lineage: list[dict],
         cmps: list[dict], pkgs: list[dict], snap: dict, today: date) -> dict:
    a = r.get("attrs") or {}
    ag = r["agency"]
    cmp_out = comparisons_out(cmps)
    st, held = story(r, c, facts, cmp_out, today)
    evs = sorted((_event_out(e, ag) for e in events), key=lambda e: (e["date"] or "9999", e["id"]))
    return {
        "contract_version": snap["contract_version"], "id": r["public_id"], "registry_id": r["id"], "agency": ag,
        "agency_label": spl.agency_label(ag), "agency_long": plain.t(f"agency.{ag.lower()}.long")
        if f"agency.{ag.lower()}.long" in plain.strings() else ag,
        "native_id": r["native_id"], "name": r.get("name"), "package_name": r.get("package_name"), "description": None,
        "status": c["status"], "data_quality": c["data_quality"],
        "plain": {k: c[k] for k in ("what", "where", "who", "cost", "when")},
        "facts": {"length_km": r.get("length_km"), "lanes": r.get("lanes"), "lanes_raw": r.get("lanes_raw"), "nh": None,
                  "nh_old": None, "scheme": None, "phase": a.get("stage"), "field_type": r.get("field_type"),
                  "project_type": a.get("kind"), "piu": r.get("piu"), "ro": None, "mode_raw": r.get("mode_raw"),
                  "status_raw": r.get("status_raw"), "status_codes": None, "corridor": r.get("corridor"),
                  "contractor": r.get("contractor")},
        "history": hist,
        "events": evs,
        "geometry": json.loads(r["geometry"]) if r.get("geometry") else None,
        "centroid": [r["centroid_lon"], r["centroid_lat"]] if r.get("centroid_lon") is not None else None,
        "bbox": r.get("bbox"),
        "raw": {},
        "source": {"key": sc.SOURCE, "label": plain.t("sx.label"), "url": next((s["url"] for s in sources_block(facts, ag)
                                                                               if s["tier"] == "agency" and s.get("url")), None),
                   "snapshot_date": snap.get("snapshot_date"), "first_seen": r.get("first_seen"), "last_seen": r.get("last_seen"),
                   "record_updated": r.get("source_updated_at"), "raw_note": plain.t("sx.note")},
        "linked_project": None,
        "milestones": ms_block(r, today),
        "sx": {"kind": a.get("kind"), "stage": a.get("stage"),
               "parent": {"id": sc.public_id(a["parent"]), "name": r.get("corridor")} if a.get("parent") else None,
               "packages": pkgs, "story": st, "held_back": held,
               "sources": sources_block(facts, ag), "cost_lineage": lineage, "cost_comparisons": cmp_out,
               "geometry_info": geometry_info(r), "opened": a.get("opened_date"),
               "opened_vs_target_days": a.get("opened_vs_target_days"), "progress_history": a.get("progress_history") or [],
               "grant_cr": a.get("grant_cr"), "expressway_unit": unit_of(r)},
    }


def features(rows: list[dict], cards: dict[str, dict], tolerance: float = geo.NATIONAL_TOLERANCE,
             decimals: int = geo.NATIONAL_DECIMALS) -> list[dict]:
    feats = []
    for r in rows:
        if not r.get("geometry"):
            continue
        gi = (r.get("attrs") or {}).get("geometry") or {}
        g = json.loads(r["geometry"])
        if not gi.get("approximate"):
            g = geo.simplify_lines(g, tolerance, decimals)
        if g is None:
            continue
        st = cards[r["id"]]["status"]
        feats.append({"type": "Feature", "properties": {
            "id": r["public_id"], "name": r.get("name"), "status": st["key"],
            "late": 1 if st["late"] else 0 if st["late"] is False else None, "agency": r["agency"], "x": 1,
            "approximate": bool(gi.get("approximate")), "osm_status": gi.get("osm_status")}, "geometry": g})
    return feats


def geojson(rows, cards, tolerance, decimals) -> dict:
    return {"type": "FeatureCollection", "features": features(rows, cards, tolerance, decimals), "attribution": attribution(rows)}


def attribution(rows: list[dict]) -> list[str]:
    srcs = {(((r.get("attrs") or {}).get("geometry") or {}).get("source") or "") for r in rows if r.get("geometry")}
    out = []
    if any("OpenStreetMap" in s for s in srcs):
        out.append(plain.t("attr.sx_lines"))
    if any("GeoNames" in s for s in srcs):
        out.append(plain.t("attr.sx_places"))
    return out


def build_files(eng, today: date, contract_version: str) -> dict:
    """{relative path: obj | bytes} for the state-expressway section, plus '_index_entry' and '_rows' / '_features'
    for citizen_export (rows to merge into projects.min.json, features to merge into the map's highway layer)."""
    with eng.connect() as conn:
        try:
            rows = load(conn)
            facts = _facts(conn)
        except Exception:  # noqa: BLE001 - sx tables missing on a fresh DB: no section
            return {}
        if not rows:
            return {}
        # a package's piece of its expressway's mapped line (route_traces.py); never a straight line
        from ..route_traces import overlay_sx
        overlay_sx(conn, rows)
        ids = {r["id"] for r in rows}
        ev = defaultdict(list)
        for e in conn.execute(select(db.events).where(db.events.c.item_type == "registry",
                                                      db.events.c.item_id.in_(ids))).mappings().all():
            ev[e["item_id"]].append(dict(e))
        hist = {r["id"]: history(conn, r["id"]) for r in rows}
        lineage = {r["id"]: cost_lineage(conn, r["id"], r["agency"]) for r in rows}
        snaps = conn.execute(select(sc.sx_snapshots).order_by(sc.sx_snapshots.c.taken_at)).fetchall()
        doc_counts = dict(conn.execute(select(db.documents.c.source, func.count()).where(
            db.documents.c.source.in_((sc.SRC_AGENCY, sc.SRC_DIPR))).group_by(db.documents.c.source)).fetchall())
    cfg = sc.load_config()
    snap = {"contract_version": contract_version, "snapshot_date": snaps[-1].snapshot_date if snaps else None}
    cards_plain = {r["id"]: spl.card(r, today) for r in rows}
    by_parent = defaultdict(list)
    for r in rows:
        p = (r.get("attrs") or {}).get("parent")
        if p:
            by_parent[p].append(r)
    files: dict[str, object] = {}
    mins = []
    for r in rows:
        c = cards_plain[r["id"]]
        pk = [{"id": p["public_id"], "name": p["name"], "length_km": p.get("length_km"), "cost_cr": p.get("cost_cr"),
               "contractor": p.get("contractor"), "grant_cr": (p.get("attrs") or {}).get("grant_cr"),
               "package_name": p.get("package_name")} for p in sorted(by_parent.get(r["id"], []), key=lambda p: p["id"])]
        cmps = (r.get("attrs") or {}).get("cost_comparisons") or []
        own = facts.get(r["id"], [])
        parent = (r.get("attrs") or {}).get("parent")
        # a package's status, opening and target are its expressway's: the story cites the expressway's sources
        inherited = [f for f in facts.get(parent, []) if f["field"] in INHERITED] if parent else []
        files[f"projects/{r['public_id']}.json"] = card(r, c, own + inherited, hist[r["id"]], ev.get(r["id"], []),
                                                        lineage[r["id"]], cmps, pk, snap, today)
        mins.append({**min_row(r, c), "ms": milestones.summary(files[f"projects/{r['public_id']}.json"]["milestones"])})
    order = {a["key"]: i for i, a in enumerate(cfg.get("agency", []))}
    mins.sort(key=lambda m: (order.get(m["agency"], 99), m["parent"] or m["id"], m["parent"] is not None, m["id"]))
    files[f"{DIR}/projects.min.json"] = {"contract_version": contract_version, "generated_at": _iso_now(), "count": len(mins),
                                         "rows": mins}
    from ..citizen_export import ROUTE_STEPS, fit_geojson
    data, params = fit_geojson(lambda tol, dec: geojson(rows, cards_plain, tol, dec), budget=GEO_MAX_BYTES, steps=ROUTE_STEPS)
    files[GEO_PATH] = data
    n_exact = sum(1 for r in rows if r.get("geometry") and not ((r.get("attrs") or {}).get("geometry") or {}).get("approximate"))
    n_approx = sum(1 for r in rows if r.get("geometry") and ((r.get("attrs") or {}).get("geometry") or {}).get("approximate"))
    geo_entry = {"path": GEO_PATH, "bytes": len(data), "features": n_exact + n_approx, "exact": n_exact, "approximate": n_approx,
                 **params, "attribution": attribution(rows)}
    files[f"{DIR}/index.json"] = build_index(rows, cards_plain, mins, today, contract_version, snaps, doc_counts, geo_entry, cfg)
    files[f"{DIR}/index.json"]["milestones"] = RM.coverage(
        files[f"projects/{r['public_id']}.json"]["milestones"] for r in rows)
    files["_index_entry"] = {"index": f"{DIR}/index.json", "projects_min": f"{DIR}/projects.min.json",
                             "project": "projects/{id}.json", "geo": geo_entry,
                             "expressways": sum(1 for m in mins if m["kind"] == "expressway"),
                             "packages": sum(1 for m in mins if m["kind"] == "expressway_package")}
    files["_rows"] = mins
    files["_features"] = features(rows, cards_plain, 5e-4, 5)
    return files


def build_index(rows, cards, mins, today, contract_version, snaps, doc_counts, geo_entry, cfg) -> dict:
    exp = [m for m in mins if m["kind"] == "expressway"]
    late = [m["late_by_days"] for m in exp if m["late_by_days"]]
    agencies = []
    for a in cfg.get("agency", []):
        n = sum(1 for m in exp if m["agency"] == a["key"])
        agencies.append({"key": a["key"], "label": spl.agency_label(a["key"]), "long_label": a["name"], "state": a["state"],
                         "site": a["site"], "usable": bool(a.get("usable")), "note": a.get("note"), "expressways": n,
                         "packages": sum(1 for m in mins if m["agency"] == a["key"] and m["kind"] == "expressway_package")})
    groups = [{"id": m["id"], "name": m["name"], "agency": m["agency"], "kind": "state_expressway",
               "packages": sum(1 for p in mins if p["parent"] == m["id"]) or 1,
               "with_route": int(bool(m["route"])), "via": {VIA: 1}} for m in exp]
    return {
        "contract_version": contract_version, "generated_at": _iso_now(), "today": today.isoformat(),
        "freshness": {"last_snapshot_date": snaps[-1].snapshot_date if snaps else None,
                      "first_snapshot_date": snaps[0].snapshot_date if snaps else None,
                      "snapshot_days": len({s.snapshot_date for s in snaps})},
        "totals": {"expressways": len(exp), "packages": len(mins) - len(exp),
                   "by_agency": dict(Counter(m["agency"] for m in exp)),
                   "by_status": dict(Counter(m["status"] for m in exp)),
                   "by_stage": dict(Counter(m["stage"] or "none" for m in exp)),
                   "by_state": dict(Counter(s for m in exp for s in m["states"])),
                   "km": round(sum(m["length_km"] or 0 for m in exp), 1)},
        "late": {"count": len(late), "median_days": statistics.median(late) if late else None,
                 "opened_after_target": sum(1 for r in rows if ((r.get("attrs") or {}).get("opened_vs_target_days") or 0) > 0
                                           and (r.get("attrs") or {}).get("kind") == "expressway")},
        "coverage": {"with_length": sum(1 for m in exp if m["length_km"]), "with_cost": sum(1 for m in exp if m["cost_cr"]),
                     "with_progress": sum(1 for m in exp if m["progress_pct"] is not None),
                     "with_dates": sum(1 for m in exp if m["opened"] or m["scheduled_completion"]),
                     "with_route": sum(1 for m in exp if m["route"]), "approximate_route": sum(1 for m in exp if m["approximate"])},
        "expressways": {"rule": "state_agency: every row is an expressway built by a state agency; counted once per expressway",
                        "units": len(exp), "packages": len(mins) - len(exp), "groups": groups},
        "statuses": [{"key": k, "label": plain.t(f"status.{k}")} for k in plain.STATUS_KEYS] +
                    [{"key": "not_published", "stage": "proposed", "label": plain.t("sx.status.proposed")}],
        "agencies": agencies,
        "sources": [{"key": sc.SRC_AGENCY, "label": "State agency websites and progress reports", "documents": doc_counts.get(sc.SRC_AGENCY, 0)},
                    {"key": "pib", "label": "PIB releases whose title names the expressway"},
                    {"key": sc.SRC_DIPR, "label": "DGIPR Maharashtra (Mahasamvad), event log only", "documents": doc_counts.get(sc.SRC_DIPR, 0)},
                    {"key": "news", "label": "News (Bing News RSS, GDELT), event log only"},
                    {"key": sc.SRC_OSM, "label": "OpenStreetMap (overpass.openstreetmap.fr), routes only"}],
        "files": {"projects_min": f"{DIR}/projects.min.json", "project": "projects/{id}.json", "geo": geo_entry},
        "attribution": attribution(rows),
    }


def check(out_dir) -> list[str]:
    from pathlib import Path
    out_dir = Path(out_dir)
    p = out_dir / DIR / "projects.min.json"
    if not p.exists():
        return []
    errs = []
    mn = json.loads(p.read_text(encoding="utf-8"))
    strings_ = json.loads((out_dir / "strings.en.json").read_text(encoding="utf-8")) if (out_dir / "strings.en.json").exists() else {}
    ids = set()
    for r in mn.get("rows", []):
        miss = [k for k in MIN_KEYS if k not in r]
        if miss:
            errs.append(f"sx/projects.min[{r.get('id')}]: missing {miss}")
            break
        if r["status"] not in plain.STATUS_KEYS:
            errs.append(f"sx/projects.min[{r['id']}]: bad status {r['status']!r}")
        if strings_ and f"agency.{r['agency'].lower()}" not in strings_:
            errs.append(f"strings: no label for agency {r['agency']}")
        if not re.fullmatch(r"[a-z]+-[a-z0-9]+(?:-[a-z0-9]+)*", r["id"]):
            errs.append(f"sx/projects.min[{r['id']}]: bad id")
        if r["id"] in ids:
            errs.append(f"sx/projects.min: duplicate id {r['id']}")
        ids.add(r["id"])
        c = out_dir / "projects" / f"{r['id']}.json"
        if not c.exists():
            errs.append(f"sx: no card for {r['id']}")
            continue
        card_ = json.loads(c.read_text(encoding="utf-8"))
        miss = [k for k in CARD_KEYS if k not in card_]
        if miss:
            errs.append(f"projects/{r['id']}.json: missing {miss}")
        if card_.get("milestones"):  # 2.16
            errs.extend(f"projects/{r['id']}.json: {e}" for e in milestones.check(card_["milestones"]))
        for s in (card_.get("sx") or {}).get("story") or []:
            for ln in s["lines"]:
                if not ln.get("gap") and not ln.get("held_back") and not ln.get("sources"):
                    errs.append(f"projects/{r['id']}.json: story line without a source ({ln.get('key')})")
                    break
    g = out_dir / GEO_PATH
    if ids and not g.exists():
        errs.append(f"{GEO_PATH}: missing")
    elif g.exists():
        fc = json.loads(g.read_text(encoding="utf-8"))
        if any((f.get("properties") or {}).get("x") != 1 or "approximate" not in (f.get("properties") or {})
               for f in fc.get("features", [])):
            errs.append(f"{GEO_PATH}: a feature without x: 1 / the approximate flag")
    return errs


# ---------------------------------------------------------------------------
# wiring into the citizen files (called by citizen_export.main after enrich_export.augment)
# ---------------------------------------------------------------------------

# sourced event types in the card's `events` (enrich shape: event_type "enrich_<type>", read by the app's evidence gate)
EVENT_TYPE = {"sx_opened": "opened", "sx_foundation_stone": "foundation_stone", "sx_awarded": "award",
              "sx_work_started": "appointed_date", "sx_target": "completion", "sx_progress": "progress",
              "sx_listed_proposed": "proposed", "sx_cost_reported": "cost_reported", "sx_mention": "mention"}


def _enrich_event(e: dict, agency: str) -> dict:
    data = db.loads(e.get("data"), {}) if isinstance(e.get("data"), str) else (e.get("data") or {})
    typ = EVENT_TYPE.get(e["event_type"])
    base = {"id": e["id"], "stage": e["stage"], "date": e.get("event_date"), "date_kind": e["date_kind"], "title": e["title"],
            "source": e["source"], "source_url": e.get("source_url"),
            "extra": {k: data[k] for k in ("field", "old", "new", "delta_days", "delta_inr", "pct", "old_status",
                                           "new_status", "observed_on") if k in data}}
    if typ is None:  # registry history (diff) events keep the 2.0 shape
        return {**base, "event_type": e["event_type"]}
    possible = bool(data.get("possible_match"))
    return {**base, "event_type": f"enrich_{typ}", "type": typ, "date_basis": None, "scope": data.get("scope") or "whole",
            "section": data.get("section"), "curated": e.get("extractor") == "curated", "confidence": e.get("confidence"),
            "extractor": e.get("extractor"), "quote": e.get("evidence"), "quote_verified": data.get("quote_verified"),
            "possible_match": possible,
            "sources": [{"source": e["source"], "label": spl.source_label(e["source"], agency), "url": e.get("source_url"),
                         "title": data.get("source_title"), "quote": e.get("evidence"),
                         "quote_verified": data.get("quote_verified"), "extractor": e.get("extractor")}]}


def group_events(evs: list[dict]) -> list[dict]:
    """One sourced event per (type, date, kind, scope, section, verified or not), listing every source (the agency's page
    and a PIB release reporting the same inauguration are one event with two sources); history events stay as they are."""
    groups: dict[tuple, dict] = {}
    out = []
    for e in sorted(evs, key=lambda e: (-(e.get("confidence") or 0), e["id"])):
        if not e["event_type"].startswith("enrich_") or e["type"] in ("mention", "cost_reported"):
            out.append(e)
            continue
        k = (e["type"], e["date"], e["date_kind"], e["scope"], e.get("section"), e.get("possible_match"))
        g = groups.get(k)
        if g is None:
            groups[k] = {**e, "sources": list(e["sources"])}
            continue
        for src in e["sources"]:
            if src["url"] not in {x["url"] for x in g["sources"]}:
                g["sources"].append(src)
    out.extend(groups.values())
    return sorted(out, key=lambda e: (e["date"] or "9999", e["id"]))


def _enrich_costs(lineage: list[dict], rid: str) -> list[dict]:
    out = []
    for i, c in enumerate(lineage):
        if c["cost_cr"] is None:
            continue
        out.append({"id": f"sx-{rid}-{i}", "cost_kind": c["kind"], "basis": c["basis"], "basis_key": c.get("basis_key"),
                    "amount_inr": c["amount_inr"], "amount_cr": c["cost_cr"], "as_of_date": c["as_of"], "source": c["source"],
                    "source_label": c["source_label"], "source_url": c["source_url"], "evidence": c["evidence"],
                    "scope_note": c["scope_note"] or (spl.basis_text(c.get("basis_key")) if c.get("basis_key") else None),
                    "extractor": "rule", "curated": c["source"] == "curated",
                    "confidence": 0.9 if c.get("quote_verified") is not False else 0.5,
                    "note": plain.t("sx.cost.approx").strip(" ()") if c.get("approx") else None})
    return out


def _cost_summary(costs: list[dict], cmps: list[dict]) -> dict:
    by_amt = {}
    for c in costs:
        by_amt.setdefault((c["amount_cr"], c.get("basis_key")), c["id"])
    comps = []
    for c in cmps:
        a, b = c["a"], c["b"]
        comps.append({"a": by_amt.get((a["cost_cr"], a["basis_key"])), "b": by_amt.get((b["cost_cr"], b["basis_key"])),
                      "comparable": c["comparable"], "a_amount_cr": a["cost_cr"], "b_amount_cr": b["cost_cr"],
                      "delta_cr": round(b["cost_cr"] - a["cost_cr"], 2), "pct": c.get("pct"),
                      "note": None if c["comparable"] else c["text"]})
    note = None if any(c["comparable"] for c in comps) or not comps else plain.t("story.cost.not_comparable")
    return {"figures": len(costs), "registry": None, "reported": costs, "comparisons": comps, "note": note}


def citizen_card(card: dict, row: dict, raw_events: list[dict], lineage: list[dict], has_packages: bool,
                 tenders: list[dict] | None = None, reg_row: dict | None = None, today: date | None = None) -> dict:
    """The state-expressway card in the shape the citizen site reads for highway packages (2.7 + 2.6 enrichment)."""
    sx = card["sx"]
    gi = sx["geometry_info"]
    approx = bool(gi.get("approximate")) and card.get("geometry")
    costs = _enrich_costs(lineage, card["id"])
    out = {**card}
    out["events"] = group_events([_enrich_event(e, card["agency"]) for e in raw_events])
    out.update({
        "geometry": None if approx else card.get("geometry"),
        "corridor": None, "expressway": True, "expressway_via": VIA, "expressway_unit": row["expressway_unit"],
        "costs": costs, "cost_summary": _cost_summary(costs, sx["cost_comparisons"]), "tenders": tenders or [],
        "reconciliation": [],
        "story": sx["story"], "sources": {s["key"]: [src for ln in s["lines"] for src in ln.get("sources") or []]
                                          for s in sx["story"]},
        "route_approx": {"geometry": card["geometry"], "method": gi.get("method"), "note": gi.get("note"),
                         "confidence": None, "label": plain.t("sx.geometry.approximate"), "attribution": gi.get("attribution")}
        if approx else None,
        "pkg_parent": has_packages,
    })
    if tenders and reg_row is not None:  # the linked construction tenders feed the "tenders out" step
        out["milestones"] = ms_block(reg_row, today, tenders)
    out["source"] = {**card["source"], "label": spl.source_label(sc.SRC_AGENCY, card["agency"])
                     if card["source"].get("url") else plain.t("sx.label")}
    return out


def augment(result: dict, eng, today: date, contract_version: str) -> dict:
    """Merge the state expressways into the citizen files built by citizen_export.build + enrich_export.augment:
    cards into projects/, rows into projects.min.json (expressway flags: via "state_agency", one unit per expressway),
    index totals / agencies / states, index.enrichment.expressways (one group per state expressway), and the route
    file geo/state_expressways.geojson (x: 1). Returns stats; a DB without state expressways changes nothing."""
    files = result["files"]
    sxf = build_files(eng, today, contract_version)
    if not sxf:
        return {"expressways": 0}
    rows = sxf.pop("_rows")
    feats = sxf.pop("_features")
    entry = sxf.pop("_index_entry")
    with eng.connect() as conn:
        regs = {r["public_id"]: r for r in load(conn)}
        ids = {r["id"] for r in regs.values()}
        ev = defaultdict(list)
        for e in conn.execute(select(db.events).where(db.events.c.item_type == "registry",
                                                      db.events.c.item_id.in_(ids))).mappings().all():
            ev[e["item_id"]].append(dict(e))
        lineage = {r["public_id"]: cost_lineage(conn, r["id"], r["agency"]) for r in regs.values()}
        try:
            from ..enrich_export import tender_index, tenders_for
            links, trows = tender_index(conn, today)
        except Exception:  # noqa: BLE001 - tender tables missing on a fresh DB
            links, trows, tenders_for = {}, {}, None
    parents = {r["parent"] for r in rows if r["parent"]}
    mn = files["projects.min.json"]
    have = {r["id"] for r in mn["rows"]}
    added = 0
    for r in rows:
        if r["id"] in have:  # never twice (an id clash with an NHAI record would be a bug upstream)
            continue
        card = sxf.pop(f"projects/{r['id']}.json")
        tend = tenders_for(r["id"], links, trows) if tenders_for else []
        files[f"projects/{r['id']}.json"] = citizen_card(card, r, ev.get(regs[r["id"]]["id"], []), lineage[r["id"]],
                                                         r["id"] in parents, tend, regs[r["id"]], today)
        r["ms"] = milestones.summary(files[f"projects/{r['id']}.json"].get("milestones"))
        mn["rows"].append({**r, "route": r["route"] == "exact", "route_approx": r["route"] == "approximate",
                           "corridor": None, "corridor_name": None, "pkg_parent": r["id"] in parents,
                           "events_sourced": sum(1 for e in ev.get(regs[r["id"]]["id"], []) if e["event_type"] in EVENT_TYPE),
                           "recon": False})
        added += 1
    mn["count"] = len(mn["rows"])
    files.update(sxf)  # sx/index.json, sx/projects.min.json, geo/state_expressways.geojson
    ix = files["index.json"]
    tot = ix["totals"]
    tot["projects"] = mn["count"]
    for r in rows:
        tot["by_agency"][r["agency"]] = tot["by_agency"].get(r["agency"], 0) + 1
        tot["by_status"][r["status"]] = tot["by_status"].get(r["status"], 0) + 1
        bas = tot.setdefault("by_agency_status", {}).setdefault(r["agency"], {k: 0 for k in plain.STATUS_KEYS})
        bas[r["status"]] += 1
    st_by = {s["name"]: s for s in ix.get("states") or []}
    for r in rows:
        if r["parent"]:
            continue  # an expressway counts once per state (its packages are parts of it)
        for s in r["states"]:
            a = st_by.get(s)
            if a is None:
                continue
            a["projects"] += 1
            a["by_status"][r["status"]] = a["by_status"].get(r["status"], 0) + 1
            a["by_agency"][r["agency"]] = a["by_agency"].get(r["agency"], 0) + 1
            a["late"] += bool(r["late_by_days"])
    ags = {a["key"] for a in ix.get("agencies") or []}
    six = files[f"{DIR}/index.json"]
    for a in six["agencies"]:
        if a["expressways"] and a["key"].lower() not in ags:
            ix["agencies"].append({"key": a["key"].lower(), "agency": a["key"], "label": a["label"],
                                   "long_label": plain.t(f"agency.{a['key'].lower()}.long"),
                                   "projects": a["expressways"] + a["packages"], "geo": entry["geo"], "state_agency": True})
    ix["files"]["state_expressways"] = entry
    ix["files"].setdefault("geo", {})["state_expressways"] = entry["geo"]
    xw = (ix.get("enrichment") or {}).get("expressways")
    if xw is not None:
        groups = six["expressways"]["groups"]
        xw["groups"] = sorted([*(g for g in xw["groups"] if g.get("kind") != "state_expressway"), *groups],
                              key=lambda g: (-g["packages"], g["name"] or ""))
        xw["units"] = xw.get("units", 0) + len(groups)
        xw["packages"] = xw.get("packages", 0) + sum(g["packages"] for g in groups)
        xw["with_route"] = xw.get("with_route", 0) + sum(1 for r in rows if not r["parent"] and r["route"] == "exact")
        xw["by_via"] = {**(xw.get("by_via") or {}), VIA: len(groups)}
        xw["rule"] = xw.get("rule", "") + " | state_agency (config/state_expressways.toml)"
    return {"expressways": entry["expressways"], "packages": entry["packages"], "rows_added": added,
            "with_route": entry["geo"]["features"]}
