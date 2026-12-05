"""Change feed (Follow): changes_export.build_files over a small synthetic export."""

import json
import xml.etree.ElementTree as ET
from datetime import date

from infra_tracker import changes_export as C

TODAY = date(2026, 11, 25)
DASH = "https://datalakeg.nhai.gov.in/nhai/MISC/DataLakeGISDashboard"


def _reg(eid, et, old, new, observed, **extra):
    x = {"field": "f", "old": old, "new": new, "observed_on": observed, **extra}
    return {"id": eid, "event_type": et, "date": observed, "date_kind": "reported", "title": "t",
            "source": "nhai_dl", "source_url": DASH, "extra": x}


def _src(eid, etype, d, **kw):
    e = {"id": eid, "event_type": f"enrich_{etype}", "type": etype, "date": d, "date_kind": "actual", "curated": False,
         "confidence": 0.6, "extractor": "rule", "source": "news", "source_url": "https://news.example/a", "sources": []}
    e.update(kw)
    return e


def export():
    pkg = {
        "id": "nhai-n-01001-05007-gj", "agency": "NHAI",
        "name": "Delhi-Vadodara Greenfield Alignment (NH-148N) (Pkg-31) [Junction near Pratap nagar - Dodka]",
        "package_name": "Pkg-31",
        "plain": {"where": {"states": ["Gujarat"]}},
        "corridor": {"package_label": "Pkg 31", "name": "Delhi–Vadodara Expressway (NH-148N)",
                     "chain": [{"id": "corridor-dve", "name": "Delhi–Vadodara Expressway"},
                               {"id": "corridor-dme", "name": "Delhi–Mumbai Expressway"}]},
        "events": [
            _reg("s1", "registry_status_changed", "Under Construction (AD issued)", "PCC Issued, CC Pending",
                 "2026-11-10", old_status="under_construction", new_status="open_to_traffic"),
            _reg("d1", "scheduled_completion_changed", "2026-05-18", "2027-03-31", "2026-11-11"),
            _reg("c1", "registry_cost_changed", 10_000_000_000, 11_000_000_000, "2026-11-12"),
            _reg("p1", "progress_reported", 30.0, 45.0, "2026-11-13"),
            _reg("p2", "progress_reported", 45.0, 50.0, "2026-11-14"),  # +5: not a jump
            _src("e1", "opened_trial", "2026-04-13", curated=True, extractor="curated", confidence=0.95,
                 source="curated", source_url="https://deshgujarat.example/open"),  # before the window, curated
            _src("e2", "award", "2026-10-01"),  # rule extraction, 0.6: held back
            _src("e3", "completion", "2026-12-31", date_kind="planned", confidence=0.9),  # planned: not a change
            _src("e4", "inauguration", "2026-10-20", source="pib", source_url="https://pib.example/1",
                 sources=[{"source": "pib", "url": "https://pib.example/1", "quote_verified": True,
                           "title": "PM inaugurates Delhi Vadodara Greenfield Alignment stretch"}]),
            _src("e5", "opened", "2026-10-21", source="pib", sources=[{
                "source": "pib", "url": "https://pib.example/2", "quote_verified": True,
                "title": "Foot over bridges opened on the Delhi Vadodara Greenfield Alignment"}]),  # "on": not direct
            _src("e6", "opened", "2026-09-01", inherited_from="corridor-dve", confidence=0.9),
            {"id": "x1", "event_type": "registry_status_changed", "date": "2026-11-15", "source": "nhai_dl",
             "source_url": None, "extra": {"old_status": "open_to_traffic", "new_status": "completed",
                                           "observed_on": "2026-11-15"}},  # no source URL: never listed
        ],
    }
    dve = {"id": "corridor-dve", "type": "corridor", "name": "Delhi–Vadodara Expressway (NH-148N)", "aliases": [],
           "parent": {"id": "corridor-dme", "name": "Delhi–Mumbai Expressway"}, "states": ["Gujarat", "Rajasthan"],
           "events": [_src("ce1", "opened", "2026-09-01", confidence=0.9, source_url="https://pib.gov.in/dve")]}
    dme = {"id": "corridor-dme", "type": "corridor", "name": "Delhi–Mumbai Expressway", "aliases": [], "parent": None,
           "states": ["Gujarat"], "events": []}
    metro = {"id": "metro-x-blue", "name": "X Metro Blue Line", "plain": {"where": {"state": "Karnataka"}},
             "source": {"sources": [{"url": "https://m.example/1", "tier": "official", "date": "2026-11-20"},
                                    {"url": "https://m.example/2", "tier": "official", "date": "2026-11-01"},
                                    {"url": "https://m.example/4", "tier": "corp", "date": "2026-11-22"},
                                    {"url": "https://m.example/5", "tier": "official", "date": "2026-03-19"},
                                    {"url": "https://m.example/6", "tier": "news", "date": "2026-11-21"}]},
             "history": [{"snapshot_date": "2026-11-20", "changes": [{"field": "cost_scope"}, {"field": "cost_inr"}]}],
             "events": [
                 {"id": "m1", "event_type": "registry_cost_changed", "date": "2026-11-20", "source_url": "https://m.example/1",
                  "extra": {"old": 50_000_000_000, "new": 90_000_000_000, "observed_on": "2026-11-20"}},
                 {"id": "m2", "event_type": "scheduled_completion_changed", "date": "2027-12", "source_url": "https://m.example/2",
                  "extra": {"old": "2026-06", "new": "2027-12", "observed_on": "2026-11-19"}},
                 {"id": "m3", "event_type": "scheduled_completion_changed", "date": "2031-09", "source_url": "https://m.example/3",
                  "extra": {"old": None, "new": "2031-09", "observed_on": "2026-11-18"}},  # set, not moved
                 {"id": "m4", "event_type": "metro_section_opened", "date": "2026-11-22", "date_kind": "actual",
                  "source_url": "https://m.example/4", "extra": {"old": None, "new": 13.0, "observed_on": "2026-11-22"}},
                 # read today from an answer of March about an opening of 2023: old news, never dated today
                 {"id": "m5", "event_type": "metro_section_opened", "date": "2023-01-19", "date_kind": "actual",
                  "source_url": "https://m.example/5", "extra": {"old": 13.0, "new": 20.0, "observed_on": "2026-11-25"}},
                 {"id": "m6", "event_type": "scheduled_completion_changed", "date": "2030-09", "source_url": "https://m.example/5",
                  "extra": {"old": "2027-06", "new": "2030-09", "observed_on": "2026-11-25"}},
                 # the first status we read, and "now open" (the opening entry says it): not changes
                 {"id": "m7", "event_type": "registry_status_changed", "date": "2026-11-25", "source_url": "https://m.example/4",
                  "extra": {"old_status": "not_confirmed", "new_status": "under_construction", "observed_on": "2026-11-25"}},
                 {"id": "m8", "event_type": "registry_status_changed", "date": "2026-11-25", "source_url": "https://m.example/4",
                  "extra": {"old_status": "under_construction", "new_status": "partly_open", "observed_on": "2026-11-25"}},
                 # a news report of a new date: listed for followers, never a headline
                 {"id": "m9", "event_type": "scheduled_completion_changed", "date": "2028-03", "source_url": "https://m.example/6",
                  "extra": {"old": "2027-12", "new": "2028-03", "observed_on": "2026-11-21"}},
             ]}
    rail = {"id": "rail-ir-a-b-doubling", "name": "A – B Doubling", "plain": {"where": {"states": ["Andhra Pradesh"]}},
            "events": [{"id": "r1", "event_type": "rail_section_commissioned", "date": "2026-07-29",
                        "title": "Section A to C (27 km) reported commissioned", "source_url": "https://sansad.example/1"},
                       {"id": "r2", "event_type": "registry_status_changed", "date": "2026-11-12", "source_url": None,
                        "extra": {"old_status": "not_published", "new_status": "sanctioned", "observed_on": "2026-11-12"}}]}
    tenders = {"rows": [
        {"id": "cppp-1", "project": pkg["id"], "status": "live", "published": "2026-11-01",
         "closing_current": "2026-12-17T16:00", "title": "Overlay with SMA " + "x" * 200, "url": "https://etenders.example/"},
        {"id": "cppp-2", "project": pkg["id"], "status": "closed", "published": "2026-11-02",
         "closing_current": "2026-11-10T16:00", "title": "Closed one", "url": "https://etenders.example/"},
        {"id": "cppp-3", "project": pkg["id"], "status": "live", "published": "2026-01-02",
         "closing_current": "2026-12-10T16:00", "title": "Too old", "url": "https://etenders.example/"},
    ]}
    return {
        "index.json": {"contract_version": "2.9", "freshness": {"nhai_datalake": {"first_snapshot_date": "2026-11-07"}}},
        "corridors.min.json": {"rows": [
            {"id": "corridor-dve", "name": dve["name"], "aliases": [], "parent": "corridor-dme", "works_packages": 32,
             "kind": "section"},
            {"id": "corridor-dme", "name": dme["name"], "aliases": [], "parent": None, "works_packages": 90,
             "kind": "expressway"}]},
        f"projects/{pkg['id']}.json": pkg, "projects/corridor-dve.json": dve, "projects/corridor-dme.json": dme,
        "metro/lines/metro-x-blue.json": metro, "rail/projects/rail-ir-a-b-doubling.json": rail,
        "tenders/gujarat.json": tenders,
        "metro/awards.json": {"rows": [{"id": "aw1", "date": "2026-10-13", "scope": "line", "line": "metro-x-blue",
                                        "contractor": "M/s Y", "what": "Depot works", "source": {"url": "https://corp.example/a"}}]},
    }


def entries(built):
    return json.loads(built["files"]["changes/recent.json"])["entries"]


def test_gate_matches_the_site_rule():
    st = C.name_stems(["Delhi-Vadodara Greenfield Alignment (NH-148N) (Pkg-31)", "Pkg-31"])
    assert st["phrases"] == ["delhi vadodara alignment"]
    pib = lambda title, typ="opened": {"type": typ, "source": "pib", "confidence": 0.6, "sources": [
        {"source": "pib", "title": title, "quote_verified": True}]}
    assert C.firm_event(pib("PM opens Delhi Vadodara Alignment"), st) == "pib_title"
    assert C.firm_event(pib("Works on the Delhi Vadodara Alignment"), st) is None  # "on": works on the road
    assert C.firm_event(pib("PM lays foundation of Delhi Vadodara Alignment"), st) is None  # title says another event
    assert C.firm_event(pib("Cabinet approves Delhi Vadodara Alignment", "sanction"), st) == "pib_title"
    assert C.firm_event({"curated": True}, st) == "curated"
    assert C.firm_event({"confidence": 0.8, "extractor": "tender"}, st) == "tender"
    assert C.firm_event({"confidence": 0.85}, st) == "confidence"
    assert C.firm_event({"confidence": 0.75}, st) is None
    chain = C.name_stems(["Delhi–Mumbai Expressway", "DME"])
    inh = {**pib("DME inaugurated by PM", "inauguration"), "inherited_from": "corridor-dme"}
    assert C.firm_event(inh, st) is None and C.firm_event(inh, st, chain) == "pib_title"


def test_human_title():
    assert C.human_title("x", {"package_label": "Pkg 31", "name": "Delhi–Vadodara Expressway (NH-148N)"}) == \
        "Delhi–Vadodara Expressway · Package 31"
    assert C.human_title("Six Laning of Varanasi to Aurangabad from km 786 to km 978", None) == \
        "Six Laning of Varanasi to Aurangabad"


def test_what_counts_as_a_change():
    b = C.build_files(export(), TODAY, ledger=None, site_url="https://site.example")
    es = entries(b)
    pkg = {e["key"]: e for e in es if e["id"] == "nhai-n-01001-05007-gj"}
    texts = sorted(e["text"] for e in pkg.values())
    assert "Now open, some work left; was being built" in texts
    assert "Due date pushed back to 31-Mar-2027 from 18-May-2026" in texts
    assert "Cost rose to ₹1,100.00 crore from ₹1,000.00 crore (+10.0%)" in texts
    assert "Work done jumped to 45% from 30%" in texts
    assert "Opened on trial on 13-Apr-2026" in texts  # curated, recorded in the window
    assert "Inaugurated on 20-Oct-2026" in texts  # PIB title names the project
    assert not any("50%" in t for t in texts)  # +5 points
    assert not any(t.startswith("Contract awarded") for t in texts)  # unverified award held back
    assert not any("31-Dec-2026" in t for t in texts)  # planned
    assert sum(t == "Opened to traffic on 21-Oct-2026" for t in texts) == 0  # "on the …": not direct
    assert not any(t.startswith("Now done;") for t in texts)  # no source URL
    assert b["stats"]["skipped_no_source"] == 1  # the highway one (the rail one is a first status: not a change)
    tender = [e for e in pkg.values() if e["type"] == "tender"]
    assert len(tender) == 1 and tender[0]["text"].startswith("New tender, bids due 17-Dec-2026: Overlay with SMA")
    assert len(tender[0]["text"]) < 160 and tender[0]["text"].endswith("…")
    for e in pkg.values():
        assert e["name"] == "Delhi–Vadodara Expressway · Package 31"
        assert e["in"] == ["corridor-dve", "corridor-dme"] and e["states"] == ["gujarat"]
        assert e["url"].startswith("https://")
    # registry changes are seen on their snapshot date; first run: other facts on their date, never before the tracker
    by_text = {e["text"]: e for e in pkg.values()}
    assert by_text["Now open, some work left; was being built"]["seen"] == "2026-11-10"
    assert by_text["Opened on trial on 13-Apr-2026"]["seen"] == "2026-11-07"
    assert by_text["Inaugurated on 20-Oct-2026"]["seen"] == "2026-11-07"
    # metro: a figure whose scope changed the same day is not comparable; a target set for the first time is not a move
    m = sorted(e["text"] for e in es if e["id"] == "metro-x-blue")
    assert "New cost ₹9,000.00 crore; not comparable with the earlier ₹5,000.00 crore" in m
    assert "Due date pushed back to Dec-2027 from Jun-2026" in m
    assert not any("Sep-2031" in t for t in m)
    assert "First section opened, 13 km" in m and "Contract awarded on 13-Oct-2026: Depot works" in m
    # dates are the facts' own: an opening of 2023 and a March answer read this week are outside the window
    assert not any("20 km now open" in t for t in m) and not any("Sep-2030" in t for t in m)
    assert not any(t.startswith("Now ") for t in m)  # first status / "now open": not changes
    md = {e["text"]: e for e in es if e["id"] == "metro-x-blue"}
    assert md["Due date pushed back to Dec-2027 from Jun-2026"]["date"] == "2026-11-01"  # the source's date, seen later
    assert md["Due date pushed back to Dec-2027 from Jun-2026"]["seen"] == "2026-11-19"
    # headlines: official sources only, one per event, never an inherited copy; anything else is "reported by
    # <outlet>, not yet official", in its own tier, never a headline
    late = md["Due date pushed back to Mar-2028 from Dec-2027"]
    assert late["tier"] == "reported" and not late.get("headline") and late["reported_by"] == "m.example"
    assert late["reported_note"] == "Reported by m.example, not yet official"
    assert md["First section opened, 13 km"]["tier"] == "official" and md["First section opened, 13 km"]["headline"]
    assert all(e["tier"] in ("official", "reported") for e in es)
    assert all(bool(e.get("headline")) <= (e["tier"] == "official") for e in es)
    assert all(("reported_by" in e) == (e["tier"] == "reported") for e in es)
    assert not any(e.get("headline") for e in es if e.get("via"))
    trial = by_text["Opened on trial on 13-Apr-2026"]  # curated, but its source is not an official page
    assert trial["tier"] == "reported" and not trial.get("headline") and trial["reported_by"]
    r = [e for e in es if e["id"] == "rail-ir-a-b-doubling"]
    assert [e["text"] for e in r] == ["A to C (27 km) reported open on 29-Jul-2026"]
    # newest first
    ds = [e["date"] for e in es]
    assert ds == sorted(ds, key=lambda d: d if len(d) == 10 else d + "-00", reverse=True)
    assert all(e["kind"] in C.KINDS and e["type"] in C.TYPES for e in es)


def test_feeds_are_rss_and_corridor_feeds_hold_their_packages():
    b = C.build_files(export(), TODAY, ledger=None, site_url="https://site.example")
    f = b["files"]
    assert {"feeds/all.xml", "feeds/state/gujarat.xml", "feeds/state/karnataka.xml", "feeds/c/dve.xml",
            "feeds/c/dme.xml"} <= set(f)
    for rel, data in f.items():
        if rel.endswith(".xml"):
            root = ET.fromstring(data)
            assert root.tag == "rss" and root.get("version") == "2.0"
            ch = root.find("channel")
            assert ch.find("title").text and ch.find("link").text.startswith("https://site.example")
            for it in ch.findall("item"):
                assert it.find("link").text.startswith("https://site.example/")
                assert it.find("guid").text.startswith("kch-") and it.find("pubDate").text
    dve = ET.fromstring(f["feeds/c/dve.xml"]).find("channel")
    titles = [i.find("title").text for i in dve.findall("item")]
    assert any(t.startswith("Delhi–Vadodara Expressway · Package 31: Now open") for t in titles)
    # the corridor's own opening is listed once (the package's inherited copy is left out of this feed)
    assert sum("Opened to traffic on 01-Sep-2026" in t for t in titles) == 1
    allf = ET.fromstring(f["feeds/all.xml"]).find("channel")
    assert sum("Opened to traffic on 01-Sep-2026" in i.find("title").text for i in allf.findall("item")) == 1
    # but a follower of the package sees it in the JSON (marked via the corridor)
    via = [e for e in entries(b) if e.get("via")]
    assert len(via) == 1 and via[0]["id"] == "nhai-n-01001-05007-gj" and via[0]["via"] == "corridor-dve"
    ka = ET.fromstring(f["feeds/state/karnataka.xml"]).find("channel")
    assert all(i.find("category").text == "metro" for i in ka.findall("item")) and ka.findall("item")


def test_ledger_keeps_first_seen_and_dates_new_facts_today():
    ex = export()
    b1 = C.build_files(ex, TODAY, ledger=None)
    led = b1["ledger"]
    e1 = {e["key"]: e for e in entries(b1)}
    ex["projects/nhai-n-01001-05007-gj.json"]["events"].append(
        _src("new", "termination", "2026-11-20", confidence=0.95, source_url="https://news.example/t"))
    b2 = C.build_files(ex, date(2026, 11, 26), ledger=led)
    e2 = {e["key"]: e for e in entries(b2)}
    assert all(e2[k]["seen"] == v["seen"] for k, v in e1.items() if k in e2)
    new = [e for k, e in e2.items() if k not in e1]
    assert [(e["text"], e["seen"]) for e in new] == [("Contract cancelled on 20-Nov-2026", "2026-11-26")]
    # a tender that closed stays once it was listed while live
    ex["tenders/gujarat.json"]["rows"][0]["status"] = "closed"
    b3 = C.build_files(ex, date(2026, 11, 27), ledger=b2["ledger"])
    assert any(e["type"] == "tender" for e in entries(b3))
    assert not any(e["type"] == "tender" for e in entries(C.build_files(ex, TODAY, ledger=None)))


def test_split_by_month_when_over_budget(monkeypatch):
    monkeypatch.setattr(C, "SIZE_BUDGET", 2500)
    b = C.build_files(export(), TODAY, ledger=None)
    rec = json.loads(b["files"]["changes/recent.json"])
    assert rec["months"] and rec["total"] > rec["count"]
    for m in rec["months"]:
        assert m["path"] in b["files"]
    total = rec["count"] + sum(m["count"] for m in rec["months"])
    assert total == rec["total"]


def test_write_check_and_stale(tmp_path):
    (tmp_path / "feeds" / "c").mkdir(parents=True)
    (tmp_path / "feeds" / "c" / "gone.xml").write_text("<rss/>")
    b = C.build_files(export(), TODAY, ledger=None)
    res = C.write(b, tmp_path, ledger_path=tmp_path / "ledger.json")
    assert res["removed"] == 1 and not (tmp_path / "feeds" / "c" / "gone.xml").exists()
    assert C.check(tmp_path) == []
    assert C.load_ledger(tmp_path / "ledger.json") == b["ledger"]
    (tmp_path / "feeds" / "all.xml").write_text("<rss><channel>")
    assert any("not well-formed" in e for e in C.check(tmp_path))


def test_strings_exist():
    from infra_tracker import plain
    keys = set(plain.strings())
    for fam, sts in (("hw", plain.STATUS_KEYS), ("metro", ("awaiting_approval", "approved_not_started",
                     "under_construction", "partly_open", "fully_open", "on_hold", "not_confirmed")),
                     ("rail", ("sanctioned", "sanctioned_not_started", "under_construction", "partly_commissioned",
                               "commissioned", "not_published"))):
        for s in sts:
            assert f"changes.status.{fam}.{s}" in keys
    for t in C.EVENT_TYPES:
        assert f"changes.event.{t}" in keys


def test_event_tier_official_hosts_company_filings_and_news():
    """Headlines are official-tier only: agencies, PIB, Parliament, tender portals, exchanges; a company's own
    investor-relations page is official for an award and nothing else; a news site is always 'reported'."""
    assert C.event_tier("https://pib.gov.in/PressReleasePage.aspx?PRID=1", "inauguration") == "official"
    assert C.event_tier("https://sansad.in/getFile/loksabhaquestions/annex/1.pdf", "award") == "official"
    assert C.event_tier("https://etenders.gov.in/eprocure/app", "retender") == "official"
    assert C.event_tier("https://www.bseindia.com/xml-data/corpfiling/x.pdf", "award") == "official"
    assert "ashokabuildcon.com" in C.company_hosts()
    assert C.event_tier("https://www.ashokabuildcon.com/files/loa.pdf", "award") == "official"
    assert C.event_tier("https://www.ashokabuildcon.com/files/l1.pdf", "bid_l1") == "reported"
    assert C.event_tier("https://deshgujarat.com/2026/11/19/x/", "bid_l1") == "reported"
    assert C.event_tier("https://www.business-standard.com/x", "award") == "reported"
    assert C.event_tier("https://notashokabuildcon.com/x", "award") == "reported"
    assert C.outlet("https://www.deshgujarat.com/2026/x") == "deshgujarat.com"
    es = [{"id": "p1", "type": "event", "event": "bid_l1", "date": "2026-11-17", "tier": "reported"},
          {"id": "p1", "type": "event", "event": "award", "date": "2026-11-20", "tier": "official"}]
    assert C.mark_headlines(es) == 1 and not es[0].get("headline") and es[1]["headline"]


def test_a_target_changed_by_source_precedence_is_not_a_change():
    """An official date now leads over a news one (metro_registry, RC4): nobody re-dated the work, so no "pushed back"
    entry; a move to a news date the official one has since replaced is not reported either. Real re-dating stays."""
    files = export()
    card = files["metro/lines/metro-x-blue.json"]
    card["raw"] = {"target_tier": "official"}
    card["events"] = [
        {"id": "p1", "event_type": "scheduled_completion_changed", "date": "2028-12", "source_url": "https://m.example/1",
         "extra": {"old": "2027-03", "new": "2028-12", "observed_on": "2026-11-20", "source": "corp",
                   "correction": "source_precedence"}},
        {"id": "p2", "event_type": "scheduled_completion_changed", "date": "2026-12", "source_url": "https://m.example/6",
         "extra": {"old": "2026-06", "new": "2026-12", "observed_on": "2026-11-21", "source": "news"}},
        {"id": "p3", "event_type": "scheduled_completion_changed", "date": "2027-12", "source_url": "https://m.example/2",
         "extra": {"old": "2026-06", "new": "2027-12", "observed_on": "2026-11-19", "source": "sansad"}},
    ]
    m = [e["text"] for e in entries(C.build_files(files, TODAY, ledger=None, site_url="https://site.example"))
         if e["id"] == "metro-x-blue"]
    assert "Due date pushed back to Dec-2027 from Jun-2026" in m  # an official re-dating
    assert not any("Dec-2028" in t for t in m) and not any("Dec-2026 from Jun-2026" in t for t in m)


def test_a_metro_opening_is_reported_in_its_own_words():
    files = export()
    card = files["metro/lines/metro-x-blue.json"]
    card["events"] = [{"id": "o1", "event_type": "metro_section_opened", "date": "2026-11-13", "date_kind": "actual",
                       "source_url": "https://m.example/4",
                       "extra": {"opening": True, "section": "Kalena Agrahara – Tavarekere", "km": 7.5,
                                 "observed_on": "2026-11-20"}}]
    m = {e["text"]: e for e in entries(C.build_files(files, TODAY, ledger=None, site_url="https://site.example"))
         if e["id"] == "metro-x-blue"}
    e = m["Kalena Agrahara – Tavarekere (7.5 km) opened on 13-Nov-2026"]
    assert e["date"] == "2026-11-13" and e["type"] == "event"
