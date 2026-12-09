"""Metro corporation pages, news (Bing News RSS) and Wikipedia (discovery only) for metro / RRTS lines.

Corporation pages: the URLs in config/metro.toml [[corp_page]] (robots.txt checked per host). Visible text is
kept (headings, paragraphs, list items, table cells) for the LLM pass.

News: Bing News RSS (allowed by bing.com/robots.txt; Google News RSS is disallowed, see docs/architecture.md) with each
system's queries from the catalogue; items that name a metro system and an event word (opened, inaugurated,
deadline, delay, cost, ...) are kept, and the publisher article is fetched when its robots.txt allows.

Wikipedia (CC BY-SA): each system's article, read only to discover lines and fields. Facts from it are stored with
tier `wikipedia` and are never shown as verified or used in plain-language claims.
"""

from __future__ import annotations

import re
from urllib.parse import quote_plus, urlsplit

from selectolax.lexbor import LexborHTMLParser

from ..http import Blocked, FetchError, RobotsDisallowed
from . import metro_catalogue as mc
from . import metro_store as ms
from .news import BING, article_text, parse_bing_rss

NEWS = "metro_news"
CORP = "metro_corp"
WIKI = "metro_wiki"
_METRO = re.compile(r"\bmetro\b|\brrts\b|namo bharat|rapidx|monorail|metro ?neo|metrolite", re.I)
_EVENT = re.compile(r"open|inaugurat|launch|commenc|start|deadline|delay|target|cost|revis|escalat|complet|trial|"
                    r"cmrs|safety|approv|sanction|progress|operational|passenger service|commuters", re.I)


def page_text(html: str, limit: int = 40000) -> str:
    text = _page_text(html, limit, drop_forms=True)
    if len(text) < 200:
        # an ASP.NET page wraps its whole body in one <form> (punemetrorail.org): read it with its forms kept
        text = max(text, _page_text(html, limit, drop_forms=False), key=len)
    return text


def _page_text(html: str, limit: int, drop_forms: bool) -> str:
    tree = LexborHTMLParser(html)
    bad = "script, style, noscript, nav, header, footer, svg, iframe" + (", form" if drop_forms else "")
    for node in tree.css(bad):
        node.decompose()
    root = tree.body
    if root is None:
        return ""
    out, seen = [], set()
    for n in root.css("h1, h2, h3, h4, p, li, td, th, dt, dd"):
        t = " ".join(n.text(separator=" ").split())
        if len(t) < 3 or t in seen:
            continue
        seen.add(t)
        out.append(t)
    return "\n".join(out)[:limit]


def crawl_corp(eng, run_id: str, cat: mc.Catalogue, opts: dict, log=print) -> dict:
    counts = {"pages": 0, "fetched": 0, "new_docs": 0, "blocked": 0, "errors": 0}
    notes = []
    with ms.client(CORP, run_id, eng) as c:
        for page in cat.corp_pages:
            counts["pages"] += 1
            url = page["url"]
            try:
                f = c.get(url)
            except RobotsDisallowed:
                counts["blocked"] += 1
                notes.append(f"{urlsplit(url).netloc}: robots.txt disallows")
                continue
            except Blocked as exc:
                counts["blocked"] += 1
                notes.append(f"{urlsplit(url).netloc}: {str(exc)[:40]}")
                continue
            except FetchError as exc:
                counts["errors"] += 1
                notes.append(f"{urlsplit(url).netloc}: {str(exc)[:50]}")
                continue
            counts["fetched"] += 1
            text = page_text(f.text) if "html" in (f.content_type or "html") else f.text[:40000]
            title = (LexborHTMLParser(f.text).css_first("title").text(strip=True)
                     if LexborHTMLParser(f.text).css_first("title") else url)
            sysname = cat.systems[page["system"]].name if page.get("system") in cat.systems else ""
            _, state = ms.store_doc(eng, source=CORP, kind="corp_page", key=url, url=url,
                                    title=f"{title} ({sysname}: {page.get('about', '')})".strip(),
                                    published_at=ms.db.now_iso()[:10], body=f"{sysname}\n{text}",
                                    meta={"system": page.get("system"), "about": page.get("about")},
                                    fetch_id=f.id, sha256=f.sha256)
            counts["new_docs"] += state == "new"
    status = "works" if counts["fetched"] else ("blocked" if counts["blocked"] else "unreachable")
    if counts["fetched"] and (counts["blocked"] or counts["errors"]):
        status = "partial"
    return {"status": status, "detail": f"{counts['fetched']}/{counts['pages']} corporation pages read"
                                        + ("; " + "; ".join(notes[:6]) if notes else ""), "counts": counts}


def news_queries(cat: mc.Catalogue) -> list[str]:
    qs = []
    for s in cat.systems.values():
        qs += s.news
    return list(dict.fromkeys(qs))


def keep_item(cat: mc.Catalogue, title: str, desc: str) -> list[str]:
    t = f"{title}. {desc}"
    if not _METRO.search(t) or not _EVENT.search(t):
        return []
    return cat.systems_in_text(t)


def crawl_news(eng, run_id: str, cat: mc.Catalogue, opts: dict, log=print) -> dict:
    counts = {"queries": 0, "items": 0, "kept": 0, "articles": 0, "new_docs": 0}
    max_articles = int(opts.get("max_articles", 40))
    notes = []
    items: dict[str, dict] = {}
    with ms.client(NEWS, run_id, eng) as c:
        for q in news_queries(cat)[: int(opts.get("max_news_queries", 60))]:
            try:
                f = c.get(BING.format(q=quote_plus(q)))
            except (RobotsDisallowed, Blocked) as exc:
                return {"status": "blocked", "detail": f"bing: {exc}", "counts": counts}
            except FetchError as exc:
                notes.append(f"bing: {str(exc)[:40]}")
                continue
            counts["queries"] += 1
            try:
                found = parse_bing_rss(f.text)
            except Exception as exc:  # noqa: BLE001  (an HTML error page instead of RSS)
                notes.append(f"unparseable feed for {q!r}: {type(exc).__name__}")
                continue
            for it in found:
                if it["url"]:
                    it["query"] = q
                    items.setdefault(it["url"], it)
        counts["items"] = len(items)
        fetched = 0
        for url, it in sorted(items.items(), key=lambda kv: kv[1].get("published_at") or "", reverse=True):
            systems = keep_item(cat, it["title"], it["description"])
            if not systems:
                continue
            counts["kept"] += 1
            if ms.have_doc(eng, NEWS, url):
                continue
            body = it["description"]
            fetch_id = sha = None
            if fetched < max_articles:
                try:
                    af = c.get(url)
                    fetched += 1
                    if "html" in (af.content_type or ""):
                        txt = article_text(af.text)
                        if txt:
                            body = f"{it['description']}\n{txt}"
                    fetch_id, sha = af.id, af.sha256
                except RobotsDisallowed:
                    notes.append(f"robots disallows {urlsplit(url).netloc}")
                except FetchError as exc:
                    notes.append(f"{urlsplit(url).netloc}: {str(exc)[:40]}")
            _, state = ms.store_doc(eng, source=NEWS, kind="news", key=url, url=url, title=it["title"],
                                    published_at=it["published_at"], body=body,
                                    meta={"publisher": it.get("publisher"), "query": it.get("query"),
                                          "systems": systems}, fetch_id=fetch_id, sha256=sha)
            counts["new_docs"] += state == "new"
        counts["articles"] = fetched
    return {"status": "works" if counts["queries"] else "unreachable",
            "detail": f"Bing News RSS: {counts['queries']} queries, {counts['kept']} metro items kept, "
                      f"{counts['articles']} articles read" + (" | " + "; ".join(sorted(set(notes))[:5]) if notes else ""),
            "counts": counts}


# ---------------------------------------------------------------------------
# Wikipedia: discovery of lines and fields (never verified facts)
# ---------------------------------------------------------------------------

WIKI_URL = "https://en.wikipedia.org/wiki/{page}"


def wiki_tables(html: str) -> list[list[list[str]]]:
    """Every wikitable as rows of cell texts (header row first)."""
    tree = LexborHTMLParser(html)
    for bad in tree.css("sup.reference, style, script"):
        bad.decompose()
    out = []
    for tb in tree.css("table.wikitable"):
        rows = []
        for tr in tb.css("tr"):
            cells = [" ".join(td.text(separator=" ").split()) for td in tr.css("th, td")]
            if cells:
                rows.append(cells)
        if rows:
            out.append(rows)
    return out


def wiki_facts(cat: mc.Catalogue, system_key: str, html: str) -> list[dict]:
    """Length / stations per line from the system article's line tables (tier wikipedia, discovery only)."""
    facts = []
    lines = [l for l in cat.lines.values() if l.system == system_key]
    for rows in wiki_tables(html):
        head = [h.lower() for h in rows[0]]
        if not any("length" in h for h in head) or not any("station" in h for h in head):
            continue
        i_len = next(i for i, h in enumerate(head) if "length" in h)
        i_st = next(i for i, h in enumerate(head) if "station" in h)
        for r in rows[1:]:
            if len(r) <= max(i_len, i_st):
                continue
            row_text = " ".join(r)
            cands = [l for l in lines if mc.line_mentioned(cat, l.id, " ".join(r[: min(len(r), 3)]))]
            if len(cands) != 1:
                continue
            l = cands[0]
            km = re.search(r"(\d+(?:\.\d+)?)\s*(?:km)?", r[i_len])
            st = re.search(r"^\s*(\d+)", r[i_st])
            quote = row_text[:300]
            if km:
                facts.append({"subject": f"line:{l.id}", "field": "length_km", "value": {"number": float(km.group(1))},
                              "quote": quote, "mapping": "pattern", "confidence": 0.4, "verified": True,
                              "note": "Wikipedia table row (discovery only)"})
            if st:
                facts.append({"subject": f"line:{l.id}", "field": "stations", "value": {"number": float(st.group(1))},
                              "quote": quote, "mapping": "pattern", "confidence": 0.4, "verified": True,
                              "note": "Wikipedia table row (discovery only)"})
    return facts


def crawl_wiki(eng, run_id: str, cat: mc.Catalogue, opts: dict, log=print) -> dict:
    counts = {"pages": 0, "fetched": 0, "facts": 0}
    notes = []
    with ms.client(WIKI, run_id, eng) as c:
        for s in cat.systems.values():
            if not s.wikipedia:
                continue
            counts["pages"] += 1
            url = WIKI_URL.format(page=s.wikipedia)
            try:
                f = c.get(url)
            except RobotsDisallowed:
                return {"status": "blocked", "detail": "robots.txt disallows en.wikipedia.org/wiki/", "counts": counts}
            except FetchError as exc:
                notes.append(f"{s.wikipedia}: {str(exc)[:40]}")
                continue
            counts["fetched"] += 1
            did, _ = ms.store_doc(eng, source=WIKI, kind="wikipedia", key=url, url=url, title=f"Wikipedia: {s.name}",
                                  published_at=ms.db.now_iso()[:10], body=page_text(f.text, limit=60000),
                                  meta={"system": s.key, "licence": "CC BY-SA 4.0"}, fetch_id=f.id, sha256=f.sha256)
            facts = wiki_facts(cat, s.key, f.text)
            doc = {"id": did, "source": WIKI, "url": url, "title": f"Wikipedia: {s.name}",
                   "published_at": ms.db.now_iso()[:10]}
            with eng.begin() as conn:
                st = ms.replace_doc_facts(conn, doc, "rule", facts, run_id)
            counts["facts"] += st["new"] + st["kept"]
    return {"status": "works" if counts["fetched"] else "unreachable",
            "detail": f"{counts['fetched']}/{counts['pages']} system articles read (discovery only), "
                      f"{counts['facts']} unverified line facts" + ("; " + "; ".join(notes[:3]) if notes else ""),
            "counts": counts}
