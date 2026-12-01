"""`tracker sx …`: state-built expressways (UPEIDA, MSRDC, HSIIDC, ...).

    tracker sx run [--force] [-s agency|pib|dipr|news]   crawl + snapshot (what the daily job runs)
    tracker sx crawl [-s …] [--force]                     fetch only (agency pages are re-read at most weekly)
    tracker sx snapshot [--offline-geo]                   rebuild every expressway from stored documents
    tracker sx show <id>                                  one expressway / package: fields and every fact + source
    tracker sx status                                     agencies, expressways by status, coverage counts
"""

from __future__ import annotations

import json
from typing import Optional

import typer
from rich.console import Console

app = typer.Typer(add_completion=False, help="State-built expressways (UPEIDA, MSRDC, HSIIDC, ...).")
console = Console()


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


def _engine():
    from . import state_expressway_common as sc
    return sc.get_engine()


@app.command()
def run(source: list[str] = typer.Option(None, "--source", "-s", help="agency | pib | dipr | news (default: all)"),
        force: bool = typer.Option(False, help="Re-read agency pages even if read this week.")):
    """Crawl the state-expressway sources and rebuild the registry (snapshot + history)."""
    from . import state_expressway_run as sr
    res = sr.run(_engine(), source or None, force=force, log=_log)
    console.print_json(json.dumps({"status": res["status"], "snapshot": res["snapshot"]}, default=str))
    if res["status"] not in ("works", "partial"):
        raise typer.Exit(1)


@app.command()
def crawl(source: list[str] = typer.Option(None, "--source", "-s", help="agency | pib | dipr | news (default: all)"),
          force: bool = typer.Option(False, help="Re-read agency pages even if read this week.")):
    """Fetch agency pages / progress PDFs, PIB, Mahasamvad and news (no snapshot)."""
    from . import state_expressway_run as sr
    console.print_json(json.dumps(sr.crawl(_engine(), source or None, force=force, log=_log), default=str))


@app.command()
def snapshot(offline_geo: bool = typer.Option(False, help="Use only cached Overpass responses.")):
    """Rebuild every state expressway from stored documents; record versions + events for what changed."""
    from . import state_expressway_run as sr
    console.print_json(json.dumps(sr.snapshot(_engine(), offline_geo=offline_geo, log=_log), default=str))


@app.command()
def show(project_id: str = typer.Argument(..., help="registry id (upeida:…) or public id (upeida-…)")):
    """Resolved fields, status and every fact (with its source) of one state expressway or package."""
    from sqlalchemy import or_, select
    from .. import db
    from . import state_expressway_common as sc
    eng = _engine()
    with eng.connect() as conn:
        r = conn.execute(select(db.registry_projects).where(db.registry_projects.c.layer == sc.LAYER, or_(
            db.registry_projects.c.id == project_id, db.registry_projects.c.public_id == project_id))).mappings().first()
        if r is None:
            console.print(f"no state expressway {project_id}")
            raise typer.Exit(1)
        facts = conn.execute(select(sc.sx_facts).where(sc.sx_facts.c.project_key == r["id"])
                             .order_by(sc.sx_facts.c.tier, sc.sx_facts.c.as_of)).mappings().all()
    attrs = db.loads(r["attrs"], {}) or {}
    console.print(f"{r['public_id']}  {r['name']}  [{r['status_key']} / {attrs.get('stage')}]  {r['length_km']} km  "
                  f"₹{r['cost_cr']} cr ({attrs.get('cost_basis_key')})", markup=False)
    console.print(f"status rests on: {r['status_raw']}", markup=False)
    console.print(json.dumps(attrs.get("tracked"), indent=1, default=str, ensure_ascii=False), markup=False)
    for c in attrs.get("cost_comparisons") or []:
        console.print(f"  cost: {c['a']['cost_cr']} ({c['a']['basis_key']}) vs {c['b']['cost_cr']} ({c['b']['basis_key']}): "
                      f"{'comparable ' + str(c.get('pct')) + '%' if c['comparable'] else 'not comparable'}", markup=False)
    for f in facts:
        console.print(f"  {f['tier']:7} {f['as_of'] or '—':10} {f['field']:20} {f['value'][:60]:60} "
                      f"{'✓' if f['quote_verified'] else '·'} {(f['source_url'] or '')[:70]}", markup=False)


@app.command()
def status():
    """Agencies (usable or not), expressways and packages by status, and coverage counts."""
    from collections import Counter
    from sqlalchemy import select
    from .. import db
    from . import state_expressway_common as sc
    eng = _engine()
    cfg = sc.load_config()
    for a in sc.agencies(cfg).values():
        console.print(f"{a['key']:8} {'usable' if a.get('usable') else 'not used':9} {a['site']:40} {a.get('note', '')[:90]}",
                      markup=False)
    with eng.connect() as conn:
        rows = [db.loads(r.attrs, {}) | {"status": r.status_key, "agency": r.agency, "geom": bool(r.geometry),
                                          "cost": r.cost_cr, "km": r.length_km, "pct": r.physical_pct}
                for r in conn.execute(select(db.registry_projects).where(db.registry_projects.c.layer == sc.LAYER,
                                                                         db.registry_projects.c.present.is_(True)))]
    exp = [r for r in rows if r.get("kind") == "expressway"]
    console.print(f"{len(exp)} expressways, {len(rows) - len(exp)} packages", markup=False)
    console.print(f"by agency: {dict(Counter(r['agency'] for r in exp))}", markup=False)
    console.print(f"by status: {dict(Counter(r['status'] + ('/' + r['stage'] if r.get('stage') == 'proposed' else '') for r in exp))}",
                  markup=False)
    console.print(f"with length {sum(1 for r in exp if r['km'])}, cost {sum(1 for r in exp if r['cost'])}, "
                  f"progress {sum(1 for r in exp if r['pct'] is not None)}, geometry {sum(1 for r in exp if r['geom'])}",
                  markup=False)


def main(argv: Optional[list[str]] = None):  # pragma: no cover
    app(argv)
