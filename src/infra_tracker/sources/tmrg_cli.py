"""`tracker tmrg ...`: The Metro Rail Guy (sources/tmrg_fetch.py + sources/tmrg.py, config/tmrg.toml).

  tracker tmrg backfill            one-time: the whole archive (posts + info pages) -> raw store -> facts -> publish
  tracker tmrg check [--force]     weekly (does nothing until tier.weekly_check_days after the last check): posts /
                                   pages modified since the newest stored copy -> facts -> publish
  tracker tmrg extract             no network: re-extract every stored post, re-map, re-publish
  tracker tmrg status [--held]     counts by type / state / entity kind, date range, conflicts, unmapped
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import select

from .. import db

app = typer.Typer(add_completion=False, help="The Metro Rail Guy: dated historical facts (specialist tier).")
console = Console()


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


def _eng():
    from . import tmrg
    eng = db.get_engine()
    tmrg.ensure_tables(eng)
    return eng


def _record(eng, res: dict) -> None:
    from . import tmrg
    with eng.begin() as conn:
        st = res.get("status") or "works"
        db.set_source_status(conn, tmrg.SOURCE, st if st in ("works", "blocked", "unreachable") else "works",
                             db.dumps({k: v for k, v in res.items()})[:2000])


@app.command()
def backfill():
    """Read the whole archive once (posts and info pages), then extract and publish."""
    from . import tmrg, tmrg_fetch as T
    eng = _eng()
    t0 = time.monotonic()
    res = T.crawl(eng, full=True, run_id="tmrg-" + time.strftime("%Y%m%dT%H%M%S"), log=_log)
    res["extract"] = tmrg.run(eng, log=_log)
    _record(eng, res)
    console.print(res)
    console.print(f"done in {time.monotonic() - t0:.0f}s")


@app.command()
def check(force: bool = typer.Option(False, help="Check now even if the last check is recent.")):
    """The weekly check: new or changed posts / pages only (self-limited; safe to call daily)."""
    from . import tmrg, tmrg_fetch as T
    eng = _eng()
    days = float(tmrg.load_config()["tier"]["weekly_check_days"])
    with eng.connect() as conn:
        last = conn.execute(select(db.source_status.c.checked_at).where(db.source_status.c.source == tmrg.SOURCE)).scalar()
    if last and not force:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(last).replace(
            tzinfo=datetime.fromisoformat(last).tzinfo or timezone.utc)).total_seconds() / 86400
        if age < days:
            console.print(f"tmrg: last check {age:.1f} days ago (< {days:g}); nothing to do")
            return
    res = T.crawl(eng, full=False, run_id="tmrg-" + time.strftime("%Y%m%dT%H%M%S"), log=_log)
    if (res.get("post") or {}).get("items") or (res.get("page") or {}).get("items"):
        res["extract"] = tmrg.run(eng, log=_log)
    _record(eng, res)
    console.print(res)


@app.command()
def extract():
    """Re-extract every stored post (no network)."""
    from . import tmrg
    eng = _eng()
    console.print(tmrg.run(eng, log=_log))
    console.print(tmrg.summary(eng))


@app.command()
def status(held: bool = typer.Option(False, help="List held facts that name no project (mapping candidates).")):
    """Counts: posts, facts by type and state, entities gained, date range, conflicts."""
    from . import tmrg
    eng = _eng()
    console.print(tmrg.summary(eng))
    if not held:
        return
    with eng.connect() as conn:
        rows = conn.execute(select(tmrg.tmrg_facts.c.post_title, tmrg.tmrg_facts.c.event_type,
                                   tmrg.tmrg_facts.c.mapped_by).where(tmrg.tmrg_facts.c.entity_id.is_(None))).all()
    from collections import Counter
    t = Table(title="Posts whose facts name no project of ours (top 40)")
    for c in ("post title", "facts", "systems seen"):
        t.add_column(c)
    for (title, how), n in Counter((r.post_title, r.mapped_by) for r in rows).most_common(40):
        t.add_row((title or "")[:90], str(n), how or "")
    console.print(t)
