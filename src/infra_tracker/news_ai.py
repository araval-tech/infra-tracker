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
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config, db, news_corridors
from . import news_check
from .title_review import claude_bin, clean_env, subscription_login

PROMPTS = config.REPO_ROOT / "config" / "news" / "prompts"
TIERS = ("official", "court", "filing", "news")
RESEARCH_TIERS = ("official", "court", "filing", "tracker", "news")
PRIMARY = ("official", "court", "filing", "tracker")
MEDIA = "media reports"  # the only way an unconfirmed, news-only fact may be named in an article

RESEARCH_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["facts", "conflicts", "open_questions"],
    "properties": {
        "facts": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["claim", "date", "source_url", "source_name", "tier", "quote", "lead_url", "unconfirmed"],
            "properties": {"claim": {"type": "string"}, "date": {"type": ["string", "null"]},
                           "source_url": {"type": "string"}, "source_name": {"type": "string"},
                           "tier": {"type": "string", "enum": list(RESEARCH_TIERS)},
                           "quote": {"type": ["string", "null"]}, "lead_url": {"type": ["string", "null"]},
                           "unconfirmed": {"type": "boolean"}}}},
        "conflicts": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["about", "versions"],
            "properties": {"about": {"type": "string"}, "versions": {"type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["claim", "source_url", "source_name"],
                "properties": {"claim": {"type": "string"}, "source_url": {"type": "string"},
                               "source_name": {"type": "string"}}}}}}},
        "open_questions": {"type": "array", "items": {"type": "string"}},
        # officially announced events or deadlines the project is meant to serve (the Commonwealth Games, a Kumbh, a
        # statutory deadline), each with its official source; the writer sets its rough timeline against them
        "events": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["name", "dates", "link", "project_target", "source_url", "source_name", "tier"],
            "properties": {"name": {"type": "string"}, "dates": {"type": ["string", "null"]},
                           "link": {"type": ["string", "null"]}, "project_target": {"type": ["string", "null"]},
                           "source_url": {"type": "string"}, "source_name": {"type": "string"},
                           "tier": {"type": "string", "enum": ["official", "court"]}}}},
    },
}

ARTICLE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["headline", "dek", "lede", "sections", "key_facts", "timeline", "picture", "sources", "sign_off",
                 "size"],
    "properties": {
        "headline": {"type": "string"}, "dek": {"type": "string"}, "lede": {"type": "string"},
        "sections": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["subhead", "note", "paragraphs", "bullets", "table"],
            "properties": {"subhead": {"type": "string"},
                           # one line under the subhead of a block built on media_reports facts (court steps read
                           # only in reports, a bidding history): says once where its facts come from, and covers
                           # every fact of the block, so they need no further hedge (writer.md, checker.md)
                           "note": {"type": ["string", "null"]},
                           "paragraphs": {"type": "array", "items": {"type": "string"}},
                           "bullets": {"type": "array", "items": {"type": "string"}},
                           "table": {"type": ["object", "null"], "additionalProperties": False,
                                     "required": ["columns", "rows"],
                                     "properties": {"columns": {"type": "array", "items": {"type": "string"}},
                                                    "rows": {"type": "array", "items": {
                                                        "type": "array", "items": {"type": "string"}}}}}}}},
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
                           "tier": {"type": "string", "enum": list(PRIMARY)}, "date": {"type": ["string", "null"]}}}},
        "sign_off": {"type": "object", "additionalProperties": False, "required": ["text", "href"],
                     "properties": {"text": {"type": "string"}, "href": {"type": ["string", "null"]}}},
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


class OverBudget(AIError):
    """The day's `claude -p` calls (config/news.toml [budget] calls_per_day) are used up."""


# ------------------------------------------------------------------------------------------------ plan budget
_SPEND = threading.Lock()


def local_day() -> str:
    """The day a call counts against: India's date (the daily run's)."""
    return datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()


def calls_today(engine, *, story_id: str | None = None, kind: str | None = None) -> int:
    from sqlalchemy import func, select
    t = db.news_calls
    q = select(func.count()).select_from(t).where(t.c.day == local_day())
    if story_id:
        q = q.where(t.c.story_id == story_id)
    if kind:
        q = q.where(t.c.kind == kind)
    with engine.connect() as conn:
        return int(conn.execute(q).scalar() or 0)


def calls_left(engine, cfg: dict) -> int:
    return int((cfg.get("budget") or {}).get("calls_per_day", 16)) - calls_today(engine)


def spend(engine, cfg: dict, kind: str, story_id: str) -> None:
    """Count one `claude -p` call against the day's budget, before it is made; OverBudget when none is left."""
    with _SPEND:
        if calls_left(engine, cfg) <= 0:
            raise OverBudget(f"the day's {int((cfg.get('budget') or {}).get('calls_per_day', 16))} claude -p calls "
                             "are used up (config/news.toml [budget] calls_per_day)")
        with engine.begin() as conn:
            conn.execute(db.news_calls.insert().values(day=local_day(), kind=kind, story_id=story_id,
                                                       at=db.now_iso()))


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
        "our_analysis": facts.get("our_analysis") or [],
        "our_facts": facts.get("project_facts") or [],
        "sources": story.get("sources") or [],
        "already_read": facts.get("already_read") or [],
        **({"focus": facts["research_focus"]} if facts.get("research_focus") else {}),
        **({"events_to_check": facts["events_hint"]} if facts.get("events_hint") else {}),
        "note": ("`already_read` lists pages we have already read, with the facts we took from them: do not fetch "
                 "those addresses again; cite them as given."),
    }


def _is_news(f: dict) -> bool:
    return f.get("tier") == "news" or bool(f.get("unconfirmed"))


def writer_input(story: dict, research: dict | None, today: str) -> dict:
    """What the writer (and the checker) read. A fact found only in news reports reaches them without its outlet's name
    or link, as `media_reports`; news sites are never named or linked in an article (owner, 09-Dec-2026)."""
    facts = story["facts"]
    lines = [{"id": f"L{i}", "claim": s, "tier": "official"} for i, s in enumerate(facts["lines"], 1)]
    analysis = [{"id": f"A{i}", "claim": s, "tier": "tracker", "source_name": "Kaam Chalu Hai's records"}
                for i, s in enumerate(facts.get("our_analysis") or [], 1)]
    ours, media = [], []
    for f in facts.get("project_facts") or []:
        if _is_news(f):
            media.append({"claim": f["claim"], "date": f.get("date")})
        else:
            ours.append(f)
    found = []
    for f in (research or {}).get("facts") or []:
        if _is_news(f):
            media.append({"claim": f["claim"], "date": f.get("date")})
        else:
            found.append({k: f.get(k) for k in ("claim", "date", "source_url", "source_name", "tier", "quote")})
    conflicts = []
    for c in (research or {}).get("conflicts") or []:
        vs = []
        for v in c.get("versions") or []:
            from .news_detect import official_source
            primary = official_source(v.get("source_url"), "award") or _known_primary(v.get("source_url"), research)
            vs.append({"claim": v.get("claim"), "source_name": v.get("source_name") if primary else MEDIA,
                       "source_url": v.get("source_url") if primary else None})
        conflicts.append({"about": c.get("about"), "versions": vs})
    # a drawn corridor's stations, from the tender documents it cites (news_corridors.py)
    cor = news_corridors.for_story(story)
    drawn, drawn_docs = news_corridors.facts(cor) if cor else ([], [])
    return {
        "event": {"type": story["type"], "date": story.get("event_date"), "states": story.get("states")},
        "our_facts": lines + [{"id": f"O{i}", **f} for i, f in enumerate(ours, 1)]
                     + [{"id": f"G{i}", **f} for i, f in enumerate(drawn, 1)],
        "our_analysis": analysis,
        "research_facts": [{"id": f"R{i}", **f} for i, f in enumerate(found, 1)],
        "media_reports": [{"id": f"M{i}", **f} for i, f in enumerate(media, 1)],
        "conflicts": conflicts,
        "open_questions": (research or {}).get("open_questions") or [],
        # officially announced events or deadlines the project is meant to serve, each with its official source
        "events": [e for e in (research or {}).get("events") or [] if e.get("tier") in ("official", "court")
                   and e.get("source_url")],
        "official_sources": (story.get("sources") or []) + drawn_docs,
        "project_pages": [{"name": p["name"], "href": p.get("href")} for p in story.get("projects") or []],
        "pictures_we_can_make": picture_options(story),
        **({"owners_brief": facts["brief"]} if facts.get("brief") else {}),
    }


def _known_primary(url: str | None, research: dict | None) -> bool:
    """A conflict version's link that the research itself cites as a primary document."""
    if not url:
        return False
    return any(f.get("source_url") == url and not _is_news(f) for f in (research or {}).get("facts") or [])


def news_outlets(story: dict, research: dict | None) -> list[str]:
    """Names and hosts of the news sites the research read (the checker flags any of them in an article)."""
    from .news_detect import host, official_source
    out = set()
    for f in list((research or {}).get("facts") or []) + list(story["facts"].get("project_facts") or []):
        # a news site only: a fact the research left unconfirmed may still cite an official page
        if f.get("tier") == "news" and not official_source(f.get("source_url"), "award"):
            for x in (f.get("source_name"), host(f.get("source_url"))):
                if x and len(x) > 3:
                    out.add(x)
        if f.get("lead_url") and not official_source(f["lead_url"], "award"):
            out.add(host(f["lead_url"]))
    for m in story["facts"].get("already_read") or []:
        if m.get("tier") == "news":
            out |= {x for x in (m.get("publisher"), host(m.get("url"))) if x}
    return sorted(out)


def news_excerpts(story: dict, research: dict | None) -> list[str]:
    out = [f"{f.get('claim')} «{f.get('quote') or ''}»" for f in (research or {}).get("facts") or [] if _is_news(f)]
    for m in story["facts"].get("already_read") or []:
        if m.get("tier") == "news":
            out.append((m.get("text") or "")[:2500])
    return out


def picture_options(story: dict) -> list[str]:
    m = story.get("map") or {}
    out = []
    if m.get("lines"):
        out.append("map" if not m.get("approx") else "estimated_map")
    if m.get("estimated") or news_corridors.for_story(story):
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


def write(story: dict, research_: dict | None, *, today: str, cfg: dict, problems: list | None = None,
          previous: dict | None = None) -> tuple[dict, dict]:
    payload = writer_input(story, research_, today)
    # what the draft is checked against (the checker prompt's own list, and the code check), so the writer knows
    payload["how_the_draft_is_checked"] = {
        "checker": [ln[2:].strip() for ln in load_prompt("checker").splitlines() if ln.startswith("- ")],
        "code": ("Every number written with digits must be a number the facts give (rounding is fine; no sums, "
                 "differences or worked-out durations), and every date must be a date the facts give. An estimate "
                 "of when something could happen (\"could open around 2030\") must say it is a rough estimate and "
                 "show, in its section, the precedent duration it rests on (\"46 months\")."),
    }
    if problems:
        payload["previous_draft_problems"] = problems
        if previous:
            payload["previous_draft"] = previous
        payload["note"] = ("A checker found these problems in your previous draft (`previous_draft`). Return that draft "
                           "with each problem fixed by changing only the sentences, key facts or timeline entries it "
                           "names; keep everything else word for word, and add nothing new.")
    msg = fill(load_prompt("writer"), today=today, payload=payload)
    wc = cfg.get("write") or {}
    return call(msg, ARTICLE_SCHEMA, model=wc.get("model", "opus"), fallback=wc.get("fallback_model"),
                timeout=float(wc.get("write_minutes", 25)) * 60)


def edit(article: dict, story: dict, research_: dict | None, *, today: str, cfg: dict) -> tuple[dict, dict]:
    """The desk editor's pass (config/news/prompts/editor.md): flow, about 25% shorter, every fact kept."""
    payload = {"draft": article, "facts": writer_input(story, research_, today)}
    msg = fill(load_prompt("editor"), today=today, payload=payload)
    wc = cfg.get("write") or {}
    return call(msg, ARTICLE_SCHEMA, model=wc.get("model", "opus"), fallback=wc.get("fallback_model"),
                timeout=float(wc.get("write_minutes", 25)) * 60)


def shown(article: dict) -> dict:
    """The parts of a draft a reader sees: the writer's picture request (kind, labels, caption) is not shown (the
    pictures and their captions are made by code), so it is not checked."""
    return {k: v for k, v in article.items() if k != "picture"}


def check(article: dict, story: dict, research_: dict | None, *, today: str, cfg: dict) -> tuple[dict, dict]:
    payload = {"article": shown(article), "facts": writer_input(story, research_, today),
               "news_outlets": news_outlets(story, research_), "news_excerpts": news_excerpts(story, research_),
               "note": ("`news_excerpts` is only for spotting copied wording and outlet names: it is not a fact the "
                        "writer had. Judge whether a claim is supported only against `facts`.")}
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


def run_research(engine, story: dict, *, today: str, cfg: dict, force: bool = False, keep: bool = False,
                 log=print) -> dict | None:
    sid = story["id"]
    ih = _hash(research_input(story, today))
    with engine.connect() as conn:
        r = _row(conn, db.news_research, story_id=sid)
    focus = story["facts"].get("research_focus")
    if r and r["status"] == "ok" and not force and (r["input_hash"] == ih or keep):
        return json.loads(r["result"])
    more = focus or story["facts"].get("events_hint")  # a further question adds to the stored research
    earlier = json.loads(r["result"]) if r and r["status"] == "ok" and r.get("result") and more else None
    row = {"story_id": sid, "prompt_hash": prompt_hash("research"), "input_hash": ih, "researched_at": db.now_iso()}
    spend(engine, cfg, "research", sid)  # OverBudget: nothing is stored, the pipeline leaves the story for another day
    try:
        ans, meta = research(story, today=today, cfg=cfg)
        ans["facts"] = [f for f in ans.get("facts") or [] if f.get("source_url")]
        if earlier:  # a focused search adds to the earlier research (its new facts and conflicts first)
            seen = {(f.get("claim"), f.get("source_url")) for f in ans["facts"]}
            ans["facts"] += [f for f in earlier.get("facts") or [] if (f.get("claim"), f.get("source_url")) not in seen]
            ans["conflicts"] = (ans.get("conflicts") or []) + (earlier.get("conflicts") or [])
            ans["open_questions"] = (ans.get("open_questions") or []) + (earlier.get("open_questions") or [])
            names = {(e.get("name") or "").lower() for e in ans.get("events") or []}
            ans["events"] = (ans.get("events") or []) + [e for e in earlier.get("events") or []
                                                         if (e.get("name") or "").lower() not in names]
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
    """Write, check by code and by the checker; rewrites that fix only the flagged lines, up to config/news.toml
    [write] attempts_per_day rounds for the story that day, within the day's [budget] calls_per_day; every attempt
    is stored."""
    sid = story["id"]
    problems: list | None = None
    prev: dict | None = None
    last = latest_article(engine, sid)
    first = (last["attempt"] + 1) if last else 1  # a later run starts a new pair of attempts; earlier ones are kept
    if last and last.get("article") and last["status"] != "ok" and last.get("prompt_hash") == prompt_hash("writer"):
        # a later run goes on from the last draft written with the same prompt: it fixes that draft's problems
        prev = last["article"]
        problems = ((last.get("check") or {}).get("problems") or [])[:20] or None
    wc = cfg.get("write") or {}
    per_day = int(wc.get("attempts_per_day", 4))
    round_calls = 3 if wc.get("editor") else 2
    done_today = calls_today(engine, story_id=sid, kind="write")
    if done_today >= per_day:
        log(f"write {sid}: dropped for today ({done_today} attempts today, at most {per_day})")
        return None
    for attempt in range(first, first + per_day - done_today):
        last_today = attempt == first + per_day - done_today - 1
        if calls_left(engine, cfg) < round_calls:
            log(f"write {sid}: stopped before attempt {attempt}, the day's claude -p calls are used up "
                "(config/news.toml [budget] calls_per_day)")
            return None
        try:
            spend(engine, cfg, "write", sid)
            art, meta = write(story, research_, today=today, cfg=cfg, problems=problems, previous=prev)
        except AIError as exc:
            log(f"write {sid} attempt {attempt}: FAILED {exc}")
            return None
        if wc.get("editor"):
            try:
                spend(engine, cfg, "edit", sid)
                art, _m = edit(art, story, research_, today=today, cfg=cfg)
            except AIError as exc:  # the writer's draft goes to the checks as it is
                log(f"edit {sid} attempt {attempt}: FAILED {exc}")
        corpus = news_check.corpus(writer_input(story, research_, today))
        mech = news_check.check_article(shown(art), corpus, outlets=news_outlets(story, research_))
        # the checker reads every draft, so a rewrite gets all the problems at once (the code's and the checker's)
        try:
            spend(engine, cfg, "check", sid)
            verdict, _ = check(art, story, research_, today=today, cfg=cfg)
        except AIError as exc:
            log(f"check {sid} attempt {attempt}: FAILED {exc}")
            verdict = {"ok": False, "problems": [{"text": "", "why": f"checker did not answer: {exc}"}]}
        if mech:
            verdict = {"ok": False, "problems": [{"text": p["text"], "why": p["why"]} for p in mech]
                       + list(verdict.get("problems") or [])}
            log(f"write {sid} attempt {attempt}: code check found {len(mech)} problem(s)")
        # after the day's last attempt the story is dropped for the day (a later day may take it up again)
        status = "ok" if verdict.get("ok") and not verdict.get("problems") else ("dropped" if last_today else "rejected")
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
        prev = art
    return None


def store_analysis(engine, story: dict) -> None:
    """Keep the analysis the draft was written from with the story's facts (the material read is not stored)."""
    facts = {k: v for k, v in story["facts"].items() if k != "already_read"}
    with engine.begin() as conn:
        conn.execute(db.news_stories.update().where(db.news_stories.c.id == story["id"])
                     .values(facts=json.dumps(facts, ensure_ascii=False), updated_at=db.now_iso()))


def recheck(engine, story: dict, research_: dict | None, *, today: str, log=print) -> str | None:
    """Run the code check again on the latest draft (after a fix to the check); the checker's own verdict is kept.
    -> the new status, or None when there is no draft."""
    last = latest_article(engine, story["id"])
    if not last or not last.get("article"):
        return None
    old_mech = last.get("mech_check") or []
    own = (last.get("check") or {}).get("problems") or []
    own = own[len(old_mech):] if len(own) >= len(old_mech) else own  # the checker's problems follow the code's
    mech = news_check.check_article(shown(last["article"]), news_check.corpus(writer_input(story, research_, today)),
                                    outlets=news_outlets(story, research_))
    verdict = {"ok": not mech and not own, "problems": [{"text": p["text"], "why": p["why"]} for p in mech] + own}
    status = "ok" if verdict["ok"] else last["status"]
    with engine.begin() as conn:
        conn.execute(db.news_articles.update().where(db.news_articles.c.id == last["id"]).values(
            mech_check=json.dumps(mech, ensure_ascii=False), check=json.dumps(verdict, ensure_ascii=False),
            status=status))
    log(f"recheck {story['id']} attempt {last['attempt']}: {status}")
    return status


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


def pipeline(engine, stories: list[dict], *, today: date, cfg: dict, force_research: bool = False, ctx=None,
             keep_research: bool = False, log=print) -> dict:
    """Research then write each story, `parallel` stories at a time (each story's calls run one after another)."""
    n = int((cfg.get("write") or {}).get("parallel", 2))
    t = today.isoformat()
    if ctx is not None:  # Kaam Chalu Hai's own analysis of its records, worked out by code (news_analysis.py)
        from .news_analysis import analyse
        for s in stories:
            s["facts"]["our_analysis"] = analyse(ctx, s, today)
            store_analysis(engine, s)
    stats = {"stories": len(stories), "researched": 0, "ok": 0, "dropped": 0, "failed": 0, "skipped": 0}

    def one(s: dict):
        try:
            r = run_research(engine, s, today=t, cfg=cfg, force=force_research, keep=keep_research, log=log)
        except OverBudget as exc:  # never written without its research: left for another day
            log(f"research {s['id']}: skipped, {exc}")
            stats["skipped"] += 1
            return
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
