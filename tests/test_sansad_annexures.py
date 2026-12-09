"""Annexure tables of Parliament answers (sansad_annexures.py) and the Rajya Sabha crawl helpers
(enrich_sources.crawl_rajya_sabha): header classification, cell dates, row -> package, events with the row as the
quote. Offline: the registry fixture of test_corridors (Delhi-Vadodara and Vadodara-Mumbai Expressway packages)."""

import json

from sqlalchemy import select

from infra_tracker import corridors as C
from infra_tracker import db, enrich_sources as S, enrich_store as es
from infra_tracker import sansad_annexures as A

from test_corridors import load_fixture

BODY = """GOVERNMENT OF INDIA
MINISTRY OF ROAD TRANSPORT AND HIGHWAYS
RAJYA SABHA UNSTARRED QUESTION NO. 999
STATUS OF VADODARA-MUMBAI EXPRESSWAY
(a) to (c) The details are at Annexure.
ANNEXURE
| Sr. No. | Name of Project | Length (km) | Total Project Cost (Rs. in Cr.) | Scheduled Completion Date | Revised date of completion | Physical Progress (%) | Status |
| 1 | Vadodara Mumbai Expressway (Kim to Ankleshwar) (Phase IA - Pkg V) | 24.57 | 2,500.50 | 30.06.2024 | Sept 2026 | 96.5 | Under construction |
| 2 | Vadodara Mumbai Expressway (Gandeva to Ena) (Phase IB - Pkg VII) | 27.5 | 3180 | 15.01.2024 | PCC issued w.e.f. 25.08.2025 | 100 | Completed |
| 3 | Two laning of Foo to Bar section of NH-999 | 10 | 100 | 01.01.2025 | 01.06.2025 | 50 | In progress |
| 4 | Vadodara Mumbai Expressway (Manubar to Sanpa) (Phase IA - Pkg III) | 99 | 2000 | 01.01.2024 | 01.06.2026 | 80 | Under construction |
| State | Blackspots | Rectified |
| Gujarat | 386 | 168 |
"""
KIM, ENA = "nhai-n-01001-10001-gj", "nhai-n-01001-11003-gj"


def test_cell_dates_keep_what_is_printed():
    assert A.cell_dates("30.09.2026") == ["2026-09-30"] and A.cell_dates("30-04-2027") == ["2027-04-30"]
    assert A.cell_dates("February, 2026") == ["2026-02"] and A.cell_dates("Sept 2026") == ["2026-09"]  # no day invented
    assert A.cell_dates("12.11.2024/ 31.12.2026") == ["2024-11-12", "2026-12-31"]
    assert A.cell_dates("31st March 2027") == ["2027-03-31"] and A.cell_dates("15-Oct-2019") == ["2019-10-15"]
    assert A.cell_dates("As scheduled") == [] and A.cell_dates("-") == [] and A.cell_dates("98.5") == []


def test_header_classification():
    k = A.classify_header(["S. No.", "NH No.", "Project Name", "Total Project Cost (Rs Crores)", "Length (km)",
                           "Date of Sanction/ Award", "Appointed date", "Original contractual date of completion",
                           "Physical progress in %", "Revised/Target date of completion"])
    assert k == ["sno", "nh", "name", "cost", "length", "sanction_date", "start", "sched", "progress", "revised"]
    assert A.classify_header(["Sl. No", "Project", "Original Scheduled date of completion",
                              "Revised Scheduled date of completion"]) == ["sno", "name", "sched", "revised"]
    assert A.classify_header(["Sr. No", "Project Stretch", "Length (km)", "Progress (%)",
                              "Scheduled Revised date of completion"]) == ["sno", "name", "length", "progress",
                                                                             "sched_revised"]
    assert A.classify_header(["State / UT", "Completed Length (km)", "Under Construction (km)"]) is None  # no project
    assert A.classify_header(["1", "Kim to Ankleshwar", "24.57"]) is None  # a data row


def test_status_words():
    assert A.status_of("Completed and under O&M") == "completed" and A.status_of("Work Completed. Open to Traffic") == "completed"
    assert A.status_of("Likely to be completed by March 2027") is None  # not a completion
    assert A.status_of("Under Construction") == "under_construction" and A.status_of("Terminated") == "terminated"
    assert A.status_of("Bids invited") == "not_started" and A.status_of("") is None


def test_rows_to_events(engine):
    load_fixture(engine)
    C.rebuild(engine, log=lambda *_: None)
    A.ensure_tables(engine)
    doc = {"id": "d1", "url": "https://bucketapi.rajyasabha.digital/x.pdf", "published_at": "2026-03-12",
           "title": "Rajya Sabha session 270 Unstarred Q.999: STATUS OF VADODARA-MUMBAI EXPRESSWAY", "body": BODY,
           "meta": {"house": "Rajya Sabha"}}
    with engine.connect() as conn:
        rows, events, costs = A.build(conn, [doc])
    assert len(rows) == 4  # the blackspot table has no project column: not an annexure of packages
    by = {r["row_no"]: r for r in rows}
    assert by[1]["entity_id"] == KIM and by[2]["entity_id"] == ENA
    assert by[3]["entity_id"] is None and by[3]["why_not"]  # stored (the answer's list), never published
    assert by[4]["entity_id"] is None and "length" in by[4]["why_not"]  # 99 km is not the 31 km package
    ev = {(e["entity_id"], e["event_type"], e["date_kind"]): e for e in events}
    rev = ev[(KIM, "completion", "planned")]
    data = json.loads(rev["data"])
    assert rev["event_date"] == "2026-09" and data["which"] == "revised_completion"
    assert data["scheduled"] == "2024-06-30" and data["delta_days"] == 822 and data["progress_pct"] == 96.5
    assert rev["quote"].startswith("| 1 | Vadodara Mumbai Expressway (Kim to Ankleshwar)") and rev["quote_verified"]
    assert rev["source"] == "sansad" and rev["publisher"] == "Rajya Sabha answer" and rev["extractor"] == A.EXTRACTOR
    assert (KIM, "status_under_construction", "reported") in ev
    done = ev[(ENA, "completion", "actual")]
    assert done["event_date"] == "2025-08-25"  # "PCC issued w.e.f. 25.08.2025" is a dated completion, not a target
    assert (ENA, "completion", "planned") not in ev and (ENA, "status_under_construction", "reported") not in ev
    c = {x["entity_id"]: x for x in costs}
    assert c[KIM]["amount_inr"] == 25_005_000_000 and c[KIM]["cost_kind"] == "sanctioned"
    assert c[KIM]["basis"] == "total_project_cost"
    s = A.summary_of(rows, events)
    assert s["entities_with_revised_target"] == 1 and s["rows_linked"] == 2


def test_run_replaces_its_own_rows_only(engine):
    load_fixture(engine)
    C.rebuild(engine, log=lambda *_: None)
    with engine.begin() as conn:
        conn.execute(db.documents.insert().values(
            id="d1", source="sansad", kind="parliament_question", url="https://bucketapi.rajyasabha.digital/x.pdf",
            title="Rajya Sabha session 270 Unstarred Q.999: STATUS OF VADODARA-MUMBAI EXPRESSWAY",
            published_at="2026-03-12", body=BODY, meta=db.dumps({"house": "Rajya Sabha"}), content_hash="h",
            first_seen_at="x", last_seen_at="x"))
    st = A.run(engine, log=lambda *_: None)
    again = A.run(engine, log=lambda *_: None)
    assert st["published_events"] == again["published_events"] == 3 and st["entities_with_revised_target"] == 1
    with engine.connect() as conn:
        n = conn.execute(select(A.annexure_rows)).all()
        ex = {r.extractor for r in conn.execute(select(es.enrich_events.c.extractor))}
    assert len(n) == 4 and ex == {A.EXTRACTOR}


def test_rajya_sabha_candidates_and_key():
    r = {"ses_no": 267, "qtype": "UNSTARRED ", "qno": 3618, "ans_date": "02.04.2025", "adate": "2025-04-02",
         "qtitle": "HIGHWAY PROJECTS IN PUNJAB", "min_name": "ROAD TRANSPORT AND HIGHWAYS", "files": "https://x/y.pdf",
         "name": "A MEMBER"}
    assert S.keep_rs(r) and S.rs_key(r) == "RS267-U3618-02.04.2025"
    assert not S.keep_rs({**r, "qtitle": "ROAD ACCIDENTS ON NATIONAL HIGHWAYS"})  # safety questions are not projects
    assert not S.keep_rs({**r, "min_name": "RAILWAYS"}) and not S.keep_rs({**r, "files": None})


def test_annexure_does_not_link_row_on_different_highway():
    name = "Rehabilitation of Maharajganj to Thuthibari section"
    entity = A.M.Entity("tracked", "project", name, {"Uttar Pradesh"}, nh={"730S"})
    entity.patterns = [(A.M.phrase_re(name), 0.9, "name")]
    entity.need = [{"maharajganj", "thuthibari"}]
    gazetteer = A.M.Gazetteer([entity])
    row = {"name": name, "nh": "752G"}
    assert A._resolve(gazetteer, row, "", set()) == (None, "row highway conflicts with tracked")
    row["nh"] = "730S"
    assert A._resolve(gazetteer, row, "", set())[0].entity == "tracked"


def test_a_termination_notice_is_not_a_termination():
    from infra_tracker.sansad_annexures import status_of
    # Lok Sabha AU2062, 30-Jul-2026: Package IX terminated; Package X only served a notice (lenders' substitution)
    assert status_of("Contract terminated on account of poor performance of Contractor. Bids invited for completion "
                     "of balance work and likely date of completion is 30.06.2028.") == "terminated"
    assert status_of("Intention to Terminate notice issued to Concessionaire on account of poor performance. Lenders "
                     "have exercised their right of substitution of Concessionaire.") == "under_construction"
    assert status_of("Termination notice issued") == "under_construction"
    assert status_of("Terminated") == "terminated"
