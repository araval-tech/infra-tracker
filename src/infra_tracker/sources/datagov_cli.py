"""`tracker datagov ...`: data.gov.in (OGD) project-level tables as an official source (sources/datagov.py).

  tracker datagov run     [--force] [--max-datasets N]   catalogue searches (at most weekly) + kept datasets that are
                                                         new or whose `updated` changed -> rows -> link -> publish
  tracker datagov answers [--retry]                      Rajya Sabha answers of the dates in kept dataset titles (each
                                                         date once) -> the source link of a dataset's facts; re-link
  tracker datagov relink                                 no network: re-map and re-link stored rows, re-publish
  tracker datagov status                                 catalogue / kept / skipped, rows, published by domain, held
"""

from __future__ import annotations

import time

import typer
from rich.console import Console

from .. import db

app = typer.Typer(add_completion=False, help="data.gov.in (OGD): project-level highway / rail / metro tables.")
console = Console()


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


def _eng():
    from . import datagov as D
    eng = db.get_engine()
    D.ensure_tables(eng)
    return eng


@app.command()
def run(force: bool = typer.Option(False, help="Repeat the catalogue searches and re-read every kept dataset."),
        max_datasets: int = typer.Option(None, help="Datasets to fetch in this run (default: config).")):
    """Catalogue (weekly) -> kept datasets (new / changed) -> cleaned rows -> link -> enrich_events / enrich_costs."""
    from . import datagov as D
    eng = _eng()
    t0 = time.monotonic()
    res = D.run(eng, force=force, max_datasets=max_datasets, run_id="datagov-" + time.strftime("%Y%m%dT%H%M%S"),
                log=_log, answers=True)
    with eng.begin() as conn:
        db.set_source_status(conn, D.SOURCE, res.get("status") or "works", D.scrub(db.dumps(res))[:2000])
    console.print(res)
    console.print(f"done in {time.monotonic() - t0:.0f}s")
    if res.get("status") in ("unreachable", "blocked"):
        raise typer.Exit(1)


@app.command()
def answers(retry: bool = typer.Option(False, help="Try again the dates already tried."),
            max_pdfs: int = typer.Option(700, help="Answer PDFs to read in this run.")):
    """Read the Rajya Sabha answers of the dates in kept dataset titles, keep those that carry a dataset's table,
    then re-link: only a dataset tied to an answer (a real source link) has its facts published."""
    from . import datagov as D
    eng = _eng()
    console.print(D.fetch_answers(eng, retry=retry, max_pdfs=max_pdfs, log=_log))
    console.print(D.link_and_publish(eng, log=_log))


@app.command()
def relink():
    """Re-map and re-link the stored rows and re-publish (no network)."""
    from . import datagov as D
    console.print(D.link_and_publish(_eng(), log=_log))


@app.command()
def status():
    """Datasets catalogued / kept / skipped, rows fetched, facts published by domain, rows held."""
    from . import datagov as D
    console.print(D.summary(_eng()))
