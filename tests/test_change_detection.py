"""Two versions of one tender -> extension event; re-runs are idempotent."""

from conftest import fixture_text
from sqlalchemy import select

from infra_tracker import db
from infra_tracker.sources import cppp
from infra_tracker.sources.base import CrawlContext
from infra_tracker.sources.cppp_parse import parse_corrigendum_history, parse_tender_list

TITLE = "4L of Jagtial Karimnagar Section of NH 563 ... on DBFOT mode"


def _row(closing: str) -> dict:
    return {"tender_id": "2026_NHAI_283507_1", "title": TITLE, "ref_no": "TGDIV/4/ 2026", "published_at": "2026-07-09T17:15",
            "closing_at": closing, "opening_at": "2026-11-27T11:00", "org_chain": "National Highways Authority of India",
            "status": "live", "sno": 1, "href": "/x", "_flags": []}


def test_diff_detects_closing_extension():
    old = cppp.snapshot_of(_row("2026-10-29T11:00"), None, None)
    new = cppp.snapshot_of(_row("2026-11-26T11:00"), None, old)
    changes = cppp.diff_snapshots(old, new)
    assert [c["field"] for c in changes] == ["closing_at"]
    evs = cppp.change_events("2026_NHAI_283507_1", TITLE, changes, "2026-11-07T10:00:00+00:00")
    assert len(evs) == 1
    ev = evs[0]
    assert ev["event_type"] == "bid_due_extended"
    assert ev["data"]["delta_days"] == 28
    assert ev["stage"] == "tender" and ev["date_kind"] == "reported"


def test_first_detail_fetch_is_not_a_change():
    old = cppp.snapshot_of(_row("2026-11-26T11:00"), None, None)  # listing only
    new = cppp.snapshot_of(_row("2026-11-26T11:00"), {"corrigenda": [{"type": "Date", "title": "Corrigendum III"}],
                                                       "tender_value": 1}, old)
    assert cppp.diff_snapshots(old, new) == []


def test_new_corrigendum_and_delisting_events():
    a = cppp.snapshot_of(_row("2026-11-26T11:00"), {"corrigenda": [{"type": "Date", "title": "Corrigendum III"}]}, None)
    b = cppp.snapshot_of(_row("2026-11-26T11:00"), {"corrigenda": [{"type": "Date", "title": "Corrigendum III"},
                                                                    {"type": "Date", "title": "Corrigendum IV"}]}, a)
    evs = cppp.change_events("t", TITLE, cppp.diff_snapshots(a, b), "2026-11-08T00:00:00+00:00")
    assert [e["event_type"] for e in evs] == ["corrigendum_listed"]
    c = {**b, "status": "not_listed"}
    evs = cppp.change_events("t", TITLE, cppp.diff_snapshots(b, c), "2026-12-01T00:00:00+00:00")
    assert [e["event_type"] for e in evs] == ["tender_delisted"]


def test_history_events_chain():
    h = parse_corrigendum_history(fixture_text("cppp_corr_history_ie.html"))
    evs = cppp.history_events(h, "IE Services for 4Laning of Jagtial-Karimnagar Section of NH-563")
    ext = [e for e in evs if e["event_type"] == "bid_due_extended"]
    assert len(ext) == 12
    assert sum(e["data"]["delta_days"] for e in ext) == 350  # 18 Dec 2025 -> 3 Dec 2026
    orig = [e for e in evs if e["event_type"] == "bid_due_original"]
    assert orig and orig[0]["event_date"] == "2025-12-18T11:00"


def test_store_twice_emits_extension_once(engine):
    """End-to-end through the crawler's storage path with two listing versions."""
    src = cppp.CpppNhai()
    counts = {k: 0 for k in ("new_tenders", "new_versions")}

    def run(closing, observed):
        ctx = CrawlContext(run_id=observed, engine=engine, projects=[])
        with engine.connect() as conn:
            prev = conn.execute(select(db.tenders).where(db.tenders.c.tender_id == "2026_NHAI_283507_1")).first()
            vers = conn.execute(select(db.tender_versions).order_by(db.tender_versions.c.version)).fetchall()
        last = (vers[-1].version, db.loads(vers[-1].snapshot)) if vers else None
        src._store(ctx, _row(closing), None, [], last, prev, observed, counts)
        return ctx

    c1 = run("2026-10-29T11:00", "2026-10-20T00:00:00+00:00")
    assert any(e["event_type"] == "nit_published" for e in c1.new_events)
    c2 = run("2026-11-26T11:00", "2026-11-07T00:00:00+00:00")
    assert [e["event_type"] for e in c2.new_events if e["event_type"] == "bid_due_extended"] == ["bid_due_extended"]
    c3 = run("2026-11-26T11:00", "2026-11-08T00:00:00+00:00")  # unchanged re-run
    assert c3.new_events == [] and c3.changed_events == []
    with engine.connect() as conn:
        versions = conn.execute(select(db.tender_versions)).fetchall()
    assert len(versions) == 2


def test_listing_fixture_has_no_missing_ids():
    rows = parse_tender_list(fixture_text("cppp_nhai_listing.html"))
    assert len({r["tender_id"] for r in rows}) == len(rows)


def test_rerun_with_detail_reports_no_changes(engine):
    """Superseded-flag bookkeeping must not show up as a 'changed' event on every run."""
    src = cppp.CpppNhai()
    counts = {k: 0 for k in ("new_tenders", "new_versions")}
    detail = {"published_at": "2026-07-09T17:15", "bid_submission_end_at": "2026-11-26T11:00",
              "bid_opening_at": "2026-11-27T11:00", "bid_validity_days": 120, "period_days": 910, "corrigenda": []}

    def run(observed):
        ctx = CrawlContext(run_id=observed, engine=engine, projects=[])
        with engine.connect() as conn:
            prev = conn.execute(select(db.tenders).where(db.tenders.c.tender_id == "2026_NHAI_283507_1")).first()
            vers = conn.execute(select(db.tender_versions).order_by(db.tender_versions.c.version)).fetchall()
        last = (vers[-1].version, db.loads(vers[-1].snapshot)) if vers else None
        src._store(ctx, _row("2026-11-26T11:00"), dict(detail), [], last, prev, observed, counts)
        return ctx

    run("2026-11-07T00:00:00+00:00")
    again = run("2026-11-08T00:00:00+00:00")
    assert again.new_events == [] and again.changed_events == []
