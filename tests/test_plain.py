"""Plain-language status, lateness, data-quality flags, templates and the string dictionary."""

import re
from datetime import date
from pathlib import Path

import pytest

from infra_tracker import plain, registry

TODAY = date(2026, 11, 7)
SRC = Path(plain.__file__).parent


@pytest.mark.parametrize("raw,key,label", [
    ("Balance for Award", "approved_not_awarded", "Approved, no builder yet"),
    ("Awarded, Not Appointed", "awarded_not_started", "Builder chosen, not started"),
    ("Under Construction (AD issued)", "under_construction", "Being built"),
    ("PCC Issued, CC Pending", "open_to_traffic", "Open, some work left"),
    ("CC Issued & O&M by Construction Agency", "completed", "Done"),
    ("Completed & Agency Demobilised (Civil/O&M)", "completed", "Done"),
    ("Under O&M through OMT/TOT/O&M Agency at Site", "completed", "Done"),
    ("O&M on Project no more required", "completed", "Done"),
    ("Terminated", "terminated", "Contract cancelled"),
    (None, "not_published", "No status given"),
    ("", "not_published", "No status given"),
    ("Something new", "not_published", "No status given"),
    ("  under construction (AD Issued) ", "under_construction", "Being built"),
])
def test_status_mapping(raw, key, label):
    assert plain.status_key(raw) == key
    assert plain.t(f"status.{key}") == label


def _row(**kw):
    r = {"agency": "NHAI", "status_raw": "Under Construction (AD issued)", "scheduled_completion_date": "2026-01-30",
         "appointed_date": "2023-01-01", "physical_pct": 72.0, "length_km": 58.866, "lanes": 4, "lanes_raw": "4L",
         "field_type": "Brown Field", "mode_raw": "HAM", "states": ["Telangana"], "districts": ["Karimnagar", "Jagitial"],
         "constituencies": ["KARIMNAGAR", "NIZAMABAD"], "cost_inr": 21_513_500_000, "name": "Jagtial - Karimnagar",
         "project_type": "Regular Civil Works"}
    r.update(kw)
    return registry.derive(r, TODAY)


def test_late_flag_and_caveat():
    st = plain.status_block(_row(), TODAY)
    assert st["late"] is True and st["late_by_days"] == 281
    assert st["late_caveat"] == "against NHAI's due date (extensions possible)"
    assert st["late_text"] == "Late by 9 months (281 days), against NHAI's due date (extensions possible)"
    on_time = plain.status_block(_row(scheduled_completion_date="2027-03-31"), TODAY)
    assert on_time["late"] is False and on_time["late_by_days"] == 0 and on_time["late_text"] == "On schedule"
    no_date = plain.status_block(_row(scheduled_completion_date=None), TODAY)
    assert no_date["late"] is None and no_date["late_text"] == "No due date published"
    done = plain.status_block(_row(status_raw="CC Issued & O&M by Construction Agency"), TODAY)
    assert done["late"] is None and done["late_by_days"] is None  # only under-construction projects are late
    assert plain.human_days(465) == "1 year and 3 months" and plain.human_days(12) == "12 days"


def test_data_quality_flags_are_shown_not_hidden():
    c = plain.card(_row(physical_pct=99.4), TODAY)
    assert c["data_quality"]["flagged"] and c["data_quality"]["headline"] == "NHAI's data may be out of date"
    assert [f["flag"] for f in c["data_quality"]["flags"]] == ["uc_progress_99"]
    assert c["data_quality"]["flags"][0]["text"] == "Listed as being built at 99.4% done."
    z = plain.card(_row(status_raw="Completed & Agency Demobilised (Civil/O&M)", physical_pct=0.0), TODAY)
    assert [f["flag"] for f in z["data_quality"]["flags"]] == ["completed_zero_progress"]
    m = plain.card(_row(agency="MoRTH", status_raw=None, source_updated_at="2018-09-01T12:15", cost_inr=5_000_000,
                        length_km=60), TODAY)
    assert {f["flag"] for f in m["data_quality"]["flags"]} == {"stale_record", "cost_unit_unclear"}
    assert m["data_quality"]["headline"] == "MoRTH's data may be out of date"
    assert plain.card(_row(physical_pct=50), TODAY)["data_quality"]["flagged"] is False


def test_plain_fields_from_templates():
    c = plain.card(_row(status_raw="Balance for Award", physical_pct=None, scheduled_completion_date=None,
                        appointed_date=None), TODAY)
    assert c["what"]["text"] == "Widening 59 km to 4 lanes" and c["what"]["key"] == "what.widen"
    assert c["what"]["params"] == {"km": "59", "lanes": 4}
    assert c["where"]["text"] == "Karimnagar and Jagitial districts, Telangana"
    assert c["where"]["constituencies_text"] == "Lok Sabha constituencies: Karimnagar and Nizamabad"
    assert c["cost"]["text"] == "₹2,151.35 crore (total capital cost, NHAI)" and c["cost"]["cost_cr"] == 2151.35
    assert c["who"]["mode_key"] == "ham" and c["who"]["text"] == "Hybrid annuity (HAM)"
    assert [l["text"] for l in c["when"]["lines"]] == ["Due date not published"]
    g = plain.card(_row(field_type="Green Field", phase="Expressways", lanes=6, length_km=7.25), TODAY)
    assert g["what"]["text"] == "New 6-lane expressway, 7.2 km"
    ps = plain.what({"length_km": 62, "lanes": 2, "lanes_raw": "2L PS"})
    assert ps["text"] == "Upgrading 62 km to 2 lanes with paved shoulders"
    assert plain.what({"length_km": 40, "lanes": 4, "name": "DPR: Rolep-Menla"})["key"] == "what.study"
    assert plain.title_name("AMALAPURAM (SC)") == "Amalapuram (SC)" and plain.title_name("ADILABAD(ST)") == "Adilabad (ST)"
    assert plain.indian_group(1234567.891) == "12,34,567.89" and plain.fmt_cr(2151.35) == "2,151.35"


def test_every_string_key_used_in_code_exists():
    keys = set(plain.strings())
    for k in plain.STATUS_KEYS:
        assert f"status.{k}" in keys
    for k in plain.MODE_KEYS:
        assert f"mode.{k}" in keys and f"mode.{k}.explain" in keys
    for f in ("uc_progress_99", "completed_zero_progress", "not_started_with_progress", "uc_no_schedule",
              "schedule_before_start", "progress_over_100", "stale_record", "cost_unit_unclear"):
        assert f"dq.{f}" in keys
    for a in ("nhai", "morth", "nhidcl"):
        assert f"agency.{a}" in keys and f"agency.{a}.long" in keys and f"cost.{a}" in keys
    used = set()
    for name in ("plain.py", "registry.py", "costs.py", "citizen_export.py"):
        text = (SRC / name).read_text(encoding="utf-8")
        used |= set(re.findall(r"""(?:\bt|item|plural)\(\s*["']([a-z_]+(?:\.[a-z_0-9]+)+)["']""", text))
    missing = {k for k in used if k not in keys and not any(x.startswith(k + ".") for x in keys)}
    assert not missing, missing
    # placeholders are well-formed
    for k, v in plain.strings().items():
        v.format(**{p: "x" for p in re.findall(r"{(\w+)}", v)})


def test_month_only_target_is_late_after_end_of_month():
    assert plain.late_info("under_construction", "2026-12", date(2026, 12, 5)) == (False, 0)
    assert plain.late_info("under_construction", "2026-12", date(2026, 12, 31)) == (False, 0)
    assert plain.late_info("under_construction", "2026-12", date(2027, 1, 1)) == (True, 1)
