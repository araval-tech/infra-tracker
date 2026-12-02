"""Metro packages from stock-exchange filings and The Metro Rail Guy's contract tables, beside the official ones
(sources/metro_package_sources.py; config/metro_packages.toml). Offline: synthetic page texts."""

import pytest
from sqlalchemy import select

from infra_tracker import builders_export, names
from infra_tracker.sources import metro_catalogue as mc
from infra_tracker.sources import metro_package_sources as ps
from infra_tracker.sources import metro_packages as mp
from infra_tracker.sources import metro_store as ms

PAGE = {"url": "https://themetrorailguy.com/example-metro/", "system": "kanpur-metro",
        "lines": ["upmrc-kanpur-line-1", "upmrc-kanpur-line-2"],
        "rules": [{"match": "Agriculture College", "lines": ["upmrc-kanpur-line-2"]}, {"match": "Naubasta", "lines": []}]}
TEXT = """Example Metro
Contractors List
Contract | | Contractor
GC : General Consultant | | Example JV
KNPCC-12 : Construction of 4.3 km viaduct and 5 stations at Agriculture College | | Ceigall India Ltd. (CIL)
KNPCC-20 : Construction of viaduct at Naubasta | | Example Infra Ltd.
KNPAGRS-01 : Supply of 201 standard gauge cars (rolling stock) including maintenance | | Alstom Transport
KNPAGT-1 : Supply of 17,700 MT Head Hardened Rails | | East Metals AG
KNPE-9 : Third Rail Traction System | | Sterling Wilson is lowest bidder
KNPT-9 : Ballastless track | | Q.Z. Agarwal
Package 5 : Lifts
Lot-1 | | Johnson Lifts Pvt. Ltd. ( 3 firms had bid )
Click on News below
KNPE-10 : Signalling | | After The Table Ltd.
"""
POST = {"id": "p1", "url": PAGE["url"], "text": TEXT, "modified": "2025-09-13T10:00:00"}


@pytest.fixture(scope="module")
def cat():
    return mc.load()


def test_contract_table_becomes_packages(cat):
    left = {}
    rows = {r["code"]: r for r in ps.from_specialist(cat, PAGE, POST, {}, left)}
    assert set(rows) == {"KNPCC-12", "KNPAGRS-01", "KNPT-9", "PKG-5"}
    a = rows["KNPCC-12"]
    assert (a["kind"], a["status"], a["contractor"], a["lines"]) == (
        "civil", "awarded", "Ceigall India Ltd. (CIL)", ["upmrc-kanpur-line-2"])
    assert a["source"] == {"source": "tmrg", "tier": "specialist", "url": PAGE["url"], "fact_id": None,
                           "date": "2025-09-13",
                           "quote": "KNPCC-12 : Construction of 4.3 km viaduct and 5 stations at | Ceigall India Ltd. (CIL)"}
    assert len(a["source"]["quote"].split()) <= ps.MAX_QUOTE + 1 and a["value_inr"] is None and a["award_date"] is None
    # trains that name no line are on every line of the page, at project scope; the cell's remark is not the contractor
    assert (rows["KNPAGRS-01"]["kind"], rows["KNPAGRS-01"]["scope"]) == ("rolling_stock", "project")
    assert rows["PKG-5"]["contractor"] == "Johnson Lifts Pvt. Ltd."
    # a name that may be a person's is withheld, in the quote too
    assert rows["KNPT-9"]["contractor"] == names.MARKER and "Agarwal" not in str(rows["KNPT-9"])
    # consultancy and supplies; a bidder who is not a contractor; a row the config keeps off every line
    assert left == {"routine": 2, "not_awarded": 1, "no_line": 1}


def test_one_cell_per_line_table_and_code_in_its_own_column():
    paired = "Contract\nContractor\nKC-02 : Viaduct & 6 stations\nLarsen & Toubro\nKC-11 : Depot\nMcNally Bharat\nKochi Metro History: Key Dates\nx"
    assert [(r["parts"], r["contractor"]) for r in ps.contract_rows(paired)] == [
        (["KC-02 : Viaduct & 6 stations"], "Larsen & Toubro"), (["KC-11 : Depot"], "McNally Bharat")]
    r = ps.contract_rows("Contract | | Details | | Contractor\nC1 | | 6.472 km viaduct | | DSC Limited")[0]
    assert ps.split_code(r["parts"], r["coded"]) == ("C1", "6.472 km viaduct")


@pytest.mark.parametrize("label,code", [
    ("DC-04 : Sangam Vihar to Saket", "DC-04"),
    ("Package 3 Lot-1 : Duhai – Modi Nagar North", "PKG-3 Lot-1"),
    ("Civil Package C-05 (Reach 1A & 2A) : Six stations", "C-05"),
    ("Package Phase 2A/P1/60(A) : 9.859 km viaduct", "Phase 2A/P1/60(A)"),
    ("Package PH 2A – A1: Finishing", "PH 2A – A1"),
    ("Purple Line’s Reach 1A: Construction of a viaduct", None),
    ("Rolling Stock", None),
])
def test_codes(label, code):
    assert ps.split_code([label])[0] == code


@pytest.mark.parametrize("cell,who", [
    ("Larsen & Toubro (L&T)", "Larsen & Toubro (L&T)"),
    ("GR Infraprojects (contract to Simplex Infrastructures terminated in 2021)", "GR Infraprojects"),
    ("Simplex Infrastructures Ltd. (contract terminated in Jan 2020 )", None),
    ("Tender Cancelled – DRA Infracon was the only bidder", None),
    ("Rail Vikas Nigam Ltd (RVNL) ( only 1 bid received from RVNL )", None),
    ("8 Bids Received in June 2025", None), ("Winner Unknown", None), ("Contract Awarded", None),
])
def test_only_a_plainly_named_contractor(cell, who):
    assert ps.awarded_to(cell) == who


@pytest.mark.parametrize("work,kind", [
    ("Sangam Vihar to Sarita Vihar Depot, 6.981 km underground section", "civil"),
    ("Khapri Depot – New Airport (At-Grade – 4.5 km)", "civil"),
    ("Ballastless track including supply of fastening system", "track"),
    ("Supply of Standard Gauge UIC 60 Turnouts", None),
    ("Independent Safety Assessor (ISA)", None),
])
def test_kinds(work, kind):
    assert ps.contract_kind(work) == kind


def _row(code, lines, contractor="A Ltd.", tier="specialist", url="u1", title="t"):
    return {"id": f"{tier}:{code}:{url}:{title}", "system": "s", "code": code, "lines": lines, "contractor": contractor,
            "title": title, "award_date": None, "published_at": None, "value_cr": None, "value_kind": None, "scope": "line",
            "incl_gst": None, "source": {"source": "tmrg" if tier == "specialist" else tier, "tier": tier, "url": url}}


def test_combine_keeps_every_source_of_a_package():
    official = [_row("PKG-5B", ["l1"], "Official Ltd.", "official")]
    extra = [_row("Package 5B", ["l1"], "Other Ltd."), _row("CA-1", ["l2"], tier="filing", contractor="Filer Ltd."),
             _row("CA-01", ["l2"], "TMRG Ltd."), _row("PKG-5B", ["l9"]), _row("16A", ["l2"], url="u2", title="Lot E1"),
             _row("16A", ["l2"], "B Ltd.", url="u2", title="Lot E2"), _row("MRS1", ["l1"], url="u3"), _row("MRS1", ["l2"], url="u4")]
    out = ps.combine(official, extra)
    by = {(p["code"], p["source"]["tier"], p["title"]): p for p in out}
    assert [a["contractor"] for a in by[("PKG-5B", "official", "t")]["also"]] == ["Other Ltd."]  # both are shown
    assert [a["contractor"] for a in by[("CA-1", "filing", "t")]["also"]] == ["TMRG Ltd."]  # the filing comes first
    assert by[("PKG-5B", "specialist", "t")]["also"] == []  # the same code on another line is another package
    assert ("16A", "specialist", "Lot E1") in by and ("16A", "specialist", "Lot E2") in by  # two lots of one page
    assert by[("MRS1", "specialist", "t")]["lines"] == ["l1", "l2"] and len(out) == 6


def test_filing_package_needs_its_words(cat):
    entry = {"url": "https://example.com/loa.pdf", "tier": "filing", "source": "exchange_filing", "date": "2025-07-11",
             "system": "mumbai-metro", "lines": ["mmrda-line-6"], "kind": "systems", "code": "CA-233", "title": "Power",
             "contractor": "Example Limited", "value_inr": 22690000000,
             "quotes": ["awarded the work for CA-233", "Contract value Rs. 2269 Crore approx."]}
    assert ps.validate({"package": [entry]}, cat) == []
    assert ps.validate({"package": [{**entry, "value_inr": 1}]}, cat) and ps.validate({"package": [{**entry, "code": "CA-9"}]}, cat)
    text = "has awarded the\n work for CA-233, Line 6. Contract value Rs. 2269 Crore approx. (excluding GST)"
    (row,) = ps.from_curated([entry], lambda u: text)
    assert (row["value_cr"], row["source"]["tier"], row["source"]["quote"]) == (
        2269.0, "filing", "awarded the work for CA-233 … Contract value Rs. 2269 Crore approx.")
    left = {}
    assert ps.from_curated([entry], lambda u: "another document", left) == [] and left == {"unverified": 1}


def test_a_news_post_gives_a_package_only_while_its_words_stand_and_within_the_quote_limit(engine, cat):
    from infra_tracker.sources.tmrg_fetch import tmrg_posts
    ms.ensure_tables(engine)
    tmrg_posts.create(engine, checkfirst=True)
    entry = {"url": "https://themetrorailguy.com/2020/08/26/example/", "tier": "specialist", "source": "tmrg",
             "date": "2020-08-26", "system": "kolkata-metro", "lines": ["kolkata-purple-line"], "kind": "depot",
             "title": "Construction of Joka Depot", "contractor": "Example Engineering Ltd.", "value_inr": 3508900000,
             "quotes": ["awarded Example Engineering Ltd. with a Rs. 350.89 crore contract to construct Joka Depot"]}
    assert ps.validate({"package": [entry]}, cat) == []
    long = {**entry, "quotes": [entry["quotes"][0] + " and several more words here"]}
    assert any("quoted words" in e for e in ps.validate({"package": [long]}, cat))
    cfg, left = {"package": [entry]}, {}
    with engine.begin() as conn:
        assert ps.load(conn, cat, {}, cfg, left) == [] and left == {"unverified": 1}  # the post is not stored
        vals = {c.name: (None if c.nullable else "") for c in tmrg_posts.columns}
        conn.execute(tmrg_posts.insert().values({**vals, "id": "9", "url": entry["url"],
                                                 "text": "RVNL on Tuesday " + entry["quotes"][0] + " of Line-3."}))
        (row,) = ps.load(conn, cat, {}, cfg, {})
        assert (row["source"]["tier"], row["value_cr"], row["lines"]) == ("specialist", 350.89, ["kolkata-purple-line"])
        conn.execute(tmrg_posts.update().values(text="the post was rewritten"))
        left = {}
        assert ps.load(conn, cat, {}, cfg, left) == [] and left == {"unverified": 1}


def test_shipped_config_is_valid(cat):
    assert ps.validate(ps.load_config(), cat) == []


def test_tender_rules_give_another_citys_tender_its_system(cat):
    t = {"tender_id": "x:1", "org": "Delhi Metro Rail Corporation Limited", "ref_no": "PT-06", "status": "live", "detail": {},
         "title": "Installation of Ballastless Track for Line- 02 Corridor (Patna Station to Malahi Pakri) of Patna Metro Rail Project."}
    (row,) = mp.from_tenders(cat, [t], {}, {}, ps.load_config()["tender"])
    assert (row["system"], row["lines"], row["kind"]) == ("patna-metro", ["pmrcl-blue-line"], "track")
    assert mp.from_tenders(cat, [t], {}, {}) == []  # no rule, no link: nothing to tie it to


def test_load_reads_stored_pages_and_builders_count_only_official(engine, cat):
    from infra_tracker.sources.tmrg_fetch import tmrg_posts
    ms.ensure_tables(engine)
    tmrg_posts.create(engine, checkfirst=True)
    page = next(p for p in ps.load_config()["page"] if p["system"] == "kochi-metro" and p["lines"] == ["kmrl-phase-2"])
    cols = {c.name: None for c in tmrg_posts.columns}
    row = {**cols, "id": "1", "url": page["url"], "kind": "page", "title": "Kochi", "modified": "2026-02-01",
           "text": "Contract | | Contractor\nKBC-3 : Elevated Viaduct and 10 Stations | | Afcons Infrastructure"}
    with engine.begin() as conn:
        conn.execute(tmrg_posts.insert().values({k: v if v is not None or tmrg_posts.c[k].nullable else "" for k, v in row.items()}))
        assert conn.execute(select(tmrg_posts.c.url)).first()
        (p,) = mp.load(conn, cat)
    assert (p["code"], p["lines"], p["source"]["tier"], p["also"]) == ("KBC-3", ["kmrl-phase-2"], "specialist", [])
    out = []
    from collections import Counter
    builders_export._metro({"metro/packages.json": {"rows": [p]}}, out, Counter())
    assert out == []
