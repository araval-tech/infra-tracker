"""MoSPI's Flash Report rows of the railway ministry and of MoHUA's urban public transport (sources/mospi_transit.py):
parsing, 1:1 linking to rail projects and metro projects / lines, and what the rail and metro registries take."""

import json
from datetime import date
from pathlib import Path

from sqlalchemy import select

from infra_tracker import db
from infra_tracker.sources import metro_catalogue as mc
from infra_tracker.sources import metro_registry as mr
from infra_tracker.sources import metro_store as ms
from infra_tracker.sources import mospi_flash as M
from infra_tracker.sources import mospi_transit as T
from infra_tracker.sources import rail_registry as rr

FIX = Path(__file__).parent / "fixtures"
# words of three real pages of the October 2026 edition, cut to a few rows: MoHUA's urban public transport heading
# and its first metro rows (two pages), and the railway ministry's heading and its first rows
PAGES = json.loads((FIX / "mospi" / "flash_2026-10_transit_pages.json").read_text(encoding="utf-8"))
URL = "https://www.mospi.gov.in/uploads/publications_reports/x_FlashReport_October_2026_(1)_.pdf"


def _rows():
    p = M.parse_pages(PAGES)
    return p, [M.normalise(r, p["month"]) for r in p["rows"]]


def test_parse_keeps_railway_and_urban_transport_rows():
    p, rows = _rows()
    assert p["month"] == "2026-10"
    by = {r["sl"]: r for r in rows}
    assert sorted(by) == [259, 260, 264, 265, 266, 267, 268, 533, 534, 535]
    assert {(r["ministry"], r["sector"]) for r in rows} == {
        ("Ministry of Housing & Urban Affairs", "Urban Public Transport"), ("Ministry of Railways", "Railways")}
    b = by[268]
    assert (b["code"], b["agency"], b["states"], b["name"]) == (
        "702635", "Bengaluru Metro Rail", ["Karnataka"], "Construction of Bangalore Metro Rail Project Phase 2.")
    assert (b["doc_original"], b["doc_revised"], b["cost_original_cr"], b["cost_revised_cr"], b["progress_pct"]) == (
        "2021-03", "2026-09", 26405.14, 30695.12, 96.2)
    n = by[533]
    assert (n["agency"], n["state"], n["name"], n["approval"], n["start"]) == (
        "CAO/C/SCoR SCoR mor", "Andhra Pradesh", "Nadikude-Srikalahasti 308.7 km", "2012-03", "2015-08")
    assert (n["doc_original"], n["doc_revised"], n["cost_original_cr"], n["cost_revised_cr"], n["expenditure_cr"]) == (
        "2027-05", "2028-03", 2312.0, 5906.03, 2577.79)
    # other ministries and MoHUA's other sectors are not read
    assert not M.kept("Ministry of Power", "Electricity Generation")
    assert not M.kept("Ministry of Housing & Urban Affairs", "Waste & Water")
    assert M.kept("Ministry of Housing & Urban Affairs", "Urban Public Transport")
    assert M.is_road({"ministry": None}) and not M.is_road(n)


def test_rail_names_agencies_lengths():
    assert T.rail_agency("CAO/C/SCoR SCoR mor") == (None, "SCOR")
    assert T.rail_agency("CMD / RVNL RVNL mor") == ("RVNL", None)
    assert T.rail_agency("CGM Electrical IRCON WCR mor") == ("IRCON", "WCR")
    assert T.rail_agency("DyCEE/TRD/HQ/SWR/UBL CORE mor") == ("CORE", None)
    assert T.clean_rail_name("South Central Railway - Doubling between Gooty-Pendakallu 29.225 km PB73/2023-24/NR") \
        == "Doubling between Gooty – Pendakallu"
    assert T.clean_rail_name("Shimoga-Shikaripura-Ranebennur 103 km umbrella work PB23/2018-19/NR") == \
        "Shimoga – Shikaripura – Ranebennur"
    assert "Mudkhed" not in T.clean_rail_name("Akola-Dhone via Purna excl. Purna- Mudkhed incl Dhone bypass")
    assert T.km_of("Nadikude-Srikalahasti 308.7 km") == 308.7
    assert T.km_of("Bhuj-Naliya 101.35 km with extension from Naliya to Vayor 24.65 km") is None
    assert T.kind_of_row({"ministry": "Ministry of Railways", "name": "Noapara-Barasat - Construction of Metro railway"}) \
        == "metro"


def _rec(rid, name, kind, km, states, cost=None, aliases=()):
    from infra_tracker.sources.rail_common import place_tokens
    names = [name, *aliases]
    return {"id": rid, "public_id": rid.replace(":", "-"), "name": name, "kind": kind, "km": km, "states": set(states),
            "zone": None, "body": None, "costs": [cost] if cost else [], "tokens": [place_tokens(n) for n in names]}


def _row(name, *, states=("Andhra Pradesh",), orig=2312.0, rev=5906.03, agency="CAO/C/SCoR SCoR mor"):
    return {"name": name, "agency": agency, "states": db.dumps(list(states)), "state": states[0],
            "cost_original_cr": orig, "cost_revised_cr": rev, "ministry": "Ministry of Railways"}


def test_match_rail_one_record_or_held():
    recs = [_rec("rail:a", "Nadikude – Srikalahasti New Line", "new_line", 309, ["Andhra Pradesh"], 3407),
            _rec("rail:b", "Gooty – Pendekallu doubling", "doubling", 29, ["Andhra Pradesh"], 352),
            _rec("rail:c", "Itarsi – Nagpur 3rd Line", "third_line", 280, ["Madhya Pradesh"], 2450),
            _rec("rail:d", "Itarsi – Nagpur 4th Line", "fourth_line", 297, ["Madhya Pradesh"], 5010),
            _rec("rail:e", "Katni – Singrauli Doubling", "doubling", 257, ["Madhya Pradesh"]),
            _rec("rail:f", "Katni – Singrauli 3rd and 4th line", "third_fourth_line", 251, ["Madhya Pradesh"])]
    # our cost (3,407) lies between the report's original and revised cost: a revision in between, so it agrees
    m = T.match_rail(_row("Nadikude-Srikalahasti 308.7 km"), recs)
    assert (m["status"], m["registry_id"]) == ("accepted", "rail:a")
    assert m["reasons"][0].startswith("places: 100%")
    m = T.match_rail(_row("Doubling between Gooty-Pendakallu 29.225 km PB73/2023-24/NR", orig=351.83, rev=351.83), recs)
    assert (m["status"], m["registry_id"]) == ("accepted", "rail:b")  # spelling-tolerant: Pendakallu ~ Pendekallu
    # a cost far from ours: held, never guessed
    m = T.match_rail(_row("Gooty-Pendakallu 29 km", orig=900, rev=None), recs)
    assert m["status"] == "held" and "cost differs" in m["why"]
    # another state: held
    m = T.match_rail(_row("Nadikude-Srikalahasti 308.7 km", states=("Odisha",)), recs)
    assert m["status"] == "held" and "is in Andhra Pradesh" in m["why"]
    # two records by name, one ruled out by its cost: the other is the match
    m = T.match_rail(_row("Itarsi-Nagpur bal. 280 km", states=("Madhya Pradesh",), orig=2450, rev=2550), recs)
    assert (m["status"], m["registry_id"]) == ("accepted", "rail:c") and "ruled out" in m["reasons"][-1]
    # two records by name and nothing to tell them apart: held
    m = T.match_rail(_row("Katni-Singrauli (261 km)", states=("Madhya Pradesh",), orig=1500, rev=None), recs)
    assert m["status"] == "held" and m["why"].startswith("more than one rail project fits")
    # not a line: signalling, electrification
    assert T.match_rail(_row("Provision of indigenous train collision avoidance system 1563 rkm"), recs)["status"] \
        == "skipped"
    assert T.match_rail(_row("Birur-Talguppa (161 rkm)", agency="DyCEE/TRD/HQ/SWR/UBL CORE mor"), recs)["status"] \
        == "skipped"
    assert T.match_rail(_row("Kotipalli-Narsapur 57.21 km"), recs) == {
        "status": "held", "why": "no rail project of ours has these places"}


def test_revised_cost_only_when_a_revision():
    assert T.revised_cost({"cost_original_cr": 2312.0, "cost_revised_cr": 5906.03}) == 5906.03
    assert T.revised_cost({"cost_original_cr": 351.83, "cost_revised_cr": 351.83}) is None
    assert T.revised_cost({"cost_original_cr": 1454.0, "cost_revised_cr": 455.86}) is None  # far below: not used


def test_match_metro_project_line_or_held():
    cat = mc.load()
    _, rows = _rows()
    by = {r["sl"]: {**r, "states": db.dumps(r["states"])} for r in rows}
    m = T.match_metro(by[268], cat, {})
    assert (m["status"], m["entity_id"]) == ("accepted", "project:bmrcl-phase-2")  # a phase of four lines
    m = T.match_metro(by[264], cat, {})
    assert (m["status"], m["entity_id"]) == ("accepted", "project:ahmedabad-2a")
    # a cost of ours far from the report's: held
    cost = {"field": "cost", "value": {"number": 9000.0, "kind": "sanctioned"}, "verified": True, "tier": "official",
            "source": "pib"}
    m = T.match_metro(by[259], cat, {"project:patna-metro": [cost]})
    assert m["status"] == "held" and "cost differs" in m["why"]
    # another city's corporation: held
    m = T.match_metro({**by[267], "agency": "Chennai Metro Rail Limited [CMRL]"}, cat, {})
    assert m["status"] == "held" and "is not BMRCL's" in m["why"]
    # a station precinct is not a metro line
    m = T.match_metro({**by[267], "name": "Kalyan Station Precinct Improvement Project"}, cat, {})
    assert m["status"] == "skipped"
    # a Kolkata metro line built by the railway ministry: the line its two ends name
    m = T.match_metro({**by[533], "name": "Noapara-Barasat via Bimanbandar - Construction of Metro railway 18.13 km",
                       "states": db.dumps(["West Bengal"]), "agency": "CMD / RVNL RVNL mor"}, cat, {})
    assert (m["status"], m["entity_id"]) == ("accepted", "line:kolkata-yellow-line")


def _ingest(engine, monkeypatch, raws, month="2026-10"):
    monkeypatch.setattr(M, "parse_pdf", lambda content: {"month": month, "rows": raws, "stats": {}, "pages": 1})
    return M.ingest(engine, None, {"month": month, "url": URL, "title": "t", "published": "2026-11-25"},
                    b"%PDF" + URL.encode(), log=lambda *_: None)


def _rail_record(conn, rid, name, kind, km, states, cost_cr=None, aliases=()):
    conn.execute(db.registry_projects.insert().values(
        id=rid, agency="rail", native_id=rid.split(":")[1], public_id=rid.replace(":", "-"), layer="rail_registry",
        name=name, states=db.dumps(states), length_km=km, status_key="sanctioned", version=1, present=True,
        attrs=db.dumps({"kind": kind, "aliases": [name, *aliases],
                        "sanctioned_cost_inr": int(cost_cr * 1e7) if cost_cr else None})))


def test_link_and_what_the_registries_read(engine, monkeypatch):
    M.ensure_tables(engine)
    ms.metadata.create_all(engine)
    p = M.parse_pages(PAGES)
    with engine.begin() as conn:
        _rail_record(conn, "rail:ir-nadikude-srikalahasti-new-line", "Nadikude – Srikalahasti New Line", "new_line",
                     309.0, ["Andhra Pradesh"], 3407.0)
        _rail_record(conn, "rail:ir-gooty-pendekallu-doubling", "Gooty – Pendekallu doubling", "doubling", 29.0,
                     ["Andhra Pradesh"])
        # a sanction and a sanctioned cost of Bangalore's phase 2 from PIB: the report's own only add to them
        for fid, field, value in (("f1", "sanctioned", {"date": "2014-02-24", "body": "Union Cabinet"}),
                                  ("f2", "cost", {"number": 26405.14, "kind": "sanctioned"})):
            conn.execute(ms.metro_facts.insert().values(
                id=fid, subject="project:bmrcl-phase-2", field=field, value=db.dumps(value), as_of="2014-02-24",
                source="pib", tier="official", source_url="https://pib.gov.in/x", published_at="2014-02-24",
                quote="q", verified=True, extractor="rule", confidence=0.9))
    _ingest(engine, monkeypatch, p["rows"])
    out = M.link_and_publish(engine, log=lambda *_: None)
    assert out["rows_rail_accepted"] == 2 and out["rows_rail_held"] == 1  # the rail-over-rail flyover: no record
    with engine.connect() as conn:
        rows = {r.sl: r for r in conn.execute(select(M.mospi_rows))}
        obs = T.rail_observations(conn)
        by_subject = mr.load_inputs(conn)[0]
        held = T.held_rows(conn)
    assert (rows[533].match, rows[533].registry_id) == ("accepted", "rail:ir-nadikude-srikalahasti-new-line")
    assert (rows[268].match, rows[268].entity_id) == ("accepted", "project:bmrcl-phase-2")
    assert rows[535].match == "held" and {r["sl"] for r in held} == {535}
    # nothing of a railway or metro row goes to the road publication
    from infra_tracker import enrich_store as es
    with engine.connect() as conn:
        assert not conn.execute(select(es.enrich_events)).first()
    # the rail registry: one observation per linked row, routed by id
    o = next(o for o in obs if o["rid"] == "rail:ir-nadikude-srikalahasti-new-line")
    facts = {(f["field"], json.dumps(f["value"])) for f in o["facts"]}
    assert ("sanction_date", '"2012-03"') in facts and ("sanctioned_cost_cr", "2312.0") in facts
    assert ("reported_cost_cr", "5906.03") in facts  # the revised cost
    assert ("target_completion", json.dumps({"date": "2027-05", "basis": "original"})) in facts
    assert ("target_completion", json.dumps({"date": "2028-03", "basis": "report"})) in facts
    assert ("list_status", '"taken_up"') in facts and ("progress_pct", "42.0") in facts
    assert all(f["quote_verified"] for f in o["facts"]) and o["url"] == URL
    # the metro registry: the phase's facts; no second sanction or sanctioned cost beside PIB's
    mf = [f for f in by_subject["project:bmrcl-phase-2"] if f["source"] == "mospi"]
    assert {f["field"] for f in mf} == {"cost", "target_date", "progress_pct"}
    assert [f["value"]["number"] for f in mf if f["field"] == "cost"] == [30695.12]
    assert sorted((f["value"]["basis"], f["value"]["date"]) for f in mf if f["field"] == "target_date") == [
        ("sanction", "2021-03"), ("stated", "2026-09")]
    ctx = mr._project_ctx(mc.cached(), "bmrcl-phase-2", by_subject["project:bmrcl-phase-2"])
    assert [o["cost_cr"] for o in ctx["cost_lineage"]] == [26405.14, 30695.12]
    assert ctx["cost_lineage"][1]["vs_first"]["pct"] == 16.2
    assert [t["date"] for t in ctx["targets"]] == ["2021-03", "2026-09"]
    assert ctx["sanctioned"][0]["date"] == "2014-02-24"  # PIB's exact date, not the report's month


def test_rail_registry_takes_the_rows_by_id():
    existing = [{"id": "rail:ir-x-y-new-line", "agency": "rail", "name": "X – Y New Line", "length_km": 50.0,
                 "attrs": {"kind": "new_line", "aliases": ["X – Y New Line"]}}]
    doc = {"id": "d", "url": URL, "title": "Flash", "published_at": "2026-11-25"}
    o = rr._obs("mospi_flash", doc, name="Somewhere Else", quote="q")  # the name plays no part: the id does
    o["rid"], o["as_of"] = "rail:ir-x-y-new-line", "2026-10"
    rr._fact(o, "target_completion", {"date": "2025-12", "basis": "report"}, confidence=0.85)
    rr._fact(o, "list_status", "taken_up", confidence=0.85)
    clusters = rr.resolve(existing, [o], {})
    c = next(c for c in clusters if c.rid == "rail:ir-x-y-new-line")
    assert c.obs == [o] and c.aliases == ["X – Y New Line"]
    row = rr.build_row(c, rr.facts_for(c), date(2026, 12, 5))
    assert (row["status_key"], row["target_completion"], row["late"]) == ("under_construction", "2025-12", True)
    # an official completion stands: the report's "ongoing" listing never undoes it
    done = rr._obs("rail_sansad", {**doc, "id": "s", "published_at": "2026-08-01"}, name="X – Y New Line", quote="q")
    rr._fact(done, "list_status", "completed", confidence=0.9)
    c.obs.append(done)
    assert rr.build_row(c, rr.facts_for(c), date(2026, 12, 5))["status_key"] == "commissioned"


def test_rail_target_text_original():
    from infra_tracker.sources import rail_plain
    assert str(rail_plain.target_text({"date": "2027-05", "basis": "original"})) == \
        "by May-2027 (MoSPI's original date)"


def test_registries_read_nothing_before_the_new_columns(engine):
    """The rail and metro snapshots run before the daily `mospi` step: tables of the first release (no ministry /
    parser columns yet) give them nothing, and no error."""
    from sqlalchemy import text
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE mospi_reports (id VARCHAR(64) PRIMARY KEY, url TEXT, month VARCHAR(7), "
                          "first_seen_at VARCHAR(40), text TEXT)"))
        conn.execute(text("CREATE TABLE mospi_rows (id VARCHAR(64) PRIMARY KEY, report_id VARCHAR(64), "
                          "match VARCHAR(20), name TEXT)"))
        conn.execute(text("INSERT INTO mospi_reports VALUES ('r', 'u', '2026-10', '2026-12-01', '')"))
    with engine.connect() as conn:
        assert T.rail_observations(conn) == [] and T.metro_facts(conn, {}) == []


def test_rail_report_dates_fill_a_gap_costs_only_rise():
    existing = [{"id": "rail:ir-alpha-betapur-new-line", "agency": "rail", "name": "Alpha – Betapur New Line", "length_km": 50.0,
                 "attrs": {"kind": "new_line", "aliases": ["Alpha – Betapur New Line"]}}]
    doc = {"id": "d", "url": URL, "title": "Flash", "published_at": "2026-11-25"}
    o = rr._obs("mospi_flash", doc, name="Alpha-Betapur 50 km", quote="q")
    o["rid"], o["as_of"] = "rail:ir-alpha-betapur-new-line", "2026-10"
    rr._fact(o, "target_completion", {"date": "2028-03", "basis": "report"}, confidence=0.85)
    rr._fact(o, "reported_cost_cr", 900.0, confidence=0.85)
    pib = rr._obs("rail_pib", {**doc, "id": "p", "published_at": "2024-03-01"}, name="Alpha – Betapur New Line", quote="q")
    rr._fact(pib, "target_completion", {"date": "2025-03", "basis": "stated"}, confidence=0.9)
    rr._fact(pib, "reported_cost_cr", 1000.0, confidence=0.9)
    c = next(c for c in rr.resolve(existing, [o, pib], {}) if c.rid == "rail:ir-alpha-betapur-new-line")
    row = rr.build_row(c, rr.facts_for(c), date(2026, 12, 5))
    # the report's current date (Oct-2026) is newer than PIB's 2024 promise: it is the target every project is measured
    # against (the promise stays an event beside it); the report's lower cost is not taken
    assert row["target_completion"] == "2028-03" and row["target_fact"]["source"] == "mospi_flash"
    assert row["latest_cost_inr"] == int(1000.0 * 1e7)
    o["facts"] = [f for f in o["facts"] if f["field"] != "reported_cost_cr"]
    rr._fact(o, "reported_cost_cr", 1200.0, confidence=0.85)
    row = rr.build_row(c, rr.facts_for(c), date(2026, 12, 5))
    assert row["latest_cost_inr"] == int(1200.0 * 1e7)  # a higher revised figure is the latest cost


def test_metro_report_dates_fill_a_gap_and_hidden_lines_stay_hidden():
    cat = mc.cached()
    rep_f = {"id": "m1", "subject": "project:bmrcl-phase-2", "field": "target_date", "source": "mospi",
             "tier": "official", "verified": True, "value": {"date": "2026-09", "basis": "stated"},
             "published_at": "2026-10", "as_of": "2026-10"}
    pib_f = {"id": "p1", "subject": "project:bmrcl-phase-2", "field": "target_date", "source": "pib",
             "tier": "official", "verified": True, "value": {"date": "2025-03", "basis": "stated"},
             "published_at": "2023-01-01", "as_of": "2023-01-01"}
    ctx = mr._project_ctx(cat, "bmrcl-phase-2", [rep_f, pib_f])
    assert [t["date"] for t in ctx["targets"]] == ["2025-03"] and not ctx["targets_from_report"]
    ctx = mr._project_ctx(cat, "bmrcl-phase-2", [rep_f])
    assert [t["date"] for t in ctx["targets"]] == ["2026-09"] and ctx["targets_from_report"]
    hidden = next(l for l in cat.lines.values() if l.only_if_sanctioned and l.projects)
    sanc = {"id": "s1", "subject": f"project:{hidden.projects[0]}", "field": "sanctioned", "source": "mospi",
            "tier": "official", "verified": True, "value": {"date": "2019-01"}, "published_at": "2026-10",
            "as_of": "2019-01"}
    assert mr.resolve_line(cat, hidden, {sanc["subject"]: [sanc]}, {}, {}, date(2026, 12, 5)) is None
    assert mr.resolve_line(cat, hidden, {sanc["subject"]: [{**sanc, "source": "pib", "id": "s2"}]}, {}, {},
                           date(2026, 12, 5)) is not None


def test_rail_report_approval_adds_no_event_beside_an_official_one(engine):
    doc = {"id": "d", "url": URL, "title": "Flash", "published_at": "2026-11-25"}
    o = rr._obs("mospi_flash", doc, name="Alpha-Betapur", quote="q")
    rr._fact(o, "sanction_date", "2019-08", as_of="2019-08", confidence=0.85)
    pib = rr._obs("rail_pib", {**doc, "id": "p", "published_at": "2019-07-17"}, name="Alpha – Betapur", quote="q")
    rr._fact(pib, "sanction_date", "2019-07-17", confidence=0.9)
    facts = [{**f, "source": ob["source"], "doc_id": ob["doc_id"], "url": ob["url"], "quote_verified": True}
             for ob in (o, pib) for f in ob["facts"]]
    with engine.begin() as conn:
        rr._source_events(conn, "rail:ir-a-b", {"status_key": "sanctioned", "flagship": None}, facts)
        dates = sorted(e.event_date for e in conn.execute(select(db.events).where(
            db.events.c.event_type == "rail_sanctioned")))
    assert dates == ["2019-07-17"]
    with engine.begin() as conn:  # alone, the report's month is the approval
        rr._source_events(conn, "rail:ir-c-d", {"status_key": "sanctioned", "flagship": None}, facts[:1])
        assert conn.execute(select(db.events.c.event_date).where(db.events.c.item_id == "rail:ir-c-d",
                                                                db.events.c.event_type == "rail_sanctioned")).scalar() \
            == "2019-08"


# rows of the October 2026 edition as printed (rail.md, reality check 05-Dec-2026): approval, (start), DoC (revised DoC)
HATHUA_BHATNI = {"approval": "2006-04", "start": "2022-01", "doc_original": "2025-03", "doc_revised": "2015-03"}
MUNIRABAD = {"approval": "2013-11", "start": "2015-03", "doc_original": "2022-12", "doc_revised": "2015-03"}
ROWGHAT_JAGDALPUR = {"approval": "2025-05", "start": "2026-06", "doc_original": "2028-05", "doc_revised": "2025-06"}
AHILYANAGAR_PARLI = {"approval": "1997-02", "start": "2013-04", "doc_original": "2026-12", "doc_revised": "2026-03",
                     "progress_pct": 93.0}
RAJKOT_KANALUS = {"approval": "2021-10", "start": "2019-12", "doc_original": "2026-10", "doc_revised": "2026-06",
                  "progress_pct": 90.0}
CHHOTA_UDEPUR = {"approval": "2007-02", "start": "2008-08", "doc_original": "2025-12", "doc_revised": "2025-12"}
JAYNAGAR = {"approval": "2015-08", "start": "2012-11", "doc_original": "2022-03", "doc_revised": "2026-03"}


def test_report_dates_that_cannot_be_one_are_set_aside():
    # a revised date before the start of work / at the start month / before the original date is the report's error
    assert T.current_doc(HATHUA_BHATNI) == ("2025-03", {"revised": "2015-03", "why": "before_start"})
    assert T.current_doc(MUNIRABAD) == ("2022-12", {"revised": "2015-03", "why": "at_start"})
    assert T.current_doc(ROWGHAT_JAGDALPUR) == ("2028-05", {"revised": "2025-06", "why": "before_start"})
    # a revised date earlier than the original one is possible (re-check of 05-Dec-2026): used
    assert T.current_doc(AHILYANAGAR_PARLI) == ("2026-03", None)
    assert T.current_doc(RAJKOT_KANALUS) == ("2026-06", None)
    # possible dates are kept: equal to the original; a start printed before the approval says nothing of the date
    assert T.current_doc(CHHOTA_UDEPUR) == ("2025-12", None)
    assert T.current_doc(JAYNAGAR) == ("2026-03", None)
    assert T.current_doc({"start": "2020-01", "doc_original": "2019-01"}) == (
        None, {"original": "2019-01", "why": "before_start"})
    assert T.current_doc({"approval": "2020-01", "doc_original": "2024-03"}) == ("2024-03", None)


def _report_obs(rid, row, *, progress=40.0):
    doc = {"id": "d", "url": URL, "title": "Flash", "published_at": "2026-11-25"}
    o = rr._obs("mospi_flash", doc, name="X - Y", quote="q")
    o["rid"], o["as_of"] = rid, "2026-10"
    cur, aside = T.current_doc(row)
    if row.get("doc_original") and not T.doc_problem(row["doc_original"], row):
        rr._fact(o, "target_completion", {"date": row["doc_original"], "basis": "original"}, as_of=row["approval"],
                 confidence=0.85)
    if cur:
        rr._fact(o, "target_completion", {"date": cur, "basis": "report",
                                          **({"of": "original"} if aside and cur == row.get("doc_original") else {})},
                 confidence=0.85)
    if aside:
        rr._fact(o, "report_date_set_aside", {**aside, "start": row.get("start"), "approval": row.get("approval"),
                                              "original": row.get("doc_original")}, confidence=0.85)
    rr._fact(o, "list_status", "taken_up", confidence=0.85)
    rr._fact(o, "progress_pct", progress, confidence=0.85)
    return o


def _row_for(rid, obs):
    existing = [{"id": rid, "agency": "rail", "name": "X – Y New Line", "length_km": 50.0,
                 "attrs": {"kind": "new_line", "aliases": ["X – Y New Line"]}}]
    c = next(c for c in rr.resolve(existing, obs, {}) if c.rid == rid)
    return rr.build_row(c, rr.facts_for(c), date(2026, 12, 5))


def test_no_late_from_an_impossible_report_date():
    """Hathua - Bhatni and Munirabad - Mahabubnagar were 'late 11 yr 8 mo' (4,266 days) against a revised date of
    03/2015 that precedes their own start; Rowghat - Jagdalpur (approved 05/2025, due 05/2028) was 'late 1 yr 5 mo'."""
    rid = "rail:ir-x-y-new-line"
    row = _row_for(rid, [_report_obs(rid, HATHUA_BHATNI, progress=39.0)])
    assert row["target_completion"] == "2025-03" and row["late_by_days"] == 613  # the original date, not 2015-03
    from infra_tracker.sources import rail_plain
    assert str(rail_plain.target_text(row["target_fact"]["value"])) == "by Mar-2025 (MoSPI's original date)"
    row = _row_for(rid, [_report_obs(rid, ROWGHAT_JAGDALPUR, progress=1.0)])
    assert row["target_completion"] == "2028-05" and row["late"] is False
    row = _row_for(rid, [_report_obs(rid, AHILYANAGAR_PARLI, progress=93.0)])
    assert row["target_completion"] == "2026-03" and row["late_by_days"] == 248  # its revised date, earlier: possible
    # never a target below the start, whatever else is there
    for r in (HATHUA_BHATNI, MUNIRABAD, ROWGHAT_JAGDALPUR):
        assert _row_for(rid, [_report_obs(rid, r)])["target_completion"] != r["doc_revised"]


def test_late_is_measured_against_the_current_official_target():
    """One basis for every project: the report's current date where it is a possible one beats a 2018 Cabinet promise
    (Jeypore - Malkangiri: PIB Mar-2022, report Jul-2033); with no report row, the promise is the target."""
    rid = "rail:ir-x-y-new-line"
    pib = rr._obs("rail_pib", {"id": "p", "url": "https://pib.gov.in/x", "title": "Cabinet", "published_at": "2018-02-20"},
                  name="X – Y New Line", quote="q")
    rr._fact(pib, "target_completion", {"date": "2022-03", "basis": "fy_end", "fy": "2021-22"}, confidence=0.9)
    pib["rid"] = rid
    rep = _report_obs(rid, {"approval": "2018-02", "start": "2018-06", "doc_original": "2033-07", "doc_revised": None})
    row = _row_for(rid, [pib, rep])
    assert (row["target_completion"], row["late"], row["target_fact"]["source"]) == ("2033-07", False, "mospi_flash")
    taken = rr._obs("rail_sansad", {"id": "s", "url": "https://sansad.in/x", "title": "LS", "published_at": "2026-08-05"},
                    name="X – Y New Line", quote="q")
    rr._fact(taken, "list_status", "taken_up", confidence=0.9)
    taken["rid"] = rid
    row = _row_for(rid, [pib, taken])
    assert (row["target_completion"], row["late"], row["target_fact"]["source"]) == ("2022-03", True, "rail_pib")
    # the report's original date alone (a completed row gives no current date) does not beat a promise
    orig_only = _report_obs(rid, {"approval": "2018-02", "start": "2018-06", "doc_original": "2033-07"})
    orig_only["facts"] = [f for f in orig_only["facts"] if (f["value"] if isinstance(f["value"], dict) else {}).get("basis") != "report"]
    row = _row_for(rid, [pib, taken, orig_only])
    assert row["target_fact"]["source"] == "rail_pib"


def test_set_aside_date_is_a_data_quality_note():
    from infra_tracker.sources import rail_export as rx
    facts = [{"field": "report_date_set_aside", "source": "mospi_flash", "source_kind": "official",
              "quote_verified": True, "value": {"revised": "2015-03", "why": "before_start", "start": "2022-01",
                                                "approval": "2006-04", "original": "2025-03"}}]
    flags = rx.dq_flags({"status_key": "under_construction"}, facts, date(2026, 12, 5))
    assert [f["flag"] for f in flags] == ["report_date_set_aside"]
    assert "Mar-2015" in flags[0]["text"] and "Jan-2022" in flags[0]["text"] and "not used" in flags[0]["text"]


def test_target_event_wording_follows_the_code(engine):
    """An earlier run wrote 'by Mar-2025 (the date set at approval)'; the next snapshot rewrites the event's title."""
    from infra_tracker.sources.base import emit_event, event_id
    doc = {"id": "d", "url": URL, "title": "Flash", "published_at": "2026-11-25"}
    o = rr._obs("mospi_flash", doc, name="Alpha-Betapur", quote="q")
    rr._fact(o, "target_completion", {"date": "2025-03", "basis": "original"}, as_of="2006-04", confidence=0.85)
    facts = [{**f, "source": o["source"], "doc_id": o["doc_id"], "url": o["url"], "quote_verified": True} for f in o["facts"]]
    with engine.begin() as conn:
        emit_event(conn, None, item_type="registry", item_id="rail:ir-a-b", event_type="rail_target",
                   key="target|2025-03|d", stage="completion", event_date="2025-03", date_kind="planned",
                   title="by Mar-2025 (the date set at approval)", source="mospi_flash", source_url=URL)
        rr._source_events(conn, "rail:ir-a-b", {"status_key": "under_construction", "flagship": None}, facts)
        t = conn.execute(select(db.events.c.title).where(
            db.events.c.id == event_id("registry", "rail:ir-a-b", "rail_target", "target|2025-03|d"))).scalar()
    assert t == "by Mar-2025 (MoSPI's original date)"


def test_target_event_of_a_row_no_longer_linked_goes(engine):
    from infra_tracker.sources.base import emit_event, event_id
    with engine.begin() as conn:
        emit_event(conn, None, item_type="registry", item_id="rail:ir-m-t", event_type="rail_target",
                   key="target|2024-05|old", stage="completion", event_date="2024-05", date_kind="planned",
                   title="by May-2024 (MoSPI's original date)", source="mospi_flash", source_url=URL)
        rr._source_events(conn, "rail:ir-m-t", {"status_key": "commissioned", "flagship": None}, [])
        assert conn.execute(select(db.events.c.id).where(
            db.events.c.id == event_id("registry", "rail:ir-m-t", "rail_target", "target|2024-05|old"))).first() is None
