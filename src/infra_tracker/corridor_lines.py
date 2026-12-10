"""Corridor drawings as metro line routes: what the metro registry and the site's line pages take from
data/corridors/*.geojson (written by `tracker corridors draw`).

A drawn package whose feature names its line (`metro_line`) gives that line a route where OpenStreetMap has none (or
has only works, and the drawing is the agency's own): the parts from the agency's tender drawings (`estimated:
false`) and the parts we estimated from the stations it names, kept apart so a page can draw the first solid and the
second dashed (and, apart, lines taken as OpenStreetMap contributors propose them: dashed too), and the drawing's
stations (name, position, confidence). The registry stores the route with source
"corridor" (route status "corridor"); the export's line card carries the two kinds of parts in map.route.corridor.

A line mapped station by station also replaces an OpenStreetMap route when its drawing passes the length check and
covers more of the line than the route does (owner's rule, 9 December 2026: typically a route of the open stretch
only), or when the route is far off the official length the drawing passes (a loop line's route out and back); the
route stays as the open stretch (map.route.corridor.open), drawn as open.

A spec (config/corridor_drawings/*.toml) with `publish = false`, or one of its lines with `publish = false`, is held
back: its drawing stays on disk and in the check pictures, but no line takes it as its route until it is redone and
the flag is lifted.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import config

CORRIDOR_DIR = config.REPO_ROOT / "data" / "corridors"
SPEC_DIR = config.REPO_ROOT / "config" / "corridor_drawings"
SOURCE = "corridor"


def held_back(spec_dir: Path | None = None) -> tuple[set[str], set[str]]:
    """(file names, metro line ids) the specs hold back from the site (`publish = false` on the spec or a line)."""
    import tomllib
    import os
    files: set[str] = set()
    lines: set[str] = set()
    # a local review build may show held specs by id (TRACKER_CORRIDOR_PREVIEW=delhi-metro-lines,...): screenshots
    # for the owner before the flag is lifted; never set where the site is built
    preview = {x.strip() for x in os.environ.get("TRACKER_CORRIDOR_PREVIEW", "").split(",") if x.strip()}
    d = Path(spec_dir or SPEC_DIR)
    for p in sorted(d.glob("*.toml")) if d.exists() else []:
        spec = tomllib.loads(p.read_text(encoding="utf-8"))
        if spec.get("id") in preview:
            continue
        if spec.get("publish", True) is False and spec.get("out"):
            files.add(Path(spec["out"]).name)
        for line in spec.get("lines") or []:
            if line.get("publish", True) is False and line.get("metro_line"):
                lines.add(line["metro_line"])
    return files, lines


def _km(coords) -> float:
    from .corridor_draw import km_between
    return sum(km_between(a, b) for a, b in zip(coords, coords[1:]))


def load(directory: Path | None = None, spec_dir: Path | None = None) -> dict[str, dict]:
    """{metro line id: {official [parts], estimate [parts], stations [...], agency, files [...], sources [...],
    length_km, official_km}} from every corridor file (the *-official.geojson extracts are inputs, not routes), less
    what the specs hold back (held_back: those in spec_dir, by default config/corridor_drawings when reading the
    default directory)."""
    d = Path(directory or CORRIDOR_DIR)
    out: dict[str, dict] = {}
    if not d.exists():
        return out
    files, lines = held_back(spec_dir) if (spec_dir or directory is None) else (set(), set())
    for p in sorted(d.glob("*.geojson")):
        if p.name.endswith("-official.geojson") or p.name in files:
            continue
        fc = json.loads(p.read_text(encoding="utf-8"))
        # a mapped line's length check (corridor_mapped.py: "ok" | "fail" | None when no official length is held) and
        # official length; a metro line drawn in several reaches (one spec line each) passes only if every reach does
        checks: dict = {}
        officials: dict = {}
        for x in fc.get("lines") or []:
            ml = x.get("metro_line")
            if not ml:
                continue
            checks.setdefault(ml, []).append(x.get("check"))
            if x.get("official_km"):
                officials[ml] = round(officials.get(ml, 0.0) + float(x["official_km"]), 3)
        checks = {ml: "fail" if "fail" in cs else "ok" if "ok" in cs else None for ml, cs in checks.items()}
        for f in fc.get("features") or []:
            pr = f.get("properties") or {}
            lid, g = pr.get("metro_line"), f.get("geometry")
            if not lid or lid in lines or not g or not g.get("coordinates"):
                continue
            if pr.get("feature"):           # a line mapped station by station (corridor_mapped.py)
                c = out.setdefault(lid, _blank(pr))
                _mapped(c, pr, g, p)
                c["check"] = checks.get(lid)
                c["line_official_km"] = officials.get(lid)
                continue
            parts = [g["coordinates"]] if g["type"] == "LineString" else list(g["coordinates"])
            c = out.setdefault(lid, _blank(pr))
            kind = "official" if not pr.get("estimated", True) else "osm" if pr.get("basis") == "osm" else "estimate"
            c[kind].extend(parts)
            rel = str(p.relative_to(config.REPO_ROOT)) if p.is_relative_to(config.REPO_ROOT) else str(p)
            if rel not in c["files"]:
                c["files"].append(rel)
            if kind != "estimate" and pr.get("source") and pr["source"] not in c["sources"]:
                c["sources"].append(pr["source"])
            c["packages"].append({"package": pr.get("package"), "estimated": pr.get("estimated", True),
                                  "drawn_km": pr.get("drawn_km"), "tender_km": pr.get("tender_km")})
            seen = {s["name"] for s in c["stations"]}
            for s in pr.get("stations") or []:
                if s.get("placed") and s.get("role", "station") == "station" and s["name"] not in seen:
                    seen.add(s["name"])
                    c["stations"].append({"name": s["name"], "lon": s["lon"], "lat": s["lat"],
                                          "confidence": s.get("confidence")})
    for c in out.values():
        c["official_km"] = round(sum(_km(x) for x in c["official"]), 2)
        c["length_km"] = round(c["official_km"] + sum(_km(x) for x in c["estimate"] + c["osm"] + c["track"]), 2)
        c["stations"].sort(key=lambda x: x.get("order") or 0)
    return out


def _blank(pr: dict) -> dict:
    return {"official": [], "estimate": [], "osm": [], "track": [], "stations": [], "agency": pr.get("agency"),
            "files": [], "sources": [], "packages": [], "marks": [], "mapped": False}


def _rel(p: Path) -> str:
    return str(p.relative_to(config.REPO_ROOT)) if p.is_relative_to(config.REPO_ROOT) else str(p)


def _mapped(c: dict, pr: dict, g: dict, path: Path) -> None:
    """One feature of a station-by-station drawing: a piece of line (by kind), a station, a mark or a package."""
    c["mapped"] = True
    if _rel(path) not in c["files"]:
        c["files"].append(_rel(path))
    kind = pr["feature"]
    if kind == "segment":
        k = pr.get("kind")
        c[{"official": "official", "track": "track", "osm": "osm"}.get(k, "estimate")].append(g["coordinates"])
        if k in ("official", "track", "osm") and pr.get("source") and pr["source"] not in c["sources"]:
            c["sources"].append(pr["source"])
    elif kind == "station":
        lon, lat = g["coordinates"]
        c["stations"].append({"name": pr["name"], "lon": lon, "lat": lat, "confidence": pr.get("confidence"),
                              "order": pr.get("order"), "chainage_km": pr.get("chainage_km"),
                              "interchange": pr.get("interchange") or [],
                              "position_source": pr.get("position_source"),
                              "name_source": [x.get("title") for x in pr.get("name_source") or []]})
    elif kind == "mark":
        lon, lat = g["coordinates"]
        c["marks"].append({"id": pr.get("id"), "kind": pr.get("kind"), "name": pr.get("name"), "lon": lon, "lat": lat,
                           "chainage_km": pr.get("chainage_km"), "on_line": pr.get("on_line"),
                           "position_source": pr.get("position_source")})
    elif kind == "package":
        c["packages"].append({"package": pr.get("code"), "code": pr.get("code"), "title": pr.get("title"),
                              "from": pr.get("from_name"), "to": pr.get("to_name"),
                              "from_km": pr.get("from_km"), "to_km": pr.get("to_km"),
                              "drawn_km": pr.get("drawn_km"), "tender_km": pr.get("record_km"),
                              "contractor": pr.get("contractor"), "stations": pr.get("stations") or [],
                              "kind": pr.get("kind"), "coords": g["coordinates"], "estimated": True})


def as_geom(line_id: str, c: dict, open_parts: list | None = None) -> dict:
    """A metro_line_geoms-shaped record (what metro_registry reads) for one line's corridor drawing; `open_parts`: the
    OpenStreetMap route it replaces, kept as the open stretch."""
    geom = {"type": "MultiLineString", "coordinates": c["official"] + c.get("track", []) + c["estimate"] + c.get("osm", [])}
    text = json.dumps(geom, separators=(",", ":"))
    return {"line_id": line_id, "source": SOURCE, "osm_ids": [], "geometry": geom, "length_km": c["length_km"],
            "points": sum(len(x) for x in geom["coordinates"]), "geom_sha": hashlib.sha256(text.encode()).hexdigest(),
            "snapshot_id": None, "updated_at": None,
            "corridor": {"official": c["official"], "estimate": c["estimate"], "osm": c.get("osm", []),
                         "track": c.get("track", []), "agency": c.get("agency"),
                         "official_km": c["official_km"], "files": c["files"], "sources": c["sources"],
                         "packages": c["packages"], "stations": c["stations"],
                         "marks": c.get("marks", []), "mapped": c.get("mapped", False),
                         "open": open_parts or []}}


def as_stations(line_id: str, c: dict, status: str = "construction") -> list[dict]:
    """metro_stations-shaped rows for the drawing's stations."""
    return [{"id": f"corridor:{line_id}:{i}", "name": s["name"], "name_hi": None, "system": None,
             "lines": [line_id], "lon": s["lon"], "lat": s["lat"], "status": status,
             "confidence": s.get("confidence")} for i, s in enumerate(c["stations"])]


def route_parts(g: dict | None) -> list:
    geom = (g or {}).get("geometry") or {}
    if geom.get("type") == "LineString":
        return [geom["coordinates"]]
    if geom.get("type") == "MultiLineString":
        return list(geom["coordinates"])
    return []


COVERS_MORE = 1.1   # a drawing replaces a route when it is this much longer (and passes its length check)
ROUTE_BAND = (0.6, 1.6)   # an OpenStreetMap route outside this share of the line's length is "approximate" (metro_registry)


def covers_more(c: dict, g: dict | None) -> bool:
    """A line mapped station by station that passes its length check and covers more of the line than OpenStreetMap's
    route of it (a route of the open stretch only, while the drawing has the whole line), or whose route is far off
    the official length the drawing passes (outside ROUTE_BAND: a loop line's route that runs out and back, Rapid
    Metro Gurugram's 19.5 km for an 11.6 km line)."""
    if not g or g.get("source") != "osm_route" or not c.get("mapped") or c.get("check") != "ok":
        return False
    route_km = g.get("length_km") or sum(_km(x) for x in route_parts(g))
    if c["length_km"] > COVERS_MORE * route_km + 0.2:
        return True
    official = c.get("line_official_km")
    return bool(official and route_km) and not ROUTE_BAND[0] <= route_km / official <= ROUTE_BAND[1]


def merge(geoms: dict, stations: dict, corridors: dict | None = None) -> list[dict]:
    """Give each line its corridor drawing where OpenStreetMap has no route for it, or only works and the drawing
    has the agency's own parts, or a route that covers less of the line than a mapped drawing that passes its length
    check (the route then kept as the open stretch); its stations where OpenStreetMap lists none (in place). Returns
    the routes replaced: [{line, route_km, drawn_km}]."""
    replaced = []
    for lid, c in (load() if corridors is None else corridors).items():
        g = geoms.get(lid)
        if g is None or ((c["official"] or c.get("mapped")) and g.get("source") != "osm_route"):
            geoms[lid] = as_geom(lid, c)
        elif covers_more(c, g):
            route = route_parts(g)
            replaced.append({"line": lid, "route_km": round(g.get("length_km") or sum(_km(x) for x in route), 2),
                             "drawn_km": c["length_km"]})
            geoms[lid] = as_geom(lid, c, open_parts=route)
        else:
            continue
        if c["stations"] and not stations.get(lid):
            stations[lid] = as_stations(lid, c)
    return replaced
