"""Tell-us intake: tracker reports import -> drafts in config/reports_inbox.toml (never corrections.toml)."""

import json
import tomllib

from typer.testing import CliRunner

from infra_tracker import reports_inbox as R
from infra_tracker.cli import app

ROW = {"page_id": "nhai-n-01001-05007-gj", "page_url": "/p/nhai-n-01001-05007-gj/", "kind": "open",
       "since": "2026-04", "link": "https://deshgujarat.com/2026/04/14/x/", "text": "Open since April.",
       "data_date": "2026-11-25"}

EML = """\
From: Some Reader <reader@example.com>
To: reports@example.org
Subject: Kaam Chalu Hai: report about nhai-n-01001-05007-gj
Date: Wed, 25 Nov 2026 10:15:00 +0530
Message-ID: <abc123@example.com>
Content-Type: text/plain; charset=utf-8

What I saw: Open to traffic or service
Since: Apr 2026
Link: https://deshgujarat.com/2026/04/14/x/
Details:
Cars use it every day. Call me on 98765 43210.

--
Page: https://site.example/p/nhai-n-01001-05007-gj/
Page id: nhai-n-01001-05007-gj
Kind: open
Data date: 2026-11-25
"""


def inbox(tmp_path):
    return tomllib.loads((tmp_path / "inbox.toml").read_text(encoding="utf-8"))["report"]


def test_json_export_rows_become_drafts_once(tmp_path):
    f = tmp_path / "export.json"
    f.write_text(json.dumps([{**ROW, "id": "r1", "received_at": "2026-11-25T05:00:00Z"},
                             {**ROW, "id": "r2", "kind": "stopped", "since": None, "link": None, "text": ""}]))
    s = R.import_reports(f, tmp_path / "inbox.toml", data_dir=None)
    assert (s["read"], s["added"]) == (2, 2)
    rows = inbox(tmp_path)
    assert [r["id"] for r in rows] == ["r1", "r2"]
    r1 = rows[0]
    assert r1["status"] == "draft" and r1["via"] == "form" and r1["kind_label"] == "Open to traffic or service"
    assert r1["since"] == "2026-04" and r1["suggested_event_type"] == "opened" and r1["problems"] == []
    assert "since" not in rows[1] and "link" not in rows[1] and "suggested_event_type" not in rows[1]
    # a second import of the same export adds nothing and keeps a reviewer's edit
    text = (tmp_path / "inbox.toml").read_text().replace('status = "draft"', 'status = "checked"', 1)
    (tmp_path / "inbox.toml").write_text(text)
    s2 = R.import_reports(f, tmp_path / "inbox.toml", data_dir=None)
    assert (s2["added"], s2["skipped_existing"]) == (0, 2)
    assert inbox(tmp_path)[0]["status"] == "checked"
    assert not (tmp_path / "corrections.toml").exists()


def test_wrangler_d1_json_shape(tmp_path):
    f = tmp_path / "d1.json"
    f.write_text(json.dumps([{"results": [{**ROW, "id": "a"}, {**ROW, "id": "b"}], "success": True, "meta": {}}]))
    assert R.import_reports(f, tmp_path / "inbox.toml", data_dir=None)["added"] == 2


def test_contract_checks_and_personal_data(tmp_path):
    bad = {"page_id": "Bad Id!", "page_url": "javascript:alert(1)", "kind": "nonsense", "since": "2026-13",
           "link": "https://x.example/?email=a@b.com", "text": "Mail me at a.person@gmail.com or +91 98765 43210 " + "y" * 600,
           "data_date": "25-11-2026", "id": "z1"}
    f = tmp_path / "bad.json"
    f.write_text(json.dumps(bad))
    R.import_reports(f, tmp_path / "inbox.toml", data_dir=None)
    raw = (tmp_path / "inbox.toml").read_text()
    assert "a.person@gmail.com" not in raw and "98765" not in raw and "a@b.com" not in raw
    r = inbox(tmp_path)[0]
    for k in ("page_id", "page_url", "kind", "since", "data_date"):
        assert k in r["problems"] and k not in r
    assert "link" not in r and any(p.startswith("link") for p in r["problems"])
    assert len(r["text"]) <= 500 and any(p.startswith("text") for p in r["problems"])


def test_eml_keeps_no_sender(tmp_path):
    d = tmp_path / "mail"
    d.mkdir()
    (d / "one.eml").write_text(EML)
    (d / "rows.json").write_text(json.dumps([{**ROW, "id": "r9"}]))
    (d / "empty.json").write_text(json.dumps({"page_id": "x"}))  # nothing to check: skipped
    s = R.import_reports(d, tmp_path / "inbox.toml", data_dir=None)
    assert (s["read"], s["added"], s["skipped_empty"]) == (3, 2, 1)
    raw = (tmp_path / "inbox.toml").read_text()
    assert "reader@example.com" not in raw and "Some Reader" not in raw and "reports@example.org" not in raw
    e = next(r for r in inbox(tmp_path) if r["via"] == "email")
    assert e["page_id"] == "nhai-n-01001-05007-gj" and e["kind"] == "open" and e["since"] == "2026-04"
    assert e["link"] == "https://deshgujarat.com/2026/04/14/x/" and e["text"].startswith("Cars use it every day.")
    assert "[number removed]" in e["text"] and e["received_at"] == "2026-11-25T04:45:00+00:00"
    assert e["id"].startswith("email-")


def test_cli_tracker_reports_import(tmp_path):
    f = tmp_path / "2026-11-25.json"  # what `tracker reports pull` writes
    f.write_text(json.dumps([{**ROW, "id": "c1", "received_at": "2026-11-25T05:00:00Z"}]))
    args = ["reports", "import", str(f), "--inbox", str(tmp_path / "inbox.toml"), "--data", str(tmp_path)]
    res = CliRunner().invoke(app, args + ["--dry-run"])
    assert res.exit_code == 0, res.output
    assert "would add 1" in res.output and not (tmp_path / "inbox.toml").exists()
    res = CliRunner().invoke(app, args)
    assert res.exit_code == 0 and inbox(tmp_path)[0]["id"] == "c1"
    # a same-day re-pull merges into the same file: only the new id is added
    f.write_text(json.dumps([{**ROW, "id": "c1"}, {**ROW, "id": "c2", "kind": "finished"}]))
    res = CliRunner().invoke(app, args)
    assert res.exit_code == 0 and [r["id"] for r in inbox(tmp_path)] == ["c1", "c2"]
    assert inbox(tmp_path)[1]["suggested_event_type"] == "completion"
