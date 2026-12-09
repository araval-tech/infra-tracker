"""tracker news detect | run | preview | list | show | approve | reject: news articles (news_*.py, config/news.toml).

Nothing is published by these commands: a story reaches the site only after `tracker news approve <id>`.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import List, Optional

import typer

from . import config, db

app = typer.Typer(add_completion=False, help="News articles: detect, research / write / check, preview, approve.")


def _today(s: Optional[str]) -> date:
    return date.fromisoformat(s) if s else date.today()


@app.command("detect")
def detect_cmd(today: Optional[str] = typer.Option(None, help="YYYY-MM-DD (default: today)"),
               days: Optional[int] = typer.Option(None, help="window in days (default config/news.toml)"),
               export_dir: Path = typer.Option(config.CITIZEN_OUT, help="the citizen export the run wrote"),
               dry_run: bool = typer.Option(False, "--dry-run", help="count and list, store nothing"),
               only: Optional[List[str]] = typer.Option(None, help="detector names (tender, awards, changes ...)")):
    """Detect today's stories (rules only, no model) and store new ones as drafts."""
    from . import news_detect as N, news_store as S
    eng = db.get_engine()
    ctx = N.Ctx(export_dir, eng, _today(today), days=days)
    stories = N.detect(ctx, only=only)
    typer.echo(json.dumps(N.counts(stories)))
    for s in stories:
        typer.echo(f"{s.id}  {s.type:16} {s.event_date or '':10} {s.lines[1][:100] if len(s.lines) > 1 else ''}")
    if ctx.skipped:
        typer.echo("skipped: " + json.dumps(ctx.skipped, ensure_ascii=False))
    if not dry_run:
        S.save(eng, ctx, stories, log=typer.echo)


@app.command("newsrooms")
def newsrooms_cmd(only: Optional[List[str]] = typer.Option(None, help="newsroom keys (config/news.toml [[newsroom]])")):
    """Read the enabled company and agency newsrooms' feeds; keep their posts about Indian projects (title, date,
    address) as story triggers."""
    from .sources import newsrooms
    stats = newsrooms.crawl(db.get_engine(), only=only, log=typer.echo)
    typer.echo(json.dumps(stats))


@app.command("sample-release")
def sample_release_cmd(post_id: str, today: Optional[str] = typer.Option(None),
                       export_dir: Path = typer.Option(config.CITIZEN_OUT)):
    """Make a draft from one stored newsroom post whatever its date (a sample for the owner's review)."""
    from . import news_detect as N, news_store as S
    from .sources import newsrooms
    eng = db.get_engine()
    ctx = N.Ctx(export_dir, eng, _today(today))
    stories = N.d_newsroom(ctx, sample_ids=[post_id], fetch=newsrooms.post_text)
    stories = [s for s in stories if s.key == f"newsroom:{post_id}"]
    for s in stories:
        typer.echo(f"{s.id}  {s.type}  {s.event_date}  {s.lines[2][:100]}  {[p['name'] for p in s.projects]}")
    S.save(eng, ctx, stories, log=typer.echo)


@app.command("run")
def run_cmd(story: List[str] = typer.Option(..., help="story ids to research and write"),
            today: Optional[str] = typer.Option(None), force_research: bool = typer.Option(False),
            parallel: Optional[int] = typer.Option(None, help="stories at a time (1 or 2; default config)"),
            export_dir: Path = typer.Option(config.CITIZEN_OUT, help="the citizen export (our analysis reads it)"),
            keep_research: bool = typer.Option(False, help="reuse the stored research even if our facts changed"),
            focus: Optional[str] = typer.Option(None, help="a further research question for these stories (adds to "
                                                           "the stored research)"),
            brief: Optional[str] = typer.Option(None, help="the owner's outline of the story, kept with it for the "
                                                           "writer"),
            event: Optional[List[str]] = typer.Option(None, help="an event or deadline the project may serve, for the "
                                                                 "research to confirm from an official source (repeat)"),
            calls_per_day: Optional[int] = typer.Option(None, help="this run's cap on the day's claude -p calls "
                                                                   "(default config/news.toml [budget])")):
    """Research, write and check the given drafts with headless Claude Code (no paid API; at most 2 at a time,
    [write] attempts_per_day rounds a story, [budget] calls_per_day calls a day counted over every run)."""
    from . import news_ai, news_detect as N, news_store as S
    eng = db.get_engine()
    rows = S.load(eng, ids=story)
    for r in rows:  # kept with the story's facts, so later runs see them too
        if focus is not None:
            r["facts"]["research_focus"] = focus
        if brief is not None:
            r["facts"]["brief"] = brief
        if event:
            r["facts"]["events_hint"] = list(event)
        if focus is not None or brief is not None or event:
            news_ai.store_analysis(eng, r)
    if focus is not None or event:  # a further question is researched now and added to the stored research
        force_research = True
    cfg = N.load_config()
    if parallel:
        cfg["write"]["parallel"] = max(1, min(2, parallel))
    if calls_per_day is not None:
        cfg["budget"]["calls_per_day"] = calls_per_day
    ctx = N.Ctx(export_dir, eng, _today(today), cfg=cfg)
    stats = news_ai.pipeline(eng, rows, today=_today(today), cfg=cfg, force_research=force_research, ctx=ctx,
                             keep_research=keep_research, log=typer.echo)
    typer.echo(json.dumps({**stats, "calls_today": news_ai.calls_today(eng)}))


@app.command("preview")
def preview_cmd(story: List[str] = typer.Option(..., help="story ids"),
                out: Path = typer.Option(..., help="output folder"),
                today: Optional[str] = typer.Option(None),
                export_dir: Path = typer.Option(config.CITIZEN_OUT),
                note: Optional[List[str]] = typer.Option(None, help="a line for the notes box (repeat)")):
    """A local HTML preview of drafts with their pictures (for the owner's review)."""
    from . import news_detect as N, news_preview, news_store as S
    eng = db.get_engine()
    rows = S.load(eng, ids=story)
    rows.sort(key=lambda r: story.index(r["id"]))
    ctx = N.Ctx(export_dir, eng, _today(today))
    path = news_preview.render(eng, ctx, rows, out, notes=note, log=typer.echo)
    typer.echo(str(path))


@app.command("restore")
def restore_cmd(folder: Path = typer.Argument(..., help="a preview folder (tracker news preview): its <id>.json files"),
                story: Optional[List[str]] = typer.Option(None, help="only these story ids (default: every one)")):
    """Put reviewed stories back into the database from a preview folder: the story, its draft as reviewed (status,
    attempt, checks) and its research, exactly as saved; nothing is rewritten and no model is called. A story already
    in the database is left as it is. Approve separately (`tracker news approve`)."""
    from . import news_store as S
    eng = db.get_engine()
    files = sorted(folder.glob("*.json"))
    n = 0
    for f in files:
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.get("format") != "news-review 1" or (story and d["story"]["id"] not in story):
            continue
        typer.echo(S.restore(eng, d))
        n += 1
    typer.echo(f"news restore: {n} stor{'y' if n == 1 else 'ies'} read from {folder}")


@app.command("list")
def list_cmd(status: Optional[str] = typer.Option("draft", help="draft | approved | rejected | superseded | all")):
    """The stored stories (newest event first)."""
    from . import news_ai, news_store as S
    eng = db.get_engine()
    for r in S.load(eng, status=None if status == "all" else status):
        a = news_ai.latest_article(eng, r["id"])
        head = (a or {}).get("article", {}) or {}
        typer.echo(f"{r['id']}  {r['status']:10} {r['type']:16} {r['event_date'] or '':10} "
                   f"{(a or {}).get('status') or 'not written':10} {head.get('headline') or r['facts']['lines'][1][:90]}")


@app.command("show")
def show_cmd(story_id: str):
    """One story: its facts, research and latest draft, as JSON."""
    from . import news_ai, news_store as S
    eng = db.get_engine()
    rows = S.load(eng, ids=[story_id])
    if not rows:
        raise typer.Exit(1)
    out = {"story": rows[0], "research": news_ai.stored_research(eng, story_id),
           "draft": news_ai.latest_article(eng, story_id)}
    typer.echo(json.dumps(out, ensure_ascii=False, indent=1, default=str))


@app.command("approve")
def approve_cmd(story_id: str):
    """Approve a story for the site (only a story whose English draft passed its checks)."""
    from . import news_ai, news_store as S
    eng = db.get_engine()
    a = news_ai.latest_article(eng, story_id)
    if not a or a["status"] != "ok":
        typer.echo("no checked draft for this story; nothing approved")
        raise typer.Exit(1)
    S.set_status(eng, story_id, "approved", slug_from=a["article"]["headline"])
    typer.echo(f"{story_id} approved")


@app.command("reject")
def reject_cmd(story_id: str, why: str = typer.Option("", help="the reason, kept with the story")):
    """Reject a story (it is never published)."""
    from . import news_store as S
    if not S.set_status(db.get_engine(), story_id, "rejected", note=why or None):
        raise typer.Exit(1)
    typer.echo(f"{story_id} rejected")


@app.command("export")
def export_cmd(out: Path = typer.Option(config.CITIZEN_OUT, help="the citizen export folder (news/ goes inside)"),
               today: Optional[str] = typer.Option(None),
               preview_drafts: bool = typer.Option(False, help="LOCAL PREVIEW ONLY: also write drafts that passed "
                                                               "their checks, as if approved (never for publishing)")):
    """Write the approved articles (and their pictures) into the citizen export for the site."""
    from . import news_detect as N, news_export
    eng = db.get_engine()
    ctx = N.Ctx(out, eng, _today(today))
    try:
        news_export.build(eng, ctx, out, preview_drafts=preview_drafts, log=typer.echo)
    except Exception as exc:  # noqa: BLE001 - the daily run goes on; yesterday's news/ stays
        typer.echo(f"news export failed: {type(exc).__name__}: {exc}")


@app.command("daily")
def daily_cmd(today: Optional[str] = typer.Option(None),
              export_dir: Path = typer.Option(config.CITIZEN_OUT),
              per_run: Optional[int] = typer.Option(None, help="stories researched and written (default config)"),
              review_dir: Optional[Path] = typer.Option(None, help="where the owner's review page goes (default "
                                                                   "config/news.toml [digest] dir / daily / <date>)")):
    """The daily drafts: detect today's stories, research, write and check the most important new ones (headless
    Claude Code, at most 2 calls at a time, `per_run` stories, `attempts_per_day` rounds a story and [budget]
    calls_per_day calls a day), and render the owner's review page. Drafts only:
    nothing is published here (`tracker news approve`, then `tracker news export`). Never fails the run."""
    import os
    from . import news_ai, news_detect as N, news_preview, news_store as S
    d = _today(today)
    try:
        eng = db.get_engine()
        cfg = N.load_config()
        ctx = N.Ctx(export_dir, eng, d, cfg=cfg)
        stories = N.detect(ctx)
        S.save(eng, ctx, stories, log=typer.echo)
        n = int(per_run if per_run is not None else (cfg.get("write") or {}).get("per_run", 4))
        drafts = [r for r in S.load(eng, status="draft") if news_ai.latest_article(eng, r["id"]) is None]
        weight = {s.id: s.weight for s in stories}
        drafts.sort(key=lambda r: (-weight.get(r["id"], 0), str(r.get("event_date") or "")), reverse=False)
        todo = drafts[:n]
        typer.echo(f"news daily: {len(stories)} stories detected, {len(drafts)} drafts not yet written, writing {len(todo)}")
        if todo:
            typer.echo(json.dumps(news_ai.pipeline(eng, todo, today=d, cfg=cfg, ctx=ctx, log=typer.echo)))
        typer.echo(f"news daily: {news_ai.calls_today(eng)} claude -p calls today, at most "
                   f"{int((cfg.get('budget') or {}).get('calls_per_day', 16))} (config/news.toml [budget])")
        base = review_dir or (Path(os.path.expanduser((cfg.get("digest") or {}).get("dir") or "~/Workspace/araval/reports/kaamchaluhai-news"))
                              / "daily" / d.isoformat())
        if todo:
            path = news_preview.render(eng, ctx, [S.load(eng, ids=[r["id"]])[0] for r in todo], base, log=typer.echo)
            typer.echo(f"news daily: review page {path}")
    except Exception as exc:  # noqa: BLE001 - drafts are a side job of the daily run
        typer.echo(f"news daily failed: {type(exc).__name__}: {exc}")
