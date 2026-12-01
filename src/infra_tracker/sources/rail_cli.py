"""`tracker rail …`: the rail registry (Indian Railways capacity works, DFCCIL corridors, Mumbai–Ahmedabad HSR).

    tracker rail run                 crawl + snapshot + tender links (what the daily job runs)
    tracker rail crawl [-s pib|sansad|official] [--max-answers N] [--refetch]
    tracker rail snapshot [--offline-geo]   rebuild projects from stored documents (no crawling)
    tracker rail show <id>           one project's resolved fields and sources
    tracker rail llm [--pending]     opt-in LLM pass over documents the rules could not read (never daily)
"""

from __future__ import annotations

import json
from typing import Optional

import typer
from rich.console import Console

app = typer.Typer(add_completion=False, help="Rail registry (Indian Railways, DFC, high-speed rail).")
console = Console()


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


def _engine():
    from . import rail_common as rc
    return rc.get_engine()


@app.command()
def run(source: list[str] = typer.Option(None, "--source", "-s", help="pib | sansad | official (default: all)"),
        max_answers: int = typer.Option(60, help="Max new Lok Sabha answers to read this run.")):
    """Crawl the rail sources, rebuild the registry (snapshot + history), link tenders."""
    from . import rail_run
    res = rail_run.run(_engine(), source or None, {"max_answers": max_answers}, log=_log)
    console.print_json(json.dumps({"status": res["status"], "snapshot": res["snapshot"]}, default=str))
    if res["status"] not in ("works", "partial"):
        raise typer.Exit(1)


@app.command()
def crawl(source: list[str] = typer.Option(None, "--source", "-s", help="pib | sansad | official (default: all)"),
          max_answers: int = typer.Option(450, help="Max new Lok Sabha answers to read this run."),
          refetch: bool = typer.Option(False, help="Re-fetch documents already stored.")):
    """Fetch PIB releases, Lok Sabha answers and agency pages into the raw store + documents (no snapshot)."""
    from . import rail_run
    console.print_json(json.dumps(rail_run.crawl(_engine(), source or None, {"max_answers": max_answers,
                                                                            "refetch": refetch}, log=_log), default=str))


@app.command()
def snapshot(offline_geo: bool = typer.Option(False, help="Use only cached OSM responses / stored GeoNames.")):
    """Rebuild every rail project from stored documents; record versions + events for what changed."""
    from . import rail_run
    console.print_json(json.dumps(rail_run.snapshot(_engine(), offline_geo=offline_geo, log=_log), default=str))


@app.command()
def llm(max_calls: int = typer.Option(None, help="Cap for this run (the total across runs is 400)."),
        pending: bool = typer.Option(False, "--pending", help="Only list the items waiting for the LLM pass.")):
    """Opt-in LLM pass over the documents the rules could not read (stops at the first credit / key error)."""
    from . import rail_llm
    eng = _engine()
    if pending:
        with eng.connect() as conn:
            items = rail_llm.pending(conn)
        for d in items:
            console.print(f"{d['source']:12} {d.get('published_at') or '—':10} {d['why']:45} {(d['title'] or '')[:90]}", markup=False)
        console.print(f"{len(items)} item(s) LLM pending")
        return
    res = rail_llm.run(eng, max_calls=max_calls, log=_log)
    console.print_json(json.dumps(res, default=str))
    if res.get("done"):
        console.print("now run `tracker rail snapshot --offline-geo` to use the results")


@app.command()
def show(project_id: str = typer.Argument(..., help="registry id (rail:…) or public id (rail-…)")):
    """Resolved fields, status and every source of one rail project."""
    from sqlalchemy import or_, select
    from .. import db
    from . import rail_common as rc
    eng = _engine()
    with eng.connect() as conn:
        r = conn.execute(select(db.registry_projects).where(or_(db.registry_projects.c.id == project_id,
                                                               db.registry_projects.c.public_id == project_id))).mappings().first()
        if r is None:
            console.print(f"no rail project {project_id}")
            raise typer.Exit(1)
        facts = conn.execute(select(rc.rail_facts).where(rc.rail_facts.c.project_key == r["id"])
                             .order_by(rc.rail_facts.c.as_of)).mappings().all()
    attrs = db.loads(r["attrs"], {}) or {}
    console.print(f"{r['public_id']}  {r['name']}  [{r['status_key']}]  {r['length_km']} km  ₹{r['cost_cr']} cr")
    console.print(json.dumps(attrs.get("tracked"), indent=1, default=str, ensure_ascii=False))
    for f in facts:
        console.print(f"  {f['as_of'] or '—':10} {f['source']:12} {f['field']:24} {f['value'][:60]:60} "
                      f"{'✓' if f['quote_verified'] else '·'} {(f['source_title'] or '')[:60]}", markup=False)


def main(argv: Optional[list[str]] = None):  # pragma: no cover
    app(argv)
