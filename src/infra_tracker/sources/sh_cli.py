"""`tracker sh …` (state highways) and `tracker cr …` (city roads): one implementation, two layers.

    tracker sh run [--force] [-s wb|adb|agency]   crawl + snapshot + tender links (what the daily job runs)
    tracker sh crawl [-s …] [--force]             fetch only (each source re-read at most weekly)
    tracker sh snapshot [--offline-geo]           rebuild every row from stored documents
    tracker sh link                               link SH tenders in our tenders table to the rows
    tracker sh show <id>                          one row: fields, status, costs and every fact + source
    tracker sh status                             agencies, rows by state / status / kind, coverage, lender candidates
    (tracker cr … the same for city roads; its sources: -s agency)
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Optional

import typer
from rich.console import Console

console = Console()


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


def make_app(layer: str) -> typer.Typer:
    from . import sh_common as hc
    label = "state highways" if layer == hc.SH else "city roads"
    app = typer.Typer(add_completion=False, help=f"{label.capitalize()} (layer {layer}).")

    def eng():
        return hc.get_engine()

    @app.command()
    def run(source: list[str] = typer.Option(None, "--source", "-s", help="wb | adb | agency (default: all)"),
            force: bool = typer.Option(False, help="Re-read sources even if read this week.")):
        """Crawl, rebuild the registry (snapshot + history) and link tenders."""
        from . import sh_run
        res = sh_run.run(eng(), layer, source or None, force=force, log=_log)
        console.print_json(json.dumps({"status": res["status"], "snapshot": res["snapshot"], "tenders": res["tenders"]},
                                      default=str))
        if res["status"] not in ("works", "partial"):
            raise typer.Exit(1)

    @app.command()
    def crawl(source: list[str] = typer.Option(None, "--source", "-s", help="wb | adb | agency (default: all)"),
              force: bool = typer.Option(False, help="Re-read sources even if read this week.")):
        """Fetch lender records and agency pages (no snapshot)."""
        from . import sh_run
        console.print_json(json.dumps(sh_run.crawl(eng(), layer, source or None, force=force, log=_log), default=str))

    @app.command()
    def snapshot(offline_geo: bool = typer.Option(False, help="Use only cached Overpass responses.")):
        """Rebuild every row from stored documents; record versions + events for what changed."""
        from . import sh_run
        console.print_json(json.dumps(sh_run.snapshot(eng(), layer, offline_geo=offline_geo, log=_log), default=str))

    @app.command()
    def link():
        """Link tenders that name a state highway (or the row's agency and work) to the rows."""
        from . import sh_run
        console.print_json(json.dumps(sh_run.link(eng(), layer, log=_log), default=str))

    @app.command()
    def show(project_id: str = typer.Argument(..., help="registry id (kship:…) or public id (kship-…)")):
        """Resolved fields, status and every fact (with its source) of one row."""
        from sqlalchemy import or_, select
        from .. import db
        e = eng()
        with e.connect() as conn:
            r = conn.execute(select(db.registry_projects).where(db.registry_projects.c.layer == layer, or_(
                db.registry_projects.c.id == project_id, db.registry_projects.c.public_id == project_id))).mappings().first()
            if r is None:
                console.print(f"no {label} row {project_id}")
                raise typer.Exit(1)
            facts = conn.execute(select(hc.sh_facts).where(hc.sh_facts.c.layer == layer, hc.sh_facts.c.project_key == r["id"])
                                 .order_by(hc.sh_facts.c.tier, hc.sh_facts.c.field)).mappings().all()
        a = db.loads(r["attrs"], {}) or {}
        console.print(f"{r['public_id']}  {r['name']}  [{a.get('kind')} · {r['status_key']} / {a.get('stage')}]  "
                      f"{r['length_km']} km  ₹{r['cost_cr']} cr ({a.get('cost_basis_key')})", markup=False)
        console.print(f"status rests on: {r['status_raw']}", markup=False)
        console.print(json.dumps(a.get("tracked"), indent=1, default=str, ensure_ascii=False), markup=False)
        if a.get("lender"):
            console.print(f"lender: {json.dumps(a['lender'], default=str)}", markup=False)
        for c in a.get("cost_comparisons") or []:
            console.print(f"  cost: {c['a']['cost_cr']} ({c['a']['basis_key']}/{c['a']['kind']}) vs {c['b']['cost_cr']} "
                          f"({c['b']['basis_key']}/{c['b']['kind']}): "
                          f"{'comparable ' + str(c.get('pct')) + '%' if c['comparable'] else 'not comparable'}", markup=False)
        for f in facts:
            console.print(f"  {f['tier']:7} {f['as_of'] or '—':10} {f['field']:20} {f['value'][:60]:60} "
                          f"{'✓' if f['quote_verified'] else '·'} {(f['source_url'] or '')[:70]}", markup=False)

    @app.command()
    def status():
        """Agencies (read or not, why), rows by state / kind / status, coverage, lender candidates not configured."""
        from sqlalchemy import select
        from .. import db
        e = eng()
        cfg = hc.load_config(layer)
        for a in hc.agencies(cfg).values():
            console.print(f"{a['key']:8} {'read' if a.get('usable') else 'not read':9} {a.get('state') or a.get('city') or '':18} "
                          f"{a['site'][:42]:42} {a.get('note', '')[:80]}", markup=False)
        with e.connect() as conn:
            rows = [db.loads(r.attrs, {}) | {"status": r.status_key, "agency": r.agency, "geom": bool(r.geometry),
                                              "cost": r.cost_cr, "states": db.loads(r.states, [])}
                    for r in conn.execute(select(db.registry_projects).where(db.registry_projects.c.layer == layer,
                                                                             db.registry_projects.c.present.is_(True)))]
            cands = {k: hc.get_state(conn, k, []) for k in ("wb_candidates", "adb_candidates")}
            nl = conn.execute(select(hc.sh_tender_links.c.status, hc.sh_tender_links.c.registry_id).where(
                hc.sh_tender_links.c.layer == layer)).fetchall()
        console.print(f"{len(rows)} rows: {dict(Counter(r.get('kind') for r in rows))}", markup=False)
        console.print(f"by status: {dict(Counter(r['status'] for r in rows))}", markup=False)
        by_state = Counter(s for r in rows for s in (r['states'] or ['?'])[:1])
        console.print(f"by state: {dict(by_state.most_common())}", markup=False)
        console.print(f"with cost {sum(1 for r in rows if r['cost'])}, line {sum(1 for r in rows if r['geom'])}; "
                      f"tender links: {dict(Counter(s for s, _ in nl))} on {len({r for s, r in nl if s == 'accepted'})} rows",
                      markup=False)
        for k, v in cands.items():
            if v:
                console.print(f"{k} (not in config): " + "; ".join(f"{c['id']} {c['name'][:50]} ({c.get('status')})" for c in v[:25]),
                              markup=False)

    return app


def main(argv: Optional[list[str]] = None):  # pragma: no cover
    from . import sh_common as hc
    make_app(hc.SH)(argv)
