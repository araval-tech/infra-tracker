"""The Metro Rail Guy (themetrorailguy.com): archive backfill + weekly check, raw store, tmrg_posts.

A privately owned specialist site (metro, RRTS, HSR, expressways; launched July 2015; "© Copyright - The Metro Rail
Guy", no reuse licence published; About page: "Information shared is verified with others prior to publishing").
robots.txt allows everything but /wp-admin/. The site's sitemap index (/sitemap.xml, All in One SEO) answered
HTTP 503 on 25-Nov-2026 and /sitemap.rss lists only the 50 latest info pages, so posts and pages are read through
the site's own public WordPress REST API (/wp-json/wp/v2/posts and /pages, 50 per request): the whole archive in
~80 requests instead of ~3,800 page loads. One identity (infra-tracker/0.1), >= 3 s between requests.

Backfill once (`tracker tmrg backfill`); afterwards only a weekly check (`tracker tmrg check`: posts / pages modified
after the newest stored `modified`). Every response is kept gzip-compressed in the raw store
(data/raw/tmrg/<date>/<sha>.json.gz), so nothing is fetched twice; `tmrg_posts` holds one row per post / page with
its publication and last-modified dates and the plain text (for offline re-extraction; never exported or shown).
Copyright: only facts, a quote of at most 15 words per fact and the post URL ever leave these tables.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from html import unescape

from sqlalchemy import Column, Integer, MetaData, String, Table, Text, inspect, select

from .. import config, db
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed

SOURCE = "tmrg"
BASE = "https://themetrorailguy.com"
API = BASE + "/wp-json/wp/v2"
PER_PAGE = 50
FIELDS = "id,date,date_gmt,modified,modified_gmt,link,slug,title,content,categories,type"
MIN_INTERVAL = 3.0

tmrg_metadata = MetaData()

tmrg_posts = Table(
    "tmrg_posts", tmrg_metadata,
    Column("id", String(20), primary_key=True),  # "post:<wp id>" | "page:<wp id>"
    Column("wp_id", Integer, nullable=False),
    Column("kind", String(10), nullable=False),  # post | page
    Column("url", Text, nullable=False),
    Column("slug", Text),
    Column("title", Text),
    Column("published", String(25)),  # the post's publication date (site time, IST)
    Column("modified", String(25)),  # last modified (info pages are updated in place)
    Column("categories", Text),  # JSON list of category names
    Column("text", Text),  # plain text of the content (local only)
    Column("raw_path", Text),  # raw-store copy of the API response page that held it
    Column("fetched_at", String(40)),
    Column("extracted_at", String(40)),
)

tmrg_categories = Table(
    "tmrg_categories", tmrg_metadata,
    Column("id", Integer, primary_key=True),
    Column("name", Text),
    Column("slug", Text),
    Column("parent", Integer),
    Column("count", Integer),
)


def ensure_tables(eng) -> None:
    have = set(inspect(eng).get_table_names())
    if any(t not in have for t in tmrg_metadata.tables):
        tmrg_metadata.create_all(eng)


def client(eng, run_id: str | None = None) -> PoliteClient:
    config.HOST_MIN_INTERVAL.setdefault("themetrorailguy.com", MIN_INTERVAL)
    return PoliteClient(SOURCE, run_id, engine=eng, timeout=120, compress=True)


_BLOCK = re.compile(r"</?(?:p|div|li|ul|ol|h[1-6]|tr|table|br|blockquote|section|figure|figcaption)\b[^>]*>", re.I)
_CELL = re.compile(r"</?t[dh]\b[^>]*>", re.I)
_DROP = re.compile(r"<(script|style|noscript|iframe|svg)\b.*?</\1>", re.I | re.S)


def html_text(html: str) -> str:
    """Rendered content -> plain text: one line per block, table cells joined by " | " (local only)."""
    s = _DROP.sub(" ", html or "")
    s = _CELL.sub(" | ", s)
    s = _BLOCK.sub("\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = unescape(s).replace("\xa0", " ")
    lines = [" ".join(l.split()).strip(" |") for l in s.splitlines()]
    return "\n".join(l for l in lines if l)


def _title(v) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", (v or {}).get("rendered") or "")).split())


def store_page(eng, items: list[dict], kind: str, raw_path: str | None, cats: dict[int, str]) -> int:
    now = db.now_iso()
    n = 0
    with eng.begin() as conn:
        for it in items:
            row = {"id": f"{kind}:{it['id']}", "wp_id": it["id"], "kind": kind, "url": it.get("link"),
                   "slug": it.get("slug"), "title": _title(it.get("title")), "published": it.get("date"),
                   "modified": it.get("modified"),
                   "categories": db.dumps([cats.get(c, str(c)) for c in it.get("categories") or []]),
                   "text": html_text((it.get("content") or {}).get("rendered")), "raw_path": raw_path,
                   "fetched_at": now, "extracted_at": None}
            db.upsert(conn, tmrg_posts, row, ["id"], [k for k in row if k != "id"])
            n += 1
    return n


def fetch_categories(eng, cl: PoliteClient, log=print) -> dict[int, str]:
    out, page = {}, 1
    while page <= 20:
        f = cl.get(f"{API}/categories", params={"per_page": 100, "page": page, "_fields": "id,name,slug,parent,count"})
        items = json.loads(f.text)
        with eng.begin() as conn:
            for c in items:
                db.upsert(conn, tmrg_categories, {"id": c["id"], "name": unescape(c.get("name") or ""),
                                                  "slug": c.get("slug"), "parent": c.get("parent"),
                                                  "count": c.get("count")}, ["id"], ["name", "slug", "parent", "count"])
                out[c["id"]] = unescape(c.get("name") or "")
        total_pages = int((f.headers or {}).get("x-wp-totalpages") or 1)
        if page >= total_pages or not items:
            break
        page += 1
    log(f"[tmrg] {len(out)} categories")
    return out


def _walk(eng, cl, kind: str, cats: dict[int, str], *, modified_after: str | None = None, max_pages: int = 200,
          log=print) -> dict:
    st = {"requests": 0, "items": 0}
    page = 1
    path = "posts" if kind == "post" else "pages"
    while page <= max_pages:
        params = {"per_page": PER_PAGE, "page": page, "_fields": FIELDS, "orderby": "modified", "order": "desc"}
        if modified_after:
            params["modified_after"] = modified_after
        try:
            f = cl.get(f"{API}/{path}", params=params, ok_statuses=(200, 400))
        except FetchError as exc:
            log(f"[tmrg] {path} page {page}: {exc}")
            st["error"] = str(exc)[:200]
            break
        st["requests"] += 1
        if f.status == 400:  # past the last page
            break
        items = json.loads(f.text)
        st["items"] += store_page(eng, items, kind, f.path, cats)
        total_pages = int((f.headers or {}).get("x-wp-totalpages") or 1)
        if page % 10 == 0:
            log(f"[tmrg] {path}: page {page}/{total_pages}")
        if page >= total_pages or not items:
            break
        page += 1
    return st


def newest_modified(eng, kind: str) -> str | None:
    with eng.connect() as conn:
        return conn.execute(select(tmrg_posts.c.modified).where(tmrg_posts.c.kind == kind)
                            .order_by(tmrg_posts.c.modified.desc()).limit(1)).scalar()


def crawl(eng, *, full: bool = False, run_id: str | None = None, log=print) -> dict:
    """full: the whole archive (backfill); else posts / pages modified after the newest stored copy (weekly)."""
    ensure_tables(eng)
    cl = client(eng, run_id)
    res: dict = {"status": "works"}
    try:
        cats = fetch_categories(eng, cl, log=log)
        for kind in ("page", "post"):
            after = None if full else newest_modified(eng, kind)
            res[kind] = _walk(eng, cl, kind, cats, modified_after=after, log=log)
    except (Blocked, RobotsDisallowed) as exc:
        res = {"status": "blocked", "error": str(exc)[:300]}
    except FetchError as exc:
        res = {"status": "unreachable", "error": str(exc)[:300]}
    finally:
        cl.close()
    with eng.connect() as conn:
        last = conn.execute(select(tmrg_posts.c.published).where(tmrg_posts.c.kind == "post")
                            .order_by(tmrg_posts.c.published.desc()).limit(1)).scalar()
        first = conn.execute(select(tmrg_posts.c.published).where(tmrg_posts.c.kind == "post")
                             .order_by(tmrg_posts.c.published).limit(1)).scalar()
        n = {k: conn.execute(select(tmrg_posts.c.id).where(tmrg_posts.c.kind == k)).all() for k in ("post", "page")}
    res.update({"posts_held": len(n["post"]), "pages_held": len(n["page"]), "first_post": first, "last_post": last,
                "checked_at": datetime.now(timezone.utc).isoformat()[:19]})
    return res
