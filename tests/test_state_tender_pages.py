"""State departments' own tender pages (sources/state_tender_pages.py): table parsing (Chhattisgarh PWD's road works
list, APCRDA's notices and awarded works), the crawl into tenders / versions / events / costs / award_items, delisting,
refusals, privacy (no phone number, e-mail or individual's name stored), the classifier's Hindi words, and the citizen
tender export (rows, portals, detail files). Offline: trimmed copies of the real pages (tests/fixtures/site_*.html, with
a few synthetic rows marked in the fixture), an httpx MockTransport, no LLM."""

from __future__ import annotations

import gzip
import json
import re
from datetime import date, datetime, timedelta, timezone
from itertools import count
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from infra_tracker import db
from infra_tracker.sources import award_store as S
from infra_tracker.sources import state_tender_pages as m
from infra_tracker.sources.gepnic import load_portals
from infra_tracker.tender_class import sector, simple_kind

FIX = Path(__file__).parent / "fixtures"
CG = "https://pwd.cg.nic.in/TenderNIT/NitRoad.aspx"
AP = "https://crda.ap.gov.in/apcrdav2/views/NotificationsView.aspx"
CONTACT = re.compile(r"9876543210|@example\.com")


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


@pytest.fixture
def cg_day(monkeypatch):
    """The crawler stamps what it reads with db.now_iso(). The saved CGPWD page lists closing days from 10-Dec-2026,
    so read it as of 5-Dec-2026 (the export's day below), not the day the tests run: from 11-Dec its rows had passed
    their closing day and were stored closed. The clock still moves a second a call, so a second crawl is later."""
    t0, n = datetime(2026, 12, 5, 6, 0, tzinfo=timezone.utc), count()
    monkeypatch.setattr(m.db, "now_iso", lambda: (t0 + timedelta(seconds=next(n))).isoformat())


@pytest.fixture(scope="module")
def cfg():
    return m.load_config()  # the real config/state_tender_pages.toml


def _transport(pages: dict[str, object], seen: list[str] | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if seen is not None:
            seen.append(url)
        if url.endswith("/robots.txt"):
            return httpx.Response(404, text="not found")  # no robots.txt: everything allowed
        v = pages.get(url)
        if isinstance(v, int):
            return httpx.Response(v, text="refused")
        if isinstance(v, str):
            return httpx.Response(200, text=v, headers={"content-type": "text/html; charset=utf-8"})
        return httpx.Response(404, text="not found")
    return httpx.MockTransport(handler)


def _crawl(engine, pages, sites=None, seen=None, config_path=None):
    return m.crawl(engine, {"sites": sites}, log=lambda *a: None, transport=_transport(pages, seen),
                   sleep=lambda s: None, rules=load_portals().rules, config_path=config_path)


def _tenders(engine, source):
    with engine.connect() as conn:
        return {t.tender_id: t for t in conn.execute(select(db.tenders).where(db.tenders.c.source == source))}


# --- configuration ---------------------------------------------------------------------------------------------------

def test_config_sites_and_verdicts(cfg):
    assert {k for k, s in cfg.sites.items() if s.enabled} == {"cgpwd", "apcrda", "nhai_web", "nhidcl_web", "nhsrcl_web",
                                                              "rvnl_web", "kride_web", "rites_web", "kppp", "cmrl_web",
                                                              "hridc_web", "brpnnl_web", "msrdc_web"}
    assert cfg.sites["bsrdcl"].status == "empty" and cfg.sites["arunachalipr"].enabled is False
    # the registry that pointed us to each state page; the central agencies' pages from the survey of 09-Dec-2026,
    # Karnataka's KPPP from that of 10-Dec-2026
    assert all("Hisaab" in s.via or s.via.startswith(("survey 2026-12-09", "survey 2026-12-10", "survey 2026-12-17"))
               for s in cfg.sites.values())
    assert all("Hisaab" in cfg.sites[k].via for k in ("cgpwd", "apcrda", "bsrdcl", "arunachalipr"))
    assert {k for k, s in cfg.sites.items() if s.central and s.enabled} == {"nhai_web", "nhidcl_web", "nhsrcl_web",
                                                                            "rvnl_web", "kride_web", "rites_web"}
    assert cfg.sites["dfccil"].status == "robots" and not cfg.sites["dfccil"].enabled  # dropped sites keep the reason
    assert cfg.sites["krdcl"].status == "stale" and cfg.sites["krdcl"].site == "https://krdcl.in"
    assert cfg.sites["hsrdc"].status == "links_out" and cfg.sites["kship"].status == "links_out"
    ap = cfg.sites["apcrda"]
    assert [p.kind for p in ap.pages] == ["live", "awarded"] and ap.pages[0].url == ap.pages[1].url
    assert cfg.defaults["min_interval"] >= 2


def test_config_rejects_bad_entries():
    base = {"key": "x1", "name": "X", "site": "https://x.example", "org": "X PWD", "state": "Goa"}
    with pytest.raises(ValueError, match="needs column"):
        m.parse_config({"site": [{**base, "pages": [{"kind": "live", "url": "https://x.example/a",
                                                     "ref": "{nit_no}", "columns": {"title": "work"}}]}]})
    with pytest.raises(ValueError, match="unknown column"):
        m.parse_config({"site": [{**base, "pages": [{"kind": "live", "url": "https://x.example/a",
                                                     "columns": {"title": "work", "ref": "no", "phone": "mobile"}}]}]})
    with pytest.raises(ValueError, match="contractor"):
        m.parse_config({"site": [{**base, "pages": [{"kind": "awarded", "url": "https://x.example/a",
                                                     "columns": {"title": "work", "ref": "no"}}]}]})
    with pytest.raises(ValueError, match="org, state and pages"):
        m.parse_config({"site": [{"key": "x2", "name": "X", "site": "https://x.example"}]})


# --- parsing ---------------------------------------------------------------------------------------------------------

def test_cgpwd_rows(cfg):
    page = cfg.sites["cgpwd"].pages[0]
    vals, table = m.read_table(fx("site_cgpwd_nitroad.html"), page)
    assert table and len(vals) == 5
    rows = [m.live_row(v, page) for v in vals]
    r = rows[0]
    assert (r["ref"], m.native_id(r["ident"])) == ("NIT 4 / T0073", "vidhansabha-div-raipur-4-t0073")
    assert (r["cost_inr"], r["cost_text"], r["cost_from"]) == (848000, "8.48", "cost column")  # PAC in lakh
    assert (r["sale_to"], r["closing_at"], r["opening_at"], r["published_at"]) == (
        "2026-12-10", "2026-12-17", "2026-12-21", None)  # the list prints no published date
    assert (r["period_days"], r["period_text"], r["tenderer_class"], r["unit"]) == (None, "0-S", "URS-D",
                                                                                  "Vidhansabha Div Raipur")
    hindi = rows[2]
    assert hindi["title"].startswith("चारामा-किशनपुरी मार्ग") and (hindi["period_days"], hindi["period_text"]) == (60, "2 months")
    assert m.native_id(rows[4]["ident"]) == "e-m-division-durg-14-t0131"
    # the same tender number in two divisions stays two tenders
    assert m.native_id("E/M Division Durg-14-T0132") != m.native_id("E/M Division Nawa Raipur-42-T0132")


def test_apcrda_rows(cfg):
    live, awarded = cfg.sites["apcrda"].pages
    vals, _ = m.read_table(fx("site_apcrda_notifications.html"), live)
    rows = [m.live_row(v, live) for v in vals]
    assert [r["ref"] for r in rows][:2] == ["66/MAU61-ADMN0STG(OTH)/11/2026-STG", "38/MAU61-USI0HB(OTH)/206/2026-CEAG"]
    road = rows[2]
    assert (road["unit"], road["published_at"], road["closing_at"]) == ("Infrastructure-I & T & T", "2026-12-01",
                                                                        "2026-12-22")
    assert (road["cost_inr"], road["cost_from"]) == (245000000, "description")
    assert rows[3]["cost_inr"] == 9900000  # "Estimate for Rs.99.00 lakhs"
    avals, _ = m.read_table(fx("site_apcrda_notifications.html"), awarded)
    aw = [m.award_row(v, awarded) for v in avals]
    assert [a["ref"] for a in aw] == ["777554", "777436", "786631", "786631", "799001", "799730"]
    assert aw[0]["contractor"] == "M/s. NCC LIMITED"
    assert aw[4]["contractor"] == "individual (name not stored)"  # an honorific and no firm word


def test_money_period_and_ids():
    assert m.parse_cost("10.00", "lakh") == (1000000, "10.00")
    assert m.parse_cost("0.00", "lakh") == (None, None) and m.parse_cost("NA", "lakh") == (None, None)
    assert m.parse_cost("Rs. 4.5 crore")[0] == 45000000
    assert m.title_estimate("Repair of road – Estimate Cost Rs.4,77,00,000/-") == (47700000, "Rs.4,77,00,000")
    assert m.title_estimate("Supply of 4 vehicles for 2 years") == (None, None)
    assert m.parse_period("01-15") == (45, "1 month 15 days") and m.parse_period("00-00") == (None, "00-00")
    assert m.native_id("चारामा मार्ग").startswith("t-")
    rows = [{"ident": "D-1-T1", "title": "Road A"}, {"ident": "D-1-T1", "title": "Road A"},
            {"ident": "D-1-T1", "title": "Road B"}]
    out = m.dedupe(rows)
    assert len(out) == 2 and len({m.native_id(r["ident"]) for r in out}) == 2


def test_corrigenda_of_takes_dotted_corr_labels():
    labels = ["Notice Inviting Tender", "Corr. 1", "Corr.-2", "Corr 3", "Corr-4", "Corr_5", "corr", "Corridor 1"]
    assert [c["title"] for c in m.corrigenda_of(labels)] == ["Corr. 1", "Corr.-2", "Corr 3", "Corr-4", "Corr_5", "corr"]


def test_classifier_reads_hindi_titles():
    assert sector("चारामा-किशनपुरी मार्ग (चारामा-कोरर ) के किमी 2/2 मे जंकसन इमपरोवमेंट कार्य ।") == "road"
    assert sector("लोनिवि(भ/स) उपसंभाग- कांकेर अंतर्गत विभिन्न मार्गों मे सीसी पैच रिपेयर कार्य ।") == "road"
    assert sector("ग्राम X में पुल निर्माण कार्य") == "bridge"
    assert sector("पुलिस थाना भवन निर्माण") == "non_transport"  # police, not a bridge
    assert sector("Development of District Cooling System for Business Entities along Seed Access Road") == "non_transport"
    assert simple_kind("ग्राम X में पुल निर्माण कार्य") == "works"


# --- crawl -----------------------------------------------------------------------------------------------------------

def test_crawl_cgpwd(engine, tmp_path, cg_day):
    seen: list[str] = []
    res = _crawl(engine, {CG: fx("site_cgpwd_nitroad.html")}, sites=["cgpwd"], seen=seen)
    assert res["sites"]["cgpwd"]["status"] == "works", res
    assert seen.count(CG) == 1 and not any("apcrda" in u or "crda" in u for u in seen)
    ts = _tenders(engine, "cgpwd")
    assert len(ts) == 5 and all(t.status == "live" for t in ts.values())
    t = ts["cgpwd:division-kanker-5-t0026"]
    d = json.loads(t.detail)
    assert t.org_chain == "Public Works Department, Chhattisgarh||Division Kanker" and t.ref_no == "NIT 5 / T0026"
    assert (d["source_kind"], d["tender_value"], d["sale_to"], d["period_days"]) == ("site", 653000, "2026-12-04", 60)
    with engine.connect() as conn:
        meta = {r.tender_id: r for r in conn.execute(select(db.tender_meta).where(db.tender_meta.c.portal == "cgpwd"))}
        costs = conn.execute(select(db.costs).where(db.costs.c.item_id == t.tender_id)).mappings().all()
        evs = {e.event_type for e in conn.execute(select(db.events).where(db.events.c.item_id == t.tender_id))}
        st = conn.execute(select(db.portal_status).where(db.portal_status.c.portal == "cgpwd")).first()
    assert meta[t.tender_id].sector == "road" and meta[t.tender_id].state == "Chhattisgarh"
    assert meta["cgpwd:div-sukma-6-t0050"].sector == "non_transport"  # petty supply: kept, counted, not listed
    assert {r.org_decision for r in meta.values()} == {"include"}  # a PWD (config/portals.toml rule "pwd")
    assert len(costs) == 1 and costs[0]["cost_kind"] == "tender_estimate" and costs[0]["amount_inr"] == 653000
    assert costs[0]["source_url"] == CG and "PAC 6.53" in costs[0]["evidence"]
    assert {"bid_due_current", "bid_opening_current", "period_of_work"} <= evs
    assert (st.status, st.tenders_total, st.tenders_selected, st.last_ok_at is not None) == ("open", 5, 5, True)
    # only the cleaned table reaches the raw store
    raws = list((tmp_path / "raw" / "cgpwd").rglob("*.html.gz"))
    assert len(raws) == 1 and b"GridView1" in gzip.decompress(raws[0].read_bytes())


def test_crawl_again_detects_moves_and_delists(engine, cg_day):
    html = fx("site_cgpwd_nitroad.html")
    _crawl(engine, {CG: html}, sites=["cgpwd"])
    # next day: Kondagaon's due date moved a week; Durg's row is gone
    moved = html.replace('lblDistDT">22/12/2026', 'lblDistDT">29/12/2026')
    assert moved != html
    gone = re.sub(r'(?s)<tr bgcolor="#FFF7E7">(?:(?!</tr>).)*E/M Division Durg.*?</tr>', "", moved)
    res = _crawl(engine, {CG: gone}, sites=["cgpwd"])
    c = res["sites"]["cgpwd"]["counts"]
    assert (c["listed"], c["new_tenders"], c["delisted"]) == (4, 0, 1)
    ts = _tenders(engine, "cgpwd")
    assert ts["cgpwd:e-m-division-durg-14-t0131"].status == "not_listed"
    assert ts["cgpwd:division-kondagaon-7-t0049"].closing_at == "2026-12-29"
    with engine.connect() as conn:
        evs = [e for e in conn.execute(select(db.events).where(db.events.c.source == "cgpwd"))]
    ext = [e for e in evs if e.item_id == "cgpwd:division-kondagaon-7-t0049" and "extended" in (e.title or "").lower()]
    assert ext, [e.title for e in evs if e.item_id.endswith("t0049")]
    assert any(e.event_type == "tender_delisted" and e.item_id.endswith("durg-14-t0131") for e in evs)
    # a page that is not the list (maintenance notice, error page) delists nothing and is not a read
    def last_ok():
        with engine.connect() as conn:
            return conn.execute(select(db.portal_status.c.last_ok_at).where(db.portal_status.c.portal == "cgpwd")).scalar()
    with engine.begin() as conn:
        conn.execute(db.portal_status.update().where(db.portal_status.c.portal == "cgpwd").values(
            last_ok_at="2026-12-01T00:00:00+00:00"))
    before = last_ok()
    res = _crawl(engine, {CG: "<html><body>Site under maintenance</body></html>"}, sites=["cgpwd"])
    assert res["sites"]["cgpwd"]["status"] == "partial" and last_ok() == before
    assert sum(t.status == "live" for t in _tenders(engine, "cgpwd").values()) == 4
    # the list page with no table (every notice closed): an empty list, every live row delisted
    empty = re.sub(r"(?s)<table cellspacing.*?</table>", "", html)
    assert 'id="GridView1"' not in empty
    res = _crawl(engine, {CG: empty}, sites=["cgpwd"])
    assert res["sites"]["cgpwd"]["status"] == "works"
    assert all(t.status == "not_listed" for t in _tenders(engine, "cgpwd").values())


def test_crawl_apcrda_keeps_transport_and_stores_awards(engine, tmp_path):
    seen: list[str] = []
    res = _crawl(engine, {AP: fx("site_apcrda_notifications.html")}, sites=["apcrda"], seen=seen)
    r = res["sites"]["apcrda"]
    assert r["status"] == "works", res
    assert seen.count(AP) == 1  # one page for both tables
    assert (r["counts"]["listed"], r["counts"]["kept"], r["counts"]["not_transport_dropped"]) == (4, 1, 3)
    ts = _tenders(engine, "apcrda")
    assert list(ts) == ["apcrda:12-mau61-inf0rd-oth-7-2026-se"]  # transport_only: the road notice only
    t = next(iter(ts.values()))
    assert json.loads(t.detail)["tender_value"] == 245000000 and t.org_chain.endswith("||Infrastructure-I & T & T")
    with engine.connect() as conn:
        items = conn.execute(select(S.award_items).where(S.award_items.c.source == "apcrda")).mappings().all()
        docs = conn.execute(select(S.award_documents).where(S.award_documents.c.source == "apcrda")).mappings().all()
        meta = conn.execute(select(db.tender_meta).where(db.tender_meta.c.tender_id == t.tender_id)).first()
    assert meta.org_decision == "transport_only" and meta.sector == "road"
    assert len(docs) == 1 and len(items) == 5  # the repeated Assembly row once
    by_ref = {json.loads(i["data"])["tender_id"]: i for i in items}
    assert by_ref["777436"]["contractor"] == "M/s BSR Infratech India Limited" and by_ref["777436"]["event_type"] == "award"
    assert all(i["link_status"] == "unlinked" and "Amaravati" in i["unlinked_reason"] for i in items)
    assert all(i["quote_verified"] for i in items)
    assert by_ref["799001"]["contractor"] == "individual (name not stored)"
    stored = json.dumps([dict(i) for i in items], default=str) + json.dumps([dict(d) for d in docs], default=str)
    assert "Ramesh" not in stored
    raws = [gzip.decompress(p.read_bytes()).decode() for p in (tmp_path / "raw" / "apcrda").rglob("*.gz")]
    assert len(raws) == 2 and not any(CONTACT.search(x) for x in raws)  # tables only: not the helpdesk modal
    assert not any("Ramesh" in x for x in raws if "gvAwardedWorks" not in x)
    # awards are kept when a later page lists fewer (an award once listed stays true)
    fewer = re.sub(r"(?s)<tr>\s*<td>6</td>.*?</tr>", "", fx("site_apcrda_notifications.html"))
    _crawl(engine, {AP: fewer}, sites=["apcrda"])
    with engine.connect() as conn:
        assert conn.execute(select(S.award_items).where(S.award_items.c.source == "apcrda")).fetchall().__len__() == 5


def test_refusals_stop_the_site(engine):
    res = _crawl(engine, {CG: 403}, sites=["cgpwd"])
    assert res["sites"]["cgpwd"]["status"] == "blocked"
    with engine.connect() as conn:
        assert conn.execute(select(db.portal_status.c.status).where(db.portal_status.c.portal == "cgpwd")).scalar() == "blocked"

    def robots(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nDisallow: /TenderNIT/\n")
        raise AssertionError(f"fetched {request.url} against robots.txt")
    res = m.crawl(engine, {"sites": ["cgpwd"]}, log=lambda *a: None, transport=httpx.MockTransport(robots),
                  sleep=lambda s: None, rules=load_portals().rules)
    assert res["sites"]["cgpwd"]["status"] == "blocked" and "robots" in res["sites"]["cgpwd"]["detail"]


def test_disabled_sites_are_never_fetched(engine):
    def boom(request):
        raise AssertionError(f"fetched {request.url}")
    res = m.crawl(engine, {"sites": ["bsrdcl", "arunachalipr"]}, log=lambda *a: None, transport=httpx.MockTransport(boom),
                  sleep=lambda s: None, rules=load_portals().rules)
    assert {r["status"] for r in res["sites"].values()} == {"skipped"}


# --- export ----------------------------------------------------------------------------------------------------------

def test_export_lists_the_sites_tenders(engine, cg_day):
    from infra_tracker import costs, tender_export
    from infra_tracker.sources import sh_tenders

    _crawl(engine, {CG: fx("site_cgpwd_nitroad.html"), AP: fx("site_apcrda_notifications.html")})
    # the derived-costs step leaves a site's own published estimate (its wording and page) alone
    costs.derive_tender_costs(engine)
    with engine.connect() as conn:
        c = conn.execute(select(db.costs).where(db.costs.c.item_id == "cgpwd:division-kanker-5-t0026")).mappings().all()
    assert len(c) == 1 and c[0]["source_url"] == CG and c[0]["extractor"] == "rule"
    assert costs.tender_source_url("cgpwd") == CG
    assert sh_tenders.portal_states()["cgpwd"] == "Chhattisgarh"

    files = tender_export.build(engine, today=date(2026, 12, 5))
    idx = files["tenders/index.json"]
    portals = {p["key"]: p for p in idx["portals"]}
    assert portals["cgpwd"]["url"] == CG and portals["cgpwd"]["status"] == "open" and portals["cgpwd"]["tenders"] == 4
    assert portals["apcrda"]["tenders"] == 1
    assert "cgpwd" not in tender_export.gepnic_keys(tender_export._portals())  # never counted as a portal outage
    cg = files["tenders/chhattisgarh.json"]
    rows = {r["id"]: r for r in cg["rows"]}
    assert set(rows) == {"cgpwd-vidhansabha-div-raipur-4-t0073", "cgpwd-division-kanker-5-t0026",
                         "cgpwd-division-kondagaon-7-t0049", "cgpwd-e-m-division-durg-14-t0131"}  # supply not listed
    r = rows["cgpwd-division-kanker-5-t0026"]
    assert (r["portal"], r["sector"], r["est_cost_inr"], r["est_cost_is_estimate"], r["url"]) == (
        "cgpwd", "road", 653000, False, CG)
    det = files["tenders/d/cgpwd-division-kanker-5-t0026.json"]
    assert (det["source"], det["ref"], det["page"], det["docs"]) == ("site", "NIT 5 / T0026", CG, [])
    assert det["dates"] == {"docs_to": "2026-12-04", "bids_to": "2026-12-10", "open": "2026-12-11"}
    assert det["org_chain"] == ["Public Works Department, Chhattisgarh", "Division Kanker"] and "office" not in det["where"]
    assert det["terms"] == {"period_days": 60, "tenderer_class": "URS-D"}
    assert det["money"] == {"value": 653000, "value_basis": "tender_value"}
    ap = files["tenders/andhra-pradesh.json"]
    assert [x["portal"] for x in ap["rows"]] == ["apcrda"] and ap["rows"][0]["est_cost_inr"] == 245000000


def test_every_enabled_source_has_a_site_label():
    """The site names a tender's source from app/src/lib/tender-portals.ts; a source missing there shows as
    "<ID> eProcurement" with a GePNIC "Search ID" hint (10 Dec 2026: RITES and KPPP rows did)."""
    import re
    import tomllib
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    ts = (root / "app" / "src" / "lib" / "tender-portals.ts").read_text(encoding="utf-8")
    labels = set(re.findall(r"^\s*([a-z_]+):\s*'", ts.split("export const OWN_PAGE")[0], re.M))
    own = set(re.findall(r"'([a-z_]+)'", ts.split("export const OWN_PAGE")[1]))
    keys = set()
    for name, table in (("state_tender_pages.toml", "site"), ("metro_tender_pages.toml", "corp_tender_page")):
        cfg = tomllib.loads((root / "config" / name).read_text(encoding="utf-8"))
        rows = [s for s in cfg.get(table, []) if s.get("enabled", True)]
        assert rows, (name, table)
        keys |= {s["key"] for s in rows}
    assert keys <= labels, sorted(keys - labels)
    assert keys <= own, sorted(keys - own)
