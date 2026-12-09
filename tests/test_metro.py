"""Metro / RRTS: catalogue matching, deterministic parsing of PIB releases and Parliament annexures, quote
verification, the daily snapshot diff (versions + events), OSM geometry, export shape, tender targets. Offline: real
document fixtures (tests/fixtures/metro_*.json) and synthetic facts; no network, no LLM."""

import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select

from infra_tracker import db
from infra_tracker.sources import metro_catalogue as mc
from infra_tracker.sources import metro_export as mx_export
from infra_tracker.sources import metro_extract as mx
from infra_tracker.sources import metro_osm as mo
from infra_tracker.sources import metro_registry as mr
from infra_tracker.sources import metro_store as ms
from infra_tracker.sources import metro_tables as mt

FIX = Path(__file__).parent / "fixtures"


def doc(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def cat():
    return mc.load()


@pytest.fixture
def meng(engine):
    ms.ensure_tables(engine)
    return engine


def by(facts, subject=None, field=None):
    return [f for f in facts if (subject is None or f["subject"] == subject) and (field is None or f["field"] == field)]


# --- catalogue ---------------------------------------------------------------------------------------------------

def test_catalogue_is_consistent(cat):
    assert len(cat.lines) >= 100 and len(cat.projects) >= 50
    for l in cat.lines.values():
        assert l.registry_id(cat).split(":")[0] in ("metro", "rrts")
        for p in l.projects:
            assert l.id in cat.projects[p].lines
    assert cat.lines["bmrcl-pink-line"].public_id(cat) == "metro-bmrcl-pink-line"
    assert cat.lines["ncrtc-delhi-meerut"].public_id(cat) == "rrts-ncrtc-delhi-meerut"


def test_norm_name():
    assert mc.norm_name("Bangalore Metro Rail Project Phase-2A & 2B") == "bangalore metro rail project phase 2a 2b"
    assert mc.norm_name("Delhi Metro Phase V (A)") == "delhi metro phase 5a"
    assert mc.norm_name("Pune Metro Line III") == "pune metro line 3"


@pytest.mark.parametrize("name,key", [
    ("Bangalore Metro Rail Project Phase-2", "bmrcl-phase-2"),
    ("Bangalore Metro Rail Project Phase-2A & 2B", "bmrcl-phase-2a-2b"),
    ("Delhi Metro Phase IV (03 Priority Corridors)", "dmrc-p4-priority"),
    ("Delhi Metro Phase IV (02 Remaining Corridors)", "dmrc-p4-balance"),
    ("Cabinet approves Rithala-Kundli corridor of Delhi Metro Phase-IV project", "dmrc-p4-rithala-kundli"),
    ("Delhi Metro Phase V (A)", "dmrc-p5a"),
    ("Chennai Metro Rail Project Phase 2", "cmrl-phase-2"),
    ("Pune Metro Rail Project Phase-1 Extension (Swargate to Katraj)", "pune-swargate-katraj"),
    ("Extension of Noida Metro Aqua line from Depot Station to Boraki MMTH", "noida-depot-boraki"),
    ("Navi Mumbai Metro Line 1", "navi-mumbai-line-1"),
    ("Delhi Meerut RRTS", "rrts-delhi-meerut"),
])
def test_official_names_map_to_projects(cat, name, key):
    assert mc.best_project(cat, name) == key


# --- quote verification ------------------------------------------------------------------------------------------

def test_quote_verification():
    text = "The total completion cost of the project is Rs.15,611 crore.\nIt has 31\n stations."
    f = {"field": "cost", "value": {"number": 15611.0}, "quote": "completion cost of the project is Rs.15,611 crore"}
    assert mx.verify(f, text)
    assert not mx.verify({**f, "value": {"number": 15711.0}}, text)  # the figure is not in the quote
    assert not mx.verify({**f, "quote": "completion cost is Rs.15,611 crore"}, text)  # the quote is not in the text
    # PDF line breaks inside a quote do not matter
    assert mx.verify({"field": "stations", "value": {"number": 31}, "quote": "It has 31 stations"}, text)
    assert mx.quote_has_number("Rs.Rs.9,857.85 crore", 9857.85)
    assert mx.quote_has_date("likely to be completed by December, 2026", "2026-12")
    assert not mx.quote_has_date("likely to be completed by December, 2026", "2027-12")


def test_llm_output_is_validated(cat):
    d = {"id": "x", "source": "metro_sansad", "title": "Q", "published_at": "2026-07-23",
         "body": "1 Bangalore Metro Rail Project Phase-2 26,405.14 72.09 95.70"}
    res = {"facts": [
        {"target": "project:bmrcl-phase-2", "name_as_written": "Bangalore Metro Rail Project Phase-2",
         "field": "progress_pct", "number": 95.7, "date": "", "text": "", "cost_kind": "none", "section_from": "",
         "section_to": "", "as_of": "2026-06", "quote": "Bangalore Metro Rail Project Phase-2 26,405.14 72.09 95.70"},
        # the target does not match the quoted row: dropped, then re-mapped from the name pattern
        {"target": "line:cmrl-line-3", "name_as_written": "Bangalore Metro Rail Project Phase-2", "field": "length_km",
         "number": 72.09, "date": "", "text": "", "cost_kind": "none", "section_from": "", "section_to": "",
         "as_of": "", "quote": "Bangalore Metro Rail Project Phase-2 26,405.14 72.09"},
        # an invented quote is kept but marked unverified (never shown)
        {"target": "project:bmrcl-phase-2", "name_as_written": "Bangalore Metro Rail Project Phase-2",
         "field": "target_date", "number": 0, "date": "2026-12", "text": "Dec 2026", "cost_kind": "none",
         "section_from": "", "section_to": "", "as_of": "", "quote": "expected to be completed by December 2026"},
    ]}
    out = mx.validate_llm(res, d, cat, ["namma-metro"])
    assert [f["subject"] for f in out] == ["project:bmrcl-phase-2"] * 3
    assert out[0]["verified"] and out[1]["verified"] and out[1]["mapping"] == "pattern"
    assert not out[2]["verified"]


# --- PIB rules ---------------------------------------------------------------------------------------------------

def test_pib_cabinet_release(cat):
    d = doc("metro_pib_cabinet_bmrcl_p3.json")
    facts = mx.finalize(mx.rule_pib(d, cat), d)
    p = "project:bmrcl-phase-3"
    sanc = by(facts, p, "sanctioned")
    assert sanc and sanc[0]["value"] == {"date": "2024-08-16", "body": "Union Cabinet"}
    cost = by(facts, p, "cost")[0]
    assert cost["value"]["number"] == 15611.0 and cost["value"]["kind"] == "sanctioned" and cost["verified"]
    assert by(facts, p, "length_km")[0]["value"]["number"] == 44.65
    assert by(facts, p, "stations")[0]["value"]["number"] == 31
    assert by(facts, "line:bmrcl-p3-jp-nagar-kempapura", "length_km")[0]["value"]["number"] == 32.15
    assert by(facts, "line:bmrcl-p3-hosahalli-kadabagere", "stations")[0]["value"]["number"] == 9
    assert all(f["verified"] for f in facts)


def test_pib_opening_release(cat):
    d = doc("metro_pib_opening_indore.json")
    facts = mx.finalize(mx.rule_pib(d, cat), d)
    op = by(facts, "line:mpmrcl-indore-yellow-line", "opened")
    assert op and op[0]["value"]["date"] == "2026-09-05" and op[0]["verified"]
    # a sentence recalling an earlier opening is not dated by the release
    hist = {"title": "Namo Bharat completes a year", "published_at": "2026-10-18", "source": "metro_pib",
            "body": "Namo Bharat operations commenced in October 2023 with the inauguration of the 17 km priority "
                    "section between Sahibabad and Duhai."}
    assert not by(mx.rule_pib(hist, cat), field="opened")


# --- Parliament annexure tables ----------------------------------------------------------------------------------

def test_annexure_progress_cost_table(cat):
    d = doc("metro_sansad_ls845.json")
    tables = mt.split_tables(d["body"])
    assert [k for k, _ in tables[0]["columns"]] == ["cost", "length_km", "progress_pct"] and tables[0]["as_of"] == "2026-06"
    facts = mt.doc_facts(d, cat)
    assert facts and all(f["verified"] for f in facts)
    p2 = {f["field"]: f["value"]["number"] for f in by(facts, "project:bmrcl-phase-2")}
    assert p2 == {"cost": 26405.14, "length_km": 72.09, "progress_pct": 95.7}
    # "Phase 2" stays in the name: Chennai's row is the project, not the city
    assert by(facts, "project:cmrl-phase-2", "progress_pct")[0]["value"]["number"] == 54.62
    assert by(facts, "project:cmrl-phase-2", "progress_pct")[0]["as_of"] == "2026-06"
    # the funds-released table is never read as project costs
    assert not [f for f in facts if f["field"] == "cost" and f["value"]["number"] == 2254.0]
    # "Preliminary works under progress" = approved, construction not started
    st = by(facts, "project:lucknow-1b", "status")
    assert st and st[0]["value"]["text"] == "approved_not_started"


def test_annexure_sanction_phrases(cat):
    facts = mt.doc_facts(doc("metro_sansad_ls1943.json"), cat)
    s = by(facts, "project:noida-depot-boraki", "sanctioned")
    assert s and s[0]["value"]["date"] == "2025-07-24"
    assert by(facts, "project:jaipur-phase-2", "sanctioned")[0]["value"]["date"] == "2026-04-28"


def test_annexure_original_and_expected_completion(cat):
    facts = mt.doc_facts(doc("metro_sansad_rs853.json"), cat)
    t = by(facts, "line:mmrda-line-4", "target_date")
    assert {(f["value"]["date"], f["value"].get("basis")) for f in t} == {("2021-07", "sanction"), ("2025-12", None)}
    hist = mr._target_history([{**f, "id": str(i), "tier": "official", "source": "sansad"} for i, f in enumerate(t)])
    assert [h["date"] for h in hist] == ["2021-07", "2025-12"] and hist[1]["moved_by_days"] > 1500


def test_annexure_sections_opened(cat):
    facts = mt.doc_facts(doc("metro_sansad_rs229.json"), cat)
    green = by(facts, "line:dmrc-green-line", "opened")
    assert green and green[0]["value"]["km"] == 11.18 and green[0]["value"]["fy"] == "2018-19"
    assert all(f["verified"] for f in by(facts, field="opened"))
    # a section row never becomes the line's own length
    assert not by(facts, "line:dmrc-green-line", "length_km")
    # the project's name leading the cell comes off: 'Metro Railway Kolkata Noapara to Dakshineswar 4.1' is the Blue
    # Line's stretch (Noapara is also the Yellow Line's end, Dakshineswar is not)
    blue = by(facts, "line:kolkata-blue-line", "opened")
    assert blue and (blue[0]["value"]["from"], blue[0]["value"]["to"], blue[0]["value"]["km"]) == ("Noapara", "Dakshineswar", 4.1)
    assert all(not f["value"]["from"].startswith(("Delhi Metro", "Kolkata Metro", "Bangalore Metro"))
               for f in by(facts, field="opened"))


# --- snapshot: baseline, then a change is a version + events ----------------------------------------------------

def _put(conn, subject, field, value, *, doc_id="d1", url="https://sansad.in/x.pdf", published="2026-02-05",
         quote="row", source="sansad", tier="official", verified=True):
    d = {"id": doc_id, "source": f"metro_{source}", "url": url, "title": "Q", "published_at": published}
    f = {"subject": subject, "field": field, "value": value, "quote": quote, "verified": verified,
         "mapping": "pattern", "confidence": 0.8}
    ms.replace_doc_facts(conn, d, f"rule-{field}-{subject}", [f], "t")


def test_snapshot_baseline_then_changes(meng, cat):
    with meng.begin() as conn:
        _put(conn, "project:surat-metro", "sanctioned", {"date": "2019-03-07", "body": "Union Cabinet"}, doc_id="p1",
             source="pib", published="2019-03-07")
        _put(conn, "project:surat-metro", "cost", {"number": 12020.32, "kind": "sanctioned"}, doc_id="p1",
             source="pib", published="2019-03-07")
        _put(conn, "project:surat-metro", "progress_pct", {"number": 60.0}, doc_id="s1", published="2025-03-01")
        _put(conn, "project:surat-metro", "target_date", {"date": "2025-06", "text": "June, 2025"}, doc_id="s1",
             published="2025-03-01")
        _put(conn, "line:gmrc-surat-line-1", "length_km", {"number": 21.61}, doc_id="p1", source="pib",
             published="2019-03-07")
        # Wikipedia-only figure: stored, never shown
        _put(conn, "line:gmrc-surat-line-2", "stations", {"number": 18}, doc_id="w1", source="wikipedia",
             tier="wikipedia", url="https://en.wikipedia.org/wiki/Surat_Metro")
    s1 = mr.snapshot(meng, cat, today=date(2026, 3, 1), log=lambda *a: None)
    assert s1["new"] > 90 and s1["events"] == 0  # the baseline has no events
    with meng.connect() as conn:
        row = conn.execute(select(db.registry_projects).where(db.registry_projects.c.id == "metro:gmrc-surat-line-1")).mappings().first()
    assert row["status_key"] == "under_construction" and row["scheduled_completion_date"] == "2025-06"
    assert row["late_by_days"] == 244 and row["public_id"] == "metro-gmrc-surat-line-1"
    # a later Parliament answer: new progress and a later target; the line's first section opens
    with meng.begin() as conn:
        _put(conn, "project:surat-metro", "progress_pct", {"number": 81.1}, doc_id="s2", published="2026-07-23")
        _put(conn, "project:surat-metro", "target_date", {"date": "2027-03", "text": "March, 2027"}, doc_id="s2",
             published="2026-07-23")
        _put(conn, "line:gmrc-surat-line-1", "opened", {"date": "2026-08-01", "km": 6.5, "from": "Sarthana",
                                                        "to": "Kapodra"}, doc_id="n1", source="news",
             tier="news", published="2026-08-01", url="https://example.com/surat")
    s2 = mr.snapshot(meng, cat, today=date(2026, 8, 2), log=lambda *a: None)
    assert s2["changed"] >= 2
    with meng.connect() as conn:
        evs = {e.event_type: e for e in conn.execute(select(db.events).where(
            db.events.c.item_id == "metro:gmrc-surat-line-1")).fetchall()}
        vers = conn.execute(select(db.registry_project_versions).where(
            db.registry_project_versions.c.registry_id == "metro:gmrc-surat-line-1")).fetchall()
    assert {"scheduled_completion_changed", "progress_reported", "registry_status_changed",
            "metro_section_opened"} <= set(evs)
    assert db.loads(evs["scheduled_completion_changed"].data)["delta_days"] == 638
    assert evs["metro_section_opened"].source_url == "https://example.com/surat"
    assert [v.kind for v in sorted(vers, key=lambda v: v.version)] == ["baseline", "change"]
    # an unchanged day adds no version
    s3 = mr.snapshot(meng, cat, today=date(2026, 8, 2), log=lambda *a: None)
    assert s3["changed"] == 0 and s3["events"] == 0
    # the Wikipedia-only station count is listed as unverified, not used
    with meng.connect() as conn:
        a = json.loads(conn.execute(select(db.registry_projects.c.attrs).where(
            db.registry_projects.c.id == "metro:gmrc-surat-line-2")).scalar())
    assert a["stations"] is None and a["unverified"][0]["field"] == "stations"
    # cost lineage reaches the shared costs table (item_type metro_project)
    with meng.connect() as conn:
        c = conn.execute(select(db.costs).where(db.costs.c.item_type == "metro_project",
                                                db.costs.c.item_id == "surat-metro")).fetchall()
    assert [x.amount_inr for x in c] == [120203200000]


# --- export ------------------------------------------------------------------------------------------------------

def test_export_shape(meng, cat, tmp_path):
    with meng.begin() as conn:
        _put(conn, "project:dmrc-p4-rithala-kundli", "sanctioned", {"date": "2024-12-06", "body": "Union Cabinet"},
             doc_id="p1", source="pib", published="2024-12-06")
        _put(conn, "project:dmrc-p4-rithala-kundli", "cost", {"number": 6230.0, "kind": "sanctioned",
                                                              "basis_text": "completion cost"}, doc_id="p1",
             source="pib", published="2024-12-06")
        _put(conn, "project:dmrc-p4-rithala-kundli", "cost", {"number": 6230.99, "kind": "unspecified"}, doc_id="s1")
        _put(conn, "project:dmrc-p4-rithala-kundli", "progress_pct", {"number": 3.02}, doc_id="s1")
        _put(conn, "project:dmrc-p4-rithala-kundli", "target_date", {"date": "2026-01", "text": "Jan 2026"}, doc_id="s1")
    mr.snapshot(meng, cat, today=date(2026, 11, 9), log=lambda *a: None)
    files = mx_export.build(meng, today=date(2026, 11, 9), cat=cat)
    out = tmp_path / "data"
    mx_export.write(files, out)
    assert mx_export.check(out) == []
    idx = json.loads((out / "metro/index.json").read_text())
    assert sum(idx["totals"]["by_status"].values()) == idx["totals"]["lines"]
    assert idx["geometry"]["licence"] == "ODbL-1.0"
    card = json.loads((out / "metro/lines/metro-dmrc-red-ext-rithala-kundli.json").read_text())
    for k in mx_export.CARD_KEYS:
        assert k in card
    assert card["agency"] == "metro" and card["status"]["key"] == "under_construction"
    assert card["status"]["late"] is True and "Jan-2026" in card["status"]["late_text"]
    assert card["plain"]["cost"]["cost_cr"] == 6230.0 and card["plain"]["cost"]["scope"] == "line"
    assert card["plain"]["cost"]["source"]["source"] == "pib"
    when = [l["text"] for l in card["plain"]["when"]["lines"]]
    assert any("Union Cabinet on 06-Dec-2024" in t for t in when)
    for line in card["plain"]["when"]["lines"]:
        assert line["source"] and line["source"]["url"]  # every plain claim carries its source
    geo = json.loads((out / "geo/metro.geojson").read_text())
    assert geo["attribution"] == "© OpenStreetMap contributors" and geo["licence"] == "ODbL-1.0"
    mn = json.loads((out / "metro/lines.min.json").read_text())
    assert set(mx_export.MIN_KEYS) <= set(mn["rows"][0])
    assert {r["cat"] for r in mn["rows"] if r["agency"] == "metro"} == {"metro"}  # 2.7 map filter
    assert all(r["cat"] == "fast" for r in mn["rows"] if r["agency"] == "rrts")
    assert all(f["properties"]["cat"] in ("metro", "fast") for f in geo["features"])
    stn = json.loads((out / "geo/metro-stations.geojson").read_text())
    assert all(f["properties"]["cat"] in ("metro", "fast") for f in stn["features"])
    # stale cards are pruned
    (out / "metro/lines/metro-gone.json").write_text("{}")
    mx_export.write(files, out)
    assert not (out / "metro/lines/metro-gone.json").exists()


# --- OpenStreetMap ---------------------------------------------------------------------------------------------------

def test_osm_build(cat):
    way = lambda i, pts, role="": {"type": "way", "ref": i, "role": role,
                                   "geometry": [{"lon": x, "lat": y} for x, y in pts]}
    payload = {"elements": [
        {"type": "relation", "id": 1, "tags": {"route": "subway", "network": "Delhi Metro", "ref": "1",
                                               "name": "Red Line"},
         "members": [way(10, [(77.10, 28.70), (77.15, 28.70), (77.20, 28.70)]), way(11, [(77.20, 28.70), (77.25, 28.70)])]},
        {"type": "relation", "id": 2, "tags": {"route": "subway", "network": "Lahore Metro", "ref": "O"},
         "members": [way(20, [(74.3, 31.5), (74.4, 31.5)])]},
        {"type": "way", "id": 30, "tags": {"railway": "construction", "construction": "subway",
                                           "name": "Namma Metro Pink Line"},
         "geometry": [{"lon": 77.60, "lat": 12.90}, {"lon": 77.61, "lat": 12.95}]},
        {"type": "node", "id": 40, "lat": 28.7001, "lon": 77.15, "tags": {"railway": "station", "station": "subway",
                                                                         "name": "Pitampura"}},
        {"type": "node", "id": 41, "lat": 28.80, "lon": 77.15, "tags": {"railway": "station", "station": "subway",
                                                                       "name": "Far away"}},
    ]}
    b = mo.build(cat, payload)
    assert b["geoms"]["dmrc-red-line"]["source"] == "osm_route" and b["geoms"]["dmrc-red-line"]["osm_ids"] == [1]
    assert b["geoms"]["bmrcl-pink-line"]["source"] == "osm_construction"
    assert not any(g["osm_ids"] == [2] for g in b["geoms"].values())  # a neighbour's line matches no catalogue line
    assert [s["name"] for s in b["stations"]] == ["Pitampura"] and b["stations"][0]["lines"] == ["dmrc-red-line"]
    assert 13 < b["geoms"]["dmrc-red-line"]["length_km"] < 16


def _scan():
    """A metro scan of a local extract (corridor_osm.extract_metro), in miniature."""
    w = lambda i, pts, **t: {"id": i, "tags": t, "coords": [list(p) for p in pts]}
    return {"source": "india-261208.osm.pbf", "made_at": "2026-12-09T16:05:53+00:00", "osm_base": "2026-12-08T21:21:32Z",
            "ways": [w(10, [(77.10, 28.70), (77.15, 28.70), (77.20, 28.70)], railway="subway"),
                     w(11, [(77.20, 28.70), (77.25, 28.70)], railway="subway"),
                     w(12, [(77.15, 28.7002), (77.151, 28.7002)], railway="platform"),
                     w(20, [(74.3, 31.5), (74.4, 31.5)], railway="subway"),
                     w(30, [(77.60, 12.90), (77.61, 12.95)], railway="construction", construction="subway",
                       name="Namma Metro Pink Line"),
                     w(31, [(77.60, 12.80), (77.61, 12.85)], railway="construction", name="Some works"),
                     w(40, [(72.87, 19.05), (72.84, 18.98)], railway="monorail")],
            "relations": [{"id": 1, "tags": {"route": "subway", "network": "Delhi Metro", "ref": "1", "name": "Red Line"},
                           "ways": [10, 11, 12], "roles": ["", "", "platform"]},
                          {"id": 2, "tags": {"route": "subway", "network": "Lahore Metro", "ref": "O"}, "ways": [20],
                           "roles": [""]},
                          {"id": 3, "tags": {"route_master": "subway", "network": "Delhi Metro"}, "ways": [],
                           "roles": []},
                          {"id": 6567848, "tags": {"disused:route": "monorail", "network": "MMRDA", "ref": "Mono 1"},
                           "ways": [40], "roles": [""]}],
            "stations": [{"id": "node/40", "lon": 77.15, "lat": 28.7001,
                          "tags": {"railway": "station", "station": "subway", "name": "Pitampura",
                                   "name:hi": "पीतमपुरा"}},
                         {"id": "way/41", "lon": 77.20, "lat": 28.7003,
                          "tags": {"railway": "station", "station": "subway", "name": "Kohat Enclave"}},
                         {"id": "node/42", "lon": 77.25, "lat": 28.7001,
                          "tags": {"construction:railway": "station", "name": "Not in the query"}}]}


def test_osm_from_extract_keeps_the_overpass_selection(cat):
    scan = _scan()
    p = mo.from_extract(scan, {6567848})
    by_id = {(e["type"], e["id"]): e for e in p["elements"]}
    assert p["osm3s"]["timestamp_osm_base"] == "2026-12-08T21:21:32Z"
    assert ("relation", 3) not in by_id                       # a route master: not a route the query asked for
    assert ("relation", 6567848) in by_id                     # named by the catalogue's osm_ids: read, disused or not
    assert ("relation", 6567848) not in {(e["type"], e["id"]) for e in mo.from_extract(scan)["elements"]}
    assert [m["role"] for m in by_id[("relation", 1)]["members"]] == ["", "", "platform"]
    assert ("way", 30) in by_id and ("way", 31) not in by_id  # metro works yes, works of no stated kind no
    assert ("way", 10) not in by_id                            # finished track comes through its route relation only
    assert ("way", 41) in by_id and ("node", 42) not in by_id   # a station area is read; a lifecycle-only tag is not
    b = mo.build(cat, p)
    assert b["geoms"]["dmrc-red-line"]["source"] == "osm_route" and 13 < b["geoms"]["dmrc-red-line"]["length_km"] < 16
    assert b["geoms"]["bmrcl-pink-line"]["source"] == "osm_construction"
    assert not any(g["osm_ids"] == [2] for g in b["geoms"].values())
    st = {s["name"]: s for s in b["stations"]}
    assert st["Pitampura"]["name_hi"] == "पीतमपुरा" and st["Pitampura"]["lines"] == ["dmrc-red-line"]
    assert st["Kohat Enclave"]["id"] == "osm:way/41"


def test_osm_from_an_older_scan_drops_platform_ways(cat):
    scan = _scan()
    for r in scan["relations"]:
        r.pop("roles")
    rel = next(e for e in mo.from_extract(scan)["elements"] if e["type"] == "relation" and e["id"] == 1)
    assert [m["ref"] for m in rel["members"]] == [10, 11] and {m["role"] for m in rel["members"]} == {""}


def test_osm_crawl_reads_the_local_extract(meng, cat, tmp_path):
    import gzip
    path = tmp_path / "metro-india-261208.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(_scan(), f)
    res = mo.read_extract(meng, path, log=lambda *a: None)
    assert res["status"] == "works" and "india-261208.osm.pbf" in res["detail"]
    with meng.connect() as conn:
        row = conn.execute(select(ms.metro_osm)).one()
    assert row.status == "ok" and row.osm_base == "2026-12-08T21:21:32Z" and row.endpoint.startswith("local extract")
    sid, stored = mo.latest_stored(meng)               # the recorded copy, checked against its sha256
    assert sid == row.id and stored["source"] == "india-261208.osm.pbf"
    b = mo.build(cat, mo.as_payload(stored))
    assert "dmrc-red-line" in b["geoms"]
    out = mo.crawl(meng, "run", cat, {"offline": True}, log=lambda *a: None)
    assert out["status"] == "works" and "recorded copy" in out["detail"]
    with meng.connect() as conn:
        assert conn.execute(select(ms.metro_line_geoms.c.line_id)).scalars().all()


# --- tenders -----------------------------------------------------------------------------------------------------

def test_tender_targets(meng, cat):
    from infra_tracker.sources import metro_tenders
    from infra_tracker.tender_link import TenderView, score_target
    mr.snapshot(meng, cat, today=date(2026, 11, 9), log=lambda *a: None)
    targets = {t.project_id: t for t in metro_tenders.tender_targets(meng)}
    t = targets["metro-dmrc-p4-lajpat-nagar-saket"]
    tv = TenderView("x", "cppp", "Delhi Metro Rail Corporation Limited", "Delhi Metro Rail Corporation Limited",
                    "Signalling for Lajpat Nagar - Saket G Block corridor", "Signalling for Lajpat Nagar - Saket G Block corridor",
                    "Delhi", None, "metro", "works")
    s, _ = score_target(t, tv)
    assert s >= 0.6
    other = targets["metro-cmrl-line-3"]
    assert score_target(other, tv)[0] == 0.0  # Chennai's line never matches a DMRC tender
    assert mc.tender_target(cat, "cppp", "Chennai Metro Rail Limited", "Viaduct works corridor-3")["line"] == "cmrl-line-3"


def test_rrts_is_a_fast_train_on_lines_and_stations():
    rows = [{"id": "registry:rrts", "public_id": "rrts-ncrtc-delhi-meerut", "agency": "rrts", "name": "Namo Bharat",
             "geometry": json.dumps({"type": "LineString", "coordinates": [[77.2, 28.6], [77.7, 29.0]]})},
            {"id": "registry:m", "public_id": "metro-dmrc-red", "agency": "metro", "name": "Red Line",
             "geometry": json.dumps({"type": "LineString", "coordinates": [[77.1, 28.7], [77.3, 28.7]]})}]
    cards = {r["id"]: {"status": {"key": "partly_open", "late": False}, "raw": {"system": "s", "city": "Delhi", "route": "osm"}}
             for r in rows}
    fc = mx_export.lines_geojson(rows, cards)
    assert {f["properties"]["id"]: f["properties"]["cat"] for f in fc["features"]} == {
        "rrts-ncrtc-delhi-meerut": "fast", "metro-dmrc-red": "metro"}
    st = [{"id": "s1", "lines": json.dumps(["L-rrts"]), "lon": 77.5, "lat": 28.8, "name": "Meerut South", "system": "rrts",
           "status": "open"},
          {"id": "s2", "lines": json.dumps(["L-rrts", "L-red"]), "lon": 77.2, "lat": 28.6, "name": "Anand Vihar",
           "system": "dmrc", "status": "open"}]
    pid_of = {"L-rrts": "rrts-ncrtc-delhi-meerut", "L-red": "metro-dmrc-red"}
    cat_of = {"rrts-ncrtc-delhi-meerut": "fast", "metro-dmrc-red": "metro"}
    got = {f["properties"]["name"]: f["properties"]["cat"] for f in mx_export.stations_geojson(st, pid_of, cat_of)["features"]}
    assert got == {"Meerut South": "fast", "Anand Vihar": "metro"}  # a shared interchange stays with the metro


# --- what official text says is open (metro_openings: rules only) -----------------------------------------------

def _pib(title, body, published="2026-02-22"):
    return {"id": "x", "source": "metro_pib", "title": title, "body": body, "published_at": published}


def _ans(body, title="Lok Sabha 18 Unstarred Q.3000: Namo Bharat Regional Rapid Transit System", published="2026-08-06"):
    return {"id": "y", "source": "metro_sansad", "title": title, "body": body, "published_at": published}


RRTS_TITLE = "Prime Minister inaugurates India’s first Namo Bharat RRTS and dedicates Delhi–Meerut Namo Bharat Corridor to the Nation"
RRTS = "line:ncrtc-delhi-meerut"
MEERUT = "line:ncrtc-meerut-metro"


def test_title_dedicating_the_whole_corridor_is_a_full_opening(cat):
    from infra_tracker.sources import metro_openings as mop
    d = _pib(RRTS_TITLE, "The Prime Minister inaugurated the Namo Bharat Rapid Rail and the Meerut Metro route today in "
                         "Meerut, describing the project as a new surge of energy. The integrated system uses the Metro "
                         "for travel within the city.")
    facts = mx.finalize(mop.doc_facts(d, cat), d)
    st = by(facts, RRTS, "status")
    assert [f["value"]["text"] for f in st] == ["operational"] and st[0]["quote"] == RRTS_TITLE and st[0]["verified"]
    # the release states no length: none is assumed, and the Meerut Metro gets an opening, not a status
    assert not by(facts, field="operational_km") and not by(facts, MEERUT, "status")
    assert [f["value"]["date"] for f in by(facts, RRTS, "opened")] == ["2026-02-22"]
    assert [f["value"]["date"] for f in by(facts, MEERUT, "opened")] == ["2026-02-22"]
    # a section dedicated in the title, or a body that opens only a section, never opens the whole corridor
    sec_title = _pib("PM dedicates priority section of Delhi–Meerut Namo Bharat Corridor to the Nation", d["body"])
    assert not by(mop.doc_facts(sec_title, cat), field="status")
    sec_body = _pib(RRTS_TITLE, "The Prime Minister today inaugurated the 17 km priority section of the Delhi-Ghaziabad-"
                                "Meerut RRTS Corridor between Sahibabad and Duhai Depot.", published="2023-10-20")
    assert not by(mop.doc_facts(sec_body, cat), field="status")
    # a visit announced ahead is not an opening
    assert not mop.doc_facts(_pib("PM to dedicate Delhi–Meerut Namo Bharat Corridor to the Nation on 22nd February",
                                  d["body"]), cat)


def test_fully_operational_sentence_in_a_parliament_answer(cat):
    from infra_tracker.sources import metro_openings as mop
    d = _ans("Will the Minister be pleased to state:\n(a) the milestones achieved following the full \n"
             "operationalisation of the 82- kilometre Delhi-Ghaziabad-Meerut corridor \nin February, 2026;\n \nANSWER\n"
             "(a): The 82.15 Km long India’s first Namo Bharat Regional Rapid \nTransit System (RRTS) corridor namely, "
             "Delhi -Ghaziabad-Meerut RRTS \ncorridor (which includes 23 km of Meerut metro network on same \n"
             "infrastructure) has become fully operational since February, 2026.  \n  \n…2/- \n-2- \n"
             "(c): The Delhi -Ghaziabad-Meerut Namo Bharat RRTS \ncorridor is fully operational since February, 2026. "
             "Further, the corridors from Delhi to Karnal \nand Delhi to Bawal are likely to be fully operational "
             "once sanctioned.\n")
    facts = mx.finalize(mop.doc_facts(d, cat), d)
    assert all(f["verified"] for f in facts)  # quotes join the PDF's wrapped lines; they still match the stored text
    assert {(f["value"]["text"], f["value"].get("since")) for f in by(facts, RRTS, "status")} == {("operational", "2026-02")}
    assert [f["value"]["number"] for f in by(facts, RRTS, "operational_km")] == [82.15]
    # the Meerut Metro's share of the corridor: a length, never a status of its own
    share = by(facts, MEERUT, "operational_km")
    assert [(f["value"]["number"], f["value"]["part_of"]) for f in share] == [(23.0, "ncrtc-delhi-meerut")]
    assert not by(facts, MEERUT, "status")
    # nothing is read from the question, and a plan ('likely to be fully operational') is not a report
    assert {f["subject"] for f in facts} == {RRTS, MEERUT}


def test_a_section_fully_operational_never_opens_the_line(cat):
    from infra_tracker.sources import metro_openings as mop
    d = _pib("Cabinet approves Kochi Metro Rail Project Phase-II from JLN Stadium to Infopark via Kakkanad",
             "Phase-I in Kochi from Aluva to Petta, covering a length of 25.6 Km with 22 stations at an estimated "
             "completion cost of Rs.5181.79 crore is fully operational.", published="2022-09-07")
    facts = mx.finalize(mop.doc_facts(d, cat), d)
    km = by(facts, "line:kmrl-line-1", "operational_km")
    assert [(f["value"]["number"], f["value"]["from"], f["value"]["to"], f["verified"]) for f in km] == \
        [(25.6, "Aluva", "Petta", True)]
    assert not by(facts, field="status")  # Aluva – Petta is not the line's two ends (Aluva – Thrippunithura)


def test_dated_section_openings(cat):
    from infra_tracker.sources import metro_openings as mop
    kol = _pib("Metro Railway witnessed an unprecedented growth in development of infrastructure during 2021",
               "The Prime Minister inaugurated the extended stretch of North-South Metro from Noapara to Dakshineswar "
               "(4.1 Km length) on 22.02.2021 & flagged off the first Metro on this stretch. This extension helps the "
               "people of Kolkata.", published="2022-01-03")
    f = by(mx.finalize(mop.doc_facts(kol, cat), kol), "line:kolkata-blue-line", "opened")
    assert len(f) == 1 and f[0]["verified"] and f[0]["as_of"] == "2022-01-03"
    assert f[0]["value"] == {"date": "2021-02-22", "km": 4.1, "from": "Noapara", "to": "Dakshineswar",
                             "text": "section opened", "whole": False}
    assert f[0]["quote"].startswith("inaugurated the extended stretch")  # the words from the verb on: no person's name
    pat = _ans("PATNA METRO RAIL PROJECT\n(a) whether metro services were commenced only for a short distance;\nANSWER\n"
               "(a) to (e): Patna Metro Rail Project comprises two corridors of total length of 32.507 km \n"
               "namely (i) Danapur- Mithapur- KhemniChak (17.932 km) and (ii) Patna Railway \nstation- Gandhi Maidan- "
               "New ISBT (14.575 km). Further, a section of 3.0  km \nfrom Patliputra Bus Terminal to Bhootnath has been "
               "operationalised on \n06.10.2025. The complete project \ncommissioning is in September, 2030.\n",
               title="Lok Sabha 18 Unstarred Q.4561: Patna Metro Rail Project", published="2026-03-19")
    facts = mx.finalize(mop.doc_facts(pat, cat), pat)
    f = by(facts, "line:pmrcl-blue-line", "opened")
    assert len(f) == 1 and f[0]["verified"] and (f[0]["value"]["date"], f[0]["value"]["km"]) == ("2025-10-06", 3.0)
    assert (f[0]["value"]["from"], f[0]["value"]["to"]) == ("Patliputra Bus Terminal", "Bhootnath")
    assert not by(facts, field="status") and not by(facts, "line:pmrcl-red-line")
    # works begun, and openings still ahead, are not sections opened
    for body in ("The construction work on 9 km long priority section of Corridor-1 of Kanpur Metro from IIT Kanpur to "
                 "Motijheel was inaugurated on 15.11.2019 by the Chief Minister.",
                 "The section of Kanpur Metro from IIT Kanpur to Motijheel will be inaugurated on 28.12.2021."):
        assert not mop.doc_facts(_pib("Kanpur Metro Rail Project", body, published="2021-12-28"), cat)


NAGPUR_TITLE = "PM lays foundation stone of ‘Nagpur Metro phase- II’ and dedicates ‘Nagpur Metro Phase I’ to the nation"


def test_a_project_dedication_opens_a_line_only_between_its_two_ends(cat):
    from infra_tracker.sources import metro_openings as mop
    d = _pib(NAGPUR_TITLE, "The Prime Minister dedicated ‘Nagpur Metro Phase I’ to the nation, and laid the foundation "
             "stone of ‘Nagpur Metro phase- II’ at Khapri Metro Station today.\nIn yet another step, the Prime Minister "
             "dedicated ‘Nagpur Metro Phase I’ to the nation and flagged off two metro trains - from Khapri to Automotive "
             "Square (Orange Line) and from Prajapati Nagar to Lokmanya Nagar (Aqua line) - at Khapri Metro Station.",
             published="2022-12-11")
    facts = mx.finalize(mop.doc_facts(d, cat), d)
    op = {f["subject"]: f["value"] for f in by(facts, field="opened")}
    assert (op["line:nagpur-orange-line"]["from"], op["line:nagpur-orange-line"]["to"]) == ("Khapri", "Automotive Square")
    assert (op["line:nagpur-aqua-line"]["from"], op["line:nagpur-aqua-line"]["to"]) == ("Prajapati Nagar", "Lokmanya Nagar")
    assert {f["subject"] for f in by(facts, field="status")} == {"line:nagpur-orange-line", "line:nagpur-aqua-line"}
    assert not by(facts, "line:nagpur-phase-2") and all(f["verified"] for f in facts)
    # trains over a part of the Orange Line: an opening, and no status for that line
    part = _pib(NAGPUR_TITLE, d["body"].replace("from Khapri to Automotive Square", "from Khapri to Sitabuldi"),
                published="2022-12-11")
    pf = mop.doc_facts(part, cat)
    assert {f["subject"] for f in by(pf, field="status")} == {"line:nagpur-aqua-line"}
    assert by(pf, "line:nagpur-orange-line", "opened")[0]["value"]["whole"] is False


def test_end_to_end_between_both_ends_in_an_opening_release(cat):
    from infra_tracker.sources import metro_openings as mop
    body = ("The connecting link between Mayur Vihar Pocket-1 and Trilokpuri - Sanjay Lake Metro stations of Pink Line "
            "was inaugurated today. The missing link in Trilokpuri is now being bridged to allow seamless and end to end "
            "travel through Delhi Metro’s longest corridor of 59 kilometers between Majlis Park and Shiv Vihar.")
    d = _pib("Mayur Vihar Pocket – 1 to Trilokpuri - Sanjay Lake Metro stations of Pink Line inaugurated", body,
             published="2021-08-06")
    facts = mx.finalize(mop.doc_facts(d, cat), d)
    assert [f["value"]["text"] for f in by(facts, "line:dmrc-pink-line", "status")] == ["operational"]
    assert [f["value"]["number"] for f in by(facts, "line:dmrc-pink-line", "operational_km")] == [59.0]
    # the same words outside an opening release (a later feature launch), or with one end only, say nothing
    later = _pib("Driverless Train Operations on the Pink Line of the Delhi Metro", body.split(". ")[1], published="2021-11-25")
    assert not mop.doc_facts(later, cat)
    one_end = _pib(d["title"], body.replace("between Majlis Park and Shiv Vihar", "up to Shiv Vihar"), published="2021-08-06")
    assert not by(mop.doc_facts(one_end, cat), field="status")


def test_section_openings_never_make_a_line_fully_open(meng, cat):
    def put(subject, field, value, doc_id, published, source="sansad"):
        with meng.begin() as conn:
            _put(conn, subject, field, value, doc_id=doc_id, published=published, source=source)

    # Patna Blue: one 3 km section; Meerut Metro: its 23 km share of the corridor; Kolkata Blue: a 4.1 km extension
    put("line:pmrcl-blue-line", "opened", {"date": "2025-10-06", "km": 3.0, "from": "Patliputra Bus Terminal",
                                           "to": "Bhootnath", "whole": False}, "q4561", "2026-03-19")
    put("line:ncrtc-meerut-metro", "opened", {"date": "2026-02-22", "km": None}, "p2231487", "2026-02-22", "pib")
    put("line:ncrtc-meerut-metro", "operational_km", {"number": 23.0, "part_of": "ncrtc-delhi-meerut"}, "q3000", "2026-08-06")
    # Delhi–Meerut: 55 of 82 km in Aug-2025, then the dedication title and 'fully operational' in Parliament
    put("project:rrts-delhi-meerut", "length_km", {"number": 82.15}, "q1", "2025-07-24")
    put("project:rrts-delhi-meerut", "target_date", {"date": "2025-06", "text": "June, 2025"}, "q0", "2023-12-11")
    put("line:ncrtc-delhi-meerut", "operational_km", {"number": 55.0}, "q4805", "2025-08-21")
    put("line:ncrtc-delhi-meerut", "status", {"text": "operational"}, "p2231487", "2026-02-22", "pib")
    put("line:ncrtc-delhi-meerut", "status", {"text": "operational", "since": "2026-02"}, "q3000", "2026-08-06")
    put("line:ncrtc-delhi-meerut", "operational_km", {"number": 82.15}, "q3000", "2026-08-06")
    # Nagpur Orange: the same opening in a table row (FY) and in a dated release is counted once
    put("line:nagpur-orange-line", "opened", {"fy": "2018-19", "km": 13.5, "from": "Nagpur Metro Rail Project Khapri",
                                              "to": "Sitabuldi"}, "rs229", "2024-02-05")
    put("line:nagpur-orange-line", "opened", {"date": "2019-03-07", "km": 13.5}, "p1568013", "2019-03-07", "pib")
    put("line:nagpur-orange-line", "opened", {"fy": "2022-23", "km": 6.31, "from": "Nagpur Metro Automotive Square",
                                              "to": "Sitabuldi"}, "rs229b", "2024-02-05")
    mr.snapshot(meng, cat, today=date(2026, 11, 26), log=lambda *a: None)
    with meng.connect() as conn:
        rows = {r["native_id"]: (r, json.loads(r["attrs"])) for r in conn.execute(
            select(db.registry_projects).where(db.registry_projects.c.layer == "metro_catalogue")).mappings()}
    patna, a = rows["pmrcl-blue-line"]
    assert patna["status_key"] == "partly_open" and a["open_km"] == 3.0 and a["status_source"]["date"] == "2026-03-19"
    assert (a["opened"][0]["from"], a["opened"][0]["to"]) == ("Patliputra Bus Terminal", "Bhootnath")
    meerut, a = rows["ncrtc-meerut-metro"]
    assert meerut["status_key"] == "partly_open" and a["open_km"] == 23.0
    rrts, a = rows["ncrtc-delhi-meerut"]
    assert rrts["status_key"] == "fully_open" and a["open_km"] == 82.15 and rrts["late_by_days"] is None
    assert a["status_source"]["date"] == "2026-08-06"
    orange, a = rows["nagpur-orange-line"]
    assert orange["status_key"] == "partly_open" and a["open_km"] == 19.81 and len(a["opened"]) == 2
    assert a["opened"][0]["date"] == "2019-03-07" and a["opened"][0]["from"].endswith("Khapri")


def test_one_opening_in_two_documents_is_counted_once_and_the_city_length_goes_to_the_only_open_line(meng, cat):
    def put(subject, field, value, doc_id, published, source="sansad"):
        with meng.begin() as conn:
            _put(conn, subject, field, value, doc_id=doc_id, published=published, source=source)

    def kanpur():
        mr.snapshot(meng, cat, today=date(2026, 11, 26), log=lambda *a: None)
        with meng.connect() as conn:
            r = conn.execute(select(db.registry_projects).where(db.registry_projects.c.native_id == "upmrc-kanpur-line-1")).mappings().first()
        return r, json.loads(r["attrs"])

    # Kanpur Line 1: the 9 km IIT Kanpur - Motijheel section, in the release of the day and in a later table row
    put("line:upmrc-kanpur-line-1", "length_km", {"number": 23.785}, "p0", "2019-02-28", "pib")
    put("line:upmrc-kanpur-line-1", "opened", {"date": "2021-12-28", "km": 9.0, "from": "Kanpur", "to": "Motijheel"},
        "p1785815", "2021-12-28", "pib")
    put("line:upmrc-kanpur-line-1", "opened", {"fy": "2021-22", "km": 9.0, "from": "Kanpur Metro IIT Kanpur", "to": "Moti Jheel"},
        "rs229", "2024-02-05")
    r, a = kanpur()
    assert a["open_km"] == 9.0 and len(a["opened"]) == 1 and r["status_key"] == "partly_open"
    # a different section on a different date is a second opening, never a repeat
    put("line:upmrc-kanpur-line-1", "opened", {"date": "2025-05-30", "km": 6.4, "from": "Chunniganj", "to": "Kanpur Central"},
        "x1", "2025-05-30", "pib")
    r, a = kanpur()
    assert a["open_km"] == 15.4 and [o["date"] for o in a["opened"]] == ["2021-12-28", "2025-05-30"]
    with meng.begin() as conn:
        conn.execute(ms.metro_facts.delete().where(ms.metro_facts.c.doc_id == "x1"))
    # the city's operational length in a later answer: Line 2 has nothing open, so it is Line 1's (part of it, not all)
    put("project:kanpur-metro", "operational_km", {"number": 8.728}, "q4460", "2025-03-27")
    assert kanpur()[1]["open_km"] == 9.0  # not larger than the opening already counted
    put("project:kanpur-metro", "operational_km", {"number": 15.12}, "q1054", "2026-02-05")
    r, a = kanpur()
    assert a["open_km"] == 15.12 and a["open_source"]["date"] == "2026-02-05" and r["status_key"] == "partly_open"
    assert len(a["opened"]) == 1
    # once the other line of the project has opened anything, the city figure is no longer one line's
    put("line:upmrc-kanpur-line-2", "opened", {"date": "2026-01-10", "km": 2.0, "from": "A", "to": "B"}, "x2", "2026-01-10", "pib")
    assert kanpur()[1]["open_km"] == 9.0


# --- Parliament answers: wrapped sentences, sections commissioned, status-table rows, a revised completion date -----

def _wrap(text, width=62):
    """The text as a PDF gives it: lines broken every few words."""
    out, cur = [], ""
    for w in text.split(" "):
        if cur and len(cur) + len(w) + 1 > width:
            out.append(cur + " ")
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return "\n".join(out + [cur])


def test_completion_date_and_sections_in_a_wrapped_parliament_answer(cat):
    patna = _ans("Will the Minister be pleased to state whether the project is likely to be completed by December, 2027?\nANSWER\n"
                 "THE MINISTER OF STATE IN THE MINISTRY OF HOUSING AND URBAN AFFAIRS\n\n" + _wrap(
                     "(a) to (e): Patna Metro Rail Project was sanctioned by Government of India on 27th February, 2019. "
                     "Further, a section of 3.0 km from Patliputra Bus Terminal to Bhootnath has been operationalised on "
                     "06.10.2025. Patna Metro Rail Corporation Limited which is the Project implementing agency informed this "
                     "Ministry that the complete project commissioning is in September, 2030. The project timeline is affected "
                     "due to revision in alignment."),
                 title="Lok Sabha 18 Unstarred Q.4561: Patna Metro Rail Project", published="2026-03-19")
    facts = mt.doc_facts(patna, cat)
    t = by(facts, field="target_date")
    # the answer's own sentence, read across its line breaks; the question's 'December, 2027' is never a fact
    assert [(f["subject"], f["value"]["date"], f["verified"]) for f in t] == [("project:patna-metro", "2030-09", True)]
    assert "complete project commissioning is in September, 2030" in t[0]["quote"]
    kolkata = _ans("ANSWER\n\n" + _wrap(
        "(a) to (c): Details are as below: (iii) New Garia - Belaghata - Dum Dum Airport (32 km): New Garia - Belaghata "
        "(9.8 km) has been commissioned and balance work from Belaghata to Dum Dum Airport (22.2 km) has been taken up.") + "\n\n" + _wrap(
        "(iv) Baranagar - Barrackpore - Dakshineshwar (14.5 km): Baranagar - Dakshineshwar (2 km) has been commissioned "
        "and balance work from Baranagar to Barrackpore (12.5 km) is held up."),
        title="Lok Sabha 18 Unstarred Q.3042: Progress of Kolkata Metro Yellow Line", published="2026-03-11")
    facts = mt.doc_facts(kolkata, cat)
    km = {(f["subject"], f["value"]["number"]) for f in by(facts, field="operational_km") if f["verified"]}
    # each section's own length for the line its sentence names: not the corridor's 32 / 14.5 km, not the title's line;
    # 'Baranagar - Dakshineshwar' is the Blue Line's Dakshineswar extension, never the Pink Line's opening (RC7)
    assert km == {("line:kolkata-orange-line", 9.8)}
    assert not by(facts, field="status")


def test_whole_line_only_by_both_ends_or_a_status_table_row(cat):
    from infra_tracker.sources import metro_openings as mop
    s = ("North South Corridor of Lucknow Metro from CCS Airport to Munshi Pulia was completed in March, 2019 and the "
         "project is currently operational.")
    d = _ans("ANSWER\n" + _wrap("(a) to (d) " + s), title="Lok Sabha 18 Unstarred Q.1754: Expansion of Lucknow Metro Rail",
             published="2024-08-01")
    st = by(mx.finalize(mop.doc_facts(d, cat), d), field="status")
    assert [(f["subject"], f["value"]["text"], f["verified"]) for f in st] == [("line:upmrc-lucknow-red-line", "operational", True)]
    part = _ans("ANSWER\n" + _wrap("(a) to (d) " + s.replace("to Munshi Pulia", "to Charbagh")), title=d["title"], published="2024-08-01")
    assert not by(mop.doc_facts(part, cat), field="status")  # a section completed and running is not the line
    table = _ans("ANSWER\n(a): the physical progress of the metro rail projects in the Mumbai Metropolitan Region is as under:\n\n"
                 "S. \nNo. \nName of the Metro \nProject \nLength \nin KM \nTotal Cost \n5 Mumbai Mono Rail \n( Chembur – \nWadala – Sant \n"
                 "Gadge Maharaj \nChowk) \n19.54 2,460 Fully Operational since March, \n2019 \n6 Navi Mumbai \nMetro Line- 1 \n"
                 "(Belapur-Pendhar) \n11.10 ₹3,064 Fully Operational since \nNovember, 2023 \n7 Mumbai Metr o \nLine 2B: D.N. \n"
                 "Nagar – Mandale \n23.6 10,986 91.90 % 82.3% \n",
                 title="Lok Sabha 18 Unstarred Q.192: Metro Rail Corridor for MMR", published="2026-01-29")
    facts = mx.finalize(mop.doc_facts(table, cat), table)
    assert {(f["subject"], f["value"].get("since"), f["verified"]) for f in by(facts, field="status")} == {
        ("line:mmrda-monorail", "2019-03", True), ("line:cidco-navi-mumbai-line-1", "2023-11", True)}
    assert {(f["subject"], f["value"]["number"]) for f in by(facts, field="operational_km")} == {
        ("line:mmrda-monorail", 19.54), ("line:cidco-navi-mumbai-line-1", 11.1)}


# --- tables of commissioned stretches (Lok Sabha Q.496 of 28.11.2024, Rajya Sabha Q.229 of 05.02.2024) -----------

Q496 = ("Will the Minister be pleased to state the final opening of all the operational reaches of the Bengaluru Metro?\n"
        "ANSWER\n(a) At present Bangalore Metro Rail Project Phase – I having length of 42.3 \nkm is fully operational and "
        "Phase II having length of 72 km is partially operational in Bengaluru city.  Details are as \nunder: \n…2/- \n \n-2- \n"
        "Phase Stretch Scheduled \nCompletion \nDate \nDate of \nCommission \nLength in \n(Km) \nBangalore \nMetro \nPhase I  – \n"
        "42.3 km \nBaiyappanahalli to M.G. \nRoad \nJune, 2012 20.10.2011 6.7 \nPeenya Village to Sampige \nRoad \n01.03.2014 10.3 \n"
        "Magadi Road to \nNayandanahalli \n16.11.2015 6.5 \nCubbon Park to City Rly. \nStation \n29.04.2016 4.8 \nTotal 42.3 \n"
        "Bangalore \nMetro \nPhase II – \n72 km \nMysore Road Station to \nKengeri Station \n29.08.2021 7.53 \n"
        "KR Pura to Whitefield 25.03.2023 13.71 \nKrishnarajapura to \nBaiyappanahalli, \n09.10.2023 2.1 \n"
        "Kengeri to Challaghatta, 09.10.2023 2.05 \nNagasandra to Madavara 07.11.2024 3.14 \nTotal 34.65 \n \n"
        "(b) to (e) The completion of project is dependent upon many extraneous factors. \n***** ")


def test_dated_table_of_commissioned_stretches(cat):
    from infra_tracker.sources import metro_openings as mop
    d = _ans(Q496, title="Lok Sabha 18 Unstarred Q.496: Status of Bengaluru Metro Project", published="2024-11-28")
    facts = mx.finalize(mop.doc_facts(d, cat), d)
    got = {(f["subject"][5:], f["value"]["from"], f["value"]["to"], f["value"]["date"], f["value"]["km"])
           for f in by(facts, field="opened") if f["verified"]}
    assert got == {
        ("bmrcl-purple-line", "Baiyappanahalli", "M.G. Road", "2011-10-20", 6.7),
        ("bmrcl-green-line", "Peenya Village", "Sampige Road", "2014-03-01", 10.3),
        ("bmrcl-purple-line", "Magadi Road", "Nayandanahalli", "2015-11-16", 6.5),
        ("bmrcl-purple-line", "Cubbon Park", "City Rly. Station", "2016-04-29", 4.8),
        ("bmrcl-purple-line", "Mysore Road Station", "Kengeri Station", "2021-08-29", 7.53),
        ("bmrcl-purple-line", "KR Pura", "Whitefield", "2023-03-25", 13.71),
        ("bmrcl-purple-line", "Krishnarajapura", "Baiyappanahalli", "2023-10-09", 2.1),
        ("bmrcl-purple-line", "Kengeri", "Challaghatta", "2023-10-09", 2.05),
        ("bmrcl-green-line", "Nagasandra", "Madavara", "2024-11-07", 3.14)}
    # stretches, however many: never the whole line; 'Phase I is fully operational' names no line
    assert not by(facts, field="status")
    # a stretch whose ends are on no single line of the city is left out
    odd = _ans(Q496.replace("Kengeri to Challaghatta,", "Kengeri to Madavara,"), title=d["title"], published="2024-11-28")
    assert ("Kengeri", "Madavara") not in {(f["value"]["from"], f["value"]["to"]) for f in mop.doc_facts(odd, cat)}


def test_annexure_row_with_a_comma_and_a_stretch_named_by_stations_only(cat):
    body = ("ANNEXURE REFERRED TO IN REPLY TO PART (c)\nDETAILS OF METRO RAIL PROJECTS OPERATIONALISED IN LAST 5 YEARS \n"
            "SL YEAR METRO RAIL \nPROJECT \nSTRETCH LENGTH \n(IN KM) \n1.  2021-22 Bangalore Metro Mysore Road Station to Kengeri Station 7.5 \n"
            "2.  2023-24 Bangalore Metro Krishnarajapura to Baiyappanahalli, 2.1 \n3.  Kengeri to Challaghatta, 2.05 \n")
    d = _ans(body, title="Rajya Sabha session 263 Unstarred Q.229: METRO RAIL/RRTS IN BENGALURU", published="2024-02-05")
    got = [(f["subject"], f["value"]["fy"], f["value"]["to"], f["value"]["km"]) for f in by(mt.table_facts(d, cat), field="opened")]
    assert got == [("line:bmrcl-purple-line", "2021-22", "Kengeri Station", 7.5),
                   ("line:bmrcl-purple-line", "2023-24", "Baiyappanahalli", 2.1),
                   ("line:bmrcl-purple-line", "2023-24", "Challaghatta", 2.05)]


def test_two_stretches_commissioned_the_same_day_and_a_phase_target_date(meng, cat):
    with meng.begin() as conn:
        for i, (a, b, d, km) in enumerate([("KR Pura", "Whitefield", "2023-03-25", 13.71),
                                           ("Krishnarajapura", "Baiyappanahalli", "2023-10-09", 2.1),
                                           ("Kengeri", "Mysore Road", "2023-10-09", 2.05)]):
            _put(conn, "line:bmrcl-purple-line", "opened", {"date": d, "km": km, "from": a, "to": b}, doc_id=f"q496-{i}",
                 published="2024-11-28")
        # the same day again in a release that names no stretch: still one opening
        _put(conn, "line:bmrcl-purple-line", "opened", {"date": "2023-03-25", "text": "section opened"}, doc_id="pib",
             published="2023-03-25", source="pib")
        _put(conn, "project:bmrcl-phase-2", "target_date", {"date": "2025-03", "text": "March, 2025"}, doc_id="q270",
             published="2023-12-21")
    mr.snapshot(meng, cat, today=date(2026, 11, 26), log=lambda *a: None)
    with meng.connect() as conn:
        r = conn.execute(select(db.registry_projects).where(db.registry_projects.c.id == "metro:bmrcl-purple-line")).mappings().one()
    a = json.loads(r["attrs"])
    assert [(o["from"], o["km"]) for o in a["opened"]] == [("KR Pura", 13.71), ("Krishnarajapura", 2.1), ("Kengeri", 2.05)]
    # one end (Challaghatta) not reached, no official length of the line, no statement naming the whole line: partly
    # open (test_openings_reaching_both_ends_make_the_line_fully_open has the other case)
    assert r["status_key"] == "partly_open" and a["open_km"] == 17.86 and a["status_source"]["date"] == "2024-11-28"
    # Phase 2 is four lines: its date is shown as the phase's, never as this line's own
    assert (a["target"], a["target_scope"], a["target_project"]) == ("2025-03", "project", "Bangalore Metro Rail Project Phase 2")
    card = mx_export.status_block(a, date(2026, 11, 26))
    assert "Mar-2025 for the whole Bangalore Metro Rail Project Phase 2" in card["late_text"]
    when = [l["text"] for l in mx_export.when(a)["lines"]]
    assert any(t.startswith("Whole Bangalore Metro Rail Project Phase 2 targeted for Mar-2025") for t in when)


# --- open length: what each running line adds to its city (metro_registry.open_length) ---------------------------------

def test_open_length_rule():
    f = {"value": {"number": 59.0}}
    # fully open: the whole length when it is known, whatever the sections add up to
    assert mr.open_length("fully_open", 29.0, 16.0, None, 16.0, [{"km": 16.0}], 28.0) == (29.0, "length")
    # no length: a stated open figure / the sections when they cover the line's route on OpenStreetMap
    assert mr.open_length("fully_open", None, 59.0, f, None, [], 62.0) == (59.0, "figure")
    assert mr.open_length("fully_open", None, 19.81, None, 19.81, [{"km": 13.5}, {"km": 6.31}], 18.98) == (19.81, "sections")
    # ... else the route measured on the map (labelled), never the short sections (only an extension on record)
    assert mr.open_length("fully_open", None, 9.6, None, 9.6, [{"km": 9.6}], 33.38) == (33.38, "osm")
    assert mr.open_length("fully_open", None, None, None, None, [], 47.7) == (47.7, "osm")
    # no route either: the sourced figure, or nothing (reported, not guessed)
    assert mr.open_length("fully_open", None, 19.54, f, None, [], None) == (19.54, "figure")
    assert mr.open_length("fully_open", None, None, None, None, [], None) == (None, None)
    # partly open: what a source says opened; never a measured route
    assert mr.open_length("partly_open", None, 7.5, None, 7.5, [{"km": 7.5}], 30.0) == (7.5, "sections")
    assert mr.open_length("partly_open", None, None, None, None, [{"km": None}], 30.0) == (None, None)
    assert mr.open_length("under_construction", 12.0, None, None, None, [], None) == (None, None)


def _geom(conn, line_id, km, source="osm_route"):
    conn.execute(ms.metro_line_geoms.insert().values(
        line_id=line_id, source=source, osm_ids="[]", length_km=km, points=2,
        geometry=json.dumps({"type": "MultiLineString", "coordinates": [[[77.0, 28.0], [77.1, 28.1]]]})))


def test_city_running_length_counts_fully_open_lines_and_never_a_city_total_on_one_line(meng, cat, tmp_path):
    with meng.begin() as conn:
        # Hyderabad: three lines stated fully running; two with a length, one only measured on its route
        for lid, km, route in (("hmrl-red-line", 29, 28.02), ("hmrl-blue-line", 29, 26.94), ("hmrl-green-line", None, 9.7)):
            _geom(conn, lid, route)
            _put(conn, f"line:{lid}", "status", {"text": "operational"}, doc_id="hm", source="corp",
                 url="https://hmrl.co.in/about-hmrl/", published="2026-12-05")
            if km:
                _put(conn, f"line:{lid}", "length_km", {"number": km}, doc_id="hm2", source="corp",
                     url="https://hmrl.co.in/about-hmrl/", published="2026-12-05")
        # the Red Line's only opening on record is a section: it no longer holds the line at 16 km
        _put(conn, "line:hmrl-red-line", "opened", {"fy": "2018-19", "km": 16.0, "from": "Ameerpet", "to": "LB Nagar"},
             doc_id="rs229", published="2024-02-05")
        # Delhi: a network total read for one line ("280 kilometers ... operational in Delhi") is not its open length
        _geom(conn, "dmrc-green-line", 24.83)
        _put(conn, "line:dmrc-green-line", "operational_km", {"number": 280.0}, doc_id="p18", source="pib",
             published="2018-06-24")
        _put(conn, "line:dmrc-green-line", "opened", {"fy": "2018-19", "km": 11.18, "from": "Mundka",
                                                      "to": "Brigadier Hoshiyar Singh"}, doc_id="rs229",
             published="2024-02-05")
        # Lucknow: the Red Line is stated running and is the city's only running line: the city figure is its length open
        _geom(conn, "upmrc-lucknow-red-line", 23.39)
        _put(conn, "line:upmrc-lucknow-red-line", "status", {"text": "operational"}, doc_id="q24", published="2024-08-01")
        _put(conn, "system:lucknow-metro", "operational_km", {"number": 22.87}, doc_id="q1054", published="2026-02-05")
    mr.snapshot(meng, cat, today=date(2026, 12, 5), log=lambda *a: None)
    with meng.connect() as conn:
        rows = {r.native_id: (r.status_key, json.loads(r.attrs)) for r in conn.execute(select(
            db.registry_projects.c.native_id, db.registry_projects.c.status_key, db.registry_projects.c.attrs)).fetchall()}
    st, a = rows["hmrl-red-line"]
    assert st == "fully_open" and a["open_km"] == 29 and a["open_basis"] == "length"
    st, a = rows["hmrl-green-line"]
    assert st == "fully_open" and a["open_km"] == 9.7 and a["open_basis"] == "osm" and a["length_km"] is None
    st, a = rows["dmrc-green-line"]
    assert st == "partly_open" and a["open_km"] == 11.18 and a["open_basis"] == "sections"  # 280 km is not used
    st, a = rows["upmrc-lucknow-red-line"]
    assert st == "fully_open" and a["open_km"] == 22.87 and a["open_basis"] == "figure"
    assert a["open_source"]["date"] == "2026-02-05"
    files = mx_export.build(meng, today=date(2026, 12, 5), cat=cat)
    idx = files[mx_export.INDEX]
    city = {c["city"]: c for c in idx["cities"]}
    assert city["Hyderabad"]["open_km"] == 67.7 and city["Hyderabad"]["open_km_approx"] == 9.7
    assert city["Hyderabad"]["open_unknown"] == 0
    assert city["Lucknow"]["open_km"] == 22.87 and city["Lucknow"]["open_km_approx"] == 0
    assert city["Delhi"]["open_km"] == 11.18
    mins = {r["id"]: r for r in files[mx_export.LINES_MIN]["rows"]}
    assert mins["metro-hmrl-green-line"]["open_basis"] == "osm"


def test_a_running_line_counted_at_its_whole_length_is_not_a_section_opening(meng, cat):
    with meng.begin() as conn:
        _geom(conn, "hmrl-blue-line", 26.94)
        _put(conn, "line:hmrl-blue-line", "status", {"text": "operational"}, doc_id="hm", source="corp",
             url="https://hmrl.co.in/phase-ii/", published="2026-11-08")
    mr.snapshot(meng, cat, today=date(2026, 12, 1), log=lambda *a: None)  # baseline: measured on the map
    with meng.begin() as conn:
        _put(conn, "line:hmrl-blue-line", "length_km", {"number": 29}, doc_id="hm2", source="corp",
             url="https://hmrl.co.in/about-hmrl/", published="2026-12-05")
    s = mr.snapshot(meng, cat, today=date(2026, 12, 5), log=lambda *a: None)
    with meng.connect() as conn:
        evs = [e.event_type for e in conn.execute(select(db.events).where(
            db.events.c.item_id == "metro:hmrl-blue-line")).fetchall()]
        a = json.loads(conn.execute(select(db.registry_projects.c.attrs).where(
            db.registry_projects.c.id == "metro:hmrl-blue-line")).scalar())
    assert a["open_km"] == 29 and s["changed"] >= 1
    assert "metro_section_opened" not in evs  # the line was already running: nothing opened


def test_curated_file_lists_each_document_once(cat):
    from infra_tracker.sources import metro_curated as cur

    one = {"url": "https://x.gov.in/a", "fact": [{"subject": "line:hmrl-red-line", "field": "status",
                                                    "value": {"text": "operational"}, "quote": "fully operational now"}]}
    assert cur.validate([one], cat) == []
    assert any("listed twice" in e for e in cur.validate([one, dict(one)], cat))
    assert cur.validate(cur.load(), cat) == []  # the real file


def test_openings_reaching_both_ends_make_the_line_fully_open(meng, cat):
    # Kolkata Blue Line, Dakshineswar - Shahid Khudiram (New Garia): LS Q.6118 lists both stretches, no line length
    with meng.begin() as conn:
        _put(conn, "line:kolkata-blue-line", "opened", {"km": 28, "from": "Kavi Subash", "to": "Noapara"}, doc_id="q6118")
        _put(conn, "line:kolkata-blue-line", "opened", {"date": "2021-02-22", "km": 4.1, "from": "Noapara",
                                                        "to": "Dakshineswar"}, doc_id="p21", source="pib",
             published="2021-02-22")
    mr.snapshot(meng, cat, today=date(2026, 12, 5), log=lambda *a: None)
    with meng.connect() as conn:
        r = conn.execute(select(db.registry_projects).where(db.registry_projects.c.id == "metro:kolkata-blue-line")).mappings().one()
    a = json.loads(r["attrs"])
    # 'Kavi Subash' is not a catalogued end ('Shahid Khudiram (New Garia)'): one end only, still partly open
    assert r["status_key"] == "partly_open" and a["open_km"] == 32.1
    assert mr.reaches_both_ends(cat.lines["kolkata-blue-line"], [("Kavi Subash", "Noapara"), ("Noapara", "Dakshineswar")]) is False
    line = cat.lines["dmrc-grey-line"]  # Dwarka - Dhansa Bus Stand
    assert mr.reaches_both_ends(line, [("Dwarka", "Najafgarh"), ("Najafgarh Ext.", "Dhansa Bus Stand")])
    assert mr.reaches_both_ends(cat.lines["kmrl-line-1"], [("Aluva", "Petta"), ("SN Junction", "Tripunithura")])
    assert mr.reaches_both_ends(cat.lines["hmrl-red-line"], [("Ameerpet", "LB Nagar"), ("Miyapur", "Ameerpet")])
    assert not mr.reaches_both_ends(cat.lines["hmrl-red-line"], [("Ameerpet", "LB Nagar")])
    with meng.begin() as conn:  # Grey Line: both stretches to both ends -> fully open, whatever its length
        _put(conn, "line:dmrc-grey-line", "opened", {"fy": "2019-20", "km": 4.3, "from": "Dwarka", "to": "Najafgarh"},
             doc_id="rs229")
        _put(conn, "line:dmrc-grey-line", "opened", {"fy": "2021-22", "km": 1.18, "from": "Najafgarh Ext.",
                                                     "to": "Dhansa Bus Stand"}, doc_id="rs229b")
    mr.snapshot(meng, cat, today=date(2026, 12, 6), log=lambda *a: None)
    with meng.connect() as conn:
        r = conn.execute(select(db.registry_projects).where(db.registry_projects.c.id == "metro:dmrc-grey-line")).mappings().one()
    a = json.loads(r["attrs"])
    assert r["status_key"] == "fully_open" and a["open_km"] == 5.48 and a["open_basis"] == "sections"


def test_official_target_outranks_news_and_news_is_never_late(meng, cat):
    with meng.begin() as conn:
        _put(conn, "project:bhopal-metro", "target_date", {"date": "2026-12", "text": "December, 2026"}, doc_id="q270",
             published="2023-12-21")
        _put(conn, "line:mpmrcl-bhopal-blue-line", "progress_pct", {"number": 59.9}, doc_id="q1943", published="2026-07-30")
        # a newer news sentence about one stretch must not move the official date
        _put(conn, "line:mpmrcl-bhopal-blue-line", "target_date", {"date": "2026-11", "text": "November 2026"},
             doc_id="n1", source="news", tier="news", url="https://example.com/bhopal", published="2026-11-20")
        # a line with only a news date: shown, never late
        _put(conn, "line:jmrc-phase-2", "target_date", {"date": "2026-01", "text": "January 2026"}, doc_id="n2",
             source="news", tier="news", url="https://example.com/jaipur", published="2025-06-01")
        _put(conn, "line:jmrc-phase-2", "progress_pct", {"number": 5.0}, doc_id="q1943", published="2026-07-30")
    mr.snapshot(meng, cat, today=date(2026, 12, 5), log=lambda *a: None)
    with meng.connect() as conn:
        rows = {r.native_id: (r.late_by_days, json.loads(r.attrs)) for r in conn.execute(select(
            db.registry_projects.c.native_id, db.registry_projects.c.late_by_days, db.registry_projects.c.attrs)).fetchall()}
    late, a = rows["mpmrcl-bhopal-blue-line"]
    assert a["target"] == "2026-12" and a["target_tier"] == "official" and a["late"] is False
    late, a = rows["jmrc-phase-2"]
    assert a["target"] == "2026-01" and a["target_tier"] == "news" and a["late"] is None and late is None
    assert a["target_passed"] is True


def test_an_extension_project_is_never_the_whole_lines_cost_or_sanction(meng, cat):
    with meng.begin() as conn:
        _put(conn, "project:dmrc-red-dilshad-ghaziabad", "sanctioned", {"date": "2019-01-23", "body": "Union Cabinet"},
             doc_id="p19", source="pib", published="2019-01-23")
        _put(conn, "project:dmrc-red-dilshad-ghaziabad", "cost", {"number": 1781.21, "kind": "sanctioned"},
             doc_id="p19", source="pib", published="2019-01-23")
    mr.snapshot(meng, cat, today=date(2026, 12, 5), log=lambda *a: None)
    with meng.connect() as conn:
        a = json.loads(conn.execute(select(db.registry_projects.c.attrs).where(
            db.registry_projects.c.id == "metro:dmrc-red-line")).scalar())
    assert a["cost"]["scope"] == "part" and a["cost"]["project_name"].startswith("Delhi Metro: Dilshad Garden")
    assert a["sanctioned"] == []  # the extension's approval is not the 2002 line's
    # the extension is part of the line, never the line part of the extension
    text = mx_export.cost(a)["text"]
    assert "a part of this line" in text and "for the whole" not in text and "this line is part of it" not in text


def test_a_cost_copied_into_another_projects_row_is_not_a_revision(meng, cat):
    with meng.begin() as conn:
        _put(conn, "project:dmrc-p4-balance", "cost", {"number": 8399.0, "kind": "sanctioned"}, doc_id="p24",
             source="pib", published="2024-03-13")
        _put(conn, "project:dmrc-p4-rithala-kundli", "cost", {"number": 6230.0, "kind": "sanctioned"}, doc_id="p25",
             source="pib", published="2024-12-06")
        # one table gives 6,230.99 to both: the balance corridors' row repeats the Rithala - Kundli figure
        _put(conn, "project:dmrc-p4-balance", "cost", {"number": 6230.99}, doc_id="q845", published="2026-07-23")
        _put(conn, "project:dmrc-p4-rithala-kundli", "cost", {"number": 6230.99}, doc_id="q845", published="2026-07-23")
    mr.snapshot(meng, cat, today=date(2026, 12, 5), log=lambda *a: None)
    with meng.connect() as conn:
        a = json.loads(conn.execute(select(db.registry_projects.c.attrs).where(
            db.registry_projects.c.id == "metro:dmrc-p4-lajpat-nagar-saket")).scalar())
        k = json.loads(conn.execute(select(db.registry_projects.c.attrs).where(
            db.registry_projects.c.id == "metro:dmrc-red-ext-rithala-kundli")).scalar())
    assert a["cost"]["latest"]["cost_cr"] == 8399.0 and not a["cost"]["revised"]
    assert k["cost"]["latest"]["cost_cr"] == 6230.0  # the same figure, rounding: no revision either


def test_split_station_count_and_a_decorated_train(cat):
    n, end = mx.stations_in("8.60 km comprising of 4 Elevated & 4 Underground stations")
    assert n == 8.0 and end > 0
    assert mx.verify({"field": "stations", "value": {"number": 8.0},
                      "quote": "8.60 km comprising of 4 Elevated & 4 Underground stations"},
                     "Kanpur Line 2: 8.60 km comprising of 4 Elevated & 4 Underground stations.")
    assert mx.stations_in("a length of 32.15 Km with 22 stations")[0] == 22.0
    d = _pib("A Special Delhi Metro Train to Commemorate 'Azadi Ka Amrit Mahotsav' Inaugurated",
             "As part of the ongoing celebrations, a specially decorated Metro train was inaugurated at Yamuna Bank Metro "
             "Station on the Blue Line today morning.", published="2022-01-25")
    assert not [f for f in mx.rule_pib(d, cat) if f["field"] == "opened"]


def test_services_suspended_take_a_line_off_the_running_length(meng, cat):
    with meng.begin() as conn:
        _put(conn, "line:mmrda-monorail", "opened", {"date": "2019-03-04", "km": 11.2, "from": "Sant Gadge Maharaja Chowk",
                                                     "to": "Wadala"}, doc_id="q1")
        _put(conn, "line:mmrda-monorail", "operational_km", {"number": 19.54}, doc_id="q192", published="2026-01-29")
        _put(conn, "line:mmrda-monorail", "status", {"text": "operational"}, doc_id="q192", published="2026-01-29")
        _put(conn, "line:mmrda-monorail", "status", {"text": "on_hold"}, doc_id="mmrda", source="corp",
             url="https://mmrda.maharashtra.gov.in/en/projects/transport/mumbai-monorail/overview", published="2026-11-25")
    mr.snapshot(meng, cat, today=date(2026, 12, 5), log=lambda *a: None)
    with meng.connect() as conn:
        r = conn.execute(select(db.registry_projects).where(db.registry_projects.c.id == "metro:mmrda-monorail")).mappings().one()
    a = json.loads(r["attrs"])
    assert r["status_key"] == "on_hold" and a["open_km"] is None and a["suspended_km"] == 19.54
    files = mx_export.build(meng, today=date(2026, 12, 5), cat=cat)
    assert {c["city"]: c for c in files[mx_export.INDEX]["cities"]}["Mumbai"]["open_km"] == 0


def test_an_official_date_overtaking_a_news_date_is_marked_a_correction(meng, cat):
    with meng.begin() as conn:
        _put(conn, "line:cmrl-line-5", "progress_pct", {"number": 50.0}, doc_id="q1943", published="2026-07-30")
        _put(conn, "line:cmrl-line-5", "target_date", {"date": "2027-03", "text": "March 2027"}, doc_id="n1",
             source="news", tier="news", url="https://example.com/cmrl", published="2026-11-23")
    mr.snapshot(meng, cat, today=date(2026, 12, 1), log=lambda *a: None)
    with meng.begin() as conn:  # the corporation's own date: official, so it leads (RC4)
        _put(conn, "line:cmrl-line-5", "target_date", {"date": "2028-12", "text": "end of 2028"}, doc_id="c1",
             source="corp", url="https://chennaimetrorail.org/project-status-2/", published="2026-11-11")
    mr.snapshot(meng, cat, today=date(2026, 12, 5), log=lambda *a: None)
    with meng.connect() as conn:
        ev = conn.execute(select(db.events).where(db.events.c.item_id == "metro:cmrl-line-5",
                                                  db.events.c.event_type == "scheduled_completion_changed")).fetchall()
    data = [db.loads(e.data) for e in ev]
    assert any(d.get("new") == "2028-12" and d.get("correction") == "source_precedence"
               and (d["old_tier"], d["new_tier"]) == ("news", "official") for d in data)
    files = mx_export.build(meng, today=date(2026, 12, 5), cat=cat)
    card = files[mx_export.CARD.format(id="metro-cmrl-line-5")]
    # nobody re-dated the work: the line page lists no "due date moved" (like the feed), and the record's history says
    # what happened
    assert not [e for e in card["events"] if e["event_type"] == "scheduled_completion_changed"]
    hist = [c["text"] for v in card["history"] for c in v["changes"] if c["field"] == "scheduled_completion_date"]
    assert hist[-1].startswith("Due date now Dec-2028 from an official source, in place of Mar-2027 from news")


def test_history_texts_keep_their_units():
    assert mr.change_text("cost_inr", None, 3064e7) == "Cost set to ₹3,064.00 crore"
    assert mr.change_text("physical_pct", None, 0.18) == "Work done recorded at 0.18%"
    assert mr.change_text("physical_pct", 0.18, None) == "Work done 0.18% no longer shown"
    assert "%" in mr.change_text("physical_pct", 42.0, 60.35) and "₹" in mr.change_text("cost_inr", 1e10, 2e10)


def test_at_least_never_rounds_up_and_kochi_phase_1_is_not_its_extensions(cat):
    a = {"status": "partly_open", "open_km": 12.7, "length_km": None}
    assert mx_export.status_block(a, date(2026, 12, 6))["label_long"] == "Partly open, at least 12.7 km running"
    name = next(p.name for p in cat.projects.values() if p.key == "kochi-phase-1")
    assert "extension" not in name.lower() and "Thrippunithura" not in name


def test_late_text_against_a_phase_date_and_a_news_date():
    base = {"status": "partly_open", "target": "2025-03", "target_scope": "project",
            "target_project": "Bangalore Metro Rail Project Phase 2", "target_passed": True, "target_passed_extent_unknown": True,
            "target_source": {"source": "sansad", "tier": "official", "date": "2023-12-21", "url": "https://sansad.in/x"}}
    st = mx_export.status_block({**base, "late": True, "late_by_days": 614}, date(2026, 12, 5))
    # late against the phase's official date, and said to be the phase's
    assert st["late"] and "for the whole Bangalore Metro Rail Project Phase 2" in st["late_text"]
    assert "not called late" not in st["late_text"]
    news = {**base, "target_scope": "line", "target_project": None, "late": None, "late_by_days": None, "target_tier": "news",
            "target_source": {"source": "news", "tier": "news", "date": "2025-06-01", "url": "https://example.com/n"}}
    st = mx_export.status_block(news, date(2026, 12, 5))
    assert not st["late"] and "only news reports is not counted as late" in st["late_text"]


def _way(ref, *pts):
    return {"type": "way", "ref": ref, "role": "", "geometry": [{"lon": x, "lat": y} for x, y in pts]}


def test_osm_route_length_counts_a_branch_once_and_a_reverse_direction_never():
    main = [_way(1, (77.00, 28.60), (77.10, 28.60)), _way(2, (77.10, 28.60), (77.20, 28.60))]
    rels = [{"id": 1, "tags": {"name": "Blue Line (Dwarka Sector 21 → Noida Electronic City)"}, "members": main},
            {"id": 2, "tags": {"name": "Blue Line (Noida Electronic City → Dwarka Sector 21)"}, "members": main[::-1]},
            # the branch shares the junction way with the main line
            {"id": 3, "tags": {"name": "Blue Line (Yamuna Bank → Vaishali)"},
             "members": [main[1], _way(3, (77.20, 28.60), (77.20, 28.70))]},
            # a short-turn service on the main line's track adds nothing
            {"id": 4, "tags": {"name": "Blue Line: Dwarka Sector 21 → Yamuna Bank"}, "members": main[:1]}]
    one = mo.km_of([mo._way_lines(w) for w in main])
    branch = mo.km_of([mo._way_lines(_way(3, (77.20, 28.60), (77.20, 28.70)))])
    assert abs(mo.route_km(rels) - (one + branch)) < 0.01
    assert mo._ends("Purple Line (Whitefield (Kadugodi) → Challaghatta)") == frozenset({"whitefield", "challaghatta"})
    assert mo._ends("Green Line (MGBS –-> JBS)") == frozenset({"mgbs", "jbs"})
    assert mo._ends("Green Line (Salt Lake Sector V → Howrah Maidan)") == frozenset({"salt lake sector v", "howrah maidan"})


def test_events_are_openings_a_source_reports_never_our_counting(meng, cat):
    from infra_tracker.sources.base import emit_event

    mr.snapshot(meng, cat, today=date(2026, 11, 1), log=lambda *a: None)  # baseline
    with meng.begin() as conn:
        # an event an earlier rule wrote from a counted length ("72 km now open, was 30"): not an opening
        emit_event(conn, None, item_type="registry", item_id="metro:nmrc-aqua-line", event_type="metro_section_opened",
                   key="open_km|30.0|71.878|2026-11-28", stage="completion", event_date="2026-11-28",
                   date_kind="reported", title="Open length now 72 km, was 30 km", source="metro", source_url=None,
                   extractor="diff", data={"field": "open_km", "old": 30.0, "new": 71.878})
        # a section a source says opened last month, with its km
        _put(conn, "line:bmrcl-pink-line", "opened", {"date": "2026-11-13", "km": 7.5, "from": "Kalena Agrahara",
                                                      "to": "Tavarekere"}, doc_id="n1", source="news", tier="news",
             url="https://example.com/pink", published="2026-11-13")
        # a long-running line newly recorded as fully open from an old official statement: a correction
        _put(conn, "line:dmrc-red-line", "status", {"text": "operational"}, doc_id="p24", source="pib",
             published="2024-12-06", url="https://www.pib.gov.in/x")
        # services suspended on a day the operator states
        _put(conn, "line:mmrda-monorail", "opened", {"date": "2019-03-04", "km": 11.2, "from": "Sant Gadge Maharaj Chowk",
                                                     "to": "Wadala"}, doc_id="q1")
        _put(conn, "line:mmrda-monorail", "status", {"text": "on_hold", "date": "2025-09-20"}, doc_id="mm", source="corp",
             url="https://mmrda.maharashtra.gov.in/x", published="2026-11-25")
    mr.snapshot(meng, cat, today=date(2026, 12, 5), log=lambda *a: None)
    with meng.connect() as conn:
        ev = conn.execute(select(db.events.c.item_id, db.events.c.event_type, db.events.c.event_date,
                                 db.events.c.date_kind, db.events.c.title).where(db.events.c.item_type == "registry")).fetchall()
    opened = [e for e in ev if e.event_type == "metro_section_opened"]
    assert [(e.item_id, e.event_date, e.title) for e in opened] == [
        ("metro:bmrcl-pink-line", "2026-11-13", "Kalena Agrahara – Tavarekere (7.5 km) opened on 13-Nov-2026")]
    status = {e.item_id: e for e in ev if e.event_type == "registry_status_changed"}
    assert "metro:dmrc-red-line" not in status  # an old document newly read: the history keeps it
    mono = status["metro:mmrda-monorail"]
    assert (mono.event_date, mono.date_kind) == ("2025-09-20", "actual")
    assert not any("now" in e.title and "was" in e.title and e.event_type == "metro_section_opened" for e in ev)


def test_a_phases_work_done_figure_names_the_phase(meng, cat):
    from infra_tracker.sources import metro_milestones as mm
    # RS 2023: 72.25 % for the line; LS Q.192 (2026): "97.25% (For Phase-I, Thane - Bhiwandi)", Phase I's figure only
    with meng.begin() as conn:
        _put(conn, "line:mmrda-line-5", "progress_pct", {"number": 72.25}, doc_id="rs23", published="2023-03-13")
    mr.snapshot(meng, cat, today=date(2026, 12, 4), log=lambda *a: None)
    with meng.begin() as conn:
        _put(conn, "line:mmrda-line-5", "progress_pct", {"number": 97.25, "part": "Phase I (Thane–Bhiwandi)"},
             doc_id="q192", published="2026-02-02")
    mr.snapshot(meng, cat, today=date(2026, 12, 5), log=lambda *a: None)
    with meng.connect() as conn:
        a = json.loads(conn.execute(select(db.registry_projects.c.attrs).where(
            db.registry_projects.c.id == "metro:mmrda-line-5")).scalar())
        evs = [e.event_type for e in conn.execute(select(db.events).where(
            db.events.c.item_id == "metro:mmrda-line-5")).fetchall()]
        hist = mx_export._hist(conn, "metro:mmrda-line-5")
    assert a["progress_pct"] == 97.25 and a["progress_part"] == "Phase I (Thane–Bhiwandi)"
    line = next(x for x in mx_export.when(a)["lines"] if x["key"].startswith("metro.when.progress"))
    assert line["key"] == "metro.when.progress_part"
    assert line["text"].startswith("97.25% of Phase I (Thane–Bhiwandi) done as of") and line["source"]
    # one phase's figure after the line's is no "jump": no event, and the history says the two do not compare
    assert "progress_reported" not in evs
    texts = [c["text"] for v in hist for c in v["changes"] if c["field"] == "physical_pct"]
    assert texts and texts[-1].startswith("Work done 97.25% on Phase I (Thane–Bhiwandi); not comparable")
    works = next(e for e in mm.evidence(a) if e["step"] == "works")
    assert "Phase I (Thane–Bhiwandi) only" in str(works.get("note"))


def test_the_cost_headline_is_the_latest_figure_and_the_first_is_said_beside_it(meng, cat):
    with meng.begin() as conn:
        _put(conn, "project:mmrcl-line-3", "cost", {"number": 23136, "kind": "sanctioned"}, doc_id="p13",
             source="pib", published="2013-06-28")
        _put(conn, "line:mmrcl-line-3", "cost", {"number": 37276, "kind": "revised"}, doc_id="q6416",
             published="2025-03-24")
    mr.snapshot(meng, cat, today=date(2026, 12, 5), log=lambda *a: None)
    with meng.connect() as conn:
        a = json.loads(conn.execute(select(db.registry_projects.c.attrs).where(
            db.registry_projects.c.id == "metro:mmrcl-line-3")).scalar())
    c = mx_export.cost(a)
    assert c["cost_cr"] == 37276 and c["text"].startswith("₹37,276") and "(revised;" in c["text"]
    assert c["revision"]["cost_cr"] == 23136 and c["revision"]["key"] == "metro.cost.first"
    assert c["revision"]["text"].startswith("First figure ₹23,136") and "(approved;" in c["revision"]["text"] and "+61.1%" in c["revision"]["text"]
    # a line whose cost never changed leads with its only figure and says nothing more
    with meng.begin() as conn:
        _put(conn, "project:surat-metro", "cost", {"number": 12020.32, "kind": "sanctioned"}, doc_id="p1",
             source="pib", published="2019-03-07")
    mr.snapshot(meng, cat, today=date(2026, 12, 6), log=lambda *a: None)
    with meng.connect() as conn:
        a = json.loads(conn.execute(select(db.registry_projects.c.attrs).where(
            db.registry_projects.c.id == "metro:gmrc-surat-line-1")).scalar())
    c = mx_export.cost(a)
    assert c["revision"] is None and "12,020" in c["text"]


def test_line_page_hides_date_swaps_and_news_moves_under_an_official_date():
    off = {"target_tier": "official"}

    def mv(**d):
        return {"event_type": "scheduled_completion_changed", "data": json.dumps(d)}
    assert not mx_export._event_shown(mv(source="news", old="2026-06", new="2026-12"), off)
    assert not mx_export._event_shown(mv(source="sansad", old="2027-05", new="2025-03", correction="source_precedence"), off)
    assert mx_export._event_shown(mv(source="sansad", old="2024-10", new="2026-06"), off)  # a real re-dating
    assert mx_export._event_shown(mv(source="news", old="2026-06", new="2026-12"), {"target_tier": "news"})
    assert mx_export._event_shown({"event_type": "metro_section_opened", "data": "{}"}, off)
