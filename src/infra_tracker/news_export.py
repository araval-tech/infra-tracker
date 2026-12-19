"""News for the site: only the articles the owner approved (`tracker news approve`), into the citizen export.

    uv run tracker news export [--out app/public/data] [--preview-drafts]

Writes, under <out>/news/ (contract "news 2.4", app/scripts/prepare-news.mjs reads it):
  index.json        {note, generated_at, count, rows: [{id, slug, type, sector, states, date, published, headline,
                    dek, image, projects}], by_project: {project id: [slug, ...]}, by_builder: {builder slug:
                    [slug, ...]}} newest first
  s/<slug>.json     one article: the index row's fields plus lede, sections [{subhead, note, paragraphs, bullets, table}],
                    key_facts [{label, value}], sources [{name, url, tier, date}] (primary and official documents and
                    our own pages only; never a news site), sign_off {text, href}, pictures [{kind, src, caption, w, h}],
                    projects [{kind, id, href, name}], links [{text, href, kind, name}] (the first mention of
                    each builder, package, line or corridor with a page of ours, news_links.py)
  img/<id>-<kind>-<fingerprint>.svg  the article's pictures, drawn by news_pictures.py from our own data (the name
                    carries a fingerprint of the content); img/<id>-line_map-<fingerprint>.png (news 2.2) the
                    style-v2 map of a metro story's drawn lines, as the line pages show it; a rail or road story's
                    img/<id>-route_map-<fingerprint>.png (news 2.3), its road or railway traced where it runs, map
                    only, sized for a phone (news_maps.py; the older SVG map where the national context is not on
                    the machine), and img/<id>-share-<fingerprint>.png, the link preview's card (1200 x 630: the
                    same traced map beside the story's facts), named in the article as share {src, w, h}
  map/<id>-<fingerprint>.json  (news 2.4) the route_map's plan for the site's live map (news_maps.live_map): the
                    lines as GeoJSON, the places, end marks, legend, caption and the box to frame; named in the
                    route_map picture as live {src, bbox}. The site loads it only when the reader gets a live map;
                    the PNG stays for share cards, the low tier and pages without script
Nothing else: a draft, a rejected or a dropped article is never written. `--preview-drafts` (a local preview only,
never for the published bundle) writes the drafts whose last version passed its checks as if approved.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import date
from pathlib import Path

from . import db, news_ai, news_links, news_preview
from .news_detect import Ctx, LABEL, official_source
from .news_store import headline_slug, load

# 2.4: the route_map's live map (map/<id>-<fingerprint>.json, picture.live). 2.3: picture kind route_map (a PNG) and
# the article's share card. 2.2: picture kind line_map (a PNG). 2.1: links in the text (news_links.py), index.by_builder
NOTE = "news 2.4"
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
    (tmp / "map").mkdir()
    rows, by_project, by_builder = [], {}, {}
    for s in stories:
        a = news_ai.latest_article(engine, s["id"])
        if not a or a["status"] != "ok" or not a.get("article"):
            log(f"news export: {s['id']} has no checked article; left out")
            continue
        art = a["article"]
        slug = s.get("slug") or ((str(s.get("event_date") or "")[:10] + "-" + headline_slug(art["headline"])).strip("-"))
        pics = news_preview.pictures(ctx, engine, s, art, log=log)
        # a style-v2 map leads when there is one (news_preview.hero_of); else the writer's choice
        hero = news_preview.hero_of(pics, art)
        order = ([hero] if hero in pics else []) + [k for k in ("line_map", "route_map", "map", "estimated_map",
                                                                "chart", "timeline") if k in pics and k != hero]
        pictures = []
        for k in order:
            p = pics[k]
            # the file name carries a fingerprint of the picture: a redrawn map gets a new address, so the CDN (4 h
            # cache) never shows the old one beside the new article (10-Dec-2026)
            body = p["png"] if p.get("png") else p["svg"].encode("utf-8")
            tag = hashlib.sha256(body).hexdigest()[:10]
            if p.get("png"):
                name = f"{s['id']}-{k}-{tag}.png"
                (tmp / "img" / name).write_bytes(p["png"])
                w, h = p.get("w") or 1200, p.get("h") or 760
            else:
                name = f"{s['id']}-{k}-{tag}.svg"
                (tmp / "img" / name).write_text(p["svg"], encoding="utf-8")
                m = re.search(r'viewBox="0 0 (\d+(?:\.\d+)?) (\d+(?:\.\d+)?)"', p["svg"])
                w, h = (round(float(m.group(1))), round(float(m.group(2)))) if m else (1200, 640)
            pic = {"kind": k, "src": f"data/news/img/{name}", "caption": p["caption"], "w": w, "h": h}
            if p.get("live"):     # the same map, live on the site (news 2.4)
                body = json.dumps(p["live"], ensure_ascii=False, separators=(",", ":"))
                mname = f"{s['id']}-{hashlib.sha256(body.encode('utf-8')).hexdigest()[:10]}.json"
                (tmp / "map" / mname).write_text(body, encoding="utf-8")
                pic["live"] = {"src": f"data/news/map/{mname}", "bbox": p["live"]["bbox"]}
            pictures.append(pic)
        share = None
        if (pics.get("share") or {}).get("png"):     # the link preview's card: the traced map beside the facts
            sp = pics["share"]
            name = f"{s['id']}-share-{hashlib.sha256(sp['png']).hexdigest()[:10]}.png"
            (tmp / "img" / name).write_bytes(sp["png"])
            share = {"src": f"data/news/img/{name}", "w": sp.get("w") or 1200, "h": sp.get("h") or 630}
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
                "pictures": pictures, **({"share": share} if share else {}), "projects": projects, "links": links,
                "size": art.get("size"),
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
