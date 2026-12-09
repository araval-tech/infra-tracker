"""Company and agency newsrooms: their own releases about Indian highway, metro and rail projects.

    uv run tracker news newsrooms [--only terratec] [--bodies]

A newsroom is a primary source for what its owner did (a TBM passing factory acceptance, launched, breaking through; a
girder launched; a first trainset; a press release of a metro corporation), unlike a news outlet: a story may name
and link it, as it does a company's stock-exchange filing. The list is config/news.toml [[newsroom]] (key, name,
kind, site, feed or list_url, enabled, status, note, photos). Only enabled entries are read: their RSS / Atom feed
(or, for a list page, its links), through the project's polite client (UA infra-tracker/0.1, robots.txt respected,
`min_interval` seconds between requests to one host, never below 3), no login, no captcha. Only posts about India are
kept (`INDIA`), as title, date and address (no text, no photo) in `news_press` (corp = the newsroom's key), so a post
is read once and first seen once. The post's own page is read only when a story is made from it, for the station or
section names that match it to our project pages (news_detect.d_newsroom_milestones).

Photos: a release's photos are its owner's copyright. One is used only when the company's site says its press photos
may be used by the media, with its credit line (`photos` in the entry, checked and recorded per company); otherwise
the story gets our own picture.
"""
from __future__ import annotations

import hashlib
import html
import re
import tomllib
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

from .. import config, db

CONFIG = config.REPO_ROOT / "config" / "news.toml"
MIN_INTERVAL = 3.0
INDIA = re.compile(r"(?i)\bindian?\b|\bdelhi|mumbai|bengaluru|bangalore|chennai|kolkata|hyderabad|ahmedabad|gandhinagar|"
                   r"\bsurat\b|\bpune\b|nagpur|lucknow|kanpur|\bagra\b|bhopal|indore|\bpatna|kochi|jaipur|noida|"
                   r"gurugram|meerut|bhubaneswar|namo bharat|\brrts\b|\bnhai\b|\brvnl\b|\bdmrc\b|\bbmrcl\b|\bmmrcl\b|"
                   r"\bcmrl\b|\bgmrc\b|\bnhsrcl\b|bullet train|\bmahsr\b|vande bharat|indian railways|dedicated freight")
MILESTONE = (
    ("tbm_breakthrough", re.compile(r"(?i)break(?:s|ing)?\s*-?\s*through")),
    ("fat_passed", re.compile(r"(?i)factory acceptance|\bfat\b")),
    ("tbm_launch", re.compile(r"(?i)\blaunch(?:ed|es)?\b.*\b(?:tbm|tunnel boring)|\b(?:tbm|tunnel boring)\b.*\blaunch")),
    ("tbm_ready", re.compile(r"(?i)\b(?:tbm|tunnel boring)s?\b.*\b(?:ready|delivered|dispatched|shipped|arrive)")),
    ("tunnel_complete", re.compile(r"(?i)\bcompletes?\b.*\btunnel|tunnel(?:ling)?\b.*\bcomplet")),
    ("girder", re.compile(r"(?i)\bgirders?\b|\bspan\b.*\blaunch")),
    ("trainset", re.compile(r"(?i)train\s*sets?|rolling stock|\bcoaches\b|first train|rake")),
    ("trial_run", re.compile(r"(?i)trial run|test run")),
)


def load(path: Path | None = None) -> list[dict]:
    try:
        data = tomllib.loads((path or CONFIG).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [dict(x) for x in data.get("newsroom") or []]


def milestone_kind(title: str) -> str | None:
    for k, rx in MILESTONE:
        if rx.search(title or ""):
            return k
    return None


def _date(s: str | None) -> str | None:
    if not s:
        return None
    s = s.strip()
    try:
        return parsedate_to_datetime(s).date().isoformat()
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
        return m.group(1) if m else None


def _text(s: str) -> str:
    s = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", s or "", flags=re.S)
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))).strip()


def parse_feed(xml: str) -> list[dict]:
    """[{title, url, published}] from RSS 2.0 or Atom."""
    out = []
    for it in re.findall(r"(?is)<item\b.*?</item>", xml):
        t = re.search(r"(?is)<title>(.*?)</title>", it)
        link = re.search(r"(?is)<link>(.*?)</link>", it)
        d = re.search(r"(?is)<pubDate>(.*?)</pubDate>", it) or re.search(r"(?is)<dc:date>(.*?)</dc:date>", it)
        if t and link:
            out.append({"title": _text(t.group(1)), "url": _text(link.group(1)), "published": _date(_text(d.group(1)) if d else None)})
    for it in re.findall(r"(?is)<entry\b.*?</entry>", xml):
        t = re.search(r"(?is)<title[^>]*>(.*?)</title>", it)
        link = re.search(r'(?is)<link[^>]*href="([^"]+)"', it)
        d = re.search(r"(?is)<(?:published|updated)>(.*?)</(?:published|updated)>", it)
        if t and link:
            out.append({"title": _text(t.group(1)), "url": link.group(1), "published": _date(_text(d.group(1)) if d else None)})
    return [x for x in out if x["title"] and x["url"].startswith("http")]


def _id(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]


def crawl(engine=None, *, only: list[str] | None = None, client=None, log=print) -> dict:
    """Read every enabled newsroom's feed; store its posts about India. Never raises for one site's failure."""
    from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
    engine = engine or db.get_engine()
    rooms = [r for r in load() if r.get("enabled") and (not only or r["key"] in only)]
    stats: dict[str, dict] = {}
    if not rooms:
        return stats
    own = client is None
    c = client or PoliteClient("newsrooms", engine=engine)
    try:
        for r in rooms:
            st = stats.setdefault(r["key"], {"items": 0, "india": 0, "new": 0})
            host = re.match(r"https?://([^/]+)", r["feed"] or r.get("list_url") or r["site"]).group(1)
            config.HOST_MIN_INTERVAL.setdefault(host, max(MIN_INTERVAL, float(r.get("min_interval") or MIN_INTERVAL)))
            try:
                f = c.get(r["feed"])
                items = parse_feed(f.text)
            except (RobotsDisallowed, Blocked, FetchError) as exc:
                st["error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
                log(f"newsrooms: {r['key']}: {st['error']}")
                continue
            st["items"] = len(items)
            now = db.now_iso()
            with engine.begin() as conn:
                for it in items:
                    if not INDIA.search(it["title"]):
                        continue
                    st["india"] += 1
                    row = {"id": _id(it["url"]), "corp": r["key"], "title": it["title"][:500],
                           "published": it["published"], "url": it["url"], "list_url": r["feed"], "lang": "en",
                           "first_seen_at": now, "last_seen_at": now}
                    if db.insert_if_absent(conn, db.news_press, row, "id"):
                        st["new"] += 1
                    else:
                        conn.execute(db.news_press.update().where(db.news_press.c.id == row["id"])
                                     .values(last_seen_at=now, title=row["title"], published=row["published"]))
            log(f"newsrooms: {r['key']}: {st['items']} posts, {st['india']} about India, {st['new']} new")
    finally:
        if own:
            c.close()
    return stats


def post_text(url: str, client=None) -> str:
    """The text of one post (to match it to our project pages); not stored."""
    from ..http import PoliteClient
    own = client is None
    c = client or PoliteClient("newsrooms")
    try:
        body = c.get(url).text
    finally:
        if own:
            c.close()
    m = re.search(r"(?is)<article\b.*?</article>", body) or re.search(r"(?is)<main\b.*?</main>", body)
    return _text(m.group(0) if m else body)[:20000]
