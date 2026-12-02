"""Contract-award sources: NHAI's MIS award lists and contractors' stock-exchange filings.

Fixtures are small excerpts of the real documents (2026-11-25): the MIS page body (three months), text extracted from
NHAI's October 2026 lists (rows renumbered from 1 so each excerpt parses on its own), two Ashoka Buildcon letters
(VME Pkg-IX L1, Pkg-VIII LoA; signatory and phone numbers already redacted), and listing snippets of Ashoka, NCC,
IRCON and RVNL. The registry rows are the Dholera / VME fixture of test_corridors."""

import json

from sqlalchemy import select

from infra_tracker import corridors as C

from infra_tracker import db
from infra_tracker import enrich_store as es
from infra_tracker.sources import award_link as L
from infra_tracker.sources import award_store as S
from infra_tracker.sources import exchange_filings as F
from infra_tracker.sources import nhai_awards as N

from conftest import fixture_text
from test_corridors import load_fixture

PKG8, PKG9 = "nhai-n-01001-11007-gj", "nhai-n-01001-11008-gj"


def _setup(engine):
    load_fixture(engine)
    C.rebuild(engine, log=lambda *_: None)
    S.ensure_tables(engine)


# ---------------------------------------------------------------------------
# NHAI MIS page
# ---------------------------------------------------------------------------

def test_mis_page_links_kinds_and_months():
    links = N.parse_mis(fixture_text("award_nhai_mis_body.html"))
    assert len(links) == 13
    first = links[0]
    assert first["report_month"] == "2026-10" and first["kind"] == "balance_for_award"
    assert first["url"].endswith("/mix_file/Balance_for_award_November-OCT2026.pdf")
    kinds = {(l["report_month"], l["kind"]) for l in links}
    assert ("2026-10", "awarded_not_started") in kinds and ("2026-10", "under_implementation") in kinds
    assert ("2026-09", "awarded_not_started") in kinds
    # "Febuary" of FY 2024-25 is February 2025; "Project Awarded in FY 2024-2025" is the awarded-in-year list
    assert ("2025-02", "awarded_in_fy") in kinds
    assert N.report_month("FY 2026-27", "March") == "2027-03" and N.report_month("FY 2026-27", "April") == "2026-04"
    assert N.latest_month(links) == "2026-10"


def test_plan_latest_month_and_backfill():
    links = N.parse_mis(fixture_text("award_nhai_mis_body.html"))
    p1 = N.plan(links, months=1)
    assert {l["report_month"] for l in p1} == {"2026-10"}
    assert {l["kind"] for l in p1} == {"balance_for_award", "under_implementation", "awarded_not_started"}
    p2 = N.plan(links, months=2)
    sept = [l for l in p2 if l["report_month"] == "2026-09"]
    # earlier months: award lists only, never the big under-implementation list
    assert sept and {l["kind"] for l in sept} == {"balance_for_award", "awarded_not_started"}
    assert all(l["report_month"] >= "2026-09" for l in p2)


# ---------------------------------------------------------------------------
# NHAI list PDFs -> rows
# ---------------------------------------------------------------------------

def test_balance_for_award_rows_vme():
    res = N.parse_list(fixture_text("award_nhai_bfa_vme.txt"), "balance_for_award")
    r8, r9 = res["rows"]
    assert r9["parse_quality"] == "full" and r9["balance_work"] is True
    assert (r9["km_from"], r9["km_to"], r9["package_no"]) == (128.0, 154.6, 9)
    assert r9["nh"] == "NE-04" and r9["length_km"] == 26.6 and r9["mode"] == "EPC" and r9["states"] == ["Gujarat"]
    assert r9["contractor"] == "Intercontinental Consultants and Technocrats Pvt. Ltd"  # the DPR consultant column
    assert (r8["km_from"], r8["km_to"], r8["package_no"]) == (154.6, 190.0, 8)
    head = N.parse_list(fixture_text("award_nhai_bfa_head.txt"), "balance_for_award")
    assert [r["sr_no"] for r in head["rows"]] == [1, 2, 3]
    assert head["rows"][1]["contractor"].startswith("CHAITANYA PROJECTS") and head["rows"][1]["states"] == ["Andhra Pradesh"]


def test_awarded_not_started_rows_across_a_page_break():
    res = N.parse_list(fixture_text("award_nhai_ans_pagebreak.txt"), "awarded_not_started")
    assert res["status_as_on"] == "2026-11-01"
    rows = {r["sr_no"]: r for r in res["rows"]}
    assert set(rows) == {1, 2, 3, 4}
    r1 = rows[1]
    assert (r1["nh"], r1["length_km"], r1["loa_date"], r1["cost_cr"], r1["mode"], r1["lanes"]) == \
        ("16", 3.245, "2025-03-28", 36.44, "EPC", "6L")
    assert r1["contractor"] == "Sudharma InfraTech Pvt . Ltd." and r1["states"] == ["Andhra Pradesh"]
    assert rows[3]["mode"] == "HAM" and rows[3]["cost_cr"] == 814.5 and rows[3]["lanes"] == "2L PS"
    # row 4 comes after the page header block; the header lines are not part of it
    assert "Status as on" not in rows[4]["quote"] and rows[4]["loa_date"] == "2024-03-14"
    # the quote is the row as printed; its lines occur in the stored text in order
    assert N.lines_in_order(rows[4]["quote"], fixture_text("award_nhai_ans_pagebreak.txt"))


def test_under_implementation_rows_and_tail_line_guard():
    res = N.parse_list(fixture_text("award_nhai_ui.txt"), "under_implementation")
    rows = {r["sr_no"]: r for r in res["rows"]}
    assert rows[1]["loa_date"] == "2024-12-27" and rows[1]["appointed_date"] == "2025-03-21"
    assert rows[3]["package_no"] == 9 and rows[3]["contractor"] == "Roadway Solutions India Infra Ltd."
    # a tail line that starts with the next serial number ("2 3.2 ..." as NH 2) is not a new row
    text = "1\nWidening of X to Y section of NH-2\n2 3.2 01-01-2025 10.00 EPC 4L ABC Ltd Bihar\n2\nZ road\n" \
           "16 1.0 02-02-2025 5.00 EPC 2L DEF Ltd Bihar\n"
    rs = N.parse_list(text, "awarded_not_started")["rows"]
    assert [r["sr_no"] for r in rs] == [1, 2] and rs[0]["nh"] == "2" and rs[1]["nh"] == "16"


# ---------------------------------------------------------------------------
# linking
# ---------------------------------------------------------------------------

def test_link_vme_packages_by_km_package_places(engine):
    _setup(engine)
    with engine.connect() as conn:
        idx = L.Index.build(conn, agencies=("NHAI",))
    t = ("Balance work for Construction of 8-lane access controlled Expressway from km 128.000 to km 154.600 of "
         "Vadodara-Mumbai Expressway (Karvad to Jujuwa Section) in Gujarat on EPC mode (Pkg-IX)")
    lk = idx.link(t, nh={"NE4"}, states=["Gujarat"], length_km=26.6)
    assert lk.status == "accepted" and lk.entity_id == PKG9 and lk.confidence == 0.9
    assert any("package 9" in r for r in lk.reasons) and any("km overlap" in r for r in lk.reasons)
    # package number + corridor alone ("Phase-I Package-VIII") is enough
    lk = idx.link("Vadodara Mumbai Expressway Phase-I Package-VIII balance work", states=["Gujarat"])
    assert lk.entity_id == PKG8 and lk.status in ("accepted", "weak")
    # a corridor without a package it can pin -> the corridor, weak
    lk = idx.link("Balance works on the Vadodara-Mumbai Expressway in Gujarat", states=["Gujarat"])
    assert lk.entity_kind == "corridor" and lk.status == "weak" and lk.confidence == 0.6
    # nothing in common -> unlinked with a reason
    lk = idx.link("Construction of FOB at km 12 on NH-999 in Kerala", states=["Kerala"])
    assert lk.status == "unlinked" and lk.entity_id is None and lk.unlinked_reason
    # the text names another package of the corridor: never Pkg-IX, even with its km range and places
    lk = idx.link("Construction of 8-lane access controlled Expressway from km 128.000 to km 154.600 of "
                  "Vadodara-Mumbai Expressway (Karvad to Jujuwa Section) in Gujarat (Package-XVIII)",
                  nh={"NE4"}, states=["Gujarat"], length_km=26.6)
    assert lk.entity_id != PKG9 and (lk.entity_kind == "corridor" or lk.status == "unlinked")


def test_nhai_rows_publish_events_and_costs(engine):
    _setup(engine)
    did = S.doc_key(N.SOURCE, "https://nhai.gov.in/x/Awarded_not_appointed-NOV2026.pdf")
    # an awarded-not-started row for the Pkg-IX balance work (shape of NHAI's list; LoA 09-11-2026)
    text = ("1\nBalance work for Construction of 8-lane access controlled Expressway from km 128.000 to km 154.600 of "
            "Vadodara-Mumbai\nExpressway (Karvad to Jujuwa Section) in Gujarat on EPC mode (Pkg-IX)\n"
            "NE-04 26.6 09-11-2026 865.90 EPC 8L Ashoka Buildcon Ltd. Gujarat\n")
    link = {"url": "https://nhai.gov.in/x/Awarded_not_appointed-NOV2026.pdf", "kind": "awarded_not_started",
            "report_month": "2026-11", "label": "Awarded But not Start"}
    parsed = N.parse_list(text, "awarded_not_started")
    with engine.begin() as conn:
        conn.execute(S.award_documents.insert().values(id=did, source=N.SOURCE, url=link["url"], kind=link["kind"],
                                                       sha256="s1", text=text, status="ok", status_as_on="2026-12-01"))
    N.store_rows(engine, did, "s1", link, parsed)
    res = N.link_and_publish(engine, since="2024-11-01", log=lambda *_: None)
    assert res["published_events"] == 1 and res["published_costs"] == 1
    with engine.connect() as conn:
        ev = conn.execute(select(es.enrich_events).where(es.enrich_events.c.extractor == "nhai_awards")).mappings().one()
        cost = conn.execute(select(es.enrich_costs).where(es.enrich_costs.c.extractor == "nhai_awards")).mappings().one()
    assert (ev["entity_id"], ev["event_type"], ev["event_date"], ev["confidence"], ev["curated"]) == \
        (PKG9, "award", "2026-11-09", 0.9, False)
    assert ev["quote_verified"] and ev["date_verified"] and ev["source"] == "nhai_awards"
    assert json.loads(ev["data"])["contractor"] == "Ashoka Buildcon Ltd."
    assert (cost["cost_kind"], cost["basis"], cost["amount_inr"]) == ("balance_work", "epc_contract", 8659000000)
    # re-running replaces this extractor's rows only
    with engine.begin() as conn:
        conn.execute(es.enrich_events.insert().values(id="other", entity_id=PKG9, entity_kind="project", event_type="award",
                                                      stage="award", date_kind="actual", title="x", source="pib",
                                                      confidence=0.5, extractor="rule", curated=False))
    N.link_and_publish(engine, since="2024-11-01", log=lambda *_: None)
    with engine.connect() as conn:
        n = conn.execute(select(es.enrich_events.c.extractor)).fetchall()
    assert sorted(x.extractor for x in n) == ["nhai_awards", "rule"]


def _store_list(engine, name, kind, text, status_as_on="2026-11-01"):
    url = f"https://nhai.gov.in/x/{name}.pdf"
    did = S.doc_key(N.SOURCE, url)
    with engine.begin() as conn:
        conn.execute(S.award_documents.insert().values(id=did, source=N.SOURCE, url=url, kind=kind, sha256=name, text=text,
                                                       status="ok", status_as_on=status_as_on))
    N.store_rows(engine, did, name, {"url": url, "kind": kind, "report_month": status_as_on[:7], "label": kind},
                 N.parse_list(text, kind) | {"status_as_on": status_as_on})


def _nhai_events(engine):
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(select(es.enrich_events).where(
            es.enrich_events.c.extractor == "nhai_awards")).mappings()]


def _set(engine, **values):
    with engine.begin() as conn:
        conn.execute(db.registry_projects.update().where(db.registry_projects.c.public_id == PKG9).values(**values))


ROW9 = ("Construction of 8-lane access controlled Expressway from km 128.000 to km 154.600 of Vadodara-Mumbai\n"
        "Expressway (Karvad to Jujuwa Section) in Gujarat on EPC mode (Pkg-IX)\n")


def test_an_older_date_is_published_only_when_the_record_gives_it_too(engine):
    _setup(engine)
    _store_list(engine, "ans", "awarded_not_started", f"1\nBalance work for {ROW9}NE-04 26.6 09-11-2021 865.90 EPC 8L "
                                                      "Ashoka Buildcon Ltd. Gujarat\n")
    _set(engine, loa_date="2021-11-10")
    N.link_and_publish(engine, since="2024-11-01", log=lambda *_: None)
    assert _nhai_events(engine) == []
    _set(engine, loa_date="2021-11-09")
    N.link_and_publish(engine, since="2024-11-01", log=lambda *_: None)
    ev = _nhai_events(engine)
    assert [(e["entity_id"], e["event_type"], e["event_date"], e["date_verified"]) for e in ev] == [
        (PKG9, "award", "2021-11-09", True)]
    with engine.connect() as conn:
        kinds = [c.cost_kind for c in conn.execute(select(es.enrich_costs).where(es.enrich_costs.c.extractor == "nhai_awards"))]
    assert kinds == ["awarded_bid"]  # the record is this balance work: not awarded again


def test_balance_for_award_is_evidence_only_for_a_record_not_awarded(engine):
    _setup(engine)
    _store_list(engine, "bfa", "balance_for_award", f"1\n{ROW9}NE-04 26.6 EPC 8L Gujarat\n")
    _set(engine, status_key="under_construction")
    N.link_and_publish(engine, log=lambda *_: None)
    assert _nhai_events(engine) == []  # the Data Lake says it is being built: an older list row says nothing new
    _set(engine, status_key="approved_not_awarded")
    N.link_and_publish(engine, log=lambda *_: None)
    (e,) = _nhai_events(engine)
    assert (e["entity_id"], e["event_type"], e["event_date"], e["date_kind"], e["date_basis"]) == (
        PKG9, "balance_for_award", "2026-11-01", "reported", "document_date")
    assert e["quote_verified"] and e["title"] == "Listed by NHAI as still to be awarded"


# ---------------------------------------------------------------------------
# filings: rules
# ---------------------------------------------------------------------------

def test_classify_l1_is_never_an_award():
    assert F.classify("Subject: L1 for NHAI Project\nthe Company has been declared as the Lowest Bidder (L-1)") == "bid_l1"
    assert F.classify("Subject: Receipt of LOA\nthe Company has received Le tter of Acceptance (LoA)") == "award"
    assert F.classify("Sub: Update\nRVNL emerges as the Lowest Bidder (L1) from East Coast Railway") == "bid_l1"
    assert F.classify("Sub: Intimation of Appointed Date\nAppointed D ate as 10.02.2024") == "appointed_date"
    assert F.classify("Subject: Issuance of Notice of Termination of the EPC contract") == "termination"
    assert F.classify("Subject: Outcome of Board Meeting\nresults approved") is None
    # an L1 letter that goes on to say the LoA was received is an award
    assert F.classify("Subject: L1 and LoA\ndeclared L1 ... and has since received the Letter of Award") == "award"


def test_ashoka_pkg9_l1_rules():
    t = fixture_text("award_filing_ashoka_l1_pkg9.txt")
    items, reason = F.rule_items(t, "L1 for NHAI Project.", None)
    assert reason is None
    it = items[0]
    assert it["event_type"] == "bid_l1" and it["agency"] == "NHAI" and it["mode"] == "EPC"
    assert (it["value_cr"], it["value_basis"], it["incl_gst"], it["duration_months"]) == (865.9, "bid", False, 18.0)
    assert it["balance_work"] and "Km 128.0 to Km 154.6" in it["project"] and "Pkg-IX" in it["project"]
    # the letter has no date of its own and the listing entry shows none: no event date (it stays unpublished)
    assert it["event_date"] is None
    for q in it["quote"].split(" … "):
        assert F._norm(q) in F._norm(t)


def test_ashoka_pkg8_loa_rules_and_letter_date():
    t = fixture_text("award_filing_ashoka_loa_pkg8.txt")
    assert F.letter_date(t) == ("2026-11-20", "November 20, 2026")
    items, reason = F.rule_items(t, "Announcement dtd. 20.11.2026 reg. Receipt of LOA for NHAI Project.", None)
    it = items[0]
    assert (it["event_type"], it["event_date"], it["date_basis"]) == ("award", "2026-11-20", "document_date")
    assert (it["value_cr"], it["value_basis"], it["incl_gst"]) == (1465.0, "loa", False)
    assert "Km 154.6 to Km 190" in it["project"] and "Pkg-VIII" in it["project"]


def test_letter_dates_next_to_reference_numbers():
    assert F.letter_date("IRCON/SECY/STEX/124                12th October, 2026\nSub.: x")[0] == "2026-10-12"
    assert F.letter_date("Date: 12th March 2024 Ref: KNRCL/SD/2024/687&688\n")[0] == "2024-03-12"
    assert F.letter_date("Date :18.08.2026\n")[0] == "2026-08-18"
    # a circular's date on its own continuation line is not the letter's date
    assert F.letter_date("Master Circular No. HO/49/14/14(7)2025\ndated January 30, 2026 are given in Annexure I.") is None
    d, basis, _ = F.event_date("has received four (4) Letters of Acceptance from MoRTH vide its letter dated 17th August "
                               "2026 aggregating", "award", ("2026-08-18", "Date :18.08.2026"), None)
    assert (d, basis) == ("2026-08-17", "stated")


def test_redact_filing_removes_contacts_and_signatory():
    raw = ("Regd. Office: Nasik\nTel. + 91 253 6633705 Fax +91 253 2236704 www.example.com\n"
           "E-mail: investors@example.com\nYours faithfully,\nFor Example Buildcon Limited\n\n(Ravi K Sharma)\n"
           "Company Secretary\nICSI M. No.: FCS 7377\nDIN: 01234567\nSigned by Mr. Anil Kumar Verma\n")
    t = F.redact_filing(raw)
    for gone in ("6633705", "2236704", "investors@example.com", "Ravi K Sharma", "7377", "01234567", "Anil Kumar"):
        assert gone not in t, gone
    assert "For Example Buildcon Limited" in t and "Company Secretary" in t and not S.has_personal(t)


def test_listing_parsers():
    es_ = F.parse_html_listing(fixture_text("award_ir_ashoka.html"), "https://www.ashokabuildcon.com/company-anouncements.php")
    first = es_[0]
    assert first.url == ("https://www.ashokabuildcon.com/files/investors/company-announcements/"
                         "521_ABL_BSE_NSE_Announcement_LoA_VME_2_201126.pdf")
    assert first.date == "2026-11-20" and "Receipt of LOA" in first.title and "Read More" not in first.title
    l1 = next(e for e in es_ if "515_" in e.url)
    assert l1.date is None and "L1 for NHAI Project" in l1.title  # this entry shows no date
    c = F.Company("ashoka", "Ashoka")
    assert F.wanted(first, c) and not F.wanted(next(e for e in es_ if "Results_Publication" in e.url), c)
    ncc = F.parse_html_listing(fixture_text("award_ir_ncc.html"), "https://ncclimited.com/announcements-disclosures.html")
    oct_ = next(e for e in ncc if "BaggingOrders_31Oct2026" in e.url)
    assert oct_.date == "2026-10-31" and oct_.url.startswith("https://ncclimited.com/announcements-disclosures/2026/")
    ir = F.parse_html_listing(fixture_text("award_ir_ircon.html"), "https://www.ircon.org/x")
    assert ir[0].date == "2026-10-12" and "Letter of Acceptance" in ir[0].title and "datetime=2026-10-12" in ir[0].text
    rows = F.scrub_rvnl(json.loads(fixture_text("award_rvnl_disclosures.json")))
    assert all("created_by" not in r and "modified_by" not in r for r in rows)
    rv = F.parse_rvnl(rows, "https://rvnl.org/Intimation_to_stock_exchange")
    assert rv[0].url.startswith(F.RVNL_PDF) and rv[0].date


def test_window_entries_stops_undated_after_old_ones():
    E = F.Entry
    ents = [E("u1", "LoA", "", "2026-11-20", "p"), E("u2", "L1", "", None, "p"), E("u3", "LoA", "", "2024-01-02", "p"),
            E("u4", "LoA", "", "2023-12-01", "p"), E("u5", "L1 undated old", "", None, "p")]
    assert [e.url for e in F.window_entries(ents, "2026-10-25")] == ["u1", "u2"]


# ---------------------------------------------------------------------------
# filings: LLM verification (no network)
# ---------------------------------------------------------------------------

class _FakeLLM:
    def __init__(self, items):
        self.items = items
        self.calls = 0

    def call(self, purpose, model, system, user, schema, max_tokens):
        self.calls += 1
        return {"items": self.items}


def _llm_item(**kw):
    base = {"event_type": "award", "event_date": "", "date_quote": "", "agency": "NHAI", "project": "P", "mode": "EPC",
            "value": 0, "unit": "crore", "value_quote": "", "value_basis": "not_stated", "incl_gst": "not_stated",
            "balance_work": False, "duration_months": 0, "quote": ""}
    return {**base, **kw}


def test_llm_items_keep_only_verified_quotes_figures_and_dates():
    text = ("The Company has received Letter of Award from NHAI on February 26, 2026 for the project. "
            "HGINFRA Bid Project Cost 1582.11 (INR in Crore).")
    c = F.Company("hgie", "H.G. Infra")
    good = _llm_item(quote="The Company has received Letter of Award from NHAI on February 26, 2026 for the project.",
                     value=1582.11, value_quote="HGINFRA Bid Project Cost 1582.11", event_date="2026-02-26",
                     date_quote="on February 26, 2026", value_basis="bid_project_cost", mode="HAM")
    invented = _llm_item(quote="The Company received an LoA worth Rs 900 crore.", value=900, value_quote="Rs 900 crore")
    wrong_fig = _llm_item(quote="The Company has received Letter of Award from NHAI", value=1999,
                          value_quote="HGINFRA Bid Project Cost 1582.11", event_date="2026-03-01",
                          date_quote="on February 26, 2026")
    out = F.llm_items(_FakeLLM([good, invented, wrong_fig]), text, "LoA", c, model="m")
    assert len(out) == 2  # the invented quote is dropped
    assert (out[0]["value_cr"], out[0]["event_date"], out[0]["date_basis"]) == (1582.11, "2026-02-26", "stated")
    assert out[1]["value_cr"] is None and out[1]["event_date"] is None  # figure / date not in their quotes


# ---------------------------------------------------------------------------
# filings: stored -> items -> enrich_events (offline)
# ---------------------------------------------------------------------------

def _store_filing(engine, url, text, title, doc_date, company="ashoka"):
    did = S.doc_key(F.SOURCE, url)
    with engine.begin() as conn:
        conn.execute(S.award_documents.insert().values(id=did, source=F.SOURCE, url=url, kind="filing", title=title,
                                                       company=company, doc_date=doc_date, listing_text=title,
                                                       text=text, status="ok"))
    return did


def test_filings_extract_link_publish(engine):
    _setup(engine)
    d9 = _store_filing(engine, "https://www.ashokabuildcon.com/f/515.pdf", fixture_text("award_filing_ashoka_l1_pkg9.txt"),
                       "L1 for NHAI Project.", None)
    d8 = _store_filing(engine, "https://www.ashokabuildcon.com/f/521.pdf",
                       fixture_text("award_filing_ashoka_loa_pkg8.txt"),
                       "Announcement dtd. 20.11.2026 reg. Receipt of LOA for NHAI Project.", "2026-11-20")
    ex = F.extract_all(engine, llm_budget=0, log=lambda *_: None)
    assert ex["items"] == 2
    res = F.link_and_publish(engine, log=lambda *_: None)
    with engine.connect() as conn:
        items = {r["doc_id"]: dict(r) for r in conn.execute(select(S.award_items)).mappings()}
        evs = conn.execute(select(es.enrich_events).where(es.enrich_events.c.extractor == "exchange_filing")).mappings().all()
        costs = conn.execute(select(es.enrich_costs).where(es.enrich_costs.c.extractor == "exchange_filing")).mappings().all()
    i9, i8 = items[d9], items[d8]
    assert (i9["event_type"], i9["entity_id"], i9["link_status"]) == ("bid_l1", PKG9, "accepted")
    assert (i8["event_type"], i8["entity_id"], i8["link_status"]) == ("award", PKG8, "accepted")
    assert res["linked"]["unpublished_no_date"] == 1  # the Pkg-IX L1 letter states no date: staged, not published
    assert len(evs) == 1
    ev = evs[0]
    assert (ev["entity_id"], ev["event_type"], ev["event_date"], ev["confidence"], ev["curated"]) == \
        (PKG8, "award", "2026-11-20", 0.9, False)
    assert ev["quote_verified"] and ev["publisher"].startswith("Ashoka Buildcon")
    (c,) = costs
    assert (c["cost_kind"], c["basis"], c["amount_inr"], c["incl_gst"]) == ("balance_work", "epc_contract", 14650000000, False)


def test_bid_l1_written_even_if_stage_map_lacks_it(engine, monkeypatch):
    from infra_tracker import enrich_extract as X
    monkeypatch.setattr(X, "STAGE", {k: v for k, v in X.STAGE.items() if k != "bid_l1"})
    assert S.stage_of("bid_l1") == "award" and S.stage_of("appointed_date") == "concession"
    S.ensure_tables(engine)
    S.publish(engine, "exchange_filing", [{"id": "e1", "entity_id": PKG9, "entity_kind": "project", "event_type": "bid_l1",
                                           "stage": S.stage_of("bid_l1"), "event_date": "2026-11-17", "date_kind": "actual",
                                           "title": "L1", "source": "exchange_filing", "confidence": 0.9,
                                           "extractor": "exchange_filing", "curated": False}], [])
    with engine.connect() as conn:
        assert conn.execute(select(es.enrich_events.c.event_type)).scalar_one() == "bid_l1"


def test_untracked_agency_stays_unlinked_with_reason(engine):
    _setup(engine)
    _store_filing(engine, "https://example.org/saudi.pdf",
                  "Subject: Receipt of LOA\nThe Company has received Letter of Acceptance from Diriyah Company, Kingdom "
                  "of Saudi Arabia for construction works. The contract value is Rs. 500 Crore.\nDate: 06.02.2026\n",
                  "Receipt of LOA from Diriyah Company", "2026-02-06")
    F.extract_all(engine, log=lambda *_: None)
    F.link_and_publish(engine, log=lambda *_: None)
    with engine.connect() as conn:
        it = conn.execute(select(S.award_items)).mappings().one()
    assert it["link_status"] == "unlinked" and it["unlinked_reason"]


def test_contractors_config_loads():
    cos = F.load_companies()
    keys = {c.key for c in cos}
    for k in ("ashoka", "pnc", "knr", "hgie", "grinfra", "dbl", "irb", "ceigall", "ncc", "jkumar", "afcons", "hcc", "wel",
              "sadbhav", "rvnl", "ircon", "kec"):
        assert k in keys
    assert all(c.verdict for c in cos)
    assert all(c.listing_urls for c in cos if c.enabled)
    assert not next(c for c in cos if c.key == "irb").pdfs  # robots.txt disallows its PDFs


def test_ancillary_work_on_a_project_is_kept_not_published(engine):
    _setup(engine)
    reg = {"length_km": 26.6, "loa_date": "2023-11-23", "cost_cr": 2594.17,
           "name": "Vadodara Mumbai Expressway (Karvad - Jujuwa) from Km. 128.000 to Km. 154.600 (Phase-I Package-IX)"}
    fob = {"project": "Construction of FOB at km 140.2 of Vadodara-Mumbai Expressway (Pkg-IX)", "length_km": 0.1,
           "loa_date": "2026-05-01", "cost_cr": 4.2, "balance_work": False}
    assert "smaller work" in N.ancillary(fob, reg)
    bal = {**fob, "project": "Balance work for Construction of 8-lane ... (Pkg-IX)", "length_km": 26.6, "balance_work": True}
    assert N.ancillary(bal, reg) is None
    safety = {**fob, "project": "Road safety measures and highway lighting on Pkg-IX", "length_km": 26.6}
    assert "ancillary" in N.ancillary(safety, reg)


def test_reparse_from_stored_text(engine):
    S.ensure_tables(engine)
    did = S.doc_key(N.SOURCE, "https://nhai.gov.in/x/bfa.pdf")
    with engine.begin() as conn:
        conn.execute(S.award_documents.insert().values(id=did, source=N.SOURCE, url="https://nhai.gov.in/x/bfa.pdf",
                                                       kind="balance_for_award", sha256="s1", status="ok",
                                                       text=fixture_text("award_nhai_bfa_vme.txt")))
    assert N.reparse(engine, log=lambda *_: None)["lists"] == 1
    with engine.connect() as conn:
        rows = conn.execute(select(S.award_rows.c.package_no).order_by(S.award_rows.c.sr_no)).scalars().all()
    assert rows == [8, 9]
