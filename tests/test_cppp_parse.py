"""CPPP parsers against trimmed real pages fetched 2026-11-07."""

from conftest import fixture_text

from infra_tracker.sources import cppp_parse as cp


def test_org_list_has_nhai_with_count():
    orgs = cp.parse_org_list(fixture_text("cppp_org_list.html"))
    nhai = next(o for o in orgs if o["name"] == "National Highways Authority of India")
    assert nhai["count"] == 434
    assert "FrontEndTendersByOrganisation" in nhai["href"] and "sp=" in nhai["href"]


def test_listing_rows_and_seed_tenders():
    rows = cp.parse_tender_list(fixture_text("cppp_nhai_listing.html"))
    assert len(rows) == 5
    by_id = {r["tender_id"]: r for r in rows}
    civil = by_id["2026_NHAI_283507_1"]
    assert civil["published_at"] == "2026-07-09T17:15"
    assert civil["closing_at"] == "2026-11-26T11:00"
    assert civil["opening_at"] == "2026-11-27T11:00"
    assert civil["ref_no"] == "TGDIV/4/ 2026-Telangana Division/ 306103"
    assert civil["title"].startswith("4L of Jagtial Karimnagar Section of NH 563")
    assert "FrontEndViewTender" in civil["href"]
    ie = by_id["2025_NHAI_255546_1"]
    assert ie["published_at"] == "2025-11-14T16:20" and ie["closing_at"] == "2026-12-03T11:00"
    assert ie["ref_no"] == "TGDIV/37/2025-Telangana Division"
    assert all(r["tender_id"] and r["ref_no"] for r in rows)


def test_detail_civil_works_fields():
    d = cp.parse_tender_detail(fixture_text("cppp_detail_civil.html"))
    assert d["tender_id"] == "2026_NHAI_283507_1"
    assert d["tender_value"] == 19_791_100_000  # ₹1,979.11 crore
    assert d["emd"] == 197_900_000
    assert d["tender_fee"] == 200_000
    assert d["period_days"] == 910
    assert d["bid_validity_days"] == 120
    assert d["prebid_at"] == "2026-08-04T11:00"
    assert d["bid_submission_end_at"] == "2026-11-26T11:00"
    assert d["bid_opening_at"] == "2026-11-27T11:00"
    assert d["estimated_cost_basis"] == "tender_value"
    assert [(c["title"], c["type"]) for c in d["corrigenda"]] == [("Corrigendum III", "Date"),
                                                                  ("Technical Documents Part 4", "Other")]
    assert all("FrontEndTenderDetails" in c["href"] for c in d["corrigenda"])


def test_detail_ie_fields():
    d = cp.parse_tender_detail(fixture_text("cppp_detail_ie.html"))
    assert d["tender_id"] == "2025_NHAI_255546_1"
    assert d["bid_submission_end_at"] == "2026-12-03T11:00"
    assert d["published_at"] == "2025-11-14T16:20"
    assert {c["title"] for c in d["corrigenda"]} == {"Corrigendum 12", "Revised RFP"}
    assert d["estimated_cost"] is None or d["estimated_cost"] > 0


def test_corrigendum_history_date_type():
    h = cp.parse_corrigendum_history(fixture_text("cppp_corr_history_ie.html"))
    assert h["tender_id"] == "2025_NHAI_255546_1"
    assert h["corr_type"] == "Date"
    by_no = {e["corr_no"]: e for e in h["entries"]}
    assert sorted(by_no) == list(range(0, 13))
    assert by_no[0]["critical_dates"]["bid_submission_end_at"] == "2025-12-18T11:00"  # original
    assert by_no[1]["published_at"] == "2025-12-16T15:49"
    assert by_no[1]["critical_dates"]["bid_submission_end_at"] == "2026-01-15T11:00"
    assert by_no[12]["description"] == "DUE DATE EXTEND"
    assert by_no[12]["doc_name"] == "Corrigendum-XII.pdf"
    assert by_no[12]["critical_dates"]["bid_submission_end_at"] == "2026-12-03T11:00"


def test_corrigendum_history_other_type():
    h = cp.parse_corrigendum_history(fixture_text("cppp_corr_history_other.html"))
    assert h["corr_type"] == "Other"
    assert h["entries"] and all(e["published_at"] for e in h["entries"])
    assert any("Technical Documents" in e["title"] or "Revised RFP" in e["title"] for e in h["entries"])


def test_stale_session_detection():
    assert cp.is_stale_session(fixture_text("cppp_stale.html"))
    assert not cp.is_stale_session(fixture_text("cppp_detail_civil.html"))


def test_money_parsing():
    assert cp.parse_money("19,79,11,00,000") == 19_791_100_000
    assert cp.parse_money("NA") is None
    assert cp.parse_money("") is None


def test_listing_tender_id_is_the_last_bracket_even_when_the_ref_contains_an_id_like_run():
    """Kerala refs embed id-like runs ("PWD/RB/TR/2086/2025_5_1_1/1"); the Tender ID is the last [...] group."""
    html = """<table id="table"><tr><td>1</td><td>08-Nov-2026 05:12 PM</td><td>16-Nov-2026 11:00 AM</td>
    <td>17-Nov-2026 11:30 AM</td><td><a href="/nicgep/app?x=1">[Urgent reconstruction of culverts]</a>
    [PWD/RB/TR/2086/2025_5_1_1/1][2026_PWD_886977_1]</td><td>PWD||Chief Engineer (Roads and Bridges)</td></tr>
    <tr><td>2</td><td>08-Nov-2026 05:12 PM</td><td>16-Nov-2026 11:00 AM</td><td>17-Nov-2026 11:30 AM</td>
    <td><a href="/nicgep/app?x=2">[Supply of LED TV]</a> [PWD/BLDG/EST/18002/2026_7_1_1][2026_PWD_886997_1]</td>
    <td>PWD||Chief Engineer (Buildings)</td></tr></table>"""
    rows = cp.parse_tender_list(html)
    assert [(r["tender_id"], r["ref_no"]) for r in rows] == [
        ("2026_PWD_886977_1", "PWD/RB/TR/2086/2025_5_1_1/1"), ("2026_PWD_886997_1", "PWD/BLDG/EST/18002/2026_7_1_1")]
