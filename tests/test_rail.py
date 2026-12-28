"""Rail registry: PIB Cabinet-release parsing, Lok Sabha answer parsing (docx + tables), name matching, snapshot
diff -> versions + events + cost lineage, approximate geometry, citizen export (rail/ section) and its check."""

import io
import json
import zipfile
from datetime import date

import pytest
from sqlalchemy import select

from infra_tracker import db, plain
from infra_tracker.sources import rail_common as rc
from infra_tracker.sources import rail_export, rail_geo, rail_pib, rail_registry, rail_sansad, rail_tenders

from conftest import fixture_text

CFG = {"flagship": [], "tender_org": [{"patterns": ["Rail Vikas Nigam", "RVNL"], "agency": "rail", "executing_agency": "RVNL"}]}


# --- PIB ------------------------------------------------------------------------------------------------------------

def test_pib_release_struct_text_keeps_list_items_and_parses_projects():
    st = rail_pib.struct_text(fixture_text("rail_pib_2308262.html"))
    assert st["published_at"] == "2026-09-09"
    assert "Cabinet Committee on Economic Affairs" in st["ministry"]
    r = rail_pib.parse_cabinet_release(st["title"], st["text"], st["published_at"])
    rel = r["release"]
    assert r["complete"] and rel["n_projects"] == 5
    assert rel["approving_body"] == "CCEA" and rel["approved_on"] == "2026-09-09"
    assert rel["total_cost_cr"] == 10021.0
    assert rel["target"] == {"date": "2030-03", "fy": "2029-30", "basis": "fy_end",
                             "quote": "planned to be completed up to 2029-30"}
    names = [(p["name"], p["km"], p["kind"]) for p in r["projects"]]
    assert ("Arakkonam – Renigunta 3rd and 4th Line", 77.0, "quadrupling") in names
    assert ("Hosur – Omalur Doubling", 147.0, "doubling") in names
    assert all(p.get("cost_cr") is None for p in r["projects"])  # only a combined total: never split per project


def test_pib_single_project_gets_the_release_cost_and_years_target():
    text = ("The Cabinet Committee on Economic Affairs chaired by the Hon'ble Prime Minister has approved doubling of "
            "Rajkot-Kanalus railway line. The total estimated cost of the project will be Rs.1,080.58 crore and its "
            "escalated / completion cost is Rs.1,168.13 crore. The total length of doubling of line is 111.20 km. "
            "The project will be completed in four years.")
    r = rail_pib.parse_cabinet_release("Cabinet approves doubling of Rajkot-Kanalus railway line", text, "2021-09-29")
    p, rel = r["projects"][0], r["release"]
    assert p["name"] == "Rajkot – Kanalus doubling" and p["km"] == 111.2 and p["cost_cr"] == 1080.58
    assert rel["completion_cost_cr"] == 1168.13
    assert rel["target"]["date"] == "2025-09" and rel["target"]["basis"] == "years_from_approval"


def test_pib_table_with_costs_states_and_header_kind():
    text = ("The Cabinet Committee on Economic Affairs has approved 2 (Two) projects of Ministry of Railways with total "
            "cost of Rs. 3,081 crore (approx.).\n"
            "| S.No. | Name of Section for doubling stretch | Length in (kms.) | Estimates cost (Rs.) | State |\n"
            "| 1 | Ajmer-Chanderiya | 178.28 | 1813.28 | Rajasthan |\n"
            "| 2 | Jaipur-Sawai Madhopur | 131.27 | 1268.57 | Rajasthan |")
    r = rail_pib.parse_cabinet_release("Cabinet approves 2 multi tracking projects", text, "2024-02-08")
    assert [p["kind"] for p in r["projects"]] == ["doubling", "doubling"]
    assert r["projects"][0]["cost_cr"] == 1813.28 and r["projects"][0]["states"] == ["Rajasthan"]


def test_cabinet_title_filter():
    assert rail_pib.is_cabinet_rail_works("Cabinet approves four multitracking projects across Indian Railways")
    assert not rail_pib.is_cabinet_rail_works("Cabinet approves revised domestic gas pricing guidelines")
    assert not rail_pib.is_cabinet_rail_works("Cabinet approves Ahmedabad Metro Rail project Phase 2A")
    assert not rail_pib.is_cabinet_rail_works("Cabinet approves Productivity Linked Bonus to Railway Employees")


# --- Lok Sabha answers ------------------------------------------------------------------------------------------------

def _docx(paragraphs, rows) -> bytes:
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    p = "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in paragraphs)
    tr = "".join("<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{c}</w:t></w:r></w:p></w:tc>" for c in row) + "</w:tr>"
                 for row in rows)
    xml = f'<?xml version="1.0"?><w:document xmlns:w="{w}"><w:body>{p}<w:tbl>{tr}</w:tbl></w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


def test_docx_text_renders_tables_and_refuses_dtds():
    raw = _docx(["ANSWER", "Some of the projects falling fully/partly in the State of Bihar which have been taken up are as under:"],
                [["SN.", "Project", "Cost (Rs. in Cr.)"], ["1", "Sakri-Hasanpur new line (76 Km)", "802"]])
    text = rail_sansad.docx_text(raw)
    assert "| 1 | Sakri-Hasanpur new line (76 Km) | 802 |" in text
    bad = io.BytesIO()
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("word/document.xml", '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><x/>')
    with pytest.raises(ValueError):
        rail_sansad.docx_text(bad.getvalue())


def test_parse_answer_lists_sections_and_state():
    res = rail_sansad.parse_answer(fixture_text("rail_ls_s45_andhra.txt"), subject="Railway Projects in Andhra Pradesh")
    obs = res["projects"]
    done = {o["name"]: o for o in obs if o["list"] == "completed"}
    taken = {o["name"]: o for o in obs if o["list"] == "taken_up"}
    assert len(done) == 12 and len(taken) == 19
    nd = taken["Nadikude – Srikalahasti New Line"]
    assert nd["km"] == 309.0 and nd["cost_cr"] == 3407.0 and nd["kind"] == "new_line" and nd["state"] == "Andhra Pradesh"
    secs = [o["section"] for o in obs if o["list"] == "section"]
    assert [(s["km"], s["status"]) for s in secs] == [(46.0, "commissioned"), (79.0, "commissioned"), (184.0, "land_acquisition")]
    assert "SHRI" not in fixture_text("rail_ls_s45_andhra.txt")  # no member names in the stored text


def test_names_kinds_and_matching():
    assert rc.place_tokens("Gorakhpur Cantt – Valmiki Nagar Doubling") == ["gorakhpur", "valmiki nagar"]
    assert rc.clean_name("Ahmedabad (Sarkhej)-Dholera Semi High-Speed Double Line") == \
        "Ahmedabad (Sarkhej) – Dholera Semi High-Speed Double Line"
    a = rc.place_tokens("Errupalem – Namburu via Amaravati new line")
    b = rc.place_tokens("Errupalem-Amravati-Namburu New Line")
    assert rail_registry.name_match(a, b) == 1.0
    assert rail_registry.name_match(rc.place_tokens("Bhagalpur – Jamalpur 3rd line"),
                                    rc.place_tokens("Bhagalpur – Dumka – Rampurhat doubling")) == 0.0
    assert rail_registry.fine_kind("Jalgaon – Manmad 4th line") == "fourth_line"
    assert rail_registry.fine_kind("Bhusawal – Khandwa 3rd & 4th line") == "third_fourth_line"
    assert not rail_registry.kinds_compatible("third_line", "fourth_line")  # different works on one section
    assert rail_registry.kinds_compatible("multitracking", "third_line")
    assert rc.zone_from_text("falls in Dhanbad Division of East Central Railway") == "ecr"


# --- snapshot diff, events, costs, export ---------------------------------------------------------------------------

PIB_TEXT = ("The Cabinet Committee on Economic Affairs, chaired by the Prime Minister, has approved the doubling of "
            "Bakhtiyarpur – Rajgir – Tilaiya single railway line section (104 km) in Bihar with total cost of Rs. 2,192 crore. "
            "The project will be completed in three years.")


def _ls(rows_taken, rows_done=()):
    lines = ["ANSWER", "Some of the projects falling fully/partly in the State of Bihar which have been taken up are as under:",
             "| SN. | Project | Cost (Rs. in Cr.) |"]
    lines += [f"| {i} | {n} | {c} |" for i, (n, c) in enumerate(rows_taken, 1)]
    if rows_done:
        lines += ["Details of some of the recently completed projects falling fully/partly in Bihar are as under:-",
                  "| SN. | Project | Cost (Rs. in Cr.) |"]
        lines += [f"| {i} | {n} | {c} |" for i, (n, c) in enumerate(rows_done, 1)]
    return "\n".join(lines)


def _doc(conn, source, key, title, published, body, meta=None):
    from infra_tracker.sources.docs import doc_id
    conn.execute(db.documents.insert().values(
        id=doc_id(source, key), source=source, kind="x", url=f"https://example.gov.in/{key}", title=title,
        published_at=published, body=body, meta=db.dumps(meta or {}), content_hash=key, first_seen_at=db.now_iso(),
        last_seen_at=db.now_iso()))


@pytest.fixture
def rail_engine(engine):
    rc.ensure_tables(engine)
    with engine.begin() as conn:
        _doc(conn, "rail_pib", "2170566", "Cabinet approves doubling of Bakhtiyarpur – Rajgir – Tilaiya single railway line "
             "section (104 Km) in Bihar with total cost of Rs. 2,192 crore", "2025-09-24", PIB_TEXT, {"rail_kind": "cabinet"})
        _doc(conn, "rail_sansad", "LS18-U1-2026-03-25", "Lok Sabha 18 Unstarred Q.1: Railway Projects in Bihar", "2026-03-25",
             _ls([("Sakri-Hasanpur new line (76 Km)", "802"), ("Bakhtiyarpur-Rajgir-Tilaiya doubling (104 Km)", "2,192")]),
             {"subject": "Railway Projects in Bihar"})
    return engine


def _rows(engine):
    with engine.connect() as conn:
        return {r.public_id: r for r in conn.execute(select(db.registry_projects).where(
            db.registry_projects.c.agency.in_(rc.AGENCIES))).fetchall()}


def test_snapshot_baseline_then_changes_become_versions_and_events(rail_engine):
    st = rail_registry.snapshot(rail_engine, CFG, today=date(2026, 4, 1), run_id="t1", geometry={})
    assert st["projects"] == 2 and st["new"] == 2 and st["quotes_unverified"] == 0
    rows = _rows(rail_engine)
    brt = rows["rail-ir-bakhtiyarpur-rajgir-tilaiya-doubling"]
    assert brt.status_key == "under_construction" and brt.loa_date == "2025-09-24"
    assert brt.scheduled_completion_date == "2028-09" and brt.length_km == 104.0
    attrs = json.loads(brt.attrs)
    assert attrs["sanctioned_cost_inr"] == 21920000000 and attrs["approving_body"] == "CCEA"
    assert rows["rail-ir-sakri-hasanpur-new-line"].status_key == "under_construction"
    # an unchanged re-run adds nothing
    st2 = rail_registry.snapshot(rail_engine, CFG, today=date(2026, 4, 2), run_id="t2", geometry={})
    assert st2["unchanged"] == 2 and st2["versions"] == 0
    # a later answer: cost revised, one project completed
    with rail_engine.begin() as conn:
        _doc(conn, "rail_sansad", "LS18-U2-2026-07-22", "Lok Sabha 18 Unstarred Q.2: Sanctioned Railway Projects in Bihar",
             "2026-07-22", _ls([("Bakhtiyarpur-Rajgir-Tilaiya doubling (104 Km)", "2,450")], [("Sakri-Hasanpur new line (76 Km)", "802")]),
             {"subject": "Sanctioned Railway Projects in Bihar"})
    st3 = rail_registry.snapshot(rail_engine, CFG, today=date(2026, 7, 23), run_id="t3", geometry={})
    assert st3["changed"] == 2 and st3["new"] == 0
    rows = _rows(rail_engine)
    assert set(rows) == {"rail-ir-bakhtiyarpur-rajgir-tilaiya-doubling", "rail-ir-sakri-hasanpur-new-line"}  # ids stable
    assert rows["rail-ir-sakri-hasanpur-new-line"].status_key == "commissioned"
    with rail_engine.connect() as conn:
        evs = conn.execute(select(db.events).where(db.events.c.item_type == "registry")).mappings().all()
        vers = conn.execute(select(db.registry_project_versions)).mappings().all()
        costs = conn.execute(select(db.costs).where(db.costs.c.item_type == "registry")).mappings().all()
    types = {(e["item_id"], e["event_type"]) for e in evs}
    assert ("rail:ir-bakhtiyarpur-rajgir-tilaiya-doubling", "registry_cost_changed") in types
    assert ("rail:ir-sakri-hasanpur-new-line", "registry_status_changed") in types
    assert ("rail:ir-bakhtiyarpur-rajgir-tilaiya-doubling", "rail_sanctioned") in types
    cost_ev = next(e for e in evs if e["event_type"] == "rail_cost_reported" and "2,450" in e["title"])
    assert "+11.8%" in cost_ev["title"]
    assert {v["kind"] for v in vers} == {"baseline", "change"}
    kinds = sorted((c["cost_kind"], c["amount_inr"]) for c in costs if c["item_id"].startswith("rail:ir-bakh"))
    assert ("sanctioned", 21920000000) in kinds and ("unspecified", 24500000000) in kinds


def test_export_cards_and_contract_check(rail_engine, tmp_path):
    rail_registry.snapshot(rail_engine, CFG, today=date(2026, 4, 1), run_id="t1", geometry={
        "rail:ir-sakri-hasanpur-new-line": {"geometry": {"type": "LineString", "coordinates": [[86.0, 26.0], [86.3, 26.4]]},
                                            "approximate": True, "method": "station_line", "source": "GeoNames",
                                            "points": 2, "centroid": [86.15, 26.2], "bbox": [86.0, 26.0, 86.3, 26.4]}})
    files = rail_export.build_files(rail_engine, date(2029, 1, 1), "2.3")
    entry = files.pop("_index_entry")
    # 2.46: a straight station-to-station line is never exported (route_traces.overlay_rail): its end stations only
    assert entry["geo"]["approximate"] == 0 and entry["geo"]["exact"] == 0
    for rel, obj in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(obj if isinstance(obj, bytes) else json.dumps(obj, default=str).encode())
    (tmp_path / "strings.en.json").write_text(plain.STRINGS_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    assert rail_export.check(tmp_path) == []
    card = json.loads((tmp_path / "rail/projects/rail-ir-bakhtiyarpur-rajgir-tilaiya-doubling.json").read_text())
    for k in rail_export.CARD_KEYS:
        assert k in card
    assert card["status"]["key"] == "under_construction"
    assert card["status"]["late"] is True  # target Sep-2028 (3 years from approval) passed by 2029-01-01
    assert "target may be outdated" in card["status"]["late_caveat"]
    assert card["plain"]["cost"]["sanctioned_cr"] == 2192.0
    assert any(f["source"] == "rail_pib" for f in card["sources"])
    assert all(f["quote_verified"] for s in card["sources"] for f in s["facts"] if s["source"] != "config")
    fc = json.loads((tmp_path / "geo/rail.geojson").read_text())
    assert fc["features"] == []
    sakri = json.loads((tmp_path / "rail/projects/rail-ir-sakri-hasanpur-new-line.json").read_text())
    assert sakri["geometry"] is None and sakri["geometry_info"]["method"] == "ends"
    mn = json.loads((tmp_path / "rail/projects.min.json").read_text())
    assert {r["route"] for r in mn["rows"]} == {None}
    assert {r["cat"] for r in mn["rows"]} == {"rail"}  # 2.7 map filter
    idx = json.loads((tmp_path / "rail/index.json").read_text())
    assert idx["totals"]["by_cat"] == {"rail": 2} and not idx["totals"]["by_cat_drawn"].get("rail")
    # a stale card is removed
    (tmp_path / "rail/projects/rail-ir-gone.json").write_text("{}")
    assert rail_export.remove_stale(tmp_path, files) == 1


def test_approximate_line_checks_length():
    idx = {"alpha": [{"id": 1, "name": "Alpha", "lat": 20.0, "lon": 80.0, "ref": None, "state": "Odisha", "kind": "station"}],
           "beta": [{"id": 2, "name": "Beta", "lat": 21.0, "lon": 80.0, "ref": None, "state": "Odisha", "kind": "station"}]}
    ok = rail_geo.approximate_line({"name": "Alpha – Beta new line", "length_km": 130, "states": ["Odisha"]}, idx, None)
    assert ok and ok["approximate"] and ok["geometry"]["coordinates"] == [[80.0, 20.0], [80.0, 21.0]]
    assert rail_geo.approximate_line({"name": "Alpha – Beta new line", "length_km": 400, "states": ["Odisha"]}, idx, None) is None
    assert rail_geo.approximate_line({"name": "Alpha – Beta new line", "length_km": 130, "states": ["Bihar"]}, idx, None) is None


def test_tender_org_mapping_and_targets(rail_engine):
    assert rail_tenders.agency_for_org("Rail Vikas Nigam Limited")["executing_agency"] == "RVNL"
    assert rail_tenders.agency_for_org("National High Speed Rail Corporation Limited")["project"] == "hsr:nhsrcl-mumbai-ahmedabad-hsr"
    rail_registry.snapshot(rail_engine, CFG, today=date(2026, 4, 1), run_id="t1", geometry={})
    targets = {t.project_id: t for t in rail_tenders.tender_targets(rail_engine)}
    t = targets["rail-ir-sakri-hasanpur-new-line"]
    assert t.min_terms == 2 and t.orgs  # both end stations and a rail organisation


def test_rail_strings_cover_every_status_and_kind():
    s = plain.strings()
    for k in rail_registry.STATUS_KEYS:
        assert f"rail.status.{k}" in s and f"rail.status.{k}.long" in s
    for k in rail_registry.KINDS:
        assert f"rail.kind.{k}" in s and f"rail.what.{k}.no_km" in s


def test_parse_answer_ignores_land_money_and_aggregate_sentences():
    text = "\n".join([
        "ANSWER",
        "Status of land acquisition for projects falling in Telangana is as under:",
        "| S.No | Project | Land required (Ha) | Land acquired (Ha) | Balance (Ha) | Amount Paid to State (in Cr.) |",
        "| 1 | Guntur- Bibinagar Doubling | 31 | 0 | 31 | 40 |",
        "Nadikude - Srikalahasti (309 km) New Line project",
        "In the zone, 41 projects are sanctioned at cost of ₹ 1,14,196 Cr.",
        "The project was sanctioned in 2011-12 at a cost of ₹2,450 crore.",
    ])
    obs = rail_sansad.parse_answer(text, subject="Railway Projects in Telangana")["projects"]
    row = next(o for o in obs if o["list"] != "block")
    assert row["name"].startswith("Guntur") and "cost_cr" not in row  # money paid for land is not the project cost
    block = [o for o in obs if o["list"] == "block"]
    assert {o.get("sanction_cost_cr") for o in block} == {None, 2450.0}
    assert any(o.get("sanction_fy") == "2011-12" for o in block)


def test_osm_ways_geometry_skips_null_points():
    payload = {"elements": [{"type": "way", "geometry": [{"lon": 75.1, "lat": 33.0}, {"lon": 75.2, "lat": 33.1}, None,
                                                         {"lon": 75.3, "lat": 33.2}, {"lon": 75.4, "lat": 33.3}]}]}
    g = rail_geo._ways_geometry(payload)
    assert g == {"type": "MultiLineString", "coordinates": [[[75.1, 33.0], [75.2, 33.1]], [[75.3, 33.2], [75.4, 33.3]]]}


def test_zone_from_subject_does_not_leak_into_state_tables():
    text = "\n".join(["ANSWER", "Some of the projects falling fully/partly in the State of Madhya Pradesh which have been taken up are as under:",
                      "| SN. | Project | Cost (Rs. in Cr.) |", "| 1 | Dahod-Indore New Line (205 Km) | 9,746 |",
                      "Projects falling in Northeast Frontier Railway (NFR) which have been taken up are as under:",
                      "| SN. | Project | Cost (Rs. in Cr.) |", "| 1 | Sivok-Rangpo new line (44 Km) | 11,973 |"])
    obs = {o["name"]: o for o in rail_sansad.parse_answer(
        text, subject="Railway Lines in Maharashtra/Madhya Pradesh and Northeast Frontier Railway Zone")["projects"]}
    assert obs["Dahod – Indore New Line"]["zone"] is None and obs["Dahod – Indore New Line"]["state"] == "Madhya Pradesh"
    assert obs["Sivok – Rangpo new line"]["zone"] == "nfr"


def test_resolution_merges_spellings_bridged_by_a_third_alias():
    def o(name, km=261.0):
        return {"source": "rail_sansad", "name": name, "kind": rail_registry.fine_kind(name), "km": km, "facts": [],
                "as_of": "2026-01-01"}
    obs = [o("Ahmednagar – Beed – Parle Vaijnath New Line"), o("Ahilyanagar – Parli Vaijnath New Line"),
           o("Ahilyanagar (Ahmednagar) – Beed – Parli Vaijnath New Line"), o("Mansa – Bhatinda Doubling", 49.0),
           o("Mansa – Bhatinda Doubling", 80.0)]
    clusters = rail_registry.resolve([], obs, {"flagship": []})
    sizes = sorted(len(c.obs) for c in clusters)
    assert sizes == [1, 1, 3]  # one Ahilyanagar project; the two Mansa – Bhatinda doublings stay separate


# --- opening vs construction progress (Rishikesh – Karnaprayag tunnels read as open sections) ------------------------

# Lok Sabha 18 Unstarred Q.2037 (11.02.2026), "Railway Projects in Uttarakhand": the section table, as stored
RK_Q2037 = "\n".join([
    "ANSWER",
    "To provide rail connectivity to Chardham, Rishikesh-Karnaprayag new rail line project (125 km) has been sanctioned.",
    "Section wise progress of the project is as under:",
    "| S.N. | Name of Section | Status of Tunnels | Status of Major Bridges |",
    "| 1 | Virbhadra- Yog Nagari Rishikesh (4.7 Km) | Already Completed and Commissioned. |",
    "| 2 | Yog Nagari Rishikesh-Shivpuri (13.4 Km) | Tunnel (10.8 km) 94 % excavation completed Lining taken up | "
    "There is 01 Major Bridge in this section, which has been completed |",
    "| 3 | Shivpuri-Byasi (14.3 Km) | Tunnel (12.7 km) 01 out of 02 tunnels completed Excavation of 2nd tunnel Completed "
    "lining taken up | There are 02 Major Bridge in this section. Both have been completed. |",
    "| 4 | Byasi-Devprayag (15 Km) | Tunnel (13.3 km) 03 out of 04 tunnels completed 69% excavation of 4th tunnel Completed "
    "lining taken up | There are 04 Major Bridge in this section. All 4 bridges have been completed. |",
    "| 5 | Devprayag-Janasu (14.8 Km) | Tunnel (14.6 km) Completed | - |",
    "| 10 | Tilani (Rudraprayag)-Gholtir (7.6 Km) | Tunnel (6.6 km) 79% Excavation completed | There are 02 Major Bridge in "
    "this section. Work for both the Bridges have been taken up. |",
    "| 11 | Gholtir-Gauchar (7.8 Km) | Tunnel (7.1 km) Excavation completed lining taken up | - |",
])


def test_tunnel_progress_sections_are_not_commissioned():
    obs = rail_sansad.parse_answer(RK_Q2037, subject="Railway Projects in Uttarakhand")["projects"]
    secs = {o["section"]["name"]: o["section"] for o in obs if o["list"] == "section"}
    assert len(secs) == 7
    assert [n for n, s in secs.items() if s["status"] == "commissioned"] == ["Virbhadra – Yog Nagari Rishikesh"]
    assert {s["status"] for n, s in secs.items() if not n.startswith("Virbhadra")} == {"in_progress"}
    # the source's own words are kept for the card
    assert secs["Yog Nagari Rishikesh – Shivpuri"]["status_raw"] == "Tunnel (10.8 km) 94 % excavation completed Lining taken up"


@pytest.mark.parametrize("words", [
    # Lok Sabha 18 Unstarred Q.2037 (Rishikesh – Karnaprayag), tunnel column
    "Tunnel (10.8 km) 94 % excavation completed Lining taken up",
    "Tunnel (12.7 km) 01 out of 02 tunnels completed Excavation of 2nd tunnel Completed lining taken up",
    "Tunnel (13.3 km) 03 out of 04 tunnels completed 69% excavation of 4th tunnel Completed lining taken up",
    "Tunnel (14.6 km) Completed",
    "Tunnel (6.6 km) 79% Excavation completed",
    "Tunnel (9.1 km) Excavation completed lining taken up",
    # Lok Sabha section table, Guntakal – Guntur doubling (Andhra Pradesh, 29.07.2026)
    "All Works of Earthwork, Bridges etc completed. Track Linking has been taken up",
    "There are two tunnels in this sections. One tunnel has been completed and works taken up in the second tunnel "
    "Construction of Earth work, bridges etc have been taken up",
    # Lok Sabha section table, Dholpur – Sirmuttra gauge conversion (22.07.2026)
    "Land Acquisition: 24 out of 30 Ha acquired and balance acquisition taken up Major Bridge: All Completed RUB: All "
    "Completed Station Buildings: All Completed Track Linking: Full 18 Km Completed",
    "Land Acquisition: 45 out of 53 Ha acquired and balance acquisition taken up Major Bridge: 01 out of 02 completed and "
    "work taken up on balance RUB: 02 out of 10 completed and work taken up on balance Station Buildings: 02 , work taken "
    "up Track Linking: 06 out of 15 TKM completed and work taken up on balance",
    # other progress wording
    "Physical progress 85% completed", "Breakthrough of tunnel T-8 achieved", "Tunnel boring completed",
    "TBM commissioned at Devprayag", "Completed",
    # commissioning not (yet) reported
    "Yet to be commissioned", "Targeted to be commissioned by March 2027", "Partly commissioned", "CRS sanction awaited",
    "Passenger services to start after CRS inspection",
])
def test_progress_wording_never_counts_as_opening(words):
    assert not rc.says_opened(words)
    assert rail_sansad._section_status(words) != "commissioned"


@pytest.mark.parametrize("words", [
    "Already Completed and Commissioned.",  # Q.2037, Virbhadra – Yog Nagari Rishikesh
    "Commissioned",  # Guntakal – Guntur and Nadikude – Srikalahasti section tables
    "Opened for traffic in March 2024", "CRS sanctioned", "CRS authorised the section on 12.03.2025",
    "Trains are running", "Passenger services started",
])
def test_explicit_opening_wording_counts(words):
    assert rc.says_opened(words)
    assert rail_sansad._section_status(words) == "commissioned"


def test_progress_context_is_not_a_completed_list():
    text = "\n".join(["ANSWER", "Details of projects falling in Uttarakhand where physical progress of more than 90% "
                      "has been completed are as under:", "| SN. | Project | Cost (Rs. in Cr.) |",
                      "| 1 | Rishikesh-Karnaprayag new line (125 Km) | 16,216 |"])
    obs = rail_sansad.parse_answer(text, subject="Railway Projects in Uttarakhand")["projects"]
    assert obs and all(o["list"] != "completed" for o in obs)


def test_snapshot_open_km_and_section_events_from_explicit_wording_only(rail_engine):
    with rail_engine.begin() as conn:
        _doc(conn, "rail_sansad", "LS18-U2037-2026-02-11", "Lok Sabha 18 Unstarred Q.2037: Railway Projects in Uttarakhand",
             "2026-02-11", RK_Q2037, {"subject": "Railway Projects in Uttarakhand"})
    rail_registry.snapshot(rail_engine, CFG, today=date(2026, 3, 1), run_id="t1", geometry={})
    rk = next(r for r in _rows(rail_engine).values() if "karnaprayag" in r.id)
    attrs = json.loads(rk.attrs)
    assert attrs["commissioned_km"] == 4.7 and rk.status_key == "partly_commissioned" and rk.physical_pct == 3.8

    def section_events():  # the source row each 'section open' event was read from
        with rail_engine.connect() as conn:
            return sorted(e.evidence for e in conn.execute(select(db.events).where(
                db.events.c.item_id == rk.id, db.events.c.event_type == "rail_section_commissioned")).fetchall())

    virbhadra = ["| 1 | Virbhadra- Yog Nagari Rishikesh (4.7 Km) | Already Completed and Commissioned. |"]
    assert section_events() == virbhadra
    # an event written by the old reading ('94 % excavation completed' = commissioned) is removed by the next snapshot
    from infra_tracker.sources.base import emit_event
    with rail_engine.begin() as conn:
        emit_event(conn, None, item_type="registry", item_id=rk.id, event_type="rail_section_commissioned",
                   key=f"section|{rc.name_key('Yog Nagari Rishikesh – Shivpuri')}|2026-02-11", stage="completion",
                   event_date="2026-02-11", date_kind="reported", source="rail_sansad", source_url=None,
                   title="Section Yog Nagari Rishikesh – Shivpuri (13 km) reported commissioned",
                   evidence="| 2 | Yog Nagari Rishikesh-Shivpuri (13.4 Km) | Tunnel (10.8 km) 94 % excavation completed …")
    assert len(section_events()) == 2
    rail_registry.snapshot(rail_engine, CFG, today=date(2026, 3, 2), run_id="t2", geometry={})
    assert section_events() == virbhadra


def test_llm_completed_status_needs_more_than_progress_words(rail_engine):
    from infra_tracker.sources import rail_llm
    from infra_tracker.sources.docs import doc_id
    body = ("Yog Nagri Rishikesh to Virbhadra (5.7 km) section has been commissioned in March, 2020. In Rishikesh-Karnaprayag "
            "new line, Tunnel (10.8 km) 94 % excavation completed Lining taken up. Doubling work of Hazipur-Muzaffarpur "
            "has been completed.")
    with rail_engine.begin() as conn:
        _doc(conn, "rail_sansad", "LS-LLM-1", "Lok Sabha answer", "2026-02-11", body)

        def p(name, quote):
            return {"name": name, "name_quote": name, "kind_words": "", "km": 0, "km_quote": "", "cost_crore": 0,
                    "cost_quote": "", "states": [], "districts": [], "places_quote": "", "status": "completed",
                    "status_quote": quote}
        conn.execute(rail_llm.rail_llm_results.insert().values(
            doc_id=doc_id("rail_sansad", "LS-LLM-1"), source="rail_sansad", response=json.dumps({"projects": [
                p("Rishikesh-Karnaprayag", "Tunnel (10.8 km) 94 % excavation completed Lining taken up"),
                p("Hazipur-Muzaffarpur", "Doubling work of Hazipur-Muzaffarpur has been completed.")]})))
    with rail_engine.connect() as conn:
        obs = {o["name"]: o for o in rail_llm.observations(conn)}
    lists = {n: [f["value"] for f in o["facts"] if f["field"] == "list_status"] for n, o in obs.items()}
    assert lists == {"Rishikesh – Karnaprayag": [], "Hazipur – Muzaffarpur": ["completed"]}


# --- the two Dedicated Freight Corridors: wordings of 2023-2026 answers ---------------------------------------------

DFC_CFG = {**CFG, "flagship": [
    {"key": "dfc:dfccil-western-dfc", "agency": "dfc", "name": "Western Dedicated Freight Corridor (JNPT–Dadri)",
     "kind": "freight_corridor", "executing_agency": "DFCCIL", "aliases": ["WDFC", "Western DFC", "Western Dedicated Freight Corridor"]},
    {"key": "dfc:dfccil-eastern-dfc", "agency": "dfc", "name": "Eastern Dedicated Freight Corridor (Ludhiana–Sonnagar)",
     "kind": "freight_corridor", "executing_agency": "DFCCIL", "aliases": ["EDFC", "Eastern DFC", "Eastern Dedicated Freight Corridor"]}]}
DFC_HEAD = ("GOVERNMENT OF INDIA\nMINISTRY OF RAILWAYS\nLOK SABHA\nWill the Minister of RAILWAYS be pleased to state:\n"
            "(a) whether the Western Dedicated Freight Corridor has been commissioned and if so, the details thereof?\nANSWER\n")
DFC_Q6170 = DFC_HEAD + (
    "(a) to (d): Ministry of Railways has taken construction of two Dedicated Freight Corridors (DFC) viz. Eastern Dedicated "
    "Freight Corridor (EDFC) from Ludhiana to Sonnagar (1337 Km) and the Western Dedicated Freight Corridor (WDFC) from "
    "Jawaharlal Nehru Port Terminal (JNPT) to Dadri (1506 Km) at a total cost of ₹ 1,24,005 Cr.\n"
    "The work on EDFC has been completed and commissioned. In WDFC, 1404 RKm out of total 1506 RKm has been completed and "
    "commissioned. The balance work on WDFC from Vaitarna-JNPT section (102 Rkm) has been taken up.\n"
    "The fully commissioned sections of the Eastern and Western Dedicated Freight Corridors (EDFC & WDFC) have demonstrated "
    "robust operational performance.")
DFC_Q2903 = DFC_HEAD + (
    "(a) to (d) :Ministry of Railways had taken up construction of two Dedicated Freight Corridors (DFC) viz. Eastern Dedicated "
    "Freight Corridor (EDFC) from Ludhiana to Sonnagar (1337 Km) and Western Dedicated Freight Corridor (WDFC) from Dadri to "
    "Jawaharlal Nehru Port Terminal (JNPT) (1506 Km) at a total cost of ₹1,24,005 Cr.. Both the DFCs i.e. Eastern DFC (1337 Km) "
    "and Western DFC (1506 Km) have been completed and commissioned.")
DFC_Q4110 = ("ANSWER\nThe work on EDFC & WDFC has been completed and commissioned.On an average more than 443 trains are "
             "operated per day on DFCs.")


def _dfc(side, sentence, title="Lok Sabha 18 Unstarred Q.1: Dedicated Freight Corridor"):
    o = {"doc_title": title, "as_of": "2026-01-01", "quote": "", "facts": []}
    rail_registry._dfc_sentence(o, side, sentence)
    return {f["field"]: f["value"] for f in o["facts"]}


@pytest.mark.parametrize("side,sentence,expected", [
    ("W", "In WDFC, 1404 RKm out of total 1506 RKm has been completed and commissioned.",
     {"commissioned_km": {"done": 1404.0, "total": 1506.0}}),
    ("W", "In WDFC, 1,404 RKm out of total 1,506 RKm has been completed and commissioned.",
     {"commissioned_km": {"done": 1404.0, "total": 1506.0}}),
    ("W", "Construction of EDFC has been fully completed and 1220 KM out of 1506 KM of WDFC has been completed and train "
          "operations are going on in the completed sections.", {"commissioned_km": {"done": 1220.0, "total": 1506.0}}),
    ("E", "Construction of EDFC has been fully completed and 1220 KM out of 1506 KM of WDFC has been completed.",
     {"status_text": "fully completed", "list_status": "completed"}),
    ("W", "1404 Km of Western DFC (double line) has been commissioned and the work in the balance section for 102 Km has "
          "been taken up.", {"commissioned_km": {"done": 1404.0, "total": None}}),
    ("E", "So far, a length of 1046 Km of WDFC and 1150 Km of EDFC has been commissioned.",
     {"commissioned_km": {"done": 1150.0, "total": None}}),  # a part: never 'EDFC has been commissioned'
    ("W", "Eastern DFC (1337 Km) and Western DFC (1506 Km) have been completed and commissioned.",
     {"length_km": 1506.0, "status_text": "fully completed", "list_status": "completed",
      "commissioned_km": {"done": 1506.0, "total": 1506.0}}),
    ("E", "Eastern DFC (1337 Km) and Western DFC (1506 Km) have been completed and commissioned.",
     {"length_km": 1337.0, "status_text": "fully completed", "list_status": "completed",
      "commissioned_km": {"done": 1337.0, "total": 1337.0}}),
    ("W", "The work on EDFC & WDFC has been completed and commissioned.", {"status_text": "fully completed", "list_status": "completed"}),
    ("E", "The work on EDFC & WDFC has been completed and commissioned.", {"status_text": "fully completed", "list_status": "completed"}),
    ("W", "The work on EDFC has been completed and commissioned.", {}),
    ("W", "the Western Dedicated Freight Corridor (WDFC) from Jawaharlal Nehru Port Terminal (JNPT) to Dadri (1506 Km)",
     {"length_km": 1506.0}),
    ("E", "Sonnagar-Dankuni section of Eastern DFC (538 kms.) is being undertaken through Public Private Partnership.", {}),
    # not reports of opening
    ("W", "(a) whether the Western Dedicated Freight Corridor has been commissioned and if so, the details thereof;", {}),
    ("W", "The balance work on WDFC from Vaitarna-JNPT section (102 Rkm) has been taken up.", {}),
    ("W", "The fully commissioned sections of the Eastern and Western Dedicated Freight Corridors (EDFC & WDFC) have "
          "demonstrated robust operational performance.", {}),
    ("W", "About 178 route Km of western DFC is situated in Maharashtra. 76 Km of this project from New Gholvad to New "
          "Vaitarna in Maharashtra has already been commissioned.", {}),
    ("W", "565 Km of WDFC in the State of Gujarat has been commissioned.", {}),
    ("W", "Currently, 1749 km out of 2843 km of Dedicated Freight Corridor (DFC) has been completed.",
     {"combined_commissioned_km": {"done": 1749.0, "total": 2843.0, "corridors": "EDFC + WDFC"}}),
])
def test_dfc_sentence_wordings(side, sentence, expected):
    assert _dfc(side, sentence) == expected


def test_dfc_total_cost_of_both_corridors_stays_combined():
    s = ("Eastern Dedicated Freight Corridor (EDFC) from Ludhiana to Sonnagar (1337 Km) and the Western Dedicated Freight "
         "Corridor (WDFC) from Jawaharlal Nehru Port Terminal (JNPT) to Dadri (1506 Km) at a total cost of ₹ 1,24,005 Cr.")
    for side, km in (("W", 1506.0), ("E", 1337.0)):
        o = {"doc_title": "x", "as_of": "2026-04-01", "quote": "", "facts": []}
        rail_registry._dfc_sentence(o, side, s)
        facts = {f["field"]: f for f in o["facts"]}
        assert set(facts) == {"length_km", "combined_reported_cost_cr"} and facts["length_km"]["value"] == km
        assert facts["combined_reported_cost_cr"]["scope"] == "combined"
        assert facts["combined_reported_cost_cr"]["value"] == {"cost_cr": 124005.0, "n_projects": 2, "corridors": "EDFC + WDFC"}


def test_dfc_newer_answers_move_the_status_to_fully_open(rail_engine, tmp_path):
    with rail_engine.begin() as conn:
        _doc(conn, "rail_pib", "2004494", "DEDICATED FREIGHT CORRIDOR PROJECTS", "2024-02-09",
             "Construction of EDFC has been fully completed and 1220 KM out of 1506 KM of WDFC has been completed and train "
             "operations are going on in the completed sections.", {"rail_kind": "dfc"})
    rail_registry.snapshot(rail_engine, DFC_CFG, today=date(2026, 3, 1), run_id="t1", geometry={})
    w = _rows(rail_engine)["dfc-dfccil-western-dfc"]
    assert w.status_key == "partly_commissioned" and json.loads(w.attrs)["commissioned_km"] == 1220.0
    with rail_engine.begin() as conn:
        _doc(conn, "rail_sansad", "LS18-U6170-2026-04-01", "Lok Sabha 18 Unstarred Q.6170: Dedicated Freight Corridor",
             "2026-04-01", DFC_Q6170)
        _doc(conn, "rail_sansad", "LS18-U2903-2026-08-05", "Lok Sabha 18 Unstarred Q.2903: Development of Dedicated Freight "
             "Corridor Projects", "2026-08-05", DFC_Q2903)
        _doc(conn, "rail_sansad", "LS18-U4110-2026-08-12", "Lok Sabha 18 Unstarred Q.4110: Pandharpur–Shegaon Railway Line",
             "2026-08-12", DFC_Q4110)
    st = rail_registry.snapshot(rail_engine, DFC_CFG, today=date(2026, 8, 20), run_id="t2", geometry={})
    assert st["quotes_unverified"] == 0
    rows = _rows(rail_engine)
    for pid, km in (("dfc-dfccil-western-dfc", 1506.0), ("dfc-dfccil-eastern-dfc", 1337.0)):
        r, attrs = rows[pid], json.loads(rows[pid].attrs)
        assert r.status_key == "commissioned" and r.length_km == km and attrs["commissioned_km"] == km and r.physical_pct == 100.0
        # cited: the newest answer about the corridors, not the later answer that repeats the line in passing
        assert attrs["status"]["as_of"] == "2026-08-05" and "Q.2903" in attrs["status"]["title"]
        assert r.cost_inr is None and attrs["sanctioned_cost_inr"] is None and attrs["latest_cost_inr"] is None
        assert attrs["combined"]["scope"] == "combined" and attrs["combined"]["value"]["cost_cr"] == 124005.0
    with rail_engine.connect() as conn:
        evs = conn.execute(select(db.events).where(db.events.c.item_id == "dfc:dfccil-western-dfc",
                                                   db.events.c.event_type == "rail_open_km_reported")
                           .order_by(db.events.c.event_date)).mappings().all()
        costs = conn.execute(select(db.costs).where(db.costs.c.item_id == "dfc:dfccil-western-dfc")).mappings().all()
    assert [(e["event_date"], e["title"]) for e in evs] == [
        ("2024-02-09", "1220 of 1506 km reported open (PIB press release)"), ("2026-04-01", "1404 of 1506 km reported open (Lok Sabha answer)"),
        ("2026-08-05", "1506 of 1506 km reported open (Lok Sabha answer)")]
    assert costs and all(json.loads(c["data"])["combined"] and "EDFC + WDFC" in c["scope_note"] for c in costs)
    files = rail_export.build_files(rail_engine, date(2026, 8, 20), "2.15")
    card = files["rail/projects/dfc-dfccil-western-dfc.json"]
    assert card["status"]["key"] == "commissioned" and card["status"]["as_of"] == "2026-08-05"
    cost = card["plain"]["cost"]
    assert cost["cost_cr"] is None and cost["combined_cr"] == 124005.0 and "both freight corridors" in cost["text"] and "no separate cost" in cost["text"]
    assert "1506 of 1506 km open" in [l["text"] for l in card["plain"]["when"]["lines"]]


def test_status_cell_opening_wording_becomes_facts(rail_engine):
    body = "\n".join([
        "ANSWER", "Some of the projects falling fully/partly in the State of Andhra Pradesh which have been taken up are as under:",
        "| Project | Cost (Rs. in Cr.) | Status |",
        "| Guntur-Guntakal doubling (401 Km) | 4,306 | So far, 357 Km length has been commissioned and work on balance section has been taken up |",
        "| Budhapank-Salegaon 3rd line (85 Km) | 1,172 | 57 KM commissioned. Works have been taken up in balance sections |",
        "| Puntamba-Nimblak doubling (80 Km) | 786 | Recently Commissioned |",
        "| Kumbalam-Thuravur doubling (16 Km) | 1,172 | Land acquisition has been taken up. Yet to be commissioned |",
        "| Nandyal-Yerraguntla new line (123 Km) | 967 | Tunnel (14.6 km) Completed |"])
    with rail_engine.begin() as conn:
        _doc(conn, "rail_sansad", "LS18-S174-2026-02-11", "Lok Sabha 18 Starred Q.174: Railway Projects", "2026-02-11", body,
             {"subject": "Railway Projects"})
    rail_registry.snapshot(rail_engine, CFG, today=date(2026, 3, 1), run_id="t1", geometry={})
    got = {r.native_id.split("-")[1]: (r.status_key, json.loads(r.attrs)["commissioned_km"], (json.loads(r.attrs)["status"] or {}).get("as_of"))
           for r in _rows(rail_engine).values()}
    assert got["guntur"] == ("partly_commissioned", 357.0, "2026-02-11")
    assert got["budhapank"] == ("partly_commissioned", 57.0, "2026-02-11")
    assert got["puntamba"][0] == "commissioned"
    assert got["kumbalam"] == ("under_construction", None, "2026-02-11")
    assert got["nandyal"] == ("under_construction", None, "2026-02-11")


def test_partly_open_from_section_rows_cites_the_newest_open_section(rail_engine):
    with rail_engine.begin() as conn:
        _doc(conn, "rail_sansad", "LS18-U2037-2026-02-11", "Lok Sabha 18 Unstarred Q.2037: Railway Projects in Uttarakhand",
             "2026-02-11", RK_Q2037, {"subject": "Railway Projects in Uttarakhand"})
    rail_registry.snapshot(rail_engine, CFG, today=date(2026, 3, 1), run_id="t1", geometry={})
    rk = next(r for r in _rows(rail_engine).values() if "karnaprayag" in r.id)
    st = json.loads(rk.attrs)["status"]
    assert rk.status_key == "partly_commissioned" and st["as_of"] == "2026-02-11" and "Already Completed and Commissioned" in st["quote"]


# --- an answer about one project, in prose (rail_sansad.single_project_progress) --------------------------------

KB_Q392 = "\n".join([
    "LOK SABHA STARRED QUESTION NO.392 TO BE ANSWERED ON 30.03.2022 KHURDA ROAD-BALANGIR NEW RAILWAY LINE PROJECT †*392. "
    "SHRI A. B. EXAMPLE: Will the Minister of RAILWAYS be pleased to state: (a) the current status of the construction work "
    "on Khurda Road- Balangir new railway line project; (b) whether 150 km length of the project has been commissioned? "
    "ANSWER MINISTER OF RAILWAYS, COMMUNICATIONS AND ELECTRONICS & INFORMATION TECHNOLOGY (SHRI C. D. EXAMPLE) (a) to (e): "
    "A Statement is laid on the Table of the House. *****",
    "GOVERNMENT OF INDIA", "MINISTRY OF RAILWAYS",
    "STARRED QUESTION NO. 392 BY SHRI A. B. EXAMPLE TO BE ANSWERED IN LOK SABHA ON 30.03.2022 REGARDING KHURDA ROAD-BALANGIR "
    "NEW RAILWAY LINE PROJECT (a): Railway has taken up the work on Khurda Road-Bolangir New Line (289 km). The anticipated "
    "cost of this project is `3,792 crore. So far, 105 km length (Khurda Road to Nuagaon (90 km) and Bolangir to Bichhupali "
    "(15 km)) of the project has been commissioned. Work has been taken up in Nuagaon - Buguda and Bichhupali- Purunakatak "
    "sections."])


def test_single_project_answer_gives_the_open_length_not_a_full_opening(rail_engine):
    sp = rail_sansad.single_project_progress(KB_Q392, answered_on="2022-03-30")
    assert (sp["name"], sp["kind"], sp["km"], sp["done_km"]) == ("Khurda Road-Bolangir New Line", "new_line", 289.0, 105.0)
    assert sp["quote"].startswith("So far, 105 km length (Khurda Road to Nuagaon (90 km)") and sp["quote"] in KB_Q392
    # the question's own '150 km ... has been commissioned' is not read; a statement of another day is not this answer's
    assert rail_sansad.single_project_progress(KB_Q392, answered_on="2023-02-08") is None
    # two projects introduced, or no project introduced: not a single-project answer
    two = KB_Q392 + " Railway has taken up the work on Angul-Sukinda New Line (104 km)."
    assert rail_sansad.single_project_progress(two, answered_on="2022-03-30") is None
    assert rail_sansad.single_project_progress("ANSWER\nSo far, 105 km length of the project has been commissioned.") is None
    with rail_engine.begin() as conn:
        _doc(conn, "rail_sansad", "LS17-S392-2022-03-30", "Lok Sabha 17 Starred Q.392: Khurda Road- Balangir New Railway Line Project",
             "2022-03-30", rail_sansad._strip_members(KB_Q392), {"subject": "Khurda Road- Balangir New Railway Line Project"})
        later = KB_Q392.replace("30.03.2022", "07.12.2022").replace("392", "80").replace(
            "So far, 105 km length (Khurda Road to Nuagaon (90 km) and Bolangir to Bichhupali (15 km)) of the project",
            "So far, 115.66 km length of the project")
        _doc(conn, "rail_sansad", "LS17-U80-2022-12-07", "Lok Sabha 17 Unstarred Q.80: Status of Khurda-Bolangir Rail Line",
             "2022-12-07", rail_sansad._strip_members(later), {"subject": "Status of Khurda-Bolangir Rail Line"})
    rail_registry.snapshot(rail_engine, CFG, today=date(2026, 11, 26), run_id="t1", geometry={})
    kb = next(r for r in _rows(rail_engine).values() if "khurda" in r.id)
    a = json.loads(kb.attrs)
    # the newest answer wins; 115.66 of 289 km is partly open, never the whole line
    assert kb.status_key == "partly_commissioned" and kb.length_km == 289.0 and a["commissioned_km"] == 115.66
    assert a["status"]["as_of"] == "2022-12-07" and "115.66 km length of the project has been commissioned" in a["status"]["quote"]


# --- no personal names in stored answers ---------------------------------------------------------------------------

def test_strip_members_one_line_and_statement_layouts():
    out = rail_sansad._strip_members(KB_Q392)
    assert "EXAMPLE" not in out and "SHRI" not in out
    # what identifies the answer stays: number, date, subject, the minister's office, the reply itself
    assert "STARRED QUESTION NO.392 TO BE ANSWERED ON 30.03.2022" in out and "†*392. Will the Minister of RAILWAYS" in out
    assert "MINISTER OF RAILWAYS, COMMUNICATIONS AND ELECTRONICS & INFORMATION TECHNOLOGY (a) to (e):" in out
    assert "STARRED QUESTION NO. 392 TO BE ANSWERED IN LOK SABHA ON 30.03.2022 REGARDING" in out
    assert "So far, 105 km length (Khurda Road to Nuagaon (90 km)" in out
    assert rail_sansad._strip_members(out) == out  # running it again changes nothing
    cases = {
        # askers before the number, several askers, the PDF layout with the names on their own lines
        "RAIL PROJECTS IN ANDHRA PRADESH SHRI A. EXAMPLE: 864. Will the Minister": "RAIL PROJECTS IN ANDHRA PRADESH 864. Will the Minister",
        "RAILWAY PROJECTS 369 SHRI A EXAMPLE: DR. B. EXAMPLE: SMT. C EXAMPLE: Will the Minister": "RAILWAY PROJECTS 369 Will the Minister",
        "QUESTION NO. 4748 BY SHRI A EXAMPLE, SHRI B EXAMPLE AND\nDR. C EXAMPLE TO BE ANSWERED IN LOK SABHA ON 29.03.2023": "QUESTION NO. 4748 TO BE ANSWERED IN LOK SABHA ON 29.03.2023",
        "RAILWAY LINE\n†2549 SHRI A EXAMPLE\nSmt. B Example:\nWill the Minister of RAILWAYS": "RAILWAY LINE\nWill the Minister of RAILWAYS",
        "received from the Hon’ble Member of Parliament, Shri A Example, have been examined": "received from the Hon’ble Member of Parliament, have been examined",
    }
    for text, want in cases.items():
        assert rail_sansad._strip_members(text) == want
    # places and trains that start with an honorific are not people: an answer's own lines stay
    keep = ("ANSWER\nWill the Minister of RAILWAYS be pleased to state:\nDR. AMBEDKAR NAGAR - INDORE NEW LINE\n"
            "| 1 | 16317 Kanniyakumari - Shri Mata Vaishno Devi Katra Express |\nShri Mata Vaishno Devi Katra - Banihal section:")
    assert rail_sansad._strip_members(keep) == keep


def test_scrub_stored_cleans_bodies_and_keeps_the_hash_in_step(rail_engine):
    import hashlib
    with rail_engine.begin() as conn:
        _doc(conn, "rail_sansad", "LS17-S392-2022-03-30", "Lok Sabha 17 Starred Q.392: Khurda Road- Balangir", "2022-03-30",
             KB_Q392, {})
        _doc(conn, "rail_sansad", "LS18-S1-2026-02-11", "Lok Sabha 18 Starred Q.1: Clean", "2026-02-11", "ANSWER\n(a): Yes.", {})
    assert rail_sansad.scrub_stored(rail_engine) == {"documents": 3, "changed": 1}  # the fixture's answer is clean
    with rail_engine.connect() as conn:
        d = conn.execute(select(db.documents).where(db.documents.c.title.like("%Q.392%"))).mappings().first()
    assert "EXAMPLE" not in d["body"]
    # a re-fetch stores _strip_members(text) under the same hash: nothing to update, the names do not come back
    assert d["content_hash"] == hashlib.sha256(f"{d['title']}\n{rail_sansad._strip_members(KB_Q392)}".encode()).hexdigest()
    assert rail_sansad.scrub_stored(rail_engine) == {"documents": 3, "changed": 0}


# the PDF layouts of the road / metro / data.gov.in answers (both Houses); every name here is made up
ROAD_PDF = "\n".join([
    "GOVERNMENT OF INDIA ", "MINISTRY OF ROAD TRANSPORT AND HIGHWAYS ", "LOK SABHA ", "UNSTARRED QUESTION NO. 3357 ",
    "ANSWERED ON 12TH  MARCH, 2026 ", "Status of ongoing National Highway Projects in Telangana ", " ",
    "3357. Shri Aaa Example ", "Smt. Bbb Example ", "Dr. C D Example: ", " ",
    "Will the Minister of ROAD TRANSPORT AND HIGHWAYS  ", "be pleased to state: ",
    "(a) the length of Dr. Ambedkar Nagar bypass; and ", "65; and ", "ANSWER ", "THE MINISTER OF ROAD TRANSPORT AND HIGHWAYS ",
    "  ", "(Shri EEE FFF EXAMPLE) ", " ", "(a) to (c) The details are at Annexure. Shri Kshetra Pandharpur road is 12 km. ",
    "ANNEXURE REFERRED TO IN REPLY TO PART (a) OF LOK SABHA UNSTARRED QUESTION NO. 3357 ANSWERED ON 12TH MARCH, 2026 "
    "ASKED BY SHRI AAA EXAMPLE, SMT. BBB EXAMPLE AND DR. C D EXAMPLE REGARDING “NH PROJECTS IN TELANGANA”",
    "| Sr. No. | Name of Project | Length (km) |", "| 1 | Sardar Patel Ring Road - Sindhrej Village | 22.00 |"])


def test_strip_names_pdf_layouts_of_both_houses():
    out = rail_sansad.strip_names(ROAD_PDF)
    assert "Example" not in out and "EXAMPLE" not in out and "ASKED BY" not in out
    # what identifies the answer and everything it says stay; so do places written with a title
    for kept in ("UNSTARRED QUESTION NO. 3357", "Will the Minister of ROAD TRANSPORT AND HIGHWAYS",
                 "(a) the length of Dr. Ambedkar Nagar bypass; and", "\n65; and \n", "Shri Kshetra Pandharpur road is 12 km.",
                 "QUESTION NO. 3357 ANSWERED ON 12TH MARCH, 2026 REGARDING “NH PROJECTS IN TELANGANA”",
                 "| 1 | Sardar Patel Ring Road - Sindhrej Village | 22.00 |"):
        assert kept in out, kept
    assert rail_sansad.strip_names(out) == out
    cases = {
        # metro answers: the questioner after 'NO. n', a wrapped name, an alias in brackets, a broken 'W / ill'
        "METRO RAIL\nNO. 3087 SHRI A B EXAMPLE: \nWill the Minister of HOUSING": "METRO RAIL\nNO. 3087\nWill the Minister of HOUSING",
        "NO. 2551.  SHRI AAA EXAMPLE ALIAS BBB \nEXAMPLE:  \nSHRI CCC EXAMPLE:  \nWill the Minister": "NO. 2551.\nWill the Minister",
        "NO. 1164. SHRI AAA EXAMPLE (BBB BHAIYA): \nWill the Minister": "NO. 1164.\nWill the Minister",
        "NO. 537:      SHRI AAA BBB EXAMPLE \n \nW\nill the Minister of HOUSING": "NO. 537\n \nW\nill the Minister of HOUSING",
        # Rajya Sabha: number and name on the question's own line; the heading of a statement without 'REGARDING'
        "†2794. DR. AAA EXAMPLE: Will the Minister of HOUSING AND URBAN\nAFFAIRS be": "†2794. Will the Minister of HOUSING AND URBAN\nAFFAIRS be",
        "QUESTION NO. 92 FOR 02.02.2022 ASKED BY SHRI EXAMPLEJI “Status of\nNHs”": "QUESTION NO. 92 FOR 02.02.2022 “Status of\nNHs”",
        "| QUESTION NO.1576 FOR 02-08-2021, ASKED BY DR. AAA |\n| EXAMPLE REGARDING FOUR LANING OF NHs |\n1576. DR. AAA EXAMPLE:\nWill the Minister":
            "| QUESTION NO.1576 FOR 02-08-2021 REGARDING FOUR LANING OF NHs |\nWill the Minister",
        # the minister: wrapped inside the brackets, in a table cell
        "THE MINISTER OF STATE IN THE MINISTRY OF HOME AFFAIRS (SHRI A .\nBBB EXAMPLE): (a) to (c)": "THE MINISTER OF STATE IN THE MINISTRY OF HOME AFFAIRS: (a) to (c)",
        "| THE MINISTER OF ROAD TRANSPORT AND HIGHWAYS |  |\n| (SHRI AAA BBB EXAMPLE) |  |\n| Sl No. | Corridor |": "| THE MINISTER OF ROAD TRANSPORT AND HIGHWAYS |  |\n\n| Sl No. | Corridor |",
        # people named with an office or a qualification in the answer's prose
        "inaugurated by Prime Minister Shri Aaa Example on 20.10.2023": "inaugurated by Prime Minister [name removed] on 20.10.2023",
        "Shri A. Example, the former Managing Director, was associated": "[name removed], the former Managing Director, was associated",
    }
    for text, want in cases.items():
        got = rail_sansad.strip_names(text)
        assert got == want, (text, got)
        assert rail_sansad.strip_names(got) == got
    # the oral supplementaries of a starred question: speakers, and people named in the talk
    talk = ("*106. SHRI AAA EXAMPLE:\nWill the Minister of HOUSING be pleased to state: (a) the funds released?\nANSWER\n(a) Rs. 100 crore.\n"
            "SHRI AAA EXAMPLE : Sir, will the funds for Phase II be released?\nSHRI BBB EXAMPLE : Sir, I am glad this is asked by "
            "Shri Aaa Example and my colleague, Shri Ccc Example. I thank Aaa Exampleji. Rs. 500 crore has been released.\nMR. DEPUTY CHAIRMAN : Second supplementary.")
    out = rail_sansad.strip_names(talk)
    assert "Example" not in out and "EXAMPLE" not in out
    assert "Sir, will the funds for Phase II be released?" in out and "Rs. 500 crore has been released." in out
    assert "MR. DEPUTY CHAIRMAN : Second supplementary." in out and rail_sansad.strip_names(out) == out
    # nothing in an answer without those marks is touched (an empty body and its line breaks included)
    for same in ("", "\n\n", "ANSWER\n(a): Yes.\n| 5 | 14029 Shri Ganganagar - Delhi Express |\n2006 and \n& \n"):
        assert rail_sansad.strip_names(same) == same
    assert rail_sansad.clean_meta({"house": "Lok Sabha", "members": ["Shri Aaa Example"], "number": 7}) == {"house": "Lok Sabha", "number": 7}


def test_scrub_answers_cleans_body_and_meta_and_a_refetch_stores_the_same(rail_engine):
    import hashlib
    from infra_tracker.sources import metro_store as ms
    from infra_tracker.sources.docs import doc_id
    ms.ensure_tables(rail_engine)
    title = "Lok Sabha 18 Unstarred Q.3357: Status of Ongoing National Highway Projects in Telangana"
    with rail_engine.begin() as conn:
        _doc(conn, "sansad", "LS18-U3357-12.03.2026", title, "2026-03-12", ROAD_PDF, {"house": "Lok Sabha", "members": ["Shri Aaa Example"]})
        _doc(conn, "sansad", "LS18-U1-12.03.2026", "Clean", "2026-03-12", "ANSWER\n(a): Yes.", {"house": "Lok Sabha"})
    ms.store_doc(rail_engine, source="metro_sansad", kind="parliament_answer", key="LS18-U3087-06.08.2026", url="https://example.gov.in/m",
                 title="Lok Sabha 18 Unstarred Q.3087: Funds", published_at="2026-08-06",
                 body="FUNDS\nNO. 3087 SHRI A B EXAMPLE: \nWill the Minister of HOUSING be pleased to state:", meta={"house": "Lok Sabha"})
    assert rail_sansad.scrub_answers(rail_engine, db.documents, "sansad") == {"documents": 2, "bodies": 1, "meta": 1}
    assert rail_sansad.scrub_answers(rail_engine, ms.metro_documents, "metro_sansad") == {"documents": 1, "bodies": 1, "meta": 0}
    with rail_engine.connect() as conn:
        d = conn.execute(select(db.documents).where(db.documents.c.id == doc_id("sansad", "LS18-U3357-12.03.2026"))).mappings().first()
        m = conn.execute(select(ms.metro_documents)).mappings().first()
    assert "Example" not in d["body"] and "EXAMPLE" not in d["body"] and db.loads(d["meta"]) == {"house": "Lok Sabha"}
    assert d["content_hash"] == hashlib.sha256(f"{title}\n{rail_sansad.strip_names(ROAD_PDF)}".encode()).hexdigest()
    assert "EXAMPLE" not in m["body"]
    # the crawler stores strip_names(text): the same answer fetched again is 'same', the names do not come back
    _, state = ms.store_doc(rail_engine, source="metro_sansad", kind="parliament_answer", key="LS18-U3087-06.08.2026",
                            url="https://example.gov.in/m", title="Lok Sabha 18 Unstarred Q.3087: Funds", published_at="2026-08-06",
                            body=rail_sansad.strip_names("FUNDS\nNO. 3087 SHRI A B EXAMPLE: \nWill the Minister of HOUSING be pleased to state:"),
                            meta={"house": "Lok Sabha"})
    assert state == "same"
    assert rail_sansad.scrub_answers(rail_engine, db.documents, "sansad") == {"documents": 2, "bodies": 0, "meta": 0}
