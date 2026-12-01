"""IHMCL's list of NH fee plazas (sources/ihmcl_plazas.py): page link, table rows, plaza -> package, the `tolling`
event. Rows are copied from the edition of 07-07-2026 (https://ihmcl.co.in/wp-content/uploads/2026/07/
NH-Fee-Plazas-5.pdf); the registry is the fixture of test_corridors (Vadodara-Mumbai Expressway packages)."""

import json

from sqlalchemy import select

from infra_tracker import corridors as C
from infra_tracker import enrich_extract as X, enrich_store as es
from infra_tracker.sources import ihmcl_plazas as P
from infra_tracker.sources.award_link import Link

from test_corridors import load_fixture

HEADER = ["S. No.", "NETC Plaza Code", "Fee Plaza Name", "State", "District", "Section of Highway",
          "National Highway", "PIU", "NHAI Regional Office"]
ROWS = [
    ["1", "536901", "Dehgam Toll Plaza", "Gujarat", "Bharuch", "Vadodara Mumbai Expressway (Kim to Ankleshwar) "
     "Phase IA Pkg V", "NE-4", "Bharuch", "Gandhinagar"],
    ["2", "536902", "Somewhere Plaza", "Gujarat", "Kutch", "Foo - Bar section", "999", "Bhuj", "Gandhinagar"],
]
URL = "https://ihmcl.co.in/wp-content/uploads/2026/07/NH-Fee-Plazas-5.pdf"
KIM = "nhai-n-01001-10001-gj"


class _Page:
    def __init__(self, tables):
        self._t = tables

    def extract_tables(self):
        return self._t


class _Pdf:
    def __init__(self, pages):
        self.pages = pages

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _fake_pdf(monkeypatch, rows):
    import pdfplumber
    title = ["National Highway (NH) Fee Plazas", None, None, None, None, None, None, None, None]
    monkeypatch.setattr(pdfplumber, "open", lambda *_a, **_k: _Pdf([_Page([[title, HEADER, *rows]])]))


def test_page_link_and_edition_date():
    html = ('<a href="https://ihmcl.co.in/wp-content/uploads/2026/10/ANNUAL-REPORT-2025-26.pdf">AR</a>'
            '<a href="/wp-content/uploads/2026/07/NH-Fee-Plazas-5.pdf">List</a>')
    assert P.plaza_links(html) == [URL]
    assert P.edition_date(URL, "Tue, 07 Jul 2026 07:47:09 GMT", "2026-11-26") == ("2026-07-07", "last_modified")
    assert P.edition_date(URL, None, "2026-11-26") == ("2026-07-01", "url_month")
    assert P.nh_of("48 (old NH-8)") == {"48", "8"} and P.nh_of("22 & 21") == {"22", "21"}
    assert P.state_of("Panjab") == "Punjab" and P.state_of("TAMIL NADU") == "Tamil Nadu"


def test_confirm_needs_the_package_pinned():
    ok = Link("x", "project", 0.8, "accepted", ["NH-19", "places: Barwa Adda, Panagarh"])
    assert P.confirm("Barwa adda- Panagarh", ok, "Barwa Adda (Km. 398.240) to Panagarh (Km. 521.120)")[0] == "accepted"
    # one end only in the package's name: the linker's word match is not enough
    assert P.confirm("Biswanath Chariali to Gohpur", ok, "Baihata Chariali to Mission Chariali section")[0] == "weak"
    # a whole expressway named, no package / km: pins no package
    st, why = P.confirm("Delhi- Vadodara Mumbai Expressway NE-4 in the state of Madhya Pradesh", ok,
                        "Delhi-Vadodara Expressway Madhya Pradesh section pkg-25")
    assert st == "weak" and "whole expressway" in why
    km = Link("x", "project", 0.85, "accepted", ["NH-46", "km overlap 100% (0–51.4 vs 0–125.38)"])
    assert P.confirm("Gwalior Shivpuri NH46 (Ch 0.000 to Ch 51.400)", km, "4L Gwalior-Shivpuri section")[0] == "accepted"


def test_ingest_link_publish(engine, monkeypatch):
    load_fixture(engine)
    C.rebuild(engine, log=lambda *_: None)
    P.ensure_tables(engine)
    _fake_pdf(monkeypatch, ROWS)
    res = P.ingest_pdf(engine, URL, b"%PDF-fake", last_modified="Tue, 07 Jul 2026 07:47:09 GMT", log=lambda *_: None)
    assert res["rows"] == 2 and res["edition_date"] == "2026-07-07"
    out = P.link_and_publish(engine, log=lambda *_: None)
    with engine.connect() as conn:
        rows = {r.netc_code: r for r in conn.execute(select(P.ihmcl_plazas))}
        ev = [dict(r) for r in conn.execute(select(es.enrich_events).where(
            es.enrich_events.c.extractor == P.EXTRACTOR)).mappings()]
    assert (rows["536901"].match, rows["536901"].entity_id) == ("accepted", KIM)
    assert rows["536902"].match == "unlinked" and rows["536902"].unlinked_reason
    assert out["published_events"] == 1 and len(ev) == 1
    e = ev[0]
    assert (e["entity_id"], e["event_type"], e["date_kind"], e["event_date"]) == (KIM, "tolling", "reported", "2026-07-07")
    assert e["confidence"] == 0.9 and e["quote_verified"] and e["source"] == "ihmcl" and e["source_url"] == URL
    assert e["title"] == "Fee plaza listed on this stretch: Dehgam Toll Plaza"
    data = json.loads(e["data"])
    assert data["kind"] == "opened_evidence" and data["netc_code"] == "536901" and data["first_listed"] == "2026-07-07"
    # a tolling event is evidence: it is not one of the event types that say a road opened, and the LLM never emits it
    assert X.STAGE["tolling"] == "completion" and "tolling" not in X.LLM_EVENT_TYPES
    from infra_tracker import audit
    assert "tolling" not in audit.OPEN_EVENT_TYPES
    # the registry row is untouched
    from infra_tracker import db
    with engine.connect() as conn:
        st = conn.execute(select(db.registry_projects.c.status_key).where(
            db.registry_projects.c.public_id == KIM)).scalar()
    assert st == "open_to_traffic"
