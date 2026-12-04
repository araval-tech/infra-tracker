"""MoSPI's monthly Flash Report (sources/mospi_flash.py) and NHAI's NH network map (nh_network.py)."""

import json
from datetime import date

from sqlalchemy import select

from infra_tracker import corridors as C
from infra_tracker import db, nh_network as NN, registry
from infra_tracker import enrich_store as es
from infra_tracker.sources import mospi_flash as M

from pathlib import Path

FIX = Path(__file__).parent / "fixtures"

PAGES = json.loads((FIX / "mospi" / "flash_2026-10_pages.json").read_text(encoding="utf-8"))
URL = "https://www.mospi.gov.in/uploads/publications_reports/x_FlashReport_October_2026_(1)_.pdf"


# ---------------------------------------------------------------------------
# the publications list
# ---------------------------------------------------------------------------

def test_editions_newest_first_one_per_month():
    payload = {"data": [
        {"title": "<p>Monthly Flash Report on Infrastructure Projects worth Rs. 150 crore and above - October 2026</p>",
         "published_year": "2026-11-25",
         "file_one": {"path": "uploads/publications_reports/a_FlashReport_October_2026_(1)_.pdf"}},
        {"title": "", "published_year": "2026-10-26",
         "file_one": {"path": "uploads/publications_reports/b_Final_FlashReport_September_2026_(1).pdf",
                      "filename": "Final_FlashReport_September_2026 (1).pdf"}},
        {"title": "Flash Report - September 2026", "published_year": "2026-10-20",
         "file_one": {"path": "uploads/publications_reports/c_FlashReport_September_2026.pdf"}},
        {"title": "Annual report 2025-26", "file_one": {"path": "uploads/x.pdf"}},
        {"title": "Flash Report - May 2025", "file_one": {"path": "https://www.mospi.gov.in/sites/default/files/"
                                                                  "publication_reports/FR_May2025_0.pdf"}},
    ]}
    eds = M.editions(payload)
    assert [e["month"] for e in eds] == ["2026-10", "2026-09", "2025-05"]
    assert eds[0]["url"] == "https://www.mospi.gov.in/uploads/publications_reports/a_FlashReport_October_2026_(1)_.pdf"
    assert eds[1]["url"].endswith("b_Final_FlashReport_September_2026_(1).pdf")  # the later upload of the month
    assert eds[2]["url"].startswith("https://www.mospi.gov.in/sites/")


# ---------------------------------------------------------------------------
# the PDF layout (words of two real pages of the October 2026 edition, cut to a few rows)
# ---------------------------------------------------------------------------

def test_parse_pages_road_rows_only():
    p = M.parse_pages(PAGES)
    assert p["month"] == "2026-10"
    rows = [M.normalise(r, p["month"]) for r in p["rows"]]
    assert [(r["tbl"], r["sl"]) for r in rows] == [("ongoing", 821), ("ongoing", 822), ("ongoing", 823),
                                                  ("completed", 3), ("completed", 4), ("completed", 5),
                                                  ("completed", 6)]
    assert p["stats"]["rows_other_ministry"] == 2  # the rows above the road ministry's heading are not read
    a = rows[0]
    assert (a["code"], a["agency"], a["state"], a["nh"]) == ("619184", "NHIDCL", "Andaman and Nicobar Islands", ["4"])
    assert (a["approval"], a["start"], a["doc_original"], a["doc_revised"]) == ("2018-02", "2024-03", "2025-09",
                                                                                 "2026-12")
    assert (a["cost_original_cr"], a["cost_revised_cr"], a["expenditure_cr"], a["progress_pct"]) == (
        207.45, 376.48, 125.29, 83.08)
    assert a["length_km"] == 29.385  # km 107.760-129.445 and 130.600-138.300
    assert a["name"].startswith("Rehabilitation and up-gradation and completion of balance works") and \
        a["name"].endswith("Package- IIIA")
    assert a["quote"].startswith("821 | Rehabilitation") and " | 02/2018 (03/2024) | 09/2025 (12/2026) | " \
        "207.45 (376.48) | 125.29 | 83.08" in a["quote"]
    c = rows[3]  # table 3: the actual month of completion, then the original and revised dates
    assert (c["agency"], c["state"], c["nh"], c["completed"], c["doc_original"], c["doc_revised"]) == (
        "MoRTH", "Andhra Pradesh", ["216"], "2026-09", "2018-07", "2026-09")
    assert (c["cost_original_cr"], c["cost_revised_cr"], c["expenditure_cr"]) == (350.61, 432.91, 481.36)


def test_nh_numbers_and_length():
    assert M.nh_numbers("Dubrajpur Bypass on NH- 60 new NH-14 from design chainage") == ["14"]
    assert M.nh_numbers("Sevoke-Rangpo section of NH-10 old NH-31A in Darjeeling") == ["10"]
    assert M.nh_numbers("Widening on NH-58 in the State of Gujarat") == ["58"]
    assert M._nh_all("NH-44 (old NH-7)") == {"44", "7"}
    assert M.length_of("from Km 0/0 to 64/020 Pamarru to Akiveedu") == 64.02
    assert M.length_of("Mohari to Satai Ghat Total length 39.575 km Package-2") == 39.575
    assert M.length_of("Construction of Morena bypass") is None


# ---------------------------------------------------------------------------
# linking, records of our own, publishing
# ---------------------------------------------------------------------------

def _raw(tbl, sl, name, agency, code, state, approval, doc, cost, exp="100", prog="50"):
    return {"tbl": tbl, "ministry": "Ministry of Road Transport & Highways", "sector": "Roads & Highways", "sl": str(sl),
            "name": name, "agency": agency, "code": code, "legacy_code": "-", "pmgid": "-", "state": state.split(),
            "approval": approval, "doc": doc, "cost": cost, "expenditure": [exp], "progress": [prog]}


ANDAMAN = _raw("ongoing", 821, "Rehabilitation of the section from Km 107.760 km to 129.445 km Middle Strait to "
               "Humphrey of NH-4 on EPC basis", "NHIDCL", "619184", "Andaman & Nicobar", ["02/2018", "(03/2024)"],
               ["09/2025", "(12/2026)"], ["207.45", "(376.48)"])
MUDDANUR = _raw("ongoing", 900, "Muddanur to B. Kothapalli section of NH-716G from Km. 0/000 to Km. 56/500 to two "
                "lane with paved shoulders", "MoRTH", "617990", "Andhra Pradesh", ["03/2023", "(05/2024)"],
                ["11/2026", "(08/2027)"], ["455.10", "(455.10)"])
KHORDHA = _raw("ongoing", 950, "Construction of Bypass to Khordha town from Km 294/000 to 300/300 on NH-57",
               "MoRTH", "618300", "Odisha", ["03/2019", "(01/2020)"], ["01/2022", "(03/2027)"], ["157.49", "(-)"])
BOLANGIR = _raw("ongoing", 952, "Upgradation of Khordha - Bolangir section of NH-57 from Km 0/000 to Km 40/000",
                "MoRTH", "618302", "Odisha", ["03/2021", "(01/2022)"], ["01/2024", "(03/2027)"], ["910.00", "(-)"])
SMALL = _raw("ongoing", 951, "Widening of the Ghat road", "MoRTH", "618301", "Odisha", ["03/2019", "(01/2020)"],
             ["01/2022", "(03/2027)"], ["160.00", "(-)"])  # names no NH: never a record of its own


def _ingest(engine, monkeypatch, raws, month="2026-10", url=URL):
    monkeypatch.setattr(M, "parse_pdf", lambda content: {"month": month, "rows": raws, "stats": {}, "pages": 1})
    return M.ingest(engine, None, {"month": month, "url": url, "title": "t", "published": "2026-11-25"}, b"%PDF" +
                    url.encode(), log=lambda *_: None)


def _load(engine):
    M.ensure_tables(engine)
    with engine.begin() as conn:
        for rid, agency, native, layer, name, nh, st, km, cost in (
                ("nhidcl:150", "NHIDCL", "150", "nhidcl_link_projects", "Middle Strait - Humphrey (km 107.76 to "
                 "129.445)", "4", "Andaman and Nicobar Islands", 21.7, 207.45),
                ("morth:52164", "MoRTH", "52164", "morth_link_projects", "Khordha Bypass", "57", "Odisha", 6.3,
                 157.0)):
            conn.execute(db.registry_projects.insert().values(
                id=rid, agency=agency, native_id=native, public_id=rid.replace(":", "-"), layer=layer, name=name,
                nh=nh, states=db.dumps([st]), length_km=km, cost_cr=cost, cost_inr=int(cost * 1e7),
                attrs=db.dumps({}), status_key="not_published", version=1, present=True))


def test_link_records_and_publish(engine, monkeypatch):
    _load(engine)
    _ingest(engine, monkeypatch, [ANDAMAN, MUDDANUR, KHORDHA, BOLANGIR, SMALL])
    out = M.link_and_publish(engine, log=lambda *_: None)
    assert out["records_created"] == 1
    with engine.connect() as conn:
        rows = {r.sl: r for r in conn.execute(select(M.mospi_rows))}
        recs = {r["id"]: r for r in registry.load_rows(conn)}
        ev = {(e.entity_id, e.event_type, e.date_kind, e.event_date) for e in conn.execute(select(es.enrich_events))}
        costs = {(c.entity_id, c.cost_kind, c.amount_inr) for c in conn.execute(select(es.enrich_costs))}
    assert (rows[821].match, rows[821].registry_id) == ("accepted", "nhidcl:150")
    assert (rows[900].match, rows[900].registry_id) == ("record", "morth:paimana-617990")
    assert (rows[950].match, rows[950].registry_id) == ("accepted", "morth:52164")  # the same bypass, same cost
    assert rows[952].match == "part" and "morth:paimana-618302" not in recs  # a longer work on that stretch: held
    assert rows[951].match in ("unlinked", "weak") and "morth:paimana-618301" not in recs  # no NH: held
    new = recs["morth:paimana-617990"]
    assert (new["layer"], new["agency"], new["nh"], new["states"], new["length_km"]) == (
        M.LAYER, "MoRTH", "716G", ["Andhra Pradesh"], 56.5)
    assert (new["status_key"], new["scheduled_completion_date"], new["physical_pct"], new["cost_cr"]) == (
        "under_construction", "2027-08", 50.0, 455.1)
    assert new["attrs"]["paimana_code"] == "617990" and new["attrs"]["report_url"] == URL
    assert (new["status_source"]["source"], new["status_source"]["as_on"]) == ("mospi_flash", "2026-10")
    assert M.LAYER in registry.FOREIGN_LAYERS and registry.REGISTER_LAYERS[M.LAYER] == M.SOURCE
    assert ("nhidcl-150", "completion", "planned", "2026-12") in ev  # the revised date of commissioning, month only
    assert ("nhidcl-150", "sanction", "actual", "2018-02") in ev
    assert ("nhidcl-150", "status_under_construction", "reported", "2026-10") in ev
    assert ("nhidcl-150", "revised", int(376.48e7)) in costs and ("nhidcl-150", "sanctioned", int(207.45e7)) in costs
    assert ("morth-paimana-617990", "completion", "planned", "2027-08") in ev
    assert ("morth-52164", "completion", "planned", "2027-03") in ev
    assert not any(e[0] == "morth-52164" and e[3] == "2027-03" and e[1] == "sanction" for e in ev)
    assert len({e for e in ev if e[0] == "morth-52164" and e[1] == "sanction"}) == 1  # Bolangir's row adds nothing
    # the same edition again: nothing new
    again = M.link_and_publish(engine, log=lambda *_: None)
    assert again.get("records_created", 0) == 0 and again["records_unchanged"] == 1
    # the next edition: the target moves (a version); a month later the work is gone from the report (delisted)
    later = {**MUDDANUR, "doc": ["11/2026", "(12/2027)"]}
    _ingest(engine, monkeypatch, [ANDAMAN, later], month="2026-11", url=URL.replace("October", "November"))
    nxt = M.link_and_publish(engine, log=lambda *_: None)
    assert nxt["records_updated"] == 1
    with engine.connect() as conn:
        row = conn.execute(select(db.registry_projects).where(
            db.registry_projects.c.id == "morth:paimana-617990")).mappings().first()
        evs = {e.event_type for e in conn.execute(select(db.events).where(
            db.events.c.item_id == "morth:paimana-617990"))}
        ev = {(e.entity_id, e.event_type, e.event_date, e.data) for e in conn.execute(select(es.enrich_events))}
    assert row["version"] == 2 and row["scheduled_completion_date"] == "2027-12"
    assert "scheduled_completion_changed" in evs
    assert any(e[1] == "completion" and e[2] == "2027-12" and '"previous": "2027-08"' in e[3] for e in ev)
    _ingest(engine, monkeypatch, [ANDAMAN], month="2026-12", url=URL.replace("October", "December"))
    gone = M.link_and_publish(engine, log=lambda *_: None)
    assert gone["records_delisted"] == 1


def test_card_source_of_a_flash_record():
    from infra_tracker.citizen_export import _card_source

    r = {"layer": M.LAYER, "attrs": {"report_url": URL, "report_month": "2026-10"}, "first_seen": "2026-12-03",
         "last_seen": "2026-12-03"}
    s = _card_source(r, {})
    assert (s["key"], s["url"], s["snapshot_date"]) == ("mospi_flash", URL, "2026-10")
    assert "Flash Report" in s["label"]


# ---------------------------------------------------------------------------
# NHAI's NH network map and routes along it
# ---------------------------------------------------------------------------

def test_norm_nh_and_layer_rows():
    assert [NN.norm_nh(x) for x in ("NH-548B", "NH 143 H", "NH-04", "NE7", "Raipur-Vishakhapatnam")] == [
        "548B", "143H", "4", "NE7", None]
    feat = {"type": "Feature", "properties": {"objectid": 5, "road_name": "NH-99", "road_type": "National Highway",
                                              "state_ut": "Maharashtra", "agency": "Road_Wing", "lane_statu": "2L",
                                              "len": 12.5},
            "geometry": {"type": "MultiLineString", "coordinates": [[[77.0, 20.0], [77.05, 20.0], [77.1, 20.0]]]}}
    rows = NN.rows_from_layer({"features": [feat, feat]}, "2026-12-03")  # the layer repeats some features
    assert len(rows) == 1 and rows[0]["nh"] == "99" and rows[0]["agency"] == "Road_Wing"
    assert json.loads(rows[0]["geometry"]) == {"type": "MultiLineString", "coordinates": [[[77.0, 20.0], [77.1, 20.0]]]}
    assert "land" not in NN.layer_url().lower() and "propertyName=objectid,i,j," in NN.layer_url()


def _net():
    # NH-99 drawn in three pieces (one reversed, a 300 m gap between two of them) and a spur that is not the way
    pieces = [[[77.0, 20.0], [77.1, 20.0]], [[77.2, 20.0], [77.103, 20.0]], [[77.2, 20.0], [77.3, 20.0]],
              [[77.1, 20.0], [77.1, 20.2]]]
    rows = [{"id": i + 1, "nh": "99", "state": "Maharashtra", "snapshot": "2026-12-03",
             "geometry": json.dumps({"type": "MultiLineString", "coordinates": [p]})} for i, p in enumerate(pieces)]
    return NN.Network(rows)


def test_route_follows_the_nh_between_two_points():
    rt = _net().route("99", (77.02, 20.01), (77.28, 19.99))
    assert rt is not None and 26 <= rt["km"] <= 28.5
    assert rt["coordinates"][0] == [77.02, 20.0] and rt["coordinates"][-1] == [77.28, 20.0]
    assert all(abs(c[1] - 20.0) < 1e-9 for c in rt["coordinates"])  # never along the spur
    assert _net().route("99", (77.02, 20.2), (77.28, 19.99)) is None  # 22 km off the NH: not snapped


def test_network_route_needs_the_length_to_fit():
    gaz = {"alpha": [(77.02, 20.01, "Maharashtra", "P")], "beta": [(77.28, 19.99, "Maharashtra", "P")]}
    r = {"nh": "99", "name": "Alpha - Beta section of NH-99", "states": ["Maharashtra"], "length_km": 27.0}
    res = C.network_route(_net(), r, "Alpha", "Beta", gaz)
    assert res["nh"] == "99" and res["geometry"]["type"] == "LineString" and not res["ambiguous"]
    assert C.network_route(_net(), {**r, "length_km": 60.0}, "Alpha", "Beta", gaz) is None
    assert C.network_route(_net(), {**r, "length_km": 1.2}, "Alpha", "Beta", gaz) is None  # a structure on the way
    assert C.network_route(_net(), {**r, "nh": "98", "name": "Alpha - Beta"}, "Alpha", "Beta", gaz) is None


def test_place_pairs():
    assert C.place_pairs("Widening from km 0.000 to 35.800 Kuakhia - Mangalpur section of NH 20") == [
        ("Kuakhia", "Mangalpur")]
    assert ("Bikapur", "Patranga") in C.place_pairs("Up-gradation from Km. 73.300 Bikapur to Km.140.960 Patranga of "
                                                    "NH-227B")
    assert C.place_pairs("Widening from Km 90.00 to Km 100.800 on NH-96") == []


def test_plausible_records_block_a_new_record():
    from infra_tracker.sources import nhidcl_status as N

    rec = N.Rec("morth:1", "morth-1", "Khordha Bypass", "Khordha Bypass", {"57"}, ["Odisha"], 6.3, 157.0, None, [],
                ["Khordha"], [N._end_re("Khordha")], False)
    other_nh = N.Rec("morth:2", "morth-2", "Khordha - Puri", "Khordha - Puri", {"316"}, ["Odisha"], 50.0, 900.0, None,
                     [], ["Khordha", "Puri"], [N._end_re("Khordha"), N._end_re("Puri")], False)
    row = {"name": "Construction of Bypass to Khordha town on NH-57", "state": "Odisha", "length_km": None,
           "cost_original_cr": 400.0, "cost_revised_cr": None}
    assert [p["id"] for p in M.plausible(row, [rec, other_nh])] == ["morth-1"]  # the NH-316 record is another road
    base = {"tbl": "ongoing", "agency": "MoRTH", "match": "unlinked", "state": "Odisha", "nh": '["57"]'}
    assert M.creatable({**base, "plausible": None})
    assert not M.creatable({**base, "plausible": '[{"id": "morth-1"}]'})
    assert not M.creatable({**base, "plausible": None, "agency": "NHAI"})  # NHAI's own register is held in full
    assert not M.creatable({**base, "plausible": None, "nh": "[]"})


# ---------------------------------------------------------------------------
# NH numbers the report gives records that publish none (nh_fill, apply_nh_overlay)
# ---------------------------------------------------------------------------

def test_report_nhs_road_worked_on_only():
    f = M.report_nhs
    assert f("Upgradation of NH-347 C to Two lane") == ["347C"] and f("Charthana Jintur Section of NH 752 I Km 25") == ["752I"]
    assert f("Widening on NH-58 in the State of Gujarat") == ["58"] and f("NH-1 to 2 lane specifications") == ["1"]
    assert f("on NH-60 new NH-14 from km 273 of NH to km 478 of NH-2 New NH 16") == ["14", "16"]
    assert f("on NH-96 Km 42.0 to Km 53.300 as per new NH-330, design") == ["330"]
    assert f("Gumkhal to Satpuli of NH-534 (Old NH-119)") == ["534"] and f("NH-44 (old NH-7)", with_old=True) == ["44", "7"]
    assert f("from intersection with Jalandhar-Amritsar Highway NH-3 near Beas till Batala") == []  # a road it meets
    assert f("Highway from junction with NH-20 in Bongabar village to junction with NH-30 in Lepo") == []
    assert f("connecting NH-107/old-109 to NH-07") == [] and f("Outer Ring Road from Manegaon to NH-45 Pkg-2") == []
    assert f("newly declared NH-761 from NH- 61Junction-Belhe") == ["761"]
    assert f("on NH-60 NH-14 over River Kangshabati") == ["60", "14"]


def _rec(**kw):
    base = {"id": "morth:50066", "public_id": "morth-50066", "agency": "MoRTH", "name": "Mhaswad to Tembhurni",
            "nh": None, "nh_old": None, "states": ["Maharashtra"], "length_km": 59.0, "cost_cr": 489.0, "text_nh": []}
    return {**base, **kw}


def _row(**kw):
    base = {"agency": "MoRTH", "state": "Maharashtra", "states": '["Maharashtra"]', "length_km": None,
            "name": "Mhaswad to Tembhurni section of NH-548C - 2L PS", "cost_original_cr": 488.6, "cost_revised_cr": None}
    return {**base, **kw}


WHY = ["state Maharashtra", "places: Mhaswad, Tembhurni", "TPC 488.6 cr ~ 489 cr"]


def test_nh_fill_check():
    ok = M.nh_fill_check
    assert ok(_row(), _rec(), WHY) == ("548C", None)
    assert ok(_row(), _rec(nh="965"), WHY) == (None, None)  # the agency's own number is never replaced
    assert ok(_row(), _rec(name="Mhaswad to Tembhurni of NH-548C"), WHY) == (None, None)
    assert ok(_row(name="Mhaswad to Tembhurni"), _rec(), WHY)[1] == "the report names no NH number for the work"
    assert "several NH numbers" in ok(_row(name="Mhaswad - Tembhurni of NH-548C and NH-965"), _rec(), WHY)[1]
    assert ok(_row(), _rec(agency="NHIDCL"), WHY) == ("548C", None)  # NHIDCL / NHAI build for the ministry
    assert ok(_row(), _rec(agency="NHAI"), WHY) == ("548C", None)
    assert ok(_row(agency="NHAI"), _rec(), WHY)[1].startswith("agency differs")  # an NHAI row is never a MoRTH work
    assert ok(_row(agency="NHIDCL"), _rec(agency="NHAI"), WHY)[1].startswith("agency differs")
    assert ok(_row(state="Karnataka", states='["Karnataka"]'), _rec(), WHY)[1].startswith("state differs")
    assert ok(_row(), _rec(), ["state Maharashtra", "places: Mhaswad", "TPC 488.6 cr ~ 489 cr"])[1] == \
        "the names share fewer than two places"
    assert ok(_row(), _rec(text_nh=["548C"]), ["state Maharashtra", "TPC 488.6 cr ~ 489 cr"])[0] == "548C"
    assert ok(_row(), _rec(cost_cr=0.41), WHY)[1] == "the record publishes no usable cost (0.41)"  # a DPR study's fee
    assert ok(_row(), _rec(cost_cr=None), WHY)[1] == "the record publishes no usable cost (none)"
    assert ok(_row(), _rec(cost_cr=298.0), WHY)[1].startswith("cost differs")
    assert ok(_row(length_km=20.0), _rec(), WHY)[1].startswith("length differs")


def _bare_records(engine):
    with engine.begin() as conn:
        for rid, name, nh, cost, km, attrs in (
                ("morth:50066", "Mhaswad to Tembhurni", None, 489.0, 59.0, {}),
                ("morth:91703", "Anantapur - Kalyandurg", None, 312.54, 56.0,
                 {"name": "Rehabilitation and upgradation of NH-544DD Anantapur to Kalyandurg"}),
                ("morth:60001", "Satara - Koregaon", "965D", 300.0, 30.0, {})):
            conn.execute(db.registry_projects.insert().values(
                id=rid, agency="MoRTH", native_id=rid.split(":")[1], public_id=rid.replace(":", "-"),
                layer="morth_link_projects", name=name, nh=nh, states=db.dumps(["Maharashtra" if "Anantapur" not in name
                                                                                else "Andhra Pradesh"]),
                length_km=km, cost_cr=cost, cost_inr=int(cost * 1e7), attrs=db.dumps(attrs),
                status_key="not_published", version=1, present=True))


MHASWAD = _raw("ongoing", 960, "Mhaswad to Tembhurni section of NH-548C - 2L PS", "MoRTH", "618400", "Maharashtra",
               ["03/2022", "(01/2023)"], ["01/2025", "(06/2027)"], ["488.60", "(-)"])
ANANTAPUR = _raw("ongoing", 961, "Rehabilitation and upgradation of New NH 544DD from Km 0.000 to Km 46.200 to two lane",
                 "MoRTH", "618401", "Andhra Pradesh", ["03/2022", "(01/2023)"], ["01/2025", "(06/2027)"],
                 ["294.13", "(285.29)"])
SATARA = _raw("ongoing", 962, "Satara - Koregaon section of NH-548C", "MoRTH", "618402", "Maharashtra",
              ["03/2022", "(01/2023)"], ["01/2025", "(06/2027)"], ["300.00", "(-)"])


def test_records_take_the_reports_nh_number(engine, monkeypatch):
    from infra_tracker import citizen_export as cx, plain
    from infra_tracker.audit import AuditData, nh_index

    M.ensure_tables(engine)
    _bare_records(engine)
    _ingest(engine, monkeypatch, [MHASWAD, ANANTAPUR, SATARA])
    out = M.link_and_publish(engine, log=lambda *_: None)
    with engine.connect() as conn:
        rows = {r.sl: r for r in conn.execute(select(M.mospi_rows))}
        recs = {r["id"]: r for r in registry.load_rows(conn)}
    assert (rows[960].match, rows[960].nh_fill) == ("accepted", "548C")
    assert (rows[961].match, rows[961].registry_id, rows[961].nh_fill) == ("attached", "morth:91703", "544DD")
    assert rows[962].nh_fill is None  # the record has its own NH-965D: never replaced
    assert out["rows_nh_fill"] == 2 and out.get("records_created", 0) == 0
    m = recs["morth:50066"]
    assert m["nh"] is None and m["nh_report"] == ["548C"]  # the stored field stays as the agency left it
    assert (m["nh_source"]["source"], m["nh_source"]["as_on"], m["nh_source"]["url"]) == ("mospi_flash", "2026-10", URL)
    assert "October 2026" in m["nh_source"]["label"]
    assert "nh_report" not in recs["morth:60001"] and recs["morth:60001"]["nh"] == "965D"
    f = cx._nh_fields(m)
    assert f["nh_numbers"] == [] and f["nh_from_report"][0]["nh"] == "548C" and f["nh_from_report"][0]["url"] == URL
    w = plain.where(m)
    assert str(w["nh_note"]).startswith("NH-548C per MoSPI Flash Report") and "no NH number" in str(w["nh_note"])
    d = AuditData(today=date(2026, 12, 4), registry={k: v for k, v in recs.items()})
    idx = nh_index(d)
    assert idx["by_report"]["548C"] == ["morth:50066"] and "morth:50066" in idx["by_nh"]["548C"]
    with engine.connect() as conn:
        ev = {(e.entity_id, e.event_type) for e in conn.execute(select(es.enrich_events))}
    assert ("morth-91703", "completion") in ev  # the attached row publishes like an accepted one


def test_two_rows_giving_one_record_different_numbers(engine, monkeypatch):
    M.ensure_tables(engine)
    _bare_records(engine)
    other = {**MHASWAD, "sl": "963", "code": "618403", "name": "Mhaswad to Tembhurni section of NH-965G - 2L PS"}
    _ingest(engine, monkeypatch, [MHASWAD, other])
    M.link_and_publish(engine, log=lambda *_: None)
    with engine.connect() as conn:
        rows = {r.sl: r for r in conn.execute(select(M.mospi_rows))}
        recs = {r["id"]: r for r in registry.load_rows(conn)}
    assert rows[960].nh_fill is None and "different NH numbers" in rows[960].nh_note
    assert "nh_report" not in recs["morth:50066"]
