"""Enrichment: event rules, document -> project / corridor linking, corrections, reconciliation, story, LLM fail-fast,
and the Dholera case end to end (fixtures: real registry rows, tender titles and the Swarajya sentence)."""

import json
from datetime import date
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from infra_tracker import corridors as C
from infra_tracker import db, enrich_export as EX, enrich_extract as X, enrich_match as M, plain, registry
from infra_tracker import enrich_store as es
from infra_tracker.sources.base import CrawlContext
from infra_tracker.sources.docs import store_document

from test_corridors import FIX, TODAY, load_fixture


def _setup(engine):
    load_fixture(engine)
    C.rebuild(engine, log=lambda *_: None)
    with engine.connect() as conn:
        return M.build(conn)


def _store(engine, source, key, title, body, published, kind="press_release", meta=None):
    ctx = CrawlContext(run_id="t", engine=engine, projects=[])
    did, _ = store_document(ctx, source=source, kind=kind, key=key, url=f"https://example.org/{key}", title=title,
                            published_at=published, body=body, meta=meta or {})
    return did


# ---------------------------------------------------------------------------
# event rules
# ---------------------------------------------------------------------------

def test_event_rules_dates_and_kinds():
    ev = X.events_in("Prime Minister Narendra Modi on Tuesday (31 March) inaugurated the Ahmedabad–Dholera Expressway",
                     source="news", doc_date="2026-03-31")
    assert [(e["event_type"], e["date"], e["date_kind"], e["date_basis"]) for e in ev] == \
        [("inauguration", "2026-03-31", "actual", "stated")]  # "(31 March)" takes the document's year
    ev = X.events_in("The expressway was opened to traffic on a testing basis on 27 February 2026.", source="pib",
                     doc_date="2026-02-27")
    assert ev[0]["event_type"] == "opened_trial" and ev[0]["date"] == "2026-02-27" and ev[0]["date_basis"] == "stated"
    ev = X.events_in("At present, the expressway has been opened to the public for testing purposes.", source="pib",
                     doc_date="2026-02-27")
    assert [(e["event_type"], e["date"], e["date_kind"]) for e in ev] == [("opened_trial", "2026-02-27", "actual")]
    ev = X.events_in("and the dedication of the complete Ahmedabad-Dholera Expressway corridor.", source="pib",
                     doc_date="2026-03-31")
    assert [(e["event_type"], e["date"], e["date_kind"]) for e in ev] == [("inauguration", "2026-03-31", "actual")]
    ev = X.events_in("PM Narendra Modi to inaugurate Ahmedabad-Dholera Expressway on March 31", source="news",
                     doc_date="2026-03-30")
    assert [(e["event_type"], e["date"], e["date_kind"]) for e in ev] == [("inauguration", "2026-03-31", "planned")]
    ev = X.events_in("The remaining stretch will be opened to traffic by March 2027.", source="news", doc_date="2026-11-01")
    assert [(e["event_type"], e["date"], e["date_kind"]) for e in ev] == [("opened", "2027-03", "planned")]
    assert X.events_in("The project is yet to be awarded.", source="sansad", doc_date="2026-08-01") == []
    assert X.events_in("| 4 | Kota - Chittorgarh | Crack at the bottom of the deck slab | Completed |", source="sansad",
                       doc_date="2026-03-12") == []  # defects tables are not milestones
    ev = X.events_in("| 25 | Bangarpet–Bethamangala (Pkg-III) | 17.01.2024 / 30.06.2024 | Completion Certificate (CC) "
                     "-31.05.2024 | CC issued |", source="sansad", doc_date="2026-07-30")
    assert (ev[0]["event_type"], ev[0]["date"]) == ("completion", "2024-05-31")  # the date right after the cue
    ev = X.events_in("The contract of the concessionaire was terminated on 12.03.2025 and NHAI has invited bids to "
                     "execute the balance work.", source="sansad", doc_date="2025-08-01")
    assert {e["event_type"] for e in ev} == {"termination", "retender"}


def test_status_reports_use_the_document_date():
    ev = X.events_in("| 9 | Kishangarh-Gulabpura | Work in Progress & targeted for completion by 09.01.2027 |",
                     source="sansad", doc_date="2026-07-23")
    uc = [e for e in ev if e["event_type"] == "status_under_construction"][0]
    assert (uc["date"], uc["date_kind"]) == ("2026-07-23", "reported")


# ---------------------------------------------------------------------------
# document -> entity
# ---------------------------------------------------------------------------

def test_matching_resolves_corridor_package_and_section(engine):
    g = _setup(engine)

    def res(t):
        return [(r.entity, r.scope) for r in M.resolve(g, g.find(t), t, M.states_in(t))]
    assert res("PM inaugurated the 109-km Ahmedabad-Dholera Expressway on 31 March 2026.") == \
        [("corridor-ahmedabad-dholera", "whole")]
    assert res("Package VIII of the Vadodara Mumbai Expressway (Jujuwa to Gandeva) was terminated.") == \
        [("nhai-n-01001-11007-gj", "whole")]
    assert res("Work on the Karvad-Jujuwa section of NE-4 is in progress.") == [("nhai-n-01001-11008-gj", "whole")]
    assert res("The NE-4 is complete in Rajasthan.") == [("corridor-delhi-mumbai-expressway", "whole")]
    r = M.resolve(g, g.find(t := "The Delhi-Dausa-Lalsot section of the Delhi-Mumbai Expressway was inaugurated."), t)
    assert [(x.entity, x.scope, x.section) for x in r] == [("corridor-delhi-mumbai-expressway", "section",
                                                           "Delhi-Dausa-Lalsot")]
    assert res("Ahmedabad to Vadodara by train") == []


def test_extract_dholera_news_and_parliament_rows(engine):
    _setup(engine)
    n = FIX["news_swarajya"]
    _store(engine, "news", n["url"], n["title"], n["body"], n["published_at"], kind="news",
           meta={"publisher": "Swarajya"})
    _store(engine, "sansad", "LS18-U1-12.03.2026", "Lok Sabha 18 Unstarred Q.1: Expressways",
           "| 1 | Ahmedabad - Dholera EXP | 109 | Completed | Gujarat |", "2026-03-12", kind="parliament_question",
           meta={"house": "Lok Sabha"})
    st = X.extract(engine, log=lambda *_: None)
    assert st["docs_linked"] == 2
    with engine.connect() as conn:
        evs = [dict(r) for r in conn.execute(select(es.enrich_events)).mappings()]
        links = [dict(r) for r in conn.execute(select(es.enrich_doc_links)).mappings()]
        costs = [dict(r) for r in conn.execute(select(es.enrich_costs)).mappings()]
    got = {(e["entity_id"], e["event_type"], e["event_date"], e["date_kind"], e["source"]) for e in evs}
    assert ("corridor-ahmedabad-dholera", "inauguration", "2026-03-31", "actual", "news") in got
    assert ("corridor-ahmedabad-dholera", "completion", "2026-03-12", "reported", "sansad") in got
    assert all(e["quote_verified"] for e in evs)
    assert {l["entity_id"] for l in links} == {"corridor-ahmedabad-dholera"}
    c = [c for c in costs if c["entity_id"] == "corridor-ahmedabad-dholera"]
    assert c and c[0]["amount_inr"] == 51_000_000_000 and c[0]["basis"] == "unknown"  # "more than Rs 5,100 crore"
    # the urban-development figure in the next sentence is not the expressway's
    assert not any(x["amount_inr"] == 53_000_000_000 for x in costs)


# ---------------------------------------------------------------------------
# corrections
# ---------------------------------------------------------------------------

def test_corrections_file_is_valid_and_has_the_dholera_inauguration():
    cs = X.load_corrections()
    assert cs and all(X.validate_correction(c) == [] for c in cs)
    d = next(c for c in cs if c["entity"] == "corridor-ahmedabad-dholera")
    assert (d["event_type"], d["date"]) == ("inauguration", "2026-03-31")
    assert any("swarajyamag.com" in s["url"] for s in d["sources"])
    assert any("newindiasamachar.pib.gov.in" in s["url"] for s in d["sources"])


def test_correction_validation_errors():
    errs = X.validate_correction({"id": "x", "entity": "corridor-x", "claim": "c", "event_type": "opened_maybe",
                                  "date": "31-03-2026", "sources": [{"publisher": "no url"}]})
    assert any("event_type" in e for e in errs) and any("date" in e for e in errs) and any("source" in e for e in errs)
    assert X.validate_correction({"id": "x"})  # missing everything


def test_apply_corrections_marks_curated_and_rejects_unknown_entities(engine):
    es.ensure_tables(engine)
    good = X.load_corrections()
    bad = {**good[0], "id": "bad", "entity": "corridor-does-not-exist"}
    res = X.apply_corrections(engine, good + [bad], known={c["entity"] for c in good}, log=lambda *_: None)
    assert res["applied"] == len(good) and res["rejected"][0]["id"] == "bad"
    with engine.connect() as conn:
        ev = conn.execute(select(es.enrich_events)).mappings().first()
        cost = conn.execute(select(es.enrich_costs)).mappings().first()
    assert ev["curated"] and ev["extractor"] == "curated" and ev["event_date"] == "2026-03-31"
    assert cost["amount_inr"] == 51_000_000_000 and cost["basis"] == "unknown"


# ---------------------------------------------------------------------------
# reconciliation, costs, story
# ---------------------------------------------------------------------------

def _ev(etype, d, kind="actual", src="pib", scope="whole"):
    return {"id": f"{etype}{d}", "type": etype, "date": d, "date_kind": kind, "scope": scope, "title": plain.t(f"enrich.ev.{etype}"),
            "sources": [{"source": src, "label": EX.source_label(src), "url": "https://x"},
                        {"source": "news", "label": "news", "url": "https://y"}]}


def test_reconciliation_never_overrides_and_says_both():
    r = {"scheduled_completion_date": "2025-06-30"}
    card = plain.card({"status_raw": "Under Construction (AD issued)", "status_key": "under_construction",
                       "scheduled_completion_date": "2025-06-30", "agency": "NHAI"}, TODAY)
    out = EX.reconcile_project(r, card, [_ev("opened", "2026-03-31")], "2026-11-09", TODAY)
    assert out[0]["severity"] == "conflict" and out[0]["registry"]["status"] == "under_construction"
    assert out[0]["text"]["text"] == "Opened 31-Mar-2026 (PIB and news). NHAI lists “Being built” as of 09-Nov-2026."
    # NHAI says complete; the opening was reported later than the scheduled date: information, not a conflict
    card2 = plain.card({"status_raw": "CC Issued & O&M by Construction Agency", "status_key": "completed",
                        "agency": "NHAI"}, TODAY)
    out2 = EX.reconcile_project(r, card2, [_ev("inauguration", "2026-03-31")], "2026-11-09", TODAY)
    assert [x["kind"] for x in out2] == ["done_opened_later"] and out2[0]["severity"] == "info"
    # a section's opening is not the whole project's
    assert EX.reconcile_project(r, card, [_ev("opened", "2026-03-31", scope="section")], "2026-11-09", TODAY) == []


def test_cost_summary_compares_like_for_like_only():
    reg = EX.registry_cost(49_291_400_000, snapshot="2026-11-09", label="sum of 4 packages", count=4, of=4)
    fig = EX.cost_rows([{"id": "a", "cost_kind": "unspecified", "basis": "unknown", "amount_inr": 51_000_000_000,
                         "as_of_date": "2026-03-31", "source": "news", "source_url": "u", "evidence": "e",
                         "scope_note": None, "extractor": "rule", "confidence": 0.45, "data": "{}"}])
    s = EX.summarise_costs(reg, fig)
    assert s["comparisons"][0]["comparable"] is False and "not an overrun" in s["note"]
    fig2 = EX.cost_rows([{**{"id": "b", "cost_kind": "revised", "basis": "total_project_cost", "amount_inr": 58_000_000_000,
                            "as_of_date": "2026-04-01", "source": "news", "source_url": "u", "evidence": "e",
                            "scope_note": None, "extractor": "rule", "confidence": 0.45, "data": "{}"}}])
    s2 = EX.summarise_costs(reg, fig2)  # a sum of package costs vs a whole-road figure: scopes may differ
    assert s2["comparisons"][0]["comparable"] is False and "whole road and may include land" in s2["comparisons"][0]["note"]
    one = EX.registry_cost(49_291_400_000, snapshot="2026-11-09", label="one package")
    s3 = EX.summarise_costs(one, fig2)
    assert s3["comparisons"][0]["comparable"] is True and s3["comparisons"][0]["delta_cr"] == pytest.approx(870.86)


def test_group_events_merges_sources_and_keeps_curated_first():
    rows = [{"id": "1", "entity_id": "e", "event_type": "inauguration", "stage": "completion", "event_date": "2026-03-31",
             "date_kind": "actual", "date_basis": "document_date", "scope": "whole", "section": None, "title": "Inaugurated",
             "quote": "q1", "quote_verified": True, "source": "news", "source_url": "https://n", "publisher": "Swarajya",
             "confidence": 0.55, "extractor": "rule", "data": "{}"},
            {"id": "2", "entity_id": "e", "event_type": "inauguration", "stage": "completion", "event_date": "2026-03-31",
             "date_kind": "actual", "date_basis": "curated", "scope": "whole", "section": None, "title": "Inaugurated",
             "quote": "q2", "quote_verified": None, "source": "curated", "source_url": "https://c", "publisher": None,
             "confidence": 0.95, "extractor": "curated",
             "data": json.dumps({"sources": [{"url": "https://c", "publisher": "New India Samachar (PIB)"}]})}]
    g = EX.group_events(rows)
    assert len(g) == 1 and g[0]["curated"] and g[0]["source"] == "curated"
    assert [s["label"] for s in g[0]["sources"]] == ["New India Samachar (PIB)", "Swarajya"]


# ---------------------------------------------------------------------------
# Dholera end to end: the corridor card as the site will show it
# ---------------------------------------------------------------------------

def test_dholera_corridor_card(engine, tmp_path, monkeypatch):
    from infra_tracker import citizen_export as ce, tender_link
    _setup(engine)
    tender_link.link_tenders(engine, "corridors", C.tender_targets(engine))
    C.link_packages(engine, log=lambda *_: None)
    n = FIX["news_swarajya"]
    _store(engine, "news", n["url"], n["title"], n["body"], n["published_at"], kind="news", meta={"publisher": "Swarajya"})
    X.apply_corrections(engine, log=lambda *_: None)
    X.extract(engine, log=lambda *_: None)
    dbfile = tmp_path / "test.db"
    result = {"files": {"index.json": {"files": {"geo": {}}, "freshness": {"nhai_datalake": {"last_snapshot_date": "2026-11-09"}}},
                        "projects.min.json": {"rows": []}}}
    with engine.connect() as conn:
        rows = [r for r in registry.load_rows(conn) if r["agency"] == "NHAI"]
    for r in rows:
        result["files"]["projects.min.json"]["rows"].append({"id": r["public_id"]})
        result["files"][f"projects/{r['public_id']}.json"] = {"events": []}
    monkeypatch.setattr("infra_tracker.tender_export.build_rows", lambda conn, today: ([], {}))
    EX.augment(result, dbfile, TODAY, ce.CONTRACT_VERSION)
    card = result["files"]["projects/corridor-ahmedabad-dholera.json"]
    assert card["rollup"]["text"] == "All 4 packages done"
    assert [p["package_label"] for p in card["packages"]] == ["Pkg I", "Pkg II", "Pkg III", "Pkg IV"]
    ina = [e for e in card["events"] if e["type"] == "inauguration"][0]
    assert ina["date"] == "2026-03-31" and ina["curated"] and {s["label"] for s in ina["sources"]} >= {"Swarajya"}
    story = {s["key"]: s for s in card["story"]}
    assert list(story) == list(EX.STORY_KEYS)
    late = story["late"]["lines"][0]["text"]
    assert late.startswith("Inaugurated 31-Mar-2026, about 2 years and 2 months after the last package due date "
                           "(19-Jul-2023 to 21-Jan-2024, NHAI)")
    assert "4,929.14" in story["cost"]["lines"][0]["text"]
    assert any("not an overrun" in l["text"] for l in story["cost"]["lines"])
    assert {t["tender_id"] for t in card["tenders"]} == {"2026_NHAI_290099_1", "2026_NHAI_290192_1"}
    assert card["reconciliation"][0]["kind"] == "corridor_done_opened_later"
    pkg = result["files"]["projects/nhai-n-01008-01002-gj.json"]
    assert pkg["corridor"]["id"] == "corridor-ahmedabad-dholera" and pkg["corridor"]["package_label"] == "Pkg I"
    assert any(e.get("inherited_from") == "corridor-ahmedabad-dholera" for e in pkg["events"])
    assert [t["tender_id"] for t in pkg["tenders"]] == ["2026_NHAI_290099_1"]  # the SPRR interchange (start point)
    gaps = [s for s in pkg["story"] if s["gap"]]
    assert all(s["lines"][0]["text"] == "No public record found yet" for s in gaps)
    vme = result["files"]["projects/corridor-vadodara-mumbai-expressway.json"]
    assert len(vme["packages"]) == 18 and vme["parent"]["id"] == "corridor-delhi-mumbai-expressway"
    row = next(r for r in result["files"]["corridors.min.json"]["rows"] if r["id"] == "corridor-vadodara-mumbai-expressway")
    assert "vme" in row["search"] and "vadodara mumbai expressway" in row["search"]
    # where it stands (road milestones, 2.16): a block on every package and corridor, `ms` on their rows
    from infra_tracker import milestones
    assert pkg["milestones"]["mode"] == "road" and milestones.check(pkg["milestones"]) == []
    psteps = {x["key"]: x for x in pkg["milestones"]["steps"]}
    assert psteps["awarded"]["state"] == "done" and psteps["land"]["state"] == "unknown"
    prow = next(r for r in result["files"]["projects.min.json"]["rows"] if r["id"] == pkg["id"]) \
        if "id" in pkg else result["files"]["projects.min.json"]["rows"][0]
    assert prow["ms"]["mode"] == "road" and prow["ms"]["total"] == 11
    csteps = {x["key"]: x for x in card["milestones"]["steps"]}
    assert card["milestones_packages"] == 4 and csteps["awarded"]["figure_text"] == "all 4 packages"
    assert csteps["completion_certificate"]["state"] == "done" and csteps["land"]["state"] == "unknown"
    assert csteps["opened"]["date"] == "2026-03-31"  # the corridor's own inauguration, every package being done
    assert all(x["basis"] != "implied" for x in card["milestones"]["steps"])
    crow = next(r for r in result["files"]["corridors.min.json"]["rows"] if r["id"] == "corridor-ahmedabad-dholera")
    assert crow["ms"] == milestones.summary(card["milestones"])
    assert result["files"]["index.json"]["milestones"]["road"]["corridors"]["projects"] >= 1


# ---------------------------------------------------------------------------
# LLM: fail fast on credit errors; pending counted
# ---------------------------------------------------------------------------

class _CreditClient:
    def __init__(self):
        self.calls = 0
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        import anthropic
        self.calls += 1
        resp = httpx.Response(400, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
        raise anthropic.BadRequestError("Your credit balance is too low to access the Anthropic API.", response=resp,
                                        body=None)


def test_llm_stops_at_the_first_credit_error(engine):
    from infra_tracker import llm as L
    _setup(engine)
    for i in range(3):
        _store(engine, "pib", f"k{i}", f"Ahmedabad-Dholera Expressway update {i}",
               "Work on the Ahmedabad-Dholera Expressway is going on in full swing.", f"2026-0{i + 1}-10")
    X.extract(engine, log=lambda *_: None)
    client = _CreditClient()
    l = L.LLM(client, engine=engine, max_calls=50, log=lambda *_: None)
    out = X.enrich_llm(engine, budget_usd=1.0, llm=l, log=lambda *_: None)
    assert client.calls == 1 and out["stopped_on_error"] == 1 and "credit balance" in out["halt_reason"]
    assert out["llm_pending_docs"] >= 2 and out["cost_usd"] == 0


def test_llm_events_are_quote_and_date_verified(engine):
    from infra_tracker import llm as L
    _setup(engine)
    did = _store(engine, "pib", "k9", "Expressway news", "The Ahmedabad-Dholera Expressway was opened for public use "
                 "on a testing basis on 27 February 2026.", "2026-02-27")
    payload = {"about": ["corridor-ahmedabad-dholera"], "costs": [], "events": [
        {"entity": "corridor-ahmedabad-dholera", "event_type": "opened_trial", "date": "2026-02-27", "date_kind": "actual",
         "section": "", "quote": "opened for public use on a testing basis on 27 February 2026"},
        {"entity": "corridor-ahmedabad-dholera", "event_type": "inauguration", "date": "2026-03-31",
         "date_kind": "actual", "section": "", "quote": "inaugurated on 31 March 2026"},  # not in the text: dropped
        {"entity": "nhai-n-99999", "event_type": "opened", "date": "2026-02-27", "date_kind": "actual", "section": "",
         "quote": "x"}]}  # not a candidate: dropped
    resp = SimpleNamespace(stop_reason="end_turn", stop_details=None, usage=SimpleNamespace(input_tokens=1000, output_tokens=100),
                           content=[SimpleNamespace(type="text", text=json.dumps(payload))])
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: resp),
                             beta=SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: resp)))
    with engine.begin() as conn:  # make the document an LLM candidate (linked, no dated rule event)
        conn.execute(es.enrich_doc_links.insert().values(id=f"corridor-ahmedabad-dholera#{did}",
                     entity_id="corridor-ahmedabad-dholera", entity_kind="corridor", doc_id=did, score=0.85,
                     status="accepted", matched_by="rule"))
        conn.execute(es.enrich_events.delete())
    out = X.enrich_llm(engine, budget_usd=1.0, llm=L.LLM(client, engine=engine, log=lambda *_: None), log=lambda *_: None)
    with engine.connect() as conn:
        evs = [dict(r) for r in conn.execute(select(es.enrich_events).where(es.enrich_events.c.extractor == "llm")).mappings()]
    assert [(e["event_type"], e["event_date"], e["date_basis"], e["quote_verified"]) for e in evs] == \
        [("opened_trial", "2026-02-27", "stated", True)]
    assert out["calls"] == 1 and out["cost_usd"] > 0
    _ = (date, db)


def test_document_subject_carries_unnamed_passages(engine):
    """PIB 27-Feb-2026 (PRID 2233516): the testing-basis opening and the ₹5,800 crore figure are in passages that only
    say "the expressway"; the title names the corridor."""
    _setup(engine)
    _store(engine, "pib", "2233516", "Ahmedabad–Dholera Expressway Is Bringing Cities, Families & Dreams Closer",
           "The Ahmedabad–Dholera Greenfield Expressway (NE-8), stretching 109.019 km, is no longer just a road under the "
           "Bharatmala Pariyojana.\nPassing through Ahmedabad and Bhavnagar districts, the expressway provides seamless "
           "connectivity to the Dholera Special Investment Region (DSIR). Built at a total project cost of ₹5,800 crore, "
           "the expressway represents one of the most significant infrastructure investments in the region.\nAt present, "
           "the expressway has been opened to the public for testing purposes, allowing commuters to experience faster "
           "and smoother travel while final operational readiness is assessed.", "2026-02-27")
    X.extract(engine, log=lambda *_: None)
    with engine.connect() as conn:
        evs = {(e.entity_id, e.event_type, e.event_date, e.date_kind) for e in conn.execute(select(es.enrich_events))}
        costs = [(c.entity_id, c.amount_inr, c.basis) for c in conn.execute(select(es.enrich_costs))]
    assert ("corridor-ahmedabad-dholera", "opened_trial", "2026-02-27", "actual") in evs
    assert ("corridor-ahmedabad-dholera", "opened", "2026-02-27", "actual") not in evs
    assert ("corridor-ahmedabad-dholera", 58_000_000_000, "total_project_cost") in costs


def test_parliament_rule_extraction_rejects_conflicting_road_in_table():
    name = "Maharajganj to Thuthibari"
    entity = M.Entity("tracked", "project", name, {"Uttar Pradesh"}, nh={"730S"})
    entity.patterns = [(M.phrase_re(name), 0.9, "name")]
    entity.need = [{"maharajganj", "thuthibari"}]
    gazetteer = M.Gazetteer([entity])
    doc = {"id": "answer", "title": "Highway works", "source": "sansad", "kind": "parliament_question",
           "published_at": "2026-10-01", "url": "https://example.org/answer", "meta": {},
           "body": f"| Rehabilitation of {name} section of NH-752G | Completed on 01.09.2026 |"}
    assert not X.extract_doc(gazetteer, doc)["events"]
    doc["body"] = doc["body"].replace("752G", "730S")
    assert X.extract_doc(gazetteer, doc)["events"]
