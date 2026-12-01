"""Month-precision dates ('YYYY-MM') work everywhere and keep their precision."""

from datetime import date, timedelta

from infra_tracker import export
from infra_tracker.dates import PreciseDate, day, days_between, find_dates, fmt, precision, to_date


def test_month_only_parses_and_keeps_precision():
    d = to_date("2027-03")
    assert d == date(2027, 3, 1) and isinstance(d, PreciseDate) and d.precision == "month"
    assert d.iso() == "2027-03" and day("2027-03") == "2027-03" and fmt("2027-03") == "Mar 2027"
    assert precision("2027-03") == "month" and precision("2027-03-15") == "day" and precision("2027-03-15T11:00") == "datetime"
    assert to_date("2027-13") is None and to_date("soon") is None and precision(None) is None


def test_day_and_datetime_unchanged():
    assert day("2026-06-03T15:34") == "2026-06-03"
    assert fmt("2026-06-03T15:34") == "03 Jun 2026 15:34" and fmt("2026-06-03") == "03 Jun 2026"
    assert to_date("2026-06-03T15:34").precision == "datetime"


def test_month_dates_compare_and_subtract():
    assert days_between("2027-04", "2027-03-15") == 17
    assert sorted([to_date("2027-03-15"), to_date("2027-03")])[0].precision == "month"
    assert to_date("2027-03").shifted(40).iso() == "2027-04"  # stays month precision
    assert (to_date("2027-03") + timedelta(days=1)) == date(2027, 3, 2)


def test_free_text_month_year_round_trips():
    (iso, _, _), = find_dates("to be completed by March 2027")
    assert iso == "2027-03" and to_date(iso).precision == "month"


def _ev(eid, stage, etype, d, kind):
    return {"id": eid, "stage": stage, "event_type": etype, "event_date": d, "date_kind": kind, "title": etype,
            "data": {}, "superseded": False}


def test_export_stages_and_completion_keep_month_precision():
    stages = [{"key": "completion", "status": "planned only",
               "events": [_ev("c1", "completion", "news_planned_completion", "2027-03", "planned")]}]
    out, extra = export.build_stages(stages, date(2026, 11, 7))
    comp = next(s for s in out if s["key"] == "completion")
    assert comp["planned_end"] == "2027-03" and export._is_date(comp["planned_end"])
    events = [export._event({**_ev("c1", "completion", "news_planned_completion", "2027-03", "planned"),
                             "source": "news", "item_type": "document"})]
    assert events[0]["date_precision"] == "month"
    view = export.completion_view(out, events, [], extra, date(2026, 11, 7))
    assert view["planned"]["date"] == "2027-03"
