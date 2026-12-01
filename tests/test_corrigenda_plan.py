"""Which CPPP corrigendum histories the crawler fetches, and the client's no-spoofing rules."""

import httpx
import pytest
from conftest import fixture_text
from sqlalchemy import select

from infra_tracker import db
from infra_tracker.http import Blocked, PoliteClient
from infra_tracker.sources import cppp
from infra_tracker.sources.base import CrawlContext, short_reason
from infra_tracker.sources.cppp_parse import parse_corrigendum_history

LISTED = [{"type": "Date", "title": "Corrigendum III"}, {"type": "Other", "title": "Technical Documents Part 4"}]


def test_auto_backfills_every_tender_without_a_stored_history():
    assert cppp.history_wanted(LISTED, {}, mode="auto") == ["Date", "Other"]


def test_auto_skips_a_history_already_held():
    stored = {"Date": {"corrigendum iii", "corrigendum 2"}, "Other": {"technical documents part 4"}}
    assert cppp.history_wanted(LISTED, stored, mode="auto") == []


def test_auto_refetches_on_a_new_corrigendum_or_moved_dates():
    stored = {"Date": {"corrigendum 2"}, "Other": {"technical documents part 4"}}
    assert cppp.history_wanted(LISTED, stored, mode="auto") == ["Date"]  # newest listed title not held
    held = {"Date": {"corrigendum iii"}, "Other": {"technical documents part 4"}}
    assert cppp.history_wanted(LISTED, held, mode="auto", dates_changed=True) == ["Date"]


def test_modes():
    held = {"Date": {"corrigendum iii"}, "Other": {"technical documents part 4"}}
    assert cppp.history_wanted(LISTED, held, mode="all") == ["Date", "Other"]
    assert cppp.history_wanted(LISTED, held, mode="matched") == []
    assert cppp.history_wanted(LISTED, held, mode="matched", seed=True) == ["Date", "Other"]
    assert cppp.history_wanted(LISTED, {}, mode="none", seed=True) == []
    assert cppp.history_wanted([], {}, mode="all") == []


def test_auto_details_fetches_unchanged_tender_only_for_a_missing_history():
    base = dict(flagged=False, listing_changed=False, is_new=False, has_detail=True)
    assert cppp.want_detail("auto", **base, history_needed=False) is False
    assert cppp.want_detail("auto", **base, history_needed=True) is True
    assert cppp.want_detail("none", **base, history_needed=True) is False
    assert cppp.want_detail("matched", **{**base, "flagged": True}, history_needed=False) is True


def test_default_crawl_is_auto():
    assert cppp.CpppNhai().corrigenda == "auto"


def test_history_is_stored_under_the_listed_type(engine):
    """A stored history marks that type as held, so the next run does not refetch it."""
    h = parse_corrigendum_history(fixture_text("cppp_corr_history_ie.html"))
    h["corr_type"] = "Date"
    row = {"tender_id": "2025_NHAI_255546_1", "title": "IE Services for 4Laning of Jagtial-Karimnagar",
           "ref_no": "TGDIV/37/2025", "published_at": "2025-11-14T16:20", "closing_at": "2026-12-03T11:00",
           "opening_at": "2026-12-04T11:30", "org_chain": "National Highways Authority of India", "status": "live",
           "sno": 1, "href": "/x", "_flags": []}
    ctx = CrawlContext(run_id="t", engine=engine, projects=[])
    cppp.CpppNhai()._store(ctx, row, None, [h], None, None, "2026-11-07T00:00:00+00:00", {"new_tenders": 0, "new_versions": 0})
    with engine.connect() as conn:
        rows = conn.execute(select(db.corrigenda.c.corr_type, db.corrigenda.c.title)).fetchall()
    stored: dict[str, set[str]] = {}
    for r in rows:
        stored.setdefault(r.corr_type, set()).add(" ".join(r.title.lower().split()))
    assert cppp.history_wanted([{"type": "Date", "title": "Corrigendum 12"}], stored, mode="auto") == []


def test_client_refuses_spoofed_identity_headers(engine):
    with PoliteClient("t", engine=engine, respect_robots=False, sleep=lambda s: None) as c:
        for hdr in ({"User-Agent": "Mozilla/5.0"}, {"referer": "https://example.org/"}):
            with pytest.raises(ValueError):
                c.get("https://example.org/", headers=hdr)


def test_403_is_blocked_and_not_retried(engine):
    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers["user-agent"] == "infra-tracker/0.1"
        assert "referer" not in request.headers
        return httpx.Response(403, text="Access Denied")

    with PoliteClient("t", engine=engine, respect_robots=False, sleep=lambda s: None,
                      transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(Blocked):
            c.get("https://api.example.org/data")
    assert len(calls) == 1


def test_short_reasons():
    assert short_reason("blocked", "robots.txt disallows https://news.google.com/rss") == "blocked by robots.txt"
    assert short_reason("blocked", "probe: HTTP 301") == "blocked by the site"
    assert short_reason("skipped", "probe: TLS verification failed: certificate has expired") == "site certificate error"
    assert short_reason("skipped", "probe: HTTP 200. not implemented") == "not built yet"
    assert short_reason("works", "anything") is None
