"""NHAI's monthly "Completed & PCC/PCOD Issue" list (sources/nhai_completed.py).

The fixture follows the layout of the real list (pypdf text of OandM_PCC_mis_November_2026-OCT2026.pdf, status as on
01-Nov-2026): row 3 is copied from it; row 1 is a row of the same shape for the Delhi–Vadodara Pkg-10 of the
Dholera / VME registry fixture (shown there as under construction); row 2 is a way-side-amenity contract."""

from sqlalchemy import select

from infra_tracker import corridors as C
from infra_tracker import db
from infra_tracker import enrich_store as es
from infra_tracker.sources import nhai_completed as NC

from conftest import fixture_text
from test_corridors import load_fixture

PKG10 = "nhai-n-01001-03008-rj"
URL = "https://nhai.gov.in/nhai/sites/default/files/mix_file/OandM_PCC_mis_November_2026-OCT2026.pdf"


def test_parse_rows():
    p = NC.parse_text(fixture_text("nhai_completed_excerpt.txt"))
    assert p["status_as_on"] == "2026-11-01" and [r["sr_no"] for r in p["rows"]] == [1, 2, 3]
    r1, r2, r3 = p["rows"]
    assert (r1["nh"], r1["length_km"], r1["loa_date"], r1["appointed_date"], r1["parse_quality"]) == (
        "148N", 26.45, "2020-06-15", "2021-01-01", "full")
    assert r1["contractor"] == "Example Infra Projects Pvt. Ltd." and r1["states"] == ["Rajasthan"]
    assert (r1["km_from"], r1["km_to"], r1["package_no"]) == (292.95, 319.4, 10)
    assert r3["contractor"] == "SPL CCCL (JV)" and r3["states"] == ["Andhra Pradesh"]
    assert NC.not_works(r2["project"]) and not NC.not_works(r1["project"])
    assert NC.not_works("Tolling, Operation, Maintenance & Transfer of Chichra–Kharagpur")
    assert NC.not_works("Routine Maintenance of 2-Lane with Paved Shoulders of Aligarh")
    assert not NC.not_works("Construction Operation and Maintenance of 2L bi-directional tunnel")


def test_completed_links():
    links = [{"kind": "completed", "report_month": "2026-10", "url": "a.pdf"},
             {"kind": "completed", "report_month": "2026-09", "url": "b.pdf"},
             {"kind": "awarded_not_started", "report_month": "2026-10", "url": "c.pdf"}]
    assert [l["url"] for l in NC.completed_links(links)] == ["a.pdf"]
    assert [l["url"] for l in NC.completed_links(links, months=2)] == ["a.pdf", "b.pdf"]


def test_link_publish_first_listing(engine):
    load_fixture(engine)
    C.rebuild(engine, log=lambda *_: None)
    NC.ensure_tables(engine)
    text = fixture_text("nhai_completed_excerpt.txt")
    head, rest = text.split("\n1\nDelhi-Vadodara", 1)
    rest = rest[rest.index("\n2\n"):].replace("\n2\n", "\n1\n", 1).replace("\n3\n", "\n2\n", 1)
    earlier = (head + rest).replace("Status as on 01-Nov-2026", "Status as on 01-Oct-2026")  # Pkg-10 not yet listed
    NC.store_list(engine, {"url": URL.replace("November", "October"), "report_month": "2026-09"}, earlier, sha="s9")
    NC.store_list(engine, {"url": URL, "report_month": "2026-10"}, text, sha="s10")
    out = NC.link_and_publish(engine, log=lambda *_: None)
    with engine.connect() as conn:
        rows = {r.sr_no: r for r in conn.execute(select(NC.nhai_completed_rows).where(
            NC.nhai_completed_rows.c.doc_sha == "s10"))}
        ev = [dict(r) for r in conn.execute(select(es.enrich_events).where(
            es.enrich_events.c.extractor == NC.SOURCE)).mappings()]
    assert rows[1].entity_id == PKG10 and rows[1].link_status == "accepted" and rows[1].not_works is None
    assert rows[2].not_works  # the amenity contract is never the package's completion
    pk = [e for e in ev if e["entity_id"] == PKG10]
    assert len(pk) == 1 and out["packages_with_evidence"] == 1
    e = pk[0]
    assert (e["event_type"], e["date_kind"], e["event_date"], e["date_basis"]) == (
        "completion", "reported", "2026-11-01", "document_date")
    assert e["confidence"] == 0.9 and e["quote_verified"] and e["source_url"] == URL
    assert '"absent_in": "2026-10-01"' in e["data"]  # not in the October list: completed in October 2026
    s = NC.summary(engine)
    assert s["packages_with_evidence"] == 1 and s["shown_not_done"] == 1


def test_an_operation_contract_row_is_its_award_not_a_completion(engine):
    load_fixture(engine)
    C.rebuild(engine, log=lambda *_: None)
    NC.ensure_tables(engine)
    text = fixture_text("nhai_completed_excerpt.txt").replace("\nDelhi-Vadodara Greenfield Alignment (NH-148N) (Pkg-10)",
                                                             "\nOperation and Maintenance of Delhi-Vadodara Greenfield "
                                                             "Alignment (NH-148N) (Pkg-10)")
    NC.store_list(engine, {"url": URL, "report_month": "2026-10"}, text, sha="s10")

    def published(**values):
        with engine.begin() as conn:
            conn.execute(db.registry_projects.update().where(db.registry_projects.c.public_id == PKG10).values(**values))
        NC.link_and_publish(engine, log=lambda *_: None)
        with engine.connect() as conn:
            return sorted((r.event_type, r.event_date, r.date_kind) for r in conn.execute(select(es.enrich_events).where(
                es.enrich_events.c.extractor == NC.SOURCE, es.enrich_events.c.entity_id == PKG10)))

    assert published(loa_date="2020-06-16", appointed_date=None) == []  # another date: not shown to be this contract
    assert published(loa_date="2020-06-15", appointed_date="2021-01-01") == [
        ("appointed_date", "2021-01-01", "actual"), ("award", "2020-06-15", "actual")]
