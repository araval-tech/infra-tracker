"""Round 4 (2026-11-26): names withheld at every ingest (A), private people masked in tender titles (B), land /
clearance evidence from the tables and statements we hold (D), work records made from tenders and curated registry
entries (E). The change-feed tier rule (C) is tested in test_changes_export.py. All names below are invented."""
import json
import sqlite3
from datetime import date

import pytest

from infra_tracker import land_tables as LT
from infra_tracker import milestones, names as N, names_redact
from infra_tracker import road_milestones as RM
from infra_tracker import title_mask as TM
from infra_tracker.sources import exchange_filings as EF
from infra_tracker.sources import nhai_awards as NA
from infra_tracker.sources import nhai_completed as NC
from infra_tracker.sources import nhidcl_status as NS
from infra_tracker.sources import sh_common as hc
from infra_tracker.sources import sh_parse as sp
from infra_tracker.sources import sh_registry as R
from infra_tracker.sources import sh_tender_works as TW
from infra_tracker.sources import state_expressway_parse as XP
from infra_tracker.sources import tmrg as TG
from infra_tracker.sources.gepnic import scrub, scrub_row

M = N.MARKER
TODAY = date(2026, 11, 26)


# ---------------------------------------------------------------------------
# A. names at ingest
# ---------------------------------------------------------------------------

def test_clean_list_withholds_field_quote_and_text():
    rows = [{"contractor": "M/s Ramesh Kumar Yadav", "project": "Widening of Damoh - Jabalpur road",
             "quote": "1\nWidening of Damoh - Jabalpur road\n34 12.0 01-01-2025 10.00 EPC 2L M/s Ramesh Kumar\nYadav Bihar"},
            {"contractor": "RKC Infrabuilt Pvt Ltd", "project": "Bridge at km 4 (earlier with Ramesh Kumar Yadav)",
             "quote": "2\nBridge at km 4\nRKC Infrabuilt Pvt Ltd"},
            {"contractor": "Ramesh Kumar Yadav Infracon Pvt. Ltd.", "project": "Road Z", "quote": "3 Ramesh Kumar Yadav Infracon Pvt. Ltd."}]
    text = "\n".join(r["quote"] for r in rows)
    out, clean, n = N.clean_list(rows, text)
    assert n == 1 and out[0]["contractor"] == M and out[1]["contractor"] == "RKC Infrabuilt Pvt Ltd"
    assert "Ramesh" not in out[0]["quote"] and "Yadav" not in out[0]["quote"] and M in out[0]["quote"]
    assert "Ramesh" not in out[1]["project"]  # the same name in another row's description
    assert out[2]["contractor"] == "Ramesh Kumar Yadav Infracon Pvt. Ltd." and "Ramesh Kumar Yadav Infracon" in clean
    assert clean.count("Ramesh") == 1 and "Damoh - Jabalpur" in clean  # only the company's own name is left
    assert all(q in clean for q in (out[0]["quote"], out[1]["quote"]))  # the quotes are still in the document
    # a source that keeps NULL + a flag
    rows2, _, _ = N.clean_list([{"contractor": "K. Mohan Reddy", "quote": "x K. Mohan Reddy y"}], None, withheld=None,
                               flag="contractor_withheld")
    assert rows2[0]["contractor"] is None and rows2[0]["contractor_withheld"] is True and "Mohan" not in rows2[0]["quote"]


def test_nhai_award_list_parse_never_returns_an_individual():
    text = ("1\nWidening of X to Y section of NH-2\n2 3.2 01-01-2025 10.00 EPC 4L Suresh Chand Bansal Bihar\n"
            "2\nZ road\n16 1.0 02-02-2025 5.00 EPC 2L DEF Infra Ltd Bihar\n")
    p = NA.parse_list(text, "awarded_not_started")
    assert [r["contractor"] for r in p["rows"]] == [M, "DEF Infra Ltd"] and p["names_withheld"] == 1
    assert "Bansal" not in json.dumps(p["rows"]) and "Bansal" not in p["text"] and M in p["text"]
    assert NA.lines_in_order(p["rows"][0]["quote"], p["text"])
    again = NA.parse_list(p["text"], "awarded_not_started")  # a re-parse of the cleaned copy changes nothing
    assert [r["contractor"] for r in again["rows"]] == [M, "DEF Infra Ltd"] and again["text"] == p["text"]


def test_nhai_completed_parse_withholds_in_rows_and_text():
    text = ("Sr. No. Project Name NH(New) Total Length LOA Date - Civil Work Appointed Date/Start Date- Contractor Lanes "
            "Concessionaire State\n1\n4L of A to B\n16 13.45 23-03-2018 09-05-2018 4L Suresh Chand Bansal Andhra Pradesh\n"
            "2\n4L of C to D\n16 10.00 23-03-2018 09-05-2018 4L SPL CCCL (JV) Andhra Pradesh\n")
    p = NC.parse_text(text)
    assert [r["contractor"] for r in p["rows"]] == [None, "SPL CCCL (JV)"] and p["names_withheld"] == 1
    assert "Bansal" not in json.dumps(p["rows"]) and "Bansal" not in p["text"] and "SPL CCCL (JV)" in p["text"]


def test_nhidcl_cells_are_cleaned_before_raw_copy_text_and_rows():
    row = [""] * len(NS.KEYS)
    ci, ni = NS.KEYS.index("contractor"), NS.KEYS.index("name")
    row[NS.KEYS.index("sl")], row[ni], row[ci] = "37", "Major bridge on Hunli-Anini road (work of Mohan Lal Jain)", "Mohan Lal Jain"
    firm = list(row)
    firm[ci], firm[ni] = "TTC Infra India", "2-lane of Hunli-Anini road"
    cells, n = NS.withhold_names([row, firm])
    assert n == 1 and cells[0][ci] == M and "Mohan" not in " ".join(cells[0]) and cells[1][ci] == "TTC Infra India"
    assert "Mohan" not in NS.table_text(cells)
    assert NS.contractor_of(M) == (None, True) and NS.contractor_of("TTC Infra India") == ("TTC Infra India", False)


def test_exchange_filing_partner_rule_is_narrow():
    t = EF.withhold_partners("awarded in joint venture with M/s Ramesh Kumar Yadav for the work, and M/s RKC Infrabuilt "
                             "Pvt Ltd\nawarded to M/s Rail Vikas \nNigam Limited, M/s Safety First, a registered partnership firm")
    assert "Ramesh" not in t and M in t
    assert "M/s RKC Infrabuilt Pvt Ltd" in t and "M/s Rail Vikas \nNigam Limited" in t and "M/s Safety First" in t


def test_state_expressway_package_party_and_tmrg_contractor():
    rows, text = XP._party_rows([{"no": "1", "name": None, "party": "M/s Dinesh Kumar Agrawal", "quote": "M/s Dinesh Kumar Agrawal for Package-1"},
                                 {"no": "2", "name": None, "party": "M/s APCO Infratech Pvt Ltd", "quote": "M/s APCO Infratech Pvt Ltd for package-2"}],
                                "M/s Dinesh Kumar Agrawal for Package-1 and M/s APCO Infratech Pvt Ltd for package-2")
    assert rows[0]["party"] == M and "Agrawal" not in rows[0]["quote"] and "Agrawal" not in text
    assert rows[1]["party"] == "M/s APCO Infratech Pvt Ltd"
    assert TG._who("Afcons Infrastructure Ltd") == "Afcons Infrastructure Ltd" and TG._who("Krishna Constellation") == M


def test_state_highway_tables_quote_without_the_individual():
    html = ("<table><tr><th>Circle / Division</th><th>Scheme Name</th><th>Length (Km)</th>"
            "<th>Administrative Approval Amount (in Lakh)</th><th>A Approval Date / Ref. No.</th>"
            "<th>% Physical Achievement</th><th>Name of Contractor</th></tr>"
            "<tr><td>Road Division, Dumka</td><td>Widening of Dumka - Masalia road (SH-17)</td><td>12.5</td><td>4500</td>"
            "<td>12/2024 dated 01.02.2024</td><td>40</td><td>Sri Ramesh Kumar Yadav</td></tr>"
            "<tr><td>Road Division, Dumka</td><td>Widening of Dumka - Rampurhat road</td><td>20</td><td>9000</td>"
            "<td>13/2024 dated 01.03.2024</td><td>10</td><td>M/s RKC Infrabuilt Pvt Ltd</td></tr></table>")
    a, b = sp.jhrcd_major(html)
    assert a["contractor"] is None and "Ramesh" not in a["quote"] and M in a["quote"]
    assert b["contractor"] and "RKC Infrabuilt" in b["quote"]
    assert sp.quote_cells(["M1", "Road A to B", "HP Madhukar,Hubli", "39.68"], "HP Madhukar,Hubli") == ["M1", "Road A to B", M, "39.68"]
    # stored rows read before the quote was cleaned at parse time
    stored = [{"no": "M1", "name": "Rehabilitation of road from A to B", "contractor": None, "contractor_withheld": True,
               "status": "Completed", "quote": "| M1 | Rehabilitation of road from A to B | HP Madhukar,Hubli | 39.68 | Completed |"},
              {"no": "M2", "name": "Road C to D", "contractor": "M/S RNS Infrastructure Ltd.",
               "quote": "| M2 | Road C to D | M/S RNS Infrastructure Ltd., Bangalore | 10 | Completed |"}]
    rows, swaps = sp.rewithhold_rows(stored)
    assert "Madhukar" not in rows[0]["quote"] and M in rows[0]["quote"] and "Rehabilitation of road from A to B" in rows[0]["quote"]
    assert len(swaps) == 1 and "RNS Infrastructure" in rows[1]["quote"]


# ---------------------------------------------------------------------------
# B. private people in tender titles
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("title, gone, kept", [
    ("Construction of CC Road from the House of Man Singh Fauji to the House of Shri Krishna in Ward No. 06",
     ["Man Singh", "Krishna"], ["Ward No. 06", "from the House of", "to the House of"]),
    ("BLOCK X KE KSHETRA PANCHAYAT Y ME PWD ROAD SE RAKESH SINGH KE GHAR TAK INTERLOCKING NIRMAN KARYA",
     ["RAKESH"], ["PWD ROAD SE", "KE GHAR TAK"]),
    ("Gram Harda khedi me Arvind ke ghar se Rustam ke khet ki or c c Road v nala nirman karya", ["Arvind", "Rustam"], ["Gram Harda khedi"]),
    ("C/O Retaining wall near the house of Sh. Kamlesh Kumar in village Karsai", ["Kamlesh"], ["village Karsai"]),
    ("Macadamization of road from h/o Kuldeep Singh to the house of Rashpal chand at Karnaley", ["Kuldeep", "Rashpal"], ["Karnaley"]),
    ("Construction of road from Abhinandan Singh house to Sushil Singh house via Ravindra Singh house in UP Singh Colony",
     ["Abhinandan", "Sushil", "Ravindra"], ["UP Singh Colony"]),
    ("Special repair work passing by the residence of Shri Ghanshyam Shukla and the tubewell of Sureman Yadav up to the transformer",
     ["Ghanshyam", "Sureman"], ["transformer"]),
    ("Link road near Ramesh Kumar's shop to the main road", ["Ramesh"], ["main road"]),
    ("Construction of CC Road in Ward 02 From Shri Arvind Soni (Kunal) to Shri Anokhilal Katare (2nd Call)", ["Arvind Soni", "Anokhilal"], ["Ward 02"]),
    ("Gram Budheda me Neeraj Putra Mahesh ke ghar se Suresh ke ghar tak c c road", ["Neeraj", "Mahesh", "Suresh"], ["Gram Budheda"]),
])
def test_private_names_in_location_phrases_are_masked(title, gone, kept):
    m = TM.mask(title)
    assert M in m and TM.mask(m) == m  # idempotent
    assert not any(g in m for g in gone), m
    assert all(k in m for k in kept), m


@pytest.mark.parametrize("title", [
    "Construction of flyover on Sardar Patel Ring Road at Dr. Ambedkar Chowk, Ahmedabad",
    "Widening of Rajiv Gandhi Salai (OMR) from km 12 to km 18",
    "Maintenance of approach road to Atal Setu and Shri Atal Bihari Vajpayee Govt. Medical College, Faridabad",
    "Special Repair work of Shri Ram Janki Marg Km 52 To Kaparwar Link Road",
    "Construction of 2 Rooms at Govt. Sr. Sec. School, Sardarsinghpur (Naggi) Sri Karanpur (Thar Yojna)",
    "Repair of Quarter under SVPND, APWD, Sri Vijaya Puram during 2026-27",
    "Renewal work on the Freedom Fighter Shri Vishweshwar Dutt Saklani Motor Road (Raipur Kaddukhal)",
    "Upkeeping of APWD guest house of Teressa island under SD APWD Teressa",
    "Sampark marg ramjanki marg no 72 se pradhan ke ghar hote huye ramnagar tak marramat ka karya",
    "R.R damages on Kuppa to Palika Sario road Km 0.0 to 5.0. SH. C.O B.Wall at RD 1800 to 1.875",
    "Construction of Library Room at High School Nowpora under PM Shri PAB 2025-26",
    "Construction of road on land of Forest Department near NHAI toll plaza",
    "Pilibhit Road par sthit Suresh Sharma Nagar Chauraha se Satellite Tiraha tak 6-Lane hetu Chaudaikaran",
    "CAMC of Oxygen Plant installed at Col Chopra Nursing Home of GMCH Jammu",
    "Construction of Boundary wall at LT. Constable Ishtiyaq Hussain Girls Middle School Drung.",
    "Four laning of Dobaspet to Doddaballapura Bypass Section of NH-648",
])
def test_public_figures_places_roles_and_institutions_are_left(title):
    assert TM.mask(title) == title and not TM.masked(title)


def test_titles_are_masked_at_ingest_and_in_the_store(tmp_path):
    row = scrub_row({"title": "CC road from the house of Shri Vijay Bahadur Yadav to the main road", "ref_no": "12/EE", "org_chain": "PWD||Div"})
    assert "Vijay" not in row["title"] and M in row["title"] and row["ref_no"] == "12/EE"
    d = scrub({"title": row["title"], "raw_fields": {"Work Description": "road near the house of Sh. Kamlesh Kumar in village X"}})
    assert "Kamlesh" not in json.dumps(d)
    # the stored copies (titles, details, version snapshots)
    p = tmp_path / "t.db"
    c = sqlite3.connect(p)
    c.executescript("create table tenders(tender_id text primary key, title text, detail text);"
                    "create table tender_versions(id text primary key, tender_id text, snapshot text);")
    raw = "Interlocking from the house of Ramjit Yadav to the school"
    c.execute("insert into tenders values (?,?,?)", ("up:1", raw, json.dumps({"raw_fields": {"Title": raw}, "emd": 1})))
    c.execute("insert into tenders values (?,?,?)", ("up:2", "Renewal of SH-21 km 4 to 9", None))
    c.execute("insert into tender_versions values (?,?,?)", ("up:1#1", "up:1", json.dumps({"title": raw, "emd": 1})))
    c.commit()
    c.close()
    st = names_redact.mask_tender_titles(p, log=lambda *_: None)
    assert st == {"titles": 1, "details": 1, "version_snapshots": 1}
    c = sqlite3.connect(p)
    blob = " ".join(str(x) for r in c.execute("select title, detail from tenders union all select snapshot, '' from tender_versions") for x in r)
    assert "Ramjit" not in blob and M in blob and "Renewal of SH-21 km 4 to 9" in blob
    c.close()
    assert names_redact.mask_tender_titles(p, log=lambda *_: None) == {"titles": 0, "details": 0, "version_snapshots": 0}


# ---------------------------------------------------------------------------
# D. land acquisition and clearances
# ---------------------------------------------------------------------------

KA = [{"id": "nhai-ka-1", "name": "4L of km 0.00 to km 42.00 of Dobbaspet to Doddaballapura Bypass section of NH-648 (old NH-207)", "length_km": 42.0, "nh": "648"},
      {"id": "nhai-ka-2", "name": "4L of 42.000 to km 80.00 of Dodaballapur Bypass to Hoskote section of NH-648", "length_km": 38.0, "nh": "648"},
      {"id": "nhai-ka-3", "name": "Bangalore/TN border to Hoskote", "length_km": 21.0, "nh": "648"},
      {"id": "nhai-ka-4", "name": "4L Tumkur-Shimoga (Pkg-I) from Mallasandra to Karadi village of NH-206", "length_km": 52.89, "nh": "73"},
      {"id": "nhai-ka-5", "name": "4L of Tumkur-Shimoga (Pkg-II) from Km 65.195 (Karadi) to Km 121.900 (Banawara) of NH-206", "length_km": 56.71, "nh": "73"}]


def test_land_table_rows_link_by_places_length_and_package():
    link = lambda name, km, nh=None: (LT.link_row(name, km, nh, KA)[0] or {}).get("id")  # noqa: E731
    assert link("4 laning of Dobaspet to Doddaballapura Bypass Section of NH-648", 42) == "nhai-ka-1"
    assert link("4 laning of Doddaballapur to Hoskote Section of NH- 648", 38) == "nhai-ka-2"
    assert link("4-laning of Karadi to Banavara section on HAM (Package - II)", 56.70) == "nhai-ka-5"
    assert link("4-laning of Mallasandra to Karadi Section of NH-206 on HAM (Package - I)", 52.89) == "nhai-ka-4"
    assert link("4-laning of Mallasandra to Karadi Section of NH-206 on HAM (Package - I)", 30.0) is None  # another length
    assert link("4-laning of Karadi to Banavara section on HAM (Package - IV)", 56.70) is None  # another package
    assert link("Construction of 4-lane Green field highway from TN/KA Border as a part of Bangalore Ring Road of NH-648", 21) == "nhai-ka-3"
    assert link("Bangalore city roads", 21, "75") is None  # one place and another NH
    assert link("Overlapped Portion in Chennai Expressway Project", 7) is None


def test_split_land_table_publishes_only_what_a_row_states_without_doubt():
    header = ["Sr. No.", "PROJECT NAME", "NH No.", "Length (in Km)", "On-going or Proposed", "Land Acquisition",
              "Fund deposited to CALA (in Cr.)", "Remarks"]
    subs = [["", "", "", "", "", "Total land required (in Ha)", "Already available (in Ha)", "Total Land to be acquired (in Ha)", "Additional Requirements", "", ""],
            ["", "", "", "", "", "", "", "", "3A", "3D", "3G", "3H", "", ""]]
    lay = LT.split_layout(header, subs)
    assert lay and lay["n"] == 14
    cells = lambda *v: [str(x) for x in v]  # noqa: E731
    done = LT.split_figures(cells(9, "Kodungallur-Edappally", 66, 26.03, "On-going", 112.53, 112.53, "0.00", "0.00", "0.00", "0.00", "0.00", 1472.35, "DPR Completed"), lay)
    assert done == {"state": "done", "total": 112.53, "got": 112.53, "kind": "available"}
    prop = LT.split_figures(cells(23, "Kozhikode -Palakkad", 966, 121.01, "Proposed", 571.01, "0.00", 571.01, "571.007Ha", "549.352Ha", "542.105Ha", "503.535Ha", 4226.5, "Final DPR"), lay)
    assert prop["state"] == "partial" and prop["kind"] == "declared_3d" and prop["got"] == 549.352
    # an on-going project: the 3A..3H columns are about additional land only -> nothing clear about the whole
    assert LT.split_figures(cells(1, "Chengala to Neeleshwaram", 66, 37.27, "On-going", 167.71, 125.76, 41.94, "0.00", "0.00", "0.00", "0.00", 525.29, "DPR Completed"), lay) is None
    # figures that do not add up
    assert LT.split_figures(cells(4, "Azhiyur to Vengalam", 66, 40.8, "On-going", 183.60, 108.70, 108.81, "0.00", "0.00", "0.00", "0.00", 1645.54, "DPR Completed"), lay) is None
    e = LT._land_ev(prop, d="2025-12-18", url="https://sansad.in/x.pdf", quote="| 23 | Kozhikode -Palakkad |")
    assert e["step"] == "land" and e["state"] == "partial" and e["tier"] == "official" and e["figure"] == 96.2
    assert "3D" in e["figure_text"] and e["url"].startswith("https://sansad.in/")


def test_curated_land_and_clearance_statements_fill_the_road_steps():
    src = {"url": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=1", "label": "PIB", "quote": "Around 96 percent of the land acquisition ..."}
    events = [{"type": "land_acquisition", "date": "2026-02-10", "date_kind": "reported", "curated": True, "source": "curated",
               "sources": [src], "extra": {"milestone": {"step": "land", "state": "partial", "figure": 96, "unit": "%",
                                                         "figure_text": "around 96% (whole project)", "tier": "official"}}},
              {"type": "clearance", "date": "2026-02-10", "date_kind": "reported", "curated": True, "source": "curated",
               "sources": [src], "extra": {"milestone": {"step": "clearances", "state": "done", "tier": "official"}}}]
    ev = {e["step"]: e for e in RM.event_evidence(events, TODAY)}
    assert ev["land"]["state"] == "partial" and ev["land"]["figure"] == 96 and ev["land"]["tier"] == "official"
    assert ev["clearances"]["state"] == "done" and ev["clearances"]["url"] == src["url"]
    assert RM.event_evidence(events, TODAY, corridor=True) == []  # a package statement is not a corridor's
    block = milestones.build("road", list(ev.values()))
    steps = {s["key"]: s for s in block["steps"]}
    assert steps["land"]["state"] == "partial" and steps["clearances"]["state"] == "done" and not milestones.check(block)


# ---------------------------------------------------------------------------
# E. work records from tenders; curated registry entries
# ---------------------------------------------------------------------------

def _t(tid, title, org, state, *, value=None, kind="works", status="live", closing="2026-12-10T15:00", portal="up",
       chain=None, district=None, published="2026-11-10T10:00"):
    return {"tender_id": tid, "source": portal, "org": org, "org_chain": chain or org, "title": title,
            "published_at": published, "closing_at": closing, "status": status,
            "detail": {"tender_value": value} if value else None,
            "meta": {"state": state, "portal": portal, "kind": kind, "district": district}}


TENDERS = [
    _t("up:1", "Widening and strengthening of Bahraich Sirsia Tulsipur Road SH 158 Chainage 69.050 to 85.000 of Balrampur District",
       "Chief Engineer Devipatan (Gonda) Zone PWD Gonda", "Uttar Pradesh", value=695000000, district="BALRAMPUR"),
    _t("up:2", "Widening and strengthening of Bahraich Sirsia Tulsipur Road SH 158 Chainage 69.050 to 85.000 (2nd call)",
       "Chief Engineer Devipatan (Gonda) Zone PWD Gonda", "Uttar Pradesh", value=695000000, status="not_listed",
       closing="2026-10-01T15:00", published="2026-09-10T10:00"),
    _t("up:3", "Renewal of SH-21 from the house of Shri Ramjit Yadav to Tiraha", "PWD Unnao", "Uttar Pradesh"),
    _t("rj:4", "Strengthening of SH-37 km 10 to 20", "PWD Rajasthan", "Rajasthan", portal="rj"),  # not a decided state
    _t("up:5", "Consultancy for DPR of SH-99", "PWD Lucknow", "Uttar Pradesh", kind="consultancy"),
    _t("up:6", "Construction of road connecting village X to SH-84 junction on NH-27", "PWD Gonda", "Uttar Pradesh"),
    _t("up:7", "Construction of Elevated road between Chilla Elevated road to Sector-94 bund road) Noida",
       "New Okla Industrial Development Authority", "Uttar Pradesh", value=3427400000, district="Noida"),
    _t("up:8", "Constructio of Elevated road between Chilla Elevated road to bund road Sector-94) Noida",
       "New Okla Industrial Development Authority", "Uttar Pradesh", value=3427400000, district="Noida", status="not_listed"),
    _t("up:9", "Construction of flood Embankment (bund) from IIM Road to Mandir on Gomti River Lucknow",
       "Lucknow Development Authority", "Uttar Pradesh", value=747000000),
    _t("up:10", "Construction of CC road in Ward 4", "Nagar Palika Parishad Mau", "Uttar Pradesh", value=5000000),
    _t("mp:11", "SQC/Bridge/2/Dhar-1", "Madhya Pradesh Rural Road Development Authority", "Madhya Pradesh", value=920000000, portal="mp"),
    _t("rj:12", "Construction of Gopalpura Underpass from Triveni ROB side to Bhaskar Puliya, JDA Jaipur",
       "Jaipur Development Authority", "Rajasthan", value=460300000, portal="rj", district="Jaipur"),
]


def test_state_highway_works_from_tenders():
    ws = {w["rid"]: w for w in TW.candidates(TENDERS, hc.SH, {"tender_work_states": ["Uttar Pradesh", "Karnataka"]}, TODAY)}
    assert len(ws) == 2  # Rajasthan is not a decided state; a consultancy and a landmark mention make no work
    w = ws["tw:up-sh-158-km-69p05-85"]
    assert [t["tender_id"] for t in w["tenders"]] == ["up:1", "up:2"]  # the re-tender is the same stretch: one work
    assert (w["length_km"], w["value_cr"], w["tender_status"], w["districts"]) == (15.95, 69.5, "tender_out", ["Balrampur"])
    assert w["published"] == "2026-09-10" and w["sh_numbers"] == ["158"]
    other = next(x for k, x in ws.items() if k != w["rid"])
    assert "Ramjit" not in other["name"] and M in other["name"] and other["value_cr"] is None and other["length_km"] is None
    # an agency record that already covers the stretch: not created again
    agency_rows = {"kship:x": {"kind": "package", "states": ["Uttar Pradesh"], "sh_numbers": ["158"],
                               "name": "Bahraich - Tulsipur road km 60 to 80", "package_name": None}}
    assert TW.duplicate_of(w, agency_rows) == "kship:x"
    assert TW.duplicate_of(w, {"a:b": {**agency_rows["kship:x"], "name": "Gonda - Ayodhya km 0 to 10"}}) is None
    assert TW.duplicate_of(w, {"a:b": {**agency_rows["kship:x"], "states": ["Bihar"]}}) is None


def test_city_road_works_from_municipal_tenders_above_25_crore():
    ws = TW.candidates(TENDERS, hc.CR, {"major_min_cost_cr": 25}, TODAY)
    assert sorted(w["city"] for w in ws) == ["Jaipur", "Noida"]  # no flood bund, no small ward road, no rural-road authority
    noida = next(w for w in ws if w["city"] == "Noida")
    assert len(noida["tenders"]) == 2 and noida["value_cr"] == 342.74 and noida["tender_status"] == "tender_out"
    assert TW.is_municipal("Jaipur Development Authority", None) and not TW.is_municipal("Madhya Pradesh Rural Road Development Authority", None)
    assert not TW.is_municipal("Chief Engineer Devipatan (Gonda) Zone PWD Gonda", None)
    assert TW.tender_status({"status": "live", "closing_at": "2026-11-20T10:00"}, TODAY) == "bids_closed"


def test_tender_work_row_says_it_comes_from_a_tender():
    w = TW.candidates(TENDERS, hc.SH, {}, TODAY)
    w = next(x for x in w if x["rid"].startswith("tw:up-sh-158"))
    ag = {"key": TW.agency_key(w["org"]), "name": w["org"], "state": w["state"]}
    row = R.build_row(hc.SH, w["rid"], "work", [], ag, {"name": w["name"], "states": [w["state"]]}, TODAY)
    row.update({"status_key": "not_published", "stage": "tender", "from_tender": True, "tender_status": w["tender_status"]})
    assert row["contractor"] is None and row["work_start"] is None and row["physical_pct"] is None
    assert R._status_raw(row).startswith("from a tender notice: tender out")
    a = R._attrs({**row, "tenders_own": w["tenders"]}, {}, [])
    assert a["from_tender"] is True and a["tender_status"] == "tender_out" and len(a["tenders_own"]) == 2
    from infra_tracker.sources import sh_plain as hp
    r = {"status_key": "not_published", "agency": ag["key"], "attrs": {**a, "agency_name": w["org"], "tender_published": "2026-09-10"},
         "cost_cr": 69.5, "cost_inr": 695000000, "length_km": 15.95, "states": ["Uttar Pradesh"], "districts": ["Balrampur"]}
    c = hp.card(r, TODAY, usable=False)
    assert c["status"]["label"] == "Tender out" and c["status"]["from_tender"] and c["status"]["key"] == "not_published"
    assert c["what"]["text"].startswith("From a tender notice") and "Tendered by" in c["who"]["text"]
    assert c["cost"]["currency"] == "INR" and c["cost"]["basis_key"] == "tender_value" and "not a contract amount" in c["cost"]["text"]
    assert [f["flag"] for f in c["data_quality"]["flags"]] == ["from_tender"]


def test_curated_registry_entry_carries_only_sourced_facts():
    cfg = hc.load_config(hc.CR)
    p = next(x for x in hc.projects(cfg) if x["id"] == "atal-setu-mumbai-trans-harbour-link")
    assert all(f["url"].startswith("https://www.pib.gov.in/") and f.get("quote") for f in p["fact"])

    class NoDocs:
        def execute(self, *_a, **_k):
            return type("R", (), {"mappings": lambda s: s, "all": lambda s: [], "fetchall": lambda s: [], "__iter__": lambda s: iter([])})()
    facts = R.collect(NoDocs(), {**cfg, "page": []}, hc.CR)["mmrda:atal-setu-mumbai-trans-harbour-link"]
    for f in facts:
        f["quote_verified"] = None
    row = R.build_row(hc.CR, "mmrda:atal-setu-mumbai-trans-harbour-link", "work", facts, hc.agencies(cfg)["MMRDA"], p, TODAY)
    assert row["name"].startswith("Atal Setu") and row["status_key"] == "completed" and row["actual_completion"] == "2024-01-12"
    assert row["length_km"] == 21.8 and row["cost_inr"] == 178400000000 and row["structure"] == "sea_link"
    assert row["contractor"] is None and row["work_start"] is None and row["approved_date"] is None  # unknowns stay unknown


def test_export_gate_masks_tender_titles_and_keeps_the_short_marker():
    raw = "CC road from the house of Shri Vijay Bahadur Yadav to the main road"
    files = {
        "tenders/up.json": {"rows": [{"id": "up:1", "title": raw}]},
        "projects/p.json": {"name": "Road X", "tenders": [{"tender_id": "up:1", "title": raw}],
                            "milestones": {"steps": [{"key": "tenders", "items": [{"tender_id": "up:1", "title": f"road near {M} ke ghar"}]}]},
                            "facts": {"contractor": "M/s Ramesh Kumar"}},
        "sh/projects.min.json": {"rows": [{"id": "tw-up-1", "from_tender": True, "name": f"Renewal from the house of {M} to Tiraha"}]},
        "changes/recent.json": {"entries": [{"type": "tender", "tender": "up:1", "text": f"New tender: road from the house of {M} to …",
                                             "params": {"title": f"road from the house of {M} to …"}}]},
    }
    st = N.gate_files(files, [])
    want = f"CC road from the house of {M} to the main road"
    assert files["tenders/up.json"]["rows"][0]["title"] == want and st["titles"] == 2
    p = files["projects/p.json"]
    assert p["tenders"][0]["title"] == want and p["milestones"]["steps"][0]["items"][0]["title"] == f"road near {M} ke ghar"
    assert p["facts"]["contractor"] == N.PUBLIC_TEXT  # the contractor rule is unchanged
    assert files["sh/projects.min.json"]["rows"][0]["name"].count(M) == 1
    e = files["changes/recent.json"]["entries"][0]
    assert M in e["text"] and M in e["params"]["title"] and N.PUBLIC_TEXT not in json.dumps(files["changes/recent.json"])
    assert "Vijay" not in json.dumps(files)


def test_tender_work_milestones_show_only_the_tender_step():
    r = {"status_key": "not_published", "agency": "PWD", "attrs": {"from_tender": True, "facts": {}}}
    tenders = [{"id": "up:1", "tender_id": "up:1", "title": "Special repair of SH-21 km 4 to 9", "org": "PWD Unnao",
                "published": "2026-11-10", "closing_current": "2026-12-10", "status": "live", "url": "https://etender.up.nic.in/x",
                "est_cost_cr": 3.2}]
    block = RM.state_block(r, lambda s: s or "", today=TODAY, tenders=tenders)
    steps = {s["key"]: s for s in block["steps"]}
    assert steps["tenders"]["state"] == "done" and steps["tenders"]["items"][0]["tender_id"] == "up:1"
    assert steps["tenders"]["tier"] == "derived" and steps["tenders"]["items"][0]["url"].startswith("https://")
    for k in ("awarded", "works", "progress", "opened", "completion_certificate", "land", "clearances"):
        assert steps[k]["state"] == "unknown"  # nothing a tender does not show
    assert not milestones.check(block)


def test_tender_work_length_only_from_a_clean_chainage():
    assert TW.clean_km("Road SH 158 Chainage 69.050 to 85.000 of Balrampur District") == (69.05, 85.0)
    assert TW.clean_km("Improvements to SH-01 from km 379.68 to km 385.28. under CRIF funds") == (379.68, 385.28)
    assert TW.clean_km("Widening of Road SH 166 Ch 38 to 46350") is None  # the number runs on
    assert TW.clean_km("Road SH 146 Ch 41-330 to 48-000 in Distt Gorakhpur") is None  # one chainage, not a pair
    assert TW.clean_km("Renewal of SH-21 km 1 to 290") is None and TW.clean_km("Renewal of SH-21") is None


def test_stored_agency_rows_are_rechecked_against_the_names_rule():
    v = "Sri Durga Constructions, Mr. J. K. Tiwari"
    assert N.classify(v) == "individual"
    rows = [{"no": "W7", "name": "Road E to F", "contractor": v, "quote": f"| W7 | Road E to F | {v} | 12.0 | Completed |",
             "quotes": [f"| W7 | Road E to F | {v} | 13.5 |"]}]
    out, swaps = sp.rewithhold_rows(rows)
    assert out[0]["contractor"] is None and out[0]["contractor_withheld"] is True
    assert "Tiwari" not in json.dumps(out) and M in out[0]["quote"] and M in out[0]["quotes"][0] and swaps
    # and a row that slipped through is never turned into a contractor fact
    assert R._contractor({"contractor": v}) == (None, True)
    assert R._contractor({"contractor": "M/S RNS Infrastructure Ltd."}) == ("M/S RNS Infrastructure Ltd.", False)
    assert R._contractor({"contractor": None, "contractor_withheld": True}) == (None, True)


def test_backstop_cleans_a_contractor_change_in_version_history(tmp_path):
    p = tmp_path / "v.db"
    c = sqlite3.connect(p)
    c.executescript("create table registry_projects(id text primary key, agency text, name text, description text, corridor text,"
                    " contractor text, consultants text, status_raw text, attrs text, fingerprint text);"
                    "create table registry_project_versions(id text primary key, registry_id text, snapshot text, fingerprint text, changes text);")
    c.execute("insert into registry_project_versions values (?,?,?,?,?)",
              ("x#2", "x", json.dumps({"name": "Road"}), "fp",
               json.dumps([{"field": "contractor", "old": "K. Mohan Reddy", "new": None},
                           {"field": "status_key", "old": "a", "new": "b"}])))
    c.commit()
    c.close()
    st = names_redact.redact_db(p, log=lambda *_: None)
    assert st["registry_version_changes"] == 1
    c = sqlite3.connect(p)
    ch = json.loads(c.execute("select changes from registry_project_versions").fetchone()[0])
    assert ch[0]["old"] == M and ch[1] == {"field": "status_key", "old": "a", "new": "b"}
    c.close()


def test_clean_list_removes_the_cell_from_its_own_row_whatever_follows():
    """Found on stored lists (28-Nov): a name followed on its line by a word that reads like a company's
    ("... 4L Suresh Chand Bansal PIU Projects Division"), a one-word name, and a row whose serial number is printed
    on the same line in the list's text stayed in the quote and the text though the column was withheld."""
    rows = [{"contractor": "Suresh Chand Bansal", "project": "Road A to B",
             "quote": "7\nRoad A to B\n16 4.5 01-02-2025 9.10 EPC 4L Suresh Chand Bansal PIU Projects Division Bihar"},
            {"contractor": "Gurmeet", "project": "Bridge near Gurmeet Nagar",
             "quote": "1170\nBridge near Gurmeet Nagar (via NH-72) 07 1 21-07-2026 2.69 EPC 4L Gurmeet Uttarakhand"},
            {"contractor": "Mohan - Baldev", "project": "Road C", "quote": "9\nRoad C\nNH-34 43.5 EPC 2L/4L DPRMohan - Baldev Madhya Pradesh"}]
    text = ("7\nRoad A to B\n16 4.5 01-02-2025 9.10 EPC 4L Suresh Chand Bansal PIU Projects Division Bihar\n"
            "1170 Bridge near Gurmeet Nagar (via NH-72) 07 1 21-07-2026 2.69 EPC 4L Gurmeet Uttarakhand\n"
            "9\nRoad C\nNH-34 43.5 EPC 2L/4L DPRMohan - Baldev Madhya Pradesh\n")
    out, clean, n = N.clean_list(rows, text)
    assert n == 3 and all(r["contractor"] == M for r in out)
    assert "Bansal" not in clean and "Bansal" not in out[0]["quote"] and "PIU Projects Division Bihar" in clean
    assert clean.count("Gurmeet") == 1 and "Gurmeet Nagar" in clean and out[1]["quote"].endswith(f"4L {M} Uttarakhand")
    assert "Mohan" not in clean and "Baldev" not in clean
    for r in out:  # every quote line is still found in a line of the cleaned text
        assert all(any(ln in tl for tl in clean.split("\n")) for ln in r["quote"].split("\n") if ln.strip())
