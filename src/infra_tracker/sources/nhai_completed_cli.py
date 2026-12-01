"""`tracker nhai-completed ...`: NHAI's monthly "Completed & PCC/PCOD Issue" list as opening evidence.

  tracker nhai-completed run    [--months N] [--force]   MIS page (weekly, shared with `tracker awards`) + the latest
                                                         month's list (weekly; --months N also reads earlier months)
  tracker nhai-completed relink                          no network: re-link stored rows, re-publish
  tracker nhai-completed status                          packages with opening evidence by their NHAI Data Lake status
"""

from __future__ import annotations

import time

import typer
from rich.console import Console

from .. import db

app = typer.Typer(add_completion=False, help="NHAI's monthly list of completed projects (PCC / PCOD issued).")
console = Console()


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


def _eng():
    from . import nhai_completed as C
    eng = db.get_engine()
    C.ensure_tables(eng)
    return eng


@app.command()
def run(months: int = typer.Option(1, help="Report months to read (1 = the latest list only)."),
        force: bool = typer.Option(False, help="Re-read the MIS page and lists even if checked this week.")):
    """Read the latest completed list (and earlier months with --months), link rows to NHAI packages, publish."""
    from . import nhai_completed as C
    eng = _eng()
    t0 = time.monotonic()
    res = C.crawl(eng, months=months, force=force, run_id="completed-" + time.strftime("%Y%m%dT%H%M%S"), log=_log)
    with eng.begin() as conn:
        db.set_source_status(conn, C.SOURCE, res.get("status") or "works", db.dumps(res)[:2000])
    console.print(res)
    console.print(C.summary(eng))
    console.print(f"done in {time.monotonic() - t0:.0f}s")
    if res.get("status") == "unreachable":
        raise typer.Exit(1)


@app.command()
def relink():
    """Re-link stored rows to NHAI packages and re-publish (no network)."""
    from . import nhai_completed as C
    eng = _eng()
    console.print(C.link_and_publish(eng, log=_log))
    console.print(C.summary(eng))


@app.command()
def reparse():
    """Parse the stored lists again from their stored text (no network), then re-link and re-publish."""
    from . import nhai_completed as C
    eng = _eng()
    console.print(C.reparse(eng, log=_log))
    console.print(C.link_and_publish(eng, log=_log))


@app.command()
def status():
    """Packages with opening evidence, by the status the NHAI Data Lake shows today."""
    from . import nhai_completed as C
    console.print(C.summary(_eng()))
