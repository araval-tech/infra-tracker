"""News search: Bing News RSS (default), GDELT DOC API, Google News RSS (robots-blocked).

Google News' robots.txt disallows /rss for all user agents, so that backend stops at the
robots check and is recorded as blocked. Bing News RSS is allowed by bing.com/robots.txt
(its feed carries a "personal, non-commercial use" notice; see docs/architecture.md). GDELT asks for
<= 1 request / 5 s and only covers roughly the last 3 months.

For candidate items (alias hit, score >= review) the publisher article is fetched (robots
checked per host) so extraction sees more than a headline.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, quote_plus, urlsplit

from selectolax.lexbor import LexborHTMLParser

from .. import linking
from ..dates import parse_rfc822
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from .base import ROBOTS, UNREACHABLE, CrawlContext, SourceResult
from .docs import already_have, store_document

SOURCE = "news"
BING = "https://www.bing.com/news/search?q={q}&format=rss&setlang=en-IN&cc=IN&count=50"
GDELT = "https://api.gdeltproject.org/api/v2/doc/doc?query={q}&mode=artlist&format=json&maxrecords=100&timespan=3m&sort=datedesc"
GNEWS = "https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"


def _strip_html(s: str) -> str:
    if not s:
        return ""
    if "<" in s:
        s = LexborHTMLParser(s).text(separator=" ")
    return " ".join(s.split())


def parse_bing_rss(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text)
    out = []
    for item in root.iter("item"):
        link = (item.findtext("link") or "").strip()
        real = link
        qs = parse_qs(urlsplit(link).query)
        if "url" in qs:
            real = qs["url"][0]
        src = None
        for child in item:
            if child.tag.endswith("Source"):
                src = (child.text or "").strip()
        out.append({
            "title": _strip_html(item.findtext("title") or ""),
            "url": real,
            "description": _strip_html(item.findtext("description") or ""),
            "published_at": parse_rfc822(item.findtext("pubDate")),
            "publisher": src,
        })
    return out


def parse_gdelt(json_text: str) -> list[dict]:
    try:
        data = json.loads(json_text)
    except ValueError:
        return []
    out = []
    for a in data.get("articles", []) or []:
        sd = a.get("seendate") or ""
        m = re.match(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})", sd)
        out.append({"title": a.get("title") or "", "url": a.get("url") or "", "description": "",
                    "published_at": f"{m.group(1)}-{m.group(2)}-{m.group(3)}T{m.group(4)}:{m.group(5)}" if m else None,
                    "publisher": a.get("domain")})
    return out


def article_text(html: str, limit: int = 20000) -> str:
    tree = LexborHTMLParser(html)
    for bad in tree.css("script, style, nav, header, footer, aside, form, noscript"):
        bad.decompose()
    root = tree.css_first("article") or tree.body
    if root is None:
        return ""
    paras = [" ".join(p.text().split()) for p in root.css("p")]
    paras = [p for p in paras if len(p) > 40]
    return "\n".join(paras)[:limit]


class News:
    name = SOURCE
    label = "News (Bing News RSS; GDELT; Google News RSS blocked by robots.txt)"

    def crawl(self, ctx: CrawlContext) -> SourceResult:
        backends = ctx.options.get("news_backends") or ["bing", "gdelt", "gnews"]
        counts = {"queries": 0, "items": 0, "candidates": 0, "articles_fetched": 0, "new_docs": 0}
        notes: list[str] = []
        backend_status: dict[str, str] = {}
        items: dict[str, dict] = {}
        max_articles = int(ctx.options.get("max_articles", 40))
        with PoliteClient(SOURCE, ctx.run_id, engine=ctx.engine) as client:
            for project in ctx.projects:
                queries = project.queries.get("news", [])
                for backend in backends:
                    url_t = {"bing": BING, "gdelt": GDELT, "gnews": GNEWS}[backend]
                    qs = queries if backend != "gdelt" else ['"Jagtial" Karimnagar', "Jagtial highway"]
                    ok = 0
                    for q in qs:
                        url = url_t.format(q=quote_plus(q) if backend != "gdelt" else quote_plus(q).replace("+", "%20"))
                        try:
                            f = client.get(url)
                        except RobotsDisallowed:
                            backend_status[backend] = "blocked by robots.txt"
                            break
                        except Blocked as exc:  # refused us: stop this backend, no retry with other headers
                            backend_status[backend] = f"blocked by the site ({_status_of(exc)})"
                            break
                        except FetchError as exc:
                            backend_status[backend] = f"error: {_status_of(exc)}"
                            if backend == "gdelt":
                                break
                            continue
                        counts["queries"] += 1
                        try:
                            found = parse_bing_rss(f.text) if backend in ("bing", "gnews") else parse_gdelt(f.text)
                        except ET.ParseError as exc:
                            backend_status[backend] = f"unparseable response: {exc}"
                            if backend == "gdelt" or "limit requests" in f.text.lower():
                                break
                            continue
                        ok += 1
                        for it in found:
                            if not it["url"]:
                                continue
                            it["backend"] = backend
                            it["query"] = q
                            items.setdefault(it["url"], it)
                    if backend not in backend_status:
                        backend_status[backend] = f"ok ({ok} queries)"
            counts["items"] = len(items)
            # score; keep only candidates (alias/NH hit)
            fetched = 0
            for url, it in sorted(items.items(), key=lambda kv: kv[1].get("published_at") or "", reverse=True):
                text = f"{it['title']}. {it['description']}"
                best = max((linking.score_text(p, text) for p in ctx.projects), key=lambda s: s.score)
                if not best.is_candidate:
                    continue
                counts["candidates"] += 1
                body = it["description"]
                fetch_id = None
                if (best.score >= linking.REVIEW and fetched < max_articles and not ctx.options.get("no_articles")
                        and not already_have(ctx, SOURCE, url)):
                    try:
                        af = client.get(url)
                        fetched += 1
                        if "html" in (af.content_type or ""):
                            txt = article_text(af.text)
                            if txt:
                                body = it["description"] + "\n" + txt
                        fetch_id = af.id
                    except RobotsDisallowed:
                        notes.append(f"robots disallows {urlsplit(url).netloc}")
                    except FetchError as exc:
                        notes.append(f"{urlsplit(url).netloc}: {str(exc)[:80]}")
                elif already_have(ctx, SOURCE, url):
                    continue  # stored on an earlier run; RSS snippet has nothing new
                _, state = store_document(
                    ctx, source=SOURCE, kind="news", key=url, url=url, title=it["title"],
                    published_at=it["published_at"], body=body,
                    meta={"publisher": it["publisher"], "backend": it["backend"], "query": it["query"],
                          "rule_score": best.score}, fetch_id=fetch_id)
                counts["new_docs"] += state == "new"
            counts["articles_fetched"] = fetched
        ctx.options.setdefault("_news_backends", backend_status)
        good = [b for b, s in backend_status.items() if s.startswith("ok")]
        status = "works" if "bing" in good else ("partial" if good else "unreachable")
        reason = None
        if status != "works":
            reason = ROBOTS if all("robots" in s for b, s in backend_status.items() if b not in good) else UNREACHABLE
        detail = "; ".join(f"{b}: {s}" for b, s in backend_status.items())
        if notes:
            detail += " | " + "; ".join(sorted(set(notes))[:5])
        return SourceResult(status, detail, counts, reason=reason)


def _status_of(exc: Exception) -> str:
    """'HTTP 429 for https://…' -> 'HTTP 429': run details name the failure, not the URL."""
    m = re.match(r"(HTTP \d{3})", str(exc))
    return m.group(1) if m else type(exc).__name__
