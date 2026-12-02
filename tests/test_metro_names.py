"""Withheld names in the metro export: withheld in one row, so in no field of any row. Invented names, no network."""

import json
from datetime import date

import pytest

from infra_tracker import names
from infra_tracker.sources import metro_catalogue as mc
from infra_tracker.sources import metro_export as mx_export
from infra_tracker.sources import metro_names as mn
from infra_tracker.sources import metro_package_sources as more
from infra_tracker.sources import metro_registry as mr
from infra_tracker.sources import metro_store as ms

RAW = "M/s Zavrik Tolmadex (Quorbel)"  # the corporation's cell: the name rule withholds it
FIRM = "Zavrik Tolmadex & Sons"  # the same firm as another source writes it: a company word, so the rule shows it
JV = "Zavrik Tolmadex - Orbital Rail Infra Limited (JV)"
SECRET = ("zavrik", "tolmadex", "quorbel")
URL = "https://www.gujaratmetrorail.com/awarded-tenders/"


@pytest.fixture(scope="module")
def cat():
    return mc.load()


@pytest.fixture
def meng(engine):
    ms.ensure_tables(engine)
    return engine


def _award(conn, fid, cell, stored, ref, text, line="line:gmrc-ahd-phase-2-mahatma-mandir"):
    conn.execute(ms.metro_facts.insert().values(
        id=fid, subject=line, field="award", doc_id="aw", source="corp_tenders", tier="official", source_url=URL,
        value=json.dumps({"contractor": stored, "text": text, "ref_no": ref, "date": "2022-12-28",
                          "date_kind": "Work Order Date", "amount_inr": None, "project": None}),
        as_of="2022-12-28", published_at="2026-11-25", quote=f"1 | {text} | {ref} | {cell} | 28.12.2022",
        verified=True, mapping="line", extractor="rule", confidence=0.95, created_at="2026-11-25"))


def _also(contractor, quote):
    return {"contractor": contractor, "title": f"Depot buildings by {contractor}", "award_date": None, "value_cr": None,
            "value_kind": None, "incl_gst": None,
            "source": {"source": "tmrg", "tier": "specialist", "url": "https://themetrorailguy.com/x/", "fact_id": None,
                       "date": "2026-11-25", "quote": quote}}


def _pkg(pid, contractor, line, also=(), **kw):
    return {"id": pid, "code": None, "kind": "depot", "status": "awarded", "title": "Depot buildings", "ref_no": None,
            "contractor": contractor, "award_date": None, "award_date_kind": None, "value_inr": None, "value_cr": None,
            "value_kind": None, "incl_gst": None, "value_note": None, "system": "ahmedabad-metro", "project": None,
            "lines": [line], "scope": "line", "attached_by": "corridor", "award_id": None, "tender_id": None,
            "published_at": None, "closing_at": None, "also": list(also),
            "source": {"source": "tmrg", "tier": "specialist", "url": "https://themetrorailguy.com/x/", "fact_id": None,
                       "date": "2026-11-25", "quote": f"Depot buildings | {contractor}"}, **kw}


def test_the_rule_shows_one_spelling_and_withholds_the_other():
    assert names.classify(RAW) == "individual" and names.classify(FIRM) == "company" and names.classify(JV) == "company"


def test_withheld_name_is_in_no_field_of_any_exported_file(meng, cat, monkeypatch):
    """Fails when a withheld contractor's name appears anywhere else in the same export: `also`, its quote, another
    row's contractor, a joint venture in the awards list, a title, or a milestone."""
    line = "gmrc-ahd-phase-2-mahatma-mandir"
    work = "Construction of 7.553 kms elevated viaduct and 7 nos. of stations from Sector-1 to Mahatma Mandir"
    with meng.begin() as conn:
        _award(conn, "a0", "M/s Builder Ltd", "M/s Builder Ltd", "GMRC/CONS/PKG-C0/PH-2/2022", work)
        _award(conn, "a1", RAW, mn.SENTINEL, "GMRC/CONS/PKG-C3/PH-2/2022", work)
        _award(conn, "a2", JV, JV, "GMRC/CONS/PKG-C4/PH-2/2022", work)
        _award(conn, "a3", f"M/s Plain Infra Ltd for {FIRM}", "M/s Plain Infra Ltd", "GMRC/CONS/PKG-C5/PH-2/2022",
               f"{work}, balance work of {FIRM}")

    def specialist(conn, cat, stations, cfg=None, left=None, held=None):
        return [_pkg("tmrg:1", FIRM, line)]
    monkeypatch.setattr(more, "load", specialist)
    monkeypatch.setattr(more, "combine", lambda packages, extra: [
        {**p, "also": [_also(FIRM, f"Depot buildings | {FIRM}")] if p["id"] == "award:a1" else []} for p in packages] + list(extra))
    mr.snapshot(meng, cat, today=date(2026, 11, 25), log=lambda *a: None)
    files = mx_export.build(meng, today=date(2026, 11, 25), cat=cat)
    for rel, obj in files.items():
        if isinstance(obj, (bytes, bytearray)):
            continue
        text = json.dumps(obj, ensure_ascii=False).lower()
        for word in SECRET[:2]:
            assert word not in text, f"a withheld name's word is in {rel}"
    rows = {p["id"]: p for p in files["metro/packages.json"]["rows"]}
    assert rows["award:a1"]["contractor"] == names.MARKER
    assert [a["contractor"] for a in rows["award:a1"]["also"]] == [names.MARKER]
    assert rows["award:a1"]["also"][0]["source"]["quote"] == "Depot buildings"
    assert rows["tmrg:1"]["contractor"] == names.MARKER and rows["tmrg:1"]["source"]["quote"] == "Depot buildings"
    aw = {x["id"]: x for x in files["metro/awards.json"]["rows"]}
    assert aw["a2"]["contractor"] == names.MARKER and aw["a0"]["contractor"] == "M/s Builder Ltd"
    assert aw["a3"]["contractor"] == "M/s Plain Infra Ltd"  # only the name inside its text goes


def test_company_partner_and_known_firm_stay_shown():
    held = mn.Held([RAW])
    assert held.matches(JV) and held.matches(FIRM) and held.matches("m/s ZAVRIK TOLMADEX and Sons Pvt Ltd")
    assert not held.matches("Orbital Rail Infra Limited") and not held.matches("M/s Larsen & Toubro Limited")
    assert not mn.Held(["Larsen & Toubro"]).keys  # a known firm's trade name is never searched for
    p = _pkg("x", FIRM, "l")
    a = [{"contractor": "Orbital Rail Infra Limited"}, {"contractor": JV}]
    mn.withhold([p], a, held)
    assert p["contractor"] == names.MARKER and a[0]["contractor"] == "Orbital Rail Infra Limited"
    assert a[1]["contractor"] == names.MARKER


def test_another_source_statement_of_a_withheld_package_is_withheld():
    p = _pkg("x", mn.SENTINEL, "l", [_also("Unrelated Spelling Infra Ltd", "Depot buildings | Unrelated Spelling Infra Ltd")])
    mn.withhold([p], [], mn.Held())
    assert p["also"][0]["contractor"] == names.MARKER and p["also"][0]["source"]["quote"] == "Depot buildings"


def test_protected_place_and_line_names_are_never_scrubbed():
    held = mn.Held(["M/s Silaichak Hazari"], protect="Silaichak Hazari station")
    assert held.scrub("from Silaichak Hazari to Sector 1") == "from Silaichak Hazari to Sector 1"
    assert mn.Held(["M/s Silaichak Hazari"]).scrub("by Silaichak  Hazari Co") == f"by {names.MARKER} Co"


def test_links_are_left_as_they_are():
    held = mn.Held([RAW])
    out = mn.scrub_tree({"url": "https://x.example/zavrik-tolmadex", "title": "Zavrik-Tolmadex depot"}, held)
    assert out == {"url": "https://x.example/zavrik-tolmadex", "title": f"{names.MARKER} depot"}


def test_first_word_spelled_differently_is_still_the_same_firm():
    held = mn.Held(["M/s QTR Zavrikel Sharma (Zorbel)"])
    p = _pkg("x", "ZTR Zavrikel Sharma & Sons", "l")
    mn.withhold([p], [], held)
    assert p["contractor"] == names.MARKER and p["source"]["quote"] == "Depot buildings"
    assert not held.matches("Sharma Infra Projects Pvt Ltd")  # one shared word is not the firm


def test_same_leading_words_with_another_ending_is_the_same_firm():
    held = mn.Held(["M/s Zavrikel Tolmadex Quorbel"])
    assert held.matches("Zavrikel Tolmadex Vexing Pvt Ltd") and held.matches("Plain Infra Ltd, Zavrikel Tolmadex Vexing LLP")
    assert held.scrub("by Zavrikel Tolmadex Vexing") == f"by {names.MARKER} Vexing"
    assert not held.matches("Tolmadex Vexing Pvt Ltd")
    assert mn.Held(["M/s Zavrikel Consulting"]).matches("Zavrikel Consulting Vexing Pvt Ltd")


def test_statement_of_a_withheld_package_that_shares_a_name_word_is_searched_for_elsewhere():
    # the official cell and the specialist cell share only one long word
    held = mn.Held(["M/s Tolmadexo Vinter"])
    a = _pkg("x", mn.SENTINEL, "l", [_also("Vinter Quorbelson", "Depot buildings | Vinter Quorbelson")])
    other = _pkg("y", "Vinter Quorbelson Private Limited", "l")
    mn.withhold([a, other], [], held)
    assert a["also"][0]["contractor"] == names.MARKER and other["contractor"] == names.MARKER
