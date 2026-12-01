"""Corroboration for state expressways: PIB releases, the Maharashtra information department (Mahasamvad) and news.

PIB       title searches on the JSON endpoint behind PIB's Advanced Search (the enrichment crawler's helpers), one
          per configured keyword, every ministry; a release is kept only when its title names a configured
          expressway (aliases / not_aliases). Stored in the shared `pib` documents with the shared keys, so a
          release the enrichment crawler already holds is never fetched again. The first run reads from
          settings.pib_start; later runs only the last settings.pib_recent_days.
DIPR      Mahasamvad (mahasamvad.in, DGIPR Maharashtra; WordPress, robots.txt only disallows /wp-admin/): the public
          REST search (wp-json/wp/v2/posts?search=…) per configured term (Marathi names); posts whose title names the
          expressway are stored (source sx_dipr, title + excerpt, contact data removed). Event log only.
News      Bing News RSS (+ GDELT for expressways marked gdelt = true) through enrich_sources.crawl_news, a rotating
          share of the expressways each day; items are kept when their title / snippet names the expressway. Event
          log only ("Possible match, not yet verified"). Google News is disallowed by its robots.txt.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from urllib.parse import quote

from .. import db
from ..http import Blocked, FetchError, RobotsDisallowed
from . import state_expressway_common as sc

MAHASAMVAD = "https://mahasamvad.in/wp-json/wp/v2/posts?search={q}&per_page=30&_fields=id,date,link,title,excerpt"


def pib_keywords(e: dict) -> list[str]:
    if e.get("pib"):
        return list(e["pib"])
    base = re.sub(r"\s*\([^)]*\)", "", e.get("short_name") or e["name"]).replace("–", "-").strip()
    return [base]


def matching(cfg: dict, title: str) -> list[dict]:
    return [e for e in sc.expressways(cfg) if sc.names_expressway(title, e)]


def crawl_pib(eng, cfg: dict, *, run_id: str, log=print) -> dict:
    from ..enrich_sources import (PIB_PAGE_SIZE, PIB_SEARCH_API, PIB_SEARCH_PAGE, _ctx, parse_search_records,
                                  pib_key, pib_release_url, polite, release_text)
    from .docs import already_have, store_document
    st = sc.settings(cfg)
    today = date.today()
    with eng.connect() as conn:
        done = set(sc.get_state(conn, "pib_backfilled", []) or [])
    counts = {"keywords": 0, "search_requests": 0, "records": 0, "kept": 0, "already_held": 0, "fetched": 0,
              "new_docs": 0, "errors": 0}
    hits: dict[str, dict] = {}
    kws = sorted({k for e in sc.expressways(cfg) for k in pib_keywords(e)})
    ctx = _ctx(eng, run_id, log)
    try:
        with polite("pib", run_id, eng) as client:
            client.get(PIB_SEARCH_PAGE)
            for kw in kws:
                start = (date.fromisoformat(st.get("pib_start", "2015-01-01")) if kw not in done
                         else today - timedelta(days=int(st.get("pib_recent_days", 45))))
                counts["keywords"] += 1
                for page in range(1, 30):
                    body = {"moduleid": 0, "ministryId": None, "text": kw, "sday": start.day, "smonth": start.month,
                            "syear": start.year, "eday": today.day, "emonth": today.month, "eyear": today.year,
                            "pageindex": page, "pagesize": PIB_PAGE_SIZE, "langid": 1, "regionid": 3}
                    f = client.post(PIB_SEARCH_API, json=body)
                    counts["search_requests"] += 1
                    recs = parse_search_records(f.text)
                    counts["records"] += len(recs)
                    for r in recs:
                        if matching(cfg, r["title"]):
                            hits.setdefault(pib_key(r["module_id"], r["note_id"]), {**r, "keyword": kw})
                    if len(recs) < PIB_PAGE_SIZE:
                        break
                done.add(kw)
            counts["kept"] = len(hits)
            for key, h in sorted(hits.items(), key=lambda kv: kv[1].get("published_at") or "", reverse=True):
                if already_have(ctx, "pib", key):
                    counts["already_held"] += 1
                    continue
                url = pib_release_url(h["module_id"], h["note_id"])
                try:
                    f = client.get(url)
                except (Blocked, RobotsDisallowed):
                    raise
                except FetchError as exc:
                    counts["errors"] += 1
                    log(f"[sx/pib] {url}: {str(exc)[:120]}")
                    continue
                counts["fetched"] += 1
                s = release_text(f.text)
                _, state = store_document(
                    ctx, source="pib", kind="press_release" if h["module_id"] == 6 else "backgrounder", key=key,
                    url=url, title=s["title"] or h["title"], published_at=s["published_at"] or h["published_at"],
                    body=s["text"], meta={"prid": h["note_id"], "module_id": h["module_id"],
                                          "ministry": s["ministry"] or h.get("ministry"), "posted": s["posted"],
                                          "list_title": h["title"], "keyword": h["keyword"], "sx": True}, fetch_id=f.id)
                counts["new_docs"] += state == "new"
    except (Blocked, RobotsDisallowed) as exc:
        counts["blocked"] = str(exc)[:200]
    except FetchError as exc:
        counts["error"] = str(exc)[:200]
    with eng.begin() as conn:
        sc.set_state(conn, "pib_backfilled", sorted(done))
    log(f"[sx/pib] {counts}")
    return counts


def _strip(html: str) -> str:
    from selectolax.lexbor import LexborHTMLParser
    if not html:
        return ""
    return " ".join(LexborHTMLParser(html).text(separator=" ").split())


def crawl_dipr(eng, cfg: dict, *, run_id: str, log=print) -> dict:
    from ..enrich_sources import _ctx
    from .docs import store_document
    ctx = _ctx(eng, run_id, log)
    counts = {"queries": 0, "posts": 0, "kept": 0, "new_docs": 0, "errors": 0}
    with sc.polite_client(sc.SRC_DIPR, run_id, eng, hosts=("mahasamvad.in",), max_retries=1, store=False) as client:
        for e in sc.expressways(cfg):
            for term in e.get("dipr") or []:
                url = MAHASAMVAD.format(q=quote(term))
                try:
                    f = client.get(url, ext="json")
                except (Blocked, RobotsDisallowed) as exc:
                    counts["blocked"] = str(exc)[:200]
                    log(f"[sx/dipr] {exc}")
                    return counts
                except FetchError as exc:
                    counts["errors"] += 1
                    log(f"[sx/dipr] {url}: {str(exc)[:120]}")
                    continue
                counts["queries"] += 1
                clean, _ = sc.redact(f.text)  # stored only after phone numbers / e-mails are cut out
                f = client.store_content(str(f.url), clean.encode(), status=f.status, content_type="application/json",
                                         ext="json", engine=eng)
                try:
                    posts = json.loads(clean)
                except ValueError:
                    posts = []
                for p in posts if isinstance(posts, list) else []:
                    counts["posts"] += 1
                    title = _strip((p.get("title") or {}).get("rendered") or "")
                    if term.replace(" ", "") not in title.replace(" ", "") and not sc.names_expressway(title, e):
                        continue
                    counts["kept"] += 1
                    body, _ = sc.redact(_strip((p.get("excerpt") or {}).get("rendered") or ""))
                    _, state = store_document(ctx, source=sc.SRC_DIPR, kind="state_press_release", key=p.get("link") or str(p.get("id")),
                                              url=p.get("link") or "", title=title, published_at=(p.get("date") or "")[:10] or None,
                                              body=body, meta={"publisher": "DGIPR Maharashtra (Mahasamvad)", "term": term,
                                                               "expressway": e["id"], "wp_id": p.get("id")}, fetch_id=f.id)
                    counts["new_docs"] += state == "new"
    log(f"[sx/dipr] {counts}")
    return counts


def news_plan(cfg: dict, cursor: int, per_day: int) -> tuple[list[dict], int]:
    """Today's share of the news queries (rotating over every expressway), and the next cursor."""
    rows = []
    for e in sc.expressways(cfg):
        for q in e.get("news") or []:
            rows.append({"id": f"sx:{e['id']}:bing:{q}", "entity_id": f"sx:{e['id']}", "backend": "bing", "query": q,
                         "expressway": e["id"]})
            if e.get("gdelt"):
                rows.append({"id": f"sx:{e['id']}:gdelt:{q}", "entity_id": f"sx:{e['id']}", "backend": "gdelt",
                             "query": q, "expressway": e["id"]})
    if not rows:
        return [], 0
    cursor %= len(rows)
    take = (rows[cursor:] + rows[:cursor])[:per_day]
    return take, (cursor + per_day) % len(rows)


def crawl_news(eng, cfg: dict, *, run_id: str, log=print) -> dict:
    from ..enrich_sources import crawl_news as cn
    st = sc.settings(cfg)
    by_id = {e["id"]: e for e in sc.expressways(cfg)}
    with eng.connect() as conn:
        cursor = sc.get_state(conn, "news_cursor", 0) or 0
    plan, nxt = news_plan(cfg, cursor, int(st.get("news_per_day", 14)))

    def relevant(text: str, row: dict) -> bool:
        return sc.names_expressway(text, by_id[row["expressway"]])

    try:
        res = cn(eng, plan, max_articles=int(st.get("news_max_articles", 20)), gdelt=True, run_id=run_id,
                 relevant=relevant, log=log)
    except Exception as exc:  # noqa: BLE001 - the enrichment tables may be missing on a fresh DB
        res = {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    with eng.begin() as conn:
        sc.set_state(conn, "news_cursor", nxt)
    res["plan"] = len(plan)
    log(f"[sx/news] {res}")
    return res
