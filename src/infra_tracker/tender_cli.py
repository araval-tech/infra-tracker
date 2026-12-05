"""`tracker tenders ...`: the GePNIC multi-portal tender crawl, the state departments' own tender pages (`sites`) and
their review / export commands."""

from __future__ import annotations

import time
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import func, select

from . import db

app = typer.Typer(add_completion=False, help="GePNIC tender portals (and state departments' own tender pages): crawl, "
                                             "review org selection, classify, link, export.")
console = Console()


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


@app.command()
def crawl(
    portal: list[str] = typer.Option(None, "--portal", "-p", help="Portal key(s) from config/portals.toml; 'all' = "
                                     "every enabled portal incl. cppp; default: every enabled portal except cppp."),
    max_minutes: Optional[float] = typer.Option(None, help="Time budget per portal (default: portals.toml, 110)."),
    details: str = typer.Option("auto", help="auto | all | matched | none"),
    corrigenda: str = typer.Option("auto", help="auto | all | matched | none"),
    limit: Optional[int] = typer.Option(None, help="Max detail pages per portal this run."),
    retry_blocked: bool = typer.Option(False, help="Also try portals recorded as blocked (HTTP 401/403/451)."),
    workers: int = typer.Option(12, help="Hosts crawled in parallel (one thread per host)."),
):
    """Crawl the GePNIC portals in parallel (one thread per host, >= 1.5 s between requests to one host)."""
    from . import pipeline
    from .sources.gepnic import load_portals

    engine = db.get_engine()
    opts: dict = {"details": details, "corrigenda": corrigenda, "limit": limit, "retry_blocked": retry_blocked,
                  "workers": workers}
    if portal:
        keys = list(load_portals().portals) if portal == ["all"] else portal
        opts["portals"] = [k for k in keys if k != "all"]
    if max_minutes is not None:
        opts["max_minutes"] = max_minutes
    t0 = time.monotonic()
    ctx, stats = pipeline.crawl(engine, ["gepnic"], opts, log=_log)
    res = stats["sources"]["gepnic"]
    console.print(f"tenders crawl {res['status']} in {time.monotonic() - t0:.0f}s: {res['detail']}")
    console.print(f"{len(ctx.new_events)} new, {len(ctx.changed_events)} changed events")
    if res["status"] == "error":
        raise typer.Exit(1)


@app.command()
def sites(
    site: list[str] = typer.Option(None, "--site", "-s", help="Site key(s) from config/state_tender_pages.toml "
                                   "(default: every enabled one)."),
):
    """State departments' own tender pages (not GePNIC): live notices -> tenders, award lists -> award_items."""
    from .sources import state_tender_pages

    res = state_tender_pages.crawl(db.get_engine(), {"sites": site or None}, log=_log)
    console.print(f"tenders sites {res['status']}: {res['new_events']} new events")
    if res["status"] not in ("works", "partial"):
        raise typer.Exit(1)


@app.command()
def portals():
    """Each portal: last status, orgs (total / selected), tenders kept, corrigendum histories held."""
    from .sources.gepnic import load_portals

    cfg = load_portals()
    engine = db.get_engine()
    with engine.connect() as conn:
        st = {r.portal: r for r in conn.execute(select(db.portal_status))}
        held = dict(conn.execute(select(db.tender_meta.c.portal, func.count()).group_by(db.tender_meta.c.portal)).all())
        corr = dict(conn.execute(select(db.tender_meta.c.portal, func.count(func.distinct(db.corrigenda.c.tender_id)))
                                 .join(db.corrigenda, db.corrigenda.c.tender_id == db.tender_meta.c.tender_id)
                                 .group_by(db.tender_meta.c.portal)).all())
    t = Table(title="GePNIC portals")
    for col in ("portal", "state", "status", "orgs", "selected", "tenders", "kept", "held", "w/ corrigenda", "checked",
                "reason / note"):
        t.add_column(col, overflow="fold")
    for k, p in cfg.portals.items():
        r = st.get(k)
        t.add_row(k, p.state or "central", r.status if r else (p.status if not p.enabled else "not run"),
                  str(r.orgs_total or "") if r else "", str(r.orgs_selected or "") if r else "",
                  str(r.tenders_total or "") if r else "", str(r.tenders_selected or "") if r else "",
                  str(held.get(k, 0)), str(corr.get(k, 0)), (r.checked_at or "")[:16] if r else "",
                  (r.reason if r and r.reason else p.note)[:120])
    console.print(t)


@app.command()
def orgs(
    portal: Optional[str] = typer.Option(None, "--portal", "-p"),
    decision: Optional[str] = typer.Option(None, help="include | transport_only | umbrella | exclude"),
):
    """Every org seen per portal with its tender count and selection decision (for review)."""
    engine = db.get_engine()
    q = select(db.portal_orgs).order_by(db.portal_orgs.c.portal, db.portal_orgs.c.decision,
                                        db.portal_orgs.c.tender_count.desc())
    if portal:
        q = q.where(db.portal_orgs.c.portal == portal)
    if decision:
        q = q.where(db.portal_orgs.c.decision == decision)
    with engine.connect() as conn:
        rows = conn.execute(q).fetchall()
    t = Table(title=f"Org selection ({len(rows)} orgs)")
    for col in ("portal", "org", "count", "decision", "sector", "listed", "kept", "rule", "reason"):
        t.add_column(col, overflow="fold")
    for r in rows:
        name = r.org + (f" » {r.sub_org}" if r.sub_org else "")
        t.add_row(r.portal, name, str(r.tender_count or 0), r.decision, r.sector or "", "" if r.listed is None else str(r.listed),
                  "" if r.kept is None else str(r.kept), r.rule or "", (r.reason or "")[:80])
    console.print(t)


@app.command()
def classify():
    """Recompute sector / kind / mode / state / district for every stored GePNIC tender (offline)."""
    from .tender_export import reclassify

    console.print(reclassify(db.get_engine()))


@app.command()
def link():
    """Link tenders to registry projects (NHAI / MoRTH / NHIDCL built in, plus config/portals.toml providers)."""
    from .tender_link import link_all

    console.print(link_all(db.get_engine()))


@app.command()
def titles(
    llm: bool = typer.Option(True, "--llm/--no-llm", help="Send titles without a readable form to the LLM (needs the key; "
                             "cached per title, so each title is sent once)."),
    llm_budget: float = typer.Option(0.25, help="Most USD to spend this run (estimated before sending)."),
    batch: Optional[bool] = typer.Option(None, "--batch/--direct", help="Message Batches API (half price, slower) or "
                                         "direct calls; default: a batch above 40 requests."),
    limit: Optional[int] = typer.Option(None, help="At most this many titles this run."),
    collect: Optional[str] = typer.Option(None, help="Store the results of an ended batch (its id) and stop."),
    max_wait: float = typer.Option(3 * 3600, help="Seconds to wait for a batch before leaving it to --collect."),
    report: bool = typer.Option(True, "--report/--no-report", help="Print how the readable titles came out."),
    import_from: Optional[str] = typer.Option(None, "--import", help="Store the rewrites of a JSON-lines file written "
                                              "by --dump (another copy of the database) and stop."),
    dump_to: Optional[str] = typer.Option(None, "--dump", help="Write every stored rewrite to a JSON-lines file and stop."),
):
    """Readable tender titles (tender_titles.py): the LLM rewrite of new titles, then the check's counts."""
    from pathlib import Path

    from . import tender_titles as tt
    from .llm import LLMUnavailable

    engine = db.get_engine()
    if import_from or dump_to:
        if import_from:
            console.print(f"imported {tt.import_file(engine, Path(import_from))} rewrites")
        if dump_to:
            console.print(f"wrote {tt.dump(engine, Path(dump_to))} rewrites to {dump_to}")
        return
    pruned = tt.prune(engine)
    if pruned:
        _log(f"[titles] {pruned} stored rewrites of titles no tender has any more deleted")
    if collect:
        console.print(tt.collect(engine, tt.client_from_env(), collect, log=_log))
    elif llm:
        try:
            console.print(tt.rewrite_pending(engine, budget_usd=llm_budget, use_batch=batch, limit=limit,
                                             max_wait_s=max_wait, log=_log))
        except LLMUnavailable as exc:
            _log(f"[titles] LLM step skipped: {exc}; titles get the rule-based cleanup")
    if report:
        with engine.connect() as conn:
            console.print(tt.measure(conn))


@app.command()
def export(out: str = typer.Option(None, "--out", help="Directory (default app/public/data); writes tenders/ in it.")):
    """Write the citizen tender files (tenders/index.json + tenders/<state>.json) only."""
    from pathlib import Path

    from . import config
    from .tender_export import write_tenders

    console.print(write_tenders(Path(out or config.CITIZEN_OUT)))


@app.command()
def stats():
    """Totals by portal, sector and state, and the most-extended tenders outside NHAI."""
    from .tender_export import summary

    s = summary(db.get_engine())
    for name, rows in s.items():
        if not rows:
            continue
        t = Table(title=name)
        for col in rows[0]:
            t.add_column(str(col), overflow="fold")
        for r in rows:
            t.add_row(*["" if v is None else str(v) for v in r.values()])
        console.print(t)
