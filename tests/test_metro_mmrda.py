"""MMRDA project pages (sources/metro_mmrda.py): kept tabs only, facts with quotes found in the stored text. The HTML
is a shortened copy of the structure of mmrda.maharashtra.gov.in/en/projects/transport/metro-line-2b/overview and
.../metro-line-9/overview (quicktabs: one tab pane per section), with invented notices in the tabs that must never be
read."""

import pytest
from sqlalchemy import select

from infra_tracker.sources import metro_catalogue as mc
from infra_tracker.sources import metro_extract as mx
from infra_tracker.sources import metro_mmrda as M
from infra_tracker.sources import metro_store as ms


def _page(panes: list[tuple[str, str, str]]) -> str:
    tabs = "".join(f'<li role="tab" aria-controls="qt-{i}" class="quicktabclass {cls}"><a href="#">{name}</a></li>'
                   for i, (cls, name, _) in enumerate(panes))
    body = "".join(f'<div id="qt-{i}" class="quicktabs-tabpage" role="tabpanel">{html}</div>'
                   for i, (_, _, html) in enumerate(panes))
    return f"<html><body><nav><a href='/x'>Menu</a></nav><ul>{tabs}</ul>{body}</body></html>"


LINE_2B = _page([
    ("overview", "Overview", "<h3>Mumbai Metro Line 2B (D.N. NAGAR - MANDALE)</h3><ul><li>Metro Line 2B from D N Nagar "
     "to Mandale is 23.643 km. long elevated corridor with 20 stations.</li><li>Inaugurated by Hon’ble Chief Minister "
     "Shri Example Person on 1st May 2026.</li></ul>"),
    ("project-features", "Project Features", "<table><tr><td>Length</td><td>23.643 km (Elevated)</td></tr>"
     "<tr><td>Stations</td><td>19 Nos. (All Elevated)</td></tr><tr><td>Project completion cost</td>"
     "<td>Rs. 10,986 Cr. (incl state taxes, 7.5% p.a escalation and IDC)</td></tr></table>"),
    ("present-status", "Present Status", "<p>Updates as on 31<sup>st</sup> August 2026</p><p>Phase I of Metro Line 2B "
     "(Mandale to Diamond Garden, 5.5 km with 5 stations): Operational from 07-April-2026.</p><table>"
     "<tr><th>Sr. No.</th><th>Name of Work</th><th>Status</th></tr><tr><td>1</td><td>Pile Cap</td><td>100 % completed"
     "</td></tr><tr><td>2</td><td>Pier Works</td><td>99% completed</td></tr></table>"),
    ("resettlement--rehabilitation", "Resettlement & Rehabilitation", "<p>Draft Annexure-II Example Nagar</p>"),
    ("pap-list", "PAP List", "<p>Structure related Households</p>"),
])
LINE_9 = _page([
    ("overview", "Overview", "<p>Metro Line 9 is extension of Line 7 and is 13.581 km long with 10 stations.</p>"),
    ("project-features", "Project Features", "<table><tr><td>Length</td><td>13.581 km</td></tr></table>"),
    ("present-status", "Present Status", "<p>Updates as on 31st August 2026</p><h4>Metro Line 7A</h4><h5>Elevated "
     "Station</h5><table><tr><td>16</td><td>Erection of T &amp; L Girder</td><td>74% Completed</td></tr></table>"
     "<h4>Metro Line 9</h4><h5>Elevated Viaduct</h5><table><tr><td>6</td><td>U-Girder Casting</td><td>99% Completed"
     "</td></tr><tr><td>7</td><td>Pier</td><td>100% Completed</td></tr></table>"),
])


def _facts(page, html):
    body = M.body_of(M.page_tabs(html))
    return body, mx.finalize(M.page_facts(page, body), {"title": "", "body": body})


def test_only_the_kept_tabs_are_stored_and_no_person_lines():
    body, _ = _facts({"line": "mmrda-line-2b"}, LINE_2B)
    assert "## Present Status" in body and "Pier Works | 99% completed" in body
    assert "Annexure" not in body and "Households" not in body and "Menu" not in body  # other tabs, navigation
    assert "Hon" not in body and "Example Person" not in body  # a line naming a person is dropped
    assert "Updates as on 31st August 2026" in body


def test_single_line_page_facts():
    _, facts = _facts({"line": "mmrda-line-2b"}, LINE_2B)
    assert all(f["verified"] for f in facts)
    got = {(f["field"]): f for f in facts if f["field"] != "works_progress"}
    assert got["length_km"]["value"] == {"number": 23.643} and got["stations"]["value"] == {"number": 19.0}
    assert got["cost"]["value"]["number"] == 10986.0 and got["cost"]["value"]["kind"] == "completion"
    assert "escalation" in got["cost"]["value"]["basis_text"]
    assert got["opened"]["value"] == {"date": "2026-04-07", "km": 5.5}
    assert got["status"]["value"] == {"text": "under_construction"} and got["status"]["as_of"] == "2026-08-31"
    assert got["status"]["quote"] == "2 | Pier Works | 99% completed"  # the first activity still under way
    works = [f for f in facts if f["field"] == "works_progress"]
    assert [(w["value"]["activity"], w["value"]["number"], w["as_of"]) for w in works] == [
        ("Pile Cap", 100.0, "2026-08-31"), ("Pier Works", 99.0, "2026-08-31")]
    assert not [f for f in facts if f["field"] == "progress_pct"]  # an activity's % is never the line's progress


def test_two_line_page_gives_section_facts_only():
    page = {"sections": {"Metro Line 7A": "mmrda-line-7a", "Metro Line 9": "mmrda-line-9"}}
    _, facts = _facts(page, LINE_9)
    assert not [f for f in facts if f["field"] in ("length_km", "stations", "cost")]  # combined figures: neither line's
    by = {}
    for f in facts:
        by.setdefault(f["subject"], []).append(f)
    assert {f["field"] for f in by["line:mmrda-line-7a"]} == {"works_progress", "status"}
    w9 = [f for f in by["line:mmrda-line-9"] if f["field"] == "works_progress"]
    assert [(f["value"]["group"], f["value"]["activity"], f["value"]["number"]) for f in w9] == [
        ("Elevated Viaduct", "U-Girder Casting", 99.0), ("Elevated Viaduct", "Pier", 100.0)]


def test_config_and_store(engine):
    cat = mc.load()
    pages = M.load_config()
    assert all(p["url"].startswith("https://mmrda.maharashtra.gov.in/en/projects/transport/") for p in pages)
    assert not [p["url"] for p in pages if "resettlement" in p["url"].lower() or "land" in p["url"].lower()]
    for p in pages:
        for lid in ([p["line"]] if p.get("line") else []) + list((p.get("sections") or {}).values()):
            assert lid in cat.lines
    ms.ensure_tables(engine)
    p = next(p for p in pages if p.get("line") == "mmrda-line-2b")
    body = M.body_of(M.page_tabs(LINE_2B))
    ms.store_doc(engine, source=M.SOURCE, kind="corp_page", key=p["url"], url=p["url"], title="MMRDA: Line 2B",
                 published_at="2026-08-31", body=body, meta={"own_extractor": M.EXTRACTOR})
    st = M.extract(engine, cat)
    assert st["facts"] == st["verified"] == 7
    with engine.connect() as conn:
        rows = conn.execute(select(ms.metro_facts.c.tier, ms.metro_facts.c.source, ms.metro_facts.c.extractor)).all()
    assert {tuple(r) for r in rows} == {("official", "corp", "mmrda")}
