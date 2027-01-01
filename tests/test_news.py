"""News: detection rules, the mechanical check, prompts, the claude -p wrapper (mocked), geocoding helpers, pictures."""
from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path

import pytest

from infra_tracker import news_ai, news_check, news_detect as N, news_geocode as G, news_pictures as P


@pytest.fixture(autouse=True)
def _no_national_context(monkeypatch):
    """No test reads this machine's national OpenStreetMap context (data/osm/national/, 45 MB, not on every machine):
    a test that draws a traced map gives its own."""
    from infra_tracker import news_preview
    monkeypatch.setattr(news_preview, "_national_context", lambda: None)


# ------------------------------------------------------------------------------------------------ helpers
def test_money_and_dates_in_words():
    assert N.crore_text(14650000000) == "₹1,465 crore"
    assert N.crore_text(306951200000) == "₹30,695.12 crore"
    assert N.crore_text(67700000) == "₹6.77 crore"
    assert N.crore_text(4500000) == "₹45 lakh"
    assert N.date_text("2026-11-20") == "20 November 2026"
    assert N.date_text("2026-10") == "October 2026"
    assert N.group_indian(1234567) == "12,34,567"


def test_tidy_name_drops_a_cut_bracket():
    assert N.tidy_name("4L of Haridwar – Nagina section (Design Ch. LME") == "4L of Haridwar – Nagina section"
    assert N.tidy_name("Rehabilitation of Chorma - Bairgania Section of…") == "Rehabilitation of Chorma - Bairgania Section"


def test_stretch_ends_from_a_tender_title():
    t = "Construction of 4.62 km Elevated Viaduct from Dudheshwar to Vadaj, including 3 Nos. Elevated Stations"
    assert N.stretch_ends(t) == ("Dudheshwar", "Vadaj")
    t2 = "“Construction of 10.26 km Elevated Viaduct from Thaltej Gam Dead End to Godhavi Dead End, including 8"
    assert N.stretch_ends(t2) == ("Thaltej Gam Dead End", "Godhavi Dead End")
    assert N.stretch_ends("Supply of portable short-circuiting device") is None


def test_official_sources():
    assert N.official_source("https://datalakeg.nhai.gov.in/nhai/MISC/DataLakeGISDashboard")
    assert N.official_source("https://sansad.in/getFile/x.pdf")
    assert not N.official_source("https://deshgujarat.com/2026/11/19/x/")
    # a company's own filing counts for its own contract or bid only
    url = "https://www.ashokabuildcon.com/files/investors/company-announcements/521.pdf"
    assert N.official_source(url, "award") and not N.official_source(url, None)


def test_consultancy_tender_is_not_a_works_retender():
    q = "CS for AE for Balance work for Construction of 8L Access Controlled Expressway (Pkg VIII) 2nd Call."
    assert N.CONSULTANCY_TITLE.search(q)
    assert not N.CONSULTANCY_TITLE.search("Balance work for construction of 8-lane expressway, Pkg VIII")


# ------------------------------------------------------------------------------------------------ detection on a tiny export
def _export(tmp: Path) -> Path:
    d = tmp / "data"
    (d / "changes").mkdir(parents=True)
    (d / "projects").mkdir()
    (d / "metro" / "lines").mkdir(parents=True)
    entries = [
        # one phase-level cost figure on two lines: never a story
        *[{"key": f"k{i}", "id": f"metro-x-line-{i}", "kind": "metro", "type": "cost", "date": "2026-10",
           "seen": "2026-12-06", "tier": "official", "url": "https://www.mospi.gov.in/r.pdf", "name": f"Line {i}",
           "states": ["karnataka"], "params": {"old": "26,405.14", "new": "30,695.12", "pct": "+16.2"}} for i in (1, 2)],
        # a status change to "contract cancelled": a story
        {"key": "k3", "id": "nhai-a", "kind": "highway", "type": "status", "date": "2026-12-02", "seen": "2026-12-02",
         "tier": "official", "url": "https://datalakeg.nhai.gov.in/nhai/MISC/DataLakeGISDashboard", "name": "Road A",
         "states": ["uttarakhand"], "params": {"old": "being built", "new": "contract cancelled"},
         "args": {"old": {"t": "msg", "key": "changes.status.hw.under_construction"},
                  "new": {"t": "msg", "key": "changes.status.hw.terminated"}}},
        # reported by a news site: never used
        {"key": "k4", "id": "metro-y", "kind": "metro", "type": "event", "event": "section_opened", "date": "2026-11-30",
         "seen": "2026-12-06", "tier": "reported", "url": "https://example-news.in/x", "name": "Line Y", "states": []},
        # an old completion first recorded today: not news
        {"key": "k5", "id": "nhai-b", "kind": "highway", "type": "event", "event": "completion", "date": "2023-04-30",
         "seen": "2026-12-04", "tier": "official", "url": "https://sansad.in/x.pdf", "name": "Road B", "states": []},
        # a delay of a few days (month rounding): not news; one of two years: news
        {"key": "k6", "id": "metro-z", "kind": "metro", "type": "schedule", "date": "2026-10", "seen": "2026-12-06",
         "tier": "official", "url": "https://www.mospi.gov.in/r.pdf", "name": "Line Z", "states": ["delhi"],
         "params": {"old": "26-Nov-2030", "new": "Dec-2030"},
         "args": {"old": {"t": "date", "v": "2030-11-26"}, "new": {"t": "date", "v": "2030-12"}}},
        {"key": "k7", "id": "metro-w", "kind": "metro", "type": "schedule", "date": "2026-10", "seen": "2026-12-06",
         "tier": "official", "url": "https://www.mospi.gov.in/r.pdf", "name": "Line W", "states": ["delhi"],
         "params": {"old": "06-Dec-2028", "new": "Dec-2030"},
         "args": {"old": {"t": "date", "v": "2028-12-06"}, "new": {"t": "date", "v": "2030-12"}}},
    ]
    (d / "changes" / "recent.json").write_text(json.dumps({"entries": entries}), encoding="utf-8")
    (d / "projects" / "nhai-a.json").write_text(json.dumps({"name": "Road A", "status": {"key": "terminated"}}))
    return d


def test_detect_changes(tmp_path):
    d = _export(tmp_path)
    ctx = N.Ctx(d, None, date(2026, 12, 9), cfg={"detect": dict(N.DEFAULTS), "official_hosts": []})
    st = N.detect(ctx, only=["changes"])
    types = sorted((s.type, s.projects[0]["id"]) for s in st)
    assert types == [("cancelled", "nhai-a"), ("delayed", "metro-w")]
    assert any("phase-level" in k for k in ctx.skipped)
    s = next(x for x in st if x.type == "cancelled")
    assert s.projects[0]["href"] == "/p/nhai-a/" and "Status now: contract cancelled" in s.lines
    assert all(src["url"].startswith("https://") for src in s.sources)


# ------------------------------------------------------------------------------------------------ the mechanical check
def test_check_numbers_and_dates():
    facts = news_check.Corpus(["estimated project cost of Rs. 14.76 bn", "LoA on 2026-11-20", "bids due 2026-12-03",
                               "Rs.1,465.00 Crore", "4.85%", "December 23, 2025", "Package 8"])
    good = {"headline": "Ashoka Buildcon gets ₹1,465 crore Package 8 contract", "dek": "The estimate was ₹1,476 crore",
            "lede": "On 20 November 2026 NHAI issued the letter; the notice of 23 December 2025; 4.85% done; "
                    "bids closed on 3 December.", "sections": [], "key_facts": [], "timeline": [],
            "sources": [{"name": "NHAI", "url": "https://nhai.gov.in/x.pdf", "tier": "official"}]}
    assert news_check.check_article(good, facts) == []
    # 18-Dec-2026: a draft with no source the site can show is rejected (its writer had dropped an agency page)
    for srcs in ([], [{"name": "An aggregator", "url": "https://freetender.net/t/1", "tier": "official"}]):
        assert any(p["where"] == "sources" for p in news_check.check_article({**good, "sources": srcs}, facts))
    hridc = [{"name": "HRIDC tender notice", "url": "https://hridc.co.in/active-tender.php", "tier": "official"}]
    assert news_check.check_article({**good, "sources": hridc}, facts) == []
    aiib = [{"name": "AIIB project document", "url": "https://www.aiib.org/en/projects/x.pdf", "tier": "official"}]
    assert news_check.check_article({**good, "sources": aiib}, facts) == []
    # 19-Dec-2026: the Maharashtra government's press-release portal is an official source, not a news outlet
    dgipr = [{"name": "DGIPR Maharashtra", "url": "https://mahasamvad.in/225671/", "tier": "official"}]
    assert news_check.check_article({**good, "sources": dgipr}, facts) == []
    rounded = dict(good, lede="About 4.9% done; ₹1,465 crore; 14.8 bn")
    assert news_check.check_article(rounded, facts) == []
    bad = dict(good, lede="In 2027 about 99 km and on 21 November 2026", sections=[{"subhead": "x", "paragraphs": []}])
    whys = {p["why"] for p in news_check.check_article(bad, facts)}
    assert {"year not in the facts", "number 99 not in the facts", "date not in the facts"} <= whys


def test_check_refuses_the_withheld_marker():
    facts = news_check.Corpus(["Road from the house of [name withheld] to the school"])
    art = {"headline": "Road from the house of [name withheld]", "dek": "", "lede": "", "sections": []}
    assert any("marker" in p["why"] for p in news_check.check_article(art, facts))


# ------------------------------------------------------------------------------------------------ prompts and claude -p
def test_prompts_load_and_fill():
    for name in ("research", "writer", "checker", "editor"):
        t = news_ai.load_prompt(name)
        assert "{{input}}" in t and not t.lstrip().startswith("<!--")
    out = news_ai.fill(news_ai.load_prompt("writer"), today="2026-12-09", payload={"a": 1})
    assert "2026-12-09" in out and '"a": 1' in out and "{{" not in out
    assert "under 90 characters" in news_ai.load_prompt("writer")  # the owner's rules are kept


class _Run:
    """A fake subprocess.run for `claude auth status` and `claude -p`."""

    def __init__(self, answer: dict):
        self.answer, self.calls = answer, []

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if cmd[1:3] == ["auth", "status"]:
            out = json.dumps({"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"})
        else:
            out = json.dumps({"subtype": "success", "structured_output": self.answer, "num_turns": 3})
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")


def test_call_uses_the_subscription_and_no_paid_env(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setattr(news_ai, "claude_bin", lambda: "/bin/claude")
    run = _Run({"ok": True, "problems": []})
    ans, meta = news_ai.call("hello", news_ai.CHECK_SCHEMA, model="opus", tools="", run=run)
    assert ans == {"ok": True, "problems": []}
    cmd, kw = run.calls[-1]
    assert "-p" in cmd and "--tools" in cmd and cmd[cmd.index("--tools") + 1] == ""
    assert "ANTHROPIC_API_KEY" not in kw["env"]
    run2 = _Run({"facts": [], "conflicts": [], "open_questions": []})
    news_ai.call("x", news_ai.RESEARCH_SCHEMA, model="sonnet", tools="WebSearch,WebFetch", run=run2)
    cmd2 = run2.calls[-1][0]
    assert cmd2[cmd2.index("--tools") + 1] == "WebSearch,WebFetch" and "--allowedTools" in cmd2


def test_call_refuses_an_api_key_login(monkeypatch):
    monkeypatch.setattr(news_ai, "claude_bin", lambda: "/bin/claude")

    def run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(
            {"loggedIn": True, "authMethod": "api_key", "apiProvider": "firstParty"}), stderr="")

    with pytest.raises(news_ai.AIError):
        news_ai.call("x", news_ai.CHECK_SCHEMA, model="opus", run=run)


# ------------------------------------------------------------------------------------------------ geocoding and pictures
def test_geocode_variants_and_good_answers():
    assert G.variants("Thaltej Gam Dead End")[:3] == ["thaltej gam dead end", "thaltej gam", "thaltej"]
    assert not hasattr(G, "try_nominatim")  # Nominatim's robots.txt disallows /search: never asked
    assert "veer savarkar sports complex" in G.variants("Veer Sawarkar Sports Complex")
    assert "kundli" in G.variants("Nathupur (Kundli)")
    area = (22.9, 72.4, 23.2, 72.75)
    assert G._good({"name": "Naranpura", "lat": 23.05, "lon": 72.55, "kind": "suburb"}, "naranpura", area)
    assert G._good({"name": "Nehrunagar Circle", "lat": 23.02, "lon": 72.54, "kind": "primary"}, "nehrunagar", area)
    # a building or a police station that carries the name is not the place
    assert not G._good({"name": "Bapunagar Police Station", "lat": 23.03, "lon": 72.63, "kind": "police"}, "bapunagar", area)
    assert not G._good({"name": "Naranpura", "lat": 21.0, "lon": 72.55, "kind": "suburb"}, "naranpura", area)


def test_pictures_are_svg(tmp_path):
    line = {"type": "LineString", "coordinates": [[72.9, 20.6], [72.95, 20.8], [73.0, 21.0]]}
    svg = P.package_map(export_dir=str(tmp_path), main=[{"label": "Package VIII", "geometry": line}],
                        neighbours=[{"label": "Package IX", "geometry": {"type": "LineString",
                                                                         "coordinates": [[72.88, 20.3], [72.9, 20.6]]}}],
                        tag="Highways · Contract awarded", facts=[("Contract value", "₹1,465 crore")], title="t")
    assert svg.startswith("<svg") and "Package VIII" in svg and "₹1,465 crore" in svg
    est = P.estimated_map(export_dir=str(tmp_path), segments=[{"label": "1", "a": "A", "b": "B", "pa": [72.5, 23.0],
                                                               "pb": [72.6, 23.05]},
                                                              {"label": "2", "a": "C", "b": "D", "pa": None, "pb": None}],
                          tag="Metro", facts=[], title="t")
    assert "not the official alignment" in est and ">A<" in est
    tl = P.timeline([{"date": "2021", "event": "Awarded"}, {"date": "2023", "event": "Terminated"}], title="How it got here")
    assert "Terminated" in tl
    ch = P.chart([{"label": "A to B", "value": 10.0, "text": "₹10 cr"}], title="Cost", unit="₹ crore")
    assert "A to B" in ch


# ------------------------------------------------------------------------------------------------ newsrooms, style checks
def test_newsroom_feed_and_milestones():
    from infra_tracker.sources import newsrooms as NR
    rss = """<?xml version="1.0"?><rss><channel><title>X</title>
      <item><title><![CDATA[TERRATEC EPB TBM breaks through on Delhi Metro Phase-IV Silver Line]]></title>
        <link>https://terratec.co/a/</link><pubDate>Fri, 31 Jul 2026 08:00:00 +0000</pubDate></item>
      <item><title>Long Haul TBM at the DigIndy Tunnel System in Indianapolis, IN</title>
        <link>https://example.com/b/</link><pubDate>Fri, 16 Aug 2024 08:00:00 +0000</pubDate></item>
    </channel></rss>"""
    items = NR.parse_feed(rss)
    assert items[0] == {"title": "TERRATEC EPB TBM breaks through on Delhi Metro Phase-IV Silver Line",
                        "url": "https://terratec.co/a/", "published": "2026-07-31"}
    assert NR.INDIA.search(items[0]["title"]) and not NR.INDIA.search(items[1]["title"])  # not "Indianapolis"
    assert NR.milestone_kind(items[0]["title"]) == "tbm_breakthrough"
    assert NR.milestone_kind("EPB TBM for the metro passes Factory Acceptance Test") == "fat_passed"
    assert NR.milestone_kind("BEML wins award for MSEs") is None
    assert any(r["enabled"] for r in NR.load())  # config/news.toml [[newsroom]]


def test_style_checks_and_outlets():
    from infra_tracker.news_check import sentences
    assert sentences("In Lok Sabha Unstarred Question No. 2062, the ministry said so. It cost ₹1,465 crore.") == 2
    facts = news_check.Corpus(["Ashoka Buildcon", "1,465"])
    art = {"headline": "Ashoka Buildcon Wins: A Story", "dek": "", "lede": "", "sections": [
        {"subhead": "x", "paragraphs": ["One. Two. Three. Four."], "bullets": [], "table": None}],
        "sources": [{"name": "DeshGujarat", "url": "https://deshgujarat.com/x", "tier": "official", "date": None}]}
    whys = " ".join(p["why"] for p in news_check.check_article(art, facts, outlets=["DeshGujarat", "deshgujarat.com"]))
    assert "colon" in whys and "4 sentences" in whys and "news outlet" in whys and "not a primary" in whys


def test_reads_like_a_person():
    art = {"headline": "X", "dek": "d", "lede": " ".join(["word"] * 40) + ".",
           "sections": [{"subhead": "s", "paragraphs": [
               "Kaam Chalu Hai's records show A. Our records show B. By our count C.",
               "Package 1 runs from Alpha to Beta with 5 stations. Package 2 runs from Gamma to Delta with 7 stations.",
               "Package 3 runs from Echo to Foxtrot with 3 stations. It reportedly slipped. It reportedly moved.",
               "It was reportedly late. We began reading this record on 7 November."], "bullets": [], "table": None}]}
    whys = " | ".join(p["why"] for p in news_check.reads_like_a_person(art))
    assert "brand attributions" in whys and "lede of 40 words" in whys and "hedges" in whys
    assert "process or database talk" in whys and "same sentence shape 3 times" in whys


def test_reported_block_note():
    """A block built on reports carries one note: it is checked against the facts but is not counted as a hedge."""
    art = {"headline": "X", "dek": "d", "lede": "l.", "sections": [{
        "subhead": "The Court Fight", "note": "The court steps here come from reports of the hearings; it reportedly "
        "took 13 months.", "paragraphs": ["It was reportedly stayed.", "The stay was reportedly lifted."],
        "bullets": [], "table": None}]}
    assert not [p for p in news_check.reads_like_a_person(art) if "hedges" in p["why"]]
    probs = news_check.check_article(art, news_check.Corpus(["The stay lasted 11 days."]))
    assert any(p["where"] == "section 1 note" and "13" in p["why"] for p in probs)


def test_export_writes_only_approved_articles(tmp_path, monkeypatch):
    import json as _json
    from infra_tracker import db as _db, news_export, news_store
    eng = _db.get_engine(f"sqlite:///{tmp_path / 't.db'}")
    monkeypatch.setattr(news_store, "MATERIAL_DIR", tmp_path / "material")
    art = {"headline": "Ashoka Buildcon Wins Package VIII", "dek": "d", "lede": "l", "sections": [], "key_facts": [],
           "timeline": [], "picture": {"kind": "map", "title": "", "labels": [], "caption": ""}, "size": "small",
           "sources": [{"name": "Lok Sabha answer", "url": "https://sansad.in/x.pdf", "tier": "official", "date": None},
                       {"name": "A paper", "url": "https://example-news.in/x", "tier": "official", "date": None}],
           "sign_off": {"text": "For more updates, see the X page on Kaam Chalu Hai.", "href": "/p/x/"}}
    with eng.begin() as conn:
        for sid, status in (("aaa", "approved"), ("bbb", "draft")):
            conn.execute(_db.news_stories.insert().values(
                id=sid, key=sid, subject=sid, type="award", sector="road", states="[]", event_date="2026-11-20",
                facts=_json.dumps({"items": [], "lines": ["Story type: x", "y"]}), sources="[]",
                projects=_json.dumps([{"kind": "highway", "id": "x", "href": "/p/x/", "name": "X"}]),
                status=status, status_at="2026-12-09T00:00:00+00:00", detector_version="t", detected_at="t"))
            conn.execute(_db.news_articles.insert().values(
                id=f"{sid}:en:1", story_id=sid, lang="en", attempt=1, article=_json.dumps(art), mech_check="[]",
                check='{"ok": true, "problems": []}', status="ok", prompt_hash="h", written_at="t"))
    ctx = N.Ctx(tmp_path, eng, date(2026, 12, 9), cfg={"detect": dict(N.DEFAULTS), "official_hosts": []})
    news_export.build(eng, ctx, tmp_path, log=lambda *_: None)
    ix = _json.loads((tmp_path / "news" / "index.json").read_text())
    assert [r["id"] for r in ix["rows"]] == ["aaa"] and ix["by_project"] == {"x": [ix["rows"][0]["slug"]]}
    full = _json.loads((tmp_path / "news" / "s" / (ix["rows"][0]["slug"] + ".json")).read_text())
    assert [s["url"] for s in full["sources"]] == ["https://sansad.in/x.pdf"]  # never a news site
    assert full["links"] == [] and ix["by_builder"] == {} and ix["note"] == "news 2.4"
    news_export.build(eng, ctx, tmp_path, preview_drafts=True, log=lambda *_: None)
    assert len(_json.loads((tmp_path / "news" / "index.json").read_text())["rows"]) == 2


def test_corridor_facts_and_map(tmp_path):
    """A drawn corridor (data/corridors/) matched by tender number: station facts with the agency's own document as
    the source (a drawing kept elsewhere is cited by the addendum that links it), and the map: solid for the
    agency's drawing, dashed for our estimate."""
    import json as _json
    from infra_tracker import news_corridors, news_pictures
    src = [{"id": "cad1", "title": "GMRC tender GMRC/CONS/STNS+VDCT – 1/2026, Clarification and Addendum no. 2, "
            "Annexure 3: tender drawing AutoCAD file (X_ALIGNMENT.dwg)", "date": "2026-11-07",
            "url": "https://drive.google.com/file/d/abc/view",
            "where": "linked from Annexure 3 of the addendum (https://www.gujaratmetrorail.com/a2.zip); layers"},
           {"id": "a3", "title": "GMRC tender GMRC/CONS/STNS+VDCT – 3/2026, Addendum no. 1", "date": "2026-11-19",
            "url": "https://www.gujaratmetrorail.com/a3.zip"}]
    def feat(n, est, names, sid, x0):
        st = [{"order": i + 1, "name": nm, "role": "station", "placed": True, "lon": x0 + i * 0.01, "lat": 23.0,
               "sources": [{"id": sid}]} for i, nm in enumerate(names)]
        return {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[x0, 23.0], [x0 + 0.05, 23.0]]},
                "properties": {"package": n, "estimated": est, "tender_no": f"GMRC/CONS/STNS+VDCT – {n}/2026",
                               "drawing": {"drawing": "X_ALIGNMENT.dwg"} if not est else None,
                               "stations": _json.dumps(st)}}
    fc = {"type": "FeatureCollection", "sources": src,
          "features": [feat(1, False, ["Godhavi", "ISRO Bopal"], "cad1", 72.4), feat(3, True, ["APMC", "Piplaj"], "a3", 72.5)]}
    (tmp_path / "ahd.geojson").write_text(_json.dumps(fc), encoding="utf-8")
    story = {"facts": {"lines": ["Package 1 tender reference: GMRC/CONS/STNS+VDCT - 1/2026",
                                 "Package 3 tender reference: GMRC/CONS/STNS+VDCT – 3/2026"]}}
    cor = news_corridors.for_story(story, root=tmp_path)
    assert cor and [f["properties"]["package"] for f in cor["features"]] == [1, 3]
    lines, docs = news_corridors.facts(cor)
    assert "alignment drawing" in lines[0]["claim"] and "Godhavi, ISRO Bopal" in lines[0]["claim"]
    assert lines[0]["source_url"] == "https://www.gujaratmetrorail.com/a2.zip"  # never the file host
    assert all("drive.google" not in d["url"] for d in docs)
    assert news_corridors.for_story({"facts": {"lines": ["Package 1 tender reference: OTHER/1"]}}, root=tmp_path) is None
    svg = news_pictures.corridor_map(export_dir=str(tmp_path), features=cor["features"], tag="Metro", facts=[],
                                     title="t")
    assert svg.count('stroke-dasharray="13 8"') >= 2 and "OpenStreetMap contributors" in svg and ">ISRO Bopal<" in svg


def test_estimates_need_a_label_and_a_basis():
    sec = lambda *ps: {"headline": "X", "dek": "d", "lede": "l.", "sections": [
        {"subhead": "What Comes Next", "note": None, "paragraphs": list(ps), "bullets": [], "table": None}]}
    bare = news_check.estimates(sec("The first stretch could open around 2030."))
    assert {p["why"][:20] for p in bare} == {"an estimate of when ", "an estimate with no "}
    ok = sec("As a rough estimate from past projects: Phase 2's first stretch opened about 46 months after its first "
             "contract, so a first Phase 3 stretch could open around 2030 at the earliest.")
    assert news_check.estimates(ok) == []
    assert news_check.estimates(sec("Bids closed in 2026.")) == []


def test_precedent_months_and_stats():
    from infra_tracker import news_precedent as P
    assert P.months_between("2020-11-06", "2024-09-16") == 46.3
    assert P.months_between("2019-06", "2021-01-08") == 19
    assert P.add_months("2026-12-05", 46) == "October 2030"
    s = P.stats([3, 4, 4, 5, 10])
    assert (s["n"], s["median"], s["q1"], s["q3"], s["lo"], s["hi"]) == (5, 4, 4, 5, 3, 10)
    assert P.dur(46) == "46 months (about 3 years 10 months)" and P.dur(8) == "8 months"


def test_precedent_metro_skips_financial_year_openings(tmp_path):
    """A line whose first opening is known only by its financial year gives no case (a later dated extension would
    pass for its first opening)."""
    import json as _json
    from infra_tracker import news_precedent as P
    P._metro_lines.cache_clear()
    (tmp_path / "metro" / "lines").mkdir(parents=True)
    def line(i, corp, awarded, sections, sanction=None):
        steps = [{"key": "awarded", "basis": "source", "date": awarded, "source": "corp_tenders"}]
        if sanction:
            steps.append({"key": "sanction", "basis": "source", "date": sanction, "source": "pib"})
        return {"id": i, "name": i, "facts": {"corp": corp}, "milestones": {"steps": steps},
                "metro": {"sections": sections}}
    for L in (line("old", "GMRC", "2014-06-04", [{"fy": "2018-19"}, {"date": "2024-12", "source": {"source": "corp"}}]),
              line("p2", "GMRC", "2020-11-06", [{"date": "2024-09-16", "source": {"source": "corp"}}], "2019-02-19"),
              line("new", "GMRC", "2026-01-01", [])):
        (tmp_path / "metro" / "lines" / f"{L['id']}.json").write_text(_json.dumps(L))
    class Ctx:
        root = tmp_path
        def card(self, kind, pid):
            return {"facts": {"corp": "GMRC"}}
    out = P.metro(Ctx(), {"projects": [{"kind": "metro", "id": "p3"}], "event_date": "2026-12-05"}, None)
    joined = " | ".join(out)
    assert "old:" not in joined and "p2: first contract awarded 6 November 2020" in joined
    assert "no earlier than about October 2030" in joined and "cannot be measured" in joined


def test_attempt_and_call_caps(tmp_path, monkeypatch):
    """At most [write] attempts_per_day write + check rounds for a story in a day, then it is dropped for the day;
    every claude -p call counts against [budget] calls_per_day, on any run that day."""
    from infra_tracker import db as _db, news_ai
    eng = _db.get_engine(f"sqlite:///{tmp_path / 't.db'}")
    calls = []
    monkeypatch.setattr(news_ai, "write", lambda *a, **k: (calls.append("write") or
                                                           ({"headline": "h", "lede": "l", "sections": []}, {"model": "m"})))
    monkeypatch.setattr(news_ai, "check", lambda *a, **k: (calls.append("check") or
                                                           ({"ok": False, "problems": [{"text": "t", "why": "w"}]}, {})))
    monkeypatch.setattr(news_ai, "writer_input", lambda *a, **k: {"our_facts": []})
    monkeypatch.setattr(news_ai, "news_outlets", lambda *a, **k: [])
    monkeypatch.setattr(news_ai.news_check, "check_article", lambda *a, **k: [])
    story = {"id": "s1", "facts": {"lines": []}}
    cfg = {"write": {"attempts_per_day": 4}, "budget": {"calls_per_day": 30}}
    assert news_ai.run_write(eng, story, None, today="2026-12-09", cfg=cfg, log=lambda *_: None) is None
    assert calls.count("write") == 4 and news_ai.latest_article(eng, "s1")["status"] == "dropped"
    calls.clear()  # the same day: dropped for the day, no call made
    assert news_ai.run_write(eng, story, None, today="2026-12-09", cfg=cfg, log=lambda *_: None) is None
    assert calls == []
    # the day's call budget: 8 used, 3 left -> one more round (2 calls) for another story, then it stops
    cfg["budget"]["calls_per_day"] = 11
    news_ai.run_write(eng, {"id": "s2", "facts": {"lines": []}}, None, today="2026-12-09", cfg=cfg, log=lambda *_: None)
    assert calls == ["write", "check"] and news_ai.calls_today(eng) == 10
    assert news_ai.latest_article(eng, "s2")["status"] == "rejected"  # stopped by the budget, not dropped
    try:
        news_ai.spend(eng, {"budget": {"calls_per_day": 10}}, "research", "s3")
        raise AssertionError("spend went over the budget")
    except news_ai.OverBudget:
        pass


def test_pipeline_skips_a_story_when_research_is_over_budget(tmp_path, monkeypatch):
    from infra_tracker import db as _db, news_ai
    eng = _db.get_engine(f"sqlite:///{tmp_path / 't.db'}")
    monkeypatch.setattr(news_ai, "research_input", lambda *a, **k: {"x": 1})
    wrote = []
    monkeypatch.setattr(news_ai, "run_write", lambda *a, **k: wrote.append(1))
    stats = news_ai.pipeline(eng, [{"id": "s1", "facts": {"lines": []}}], today=date(2026, 12, 9),
                             cfg={"budget": {"calls_per_day": 0}}, log=lambda *_: None)
    assert stats["skipped"] == 1 and wrote == []


def test_project_facts_takes_a_rail_status_source_key():
    """Rail records keep their status source as a key ("rail_sansad") with source_url beside it, not the metro
    {quote, url} object: the facts are still built (10 Dec 2026: an RVNL tender story stopped every draft)."""
    from types import SimpleNamespace
    card = {"source": {"url": "https://sansad.in/x.docx", "label": "Lok Sabha answer", "snapshot_date": "2026-08-12"},
            "facts": {"length_km": 174.0},
            "status": {"key": "under_construction", "label": "Being built", "raw": "under_construction",
                       "source": "rail_sansad", "source_url": "https://sansad.in/x.docx"}}
    ctx = SimpleNamespace(card=lambda kind, pid: card, files={}, extra_hosts=())
    story = SimpleNamespace(projects=[{"kind": "rail", "id": "rail-ir-jalna-jalgaon-new-line", "name": "Jalna–Jalgaon"}])
    claims = [f["claim"] for f in N.project_facts(ctx, story)]
    assert any("status in the record: being built" in c for c in claims)


def _links_world(tmp_path):
    """An export with two builder pages, a corridor of four packages (two numbered VI) and three package pages."""
    import json as _json
    (tmp_path / "builders").mkdir()
    (tmp_path / "projects").mkdir()
    (tmp_path / "builders" / "index.json").write_text(_json.dumps({"rows": [
        {"slug": "ashoka-buildcon", "name": "Ashoka Buildcon Ltd", "also_written": []},
        {"slug": "pnc-infratech", "name": "PNC Infratech Ltd", "also_written": ["PNC"]},
        {"slug": "sms", "name": "SMS Limited", "also_written": []},
        {"slug": "msrdc", "name": "MSRDC Ltd", "also_written": ["MSRDC"]}]}))
    (tmp_path / "agencies").mkdir()
    (tmp_path / "agencies" / "index.json").write_text(_json.dumps({"rows": [{"slug": "msrdc", "label": "MSRDC"}]}))
    pk = lambda pid, lab: {"id": pid, "name": f"Vadodara Mumbai Expressway ({lab})", "package_label": lab}
    (tmp_path / "projects" / "corridor-vme.json").write_text(_json.dumps({
        "name": "Vadodara–Mumbai Expressway", "aliases": ["VME"],
        "packages": [pk("p8", "Pkg VIII"), pk("p9", "Pkg IX"), pk("p6a", "Pkg VI"), pk("p6b", "Package VI")]}))
    for pid in ("p8", "p9", "p6a"):
        (tmp_path / "projects" / f"{pid}.json").write_text("{}")
    return {"projects": [{"kind": "highway", "id": "p8", "href": "/p/p8/", "name": "Vadodara–Mumbai Expressway · Package VIII"},
                         {"kind": "corridor", "id": "corridor-vme", "href": "/c/vme/", "name": "Vadodara–Mumbai Expressway"}]}


def test_links_to_builders_packages_and_the_corridor(tmp_path):
    """Owner, 10-Dec-2026: link a bidder's name to its builder page, a package to its package page; the first mention
    only, in reading order (lede, key facts, sections), a firm with no page or an ambiguous package number never."""
    from infra_tracker import news_links as L
    story = _links_world(tmp_path)
    art = {"lede": "Ashoka Buildcon won Package VIII of the Vadodara - Mumbai Expressway.",
           "key_facts": [{"label": "Bidders", "value": "PNC Infratech Ltd, Ashoka Buildcon Ltd, Raj Kumar Contractors"}],
           "sections": [{"subhead": "s", "paragraphs": [
               "Ashoka Buildcon also holds Package 9; Package VI is split in two, and PNC bid again.",
               "The PNCX tender and Package IX again."], "bullets": ["MSRDC asked for SMS alerts."], "table": {"columns": ["Package", "Firm"],
               "rows": [["Package VIII", "Ashoka Buildcon"]]}}]}
    links = L.find(story, art, root=tmp_path)
    assert [(x["text"], x["href"], x["kind"]) for x in links] == [
        ("Ashoka Buildcon", "/builder/ashoka-buildcon/", "builder"),
        ("Package VIII", "/p/p8/", "package"),
        ("Vadodara - Mumbai Expressway", "/c/vme/", "corridor"),
        ("PNC Infratech Ltd", "/builder/pnc-infratech/", "builder"),
        ("Package 9", "/p/p9/", "package")]  # "Package VI": two packages of that number; Raj Kumar: no page
    assert links[0]["name"] == "Ashoka Buildcon Ltd"
    seen: set[str] = set()
    pieces = [L.segments(t, links, seen) for t in L.reading_order(art)]
    linked = [(p, h) for ps in pieces for p, h in ps if h]
    assert linked == [(x["text"], x["href"]) for x in links]  # each once, where it is first printed
    assert "".join(p for p, _ in pieces[0]) == art["lede"]
    assert all(h is None for p, h in pieces[3])  # "PNCX" is not PNC; "Package IX" was linked as "Package 9"
    assert all(h is None for p, h in pieces[4])  # MSRDC the agency, SMS the messages: neither is a builder link


def test_links_by_the_two_ends_of_a_stretch(tmp_path):
    from infra_tracker import news_links as L
    assert L._ends("4L of Haridwar – Nagina section") == ("Haridwar", "Nagina")
    assert L._ends("Start of Kollam Bypass - Kadambattukonam") == ("Kollam Bypass", "Kadambattukonam")
    assert L._ends("Ahmedabad Metro Phase 3: Thaltej Gam – Godhavi") == ("Thaltej Gam", "Godhavi")
    assert L.package_key("IIA") == L.package_key("2A") == "2A" and L.package_key("VIII") == "8"
    story = {"projects": [{"kind": "highway", "id": "h", "href": "/p/h/", "name": "4L of Haridwar – Nagina section"}]}
    art = {"lede": "The Haridwar–Nagina package is 70% built.", "sections": []}
    assert [(x["text"], x["href"]) for x in L.find(story, art, root=tmp_path)] == [("Haridwar–Nagina", "/p/h/")]


def test_export_writes_links_and_by_builder(tmp_path, monkeypatch):
    import json as _json
    from infra_tracker import db as _db, news_export, news_store
    story = _links_world(tmp_path)
    eng = _db.get_engine(f"sqlite:///{tmp_path / 't.db'}")
    monkeypatch.setattr(news_store, "MATERIAL_DIR", tmp_path / "material")
    art = {"headline": "Ashoka Buildcon Wins Package VIII", "dek": "d", "lede": "Ashoka Buildcon won Package IX.",
           "sections": [], "key_facts": [], "timeline": [], "picture": {"kind": "map", "title": "", "labels": [],
           "caption": ""}, "size": "small", "sources": [], "sign_off": None}
    with eng.begin() as conn:
        conn.execute(_db.news_stories.insert().values(
            id="aaa", key="aaa", subject="aaa", type="award", sector="road", states="[]", event_date="2026-11-20",
            facts=_json.dumps({"items": [], "lines": []}), sources="[]", projects=_json.dumps(story["projects"]),
            status="approved", status_at="2026-12-09T00:00:00+00:00", detector_version="t", detected_at="t"))
        conn.execute(_db.news_articles.insert().values(
            id="aaa:en:1", story_id="aaa", lang="en", attempt=1, article=_json.dumps(art), mech_check="[]",
            check='{"ok": true, "problems": []}', status="ok", prompt_hash="h", written_at="t"))
    ctx = N.Ctx(tmp_path, eng, date(2026, 12, 9), cfg={"detect": dict(N.DEFAULTS), "official_hosts": []})
    news_export.build(eng, ctx, tmp_path, log=lambda *_: None)
    ix = _json.loads((tmp_path / "news" / "index.json").read_text())
    slug = ix["rows"][0]["slug"]
    full = _json.loads((tmp_path / "news" / "s" / f"{slug}.json").read_text())
    assert [(x["text"], x["href"]) for x in full["links"]] == [("Ashoka Buildcon", "/builder/ashoka-buildcon/"),
                                                                ("Package IX", "/p/p9/")]
    assert ix["by_builder"] == {"ashoka-buildcon": [slug]}


def test_metro_story_leads_with_the_style2_line_map(tmp_path, monkeypatch):
    """Owner, 10-Dec-2026 ("why is this old map"): a metro story whose lines are drawn leads with the style-v2 map the
    line pages show, one package's own picture when it names one, in place of the older map / estimated map."""
    from infra_tracker import corridor_style2 as S2, news_preview
    calls = []

    def fake(lines, context_dir, packages=None, title=None):
        calls.append((lines, packages, title))
        return {"png": b"\x89PNG fake", "w": 1200, "h": 900, "estimate": True}
    monkeypatch.setattr(S2, "story_picture", fake)
    story = {"id": "s1", "sector": "metro", "type": "bids_closed", "states": [], "map": {"estimated": True,
             "segments": [{"label": "1", "a": "X", "b": "Y"}]},
             "facts": {"lines": ["Package 1 tender reference: GMRC/CONS/STNS+VDCT - 1/2026",
                                 "Package 3 tender reference: GMRC/CONS/STNS+VDCT - 3/2026"]},
             "projects": [{"kind": "metro", "id": "metro-gmrc-ahd-3a-godhavi", "name": "Ahmedabad Metro Phase 3: A – B"},
                          {"kind": "metro", "id": "metro-gmrc-ahd-3c-ring", "name": "Ahmedabad Metro Phase 3: Ring"}]}
    ctx = N.Ctx(tmp_path, None, date(2026, 12, 10), cfg={"detect": dict(N.DEFAULTS), "official_hosts": []})
    pics = news_preview.pictures(ctx, None, story, {"headline": "h", "timeline": []}, log=lambda *_: None)
    assert list(pics) == ["line_map"]  # no older map, no estimated map beside it
    assert calls == [(["gmrc-ahd-3a-godhavi", "gmrc-ahd-3c-ring"], {"Package 1", "Package 3"},
                      "Ahmedabad Metro Phase 3")]
    assert "dashed: our estimate" in pics["line_map"]["caption"]
    html = news_preview.figure(pics["line_map"])
    assert html.startswith("<figure><img") and "data:image/png;base64," in html


def test_two_ends_alone_are_never_joined_by_a_straight_line(tmp_path, monkeypatch):
    """Owner, 19-Dec-2026 ("Maps are bad", "I would prefer traced maps"): a road story stored by hand with its two
    ends' points (the Namo Shakti Expressway, route not published) gets no straight line between them: with no
    national context on the machine, no estimated map at all (the timeline stands); with it, a traced map that names
    the two ends and draws no line (news_maps.py)."""
    from infra_tracker import corridor_style2 as S2, news_geocode, news_preview

    def no_lookup(*a, **k):
        raise AssertionError("both ends were given; nothing to look up")
    monkeypatch.setattr(news_geocode, "resolve", no_lookup)
    story = {"id": "s2", "sector": "highway", "type": "press_release", "states": ["gujarat"], "projects": [],
             "facts": {"lines": []},
             "map": {"estimated": True, "caption": "Dashed: a straight line between the two ends.", "segments": [
                 {"label": "", "a": "Deesa", "b": "Pipavav Port", "pa": [72.1793, 24.2561], "pb": [71.4979, 20.9253]}]}}
    ctx = N.Ctx(tmp_path, None, date(2026, 12, 17), cfg={"detect": dict(N.DEFAULTS), "official_hosts": []})
    tl = [{"date": "2025-02-20", "event": "a"}, {"date": "2026-12-15", "event": "b"}, {"date": "2026-12-16", "event": "c"}]
    pics = news_preview.pictures(ctx, None, story, {"headline": "h", "timeline": tl}, log=lambda *_: None)
    assert list(pics) == ["timeline"]
    drawn = []
    monkeypatch.setattr(S2, "to_png", lambda svg, dest: drawn.append(svg) or Path(dest).write_bytes(b"\x89PNG") or True)
    monkeypatch.setattr(S2, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(news_preview, "_national_context", _hridc_context)
    pics = news_preview.pictures(ctx, None, story, {"headline": "h", "timeline": tl}, log=lambda *_: None)
    rm = pics["route_map"]
    assert rm["plan"]["lines"] == [] and rm["lead"] is True          # the two ends named: the map leads
    assert "straight line" not in rm["caption"] and "not drawn" in rm["caption"]   # the older words are not reused
    svg = drawn[0]
    assert ">Deesa<" in svg and ">Pipavav Port<" in svg and 'stroke-dasharray="14 9"' not in svg


def test_bids_closed_only_from_a_portal_read_after_the_deadline(tmp_path):
    d = tmp_path / "data"
    (d / "tenders").mkdir(parents=True)
    (d / "tenders" / "index.json").write_text(json.dumps({"portals": [
        {"key": "cppp", "last_read": "2026-11-28"}, {"key": "nhai_web", "last_read": "2026-12-11"}]}))
    row = {"org": "National Highways Authority of India", "sector": "road", "kind": "works", "published": "2026-05-09",
           "closing_original": "2026-07-08T11:00", "closing_current": "2026-12-10T11:00",
           "est_cost_inr": 90303800000, "est_cost_basis": "tender_value", "est_cost_is_estimate": False}
    rows = [{**row, "id": "cppp-1", "portal": "cppp", "title": "Construction of 6-lane highway from A km 290 to B km 512"},
            {**row, "id": "nhai-1", "portal": "nhai_web", "title": "Construction of 4-lane highway from C km 10 to D km 60"}]
    (d / "tenders" / "maharashtra.json").write_text(json.dumps({"rows": rows}))
    ctx = N.Ctx(d, None, date(2026, 12, 11), cfg={"detect": dict(N.DEFAULTS), "official_hosts": []})
    st = N.detect(ctx, only=["bids_closed"])
    # CPPP was last read on 28 November: its 10 December deadline may have moved since, so no story
    assert [s.subject for s in st] == ["bids_closed:tender:nhai-1"]
    assert ctx.skipped["bids_closed: the portal was not read after the deadline"] == 1


# ------------------------------------------------------------------------------------------------ maps of works we do not hold
HRIDC_TITLE = ("Construction of new BG Electrified Line from Dhulawat (HORC station) to New Tauru (DFCCIL station) "
               "excluding yards consisting of Earthwork, Blanketing, Bridges (Minor and Major), Retaining wall")


def test_one_tender_story_takes_its_stretch_for_an_estimated_map(tmp_path):
    """HRIDC's tender HORC/C-7 (published 18-Dec-2026 with no map): its line is no project of ours, so the stretch
    its title names is the story's map, looked up when the pictures are drawn, as for a bids-closed story's packages."""
    d = tmp_path / "data"
    (d / "tenders").mkdir(parents=True)
    row = {"id": "hridc-c-7", "portal": "hridc_web", "org": "Haryana Rail Infrastructure Development Corporation Limited",
           "sector": "rail", "kind": "works", "state": "Haryana", "published": "2026-12-10", "status": "live",
           "closing_original": "2027-01-12T15:00", "title": HRIDC_TITLE, "est_cost_inr": 1510200000,
           "est_cost_basis": "tender_value", "est_cost_is_estimate": False}
    rows = [row, {**row, "id": "hridc-yard", "title": "Signalling and telecommunication works for the Dhulawat yard"}]
    (d / "tenders" / "haryana.json").write_text(json.dumps({"rows": rows}))
    ctx = N.Ctx(d, None, date(2026, 12, 12), cfg={"detect": dict(N.DEFAULTS), "official_hosts": []})
    by = {s.tender["id"]: s for s in N.detect(ctx, only=["tender"])}
    m = by["hridc-c-7"].map
    assert m["segments"] == [{"label": "", "a": "Dhulawat (HORC station)", "b": "New Tauru"}] and m["estimated"] is True
    assert m["kind"] == "tender" and m["lines"] == []
    assert "segments" not in by["hridc-yard"].map and not by["hridc-yard"].map.get("estimated")  # no "from ... to"
    # a tender of a project we draw keeps its project's line, no estimate
    line = {"type": "LineString", "coordinates": [[76.9, 28.2], [77.0, 28.3]]}
    mp = N._tender_map(ctx, row, [line], ["haryana"])
    assert mp["lines"] and "segments" not in mp


def _hridc_context():
    """A few kilometres of the national context around Tauru: two spellings of the town (OpenStreetMap maps it twice),
    a national highway, the freight corridor's railway."""
    from infra_tracker import picture_context as PC
    e5 = PC.E5
    return PC.Context({"source": "t", "made_at": "t",
                       "places": [["Tauru", 1, round(76.9506 * e5), round(28.2109 * e5), {"hi": "तावडू"}],
                                  ["Taoru", 1, round(76.9447 * e5), round(28.2041 * e5), {}]],
                       "roads": [[0, "NH 919", "", PC.flat([(76.90, 28.215), (77.02, 28.222)])]],
                       "rivers": [], "areas": [], "airports": [],
                       "rail": {"edges": [[1, 2, 0, 15000, PC.flat([(76.90, 28.198), (77.05, 28.205)])]],
                                "stations": []}})


def _hridc_story(**segment) -> dict:
    return {"id": "s3", "sector": "rail", "type": "tender", "states": ["haryana"], "projects": [], "facts": {"lines": []},
            "map": {"kind": "tender", "estimated": True, "segments": [{"label": "", "a": "Dhulawat (HORC)",
                                                                         "b": "New Tauru (DFC)", **segment}]}}


HRIDC_TRACE = [[76.97598, 28.235], [76.98046, 28.2275], [76.98194, 28.21788], [76.98317, 28.2066],
               [76.98163, 28.20356], [76.97744, 28.20287]]


def test_rail_story_with_a_traced_line_is_the_style2_map(tmp_path, monkeypatch):
    """Owner, 19-Dec-2026 ("Like with metro guy"): the Dhulawat - New Tauru link, which OpenStreetMap does not have,
    is drawn from the points we traced from HRIDC's report (map.trace), dashed and credited, its two stations named,
    in the stories' orange; map only, drawn at 600 px and shown at 900 (a phone reads it); the railway being built
    (HORC) drawn too; the share card beside the facts."""
    from infra_tracker import corridor_style2 as S2, news_preview
    drawn = []

    def fake_png(svg, dest):
        drawn.append(svg)
        Path(dest).write_bytes(b"\x89PNG fake")
        return True
    monkeypatch.setattr(S2, "to_png", fake_png)
    monkeypatch.setattr(S2, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(news_preview, "_national_context", _hridc_context)
    story = _hridc_story()
    story["map"] = {"kind": "tender", "trace": {"kind": "document", "points": HRIDC_TRACE, "km": 4.61,
                                                "rail_building": True, "source": "HRIDC's ESIA addendum (Feb 2025)"},
                    "places": [{"name": "Dhulawat (HORC)", "lon": 76.97598, "lat": 28.235, "kind": "station"},
                               {"name": "New Tauru (DFC)", "lon": 76.96736, "lat": 28.20163, "kind": "station"}]}
    ctx = N.Ctx(tmp_path, None, date(2026, 12, 19), cfg={"detect": dict(N.DEFAULTS), "official_hosts": []})
    pics = news_preview.pictures(ctx, None, story, {"headline": "h", "timeline": []}, log=lambda *_: None)
    rm = pics["route_map"]
    assert rm["png"] == b"\x89PNG fake" and rm["plan"]["basis"] == "document" and rm["lead"] is True
    assert news_preview.hero_of(pics, {}) == "route_map" and "estimated_map" not in pics and "map" not in pics
    assert "as we traced it from HRIDC's ESIA addendum (Feb 2025), not a surveyed alignment" in rm["caption"]
    svg = drawn[0]
    assert 'width="900" height="1125" viewBox="0 0 600 750"' in svg                       # drawn 600, shown 900
    assert 'stroke="#c2410c" stroke-width="8" stroke-linejoin="round" stroke-dasharray="14 9"' in svg   # dashed
    assert ">Dhulawat (HORC)<" in svg and ">New Tauru (DFC)<" in svg
    assert "traced by Kaam Chalu Hai from HRIDC" in svg and ">Railway being built<" in svg
    assert ">Dhulawat – New Tauru<" in svg                                                # the title chip
    share = drawn[1:]
    assert pics["share"]["png"] == b"\x89PNG fake" and any('viewBox="0 0 1200 630"' in x for x in share)
    assert news_preview.figure(rm).startswith("<figure><img")


def test_export_writes_the_traced_map_and_its_share_card(tmp_path, monkeypatch):
    import json as _json
    from infra_tracker import corridor_style2 as S2, db as _db, news_export, news_preview, news_store
    monkeypatch.setattr(S2, "to_png", lambda svg, dest: Path(dest).write_bytes(b"\x89PNG fake") or True)
    monkeypatch.setattr(S2, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(news_preview, "_national_context", _hridc_context)
    monkeypatch.setattr(news_store, "MATERIAL_DIR", tmp_path / "material")
    story = _hridc_story()
    story["map"] = {"kind": "tender", "trace": {"kind": "document", "points": HRIDC_TRACE, "km": 4.61,
                                                "source": "HRIDC's ESIA addendum (Feb 2025)"}}
    eng = _db.get_engine(f"sqlite:///{tmp_path / 't.db'}")
    # the writer chose the timeline: no map could be drawn when the article was written
    tl = [{"date": "2026-11-28", "event": "Original notice"}, {"date": "2026-12-10", "event": "Bidding opens"},
          {"date": "2027-01-12", "event": "Bids due"}]
    art = {"headline": "HRIDC Invites Bids", "dek": "d", "lede": "l", "sections": [], "key_facts": [], "timeline": tl,
           "picture": {"kind": "timeline", "title": "", "labels": [], "caption": ""}, "size": "small",
           "sources": [], "sign_off": None}
    with eng.begin() as conn:
        conn.execute(_db.news_stories.insert().values(
            id="s3", key="s3", subject="s3", type="tender", sector="rail", states='["haryana"]',
            event_date="2026-12-10", facts=_json.dumps({"items": [], "lines": []}), sources="[]", projects="[]",
            map=_json.dumps(story["map"]), status="approved", status_at="2026-12-18T00:00:00+00:00",
            detector_version="t", detected_at="t"))
        conn.execute(_db.news_articles.insert().values(
            id="s3:en:1", story_id="s3", lang="en", attempt=1, article=_json.dumps(art), mech_check="[]",
            check='{"ok": true, "problems": []}', status="ok", prompt_hash="h", written_at="t"))
    ctx = N.Ctx(tmp_path, eng, date(2026, 12, 19), cfg={"detect": dict(N.DEFAULTS), "official_hosts": []})
    news_export.build(eng, ctx, tmp_path, log=lambda *_: None)
    ix = _json.loads((tmp_path / "news" / "index.json").read_text())
    full = _json.loads((tmp_path / "news" / "s" / f"{ix['rows'][0]['slug']}.json").read_text())
    assert [p["kind"] for p in full["pictures"]] == ["route_map", "timeline"]   # the traced map leads
    pic = full["pictures"][0]
    assert pic["src"].endswith(".png") and "-route_map-" in pic["src"] and ix["rows"][0]["image"] == pic["src"]
    assert (tmp_path / "news" / "img" / pic["src"].rsplit("/", 1)[1]).read_bytes() == b"\x89PNG fake"
    # the link preview's card (news 2.3): its own file, named in the article, never among its pictures
    assert full["share"]["src"].startswith("data/news/img/s3-share-") and full["share"]["src"].endswith(".png")
    assert (tmp_path / "news" / "img" / full["share"]["src"].rsplit("/", 1)[1]).exists()
    assert full["note"] == "news 2.4"
    # news 2.4: the same map for the site's live map, in its own file (loaded only when a reader gets a live map)
    live = pic["live"]
    assert live["src"].startswith("data/news/map/s3-") and live["src"].endswith(".json")
    plan = _json.loads((tmp_path / "news" / "map" / live["src"].rsplit("/", 1)[1]).read_text())
    assert plan["bbox"] == live["bbox"] and plan["kind"] == "rail" and plan["basis"] == "document"
    story_lines = [f for f in plan["lines"]["features"] if f["properties"]["role"] == "story"]
    assert len(story_lines) == 1 and story_lines[0]["properties"]["dash"] is True   # traced from a document: dashed
    assert plan["caption"] == pic["caption"] and plan["legend"][0]["text"].startswith("This story")
    assert full["pictures"][1].get("live") is None                                 # the timeline has none


def test_geocoder_reads_the_national_context(tmp_path):
    """Overpass was down on 19-Dec-2026 (both instances: "runtime error: open64 ... osm3s_osm_base"): the national
    extract's towns, villages and railway stations (any of their names) answer first; a name that several places far
    apart carry is not guessed."""
    from infra_tracker import db as _db, picture_context as PC
    e5 = PC.E5
    pc = PC.Context({"places": [["Taoru", 1, round(76.9447 * e5), round(28.2041 * e5), {}],
                                ["Kheri", 3, round(76.913 * e5), round(28.163 * e5), {}],
                                ["Kheri", 3, round(76.400 * e5), round(28.900 * e5), {}],
                                ["Garhi Harsaru", 3, round(76.9380 * e5), round(28.4452 * e5), {}]],
                     "rail": {"stations": [["Garhi Harsaru Junction", "Garhi Harsaru|GHH Junction", "GHH",
                                            round(76.9395 * e5), round(28.4436 * e5), "station", 1]]}})
    assert "taoru" in G.variants("New Tauru") and "tauru" in G.variants("Taoru")
    eng = _db.get_engine(f"sqlite:///{tmp_path / 't.db'}")
    logs = []
    area = (27.35, 74.17, 31.23, 77.9)  # Haryana, padded
    got = G.resolve(eng, ["New Tauru", "Garhi Harsaru", "Kheri", "Sohna"], area, export_dir=tmp_path, online=False,
                    context=pc, log=logs.append)
    assert got["New Tauru"] == {"lon": 76.9447, "lat": 28.2041, "how": G.CONTEXT_HOW, "matched": "Taoru"}
    # the village and its station by another name are one place: the station
    assert got["Garhi Harsaru"]["matched"] == "Garhi Harsaru" and got["Garhi Harsaru"]["lon"] == 76.9395
    assert got["Kheri"] is None and "too far apart" in logs[0]
    assert got["Sohna"] is None
    # only inside the area searched
    assert G.resolve(eng, ["Taoru"], (20.0, 70.0, 21.0, 71.0), export_dir=tmp_path, online=False,
                     context=pc)["Taoru"] is None



def test_geocoder_keeps_answers_inside_the_story_s_states(tmp_path, monkeypatch):
    """Owner, 19-Dec-2026: a wrong state's end is worse than no map ("Farukhnagar" had matched a Farukh Nagar in Uttar
    Pradesh for a Haryana story, inside Haryana's box). An answer of the national extract or of Overpass is kept only
    inside the story's states' outlines; the "several places far apart" rule applies to what is left."""
    from infra_tracker import db as _db, picture_context as PC
    e5 = PC.E5
    geo = tmp_path / "geo"
    geo.mkdir()
    square = lambda x0, x1: [[[x0, 28.0], [x1, 28.0], [x1, 29.0], [x0, 29.0], [x0, 28.0]]]  # noqa: E731
    geo.joinpath("states.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"slug": "haryana"}, "geometry": {"type": "Polygon", "coordinates": square(76.0, 77.2)}},
        {"type": "Feature", "properties": {"slug": "uttar-pradesh"},
         "geometry": {"type": "MultiPolygon", "coordinates": [square(77.2, 78.5)]}}]}))
    pc = PC.Context({"places": [["Farukh Nagar", 3, round(77.37 * e5), round(28.73 * e5), {}],    # Uttar Pradesh
                                ["Farukh Nagar", 3, round(76.82 * e5), round(28.45 * e5), {}],    # Haryana
                                ["Loni", 1, round(77.29 * e5), round(28.75 * e5), {}]]})          # Uttar Pradesh only
    eng = _db.get_engine(f"sqlite:///{tmp_path / 't.db'}")
    area = (27.7, 75.7, 29.3, 78.0)   # Haryana's box, padded: it takes in a strip of Uttar Pradesh
    logs = []
    got = G.resolve(eng, ["Farukh Nagar", "Loni"], area, export_dir=tmp_path, online=False, context=pc,
                    states=["haryana"], log=logs.append)
    assert got["Farukh Nagar"] == {"lon": 76.82, "lat": 28.45, "how": G.CONTEXT_HOW, "matched": "Farukh Nagar"}
    assert got["Loni"] is None
    # without the story's states (or their outlines) the box decides: two far apart, so none; Loni in the box
    got = G.resolve(eng, ["Farukh Nagar", "Loni"], area, export_dir=tmp_path, online=False, context=pc, log=logs.append)
    assert got["Farukh Nagar"] is None and "too far apart" in logs[-1] and got["Loni"]["matched"] == "Loni"
    assert G.state_shapes(tmp_path / "nowhere", ["haryana"]) is None and G.state_shapes(tmp_path, []) is None
    # Overpass answers too, fresh or remembered
    answers = [{"name": "Sohna", "lat": 28.25, "lon": 77.30, "kind": "town", "osm": "node/1"},     # Uttar Pradesh
               {"name": "Sohna", "lat": 28.25, "lon": 77.07, "kind": "town", "osm": "node/2"}]     # Haryana
    monkeypatch.setattr(G, "fetch_overpass", lambda *a, **k: answers)
    got = G.resolve(eng, ["Sohna"], area, export_dir=tmp_path, context=pc, states=["haryana"], log=logs.append)
    assert got["Sohna"]["osm"] == "node/2"
    G.remember(eng, "overpass_name", "palwal", None, [{"name": "Palwal", "lat": 28.4, "lon": 77.5, "kind": "town"}])
    monkeypatch.setattr(G, "fetch_overpass", lambda *a, **k: [])
    assert G.resolve(eng, ["Palwal"], area, export_dir=tmp_path, context=pc, states=["haryana"])["Palwal"] is None


def test_traced_map_looks_up_the_story_s_places_in_its_states(tmp_path):
    """A wrong state's end is worse than no map (owner, 19-Dec-2026): the traced map's places come from the story's
    states only; a name two places far apart carry is left off unless one lies by the story's line."""
    from infra_tracker import news_maps, picture_context as PC
    geo = tmp_path / "geo"
    geo.mkdir()
    square = lambda x0, x1: [[[x0, 28.0], [x1, 28.0], [x1, 29.0], [x0, 29.0], [x0, 28.0]]]  # noqa: E731
    geo.joinpath("states.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"slug": "haryana"}, "geometry": {"type": "Polygon", "coordinates": square(76.0, 77.2)}},
        {"type": "Feature", "properties": {"slug": "uttar-pradesh"}, "geometry": {"type": "Polygon", "coordinates": square(77.2, 78.5)}}]}))
    e5 = PC.E5
    pc = PC.Context({"places": [["Loni", 1, round(77.29 * e5), round(28.75 * e5), {}],
                                ["Rampur", 3, round(76.30 * e5), round(28.20 * e5), {}],
                                ["Rampur", 3, round(76.90 * e5), round(28.80 * e5), {}],
                                ["Tauru", 1, round(76.95 * e5), round(28.21 * e5), {}]]})
    ctx = N.Ctx(tmp_path, None, date(2026, 12, 19), cfg={"detect": dict(N.DEFAULTS), "official_hosts": []})
    got = news_maps.find_places(ctx, pc, ["Loni", "Rampur", "Taoru"], ["haryana"], log=lambda *_: None)
    assert got["Loni"] is None                                       # in Uttar Pradesh only
    assert got["Rampur"] is None                                     # two villages far apart: neither
    assert got["Taoru"]["matched"] == "Tauru"                        # a town spelled another way
    near = [[76.88, 28.79], [76.92, 28.81]]                          # a line passing the second Rampur
    got = news_maps.find_places(ctx, pc, ["Rampur"], ["haryana"], near=near, log=lambda *_: None)
    assert (got["Rampur"]["lon"], got["Rampur"]["lat"]) == (76.9, 28.8)


def test_geocoder_keeps_our_geonames_places_inside_the_story_s_states(tmp_path):
    """Our own points are looked up first, so a GeoNames place in the next state would win: for a story given its
    states it must lie inside one of them; a metro station keeps the area's box (a metro line may cross a border)."""
    from infra_tracker import db as _db, picture_context as PC
    geo = tmp_path / "geo"
    geo.mkdir()
    square = lambda x0, x1: [[[x0, 28.0], [x1, 28.0], [x1, 29.0], [x0, 29.0], [x0, 28.0]]]  # noqa: E731
    pt = lambda name, lon, lat: {"type": "Feature", "properties": {"name": name},  # noqa: E731
                                 "geometry": {"type": "Point", "coordinates": [lon, lat]}}
    geo.joinpath("states.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"slug": "haryana"}, "geometry": {"type": "Polygon", "coordinates": square(76.0, 77.2)}},
        {"type": "Feature", "properties": {"slug": "uttar-pradesh"}, "geometry": {"type": "Polygon", "coordinates": square(77.2, 78.5)}}]}))
    # the Uttar Pradesh one first in the file: before the filter it would have been taken
    geo.joinpath("places.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        pt("Farukh Nagar", 77.37, 28.73), pt("Farukh Nagar", 76.82, 28.45), pt("Loni", 77.29, 28.75)]}))
    geo.joinpath("metro-stations.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        pt("Shiv Vihar", 77.29, 28.71)]}))
    eng = _db.get_engine(f"sqlite:///{tmp_path / 't.db'}")
    area = (27.7, 75.7, 29.3, 78.0)
    pc = PC.Context({})
    got = G.resolve(eng, ["Farukh Nagar", "Loni", "Shiv Vihar"], area, export_dir=tmp_path, online=False, context=pc,
                    states=["haryana"])
    assert got["Farukh Nagar"] == {"lon": 76.82, "lat": 28.45, "how": "GeoNames", "matched": "Farukh Nagar"}
    assert got["Loni"] is None                                              # in Uttar Pradesh only
    assert got["Shiv Vihar"]["how"] == "metro stations (OpenStreetMap)"     # a metro station: the box decides
    # no states (a metro story): the box, as before; the first in the file
    got = G.resolve(eng, ["Farukh Nagar", "Loni"], area, export_dir=tmp_path, online=False, context=pc)
    assert got["Farukh Nagar"]["lon"] == 77.37 and got["Loni"]["matched"] == "Loni"



def test_every_story_type_has_a_label():
    """Each story type shows a label on the site (type_label), including the hand-stored 'status' story."""
    from infra_tracker import news_detect as N
    assert all(t in N.LABEL and t in N.WEIGHT for t in N.TYPES)
    assert N.LABEL["status"] == "Where it stands"


def test_date_moves_with_a_month_only_date():
    from types import SimpleNamespace
    from infra_tracker.news_analysis import date_moves

    def said(old, new):
        ch = {"field": "scheduled_completion_date", "old": old, "new": new}
        card = {"history": [{"snapshot_date": "2026-12-30", "changes": [ch]}]}
        return date_moves(SimpleNamespace(card=lambda _k, _i: card), "x", date(2027, 1, 1))[0]

    assert said("2026-12", "2027-03-31").endswith("from December 2026 to 31 March 2027.")
    assert said("2026-12-01", "2026-12-31").endswith("to 31 December 2026, 30 days later.")
    assert said("2026-12-31", "2026-12-01").endswith("to 1 December 2026, 30 days earlier.")
