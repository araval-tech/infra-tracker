"""`tracker metro ...`: metro / RRTS registry (see sources/metro_run.py for the steps)."""

from __future__ import annotations

import json
from typing import Optional

import typer

app = typer.Typer(add_completion=False, help="Metro and RRTS lines: crawl, extract, snapshot, export, tender links.")


def _eng():
    from . import metro_store
    return metro_store.engine()


def _print(obj) -> None:
    typer.echo(json.dumps(obj, indent=1, default=str, ensure_ascii=False))


@app.command()
def crawl(source: list[str] = typer.Option(None, "--source", "-s", help="pib | sansad | corp | news | osm | wiki "
                                                                       "(default: all but wiki)"),
          offline: bool = typer.Option(False, help="osm: re-parse the newest recorded OpenStreetMap copy, not the newest scan on disk"),
          refetch: bool = typer.Option(False, help="fetch documents already stored again"),
          max_pdfs: int = typer.Option(120, help="Parliament answer PDFs to read this run")):
    """Fetch metro sources (raw store + metro_documents) and run the rule extractors on new documents."""
    from . import metro_run
    eng = _eng()
    res = metro_run.crawl(eng, source or None, {"offline": offline, "refetch": refetch, "max_pdfs": max_pdfs})
    res["extract"] = metro_run.extract(eng, use_llm=False)
    _print(res)


@app.command()
def extract(llm: bool = typer.Option(False, "--llm", help="also the LLM pass (needs the Anthropic key; cached)"),
            max_calls: Optional[int] = typer.Option(None, help="LLM calls this run (total cap 150 over all runs)"),
            force: bool = typer.Option(False, help="re-run the rules over every stored document")):
    """Facts from stored documents: rules always, the LLM pass only with --llm."""
    from . import metro_run
    _print(metro_run.extract(_eng(), use_llm=llm, max_calls=max_calls, force=force))


@app.command()
def snapshot():
    """Resolve facts into one registry row per line; versions + change events against the previous snapshot."""
    from . import metro_run
    _print(metro_run.snapshot(_eng()))


@app.command("link-tenders")
def link_tenders():
    """Link CPPP / GePNIC tenders to metro lines (also run daily by `tracker tenders link` as a provider)."""
    from . import metro_tenders
    _print(metro_tenders.link(_eng()))


@app.command("tenders-crawl")
def tenders_crawl(corp: list[str] = typer.Option(None, "--corp", "-c", help="corporation key(s) from "
                                                                         "config/metro_tender_pages.toml (default: "
                                                                         "every enabled one)"),
                  max_pdfs: Optional[int] = typer.Option(None, help="NIT PDFs read per corporation this run"),
                  no_pdfs: bool = typer.Option(False, "--no-pdfs", help="read no NIT PDF this run")):
    """Metro corporations' own tender pages: live tenders -> tenders (+ versions, events, NIT cost), awards -> facts."""
    from . import metro_corp_tenders
    opts = {"corps": corp or None, "no_pdfs": no_pdfs}
    if max_pdfs is not None:
        opts["max_pdfs"] = max_pdfs
    res = metro_corp_tenders.crawl(_eng(), opts, log=lambda m: typer.echo(m, err=True))
    _print(res)
    if res["status"] not in ("works", "partial"):
        raise typer.Exit(1)


@app.command()
def mmrda(force: bool = typer.Option(False, help="fetch every page again (default: each page at most weekly)"),
          offline: bool = typer.Option(False, help="no request: re-derive the facts of the stored pages")):
    """MMRDA's own project pages for the Mumbai lines: length, stations, cost, openings, activity progress."""
    from . import metro_catalogue, metro_mmrda
    eng = _eng()
    cat = metro_catalogue.load()
    if offline:
        _print(metro_mmrda.extract(eng, cat))
        return
    res = metro_mmrda.crawl(eng, cat, force=force, log=lambda m: typer.echo(m, err=True))
    _print(res)
    if res["pages"] and res["errors"] + res["blocked"] >= res["pages"]:
        raise typer.Exit(1)


@app.command()
def export(out: Optional[str] = typer.Option(None, "--out", help="directory (default app/public/data)")):
    """Write metro/ and geo/metro*.geojson alone (citizen-export writes them too)."""
    from . import metro_run
    _print(metro_run.export(out))


@app.command()
def daily():
    """What scripts/daily.sh runs: crawl (rules only, no LLM), extract, snapshot."""
    from . import metro_run
    res = metro_run.daily(_eng())
    _print({k: (v.get("status") if isinstance(v, dict) and "status" in v else v) for k, v in res.items()})
    if all(v.get("status") not in ("works", "partial") for k, v in res.items() if k.startswith("metro_")):
        raise typer.Exit(1)


@app.command()
def staleness():
    """Per city: targets in the past, lines with no route, awards on no line, recent Cabinet approvals (read-only)."""
    from . import metro_staleness
    res = metro_staleness.main(_eng())
    typer.echo(res["table"])
    _print({"report": res["path"], "approvals_flagged": res["approvals_flagged"]})


@app.command()
def status():
    """Sources, documents, facts and lines by status."""
    from . import metro_run
    _print(metro_run.status(_eng()))
