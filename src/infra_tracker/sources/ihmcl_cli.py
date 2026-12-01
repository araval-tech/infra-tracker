"""`tracker ihmcl ...`: IHMCL's list of National Highway fee plazas as tolling evidence (sources/ihmcl_plazas.py).

  tracker ihmcl run     [--force]   the plaza page (weekly) + a new list PDF -> link plazas to packages -> publish
  tracker ihmcl relink              no network: re-link the stored plazas and re-publish
  tracker ihmcl status              counts: plazas by match, packages with a plaza by their registry status
"""

from __future__ import annotations

import time

import typer
from rich.console import Console

from .. import db

app = typer.Typer(add_completion=False, help="IHMCL's NH fee plaza list: tolling evidence per package (never a status).")
console = Console()


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


def _eng():
    from . import ihmcl_plazas as P
    eng = db.get_engine()
    P.ensure_tables(eng)
    return eng


@app.command()
def run(force: bool = typer.Option(False, help="Re-read the page and the list even if checked this week.")):
    """Read IHMCL's fee plaza list, link plazas to packages, publish one `tolling` event per plaza and package."""
    from . import ihmcl_plazas as P
    eng = _eng()
    t0 = time.monotonic()
    res = P.crawl(eng, force=force, run_id="ihmcl-" + time.strftime("%Y%m%dT%H%M%S"), log=_log)
    with eng.begin() as conn:
        st = res.get("status") or "works"
        db.set_source_status(conn, P.SOURCE, st if st in ("works", "unreachable", "blocked") else "works",
                             db.dumps({k: v for k, v in res.items() if k != "links"})[:2000])
    console.print(res)
    console.print(P.summary(eng))
    console.print(f"done in {time.monotonic() - t0:.0f}s")
    if res.get("status") in ("unreachable", "blocked"):
        raise typer.Exit(1)


@app.command()
def relink():
    """Re-link the stored plazas and re-publish (no network)."""
    from . import ihmcl_plazas as P
    eng = _eng()
    console.print(P.link_and_publish(eng, log=_log))
    console.print(P.summary(eng))


@app.command()
def status():
    """Plazas by match; packages with a plaza by their registry status."""
    from . import ihmcl_plazas as P
    console.print(P.summary(_eng()))
