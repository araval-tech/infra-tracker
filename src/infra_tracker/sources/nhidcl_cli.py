"""`tracker nhidcl ...`: NHIDCL's monthly project status register (sources/nhidcl_status.py).

  tracker nhidcl run     [--force] [--url URL ...]   status page (weekly) + new / changed report PDFs -> link -> publish
                                                     (--url: also read these report PDFs, e.g. an earlier edition)
  tracker nhidcl relink                              no network: re-link stored rows to the registry and re-publish
  tracker nhidcl status  [--unmatched]               counts; records that now have a status; unmatched report rows
"""

from __future__ import annotations

import time

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import select

from .. import db

app = typer.Typer(add_completion=False, help="NHIDCL's monthly project status register (status, dates, progress, cost).")
console = Console()


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


def _eng():
    from . import nhidcl_status as N
    eng = db.get_engine()
    N.ensure_tables(eng)
    return eng


@app.command()
def run(force: bool = typer.Option(False, help="Re-read the status page and the report even if checked this week."),
        url: list[str] = typer.Option(None, "--url", help="Also read this report PDF (an nhidcl.com URL).")):
    """Read NHIDCL's status page and report, link rows to the NHIDCL registry records, publish events / costs."""
    from . import nhidcl_status as N
    eng = _eng()
    t0 = time.monotonic()
    bad = [u for u in url or [] if not u.startswith(("https://nhidcl.com/", "https://www.nhidcl.com/"))]
    if bad:
        raise typer.BadParameter(f"not an nhidcl.com URL: {bad[0]}")
    res = N.crawl(eng, force=force, extra_urls=url or None, run_id="nhidcl-" + time.strftime("%Y%m%dT%H%M%S"),
                  log=_log)
    with eng.begin() as conn:
        st = res.get("status") or "works"
        db.set_source_status(conn, N.SOURCE, st if st in ("works", "unreachable") else "works",
                             db.dumps({k: v for k, v in res.items() if k != "links"})[:2000])
    console.print(res)
    console.print(N.summary(eng))
    console.print(f"done in {time.monotonic() - t0:.0f}s")
    if res.get("status") == "unreachable":
        raise typer.Exit(1)


@app.command()
def relink():
    """Re-link the stored report rows and re-publish (no network)."""
    from . import nhidcl_status as N
    eng = _eng()
    console.print(N.link_and_publish(eng, log=_log))
    console.print(N.summary(eng))


@app.command()
def status(unmatched: bool = typer.Option(False, help="List report rows without a registry record.")):
    """Counts for the newest report: matches, records that now carry a status, rows without a record."""
    from . import nhidcl_status as N
    eng = _eng()
    s = N.summary(eng)
    console.print(s)
    if not unmatched or not s.get("reports"):
        return
    with eng.connect() as conn:
        rep = N.latest_report(conn)
        rows = conn.execute(select(N.nhidcl_rows).where(N.nhidcl_rows.c.report_id == rep["id"],
                                                        N.nhidcl_rows.c.match.in_(["unlinked", "weak", "part"]))
                            .order_by(N.nhidcl_rows.c.sl)).mappings().all()
    t = Table(title=f"Report rows without a 1:1 record (as on {rep['as_on']})")
    for c in ("sl", "state", "stage", "project", "km", "TPC cr", "match", "why"):
        t.add_column(c)
    for r in rows:
        t.add_row(str(r["sl"]), r["state"] or "", r["stage_raw"] or "", (r["name"] or "")[:70],
                  f"{r['length_km']:g}" if r["length_km"] else "", f"{r['tpc_cr']:g}" if r["tpc_cr"] else "",
                  r["match"] or "", (r["unlinked_reason"] or "")[:60])
    console.print(t)
