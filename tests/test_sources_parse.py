import json

import httpx
from conftest import fixture_text
from sqlalchemy import select

from infra_tracker import db
from infra_tracker.extract import extract_events
from infra_tracker.http import PoliteClient, RobotsDisallowed
from infra_tracker.sources import nhai, news, pib, sansad


def test_pib_search_results():
    res = pib.parse_search_results(fixture_text("pib_search.html"))
    assert {r["prid"] for r in res} == {"2268358", "2268352"}
    assert all(r["published_at"] == "2026-06-03" for r in res)


def test_sansad_ls_filter():
    payload = json.loads(fixture_text("sansad_ls_search.json"))
    items, total = sansad.ls_candidates(payload)
    kept = [q for q in items if sansad.keep_ls(q)]
    assert any(q["quesNo"] == 4377 and q["subjects"].startswith("Upgradation of NH 563") for q in kept)
    assert all("ROAD" in q["ministry"] for q in kept)
    assert total >= len(items)


def test_sansad_rs_records():
    payload = json.loads(fixture_text("sansad_rs_search.json"))
    titles = [r["qtitle"] for r in payload["records"]]
    assert any("Jagityal" in t for t in titles)


def test_bing_rss_unwraps_publisher_url():
    items = news.parse_bing_rss(fixture_text("bing_news.xml"))
    assert items and all(i["url"].startswith("http") and "bing.com" not in i["url"] for i in items)
    assert all(i["published_at"] for i in items)


def test_nhai_project_list_row_event(project):
    rows = nhai.project_rows(json.loads(fixture_text("nhai_dpr_in_progress_projects.json")))
    jk = next(r for r in rows if r["project_name"] == "Jagtial - Karimnagar")
    text = nhai.row_text(jk, "DPR in progress")
    evs = extract_events(project, {"source": "nhai", "kind": "nhai_project_list", "title": f"NHAI list: {jk['project_name']}",
                                   "published_at": "2024-02-09", "body": text,
                                   "meta": {"file": "dpr_in_progress", "row": jk}})
    assert len(evs) == 1 and evs[0]["stage"] == "concept_dpr" and "Balance for Award" in evs[0]["title"]
    kw = next(r for r in rows if "Warangal" in r["project_name"])
    assert extract_events(project, {"source": "nhai", "kind": "nhai_project_list", "title": kw["project_name"],
                                    "published_at": "2024-02-09", "body": nhai.row_text(kw, "x"),
                                    "meta": {"file": "dpr_in_progress", "row": kw}}) == []


def test_polite_client_raw_store_dedupes_and_respects_robots(engine, tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
        return httpx.Response(200, text="<html>same body</html>", headers={"content-type": "text/html"})

    slept = []
    client = PoliteClient("test", "run1", engine=engine, transport=httpx.MockTransport(handler), sleep=slept.append)
    a = client.get("https://example.org/a")
    b = client.get("https://example.org/b")
    assert a.sha256 == b.sha256 and a.path == b.path  # identical content stored once
    with engine.connect() as conn:
        rows = conn.execute(select(db.fetches).where(db.fetches.c.source == "test")).fetchall()
    assert len(rows) == 2  # but every fetch has its metadata row
    assert any(s > 0 for s in slept)  # per-host spacing applied
    try:
        client.get("https://example.org/private/x")
        raise AssertionError("robots.txt should block")
    except RobotsDisallowed:
        pass
