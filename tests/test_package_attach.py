"""Section / package attachment (end places, km ranges, chainage), confidence caps, maintenance tenders, L1 vs award,
feed placeholder dates, curated verdict fields and the promotion of checked AI / corroborated news (2026-11-25).

Fixtures: the real Delhi–Vadodara Pkg 29–31 and Vadodara–Mumbai VIII / IX registry rows (enrich_dholera_vme.json) and
the real news / tender wording these cases came from."""

import json

import pytest
from sqlalchemy import select

from infra_tracker import corridors as C
from infra_tracker import db, enrich_export as EX, enrich_extract as X, plain, tender_class, tender_link
from infra_tracker import enrich_store as es
from infra_tracker.sources.base import CrawlContext
from infra_tracker.sources.docs import store_document

from test_corridors import TODAY, load_fixture

PKG29, PKG30, PKG31 = "nhai-n-01001-05005-gj", "nhai-n-01001-05006-gj", "nhai-n-01001-05007-gj"
VIII, IX = "nhai-n-01001-11007-gj", "nhai-n-01001-11008-gj"
DME, DVE, VME = "corridor-delhi-mumbai-expressway", "corridor-delhi-vadodara-expressway", \
    "corridor-vadodara-mumbai-expressway"
OVERLAY_31 = ("Overlay with SMA from jn. with SH-63 nr vill Pratap Nagar km 824.920 to jn with NE1 nr Dodaka vill of "
              "Vadodara km 844.382 (Des. ch 372.500 to ch 391.962) sectn of DVE NH-148N in Gujarat Pkg31 at Risk and "
              "Cost of Contractor on Single Percent Item Rate")
TIMESNOW = ("The newly opened stretch runs from Bhamaiya village near Godhra in Panchmahal district to Dodka village "
            "near Vadodara.")


def _corridors(engine):
    load_fixture(engine)
    C.rebuild(engine, log=lambda *_: None)
    from infra_tracker import registry
    with engine.connect() as conn:
        cors = C.load(conn)
        rows = {r["id"]: r for r in registry.load_rows(conn, present_only=True)}
    return cors, rows, C.span_indexes(cors, rows)


def _store(engine, source, key, title, body, published, kind="news", meta=None):
    ctx = CrawlContext(run_id="t", engine=engine, projects=[])
    did, _ = store_document(ctx, source=source, kind=kind, key=key, url=f"https://example.org/{key}", title=title,
                            published_at=published, body=body, meta=meta or {})
    return did


def _event(eid, kind, etype, date, doc_id, quote, *, extractor="llm", conf=0.75, section=None, source="news",
           publisher="Times Now", basis="stated", date_kind="actual", url=None):
    return {"id": X._id(eid, etype, date, doc_id, quote), "entity_id": eid, "entity_kind": kind, "event_type": etype,
            "stage": X.STAGE[etype], "event_date": date, "date_kind": date_kind, "date_basis": basis,
            "scope": "section" if section else "whole", "section": section, "title": X.event_title(etype, date_kind),
            "quote": quote, "quote_verified": True, "date_verified": basis == "stated", "source": source,
            "source_url": url or f"https://example.org/{doc_id}", "doc_id": doc_id, "publisher": publisher,
            "confidence": conf, "extractor": extractor, "curated": False, "data": "{}",
            "first_seen_at": "t", "updated_at": "t"}


# ---------------------------------------------------------------------------
# A. km ranges, chainage, spelling-tolerant end places -> package(s)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text,ranges", [
    (OVERLAY_31, [(824.92, 844.382)]),  # design chainage left out
    ("Overlay with SMA from Baletia of Panchmahal ch. 803.420 to village Pratap Nagar of Vadodara 824.920 (Design Ch. "
     "351.000 to ch. 372.500)", [(803.42, 824.92)]),
    ("an 8-lane access-controlled expressway from kilometre 128.0 to kilometre 154.6 of the Vadodara-Mumbai",
     [(128.0, 154.6)]),
    ("from 154.6km to 190km of the Vadodara-Mumbai Expressway", [(154.6, 190.0)]),
    ("Delhi-Vadodara Greenfield Alignment (NH-148N) (Pkg-29) (Ch.780+920 to Ch.803+420)", [(780.92, 803.42)]),
    ("the 1,386 km-long expressway will cut travel time to just 12 hours", []),
])
def test_km_ranges(text, ranges):
    assert C.km_ranges(text) == ranges


def test_place_spelling_variants():
    assert C.same_place("Dodka", "Dodaka") and C.same_place("Baletiya", "Baletia")
    assert C.same_place("Pratap nagar", "Pratap Nagar") and C.same_place("Karvad", "Karwad")
    assert not C.same_place("Dodka", "Dodla")  # consonants must agree


def test_endpoint_span_attaches_to_every_package_between(engine):
    cors, _, idx = _corridors(engine)
    hits = C.span_match(DME, TIMESNOW, cors, idx)  # the parent corridor: the end places pick its Delhi–Vadodara section
    assert [h["public_id"] for h in hits] == [PKG29, PKG30, PKG31] and {h["how"] for h in hits} == {"places"}
    hits = C.span_match(DVE, "the stretch between Baletia and Dodaka", cors, idx)  # spelling variants
    assert [h["public_id"] for h in hits] == [PKG30, PKG31]


def test_km_range_matches_the_covering_package(engine):
    cors, _, idx = _corridors(engine)
    assert [h["public_id"] for h in C.span_match(VME, "Km 128.0 to Km 154.6 (Karvad to ...)", cors, idx)] == [IX]
    assert [(h["public_id"], h["how"]) for h in C.span_match(VME, "from km 154.6 to km 190.0", cors, idx)] == \
        [(VIII, "km")]
    assert [h["public_id"] for h in C.span_match(VME, "from Km 128 to Km 190", cors, idx)] == [IX, VIII]  # spans both
    # the parent's two chainages: km alone fits a Delhi–Vadodara package too, so it is ambiguous
    assert C.span_match(DME, "from Km 128.0 to Km 154.6", cors, idx) == []
    assert [h["public_id"] for h in C.span_match(DME, "Karvad to Jujuwa, km 128.0 to km 154.6", cors, idx)] == [IX]


def test_chainage_links_the_overlay_tender_to_pkg31(engine):
    load_fixture(engine)
    tv = tender_link.TenderView("t1", "cppp", "National Highways Authority of India", "", OVERLAY_31, OVERLAY_31,
                                "Gujarat", None, "road", "om")
    res = tender_link.link_registry(engine, [tv])
    with engine.connect() as conn:
        links = {l.project_id: l for l in conn.execute(select(db.tender_project_links))}
    assert res["accepted"] == 1 and links[PKG31].status == "accepted"
    assert any("chainage overlap" in r for r in json.loads(links[PKG31].reasons))
    assert PKG30 not in links or links[PKG30].status == "review"
    # "jn with NE1": the Ahmedabad–Vadodara Expressway is where the work ends, not the road worked on
    C.rebuild(engine, log=lambda *_: None)
    t = tender_link.Target(project_id="corridor-x", terms=[r"\bNE[\s-]*0?1\b(?!\d)"], not_after=C.NOT_AT_JUNCTION)
    assert tender_link.score_target(t, tv) == (0.0, [])


# ---------------------------------------------------------------------------
# B. confidence by match type
# ---------------------------------------------------------------------------

def test_attach_packages_confidence_by_match_type(engine):
    _corridors(engine)
    tn = _store(engine, "news", "timesnow", "Delhi-Mumbai Expressway Update: New Gujarat Stretch Opens",
                "The Delhi–Mumbai Expressway section has been opened to traffic from April 13, 2026. " + TIMESNOW,
                "2026-04-19T00:23")
    cm = _store(engine, "news", "capmkt", "Ashoka Buildcon gains after bagging Rs 866-cr NHAI project",
                "The project involves the balance work for the construction of an eight-lane access-controlled "
                "expressway from Km 128.0 to Km 154.6 of the Vadodara-Mumbai Expressway (Karvad to ...", "2026-11-11T01:35")
    rows = [_event(DME, "corridor", "opened_trial", "2026-04-13", tn, "this section has been opened to traffic from "
                   "April 13, 2026", section="Bhamaiya (Godhra) to Dodka (Vadodara)"),
            _event(VME, "corridor", "award", "2026-11-11", cm, "Ashoka Buildcon gains after bagging Rs 866-cr NHAI "
                   "project", section="Km 128.0 to Km 154.6 (Karvad to ...)", basis="document_date",
                   date_kind="reported", publisher="Capital Market on MSN")]
    with engine.begin() as conn:
        for r in rows:
            conn.execute(es.enrich_events.insert().values(**r))
    out = X.attach_packages(engine, log=lambda *_: None)
    assert out["attached_events"] == 4
    with engine.connect() as conn:
        att = {r["entity_id"]: dict(r) for r in conn.execute(select(es.enrich_events).where(
            es.enrich_events.c.id.like(X.ATTACH_PREFIX + "%"))).mappings()}
    assert set(att) == {PKG29, PKG30, PKG31, IX}
    for p in (PKG29, PKG30, PKG31):  # end places alone: below the story threshold
        assert att[p]["confidence"] == 0.7 < 0.8 and json.loads(att[p]["data"])["attach"]["how"] == "places"
        assert att[p]["event_type"] == "opened_trial" and att[p]["scope"] == "whole"
    assert att[IX]["confidence"] == 0.75 and json.loads(att[IX]["data"])["attach"]["how"] == "km"  # its own
    assert X.attach_packages(engine, log=lambda *_: None)["attached_events"] == 4  # idempotent


def test_tender_event_confidence_and_maintenance_never_retender(engine):
    load_fixture(engine)
    with engine.begin() as conn:
        conn.execute(db.tenders.insert().values(tender_id="ov31", source="cppp", org="National Highways Authority of "
                                                "India", title=OVERLAY_31, published_at="2026-08-31T18:45"))
        for tid, pid, linker, reasons in [
                ("ov31", PKG31, "nhai_registry", ["NH-148N", "chainage overlap 100%"]),
                ("2026_NHAI_294070_1", VIII, "corridor_packages", ["corridor x", "package Pkg VIII"]),
                ("2026_NHAI_294070_1", IX, "nhai_registry", ["NH-NE4", "places: Jujuwa, Gandeva"])]:
            conn.execute(db.tender_project_links.insert().values(
                id=f"{linker}#{pid}#{tid}", linker=linker, tender_id=tid, project_id=pid, score=0.8,
                reasons=json.dumps(reasons), status="accepted", updated_at="t"))
        # the works tender for the balance work (the fixture's 2026_NHAI_294070_1 is the Authority Engineer's
        # consultancy tender for it: "CS for AE for Balance work ... Pkg VIII 2nd Call", never a re-tender of the works)
        conn.execute(db.tenders.insert().values(
            tender_id="vme8works", source="cppp", org="National Highways Authority of India",
            title="Balance work for Construction of 8-lane access controlled Expressway from Km 154.6 to Km 190.0 of "
                  "Vadodara Mumbai Expressway (Jujuwa to Gandeva Section) in Gujarat on EPC Mode (Pkg VIII)",
            published_at="2026-09-14T10:00"))
        for tid, pid, linker, reasons in [
                ("vme8works", VIII, "corridor_packages", ["corridor x", "package Pkg VIII"]),
                ("vme8works", IX, "nhai_registry", ["NH-NE4", "places: Jujuwa, Gandeva"])]:
            conn.execute(db.tender_project_links.insert().values(
                id=f"{linker}#{pid}#{tid}", linker=linker, tender_id=tid, project_id=pid, score=0.8,
                reasons=json.dumps(reasons), status="accepted", updated_at="t"))
    res = X.tender_events(engine, log=lambda *_: None)
    with engine.connect() as conn:
        evs = {r.entity_id: r for r in conn.execute(select(es.enrich_events))}
    # "Overlay ... at Risk and Cost": maintenance; the AE consultancy tender (two links): not a re-tender (09-Dec-2026)
    assert res["skipped"] == {"maintenance": 1, "consultancy": 2} and PKG31 not in evs
    assert json.loads(evs[VIII].data)["tender_id"] == "vme8works"
    assert evs[VIII].confidence == 0.8  # the package by number: a tender-portal record
    assert evs[IX].confidence == 0.7  # end places only: below the story threshold


# ---------------------------------------------------------------------------
# C. maintenance tenders
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("title", [OVERLAY_31, "Periodic Renewal of NH-48 from km 10 to km 20",
                                   "Rectification and Overlay works on damaged stretches of Ankleshwar to Manubar",
                                   "O&M of Ahmedabad Vadodara Expressway", "Repair of potholes on NH-66"])
def test_overlay_and_repair_tenders_are_maintenance(title):
    assert tender_class.is_maintenance(title) and tender_class.simple_kind(title) == "om"


def test_construction_with_an_overlay_clause_stays_works():
    t = "Balance work for Construction of 8L Access Controlled Expressway (Pkg VIII) incl. overlay at Risk and Cost"
    assert not tender_class.is_maintenance(t) and tender_class.simple_kind(t) == "works"


# ---------------------------------------------------------------------------
# D. L1 is not an award
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text,etype", [
    ("Ashoka Buildcon Declared L1 for ₹1,465 Crore NHAI EPC Project for Vadodara-Mumbai Expressway Package VIII", "bid_l1"),
    ("Ashoka Buildcon stock in focus as firm emerges lowest bidder for Rs 1,465-crore NHAI project", "bid_l1"),
    ("Ashoka Buildcon has emerged as the lowest bidder for a project awarded by NHAI", "bid_l1"),
    ("the company said it had been declared the L1 bidder for the project", "bid_l1"),
    ("Ashoka Buildcon Limited has received a Letter of Acceptance from NHAI for the balance work", "award"),
    ("after the company received an LoA worth Rs 865.90 crore from NHAI", "award"),
    ("The work was awarded to the same company in November 2023", "award"),
])
def test_l1_vs_award(text, etype):
    assert [e["event_type"] for e in X.events_in(text, source="news", doc_date="2026-11-17")] == [etype]


def test_award_in_an_l1_story_is_bid_l1():
    doc = ("The National Highways Authority of India (NHAI) has awarded the Mumbai-Vadodara expressway project to "
           "Ashoka Buildcon. The company has emerged as the L1 bidder for this project.")
    assert X.l1_context("award", "NHAI has awarded the Mumbai-Vadodara expressway project to Ashoka Buildcon.",
                        doc) == "bid_l1"
    assert X.l1_context("award", "received a Letter of Acceptance from the NHAI for an Rs 865.90 crore project",
                        doc) == "award"
    assert X.l1_context("award", "NHAI awarded the work", "No L1 here.") == "award"
    # an L1 far away in a long story leaves an older award alone
    story = ("Delhi-Mumbai Expressway: four rounds of bids\nThe work was subsequently awarded to the same company in "
             "November 2023 under the EPC mode. " + "Later rounds dragged on. " * 20 + "Bansal was declared L1.")
    assert X.l1_context("award", "The work was subsequently awarded to the same company in November 2023", story) == \
        "award"


def test_bid_l1_in_corrections_titles_and_reconciliation():
    assert X.validate_correction({"id": "x", "entity": "e", "claim": "c", "event_type": "bid_l1", "date": "2026-11-17",
                                  "sources": [{"url": "https://x"}]}) == []
    assert X.event_title("bid_l1", "actual") == "Lowest bid declared"
    assert "bid_l1" in EX.MILESTONES
    ev = {"id": "l1", "type": "bid_l1", "date": "2026-11-17", "date_kind": "actual", "scope": "whole",
          "title": "Lowest bid declared", "sources": [{"source": "news", "label": "EquityBulls", "url": "u"}]}
    term = plain.card({"status_raw": "Terminated", "status_key": "terminated", "agency": "NHAI"}, TODAY)
    out = EX.reconcile_project({}, term, [ev], "2026-11-09", TODAY)
    assert [(x["kind"], x["severity"]) for x in out] == [("terminated_bid_l1", "info")]
    assert "not yet an award" in out[0]["text"]["text"]
    # never an award: an L1 on a project NHAI lists as awaiting award is no conflict
    nya = plain.card({"status_raw": "Approved, not awarded", "status_key": "approved_not_awarded", "agency": "NHAI"},
                     TODAY)
    assert EX.reconcile_project({}, nya, [ev], "2026-11-09", TODAY) == []
    assert EX.first_opening([ev]) is None


# ---------------------------------------------------------------------------
# E. a news feed's placeholder date dates nothing
# ---------------------------------------------------------------------------

def test_year_start_feed_date_is_not_a_document_date():
    assert X.usable_doc_date("2023-12-31T16:00", "news") is None  # Bing "Sun, 31 Dec 2023 16:00:00 GMT"
    assert X.usable_doc_date("2026-11-17T16:00", "news") == "2026-11-17"
    assert X.usable_doc_date("2023-12-31T16:00", "pib") == "2023-12-31"


def test_revise_drops_llm_event_dated_by_placeholder_and_retypes_l1(engine):
    es.ensure_tables(engine)
    bw = _store(engine, "news", "bw", "Ashoka Buildcon Bags Rs 866 Cr Vadodara-Mumbai Expressway Construction Contract",
                "The NHAI project covers the Karvad-Jujuwa section, with construction scheduled for completion within "
                "18 months under the EPC model ...", "2023-12-31T16:00")
    bt = _store(engine, "news", "biltrax", "Ashoka Buildcon secures Mumbai-Vadodara expressway project",
                "The National Highways Authority of India (NHAI) has awarded the Mumbai-Vadodara expressway project to "
                "Ashoka Buildcon. The company has emerged as the L1 bidder for this project.", "2026-11-17T16:00")
    rows = [_event(IX, "project", "award", "2023-12-31", bw, "Ashoka Buildcon Bags Rs 866 Cr Vadodara-Mumbai "
                   "Expressway Construction Contract", basis="document_date"),
            _event(VIII, "project", "award", "2026-11-17", bt, "The National Highways Authority of India (NHAI) has "
                   "awarded the Mumbai-Vadodara expressway project to Ashoka Buildcon.", basis="document_date",
                   date_kind="reported")]
    with engine.begin() as conn:
        for r in rows:
            conn.execute(es.enrich_events.insert().values(**r))
    assert X.revise_llm_events(engine, log=lambda *_: None) == {"llm_retyped": {"bid_l1": 1},
                                                                 "llm_dropped_placeholder_date": 1}
    assert X.revise_llm_events(engine, log=lambda *_: None)["llm_retyped"] == {}  # idempotent
    with engine.connect() as conn:
        evs = [dict(r) for r in conn.execute(select(es.enrich_events)).mappings()]
    assert [(e["entity_id"], e["event_type"], e["title"]) for e in evs] == \
        [(VIII, "bid_l1", "Lowest bid declared")]


# ---------------------------------------------------------------------------
# F. curated verdict fields
# ---------------------------------------------------------------------------

def test_correction_contractor_and_period_reach_the_card_extra(engine):
    es.ensure_tables(engine)
    base = {"id": "vme-pkg9", "entity": IX, "claim": "NHAI awarded the balance work to Ashoka Buildcon.",
            "event_type": "award", "date": "2026-11-09", "sources": [{"url": "https://x", "publisher": "IndiaInfoline"}]}
    assert X.validate_correction({**base, "contractor": 5})  # wrong types are rejected
    assert X.validate_correction({**base, "period_months": "18"})
    assert X.validate_correction({**base, "contractor": "Ashoka Buildcon", "period_months": 18}) == []
    X.apply_corrections(engine, [{**base, "contractor": "Ashoka Buildcon", "period_months": 18},
                                 {**base, "id": "plain", "date": "2026-11-10"}], known={IX}, log=lambda *_: None)
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(select(es.enrich_events)).mappings()]
    g = {e["date"]: e for e in EX.group_events(rows)}
    assert g["2026-11-09"]["extra"] == {"claim": base["claim"], "contractor": "Ashoka Buildcon", "period_months": 18}
    assert g["2026-11-10"]["extra"] == {"claim": base["claim"]}
    assert EX._card_event(g["2026-11-09"])["extra"]["contractor"] == "Ashoka Buildcon"
    cfg = {c["id"]: c for c in X.load_corrections()}
    assert cfg["vme-pkg9-award-ashoka-2026-11-09"]["contractor"] == "Ashoka Buildcon"
    assert cfg["vme-pkg9-award-ashoka-2026-11-09"]["period_months"] == 18
    assert cfg["vme-pkg9-retender-l1-2026-11-05"]["event_type"] == "bid_l1"
    assert cfg["vme-pkg8-retender-l1-2026-11-17"]["event_type"] == "bid_l1"


# ---------------------------------------------------------------------------
# promotion of checked AI findings / corroborated news (contract 2.9 `promoted`)
# ---------------------------------------------------------------------------

def _row(etype, date, quote, *, pub, url, extractor="llm", source="news", basis="stated", entity=IX, kind="actual",
         attach=None):
    r = _event(entity, "project", etype, date, url, quote, extractor=extractor, source=source, publisher=pub,
               basis=basis, date_kind=kind, url=url)
    if attach:
        r["data"] = json.dumps({"attach": attach})
    return r


def test_promotion_needs_an_event_word_in_the_quote():
    off = dict(pub="PIB (MoRTH)", url="https://pib.gov.in/1", source="pib")
    ok = _row("termination", "2025-03-12", "The contract was terminated on 12.03.2025.", **off)
    wrong = _row("award", "2025-03-12", "The contract was terminated on 12.03.2025.", **off)  # the words say another
    none = _row("completion", "2025-03-12", "Progress was 92% on 12.03.2025.", **off)
    planned = _row("opened", "2027-03-31", "The stretch will be opened to traffic by 31.03.2027.", **off)
    rows = [ok, wrong, none, planned]
    EX.promote(rows)
    assert ok.get("_promoted") == "official" and ok["confidence"] == 0.85
    assert not wrong.get("_promoted") and not none.get("_promoted") and not planned.get("_promoted")
    assert EX.word_types("NHAI has not yet terminated the contract") == set()


def test_headerless_table_rows_do_not_promote():
    off = dict(pub="Lok Sabha answer", url="https://sansad.in/1", source="sansad")
    row = _row("completion", "2026-01-31", "| 1077 | 36 | 31.03.2022 | 92 | 31.01.2026", **off)
    cell = _row("completion", "2024-05-31", "| 25 | Bangarpet–Bethamangala (Pkg-III) | 17.01.2024 | completed on "
                "31.05.2024 | CC issued |", **off)
    EX.promote([row, cell])
    assert not row.get("_promoted") and cell.get("_promoted") == "official"


def test_news_needs_a_second_independent_outlet():
    eb = _row("award", "2026-11-09", "#AshokaBuildcon#INE442H01029#LOA#Vadodara#Mumbai#Expressway#Package9",
              pub="EquityBulls", url="https://equitybulls.com/a", extractor="rule", basis="document_date", kind="reported")
    eb2 = _row("award", "2026-11-10", "Ashoka Buildcon receives a Letter of Acceptance worth Rs 865.90 crore",
               pub="EquityBulls", url="https://equitybulls.com/b", extractor="rule", basis="document_date",
               kind="reported")
    EX.promote([eb, eb2])
    assert not eb.get("_promoted")  # two URLs of one outlet are not independent
    iifl = _row("award", "2026-11-11", "after the company received an LoA worth Rs 865.90 crore from NHAI on "
                "Wednesday, November 11", pub="IndiaInfoline", url="https://indiainfoline.com/x", extractor="rule")
    other = _row("award", "2026-11-11", "received an LoA worth Rs 1,465 crore on November 11", pub="Business Today",
                 url="https://businesstoday.in/y", extractor="rule")
    late = _row("award", "2026-12-01", "awarded on 01.12.2026", pub="DeshGujarat", url="https://deshgujarat.com/z",
                extractor="rule")
    rows = [eb, eb2, iifl, other, late]
    EX.promote(rows)
    assert eb["_promoted"] == "corroborated" and [o["publisher"] for o in eb["_corroborators"]] == \
        ["IndiaInfoline", "Business Today"]  # EquityBulls gives no amount: any amount agrees
    assert [o["publisher"] for o in iifl["_corroborators"]] == ["EquityBulls", "EquityBulls"]  # 865.90 vs 1,465: no
    assert not late.get("_promoted")  # 20 days apart
    g = EX.group_events([eb])[0]
    assert g["promoted"] == "corroborated" and g["confidence"] == 0.85
    assert [s["label"] for s in g["sources"]] == ["EquityBulls", "IndiaInfoline", "Business Today"]


def test_place_name_attachment_is_never_promoted():
    attach = {"from": DVE, "how": "places", "level": "quote", "cap": 0.7}
    a = _row("opened", "2026-04-13", "the stretch was opened to traffic on April 13, 2026", pub="Times Now",
             url="https://timesnownews.com/a", attach=attach, entity=PKG31)
    b = _row("opened", "2026-04-13", "opened to traffic on 13 April 2026", pub="DeshGujarat",
             url="https://deshgujarat.com/b", attach=attach, entity=PKG31)
    EX.promote([a, b])
    assert not a.get("_promoted") and a["confidence"] == 0.75


def test_a_later_report_joins_the_award_it_reports():
    cur = _row("award", "2026-11-09", "LoA", pub=None, url="https://deshgujarat.com/x", extractor="curated",
               source="curated", basis="curated")
    cur["data"] = json.dumps({"claim": "NHAI awarded the balance work to Ashoka Buildcon.",
                              "sources": [{"url": "https://deshgujarat.com/x", "publisher": "DeshGujarat"}]})
    bt = _row("award", "2026-11-17", "Ashoka Buildcon received a Letter of Acceptance from the NHAI for an Rs 865.90 "
              "crore project involving the balance construction work on the Karvad to Jujuwa section",
              pub="Business Today", url="https://businesstoday.in/a", extractor="rule", basis="document_date",
              kind="reported")
    late = _row("award", "2026-12-20", "received a Letter of Acceptance", pub="X", url="https://x.in/b",
                extractor="rule", basis="document_date", kind="reported")
    g = EX.group_events([cur, bt, late])
    assert [(e["date"], e["date_kind"], len(e["sources"])) for e in g] == [("2026-11-09", "actual", 2),
                                                                            ("2026-12-20", "reported", 1)]
