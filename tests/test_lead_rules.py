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
