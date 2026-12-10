"""The central agencies' own tender lists (sources/state_tender_pages.py readers, since 09-Dec-2026, when the GePNIC
portals put a captcha in front of every list): NHAI's JSON list and detail calls, NHIDCL's table and tender pages,
NHSRCL's tender items, RVNL's JSON, K-RIDE's table with its documents in continuation rows, RITES's DataTables JSON,
and Karnataka's KPPP search (since 10-Dec-2026: every department, each row's org its own). Parsing, the crawl into
tenders / versions / events (corrigenda by name), privacy (RVNL's contact fields never stored), the twin of a tender
held from CPPP / GePNIC (`same_as`, the export lists the agency's copy), and politeness (one identity, >= 2.5 s per
host, the captcha-free calls only, no token). Offline: trimmed copies of the real answers of 09/10-Dec-2026
(tests/fixtures/site_*; RVNL's names, e-mail addresses and phone numbers replaced by synthetic ones, and synthetic
contact fields added to one KPPP row), an httpx MockTransport, a fixed clock."""

from __future__ import annotations

import gzip
import json
import re
from datetime import date
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from infra_tracker import db
from infra_tracker.sources import state_tender_pages as m
from infra_tracker.sources.gepnic import load_portals

FIX = Path(__file__).parent / "fixtures"
NHAI_LIST = "https://nhai.gov.in/nhai/api/tenderlist"
NHAI_DETAIL = "https://nhai.gov.in/nhai/api/tenderdetail"
NHIDCL = "https://www.nhidcl.com/en/tender"
NHIDCL_TENDER = "https://www.nhidcl.com/en/tender/construction-4-lane-highway-baihata-chariali-ch-0000-near-guwahati-tezpur-ch-150971"
NHSRCL = "https://www.nhsrcl.in/active-tender"
RVNL = "https://rvnl.org/RVNL_cms/frontend/getActiveTenders/en"
KRIDE = "https://kride.in/tender/"
RITES = "https://www.rites.com/Home/GetTenderForPublic"
KPPP_API = "https://kppp.karnataka.gov.in/supplier-registration-service/v1/api/portal-service"
KPPP_WORKS, KPPP_SERVICES = f"{KPPP_API}/works/search-eproc-tenders", f"{KPPP_API}/services/search-eproc-tenders"
NOW = "2026-12-09T03:00:00+00:00"  # the day of the survey (08:30 IST)
PERSONAL = re.compile(r"9876543210|example\.com|Example Person|Example Uploader|192\.0\.2\.")


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def cfg():
    return m.load_config()


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(db, "now_iso", lambda: NOW)


class Agencies:
    """Serves the saved answers; records every request (method, URL, form fields, headers)."""

    def __init__(self, detail_status: int = 200):
        self.calls: list[tuple[str, str, dict]] = []
        self.detail_status = detail_status
        self.kride = fx("site_kride_tenders.html")
        self.kppp = json.loads(fx("site_kppp_search.json"))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        from urllib.parse import parse_qs

        url = str(request.url)
        form = {}
        if request.method == "POST":
            body = request.read().decode()
            if "multipart/form-data" in (request.headers.get("content-type") or ""):
                form = dict(re.findall(r'name="([^"]+)"\r\n\r\n([^\r]*)\r\n', body))
            elif (request.headers.get("content-type") or "").startswith("application/json"):
                form = json.loads(body)
            else:
                form = {k: v[0] for k, v in parse_qs(body, keep_blank_values=True).items()}
        self.calls.append((request.method, url, form))
        assert request.headers["user-agent"] == "infra-tracker/0.1" and "referer" not in request.headers
        if url.endswith("/robots.txt"):
            return httpx.Response(404, text="")
        if url == NHAI_LIST:
            assert form.get("captcha_page") == "0" and form.get("verification") == ""  # the list as the page loads it
            return httpx.Response(200, text=fx("site_nhai_tenderlist.json"), headers={"content-type": "application/json"})
        if url == RITES:
            assert form.get("columns[1][data]") == "tenderId" and form.get("order[0][column]") == "1"
            return httpx.Response(200, text=fx("site_rites_tenders.json"), headers={"content-type": "application/json"})
        base, _, query = url.partition("?")
        if base in (KPPP_WORKS, KPPP_SERVICES):
            # the search as the Live Tenders page sends it: every department and tender type, no token, no session
            assert "authorization" not in request.headers and "cookie" not in request.headers
            assert form["status"] == "PUBLISHED" and form["deptId"] is None and form["tenderType"] is None
            cat = "works" if base == KPPP_WORKS else "services"
            assert form["category"] == cat.upper() and ("workCategoryId" in form) == (cat == "works")
            q = {k: v[0] for k, v in parse_qs(query).items()}
            assert q["order-by-tender-publish"] == "true"
            rows, n, size = self.kppp[cat], int(q["page"]), int(q["size"])
            return httpx.Response(200, json=rows[n * size:(n + 1) * size], headers={"X-Total-Count": str(len(rows))})
        if url == NHAI_DETAIL:
            return httpx.Response(self.detail_status, text=fx("site_nhai_tenderdetail.json"),
                                  headers={"content-type": "application/json"})
        pages = {NHIDCL: fx("site_nhidcl_tenders.html"), NHIDCL_TENDER: fx("site_nhidcl_tender_detail.html"),
                 NHSRCL: fx("site_nhsrcl_active.html"), KRIDE: self.kride}
        if url in pages:
            return httpx.Response(200, text=pages[url], headers={"content-type": "text/html; charset=utf-8"})
        if url == RVNL:
            return httpx.Response(200, text=fx("site_rvnl_active.json"), headers={"content-type": "application/json"})
        if url.startswith("https://www.nhidcl.com/en/tender/"):
            return httpx.Response(200, text="<html><body><table><tr><th>Descriptions</th></tr></table></body></html>",
                                  headers={"content-type": "text/html"})
        return httpx.Response(404, text="not found")


def _crawl(engine, mock, sites, waits=None):
    return m.crawl(engine, {"sites": sites}, log=lambda *a: None, transport=httpx.MockTransport(mock),
                   sleep=(waits.append if waits is not None else (lambda s: None)), rules=load_portals().rules)


def _tenders(engine, source):
    with engine.connect() as conn:
        return {t.tender_id: t for t in conn.execute(select(db.tenders).where(db.tenders.c.source == source))}


def _hold(engine, tid: str, source: str, org: str, ref: str, title: str) -> None:
    """A tender as the GePNIC crawl stored it on 28-Nov-2026 (frozen since the captcha)."""
    with engine.begin() as conn:
        conn.execute(db.tenders.insert().values(tender_id=tid, source=source, org=org, org_chain=org, ref_no=ref,
                                                title=title, status="live", closing_at="2026-12-22",
                                                first_seen_at="2026-11-20T01:00:00+00:00",
                                                last_seen_at="2026-11-28T01:00:00+00:00", current_version=1))
        conn.execute(db.tender_meta.insert().values(tender_id=tid, portal=source.removeprefix("gepnic_"),
                                                    native_id=tid.split(":")[-1], org_decision="include",
                                                    sector="road", kind="works", state="Punjab"))


# --- configuration ---------------------------------------------------------------------------------------------------

def test_config_central_agencies(cfg):
    nhai, nhidcl = cfg.sites["nhai_web"], cfg.sites["nhidcl_web"]
    assert nhai.central and nhai.state is None and nhai.org == "National Highways Authority of India"
    p = nhai.pages[0]
    assert (p.reader, p.ident, p.detail, p.per_page) == ("nhai_api", "{node}", "nhai_api", 50)
    assert nhidcl.tls == "pinned" and nhidcl.pages[0].detail == "nhidcl_page"
    assert cfg.sites["rites_web"].tls == "pinned" and cfg.sites["rites_web"].pages[0].per_page == 100
    assert cfg.defaults["min_interval"] >= 2.5
    assert {s.pages[0].reader for k, s in cfg.sites.items() if s.central and s.enabled} == {
        "nhai_api", "table", "nhsrcl_list", "rvnl_api", "rites_api"}
    portals = m.site_portals()
    assert portals["nhai_web"].state is None and portals["nhai_web"].org_page == NHAI_LIST
    assert m.site_states()["kride_web"] == ""
    with pytest.raises(ValueError, match="unknown reader"):
        m.parse_config({"site": [{"key": "x1", "name": "X", "site": "https://x", "org": "X", "central": True,
                                  "pages": [{"kind": "live", "url": "https://x/a", "reader": "scrape_all"}]}]})
    with pytest.raises(ValueError, match="org, state and pages"):
        m.parse_config({"site": [{"key": "x2", "name": "X", "site": "https://x", "org": "X",
                                  "pages": [{"kind": "live", "url": "https://x/a", "reader": "rvnl_api",
                                             "ident": "{node}"}]}]})
    with pytest.raises(ValueError, match="needs column"):  # a reader's template may only name the reader's fields
        m.parse_config({"site": [{"key": "x3", "name": "X", "site": "https://x", "org": "X", "central": True,
                                  "pages": [{"kind": "live", "url": "https://x/a", "reader": "nhsrcl_list",
                                             "ident": "{node}"}]}]})


# --- parsing ---------------------------------------------------------------------------------------------------------

def test_nhai_list_and_detail(cfg):
    page = cfg.sites["nhai_web"].pages[0]
    rows = m.nhai_rows(json.loads(fx("site_nhai_tenderlist.json")))
    assert [r["node"] for r in rows] == ["59357", "59348", "59103", "59104"]
    r = m.live_row(rows[0], page)
    assert (r["ident"], r["ref"], r["published_at"], r["closing_at"], r["opening_at"]) == (
        "59357", "NHAI/RO-CHD/2026-2027/BTD/31", "2026-12-07", "2026-12-22", "2026-12-23")  # 05:30 artefact dropped
    assert r["url"] == "https://nhai.gov.in/#/tender-detail/NTkzNTc=" and r["cost_inr"] is None  # no value listed
    d = m.nhai_detail(json.loads(fx("site_nhai_tenderdetail.json")))
    assert d["published_at"] == "2026-12-07" and "Corrigendum-1 (date extension)" in d["corrigenda"]
    assert m.corrigenda_of(d["corrigenda"]) == [{"type": "Date", "title": "Corrigendum-1 (date extension)"}]  # not NIT


def test_rvnl_rows_read_only_the_whitelisted_fields(cfg):
    page = cfg.sites["rvnl_web"].pages[0]
    rows = m.rvnl_rows(json.loads(fx("site_rvnl_active.json")))
    assert len(rows) == 2 and not PERSONAL.search(json.dumps(rows))
    a, b = (m.live_row(v, page) for v in rows)
    assert (a["ident"], a["published_at"], a["sale_to"], a["closing_at"], a["closing_from"]) == (
        "20260069", "2026-12-04", "2026-12-17", "2026-12-18", "the notice")  # "Dead-line ... 18/12 / 2026"
    assert (a["cost_inr"], a["cost_text"], a["cost_from"], a["category"]) == (82767186, "₹ 8,27,67,186", "notice",
                                                                             "Works Contract")
    assert a["title"].startswith("(i) Modification of 132KV Transmission lines")
    assert (b["closing_at"], b["cost_inr"]) == ("2026-12-22", None)  # "submitted ... before11.00 hrs. on 22/12/2026"
    assert b["title"].startswith("CONSTRUCTION OF VIADUCT (V2)")


def test_nhsrcl_active_tab_only(cfg):
    page = cfg.sites["nhsrcl_web"].pages[0]
    rows, is_list = m.nhsrcl_rows(fx("site_nhsrcl_active.html"))
    assert is_list and [r["ref"] for r in rows] == ["NHSRCL/CO/OM/OC.PHASE1/2026/16", "NHSRCL/HQ/TSM/Services/T0001"]
    r = m.live_row(rows[0], page)
    assert (r["title"], r["published_at"], r["closing_at"]) == (
        "Operations Consultancy for Mumbai-Ahmedabad High-Speed Rail (MAHSR)", "2026-10-24", "2026-12-21T15:00")
    assert [c["title"] for c in r["corrigenda"]] == ["Addendum-1", "Addendum-2"]  # NIT and EQC are not corrigenda
    assert "Example Consultants" not in json.dumps(rows)  # the awarded tab is not read
    assert m.nhsrcl_rows("<html><body>Service Unavailable</body></html>") == ([], False)


def test_nhidcl_table_and_tender_page(cfg):
    page = cfg.sites["nhidcl_web"].pages[0]
    vals, table = m.read_table(fx("site_nhidcl_tenders.html"), page)
    rows = [m.live_row(v, page) for v in vals]
    assert table and len(rows) == 3
    assam = rows[0]
    assert (assam["ref"], assam["tender_no"], assam["state"], assam["closing_at"], assam["url"]) == (
        "2026_NHIDC_921000_1", "2026_NHIDC_921000_1", "Assam", "2026-12-15T15:00", NHIDCL_TENDER)
    niq = rows[1]
    assert niq["ref"] == "" and niq["tender_no"] is None and niq["state"] == "Uttarakhand"  # an NIQ has no number
    assert m.native_id(niq["ident"]).startswith("niq-for-providing-and-installation")
    d = m.nhidcl_detail(fx("site_nhidcl_tender_detail.html"))
    assert d["published_at"] == "2026-08-06" and d["dates"]["Pre-Bid Meeting"] == ("2026-09-07", "2026-10-28")
    assert d["dates"]["Bid Due"] == ("2026-12-15", "2026-12-15")  # read though two <tr> are missing on the page
    assert [c["title"] for c in m.corrigenda_of(d["corrigenda"])] == ["Corrigendum-I", "Corrigendum-II",
                                                                      "Corrigendum-III"]


def test_kride_documents_in_continuation_rows(cfg):
    page = cfg.sites["kride_web"].pages[0]
    vals, table = m.read_table(fx("site_kride_tenders.html"), page)
    rows = {r["ref"]: r for r in (m.live_row(v, page) for v in vals)}
    assert list(rows) == ["Bi-RIDE/MANPOWER/2026", "KRIDE/DL/TrackLink/2026", "Bi-RIDE/BSTP/ST/C2C4/2026",
                          "BiRIDE/BSTP/CORRIDORDL/RC/2026"]
    man = rows["Bi-RIDE/MANPOWER/2026"]
    assert man["title"].startswith("Providing of Skilled Manpower") and not man["title"].startswith('"')
    # a last date printed before the publish date is not taken (kept as printed)
    assert (man["published_at"], man["closing_at"], man["closing_text"]) == ("2026-12-07", None, "06.01.2026")
    track = rows["KRIDE/DL/TrackLink/2026"]
    assert track["title"].startswith("Linking of BG track work") and track["closing_at"] == "2026-12-22"
    assert [c["title"] for c in rows["Bi-RIDE/BSTP/ST/C2C4/2026"]["corrigenda"]] == ["Corrigendum 1"]
    assert track["corrigenda"] == []


def test_rites_rows_and_pinned_tls(cfg):
    import ssl
    from infra_tracker.sources.nhidcl_status import ssl_context

    page = cfg.sites["rites_web"].pages[0]
    rows = m.rites_rows(json.loads(fx("site_rites_tenders.json")))
    assert len(rows) == 8 and not PERSONAL.search(json.dumps(rows))
    by_id = {r["node"]: m.live_row(r, page) for r in rows}
    # the four overseas partner EOIs (Europe 7576, the Americas 7577, SADC 7664, Central & West Africa 7698) parse
    # like any row and are told apart by their title (the English work description)
    overseas = ("7576", "7577", "7664", "7698")
    assert set(by_id) == {"7747", "7745", "7734", "7729", *overseas}
    assert all("Associate and Partner" in by_id[i]["title"] for i in overseas)
    ohe = by_id["7747"]
    assert (ohe["ref"], ohe["published_at"], ohe["closing_at"], ohe["opening_at"]) == (
        "RITES/PU/GHY/NFR/LMG-BPB/OHE/2026/01", "2026-12-09", "2026-12-30T15:00", "2026-12-31T15:30")
    assert (ohe["cost_inr"], ohe["cost_from"]) == (6541065, "API") and ohe["corrigenda"] == []
    bal = by_id["7729"]
    assert (bal["tender_no"], bal["published_at"], bal["cost_inr"]) == ("2026_RITES_298420_1", "2026-11-19", 268685535)
    assert [c["title"] for c in bal["corrigenda"]] == ["corr-1", "corr-2"]
    assert [c["title"] for c in by_id["7577"]["corrigenda"]] == ["Corr - 1", "corr-2", "corr-3"]
    assert [c["title"] for c in by_id["7745"]["corrigenda"]] == ["Bid Corrigendum"]
    assert by_id["7577"]["cost_inr"] is None  # "00" is no estimate
    ctx = ssl_context()
    assert not (ctx.verify_flags & ssl.VERIFY_X509_PARTIAL_CHAIN)


def test_config_kppp(cfg):
    s = cfg.sites["kppp"]
    assert (s.state, s.central, s.status) == ("Karnataka", False, "usable") and s.via.startswith("survey 2026-12-10")
    assert [(p.reader, p.url, p.per_page, p.ident) for p in s.pages] == [
        ("kppp_api", KPPP_WORKS, 500, "{ref}"), ("kppp_api", KPPP_SERVICES, 500, "{ref}")]
    portal = m.site_portals()["kppp"]  # the site's own org decisions reach the export's portal (reclassify) too
    assert [r.id for r in portal.include] == ["kppp:include"] and portal.include[0].sector == "road"
    assert {r.id for r in portal.exclude} == {"kppp:exclude"}
    assert m.site_states()["kppp"] == "Karnataka"


def test_kppp_rows_read_only_the_whitelisted_fields(cfg):
    page = cfg.sites["kppp"].pages[0]
    data = json.loads(fx("site_kppp_search.json"))
    rows = m.kppp_rows(data["works"]) + m.kppp_rows(data["services"])
    assert len(rows) == 16 and not PERSONAL.search(json.dumps(rows))  # the synthetic contact fields are never read
    assert {k for r in rows for k in r} == {"node", "ref", "title", "org", "unit", "category", "published", "closing",
                                            "cost", "_cost_label", "url"}
    by_ref = {r["ref"]: m.live_row(r, page) for r in rows}
    br = by_ref["PWD/2026-27/BG/WORK_INDENT40317/CALL-3"]
    assert (br["org"], br["unit"], br["category"]) == ("Public Works Department", "PWD Division Office Davanagere",
                                                       "Works")
    assert (br["published_at"], br["closing_at"], br["cost_inr"], br["cost_from"]) == (
        "2026-12-10T13:24", "2026-12-24T16:00", 57163075, "ECV")
    assert br["url"] == "https://kppp.karnataka.gov.in/#/portal/searchTender/live" and br["corrigenda"] == []
    assert by_ref["PWD/2026-27/RD/WORK_INDENT46024"]["cost_inr"] is None  # the ECV is hidden (null)
    assert by_ref["PWD/2023-24/BR/WORK_INDENT5184"]["closing_at"] is None  # an RFI: no closing date
    krrda = by_ref["KRRDA/2026-27/RD/WORK_INDENT595"]  # an empty title: the description is the work
    assert krrda["title"].startswith("Improvements to road from (1) Moka -Byalanachinta (MDR)")
    assert by_ref["BMRCL/2026-27/SE0071"]["category"] == "Services"
    assert m._kppp_time("24-12-2026 16:00:00") == "2026-12-24T16:00" and m._kppp_time(None) == ""
    assert m.kppp_category(KPPP_SERVICES) == "SERVICES" and m.kppp_category(KPPP_WORKS) == "WORKS"


class _Paged:
    """A KPPP search answering from a list that changes between calls (a tender published while we page)."""

    def __init__(self, lists):
        self.lists, self.calls = list(lists), 0

    def post(self, url, params=None, json=None, headers=None):  # noqa: A002 - PoliteClient.post's keywords
        from types import SimpleNamespace
        rows = self.lists[min(self.calls, len(self.lists) - 1)]
        self.calls += 1
        n, size = params["page"], params["size"]
        body = [{"tenderNumber": r, "title": f"Road work {r}", "deptName": "Public Works Department",
                 "status": "PUBLISHED"} for r in rows[n * size:(n + 1) * size]]
        return SimpleNamespace(content=_json_bytes(body), headers={"X-Total-Count": str(len(rows))})


def _json_bytes(obj) -> bytes:
    return json.dumps(obj).encode()


def test_kppp_list_read_again_when_its_pages_shift(cfg):
    from dataclasses import replace
    page = replace(cfg.sites["kppp"].pages[0], per_page=2)
    old, new = ["A", "B", "C", "D"], ["N", "A", "B", "C", "D"]
    # N is published after the first page: the second page repeats B and the total grows; the second read is whole
    c = _Paged([old, new])
    got = m.read_kppp(c, page)
    assert got.complete and sorted(r["ref"] for r in got.rows) == ["A", "B", "C", "D", "N"] and c.calls == 6
    # still shifting on the second read: not whole (nothing is delisted), the rows read are kept
    c = _Paged([old, new, new, new, ["M", *new]])
    got = m.read_kppp(c, page)
    assert not got.complete and got.is_list and {r["ref"] for r in got.rows} >= set(old)
    # one read when nothing moves
    c = _Paged([old])
    assert m.read_kppp(c, page).complete and c.calls == 2


# --- crawl -----------------------------------------------------------------------------------------------------------

def test_crawl_nhai(engine, tmp_path):
    mock, waits = Agencies(), []
    _hold(engine, "2026_NHAI_999001_1", "cppp", "National Highways Authority of India", "NHAI/RO-CHD/2026-2027/BTD/31",
          "Supply, Installation ... CCMS ... PIU-Bathinda")
    res = _crawl(engine, mock, ["nhai_web"], waits)
    r = res["sites"]["nhai_web"]
    assert r["status"] == "works", res
    c = r["counts"]
    assert (c["listed"], c["kept"], c["expired_on_page"], c["same_as_held"], c["details"]) == (4, 4, 2, 1, 2)
    assert "2 live tenders kept of 4 listed" in r["detail"] and "2 listed past their closing day" in r["detail"]
    # one list request (4 rows < 50 a page) and a detail call for each open tender only
    posts = [(u, f) for meth, u, f in mock.calls if meth == "POST"]
    assert [u for u, _ in posts].count(NHAI_LIST) == 1 and [u for u, _ in posts].count(NHAI_DETAIL) == 2
    assert {f["nid"] for u, f in posts if u == NHAI_DETAIL} == {"59357", "59348"}
    assert posts[0][1]["index"] == "0" and posts[0][1]["totalrecord"] == "50"
    assert waits and min(waits) >= 0 and max(waits) <= 2.5  # the client waited, never more than the 2.5 s interval
    ts = _tenders(engine, "nhai_web")
    assert {t.status for t in ts.values()} == {"live", "closed"} and len(ts) == 4
    t = ts["nhai_web:59357"]
    d = json.loads(t.detail)
    assert (t.org, t.ref_no, t.closing_at) == ("National Highways Authority of India", "NHAI/RO-CHD/2026-2027/BTD/31",
                                               "2026-12-22")
    assert d["source_page"] == "https://nhai.gov.in/#/tender-detail/NTkzNTc=" and d["same_as"] == "2026_NHAI_999001_1"
    assert d["corrigenda"] == [{"type": "Date", "title": "Corrigendum-1 (date extension)"}]
    with engine.connect() as conn:
        meta = conn.execute(select(db.tender_meta).where(db.tender_meta.c.tender_id == t.tender_id)).first()
        evs = {e.event_type for e in conn.execute(select(db.events).where(db.events.c.item_id == t.tender_id))}
    assert (meta.portal, meta.org_decision, meta.state) == ("nhai_web", "include", "Haryana")  # from the title
    assert {"nit_published", "bid_due_current", "bid_opening_current"} <= evs
    raws = [gzip.decompress(p.read_bytes()) for p in (tmp_path / "raw" / "nhai_web").rglob("*.gz")]
    assert len(raws) == 1 and json.loads(raws[0])[0]["node"] == "59357"


def test_nhai_detail_failure_keeps_the_last_read(engine):
    _crawl(engine, Agencies(), ["nhai_web"])
    res = _crawl(engine, Agencies(detail_status=500), ["nhai_web"])
    assert res["sites"]["nhai_web"]["counts"]["detail_errors"] == 2
    d = json.loads(_tenders(engine, "nhai_web")["nhai_web:59357"].detail)
    assert d["corrigenda"] == [{"type": "Date", "title": "Corrigendum-1 (date extension)"}]  # carried, not dropped
    with engine.connect() as conn:
        evs = [e.event_type for e in conn.execute(select(db.events).where(db.events.c.item_id == "nhai_web:59357"))]
    assert "corrigendum_listed" not in evs


def test_crawl_rvnl_stores_no_personal_data(engine, tmp_path):
    res = _crawl(engine, Agencies(), ["rvnl_web"])
    assert res["sites"]["rvnl_web"]["status"] == "works", res
    ts = _tenders(engine, "rvnl_web")
    assert set(ts) == {"rvnl_web:20260069", "rvnl_web:20260070"}
    t = ts["rvnl_web:20260069"]
    assert json.loads(t.detail)["tender_value"] == 82767186 and t.closing_at == "2026-12-18"
    with engine.connect() as conn:
        stored = json.dumps([dict(r._mapping) for r in conn.execute(select(db.tenders))], default=str)
        stored += json.dumps([dict(r._mapping) for r in conn.execute(select(db.tender_versions))], default=str)
        stored += json.dumps([dict(r._mapping) for r in conn.execute(select(db.events))], default=str)
        cost = conn.execute(select(db.costs).where(db.costs.c.item_id == t.tender_id)).mappings().one()
        meta = conn.execute(select(db.tender_meta).where(db.tender_meta.c.tender_id == t.tender_id)).first()
    raws = [gzip.decompress(p.read_bytes()).decode() for p in (tmp_path / "raw" / "rvnl_web").rglob("*.gz")]
    assert len(raws) == 1 and not PERSONAL.search(stored + raws[0])
    assert cost["cost_kind"] == "tender_estimate" and "estimate ₹ 8,27,67,186" in cost["evidence"]
    assert meta.state == "Andhra Pradesh" and meta.sector == "rail"  # the state from the title; RVNL is a rail org


def test_crawl_nhidcl_with_tender_pages_and_a_held_twin(engine):
    mock = Agencies()
    _hold(engine, "eprocure:2026_NHIDC_921000_1", "gepnic_eprocure",
          "National Highways and Infrastructure Development Corporation", "NHIDCL/Assam/BOT/2026",
          "Construction of 4 lane Highway from Baihata Chariali")
    res = _crawl(engine, mock, ["nhidcl_web"])
    assert res["sites"]["nhidcl_web"]["status"] == "works", res
    assert res["sites"]["nhidcl_web"]["counts"]["details"] == 3
    ts = {json.loads(t.detail).get("cppp_tender_id") or t.tender_id: t for t in _tenders(engine, "nhidcl_web").values()}
    t = ts["2026_NHIDC_921000_1"]
    d = json.loads(t.detail)
    assert d["same_as"] == "eprocure:2026_NHIDC_921000_1" and d["location"] == "Assam"
    assert (t.published_at, d["source_page"]) == ("2026-08-06", NHIDCL_TENDER)  # the NIT date from its own page
    assert [c["title"] for c in d["corrigenda"]] == ["Corrigendum-I", "Corrigendum-II", "Corrigendum-III"]
    niq = next(x for k, x in ts.items() if k.startswith("nhidcl_web:niq"))
    assert niq.ref_no is None and json.loads(niq.detail)["location"] == "Uttarakhand"
    with engine.connect() as conn:
        meta = {r.tender_id: r for r in conn.execute(select(db.tender_meta).where(db.tender_meta.c.portal == "nhidcl_web"))}
    assert meta[t.tender_id].state == "Assam" and meta[niq.tender_id].state == "Uttarakhand"
    assert meta[niq.tender_id].state_basis == "location"  # the row's state column (the title names none)


def test_crawl_kride_and_nhsrcl_corrigenda_events(engine):
    mock = Agencies()
    _crawl(engine, mock, ["kride_web", "nhsrcl_web"])
    ts = _tenders(engine, "kride_web")
    assert len(ts) == 4 and ts["kride_web:bi-ride-manpower-2026"].closing_at is None
    assert json.loads(ts["kride_web:bi-ride-manpower-2026"].detail)["closing_as_printed"] == "06.01.2026"
    assert len(_tenders(engine, "nhsrcl_web")) == 2
    # next day: K-RIDE lists Corrigendum 2 under the track-linking tender and moves its last date
    k = mock.kride
    i = k.index("KRIDE/DL/TrackLink/2026")
    j = k.index("Tender Document", i)
    end = k.index("</tr>", j) + len("</tr>")
    extra = ('\n<tr class="wpdt-cell-row "><td class="wpdt-cell"><a href="https://kride.in/wp-content/uploads/2026/12/'
             'Corrigendum2.pdf">Corrigendum 2</a></td></tr>')
    mock.kride = (k[:end] + extra + k[end:]).replace("22.12.2026", "05.01.2027").replace("05.11.2026", "")
    _crawl(engine, mock, ["kride_web"])
    t = _tenders(engine, "kride_web")["kride_web:kride-dl-tracklink-2026"]
    assert t.closing_at == "2027-01-05"
    with engine.connect() as conn:
        evs = {(e.event_type, e.title) for e in conn.execute(select(db.events).where(db.events.c.item_id == t.tender_id))}
    assert ("corrigendum_listed", "New corrigendum listed: Other: Corrigendum 2") in evs
    assert any(e == "bid_due_extended" for e, _ in evs)
    # a notice with no closing day is open only if published in the last 90 days; one with no date at all is not
    assert m.undated_old({"published_at": "2026-12-07"}, NOW) is False
    assert m.undated_old({"published_at": "2025-07-17"}, NOW) and m.undated_old({}, NOW)
    assert m.undated_old({"closing_at": "2026-12-22"}, NOW) is False
    ts = _tenders(engine, "kride_web")
    assert ts["kride_web:bi-ride-manpower-2026"].status == "live"  # published 07-Dec-2026, its last date a typo


def test_crawl_rites_drops_non_transport_and_overseas_eois_links_twin_and_drops_pii(engine, tmp_path):
    mock = Agencies()
    _hold(engine, "2026_RITES_298420_1", "cppp", "RITES Limited", "RITES/SC/BTPS/BALANCE WORK/EW/Manuguru/2026-27",
          "BALANCE WORKS - Earthwork in formation")
    res = _crawl(engine, mock, ["rites_web"])
    r = res["sites"]["rites_web"]
    assert r["status"] == "works", res
    c = r["counts"]
    assert (c["listed"], c["kept"], c["not_transport_dropped"], c["overseas_eoi_dropped"], c["same_as_held"]) == (
        8, 2, 2, 4, 1)  # the four partner EOIs (7576, 7577, 7664, 7698) are not works in India
    assert "4 overseas partner EOI" in r["detail"]
    ts = _tenders(engine, "rites_web")
    assert set(ts) == {"rites_web:7747", "rites_web:7729"}
    bal = ts["rites_web:7729"]
    d = json.loads(bal.detail)
    assert d["same_as"] == "2026_RITES_298420_1" and d["cppp_tender_id"] == "2026_RITES_298420_1"
    assert d["source_page"] == "https://www.rites.com/tender?TID=7729"
    assert [x["title"] for x in d["corrigenda"]] == ["corr-1", "corr-2"]
    with engine.connect() as conn:
        stored = json.dumps([dict(x._mapping) for x in conn.execute(select(db.tenders))], default=str)
        cost = conn.execute(select(db.costs).where(db.costs.c.item_id == bal.tender_id)).mappings().one()
        meta = conn.execute(select(db.tender_meta).where(db.tender_meta.c.tender_id == bal.tender_id)).first()
    raws = [gzip.decompress(p.read_bytes()).decode() for p in (tmp_path / "raw" / "rites_web").rglob("*.gz")]
    assert len(raws) == 1 and not PERSONAL.search(stored + raws[0])
    assert cost["cost_kind"] == "tender_estimate" and cost["amount_inr"] == 268685535
    assert (meta.org_decision, meta.sector) == ("transport_only", "bridge")  # earthwork + bridges for a rail siding


def test_crawl_kppp_departments_site_overrides_twin_and_no_personal_data(engine, tmp_path):
    from infra_tracker import tender_export

    mock = Agencies()
    _hold(engine, "2026_BMRCL_999001_1", "cppp", "Bangalore Metro Rail Corporation Limited", "BMRCL/2026-27/SE0071",
          "DPR for Metro Rail Corridors (synthetic held twin)")
    res = _crawl(engine, mock, ["kppp"])
    r = res["sites"]["kppp"]
    assert r["status"] == "works", res
    c = r["counts"]
    assert (c["listed"], c["kept"], c["not_transport_dropped"], c["expired_on_page"], c["same_as_held"],
            c["with_cost"]) == (16, 10, 6, 1, 1, 7)
    # two searches (works, services: 13 and 3 rows, one page each), every department in one call, no token
    posts = [(u.partition("?")[0], f) for meth, u, f in mock.calls if meth == "POST"]
    assert [u for u, _ in posts] == [KPPP_WORKS, KPPP_SERVICES]
    ts = _tenders(engine, "kppp")
    with engine.connect() as conn:
        meta = {x.tender_id: x for x in conn.execute(select(db.tender_meta).where(db.tender_meta.c.portal == "kppp"))}
        stored = json.dumps([dict(x._mapping) for x in conn.execute(select(db.tenders))], default=str)
    # each row's org is its department; the office is the org chain's second level
    br = ts["kppp:pwd-2026-27-bg-work-indent40317-call-3"]
    assert (br.org, br.org_chain, br.status, br.closing_at) == (
        "Public Works Department", "Public Works Department||PWD Division Office Davanagere", "live", "2026-12-24T16:00")
    assert json.loads(br.detail)["tender_value"] == 57163075 and json.loads(br.detail)["tender_category"] == "Works"
    assert {t.org for t in ts.values()} == {"Public Works Department", "Bangalore Metro Rail Corporation Limited",
                                            "Bengaluru Smart Infrastructure Limited",
                                            "Karnataka Rural Road Development Agency",
                                            "Belagavi Urban Development Authority"}
    decided = {ts[k].org: (x.org_decision, x.sector) for k, x in meta.items() if k in ts}
    assert decided["Bengaluru Smart Infrastructure Limited"] == ("transport_only", "bridge")  # the site's override
    assert decided["Karnataka Rural Road Development Agency"] == ("include", "road")
    assert meta["kppp:pwd-2026-27-bd-work-indent45785"].sector == "non_transport"  # a PWD building: kept, not listed
    assert ts["kppp:pwd-2023-24-br-work-indent5184"].status == "closed"  # no closing date, published in 2023
    dpr = json.loads(ts["kppp:bmrcl-2026-27-se0071"].detail)
    assert dpr["same_as"] == "2026_BMRCL_999001_1" and meta["kppp:bmrcl-2026-27-se0071"].kind == "consultancy"
    # dropped: forest (no rule), municipal administration (local body), Bengaluru's city corporations and the slum
    # board (the site's excludes), an operator's BRTS and bus-stand tenders
    for ref in ("kfd-", "dma-", "bscc-", "ksdb-", "hdbrts-", "ksrtc-"):
        assert not any(k.startswith(f"kppp:{ref}") for k in ts), ref
    raws = [gzip.decompress(p.read_bytes()).decode() for p in (tmp_path / "raw" / "kppp").rglob("*.gz")]
    assert len(raws) == 2 and not PERSONAL.search(stored + "".join(raws))
    with engine.connect() as conn:
        rows, _ = tender_export.build_rows(conn, date(2026, 12, 10))
    ka = {x["_tid"]: x for x in rows if x["portal"] == "kppp"}
    assert ka["kppp:pwd-2026-27-bg-work-indent40317-call-3"]["state"] == "Karnataka"
    assert "2026_BMRCL_999001_1" not in {x["_tid"] for x in rows}  # one copy: KPPP's
    # a second read of the same lists changes nothing
    res = _crawl(engine, Agencies(), ["kppp"])
    c2 = res["sites"]["kppp"]["counts"]
    assert (c2["new_tenders"], c2["new_versions"], c2["delisted"]) == (0, 0, 0)


def test_refused_or_not_the_list(engine):
    def refuse(request):
        if str(request.url).endswith("/robots.txt"):
            return httpx.Response(404, text="")
        return httpx.Response(403, text="refused")
    res = m.crawl(engine, {"sites": ["nhai_web"]}, log=lambda *a: None, transport=httpx.MockTransport(refuse),
                  sleep=lambda s: None, rules=load_portals().rules)
    assert res["sites"]["nhai_web"]["status"] == "blocked"

    def error_json(request):
        if str(request.url).endswith("/robots.txt"):
            return httpx.Response(404, text="")
        return httpx.Response(200, json={"_resultflag": 0, "message": "error"})
    _crawl(engine, Agencies(), ["nhai_web"])
    res = m.crawl(engine, {"sites": ["nhai_web"]}, log=lambda *a: None, transport=httpx.MockTransport(error_json),
                  sleep=lambda s: None, rules=load_portals().rules)
    assert res["sites"]["nhai_web"]["status"] == "partial"
    assert all(t.status != "not_listed" for t in _tenders(engine, "nhai_web").values())  # nothing delisted


# --- export ----------------------------------------------------------------------------------------------------------

def test_export_lists_the_agency_copy_once(engine):
    from infra_tracker import tender_export

    _hold(engine, "2026_NHAI_999001_1", "cppp", "National Highways Authority of India", "NHAI/RO-CHD/2026-2027/BTD/31",
          "Supply, Installation ... CCMS ... PIU-Bathinda")
    _crawl(engine, Agencies(), ["nhai_web"])
    with engine.connect() as conn:
        rows, _ = tender_export.build_rows(conn, date(2026, 12, 9))
    ids = {r["_tid"] for r in rows}
    assert "nhai_web:59357" in ids and "2026_NHAI_999001_1" not in ids  # the website's copy, not the frozen one
    live = {r["_tid"]: r for r in rows if r["status"] == "live"}
    assert set(live) == {"nhai_web:59357", "nhai_web:59348"}  # the two listed past their closing day are closed
    r = live["nhai_web:59357"]
    assert (r["portal"], r["url"], r["state"]) == ("nhai_web", NHAI_LIST, "Haryana")
    # the website keeps a tender's first closing date while the portal had a later one: the portal's copy is listed
    with engine.begin() as conn:
        conn.execute(db.tenders.update().where(db.tenders.c.tender_id == "2026_NHAI_999001_1").values(
            closing_at="2027-01-05T11:00"))
    with engine.connect() as conn:
        rows, _ = tender_export.build_rows(conn, date(2026, 12, 9))
    ids = {r["_tid"] for r in rows}
    assert "2026_NHAI_999001_1" in ids and "nhai_web:59357" not in ids


def test_captcha_portals_count_as_not_read():
    from types import SimpleNamespace

    from infra_tracker import tender_export
    cfg = tender_export._portals()
    st = {k: SimpleNamespace(status="captcha", checked_at="2026-12-09T01:03:00+00:00",
                             last_ok_at="2026-11-28T01:01:00+00:00")
          for k, p in cfg.portals.items() if p.enabled and k in tender_export.gepnic_keys(cfg)}
    out = tender_export.portals_out(cfg, st)
    assert set(out) == set(st) and set(out.values()) == {"unread"}  # "could not be read", not "maintenance"
    assert not any(k.endswith("_web") for k in tender_export.gepnic_keys(cfg))  # an agency's site is never an outage
