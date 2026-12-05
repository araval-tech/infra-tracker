"""Tender -> project linking (registry linker + generic hook) and the citizen tender files."""

import json
from datetime import date

from sqlalchemy import select

from infra_tracker import db, tender_export, tender_link
from infra_tracker.costs import calibrate_emd, calibration_org
from infra_tracker.tender_geo import Gazetteer, locate


def _registry(conn, rid, agency, name, nh, states, length):
    conn.execute(db.registry_projects.insert().values(
        id=rid, agency=agency, native_id=rid.split(":", 1)[1], public_id=rid.lower().replace(":", "-").replace("/", "-"),
        layer="t", name=name, nh=nh, states=db.dumps(states), length_km=length, version=1, present=True))


def _tender(conn, tid, source, org, title, *, portal, state=None, sector="road", kind="works", detail=None,
            status="live", closing="2026-12-01T11:00", published="2026-10-01T10:00", district=None, org_unit=None):
    conn.execute(db.tenders.insert().values(
        tender_id=tid, source=source, org=org, org_chain=org + "||Division", title=title, status=status,
        published_at=published, closing_at=closing, detail=db.dumps(detail) if detail is not None else None))
    conn.execute(db.tender_meta.insert().values(
        tender_id=tid, portal=portal, native_id=tid.split(":", 1)[-1], org_unit=org_unit or org,
        org_decision="include", sector=sector, kind=kind, mode="other", state=state, district=district,
        rules_version="t"))


NHAI = "National Highways Authority of India"


def _seed(engine):
    with engine.begin() as conn:
        _registry(conn, "nhai:N/05032/01001/TS", "NHAI", "Jagtial - Karimnagar", "563", ["Telangana"], 58.866)
        _registry(conn, "nhai:N/05032/01002/TS", "NHAI", "Karimnagar - Warangal", "563", ["Telangana"], 68.0)
        _registry(conn, "nhai:N/01/02/UP", "NHAI", "6L of Handia to Varanasi Section from Km 712.900 to Km 785.544",
                  "19", ["Uttar Pradesh"], 72.644)
        _registry(conn, "nhai:N/01/03/UP", "NHAI", "Varanasi to Aurangabad Section from Km 786.000 to Km 978.400",
                  "19", ["Uttar Pradesh"], 192.4)
        _registry(conn, "morth:59205", "MoRTH", "Gooty to Tadipathri section", "67", ["Andhra Pradesh"], 62.0)
        _tender(conn, "2026_NHAI_283507_1", "cppp", NHAI, "4-laning of Jagtial-Karimnagar section of NH-563 (Design "
                "Ch. 0.000 to 58.866) in Telangana on BOT (Toll) mode", portal="cppp", state="Telangana",
                detail={"tender_value": 21510000000, "emd": 215100000, "corrigenda": []})
        _tender(conn, "2026_NHAI_1_1", "cppp", NHAI, "Rectification of Handia - Varanasi section of NH-19 from km "
                "720.000 to km 760.000 in Uttar Pradesh", portal="cppp", state="Uttar Pradesh", kind="works")
        _tender(conn, "2026_NHAI_2_1", "cppp", NHAI, "Maintenance of NH-563 near Karimnagar", portal="cppp",
                state="Telangana", kind="om")
        _tender(conn, "eprocure:2026_MoRTH_9_1", "gepnic_eprocure", "Ministry of Road Transport and Highways",
                "Strengthening of Gooty - Tadipathri section of NH-67", portal="eprocure", state="Andhra Pradesh")
        _tender(conn, "rj:2026_CEPWD_1_1", "gepnic_rj", "PWD - CE AND AS", "Construction of ROB at Sodala, Jaipur",
                portal="rj", state="Rajasthan", sector="bridge", district="Jaipur",
                detail={"tender_value": None, "emd": 100000, "form_of_contract": "Percentage", "corrigenda":
                        [{"type": "Date", "title": "Corrigendum 1", "href": "/x"}]})
        for i in range(4):  # calibration: Rajasthan PWD publishes value + EMD on these (2%)
            _tender(conn, f"rj:2026_CEPWD_2{i}_1", "gepnic_rj", "PWD - CE AND AS", f"Special repairs to road {i}",
                    portal="rj", state="Rajasthan", detail={"tender_value": 5_000_000, "emd": 100_000,
                                                            "form_of_contract": "Percentage", "corrigenda": []})
        _tender(conn, "rj:2026_CEPWD_3_1", "gepnic_rj", "PWD - CE AND AS", "Construction of hostel building at Kota",
                portal="rj", state="Rajasthan", sector="non_transport", detail={"corrigenda": []})
        _tender(conn, "kl:2026_KMRL_1_1", "gepnic_kl", "Kochi Metro Rail Ltd", "Phase II viaduct from Kakkanad",
                portal="kl", state="Kerala", sector="metro")
        _tender(conn, "kl:2026_KMRL_2_1", "gepnic_kl", "Kochi Metro Rail Ltd", "Old closed tender", portal="kl",
                state="Kerala", sector="metro", status="not_listed", closing="2025-01-01T11:00")
        # the Jaipur ROB's deadline history: first published 01-Nov, extended twice to 01-Dec
        for no, due in ((0, "2026-11-01T11:00"), (1, "2026-11-15T11:00"), (2, "2026-12-01T11:00")):
            conn.execute(db.corrigenda.insert().values(
                id=f"rj:2026_CEPWD_1_1#Date#{no}", tender_id="rj:2026_CEPWD_1_1", corr_type="Date", corr_no=no,
                title=f"Corrigendum {no}" if no else "Original", published_at=f"2026-10-{10 + no}T10:00",
                critical_dates=db.dumps({"bid_submission_end_at": due})))


def test_registry_linker(engine):
    _seed(engine)
    res = tender_link.link_registry(engine)
    with engine.connect() as conn:
        rows = {(r.tender_id, r.project_id): r for r in conn.execute(select(db.tender_project_links))}
    acc = {k for k, r in rows.items() if r.status == "accepted"}
    assert ("2026_NHAI_283507_1", "nhai-n-05032-01001-ts") in acc  # both endpoints + NH + state + length
    assert ("2026_NHAI_1_1", "nhai-n-01-02-up") in acc  # NH-19 + chainage 720-760 inside 712.9-785.5
    assert ("2026_NHAI_1_1", "nhai-n-01-03-up") not in acc
    assert ("eprocure:2026_MoRTH_9_1", "morth-59205") in acc  # MoRTH tender -> MoRTH PMIS project
    # one shared endpoint on the same NH (Karimnagar): two sections tie, so neither is accepted
    assert not any(k[0] == "2026_NHAI_2_1" for k in acc)
    assert res["accepted"] == 3
    reasons = json.loads(rows[("2026_NHAI_283507_1", "nhai-n-05032-01001-ts")].reasons)
    assert any("NH-563" in x for x in reasons) and any("places" in x for x in reasons)


def test_generic_target_hook(engine):
    _seed(engine)
    t = tender_link.Target(project_id="metro-kochi-phase-2", orgs=[r"Kochi Metro"], terms=[r"phase[- ]?ii", r"kakkanad"],
                           sectors=["metro"])
    res = tender_link.link_tenders(engine, "metro", [t])
    assert res == {"accepted": 1, "review": 0}
    with engine.connect() as conn:
        links = tender_link.accepted_links(conn)
    assert links["kl:2026_KMRL_1_1"][0]["project_id"] == "metro-kochi-phase-2"
    # a second run replaces the linker's rows: without targets nothing stays linked
    assert tender_link.link_tenders(engine, "metro", []) == {"accepted": 0, "review": 0}
    try:
        tender_link.link_tenders(engine, "Bad Name!", [])
        raise AssertionError("bad linker name accepted")
    except ValueError:
        pass


def test_endpoints_and_nh_numbers():
    assert tender_link.endpoints("6L of Handia to Varanasi Section from Km 712.900 to Km 785.544") == ["Handia", "Varanasi"]
    assert tender_link.endpoints("Vadodara Mumbai Expressway (Jujuwa - Gandeva) (Phase-I Package-VIII)") == \
        ["Vadodara Mumbai", "Jujuwa", "Gandeva"]
    assert tender_link.nh_numbers("section of NH44 and NH 148N, NH-5 (New NH-16)") == {"44", "148N", "5", "16"}
    assert tender_link.registry_nh("754K") == {"754K"} and tender_link.registry_nh("TBD") == set()


def test_portal_aware_emd_calibration(engine):
    _seed(engine)
    cal = calibrate_emd(engine)
    org = calibration_org("gepnic_rj", "PWD - CE AND AS")
    assert org == "gepnic_rj|PWD - CE AND AS" and calibration_org("cppp", NHAI) == NHAI
    assert cal[(org, "*")]["n"] == 4 and abs(cal[(org, "*")]["ratio"] - 0.02) < 1e-9


def test_tender_files(engine, tmp_path):
    _seed(engine)
    tender_link.link_all(engine)
    files = tender_export.build(engine, today=date(2026, 11, 8))
    idx = files["tenders/index.json"]
    assert idx["contract_version"] == tender_export.contract_version()
    by_slug = {s["slug"]: s for s in idx["states"]}
    assert set(by_slug) == {"telangana", "uttar-pradesh", "andhra-pradesh", "rajasthan", "kerala"}
    rj = {r["id"]: r for r in files["tenders/rajasthan.json"]["rows"]}
    assert "rj-2026-cepwd-3-1" not in rj and by_slug["rajasthan"]["non_transport"] == 1  # the hostel is only counted
    rob = rj["rj-2026-cepwd-1-1"]
    assert (rob["sector"], rob["district"], rob["extensions"], rob["extensions_basis"], rob["days_slipped"]) == \
        ("bridge", "Jaipur", 2, "history", 30)
    assert rob["closing_original"] == "2026-11-01T11:00" and rob["closing_current"] == "2026-12-01T11:00"
    # no Tender Value: estimated from the EMD with Rajasthan PWD's own 2% ratio, flagged as an estimate
    assert (rob["est_cost_inr"], rob["est_cost_is_estimate"], rob["est_cost_basis"]) == (5_000_000, True, "emd_derived")
    assert rob["url"] == "https://eproc.rajasthan.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=page"
    tg = {r["id"]: r for r in files["tenders/telangana.json"]["rows"]}
    seed = tg["cppp-2026-nhai-283507-1"]
    assert seed["project"] == "nhai-n-05032-01001-ts" and seed["est_cost_is_estimate"] is False
    kl = files["tenders/kerala.json"]["rows"]
    assert [r["id"] for r in kl] == ["kl-2026-kmrl-1-1"]  # the tender closed long ago is not listed
    assert idx["most_extended"][0]["id"] == "rj-2026-cepwd-1-1"
    w = tender_export.write(files, tmp_path)
    assert tender_export.check(tmp_path) == []
    (tmp_path / "tenders" / "gone.json").write_text("{}")
    tender_export.write(files, tmp_path)
    assert not (tmp_path / "tenders" / "gone.json").exists() and w["sizes"]["tenders/index.json"] > 0


def test_head_office_pincode_is_not_the_location():
    g = Gazetteer()
    g.add_district("Kerala", "Kozhikode")
    r = locate(g, portal_state=None, title="User fee collection at Olavanna Fee Plaza, Kozhikode bypass",
               detail={"location": "NHAI HQ", "pincode": "110075"}, org_chain=NHAI)
    assert (r["state"], r["district"]) == ("Kerala", "Kozhikode")
    r = locate(g, portal_state=None, title="TOT of Hissar to Dabwali in Haryana and UP/Haryana Border",
               detail={"location": "NHAI HQ", "pincode": "110075"}, org_chain=NHAI)
    assert r["state"] == "Haryana"


def test_large_states_split_by_district(engine, tmp_path, monkeypatch):
    _seed(engine)
    monkeypatch.setattr(tender_export, "SPLIT_BYTES", 1500)  # Rajasthan (5 transport rows) now counts as large
    files = tender_export.build(engine, today=date(2026, 11, 8))
    rj = files["tenders/rajasthan.json"]
    assert rj["split"] is True and rj["rows"] == [] and rj["count"] == 5  # the hostel is not transport
    by_slug = {d["slug"]: d for d in rj["districts"]}
    assert set(by_slug) == {"jaipur", tender_export.UNKNOWN_DISTRICT}
    jp = files[by_slug["jaipur"]["file"]]
    assert by_slug["jaipur"]["file"] == "tenders/rajasthan/jaipur.json"
    assert (jp["district"], jp["state_slug"], jp["count"], [r["id"] for r in jp["rows"]]) == \
        ("Jaipur", "rajasthan", 1, ["rj-2026-cepwd-1-1"])
    assert files["tenders/kerala.json"]["split"] is False and len(files["tenders/kerala.json"]["rows"]) == 1
    idx_rj = next(s for s in files["tenders/index.json"]["states"] if s["slug"] == "rajasthan")
    assert idx_rj["split"] is True and {d["slug"] for d in idx_rj["districts"]} == set(by_slug)
    # every state: its districts' live counts add up to the state's live count (the state page says "N live tenders"
    # on top and once summed the districts' all-rows counts under it), and their row counts to its row count
    for st in files["tenders/index.json"]["states"]:
        assert sum(d["live"] for d in st["districts"]) == st["live"], st["slug"]
        assert sum(d["tenders"] for d in st["districts"]) == st["tenders"], st["slug"]
    tender_export.write(files, tmp_path)
    assert tender_export.check(tmp_path) == [] and (tmp_path / "tenders" / "rajasthan" / "jaipur.json").exists()
    # back under the threshold: the district files and their directory are removed
    monkeypatch.setattr(tender_export, "SPLIT_BYTES", 10_000_000)
    tender_export.write(tender_export.build(engine, today=date(2026, 11, 8)), tmp_path)
    assert not (tmp_path / "tenders" / "rajasthan").exists() and tender_export.check(tmp_path) == []


def test_canon_district_one_spelling_per_district():
    from infra_tracker.tender_geo import canon_district

    official = {"Uttar Pradesh": {"lucknow": "Lucknow"}, "Madhya Pradesh": {"rewa": "Rewa", "sagar": "Sagar"},
                "Himachal Pradesh": {"hamirpur": "Hamirpur"}, "Rajasthan": {"pratapgarh": "Pratapgarh"}}
    up = "Uttar Pradesh"
    # "District X" is X; known variants map to one name
    assert canon_district(up, "District Banda", official) == "Banda"
    assert canon_district(up, "Bulandshahar", official) == "Bulandshahr"
    assert canon_district(up, "Rai Bareli", official) == "Rae Bareli"
    assert canon_district(up, "Noida", official) == "Gautam Buddha Nagar"
    assert canon_district("Karnataka", "Mysore", official) == "Mysuru"
    # another state's district is not this state's: shown as "district not known"
    assert canon_district(up, "Rewa", official) is None and canon_district(up, "Sagar", official) is None
    assert canon_district("Madhya Pradesh", "Rewa", official) == "Rewa"
    # names two states really share stay; so does a name no list knows; nothing in, nothing out
    assert canon_district(up, "District Hamirpur", official) == "Hamirpur"
    assert canon_district(up, "Pratapgarh", official) == "Pratapgarh"
    assert canon_district(up, "Shamli", official) == "Shamli"
    assert canon_district(up, "Shamli") == "Shamli" and canon_district(up, None, official) is None


def test_export_merges_district_spellings(engine, monkeypatch):
    with engine.begin() as conn:
        _tender(conn, "up:2026_PWD_1_1", "gepnic_up", "PWD", "Repair of road in Bulandshahar", portal="up", state="Uttar Pradesh",
                district="Bulandshahar")
        _tender(conn, "up:2026_PWD_2_1", "gepnic_up", "PWD", "Repair of road in Bulandshahr", portal="up", state="Uttar Pradesh",
                district="Bulandshahr")
        _tender(conn, "up:2026_PWD_3_1", "gepnic_up", "PWD", "Prayagraj to Rewa road repair", portal="up", state="Uttar Pradesh",
                district="Rewa")
    monkeypatch.setattr(tender_export, "official_districts", lambda: {"Madhya Pradesh": {"rewa": "Rewa"}})
    files = tender_export.build(engine)
    up = next(s for s in files["tenders/index.json"]["states"] if s["slug"] == "uttar-pradesh")
    assert [(d["name"], d["tenders"]) for d in up["districts"]] == [("Bulandshahr", 2), (None, 1)]


# ---------------------------------------------------------------------------
# when the tenders were last read, and the portals being down (contract 2.29)
# ---------------------------------------------------------------------------

def _portal_status(conn, portal, status, last_ok, checked="2026-12-03T01:00:00+00:00"):
    conn.execute(db.portal_status.insert().values(portal=portal, name=portal, status=status, checked_at=checked,
                                                  last_ok_at=last_ok, reason=None))


OK_28 = "2026-11-28T01:03:00+00:00"  # 06:33 IST on 28-Nov


def _seed_outage(engine):
    _seed(engine)
    with engine.begin() as conn:  # a metro corporation's own website, read fine
        _tender(conn, "gmrc:ph2-c1", "gmrc", "Gujarat Metro Rail Corporation", "Viaduct of Phase 2", portal="gmrc",
                state="Gujarat", sector="metro")


def test_last_read_without_any_status_is_null_and_no_outage(engine, tmp_path):
    _seed(engine)
    files = tender_export.build(engine, today=date(2026, 12, 3))
    idx = files["tenders/index.json"]
    assert (idx["last_read"], idx["outage"]) == (None, None)
    assert all(s["outage"] is None for s in idx["states"]) and all(p["outage"] is None for p in idx["portals"])
    assert files["tenders/rajasthan.json"]["outage"] is None
    tender_export.write(files, tmp_path)
    assert tender_export.check(tmp_path) == []


def test_portals_down_for_most_tenders_is_an_outage(engine, tmp_path):
    _seed_outage(engine)
    with engine.begin() as conn:
        _portal_status(conn, "cppp", "maintenance", OK_28)
        _portal_status(conn, "rj", "maintenance", OK_28)
        _portal_status(conn, "eprocure", "unreachable", OK_28)  # a timeout, not the notice: down with the rest
        _portal_status(conn, "kl", "open", "2026-12-03T00:30:00+00:00")
        _portal_status(conn, "gmrc", "unreachable", "2026-12-02T04:00:00+00:00")  # never part of a portal outage
    files = tender_export.build(engine, today=date(2026, 12, 3))
    idx = files["tenders/index.json"]
    # 9 of the 11 open tenders come from portals that are down; most of those portals met the notice
    assert idx["last_read"] == "2026-11-28"
    assert idx["outage"] == {"reason": "maintenance", "read": "2026-11-28", "tenders": 9, "others": 2,
                             "others_read": "2026-12-02"}
    st = {s["slug"]: s for s in idx["states"]}
    assert st["rajasthan"]["outage"] == {"reason": "maintenance", "read": "2026-11-28", "tenders": 5, "others": 0,
                                         "others_read": None}
    assert st["andhra-pradesh"]["outage"]["reason"] == "unread"
    assert st["kerala"]["outage"] is None and st["kerala"]["last_read"] == "2026-12-03"
    assert st["gujarat"]["outage"] is None and st["gujarat"]["last_read"] is None  # metro corporation only
    # the state files carry the same as their index entry
    for slug in ("rajasthan", "kerala", "gujarat"):
        f = files[f"tenders/{slug}.json"]
        assert (f["last_read"], f["outage"]) == (st[slug]["last_read"], st[slug]["outage"])
    ports = {p["key"]: p for p in idx["portals"]}
    assert (ports["rj"]["outage"], ports["rj"]["last_read"]) == ("maintenance", "2026-11-28")
    assert (ports["eprocure"]["outage"], ports["kl"]["outage"], ports["gmrc"]["outage"]) == ("unread", None, None)
    assert ports["rj"]["last_ok_at"] == OK_28 and ports["mh"]["last_read"] is None
    tender_export.write(files, tmp_path)
    assert tender_export.check(tmp_path) == []


def test_one_portal_down_is_its_states_outage_only(engine):
    _seed_outage(engine)
    fresh = "2026-12-03T00:30:00+00:00"
    with engine.begin() as conn:
        _portal_status(conn, "rj", "maintenance", OK_28)
        _portal_status(conn, "up", "unreachable", "2026-12-02T00:30:00+00:00")  # failed once: not down
        for k in ("cppp", "eprocure", "kl"):
            _portal_status(conn, k, "open", fresh)
    files = tender_export.build(engine, today=date(2026, 12, 3))
    idx = files["tenders/index.json"]
    assert idx["outage"] is None  # 5 of 11 open tenders: not the whole site
    assert idx["last_read"] == "2026-11-28"  # 5 portal tenders read on 28-Nov, 5 on 03-Dec: the earlier day on a tie
    st = {s["slug"]: s for s in idx["states"]}
    assert st["rajasthan"]["outage"]["tenders"] == 5 and st["telangana"]["outage"] is None
    cfg = tender_export._portals()
    with engine.connect() as conn:
        status = {r.portal: r for r in conn.execute(select(db.portal_status))}
    assert tender_export.portals_out(cfg, status) == {"rj": "maintenance"}
    # not read for two days or more before its last check: down on its own, whatever the others do
    with engine.begin() as conn:
        conn.execute(db.portal_status.update().where(db.portal_status.c.portal == "up").values(last_ok_at=OK_28))
        status = {r.portal: r for r in conn.execute(select(db.portal_status))}
    assert tender_export.portals_out(cfg, status) == {"rj": "maintenance", "up": "unread"}
    # a portal that refused us (blocked) for two days or more is down too (05-Dec-2026: Rajasthan, Uttarakhand, Ladakh,
    # Arunachal were shown as read today); refused only on its last check, it is not; a disabled one never is
    with engine.begin() as conn:
        conn.execute(db.portal_status.update().where(db.portal_status.c.portal == "rj").values(status="blocked"))
        _portal_status(conn, "mh", "robots", None)
        status = {r.portal: r for r in conn.execute(select(db.portal_status))}
    assert tender_export.portals_out(cfg, status) == {"rj": "unread", "up": "unread"}
    with engine.begin() as conn:
        conn.execute(db.portal_status.update().where(db.portal_status.c.portal == "rj").values(
            last_ok_at=status["rj"].checked_at))
        status = {r.portal: r for r in conn.execute(select(db.portal_status))}
    assert tender_export.portals_out(cfg, status) == {"up": "unread"}
