"""Whether a tender is still open for bids, on the run date (issue #65, contract 2.38).

A tender whose closing date has passed is closed ("Bids closed" on the site), whatever status its source last gave:
the GePNIC portals are behind a captcha since 24-Nov-2026, so their copies stay "live" as they were last read (about
6,200 of the 8,205 tenders the site showed as live on 09-Dec-2026 had a closing date in the past); an agency's own
list keeps old notices too. A tender with no closing date is open only when it was published in the last
UNDATED_OPEN_DAYS days (sources/state_tender_pages.py stores the same rule). A source that says the tender left its
list (not_listed, closed) keeps it closed whatever the dates. Award, cancellation and result outcomes are decided
elsewhere (tender_history.py) and come before "bids closed".

`today` is the run date (the export's `today`, IST), never a fixed date.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
UNDATED_OPEN_DAYS = 90


def run_day() -> date:
    """Today in India: the run date of an export or a crawl."""
    return datetime.now(IST).date()


def _day(v) -> str:
    return (v.isoformat() if isinstance(v, date) else str(v or ""))[:10]


def bids_closed(closing, today: date) -> bool:
    """The closing date (a day, or a day and time) is before the run date."""
    c = _day(closing)
    return bool(c) and c < today.isoformat()


def undated_old(closing, published, today: date) -> bool:
    """No closing date, and published more than UNDATED_OPEN_DAYS days before the run date (or not dated at all)."""
    if _day(closing):
        return False
    p = _day(published)
    return not p or p < (today - timedelta(days=UNDATED_OPEN_DAYS)).isoformat()


def is_open(status: str | None, closing, published, today: date) -> bool:
    """Open for bids on the run date: its source still lists it (status live) and its closing date has not passed
    (or, with none, it was published in the last UNDATED_OPEN_DAYS days)."""
    return status == "live" and not bids_closed(closing, today) and not undated_old(closing, published, today)


def row_status(status: str | None, closing, published, today: date) -> str:
    """"live" | "closed" for the citizen files (contract 2.38: "closed" includes a closing date passed on the run
    date; the site says "Bids closed <date>" then)."""
    return "live" if is_open(status, closing, published, today) else "closed"
