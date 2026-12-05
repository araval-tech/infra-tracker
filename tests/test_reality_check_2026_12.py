"""Highway, tender and home fixes from the reality check of 05-Dec-2026 (reports/…/reality-check-2026-12-05/): the
words for a new road, Bharatmala on old contracts, placeholder costs, a package's own label, Parliament's state-wise
count, portals that refused us, the live pushed-back count, states whose own portal is not read, MoRTH's corridor
lengths."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from infra_tracker import corridors as C
from infra_tracker import enrich_export as EE
from infra_tracker import official_totals as O
from infra_tracker import plain
from infra_tracker import road_milestones as RM
from infra_tracker import tender_export as TE


def test_new_road_by_its_name_not_widening():
    kabrai = {"name": "Four laning of Kanpur-Kabrai Section (Green Field Alignment)", "length_km": 112.8, "lanes": 4,
              "field_type": "Brown Field"}
    assert plain.what(kabrai)["key"] == "what.new_road"
    vrk = {"name": "6 lane Greenfield Varanasi-Ranchi-Kolkata Highway Package 14", "length_km": 52, "lanes": 6,
           "field_type": "Brown Field"}
    assert plain.what(vrk)["key"] == "what.new_road"
    widen = {"name": "Widening of NH-24 from 4 lane to 14 lane (Pkg-1)", "length_km": 8.7, "lanes": 14,
             "field_type": "Green Field"}
    assert plain.what(widen)["key"] == "what.widen"  # the name says an existing road is widened
    assert plain.what({"name": "Four laning of A - B section", "length_km": 40, "lanes": 4,
                       "field_type": "Brown Field"})["key"] == "what.widen"


def test_bharatmala_only_on_works_after_its_approval():
    old = {"scheme": "Bharatmala Pariyojna Phase - I", "loa_date": "2000-04-01"}
    new = {"scheme": "Bharatmala Pariyojna Phase - I", "loa_date": "2019-02-11"}
    assert RM.scheme_too_late(old) and not RM.scheme_too_late(new)
    assert not RM.scheme_too_late({"scheme": "NHDP Phase IV", "loa_date": "2010-01-01"})
    assert not RM.scheme_too_late({"scheme": "Bharatmala Pariyojna Phase - I"})  # no date: as NHAI says


def test_placeholder_cost_is_flagged_and_left_out_of_totals():
    vrk14 = {"agency": "NHAI", "length_km": 52.0, "cost_cr": 1.0, "project_type": "Construction"}
    assert plain.cost_implausible(vrk14)
    assert not plain.cost_implausible({**vrk14, "project_type": "Maintenance"})  # O&M can cost this little
    assert not plain.cost_implausible({**vrk14, "cost_cr": 1500.0})
    rows = {"a": {**vrk14, "cost_inr": int(1e7), "status_key": "under_construction"},
            "b": {"agency": "NHAI", "length_km": 40.0, "cost_cr": 1200.0, "cost_inr": int(1200e7),
                  "status_key": "under_construction"}}
    members = [{"registry_id": "a", "role": "works"}, {"registry_id": "b", "role": "works"}]
    roll = C.rollup(members, rows, None, datetime(2026, 12, 5).date())
    assert roll["cost_cr"] == 1200.0 and roll["cost_packages"] == 1


def test_package_label_is_its_own():
    assert C.package_marker("Connector from Km 50.000 of Pkg IV to Meerut (Pkg-5)")["label"] == "Pkg 5"
    assert C.package_marker("Delhi Meerut Expressway Package-IV")["label"] == "Pkg IV"


LS752 = """ANNEXURE-III
State-wise under-construction National Highway Projects
| S.No | State/UT | No. | Length (In Km) |
| 1 | Andaman and Nicobar | 3 | 57.3 |
| 2 | Assam | 52 | 1125.6 |
| 3 | Dadra and Nagar Haveli And Daman and Diu | 2 | 25.2 |
| Grand Total | 57 | 1208.1 |
ANNEXURE-IV
"""


def test_parliament_state_count_is_read_and_checked():
    t = O.parse_uc_table(LS752)
    assert t["total"] == {"n": 57, "km": 1208.1}
    assert t["by_state"]["Assam"]["n"] == 52 and t["by_state"]["Andaman and Nicobar Islands"]["n"] == 3
    assert "Dadra and Nagar Haveli and Daman and Diu" in t["by_state"]
    assert O.parse_uc_table(LS752.replace("| 57 |", "| 99 |")) is None  # rows that do not add up: not used


def _st(status, ok_days_ago, checked_days_ago=0):
    now = datetime(2026, 12, 5, 1, 0, tzinfo=timezone.utc)
    return SimpleNamespace(status=status, last_ok_at=(now - timedelta(days=ok_days_ago)).isoformat(),
                           checked_at=(now - timedelta(days=checked_days_ago)).isoformat())


def test_a_portal_that_refused_us_for_days_is_down():
    cfg = TE._portals()
    status = {"rj": _st("blocked", 7), "uk": _st("blocked", 7), "ar": _st("blocked", 15), "jh": _st("ok", 0),
              "hp": _st("blocked", 1)}
    out = TE.portals_out(cfg, status)
    assert out.get("rj") == "unread" and out.get("uk") == "unread" and out.get("ar") == "unread"
    assert "jh" not in out and "hp" not in out  # refused once (a day): not down


def test_pushed_back_count_of_live_tenders():
    rows = [{"sector": "road", "kind": "civil_works", "status": s, "extensions_basis": "history", "extensions": 1,
             "days_slipped": 10, "est_cost_inr": None, "est_cost_is_estimate": False, "project": None}
            for s in ("live", "closed", "closed")]
    agg = TE._agg(rows)
    assert (agg["extended"], agg["extended_live"], agg["live"]) == (3, 1, 1)


def test_states_whose_own_portal_is_not_read():
    cov = TE.state_coverage(TE._portals())
    assert cov["Karnataka"]["portal"].startswith("Karnataka Public Procurement") and cov["Karnataka"]["why"] == "custom"
    assert cov["Maharashtra"]["why"] == "robots" and cov["Manipur"]["why"] == "unsupported"
    assert cov["Telangana"]["why"] == "login"
    assert "Rajasthan" not in cov  # its own portal is read (when it is up)


def test_corridor_length_as_morth_lists_it():
    official = [{"corridor": "corridor-varanasi-ranchi-kolkata-expressway", "patterns": [],
                 "listed_as": "31 | Varanasi - Ranchi - Kolkata | 639 km | Partially under implementation",
                 "source": "Lok Sabha Q.3258", "source_url": "https://sansad.in/x"}]
    got = EE.official_length("corridor-varanasi-ranchi-kolkata-expressway", official)
    assert (got["km"], got["status"]) == (639.0, "Partially under implementation")
    assert EE.official_length("corridor-other", official) is None
    # a listed length of a part of the corridor (name patterns: Bangalore Ring Road in Bengaluru - Chennai) is not its length
    part = [{**official[0], "corridor": "corridor-bengaluru-chennai-national-corridor", "patterns": ["Bangalore Ring Road"]}]
    assert EE.official_length("corridor-bengaluru-chennai-national-corridor", part) is None
