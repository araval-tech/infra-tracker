"""Builder and agency pages (contract 2.21): which builders get a page, which names are one firm, and that no firm
named after a person is ever named (builders_export.py, agencies_export.py, config/builders.toml, names.reads_as_person)."""

import json
from datetime import date

import pytest

from infra_tracker import agencies_export as A
from infra_tracker import builders_export as B
from infra_tracker import names as N


def contract(name, *, agency="NHAI", status="building", km=10.0, cr=100.0, work="works", state="Punjab", late=None,
             id=None, src="nhai_mis"):
    return {"src": src, "agency": agency, "project": "Four-laning of a highway section", "id": id, "page": "p" if id else None,
            "status": status, "km": km, "cr": cr, "mode": "EPC", "work": work, "date": "2025-01-01",
            "states": [state], "url": "https://nhai.gov.in/x.pdf", "as_of": "2026-11-01", "contractor": name, "late": late}


def cfg(**over):
    c = B.load_config()
    c.update(over)
    return c


def build(contracts, **over):
    return B.build(contracts, cfg(**over), date(2026, 11, 30), lambda a: a.lower())


def slugs(res):
    return {r["slug"] for r in res["rows"]}


# ------------------------------------------------------------------------------------------------ the config file
def test_config_defaults_and_curated_firms():
    c = B.load_config()
    assert c["min_contracts"] == 3
    assert c["person_named_registered"] is False and c["builder_lateness"] is False  # both switches off by default
    assert "krishna" in c["common_words"]
    keys = [k for f in c["firms"] for k in f["match"]]
    assert len(keys) == len(set(keys)), "a spelling is listed under two firms"
    assert len({f["slug"] for f in c["firms"]}) == len(c["firms"])


# ------------------------------------------------------------------------------------------------ names
@pytest.mark.parametrize("a,b", [
    ("Dilip Buildcon Ltd.", "M/s Dilip Buildcon Limited, Bhopal"),
    ("Gawar Construction Limited", "M/S Gawar const Ltd"),
    ("G R Infraprojects Limited", "G.R. Infraprojects Pvt. Ltd."),
    ("KNR Constructions Limited", "M/s KNR Constn Ltd"),
    ("Patil Construction & Infrastructure Ltd.Pune", "M/S PATIL CONSTN. AND INFRA. PVT LTD"),
    ("Simplex Infrastructure Limited", "M/s Simplex Infrastructure Limited, Chennai."),
    ("ITD Cementation India Ltd", "M/S ITD Cementation India Limited"),
])
def test_spelling_variants_share_a_key(a, b):
    assert B.firm_key(a) == B.firm_key(b)


@pytest.mark.parametrize("a,b", [
    ("L&T", "Larsen & Toubro Ltd."),
    ("MEIL", "Megha Engineering and Infrastructure Ltd."),
    ("DBL", "Dilip Buildcon Ltd"),
    ("HCC", "Hindustan Construction Company Ltd."),
    ("Montecarlo Munger Mirzachauki 1 Highway Private Limited", "Montecarlo Ltd."),  # a project company (SPV)
    ("GR Varanasi Kolkata Highway Private Limited", "G R Infraprojects Limited"),
    ("IRB Kota Tollway Pvt Ltd", "IRB Infrastructure Developers Ltd."),
])
def test_curated_aliases_and_project_companies_join_their_firm(a, b):
    R = B.Resolver(B.load_config())
    assert R.resolve(a)[0] == R.resolve(b)[0] and R.resolve(a)[1] is not None


def test_project_company_needs_a_project_word_and_a_legal_word():
    R = B.Resolver(B.load_config())
    assert R.resolve("Montecarlo Highway")[1] is None  # no Ltd / Pvt: not a registered project company
    assert R.resolve("Ashoka Infra Developers Pvt Ltd")[1] is None  # "Developers" names no project company


CURATED = B.Resolver(B.load_config()).curated


@pytest.mark.parametrize("name,parts", [
    # one firm: "&" / "and" inside a firm's own name, a town or an address after it
    ("Megha Engineering and Infrastructure Ltd", ["Megha Engineering and Infrastructure Ltd"]),
    ("Megha Engineering & Infrastructures Ltd (MEIL)", ["Megha Engineering & Infrastructures Ltd (MEIL)"]),
    ("Prakash Asphaltings and Toll Highways (India) Ltd.", ["Prakash Asphaltings and Toll Highways (India) Ltd"]),
    ("Galfar Engineering & Contracting (India) Pvt. Ltd.", ["Galfar Engineering & Contracting (India) Pvt. Ltd"]),
    ("ECI Engineering & Constr. Co. Ltd.", ["ECI Engineering & Constr. Co. Ltd"]),
    ("Crescent EPC Projects & Technical Services Ltd.", ["Crescent EPC Projects & Technical Services Ltd"]),
    ("AECS Engineering & Geotechnical Services Pvt. Ltd.", ["AECS Engineering & Geotechnical Services Pvt. Ltd"]),
    ("M/s Larsen & Toubro Ltd, Mumbai", ["Larsen & Toubro Ltd"]),
    ("Patil Constructions & Infrastructure (P)Ltd", ["Patil Constructions & Infrastructure (P)Ltd"]),
    ("Ashoka Buildcon Ltd., Nashik", ["Ashoka Buildcon Ltd"]),
    ("Satish Aggarwal & Co", ["Satish Aggarwal & Co"]),
    ("M S Infraengineers Pvt Ltd Nuapada Chhaka, Madhupatana, Khapuria,Cuttaka -753010", ["M S Infraengineers Pvt Ltd"]),
    # joint ventures: every side a whole firm (a legal word, a known firm or abbreviation, a curated name)
    ("Adani Enterprises Ltd. and Prakash Asphaltings & Toll Highways (India) Ltd.",
     ["Adani Enterprises Ltd", "Prakash Asphaltings & Toll Highways (India) Ltd"]),
    ("Adani Enterprises Ltd & Prakash Asphaltings", ["Adani Enterprises Ltd", "Prakash Asphaltings"]),
    ("PD AGRAWAL INFRASTRUCTURE LIMITED - Prakash Asphaltings & Toll Highways (India) Ltd. (JV)",
     ["PD AGRAWAL INFRASTRUCTURE LIMITED", "Prakash Asphaltings & Toll Highways (India) Ltd"]),
    ("Dhaya Maju Infrastructure (Asia ) Sdn. Berhad - Crescent EPC Projects & Technical Services Ltd.",
     ["Dhaya Maju Infrastructure (Asia ) Sdn. Berhad", "Crescent EPC Projects & Technical Services Ltd"]),
    ("ECI Engineering & Constr. Co. Ltd.-SRM (Shri Ram Mehta) Contractors Pvt. Ltd. (JV)",
     ["ECI Engineering & Constr. Co. Ltd", "SRM (Shri Ram Mehta) Contractors Pvt. Ltd"]),
    ("Ramky Infratructure Ltd. - ECI Engineering & Constr. Co. Ltd. (JV)", ["Ramky Infratructure Ltd", "ECI Engineering & Constr. Co. Ltd"]),
    ("HCC - KEC (JV)", ["HCC", "KEC"]),
    ("Afcons & GRIL", ["Afcons", "GRIL"]),
    ("L&T & J Kumar", ["L&T", "J Kumar"]),
    ("E5 Infrastructure Pvt. Ltd - Gawar Construction (JV)", ["E5 Infrastructure Pvt. Ltd", "Gawar Construction"]),
    ("Megha Engineering and Infrastructure Ltd - KNR Constructions Ltd (JV)",
     ["Megha Engineering and Infrastructure Ltd", "KNR Constructions Ltd"]),
    # a declared joint venture whose other side is no whole firm: that side is a partner not named (None)
    ("Mukesh Trading Corporation - Khatkar Builders (JV)", ["Mukesh Trading Corporation", None]),
])
def test_parties(name, parts):
    assert B.parties(name, CURATED)[1] == parts


FRAGMENTS = ["Infrastructures Ltd", "Toll Highways (India) Ltd", "Constr. Co. Ltd", "Contracting (India) Pvt. Ltd",
             "Technical Services Ltd", "Geotechnical Services Pvt. Ltd"]


def test_no_fragment_becomes_a_builder():
    raw = ["Megha Engineering & Infrastructures Ltd", "Prakash Asphaltings and Toll Highways (India) Ltd.",
           "ECI Engineering & Constr. Co. Ltd.", "Galfar Engineering & Contracting (India) Pvt. Ltd.",
           "Crescent EPC Projects & Technical Services Ltd.", "AECS Engineering & Geotechnical Services Pvt. Ltd.",
           "Adani Enterprises Ltd. and Prakash Asphaltings & Toll Highways (India) Ltd."]
    res = build([contract(n) for n in raw for _ in range(3)])
    shown = {r["name"] for r in res["rows"]} | {v for r in res["rows"] for v in r["also_written"]}
    assert not shown & set(FRAGMENTS)
    assert not any(B.firm_key(f) in {B.firm_key(n) for n in shown} for f in FRAGMENTS)
    assert "Megha Engineering and Infrastructures Ltd" in shown and "Adani Enterprises Ltd" in shown


@pytest.mark.parametrize("a,b", [
    ("S&P lnfrastructure Developers Pvt. Ltd", "S&P Infrastructure Developers Pvt. Ltd"),  # lower-case L for I
    ("Skylark lnfra Engineering Pvt Ltd", "Skylark Infra Engg. Pvt. Ltd"),
    ("R&C Infraengineers Private Limited", "R&C Infra Engineers Pvt. Ltd"),
    ("SRM (Shri Ram Mehta) Contractors Pvt. Ltd", "SRM Contractors Limited"),
    ("G R Infraprojects Limited", "GR Infraprojects Ltd"),
    ("A K Shivhare Infrastructure Pvt Ltd", "AK Shivhare Infrastructure Pvt. Ltd"),
])
def test_more_spellings_share_a_key(a, b):
    assert B.firm_key(a) == B.firm_key(b)


def test_curated_afcon_and_brackets_dropped_from_names():
    R = B.Resolver(B.load_config())
    assert R.resolve("Afcon Infrastructure Ltd")[0] == R.resolve("Afcons Infrastructure Ltd")[0]
    assert R.resolve("SRM (Shri Ram Mehta) Contractors Pvt. Ltd")[0] == R.resolve("SRM Contractors Limited")[0]
    assert B.clean_name("SRM (Shri Ram Mehta) Contractors Pvt. Ltd") == "SRM Contractors Pvt. Ltd"
    assert B.clean_name("Sadbhav Engineering Pvt. Ltd. (Shreenathji Udaipur Tollway Pvt Ltd") == "Sadbhav Engineering Pvt. Ltd"
    assert B.clean_name("VRC Construction (India) Pvt Ltd") == "VRC Construction (India) Pvt Ltd"
    res = build([contract("ECI Engineering & Constr. Co. Ltd.-SRM (Shri Ram Mehta) Contractors Pvt. Ltd. (JV)")]
                + [contract("SRM Contractors Limited") for _ in range(3)])
    assert "Mehta" not in json.dumps(res)


def test_registered_spelling_is_the_name_shown():
    """'Khatkar Builders' and 'Khatkar Builders Pvt. Ltd.' are one key: the page shows the registered spelling."""
    res = build([contract("Khatkar Builders") for _ in range(2)] + [contract("Khatkar Builders Pvt. Ltd.")])
    assert res["rows"][0]["name"] == "Khatkar Builders Pvt. Ltd"


@pytest.mark.parametrize("name", [
    "Velji Ratna Sorathia Infra Pvt. Ltd", "Bhimji Velji Sorathia Construction Pvt. Ltd",
    "DP Jain & Co. Infrastructure Pvt.Ltd", "AK Shivhare Infrastructure Pvt. Ltd", "SP Singla Constructions Pvt. Ltd",
    "PD AGRAWAL INFRASTRUCTURE LIMITED",
    "Ram Kumar Construction", "Ram Kripal Singh Construction Pvt. Ltd", "Satish Aggarwal & Co",
    "K.G. Gupta Infrastructure Pvt. Ltd.", "J Kumar Infraprojects Ltd", "Mahavir Prasad Gupta & Sons",
    "Dineshchandra R. Agrawal Infracon Pvt. Ltd.", "V. K. Gupta & Associates", "S.P. Singla Construction Pvt. Ltd.",
    "XYZ Infra Pvt Ltd - Ramesh Kumar Construction (JV)",  # one partner of a joint venture
])
def test_reads_as_person(name):
    assert N.reads_as_person(name)


@pytest.mark.parametrize("name", [
    "Dilip Buildcon Ltd", "Gawar Construction Ltd", "G R Infraprojects Limited", "Larsen & Toubro Ltd.",
    "H.G. Infra Engineering Limited", "MKC Infrastructure Ltd.", "Megha Engineering and Infrastructure Ltd.",
    "Hindustan Construction Company", "Vijay Nirman Company Pvt Ltd", "Krishna Constructions", "Tata – Gülermak",
    "R.G.Buildwell Engineers Limited", "Welspun Enterprises Ltd. In consortium with Welspun Energy P. Ltd.",
    "Montecarlo Munger Mirzachauki 1 Highway Private Limited", "Rail Vikas Nigam Limited", "Dhingra Brothers (India)",
    "Singla constructions Limited", "PNC Rajasthan Highways Pvt Ltd", "IRB Kota Tollway Pvt Ltd",
    "SRM (Shri Ram Mehta) Contractors Pvt. Ltd",  # a company; the person in brackets is dropped (drop_paren_people)
])
def test_firm_names_that_do_not_read_as_a_person(name):
    assert not N.reads_as_person(name)


# ------------------------------------------------------------------------------------------------ who gets a page
def test_threshold_registered_and_common_names():
    cs = [contract("Abhinav Roadbuild Pvt Ltd") for _ in range(3)]           # registered, 3 contracts: a page
    cs += [contract("Zeta Highway Projects Pvt Ltd") for _ in range(2)]      # 2 contracts: below the threshold
    cs += [contract("Omkar Road Works") for _ in range(4)]                   # no Ltd / Pvt / LLP: not registered
    # "Krishna Constructions" in Punjab and "Krishna Construction Pvt Ltd" in Chhattisgarh are not shown as one firm
    cs += [contract("Krishna Constructions.", state="Punjab") for _ in range(3)]
    cs += [contract("Krishna Construction Pvt. Ltd", state="Chhattisgarh") for _ in range(3)]
    res = build(cs)
    assert slugs(res) == {"abhinav-roadbuild"}
    f = res["held_back"]["firms"]
    assert f["below_threshold"] == 1 and f["not_registered"] == 1 and f["common_name"] == 1
    assert not any("krishna" in r["slug"] for r in res["rows"])


def test_person_named_firms_are_counted_never_named():
    cs = [contract("Ram Kripal Singh Construction Pvt. Ltd") for _ in range(4)]
    cs += [contract("Satish Aggarwal & Co") for _ in range(4)]
    res = build(cs)
    assert res["rows"] == []
    assert res["held_back"]["firms"]["person_named"] == 2
    text = json.dumps(res)
    assert "Kripal" not in text and "Aggarwal" not in text
    # the switch lets a REGISTERED company named after a person have a page; a partnership firm stays out
    on = build(cs, person_named_registered=True)
    assert slugs(on) == {"ram-kripal-singh-construction"}


def test_joint_venture_credits_each_partner_and_names_no_person():
    cs = [contract("Abhinav Roadbuild Pvt Ltd") for _ in range(3)]
    cs += [contract("Bhoomi Infratech Pvt Ltd") for _ in range(2)]
    cs += [contract("Abhinav Roadbuild Pvt Ltd - Bhoomi Infratech Pvt Ltd (JV)")]
    cs += [contract("Abhinav Roadbuild Pvt Ltd - Ramesh Kumar Construction (JV)")]
    res = build(cs)
    rows = {r["slug"]: r for r in res["rows"]}
    assert set(rows) == {"abhinav-roadbuild", "bhoomi-infratech"}  # Bhoomi reaches 3 with its joint venture
    a = rows["abhinav-roadbuild"]
    assert a["contracts"] == 5 and a["jv"] == 2
    jv = [i for i in a["items"] if i["jv"]]
    assert sorted(i["partners_other"] for i in jv) == [0, 1]  # the person-named partner is a count, not a name
    assert "Ramesh" not in json.dumps(res)


def test_small_works_count_as_contracts_without_km_and_orders_apart():
    cs = [contract("Abhinav Roadbuild Pvt Ltd", km=20.0) for _ in range(2)]
    cs += [contract("Abhinav Roadbuild Pvt Ltd", km=None, work="small")]
    cs += [contract("Abhinav Roadbuild Pvt Ltd", km=None, work="order")]
    r = build(cs)["rows"][0]
    assert r["contracts"] == 3 and r["km"] == {"km": 40.0, "n": 2} and r["small"] == 1
    assert r["orders"]["n"] == 1


def test_builders_sorted_by_contract_count_and_terminations_listed():
    cs = [contract("Abhinav Roadbuild Pvt Ltd") for _ in range(3)]
    cs += [contract("Bhoomi Infratech Pvt Ltd") for _ in range(4)] + [contract("Bhoomi Infratech Pvt Ltd", status="cancelled")]
    res = build(cs)
    assert [r["slug"] for r in res["rows"]] == ["bhoomi-infratech", "abhinav-roadbuild"]
    b = res["rows"][0]
    assert len(b["terminated"]) == 1 and b["items"][b["terminated"][0]]["status"] == "cancelled"


def test_lateness_only_with_the_switch():
    cs = [contract("Abhinav Roadbuild Pvt Ltd", id=f"nhai-{i}", late=100 if i else 0) for i in range(3)]
    off = build(cs)["rows"][0]
    assert "late" not in off and all("late" not in i for i in off["items"])
    on = build(cs, builder_lateness=True)["rows"][0]
    assert on["late"] == {"late": 2, "of": 3}


def test_check_rejects_a_person_named_row(tmp_path, monkeypatch):
    res = build([contract("Abhinav Roadbuild Pvt Ltd") for _ in range(3)])
    body = {"contract_version": B.contract_version(), "generated_at": "x", "today": "2026-11-30",
            "sources": B.SOURCES, **res}
    (tmp_path / "builders").mkdir()
    (tmp_path / B.FILE).write_text(json.dumps(body), encoding="utf-8")
    assert B.check(tmp_path) == []
    body["rows"][0]["name"] = "Ram Kripal Singh Construction Pvt Ltd"
    (tmp_path / B.FILE).write_text(json.dumps(body), encoding="utf-8")
    assert any("does not read as a company" in e for e in B.check(tmp_path))


# ------------------------------------------------------------------------------------------------ agencies
def test_agency_buckets_lateness_and_tenders():
    ag = [{"slug": "nhai", "label": "NHAI", "long": "National Highways Authority of India", "kind": "road",
           "match": ["NHAI"], "tenders": [{"portal": "cppp", "org": "(?i)^national highways authority of india$"}]}]
    rows = [
        {"id": "a", "agency": "NHAI", "status": "under_construction", "late_by_days": 400, "length_km": 10, "cost_cr": 50, "states": ["Goa"]},
        {"id": "b", "agency": "NHAI", "status": "under_construction", "late_by_days": 0, "length_km": 5, "cost_cr": 20, "states": ["Goa"]},
        {"id": "c", "agency": "NHAI", "status": "terminated", "late_by_days": None, "length_km": None, "cost_cr": None, "states": []},
        {"id": "d", "agency": "MoRTH", "status": "not_published", "late_by_days": None, "length_km": 9, "cost_cr": None, "states": []},
    ]
    tenders = {"rows": [{"portal": "cppp", "org": "National Highways Authority of India", "status": "live", "extensions": 2,
                         "est_cost_cr": 10.0, "state": "Goa"},
                        {"portal": "cppp", "org": "National Highways Authority of India", "status": "closed"},
                        {"portal": "cppp", "org": "Ministry of Road Transport and Highways", "status": "live"}]}
    files = {"projects.min.json": {"rows": rows}, "tenders/goa.json": tenders, "tenders/index.json": {"today": "2026-11-30"},
             "index.json": {"source": {"label": "NHAI Data Lake", "url": "https://x"}, "freshness": {"nhai_datalake": {"last_snapshot_date": "2026-11-30"}}}}
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.executescript("create table award_rows (list_kind, report_month, loa_date, appointed_date, length_km, cost_cr, url, status_as_on);"
                       "create table nhidcl_reports (id, url, as_on); create table nhidcl_rows (report_id, status_key, scheduled_completion,"
                       " likely_completion, actual_completion, awarded_cr, tpc_cr);"
                       "create table registry_projects (agency, layer, source_updated_at);")
    out = A.build_files(conn, files, date(2026, 11, 30), ag)[A.FILE]
    r = out["rows"][0]
    assert r["records"] == 3 and r["by_status"] == {"building": 2, "cancelled": 1}
    assert r["late"]["late"] == 1 and r["late"]["of"] == 2 and r["late"]["median_days"] == 400
    assert r["tenders"]["seen"] == 2 and r["tenders"]["live"] == 1 and r["tenders"]["extended"] == 1
    assert r["terminated"] == [{"id": "c", "page": "p", "name": None}]
    assert r["sources"][0]["as_of"] == "2026-11-30"


def test_agencies_config_morth_counts_sourced_records_only_and_unique_keys():
    """MoRTH has a row (06-Dec-2026: the home page counted its works being built while /agencies/ left it out), with
    only the records that carry a published status: its 2016-18 records stay in the "older records" note."""
    ags = A.load()
    morth = next(a for a in ags if a["slug"] == "morth")
    assert morth.get("sourced_only") is True
    files = {"projects.min.json": {"rows": [
        {"id": "morth-paimana-1", "agency": "MoRTH", "status": "under_construction", "late_by_days": 10, "length_km": 5},
        {"id": "morth-52355", "agency": "MoRTH", "status": "not_published", "late_by_days": None, "length_km": 3}]}}
    assert [r["id"] for r in A._records(morth, files)] == ["morth-paimana-1"]
    keys = [(a["kind"], k) for a in ags for k in a["match"]]
    assert len(keys) == len(set(keys))
    assert len({a["slug"] for a in ags}) == len(ags)


def test_person_in_brackets_dropped_by_the_export_gate():
    out = N.sanitize_tree({"contractor": "SRM (Shri Ram Mehta) Contractors Pvt. Ltd",
                           "quote": "Contractor: SRM (Shri Ram Mehta) Contractors Pvt. Ltd, Assam"})
    assert out == {"contractor": "SRM Contractors Pvt. Ltd", "quote": "Contractor: SRM Contractors Pvt. Ltd, Assam"}
    assert N.drop_paren_people("VRC Construction (India) Pvt Ltd") == "VRC Construction (India) Pvt Ltd"


def test_joint_venture_value_counts_once():
    """05-Dec-2026: 24 JV contracts (Rs 11,928 crore) were added in full to every partner's value. A JV's value counts
    for a partner only at its published share (config [[jv_share]]); otherwise it is shown apart, never added."""
    cs = [contract("Abhinav Roadbuild Pvt Ltd", cr=100.0) for _ in range(3)]
    cs += [contract("Bhoomi Infratech Pvt Ltd", cr=50.0) for _ in range(2)]
    cs += [contract("Abhinav Roadbuild Pvt Ltd - Bhoomi Infratech Pvt Ltd (JV)", cr=1000.0)]
    rows = {r["slug"]: r for r in build(cs)["rows"]}
    a, b = rows["abhinav-roadbuild"], rows["bhoomi-infratech"]
    assert (a["value"]["cr"], a["value"]["jv_cr"], a["value"]["jv_n"]) == (300.0, 1000.0, 1)
    assert (b["value"]["cr"], b["value"]["jv_cr"]) == (100.0, 1000.0)
    shares = [{"firm": "abhinav-roadbuild", "project": "four-laning", "share": 0.26, "source": "https://x"}]
    rows = {r["slug"]: r for r in build(cs, jv_shares=shares)["rows"]}
    a = rows["abhinav-roadbuild"]
    jv = next(i for i in a["items"] if i["jv"])
    assert (jv["share"], jv["cr_own"]) == (0.26, 260.0) and a["value"]["cr"] == 560.0 and a["value"]["jv_cr"] is None
    # the partner with no published share still does not add it
    assert rows["bhoomi-infratech"]["value"]["cr"] == 100.0


def test_hcc_share_is_configured_from_its_own_statement():
    c = B.load_config()
    hcc = [j for j in c["jv_shares"] if j["firm"] == "hindustan-construction"]
    assert hcc and hcc[0]["share"] == 0.26 and "hccindia.com" in hcc[0]["source"]


def test_metro_package_listed_twice_counts_once():
    """CMRL lists CP08 (Rs 1,143.52 crore) twice, its reference punctuated two ways: one contract for L&T."""
    pk = {"rows": [{"award_id": "a1", "ref": None, "title": "CONSTRUCTION OF ELEVATED VIADUCT (APPROXIMATE LENGTH -10KM)",
                    "value_cr": 1143.52, "award_date": None, "contractor": "M/S LARSEN AND TOUBRO LIMITED", "corp": "CMRL",
                    "lines": ["metro-cmrl-line-3"], "source": {"tier": "official", "url": "https://x"}},
                   {"award_id": "a2", "ref": None, "title": "CONSTRUCTION OF ELEVATED VIADUCT (APPROXIMATE LENGTH -10KM)",
                    "value_cr": 1143.52, "award_date": None, "contractor": "M/s Larsen & Toubro Limited", "corp": "CMRL",
                    "lines": ["metro-cmrl-line-3"], "source": {"tier": "official", "url": "https://x"}}]}
    from collections import Counter
    left = Counter()
    out = B._metro({"metro/packages.json": pk}, [], left)
    assert len(out) == 1 and left["duplicate_listing"] == 1
