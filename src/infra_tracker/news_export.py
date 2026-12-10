"""News for the site: only the articles the owner approved (`tracker news approve`), into the citizen export.

    uv run tracker news export [--out app/public/data] [--preview-drafts]

Writes, under <out>/news/ (contract "news 2.1", app/scripts/prepare-news.mjs reads it):
  index.json        {note, generated_at, count, rows: [{id, slug, type, sector, states, date, published, headline,
                    dek, image, projects}], by_project: {project id: [slug, ...]}, by_builder: {builder slug:
                    [slug, ...]}} newest first
  s/<slug>.json     one article: the index row's fields plus lede, sections [{subhead, note, paragraphs, bullets, table}],
                    key_facts [{label, value}], sources [{name, url, tier, date}] (primary and official documents and
                    our own pages only; never a news site), sign_off {text, href}, pictures [{kind, src, caption, w, h}],
                    projects [{kind, id, href, name}], links [{text, href, kind, name}] (the first mention of
                    each builder, package, line or corridor with a page of ours, news_links.py)
  img/<id>-<kind>.svg  the article's pictures, drawn by news_pictures.py from our own data
Nothing else: a draft, a rejected or a dropped article is never written. `--preview-drafts` (a local preview only,
never for the published bundle) writes the drafts whose last version passed its checks as if approved.
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import date
from pathlib import Path

from . import db, news_ai, news_links, news_preview
from .news_detect import Ctx, LABEL, official_source
from .news_store import headline_slug, load

NOTE = "news 2.1"  # 2.1: links in the text (news_links.py) and index.by_builder
PRIMARY = ("official", "court", "filing", "tracker")


def _sources(article: dict) -> list[dict]:
    out = []
    for s in article.get("sources") or []:
        u = s.get("url") or ""
        if s.get("tier") not in PRIMARY:
            continue
        if not (official_source(u, "award") or "kaamchaluhai.in" in u or s.get("tier") in ("court", "filing")):
            continue
        out.append({k: s.get(k) for k in ("name", "url", "tier", "date")})
    return out


def build(engine, ctx: Ctx, out_dir: Path, *, preview_drafts: bool = False, log=print) -> dict:
    stories = load(engine, status="approved")
    if preview_drafts:
        stories += [s for s in load(engine, status="draft")
                    if (news_ai.latest_article(engine, s["id"]) or {}).get("status") == "ok"]
    news = Path(out_dir) / "news"
    tmp = Path(out_dir) / ".news-tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    (tmp / "s").mkdir(parents=True)
    (tmp / "img").mkdir()
    rows, by_project, by_builder = [], {}, {}
    for s in stories:
        a = news_ai.latest_article(engine, s["id"])
        if not a or a["status"] != "ok" or not a.get("article"):
            log(f"news export: {s['id']} has no checked article; left out")
            continue
        art = a["article"]
        slug = s.get("slug") or ((str(s.get("event_date") or "")[:10] + "-" + headline_slug(art["headline"])).strip("-"))
        pics = news_preview.pictures(ctx, engine, s, art, log=log)
        hero = (art.get("picture") or {}).get("kind")
        order = ([hero] if hero in pics else []) + [k for k in ("map", "estimated_map", "chart", "timeline")
                                                     if k in pics and k != hero]
        pictures = []
        for k in order:
            name = f"{s['id']}-{k}.svg"
            (tmp / "img" / name).write_text(pics[k]["svg"], encoding="utf-8")
            m = re.search(r'viewBox="0 0 (\d+(?:\.\d+)?) (\d+(?:\.\d+)?)"', pics[k]["svg"])
            pictures.append({"kind": k, "src": f"data/news/img/{name}", "caption": pics[k]["caption"],
                             "w": round(float(m.group(1))) if m else 1200, "h": round(float(m.group(2))) if m else 640})
        published = str(s.get("status_at") or "")[:10] if s["status"] == "approved" else date.today().isoformat()
        projects = [p for p in s.get("projects") or [] if p.get("href")]
        links = news_links.find(s, art, files=ctx.files)
        row = {"id": s["id"], "slug": slug, "type": s["type"], "type_label": LABEL.get(s["type"], s["type"]),
               "sector": s["sector"], "states": s.get("states") or [], "date": s.get("event_date"),
               "published": published, "headline": art["headline"], "dek": art["dek"],
               "image": pictures[0]["src"] if pictures else None,
               "projects": [{"kind": p["kind"], "id": p["id"]} for p in projects]}
        full = {**row, "note": NOTE, "lede": art["lede"], "sections": art.get("sections") or [],
                "key_facts": art.get("key_facts") or [], "sources": _sources(art), "sign_off": art.get("sign_off"),
                "pictures": pictures, "projects": projects, "links": links, "size": art.get("size"),
                "draft_preview": s["status"] != "approved"}
        (tmp / "s" / f"{slug}.json").write_text(json.dumps(full, ensure_ascii=False), encoding="utf-8")
        rows.append(row)
        for p in projects:
            by_project.setdefault(p["id"], []).append(slug)
        for ln in links:
            if ln["kind"] == "builder":
                by_builder.setdefault(ln["href"].strip("/").split("/")[-1], []).append(slug)
    rows.sort(key=lambda r: (r["published"], str(r["date"] or "")), reverse=True)
    index = {"note": NOTE, "generated_at": db.now_iso(), "count": len(rows), "rows": rows, "by_project": by_project,
             "by_builder": by_builder, "preview_drafts": preview_drafts}
    (tmp / "index.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    shutil.rmtree(news, ignore_errors=True)
    tmp.rename(news)
    log(f"news export: {len(rows)} article(s){' (drafts shown as a local preview)' if preview_drafts else ''}")
    return {"articles": len(rows)}
