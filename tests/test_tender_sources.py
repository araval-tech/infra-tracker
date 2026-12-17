"""The publishers' own tender lists added on 17-Dec-2026 (docs/research/tender-sources-2026-12-17.md) and the details
read from all the own-website lists (sources/state_tender_pages.py): CMRL's NIT category pages (cards, two index pages),
HRIDC's active-tender table (its reference and Haryana e-tender id in one cell, a twin held from Haryana's portal under
an umbrella org), BRPNNL's first grid page (never delisted, its corrigendum marker); documents kept as the publisher's
own links (never a portal session link, never a land / plot / khasra document), each open row's NIT read once for the
approximate cost, EMD and period, RVNL's bid security / period / opening from its notice, NHAI's EMD and documents,
RITES's documents, NHSRCL's award tab (firm and amount) as award evidence and a contract_awarded event on the tender it
names, bid due moves the publisher prints (NHIDCL's revised date) or the twin shows (the portal's frozen copy closing
earlier), and the citizen detail file (documents with links, the NIT's value and EMD). Offline: trimmed copies of the
real pages (tests/fixtures/site_*), a hand-made one-page PDF for the NITs, an httpx MockTransport, a fixed clock."""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from infra_tracker import db, tender_detail
from infra_tracker.sources import award_store as S
from infra_tracker.sources import state_tender_pages as m
from infra_tracker.sources.gepnic import load_portals
from infra_tracker.sources.metro_corp_tenders import parse_dates, parse_nit

FIX = Path(__file__).parent / "fixtures"
NOW = "2026-12-17T04:30:00+00:00"  # 10:00 IST on the day of the survey
CMRL_PROJECT = "https://chennaimetrorail.org/nit-project/"
CMRL_OM = "https://chennaimetrorail.org/nit-o-and-m/"
CMRL_CIVIL = "https://chennaimetrorail.org/nit-project/civil/?post_type=nit"
CMRL_AFC = "https://chennaimetrorail.org/nit-project/afc/?post_type=nit"
CMRL_TRACKS = "https://chennaimetrorail.org/nit-o-and-m/tracks/?post_type=nit"
CMRL_TDR80_NIT = "https://chennaimetrorail.org/wp-content/uploads/2026/11/TDR-80-NIT-1.pdf"
HRIDC = "https://hridc.co.in/active-tender.php"
BRPNNL = "https://brpnnl.bihar.gov.in/Tenders.aspx"
NHSRCL = "https://www.nhsrcl.in/active-tender"
RVNL = "https://rvnl.org/RVNL_cms/frontend/getActiveTenders/en"
MSRDC = "https://msrdc.in/site/common/TenderView.aspx"
PERSONAL = re.compile(r"9876543210|example\.com")


def fx(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def make_pdf(lines: list[str]) -> bytes:
    """A one-page PDF with a text layer (Helvetica), built by hand: what a publisher's NIT holds on page 1."""
    def esc(t):
        return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    body = "BT /F1 10 Tf 40 800 Td 12 TL " + " ".join(f"({esc(x)}) Tj T*" for x in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(body)} >>\nstream\n{body}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out.encode("latin-1")))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out.encode("latin-1"))
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


# the first lines of CMRL's NIT for TDR-80 as served on 17-Dec-2026 (its bank details left out), with a synthetic
# contact line that must never be stored
TDR80_NIT = make_pdf([
    "CHENNAI METRO RAIL LIMITED NOTICE INVITING TENDER",
    "NIT No: CMRL/CP/TDR-80-GS/2026 dated 20/11/2026",
    "2. Duration of Contract 456 days",
    "3. Approximate Value of Work (including GST) INR 152.03 Crores",
    "5. Techno - Commercial Bid a) Bid Security / EMD b) Bid Submission Fee c) Bidder's details, GST,PAN etc",
    "6. Bid submission fee (Non-refundable) A non-refundable Bid Submission Fee of INR 40,000/-",
    "7. Bid security amount (EMD) & Validity EMD Amount: The total bid security/EMD amount shall be equal to",
    "INR 1, 50,00,000/- (Indian Rupees One Crore Fifty Lakh only)",
    "Contact: 9876543210, tenders@example.com",
])
HRIDC_NIT = make_pdf(["HARYANA RAIL INFRASTRUCTURE DEVELOPMENT CORPORATION LIMITED",
                      "Notice Inviting Tender", "Estimated cost of the work: Rs. 1,234.56 Crore",
                      "Earnest Money Deposit: Rs. 5,00,00,000/-", "Completion period: 36 months"])
MSRDC_NIT = make_pdf(["MAHARASHTRA STATE ROAD DEVELOPMENT CORPORATION LIMITED", "Notice Inviting Tender",
                      "Estimated cost of the work: Rs. 456.78 Crore", "Completion period: 24 months"])
EMPTY_CATEGORY = '<html><body><h1 class="h1">AFC</h1><p>No tenders</p></body></html>'


@pytest.fixture(scope="module")
def cfg():
    return m.load_config()


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(db, "now_iso", lambda: NOW)


class Site:
    """Serves the saved pages; records every request."""

    def __init__(self, pages: dict[str, object]):
        self.pages = pages
        self.calls: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.calls.append(url)
        assert request.headers["user-agent"] == "infra-tracker/0.1" and "referer" not in request.headers
        if url.endswith("/robots.txt"):
            return httpx.Response(404, text="not found")
        v = self.pages.get(url)
        if isinstance(v, int):
            return httpx.Response(v, text="refused")
        if isinstance(v, bytes):
            return httpx.Response(200, content=v, headers={"content-type": "application/pdf"})
        if isinstance(v, (dict, list)):
            return httpx.Response(200, json=v)
        if isinstance(v, str):
            return httpx.Response(200, text=v, headers={"content-type": "text/html; charset=utf-8"})
        return httpx.Response(404, text="not found")


def _crawl(engine, site: Site, sites: list[str]):
    return m.crawl(engine, {"sites": sites}, log=lambda *a: None, transport=httpx.MockTransport(site.handler),
                   sleep=lambda s: None, rules=load_portals().rules)


def _tenders(engine, source):
    with engine.connect() as conn:
        return {t.tender_id: t for t in conn.execute(select(db.tenders).where(db.tenders.c.source == source))}


def _events(engine, tid, kind=None):
    with engine.connect() as conn:
        q = select(db.events).where(db.events.c.item_id == tid)
        if kind:
            q = q.where(db.events.c.event_type == kind)
        return list(conn.execute(q).mappings())


def _cmrl_pages(**extra):
    return {CMRL_PROJECT: fx("site_cmrl_nit_project.html"), CMRL_OM: fx("site_cmrl_nit_om.html"),
            CMRL_CIVIL: fx("site_cmrl_nit_civil.html"), CMRL_AFC: EMPTY_CATEGORY,
            CMRL_TRACKS: fx("site_cmrl_nit_om_tracks.html"), CMRL_TDR80_NIT: TDR80_NIT, **extra}


def _hold(engine, tid: str, source: str, org: str, ref: str, closing: str, org_chain: str | None = None):
    """A tender held from a GePNIC portal (its copy as last read)."""
    with engine.begin() as conn:
        conn.execute(db.tenders.insert().values(
            tender_id=tid, source=source, org=org, org_chain=org_chain or org, ref_no=ref, title="held copy",
            published_at="2026-11-20", closing_at=closing, status="live", first_seen_at="2026-11-20T00:00:00+00:00",
            last_seen_at="2026-11-28T00:00:00+00:00", current_version=1, detail="{}"))


# --- configuration ---------------------------------------------------------------------------------------------------

def test_config_new_sites_and_options(cfg):
    for k in ("cmrl_web", "hridc_web", "brpnnl_web", "msrdc_web"):
        s = cfg.sites[k]
        assert s.enabled and s.via.startswith("survey 2026-12-17") and s.org_match
        assert all(p.nit_pdf for p in s.pages)
    assert [p.reader for p in cfg.sites["cmrl_web"].pages] == ["cmrl_nit", "cmrl_nit"]
    assert not any(p.complete for p in cfg.sites["cmrl_web"].pages) and not cfg.sites["brpnnl_web"].pages[0].complete
    assert cfg.sites["hridc_web"].pages[0].complete and not cfg.sites["msrdc_web"].pages[0].complete
    for k, status in (("krcl", "no_list"), ("mprdc", "token_post")):  # readable since legacy renegotiation (17-Dec)
        assert not cfg.sites[k].enabled and cfg.sites[k].status == status and "OP_LEGACY_SERVER_CONNECT" in cfg.sites[k].note
    assert "msrdc" not in cfg.sites
    assert [(p.kind, p.reader) for p in cfg.sites["nhsrcl_web"].pages] == [("live", "nhsrcl_list"),
                                                                            ("awarded", "nhsrcl_awards")]
    for k in ("nhai_web", "nhidcl_web", "nhsrcl_web", "kride_web", "rites_web"):
        assert cfg.sites[k].pages[0].nit_pdf
    assert cfg.defaults["max_pdfs"] >= 1 and cfg.defaults["pdf_pages"] <= 5
    # the survey's verdicts are kept as disabled entries with their reason
    for k, status in (("ireps", "robots"), ("nprocure", "blocked"), ("sppp_rajasthan", "robots"), ("bro", "not_built"),
                      ("krail", "usable (not built)"), ("hp_pwd", "not_built")):
        assert not cfg.sites[k].enabled and cfg.sites[k].status == status, k
    from infra_tracker.sources import metro_corp_tenders as mc
    corps = mc.load_config().corps
    assert corps["mmrcl"].status == "blocked" and corps["kmrl"].status == "usable (not built)"
    assert "reproduce or transmit or store" in corps["mmrcl"].note
    assert corps["mpmrcl"].enabled and [p.kind for p in corps["mpmrcl"].pages] == ["awarded"]
    assert "17 December 2026" in corps["mmrda"].note and not corps["mmrda"].enabled


def test_config_rejects_misplaced_readers():
    base = {"key": "x1", "name": "X", "site": "https://x.example", "org": "X", "state": "Goa"}
    with pytest.raises(ValueError, match="reads an awarded page"):
        m.parse_config({"site": [{**base, "pages": [{"kind": "live", "url": "https://x.example/a",
                                                     "reader": "nhsrcl_awards"}]}]})
    with pytest.raises(ValueError, match="contractor"):  # a live reader on an awarded page
        m.parse_config({"site": [{**base, "pages": [{"kind": "awarded", "url": "https://x.example/a",
                                                     "reader": "cmrl_nit"}]}]})


# --- parsing ---------------------------------------------------------------------------------------------------------

def test_dates_month_first_and_nit_text():
    assert parse_dates("Last Submission Date & Time : December 29, 2026 3:00 pm") == ["2026-12-29T15:00"]
    assert parse_dates("November 26, 2026 12:00 am") == ["2026-11-26T00:00"]
    assert parse_dates("16-Nov-2026 and March 5, 2027") == ["2026-11-16", "2027-03-05"]
    nit = parse_nit("Duration of Contract 456 days\nApproximate Value of Work (including GST) INR 152.03 Crores\n"
                    "a) Bid Security / EMD b) Bid Submission Fee c) Bidder details d) Authorisation to the authorised "
                    "signatory of the bid/Power of Attorney e) Letter of Technical Bid\nBid Submission Fee of INR "
                    "40,000/-\nEMD Amount: equal to INR 1, 50,00,000/- (Indian Rupees One Crore Fifty Lakh only)")
    assert nit == {"approx_cost_inr": 1520300000, "approx_cost_text": "Approximate Value of Work INR 152.03 Crores",
                   "incl_gst": True, "emd": 15000000, "period_days": 456,
                   "period_text": "Duration of Contract 456 days"}


def test_nit_tables():
    """The notices that print the work in a table (NHIDCL's EPC NIT; HRIDC's press notice), as served (trimmed)."""
    nhidcl = ("NHIDCL represented by its Managing Director now invites bids from eligible contractors for the following "
              "project: State /UT NH No. Description of the work Estimated Cost exclusive of GST (Rs. In Crore) Bid "
              "Security (in Rs) Completion period Maintenance period Jammu & Kashmir NH- 244 Construction of Uni- "
              "Directional Singhpora - Vailoo Twin Tube Tunnel (Under Sinthan pass) and its approach roads on Kishtwar "
              "- Vailoo - Khanabal section of NH- 244 in the Union Territory of Jammu and Kashmir on EPC mode 3567.51 "
              "35,67,51,000 60 months 120 months The complete BID document can be viewed")
    assert parse_nit(nhidcl) == {"approx_cost_inr": 35675100000, "incl_gst": False, "emd": 356751000,
                                 "approx_cost_text": "Estimated Cost (Rs. in Crore) 3567.51", "period_days": 1800,
                                 "period_text": "60 months"}
    crore = nhidcl.replace("Bid Security (in Rs)", "Bid Security (Rs in Crore)").replace("35,67,51,000", "35.68")
    assert parse_nit(crore)["emd"] == 356800000
    hridc = ("SN Name of Work Total Cost Tender\nSecurity\n(EMD)\nCost of\nTender\nDocument\nE-service\nFees\n"
             "Completion\nPeriod\n1. Construction of\nNew BG\nElectrified Line\nfrom Dhulawat\n(HORC station) to\n"
             "New Tauru\nINR \n151.02 Cr.\n INR \n3,02,04,600/-\nINR\n1,00,000/-\n(Including\nGST\n@18%)\n"
             "INR 1000/-\nPlus GST\n@ 18 %\n 18\n (Eighteen)\nMonths")
    got = parse_nit(hridc)
    assert (got["approx_cost_inr"], got["emd"], got["period_days"]) == (1510200000, 30204600, 540)


def test_cmrl_cards():
    assert m.cmrl_split("CMRL/CP/TDR-78-CON/2026: “Balance Architectural Works”") == (
        "CMRL/CP/TDR-78-CON/2026", "“Balance Architectural Works”")
    assert m.cmrl_split("Tender No: CMRL / Track / O&M / 2026 “Comprehensive Maintenance”")[0] == "CMRL / Track / O&M / 2026"
    assert m.cmrl_split("TENDER No. CMRL/Track/O&M/2024 – Tender For Supply & Installation")[0] == "CMRL/Track/O&M/2024"
    assert m.cmrl_split("Invitation of quotation for Supply of Diesel") == ("", "Invitation of quotation for Supply of Diesel")
    rows, ok = m.cmrl_cards(fx("site_cmrl_nit_civil.html"), CMRL_CIVIL)
    assert ok and [r["node"] for r in rows] == ["12187", "12080", "11972", "11217"]
    r78 = rows[2]
    assert (r78["ref"], r78["unit"]) == ("CMRL/CP/TDR-78-CON/2026", "Civil")
    assert [d["name"] for d in r78["_docs"]] == ["NIT Tender", "Corrigendum 1", "Corrigendum 2"]
    row = m.live_row(r78, m.load_config().sites["cmrl_web"].pages[0])
    assert row["closing_at"] == "2026-12-17T15:00" and row["published_at"] == "2026-11-05"
    assert row["title"].startswith("Balance Architectural Works") and len(row["corrigenda"]) == 2
    assert all(d["url"].startswith("https://chennaimetrorail.org/wp-content/uploads/") for d in row["documents"])
    om, _ = m.cmrl_cards(fx("site_cmrl_nit_om_tracks.html"), CMRL_TRACKS, "O&M")
    q = m.live_row(om[0], m.load_config().sites["cmrl_web"].pages[1])
    assert q["ref"] == "" and q["ident"] == "11930" and om[0]["unit"] == "O&M: Tracks"  # a quotation: no number


def test_documents_are_the_publishers_own_links():
    site = "https://hridc.co.in/active-tender.php"
    docs = m.site_documents([
        ["NIT", "https://hridc.co.in/pdf/NIT 29.10.2026.pdf"],
        ["2026_HBC_563454_1", "https://etenders.hry.nic.in/#/ActiveTenders"],  # the portal: not a document
        ["Land plan", "https://hridc.co.in/pdf/land-acquisition-plan.pdf"],  # never linked
        ["Khasra list", "https://hridc.co.in/pdf/khasra.pdf"],
        ["Old", "http://hridc.co.in/pdf/old.pdf"],  # not https
        ["Page", "https://hridc.co.in/about.php"],  # not a document
        {"name": "BOQ", "url": "https://www.hridc.co.in/pdf/C7-BOQ.xls", "size": "80.25 KB"},
        ["NIT", "https://hridc.co.in/pdf/NIT 29.10.2026.pdf"],  # repeated
    ], site)
    assert docs == [{"name": "NIT", "url": "https://hridc.co.in/pdf/NIT%2029.10.2026.pdf"},
                    {"name": "BOQ", "url": "https://www.hridc.co.in/pdf/C7-BOQ.xls", "bytes": 82176}]
    assert m.nit_document([{"name": "Tender Document", "url": "https://x.in/a.pdf"},
                           {"name": "NIT", "url": "https://x.in/n.pdf"},
                           {"name": "Revised NIT", "url": "https://x.in/r.pdf"}])["url"] == "https://x.in/r.pdf"
    assert m.nit_document([{"name": "HORC/HRIDC/C-6B/2026", "url": "https://x.in/SPN%20C-6B%2006112026.pdf"}])
    assert m.nit_document([{"name": "Corrigendum 1", "url": "https://x.in/c1.pdf"}]) is None


def test_ref_and_id_split_and_emd_period():
    assert m.split_ref("Tender No. HORC/C-7/Tender/2026/01 Tender ID: 2026_HBC_563454_1") == (
        "HORC/C-7/Tender/2026/01", "2026_HBC_563454_1")
    assert m.split_ref("2026_NHIDC_921000_1") == ("2026_NHIDC_921000_1", "2026_NHIDC_921000_1")
    assert m.parse_emd("₹ 1,52,980") == (152980, "₹ 1,52,980") and m.parse_emd("NIL") == (None, None)
    assert m.parse_period("06 months") == (180, "06 months") and m.parse_period("02-00") == (60, "2 months")


def test_rvnl_notice_details():
    rows = m.rvnl_rows(json.loads(fx("site_rvnl_active.json")))
    r = next(x for x in rows if "SSRDL" in x["ref"])
    assert (r["emd"], r["period"], r["opening"]) == ("₹ 16,55,350", "12 months", "2026-12-18T15:30")
    row = m.live_row(r, m.load_config().sites["rvnl_web"].pages[0])
    assert (row["emd"], row["period_days"], row["opening_at"]) == (1655350, 360, "2026-12-18T15:30")


def test_nhai_detail_documents_and_emd():
    got = m.nhai_detail(json.loads(fx("site_nhai_tenderdetail.json")))
    docs = m.site_documents(got["documents"], "https://nhai.gov.in/nhai/api/tenderlist")
    assert [d["name"] for d in docs] == ["BOQ Bathinda", "NIT", "RFP", "Corrigendum-1 (date extension)"]
    assert docs[1] == {"name": "NIT", "url": "https://nhai.gov.in/nhai/sites/default/files/2020/NIT_1402.pdf",
                       "bytes": 158013}
    assert got["emd"] == ""  # "EMD Value" is empty in the notice


def test_rites_documents():
    rows = m.rites_rows(json.loads(fx("site_rites_tenders.json")))
    row = m.live_row(rows[0], m.load_config().sites["rites_web"].pages[0])
    assert [d["name"] for d in row["documents"]][:3] == ["NIT", "BOQ", "Tender doc"]
    assert all("TenderDownload" not in d["url"] for r in rows for d in r["_docs"])


# --- the crawl ---------------------------------------------------------------------------------------------------------

def test_cmrl_crawl_twin_extension_and_nit(engine, monkeypatch):
    # CPPP's copy of TDR-78 as last read on 28-Nov-2026: closing 04-Dec; CMRL's own page today: 17-Dec
    _hold(engine, "eprocure:2026_CMRL_933388_1", "gepnic_eprocure", "Chennai Metro Rail Limited",
          "CMRL/CP/TDR-78-CON/2026", "2026-12-04T15:00")
    site = Site(_cmrl_pages())
    res = _crawl(engine, site, ["cmrl_web"])
    assert res["sites"]["cmrl_web"]["status"] == "works", res
    held = _tenders(engine, "cmrl_web")
    assert set(held) == {"cmrl_web:12187", "cmrl_web:12080", "cmrl_web:11972", "cmrl_web:11217", "cmrl_web:11930",
                         "cmrl_web:11879"}
    t78 = held["cmrl_web:11972"]
    d78 = json.loads(t78.detail)
    assert d78["same_as"] == "eprocure:2026_CMRL_933388_1" and t78.closing_at == "2026-12-17T15:00"
    ext = _events(engine, "cmrl_web:11972", "bid_due_extended")
    assert len(ext) == 1 and json.loads(ext[0]["data"])["old"] == "2026-12-04T15:00"
    assert ext[0]["extractor"] == "twin"
    # the open TDR-80's NIT was read once: approximate value, EMD and period; its contact line never stored
    d80 = json.loads(held["cmrl_web:12080"].detail)
    assert (d80["tender_value"], d80["tender_value_from"], d80["emd"], d80["period_days"]) == (
        1520300000, "NIT", 15000000, 456)
    assert d80["nit"]["url"] == CMRL_TDR80_NIT and d80["tender_value_incl_gst"] is True
    assert site.calls.count(CMRL_TDR80_NIT) == 1
    with engine.connect() as conn:
        cost = conn.execute(select(db.costs).where(db.costs.c.item_id == "cmrl_web:12080")).mappings().one()
    assert cost["cost_kind"] == "tender_estimate" and cost["incl_gst"] and cost["source_url"] == CMRL_TDR80_NIT
    # only the NITs of open rows are requested (TDR-66 closed in April; the EOI links no NIT)
    assert not any("TDR-66" in u for u in site.calls)
    # the stored copies never hold a phone number or an e-mail address
    raw = b"".join(p.read_bytes() for p in Path(engine.url.database).parent.rglob("*") if p.is_file()
                   and p.suffix in (".gz", ".txt", ".json", ".html"))
    import gzip
    for p in Path(engine.url.database).parent.rglob("*.gz"):
        assert not PERSONAL.search(gzip.decompress(p.read_bytes()).decode("utf-8", "replace"))
    assert not PERSONAL.search(raw.decode("latin-1"))
    # a second run reads no NIT again and the categories' later pages are never asked for
    site2 = Site(_cmrl_pages())
    _crawl(engine, site2, ["cmrl_web"])
    assert CMRL_TDR80_NIT not in site2.calls and not any("/page/2" in u for u in site.calls + site2.calls)
    # newer NIT rules read the stored text again, with no new request
    monkeypatch.setattr(m, "NIT_RULES", "test-rules")
    site4 = Site(_cmrl_pages())
    res4 = _crawl(engine, site4, ["cmrl_web"])
    assert CMRL_TDR80_NIT not in site4.calls and res4["sites"]["cmrl_web"]["counts"]["nit_reparsed"] == 1
    d80 = json.loads(_tenders(engine, "cmrl_web")["cmrl_web:12080"].detail)
    assert d80["nit"]["v"] == "test-rules" and d80["emd"] == 15000000
    # a card that leaves a category's first page is not delisted (complete = false)
    site3 = Site(_cmrl_pages(**{CMRL_CIVIL: fx("site_cmrl_nit_civil.html").replace("tender-12187", "tender-xx")
                                .replace("EOI Station Connect", "x")}))
    _crawl(engine, site3, ["cmrl_web"])
    assert _tenders(engine, "cmrl_web")["cmrl_web:12187"].status == "live"


def test_hridc_crawl_umbrella_twin_and_documents(engine):
    # Haryana's portal files HRIDC under its umbrella org; the twin is found by the e-tender id
    _hold(engine, "hr:2026_HBC_563454_1", "gepnic_hr", "Haryana Board Corporation", "HORC/C-7/Tender/2026/01",
          "2026-12-31T15:00", org_chain="Haryana Board Corporation||Haryna Rail Infrastructure Development Corporation")
    site = Site({HRIDC: fx("site_hridc_active.html"),
                 "https://hridc.co.in/pdf/Revised-NIT-C7-11.12.2026.pdf": HRIDC_NIT,
                 "https://hridc.co.in/pdf/SPN%20C-6B%2006112026.pdf": HRIDC_NIT})
    res = _crawl(engine, site, ["hridc_web"])
    assert res["sites"]["hridc_web"]["status"] == "works", res
    held = _tenders(engine, "hridc_web")
    c7 = held["hridc_web:horc-c-7-tender-2026-01"]
    d = json.loads(c7.detail)
    assert (c7.ref_no, d["cppp_tender_id"], d["same_as"]) == ("HORC/C-7/Tender/2026/01", "2026_HBC_563454_1",
                                                              "hr:2026_HBC_563454_1")
    assert not any("etenders.hry.nic.in" in x["url"] for x in d["documents"]) and len(d["documents"]) == 7
    assert (d["tender_value"], d["emd"], d["period_days"]) == (12345600000, 50000000, 1080)
    assert {c["title"] for c in d["corrigenda"]} >= {"Corregendum - 01 to NIT"}
    # the utility-shifting work closed on 14-Dec: its NIT is never asked for; only open rows' NITs are read
    assert "https://hridc.co.in/pdf/NIT%2029.10.2026.pdf" not in site.calls
    assert not any(u.endswith((".kmz", ".xls")) or "Tender-Document" in u for u in site.calls)
    # the twin closes later on the portal (31-Dec) than on HRIDC's page (12-Jan-2027 is later): one extension
    assert len(_events(engine, c7.tender_id, "bid_due_extended")) == 1


def test_brpnnl_first_page_never_delists(engine):
    site = Site({BRPNNL: fx("site_brpnnl_tenders.html")})
    res = _crawl(engine, site, ["brpnnl_web"])
    assert res["sites"]["brpnnl_web"]["status"] == "works", res
    held = _tenders(engine, "brpnnl_web")
    assert len(held) == 3 and not any("__doPostBack" in u or "Page$2" in u for u in site.calls)
    ara = held["brpnnl_web:brpnnl-ara-1296"]
    assert "[See Corrigendum" not in ara.title and json.loads(ara.detail)["corrigenda"]
    with engine.connect() as conn:
        meta = {r.tender_id: r for r in conn.execute(select(db.tender_meta).where(
            db.tender_meta.c.tender_id.in_(list(held))))}
    assert meta["brpnnl_web:brpnnl-champaran-1639"].sector == "bridge"  # the Hindi title of a bridge work
    # the next day the grid shows another first page: nothing is delisted
    one_row = re.sub(r"(?s)<tr>\s*<td><font color=\"Black\">\s*<span id=\"ContentPlaceHolder1_gvDetails_lblSlNo_1\".*?</tr>",
                     "", fx("site_brpnnl_tenders.html"), count=1)
    _crawl(engine, Site({BRPNNL: one_row}), ["brpnnl_web"])
    assert all(t.status == "live" for t in _tenders(engine, "brpnnl_web").values())


def test_msrdc_first_page_nit_files_and_no_postback(engine):
    site = Site({MSRDC: fx("site_msrdc_tenders.html"),
                 "https://msrdc.in/Site/Upload/NITEasternExpressway.pdf": MSRDC_NIT})
    res = _crawl(engine, site, ["msrdc_web"])
    assert res["sites"]["msrdc_web"]["status"] == "works", res
    held = _tenders(engine, "msrdc_web")
    assert len(held) == 10 and not any("__doPostBack" in u or "Page$2" in u or "msrdc.org" in u for u in site.calls)
    ee = held["msrdc_web:t-2950-to-t-2966"]
    d = json.loads(ee.detail)
    assert (ee.published_at[:10], ee.closing_at[:10], ee.status) == ("2026-10-30", "2026-12-23", "live")
    assert d["tender_value"] == 4567800000 and d["period_days"] == 720
    assert [x["url"] for x in d["documents"]] == ["https://msrdc.in/Site/Upload/NITEasternExpressway.pdf"]
    # every row's notice is found by its file name ('T2973NIT.pdf'); only rows still open are asked for
    assert "https://msrdc.in/Site/Upload/T2973NIT.pdf" in site.calls
    # the next day the grid shows another first page: nothing is delisted
    one_less = re.sub(r"(?s)<tr>(?:(?!</tr>).)*?T 2974.*?</tr>", "", fx("site_msrdc_tenders.html"), count=1)
    _crawl(engine, Site({MSRDC: one_less}), ["msrdc_web"])
    assert all(t.status == "live" for t in _tenders(engine, "msrdc_web").values())


def test_document_links_disallowed_by_robots_are_dropped():
    class Client:
        def robots_allows(self, url):
            return "/uploads/" not in url
    rows = [{"documents": [{"name": "NIT", "url": "https://x.in/uploads/a.pdf"},
                           {"name": "NIT", "url": "https://x.in/files/b.pdf"}]}, {"documents": []}]
    counts: dict = {}
    m.SiteCrawler._robots_docs(None, Client(), rows, counts)
    assert rows[0]["documents"] == [{"name": "NIT", "url": "https://x.in/files/b.pdf"}]
    assert counts["robots_docs_dropped"] == 1


def test_nhsrcl_awards_and_award_event(engine):
    _hold(engine, "eprocure:2025_NHSRC_900001_1", "gepnic_eprocure", "National High Speed Rail Corporation Limited",
          "NHSRCL/CO/ST/PMC-ST/2025/14", "2025-08-01T15:00")
    site = Site({NHSRCL: fx("site_nhsrcl_active.html")})
    res = _crawl(engine, site, ["nhsrcl_web"])
    assert res["sites"]["nhsrcl_web"]["status"] == "works", res
    assert site.calls.count(NHSRCL) == 1  # both tabs from one GET
    with engine.connect() as conn:
        items = list(conn.execute(select(S.award_items).where(S.award_items.c.source == "nhsrcl_web")).mappings())
    by_ref = {json.loads(i["data"])["tender_id"]: i for i in items}
    assert by_ref["NHSRCL/CO/ST/PMC-ST/2025/14"]["value_cr"] == pytest.approx(612.1339, abs=1e-3)
    assert by_ref["NHSRCL/CO/CONTRACT/EIA/2020/16"]["value_cr"] == pytest.approx(0.8848)
    ev = _events(engine, "eprocure:2025_NHSRC_900001_1", "contract_awarded")
    assert len(ev) == 1 and "INR 6,121,339,400.66" in ev[0]["title"]
    # the live rows keep their documents as links; the NITs were asked for (they are not served here: an error, kept)
    live = _tenders(engine, "nhsrcl_web")
    d = json.loads(live["nhsrcl_web:nhsrcl-co-om-oc-phase1-2026-16"].detail)
    assert [x["name"] for x in d["documents"]] == ["NIT", "EQC", "Addendum-1", "Addendum-2"]
    assert d["nit"]["error"]


def test_nhidcl_page_documents_and_revised_bid_due():
    html = fx("site_nhidcl_tender_detail.html")
    got = m.nhidcl_detail(html)
    assert got["moves"] == []  # the page prints the same bid due date twice: no move
    docs = m.site_documents(got["documents"], "https://www.nhidcl.com/en/tender")
    assert [d["name"] for d in docs] == ["Corrigendum-I", "Corrigendum-II", "Notice", "Corrigendum-III"]
    assert all(d["url"].startswith("https://www.nhidcl.com/sites/default/files/corrigendum/") for d in docs)
    moved = html.replace("<td>Bid Due</td>\n<td>15-12-2026</td>\n<td>15-12-2026</td>",
                         "<td>Bid Due</td>\n<td>15-12-2026</td>\n<td>29-12-2026</td>")
    assert moved != html and m.nhidcl_detail(moved)["moves"] == [("2026-12-15", "2026-12-29")]
    # the crawler turns a printed revision into one bid_due_extended event (extractor "page")
    crawler = m.SiteCrawler(m.load_config().sites["nhidcl_web"], {})
    evs = crawler._move_events({"moves": [("2026-12-15", "2026-12-29")], "closing_at": "2026-12-29"}, None, NOW,
                               "tender")
    assert [(e["event_type"], e["extractor"], e["data"]["delta_days"]) for e in evs] == [
        ("bid_due_extended", "page", 14)]


def test_detail_file_lists_site_documents_and_nit_money(engine):
    site = Site(_cmrl_pages())
    _crawl(engine, site, ["cmrl_web"])
    with engine.connect() as conn:
        t = conn.execute(select(db.tenders).where(db.tenders.c.tender_id == "cmrl_web:12080")).one()
        meta = conn.execute(select(db.tender_meta).where(db.tender_meta.c.tender_id == t.tender_id)).one()
    row = {"id": "cmrl-web-12080", "tender_id": "12080", "ref": t.ref_no, "portal": "cmrl_web",
           "url": "https://chennaimetrorail.org/nit-project/", "title": t.title, "title_plain": None, "org": t.org,
           "sector": meta.sector, "kind": meta.kind, "district": None, "state": "Tamil Nadu",
           "closing_original": None, "project": None}
    out = tender_detail.build_one(t, meta, json.loads(t.detail), row, [])
    assert out["source"] == "site" and out["docs_public"] is True
    assert [d["name"] for d in out["docs"]] == ["NIT Tender", "Pre Bid"]
    assert out["docs"][0]["url"] == CMRL_TDR80_NIT
    assert out["money"] == {"value": 1520300000, "value_basis": "approx_cost", "emd": 15000000}
    assert out["terms"]["period_days"] == 456 and out["page"] == CMRL_CIVIL
    assert not tender_detail.check({"tenders/d/x.json": out})


def test_land_documents_are_never_requested(engine, monkeypatch):
    pages = _cmrl_pages()
    pages[CMRL_CIVIL] = pages[CMRL_CIVIL].replace("TDR-80-NIT-1.pdf", "TDR-80-land-acquisition-NIT.pdf")
    site = Site(pages)
    _crawl(engine, site, ["cmrl_web"])
    assert not any(re.search(r"(?i)land|khasra|plot", u) for u in site.calls)


def test_nit_unit_header_several_works_and_fees():
    # one work under a column header that names the unit (MSRDC: "Cost of Work (in Rs. Millions)")
    one = parse_nit("Cost of Work (in Rs. Millions) ₹ 1,204.50 Completion period 24 months")
    assert one["approx_cost_inr"] == 1204500000 and "(in Rs. Millions)" in one["approx_cost_text"]
    # one notice for several works: no single value
    several = parse_nit("CP No. Package Length in km Cost of Work (in Rs. Millions) From To\n"
                        "1 NG-01 0+000 29+400 29.4 ₹ 12,004.71\n2 NG-02 29+400 58+850 29.45 ₹ 15,271.45\n"
                        "3 NG-03 58+850 94+100 35.25 ₹ 16,188.76\n Total 94.1 ₹ 43,464.92")
    assert "approx_cost_inr" not in several and several["several_works"] >= 3
    # a fee printed after "Bid Security" is not the security
    fee = parse_nit("Original Bank Guarantee against Bid Security, receipt of online payment of RFP Fee Rs. 10,00,000/-")
    assert "emd" not in fee
    assert parse_nit("5. Bid Security (EMD) Rs. 86,000/- Through Payment Gateway")["emd"] == 86000


def test_redaction_catches_split_and_listed_numbers():
    from infra_tracker.sources.state_expressway_common import redact
    for text in ("Mob. No.+91 75888 70099, Email:", "Telephone no. 1800 3070 2232", "Tel. No.: - /26400190",
                 "Tel.: (022) 26433826, 26517956/957, Email", "Fax: 022- 26417893.", "contact Tel 022 -\n26517900"):
        clean, n = redact(text)
        assert n and not re.search(r"\d{5}", clean), (text, clean)
    for keep in ("Mumbai - 400 028.", "NG-01 0+000 29+400 29.4 ₹ 12,004.71", "Tender ID 2026_MSRDC_123456_1",
                 "period 2026-2027", "chainage 72335 86300"):
        assert redact(keep) == (keep, 0)
