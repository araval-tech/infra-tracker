"""State & city roads (layers state_highway / city_road): parsers, guards, status / cost rules, tender linking rules,
geometry helpers, registry versioning and the data-only export. Synthetic fixtures only (no network)."""

import json
from datetime import date

import pytest

from infra_tracker import db
from infra_tracker.sources import sh_common as hc
from infra_tracker.sources import sh_geo as sg
from infra_tracker.sources import sh_parse as sp
from infra_tracker.sources import sh_registry as sr
from infra_tracker.sources import sh_tenders as st


# ---------------------------------------------------------------------------
# guards and helpers
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text,nums", [
    ("Junction Improvement Work on SH-52 (Ch. 60/00)", ["52"]),
    ("SH1) Construction of Car shed SH2) Renovation of hall", []),  # numbered sub-headings
    ("R/R Damages on road km 0/0 (SH- 6.00 mtr slab culvert)", []),
    ("C/o link Road (SH 2nd Step for C/o Abutment", []),
    ("State High way No. 4 from Jetty and SH No. 5 from Camp", ["4", "5"]),
    ("Ajgain-Malihabad-Itaunja Road (SH-115) in Lucknow", ["115"]),
    ("SH-5A and SH 12", ["5A", "12"]),
    ("MSH-6 Pune", []),
    ("राज्य मार्ग संख्या 12 पर", ["12"]),
])
def test_sh_numbers(text, nums):
    assert hc.sh_numbers(text) == nums


@pytest.mark.parametrize("url,title,land", [
    ("https://pwd.nagaland.gov.in/", None, False),
    ("https://x.gov.in/a", "Andaman and Nicobar Islands roads", False),
    ("https://x.gov.in/docs/land_acquisition.pdf", None, True),
    ("https://x.gov.in/LandAcquisition", None, True),
    ("https://x.gov.in/a.pdf", "LAQ", True),
    ("https://x.gov.in/a.pdf", "Resettlement Plan for SH-82", True),
    ("https://x.gov.in/a", "Rehabilitation and upgradation of SH-4", False),
])
def test_land_material_guard(url, title, land):
    assert hc.is_land_material(url, title) is land


def test_land_columns_and_personal_fields_are_dropped():
    assert hc.is_land_column("land for CA / LA (in Ha)") and hc.is_land_column("Compensation Paid")
    assert not hc.is_land_column("Total Length of Road (in km)")
    rec = {"id": "P1", "project_name": "X", "teamleaderupi": "123", "teammemfullname": ["A, B"], "status": "Active"}
    assert hc.scrub_record(rec, ("id", "project_name", "teamleaderupi", "status")) == {"id": "P1", "project_name": "X",
                                                                                        "status": "Active"}


@pytest.mark.parametrize("s,iso", [("21-03-2012", "2012-03-21"), ("12.02.2022", "2022-02-12"), ("29-Mar-2019", "2019-03-29"),
                                   ("15 Nov 2018", "2018-11-15"), ("Jan-02", "2002-01"), ("Sep 2025", "2025-09"),
                                   ("31-02-2020", None), ("--", None), ("soon", None)])
def test_parse_day(s, iso):
    assert sp.parse_day(s) == iso


def test_contractor_firm_kept_individual_withheld():
    assert sp.clean_contractor("M/S RNS Infrastructure Ltd., Naveen Complex, 14 M.G.Road, Bangalore-56") == "M/S RNS Infrastructure Ltd."
    assert sp.clean_contractor("KNR Construction Ltd., Hyderabad").startswith("KNR Construction Ltd.")
    assert sp.clean_contractor("K.VenkataRaju, Vijayawada") is None and sp.contractor_withheld("K.VenkataRaju, Vijayawada")
    assert sp.clean_contractor("M/s Ganga Construction, ph 9876543210") == "M/s Ganga Construction"


# ---------------------------------------------------------------------------
# parsers
# ---------------------------------------------------------------------------

KSHIP_HTML = """<table>
<tr><td>Package No</td><td>Description of Road</td><td>Name of Contractor</td><td>Length in kms</td><td>Contractor Period (in months)</td>
<td>Contract Amount (Rs.in Cr.)</td><td>Expenditure INR in Crores (Upto December 2024)</td><td>Starting Date as per Contract</td>
<td>Completion Date as per Contract</td><td>Actual Date of Completion</td><td>Status</td></tr>
<tr><td colspan="11">KSHIP-II World Bank - EPC contracts</td></tr>
<tr><td>WEP-1</td><td>Upgradation of road from Hoskote to Chintamani</td><td>M/s Lanco Infratech Ltd.,</td><td>52.44</td><td>30</td>
<td>98.22</td><td>116.67</td><td>13-08-2011</td><td>12-02-2014</td><td>30-05-2015</td><td>Completed</td></tr>
<tr><td>WEP-2A</td><td>Upgradation of road from Haveri to Hangal of SH-1</td><td>K.VenkataRaju, Vijayawada</td><td>31.78</td><td>21</td>
<td>92.53</td><td>40.00</td><td>02-03-2013</td><td>01-12-2014</td><td></td><td>In progress</td></tr>
</table>
<table>
<tr><td>Contract No.</td><td>Name of work</td><td>Approx Length (km)</td><td>Contract Period (months)</td><td>Contract amount in Rs. Crore</td><td>Status</td></tr>
<tr><td>AEP3</td><td>Road from Gubbi to Mandya</td><td>108.62</td><td>33</td><td>196.90</td><td>Terminated on 24.07.2014</td></tr>
<tr><td>WEP1</td><td>Upgradation of the Road from Hoskote to Chintamani</td><td>52.40</td><td>30</td><td>98.22</td><td>Completed 30-05-2015</td></tr>
</table>
<table>
<tr><td>Sl. No.</td><td>Package. No.</td><td>Name of the Link</td><td>Total No. of Sy.No.</td><td>Compensation Paid</td></tr>
<tr><td>1</td><td>WAP 1</td><td>Malavalli - Maddur</td><td>115</td><td>Completed 07-02-2013</td></tr>
</table>"""


def test_kship_tables_merge_terminate_and_skip_land_table():
    rows = {r["key"]: r for r in sp.kship_tables(KSHIP_HTML)}
    assert set(rows) == {"wep-1", "wep-2a", "aep-3"}  # the land table's WAP 1 is never read
    w = rows["wep-1"]
    assert (w["contract_cr"], w["expenditure_cr"], w["start"], w["scheduled"], w["actual"]) == (98.22, 116.67, "2011-08-13",
                                                                                                 "2014-02-12", "2015-05-30")
    assert w["expenditure_as_of"] == "2024-12" and w["contractor"] == "M/s Lanco Infratech Ltd." and len(w["quotes"]) == 1
    assert rows["wep-2a"]["contractor"] is None and rows["wep-2a"]["contractor_withheld"] and rows["wep-2a"]["sh_numbers"] == ["1"]
    assert rows["aep-3"]["terminated"] == "2014-07-24" and sp.kship_status(rows["aep-3"]["status"]) == "terminated"


def test_hsrdc_rows_drop_land_columns_and_non_road_works():
    head = ["Sr. No.", "Name of Circle/ Division", "Name of Constituency", "Name of Work", "Total Length of Road (in km)",
            "Administrative Approval (Amount in Crore)", "Agreement Amount", "Head / Date of Administrative Approval",
            "Date of Start", "Date of completion", "Remarks"]
    rows = [head,
            ["1.", "SE HSRDC Gurugram", "Ganaur", "Construction of 2 lane relief road from Ghogripur to Delhi Border", "46.792",
             "200.00", "210.09", "under Head 5054 No.9/16/2021 dated 02.03.2021", "12.02.2022", "31.10.2025", "Overall 96% work completed."],
            ["2", "SE HSRDC", "Hisar", "Work of medical education and research", "--", "663.86", "", "Deposit", "", "", ""]]
    pipe_head = ["Sr. No.", "Name of Circle/Division", "Name of Constituency", "Name of Work", "Type of road (NH/ SH/ MDR/ ODR)",
                 "Total Length of Road (in km)", "Administrative Approval (Amount in Lacs)", "Date of A/A", "land for CA / LA (in Ha)", "Remarks"]
    pipe = [pipe_head, ["7", "SE HSRDC Gurugram", "Jhajjar", "Strengthening of Jhajjar Farrukhnagar road", "SH", "21.30", "5544.00",
                        "12.01.2023", "3.2", "SFC approved"]]
    out = sp.hsrdc_rows([(2, rows), (16, pipe)])
    assert [r["annex"] for r in out] == ["in_progress", "pipeline"]
    a, b = out
    assert (a["km"], a["aa_cr"], a["agreement_cr"], a["aa_date"], a["start"], a["scheduled"], a["pct"]) == (
        46.792, 200.0, 210.09, "2021-03-02", "2022-02-12", "2025-10-31", 96.0)
    assert b["aa_cr"] == 55.44 and b["road_type"] == "SH" and "3.2" not in b["quote"]  # lakh -> crore; land column gone


def test_jhrcd_tables():
    html = """<table><tr><th>Circle / Division</th><th>Scheme Name</th><th>Length (Km)</th><th>Administrative Approval Amount (in Lakh)</th>
    <th>A Approval Date / Ref. No.</th><th>% Physical Achievement</th><th>Name of Contractor</th></tr>
    <tr><td>RoadCircle : Ranchi Division: Khunti</td><td>Reconstruction of Amreshwardham (SH-03 Bichna) road</td><td>23.600</td>
    <td>10961.584</td><td>letter No. 5101(s) dated 31.08.2018</td><td>92</td><td>M/S Ganga Construction, Daltonganj (54%)</td></tr></table>
    <table><tr><td>1</td><td>Ranchi-Purulia</td><td>Ranchi-Namkom-Muri</td><td>61.400</td><td>1</td></tr></table>"""
    m = sp.jhrcd_major(html)[0]
    assert (m["division"], m["aa_cr"], m["aa_date"], m["pct"], m["sh_numbers"]) == ("Khunti", 109.6158, "2018-08-31", 92.0, ["3"])
    assert sp.jhrcd_sh_list(html)[0] == {"sh": "1", "name": "Ranchi-Purulia", "route": "Ranchi-Namkom-Muri", "km": 61.4,
                                         "quote": "| 1 | Ranchi-Purulia | Ranchi-Namkom-Muri | 61.400 | 1 |"}


ADB_HTML = """<h1>India : Bihar State Highways III Project</h1><table>
<tr><td>Approval</td><td>Signing Date</td><td>Effectivity Date</td><td>Closing</td></tr>
<tr><td>Original</td><td>Revised</td><td>Actual</td></tr>
<tr><td>15 Nov 2018</td><td>26 Nov 2018</td><td>15 Feb 2019</td><td>30 Jun 2023</td><td>30 Jun 2024</td><td>06 Nov 2024</td></tr>
<tr><td>Project Cost</td><td>304.00</td></tr><tr><td>ADB</td><td>200.00</td></tr>
<tr><td>Cumulative Disbursements</td><td>08 Dec 2024</td><td>145.75</td><td>0.00</td><td>100%</td></tr>
<tr><td>Responsible ADB Officer</td><td>Some Person</td></tr>
<tr><td>Bihar State Highways III Project: SH-82 and SH-102 Subproject Environmental Monitoring Report</td><td>Environmental Monitoring Reports</td><td>Jun 2024</td></tr>
<tr><td>Bihar State Highways III Project: SH-58 Land Acquisition and Resettlement Plan</td><td>Resettlement Plans</td><td>Mar 2019</td></tr>
</table>"""


def test_adb_page_dates_costs_subprojects_and_no_officer_or_land_documents():
    p = sp.adb_page(ADB_HTML)
    assert p["closing"] == {"original": "2023-06-30", "revised": "2024-06-30", "actual": "2024-11-06"}
    assert (p["approval"], p["cost_usd_m"], p["adb_usd_m"], p["disbursements"]["pct"]) == ("2018-11-15", 304.0, 200.0, 100.0)
    assert [s["sh"] for s in p["subprojects"]] == ["82", "102"]  # SH-58 is named only in a land document: skipped
    assert "Some Person" not in p["text"] and "Resettlement" not in p["text"]


def test_iati_activities_merge_loans():
    xml = """<iati-activities><iati-activity><iati-identifier>XM-DAC-46004-51180-001-LN3738</iati-identifier>
    <title><narrative>Bihar State Highways III Project</narrative></title><activity-status code="4"/>
    <activity-date type="2" iso-date="2019-02-15"/><activity-date type="4" iso-date="2024-11-06"/>
    <participating-org role="4" ref="x"><narrative>Bihar State Road Development Corporation</narrative></participating-org></iati-activity>
    <iati-activity><iati-identifier>XM-DAC-46004-51180-001-TA0001</iati-identifier><title><narrative>Bihar State Highways III Project</narrative></title>
    <activity-status code="2"/><activity-date iso-date="2025-12-31" type="3"/></iati-activity></iati-activities>"""
    a = sp.iati_activities(xml)["51180-001"]
    assert a["status"] == "active" and a["dates"] == {"actual_start": "2019-02-15", "actual_end": "2024-11-06", "planned_end": "2025-12-31"}
    assert a["agencies"] == ["Bihar State Road Development Corporation"] and len(a["identifiers"]) == 2


def test_wb_isr_key_dates_and_restructuring_extension():
    isr = ("7.3 Key Dates (by loan) Loan/Credit/TF Status Approval Signing Effectiveness Orig. Closing Rev. Closing "
           "IBRD-89390 Effective 29-Mar-2019 27-Jun-2019 14-Oct-2019 29-Mar-2024 30-Sept-2024 "
           "IBRD-89390 Effective 250.00 250.00 0.00 195.07 54.93 78.03% ")
    f = {x["field"]: x["value"] for x in sp.wb_doc_facts(isr, "ISR", "2024-08-05")}
    assert f == {"closing_original": "2024-03-29", "closing_revised": "2024-09-30", "effective": "2019-10-14", "disbursed_pct": 78.03}
    rp = "a. Revision of loan closing date from September 30, 2024 to December 31, 2024."
    ext = sp.wb_doc_facts(rp, "Restructuring", "2024-09-25")
    assert ext[0]["field"] == "closing_extended" and ext[0]["value"] == {"from": "2024-09-30", "to": "2024-12-31"}
    assert "Revision of loan closing date" in sp.wb_excerpt(isr + " " + rp)


def test_city_parsers():
    det = sp.rbdck_detail("""<main><div>General Details</div><div>Administrative Sanction</div><div>Order Number</div><div>Dated</div>
    <div>Amount(crores)</div><div>GO(Rt)No.1324/2016/PWD</div><div>27.09.2016</div><div>10</div>
    <div>Revised Administrative Sanction</div><div>Order Number</div><div>Dated</div><div>Amount(crores)</div><div>GO(Rt)No.884/2017/PWD</div>
    <div>25.06.2017</div><div>26.21</div><div>District</div><div>Thiruvananthapuram</div><div>Completion Date</div><div>22.02.2026</div>
    <div>Category</div><div>Road Over Bridges</div><div>Length Including Approaches</div><div>394.00</div></main>""")
    assert [(s["kind"], s["cr"]) for s in det["sanctions"]] == [("administrative_sanction", 10.0), ("revised_administrative_sanction", 26.21)]
    assert (det["district"], det["completion"], det["length_m"]) == ("Thiruvananthapuram", "2026-02-22", 394.0)
    h = sp.hmda_table("<table><tr><td>10</td><td>Hitech City Junction</td><td>Kukatpally to IT park</td><td>705.00 Mts</td>"
                      "<td>15.00 Mts</td><td>37.85</td><td>23.67</td><td>02-10-2010</td></tr></table>", "flyover")[0]
    assert (h["km"], h["cost_cr"], h["expenditure_cr"], h["completed"]) == (0.705, 37.85, 23.67, "2010-10-02")
    b = sp.smc_bridge("Construction of 4-lane fly over bridges at Ratnamala junction\n01 Location : Surat-Amroli road\n"
                      "02 River/ Nala/ Creek : Fly Over Bridge (one side lane open for traffic dated on 22/01/2026)\n03 Lane : 4 Lane\n"
                      "04 Year of Construction : Started August-2022\n05 Cost : Rs. 62,84,10, 000=00\n")
    assert (b["cost_cr"], b["start"], b["opened_part"], b["partly_open"], b["lanes"]) == (62.841, "2022-08", "2026-01-22", True, 4)
    assert sp.structure_kind("Kukatpally ROB") == "rob" and sp.structure_kind("Repair of footpath") is None


@pytest.mark.parametrize("value,category,metres", [
    ("704 m", "rob", 704.0), ("370.18m", "rob", 370.18), ("1013.247 m", "rob", 1013.247), ("2700 M", "road", 2700.0),
    ("1.037 km", "road", 1037.0), ("6,600 m", "road", 6600.0), ("394.00", "rob", 394.0),
    ("2.8", "road", None), ("2.8", "rob", None), ("495m +185 m", "flyover", None), ("2550 & 760", "river_bridge", None),
    ("NOT FINALISED", "rob", None), ("", "rob", None),
])
def test_rbdck_length_needs_one_readable_length(value, category, metres):
    assert sp.rbdck_length(value, category) == metres


def test_rbdck_stage_percentage_is_not_construction_progress():
    """A DPR or a land acquisition that is 74 % or 100 % done does not make the bridge under construction or complete."""
    def row(i, status, pct, length="Length Including Approaches: 356 m"):
        return {"id": i, "name": f"Place {i} ROB", "status": status, "pct": pct, "category": "rob", "quote": f"{i} | {status} | {pct}%",
                "detail": {"sanctions": [{"kind": "administrative_sanction", "order": "GO", "date": "2017-07-10", "cr": 30.0}]},
                "detail_text": f"Administrative Sanction: order GO dated 10.07.2017 amount 30 crore\n{length}"}
    rows = [row(1, "DPR", 74.0), row(2, "Land Acquisition", 100.0), row(3, "Under Construction", 0.0), row(4, "Completed", 100.0),
            row(5, "Under Construction", 85.0, "Length Including Approaches: NOT FINALISED"), row(6, "Tendering", 0.0)]
    doc = {"id": "d", "url": "u", "title": "RBDCK projects", "content_date": "2026-12-01", "fetched_at": "2026-12-01",
           "meta": {"read_on": "2026-12-01"}}
    from collections import defaultdict
    out = defaultdict(list)
    sr._rbdck_facts(hc.SH, out, rows, doc, {"major_min_cost_cr": 25})
    got = {}
    for rid, facts in out.items():
        st = sr.resolve_status("project", facts)[0]
        got[int(rid.rsplit("-", 1)[1])] = (st, next((f["value"]["pct"] for f in facts if f["field"] == "progress"), None),
                                           next((f["value"] for f in facts if f["field"] == "length_km"), None))
    assert got == {1: ("approved_not_awarded", None, 0.356), 2: ("approved_not_awarded", None, 0.356),
                   3: ("under_construction", 0.0, 0.356), 4: ("completed", 100.0, 0.356),
                   5: ("under_construction", 85.0, None), 6: ("approved_not_awarded", None, 0.356)}


@pytest.mark.parametrize("title,km,n", [
    # several stretches are added up: the first one alone is not the work's length
    ("two lanes with paved shoulders on Ajgain-Malihabad Road (SH-115) at chainage 38.395 to 38.520 and chainage 39.525 to 61.000", 21.6, 2),
    ("SH-101 from Km.12.16 to Km.19.06 (Bajpe to Kaikamba) and from Km.20.96 to Km.24.56", 10.5, 2),
    ("Moorje Kudkoli road of SH-269 from Km.4.80 (Pangalpadi) to 14.87 (Kudkoli)", 10.07, 1),
    ("Varansi Shaktinagar magr SH-5A ke KM 166.130 se 184.417 tak marg", 18.287, 1),
    ("Laharpur Bhadfar Road (SH-140) (Ch.-34.400 to 48.080) (Length-13.680 km.)", 13.68, 1),
    ("Improvements to road from km 3.0 to 9.5 of SH-9", 6.5, 1),
    # a stretch that cannot be read, or stretches that overlap: no length
    ("SH-25 from Ch 111.80 to 113.71 and 115.50 to 116.10", None, 0),
    ("SH300 Km.109.00 to 111.66, SH300 Km.91.39-91.92, 92.47-93.54", None, 0),
    ("SH-106 from Km 32.00 to 42.00 Working Chainage From km 32.00 Km to 38.00 Km", None, 0),
    # the portal dropped the decimal points, or the work is at selected places: no length
    ("SH 117 Ilavala K R Nagara road from Km 0 00 to 10 40", None, 0),
    ("from Km. 37.50 to Km. 48.50 selected reaches on SH-32", None, 0),
    ("Road Safety work of Barabanki-Haidergarh road(SH-13) in km-129 and 130", None, 0),
])
def test_tender_title_length(title, km, n):
    from infra_tracker.sources import sh_tender_works as tw
    got, spans, basis = tw.title_length(title)
    assert (got, len(spans)) == (km, n)
    assert (basis is None) == (km is None)


def test_lender_document_facts_need_their_words():
    """Facts of config/sh_lender_documents.toml: only with the quote (and what it rests on) in the stored document."""
    cfg = hc.load_config(hc.SH)
    docs = hc.lender_documents(cfg)
    assert {d["programme"] for d in docs} <= {p["id"] for p in hc.programmes(cfg)}
    c = next(d for d in docs if d["programme"] == "adb-41629-013")
    rid = "bsrdcl:adb-41629-013"
    body = "\n".join(hc.lender_quotes(c))
    doc = {"id": "d", "url": c["url"], "title": c["title"], "content_date": "2026-12-02", "body": body, "meta": {"document": c["url"]}}
    facts = sr._lender_document_facts(hc.SH, rid, docs, doc)
    got = {(f["project_key"].rsplit("/", 1)[1], f["field"]): f["value"] for f in facts}
    assert got["sh-83", "length_km"] == 36.6 and got["sh-91", "actual_completion"] == "2021-04-30"
    assert got["sh-88", "cost"] == {"cost_cr": 727.99, "kind": "awarded_bid", "basis_key": "epc_contract", "label": "Contract amount"}
    # the closed loan does not complete a road its own completion report says is not finished
    parent = {"status_key": "completed", "stage": "closed", "status_fact": None}
    of = lambda sh: [f for f in facts if f["project_key"].endswith(sh)]  # noqa: E731
    assert sr.resolve_status("package", of("/sh-87"), parent)[0] == "under_construction"
    assert sr.resolve_status("package", of("/sh-91"), parent)[0] == "completed"
    # a quote that is not in the document gives no fact, and neither does one whose second quote is missing
    gone = {**doc, "body": body.replace("(SH-91)", "")}
    assert not any(f["project_key"].endswith("/sh-91") and f["field"] == "actual_completion"
                   for f in sr._lender_document_facts(hc.SH, rid, docs, gone))
    assert sr._lender_document_facts(hc.SH, rid, docs, {**doc, "meta": {"document": "other"}}) == []
    one = next(d for d in docs if d["programme"] == "adb-41127-013")
    f = next(f for f in one["fact"] if f.get("also"))
    part = {**doc, "url": one["url"], "body": f["quote"], "meta": {"document": one["url"]}}
    assert sr._lender_document_facts(hc.SH, "bsrdcl:adb-41127-013", [{**one, "fact": [f]}], part) == []


def test_lender_document_crawl_stores_only_the_quotes_found(tmp_path, monkeypatch):
    from infra_tracker.sources import sh_crawl as cw
    doc = {"programme": "p", "url": "https://www.adb.org/x.pdf", "title": "T", "published": "2022-11", "pages": [1],
           "fact": [{"sh": "1", "field": "length_km", "value": 1.0, "quote": "SH-1 1.00 km"},
                    {"sh": "2", "field": "length_km", "value": 2.0, "quote": "SH-2 2.00 km"}]}
    stored, held = [], set()

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, **kw):
            return type("F", (), {"content": b"%PDF-1.4", "url": url})()
    monkeypatch.setattr(hc, "lender_documents", lambda cfg: [doc])
    monkeypatch.setattr(hc, "polite_client", lambda *a, **kw: Client())
    monkeypatch.setattr(cw, "pdf_page_text", lambda content, pages: "Page text\nSH-1 1.00\nkm and a name nobody needs")
    monkeypatch.setattr(cw, "_held", lambda eng, source, key: key in held)
    monkeypatch.setattr(cw, "_ctx", lambda *a: None)
    monkeypatch.setattr(cw, "_store", lambda *a, **kw: (stored.append(kw), held.add(kw["key"]), "new")[2])
    res = cw.crawl_lender_documents(None, {}, run_id="r", log=lambda *a: None)
    assert (res["quotes"], res["quotes_missing"], len(stored)) == (1, 1, 1)
    assert stored[0]["body"] == "SH-1 1.00 km" and stored[0]["kind"] == "adb_document"
    assert cw.crawl_lender_documents(None, {}, run_id="r", log=lambda *a: None)["fetched"] == 0


# ---------------------------------------------------------------------------
# status, costs, tenders, geometry
# ---------------------------------------------------------------------------

def F(field, value, tier="agency", **kw):
    return {"field": field, "value": value, "tier": tier, "as_of": kw.pop("as_of", None), "quote_verified": True,
            "data": kw.pop("data", {}), "source": kw.pop("source", "sh_agency"), "url": "u", "quote": "q", **kw}


@pytest.mark.parametrize("facts,status", [
    ([F("lender_status", "active", "lender")], "under_construction"),
    ([F("lender_status", "closed", "lender")], "completed"),
    ([F("lender_status", "active", "lender"), F("closing_actual", "2024-11-06", "lender")], "completed"),
    ([F("lender_status", "pipeline", "lender")], "not_published"),
    ([F("lender_status", "cancelled", "lender")], "terminated"),
])
def test_programme_status(facts, status):
    assert sr.resolve_status("programme", facts)[0] == status


@pytest.mark.parametrize("facts,status", [
    ([F("terminated", "2014-07-24")], "terminated"),
    ([F("actual_completion", "2015-05-30")], "completed"),
    ([F("progress", {"pct": 100.0})], "completed"),
    ([F("progress", {"pct": 40.0})], "under_construction"),
    ([F("contractor", "M/s X Ltd")], "awarded_not_started"),
    ([F("approved", "2021-03-02")], "approved_not_awarded"),
    ([F("status_hint", "proposed")], "not_published"),
    # a hand-entered record whose source says part of it carries traffic: open, some work left, not "being built"
    ([F("progress", {"pct": 94.5}, "curated"), F("scheduled_completion", "2025-05", "curated"),
      F("opened_part", "2025-01-27", "curated")], "partly_open"),
    ([F("progress", {"pct": 94.5}, "curated"), F("opened_part", "2025-01-27", "curated"),
      F("actual_completion", "2025-06-01", "curated")], "completed"),
])
def test_work_status(facts, status):
    assert sr.resolve_status("work", facts)[0] == status


def test_partly_open_status_has_no_lateness():
    from infra_tracker.sources import sh_plain as hp
    r = {"status_key": "partly_open", "scheduled_completion_date": "2025-05", "agency": "MCGM", "attrs": {"kind": "work"}}
    st = hp.status_block(r, date(2026, 11, 29))
    assert st["key"] == "partly_open" and st["label"] == "Open, some work left" and st["late"] is None


def test_road_event_verified_only_from_a_quote_check():
    from infra_tracker.sources import sh_export as se
    base = {"id": "e", "stage": "s", "event_type": "t", "date_kind": "actual", "title": "x", "source": "curated"}
    assert se._event_out({**base, "data": {}}, "MCGM")["verified"] is None  # a first listing: no check ran
    assert se._event_out({**base, "data": {"gated": True, "quote_verified": None}}, "MCGM")["verified"] is None
    assert se._event_out({**base, "data": {"quote_verified": True}}, "MCGM")["verified"] is True
    assert se._event_out({**base, "data": {"gated": False, "quote_verified": False}}, "MCGM")["verified"] is False


def test_programme_delay_and_package_lateness():
    ag = {"key": "RSHA", "name": "RSHA", "state": "Rajasthan"}
    p = sr.build_row(hc.SH, "rsha:wb-p1", "programme",
                     [F("lender_status", "active", "lender"), F("closing_original", "2024-03-29", "lender"),
                      F("closing_revised", "2024-09-30", "lender", as_of="2024-08-05"),
                      F("closing_extended", {"from": "2024-09-30", "to": "2024-12-31"}, "lender", as_of="2024-09-25")],
                     ag, {"name": "P", "states": ["Rajasthan"]}, date(2025, 1, 31))
    assert p["scheduled_completion"] == "2024-12-31" and p["closing_extension_days"] == 277 and p["late_by_days"] == 31
    k = sr.build_row(hc.SH, "rsha:wb-p1/wep-1", "package", [F("scheduled_completion", "2014-02-12"),
                                                            F("actual_completion", "2015-05-30")], ag, None,
                     date(2025, 1, 1), parent={**p, "short_name": None})
    assert k["status_key"] == "completed" and k["done_vs_target_days"] == 472 and k["name"] == "P – wep-1"


def test_costs_like_for_like_only():
    contract = F("cost", {"cost_cr": 98.22, "kind": "awarded_bid", "basis_key": "epc_contract", "label": "Contract amount"}, data={"scope": "package"})
    final = F("cost", {"cost_cr": 116.67, "kind": "final", "basis_key": "epc_contract", "label": "Expenditure"}, data={"scope": "package"})
    to_date = F("cost", {"cost_cr": 40.0, "kind": "unspecified", "basis_key": "expenditure_to_date", "label": "Spent so far"}, data={"scope": "package"})
    aa = F("cost", {"cost_cr": 200.0, "kind": "sanctioned", "basis_key": "administrative_approval", "label": "AA"})
    agr = F("cost", {"cost_cr": 210.09, "kind": "awarded_bid", "basis_key": "epc_contract", "label": "Agreement"})
    c = sr.cost_comparisons([contract, final])[0]
    assert c["comparable"] and c["pct"] == 18.8 and c["a"]["kind"] == "awarded_bid"
    assert not sr.cost_comparisons([contract, to_date])[0]["comparable"]
    assert not sr.cost_comparisons([aa, agr])[0]["comparable"]
    assert sr.current_cost([aa, agr]) is agr and sr.current_cost([final, contract]) is contract


def test_tender_titles_landmark_mentions_dropped():
    assert st.tender_sh("CS for SC of 6L NH-152D from Junc with Jind Safidon road SH-14 near Kheri Vill") == []
    assert st.tender_sh("4L of Jagtial Karimnagar Section of NH 563 near SH-1 Ch. 17") == []
    assert st.tender_sh("Strengthening of Jhumpa Kalan Behal road (SH-5) (Road ID 2492) from km 18.30 to 27.30") == ["5"]
    assert st.km_range("from km 18.30 to 27.30 in Bhiwani") == (18.3, 27.3)


def test_route_places_and_clip():
    assert sg.route_places("Upgradation of the Road from Magadi NH-48 (Km.0+000) to Koratagere (Km 68+200)") == ["Magadi", "Koratagere"]
    assert sg.route_places("Shimoga -Shikaripura - Anandapuram") == ["Shimoga", "Anandapuram"]
    assert sg.route_places("Construction of RUB at LC no. 576") == []
    a, b = [77.0, 13.0], [77.5, 13.0]  # ~54 km apart
    on = [[77.0 + i * 0.05, 13.0] for i in range(11)]
    off = [[78.5 + i * 0.05, 13.0] for i in range(5)]
    kept = sg.clip([on, off], a, b, 54)
    assert kept is not None and len(kept) == 1
    assert sg.clip([off], a, b, 54) is None
    q = sg.sh_query(["82", "5A"], [24.0, 83.0, 27.5, 88.3])
    assert "(5A|82)" in q and 'way["highway"]["ref"~' in q


# ---------------------------------------------------------------------------
# registry versioning + export (synthetic documents in a temporary DB)
# ---------------------------------------------------------------------------

CFG = {
    "settings": {"major_min_cost_cr": 25},
    "agency": [{"key": "KSHIP", "name": "Karnataka State Highways Improvement Project", "state": "Karnataka",
                "site": "https://kship.in/", "usable": True},
               {"key": "HSRDC", "name": "Haryana State Roads and Bridges Development Corporation", "state": "Haryana",
                "site": "https://hsrdc.org.in/", "usable": True}],
    "programme": [{"id": "wb-p107649", "name": "Second Karnataka State Highway Improvement Project", "agency": "KSHIP",
                   "states": ["Karnataka"], "wb": "P107649", "kship_prefix": "^w"},
                  {"id": "wb-p999999", "name": "Watched Programme", "agency": "KSHIP", "states": ["Karnataka"], "wb": "P999999"}],
    "page": [],
}


def _store(eng, source, kind, key, title, body, meta, pub=None):
    from infra_tracker.sources.base import CrawlContext
    from infra_tracker.sources.docs import store_document
    store_document(CrawlContext(run_id="t", engine=eng, projects=[]), source=source, kind=kind, key=key, url=key,
                   title=title, published_at=pub, body=body, meta=meta)


def _seed(eng, wep_status="In progress", actual=""):
    rec = {"id": "P107649", "project_name": "Second Karnataka State Highway Improvement", "projectstatusdisplay": "Closed",
           "boardapprovaldate": "2011-03-24T00:00:00Z", "totalcommamt": "350,000,000"}
    _store(eng, hc.SRC_WB, "wb_project", "wb:project:P107649", rec["project_name"], sp.wb_record_text(rec),
           {"programme": "wb-p107649", "agency": "KSHIP", "record": rec})
    html = KSHIP_HTML.replace("<td></td><td>In progress</td>", f"<td>{actual}</td><td>{wep_status}</td>")
    rows = [r for r in sp.kship_tables(html) if r["key"].startswith("w")]
    _store(eng, hc.SRC_AGENCY, "agency_table", "https://kship.in/en/project_present_works.aspx", "KSHIP",
           "\n".join(q for r in rows for q in [r["quote"], *r.get("quotes", [])]),
           {"agency": "KSHIP", "crawler": "kship_present", "layer": hc.SH, "rows": rows})
    work = {"annex": "in_progress", "no": "1", "division": "Gurugram", "constituency": "Ganaur", "name":
            "Construction of 2 lane relief road from Ghogripur to Delhi Border", "km": 46.792, "aa_cr": 200.0,
            "agreement_cr": 210.09, "aa_date": "2021-03-02", "start": "2022-02-12", "scheduled": "2025-10-31", "pct": 96.0,
            "sh_numbers": [], "quote": "| 1 | Construction of 2 lane relief road from Ghogripur to Delhi Border | 46.792 | 200.00 | 210.09 | 02.03.2021 | 12.02.2022 | 31.10.2025 | Overall 96% work completed. |"}
    small = {**work, "name": "Resurfacing of Rohtak town road", "aa_cr": 3.0, "agreement_cr": 2.5, "km": 2.0,
             "quote": "| 2 | Resurfacing of Rohtak town road | 2.0 | 3.00 | 2.50 |"}
    _store(eng, hc.SRC_AGENCY, "agency_pdf_rows", "https://hsrdc.org.in/Projects.aspx", "HSRDC",
           "\n".join([work["quote"], small["quote"]]),
           {"agency": "HSRDC", "crawler": "hsrdc_works", "layer": hc.SH, "rows": [work, small], "report_date": "2025-05-21"})


@pytest.fixture
def sh_engine(engine):
    hc.ensure_tables(engine)
    return engine


def test_registry_rows_versions_events_and_export(sh_engine, tmp_path):
    eng = sh_engine
    _seed(eng)
    s1 = sr.snapshot(eng, hc.SH, CFG, today=date(2026, 11, 26), run_id="s1", geometry={}, log=lambda *_: None)
    assert (s1["programmes"], s1["packages"], s1["works"], s1["watched_only"]) == (1, 2, 1, 1)  # resurfacing < 25 cr: out
    with eng.connect() as conn:
        r = {x["id"]: x for x in conn.execute(db.registry_projects.select().where(
            db.registry_projects.c.layer == hc.SH)).mappings().all()}
    p, w1, w2, hw = (r["kship:wb-p107649"], r["kship:wb-p107649/wep-1"], r["kship:wb-p107649/wep-2a"],
                     r["hsrdc:construction-2-lane-relief-road-from-ghogripur-to-delhi"])
    assert p["status_key"] == "completed" and json.loads(p["attrs"])["n_packages"] == 2
    assert w1["status_key"] == "completed" and w1["cost_cr"] == 98.22 and json.loads(w1["attrs"])["done_vs_target_days"] == 472
    a2 = json.loads(w2["attrs"])
    assert w2["status_key"] == "under_construction" and w2["contractor"] is None and a2["contractor_withheld"]
    assert w2["late_by_days"] > 4000 and a2["sh_numbers"] == ["1"]
    assert not [c for c in a2["cost_comparisons"] if c["comparable"]]  # spend to date vs contract: never compared
    assert hw["status_key"] == "under_construction" and hw["physical_pct"] == 96.0 and hw["cost_cr"] == 210.09
    assert json.loads(hw["constituencies"]) == ["Ganaur"]
    # unchanged documents: no new versions
    s2 = sr.snapshot(eng, hc.SH, CFG, today=date(2026, 11, 26), run_id="s2", geometry={}, log=lambda *_: None)
    assert s2.get("versions", 0) == 0
    # the package completes: one version, a status-change event
    _seed(eng, "Completed", "31-01-2017")
    s3 = sr.snapshot(eng, hc.SH, CFG, today=date(2026, 11, 27), run_id="s3", geometry={}, log=lambda *_: None)
    assert s3["versions"] == 1
    with eng.connect() as conn:
        evs = {e["event_type"] for e in conn.execute(db.events.select().where(
            db.events.c.item_id == "kship:wb-p107649/wep-2a")).mappings().all()}
        facts = conn.execute(hc.sh_facts.select()).mappings().all()
    assert {"registry_status_changed", "sh_completed", "sh_work_started", "sh_cost_reported"} <= evs
    assert facts and all(f["quote_verified"] for f in facts if f["tier"] in ("agency", "lender"))
    # export: data only, cards bundled per state, the check passes
    from infra_tracker.sources import sh_export as se
    lf = se.build_layer(eng, hc.SH, date(2026, 11, 27), "2.x")
    assert set(k for k in lf if not k.startswith("_")) == {"sh/cards/karnataka.json", "sh/cards/haryana.json",
                                                           "sh/projects.min.json", "sh/index.json", "geo/state_highways.geojson"}
    out = tmp_path / "out"
    for k, v in lf.items():
        if k.startswith("_"):
            continue
        p_ = out / k
        p_.parent.mkdir(parents=True, exist_ok=True)
        p_.write_bytes(v if isinstance(v, bytes) else json.dumps(v).encode())
    (out / "state-city").mkdir()
    (out / "state-city" / "index.json").write_text("{}")
    assert se.check(out) == []
    ix = lf["sh/index.json"]
    assert ix["by_state"]["Karnataka"]["packages"] == 2 and ix["late"]["finished_after_contract_date"] == 2
    # where it stands (2.16): every card carries a road block from its agency facts, its row the summary
    from infra_tracker import milestones
    cards = [c for k, v in lf.items() if k.startswith("sh/cards/") for c in v["cards"]]
    assert cards and all(c["milestones"]["mode"] == "road" and milestones.check(c["milestones"]) == [] for c in cards)
    by_id = {c["id"]: c for c in cards}
    assert all(m["ms"] == milestones.summary(by_id[m["id"]]["milestones"]) for m in lf["sh/projects.min.json"]["rows"])
    assert ix["milestones"]["projects"] == len(cards) and ix["milestones"]["steps"]["clearances"]["unknown"] == len(cards)
    assert any(s_["state"] == "done" and s_["basis"] == "source" for c in cards for s_ in c["milestones"]["steps"])


def test_central_tender_state():
    assert st.central_state("Improvements to road SH-60", "Ministry of Road Transport and Highways||P6 Delhi - MoRTH||RO Bangalore") == "Karnataka"
    assert st.central_state("Resurfacing of SH 285 JOB No CRIF-KNT-2026-27-158", "") == "Karnataka"
    assert st.central_state("Work in Kerala", "") == "Kerala" and st.central_state("Some road", "") == ""


def test_contractor_address_and_meta_redaction():
    raw = "M/S Ganga Construction, Behind indoor stadium, Dist- Dumka, Pin- 814101, Jharkhand, 9431156288"
    assert sp.clean_contractor(raw) == "M/S Ganga Construction"
    red = hc.redact_obj({"rows": [{"quote": f"| x | {raw} |", "n": 3}]})
    assert "9431156288" not in json.dumps(red) and red["rows"][0]["n"] == 3


def test_tender_landmarks_and_project_period():
    assert st.tender_sh("Improvements to road connecting SH-84 to Sulinpalya via Muginahunase") == []
    assert st.tender_sh("Resurfacing of SH 204 from Km 53 00 to 60 62 connecting from Udigala SH 81 to Aldooru Gate SH 84") == ["204"]
    assert st.tender_sh("Improvements to SH 186 connecting between Halagur NH 209 and Kaudle SH 84 via Halaguru") == ["186"]
    assert st.tender_sh("PACKAGE 2a Strengthening to Shira Nanjanagudu Road SH 84 From Ch 171 36 to 174 36") == ["84"]
    assert not st.in_window("2026-10-01", "2015-06-18", "2018-10-22")  # later work on the same road
    assert st.in_window("2015-01-10", "2015-06-18", "2018-10-22") and st.in_window("2026-10-01", None, None)
    assert not st.in_window("2009-01-01", "2015-06-18", None)
