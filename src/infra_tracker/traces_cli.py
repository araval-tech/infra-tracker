"""`tracker traces …`: traced lines for every project (route_traces.py).

    tracker traces run [--only rail ...]   trace every project without a line of its own; store kept lines and
                                           rejects with their reasons (route_traces table); ~2 minutes
    tracker traces status                  per group: traced, rejected by the checks, not traced and why
    tracker traces rejects [--group g]     every trace the checks rejected, with its reason
    tracker traces show <id>               one project's stored result
"""
from __future__ import annotations

import json
from collections import Counter
from typing import Optional

import typer
from rich.console import Console

app = typer.Typer(add_completion=False, help="Traced lines for every project (route_traces.py).")
console = Console()


def _log(msg: str) -> None:
    console.print(msg, highlight=False, markup=False)


def _engine():
    from . import db
    return db.get_engine()


@app.command("run")
def run_cmd(only: Optional[list[str]] = typer.Option(None, "--only", help="nhai | morth | nhidcl | rail | sx (repeat)"),
            context: Optional[str] = typer.Option(None, "--context", help="the national context file (default "
                                                                          "data/osm/national/context.json.gz)")):
    """Trace every project that has no line of its own and store the results (the daily run's `traces` step)."""
    from pathlib import Path
    from . import route_traces as RT
    res = RT.run(_engine(), context_path=Path(context) if context else None, only=set(only) if only else None,
                 log=_log)
    if res.get("state") == "no_context":
        raise typer.Exit(0)


def _rows():
    from . import route_traces as RT
    eng = _engine()
    RT.ensure_tables(eng)
    with eng.connect() as conn:
        return RT.stored(conn)


@app.command("status")
def status_cmd():
    """Per group: traced (by basis), rejected by the checks, not traced (by stage)."""
    rows = _rows()
    if not rows:
        _log("traces: none stored (tracker traces run)")
        return
    made = max((r.get("made_at") or "") for r in rows.values())
    _log(f"traces of {made} (context {next(iter(rows.values())).get('context')})")
    for g in sorted({r["grp"] for r in rows.values()}):
        xs = [r for r in rows.values() if r["grp"] == g]
        ok = [r for r in xs if r["ok"]]
        _log(f"  {g:7} tried {len(xs):4}  traced {len(ok):4} {dict(Counter(r['basis'] for r in ok))}  "
             f"rejected by the checks {sum(1 for r in xs if r['stage'] == 'check'):3}  "
             f"not traced {dict(Counter(r['stage'] for r in xs if not r['ok'] and r['stage'] != 'check'))}")


@app.command("rejects")
def rejects_cmd(group: Optional[str] = typer.Option(None, "--group"), as_json: bool = typer.Option(False, "--json")):
    """Every line the checks rejected (length, ends, jumps, zigzag), with its reason."""
    rows = [r for r in _rows().values() if r["stage"] == "check" and (not group or r["grp"] == group)]
    rows.sort(key=lambda r: (r["grp"], r["public_id"]))
    if as_json:
        print(json.dumps([{k: r[k] for k in ("grp", "public_id", "reason", "official_km")} for r in rows], indent=1,
                         ensure_ascii=False))
        return
    for r in rows:
        _log(f"{r['grp']:7} {r['public_id'][:60]:60} {r['reason']}")
    _log(f"{len(rows)} rejected")


@app.command("show")
def show_cmd(pid: str):
    """One project's stored result (by public id or registry id)."""
    for r in _rows().values():
        if pid in (r["public_id"], r["registry_id"]):
            g = r.pop("geometry")
            r["geometry"] = f"{g['type']} ({sum(len(c) for c in ([g['coordinates']] if g['type'] == 'LineString' else g['coordinates']))} points)" if g else None
            _log(json.dumps(r, indent=1, ensure_ascii=False, default=str))
            return
    _log(f"{pid}: no stored trace")
    raise typer.Exit(1)
