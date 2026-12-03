"""Road milestone evidence (road_milestones.py, mode "road") on synthetic records, events, tenders and facts."""

from datetime import date

from infra_tracker import milestones
from infra_tracker import road_milestones as rm

TODAY = date(2026, 11, 26)
SNAP = "2026-11-24"
LS_URL = "https://sansad.in/getFile/annex/188/AU1872.pdf"


def _rec(**kw) -> dict:
    base = {"id": "NHAI:N/1", "public_id": "nhai-n-1", "agency": "NHAI", "layer": "adv_upc_wise_alignments_wfs_layers",
            "name": "4-laning of A - B section of NH-1", "scheme": "Bharatmala Pariyojna Phase - I", "attrs": {},
            "status_raw": None, "loa_date": None, "appointed_date": None, "physical_pct": None, "contractor": None,
            "scheduled_completion_date": None, "source_updated_at": None}
    return {**base, **kw}


def _event(etype, d, **kw) -> dict:
    base = {"type": etype, "date": d, "date_kind": "actual", "scope": "whole", "section": None, "curated": False,
            "confidence": 0.9, "source": "pib", "source_url": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=9",
            "quote": "…", "quote_verified": True, "extra": {},
            "sources": [{"source": "pib", "label": "PIB", "url": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=9",
                         "quote": "…", "quote_verified": True}]}
    return {**base, **kw}


def _steps(block: dict) -> dict:
    return {s["key"]: s for s in block["steps"]}


def _block(r, status, events=None, history=None, extra=None) -> dict:
    return rm.nh_block(r, status, events, history, snapshot=SNAP, today=TODAY, extra=extra)


def test_under_construction_record_fills_award_works_progress_and_says_not_open():
    r = _rec(status_raw="Under Construction (AD issued)", loa_date="2022-01-31", appointed_date="2022-05-25",
             physical_pct=62.41, scheduled_completion_date="2025-08-25")
    b = _block(r, "under_construction")
    s = _steps(b)
    assert s["announced"]["state"] == "done" and s["announced"]["note"] == "Bharatmala Pariyojna Phase - I"
    assert s["awarded"]["date"] == "2022-01-31" and s["works"]["date"] == "2022-05-25"
    assert s["awarded"]["source"] == "nhai_dl" and s["awarded"]["tier"] == "official" and s["awarded"]["url"]
    assert s["progress"]["state"] == "partial" and s["progress"]["figure"] == 62.41 and s["progress"]["date"] == SNAP
    # a step that has not happened says only what matters: the due date (already passed), no "as of" tail
    assert s["opened"]["state"] == "not_yet" and s["opened"]["note"] == "was due 25-Aug-2025"
    assert s["completion_certificate"]["state"] == "not_yet" and s["completion_certificate"]["note"] is None
    assert b["badge"] == {"key": "progress", "kind": "now"}
    # the award implies the tender and the approvals before it; nothing says anything about land or clearances
    for k in ("dpr", "sanction", "tenders"):
        assert s[k]["state"] == "done" and s[k]["basis"] == "implied" and s[k]["date"] is None
    assert s["land"]["state"] == "unknown" and s["clearances"]["state"] == "unknown"
    assert b["reached"] == "progress" and b["next"] == "progress"
    assert milestones.check(b) == []


def test_balance_for_award_is_sanctioned_not_awarded_and_takes_its_construction_tender():
    r = _rec(status_raw="Balance for Award")
    hist = [{"entry": "tender", "id": "t1", "tender_id": "2026_NHAI_1", "title": "4 laning of A to B", "work": "widening",
             "published": "2026-08-13", "closing_current": "2026-12-15T11:00", "est_cost_cr": 713.11,
             "est_cost_is_estimate": False, "url": "https://etenders.gov.in/x", "outcome": {"key": "open"}},
            {"entry": "tender", "id": "t2", "title": "Routine maintenance of A to B", "work": "maintenance",
             "published": "2026-05-01", "outcome": {"key": "closed"}},
            {"entry": "award", "id": "a1", "title": "Bridge at km 3", "work": "structure", "published": None}]
    b = _block(r, "approved_not_awarded", history=hist)
    s = _steps(b)
    assert s["sanction"]["state"] == "done" and "Balance for Award" in s["sanction"]["note"]
    assert s["sanction"]["date"] is None  # the snapshot date is not the sanction's date
    assert s["awarded"]["state"] == "not_yet" and s["awarded"]["basis"] == "source"
    assert s["tenders"]["state"] == "done" and s["tenders"]["tier"] == "derived" and s["tenders"]["count"] == 1
    assert [x["tender_id"] for x in s["tenders"]["items"]] == ["2026_NHAI_1"]
    assert "713.11" in s["tenders"]["figure_text"] and "bids due 15-Dec-2026" in s["tenders"]["note"]
    assert s["works"]["state"] == "unknown" and s["land"]["state"] == "unknown"
    assert b["reached"] == "tenders" and b["next"] == "awarded"
    assert milestones.check(b) == []


def test_tenders_after_the_award_are_another_work_unless_the_contract_was_terminated():
    late = {"entry": "tender", "id": "t9", "title": "Widening of A to B", "work": "widening", "published": "2026-09-02",
            "outcome": {"key": "closed"}}
    r = _rec(loa_date="2021-09-16", appointed_date="2022-08-08", physical_pct=53.56, status_raw="Terminated")
    assert _steps(_block(r, "under_construction", history=[late]))["tenders"]["basis"] == "implied"
    s = _steps(_block(r, "terminated", history=[late],
                      events=[_event("retender", "2026-09-02", source="tender", confidence=0.85)]))
    assert s["tenders"]["basis"] == "source" and "re-tendered" in s["tenders"]["note"]
    assert s["awarded"]["date"] == "2021-09-16" and "terminated" in s["awarded"]["note"]
    assert s["progress"]["state"] == "partial" and "terminated" in s["progress"]["note"]
    # a lowest-bid report dated after the award of a record that is still running is dropped
    l1 = _event("bid_l1", "2026-03-11", source="exchange_filing")
    s = _steps(_block(r, "under_construction", events=[l1]))
    assert s["tenders"]["basis"] == "implied" and s["awarded"]["state"] == "done"


def test_events_need_story_confidence_and_keep_their_tier():
    r = _rec()
    weak = _event("sanction", "2020-01-20", confidence=0.6)
    assert _steps(_block(r, "not_published", events=[weak]))["sanction"]["state"] == "unknown"
    strong = _event("sanction", "2020-01-20", source="datagov", confidence=0.85)
    curated = _event("opened", "2025-06-01", curated=True, confidence=0.95, source="curated",
                     sources=[{"source": "curated", "label": "The Hindu", "url": "https://example.org/a", "quote": "q"}])
    section = _event("inauguration", "2024-02-01", scope="section", section="A–C stretch")
    s = _steps(_block(r, "not_published", events=[strong, curated, section]))
    assert s["sanction"]["date"] == "2020-01-20" and s["sanction"]["tier"] == "official"
    assert s["opened"]["state"] == "done" and s["opened"]["tier"] == "curated" and s["opened"]["source_label"] == "The Hindu"
    # a section opening alone is a part opening
    s = _steps(_block(r, "not_published", events=[section]))
    assert s["opened"]["state"] == "partial" and "A–C stretch" in s["opened"]["note"]
    # a foundation stone is not a step (it would imply an award)
    s = _steps(_block(_rec(scheme=None), "not_published", events=[_event("foundation_stone", "2023-01-01")]))
    assert all(x["state"] == "unknown" for x in s.values())


def test_completed_and_pcc_statuses():
    done = _rec(status_raw="CC Issued & O&M by Construction Agency", loa_date="2015-08-13", appointed_date="2015-09-14")
    s = _steps(_block(done, "completed"))
    assert s["completion_certificate"]["state"] == "done" and s["progress"]["state"] == "done"
    assert s["opened"]["state"] == "done" and s["opened"]["basis"] == "implied"
    pcc = _rec(status_raw="PCC Issued, CC Pending", loa_date="2018-01-01", appointed_date="2018-06-01", physical_pct=97.0)
    b = _block(pcc, "open_to_traffic")
    s = _steps(b)
    assert s["opened"]["state"] == "done" and "PCC Issued" in s["opened"]["note"]
    assert s["completion_certificate"]["state"] == "not_yet" and s["progress"]["figure"] == 97.0
    assert b["reached"] == "opened"


def test_contractor_named_without_a_company_word_is_not_shown():
    r = _rec(agency="MoRTH", scheme="NH(O)", contractor="A B Reddy", source_updated_at="2018-03-14")
    s = _steps(_block(r, "not_published"))
    assert s["awarded"]["state"] == "done" and s["awarded"]["figure_text"] is None
    assert "contractor named" in s["awarded"]["note"] and s["works"]["state"] == "unknown"
    r["contractor"] = "M/s Krishna Constructions"
    assert _steps(_block(r, "not_published"))["awarded"]["figure_text"] == "M/s Krishna Constructions"


def test_nhidcl_register_is_the_source_when_it_supplies_the_status():
    r = _rec(agency="NHIDCL", status_source={"source": "nhidcl_status", "url": "https://nhidcl.com/r.pdf",
                                             "as_on": "2026-09-30"},
             attrs={"sanction_date": "2023-03-31", "tpc_cr": 1264.9}, loa_date="2023-08-01", status_raw="Ongoing",
             appointed_date="2023-11-01", physical_pct=40.0)
    s = _steps(_block(r, "under_construction"))
    assert s["sanction"]["date"] == "2023-03-31" and s["sanction"]["figure"] == 1264.9
    assert s["sanction"]["url"] == "https://nhidcl.com/r.pdf" and s["progress"]["date"] == "2026-09-30"


def test_land_only_from_aggregate_hectare_columns():
    header = ["Sl.No.", "Project Name", "Total area required for Project (in Ha)", "Possession handed over (in Ha)",
              "Physical Progress (%)"]
    row = {"header": header, "row": "| 4 | 4-laning of A - B section | 321.92 | 318.97 | 83.78 |", "fields": {},
           "doc_date": "2026-07-30"}
    (e,) = rm.annexure_row_evidence(row, LS_URL)
    assert e["step"] == "land" and e["state"] == "partial" and e["figure"] == 99.1
    assert e["figure_text"] == "318.97 of 321.92 ha" and e["url"] == LS_URL and e["tier"] == "official"
    s = _steps(_block(_rec(), "not_published", extra=[e]))
    assert s["land"]["state"] == "partial" and s["sanction"]["basis"] == "implied"
    full = {**row, "row": "| 1 | X | 296.4 | 296.4 | 100 |"}
    assert rm.annexure_row_evidence(full, LS_URL)[0]["state"] == "done"
    # gazette-stage sub-columns (3A / 3D / 3G) and tables whose cells do not line up with the header never count
    assert rm.land_from_row(header + ["3A", "3D"], ["4", "x", "321.92", "318.97", "83.78", "1", "2"]) is None
    assert rm.land_from_row(header, ["4", "x", "321.92", "318.97", "83.78", "extra"]) is None
    assert rm.land_from_row(["Project", "Land Acquisition Status"], ["x", "100%"]) is None
    assert rm.annexure_row_evidence(row, None) == []


def test_annexure_status_wording_dpr_and_bidding():
    base = {"header": ["Sr", "Project", "Status"], "row": "| 1 | A to B | x |", "doc_date": "2025-12-18"}
    (e,) = rm.annexure_row_evidence({**base, "fields": {"status_text": "DPR is in progress"}}, LS_URL)
    assert (e["step"], e["state"]) == ("dpr", "partial")
    (e,) = rm.annexure_row_evidence({**base, "fields": {"status_text": "Under bidding process"}}, LS_URL)
    assert (e["step"], e["state"]) == ("tenders", "done")
    # DPR under way is a gate: what depends on it has not happened
    s = _steps(_block(_rec(scheme=None), "not_published",
                      extra=rm.annexure_row_evidence({**base, "fields": {"status_text": "DPR stage"}}, LS_URL)))
    assert s["dpr"]["state"] == "partial" and s["sanction"]["state"] == "not_yet" and s["sanction"]["basis"] == "implied"


def test_corridor_rollup_counts_packages_and_implies_nothing():
    uc = _block(_rec(loa_date="2022-01-31", appointed_date="2022-05-25", physical_pct=60.0,
                     status_raw="Under Construction (AD issued)"), "under_construction")
    done = _block(_rec(loa_date="2016-01-01", appointed_date="2016-06-01", status_raw="CC Issued"), "completed")
    bal = _block(_rec(status_raw="Balance for Award"), "approved_not_awarded")
    b = rm.rollup_block([uc, done, done, bal], [], snapshot=SNAP, today=TODAY)
    s = _steps(b)
    assert s["awarded"]["state"] == "partial" and s["awarded"]["figure_text"] == "3 of 4 packages"
    assert s["awarded"]["figure"] == 3 and s["awarded"]["count"] == 4 and s["awarded"]["url"]
    assert s["sanction"]["state"] == "done" and s["sanction"]["figure_text"] == "all 4 packages"
    assert s["progress"]["figure_text"] == "2 of 4 packages" and "1 under way" in s["progress"]["note"]
    assert s["opened"]["figure_text"] == "2 of 4 packages"
    # no package knows its land position: the roll-up stays unknown (never "not yet" from the sanction gate)
    assert s["land"]["state"] == "unknown" and s["land"]["basis"] == "none"
    assert all(x["basis"] != "implied" for x in b["steps"])
    assert milestones.check(b) == []
    # all packages done = done; a corridor-level sanction keeps its date; an opening counts only when all are done
    ev = [_event("sanction", "2019-03-08"), _event("inauguration", "2023-02-12")]
    part = _steps(rm.rollup_block([uc, done], ev, snapshot=SNAP, today=TODAY, all_done=False))
    assert part["sanction"]["date"] == "2019-03-08" and part["opened"]["state"] == "partial"
    full = _steps(rm.rollup_block([done, done], ev, snapshot=SNAP, today=TODAY, all_done=True))
    assert full["opened"]["state"] == "done" and full["opened"]["date"] == "2023-02-12"
    assert full["completion_certificate"]["figure_text"] == "all 2 packages"
    # a corridor-level award names one package of it: never a corridor step
    aw = _steps(rm.rollup_block([bal, bal], [_event("award", "2024-01-01")], snapshot=SNAP, today=TODAY))
    assert aw["awarded"]["state"] == "not_yet"


def _fact(value, tier="agency", **kw) -> dict:
    return {"value": value, "tier": tier, "source": "sh_agency" if tier != "pib" else "pib", "as_of": kw.pop("as_of", None),
            "url": "https://example.gov.in/works", "quote": kw.pop("quote", "| row |"), "quote_verified": True, **kw}


def _state(status, facts, **kw) -> dict:
    return {"id": "x:1", "public_id": "x-1", "agency": "HSRDC", "status_key": status, "contractor": kw.pop("contractor", None),
            "loa_date": None, "attrs": {"facts": facts, **kw}}


def _state_block(r) -> dict:
    return rm.state_block(r, lambda s: {"sh_agency": "agency website", "pib": "PIB"}.get(s, s or ""), today=TODAY)


def test_state_row_facts_and_lender_dates_never_make_award_or_works():
    r = _state("under_construction", {
        "approved_fact": _fact("2021-03-02"), "work_fact": _fact("2022-02-12"),
        "progress_fact": _fact({"pct": 96.0}, as_of="2025-05-21"),
        "status_fact": _fact({"pct": 96.0}, field="progress")})
    b = _state_block(r)
    s = _steps(b)
    assert s["sanction"]["date"] == "2021-03-02" and s["works"]["date"] == "2022-02-12"
    assert s["progress"]["state"] == "partial" and s["progress"]["figure"] == 96.0
    assert s["awarded"]["basis"] == "implied" and s["opened"]["state"] == "unknown"
    assert milestones.check(b) == []
    lender = _state("under_construction", {
        "approved_fact": _fact("2019-03-29", tier="lender"), "award_fact": _fact("2019-10-11", tier="lender"),
        "work_fact": _fact("2019-12-02", tier="lender"), "actual_fact": _fact("2025-10-08", tier="lender"),
        "status_fact": _fact("active", tier="lender", field="lender_status")})
    s = _steps(_state_block(lender))
    assert s["sanction"]["state"] == "done" and "lender" in s["sanction"]["note"]
    for k in ("awarded", "works", "progress", "opened"):
        assert s[k]["state"] == "unknown"


def test_state_stage_row_keeps_a_dpr_or_land_stage_out_of_works():
    q = "| 5 | South Bazar Flyover | Land Acquisition | 64% |"
    r = _state("under_construction", {"approved_fact": _fact("2016-09-27"),
                                      "progress_fact": _fact({"pct": 64.0}, as_of="2026-11-26", quote=q),
                                      "status_fact": _fact({"pct": 64.0}, field="progress", quote=q)})
    s = _steps(_state_block(r))
    assert s["land"]["state"] == "partial" and "Land Acquisition" in s["land"]["note"] and s["land"]["figure"] is None
    assert s["works"]["state"] == "unknown" and s["progress"]["state"] == "unknown"
    assert rm.stage_row("| 6 | Kanhangad Flyover | DPR | 22% |") == ("dpr", 22.0)
    assert rm.stage_row("| 1 | a | b | c | d |") is None


def test_state_expressway_open_with_award_and_withheld_or_unverified_facts():
    r = _state("open_to_traffic", {"award_fact": _fact("2021-12-16"), "opened_fact": _fact("2026-04-29", tier="pib"),
                                   "status_fact": _fact("2026-04-29", tier="pib"),
                                   "contractor_fact": {**_fact("X Infra Ltd"), "quote_verified": False}},
               contractor="X Infra Ltd")
    s = _steps(_state_block(r))
    assert s["awarded"]["date"] == "2021-12-16" and s["awarded"]["figure_text"] == "X Infra Ltd"
    assert s["opened"]["date"] == "2026-04-29" and s["opened"]["source_label"] == "PIB"
    assert s["works"]["state"] == "done" and s["completion_certificate"]["state"] == "unknown"
    news = _state("completed", {"opened_fact": _fact("2020-01-01", tier="news")})
    assert _steps(_state_block(news))["opened"]["state"] == "unknown"


def test_coverage_counts_states_per_step():
    blocks = [_block(_rec(loa_date="2022-01-31", status_raw="x"), "under_construction"),
              _block(_rec(scheme=None), "not_published")]
    c = rm.coverage(blocks)
    assert c["projects"] == 2 and c["steps"]["awarded"] == {"done": 1, "partial": 0, "not_yet": 0, "unknown": 1}
    assert c["steps"]["land"]["unknown"] == 2 and c["reached"]["none"] == 1


def test_an_official_completion_also_marks_the_road_open():
    """A firm "completed" of the whole work from a Parliament answer (here a curated entry citing Lok Sabha) marks the
    Opened step done with the date and who said so, as NHAI's completed / PCOD list does; news, a section or a
    weak link do not."""
    r = _rec(agency="MoRTH", public_id="morth-1", scheme=None)
    ls = _event("completion", "2024-09-30", curated=True, confidence=0.95, source="curated", source_url=LS_URL,
                sources=[{"source": "curated", "label": "Lok Sabha Unstarred Q.2388 (MoRTH), 13-Mar-2025",
                          "url": LS_URL, "quote": "| 9 | Repalle to Eeppurpalem | 62.13 | 30.09.2024 | Completed |"}])
    s = _steps(_block(r, "not_published", events=[ls]))
    assert s["progress"]["state"] == "done" and s["progress"]["date"] == "2024-09-30"
    assert s["opened"]["state"] == "done" and s["opened"]["date"] == "2024-09-30"
    assert s["opened"]["note"] == "reported completed (Parliament answer)" and s["opened"]["tier"] == "curated"
    # a Parliament table row read by the rules at story confidence (data.gov.in) does the same
    dg = _event("completion", "2023-04-30", source="datagov", confidence=0.85,
                sources=[{"source": "datagov", "label": "data.gov.in", "url": "https://api.data.gov.in/x"}])
    s = _steps(_block(r, "not_published", events=[dg]))
    assert s["opened"]["state"] == "done" and s["opened"]["note"] == "reported completed (Parliament answer)"
    # not: news, a section, a weak link, a reported (undated) completion
    news = _event("completion", "2024-01-01", source="news", confidence=0.9,
                  sources=[{"source": "news", "label": "A paper", "url": "https://example.org/n"}])
    section = _event("completion", "2024-01-01", scope="section", section="km 0-10", source="sansad", confidence=0.9)
    weak = _event("completion", "2024-01-01", source="sansad", confidence=0.7)
    reported = _event("completion", "2024-01-01", date_kind="reported", source="sansad", confidence=0.9)
    for e in (news, section, weak, reported):
        assert _steps(_block(r, "not_published", events=[e]))["opened"]["state"] != "done", e


def test_opening_shown_reads_stored_rows_and_grouped_events():
    today = date(2026, 12, 3)
    row = {"event_type": "completion", "event_date": "2023-06", "date_kind": "actual", "scope": "whole",
           "source": "curated", "source_url": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=1", "curated": 1,
           "confidence": 0.95}
    assert rm.opening_shown(row, today) and rm.completion_by(row) == "pib"
    assert rm.completion_by({**row, "source_url": "https://indianinfrastructure.com/x"}) == "curated"
    assert rm.opening_shown({**row, "event_type": "inauguration", "source": "news", "curated": 0, "confidence": 0.9}, today)
    assert not rm.opening_shown({**row, "event_date": "2027-01-01"}, today)  # not yet
    assert not rm.opening_shown({**row, "source": "sansad", "curated": 0, "confidence": 0.7}, today)  # weak link
    assert not rm.opening_shown({**row, "event_type": "award"}, today)
