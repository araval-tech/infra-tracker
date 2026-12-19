"""Typer CLI: tracker crawl | link | timeline | report | review | sources."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from . import db, pipeline

app = typer.Typer(add_completion=False, help="Infrastructure project tracker (Indian government sources).")
console = Console()

from .tender_cli import app as _tenders_app  # noqa: E402

app.add_typer(_tenders_app, name="tenders")  # tracker tenders crawl | portals | orgs | classify | link | export | stats

from .sources.rail_cli import app as _rail_app  # noqa: E402

app.add_typer(_rail_app, name="rail")  # tracker rail run | crawl | snapshot | show

from .sources.state_expressway_cli import app as _sx_app  # noqa: E402

app.add_typer(_sx_app, name="sx")  # tracker sx run | crawl | snapshot | show | status (state-built expressways)

from .sources.sh_cli import make_app as _sh_make_app  # noqa: E402

app.add_typer(_sh_make_app("state_highway"), name="sh")  # tracker sh run | crawl | snapshot | link | show | status
app.add_typer(_sh_make_app("city_road"), name="cr")  # tracker cr … (major city road projects, same framework)

from .sources.metro_cli import app as _metro_app  # noqa: E402

app.add_typer(_metro_app, name="metro")  # tracker metro crawl | extract | snapshot | link-tenders | export | daily | status

from .enrich_cli import app as _enrich_app  # noqa: E402

app.add_typer(_enrich_app, name="enrich")  # tracker enrich corridors | crawl | extract | llm | corrections | rosters | daily | backfill | status

from .sources.award_cli import app as _awards_app  # noqa: E402

app.add_typer(_awards_app, name="awards")  # tracker awards nhai | filings | daily | backfill | relink | status

from .sources.nhidcl_cli import app as _nhidcl_app  # noqa: E402

app.add_typer(_nhidcl_app, name="nhidcl")  # tracker nhidcl run | relink | status (NHIDCL monthly status register)

from .sources.nhai_completed_cli import app as _completed_app  # noqa: E402

app.add_typer(_completed_app, name="nhai-completed")  # tracker nhai-completed run | relink | status (PCC / PCOD list)

from .sources.tmrg_cli import app as _tmrg_app  # noqa: E402

app.add_typer(_tmrg_app, name="tmrg")  # tracker tmrg backfill | check | extract | status (The Metro Rail Guy)

from .sources.ihmcl_cli import app as _ihmcl_app  # noqa: E402

app.add_typer(_ihmcl_app, name="ihmcl")  # tracker ihmcl run | relink | status (IHMCL fee plazas: tolling evidence)

from .sources.datagov_cli import app as _datagov_app  # noqa: E402

app.add_typer(_datagov_app, name="datagov")  # tracker datagov run | relink | status (data.gov.in OGD project tables)

from .sources.mospi_cli import app as _mospi_app  # noqa: E402

app.add_typer(_mospi_app, name="mospi")  # tracker mospi run | relink | status | nh-network (MoSPI Flash Report; NH map)

from .i18n_cli import app as _i18n_app  # noqa: E402

app.add_typer(_i18n_app, name="i18n")  # tracker i18n lgd | translate | collect | status | dump | import (names in hi bn mr te ta gu)

from .news_cli import app as _news_app  # noqa: E402

app.add_typer(_news_app, name="news")  # tracker news detect | run | preview | list | show | approve | reject

from .corridor_cli import app as _corridors_app  # noqa: E402

app.add_typer(_corridors_app, name="corridors")  # tracker corridors osm-extract | draw (estimated alignments, local OSM)

from .traces_cli import app as _traces_app  # noqa: E402

app.add_typer(_traces_app, name="traces")  # tracker traces run | status | rejects | show (traced lines, route_traces.py)

from .audit import app as _audit_app  # noqa: E402

app.add_typer(_audit_app, name="audit")  # tracker audit run: read-only data-gap audit -> data/audit/<date>.json + .md

# tracker reports pull | import: "Tell us" reports. One shared group; add further commands with reports_app.command().
reports_app = typer.Typer(add_completion=False, help='"Tell us" reports from the citizen site.')
app.add_typer(reports_app, name="reports")

from .reports_pull import pull as _reports_pull  # noqa: E402

reports_app.command("pull")(_reports_pull)  # Cloudflare D1 -> data/reports/<date>.json

from .reports_cli import import_cmd as _reports_import  # noqa: E402

reports_app.command("import")(_reports_import)  # data/reports/*.json | .eml | dir -> drafts in config/reports_inbox.toml

# tracker basemap build: the detail basemap (OpenStreetMap roads, railways, rivers, places) under the site's map
basemap_app = typer.Typer(add_completion=False, help="The detail basemap under the site's map (basemap.py).")
app.add_typer(basemap_app, name="basemap")


@basemap_app.command("build")
def basemap_build_cmd(out: str = typer.Option(None, "--out", help="The citizen export (default app/public/data)."),
                      force: bool = typer.Option(False, "--force", help="Build even when nothing changed."),
                      if_changed: bool = typer.Option(False, "--if-changed",
                                                      help="The daily run's way: build only when the context, the "
                                                           "land or the rules changed; a missing context or "
                                                           "tippecanoe is a note, not a failure.")):
    """geo/detail.pmtiles + geo/detail.json from the national OpenStreetMap context, clipped to the Survey of India
    land (needs the `geo` dependency group: uv run --frozen --group geo tracker basemap build)."""
    try:
        from . import basemap
        res = basemap.build(Path(out) if out else None, force=force, if_changed=if_changed, log=_log)
    except ImportError as exc:
        _log(f"basemap: {exc}: run it with the geo group (uv run --frozen --group geo tracker basemap build)")
        raise typer.Exit(0 if if_changed else 1)
    if res["state"] == "built":
        for z, v in res["per_zoom"].items():
            _log(f"  zoom {z}: {v['tiles']} tiles, {v['bytes'] / 1048576:.2f} MiB (largest {v['largest'] / 1024:.0f} KB)")


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


@app.command()
def crawl(
    source: list[str] = typer.Option(None, "--source", "-s", help="Source(s) to crawl; default: all."),
    details: str = typer.Option("auto", help="CPPP detail pages: auto (new/changed + seed matches) | all | matched | none"),
    corrigenda: str = typer.Option("auto", help="CPPP corrigendum histories: auto (every tender whose history is missing or has a new corrigendum, plus seed matches) | all | matched | none"),
    limit: Optional[int] = typer.Option(None, help="Max CPPP detail pages this run (seed matches first)."),
    max_pdfs: int = typer.Option(60, help="Max Parliament answer PDFs to read this run."),
    max_articles: int = typer.Option(40, help="Max publisher article pages to fetch this run."),
    news_backend: list[str] = typer.Option(None, "--news-backend", help="bing | gdelt | gnews (default: all; gnews is robots-blocked)."),
    refetch: bool = typer.Option(False, help="Re-fetch documents already stored."),
):
    """Fetch sources, store raw snapshots, parse, detect changes, emit events."""
    engine = db.get_engine()
    opts = {"details": details, "corrigenda": corrigenda, "limit": limit, "max_pdfs": max_pdfs,
            "max_articles": max_articles, "refetch": refetch}
    if news_backend:
        opts["news_backends"] = news_backend
    t0 = time.monotonic()
    ctx, stats = pipeline.crawl(engine, source or None, opts, log=_log)
    elapsed = time.monotonic() - t0
    _print_new_events(ctx.new_events, ctx.changed_events)
    console.print(f"crawl finished in {elapsed:.0f}s; {len(ctx.new_events)} new, {len(ctx.changed_events)} changed events")


def _print_new_events(new: list[dict], changed: list[dict]) -> None:
    if not new and not changed:
        console.print("No new or changed events.")
        return
    flagged = [e for e in new + changed if _is_seed_related(e)]
    other = len(new) + len(changed) - len(flagged)
    t = Table(title=f"New/changed events touching seed-flagged items ({len(flagged)}); {other} others")
    for col in ("", "stage", "date", "kind", "title"):
        t.add_column(col, overflow="fold")
    for e in sorted(flagged, key=lambda e: (e.get("event_date") or "")):
        t.add_row("new" if e in new else "chg", e["stage"], (e.get("event_date") or "—")[:16], e["date_kind"], e["title"][:150])
    console.print(t)


def _is_seed_related(e: dict) -> bool:
    import re
    return bool(re.search(r"jag|karimnagar|\b(?:nh|national highway)[\s\-–]*563\b", (e.get("title") or "") + " " + (e.get("evidence") or ""), re.I)) or \
        e.get("item_id", "").startswith(("2025_NHAI_255546", "2026_NHAI_283507")) or \
        (e.get("item_type") == "registry" and bool(e.get("project_id")))  # a registry record linked to a project


@app.command()
def snapshot(target: str = typer.Argument("nhai", help="What to snapshot: 'nhai' = every NHAI Data Lake layer."),
             offline: bool = typer.Option(False, help="Re-ingest the latest stored snapshot of each layer (no network).")):
    """Snapshot the NHAI Data Lake (NHAI, MoRTH, NHIDCL projects + state boundaries) into the registry tables."""
    if target != "nhai":
        raise typer.BadParameter("only 'nhai' is supported")
    engine = db.get_engine()
    t0 = time.monotonic()
    if offline:
        from .config import load_projects
        from .sources.base import CrawlContext
        from .sources.nhai_datalake import ingest, stored_snapshots

        ctx = CrawlContext(run_id="reingest-" + time.strftime("%Y%m%dT%H%M%S"), engine=engine,
                           projects=load_projects(), log=_log)
        fetched = stored_snapshots(engine)
        console.print(f"re-ingesting {len(fetched)} stored layer snapshot(s)")
        console.print(ingest(ctx, fetched))
        console.print(f"done in {time.monotonic() - t0:.0f}s")
        _print_new_events(ctx.new_events, ctx.changed_events)
        return
    ctx, stats = pipeline.crawl(engine, ["nhai_dl"], {}, log=_log)
    res = stats["sources"]["nhai_dl"]
    console.print(f"snapshot {res['status']} in {time.monotonic() - t0:.0f}s: {res['detail']}")
    _print_new_events(ctx.new_events, ctx.changed_events)
    if res["status"] not in ("works", "partial"):
        raise typer.Exit(1)


@app.command("redact-names")
def redact_names_cmd(dry_run: bool = typer.Option(False, "--dry-run", help="Count only; change nothing."),
                     datalake: bool = typer.Option(True, help="Also re-clean the stored NHAI Data Lake snapshots."),
                     names_file: Optional[str] = typer.Option(None, help="Extra names to search the texts for, one per line.")):
    """Withhold possible individuals' names stored as contractors (names.py): a constant marker replaces them in the
    contractor columns, the rows' quotes and the lists' texts. Run after each day's ingest; safe to run again."""
    from . import config, export as _export
    from .names_redact import run as redact_run

    extra = [x.strip() for x in open(names_file, encoding="utf-8") if x.strip()] if names_file else []
    console.print(redact_run(_export._sqlite_path(config.DB_URL), dry_run=dry_run, datalake=datalake, log=_log,
                             extra_names=extra))


@app.command("citizen-export")
def citizen_export_cmd(out: str = typer.Option(None, "--out", help="Directory (default app/public/data)."),
                       pmtiles: str = typer.Option("auto", help="auto (when tippecanoe is available) | yes | no"),
                       i18n_budget: float = typer.Option(0.0, help="Translate new place / project names and tender "
                                                         "titles into hi bn mr te ta gu first, for at most this many "
                                                         "USD (name_i18n.py; 0, the default and the daily run's: "
                                                         "no model API call). An API failure leaves them in English, "
                                                         "never fails the export."),
                       i18n_cc_max: int = typer.Option(0, "--i18n-cc-max", help="Translate and judge at most this many "
                                                       "new texts of each kind (place, name, title) with headless "
                                                       "Claude Code first (i18n_cc.py; no API call; 0: none). What is "
                                                       "not done stays English; never fails the export."),
                       i18n_cc_minutes: float = typer.Option(0.0, "--i18n-cc-minutes", help="... for at most this many "
                                                             "minutes."),
                       i18n_cc_workers: int = typer.Option(1, "--i18n-cc-workers", help="Claude Code runs at once.")):
    """Write the citizen site's data (contract v2: index, projects.min, per-project cards, map files)."""
    from . import config
    from .citizen_export import main as cx_main

    target = out or str(config.CITIZEN_OUT)
    summary = cx_main(target, pmtiles=pmtiles, i18n_budget=i18n_budget, i18n_cc_max=i18n_cc_max,
                      i18n_cc_minutes=i18n_cc_minutes, i18n_cc_workers=i18n_cc_workers, log=_log)
    console.print(summary)


@app.command("nh-export")
def nh_export_cmd(out: str = typer.Option(None, "--out", help="Directory (default app/public/data).")):
    """Write nh/index.json alone (contract 2.20): MoRTH's NH lists, with the live tenders of the tender files already
    in --out that name each NH. citizen-export writes the same file with the rest."""
    from .nh_export import main as nh_main

    res = nh_main(out)
    console.print(res)
    if res.get("errors"):
        raise typer.Exit(1)


@app.command("builders-export")
def builders_export_cmd(out: str = typer.Option(None, "--out", help="Directory (default app/public/data).")):
    """Write builders/index.json and agencies/index.json alone (contract 2.21) from the DB and the files already in
    --out. citizen-export writes the same files with the rest."""
    from .builders_export import main as b_main

    res = b_main(out)
    console.print(res)
    if res.get("errors"):
        raise typer.Exit(1)


@app.command("places-fetch")
def places_fetch_cmd(force: bool = typer.Option(False, "--force", help="Download again even if the files are present.")):
    """Download the GeoNames originals (India places, alternate names; CC BY 4.0) into data/originals/geonames/.
    citizen-export reads them from there to write geo/places.geojson (it never downloads)."""
    from . import places

    rec = places.fetch(places.ORIGINALS, force=force)
    for name, f in rec["files"].items():
        console.print(f"{name}: {f['bytes']:,} bytes, sha256 {f['sha256']}")
    errs = places.verify(places.ORIGINALS)
    if errs:
        console.print("\n".join(errs))
        raise typer.Exit(1)


@app.command()
def link(
    llm: bool = typer.Option(False, "--llm", help="Use the LLM step (needs an Anthropic key; off by default)."),
    max_calls: int = typer.Option(200, help="Hard cap on LLM calls per run."),
):
    """Score every tender/document against each project; accept, queue for review, or reject."""
    import os

    engine = db.get_engine()
    client = None
    if llm or os.environ.get("LLM_ENABLED") == "1":
        from .llm import LLM, LLMUnavailable
        try:
            client = LLM.from_env(max_calls=max_calls)
        except LLMUnavailable as exc:
            console.print(f"LLM step unavailable ({exc}); continuing rule-based only.")
    stats = pipeline.link_all(engine, llm=client, log=_log)
    console.print(stats)
    if client is not None:
        console.print(client.tally_line())


@app.command()
def timeline(slug: str):
    """Print the project timeline as a terminal table."""
    from .timeline import build_timeline
    from .dates import fmt
    from .extract import STAGE_LABEL

    engine = db.get_engine()
    tl = build_timeline(engine, slug)
    s = Table(title=f"{tl['project']['name']} — stage summary")
    for col in ("stage", "planned", "actual / reported", "status", "events"):
        s.add_column(col, overflow="fold")
    for st in tl["stages"]:
        s.add_row(st["label"], st["planned_text"], st["actual_text"], st["status"], str(len(st["events"])))
    console.print(s)
    t = Table(title="Events (chronological within stage)")
    for col in ("stage", "date", "kind", "title", "source", "conf"):
        t.add_column(col, overflow="fold")
    for st in tl["stages"]:
        for e in st["events"]:
            t.add_row(STAGE_LABEL[e["stage"]], fmt(e["event_date"]), e["date_kind"], e["title"][:140],
                      e["source"], f"{e['confidence']:.2f}")
    console.print(t)
    for tender in tl["tenders"]:
        if tender["extensions"]:
            console.print(f"[bold]{tender['tender_id']}[/bold] {tender['kind']}: original due {fmt(tender['original_due'])} → "
                          f"current {fmt(tender['current_due'])} ({tender['slip_days']:+d} d over {len(tender['extensions'])} extensions)")
    from .money import crore
    c = Table(title="Cost figures (every figure kept; lineage)")
    for col in ("as of", "kind", "basis", "amount", "scope", "source", "conf"):
        c.add_column(col, overflow="fold")
    for f in tl["costs"]:
        c.add_row(f.get("as_of_date") or "—", f["cost_kind"], f["basis"], crore(f["amount_inr"]),
                  (f.get("scope_note") or "project")[:60], f["source"], f"{f['confidence']:.2f}")
    console.print(c)
    cs = tl["cost_summary"]
    console.print(f"sanctioned: {cs['sanctioned']['label'] if cs['sanctioned'] else '—'}")
    console.print(f"latest known: {cs['latest']['label'] if cs['latest'] else '—'}")
    for comp in cs.get("indicative", []):
        console.print(f"{comp['label']}: {comp['delta_inr'] / 1e7:+,.2f} cr ({comp['pct']:+.1f}%) — {comp['note']}")
    for comp in [cs["latest_vs_sanctioned"], cs["award_vs_tender"], *cs["lineage"]]:
        if comp.get("a"):
            console.print(f"{comp['label']}: {comp['delta_inr'] / 1e7:+,.2f} cr ({comp['pct']:+.1f}%)"
                          + ("" if comp["comparable"] else f" — {comp['note']}"))
        else:
            console.print(f"{comp['label']}: {comp.get('note')}")
    for w in cs["warnings"]:
        console.print(f"note: {w}")
    console.print(f"review queue: {len(tl['review'])} item(s); rejected candidates: {tl['rejected_count']}")


@app.command()
def report(slug: str, out: Optional[str] = typer.Option(None, help="Output path (default reports/<slug>.html)")):
    """Write a self-contained static HTML timeline to reports/<slug>.html."""
    from .report import write_report

    engine = db.get_engine()
    path = write_report(engine, slug, out)
    console.print(f"wrote {path}")


@app.command()
def review(
    slug: str,
    accept: list[str] = typer.Option(None, help="item ids to accept (tender id or document id prefix)"),
    reject: list[str] = typer.Option(None, help="item ids to reject"),
):
    """List the review queue, or accept/reject items manually."""
    from sqlalchemy import select

    engine = db.get_engine()
    with engine.connect() as conn:
        rows = conn.execute(select(db.links).where(db.links.c.project_id == slug)).fetchall()
    for decision, ids in (("accepted", accept or []), ("rejected", reject or [])):
        for pref in ids:
            match = [r for r in rows if r.item_id.startswith(pref)]
            for r in match:
                pipeline.set_manual(engine, slug, r.item_type, r.item_id, decision)
                console.print(f"{decision}: {r.item_type} {r.item_id}")
    if accept or reject:
        pipeline.link_all(engine, log=_log)
        return
    t = Table(title="Review queue")
    for col in ("item", "score", "reasons", "title"):
        t.add_column(col, overflow="fold")
    from .timeline import item_titles
    titles = item_titles(engine)
    for r in sorted((r for r in rows if r.status == "review"), key=lambda r: -r.score):
        t.add_row(f"{r.item_type}:{r.item_id[:12]}", f"{r.score:.2f}", "; ".join(db.loads(r.reasons, [])),
                  titles.get((r.item_type, r.item_id), "")[:120])
    console.print(t)


@app.command("dedupe-costs")
def dedupe_costs_cmd(backup: bool = typer.Option(True, help="Copy the SQLite file to <db>.bak-<timestamp> first.")):
    """Migration: store cost amounts in whole rupees and fold duplicate copies of a figure into one row."""
    import shutil

    from . import config
    from .costs import dedupe_costs

    if backup and config.DB_URL.startswith("sqlite:///"):
        path = config.DB_URL[len("sqlite:///"):]
        target = f"{path}.bak-{time.strftime('%Y%m%dT%H%M%S')}"
        shutil.copy2(path, target)
        console.print(f"backup: {target}")
    console.print(dedupe_costs(db.get_engine()))


@app.command()
def reextract():
    """Re-run rule-based event extraction over stored documents (no network), then re-link."""
    engine = db.get_engine()
    console.print(pipeline.reextract(engine))
    console.print(pipeline.link_all(engine, log=_log))


@app.command()
def export(out: str = typer.Option("web/public/data", "--out", help="Directory for the UI's JSON data.")):
    """Export the DB as JSON for the web UI (implemented in infra_tracker.export, owned by the UI work)."""
    try:
        from .export import main as export_main
    except ImportError as exc:
        console.print(f"export module not available: {exc}")
        raise typer.Exit(1)
    export_main(out)
    console.print(f"exported to {out}")


@app.command()
def sources():
    """Show the last recorded status of every source."""
    from sqlalchemy import select

    engine = db.get_engine()
    t = Table(title="Source status (last run + what the tracker holds)")
    for col in ("source", "status", "reason", "held", "last successful fetch", "last run", "detail"):
        t.add_column(col, overflow="fold")
    with engine.connect() as conn:
        for r in pipeline.source_overview(conn):
            held = ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in r["held"].items()) or "—"
            run = r["last_run"] or {}
            counts = ", ".join(f"{k} {v}" for k, v in (run.get("counts") or {}).items() if v) or "—"
            t.add_row(r["source"], r["status"], r["reason"] or "—", held, r["last_success_at"] or "—",
                      f"{r['checked_at']}: {counts}", r["detail"])
    console.print(t)


if __name__ == "__main__":
    app()
