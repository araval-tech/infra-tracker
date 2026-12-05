"""`tracker mospi ...`: MoSPI's monthly Flash Report on central infrastructure projects (sources/mospi_flash.py).

  tracker mospi run     [--force]       publications list (weekly) + the newest report PDF when new -> link -> records
                                        of our own (MoRTH works we hold nothing for) -> publish events / costs
  tracker mospi relink                  no network: re-link the stored rows, update the records, re-publish
  tracker mospi status  [--held]        counts; rows held (no record of ours, or only a doubtful one): road rows, then
                                        railway and metro rows (sources/mospi_transit.py) with the reason
  tracker mospi nh-network [--force]    NHAI Data Lake NH network map (monthly) -> nh_network (approximate routes)
"""

from __future__ import annotations

import time

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import select

from .. import db

app = typer.Typer(add_completion=False,
                  help="MoSPI's monthly Flash Report (projects of Rs 150 crore and above): road, railway and metro "
                       "works, status, cost.")
console = Console()


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


def _eng():
    from . import mospi_flash as M
    eng = db.get_engine()
    M.ensure_tables(eng)
    return eng


@app.command()
def run(force: bool = typer.Option(False, help="Read the publications list and the newest report even if checked "
                                                "this week.")):
    """Read the newest Flash Report, link its road rows, keep records of our own, publish events / costs."""
    from . import mospi_flash as M
    eng = _eng()
    t0 = time.monotonic()
    res = M.crawl(eng, force=force, run_id="mospi-" + time.strftime("%Y%m%dT%H%M%S"), log=_log)
    with eng.begin() as conn:
        st = res.get("status") or "works"
        db.set_source_status(conn, M.SOURCE, st if st in ("works", "unreachable") else "works", db.dumps(res)[:2000])
    console.print(res)
    console.print(M.summary(eng))
    console.print(f"done in {time.monotonic() - t0:.0f}s")
    if res.get("status") == "unreachable":
        raise typer.Exit(1)


@app.command()
def relink():
    """Re-link the stored rows, update this source's records and re-publish (no network)."""
    from . import mospi_flash as M
    eng = _eng()
    console.print(M.link_and_publish(eng, log=_log))
    console.print(M.summary(eng))


@app.command()
def status(held: bool = typer.Option(False, help="List the newest report's road rows without a record of ours.")):
    from . import mospi_flash as M
    eng = _eng()
    s = M.summary(eng)
    console.print(s)
    if not held or not s.get("reports"):
        return
    with eng.connect() as conn:
        rep = M.latest_report(conn)
        rows = conn.execute(select(M.mospi_rows).where(M.mospi_rows.c.report_id == rep["id"],
                                                       M.mospi_rows.c.match.in_(["unlinked", "weak", "part"]))
                            .order_by(M.mospi_rows.c.agency, M.mospi_rows.c.sl)).mappings().all()
    t = Table(title=f"Road rows without a 1:1 record ({rep['month']})")
    for c in ("sl", "agency", "state", "project", "NH", "cost cr", "match", "why / plausible", "NH not given because"):
        t.add_column(c)
    for r in rows:
        plaus = ", ".join(p["id"] for p in db.loads(r["plausible"], []) or [])
        t.add_row(str(r["sl"] or ""), r["agency"] or "", r["state"] or "", (r["name"] or "")[:70],
                  ",".join(db.loads(r["nh"], []) or []), f"{r['cost_original_cr']:g}" if r["cost_original_cr"] else "",
                  r["match"] or "", (plaus or r["unlinked_reason"] or "")[:60], (r["nh_note"] or "")[:70])
    console.print(t)
    from . import mospi_transit as T
    with eng.connect() as conn:
        held_t = T.held_rows(conn)
    t = Table(title=f"Railway and metro rows held ({rep['month']})")
    for c in ("sl", "kind", "agency", "state", "project", "cost cr", "why"):
        t.add_column(c)
    for r in held_t:
        t.add_row(str(r["sl"] or ""), T.kind_of_row(r), (r["agency"] or "")[:28], ", ".join(db.loads(r["states"], []) or []),
                  (r["name"] or "")[:70], f"{r['cost_original_cr']:g}" if r["cost_original_cr"] else "",
                  (r["unlinked_reason"] or "")[:90])
    console.print(t)


@app.command("nh-network")
def nh_network(force: bool = typer.Option(False, help="Read the layer even if read in the last 30 days.")):
    """NHAI Data Lake's NH network map (nh_network_of_india_new) -> nh_network; used by `tracker enrich corridors`
    to draw a route-less NH work along its NH between its end places (still an approximate line)."""
    from .. import nh_network as NN
    eng = db.get_engine()
    res = NN.fetch(eng, force=force, run_id="nh-network-" + time.strftime("%Y%m%dT%H%M%S"), log=_log)
    console.print(res)
    if res.get("status") == "unreachable":
        raise typer.Exit(1)
