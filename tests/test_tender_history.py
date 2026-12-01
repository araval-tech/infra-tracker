"""One road section, many tenders over time (2026-11-25, NH-47 Ahmedabad–Godhra report): the same-stretch rule in
tender_link (every record of a stretch gets the tender; none hides it), the kind of work (tender_class.work_type) and
the project tender history the citizen export writes (tender_history)."""

from datetime import date

from sqlalchemy import select

from infra_tracker import db, tender_class, tender_link

NHAI = "National Highways Authority of India"


def _registry(conn, rid, name, nh, states, length, **kw):
    conn.execute(db.registry_projects.insert().values(
        id=rid, agency="NHAI", native_id=rid.split(":", 1)[1], public_id=rid.lower().replace(":", "-").replace("/", "-"),
        layer="t", name=name, nh=nh, states=db.dumps(states), length_km=length, version=1, present=True, **kw))


def _tender(conn, tid, title, *, state="Gujarat", status="live", published="2026-10-01T10:00",
            closing="2026-12-01T11:00", kind="works", detail=None):
    conn.execute(db.tenders.insert().values(
        tender_id=tid, source="cppp", org=NHAI, org_chain=NHAI + "||PIU Ahmedabad", title=title, status=status,
        published_at=published, closing_at=closing, detail=db.dumps(detail) if detail is not None else None))
    conn.execute(db.tender_meta.insert().values(
        tender_id=tid, portal="cppp", native_id=tid, org_unit=NHAI, org_decision="include", sector="road", kind=kind,
        mode="other", state=state, rules_version="t"))


GODHRA = {  # the four NHAI Data Lake records of the Ahmedabad–Godhra section (names as published)
    "nhai:N/04006/03001/GJ": ("4L of Ahmedabad-Godhra from km. 04.200 to km. 122.420 of NH-59", "59", 117.6),
    "nhai:N/04006/03002/GJ": ("Repair and Maintenance of Ahmedabad-Godhra section from Km. 04.200 to Km. 122.420 with "
                              "overlay work at several locations of NH-47", "47", 45.0),
    "nhai:N/04006/03005/GJ": ("Annual Maintenance and Incident Management of Ahmedabad - Godhra Section from Km. 4.200 "
                              "to Km.122.420 on NH-47 in the State of Gujarat", "47", 117.6),
    "nhai:N/04006/03006/GJ": ("Repair work at risk and cost on Ahmedabad – Godhra section of NH-47 from Km.04.200 to "
                              "122.420 in the state of Gujarat on item-rate contract", "NH-47", 118.22),
}
PIDS = {rid.lower().replace(":", "-").replace("/", "-") for rid in GODHRA}


def _seed(engine):
    with engine.begin() as conn:
        for rid, (name, nh, length) in GODHRA.items():
            _registry(conn, rid, name, nh, ["Gujarat"], length)
        # the next section (and the registry's own "NH-47 (Old NH-59)", which tells that old NH-59 is NH-47 here)
        _registry(conn, "nhai:N/04006/04001/GJ", "4L of Godhra to Gujarat/M.P. Border Section from Km. 129.000 to "
                  "Km. 215.900 of NH-47 (Old NH-59)", "47", ["Gujarat"], 87.1)
        # two NH-16 packages whose km ranges overlap a chainage number of a NH-67 tender
        _registry(conn, "nhai:N/02004/28002/AP", "Nellore bypass (from Km. 161.034 to 178.200)", "16",
                  ["Andhra Pradesh"], 17.0)
        _registry(conn, "nhai:N/02004/29002/AP", "4L of Tada - Nellore from Km. 52.800 to 163.600 (110.52 km.)", "16",
                  ["Andhra Pradesh"], 110.5)
        _tender(conn, "2026_NHAI_1_1", "Strengthening and Upgradation of existing Four Lane Ahmedabad-Godhra Highway "
                "from Km 60+000 to 105+000 (Length-45 Km) section of NH-47 in the state of Gujarat on EPC Mode",
                status="not_listed", published="2025-12-19T10:00", closing="2026-02-02T15:00")
        _tender(conn, "2026_NHAI_2_1", "SITC, O and M of CCMS for Street Lighting on Four lane Ahmedabad Dholera "
                "Expressway NE-08 (km 0.000 to km 109.019) on EPC and Four lane Ahmedabad to Godhra section of NH 47 on "
                "DBFOT in the state of Gujarat under PIU Ahmedabad on 5 Year Contract Basis",
                published="2026-09-08T17:00", closing="2026-11-25T16:00", kind="om")
        _tender(conn, "2026_NHAI_3_1", "Annual Maintenance and Incident Management of Ahmedabad - Godhra Section from "
                "km 04.200 to km 122.420 on NH-47 in the State of Gujarat", published="2026-11-20T10:00", kind="om")
        _tender(conn, "2026_NHAI_4_1", "CS for IE services for Development of 4 lane Badvel to Nellore Highway from "
                "Badvel Gopavaram Village on NH NH-67 (Ch.630.960) to Guruvindapudi Village on NH-16 (Ch.739.094) in "
                "Andhra Pradesh on Build-Operate-Transfer (Toll) mode", state="Andhra Pradesh", kind="consultancy")


def _accepted(engine):
    with engine.connect() as conn:
        return {(r.tender_id, r.project_id) for r in conn.execute(select(db.tender_project_links).where(
            db.tender_project_links.c.status == "accepted"))}


def test_same_stretch_tender_goes_on_every_record_of_the_section(engine):
    _seed(engine)
    res = tender_link.link_registry(engine)
    acc = _accepted(engine)
    for tid in ("2026_NHAI_1_1", "2026_NHAI_2_1", "2026_NHAI_3_1"):
        # the original 4-laning (old NH-59), the overlay, the annual maintenance and the risk-and-cost repair: all four
        assert {p for t, p in acc if t == tid} >= PIDS, tid
        # never the next section (km 129-215.9), which only shares the NH and Godhra
        assert (tid, "nhai-n-04006-04001-gj") not in acc
    # a newer tender for the same stretch does not take an older one's place
    assert ("2026_NHAI_1_1", "nhai-n-04006-03002-gj") in acc and ("2026_NHAI_3_1", "nhai-n-04006-03002-gj") in acc
    # a NH-67 tender that also names NH-16 is not put on NH-16 packages whose km range overlaps one of its numbers
    assert not any(t == "2026_NHAI_4_1" for t, _ in acc)
    assert res["accepted"] == len([k for k in acc if k[0] != "2026_NHAI_4_1"])


def test_tie_without_same_stretch_stays_in_review(engine):
    """Two sections that share one end place on the same NH still tie: neither is accepted (the old rule)."""
    with engine.begin() as conn:
        _registry(conn, "nhai:N/05032/01001/TS", "Jagtial - Karimnagar", "563", ["Telangana"], 58.866)
        _registry(conn, "nhai:N/05032/01002/TS", "Karimnagar - Warangal", "563", ["Telangana"], 68.0)
        _tender(conn, "2026_NHAI_9_1", "Maintenance of NH-563 near Karimnagar", state="Telangana", kind="om")
    tender_link.link_registry(engine)
    assert not _accepted(engine)


def test_stretch_ranges_are_read_strictly():
    sr = tender_link.stretch_ranges
    assert sr("Ahmedabad-Godhra Highway from Km 60+000 to 105+000 (Length-45 Km) section of NH-47") == [(60.0, 105.0, "47")]
    assert sr("Lucknow Ayodhya section of NH-27 (Old NH-28) from Km 15.400 to Km 68.900") == [(15.4, 68.9, "27")]
    # the range belongs to the expressway written right before it, not to the NH named after it
    assert sr("Ahmedabad Dholera Expressway NE-08 (km 0.000 to km 109.019) on EPC and Ahmedabad to Godhra section of "
              "NH 47") == [(0.0, 109.019, "NE8")]
    assert sr("Toll Plaza at Km 392.921 for the Dindigul-Samayanallur section of NH-44 (Old NH-7)") == []
    assert sr("TL 7.5 km upto Panchala EC of TL 18.5 Km Panchla to Bagnan on NH-16") == []
    assert sr("Overlay with SMA (Des. ch 372.500 to ch 391.962) sectn of DVE NH-148N") == []
    assert tender_link.old_numbers("NH-27 (Old NH-28)") == {"28"} and tender_link.old_numbers("NH-27 (New NH-30)") == {"27"}


def test_work_type():
    w = tender_class.work_type
    assert w("Strengthening and Upgradation of existing Four Lane Ahmedabad-Godhra Highway from Km 60+000 to 105+000 "
             "(Length-45 Km) section of NH-47 in the state of Gujarat on EPC Mode") == "upgrade"
    assert w("Repair and Maintenance of Ahmedabad-Godhra section from Km. 04.200 to Km. 122.420 with overlay work at "
             "several locations of NH-47") == "repair"
    assert w("Annual Maintenance and Incident Management of Ahmedabad - Godhra Section from Km. 4.200 to Km.122.420") \
        == "maintenance"
    assert w("Construction of Vehicular Underpass (VUP) at Km 26+100 near Village Khalal") == "structure"
    assert w("White topping of Existing Internal road of Taloda Prakasha Vadali Bamkheda on NH753BE") == "concrete"
    assert w("Construction of PQC rigid pavement from Km 10 to Km 20 of NH-52") == "concrete"
    assert w("Upgradation of Chitrod-Rapar-Balasar section of NH-927C to two-lane with paved shoulders") == "widening"
    assert w("Six Laning of Gandhidham (Kandla) Mundra Port from km 0/000 to km 71/400") == "widening"
    assert w("Permanent Rectification of 2 Nos. Blackspots in Madurai - Tuticorin Section of NH-38") == "safety"
    assert w("Engagement of user fee collection agency for Pithai Fee Plaza in the state of Gujarat") == "tolling"
    assert w("CS for AE for Supervision of Balance work of 6L of Kagal Satara section of NH 48") == "consultancy"
    # a road-side concrete drain is not concrete paving
    assert w("SR such as providing and laying of Paver block from Km 267.700 to Km 267.900 and construction of Road "
             "side concrete drain") != "concrete"


def _award_row(conn, i, project, list_kind, month, *, nh="NH-47", loa=None, start=None, cost=None, contractor=None,
               km=(None, None), entity=None):
    from infra_tracker.sources import award_store
    award_store.award_metadata.create_all(conn)
    conn.execute(award_store.award_rows.insert().values(
        id=f"r{i}", doc_id=f"d{month}", doc_sha="x", url=f"https://nhai.gov.in/{list_kind}-{month}.pdf",
        list_kind=list_kind, report_month=month, sr_no=i, project=project, nh=nh, loa_date=loa, appointed_date=start,
        cost_cr=cost, contractor=contractor, states=db.dumps(["Gujarat"]), km_from=km[0], km_to=km[1],
        entity_id=entity, entity_kind="project" if entity else None,
        link_status="accepted" if entity else "unlinked", first_seen_at="t", updated_at="t"))


def test_history_keeps_every_tender_and_the_stretch_contracts(engine):
    from infra_tracker import enrich_export, tender_history

    _seed(engine)
    with engine.begin() as conn:
        # NHAI MIS: the same contract in three monthly lists (the earliest wording drops "Strengthening and")
        t = "Upgradation of existing Four Lane Ahmedabad-Godhra Highway from Km 60+000 to 105+000 (Length-45 Km) " \
            "section of NH-47 in the state of Gujarat on EPC Mode"
        _award_row(conn, 1, t, "balance_for_award", "2026-01", km=(60, 105))
        _award_row(conn, 2, "Strengthening and " + t, "awarded_not_started", "2026-03", loa="2026-03-20",
                   contractor="Atlas Construction Pvt. Ltd. - NKC (JV)", km=(60, 105))
        _award_row(conn, 3, "Strengthening and " + t, "under_implementation", "2026-10", loa="2026-03-20",
                   start="2026-05-11", cost=210.42, contractor="Atlas Construction Pvt. Ltd. - NKC (JV)", km=(60, 105))
        # the risk-and-cost repair, linked to its own record by the award linker
        _award_row(conn, 4, GODHRA["nhai:N/04006/03006/GJ"][0], "awarded_in_fy", "2024-12", loa="2024-11-11",
                   cost=1.11, contractor="Hitesh B Shah", km=(4.2, 122.42), entity="nhai-n-04006-03006-gj")
    tender_link.link_registry(engine)
    today = date(2026, 11, 25)
    with engine.connect() as conn:
        links, rows = enrich_export.tender_index(conn, today)
        contracts = tender_history.contracts_by_project(conn)
        groups = tender_history.award_contracts(conn)
    assert len(groups) == 2  # three list rows of one contract + the repair
    for pid in PIDS:
        hist = tender_history.project_history(enrich_export.tenders_for(pid, links, rows), contracts.get(pid), None,
                                              today)
        dates = [e["date"] for e in hist]
        assert dates == sorted(dates), "oldest first"
        by_title = {e["title"][:40]: e for e in hist}
        # the 2025 tender (closed long ago: not in the state files) is still on the page, with its award
        up = next(e for e in hist if e.get("tender_id") == "2026_NHAI_1_1")
        assert up["entry"] == "tender" and up["work"] == "upgrade" and up["km"] == [60.0, 105.0]
        assert up["outcome"] == {"key": "awarded", "date": "2026-03-20",
                                 "contractor": "Atlas Construction Pvt. Ltd. - NKC (JV)", "amount_cr": 210.42}
        assert up["award"]["start"] == "2026-05-11" and up["award"]["source_url"].endswith("under_implementation-2026-10.pdf")
        # the strengthening contract is shown once (as the tender's award), not again as its own row
        assert sum(1 for e in hist if "Upgradation of existing Four Lane" in e["title"]) == 1
        # older maintenance-class contracts and tenders stay beside the newer ones
        rep = [e for e in hist if e["entry"] == "award" and e["work"] == "repair"]
        assert len(rep) == 1 and rep[0]["outcome"]["contractor"] == "[name withheld]" and rep[0]["date"] == "2024-11-11"
        amc = next(e for e in hist if e.get("tender_id") == "2026_NHAI_3_1")
        assert amc["work"] == "maintenance" and amc["outcome"]["key"] == "open"
        cc = next(e for e in hist if e.get("tender_id") == "2026_NHAI_2_1")
        assert cc["work"] == "safety" and cc["outcome"] == {"key": "open", "date": "2026-11-25"}  # bids due today
        assert len(by_title) == len(hist)


def test_history_retender_and_curated_award():
    from infra_tracker import tender_history

    today = date(2026, 11, 25)

    def row(i, title, published, closing, status="closed"):
        return {"id": f"cppp-{i}", "tender_id": str(i), "title": title, "published": published,
                "closing_current": closing, "status": status, "portal": "cppp", "url": "https://etenders.gov.in/x"}

    t = "Balance work for Construction of 8-lane access controlled Expressway from km 154.600 to km 190.000 (Pkg-VIII)"
    tenders = [row(1, t, "2026-03-01", "2026-04-01"), row(2, t + " (2nd Call)", "2026-07-01", "2026-08-01"),
               row(3, "CS for AE for " + t, "2026-10-10", "2026-12-30", "live")]
    curated = [{"id": "curated-1", "type": "bid_l1", "date": "2026-11-17", "claim": "L1 declared",
                "contractor": "Ashoka Buildcon", "amount_cr": 1465.0, "source_url": "https://deshgujarat.com/x",
                "publisher": "DeshGujarat"}]
    hist = tender_history.project_history(tenders, [], curated, today)
    by_id = {e["id"]: e for e in hist}
    assert by_id["cppp-1"]["outcome"] == {"key": "retendered", "date": "2026-07-01"}
    # the lowest bid goes on the works re-tender, never on the consultancy (AE) tender
    assert by_id["cppp-2"]["outcome"]["key"] == "l1" and by_id["cppp-2"]["award"]["lowest_bid"] is True
    assert by_id["cppp-3"]["outcome"] == {"key": "open", "date": "2026-12-30"} and by_id["cppp-3"]["award"] is None
    assert [e["id"] for e in hist] == ["cppp-1", "cppp-2", "cppp-3"]


def test_state_live_counts_add_up_to_the_headline(engine, tmp_path):
    """/tenders/ once labelled each state's rows (live + closed in the last 60 days) "live": the states' live counts
    must add up to the national live count (app/scripts/prepare-extra.mjs checkTenderCounts throws otherwise)."""
    from infra_tracker import tender_export

    _seed(engine)
    with engine.begin() as conn:
        _tender(conn, "2026_NHAI_5_1", "Maintenance of NH-47 near Godhra", status="not_listed", closing="2026-11-01T11:00")
        _tender(conn, "2026_NHAI_6_1", "Maintenance of a road", state=None)
    files = tender_export.build(engine, today=date(2026, 11, 25))
    idx = files["tenders/index.json"]
    assert sum(s["live"] for s in idx["states"]) == idx["totals"]["live"]
    assert sum(s["tenders"] for s in idx["states"]) == idx["totals"]["tenders"]
    gj = next(s for s in idx["states"] if s["name"] == "Gujarat")
    assert gj["tenders"] > gj["live"]  # a closed tender is a row, not a live tender
