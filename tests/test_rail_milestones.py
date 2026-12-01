"""Milestones (milestones.py) and the announced / DPR-stage high-speed corridors (rail_hsr.py): the step model, the
new rail statuses and their plain words, corridor-list parsing, the rail evidence mapping and the export block."""

import json
from datetime import date

import pytest

from infra_tracker import db, milestones as M, plain
from infra_tracker.sources import rail_common as rc
from infra_tracker.sources import rail_export, rail_hsr, rail_milestones, rail_plain, rail_registry

# --- the shared model --------------------------------------------------------------------------------------------


def test_build_implies_earlier_steps_from_a_sanction_and_borrows_its_source():
    b = M.build("metro", [M.ev("sanction", "done", date="2024-08-16", url="https://pib/s"),
                          M.ev("works", "partial", date="2026-06", figure=3.6, unit="%", url="https://ls/w")])
    st = {s["key"]: s for s in b["steps"]}
    assert [s["key"] for s in b["steps"]] == list(M.MODES["metro"])
    for k in ("announced", "dpr", "state_approval"):
        assert st[k]["state"] == "done" and st[k]["basis"] == "implied" and st[k]["implied_by"] == "sanction"
        assert st[k]["url"] == "https://pib/s" and st[k]["date"] is None  # the nearest step's source, no date
    assert st["land"]["state"] == "unknown" and st["sections_open"]["state"] == "unknown"
    # land not known on a line already being built is a gap, not the next step
    assert b["reached"] == "works" and b["next"] == "works"
    assert M.check(b) == []


def test_a_gate_under_way_makes_what_depends_on_it_not_yet():
    b = M.build("hsr", [M.ev("announced", "done", date="2026-02-01", url="https://a"),
                        M.ev("dpr", "partial", date="2026-08-05", url="https://d"),
                        M.ev("sanction", "not_yet", date="2023-03-29", url="https://n")])
    st = {s["key"]: (s["state"], s["implied_by"]) for s in b["steps"]}
    assert st["dpr_approved"] == ("not_yet", "dpr")
    assert st["land"] == ("not_yet", "sanction") and st["works"] == ("not_yet", "sanction")
    assert st["sections_open"] == ("not_yet", "sanction")
    assert st["clearances"] == ("unknown", None) and st["tenders"] == ("unknown", None)  # never guessed
    assert b["next"] == "dpr" and b["reached"] == "dpr"


def test_direct_evidence_beats_implied_and_tiers_and_dates_rank():
    ev = [M.ev("land", "partial", date="2022-02-11", figure=85.5, url="https://pib/1"),
          M.ev("land", "done", date="2026-03-18", url="https://ls/2"),
          M.ev("land", "done", date="2024-07-31", url="https://pib/3"),
          M.ev("sanction", "done", date="2015-12", url="https://ls/s", tier="news"),
          M.ev("sanction", "done", date="2016-01", url="https://pib/s")]
    st = {s["key"]: s for s in M.build("hsr", ev)["steps"]}
    assert st["land"]["url"] == "https://pib/3"  # done beats partial; the earliest done date
    assert st["sanction"]["url"] == "https://pib/s"  # official beats news
    assert st["dpr"]["basis"] == "implied" and st["dpr"]["url"] == "https://pib/s"
    with pytest.raises(ValueError):
        M.ev("land", "maybe")


def test_badge_marks_the_step_under_way_or_the_next_known_one_never_an_unknown_step():
    # works under way behind contracts still being awarded: "Now" is the furthest step under way
    b = M.build("hsr", [M.ev("sanction", "done", date="2015-12", url="https://s"),
                        M.ev("awarded", "partial", date="2025-07-23", figure=24, url="https://a"),
                        M.ev("works", "partial", date="2026-08-12", url="https://w"),
                        M.ev("sections_open", "not_yet", date="2026-06-12", url="https://o")])
    assert b["next"] == "awarded" and b["badge"] == {"key": "works", "kind": "now"}
    # nothing under way: "Next" is the first later step a source says has not happened, skipping unknown ones
    b = M.build("road", [M.ev("sanction", "done", url="https://s"), M.ev("tenders", "done", url="https://t"),
                         M.ev("opened", "not_yet", url="https://o")])
    st = {s["key"]: s["state"] for s in b["steps"]}
    assert st["awarded"] == "unknown" and b["badge"] == {"key": "opened", "kind": "next"}
    # nothing under way and nothing known ahead: no badge at all (the old `next` pointed at a "Not known" step)
    b = M.build("rail", [M.ev("sanction", "done", url="https://s")])
    assert b["next"] == "land" and b["badge"] is None
    assert M.build("rail", [])["badge"] is None
    # a roll-up of packages: the first step some packages are still in
    b = M.build("road", [M.ev("progress", "partial", url="https://p"), M.ev("opened", "partial", url="https://o")],
                imply=False)
    assert b["badge"] == {"key": "progress", "kind": "now"}


def test_moved_dates_are_said_in_years_and_months_not_days():
    assert plain.human_delta(1489) == "4 years later" and plain.human_delta(640) == "1 year and 9 months later"
    assert plain.human_delta(-45) == "1 month earlier" and plain.human_delta(12) == "12 days later"
    assert rail_plain.change_text("target_completion", "2025-03-31", "2026-12-31") == \
        "Official target moved from 31-Mar-2025 to 31-Dec-2026 (1 year and 9 months later)"


def test_states_come_from_a_mapped_route_and_first_trains_date_fills_the_date_tile():
    from infra_tracker import geo
    sq = lambda x0: {"type": "Polygon", "coordinates": [[[x0, 0], [x0 + 1, 0], [x0 + 1, 1], [x0, 1], [x0, 0]]]}  # noqa: E731
    index = geo.AreaIndex([("Gujarat", sq(0)), ("Maharashtra", sq(1)), ("Goa", sq(2))])
    line = {"type": "LineString", "coordinates": [[0.2, 0.5], [0.8, 0.5], [1.2, 0.5], [1.8, 0.5], [2.01, 0.5]]}
    assert rail_export.states_from_route(line, index) == ["Gujarat", "Maharashtra"]  # one border point is not a state
    assert rail_plain.where({"states": ["Gujarat"], "state_source": "map"})["note"] == plain.t("rail.where.from_map")
    facts = [{"field": "ms", "value": {"step": "sections_open", "state": "not_yet", "expected": "2027-08"},
              "as_of": "2026-06-12", "source": "rail_pib", "source_url": "https://pib/x", "evidence": "expected in August 2027",
              "quote_verified": True},
             {"field": "ms", "value": {"step": "works", "state": "partial"}, "as_of": "2026-08-12", "source_url": "https://y"}]
    e = rail_export.expected_opening(facts)
    assert e["date"] == "2027-08" and e["url"] == "https://pib/x"
    assert rail_export.expected_opening(facts[1:]) is None


def test_summary_and_strings():
    b = M.build("rail", [])
    assert all(s["state"] == "unknown" for s in b["steps"]) and b["next"] == "announced"
    assert M.summary(b) == {"mode": "rail", "reached": None, "next": "announced", "done": 0, "known": 0, "total": 9}
    s = plain.strings()
    for mode, steps in M.MODES.items():
        for k in steps:
            assert f"ms.step.{k}" in s
    for st in M.STATES:
        assert f"ms.state.{st}" in s


# --- rail statuses ------------------------------------------------------------------------------------------------


def test_new_rail_statuses_have_plain_words_and_are_never_late():
    s = plain.strings()
    for k in ("announced", "dpr"):
        assert k in rail_registry.STATUS_KEYS and f"rail.status.{k}" in s and f"rail.status.{k}.long" in s
        assert rail_registry.STATUS_STAGE[k] == "concept_dpr"
    assert plain.t("rail.status.announced") == "Announced, not approved"
    assert plain.t("rail.status.dpr") == "Project report being prepared"
    r = {"status_key": "dpr", "status": {"source": "rail_sansad", "as_of": "2026-08-05", "url": "https://ls"},
         "target_completion": "2027-08", "kind": "high_speed", "length_km": None}
    rail_export.recompute_late(r, date(2030, 1, 1))
    assert r["late"] is None and r["late_by_days"] is None
    blk = rail_plain.status_block(r, date(2030, 1, 1))
    assert blk["late"] is None and blk["late_text"] == plain.t("rail.late.not_approved")
    assert "not approved yet" in blk["story"]["text"]
    assert rail_plain.what(r)["text"] == plain.t("rail.what.high_speed.planned.no_km")


# --- corridor lists (rail_hsr) ------------------------------------------------------------------------------------

FLAGS = [{"key": "hsr:nhsrcl-mumbai-ahmedabad-hsr", "agency": "hsr", "name": "Mumbai–Ahmedabad High Speed Rail (bullet train)",
          "kind": "high_speed", "executing_agency": "NHSRCL", "stations": ["Mumbai", "Ahmedabad"],
          "aliases": ["MAHSR", "bullet train"]},
         {"key": "hsr:nhsrcl-delhi-varanasi-hsr", "agency": "hsr", "name": "Delhi–Varanasi High Speed Rail (bullet train)",
          "kind": "high_speed", "dpr_agency": "NHSRCL", "stations": ["Delhi", "Agra", "Varanasi"], "states": ["Delhi", "Uttar Pradesh"],
          "announced_in": "budget-2026", "progress_sentences": False},
         {"key": "hsr:nhsrcl-mumbai-pune-hsr", "agency": "hsr", "name": "Mumbai–Pune High Speed Rail (bullet train)",
          "kind": "high_speed", "dpr_agency": "NHSRCL", "stations": ["Mumbai", "Pune"], "states": ["Maharashtra"],
          "also_listed_as": ["Mumbai–Pune–Hyderabad"], "announced_in": "budget-2026", "progress_sentences": False},
         {"key": "hsr:nhsrcl-varanasi-siliguri-hsr", "agency": "hsr", "name": "Varanasi–Siliguri High Speed Rail (bullet train)",
          "kind": "high_speed", "stations": ["Varanasi", "Patna", "Siliguri"], "states": ["Uttar Pradesh", "Bihar", "West Bengal"],
          "announced_in": "budget-2026", "progress_sentences": False}]
CFG = {"flagship": FLAGS, "tender_org": []}

LS_2026 = """GOVERNMENT OF INDIA
LOK SABHA
UNSTARRED QUESTION NO. 2899
(a) the details of the current status of the 306 km Chennai-Bengaluru corridor and the Delhi-Agra-Varanasi line;
ANSWER
(a) to (d): Presently, the Mumbai-Ahmedabad High Speed Rail (MAHSR) Project (508 km) is under execution.
Further, the Government has announced the development of the following seven new High-Speed Rail (HSR) corridors in the Union Budget 2026-27:-
(i) Mumbai–Pune
(ii) Pune–Hyderabad
(vi) Delhi–Varanasi
(vii) Varanasi–Siliguri
Post Budget announcement, the cost updation, alignment finalization & land survey etc. have been taken up in Detailed Project Report (DPR). The details of the stations/cities covered, investment, route length, benefits such as travel time etc. can be firmed up only after DPR is finalised.
"""
LS_2023 = """ANSWER
(a) to (e): Ministry of Railways has assigned the task of preparing Detailed Project Report (DPR) of following seven High Speed Rail (HSR) Corridors to NHSRCL. The DPRs are in different stages of study:- i. Delhi - Varanasi ii. Delhi - Ahmedabad iii. Mumbai - Pune - Hyderabad None of the above corridor is sanctioned as yet.
Government has decided to undertake survey/preparation of Detailed Project Report (DPR) for the DFCs on the following routes: (i) Mumbai - Pune (ii) Delhi - Varanasi.
"""
PIB_2026 = ("As part of its long-term vision, the Government has announced the development of seven high-speed rail "
            "corridors between cities as ‘growth connectors’ to promote environmentally sustainable passenger transport "
            "systems. These corridors include Mumbai–Pune, Pune–Hyderabad, Hyderabad–Bengaluru, Hyderabad–Chennai, "
            "Chennai–Bengaluru, Delhi–Varanasi and Varanasi–Siliguri.\nShri Vaishnaw said that, together, the seven "
            "high-speed corridors span nearly 4,000 kilometres and are expected to attract investments of approximately "
            "₹16 lakh crore.")


def test_chain_matching_ends_parts_and_synonyms():
    flags = rail_hsr.corridor_flags(CFG)
    assert [f["key"] for f in flags] == ["hsr:nhsrcl-delhi-varanasi-hsr", "hsr:nhsrcl-mumbai-pune-hsr",
                                         "hsr:nhsrcl-varanasi-siliguri-hsr"]  # the MAHSR keeps its own rules
    m = lambda s: [(f["key"].split("-", 1)[1], part) for f, part in rail_hsr.match_chain(rail_hsr.chain_tokens(s), flags)]
    assert m("Delhi-Noida-Agra-Kanpur-Lucknow-Varanasi") == [("delhi-varanasi-hsr", None)]
    assert m("Varanasi–Patna–Siliguri") == [("varanasi-siliguri-hsr", None)]
    assert m("Pune - Mumbai") == [("mumbai-pune-hsr", None)]
    assert m("Mumbai - Pune - Hyderabad") == [("mumbai-pune-hsr", "Mumbai–Pune–Hyderabad")]
    assert m("Mumbai-Ahmedabad") == [] and m("Delhi") == []
    assert rail_hsr.canon("Bangalore") == "bengaluru"


def _doc(conn, source, key, title, published, body, meta=None):
    from infra_tracker.sources.docs import doc_id
    conn.execute(db.documents.insert().values(
        id=doc_id(source, key), source=source, kind="x", url=f"https://example.gov.in/{key}", title=title,
        published_at=published, body=body, meta=db.dumps(meta or {"rail_kind": "hsr"}), content_hash=key,
        first_seen_at=db.now_iso(), last_seen_at=db.now_iso()))


@pytest.fixture
def hsr_engine(engine):
    rc.ensure_tables(engine)
    with engine.begin() as conn:
        _doc(conn, "rail_sansad", "LS-2899", "Lok Sabha 18 Unstarred Q.2899: High Speed Rail Corridors", "2026-08-05", LS_2026)
        _doc(conn, "rail_sansad", "LS-977", "Lok Sabha 17 Unstarred Q.977: High Speed Rail Corridor", "2023-02-08", LS_2023)
        _doc(conn, "rail_pib", "2221838", "Record CapEx; High Speed Connectivity", "2026-02-01", PIB_2026)
    return engine


def test_corridor_facts_from_lists_question_text_and_dfc_lines_ignored(hsr_engine):
    with hsr_engine.connect() as conn:
        obs = rail_hsr.observations(conn, CFG)
    facts = {}
    for o in obs:
        for f in o["facts"]:
            facts.setdefault(o["flagship"], []).append((o["as_of"], f["field"], json.dumps(f["value"], sort_keys=True)))
    dv = facts["hsr:nhsrcl-delhi-varanasi-hsr"]
    j = lambda **v: json.dumps(v, sort_keys=True)
    assert ("2026-02-01", "ms", j(step="announced", state="done")) in dv
    assert ("2026-08-05", "ms", j(step="dpr", state="partial")) in dv
    assert ("2026-08-05", "ms", j(step="dpr", state="partial", note="not_finalised")) in dv
    assert ("2023-02-08", "ms", j(step="dpr", state="partial")) in dv
    assert ("2023-02-08", "ms", j(step="sanction", state="not_yet", note="none_sanctioned")) in dv
    assert ("2023-02-08", "dpr_agency", '"NHSRCL"') in dv
    assert any(f == "combined_estimate" for _, f, _ in dv)
    # the 2023 answer's DFC survey sentence gives no survey fact; the question's "Delhi-Agra-Varanasi" is not read
    assert not any(d == "2023-02-08" and '"survey"' in v for d, f, v in dv)
    mp = facts["hsr:nhsrcl-mumbai-pune-hsr"]
    assert ("2023-02-08", "ms", j(step="dpr", state="partial", part_of="Mumbai–Pune–Hyderabad")) in mp


def test_snapshot_gives_dpr_status_no_target_and_export_milestones(hsr_engine, tmp_path):
    st = rail_registry.snapshot(hsr_engine, CFG, today=date(2026, 11, 25), run_id="h1", geometry={})
    assert st["quotes_unverified"] == 0
    files = rail_export.build_files(hsr_engine, date(2026, 11, 25), "2.12")
    files.pop("_index_entry")
    card = files["rail/projects/hsr-nhsrcl-delhi-varanasi-hsr.json"]
    assert card["status"]["key"] == "dpr" and card["status"]["late"] is None
    assert card["status"]["label"] == "Project report being prepared"
    assert card["facts"]["target_completion"] is None and card["facts"]["dpr_agency"] == "NHSRCL"
    assert "about ₹16 lakh crore" in card["plain"]["cost"]["text"] and "nearly 4,000 km" in card["plain"]["cost"]["text"]
    ms = {s["key"]: s for s in card["milestones"]["steps"]}
    assert card["milestones"]["mode"] == "hsr"
    assert ms["announced"]["state"] == "done" and ms["announced"]["date"] == "2026-02-01"
    assert ms["dpr"]["state"] == "partial" and ms["dpr"]["date"] == "2026-08-05"
    assert ms["sanction"]["state"] == "not_yet" and ms["works"]["state"] == "not_yet"
    assert card["milestones"]["next"] == "survey"  # the land survey is under way inside the DPR
    mins = {r["id"]: r for r in files["rail/projects.min.json"]["rows"]}
    assert mins["hsr-nhsrcl-delhi-varanasi-hsr"]["ms"]["reached"] == "dpr"
    assert mins["hsr-nhsrcl-delhi-varanasi-hsr"]["late_by_days"] is None
    idx = files["rail/index.json"]
    assert idx["late"]["count"] == 0 and idx["totals"]["by_status"]["dpr"] >= 1
    assert idx["milestones"]["hsr"]["reached"]["dpr"] >= 1
    for rel, obj in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(obj if isinstance(obj, bytes) else json.dumps(obj, default=str).encode())
    (tmp_path / "strings.en.json").write_text(plain.STRINGS_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    assert rail_export.check(tmp_path) == []


# --- rail evidence for ordinary Indian Railways works ---------------------------------------------------------------


def _f(field, value, as_of="2026-03-25", source="rail_sansad", kind="official", url="https://ls/1", quote="q"):
    return {"field": field, "value": value, "as_of": as_of, "source": source, "source_kind": kind, "source_url": url,
            "evidence": quote, "quote_verified": True, "data": {}}


def test_rail_works_evidence_cabinet_sanction_taken_up_and_open_km():
    r = {"agency": "rail", "sanctioned_cost_inr": 21920000000, "target_completion": "2028-09", "physical_pct": None,
         "commissioned_km": 30.0, "length_km": 104.0, "sections": [], "progress_items": {}, "status_key": "partly_commissioned"}
    facts = [_f("sanction_date", "2025-09-24", source="rail_pib", url="https://pib/1"),
             _f("list_status", "taken_up"), _f("commissioned_km", {"done": 30.0, "total": 104.0}, url="https://ls/2"),
             _f("list_status", "taken_up", source="rail_osm", kind="community", url="https://osm")]
    b = rail_milestones.block(r, facts, tenders=[{"tender_id": "T1", "title": "Doubling works", "published_at": "2025-12-01",
                                                  "closing_at": None, "status": "closed", "value_cr": 12.5, "org": "RVNL",
                                                  "url": None}])
    st = {s["key"]: s for s in b["steps"]}
    assert b["mode"] == "rail"
    assert st["sanction"]["state"] == "done" and st["sanction"]["date"] == "2025-09-24"
    assert st["sanction"]["figure_text"] == "₹2,192 crore" and "Sep-2028" in st["sanction"]["note"]
    assert st["survey"]["basis"] == "implied" and st["dpr"]["basis"] == "implied"
    assert st["works"]["state"] == "partial"
    assert st["sections_open"]["state"] == "partial" and st["sections_open"]["figure_text"] == "30 of 104 km"
    assert st["tenders"]["state"] == "done" and st["tenders"]["count"] == 1 and st["tenders"]["tier"] == "derived"
    assert st["land"]["state"] == "unknown"
    assert M.check(b) == []


def test_community_facts_never_make_a_step():
    b = rail_milestones.block({"agency": "rail"}, [_f("list_status", "completed", source="rail_osm", kind="community")])
    assert all(s["state"] == "unknown" for s in b["steps"])


def test_mahsr_status_sentences_become_milestone_facts():
    o = {"facts": [], "quote": "", "as_of": "2022-04-06"}
    rail_registry._hsr_milestone_sentence(o, "The Government has sanctioned the first High Speed Rail Corridor between "
                                             "Mumbai and Ahmedabad in December, 2015 with technical & financial assistance")
    rail_registry._hsr_milestone_sentence(o, "Out of total land requirement of approx. 1396 ha., about 1193 ha. Land has been acquired.")
    rail_registry._hsr_milestone_sentence(o, "Out of total 28 tender packages, 24 tender packages have been awarded.")
    rail_registry._hsr_milestone_sentence(o, "The first high-speed rail service is expected to commence in August 2027 .")
    vals = [f["value"] for f in o["facts"]]
    assert {"step": "sanction", "state": "done", "date": "2015-12"} in vals
    assert {"step": "land", "state": "partial", "done": 1193.0, "total": 1396.0, "unit": "ha"} in vals
    assert {"step": "awarded", "state": "partial", "done": 24, "total": 28} in vals
    assert {"step": "sections_open", "state": "not_yet", "expected": "2027-08"} in vals
    ev = rail_milestones.ms_fact_evidence(_f("ms", vals[1]))
    assert ev["figure"] == 85.5 and ev["figure_text"] == "1,193 of 1,396 ha"


def test_hsr_corridor_tender_target_takes_its_dpr_tender_not_the_mahsr():
    from types import SimpleNamespace
    from infra_tracker.sources import rail_tenders
    from infra_tracker.tender_link import Target, TenderView, score_target
    f = {"key": "hsr:nhsrcl-chennai-bengaluru-hsr", "stations": ["Chennai", "Bengaluru"],
         "tender_terms": [r"\bCBHSR\b"], "progress_sentences": False}
    row = SimpleNamespace(public_id="hsr-nhsrcl-chennai-bengaluru-hsr", id=f["key"], name="Chennai–Bengaluru HSR")
    cb = rail_tenders.hsr_target(row, f, [r"National High Speed Rail Corporation"])
    mahsr = Target(project_id="hsr-nhsrcl-mumbai-ahmedabad-hsr", terms=rail_tenders.FLAGSHIP_TERMS["hsr:nhsrcl-mumbai-ahmedabad-hsr"],
                   orgs=[r"National High Speed Rail Corporation"], min_terms=1)
    title = ("Works for Carrying out Preconstruction activities and Updating of DPR information for Chennai Bengaluru "
             "Section of the Chennai-Bengaluru HSR corridor (CBHSR).")
    tv = TenderView("T1", "cppp", "National High Speed Rail Corporation Limited", "National High Speed Rail Corporation Limited",
                    title, title, "Delhi", None, "rail", "consultancy")
    assert score_target(cb, tv)[0] >= 0.6 and score_target(mahsr, tv)[0] == 0.0
    other = TenderView("T2", "cppp", "National High Speed Rail Corporation Limited", "National High Speed Rail Corporation Limited",
                       "DPR for Hyderabad - Bengaluru HSR", "DPR for Hyderabad - Bengaluru HSR", None, None, "rail", None)
    assert score_target(cb, other)[0] == 0.0  # one end city is not enough


def test_reached_stops_at_a_gate_not_yet_done():
    b = M.build("hsr", [M.ev("dpr", "partial", date="2026-08-05", url="https://d"),
                        M.ev("sanction", "not_yet", date="2026-08-05", url="https://n"),
                        M.ev("tenders", "done", date="2020-02", url="https://t", tier="specialist")])
    assert b["reached"] == "dpr"  # survey / DPR tenders before a sanction are not "the tenders stage"
    assert {s["key"]: s["state"] for s in b["steps"]}["tenders"] == "done"


def test_full_commissioning_is_dated_by_the_report_that_says_so():
    """Western DFC: "1506 of 1506 km" must carry the date of the first answer that reports that much (2026), not of
    the first answer that ever counted kilometres (1046 km in 2023)."""
    from infra_tracker import milestones as M
    from infra_tracker.sources import rail_milestones as RM

    def km(done, total, as_of, n):
        return {"field": "commissioned_km", "value": {"done": done, "total": total}, "as_of": as_of,
                "source": "rail_sansad", "source_kind": "official", "source_url": f"https://sansad.example/{n}",
                "evidence": f"{done:.0f} Km of WDFC has been commissioned", "quote_verified": True}

    facts = [km(1046.0, None, "2023-08-02", 1), km(1176.0, 1506.0, "2023-12-13", 2), km(1404.0, 1506.0, "2026-02-11", 3),
             km(1506.0, 1506.0, "2026-08-05", 4), km(1506.0, 1506.0, "2026-08-12", 5)]
    r = {"commissioned_km": 1506.0, "length_km": 1506.0, "sections": [], "status_key": "commissioned"}
    block = M.build("rail", RM.evidence(r, facts))
    step = next(s for s in block["steps"] if s["key"] == "sections_open")
    assert step["state"] == "done" and step["figure_text"].startswith("1506 of 1506")
    assert step["date"] == "2026-08-05" and step["url"].endswith("/4")
    # an earlier answer that says "completed and commissioned" (no kilometres) is the first report: it dates the
    # step, and the full length still shows beside it
    said = {"field": "list_status", "value": "completed", "as_of": "2026-07-22", "source": "rail_sansad",
            "source_kind": "official", "source_url": "https://sansad.example/0",
            "evidence": "The work on EDFC & WDFC has been completed and commissioned.", "quote_verified": True}
    step0 = next(s for s in M.build("rail", RM.evidence(r, [said, *facts]))["steps"] if s["key"] == "sections_open")
    assert step0["date"] == "2026-07-22" and step0["url"].endswith("/0") and step0["figure_text"].startswith("1506 of 1506")
    # still under way: the newest count is dated by the report that gives it
    r2 = {"commissioned_km": 1404.0, "length_km": 1506.0, "sections": [], "status_key": "partly_commissioned"}
    step2 = next(s for s in M.build("rail", RM.evidence(r2, facts[:3]))["steps"] if s["key"] == "sections_open")
    assert step2["state"] == "partial" and step2["date"] == "2026-02-11" and step2["url"].endswith("/3")
