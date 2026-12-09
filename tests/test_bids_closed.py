"""Issue #65: a tender whose closing date has passed on the run date is closed ("Bids closed" on the site), whatever
status its source last gave (the GePNIC portals' copies stay "live" since the captcha of 24-Nov-2026); no closing
date: open only when published in the last 90 days; an award, lowest bid or re-tender still comes first on a project's
tender history. The status, the counts (index, states, districts, agencies) and the history outcome all follow the
run date passed to the export, never a fixed one (tender_status.py)."""

from __future__ import annotations

from datetime import date

import pytest

from infra_tracker import db, tender_export, tender_history
from infra_tracker.sources import sh_tender_works
from infra_tracker.tender_status import UNDATED_OPEN_DAYS, bids_closed, is_open, row_status, undated_old

NHAI = "National Highways Authority of India"
RUN = date(2026, 12, 9)


@pytest.mark.parametrize("status,closing,published,expected", [
    ("live", "2026-12-08T15:00", "2026-11-01", "closed"),  # frozen copy, closing date passed: bids closed
    ("live", "2026-12-09T11:00", "2026-11-01", "live"),    # closes today: still open
    ("live", "2026-12-20", None, "live"),
    ("not_listed", "2026-12-20", "2026-11-01", "closed"),  # delisted by its source before its date: closed
    ("closed", "2027-01-05", "2026-12-01", "closed"),
    ("live", None, "2026-10-01", "live"),                  # no closing date, published 69 days ago
    ("live", None, "2026-09-01", "closed"),                # ... 99 days ago
    ("live", None, None, "closed"),                        # no date at all
    ("live", "", "2026-12-01", "live"),
])
def test_row_status(status, closing, published, expected):
    assert row_status(status, closing, published, RUN) == expected


def test_the_run_date_decides():
    assert bids_closed("2026-12-08", RUN) and not bids_closed("2026-12-09", RUN) and not bids_closed(None, RUN)
    assert is_open("live", "2026-12-08", None, date(2026, 12, 8)) and not is_open("live", "2026-12-08", None, RUN)
    assert UNDATED_OPEN_DAYS == 90
    assert not undated_old(None, "2026-09-10", RUN) and undated_old(None, "2026-09-09", RUN)


def _tender(conn, tid, title, *, status="live", closing="2026-12-20T15:00", published="2026-11-10T10:00",
            state="Gujarat", source="cppp", portal="cppp", last_seen="2026-11-28T01:00:00+00:00"):
    conn.execute(db.tenders.insert().values(
        tender_id=tid, source=source, org=NHAI, org_chain=NHAI + "||PIU Ahmedabad", title=title, status=status,
        published_at=published, closing_at=closing, first_seen_at="2026-11-10T01:00:00+00:00", last_seen_at=last_seen,
        current_version=1))
    conn.execute(db.tender_meta.insert().values(
        tender_id=tid, portal=portal, native_id=tid, org_unit=NHAI, org_decision="include", sector="road",
        kind="works", mode="other", state=state, district="Ahmadabad", rules_version="t"))


def _seed(engine):
    with engine.begin() as conn:
        _tender(conn, "2026_NHAI_1_1", "Repair of NH-47 near Bavla", closing="2026-12-02T15:00")   # frozen, passed
        _tender(conn, "2026_NHAI_2_1", "Widening of NH-47 near Sanand", closing="2026-12-22T15:00")  # open
        _tender(conn, "2026_NHAI_3_1", "Road safety works on NH-48 near Vadodara", closing="2026-11-30T15:00",
                state="Gujarat")  # frozen, passed
        _tender(conn, "2026_NHAI_4_1", "Signage on NH-47", status="not_listed", closing="2026-12-15T15:00")  # delisted
        _tender(conn, "2026_NHAI_5_1", "Pavement repair on NH-48", closing=None, published="2026-11-20T10:00")  # undated


def test_export_rows_and_counts_follow_the_run_date(engine):
    _seed(engine)
    with engine.connect() as conn:
        rows, _ = tender_export.build_rows(conn, RUN)
        before, _ = tender_export.build_rows(conn, date(2026, 11, 28))  # the day the portal was last read
    st = {r["_tid"]: r["status"] for r in rows}
    assert st == {"2026_NHAI_1_1": "closed", "2026_NHAI_2_1": "live", "2026_NHAI_3_1": "closed",
                  "2026_NHAI_4_1": "closed", "2026_NHAI_5_1": "live"}
    closed = {r["_tid"]: r for r in rows if r["status"] == "closed"}
    assert closed["2026_NHAI_1_1"]["closing_current"] == "2026-12-02T15:00"  # the closing date stays on the row
    assert {r["_tid"] for r in before if r["status"] == "live"} == {"2026_NHAI_1_1", "2026_NHAI_2_1",
                                                                       "2026_NHAI_3_1", "2026_NHAI_5_1"}
    files = tender_export.build(engine, today=RUN)
    idx = files["tenders/index.json"]
    assert idx["today"] == "2026-12-09" and idx["totals"]["live"] == 2 and idx["totals"]["tenders"] == 5
    gj = next(s for s in idx["states"] if s["name"] == "Gujarat")
    assert gj["live"] == 2 and sum(d["live"] for d in gj["districts"]) == 2  # the state and district tiles agree
    assert tender_export.build(engine, today=date(2026, 11, 28))["tenders/index.json"]["totals"]["live"] == 4


def test_agency_page_counts_only_open_tenders(engine):
    from infra_tracker import agencies_export

    _seed(engine)
    files = tender_export.build(engine, today=RUN)
    rows = agencies_export._tender_rows(files)
    nhai = {"tenders": [{"portal": "cppp", "org": "(?i)^national highways authority of india$"}]}
    got = agencies_export._tenders(nhai, rows, RUN.isoformat())
    assert (got["seen"], got["live"]) == (5, 2)


def test_history_says_bids_closed_and_an_award_comes_first():
    def row(i, title, closing, status="live", published="2026-11-01"):
        return {"id": f"cppp-{i}", "tender_id": str(i), "title": title, "published": published,
                "closing_current": closing, "status": status, "portal": "cppp", "url": "https://etenders.gov.in/x"}

    # status as the export gives it (row_status on the run date): a frozen "live" copy past its date is "closed"
    tenders = [row(1, "Widening of the Bavla Sanand section of NH-47", "2026-12-02T15:00", "closed"),
               row(2, "Repair of the Dholka bridge on NH-47", "2026-12-22T15:00"),
               row(3, "Delisted signage tender on NH-47", "2026-12-15T15:00", "closed"),
               row(4, "Construction of the Godhra bypass on NH-47", "2026-11-20T15:00", "closed")]
    curated = [{"id": "curated-1", "type": "award", "date": "2026-12-05", "claim": "Godhra bypass awarded",
                "contractor": "Example Infra Ltd", "amount_cr": 120.0, "source_url": "https://example.org/award",
                "publisher": "Example News"}]
    hist = {e["id"]: e for e in tender_history.project_history(tenders, [], curated, RUN)}
    assert hist["cppp-1"]["outcome"] == {"key": "bids_closed", "date": "2026-12-02"}
    assert hist["cppp-2"]["outcome"] == {"key": "open", "date": "2026-12-22"}
    assert hist["cppp-3"]["outcome"] == {"key": "closed", "date": "2026-12-15"}  # delisted before its date
    assert hist["cppp-4"]["outcome"]["key"] == "awarded"  # the award wins over "bids closed"
    # a later call of the same work: re-tendered wins over "bids closed" too
    again = tender_history.project_history(
        [row(5, "Strengthening of the Kheda section of NH-48", "2026-10-01", "closed", "2026-09-01"),
         row(6, "Strengthening of the Kheda section of NH-48 (2nd Call)", "2026-12-20", "live", "2026-11-15")],
        [], [], RUN)
    assert {e["id"]: e["outcome"]["key"] for e in again} == {"cppp-5": "retendered", "cppp-6": "open"}


def test_history_label_of_an_agency_website():
    assert tender_history._portal_label("nhai_web") == "NHAI website"
    assert tender_history._portal_label("cppp") == "CPPP etenders.gov.in"
    assert tender_history._portal_label("xx") == "XX eProcurement portal"


def test_state_highway_tender_works_use_the_same_rule():
    assert sh_tender_works.tender_status({"status": "live", "closing_at": "2026-12-08"}, RUN) == "bids_closed"
    assert sh_tender_works.tender_status({"status": "live", "closing_at": "2026-12-09"}, RUN) == "tender_out"
    assert sh_tender_works.tender_status({"status": "live", "closing_at": None, "published_at": "2026-06-01"},
                                         RUN) == "bids_closed"
