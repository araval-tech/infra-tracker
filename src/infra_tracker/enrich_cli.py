"""`tracker enrich ...`: corridors, enrichment crawls, extraction, LLM, corrections, package rosters, daily / backfill runs."""

from __future__ import annotations

import json
from datetime import date
from typing import Optional

import typer

app = typer.Typer(add_completion=False, help="Corridors and sourced events / costs for every project (enrichment).")


def _eng():
    from . import enrich_store as es
    return es.get_engine()


def _print(obj) -> None:
    typer.echo(json.dumps(obj, indent=1, default=str, ensure_ascii=False))


@app.command()
def corridors(routes: bool = typer.Option(True, help="Also compute approximate routes for route-less packages.")):
    """Group packages into corridors (NHAI corridor code, config/corridors.toml, name stems)."""
    from . import corridors as C
    eng = _eng()
    out = C.rebuild(eng)
    if routes:
        out.update(C.approximate_routes(eng))
    _print(out)


@app.command("link-tenders")
def link_tenders_cmd():
    """Tenders -> corridors (tender_link hook, linker `corridors`) -> packages (`corridor_packages`); re-tender events."""
    from .enrich_run import link_tenders
    _print(link_tenders(_eng()))


@app.command()
def crawl(source: list[str] = typer.Option(["pib", "sansad", "news"], "--source", "-s"),
          since: Optional[str] = typer.Option(None, help="PIB: first release date (YYYY-MM-DD); default 14 days ago."),
          max_docs: int = typer.Option(40, help="Parliament: answers to read this run."),
          news_all: bool = typer.Option(False, "--news-all", help="News: the whole plan, not today's share.")):
    """Enrichment crawls only (no extraction)."""
    from . import enrich_plan as P, enrich_run as R, enrich_sources as S
    from datetime import timedelta
    eng = _eng()
    start = date.fromisoformat(since) if since else date.today() - timedelta(days=14)
    out = {}
    if "pib" in source:
        out["pib"] = S.crawl_pib(eng, start=start)
        out["pib_keywords"] = S.crawl_pib_keywords(eng, R.PIB_KEYWORDS, start=start)
    if "sansad" in source:
        out["sansad"] = S.crawl_sansad(eng, max_docs=max_docs)
    if "sansad-rs" in source:  # Rajya Sabha answers of the road ministry (title search), not in the default list
        out["sansad_rs"] = S.crawl_rajya_sabha(eng, max_docs=max_docs)
    if "news" in source:
        P.build_plan(eng)
        rows = P.due(eng, all_=news_all)
        out["news"] = {"planned": len(rows), **S.crawl_news(eng, rows, max_articles=300 if news_all else 60)}
    _print(out)


@app.command()
def annexures():
    """Annexure tables of stored Parliament answers -> package lists, revised targets, status, costs (no network)."""
    from . import sansad_annexures
    _print(sansad_annexures.run(_eng()))


@app.command()
def extract():
    """Rule-based events and cost figures from every stored PIB / Parliament / news document, stored LLM events
    re-checked by the current rules (no LLM call), and corridor events attached to the packages they name
    (offline)."""
    from . import enrich_extract as X
    eng = _eng()
    _print({"corrections": X.apply_corrections(eng), "tenders": X.tender_events(eng), "rules": X.extract(eng),
            "revise": X.revise_llm_events(eng), "attach": X.attach_packages(eng)})


@app.command()
def llm(budget: float = typer.Option(1.0, "--budget", help="Paid API only (TRACKER_LLM_BACKEND=api): stop when this "
                                    "many US$ are spent (cache hits are free)."),
        calls: int = typer.Option(100, "--calls", help="Claude Code (the default): at most this many `claude -p` runs."),
        minutes: float = typer.Option(20.0, help="Claude Code: no run starts after this many minutes."),
        parallel: int = typer.Option(3, help="Claude Code: runs at a time."),
        max_docs: int = typer.Option(400, help="Candidate documents to consider.")):
    """LLM disambiguation + extraction on candidate documents (quote-verified). Stops at the first usage-limit or
    credit error."""
    from . import enrich_extract as X
    _print(X.enrich_llm(_eng(), budget_usd=budget, max_calls=calls, minutes=minutes, parallel=parallel,
                        max_docs=max_docs))


@app.command("corrections")
def corrections_cmd(check: bool = typer.Option(False, "--check", help="Validate only.")):
    """Validate (and apply) config/corrections.toml; --check also validates config/rejected_links.toml."""
    from . import enrich_extract as X
    from . import rejected_links as R
    if check:
        bad = [{"id": c.get("id"), "errors": X.validate_correction(c)} for c in X.load_corrections()]
        bad = [b for b in bad if b["errors"]]
        rej = R.load()
        rbad = R.validate(rej)
        _print({"ok": not bad and not rbad, "errors": bad,
                "rejected_links": {"entries": len(rej), "errors": rbad}})
        raise typer.Exit(1 if bad or rbad else 0)
    _print(X.apply_corrections(_eng()))


@app.command()
def rosters():
    """Validate config/package_rosters.toml: every package has a source and a quote, every fact stands in a quote."""
    from . import package_roster as R
    cfg = R.load()
    bad = R.validate(cfg)
    _print({"ok": not bad, "packages": {r["id"]: len(r["packages"]) for r in cfg["road"]}, "errors": bad})
    raise typer.Exit(1 if bad else 0)


@app.command()
def daily(llm_calls: int = typer.Option(100, "--llm-calls", help="Most `claude -p` runs for the model step (Claude "
                                        "Code, the default backend; 0 = off). At most 3 at a time, none started "
                                        "after 20 minutes."),
          llm_budget: float = typer.Option(1.0, "--llm-budget", help="US$ cap for the model step when the paid API is "
                                           "on (TRACKER_LLM_BACKEND=api, only when the owner asks; 0 = off)."),
          news: str = typer.Option("due", help="due (today's share of the plan) | all | off")):
    """The daily enrichment step (scripts/daily.sh): crawls, tender links, corrections, extraction, then the model on
    candidate documents (<= 100 Claude Code runs)."""
    from .enrich_run import run
    _print(run(_eng(), mode="daily", llm_calls=llm_calls, llm_budget=llm_budget, news=news))


@app.command()
def backfill(llm_calls: int = typer.Option(1000, "--llm-calls", help="Most `claude -p` runs (Claude Code)."),
             llm_minutes: float = typer.Option(240.0, "--llm-minutes", help="Claude Code: no run starts after this."),
             llm_budget: float = typer.Option(15.0, "--llm-budget", help="US$ cap, paid API only "
                                              "(TRACKER_LLM_BACKEND=api)."),
             since: str = typer.Option("2021-11-01", help="PIB: first release date."),
             sansad_max: int = typer.Option(500, help="Parliament answers to read."),
             news: str = typer.Option("all", help="all | due | off"),
             step: list[str] = typer.Option(None, "--step", help="Only these steps (corridors, pib, pib_keywords, "
                                                                 "sansad, news, tenders, corrections, extract, llm, attach).")):
    """One-off backfill: PIB ~5 years, Parliament answers, the whole news plan, <= 1,000 Claude Code runs."""
    from .enrich_run import run
    _print(run(_eng(), mode="backfill", llm_calls=llm_calls, llm_minutes=llm_minutes, llm_budget=llm_budget,
               pib_since=date.fromisoformat(since),
               sansad_max=sansad_max, news=news, steps=tuple(step) if step else None))


@app.command()
def status():
    """Corridor / enrichment counts and the last runs."""
    from sqlalchemy import func, select
    from . import enrich_plan as P, enrich_store as es
    eng = _eng()
    with eng.connect() as conn:
        out = {t.name: conn.execute(select(func.count()).select_from(t)).scalar()
               for t in es.enrich_metadata.sorted_tables}
        out["events_by_type"] = {r[0]: {"rows": r[1], "entities": r[2]} for r in conn.execute(
            select(es.enrich_events.c.event_type, func.count(), func.count(func.distinct(es.enrich_events.c.entity_id)))
            .group_by(es.enrich_events.c.event_type))}
        out["runs"] = [{"id": r.id, "finished_at": r.finished_at} for r in conn.execute(
            select(es.enrich_runs).order_by(es.enrich_runs.c.started_at.desc()).limit(8))]
    out["news_budget"] = P.budget(eng)
    _print(out)
