"""tenders/d/<id>.json (contract 2.22): curated fields only, nothing that changes with the day, no contact details or
private names."""
import json
from types import SimpleNamespace as NS

from infra_tracker import tender_detail as td
from infra_tracker.names import MARKER


def test_parse_docs_nit_and_work_item():
    nit = "S.No Document Name Description Document Size (in KB) 1 Tendernotice_1.pdf eTenderNotice 414.45 2 Tendernotice_2.pdf EPC Agreement 4074.84"
    work = "S.No Document Type Document Name Description Document Size (in KB) 1 BOQ BOQ_23496.xls BOQ 276.50 2 Tender Documents TD.rar TENDER DOCUMENTS 3125.37"
    assert td.parse_docs(nit) == [{"name": "Tendernotice_1.pdf", "desc": "eTenderNotice", "kb": 414.4},
                                  {"name": "Tendernotice_2.pdf", "desc": "EPC Agreement", "kb": 4074.8}]
    got = td.parse_docs(work, typed=True)
    assert [d["name"] for d in got] == ["BOQ_23496.xls", "TD.rar"]
    assert got[1]["desc"] == "TENDER DOCUMENTS" and got[1]["kb"] == 3125.4
    assert td.parse_docs("") == [] and td.parse_docs(None) == []


def test_text_drops_contacts_and_na():
    assert td._text("NA") is None and td._text("Not Applicable") is None
    assert td._text("Executive Engineer, PWD Kannur 670694 Phone 04902318720") is None
    assert td._text("Contact ee.pwd@example.gov.in for queries") is None
    assert td._text("Call 9876543210") is None
    assert td._text("Ahmedabad Metro Rail Project Phase-2") == "Ahmedabad Metro Rail Project Phase-2"  # "Ph" is not a phone


def test_text_withholds_private_names_keeps_places():
    # a person named without a possession word, in a work's description
    assert td._text("Construction of CC Road from Rajesh Patel to Jetpura", pieces=True) == \
        f"Construction of CC Road from {MARKER} to Jetpura"
    # possession phrases go through title_mask
    assert MARKER in td._text("CC road from the house of Ram Kumar to the main road", pieces=True)
    # places and offices named after people stay
    assert td._text("O/o EE (E), PWD, Lok Nayak Setu, ITO, New Delhi") == "O/o EE (E), PWD, Lok Nayak Setu, ITO, New Delhi"
    assert td._text("Hari Nagar, near DDU Hospital", pieces=True) == "Hari Nagar, near DDU Hospital"
    assert td._text("O/o the DE (H) C and M Pollachi") == "O/o the DE (H) C and M Pollachi"
    # only a name: nothing left to show
    assert td._text("Ramesh Kumar Singh", pieces=True) is None


def _corr(no, published, **dates):
    return NS(corr_type="Date", corr_no=no, published_at=published, critical_dates=json.dumps(dates))


def test_moves_by_corrigendum():
    corrs = [_corr(0, "2026-07-09T17:15", bid_submission_end_at="2026-09-25T11:00", bid_opening_at="2026-09-26T11:30",
                   doc_download_end_at="2026-09-25T11:00"),
             _corr(1, "2026-09-19T15:45", bid_submission_end_at="2026-10-23T11:00", bid_opening_at="2026-10-24T11:30",
                   doc_download_end_at="2026-10-23T11:00"),
             NS(corr_type="Other", corr_no=2, published_at="2026-10-01T10:00", critical_dates=None)]
    assert td._moves(corrs) == [{"no": 1, "on": "2026-09-19T15:45", "bids_to": ["2026-09-25T11:00", "2026-10-23T11:00"],
                                 "open": ["2026-09-26T11:30", "2026-10-24T11:30"]}]


def _row(**k):
    base = {"id": "rj-2026-pwd-1-1", "tender_id": "2026_PWD_1_1", "ref": "PWD/1", "portal": "rj", "url": "https://x.example/app",
            "title": "Widening of NH-48", "org": "PWD", "sector": "road", "kind": "works", "state": "Rajasthan",
            "district": "Jaipur", "closing_original": "2026-12-01T15:00", "project": None}
    return {**base, **k}


def test_build_one_curated_and_stable():
    detail = {"tender_value": 12_00_00_000, "emd": 2_40_000, "emd_percentage": "2.0%", "tender_fee": 5000,
              "bid_submission_end_at": "2026-12-01T15:00", "published_at": "2026-11-01T10:00", "period_days": 365,
              "covers": 2, "form_of_contract": "Percentage", "location": "Jaipur", "pincode": "302001",
              "inviting_authority_address": "Office of the EE, PWD Division Jaipur",
              "raw_fields": {"Name": "Ramesh Kumar", "EMD Payable To": "EE PWD", "EMD Exemption Allowed": "Yes",
                             "NIT Document": "S.No Document Name Description Document Size (in KB) 1 NIT.pdf NIT 120.5"},
              "corrigenda": [{"sno": 1, "title": "Corrigendum 1", "type": "Date"}]}
    t = NS(source="gepnic_rj", org_chain="PWD||Division Jaipur", title="Widening of NH-48")
    out = td.build_one(t, None, detail, _row(), [])
    text = json.dumps(out, ensure_ascii=False)
    for banned in ("Ramesh", "Payable", "raw_fields", "today", "generated_at", "snapshot_date", '"status"'):
        assert banned not in text
    assert out["money"] == {"value": 120000000, "value_basis": "tender_value", "emd": 240000, "emd_pct": "2.0%",
                            "emd_exempt": True, "fee": 5000}
    assert out["where"]["office_pin"] == "302001" and out["dates"]["bids_to"] == "2026-12-01T15:00"
    assert out["docs"] == [{"name": "NIT.pdf", "desc": "NIT", "kb": 120.5}] and out["docs_public"] is False
    assert out["org_chain"] == ["PWD", "Division Jaipur"] and out["work"] is None
    assert td.check({"tenders/d/x.json": out}) == []


def test_build_one_metro_public_documents():
    detail = {"documents": [{"name": "20261120 NIT", "bytes": 377589, "url": "https://www.gujaratmetrorail.com/wp-content/uploads/2026/11/NIT.pdf"},
                            {"name": "no link", "url": "http://insecure.example/x.pdf"}],
              "source_page": "https://www.gujaratmetrorail.com/tenders/", "sale_from": "2026-11-20", "sale_to": "2026-12-11",
              "bid_submission_end_at": "2026-12-11T15:00", "approx_cost_inr": 5200000, "emd": 100000,
              "work_description": "Design consultancy | Ahmedabad Metro Rail Project Phase – 2 | Tender No. X"}
    t = NS(source="gmrc", org_chain=None, title="Design consultancy")
    out = td.build_one(t, None, detail, _row(portal="gmrc", id="gmrc-x"), [])
    assert out["source"] == "metro" and out["docs_public"] is True
    assert out["docs"] == [{"name": "20261120 NIT", "url": "https://www.gujaratmetrorail.com/wp-content/uploads/2026/11/NIT.pdf", "kb": 368.7}]
    assert out["dates"]["docs_from"] == "2026-11-20" and out["money"]["value_basis"] == "approx_cost"
    assert out["page"] == "https://www.gujaratmetrorail.com/tenders/" and out["work"] is None
