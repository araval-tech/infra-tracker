"""News stories in the database: drafts from detection, the owner's approvals, the material already read.

A detected story is stored once (its `key`; a later detection of the same event changes nothing). A new draft about
the same subject as an older draft that is still a draft supersedes it (a tender extended a fifth time replaces the
fourth-time draft). Nothing is published unless its status is `approved`, which only `tracker news approve` sets.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from sqlalchemy import select, update

from . import config, db
from .news_detect import DETECTOR_VERSION, Ctx, Story, project_facts, slug

MATERIAL_DIR = config.DATA_DIR / "news" / "material"  # <story id>/*.json: pages already read {url, title, date, tier, text}


def _json(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def material(story_id: str, root: Path | None = None) -> list[dict]:
    d = (root or MATERIAL_DIR) / story_id
    out = []
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if m.get("url") and m.get("text"):
            out.append({k: m.get(k) for k in ("url", "title", "date", "tier", "publisher", "text")})
    return out


def save(engine, ctx: Ctx, stories: list[Story], *, log=print) -> dict:
    """Insert new drafts (with our facts about the projects); supersede older drafts of the same subject."""
    t = db.news_stories
    new = old = sup = 0
    now = db.now_iso()
    with engine.begin() as conn:
        have = {r[0]: r[1] for r in conn.execute(select(t.c.key, t.c.status))}
        for s in stories:
            if s.key in have:
                old += 1
                continue
            facts = s.facts()
            facts["project_facts"] = project_facts(ctx, s)
            conn.execute(t.insert().values(
                id=s.id, key=s.key, subject=s.subject, type=s.type, sector=s.sector, states=_json(s.states),
                event_date=s.event_date, facts=_json(facts), panel=_json(s.panel), sources=_json(s.sources),
                projects=_json(s.projects), tender=_json(s.tender) if s.tender else None,
                map=_json(s.map) if s.map else None, status="draft", status_at=now, detector_version=DETECTOR_VERSION,
                detected_at=now, updated_at=now))
            for i, m in enumerate(getattr(s, "material", None) or [], 1):  # a release's own text, for the research
                d = MATERIAL_DIR / s.id
                d.mkdir(parents=True, exist_ok=True)
                (d / f"release-{i:02d}.json").write_text(_json(m), encoding="utf-8")
            res = conn.execute(update(t).where(t.c.subject == s.subject, t.c.status == "draft", t.c.id != s.id)
                               .values(status="superseded", status_at=now, status_note=f"superseded by {s.id}"))
            sup += res.rowcount or 0
            new += 1
    log(f"news: {new} new drafts, {old} already stored, {sup} superseded")
    return {"new": new, "known": old, "superseded": sup}


def load(engine, ids: list[str] | None = None, status: str | None = None) -> list[dict]:
    t = db.news_stories
    q = select(t)
    if ids:
        q = q.where(t.c.id.in_(ids))
    if status:
        q = q.where(t.c.status == status)
    with engine.connect() as conn:
        rows = [dict(r) for r in conn.execute(q.order_by(t.c.event_date.desc())).mappings()]
    for r in rows:
        for k in ("states", "facts", "panel", "sources", "projects", "tender", "map"):
            r[k] = json.loads(r[k]) if r.get(k) else None
        r["facts"]["already_read"] = material(r["id"])
    return rows


def set_status(engine, story_id: str, status: str, note: str | None = None, slug_from: str | None = None) -> bool:
    t = db.news_stories
    vals = {"status": status, "status_at": db.now_iso(), "status_note": note, "updated_at": db.now_iso()}
    with engine.begin() as conn:
        row = conn.execute(select(t.c.slug, t.c.event_date).where(t.c.id == story_id)).first()
        if not row:
            return False
        if status == "approved" and not row[0] and slug_from:
            vals["slug"] = (str(row[1] or "")[:10] + "-" + slug(slug_from))[:110].strip("-")
        conn.execute(update(t).where(t.c.id == story_id).values(**vals))
    return True


def headline_slug(s: str) -> str:
    return re.sub(r"-+", "-", slug(s))[:90].strip("-")


def restore(engine, d: dict) -> str:
    """Put one reviewed story back from a preview's <id>.json ({story, article, research}): the story as it was (its
    status draft, so approval stays a separate step), the reviewed draft and the research, unchanged. A story already
    in the database is left alone."""
    s, a, research = dict(d["story"]), dict(d.get("article") or {}), d.get("research")
    t = db.news_stories
    with engine.begin() as conn:
        if conn.execute(select(t.c.id).where((t.c.id == s["id"]) | (t.c.key == s["key"]))).first():
            return f"{s['id']}: already in the database, left as it is"
        facts = {k: v for k, v in (s.get("facts") or {}).items() if k != "already_read"}
        now = db.now_iso()
        conn.execute(t.insert().values(
            id=s["id"], key=s["key"], subject=s.get("subject"), type=s["type"], sector=s["sector"],
            states=_json(s.get("states") or []), event_date=s.get("event_date"), facts=_json(facts),
            panel=_json(s.get("panel") or []), sources=_json(s.get("sources") or []),
            projects=_json(s.get("projects") or []), tender=_json(s["tender"]) if s.get("tender") else None,
            map=_json(s["map"]) if s.get("map") else None, status="draft", status_at=now,
            status_note=f"restored from a review folder; was {s.get('status')}", detector_version=s["detector_version"],
            detected_at=s["detected_at"], updated_at=now))
        if a.get("article"):
            conn.execute(db.news_articles.insert().values(
                id=a["id"], story_id=s["id"], lang=a.get("lang") or "en", attempt=a["attempt"],
                article=_json(a["article"]), mech_check=_json(a.get("mech_check") or []),
                check=_json(a.get("check") or {}), status=a["status"], model=a.get("model"),
                prompt_hash=a["prompt_hash"], written_at=a["written_at"]))
        if research:
            conn.execute(db.news_research.insert().values(
                story_id=s["id"], status="ok", result=_json(research), error=None, model=None,
                prompt_hash="restored", input_hash="restored", seconds=None, researched_at=now))
    return f"{s['id']}: restored (draft attempt {a.get('attempt')}, {a.get('status')}); approve with tracker news approve"
