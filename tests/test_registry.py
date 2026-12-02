"""NHAI Data Lake registry: privacy at ingest, snapshot diff -> versions + events, linking, the seed's cost comparison."""

import json
import re
import time
from datetime import date

import httpx
import pytest
from sqlalchemy import select

from infra_tracker import config, db, geo, registry
from infra_tracker.config import ProjectConfig, get_project
from infra_tracker.costs import cost_summary, emit_cost
from infra_tracker.sources.base import CrawlContext
from infra_tracker.sources import nhai_datalake as dl

FAKE_PHONE = "9000012345"  # synthetic, never a real number
FAKE_PHONE2 = "8000054321"
PHONE_RE = re.compile(r"(?<![\d.])[6-9]\d{9}(?![\d.])")

ATTRS = next(l for l in dl.LAYERS if l.role == "nhai_attrs")
GEOM = next(l for l in dl.LAYERS if l.role == "nhai_geom")
FILL = next(l for l in dl.LAYERS if l.role == "nhai_geom_fill")
STATES = next(l for l in dl.LAYERS if l.role == "states")


def nhai_props(upc, **kw):
    p = {"id": 1, "upc": upc, "length": "58.866", "lane": "4L", "concession": "Jagtial - Karimnagar - Warangal",
         "scheme": "Bharatmala Pariyojna Phase - I", "mode": "HAM", "piu": "Warangal", "ro": "RO-Hyderabad",
         "state": "Telangana", "phase": "Inter Corridors Routes (ICR)", "project_na": "Jagtial - Karimnagar",
         "current_st": "Balance for Award", "nh_new": "563", "green_brown_field": "Brown Field",
         "parliaments_name": "KARIMNAGAR | NIZAMABAD", "adv_total_capital_cost": "2151.35",
         "adv_cumphysical_progress_tilllastmonth": None, "adv_cumfinancial_progress_tilllastmonth": None,
         "adv_project_name": "Jagtial - Karimnagar", "adv_lanes": "4L", "adv_mode": "HAM",
         "adv_ro_contact_no": FAKE_PHONE, "adv_pd_contact_no": FAKE_PHONE2, "adv_appointed_date": None,
         "adv_scheduled_completion_date": None, "adv_length": "58.866", "loa_date": None,
         "district_name": "Karimnagar | Jagitial", "adv_pkg_name": "Jagtial - Karimnagar",
         "project_ty": "Regular Civil Works"}
    p.update(kw)
    return p


def payload(props_list, geoms=None):
    return {"type": "FeatureCollection", "timeStamp": "2026-11-07T10:00:00Z", "totalFeatures": len(props_list),
            "features": [{"type": "Feature", "id": f"layer.fid-abc_{i}", "geometry": (geoms or {}).get(p.get("upc")),
                          "properties": p} for i, p in enumerate(props_list)]}


def fetched_from(layer, pl, snapshot_date, sid):
    clean, dropped, _ = dl.scrub(pl)
    return {layer.name: {"status": "ok", "snapshot_id": sid, "payload": clean, "dropped": dropped, "bytes": 0,
                         "snapshot_date": snapshot_date, "sha256": sid}}


def ctx_for(engine, projects=()):
    return CrawlContext(run_id="t-" + time.strftime("%H%M%S"), engine=engine, projects=list(projects))


# --- privacy at ingest -----------------------------------------------------------------------------------------

def test_scrub_drops_contact_fields_and_redacts_values():
    feats = [nhai_props(f"N/0000{i}/01001/TS", mystery_no=f"9{i}00012345",  # a field of phone numbers: dropped
                        company=f"M/s X Infra Ltd, Pune ({FAKE_PHONE})" if i == 0 else f"M/s Builder {i} Ltd",
                        mail="ops@example.com" if i == 0 else None,
                        other_num=float("9100012345") if i == 0 else float(i))
             for i in range(10)]
    clean, dropped, redacted = dl.scrub(payload(feats))
    assert {"adv_ro_contact_no", "adv_pd_contact_no", "mystery_no", "mail"} <= set(dropped)
    assert "company" not in dropped and "other_num" not in dropped
    assert "timeStamp" not in clean and all("id" not in f for f in clean["features"])
    props = clean["features"][0]["properties"]
    # a phone number inside a company name is cut out; a phone-like number elsewhere is nulled
    assert props["company"] == "M/s X Infra Ltd, Pune" and props["other_num"] is None and redacted == 2
    assert clean["features"][3]["properties"]["company"] == "M/s Builder 3 Ltd"
    assert props["upc"] == "N/00000/01001/TS" and props["adv_total_capital_cost"] == "2151.35"
    text = dl.canonical_bytes(clean).decode()
    assert not PHONE_RE.search(text) and "@" not in text


def test_redact_text_cases():
    assert dl.redact_text(f"GVR Infra Projects Ltd Bangalore  ({FAKE_PHONE}, {FAKE_PHONE2})") == "GVR Infra Projects Ltd Bangalore"
    assert dl.redact_text(f"M/s A Ltd, Faridabad, HaryanaMob: {FAKE_PHONE}") == "M/s A Ltd, Faridabad, Haryana"
    for keep in ("N/05032/01001/TS", "Full HD Video 001 25.06.2021637615309891571393.mp4", "Graphite Ltd", "NH-730"):
        assert dl.redact_text(keep) == keep


def test_forbidden_layers_never_requested():
    for bad in ("Land_Arbitration_Plot_Layer", "Land_Arbitration_Plot_Layer_UAT", "adv_upc_wise_alignments_wfs_layers_UAT",
                "upc_wise_alignments_layers_uat"):
        with pytest.raises(ValueError):
            dl.assert_allowed(bad)
        with pytest.raises(ValueError):
            dl.NhaiDataLake(layers=(dl.Layer(bad, "link", "MoRTH"),))
    for layer in dl.LAYERS:
        dl.assert_allowed(layer.name)


def test_crawl_one_request_per_layer_and_raw_store_is_clean(engine, monkeypatch):
    monkeypatch.setattr(dl, "snapshot_date_ist", lambda now=None: "2026-11-07")
    calls, sleeps = [], []
    body = json.dumps(payload([nhai_props("N/05032/01001/TS")])).encode()

    def handler(request: httpx.Request):
        calls.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        assert request.headers["user-agent"] == "infra-tracker/0.1"
        return httpx.Response(200, content=body, headers={"content-type": "application/json"})

    src = dl.NhaiDataLake(layers=(ATTRS,), transport=httpx.MockTransport(handler), sleep=sleeps.append)
    res = src.crawl(ctx_for(engine, [get_project("jagtial-karimnagar-nh563")]))
    assert res.status == "works"
    wfs = [c for c in calls if "GetFeature" in c]
    assert len(wfs) == 1 and "Land" not in wfs[0]
    with engine.connect() as conn:
        snap = conn.execute(select(db.registry_snapshots)).first()
        stored = dl.load_snapshot(conn, ATTRS.name)
        row = conn.execute(select(db.registry_projects)).mappings().first()
    assert json.loads(snap.dropped_fields) == ["adv_pd_contact_no", "adv_ro_contact_no"]
    assert FAKE_PHONE not in json.dumps(stored) and FAKE_PHONE not in (row["attrs"] or "")
    assert row["public_id"] == "nhai-n-05032-01001-ts" and row["linked_project_id"] == "jagtial-karimnagar-nh563"
    # the throttle asks for >= 2 s between requests to the Data Lake host
    assert config.HOST_MIN_INTERVAL["datalakew.nhai.gov.in"] >= 2.0


# --- normalisation ----------------------------------------------------------------------------------------------

def test_parsing_helpers():
    assert registry.crore_to_inr("2151.35") == 21_513_500_000
    assert registry.parse_dmy("30-01-2026") == "2026-01-30" and registry.parse_dmy("31-02-2026") is None
    assert registry.detect_slash_order(["9/1/2018 12:15", "3/28/2017 10:00"]) == "mdy"
    assert registry.detect_slash_order(["28/3/2017 10:00"]) == "dmy"
    assert registry.parse_slash_datetime("9/1/2018 12:15", "mdy") == "2018-09-01T12:15"
    assert registry.parse_lanes("2L PS") == 2 and registry.parse_lanes("TBD") is None
    assert registry.split_states("Tamil Nadu,Puducherry") == ["Tamil Nadu", "Puducherry"]
    assert registry.public_id("nhai:N/05032/01001/TS") == "nhai-n-05032-01001-ts"
    assert registry.public_id("morth:59205") == "morth-59205"


def test_normalise_nhai_row():
    r = registry.derive(registry.normalise_nhai(nhai_props("N/05032/01001/TS")), date(2026, 11, 7))
    assert r["cost_inr"] == 21_513_500_000 and r["cost_cr"] == 2151.35 and r["mode_key"] == "ham"
    assert r["status_key"] == "approved_not_awarded" and r["lanes"] == 4 and r["states"] == ["Telangana"]
    assert r["districts"] == ["Karimnagar", "Jagitial"] and r["constituencies"] == ["KARIMNAGAR", "NIZAMABAD"]


# --- snapshot diff: two synthetic snapshots ---------------------------------------------------------------------

def _snap1():
    return [
        nhai_props("N/1/A/TS", project_na="A", adv_project_name="A", current_st="Balance for Award"),
        nhai_props("N/1/B/TS", project_na="B", adv_project_name="B", current_st="Under Construction (AD issued)",
                   adv_cumphysical_progress_tilllastmonth="50.00", adv_total_capital_cost="1000.00",
                   adv_scheduled_completion_date="30-01-2026", adv_appointed_date=None),
        nhai_props("N/1/C/TS", project_na="C", adv_project_name="C", current_st="CC Issued & O&M by Construction Agency"),
        nhai_props("N/1/E/TS", project_na="E", adv_project_name="E", current_st="Terminated"),
    ]


def _snap2():
    a, b, c, e = _snap1()
    a = {**a, "current_st": "Awarded, Not Appointed"}
    b = {**b, "adv_scheduled_completion_date": "30-06-2026", "adv_cumphysical_progress_tilllastmonth": "62.50",
         "adv_total_capital_cost": "1100.00", "adv_appointed_date": "01-04-2024"}
    d = nhai_props("N/1/D/TS", project_na="D", adv_project_name="D", current_st="Balance for Award")
    return [a, b, e, d]  # C dropped, D new, E unchanged


def _events(engine):
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(select(db.events).where(db.events.c.item_type == "registry")).mappings()]


def _versions(engine, rid):
    with engine.connect() as conn:
        return conn.execute(select(db.registry_project_versions).where(
            db.registry_project_versions.c.registry_id == rid).order_by(db.registry_project_versions.c.version)).fetchall()


def test_two_snapshots_make_versions_and_events(engine):
    ctx = ctx_for(engine)
    dl.ingest(ctx, fetched_from(ATTRS, payload(_snap1()), "2026-10-01", "s1"), layers=(ATTRS,))
    assert _events(engine) == []  # baseline: no events
    assert [v.kind for v in _versions(engine, "nhai:N/1/B/TS")] == ["baseline"]

    stats = dl.ingest(ctx, fetched_from(ATTRS, payload(_snap2()), "2026-11-07", "s2"), layers=(ATTRS,))
    ev = {(e["item_id"], e["event_type"]): e for e in _events(engine)}

    a = ev[("nhai:N/1/A/TS", "registry_status_changed")]
    assert (a["stage"], a["date_kind"], a["event_date"]) == ("award", "reported", "2026-11-07")
    assert a["title"] == "Now “Builder chosen, not started”; was “Approved, no builder yet”"

    s = ev[("nhai:N/1/B/TS", "scheduled_completion_changed")]
    assert (s["stage"], s["date_kind"], s["event_date"]) == ("completion", "planned", "2026-06-30")
    assert json.loads(s["data"])["delta_days"] == 151
    assert s["title"] == "Due date moved from 30-Jan-2026 to 30-Jun-2026 (5 months later)"
    p = ev[("nhai:N/1/B/TS", "progress_reported")]
    assert (p["stage"], p["date_kind"]) == ("construction", "reported") and "now 62.5%, was 50%" in p["title"]
    c = ev[("nhai:N/1/B/TS", "registry_cost_changed")]
    assert (c["stage"], c["date_kind"]) == ("sanction", "reported") and json.loads(c["data"])["pct"] == 10.0
    ap = ev[("nhai:N/1/B/TS", "appointed_date_changed")]
    assert (ap["stage"], ap["date_kind"], ap["event_date"]) == ("concession", "actual", "2024-04-01")
    assert ("nhai:N/1/C/TS", "registry_delisted") in ev and ("nhai:N/1/D/TS", "registry_listed") in ev
    assert not [k for k in ev if k[0] == "nhai:N/1/E/TS"]  # unchanged: nothing

    vb = _versions(engine, "nhai:N/1/B/TS")
    assert [v.kind for v in vb] == ["baseline", "change"]
    assert [ch["field"] for ch in json.loads(vb[1].changes)] == [
        "scheduled_completion_date", "appointed_date", "physical_pct", "cost_inr"]
    assert [v.kind for v in _versions(engine, "nhai:N/1/C/TS")] == ["baseline", "delisted"]
    assert [v.kind for v in _versions(engine, "nhai:N/1/E/TS")] == ["baseline"]
    with engine.connect() as conn:
        present = dict(conn.execute(select(db.registry_projects.c.id, db.registry_projects.c.present)).fetchall())
        hist = registry.history(conn, "nhai:N/1/B/TS")
    assert present["nhai:N/1/C/TS"] is False and present["nhai:N/1/D/TS"] is True
    assert hist[1]["changes"][3]["text"] == "Cost now ₹1,100.00 crore, was ₹1,000.00 crore (+10.0%)"
    assert stats["versions"] == 4  # A, B changed; C delisted; D listed

    # idempotent: the same snapshot again adds nothing
    n_ev = len(_events(engine))
    again = dl.ingest(ctx, fetched_from(ATTRS, payload(_snap2()), "2026-11-07", "s3"), layers=(ATTRS,))
    assert again["versions"] == 0 and len(_events(engine)) == n_ev

    # C comes back: relisted
    dl.ingest(ctx, fetched_from(ATTRS, payload(_snap2() + [_snap1()[2]]), "2026-11-08", "s4"), layers=(ATTRS,))
    assert [v.kind for v in _versions(engine, "nhai:N/1/C/TS")] == ["baseline", "delisted", "relisted"]


def test_geometry_layer_and_change_is_history_only(engine):
    ctx = ctx_for(engine)
    line = {"type": "MultiLineString", "coordinates": [[[79.1, 18.4, 0], [79.11, 18.41, 0], [79.2, 18.5, 0]]]}
    gl = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": line,
                                                     "properties": {"upc": "N/1/A/TS"}}]}
    f = fetched_from(ATTRS, payload([_snap1()[0]]), "2026-10-01", "s1")
    f.update(fetched_from(GEOM, gl, "2026-10-01", "g1"))
    dl.ingest(ctx, f, layers=(ATTRS, GEOM))
    with engine.connect() as conn:
        r = conn.execute(select(db.registry_projects)).mappings().first()
    assert r["geometry"] and r["centroid_lon"] and json.loads(r["bbox"])[0] == 79.1
    line2 = {"type": "MultiLineString", "coordinates": [[[79.1, 18.4], [79.3, 18.6]]]}
    f2 = fetched_from(GEOM, {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": line2, "properties": {"upc": "N/1/A/TS"}}]}, "2026-11-07", "g2")
    dl.ingest(ctx, f2, layers=(ATTRS, GEOM))
    v = _versions(engine, "nhai:N/1/A/TS")
    assert [x.kind for x in v] == ["baseline", "change"] and json.loads(v[1].changes)[0]["field"] == "geometry"
    assert _events(engine) == []  # a route redraw is history, not an event


def _routes(engine):
    with engine.connect() as conn:
        return {r.native_id: json.loads(r.geometry) if r.geometry else None
                for r in conn.execute(select(db.registry_projects.c.native_id, db.registry_projects.c.geometry))}


def test_fill_layer_draws_only_missing_routes_that_fit_the_record(engine):
    def line(*pts):
        return {"type": "MultiLineString", "coordinates": [[list(p) for p in pts]]}

    def layer(**by_upc):
        return {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": g, "properties": {"upc": f"N/1/{k}/TS"}}
                                                          for k, g in by_upc.items()]}

    assert FILL.property_names == ("upc", "geom") and "propertyName=upc,geom" in dl.layer_url(FILL)  # no contact numbers
    ctx = ctx_for(engine)
    states = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"st_nm": "Telangana"},
         "geometry": {"type": "Polygon", "coordinates": [[[78, 17], [81, 17], [81, 20], [78, 20], [78, 17]]]}}]}
    km10 = line((79.0, 18.0), (79.0, 18.0 + 10 / 111.195))
    far = line((90.0, 25.0), (90.0, 25.0 + 10 / 111.195))
    f = fetched_from(STATES, states, "2026-12-02", "st1")
    f.update(fetched_from(ATTRS, payload([nhai_props(f"N/1/{k}/TS", length="10", adv_length="10") for k in "ABCDE"]),
                          "2026-12-02", "s1"))
    f.update(fetched_from(GEOM, layer(A=line((79.5, 18.5), (79.5, 18.59))), "2026-12-02", "g1"))
    f.update(fetched_from(FILL, layer(A=km10, B=km10, C=line((79.0, 18.0), (79.0, 18.5)), D=far), "2026-12-02", "x1"))
    layers = (STATES, ATTRS, GEOM, FILL)
    with engine.begin() as conn:
        for name, res in f.items():
            conn.execute(db.registry_snapshots.insert().values(
                id=res["snapshot_id"], run_id="t", source="nhai_dl", layer=name, snapshot_date="2026-12-02",
                fetched_at="2026-12-02T00:00:00", url="https://x", sha256=res["sha256"], status="ok"))
    out = dl.ingest(ctx, f, layers=layers)
    r = _routes(engine)
    assert r["N/1/A/TS"]["coordinates"][0] == [79.5, 18.5]  # the first layer's route is never replaced
    assert r["N/1/B/TS"]["coordinates"][0] == [79.0, 18.0]  # no route there: filled
    assert r["N/1/C/TS"] is None and r["N/1/D/TS"] is None and r["N/1/E/TS"] is None
    # C: 55 km drawn for a 10 km record; D: in no state of the record; E: in neither layer
    assert out["nhai_geometry_filled"] == 1 and out["nhai_geometry_held"] == 2
    # the first layer publishes B later: its route replaces the filled one, and the fill never takes it back
    f2 = fetched_from(GEOM, layer(A=line((79.5, 18.5), (79.5, 18.59)), B=line((79.7, 18.7), (79.7, 18.79))), "2026-12-03", "g2")
    f2.update(fetched_from(FILL, layer(A=km10, B=km10), "2026-12-03", "x2"))
    with engine.begin() as conn:
        conn.execute(db.registry_snapshots.insert().values(
            id="g2", run_id="t", source="nhai_dl", layer=GEOM.name, snapshot_date="2026-12-03",
            fetched_at="2026-12-03T00:00:00", url="https://x", sha256="g2", status="ok"))
    dl.ingest(ctx, f2, layers=layers)
    assert _routes(engine)["N/1/B/TS"]["coordinates"][0] == [79.7, 18.7]


# --- linking + the seed's like-for-like cost comparison ---------------------------------------------------------

def test_seed_link_and_cost_comparison(engine):
    seed = get_project("jagtial-karimnagar-nh563")
    assert "nhai:N/05032/01001/TS" in seed.registry_ids  # the config hook
    ctx = ctx_for(engine, [seed])
    with engine.begin() as conn:  # the Cabinet's per-section TCC as the PIB extractor stores it
        emit_cost(conn, None, item_type="document", item_id="pib-doc", key="tcc", cost_kind="sanctioned",
                  amount_inr=23_946_800_000, basis="total_project_cost", as_of_date="2026-06-03", source="pib",
                  source_url="https://pib.gov.in/x", evidence="Total Capital Cost (Rs Cr.): 2394.68", confidence=0.9,
                  extractor="rule", scope_note="per-section figure", project_id=seed.slug)
    dl.ingest(ctx, fetched_from(ATTRS, payload([nhai_props("N/05032/01001/TS")]), "2026-11-07", "s1"), layers=(ATTRS,))
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(select(db.costs).where(db.costs.c.project_id == seed.slug)).mappings()]
        link = conn.execute(select(db.links).where(db.links.c.item_type == "registry")).first()
        obs = conn.execute(select(db.events).where(db.events.c.event_type == "registry_observed")).first()
    assert link.status == "accepted" and link.linked_by == "manual"
    assert obs.project_id == seed.slug and "Balance for Award" in obs.title
    for r in rows:
        r["data"] = json.loads(r["data"])
    reg = [r for r in rows if r["extractor"] == "registry"]
    assert len(reg) == 1 and reg[0]["cost_kind"] == "sanctioned" and reg[0]["basis"] == "total_project_cost"
    assert reg[0]["amount_inr"] == 21_513_500_000 and reg[0]["source"] == "nhai_dl" and reg[0]["as_of_date"] is None
    cs = cost_summary(rows, seed)
    assert cs["sanctioned"]["amount_inr"] == 23_946_800_000  # the registry figure never replaces the sanction
    cmp_ = cs["registry_comparisons"][0]
    assert cmp_["comparable"] is True and cmp_["delta_inr"] == 2_433_300_000 and cmp_["delta_cr"] == 243.33
    assert cmp_["pct"] == 11.3 and cmp_["mode_changed"]["from"] == "HAM" and cmp_["mode_changed"]["to_family"] == "BOT"
    assert "HAM" in cmp_["note"] and "BOT" in cmp_["note"]


def test_unlinking_when_config_changes(engine):
    seed = get_project("jagtial-karimnagar-nh563")
    dl.ingest(ctx_for(engine, [seed]), fetched_from(ATTRS, payload([nhai_props("N/05032/01001/TS")]), "2026-11-07", "s1"),
              layers=(ATTRS,))
    other = ProjectConfig(slug=seed.slug, name=seed.name, state=seed.state, agency=seed.agency, nh_numbers=[],
                          registry_ids=[])
    with engine.begin() as conn:
        st = registry.link_projects(conn, [other])
        assert st["unlinked"] == 1
        assert conn.execute(select(db.links).where(db.links.c.item_type == "registry")).first() is None
        assert conn.execute(select(db.registry_projects.c.linked_project_id)).scalar() is None


# --- geometry helpers --------------------------------------------------------------------------------------------

def test_geometry_helpers():
    line = [[0, 0], [1, 0.0001], [2, 0], [3, 0.5], [4, 0]]
    assert geo.rdp(line, 0.01) == [[0, 0], [2, 0], [3, 0.5], [4, 0]]
    s = geo.simplify_lines({"type": "MultiLineString", "coordinates": [line, [[5, 5], [5, 5]]]}, 0.01, 3)
    assert s["type"] == "LineString" and s["coordinates"][0] == [0, 0]
    assert geo.line_midpoint({"type": "LineString", "coordinates": [[0, 0], [2, 0]]}) == [1.0, 0.0]
    sq = {"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]]}
    assert geo.point_in_polygon([1, 1], sq) and not geo.point_in_polygon([3, 1], sq)
    assert geo.AreaIndex([("Sq", sq)]).lookup([1.5, 0.5]) == "Sq"
