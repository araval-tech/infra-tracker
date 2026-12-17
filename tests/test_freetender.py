"""FreeTender's open data (sources/freetender.py, config/freetender.toml; the owner's decision of 17-Dec-2026): the
monthly files read once a day (the list first, an unchanged file not fetched again), India's rows from the mapped
portals kept by each portal's org rules and the title classifier, titles and buyers cleaned before anything is stored,
duplicates of the tenders held (the portal's Tender ID, else title and closing day) stored with `same_as`, closing
dates kept day by day (a later one is an extension), the day only of FreeTender's mixed-zone times, and the citizen
export: every row and detail file says it came via FreeTender (licence, link, the portal it was read from, not checked
against it), one copy of a twin group listed, "closing date passed, per FreeTender" and never "bids closed", no story.
Offline: seven real rows of FreeTender's December 2026 file (tests/fixtures/freetender_2026_12_sample.csv; FreeTender,
freetender.net, CC BY 4.0) and synthetic ones, an httpx MockTransport, a fixed clock."""

from __future__ import annotations

import csv
import gzip
import io
import json
import re
from datetime import date
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from infra_tracker import db
from infra_tracker.sources import freetender as ft
from infra_tracker.sources.gepnic import load_portals

FIX = Path(__file__).parent / "fixtures"
NOW = "2026-12-17T04:30:00+00:00"  # 10:00 IST
LIST = "https://freetender.net/svc/open-data/"
DEC = "https://freetender.net/media/open-data/freetender-tenders-2026-12.csv.gz"
NOV = "https://freetender.net/media/open-data/freetender-tenders-2026-11.csv.gz"
PERSONAL = re.compile(r"9876543210|example\.com|Ram Kumar")


def sample_rows() -> list[dict]:
    with open(FIX / "freetender_2026_12_sample.csv", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def synthetic(**kw) -> dict:
    base = {"id": "9000001", "url": "https://freetender.net/tender/x-2026_nhai_999001_1", "title": "x", "buyer": "",
            "country": "IN", "region": "Central", "city": "", "sector": "construction-infrastructure",
            "subcategory": "", "notice_type": "tender", "procurement_type": "", "published_date": "2026-12-05",
            "closing_date": "2026-12-24T09:30:00+00:00", "value_amount": "", "currency": "",
            "source": "CPPP — Central Public Procurement Portal", "source_licence": "Public tender notice; see policy_note"}
    return {**base, **kw}


EXTRA = [
    # NHAI's tender on CPPP that we hold as read on 28-Nov (closing 10-Dec); FreeTender's copy closes 24-Dec
    synthetic(id="9000001", url="https://freetender.net/tender/four-laning-2026_nhai_999001_1",
              title="Four laning of Kharar Ludhiana section of NH-95 (Package 2) on HAM",
              buyer="National Highways Authority of India · Regional Office Chandigarh", value_amount="9870000000.00",
              currency="INR"),
    # a title naming a private person and a phone number (synthetic): cleaned before it is stored
    synthetic(id="9000002", url="https://freetender.net/tender/road-2026_pwd_777001_1", source="Uttar Pradesh — eTender",
              region="Uttar Pradesh", buyer="Public Works Department, Uttar Pradesh · Chief Engineer Lucknow Zone",
              title="Construction of CC road from the house of Shri Ram Kumar to village Bhitauli, contact 9876543210",
              published_date="2026-12-08", closing_date="2026-12-20T12:00:00+00:00", value_amount="2500000.00",
              currency="INR"),
    # an award notice: never read as a tender
    synthetic(id="9000003", url="https://freetender.net/tender/award-2026_pwd_777002_1", source="Uttar Pradesh — eTender",
              buyer="Public Works Department, Uttar Pradesh", notice_type="award",
              title="Award of construction of bridge on Gomti river"),
]


def csv_bytes(rows: list[dict], gz: bool = True) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(synthetic().keys()))
    w.writeheader()
    for r in rows:
        w.writerow(r)
    data = buf.getvalue().encode()
    return gzip.compress(data) if gz else data


def listing(dec_rows: int, dec_bytes: int, nov_rows: int = 0) -> dict:
    return {"updated": "2026-12-17T03:00:00+00:00", "licence": "CC BY 4.0", "files": [
        {"month": "2026-12", "file": "freetender-tenders-2026-12.csv.gz", "url": DEC, "rows": dec_rows,
         "bytes": dec_bytes, "partial": True},
        {"month": "2026-11", "file": "freetender-tenders-2026-11.csv.gz", "url": NOV, "rows": nov_rows,
         "bytes": 80, "partial": False}]}


class FT:
    """Serves FreeTender's list and files; records every request (url, headers)."""

    def __init__(self, dec: bytes, nov: bytes, lst: dict):
        self.dec, self.nov, self.lst = dec, nov, lst
        self.calls: list[tuple[str, dict]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.calls.append((url, dict(request.headers)))
        assert request.headers["user-agent"] == "infra-tracker/0.1" and "referer" not in request.headers
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-Agent: *\nAllow: /\nDisallow: /login\nDisallow: /*?\n")
        if url == LIST:
            return httpx.Response(200, json=self.lst)
        if url == DEC:
            return httpx.Response(200, content=self.dec, headers={"content-type": "application/gzip"})
        if url == NOV:
            return httpx.Response(200, content=self.nov, headers={"content-type": "application/gzip"})
        return httpx.Response(404, text="not found")


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(db, "now_iso", lambda: NOW)


def _hold(engine, tid, source, org, closing, title="held copy", state="Punjab", sector="road"):
    with engine.begin() as conn:
        conn.execute(db.tenders.insert().values(tender_id=tid, source=source, org=org, org_chain=org, ref_no=None,
                                                title=title, status="live", closing_at=closing,
                                                published_at="2026-11-20", first_seen_at="2026-11-20T01:00:00+00:00",
                                                last_seen_at="2026-11-28T01:00:00+00:00", current_version=1))
        conn.execute(db.tender_meta.insert().values(tender_id=tid, portal=source.removeprefix("gepnic_"),
                                                    native_id=tid.split(":")[-1], org_decision="include",
                                                    sector=sector, kind="works", state=state))


def _run(engine, site: FT):
    return ft.crawl(engine, {}, log=lambda *a: None, transport=httpx.MockTransport(site.handler),
                    sleep=lambda s: None, rules=load_portals().rules)


def _ft(engine):
    with engine.connect() as conn:
        return {t.tender_id: t for t in conn.execute(select(db.tenders).where(db.tenders.c.source == "freetender"))}


# --- configuration and pure helpers ----------------------------------------------------------------------------------

def test_config():
    c = ft.load_config()
    assert (c.licence, c.site, c.months_back, c.carries_corrigenda) == ("CC BY 4.0", "https://freetender.net", 1, False)
    keys = {p.key for p in c.portals.values()}
    assert {"up", "cppp", "eprocure", "mp", "rj", "tn", "kl", "pmgsy"} <= keys
    assert not any("GeM" in s or "Defence" in s or "Bank" in s for s in c.portals)
    assert set(keys) - {"pmgsy"} <= set(load_portals().portals)  # every other key is one of our GePNIC portals


def test_helpers():
    assert ft.gepnic_id("https://freetender.net/tender/new-construction-2026_uprrd_150191_1") == "2026_UPRRD_150191_1"
    assert ft.gepnic_id("https://freetender.net/tender/notice-for-requirement-of-premises-270802-tender") is None
    # FreeTender labels every time "+00:00": a third are India's time, two thirds UTC: only the day is kept
    assert ft.ft_day("2026-12-21T10:30:00+00:00") == "2026-12-21" and ft.ft_day("") is None
    assert ft.months_to_read(date(2026, 12, 17)) == ["2026-11", "2026-12"]
    assert ft.months_to_read(date(2027, 1, 3), 2) == ["2026-11", "2026-12", "2027-01"]
    assert ft.buyer_chain("UPRRDA · CE-PWD · SE-PWD") == "UPRRDA||CE-PWD||SE-PWD"
    assert ft.value_inr({"value_amount": "8580900.00", "currency": "INR"}) == 8580900
    assert ft.value_inr({"value_amount": "100.00", "currency": "USD"}) is None
    # an already decompressed file (a server's gzip content-encoding) reads the same as the gzip file
    rows = sample_rows()
    assert [r["id"] for r in ft.read_rows(csv_bytes(rows))] == [r["id"] for r in ft.read_rows(csv_bytes(rows, gz=False))]


# --- the run -----------------------------------------------------------------------------------------------------------

def test_run_keeps_transport_works_and_dedupes(engine):
    _hold(engine, "2026_NHAI_999001_1", "cppp", "National Highways Authority of India", "2026-12-10T15:00",
          title="Four laning of Kharar Ludhiana section of NH-95 (Package 2) on HAM")
    dec = csv_bytes(sample_rows() + EXTRA)
    site = FT(dec, csv_bytes([]), listing(10, len(dec)))
    res = _run(engine, site)
    assert res["status"] == "works", res
    c = res["counts"]
    held = _ft(engine)
    # kept: the two PMGSY road works, MP's SH-72 and Rajasthan's expressway (real rows), NHAI's and UP's (synthetic)
    assert set(held) == {"freetender:1476756", "freetender:1518097", "freetender:1464731", "freetender:1486189",
                         "freetender:9000001", "freetender:9000002"}
    # dropped: GeM and a bank (other sources), SGPGI's reagents (not selected / not transport), an award notice
    assert c["gem"] == 1 and c["other_source"] == 2 and c["not_a_tender"] == 1
    assert c.get("org_excluded", 0) + c.get("not_transport", 0) == 1
    # FreeTender's copy of the tender we hold from CPPP: same_as by Tender ID, and the later closing is an extension
    d = json.loads(held["freetender:9000001"].detail)
    assert (d["same_as"], d["same_as_by"], d["native_id"]) == ("2026_NHAI_999001_1", "id", "2026_NHAI_999001_1")
    with engine.connect() as conn:
        ev = list(conn.execute(select(db.events).where(db.events.c.item_id == "freetender:9000001",
                                                       db.events.c.event_type == "bid_due_extended")).mappings())
        meta = {m.tender_id: m for m in conn.execute(select(db.tender_meta).where(
            db.tender_meta.c.tender_id.in_(list(held))))}
        cost = conn.execute(select(db.costs).where(db.costs.c.item_id == "freetender:1464731")).mappings().one()
    assert len(ev) == 1 and ev[0]["extractor"] == "twin" and json.loads(ev[0]["data"])["old"] == "2026-12-10"
    # where FreeTender read it and what it said, kept on the row; the stated value as an estimate
    mp = json.loads(held["freetender:1464731"].detail)
    assert (mp["origin"], mp["origin_portal"], mp["tender_value"]) == ("Madhya Pradesh — mptenders", "mp", 15630200000)
    assert mp["source_page"].startswith("https://freetender.net/tender/") and mp["freetender"]["closing_seen"] == [
        ["2026-12-17", "2027-01-11"]]
    assert held["freetender:1464731"].closing_at == "2027-01-11" and cost["amount_inr"] == 15630200000
    assert meta["freetender:1464731"].portal == "freetender" and meta["freetender:1464731"].state == "Madhya Pradesh"
    assert meta["freetender:1476756"].native_id == "2026_UPRRD_150191_1"
    # PMGSY names no state: the buyer's (CGRRDA: Chhattisgarh, UPRRDA: Uttar Pradesh)
    assert meta["freetender:1518097"].state == "Chhattisgarh" and meta["freetender:1476756"].state == "Uttar Pradesh"
    # nothing personal stored: the title cleaned before the tenders row and the raw store
    up = held["freetender:9000002"]
    assert not PERSONAL.search(up.title + (up.detail or ""))
    for p in Path(engine.url.database).parent.rglob("*.gz"):
        assert not PERSONAL.search(gzip.decompress(p.read_bytes()).decode("utf-8", "replace"))
    # politeness: robots first, the list, then the two files (the file as stored: no transfer decoding)
    urls = [u for u, _ in site.calls]
    assert urls[0] == "https://freetender.net/robots.txt" and urls[1] == LIST and set(urls[2:]) == {DEC, NOV}
    assert all(h.get("accept-encoding") == "identity" for u, h in site.calls if u.endswith(".csv.gz"))
    assert not any("/tender/" in u or "?" in u for u in urls)  # never a notice or search page


def test_second_day_unchanged_file_not_fetched_and_moves_kept(engine):
    dec = csv_bytes(sample_rows())
    site = FT(dec, csv_bytes([]), listing(7, len(dec)))
    _run(engine, site)
    # the next day FreeTender's list shows the same files: only the list is read
    site2 = FT(dec, csv_bytes([]), listing(7, len(dec)))
    res2 = _run(engine, site2)
    assert [u for u, _ in site2.calls if u.endswith(".csv.gz")] == [] and res2["counts"]["files_unchanged"] == 2
    # a later file moves MP's closing date: a bid_due_extended event (a diff, as a portal's) and the day it was seen
    rows = [dict(r, closing_date="2027-01-25T10:00:00+00:00") if r["id"] == "1464731" else r for r in sample_rows()]
    dec3 = csv_bytes(rows)
    site3 = FT(dec3, csv_bytes([]), listing(7, len(dec3) + 1))
    res3 = _run(engine, site3)
    assert res3["counts"]["closing_moved"] == 1
    t = _ft(engine)["freetender:1464731"]
    assert t.closing_at == "2027-01-25"
    with engine.connect() as conn:
        ev = list(conn.execute(select(db.events).where(db.events.c.item_id == t.tender_id,
                                                       db.events.c.event_type == "bid_due_extended")).mappings())
    assert len(ev) == 1 and ev[0]["extractor"] == "diff"


# --- the citizen export ------------------------------------------------------------------------------------------------

def test_export_attribution_twins_and_wording(engine):
    from infra_tracker import tender_detail, tender_export, tender_history
    _hold(engine, "2026_NHAI_999001_1", "cppp", "National Highways Authority of India", "2026-12-10T15:00",
          title="Four laning of Kharar Ludhiana section of NH-95 (Package 2) on HAM")
    dec = csv_bytes(sample_rows() + EXTRA)
    _run(engine, FT(dec, csv_bytes([]), listing(10, len(dec))))
    with engine.connect() as conn:
        rows, _ = tender_export.build_rows(conn, date(2026, 12, 17))
    by = {r["_tid"]: r for r in rows}
    # one copy of the twins: FreeTender's closes later (24-Dec) than the portal's frozen copy (10-Dec)
    assert "freetender:9000001" in by and "2026_NHAI_999001_1" not in by
    r = by["freetender:1464731"]
    a = r["aggregator"]
    assert (r["portal"], r["url"], r["tender_id"]) == ("freetender", a["page"], "2026_MPRDC_552830_1")
    assert (a["name"], a["licence"], a["site"], a["checked"], a["corrigenda"]) == (
        "FreeTender", "CC BY 4.0", "https://freetender.net", False, False)
    assert a["origin"] == "MP Tenders" and a["read"] == "2026-12-17"
    assert tender_export._public(r)["aggregator"] == a and "aggregator" not in tender_export._public(
        {**r, "aggregator": None})
    agg = tender_export._agg(rows)
    assert agg["via_aggregator"] == 6 and agg["via_aggregator_live"] == 6  # all six close after 17-Dec
    # the detail file: source aggregator, FreeTender's page, the attribution without the day (files stay stable)
    with engine.connect() as conn:
        t = conn.execute(select(db.tenders).where(db.tenders.c.tender_id == "freetender:1464731")).one()
        m = conn.execute(select(db.tender_meta).where(db.tender_meta.c.tender_id == t.tender_id)).one()
    out = tender_detail.build_one(t, m, json.loads(t.detail), r, [])
    assert out["source"] == "aggregator" and out["page"] == a["page"] and out["docs"] == []
    assert out["aggregator"]["licence"] == "CC BY 4.0" and "read" not in out["aggregator"]
    assert out["money"]["value"] == 15630200000 and not tender_detail.check({"tenders/d/x.json": out})
    # a FreeTender row past its closing date: "closing date passed, per FreeTender as last read", never bids closed
    entry = tender_history._tender_entry({**r, "status": "closed", "closing_current": "2026-12-10"}, date(2026, 12, 17))
    assert entry["outcome"] == {"key": "closing_passed", "date": "2026-12-10", "read": "2026-12-17"}
    assert "FreeTender" in entry["sources"][0]["label"] and "MP Tenders" in entry["sources"][0]["label"]


def test_no_story_from_freetender_rows(tmp_path):
    from infra_tracker import news_detect as N
    d = tmp_path / "data"
    (d / "tenders").mkdir(parents=True)
    (d / "tenders" / "index.json").write_text(json.dumps({"portals": [{"key": "freetender", "last_read": "2026-12-17"}]}))
    row = {"org": "Rajasthan State Road Development and Construction Corporation", "sector": "road", "kind": "works",
           "published": "2026-12-11", "closing_original": "2026-12-15", "closing_current": "2026-12-15",
           "est_cost_inr": 59513653549, "est_cost_basis": "tender_value", "est_cost_is_estimate": False,
           "portal": "freetender", "id": "freetender-1486189", "title": "Construction of Kotputli Kishangarh expressway",
           "aggregator": {"name": "FreeTender", "corrigenda": False}}
    (d / "tenders" / "rajasthan.json").write_text(json.dumps({"rows": [row]}))
    ctx = N.Ctx(d, None, date(2026, 12, 17), cfg={"detect": dict(N.DEFAULTS), "official_hosts": []})
    assert N._tender_rows(ctx) == []
    assert N.detect(ctx, only=["bids_closed"]) == []
