"""Metro / RRTS milestone evidence (sources/metro_milestones.py) on synthetic line attrs."""

from infra_tracker import milestones
from infra_tracker.sources import metro_milestones as mm

PIB = {"source": "pib", "tier": "official", "url": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=1",
       "date": "2024-08-16", "quote": "The Union Cabinet ... today approved ..."}
LS = {"source": "sansad", "tier": "official", "url": "https://sansad.in/getFile/x.pdf", "date": "2026-07-30",
      "quote": "Metro Phase-3 44.65 3.60"}


def _line(**kw) -> dict:
    base = {"status": "not_confirmed", "status_text": None, "status_source": None, "sanctioned": [], "cost": None,
            "opened": [], "open_km": None, "open_source": None, "length_km": None, "progress_pct": None,
            "progress_source": None, "progress_as_of": None, "progress_scope": None, "target": None,
            "projects": [], "unverified": []}
    return {**base, **kw}


def _steps(block: dict) -> dict:
    return {s["key"]: s for s in block["steps"]}


def test_sanction_implies_earlier_steps():
    a = _line(status="approved_not_started", sanctioned=[{"date": "2024-08-16", "body": "Union Cabinet", "source": PIB}],
              cost={"scope": "line", "sanctioned": {"cost_cr": 15611.0}})
    s = _steps(mm.block(a))
    assert s["sanction"]["state"] == "done" and s["sanction"]["basis"] == "source"
    assert s["sanction"]["date"] == "2024-08-16" and s["sanction"]["url"] == PIB["url"]
    assert s["sanction"]["figure"] == 15611.0 and "15,611" in s["sanction"]["figure_text"]
    for k in ("announced", "dpr", "state_approval"):
        assert s[k]["state"] == "done" and s[k]["basis"] == "implied" and s[k]["date"] is None
    assert s["land"]["state"] == "unknown"
    # no explicit official "not started" status: works stay not known
    assert s["works"]["state"] == "unknown"


def test_awaiting_approval_means_sanction_not_yet():
    a = _line(status="awaiting_approval", status_text="awaiting_approval", status_source=LS)
    s = _steps(mm.block(a))
    assert s["sanction"]["state"] == "not_yet" and s["sanction"]["basis"] == "source"
    # a gate not passed: what depends on it has not happened either
    for k in ("land", "works", "sections_open"):
        assert s[k]["state"] == "not_yet" and s[k]["basis"] == "implied"
    assert s["tenders"]["state"] == "unknown"


def test_open_km_makes_sections_open_partial():
    a = _line(status="partly_open", length_km=40.0, open_km=20.0, open_source=LS,
              opened=[{"date": "2023-10-20", "from": "A", "to": "B", "km": 20.0, "source": PIB}],
              progress_pct=60.0, progress_source=LS, progress_as_of="2026-06",
              sanctioned=[{"date": "2019-02-19", "body": "Union Cabinet", "source": PIB}])
    b = mm.block(a)
    s = _steps(b)
    assert s["sections_open"]["state"] == "partial"
    assert s["sections_open"]["figure"] == 20.0 and s["sections_open"]["figure_text"] == "20 of 40 km"
    assert s["sections_open"]["date"] == "2023-10-20"
    assert s["works"]["state"] == "partial" and s["works"]["figure"] == 60.0
    assert b["reached"] == "sections_open"
    assert milestones.check(b) == []


def test_fully_open_is_done():
    a = _line(status="fully_open", status_source=LS, length_km=10.0, open_km=10.0,
              opened=[{"date": "2020-01-01", "km": 10.0, "source": PIB}])
    s = _steps(mm.block(a))
    assert s["sections_open"]["state"] == "done" and s["works"]["state"] == "done"
    assert s["sanction"]["state"] == "done" and s["sanction"]["basis"] == "implied"


def test_wikipedia_only_never_makes_a_step_done():
    a = _line(status="not_confirmed",
              unverified=[{"field": "opened", "value": {"date": "2020-01-01"},
                           "source": {"source": "wikipedia", "tier": "wikipedia", "url": "https://en.wikipedia.org/x"}},
                          {"field": "length_km", "value": 12, "source": {"source": "osm", "tier": "osm"}}])
    b = mm.block(a)
    assert all(s["state"] == "unknown" for s in b["steps"])
    assert b["reached"] is None and b["counts"]["unknown"] == len(b["steps"])


def test_tenders_and_awards():
    tenders = [{"tender_id": "T1", "title": "Construction of 4.4 KM Elevated Viaduct", "published_at": "2026-04-06",
                "closing_at": "2026-05-06", "status": "closed", "value_cr": 300.0, "org": "X", "url": None, "kind": "works"},
               {"tender_id": "T2", "title": "Geotechnical investigation", "published_at": "2026-05-01",
                "closing_at": None, "status": "live", "value_cr": None, "org": "X", "url": None, "kind": "works"}]
    awards = [{"id": "a1", "date": "2025-01-10", "what": "Construction of viaduct and 3 stations", "contractor": "ABC Ltd",
               "value_cr": 500.0, "source": {"url": "https://corp.example/awarded"}},
              {"id": "a2", "date": "2025-03-01", "what": "General Civil Maintenance Work for stations",
               "contractor": "M/s Y", "value_cr": None, "source": {"url": "https://corp.example/awarded"}},
              {"id": "a3", "date": "2015-01-01", "what": "Design and construction of underground stations",
               "contractor": "M/s Z", "value_cr": None, "source": {"url": "https://corp.example/awarded"}}]
    a = _line(status="under_construction", status_source=LS, progress_pct=12.0, progress_source=LS,
              sanctioned=[{"date": "2024-08-16", "body": "Union Cabinet", "source": PIB}])
    s = _steps(mm.block(a, awards=awards, tenders=tenders))
    assert s["tenders"]["state"] == "done" and s["tenders"]["count"] == 2 and s["tenders"]["tier"] == "derived"
    assert s["tenders"]["figure_text"] == "2 tender(s), ₹300.00 crore" and s["tenders"]["date"] == "2026-04-06"
    # maintenance contracts and an award from an earlier phase (years before the sanction) do not count
    assert s["awarded"]["state"] == "done" and s["awarded"]["count"] == 1
    assert s["awarded"]["items"][0]["contractor"] == "ABC Ltd"
    assert s["sections_open"]["state"] == "not_yet"


def test_build_tender_filter():
    assert mm.is_build_tender("Construction of Viaduct and Elevated Stations", "works")
    assert mm.is_build_tender("Detailed Design Consultancy Services for Surat Metro", "consultancy")
    assert not mm.is_build_tender("Licensing of Advertising Rights on Outside Civil Structures", "works")
    assert not mm.is_build_tender("Property Development at Anand Vihar Namo Bharat Station", "works")
    assert not mm.is_build_tender("Operation and maintenance of 17 Nos. STPs", "om")
