"""`tracker pinkbook ...`: the Railway Board's Pink Book 2024-25 (sources/pinkbook.py).

  tracker pinkbook fetch  [--force] [--zone CODE ...]   index page + the zones' PDFs into the raw store (new / changed
                                                         only; stops before downloading when the edition is > 200 MB)
  tracker pinkbook parse  [--zone CODE ...]             no network: read the stored PDFs into pinkbook_works
  tracker pinkbook link                                 no network: link the works to our rail projects
  tracker pinkbook status [--unmatched] [--zone CODE]   counts and totals; works without a rail project
"""

from __future__ import annotations

import time

import typer
from rich.console import Console
from rich.table import Table

from .. import db

app = typer.Typer(add_completion=False, help="The Railway Board's Pink Book 2024-25 (works sanctioned, cost, spent, outlay).")
console = Console()


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


def _eng():
    from . import pinkbook as P
    eng = db.get_engine()
    P.ensure_tables(eng)
    return eng


@app.command()
def fetch(force: bool = typer.Option(False, help="Download every PDF again, changed or not."),
          zone: list[str] = typer.Option(None, "--zone", help="Only these zone / unit codes (e.g. SER).")):
    """Read the Pink Book's index page and download its zone PDFs into the raw store."""
    from . import pinkbook as P
    eng = _eng()
    t0 = time.monotonic()
    res = P.fetch(eng, force=force, codes=zone or None, run_id="pinkbook-" + time.strftime("%Y%m%dT%H%M%S"), log=_log)
    with eng.begin() as conn:
        st = res.get("status")
        db.set_source_status(conn, P.SOURCE, st if st in ("works", "unreachable", "blocked", "partial") else "partial",
                             db.dumps(res)[:2000])
    console.print(res)
    console.print(f"done in {time.monotonic() - t0:.0f}s")
    if res.get("status") not in ("works",):
        raise typer.Exit(1)


@app.command()
def parse(zone: list[str] = typer.Option(None, "--zone", help="Only these zone / unit codes (e.g. SER).")):
    """Read the stored PDFs into pinkbook_works (no network)."""
    from . import pinkbook as P
    eng = _eng()
    t0 = time.monotonic()
    console.print(P.parse_all(eng, codes=zone or None, log=_log))
    console.print(f"done in {time.monotonic() - t0:.0f}s")


@app.command()
def link():
    """Link the parsed works to our rail projects (no network)."""
    from . import pinkbook as P
    eng = _eng()
    console.print(P.link(eng, log=_log))
    console.print(P.summary(eng))


@app.command()
def status(unmatched: bool = typer.Option(False, help="List the works of lines that have no rail project."),
           zone: str = typer.Option(None, "--zone", help="Only this zone / unit code.")):
    """Counts and totals: books, works, ₹ crore sanctioned / spent / outlay, works linked to rail projects."""
    from sqlalchemy import select

    from . import pinkbook as P
    eng = _eng()
    s = P.summary(eng)
    console.print(s)
    if not unmatched:
        return
    with eng.connect() as conn:
        q = select(P.pinkbook_works).where(P.pinkbook_works.c.match.in_(["held", "unlinked"]))
        if zone:
            q = q.where(P.pinkbook_works.c.code == zone.upper())
        rows = conn.execute(q.order_by(P.pinkbook_works.c.code, P.pinkbook_works.c.plan_head_no,
                                       P.pinkbook_works.c.page)).mappings().all()
    t = Table(title="Works of lines without a rail project (held = more than one fits, or a conflict)")
    for c in ("zone", "head", "item", "work", "km", "cost cr", "match", "why"):
        t.add_column(c)
    for r in rows:
        t.add_row(r["code"], r["plan_head_no"] or "", r["item_no"] or "", (r["title"] or "")[:70],
                  f"{r['length_km']:g}" if r["length_km"] else "", f"{P.cr(r['cost_k']):,.2f}" if r["cost_k"] else "",
                  r["match"] or "", (r["unlinked_reason"] or "")[:60])
    console.print(t)
