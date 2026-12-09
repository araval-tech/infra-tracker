"""News: research, write and check a story with headless Claude Code (`claude -p`), never a paid model API.

    research  config/news/prompts/research.md, tools WebSearch + WebFetch only: the project's history, bidders, court
              cases, Parliament answers, related packages and next steps, each fact with its link, date and tier
    write     config/news/prompts/writer.md, no tools, JSON out: headline, dek, lede, sections, key facts, timeline,
              the picture to make, sources
    check     first by code (news_check.py: every number and date in the draft is in the facts), then
              config/news/prompts/checker.md (no tools, JSON out). A draft that fails goes back to the writer once with
              the problems; a second failure drops it (stored as `dropped`, logged, never shown)

Every call runs under the machine's Claude subscription login (title_review.subscription_login): the API-key and
cloud-provider variables are removed from its environment, so it cannot become a paid call, and it refuses to run
without a subscription login. No session is kept; customisations are off (--safe-mode); the working directory is an
empty temporary folder. At most `parallel` calls at a time (config/news.toml [write], the owner's limit: 2).

The prompts are read at run time, so they can be edited without code changes: `{{today}}` and `{{input}}` are filled
in; nothing else in them is touched.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from . import config, db
from . import news_check
from .title_review import claude_bin, clean_env, subscription_login

PROMPTS = config.REPO_ROOT / "config" / "news" / "prompts"
TIERS = ("official", "court", "filing", "news")

RESEARCH_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["facts", "conflicts", "open_questions"],
    "properties": {
        "facts": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["claim", "date", "source_url", "source_name", "tier", "quote"],
            "properties": {"claim": {"type": "string"}, "date": {"type": ["string", "null"]},
                           "source_url": {"type": "string"}, "source_name": {"type": "string"},
                           "tier": {"type": "string", "enum": list(TIERS)}, "quote": {"type": ["string", "null"]}}}},
        "conflicts": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["about", "versions"],
            "properties": {"about": {"type": "string"}, "versions": {"type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["claim", "source_url", "source_name"],
                "properties": {"claim": {"type": "string"}, "source_url": {"type": "string"},
                               "source_name": {"type": "string"}}}}}}},
        "open_questions": {"type": "array", "items": {"type": "string"}},
    },
}

ARTICLE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["headline", "dek", "lede", "sections", "key_facts", "timeline", "picture", "sources", "size"],
    "properties": {
        "headline": {"type": "string"}, "dek": {"type": "string"}, "lede": {"type": "string"},
        "sections": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["subhead", "paragraphs"],
            "properties": {"subhead": {"type": "string"}, "paragraphs": {"type": "array", "items": {"type": "string"}}}}},
        "key_facts": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["label", "value"],
            "properties": {"label": {"type": "string"}, "value": {"type": "string"}}}},
        "timeline": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["date", "event"],
            "properties": {"date": {"type": "string"}, "event": {"type": "string"}}}},
        "picture": {"type": "object", "additionalProperties": False, "required": ["kind", "title", "labels", "caption"],
                    "properties": {"kind": {"type": "string", "enum": ["map", "estimated_map", "chart", "timeline"]},
                                   "title": {"type": "string"}, "labels": {"type": "array", "items": {"type": "string"}},
                                   "caption": {"type": "string"}}},
        "sources": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["name", "url", "tier", "date"],
            "properties": {"name": {"type": "string"}, "url": {"type": "string"},
                           "tier": {"type": "string", "enum": list(TIERS)}, "date": {"type": ["string", "null"]}}}},
        "size": {"type": "string", "enum": ["big", "small"]},
    },
}

CHECK_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["ok", "problems"],
    "properties": {"ok": {"type": "boolean"}, "problems": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["text", "why"],
        "properties": {"text": {"type": "string"}, "why": {"type": "string"}}}}},
}


class AIError(RuntimeError):
    pass


def load_prompt(name: str) -> str:
    text = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    return re.sub(r"\A\s*<!--.*?-->\s*", "", text, flags=re.S)  # the file's own note is not part of the prompt


def prompt_hash(name: str) -> str:
    return hashlib.sha1(load_prompt(name).encode("utf-8")).hexdigest()[:16]


def fill(template: str, *, today: str, payload: dict) -> str:
    return template.replace("{{today}}", today).replace(
        "{{input}}", "```json\n" + json.dumps(payload, ensure_ascii=False, indent=1) + "\n```")


def _hash(obj) -> str:
    return hashlib.sha1(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------------------------------------ one call
def call(message: str, schema: dict, *, model: str, tools: str = "", timeout: float = 600,
         fallback: str | None = None, run=subprocess.run) -> tuple[dict, dict]:
    """One `claude -p` call: `message` on stdin, the structured answer in `schema`'s shape. -> (answer, meta)."""
    binary = claude_bin()
    if not binary:
        raise AIError("claude (Claude Code) is not installed")
    ok, why = subscription_login(binary, run=run)
    if not ok:
        raise AIError(why)
    cmd = [binary, "-p", "--safe-mode", "--no-session-persistence", "--output-format", "json", "--model", model,
           "--json-schema", json.dumps(schema), "--tools", tools]
    if tools:
        cmd += ["--allowedTools", tools]
    if fallback and fallback != model:
        cmd += ["--fallback-model", fallback]
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="news-") as cwd:  # no project files, no CLAUDE.md
        try:
            p = run(cmd, input=message, capture_output=True, text=True, timeout=timeout, cwd=cwd, env=clean_env())
        except subprocess.TimeoutExpired as exc:
            raise AIError(f"claude -p timed out after {timeout:.0f} s") from exc
        except OSError as exc:
            raise AIError(f"claude -p could not start ({type(exc).__name__})") from exc
    try:
        d = json.loads(p.stdout or "")
    except ValueError as exc:
        raise AIError(f"answer is not JSON (exit {p.returncode}): {(p.stderr or p.stdout or '')[:200]}") from exc
    if not isinstance(d, dict) or d.get("is_error") or d.get("subtype") not in (None, "success"):
        raise AIError(f"claude reported {d.get('subtype') if isinstance(d, dict) else 'an error'}: "
                      f"{str(d.get('result') if isinstance(d, dict) else '')[:200]}")
    so = d.get("structured_output")
    if not isinstance(so, dict):
        try:
            so = json.loads(d.get("result") or "")
        except ValueError as exc:
            raise AIError("no structured answer") from exc
    meta = {"seconds": round(time.time() - t0, 1), "model": model, "turns": d.get("num_turns")}
    return so, meta


# ------------------------------------------------------------------------------------------------ inputs
def research_input(story: dict, today: str) -> dict:
    """The event and our facts about the project (news_detect.Story as stored + news_detect.project_facts)."""
    facts = story["facts"]
    return {
        "event": {"type": story["type"], "date": story.get("event_date"), "summary": facts["lines"][:3]},
        "our_facts_lines": facts["lines"],
        "our_facts": facts.get("project_facts") or [],
        "sources": story.get("sources") or [],
        "already_read": facts.get("already_read") or [],
        "note": ("`already_read` lists pages we have already read, with the facts we took from them: do not fetch "
                 "those addresses again; cite them as given."),
    }


def writer_input(story: dict, research: dict | None, today: str) -> dict:
    facts = story["facts"]
    ours = [{"id": f"O{i}", **f} for i, f in enumerate(facts.get("project_facts") or [], 1)]
    lines = [{"id": f"L{i}", "claim": s, "tier": "official"} for i, s in enumerate(facts["lines"], 1)]
    found = [{"id": f"R{i}", **f} for i, f in enumerate((research or {}).get("facts") or [], 1)]
    return {
        "event": {"type": story["type"], "date": story.get("event_date"), "states": story.get("states")},
        "our_facts": lines + ours,
        "research_facts": found,
        "conflicts": (research or {}).get("conflicts") or [],
        "open_questions": (research or {}).get("open_questions") or [],
        "official_sources": story.get("sources") or [],
        "project_pages": [{"name": p["name"], "href": p.get("href")} for p in story.get("projects") or []],
        "pictures_we_can_make": picture_options(story),
    }


def picture_options(story: dict) -> list[str]:
    m = story.get("map") or {}
    out = []
    if m.get("lines"):
        out.append("map" if not m.get("approx") else "estimated_map")
    if m.get("estimated"):
        out.append("estimated_map")
    if (story["facts"].get("chart") or {}).get("bars"):
        out.append("chart")
    out.append("timeline")
    return out


# ------------------------------------------------------------------------------------------------ steps
def research(story: dict, *, today: str, cfg: dict) -> tuple[dict, dict]:
    msg = fill(load_prompt("research"), today=today, payload=research_input(story, today))
    rc = cfg.get("research") or {}
    return call(msg, RESEARCH_SCHEMA, model=rc.get("model", "sonnet"), tools="WebSearch,WebFetch",
                timeout=float(rc.get("minutes", 12)) * 60)


def write(story: dict, research_: dict | None, *, today: str, cfg: dict, problems: list | None = None) -> tuple[dict, dict]:
    payload = writer_input(story, research_, today)
    if problems:
        payload["previous_draft_problems"] = problems
        payload["note"] = "A checker found these problems in your previous draft. Fix every one; change nothing else."
    msg = fill(load_prompt("writer"), today=today, payload=payload)
    wc = cfg.get("write") or {}
    return call(msg, ARTICLE_SCHEMA, model=wc.get("model", "opus"), fallback=wc.get("fallback_model"), timeout=900)


def check(article: dict, story: dict, research_: dict | None, *, today: str, cfg: dict) -> tuple[dict, dict]:
    payload = {"article": article, "facts": writer_input(story, research_, today)}
    msg = fill(load_prompt("checker"), today=today, payload=payload)
    wc = cfg.get("write") or {}
    return call(msg, CHECK_SCHEMA, model=wc.get("check_model", "opus"), fallback=wc.get("fallback_model"), timeout=600)


# ------------------------------------------------------------------------------------------------ the store
def _row(conn, table, **where):
    from sqlalchemy import select
    q = select(table)
    for k, v in where.items():
        q = q.where(table.c[k] == v)
    r = conn.execute(q).mappings().first()
    return dict(r) if r else None


def stored_research(engine, story_id: str) -> dict | None:
    with engine.connect() as conn:
        r = _row(conn, db.news_research, story_id=story_id)
    return json.loads(r["result"]) if r and r["status"] == "ok" and r["result"] else None


def run_research(engine, story: dict, *, today: str, cfg: dict, force: bool = False, log=print) -> dict | None:
    sid = story["id"]
    ih = _hash(research_input(story, today))
    with engine.connect() as conn:
        r = _row(conn, db.news_research, story_id=sid)
    if r and r["status"] == "ok" and not force and r["input_hash"] == ih:
        return json.loads(r["result"])
    row = {"story_id": sid, "prompt_hash": prompt_hash("research"), "input_hash": ih, "researched_at": db.now_iso()}
    try:
        ans, meta = research(story, today=today, cfg=cfg)
        ans["facts"] = [f for f in ans.get("facts") or [] if f.get("source_url")]
        row.update(status="ok", result=json.dumps(ans, ensure_ascii=False), error=None, model=meta["model"],
                   seconds=meta["seconds"])
        log(f"research {sid}: {len(ans['facts'])} facts, {len(ans.get('conflicts') or [])} conflicts "
            f"({meta['seconds']:.0f} s)")
    except AIError as exc:
        row.update(status="failed", result=None, error=str(exc)[:500], model=None, seconds=None)
        log(f"research {sid}: FAILED {exc}")
        ans = None
    with engine.begin() as conn:
        db.upsert(conn, db.news_research, row, ["story_id"], [k for k in row if k != "story_id"])
    return ans


def run_write(engine, story: dict, research_: dict | None, *, today: str, cfg: dict, log=print) -> dict | None:
    """Write, check by code and by the checker; one rewrite with the problems; store every attempt."""
    sid = story["id"]
    problems: list | None = None
    for attempt in (1, 2):
        try:
            art, meta = write(story, research_, today=today, cfg=cfg, problems=problems)
        except AIError as exc:
            log(f"write {sid} attempt {attempt}: FAILED {exc}")
            return None
        corpus = news_check.corpus(writer_input(story, research_, today))
        mech = news_check.check_article(art, corpus)
        if mech:
            verdict = {"ok": False, "problems": [{"text": p["text"], "why": p["why"]} for p in mech]}
            log(f"write {sid} attempt {attempt}: code check found {len(mech)} problem(s)")
        else:
            try:
                verdict, _ = check(art, story, research_, today=today, cfg=cfg)
            except AIError as exc:
                log(f"check {sid} attempt {attempt}: FAILED {exc}")
                verdict = {"ok": False, "problems": [{"text": "", "why": f"checker did not answer: {exc}"}]}
        status = "ok" if verdict.get("ok") and not verdict.get("problems") else (
            "rejected" if attempt == 1 else "dropped")
        with engine.begin() as conn:
            db.upsert(conn, db.news_articles, {
                "id": f"{sid}:en:{attempt}", "story_id": sid, "lang": "en", "attempt": attempt,
                "article": json.dumps(art, ensure_ascii=False), "mech_check": json.dumps(mech, ensure_ascii=False),
                "check": json.dumps(verdict, ensure_ascii=False), "status": status, "model": meta["model"],
                "prompt_hash": prompt_hash("writer"), "written_at": db.now_iso()}, ["id"],
                ["article", "mech_check", "check", "status", "model", "prompt_hash", "written_at"])
        log(f"write {sid} attempt {attempt}: {status}" + ("" if status == "ok" else
                                                          f" ({len(verdict.get('problems') or [])} problem(s))"))
        if status == "ok":
            return art
        problems = (verdict.get("problems") or [])[:20]
    return None


def latest_article(engine, story_id: str, lang: str = "en") -> dict | None:
    from sqlalchemy import select
    t = db.news_articles
    with engine.connect() as conn:
        r = conn.execute(select(t).where(t.c.story_id == story_id, t.c.lang == lang)
                         .order_by(t.c.attempt.desc())).mappings().first()
    if not r:
        return None
    d = dict(r)
    d["article"] = json.loads(d["article"]) if d["article"] else None
    d["check"] = json.loads(d["check"]) if d["check"] else None
    d["mech_check"] = json.loads(d["mech_check"]) if d["mech_check"] else []
    return d


def pipeline(engine, stories: list[dict], *, today: date, cfg: dict, force_research: bool = False, log=print) -> dict:
    """Research then write each story, `parallel` stories at a time (each story's calls run one after another)."""
    n = int((cfg.get("write") or {}).get("parallel", 2))
    t = today.isoformat()
    stats = {"stories": len(stories), "researched": 0, "ok": 0, "dropped": 0, "failed": 0}

    def one(s: dict):
        r = run_research(engine, s, today=t, cfg=cfg, force=force_research, log=log)
        if r is not None:
            stats["researched"] += 1
        art = run_write(engine, s, r, today=t, cfg=cfg, log=log)
        if art is not None:
            stats["ok"] += 1
        else:
            last = latest_article(engine, s["id"])
            stats["dropped" if last and last["status"] == "dropped" else "failed"] += 1

    with ThreadPoolExecutor(max_workers=max(1, min(n, 2))) as ex:
        list(ex.map(one, stories))
    return stats
