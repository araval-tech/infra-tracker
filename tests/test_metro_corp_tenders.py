"""Metro corporations' own tender pages (sources/metro_corp_tenders.py): table parsing (GMRC, Pune, CMRL), NIT text,
the crawl into tenders / versions / events / award facts, de-duplication (within a page and against other sources),
privacy (no phone numbers or e-mails stored) and org -> line linking. Offline: small synthetic fixtures with the
real pages' structure (tests/fixtures/corp_*.html), an httpx MockTransport, no LLM."""

from __future__ import annotations

import gzip
import re
from datetime import date
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from infra_tracker import db
from infra_tracker.sources import metro_catalogue as mc
from infra_tracker.sources import metro_corp_tenders as m
from infra_tracker.sources import metro_registry as mr
from infra_tracker.sources import metro_store as ms
from infra_tracker.sources.gepnic import load_portals

FIX = Path(__file__).parent / "fixtures"
GMRC_LIVE = "https://www.gujaratmetrorail.com/tenders/"
GMRC_AWARDED = "https://www.gujaratmetrorail.com/awarded-tenders/"
PHONE = re.compile(r"(?<!\d)[6-9]\d{9}(?!\d)|@example\.com")


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def crawl_day(monkeypatch):
    """The fixtures are the pages as read on 25-Nov-2026: a crawl 'reads' them that day, so a listing whose closing day
    has passed (stored closed, metro_corp_tenders.expired) is judged against the fixture's day, not the clock's."""
    monkeypatch.setattr(db, "now_iso", lambda: "2026-11-25T05:00:00+00:00")


@pytest.fixture(scope="module")
def cat():
    return mc.load()


@pytest.fixture
def meng(engine):
    ms.ensure_tables(engine)
    return engine


GMRC_TOML = f'''
[defaults]
min_interval = 2.0

[[corp_tender_page]]
key = "gmrc"
name = "Gujarat Metro Rail Corporation (GMRC) Limited"
short = "GMRC website"
org = "Gujarat Metro Rail Corporation (GMRC) Limited"
org_match = '(?i)gujarat metro rail|\\bgmrc'
site = "https://www.gujaratmetrorail.com"
state = "Gujarat"
system = "ahmedabad-metro"
title_systems = {{ surat = "surat-metro" }}
pages = [
  {{ kind = "live", url = "{GMRC_LIVE}", nit_pdf = true }},
  {{ kind = "awarded", url = "{GMRC_AWARDED}" }},
]

[[corp_tender_page]]
key = "kmrc"
name = "Kolkata Metro Rail Corporation"
site = "https://kmrc.in/"
system = "kolkata-metro"
enabled = false
status = "stale"
'''


def _transport(pages: dict[str, str]):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nDisallow:\n")
        if url in pages:
            return httpx.Response(200, text=pages[url], headers={"content-type": "text/html; charset=UTF-8"})
        return httpx.Response(404, text="not found")
    return httpx.MockTransport(handler)


def _crawl(meng, cat, tmp_path, pages, **opts):
    cfg = tmp_path / "pages.toml"
    cfg.write_text(GMRC_TOML, encoding="utf-8")
    return m.crawl(meng, {"no_pdfs": True, **opts}, log=lambda *a: None, config_path=cfg,
                   transport=_transport(pages), sleep=lambda s: None, rules=load_portals().rules, cat=cat)


# --- parsing ---------------------------------------------------------------------------------------------------------

def test_gmrc_live_table():
    p = m.parse_tables(fx("corp_gmrc_tenders.html"), GMRC_LIVE)
    assert p["awarded"] == [] and len(p["tables"]) == 1  # the empty second table is ignored
    rows = p["live"]
    assert len(rows) == 7
    r = rows[0]
    assert r["ref"] == "GMRC/DDC/UG-SES/AMD/PH-2A/2026"
    assert r["title"].startswith("Detailed Design Consultancy") and "NIT" not in r["title"]  # link text is not the work
    assert r["project"] == "Ahmedabad Metro Rail Project Phase – 2"
    assert (r["published_at"], r["sale_to"]) == ("2026-11-20", "2026-12-11")
    assert (r["closing_at"], r["opening_at"]) == ("2026-12-11T15:00", "2026-12-11T15:30")
    assert r["docs"][0]["name"] == "20261120 NIT" and r["docs"][0]["url"].endswith("20261120-NIT.pdf")
    assert 300_000 < r["docs"][0]["bytes"] < 400_000  # "mtli_filesize36874kB" = 368.74 kB
    merged = m.merge_rows(rows)
    assert len(merged) == 6  # the viaduct tender is listed twice: one row, both documents
    via = next(x for x in merged if x["ref"].startswith("GMRC/CONS/STNS"))
    assert {d["name"] for d in via["docs"]} == {"20261121 Press notification"}
    assert not any(x["_suffix"] for x in merged)


def test_gmrc_awarded_table():
    p = m.parse_tables(fx("corp_gmrc_awarded.html"), GMRC_AWARDED)
    aw = p["awarded"]
    assert len(aw) == 4  # the repeated row is dropped
    a = aw[0]
    assert (a["ref"], a["contractor"], a["award_date"], a["award_date_label"]) == (
        "GEM/2026/B/7168418", "M/s HYT Engineering Company Private Limited", "2026-04-21", "Work Order Date")
    assert a["value_inr"] is None and a["value_basis"] is None  # GMRC does not publish values
    assert aw[3]["contractor"] == "individual (name not stored)"  # an advocate's own name is not kept


def test_pune_nested_tables_dates_and_award_dedupe():
    p = m.parse_tables(fx("corp_pune_tenders.html"), "https://punemetrorail.org/tenders")
    live = p["live"]
    assert [r["ref"] for r in live] == ["P2-C03(R)/2026(ICB)", "P1-O&M.27/2026", "MAHA-METRO/PMRP/P&C/QUOT"]
    assert live[0]["published_at"] == "2026-11-14" and live[0]["closing_at"] == "2026-12-31T16:00"
    assert live[1]["published_at"] == "2026-10-01"  # "Date:01·10·2026"
    assert [d["name"] for d in live[0]["docs"]] == ["Notice Inviting Tender", "Corrigendum - 1"]  # hidden copy skipped
    assert live[0]["docs"][0]["url"] == "https://punemetrorail.org/download/P2%20C-03%20R_2026%20NIT.pdf"
    assert m.weak_ref(live[2]["ref"]) and not m.weak_ref(live[0]["ref"])
    aw = p["awarded"]
    lifts = [a for a in aw if a["ref"] == "P1EG-01/2019"]
    assert len(lifts) == 1 and lifts[0]["value_inr"] == 520125656  # the row with the amount wins
    ncc = next(a for a in aw if a["ref"] == "P1C-01/2017")
    assert ncc["contractor"] == "M/s NCC Limited"  # the termination letter link is not the contractor
    assert ncc["value_inr"] == 8_150_000_000 and ncc["award_date"] == "2017-05-03"
    assert not any("Placeholder" in a["contractor"] for a in aw)  # hidden (display:none) template rows are not read


def test_cmrl_values_basis_and_month_first_dates():
    p = m.parse_tables(fx("corp_cmrl_awarded.html"), "https://chennaimetrorail.org/awarded-tenders/")
    aw = {a["ref"]: a for a in p["awarded"]}
    psd = aw["CMRL/PHASE-11/SYS/ASA11/2023"]
    assert psd["value_inr"] == 1_658_800_000 and psd["incl_gst"] is True
    assert psd["value_basis"] == "Awarded Contract Value (Including GST)"
    ddc = aw["CMRL/CP/RTDR-71-CS-DDC/2026"]
    assert ddc["value_inr"] == 4_187_000 and ddc["incl_gst"] is False
    assert ddc["value_basis"] == "Awarded Contract Value (Exclude GST)"
    via = aw["CMRL/CON/PHASE-II/C3-ECV-01/RT-01/2022"]  # tender number read from the work cell
    assert via["title"].startswith("CONSTRUCTION OF ELEVATED VIADUCT")
    assert via["award_date"] == "2023-01-10"  # the table prints 1/25/2023, so it is month-first
    assert aw["CMRL/P2-UG06/UI-RT01/2022"]["award_date"] == "2023-01-25"
    assert via["value_inr"] == 11_341_142_182


def test_ref_cells_and_dates():
    assert m.split_ref_cell("P1-O&M-20/2026 Date:30.01.26")[:2] == ("P1-O&M-20/2026", "2026-01-30")
    assert m.split_ref_cell("MAHA-METRO/PMRP/PROC/PR/0069 10/02/2025")[:2] == ("MAHA-METRO/PMRP/PROC/PR/0069", "2025-02-10")
    ref, d, rest = m.split_ref_cell("Tender No. E-Tender ID: 2020_CMRL_535562_1- CMRL/CON/PHASE-II/CORR-3/CP30/TU01/2020 "
                                    "dated 12/05/2021 Tender for “CONSTRUCTION OF TWIN BORED TUNNELS”")
    assert (ref, d, rest) == ("CMRL/CON/PHASE-II/CORR-3/CP30/TU01/2020", "2021-05-12", "CONSTRUCTION OF TWIN BORED TUNNELS")
    assert m.parse_dates("Date: 05 Nov 2025 12:00 PM") == ["2025-11-05T12:00"]
    assert m.parse_dates("01.02.2026 03.04.2026") == ["2026-02-01", "2026-04-03"]  # a second date is not a time
    assert m.norm_ref("GMRC/CONS/STNS+VDCT – 5/2026") == m.norm_ref("Tender No. GMRC/CONS/STNS+VDCT-5/2026")


def test_corr_doc_takes_a_dotted_label():
    # review 2026-12-10: "Corr. 1" and "Corr.-2" are corrigenda too; the labels without a dot still match
    for label in ("Corr. 1", "Corr.-2", "Corr 1", "Corr-2", "Corr_1", "corr", "Corr.", "New Corr. 1"):
        assert m._CORR_DOC.search(label), label
    for label in ("Corridor 1", "Notice Inviting Tender"):  # not a short "corr": a word of its own, or no label
        assert not m._CORR_DOC.search(label), label


def test_nit_text():
    t = ("(c) Approximate cost of  work  INR 1.84 Cr. (Including of GST)  (d) Completion period of Work 2 Years "
         "(g) Tender Security INR 1,84,000/-")
    n = m.parse_nit(t)
    assert (n["approx_cost_inr"], n["incl_gst"], n["period_days"], n["emd"]) == (18_400_000, True, 730, 184_000)
    assert n["approx_cost_text"] == "Approximate cost of work INR 1.84 Cr. (Including of GST)"
    pune = m.parse_nit("Bid Security (EMD) The Bid Security / EMD amounting to INR 3,74,27,000/- ... Completion Period 36 Months")
    assert pune == {"emd": 37_427_000, "period_days": 1080, "period_text": "Completion Period 36 Months"}


def test_resolve_lines_projects_system(cat):
    corp = m.load_config().corps["gmrc"]

    def r(title, project):
        return m.resolve(cat, corp, title, project)
    assert r("Subway ventilation for SVP Airport Dead End (Phase –2A)", "Ahmedabad Metro Rail Project Phase – 2")["line"] == \
        "gmrc-ahd-2a-airport"
    assert r("Viaducts and 3 Stations from GIFT City to Shahpur Circle", "Ahmedabad Metro Rail Project Phase – 2B")["line"] \
        == "gmrc-ahd-2b-shahpur"
    assert r("Co-branding at 17 Stations of East West Corridor", "Ahmedabad Metro Rail Project Phase – 1")["line"] == \
        "gmrc-ahd-blue-line"
    assert r("IBS in Underground Stations of North-South Corridor of Surat Network", "Surat Metro Rail Project Phase – 1") \
        == {"system": "surat-metro", "line": "gmrc-surat-line-1", "project": None, "mapping": "line"}
    # Phase 1 O&M names both Phase 1 lines: the project, not a random line
    assert r("Supply of 2V-100 Ah SMF Battery", "Ahmedabad Metro Rail O&M Phase – 1")["project"] == "ahmedabad-phase-1"
    # depot housekeeping: the system only
    assert r("Housekeeping Services at Gyaspur Depot", "Gujarat Metro Rail Project") == \
        {"system": "ahmedabad-metro", "line": None, "project": None, "mapping": "system"}
    # Phase 3 works go to their own corridor (catalogued 2026-11-25), never to the Blue Line through "Thaltej"
    assert r("Construction of 10.26 km Elevated Viaduct from Thaltej Gam Dead End to Godhavi Dead End",
             "Ahmedabad Metro Rail Project")["line"] == "gmrc-ahd-3a-godhavi"
    # the Blue Line's underground station "Shahpur" is not Phase 2B (GIFT City - Shahpur)
    assert r("Underground Stations and Tunnel from East End to Shahpur", "Ahmedabad Metro Rail Project Phase – 1")["line"] \
        != "gmrc-ahd-2b-shahpur"


# --- crawl -----------------------------------------------------------------------------------------------------------

def test_crawl_stores_tenders_awards_and_no_contacts(meng, cat, tmp_path):
    pages = {GMRC_LIVE: fx("corp_gmrc_tenders.html"), GMRC_AWARDED: fx("corp_gmrc_awarded.html")}
    res = _crawl(meng, cat, tmp_path, pages)
    assert res["status"] == "works" and "kmrc" not in res["corps"]  # surveyed, disabled: never fetched
    c = res["corps"]["gmrc"]["counts"]
    assert (c["listed"], c["merged"], c["kept"], c["new_tenders"]) == (7, 1, 6, 6)
    with meng.connect() as conn:
        tenders = {t.tender_id: t for t in conn.execute(select(db.tenders).where(db.tenders.c.source == "gmrc"))}
        meta = {r.tender_id: r for r in conn.execute(select(db.tender_meta).where(db.tender_meta.c.portal == "gmrc"))}
        events = conn.execute(select(db.events).where(db.events.c.source == "gmrc")).mappings().all()
        facts = ms.load_facts(conn)
        status = conn.execute(select(db.portal_status).where(db.portal_status.c.portal == "gmrc")).first()
        paths = [r.path for r in conn.execute(select(db.fetches.c.path).where(db.fetches.c.source == "gmrc"))]
        docs = ms.docs(conn, "metro_corp_tenders")
    tid = "gmrc:gmrc-ddc-ug-ses-amd-ph-2a-2026"
    t = tenders[tid]
    assert (t.org, t.ref_no, t.status, t.closing_at) == ("Gujarat Metro Rail Corporation (GMRC) Limited",
                                                         "GMRC/DDC/UG-SES/AMD/PH-2A/2026", "live", "2026-12-11T15:00")
    d = db.loads(t.detail)
    assert d["metro_system"] == "ahmedabad-metro" and d["metro_line_hint"] == "gmrc-ahd-2a-airport"
    assert (meta[tid].sector, meta[tid].state, meta[tid].native_id) == ("metro", "Gujarat", "gmrc-ddc-ug-ses-amd-ph-2a-2026")
    surat = next(x for x in tenders.values() if "SURAT" in x.ref_no)
    assert db.loads(surat.detail)["corrigenda"] == [{"type": "Other", "title": "20261124 Clarification and Addendum no. 1"}]
    kinds = {e["event_type"] for e in events if e["item_id"] == tid}
    assert {"nit_published", "bid_due_current", "bid_opening_current"} <= kinds
    assert status.status == "open" and status.tenders_selected == 6
    # awards: official facts on the line / project / system each row names; the GeM award closes a live tender
    aw = [f for f in facts if f["field"] == "award"]
    assert len(aw) == 4 and all(f["tier"] == "official" and f["verified"] for f in aw)
    subj = {f["value"]["ref_no"]: f["subject"] for f in aw}
    assert subj["MEGA/DDC/VDT/E-W/1"] == "line:gmrc-ahd-blue-line"
    assert subj["GMRC/MMI-1/SURAT/PH-1/2025"] == "line:gmrc-surat-line-1"
    assert subj["GEM/2026/B/7168418"] == "project:ahmedabad-phase-1"
    assert subj["GMRC/LEGAL/ADV/2025"] == "system:ahmedabad-metro"
    gem = next(f for f in aw if f["value"]["ref_no"] == "GEM/2026/B/7168418")
    assert gem["as_of"] == "2026-04-21" and gem["value"]["tender_ids"] == ["gmrc:gem-2026-b-7168418"]
    assert gem["value"]["value_note"] == "value not published on the awards page"
    won = [e for e in events if e["event_type"] == "contract_awarded"]
    assert [(e["item_id"], e["event_date"]) for e in won] == [("gmrc:gem-2026-b-7168418", "2026-04-21")]
    # privacy: no phone number or e-mail in any stored row, document or raw-store file
    blobs = [gzip.open(p).read().decode() if p.endswith(".gz") else Path(p).read_text() for p in paths]
    texts = [x.title for x in tenders.values()] + [x.detail for x in tenders.values()] + [docs[0]["body"]] + blobs
    assert not any(PHONE.search(x or "") for x in texts)
    assert "Web manager" not in "".join(blobs)  # only the tables are stored, not the page chrome


def test_second_run_versions_delisting_and_date_moves(meng, cat, tmp_path):
    pages = {GMRC_LIVE: fx("corp_gmrc_tenders.html"), GMRC_AWARDED: fx("corp_gmrc_awarded.html")}
    _crawl(meng, cat, tmp_path, pages)
    again = _crawl(meng, cat, tmp_path, pages)["corps"]["gmrc"]["counts"]
    assert (again["new_tenders"], again["new_versions"], again["delisted"]) == (0, 0, 0)  # nothing changed
    moved = fx("corp_gmrc_tenders.html").replace("11/12/2026<br>15:00:00", "18/12/2026<br>15:00:00")
    moved = re.sub(r"<tr><td>GMRC/FACILITY.*?</tr>", "", moved, flags=re.S)
    third = _crawl(meng, cat, tmp_path, {**pages, GMRC_LIVE: moved})["corps"]["gmrc"]["counts"]
    assert third["delisted"] == 1 and third["new_versions"] == 2
    with meng.connect() as conn:
        ev = {(e.item_id, e.event_type) for e in conn.execute(select(db.events.c.item_id, db.events.c.event_type))}
        st = dict(conn.execute(select(db.tenders.c.tender_id, db.tenders.c.status).where(db.tenders.c.source == "gmrc")).all())
    assert ("gmrc:gmrc-ddc-ug-ses-amd-ph-2a-2026", "bid_due_extended") in ev
    gone = next(k for k in st if "facility" in k)
    assert st[gone] == "not_listed" and (gone, "tender_delisted") in ev


def test_tender_held_from_another_source_is_not_stored_twice(meng, cat, tmp_path):
    with meng.begin() as conn:
        conn.execute(db.tenders.insert().values(
            tender_id="2026_GMRC_100001_1", source="cppp", org="Gujarat Metro Rail Corporation Limited",
            org_chain="Gujarat Metro Rail Corporation Limited", ref_no="GMRC/DDC/UG-SES/AMD/PH-2A/2026",
            title="Detailed Design Consultancy Services for SES studies", status="live"))
    pages = {GMRC_LIVE: fx("corp_gmrc_tenders.html"), GMRC_AWARDED: fx("corp_gmrc_awarded.html")}
    c = _crawl(meng, cat, tmp_path, pages)["corps"]["gmrc"]["counts"]
    assert c["duplicates_other_source"] == 1 and c["kept"] == 5
    with meng.connect() as conn:
        ids = {r.tender_id for r in conn.execute(select(db.tenders.c.tender_id))}
    assert "gmrc:gmrc-ddc-ug-ses-amd-ph-2a-2026" not in ids and "2026_GMRC_100001_1" in ids


def test_org_to_line_linking(meng, cat, tmp_path):
    from infra_tracker.sources import metro_tenders
    pages = {GMRC_LIVE: fx("corp_gmrc_tenders.html"), GMRC_AWARDED: fx("corp_gmrc_awarded.html")}
    _crawl(meng, cat, tmp_path, pages)
    mr.snapshot(meng, cat, today=date(2026, 11, 25), log=lambda *a: None)  # registry rows for every line
    metro_tenders.link(meng)
    with meng.connect() as conn:
        rows = conn.execute(select(db.tender_project_links).where(
            db.tender_project_links.c.linker == "metro_tenders")).fetchall()
    acc = {r.tender_id: r.project_id for r in rows if r.status == "accepted"}
    assert acc["gmrc:gmrc-ddc-ug-ses-amd-ph-2a-2026"] == "metro-gmrc-ahd-2a-airport"
    assert acc["gmrc:gmrc-cons-anti-carbonation-02-surat-ph-1-2026"] == "metro-gmrc-surat-line-2"
    ns = next(k for k in acc if "co-branding" in k)
    assert acc[ns] == "metro-gmrc-ahd-red-line"
    linked = {r.tender_id for r in rows}
    # system-level tenders: depot housekeeping, a GeM supply order; the Phase 3 viaducts go to Phase 3 corridors
    assert not any("facility" in k or "gem-" in k for k in linked)
    assert all(acc[k].startswith("metro-gmrc-ahd-3") for k in acc if "stns-vdct" in k)


def test_tender_export_sees_corp_pages(meng, cat, tmp_path):
    from infra_tracker import tender_export
    pages = {GMRC_LIVE: fx("corp_gmrc_tenders.html"), GMRC_AWARDED: fx("corp_gmrc_awarded.html")}
    _crawl(meng, cat, tmp_path, pages)
    cfg = m.with_corp_pages(load_portals())
    assert cfg.portals["gmrc"].source == "gmrc" and cfg.portals["gmrc"].org_page == GMRC_LIVE
    with meng.connect() as conn:
        rows, _ = tender_export.build_rows(conn, date(2026, 11, 25))
    g = [r for r in rows if r["portal"] == "gmrc"]
    # 7 listed, 6 kept; the GeM order that closed on 26-Mar-2026 is still on the page but is not an open tender, and
    # closed more than CLOSED_DAYS before the day: not listed
    assert len(g) == 5 and all(r["url"] == GMRC_LIVE and r["sector"] == "metro" for r in g)
    assert not any("gem-2026-b-7168418" in r["id"] for r in g) and all(r["status"] == "live" for r in g)
    assert next(r for r in g if r["id"] == "gmrc-gmrc-ddc-ug-ses-amd-ph-2a-2026")["state"] == "Gujarat"


NCRTC = "https://ncrtc.in/tender-awarded-2/"
NCRTC_TOML = f'''
[[corp_tender_page]]
key = "ncrtc"
name = "National Capital Region Transport Corporation"
short = "NCRTC website"
org = "National Capital Region Transport Corporation Limited"
site = "{NCRTC}"
state = "Delhi"
system = "ncrtc-rrts"
pages = [
  {{ kind = "awarded", url = "{NCRTC}", posts = {{ "tender-no" = "Tender No.", "tender-work" = "Name of work", "tender-pub" = "Date of Publication of NIT", "tender-loa" = "Date of Letter of Award (LOA)", "tender-awarded" = "Work awarded to" }}, columns = {{ award_date = 'letter of award', published = 'publication of nit' }}, next_url = "{NCRTC}{{n}}/", max_pages = 3 }},
]
'''


def test_awards_listed_as_posts_over_several_pages(meng, cat, tmp_path):
    page2 = fx("corp_ncrtc_awarded.html").replace("COR-OF/90", "COR-OF/80").replace("/2/", "/1/")
    pages = {NCRTC: fx("corp_ncrtc_awarded.html"), f"{NCRTC}2/": page2}
    html = m.posts_table(list(pages.values()), m.parse_config(m.tomllib.loads(NCRTC_TOML)).corps["ncrtc"].pages[0].posts)
    assert html.count("<tr>") == 1 + 4 and html.count("COR-OF/901") == 1  # the phone copy and the template are dropped

    def run(pages):
        cfg = tmp_path / "ncrtc.toml"
        cfg.write_text(NCRTC_TOML, encoding="utf-8")
        return m.crawl(meng, {"no_pdfs": True}, log=lambda *a: None, config_path=cfg, transport=_transport(pages),
                       sleep=lambda s: None, rules=load_portals().rules, cat=cat)

    assert run(pages)["corps"]["ncrtc"]["counts"]["awards"] == 4
    with meng.connect() as conn:
        aw = {f["value"]["ref_no"]: f for f in ms.load_facts(conn) if f["field"] == "award"}
    one = aw["DM/CN/COR-OF/901"]
    assert (one["value"]["contractor"], one["as_of"]) == ("M/s Example Infra Private Limited", "2026-06-10")
    assert aw["DM/MS/COR-OF/902"]["value"]["contractor"] == "individual (name not stored)"
    # a page of the list that cannot be read leaves the stored awards as they were
    assert run({NCRTC: pages[NCRTC]})["corps"]["ncrtc"]["counts"]["errors"] == 1
    with meng.connect() as conn:
        assert len([f for f in ms.load_facts(conn) if f["field"] == "award"]) == 4


def test_config_survey_entries():
    cfg = m.load_config()
    enabled = [k for k, c in cfg.corps.items() if c.enabled]
    assert enabled[:1] == ["gmrc"] and all(cfg.corps[k].org for k in enabled)
    assert all(c.status and c.note for c in cfg.corps.values())  # every surveyed corporation has a verdict


def test_metro_export_carries_awards(meng, cat, tmp_path):
    from infra_tracker.sources import metro_export as mx
    pages = {GMRC_LIVE: fx("corp_gmrc_tenders.html"), GMRC_AWARDED: fx("corp_gmrc_awarded.html")}
    _crawl(meng, cat, tmp_path, pages)
    mr.snapshot(meng, cat, today=date(2026, 11, 25), log=lambda *a: None)
    files = mx.build(meng, today=date(2026, 11, 25), cat=cat)
    aw = files[mx.AWARDS]
    assert aw["count"] == 4 and [r["date"] for r in aw["rows"]] == sorted((r["date"] for r in aw["rows"]), reverse=True)
    assert {c["city"] for c in aw["cities"]} == {"Ahmedabad and Gandhinagar", "Surat"}
    row = next(r for r in aw["rows"] if r["ref_no"] == "MEGA/DDC/VDT/E-W/1")
    assert (row["scope"], row["line"], row["contractor"], row["value_inr"]) == (
        "line", "metro-gmrc-ahd-blue-line", "M/s. TCPL & Aarvee (JV)", None)
    assert row["source"]["url"] == GMRC_AWARDED and row["source"]["tier"] == "official"
    blue = files["metro/lines/metro-gmrc-ahd-blue-line.json"]["metro"]
    assert [a["ref_no"] for a in blue["awards"]] == ["MEGA/DDC/VDT/E-W/1"]
    assert blue["awards_wider"] == {"project": 1, "system": 1}  # the Phase 1 O&M award and the system-level one
    assert files[mx.INDEX]["files"]["awards"] == mx.AWARDS and files[mx.INDEX]["totals"]["awards"] == 4
    out = tmp_path / "data"
    mx.write(files, out)
    assert mx.check(out) == []


def test_listing_past_its_closing_day_is_closed(meng, cat, tmp_path, monkeypatch):
    """GMRC's and Pune Metro's pages keep old notices (05-Dec-2026: 123 of 142 'live' rows had closed): a listing whose
    closing day is before the day the page is read is stored closed, and the export counts it closed."""
    from infra_tracker import tender_export
    assert m.expired("2026-12-11T15:00", "2026-12-12T00:30:00+00:00")
    assert not m.expired("2026-12-11T15:00", "2026-12-11T12:00:00+00:00")  # the closing day itself: still open
    assert not m.expired("2026-12-11T15:00", "2026-12-10T20:00:00+00:00")  # 11-Dec 01:30 IST: the closing day
    assert not m.expired(None, "2026-12-12T00:30:00+00:00")
    monkeypatch.setattr(db, "now_iso", lambda: "2026-12-12T05:00:00+00:00")
    pages = {GMRC_LIVE: fx("corp_gmrc_tenders.html"), GMRC_AWARDED: fx("corp_gmrc_awarded.html")}
    _crawl(meng, cat, tmp_path, pages)
    with meng.connect() as conn:
        t = conn.execute(select(db.tenders).where(db.tenders.c.tender_id == "gmrc:gmrc-ddc-ug-ses-amd-ph-2a-2026")).first()
        assert (t.status, t.closing_at) == ("closed", "2026-12-11T15:00")
        rows, _ = tender_export.build_rows(conn, date(2026, 12, 12))
    g = {r["id"]: r for r in rows if r["portal"] == "gmrc"}
    assert g["gmrc-gmrc-ddc-ug-ses-amd-ph-2a-2026"]["status"] == "closed"
    assert all(r["status"] == "closed" for r in g.values() if (r["closing_current"] or "9")[:10] < "2026-12-12")


def test_export_closes_a_site_listing_read_after_its_closing_day():
    """The export applies the same rule to rows stored before the crawler did (a GePNIC portal's live list is not
    judged this way: it drops a tender when bidding closes)."""
    from infra_tracker import tender_export
    corp = next(p for p in m.with_corp_pages(load_portals()).portals.values() if isinstance(p, m.CorpPortal))
    gep = load_portals().portals["cppp"]
    assert tender_export.site_closed(corp, "2024-03-21T18:00", "2026-12-05T04:43:51+00:00")
    assert not tender_export.site_closed(corp, "2026-12-05T18:00", "2026-12-05T04:43:51+00:00")
    assert not tender_export.site_closed(gep, "2024-03-21T18:00", "2026-12-05T04:43:51+00:00")


MPMRCL_AWARDED = "https://mpmetrorail.com/awarded-tenders"


def test_mpmrcl_awards_dates_no_letters_fetched(meng, cat):
    """MP Metro's awarded-tenders table (the real config): letter-of-award dates, a title the page prints twice read
    once, and none of the letters (PDFs under /uploads/, robots-disallowed) ever requested."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nDisallow: /uploads/\nDisallow: /api/\nDisallow: /manage/\n")
        if url == MPMRCL_AWARDED:
            return httpx.Response(200, text=fx("metro_mpmrcl_awarded.html"), headers={"content-type": "text/html"})
        return httpx.Response(404, text="not found")

    res = m.crawl(meng, {"corps": ["mpmrcl"]}, log=lambda *a: None, transport=httpx.MockTransport(handler),
                  sleep=lambda s: None, rules=load_portals().rules, cat=cat)
    assert res["corps"]["mpmrcl"]["status"] == "works", res
    assert calls == ["https://mpmetrorail.com/robots.txt", MPMRCL_AWARDED]
    with meng.connect() as conn:
        aw = [f for f in ms.load_facts(conn) if f["field"] == "award"]
    assert len(aw) == 5 and all(f["verified"] for f in aw)
    by_ref = {f["value"]["ref_no"]: f for f in aw}
    noise = by_ref["2192/MPMRCL/2025/Package BHIN-22R"]
    assert noise["as_of"] == "2026-03-17" and noise["value"]["nit_date"] == "2025-09-09"
    assert noise["value"]["text"].count("Noise & Vibration") == 1
    assert by_ref["197/MPMRCL/2022/Package BH&IN-03A"]["value"].get("date") is None  # the page prints no award date
    assert not any("/uploads/" in str(f["value"]) for f in aw)
