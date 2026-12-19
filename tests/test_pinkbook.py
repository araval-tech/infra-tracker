"""The Railway Board's Pink Book 2024-25 (sources/pinkbook.py): reading the works pages (a fixture of two real pages
of South Eastern Railway's book, its embedded fonts taken out: pages 2 and 4 of 8_SER.pdf), the money columns in ₹
thousand, the plan heads, and the conservative 1:1 link to our rail projects."""

from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select

from infra_tracker import db
from infra_tracker.sources import pinkbook as P

FIX = Path(__file__).parent / "fixtures" / "pinkbook" / "ser-2024-25R-p2-p4.pdf"


@pytest.fixture(scope="module")
def parsed():
    return P.parse_pdf(FIX, "SER")


def test_money_in_thousands_indian_grouping():
    assert P.money_k("1751,77,54") == 17517754
    assert P.money_k("14064,02,88") == 140640288
    assert P.money_k("4,86,00") == 48600
    assert P.money_k("1") == 1
    assert P.money_k("-72,61") == -7261
    assert P.money_k("..") is None
    assert P.cr(17517754) == 1751.7754
    assert P._MONEY.match("2005,71,47") and not P._MONEY.match("2023-24") and not P._MONEY.match("12.3")


def test_worked_example_narayangarh_bhadrak(parsed):
    works, stats = parsed
    w = {x["item_no"]: x for x in works}["30"]
    assert w["title"] == "Narayangarh - Bhadrak - 3rd line (155 km)"
    assert (w["plan_head_no"], w["plan_head"], w["section"], w["length_km"]) == ("15", "Doubling", "works", 155.0)
    # three funding lines, as printed, summed: ₹1,866.31 crore sanctioned, ₹955.89 crore spent to 31-Mar-2023
    assert [ln["alloc"] for ln in w["lines"]] == ["Cap.", "EBR(IF)", "EBR(S)"]
    assert [ln["cost_k"] for ln in w["lines"]] == [1000000, 17517754, 145346]
    assert [ln["spent_k"] for ln in w["lines"]] == [5421463, 3992128, 145346]
    assert (w["cost_k"], w["spent_k"], w["outlay_prev_k"], w["outlay_k"]) == (18663100, 9558937, 3645700, 5500000)
    assert P.cr(w["cost_k"]) == 1866.31 and round(P.cr(w["spent_k"]), 2) == 955.89
    assert w["page"] == 2 and not w["pending_approval"]
    assert w["quote"].startswith("Cap. 100,00,00 542,14,63 364,57,00 550,00,00 | EBR(IF) 1751,77,54")


def test_headings_stages_flags_and_lumps(parsed):
    works, stats = parsed
    by = {x["item_no"]: x for x in works}
    # the lump lines ("Works costing below Rs.50 crore each", items 7 and 8) are not works
    assert "7" not in by and "8" not in by and stats["lumps"] == 2
    assert sorted(int(i) for i in by)[:8] == [1, 2, 3, 4, 5, 6, 9, 10]
    assert {by[i]["plan_head_no"] for i in "1234"} == {"11"} and by["9"]["plan_head_no"] == "14"
    assert by["1"]["stage"] == "in_progress"
    # "#": the money is spent only after due processes / mandatory approvals and sanctions
    assert by["5"]["pending_approval"] and by["5"]["title"] == "Namkum-Kandra (106 km)"
    assert by["6"]["pb_ref"] == "22/2019-20/NR"
    # the English title set with narrow word gaps is read word by word
    assert by["2"]["title"].startswith("Tamluk-Digha, Deshpran-Nandigram with material modification for Kanthi-Egra")
    # a title that names several lengths has none of its own
    assert by["2"]["length_km"] is None and by["3"]["length_km"] == 31.0


def test_heading_and_total_rules():
    assert P._heading("/ DOUBLING") == ("15", "Doubling")
    assert P._heading("- / LEASED ASSETS - PAYMENT OF CAPITAL COMPONENT")[0] == "22"
    assert P._heading("ROAD SAFETY WORKS-ROAD OVER/UNDER BRIDGES.")[0] == "30"
    # a title's last line ending in the same words is not a heading
    assert P._heading("Bahrahat(9.75 km)- new lines") is None
    assert P._GARBLED_TOTAL.search("जोड़ - र्ालू कायच / Total-Works in Progress")
    assert not P._GARBLED_TOTAL.search("ग्ल र् जोड़ों का िव़ीि़ीकरण आनि")  # "glued joints" is not a total
    assert P.spent_upto("2024-25R") == "2023-03-31"


def test_book_links_from_the_index_page():
    html = ('<a href="/railwayboard/uploads/directorate/finance_budget/PINK_BOOK_2024-25R/8_SER.pdf">x</a>'
            '<a href="/railwayboard/uploads/directorate/finance_budget/PINK_BOOK_2024-25R/1_CR.pdf">x</a>'
            '<a href="/railwayboard/uploads/directorate/finance_budget/Budget_2025-26/Other.pdf">x</a>')
    links = P.book_links(html)
    assert [(x["file_no"], x["code"]) for x in links] == [(1, "CR"), (8, "SER")]
    assert links[1]["url"] == ("https://ir.indianrailways.gov.in/railwayboard/uploads/directorate/finance_budget/"
                               "PINK_BOOK_2024-25R/8_SER.pdf")


def _rec(pid, name, kind, km, costs=(), zone=None):
    from infra_tracker.sources.rail_common import place_tokens
    return {"id": pid.replace("-", ":", 1), "public_id": pid, "name": name, "kind": kind, "km": km, "states": set(),
            "zone": zone, "body": None, "costs": list(costs), "tokens": [place_tokens(name)]}


def _work(title, head="15", code="SER", cost_k=18663100):
    return {"title": title, "plan_head_no": head, "plan_head": P.PLAN_HEAD_LABEL.get(head), "code": code,
            "cost_k": cost_k}


RECS = [_rec("rail-ser-narayangarh-bhadrak-3rd-line", "Narayangarh – Bhadrak 3rd line", "third_line", 153.0,
             (1866.31, 3425.32)),
        _rec("rail-ir-katni-singrauli-3rd-and-4th-line", "Katni – Singrauli 3rd and 4th line", "third_fourth_line", 251.0),
        _rec("rail-nr-una-hamirpur-new-line", "Una – Hamirpur new line", "new_line", 50.0, zone="NR")]


def test_link_only_what_fits_one_project():
    m = P.match_work(_work("Narayangarh - Bhadrak - 3rd line (155 km)"), RECS)
    assert (m["status"], m["public_id"]) == ("linked", "rail-ser-narayangarh-bhadrak-3rd-line")
    # under Doubling, a bare "Katni-Singrauli" is the doubling: never the 3rd and 4th line of the same places
    assert P.match_work(_work("Katni-Singrauli (261 km)", code="WCR", cost_k=None), RECS)["status"] == "held"
    # a project that names another zone is never linked to this book's work
    assert P.match_work(_work("Una-Hamirpur (50 km)", head="11", code="SER", cost_k=None), RECS)["status"] == "held"
    assert P.match_work(_work("Una-Hamirpur (50 km)", head="11", code="NR", cost_k=None), RECS)["status"] == "linked"
    # a cost far from ours (25 %) is not the same work
    assert P.match_work(_work("Narayangarh - Bhadrak - 3rd line (155 km)", cost_k=90000000), RECS)["status"] == "held"
    # track renewals, signalling, a production unit's works: not lines
    assert P.match_work(_work("Narayangarh - Bhadrak - TRR(P) - 30 km", head="31"), RECS)["status"] == "not_a_line"
    assert P.match_work(_work("Narayangarh - Bhadrak (155 km)", code="ICF"), RECS)["status"] == "not_a_line"
    assert P.match_work({**_work(""), "title": ""}, RECS)["status"] == "held"


def _engine_with_book(engine, works):
    P.ensure_tables(engine)
    with engine.begin() as conn:
        conn.execute(P.pinkbook_books.insert().values(
            id="2024-25R:SER", edition="2024-25R", year="2024-25", code="SER", unit="South Eastern Railway", file_no=8,
            url="https://ir.indianrailways.gov.in/railwayboard/uploads/directorate/finance_budget/PINK_BOOK_2024-25R/8_SER.pdf",
            pdf_sha256="x", pdf_bytes=1, last_modified="Wed, 14 Aug 2024 08:03:37 GMT", raw_path="x", pages=36,
            works=len(works), stats=db.dumps({"heads_checked": 20, "heads_matching": 20})))
        for i, w in enumerate(works, 1):
            conn.execute(P.pinkbook_works.insert().values(
                id=P.work_id("2024-25R:SER", str(i)), book_id="2024-25R:SER", edition="2024-25R", year="2024-25",
                code="SER", plan_head_no=w.get("head", "15"), plan_head="Doubling", item_no=str(i), section="works",
                stage="in_progress", pending_approval=False, title=w["title"], length_km=w.get("km"),
                cost_k=w.get("cost_k"), spent_k=w.get("spent_k"), outlay_prev_k=None, outlay_k=w.get("outlay_k"),
                spent_upto="2023-03-31", lines=db.dumps([]), page=4, quote="Cap. 1"))
        conn.execute(db.registry_projects.insert().values(
            id="rail:ser-narayangarh-bhadrak-3rd-line", public_id="rail-ser-narayangarh-bhadrak-3rd-line",
            agency="rail", native_id="ser-narayangarh-bhadrak-3rd-line", layer="rail_registry",
            name="Narayangarh – Bhadrak 3rd line",
            length_km=153.0, present=True, attrs=db.dumps({"kind": "third_line", "sanctioned_cost_inr": 18663100000}),
            first_seen="2026-11-09", last_seen="2026-12-19"))
    return engine


def test_link_holds_two_works_on_one_project_and_exports(engine):
    eng = _engine_with_book(engine, [
        {"title": "Narayangarh - Bhadrak - 3rd line (155 km)", "km": 155.0, "cost_k": 18663100, "spent_k": 9558937,
         "outlay_k": 5500000},
        {"title": "Andul-Baltikuri (7.25 km)", "km": 7.25, "cost_k": 614444, "spent_k": 948133, "outlay_k": 6600},
        {"title": "Sankrail - Freight terminal", "head": "16", "cost_k": 1541186}])
    res = P.link(eng, log=lambda *_: None)
    assert (res["linked"], res["held"]) == (1, 2)
    with eng.connect() as conn:
        by = {r["title"]: r for r in conn.execute(select(P.pinkbook_works)).mappings()}
    assert by["Narayangarh - Bhadrak - 3rd line (155 km)"]["public_id"] == "rail-ser-narayangarh-bhadrak-3rd-line"
    files = P.build_files(eng, date(2026, 12, 19), "2.46", rail_pages={"rail-ser-narayangarh-bhadrak-3rd-line"})
    ix, wk = files[P.INDEX_FILE], files[P.WORKS_FILE]
    assert ix["credit"] == ("Ministry of Railways (Railway Board), Works, Machinery & Rolling Stock Programme 2024-25 "
                            "(Pink Book)")
    assert ix["totals"]["works"] == 3 and ix["totals"]["linked"] == 1 and ix["totals"]["over"] == 1
    assert ix["totals"]["sanctioned_cr"] == round((18663100 + 614444 + 1541186) / 1e4, 4)
    assert ix["zones"][0]["url"].endswith("/8_SER.pdf") and ix["published"] == "2024-08-14"
    assert wk["cols"] == P.WORK_COLS and wk["count"] == 3
    row = dict(zip(wk["cols"], wk["rows"][0]))
    assert (row["cost_cr"], row["spent_cr"], row["project"]) == (1866.31, 955.8937, "rail-ser-narayangarh-bhadrak-3rd-line")
    # two works of the book on one project: neither is linked
    with eng.begin() as conn:
        conn.execute(P.pinkbook_works.update().where(P.pinkbook_works.c.item_no == "2").values(
            title="Narayangarh - Bhadrak - 3rd line (155 km) with extension", length_km=155.0, cost_k=18663100))
    assert P.link(eng, log=lambda *_: None)["linked"] == 0


def test_rail_card_block_lineage_and_source(engine):
    eng = _engine_with_book(engine, [
        {"title": "Narayangarh - Bhadrak - 3rd line (155 km)", "km": 155.0, "cost_k": 18663100, "spent_k": 9558937,
         "outlay_k": 5500000}])
    P.link(eng, log=lambda *_: None)
    files = {"rail/projects/rail-ser-narayangarh-bhadrak-3rd-line.json": {"id": "rail-ser-narayangarh-bhadrak-3rd-line",
                                                                         "cost_lineage": [], "sources": []},
             "rail/projects/rail-ir-other.json": {"id": "rail-ir-other", "cost_lineage": [], "sources": []}}
    assert P.attach_rail(files, eng) == {"rail_cards": 1}
    card = files["rail/projects/rail-ser-narayangarh-bhadrak-3rd-line.json"]
    pb = card["pink_book"]
    assert (pb["sanctioned_cr"], pb["spent_cr"], pb["spent_upto"], pb["outlay_cr"], pb["outlay_year"]) == (
        1866.31, 955.8937, "2023-03-31", 550.0, "2024-25")
    assert pb["url"].endswith("/8_SER.pdf") and pb["page"] == 4 and "Railway Board" in pb["credit"]
    assert card["cost_lineage"][0]["source"] == "rail_pinkbook" and card["cost_lineage"][0]["cost_cr"] == 1866.31
    assert card["sources"][0]["url"] == pb["url"] and card["sources"][0]["kind"] == "official"
    assert files["rail/projects/rail-ir-other.json"]["pink_book"] is None


def test_over_flag_skips_lease_payments():
    assert P._flags({"cost_k": 10, "spent_k": 20, "plan_head_no": "15"})["over"]
    assert not P._flags({"cost_k": 10, "spent_k": 20, "plan_head_no": "22"})["over"]
    assert P._flags({"cost_k": 10, "spent_k": None, "plan_head_no": "15"})["unspent"]
