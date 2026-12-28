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
    """Crawl the GePNIC portals in parallel (one thread per host, >= 1.5 s between requests to one host). A portal
    behind its captcha (config/portals.toml captcha_since) is only probed: home page + organisation list."""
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
    """Agencies' own tender pages (not GePNIC): state departments' and the central agencies' (NHAI, NHIDCL, NHSRCL,
    RVNL, K-RIDE): live notices -> tenders, award lists -> award_items."""
    from .sources import state_tender_pages

    res = state_tender_pages.crawl(db.get_engine(), {"sites": site or None}, log=_log)
    console.print(f"tenders sites {res['status']}: {res['new_events']} new events")
    if res["status"] not in ("works", "partial"):
        raise typer.Exit(1)


@app.command()
def freetender(
    month: list[str] = typer.Option(None, "--month", "-m", help="YYYY-MM file(s) to read (default: this month's and "
                                    "the one before, as config/freetender.toml says)."),
    force: bool = typer.Option(False, "--force", help="Read a file even when FreeTender's list says it is unchanged."),
):
    """FreeTender's open data (freetender.net, CC BY 4.0): India's transport works tenders it read from the GePNIC
    portals (behind a captcha for us since 24-Nov-2026), once a day, the files only (config/freetender.toml)."""
    from .sources import freetender as ft

    res = ft.crawl(db.get_engine(), {"months": month or None, "force": force}, log=_log)
    console.print(f"tenders freetender {res['status']}: {res.get('new_events', 0)} new events")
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
    llm: bool = typer.Option(True, "--llm/--no-llm", help="Send titles without a readable form to the model (headless "
                             "Claude Code, `claude -p`; cached per title, so each title is sent once)."),
    llm_calls: int = typer.Option(40, "--llm-calls", help="Most `claude -p` runs this run (20 titles each)."),
    parallel: int = typer.Option(3, help="`claude -p` runs at a time."),
    minutes: float = typer.Option(20.0, help="Time limit: no `claude -p` run starts after it."),
    llm_budget: float = typer.Option(0.25, help="Paid API only (TRACKER_LLM_BACKEND=api, when the owner asks for it): "
                                     "most USD to spend this run (estimated before sending)."),
    batch: Optional[bool] = typer.Option(None, "--batch/--direct", help="Paid API only: Message Batches API (half "
                                         "price, slower) or direct calls; default: a batch above 40 requests."),
    limit: Optional[int] = typer.Option(None, help="At most this many titles this run."),
    collect: Optional[str] = typer.Option(None, help="Store the results of an ended batch (its id) and stop."),
    max_wait: float = typer.Option(3 * 3600, help="Seconds to wait for a batch before leaving it to --collect."),
    report: bool = typer.Option(True, "--report/--no-report", help="Print how the readable titles came out."),
    import_from: Optional[str] = typer.Option(None, "--import", help="Store the rewrites of a JSON-lines file written "
                                              "by --dump (another copy of the database) and stop."),
    dump_to: Optional[str] = typer.Option(None, "--dump", help="Write every stored rewrite to a JSON-lines file and stop."),
):
    """Readable tender titles (tender_titles.py): the model rewrite of new titles (headless Claude Code; the paid API
    only with TRACKER_LLM_BACKEND=api), then the check's counts. Never fails for a model problem: titles without a
    rewrite get the rule-based cleanup and are sent on a later run."""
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
        try:
            console.print(tt.collect(engine, tt.client_from_env(), collect, log=_log))
        except LLMUnavailable as exc:
            _log(f"[titles] --collect needs the paid API: {exc}")
    elif llm:
        try:
            console.print(tt.rewrite_pending(engine, budget_usd=llm_budget, max_calls=llm_calls, parallel=parallel,
                                             minutes=minutes, use_batch=batch, limit=limit, max_wait_s=max_wait,
                                             log=_log))
        except LLMUnavailable as exc:
            _log(f"[titles] LLM step skipped: {exc}; titles get the rule-based cleanup")
    if report:
        with engine.connect() as conn:
            console.print(tt.measure(conn))


@app.command("review-names")
def review_names(
    cap: int = typer.Option(400, help="At most this many titles (distinct texts) this run, newest first."),
    minutes: float = typer.Option(20.0, help="Time limit: no request starts after it."),
    per_request: int = typer.Option(25, help="Titles in one `claude -p` call."),
    parallel: int = typer.Option(3, help="`claude -p` calls at a time."),
    model: Optional[str] = typer.Option(None, help="Claude Code model alias (default TITLE_REVIEW_MODEL, else opus)."),
    since: Optional[str] = typer.Option(None, help="Only tenders first seen on or after this ISO date."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Ask and check, store nothing."),
    apply: bool = typer.Option(False, "--apply", help="Then apply the reviews to the store (tracker redact-names does "
                               "it in the daily run)."),
    import_from: Optional[str] = typer.Option(None, "--import", help="Store the reviews of a JSON-lines file written "
                                              "by --dump (the one-time pass, another copy of the database), apply "
                                              "them to the store, and stop."),
    dump_to: Optional[str] = typer.Option(None, "--dump", help="Write every stored review to a JSON-lines file and stop."),
):
    """Model review of tender titles for private people's names (title_review.py): the transport titles with no
    review yet go to headless Claude Code (`claude -p`, the Claude subscription login; never a paid API), each answer
    is checked, the reviews are stored. Always exits 0: a failure is logged and the titles keep the rules' masking."""
    from pathlib import Path

    from . import config, export as _export, title_review as tr
    from .names_redact import mask_tender_titles

    try:
        engine = db.get_engine()
        if import_from or dump_to:
            if import_from:
                console.print(f"imported {tr.import_file(engine, Path(import_from))}")
                apply = True
            if dump_to:
                console.print(f"wrote {tr.dump(engine, Path(dump_to))} reviews to {dump_to}")
        else:
            tr.review_pending(engine, cap=cap, minutes=minutes, per_request=per_request, parallel=parallel,
                              model=model or tr.MODEL, since=since, dry_run=dry_run, log=_log)
        if apply and not dry_run:
            mask_tender_titles(_export._sqlite_path(config.DB_URL), log=_log)
    except Exception as exc:  # noqa: BLE001 - never fails the daily run
        _log(f"[review-names] failed: {type(exc).__name__}: {exc}")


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
