"""tracker corridors osm-extract | draw: estimated alignments for tendered lines (corridor_osm.py, corridor_draw.py).

    uv run --frozen tracker corridors osm-extract data/osm/gujarat-latest.osm.pbf --area ahmedabad
    uv run --frozen tracker corridors draw config/corridor_drawings/ahmedabad-phase3.toml
    uv run --frozen --group cad tracker corridors cad-extract config/corridor_drawings/ahmedabad-phase3.toml

No network: the OpenStreetMap extract is downloaded by hand (see corridor_osm.py) and read from disk.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer

from . import config

app = typer.Typer(add_completion=False, help="Corridor drawing: estimated alignments from official station names.")


@app.command("osm-extract")
def osm_extract_cmd(pbf: Path = typer.Argument(..., help="an OpenStreetMap extract (*.osm.pbf) on disk"),
                    area: str = typer.Option("ahmedabad", help="an area of corridor_osm.AREAS"),
                    bbox: Optional[str] = typer.Option(None, help="west,south,east,north instead of the area's box")):
    """Keep one area's roads, railways and named points from the extract (data/osm/<area>.json.gz)."""
    from . import corridor_osm as O
    box = tuple(float(x) for x in bbox.split(",")) if bbox else None
    if box is None and area not in O.AREAS:
        raise typer.BadParameter(f"unknown area {area!r}: give --bbox")
    res = O.extract(pbf, area, bbox=box)
    typer.echo(f"{res['out']}: {res['roads']} roads, {res['points']} named points (sha256 {res['sha256'][:12]})")


@app.command("cad-extract")
def cad_extract_cmd(spec: Path = typer.Argument(..., help="a corridor spec with [[official]] drawings"),
                    out: Optional[Path] = typer.Option(None, help="GeoJSON to write (default: the spec's official_out)")):
    """Take the track centre lines and stations from GMRC's CAD drawings (DXF) into data/corridors/<id>-official.geojson
    (needs ezdxf: uv run --frozen --group cad ...)."""
    from . import corridor_cad as C, corridor_draw as D, corridor_osm as O
    sp = D.load_spec(spec)
    try:
        osm = O.load(sp["area"])
    except FileNotFoundError:
        osm = None
        typer.echo("warning: no OpenStreetMap extract: datum check skipped", err=True)
    fc = C.extract(sp, osm)
    dest = out or C.official_path(sp)
    D.write(fc, dest)
    typer.echo(f"wrote {dest}")
    for f in fc["features"]:
        p = f["properties"]
        dc = "; ".join(f"{k}: median {v.get('median_m')} m, offset E {v.get('mean_offset_east_m')} N "
                       f"{v.get('mean_offset_north_m')} m" for k, v in p["datum_check"].items()) or "no check"
        typer.echo(f"package {p['package']}: {p['length_km']} km, {len(p['stations'])} stations, {p['drawing']} ({dc})")


@app.command("draw")
def draw_cmd(spec: Path = typer.Argument(..., help="a corridor spec (config/corridor_drawings/*.toml)"),
             export_dir: Path = typer.Option(config.CITIZEN_OUT, help="the citizen export (our metro stations, lines)"),
             out: Optional[Path] = typer.Option(None, help="GeoJSON to write (default: the spec's `out`)"),
             png_dir: Optional[Path] = typer.Option(None, help="owner-check pictures (default: the spec's png_dir)"),
             no_png: bool = typer.Option(False, "--no-png", help="write the GeoJSON only")):
    """Place the spec's stations, join them along roads, check lengths, write the GeoJSON and the check pictures."""
    from . import corridor_draw as D, corridor_osm as O
    sp = D.load_spec(spec)
    osm = O.load(sp["area"])
    existing = D.existing_stations(export_dir, sp.get("system"))
    if not existing:
        typer.echo(f"warning: no existing stations read from {export_dir}/geo/metro-stations.geojson", err=True)
    fc, _drawn = D.build(sp, osm, existing)
    dest = out or (config.REPO_ROOT / sp["out"])
    D.write(fc, dest)
    typer.echo(f"wrote {dest}")
    typer.echo(f"{'pkg':>3}  {'tender km':>9}  {'drawn km':>8}  {'off':>7}  placed  low-confidence / not placed")
    for r in D.summary_rows(fc):
        off = "" if r["off_pct"] is None else f"{r['off_pct']:+.1f}%"
        flag = "" if r["length_ok"] is None else ("ok" if r["length_ok"] else "OVER")
        typer.echo(f"{r['package']:>3}  {r['tender_km']:>9g}  {r['drawn_km']:>8.2f}  {off:>7} {flag:4} "
                   f"{r['placed']}/{r['points']}  low: {', '.join(r['low_confidence']) or '-'}; "
                   f"not placed: {', '.join(r['unplaced']) or '-'}")
    for c in fc["checks"]:
        off = "" if c.get("off_pct") is None else f"{c['off_pct']:+.1f}%"
        typer.echo(f"check {c['from']} → {c['to']}: official {c['official_km']} km, drawn {c.get('drawn_km')} km {off}"
                   + (f" ({c['note']})" if c.get("note") else ""))
    if not no_png:
        from . import corridor_pictures as Pic
        pd = png_dir or (config.REPO_ROOT / sp.get("png_dir", "data/corridors/check"))
        for p in Pic.render_all(fc, osm, export_dir, sp.get("system"), pd, sp.get("title") or sp["id"]):
            typer.echo(f"picture {p}")
