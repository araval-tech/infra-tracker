"""tracker corridors osm-extract | draw | national-context | route-pictures: estimated alignments for tendered lines
(corridor_osm.py, corridor_draw.py) and the highway and rail pictures (picture_context.py, route_pictures.py).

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


@app.command("city-picture")
def city_picture_cmd(system: str = typer.Argument(..., help="a metro system id of config/metro.toml"),
                     area: str = typer.Option(..., help="the OpenStreetMap area file for the roads (data/osm/<area>.json.gz)"),
                     title: Optional[str] = typer.Option(None, help="picture title"),
                     export_dir: Path = typer.Option(config.CITIZEN_OUT, help="the citizen export (existing lines)"),
                     out: Optional[Path] = typer.Option(None, help="PNG to write (default data/corridors/check/city-<system>.png)")):
    """One owner-check picture of every drawn line of a system, from all data/corridors/*.geojson files."""
    import copy
    import tomllib
    from collections import Counter
    from . import corridor_draw as D, corridor_lines as L, corridor_osm as O, corridor_pictures as Pic
    cat = tomllib.loads((config.REPO_ROOT / "config" / "metro.toml").read_text(encoding="utf-8"))
    lines = {l["id"] for l in cat.get("line", []) if l.get("system") == system}
    feats = []
    for p in sorted(L.CORRIDOR_DIR.glob("*.geojson")):
        if p.name.endswith("-official.geojson"):
            continue
        for f in D.json.loads(p.read_text(encoding="utf-8")).get("features") or []:
            if (f.get("properties") or {}).get("metro_line") in lines and f.get("geometry"):
                feats.append(copy.deepcopy(f))
    if not feats:
        raise typer.BadParameter(f"no drawn line of {system} in {L.CORRIDOR_DIR}")
    per_corridor = Counter(f["properties"].get("corridor") for f in feats)
    for i, f in enumerate(feats):  # the city picture numbers its lines 1..n (keys to its legend)
        pr = f["properties"]
        alone = per_corridor[pr.get("corridor")] == 1
        pr["package"] = i + 1
        pr["name"] = pr.get("corridor_name") if alone else f"{pr.get('corridor_name')}: {pr.get('name') or ''}"
        pr["corridor"] = "all"
    fc = {"type": "FeatureCollection", "attribution": D.ATTRIBUTION, "features": feats}
    lines_xy, stations = Pic.metro_layer(export_dir, system)
    svg = Pic.picture(fc, O.load(area), lines_xy, stations, title=title or f"{system}: drawn lines")
    dest = out or (L.CORRIDOR_DIR / "check" / f"city-{system}.png")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.with_suffix(".svg").write_text(svg, encoding="utf-8")
    typer.echo(f"picture {dest if Pic.svg_to_png(svg, dest) else dest.with_suffix('.svg')}")


@app.command("osm-candidates")
def osm_candidates_cmd(area: str = typer.Argument(..., help="an area of corridor_osm.CITY_AREAS / AREAS"),
                       all_kinds: bool = typer.Option(False, "--all", help="running lines too (default: being built / proposed)")):
    """The metro scan's ways in an area, grouped by name: kind, length on one track, way ids (for a spec's osm_ways)."""
    from collections import defaultdict
    from . import corridor_draw as D, corridor_osm as O
    box = O.CITY_AREAS.get(area) or O.AREAS.get(area)
    if not box:
        raise typer.BadParameter(f"unknown area {area!r}")
    w, s_, e, n = box
    metro = O.load_metro()
    groups = defaultdict(list)
    for way in metro["ways"]:
        c = way["coords"]
        if len(c) < 2 or not any(w <= x <= e and s_ <= y <= n for x, y in c):
            continue
        t = way["tags"]
        if not all_kinds and t.get("railway") in ("subway", "light_rail", "monorail", "rail"):
            continue
        groups[(t.get("railway"), t.get("construction") or t.get("proposed") or "", t.get("name") or t.get("network") or "")].append(way)
    for (rw, kind, name), ws in sorted(groups.items(), key=lambda kv: -sum(D.line_km(x["coords"]) for x in kv[1])):
        one = D.drop_parallel([x["coords"] for x in ws])
        typer.echo(f"{sum(D.line_km(x) for x in one):6.2f} km on one track ({len(ws)} ways) {rw}/{kind} {name!r}: "
                   f"{[x['id'] for x in ws]}")
    for r in metro["relations"]:
        ids = set(r["ways"])
        if any(x["id"] in ids for x in metro["ways"] if any(w <= c[0] <= e and s_ <= c[1] <= n for c in x["coords"][:1])):
            typer.echo(f"relation {r['id']}: {r['tags']}")


@app.command("osm-metro")
def osm_metro_cmd(pbf: Path = typer.Argument(..., help="a country / state extract (*.osm.pbf), read in place")):
    """Every metro / light-rail / monorail / RRTS way, route and station in the extract (built, being built or
    proposed) -> data/osm/metro-<extract>.json.gz; spec packages take lines from it with `osm_ways`."""
    from . import corridor_osm as O
    res = O.extract_metro(pbf, log=lambda m: typer.echo(m, err=True))
    typer.echo(f"{res['out']}: {res['ways']} ways, {res['relations']} route relations, {res['stations']} stations")


@app.command("cad-alignment")
def cad_alignment_cmd(dxf: Path = typer.Argument(..., help="a Civil 3D plan as DXF (LibreDWG dwg2dxf), git-ignored"),
                      out: Path = typer.Argument(..., help="the official line to write (data/corridors/*-official.geojson)"),
                      box: str = typer.Option(..., help="x0,y0,x1,y1 of the plan in the drawing's model space"),
                      drawing: str = typer.Option(..., help="the drawing's file name as the agency issued it"),
                      source: str = typer.Option(..., help="the spec's [[sources]] id of where the agency published it"),
                      area: str = typer.Option("ahmedabad", help="the OpenStreetMap area file for the datum check"),
                      zone: int = typer.Option(43, help="UTM zone (north) of the curve table's coordinates")):
    """A centre line from a drawing that is not in map coordinates but labels its chainage ticks and gives a curve
    table in UTM (corridor_cad.alignment_from_ticks): coordinates only, with the fit and a datum check against
    OpenStreetMap's roads (needs ezdxf: uv run --frozen --group cad ...)."""
    import json
    from . import corridor_cad as C, corridor_draw as D, corridor_osm as O
    x0, y0, x1, y1 = (float(v) for v in box.split(","))
    a = C.alignment_from_ticks(dxf, (x0, y0, x1, y1), zone=zone)
    line = a["line"]
    lons, lats = [p[0] for p in line], [p[1] for p in line]
    bb = (min(lons) - 0.01, min(lats) - 0.01, max(lons) + 0.01, max(lats) + 0.01)
    try:
        osm = O.load(area)
        roads = [[(nd[1], nd[2]) for nd in r["nodes"]] for r in osm["roads"]
                 if r["hw"] in ("trunk", "primary", "secondary", "tertiary", "residential", "unclassified")
                 and any(bb[0] <= nd[1] <= bb[2] and bb[1] <= nd[2] <= bb[3] for nd in r["nodes"])]
        datum = C.datum_check([line], roads, lambda x, y: (x, y), max_m=15.0, step=25.0)
    except FileNotFoundError:
        datum = None
    props = {"drawing": drawing, "source": source, "crs": f"WGS84 / UTM {zone}N (the curve table's E, N)",
             "ch_start_m": a["ch_start_m"], "ch_end_m": a["ch_end_m"], "length_km": round(D.line_km(line), 3),
             "fit": a["fit"], "worst_label_tick_m": a["worst_label_tick_m"],
             "datum_check": {"against": "OpenStreetMap road centre lines within 15 m", **(datum or {})},
             "chainage_labels": a["chainage_labels"],
             "how": "chainage ticks every 10 m fitted to the curve table's tangent points (rotation, scale, shift); "
                    "coordinates only, the drawing is not republished"}
    fc = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": props,
                                                     "geometry": {"type": "LineString", "coordinates": line}}]}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(fc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    typer.echo(f"wrote {out}: {props['length_km']} km, ch {a['ch_start_m']:g} to {a['ch_end_m']:g} m, fit {a['fit']}, "
               f"datum {datum}, {len(a['chainage_labels'])} chainage labels")


@app.command("context")
def context_cmd(specs: list[Path] = typer.Argument(..., help="corridor specs drawn package by package (corridor_draw)")):
    """The street context (style v2) of each metro line of a spec drawn package by package (Ahmedabad Phase 3) from
    its committed drawing, the OpenStreetMap area file, the basemap and the metro scan -> data/corridors/context/.
    A spec mapped station by station writes its own with `draw`."""
    import json
    from . import corridor_basemap as B, corridor_draw as D, corridor_mapped as M, corridor_osm as O
    metro = O.load_metro()
    for spec in specs:
        sp = D.load_spec(spec)
        fc = json.loads((config.REPO_ROOT / sp["out"]).read_text(encoding="utf-8"))
        area = O.load(sp["area"])
        by: dict[str, list] = {}
        for f in fc["features"]:
            pr = f.get("properties") or {}
            if pr.get("metro_line") and f["geometry"]["type"] == "LineString" and pr.get("feature") in (None, "segment"):
                by.setdefault(pr["metro_line"], []).extend(f["geometry"]["coordinates"])
        for ml, coords in by.items():
            bm = B.load(ml)
            if not bm:
                typer.echo(f"{ml}: no basemap (tracker corridors basemap {spec}): skipped", err=True)
                continue
            out = M.write_context(ml, M.context(coords, area, basemap=bm, metro=metro))
            typer.echo(f"{ml}: {out} ({out.stat().st_size // 1024} KB)")


@app.command("pictures-v2")
def pictures_v2_cmd(spec: Path = typer.Argument(..., help="a mapped spec (config/corridor_drawings/*.toml)"),
                    package: list[str] = typer.Option([], "--package", "-p", help="package codes (none: every one)"),
                    out: Path = typer.Option(config.REPO_ROOT / "data" / "corridors" / "check" / "style-v2")):
    """Style v2 pictures (corridor_style2) of a drawn spec's packages, from its committed drawing and street context,
    for review (the citizen export renders the published lines' pictures itself: metro/pictures/); a line with no
    package gets one picture of the whole line."""
    import json
    from . import corridor_draw as D
    from . import corridor_style2 as S2
    sp = D.load_spec(spec)
    fc = json.loads((config.REPO_ROOT / sp["out"]).read_text(encoding="utf-8"))
    if sp.get("method") != "stations":
        fc = S2.from_drawn(fc)
    for line in fc["lines"]:
        ml = line.get("metro_line")
        ctx_path = config.REPO_ROOT / "data" / "corridors" / "context" / f"{ml}.json"
        if not ml or not ctx_path.exists():
            continue
        codes = [f["properties"]["code"] for f in fc["features"] if f["properties"].get("feature") == "package"
                 and f["properties"].get("line") == line["id"]]
        if not codes and not package:
            codes = [None]      # no package: the whole line
        codes = [c for c in codes if not package or (c and c.lower() in {x.lower() for x in package})]
        if not codes:
            continue
        ctx = json.loads(ctx_path.read_text(encoding="utf-8"))
        # several lines of one metro line (a phase of reaches): one file name per line
        name = ml if sum(1 for x in fc["lines"] if x.get("metro_line") == ml) == 1 else f"{ml}-{line['id']}"
        for made in S2.render(fc, ctx, line["id"], name, out, codes):
            typer.echo(str(made))


@app.command("basemap")
def basemap_cmd(specs: list[Path] = typer.Argument(..., help="mapped specs (config/corridor_drawings/*.toml)"),
                pbf: Path = typer.Option(Path.home() / "Downloads" / "india-261208.osm.pbf",
                                         help="the country extract (*.osm.pbf), read in place")):
    """A street map around every mapped line of the specs (roads to residential streets, parks, water, landmarks,
    local-language names) -> data/osm/basemap/<metro line>.json.gz; `draw` then writes the richer street context."""
    from . import corridor_basemap as B
    boxes = B.boxes_of(specs)
    for name, p in B.extract(pbf, boxes, log=lambda m: typer.echo(m, err=True)).items():
        typer.echo(f"{name}: {p}")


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
    if sp.get("method") == "stations":     # a line mapped station by station (corridor_mapped.py)
        from . import corridor_mapped as M
        res = M.run(spec, log=typer.echo)
        if out:
            D.write(res["fc"], out)
        typer.echo(f"wrote {out or res['out']}")
        for s in res["fc"]["lines"]:
            typer.echo(f"{'#':>2}  {'station':28} {'confidence':10} {'km':>7}  position")
            for st in s["stations"]:
                km = "-" if st["chainage_km"] is None else f"{st['chainage_km']:.3f}"
                n = "end" if st.get("role") == "end" else st["order"]
                typer.echo(f"{n:>2}  {st['name']:28} {st['confidence']:10} {km:>7}  {st['position_source']}")
            for c in s["chainage_checks"]:
                typer.echo(f"chainage {c['what']}: official km {c['official_km']}, drawn km {c['drawn_km']} "
                           f"({c['diff_km']:+.3f})" + (f" [{c['note']}]" if c.get("note") else ""))
        for f in res["fc"]["features"]:
            pr = f["properties"]
            if pr["feature"] == "package":
                typer.echo(f"package {pr['code']}: {pr['from_name']} (km {pr['from_km']}) – {pr['to_name']} "
                           f"(km {pr['to_km']}): drawn {pr['drawn_km']} km, record {pr.get('record_km')} km; "
                           f"stations {', '.join(pr['stations'])}")
        if not no_png:
            from . import corridor_pictures as Pic
            pd = png_dir or (config.REPO_ROOT / sp.get("png_dir", "data/corridors/check"))
            for p in Pic.render_mapped(res["fc"], O.load(sp["area"]), pd, sp.get("title") or sp["id"]):
                typer.echo(f"picture {p}")
        return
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
        typer.echo(f"{r['package']:>3}  {r['tender_km'] or '-':>9}  {r['drawn_km']:>8.2f}  {off:>7} {flag:4} "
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


@app.command("propose")
def propose_cmd(area: str = typer.Argument(..., help="an area of corridor_osm.CITY_AREAS / AREAS"),
                names: str = typer.Argument(..., help="the official station list in order, separated by ';'"),
                bbox: Optional[str] = typer.Option(None, help="west,south,east,north (default: the area's box)")):
    """Draft a station-by-station spec: the OpenStreetMap station node or place each official name matches, and the
    ways that pass them (whatever their railway tag). For a person to check (corridor_mapped.propose)."""
    from . import corridor_mapped as M, corridor_osm as O
    box = tuple(float(x) for x in bbox.split(",")) if bbox else (O.CITY_AREAS.get(area) or O.AREAS.get(area))
    res = M.propose([x.strip() for x in names.split(";") if x.strip()], O.load_metro(), M.area_points(area), box)
    for r in res["stations"]:
        if r.get("osm"):
            how = f'osm = "{r["osm"]}"   # {r["kind"]} “{r["osm_name"]}” (match {r["score"]})'
        elif r.get("near"):
            how = f'near = "{r["near"]}"   # “{r["near_name"]}” {r["near_tag"]}'
        else:
            how = "between = true"
        typer.echo(f'  {{ name = "{r["name"]}", source = [], {how.split("   #")[0]} }},   #{how.split("   #")[1] if "   #" in how else ""}')
    typer.echo("ways: " + ", ".join(f"{w['id']} ({w['railway']}, {w['km']} km, {w['hits']} stations"
                                    f"{', tunnel' if w['tunnel'] else ''}{', ' + w['name'] if w['name'] else ''})"
                                    for w in res["ways"]))


@app.command("national-context")
def national_context_cmd(pbf: Path = typer.Argument(..., help="the country extract (*.osm.pbf) on disk"),
                         out: Optional[Path] = typer.Option(None, help="file to write (default data/osm/national/context.json.gz)")):
    """The country's OpenStreetMap context for the highway and rail pictures (picture_context.py; ~3 minutes)."""
    from . import picture_context as PC
    res = PC.extract(pbf, out)
    typer.echo(f"{res['out']}: {res['places']} places, {res['roads']} roads, {res['rail_edges']} railway edges, "
               f"{res['stations']} stations, {res['bytes'] / 1e6:.1f} MB")


@app.command("route-pictures")
def route_pictures_cmd(ids: list[str] = typer.Argument(None, help="card ids (projects/ or rail/projects/); none: all"),
                       export_dir: Path = typer.Option(config.CITIZEN_OUT, help="the citizen export to read"),
                       out: Path = typer.Option(config.DATA_DIR / "corridors" / "check" / "route-pictures",
                                                help="folder for the PNGs (the export is not written)")):
    """Owner-check copies of the highway, corridor and rail pictures (route_pictures.py) from an existing export,
    without writing the export: what the next citizen export will attach."""
    import json
    from . import route_pictures as RP
    files = {}
    for sub in ("projects", "rail/projects"):
        for f in sorted((export_dir / sub).glob("*.json")):
            files[f"{sub}/{f.name}"] = json.loads(f.read_text(encoding="utf-8"))
    stats = RP.attach(files, only=set(ids) if ids else None, log=typer.echo)
    out.mkdir(parents=True, exist_ok=True)
    n = 0
    for rel, v in files.items():
        if rel.endswith(".png"):
            (out / Path(rel).name).write_bytes(v)
            n += 1
    typer.echo(f"{n} pictures in {out}: {stats}")
