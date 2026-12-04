"""The highway page's "completed" lead (app/scripts/lead-rules.mjs, used by app/scripts/prepare-data.mjs deriveLead):
run with Node on synthetic view events. Skipped where no `node` is installed."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

RULES = Path(__file__).resolve().parents[1] / "app" / "scripts" / "lead-rules.mjs"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def pick(events, status):
    js = (f"import {{pickCompletion}} from {json.dumps(RULES.as_uri())};"
          f"console.log(JSON.stringify(pickCompletion({json.dumps(events)}, {json.dumps(status)})));")
    out = subprocess.run([NODE, "--input-type=module", "-e", js], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def ev(etype, d, **kw):
    base = {"type": etype, "date": d, "date_kind": "actual", "scope": "whole", "firm": True, "curated": False,
            "inherited": None, "sources": [{"kind": "sansad", "label": "Lok Sabha", "url": "https://sansad.in/x"}]}
    return {**base, **kw}


def test_a_parliament_completion_leads_a_record_with_no_status_or_still_being_built():
    done = ev("completion", "2024-09-30")
    assert pick([done], "unknown")["date"] == "2024-09-30"
    assert pick([done], "uc_late")["date"] == "2024-09-30"
    assert pick([done], "terminated")["date"] == "2024-09-30"
    # the earliest of two statements
    assert pick([ev("completion", "2025-01-01"), done], "work_done")["date"] == "2024-09-30"
    # a curated entry leads whatever its source (the page names it)
    news = ev("completion", "2024-09-30", curated=True, sources=[{"kind": "curated", "label": "A paper"}])
    assert pick([news], "unknown") is not None


def test_what_does_not_lead():
    done = ev("completion", "2024-09-30")
    assert pick([done], "completed") is None and pick([done], "open_pending") is None  # already shown open
    assert pick([{**done, "firm": False}], "unknown") is None  # not past the evidence gate
    assert pick([{**done, "scope": "section"}], "unknown") is None
    assert pick([{**done, "date_kind": "planned"}], "unknown") is None
    assert pick([{**done, "inherited": "Some Expressway"}], "unknown") is None
    assert pick([{**done, "sources": [{"kind": "news", "label": "A paper"}]}], "unknown") is None  # news, not curated
    # awarded again after it: the newer story (re-award / lowest bidder) leads instead
    assert pick([done, ev("award", "2025-02-01")], "terminated") is None
    assert pick([done, ev("award", "2020-01-01")], "terminated")["date"] == "2024-09-30"


def test_an_older_record_leads_with_an_opening_only_when_curated_or_official():
    js = (f"import {{officialOrCurated}} from {json.dumps(RULES.as_uri())};"
          "const e = (kinds, curated=false) => ({curated, sources: kinds.map((kind) => ({kind}))});"
          "console.log(JSON.stringify([officialOrCurated(e(['news', 'news'])), officialOrCurated(e(['pib'])),"
          " officialOrCurated(e(['news'], true)), officialOrCurated(e(['nhai_completed']))]));")
    out = subprocess.run([NODE, "--input-type=module", "-e", js], capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == [False, True, True, True]


# ---------------------------------------------------------------------------
# a newer official periodic register's status leads a stale record's status box (pickReportedStatus)
# ---------------------------------------------------------------------------

def reported(events, status, record_date, read_date=None):
    js = (f"import {{pickReportedStatus}} from {json.dumps(RULES.as_uri())};"
          f"console.log(JSON.stringify(pickReportedStatus({json.dumps(events)}, {json.dumps(status)}, "
          f"{json.dumps(record_date)}, {json.dumps(read_date)})));")
    out = subprocess.run([NODE, "--input-type=module", "-e", js], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


FLASH = [{"kind": "mospi_flash", "label": "MoSPI Flash Report, October 2026", "url": "https://www.mospi.gov.in/x.pdf"}]


def uc(d="2026-10", **kw):
    return ev("status_under_construction", d, **{"date_kind": "reported", "sources": FLASH, **kw})


def test_a_newer_register_status_leads_a_stale_record():
    r = reported([uc(), ev("completion", "2027-06", date_kind="planned", sources=FLASH)], "unknown", "2018-01-30")
    assert (r["status"], r["event"]["date"], r["due"]) == ("uc_on_time", "2026-10", "2027-06")
    # the same register's target is before the month it reports: being built, late
    late = reported([uc(), ev("completion", "2026-08", date_kind="planned", sources=FLASH)], "unknown", "2018-01-30")
    assert late["status"] == "uc_late"
    # an older status ("being built" in 2018) on a stale record is led too; NHIDCL's register counts as well
    nh = [{"kind": "nhidcl_status", "label": "NHIDCL", "url": "https://nhidcl.com/r.pdf"}]
    assert reported([uc(sources=nh)], "uc_late", "2018-06-01")["status"] == "uc_on_time"
    # the newest of two editions
    assert reported([uc("2026-09"), uc("2026-10")], "unknown", "2018-01-30")["event"]["date"] == "2026-10"


def test_what_a_register_status_does_not_lead():
    assert reported([uc()], "unknown", "2026-11-30") is None  # the agency's record is newer
    assert reported([uc()], "unknown", "2026-10-15") is None  # the same month is not strictly newer
    assert reported([uc()], "unknown", "2018-01-30", "2026-10") is None  # a register status already read is as new
    assert reported([uc()], "completed", "2018-01-30") is None and reported([uc()], "open_pending", "2018-01-30") is None
    assert reported([uc()], "terminated", "2018-01-30") is None
    news = [{"kind": "news", "label": "A paper", "url": "https://news.example/x"}]
    assert reported([uc(sources=news)], "unknown", "2018-01-30") is None  # official registers only
    assert reported([uc(firm=False)], "unknown", "2018-01-30") is None
    assert reported([uc(scope="section")], "unknown", "2018-01-30") is None
    assert reported([uc(inherited="Some Expressway")], "unknown", "2018-01-30") is None
    # a completion keeps leading first (deriveLead runs pickCompletion before this)
    assert pick([ev("completion", "2024-09-30"), uc()], "unknown")["date"] == "2024-09-30"


def node(expr):
    js = f"import * as R from {json.dumps(RULES.as_uri())};console.log(JSON.stringify({expr}));"
    out = subprocess.run([NODE, "--input-type=module", "-e", js], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_the_register_target_fills_a_missing_finish_date():
    # no agency date: the register's target month, late once that month has passed
    assert node('R.reportTarget("2026-08", null, "2026-12-04")') == {"date": "2026-08", "late": True,
                                                                     "since": "2026-09-01"}
    assert node('R.reportTarget("2027-06", null, "2026-12-04")') == {"date": "2027-06", "late": False,
                                                                     "since": "2027-07-01"}
    assert node('R.reportTarget("2026-12", null, "2026-12-04")')["late"] is False  # the target month itself: not yet
    assert node('R.reportTarget("2026-12", null, "2027-01-02")')["since"] == "2027-01-01"
    # an agency date stays the promise (the register's revision shows in the promise replay); no target: nothing
    assert node('R.reportTarget("2027-06", "2025-03-31", "2026-12-04")') is None
    assert node('R.reportTarget(null, null, "2026-12-04")') is None


def test_the_lead_status_is_late_against_today():
    events = [uc(), ev("completion", "2026-11", date_kind="planned", sources=FLASH)]
    assert reported(events, "unknown", "2018-01-30")["status"] == "uc_on_time"  # by the month the report gives
    r = node(f"R.pickReportedStatus({json.dumps(events)}, 'unknown', '2018-01-30', null, '2026-12-04')")
    assert r["status"] == "uc_late"  # November has passed by December
