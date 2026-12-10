"""A metro line mapped station by station, the way a hand mapper works (owner, 9 December 2026: "redo his way").

A spec with `method = "stations"` (config/corridor_drawings/*.toml) lists, per line, every station in the official
order, each with the official document its name comes from (`source`, ids of the spec's [[sources]]). Names come
from official documents only; nothing is read off anyone else's map, a blog's included.

Each station is placed, in this order of preference (the spec says which, per station):

  lonlat + position_source   coordinates from an agency drawing (DWG or PDF) or a DPR / EIA / SIA coordinate table
  chainage_m = <m>           the drawing's own chainage of the station, on the line from the agency's drawing
                             (`official_line`, below)
  osm = "node/<id>"          an OpenStreetMap station node (railway=station, construction / proposed station, or a
                             station under works tagged construction:railway=station / proposed:railway=station only)
                             matched by hand to the official name and order: the position is credited to
                             OpenStreetMap, the name to the agency
  near = "<osm id>"          an estimate: at a named place of the OpenStreetMap gazetteer (a locality, a landmark the
                             station is named after), projected onto the line where the line is mapped there
  at_way_end = <way id>      an estimate for a line's last station with no node or place of its name: where that
                             way of the line ends, away from the line's first station
  between = true             an estimate: halfway along the line between its placed neighbours (with after_km =
                             <km> and after_source: that official distance along the line after the station before it)

An entry with `role = "end"` is a line end that is not a station: the dead end or tail track past a terminal, or where
an extension leaves the running line's track, placed by the same rules (`at_way_end` with `way_node = "first" |
"last"` takes that node of the way). It is drawn as part of the line, so the length check measures the stretch the
official length counts (a length from dead end to dead end, or a new viaduct beyond a running track's end), and
written as a mark of kind "end", never as a station; the document that says the line runs there is its `source`.

The line between the stations, in this order: the agency's drawing (`official_line`: a centre line taken from it
by corridor_cad.py, coordinates only, e.g. `tracker corridors cad-alignment`; the whole line, solid), OpenStreetMap ways of the line whatever their railway tag (construction, proposed, or
finished subway / light_rail / monorail track: `osm_ways`; joined end to end whatever their tag, each stretch keeping
its kind, since contributors re-tag a line's finished stretches one by one), and our estimate where neither reaches:
a smooth, near-straight curve through the stations for an underground stretch, the wide-road viaduct routing for an
elevated one (corridor_viaduct.py). The pieces meet end to end; a visible gap over 300 m (GAP_M) is flagged.

Marks (ramps, depots, package boundaries: at a tender's chainage, or at the station a package builds) and packages
(contract codes with their ends at stations or marks, length, contractor; `not_stations`: a station at the package's
end that another package builds) come from official documents and our package records; chainages the documents give
are compared with the drawn line's (they are checks, never forced on the line). The drawn length is checked against
the official route length (15 %).

Output (one GeoJSON file per spec, written by `tracker corridors draw`): features with `feature` = "segment" (a piece
of line: kind "official" | "track" | "osm" | "estimate"), "station", "mark" and "package"; the collection's `lines`
summarises each line (length check, gaps, chainage checks, station table).
"""
from __future__ import annotations

import math
from pathlib import Path

from . import corridor_draw as D
from . import corridor_viaduct as V

GAP_M = 300.0             # a break in the drawn line longer than this is a visible gap: flagged
SNAP_M = 120.0            # a station this close to an OpenStreetMap way of the line is on it
NEAR_M = 900.0            # an estimated station (`near` a place) this close to a mapped way is put on the way
JOIN_M = 40.0             # pieces whose ends are this close meet without an estimated link
FINISHED = {"subway", "light_rail", "monorail", "rail", "narrow_gauge"}
STEP_M = 20.0             # spacing of an estimated curve's points


def _local(pts) -> V.Local:
    lon = sum(p[0] for p in pts) / len(pts)
    lat = sum(p[1] for p in pts) / len(pts)
    return V.Local(lon, lat)


def cumulative(coords: list) -> list[float]:
    """km from the start at each vertex."""
    out = [0.0]
    for a, b in zip(coords, coords[1:]):
        out.append(out[-1] + D.km_between(a, b))
    return out


def project(coords: list, p, from_km: float = 0.0) -> tuple[float, float]:
    """(km along the polyline of the point nearest p, its distance in metres); with from_km, only the line from
    there on is searched (stations in order: a line that passes near a station twice keeps it at the first pass on)."""
    loc = V.Local(p[0], p[1])
    best = (math.inf, 0.0)
    acc = 0.0
    for a, b in zip(coords, coords[1:]):
        seg0 = acc
        if from_km > 0 and seg0 + D.km_between(a, b) < from_km:
            acc += D.km_between(a, b)
            continue
        xa, xb = loc.xy(a), loc.xy(b)
        dx, dy = xb[0] - xa[0], xb[1] - xa[1]
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, -(xa[0] * dx + xa[1] * dy) / L2))
        d = math.hypot(xa[0] + t * dx, xa[1] + t * dy)
        seg = math.sqrt(L2) / 1000.0
        if d < best[0]:
            best = (d, acc + t * seg)
        acc += seg
    return best[1], best[0]


def point_at(coords: list, cum: list, km: float) -> list[float]:
    km = max(0.0, min(cum[-1], km))
    for k in range(1, len(cum)):
        if cum[k] >= km:
            t = 0.0 if cum[k] == cum[k - 1] else (km - cum[k - 1]) / (cum[k] - cum[k - 1])
            return [round(coords[k - 1][0] + t * (coords[k][0] - coords[k - 1][0]), 7),
                    round(coords[k - 1][1] + t * (coords[k][1] - coords[k - 1][1]), 7)]
    return list(coords[-1])


def sub(coords: list, a: float, b: float) -> list:
    """The polyline between km a and km b along it, in that direction (b < a: reversed)."""
    if a <= b:
        return D.slice_line(coords, cumulative(coords), a, b) if b > a else [point_at(coords, cumulative(coords), a)]
    return D.slice_line(coords, cumulative(coords), b, a)[::-1]


def catmull_rom(ctrl: list, before=None, after=None, step_m: float = STEP_M) -> list:
    """A centripetal Catmull-Rom curve through the control points (lon, lat), every step_m; `before` / `after` are
    points the curve should seem to come from / go on to (the mapped line's direction where it joins), else the ends
    are mirrored. The curve passes through every control point: stations stay on the line."""
    if len(ctrl) < 2:
        return [list(c) for c in ctrl]
    loc = _local(ctrl)
    P = [loc.xy(c) for c in ctrl]
    b = loc.xy(before) if before is not None else (2 * P[0][0] - P[1][0], 2 * P[0][1] - P[1][1])
    a = loc.xy(after) if after is not None else (2 * P[-1][0] - P[-2][0], 2 * P[-1][1] - P[-2][1])
    pts = [b] + P + [a]
    out = [P[0]]
    for i in range(1, len(pts) - 2):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[i + 1], pts[i + 2]

        def tj(ti, pa, pb):
            return ti + max(math.dist(pa, pb), 1e-6) ** 0.5

        t0 = 0.0
        t1 = tj(t0, p0, p1)
        t2 = tj(t1, p1, p2)
        t3 = tj(t2, p2, p3)
        n = max(1, round(math.dist(p1, p2) / step_m))
        for k in range(1, n + 1):
            t = t1 + (t2 - t1) * k / n

            def lerp(pa, pb, ta, tb):
                if tb == ta:
                    return pa
                return ((tb - t) / (tb - ta) * pa[0] + (t - ta) / (tb - ta) * pb[0],
                        (tb - t) / (tb - ta) * pa[1] + (t - ta) / (tb - ta) * pb[1])

            A1, A2, A3 = lerp(p0, p1, t0, t1), lerp(p1, p2, t1, t2), lerp(p2, p3, t2, t3)
            B1, B2 = lerp(A1, A2, t0, t2), lerp(A2, A3, t1, t3)
            out.append(lerp(B1, B2, t1, t2))
        out[-1] = p2
    return [loc.lonlat(q) for q in out]


# ---------------------------------------------------------------------------------------------- OpenStreetMap ways

def osm_parts(ids: list[int], metro: dict) -> tuple[list[dict], list[int]]:
    """The spec's ways joined into the line's track, finished track and works / proposal ways together (contributors
    re-tag a finished stretch, so a line under works alternates between the two): [{coords, kind, ways, tags, runs}],
    `runs` the stretches of one kind along the part, [(from km, to km, kind, [way ids], [railway tags])], and the ids
    the scan does not hold."""
    ways = {w["id"]: w for w in metro.get("ways") or []}
    missing = [i for i in ids if i not in ways]
    mine = [i for i in ids if i in ways]
    if not mine:
        return [], missing
    seg_kind: dict = {}          # an edge of a way (its two vertices) -> (kind, way id)

    def key(a, b):
        ka, kb = (round(a[0], 6), round(a[1], 6)), (round(b[0], 6), round(b[1], 6))
        return (ka, kb) if ka <= kb else (kb, ka)

    for i in mine:
        c = ways[i]["coords"]
        for a, b in zip(c, c[1:]):
            seg_kind.setdefault(key(a, b), (_way_kind(ways[i]["tags"]), i))
    raw = D.drop_parallel([ways[i]["coords"] for i in mine])
    out = []
    for coords in D.join_parts(raw):
        cum = cumulative(coords)
        runs: list[list] = []
        for k, (a, b) in enumerate(zip(coords, coords[1:])):
            hit = seg_kind.get(key(a, b))
            # an edge no way has (where two ways' ends were joined) takes its neighbour's kind
            kind, wid = hit if hit else ((runs[-1][2], None) if runs else (None, None))
            if runs and (runs[-1][2] == kind or kind is None):
                runs[-1][1] = cum[k + 1]
                if wid is not None and wid not in runs[-1][3]:
                    runs[-1][3].append(wid)
            else:
                runs.append([cum[k], cum[k + 1], kind, [wid] if wid is not None else []])
        order = {i: n for n, i in enumerate(mine)}
        for r in runs:
            r[2] = r[2] or "osm"
            r[3].sort(key=order.get)     # the spec's order, as the source line names them
            r.append(sorted({ways[i]["tags"].get("railway", "") for i in r[3]}))
        used = [i for i in mine if _overlaps(ways[i]["coords"], coords)]
        kinds = {r[2] for r in runs}
        out.append({"coords": [list(c) for c in coords], "kind": kinds.pop() if len(kinds) == 1 else "mixed",
                    "ways": used, "tags": sorted({ways[i]["tags"].get("railway", "") for i in used}),
                    "runs": [tuple(r) for r in runs]})
    return out, missing


def _way_kind(tags: dict) -> str:
    return "track" if tags.get("railway") in FINISHED and "construction" not in tags.get("railway", "") else "osm"


def _overlaps(way: list, part: list) -> bool:
    keys = {(round(c[0], 6), round(c[1], 6)) for c in part}
    return any((round(c[0], 6), round(c[1], 6)) in keys for c in way)


# ---------------------------------------------------------------------------------------------- stations

def resolve(line: dict, metro: dict, points: dict[str, dict], sources: dict) -> list[dict]:
    """The line's stations in official order with their positions (None for `between`, placed later)."""
    st_by_id = {s["id"]: s for s in metro.get("stations") or []}
    out = []
    order = 0
    for i, s in enumerate(line.get("stations") or []):
        for sid in D._as_list(s.get("source")):
            if sid not in sources:
                raise ValueError(f"station {s.get('name')!r} cites unknown source {sid!r}")
        if not D._as_list(s.get("source")):
            raise ValueError(f"station {s.get('name')!r} names no official source")
        role = s.get("role", "station")
        if role not in ("station", "end"):
            raise ValueError(f"station {s.get('name')!r}: role {role!r} is neither \"station\" nor \"end\"")
        if role == "end" and 0 < i < len(line.get("stations") or []) - 1:
            raise ValueError(f"{s.get('name')!r}: a line end (role \"end\") comes first or last")
        if role == "station":
            order += 1
        row = {"name": s["name"], "order": order if role == "station" else None, "role": role,
               "name_source": D._as_list(s.get("source")),
               "interchange": D._as_list(s.get("interchange")), "lon": None, "lat": None,
               "position_source": None, "confidence": None, "note": s.get("note")}
        if s.get("lonlat"):
            row.update(lon=float(s["lonlat"][0]), lat=float(s["lonlat"][1]), confidence="official",
                       position_source=s.get("position_source") or "agency document")
        elif s.get("chainage_m") is not None:
            # placed on the agency's own line at the drawing's chainage (build_line)
            row.update(confidence="official", chainage_m=float(s["chainage_m"]),
                       position_source=s.get("position_source") or "agency drawing: its chainage of the station")
        elif s.get("osm"):
            o = st_by_id.get(s["osm"]) or points.get(s["osm"])
            if not o:
                raise ValueError(f"station {s['name']!r}: {s['osm']} is not in the OpenStreetMap scan")
            tags = o.get("tags") or {}
            life = next((f"{k}=station" for k in ("construction:railway", "proposed:railway") if tags.get(k) == "station"),
                        None)
            what = "/".join(x for x in (tags.get("railway"), tags.get("construction") or tags.get("station"))
                            if x) if tags.get("railway") else (life or o.get("tag") or "station")
            row.update(lon=o["lon"], lat=o["lat"], confidence="osm",
                       position_source=f"OpenStreetMap {s['osm']} ({what}, named “{tags.get('name') or o.get('name')}”)")
        elif s.get("near"):
            o = points.get(s["near"]) or st_by_id.get(s["near"])
            if not o:
                raise ValueError(f"station {s['name']!r}: {s['near']} is not in the OpenStreetMap area file")
            row.update(lon=o["lon"], lat=o["lat"], confidence="estimate", near=s["near"], snap_m=s.get("snap_m"),
                       position_source=f"estimate: near OpenStreetMap {s['near']} "
                                       f"(“{o.get('name') or (o.get('tags') or {}).get('name')}”, {o.get('tag') or 'place'})")
        elif s.get("at_way_end"):
            # a terminal with no station node or place of its name: where the line as OpenStreetMap's contributors
            # map it ends (the end of the given way away from the line's first station)
            way = next((w for w in metro.get("ways") or [] if w["id"] == int(s["at_way_end"])), None)
            if not way:
                raise ValueError(f"station {s['name']!r}: way {s['at_way_end']} is not in the metro scan")
            # the line's direction: from its first placed station on; the way's end farther from it (the line's first
            # station: the end away from the next station OpenStreetMap places)
            ref = next(([x["lon"], x["lat"]] for x in out if x["lon"] is not None), None)
            if ref is None:
                for nxt in (line.get("stations") or [])[i + 1:]:
                    o = st_by_id.get(nxt.get("osm")) or points.get(nxt.get("osm")) or points.get(nxt.get("near"))
                    if o:
                        ref = [o["lon"], o["lat"]]
                        break
            if ref is None:
                raise ValueError(f"station {s['name']!r}: at_way_end needs a station OpenStreetMap places")
            end = max((way["coords"][0], way["coords"][-1]), key=lambda c: D.km_between(c, ref))
            if s.get("way_node") in ("first", "last"):
                end = way["coords"][0 if s["way_node"] == "first" else -1]
            elif s.get("way_node") is not None:
                raise ValueError(f"station {s['name']!r}: way_node is \"first\" or \"last\"")
            row.update(lon=end[0], lat=end[1], confidence="estimate",
                       position_source=f"estimate: where OpenStreetMap way {way['id']} ends (the line as its "
                                       f"contributors map it ends there)")
        elif s.get("between"):
            row.update(confidence="estimate", position_source="estimate: spaced evenly between its neighbours on the line")
            if s.get("after_km") is not None:
                # an official distance from the station before it (a DPR's or EIA's station chainages): placed that
                # far along the drawn line, still an estimate
                for sid in D._as_list(s.get("after_source")):
                    if sid not in sources:
                        raise ValueError(f"station {s.get('name')!r} cites unknown source {sid!r}")
                row.update(after_km=float(s["after_km"]), after_source=D._as_list(s.get("after_source")))
        elif s.get("unplaced"):
            row.update(confidence="not placed", unplaced=True,
                       position_source=f"not placed: {s.get('why') or 'no position in any source we hold'}")
        else:
            raise ValueError(f"station {s['name']!r} has no position rule (lonlat, chainage_m, osm, near, at_way_end, "
                             f"between or unplaced)")
        out.append(row)
    return out


# ---------------------------------------------------------------------------------------------- the line

def _stretch(line: dict, a: str, b: str) -> str:
    for st in line.get("stretches") or []:
        if {st.get("from"), st.get("to")} == {a, b}:
            return st.get("structure", "underground")
    return line.get("structure", "underground")


def assemble(line: dict, stations: list[dict], parts: list[dict], graph=None, rt=None) -> list[dict]:
    """Pieces of line station to station: [{kind, coords, from, to, ways?, structure?}] (kind track | osm |
    estimate). Where both stations lie on one mapped way the way between them is taken; where a mapped way runs on
    from a station toward the next (or reaches the next from its far side), the way is taken that far; the rest is
    estimated, one curve through each run of stations the ways do not reach."""
    placed = [s for s in stations if s["lon"] is not None]
    if len(placed) < 2:
        raise ValueError(f"{line.get('id')}: fewer than two placed stations")
    prev_on = None
    for s in placed:
        best = None
        snap = (s.get("snap_m") or NEAR_M) if s["confidence"] == "estimate" and s.get("near") else SNAP_M
        for k, p in enumerate(parts):
            at, d = project(p["coords"], (s["lon"], s["lat"]))
            if d <= snap and (best is None or d < best[2]):
                best = (k, at, d)
        if best and prev_on and prev_on[0] == best[0] and best[1] < min(0.05, prev_on[1]):
            # a ring (a part that closes on itself: Thane's ring metro): the point where it closes is both its start
            # and its end; a station there after others on the part is at its end
            c = parts[best[0]]["coords"]
            if D.km_between(c[0], c[-1]) * 1000 <= JOIN_M:
                best = (best[0], cumulative(c)[-1], best[2])
        s["_on"] = best
        prev_on = best or prev_on
        if best and best[2] > 1 and s["confidence"] == "estimate" and s.get("near"):
            # an estimated station where the line is mapped: on the line, at the point nearest the place it is
            # named after (how far that place is from the line is kept: a reader can judge the estimate)
            s["lon"], s["lat"] = point_at(parts[best[0]]["coords"], cumulative(parts[best[0]]["coords"]), best[1])
            s["position_source"] += f", put on the mapped line {round(best[2])} m from it"
            s["_on"] = (best[0], best[1], 0.0)
    pieces: list[dict] = []
    pending: dict | None = None     # an open estimated run: control points so far, the direction it comes from

    def way_end(k: int, at: float, toward_pt) -> float:
        c = parts[k]["coords"]
        return 0.0 if D.km_between(c[0], toward_pt) < D.km_between(c[-1], toward_pt) else cumulative(c)[-1]

    def osm(k: int, a_km: float, b_km: float, fa: str, fb: str) -> None:
        """the mapped part k from a_km to b_km: one piece per stretch of one kind (finished track, works)"""
        lo, hi = sorted((a_km, b_km))
        runs = [r for r in parts[k].get("runs") or [(0.0, math.inf, parts[k]["kind"], parts[k]["ways"],
                                                      parts[k]["tags"])] if r[1] > lo + 1e-6 and r[0] < hi - 1e-6]
        if a_km > b_km:
            runs = runs[::-1]
        for n, (r0, r1, kind, wids, rw) in enumerate(runs):
            x, y = (max(r0, lo), min(r1, hi)) if a_km <= b_km else (min(r1, hi), max(r0, lo))
            c = sub(parts[k]["coords"], x, y)
            if len(c) < 2 or D.line_km(c) <= 0.001:
                continue
            last = n == len(runs) - 1
            pieces.append({"kind": kind, "coords": c,
                           "from": fa if n == 0 else f"OpenStreetMap way {wids[0] if wids else '?'} starts",
                           "to": fb if last else f"OpenStreetMap way {wids[-1] if wids else '?'} ends",
                           "ways": wids or parts[k]["ways"], "railway": rw})

    def open_run(pt, name, before, structure) -> dict:
        return {"ctrl": [list(pt)], "names": [name], "before": before, "structure": structure}

    def close(run: dict, after=None) -> None:
        if len(run["ctrl"]) >= 2:
            pieces.append({"kind": "estimate", "from": run["names"][0], "to": run["names"][-1],
                           "via": run["names"][1:-1], "structure": run["structure"],
                           "coords": _estimate(run["ctrl"], run["names"], run["before"], after, run["structure"],
                                               graph, rt)})

    def behind(k: int, at: float, away_from) -> list | None:
        """a point on way k a little way back from `at`, on the side away from `away_from` (the curve's tangent)"""
        e = way_end(k, at, away_from)
        far = cumulative(parts[k]["coords"])[-1] - e
        return _toward(parts[k]["coords"], at, far)

    for a, b in zip(placed, placed[1:]):
        pa, pb = [a["lon"], a["lat"]], [b["lon"], b["lat"]]
        oa, ob = a["_on"], b["_on"]
        structure = _stretch(line, a["name"], b["name"])
        if oa and ob and oa[0] == ob[0]:
            c = sub(parts[oa[0]]["coords"], oa[1], ob[1])
            if D.line_km(c) <= 2.0 * max(D.km_between(pa, pb), 0.05) + 0.3:
                if pending:
                    close(pending, after=_toward(parts[oa[0]]["coords"], oa[1], ob[1]))
                    pending = None
                osm(oa[0], oa[1], ob[1], a["name"], b["name"])
                continue
        if pending and pending["structure"] != structure:
            last = pieces[-1]["coords"][-2] if pieces and len(pieces[-1]["coords"]) > 1 else None
            close(pending)
            pending = open_run(pa, a["name"], pieces[-1]["coords"][-2] if pieces else last, structure)
        # leaving a: along its way as far as the way goes toward b
        if oa:
            k = oa[0]
            e_km = way_end(k, oa[1], pb)
            e = point_at(parts[k]["coords"], cumulative(parts[k]["coords"]), e_km)
            if abs(e_km - oa[1]) > 0.02 and D.km_between(e, pb) < D.km_between(pa, pb) - 0.05:
                if pending:
                    close(pending, after=_toward(parts[k]["coords"], oa[1], e_km))
                end_name = f"end of OpenStreetMap way {parts[k]['ways'][0]}"
                osm(k, oa[1], e_km, a["name"], end_name)
                pending = open_run(e, end_name, _toward(parts[k]["coords"], e_km, oa[1]), structure)
            elif pending is None:
                pending = open_run(pa, a["name"], behind(k, oa[1], pb), structure)
        elif pending is None:
            pending = open_run(pa, a["name"], None, structure)
        # arriving at b
        here = pending["ctrl"][-1]
        if ob:
            k = ob[0]
            f_km = way_end(k, ob[1], here)
            f = point_at(parts[k]["coords"], cumulative(parts[k]["coords"]), f_km)
            if abs(f_km - ob[1]) > 0.02 and D.km_between(f, here) < D.km_between(pb, here) - 0.05:
                name = f"end of OpenStreetMap way {parts[k]['ways'][0]}"
                pending["ctrl"].append(list(f))
                pending["names"].append(name)
                close(pending, after=_toward(parts[k]["coords"], f_km, ob[1]))
                pending = None
                osm(k, f_km, ob[1], name, b["name"])
            else:
                pending["ctrl"].append(pb)
                pending["names"].append(b["name"])
                close(pending, after=behind(k, ob[1], here))
                pending = None
        else:
            pending["ctrl"].append(pb)
            pending["names"].append(b["name"])
    if pending:
        close(pending)
    return _join(pieces)


def _toward(coords: list, from_km: float, to_km: float, step_km: float = 0.15) -> list | None:
    """A point step_km along the polyline from from_km toward to_km (a curve's direction where it joins the line)."""
    L = cumulative(coords)
    if to_km == from_km:
        return None
    km = from_km + math.copysign(min(step_km, abs(to_km - from_km)), to_km - from_km)
    if not 0 <= km <= L[-1]:
        return None
    return point_at(coords, L, km)


def _estimate(ctrl, names, before, after, structure, graph, rt) -> list:
    """An estimated stretch through its control points: a smooth curve underground (or with no road graph), the
    wide-road viaduct routing where elevated."""
    if structure == "elevated" and graph is not None:
        out = []
        for (p, n), (q, m) in zip(zip(ctrl, names), zip(ctrl[1:], names[1:])):
            seg = D.connect(graph, {"name": n, "lon": p[0], "lat": p[1]}, {"name": m, "lon": q[0], "lat": q[1]}, rt=rt)
            out.extend(seg.coords if not out else seg.coords[1:])
        return [[round(x, 7), round(y, 7)] for x, y in out]
    return catmull_rom(ctrl, before, after)


def _join(pieces: list[dict]) -> list[dict]:
    """Pieces in order, each starting where the last ended: a short break (JOIN_M) is closed by moving the next
    piece's first point; a longer one is left and reported by gaps()."""
    out = []
    for p in pieces:
        if out:
            prev = out[-1]["coords"][-1]
            if D.km_between(prev, p["coords"][0]) * 1000 <= JOIN_M:
                p["coords"][0] = list(prev)
        out.append(p)
    return out


def gaps(parts: list[list], limit_m: float = GAP_M) -> list[dict]:
    """Breaks between consecutive parts of a drawn line longer than limit_m: [{at: [lon, lat], m}]."""
    out = []
    for a, b in zip(parts, parts[1:]):
        if not a or not b:
            continue
        d = min(D.km_between(a[-1], b[0]), D.km_between(a[-1], b[-1]), D.km_between(a[0], b[0]),
                D.km_between(a[0], b[-1])) * 1000
        if d > limit_m:
            out.append({"at": [round((a[-1][0] + b[0][0]) / 2, 6), round((a[-1][1] + b[0][1]) / 2, 6)],
                        "m": round(d)})
    return out


def whole(pieces: list[dict]) -> list:
    out: list = []
    for p in pieces:
        c = p["coords"]
        out.extend(c if not out else (c[1:] if D.km_between(out[-1], c[0]) < 1e-6 else c))
    return out


# ---------------------------------------------------------------------------------------------- marks and packages

def _brief(tags: dict) -> str:
    return ", ".join(f"{k}={tags[k]}" for k in ("railway", "tunnel", "bridge") if tags.get(k))


def place_marks(line: dict, stations: list[dict], coords: list, points: dict, sources: dict,
                metro: dict | None = None) -> list[dict]:
    """Ramps, depots and package boundaries (kind "boundary": a tender's chainage): where two OpenStreetMap ways of the line meet (a tunnel way and a viaduct way), a length
    along the line after another mark, an official chainage (scaled to the drawn line and kept between the stations
    the spec says it lies between), or at an OpenStreetMap feature (a depot)."""
    cum = cumulative(coords)
    ways = {w["id"]: w for w in (metro or {}).get("ways") or []}
    official = line.get("official_km")
    by = {s["name"]: s for s in stations}
    out = []
    for m in line.get("marks") or []:
        for sid in D._as_list(m.get("source")):
            if sid not in sources:
                raise ValueError(f"mark {m.get('id')!r} cites unknown source {sid!r}")
        row = {"id": m["id"], "kind": m.get("kind", "ramp"), "name": m.get("name") or m["id"],
               "source": D._as_list(m.get("source")), "note": m.get("note")}
        if m.get("osm_junction"):
            a_id, b_id = (int(x) for x in m["osm_junction"])
            wa, wb = ways.get(a_id), ways.get(b_id)
            if not wa or not wb:
                raise ValueError(f"mark {m['id']!r}: way {a_id if not wa else b_id} is not in the metro scan")
            ends = [(D.km_between(x, y), x) for x in (wa["coords"][0], wa["coords"][-1])
                    for y in (wb["coords"][0], wb["coords"][-1])]
            d, x = min(ends)
            if d > 0.05:
                raise ValueError(f"mark {m['id']!r}: ways {a_id} and {b_id} do not meet")
            at, _off = project(coords, x)
            p = point_at(coords, cum, at)
            ta, tb = (_brief(w["tags"]) for w in (wa, wb))
            row.update(lon=p[0], lat=p[1], chainage_km=round(at, 3), on_line=True,
                       position_source=f"OpenStreetMap: where way {a_id} ({ta}) meets way {b_id} ({tb})")
        elif m.get("after_mark"):
            prev = next((x for x in out if x["id"] == m["after_mark"]), None)
            if not prev:
                raise ValueError(f"mark {m['id']!r}: after_mark {m['after_mark']!r} is not placed before it")
            at = prev["chainage_km"] + float(m["km"])
            lo, hi = (by.get(n) for n in D._as_list(m.get("between"))) if m.get("between") else (None, None)
            note = ""
            if lo and lo.get("chainage_km") is not None and at < lo["chainage_km"] + 0.05:
                at, note = lo["chainage_km"] + 0.05, f", moved to just past {lo['name']}"
            if hi and hi.get("chainage_km") is not None and at > hi["chainage_km"] - 0.05:
                at, note = hi["chainage_km"] - 0.05, f", moved to just before {hi['name']}"
            p = point_at(coords, cum, at)
            row.update(lon=p[0], lat=p[1], chainage_km=round(at, 3), on_line=True,
                       position_source=f"estimate: {float(m['km']):g} km along the line from {prev['name']}"
                                       f"{' (' + m['km_note'] + ')' if m.get('km_note') else ''}{note}")
        elif m.get("station"):
            # a package boundary at a station: the official documents give the station a package starts or ends at,
            # and which package builds it; the boundary is drawn just short of (or past) its centre so the station
            # falls in the package that builds it
            st = by.get(m["station"])
            if not st or st.get("chainage_km") is None:
                raise ValueError(f"mark {m['id']!r}: station {m['station']!r} is not placed on the line")
            off = float(m.get("offset_km", 0.0))
            at = max(0.0, min(cum[-1], st["chainage_km"] + off))
            p = point_at(coords, cum, at)
            row.update(lon=p[0], lat=p[1], chainage_km=round(at, 3), on_line=True,
                       position_source=f"estimate: at {st['name']} station"
                                       + (f", {abs(off) * 1000:.0f} m {'short of' if off < 0 else 'past'} its centre "
                                          f"along the line" if off else ""))
        elif m.get("osm"):
            o = points.get(m["osm"])
            if not o:
                raise ValueError(f"mark {m['id']!r}: {m['osm']} is not in the OpenStreetMap area file")
            row.update(lon=o["lon"], lat=o["lat"], position_source=f"OpenStreetMap {m['osm']} (“{o.get('name')}”)",
                       chainage_km=None, on_line=False)
            at, d = project(coords, (o["lon"], o["lat"]))
            if d <= SNAP_M:
                row.update(chainage_km=round(at, 3), on_line=True)
        elif m.get("chainage_m") is not None:
            # the drawing's own chainage, on the line drawn from that drawing (official_line)
            if not line.get("official_line"):
                raise ValueError(f"mark {m['id']!r}: chainage_m needs the line from the agency's drawing (official_line)")
            ch0 = load_official_line(line)["ch_start_m"]
            at = (float(m["chainage_m"]) - ch0) / 1000.0
            p = point_at(coords, cum, at)
            row.update(lon=p[0], lat=p[1], chainage_km=round(at, 3), on_line=True,
                       position_source=m.get("position_source") or f"agency drawing: chainage {float(m['chainage_m']):g} m")
        elif m.get("at_km") is not None:
            ks = [float(x) for x in D._as_list(m["at_km"])]
            km = sum(ks) / len(ks)
            # a chainage of the whole line is scaled to the drawn line; one measured from the line's own first
            # station (a package's tender) is taken as it is (scale = false)
            scale = cum[-1] / official if official and m.get("scale", True) else 1.0
            at = km * scale
            lo, hi = (by.get(n) for n in D._as_list(m.get("between")) or [None, None]) if m.get("between") else (None, None)
            if lo and lo.get("chainage_km") is not None:
                at = max(at, lo["chainage_km"] + 0.05)
            if hi and hi.get("chainage_km") is not None:
                at = min(at, hi["chainage_km"] - 0.05)
            p = point_at(coords, cum, at)
            row.update(lon=p[0], lat=p[1], chainage_km=round(at, 3), official_km=ks, on_line=True,
                       position_source=f"estimate: official chainage km {'–'.join(f'{k:g}' for k in ks)}, scaled to "
                                       f"the drawn line ({cum[-1]:.2f} of {official:g} km)" if scale != 1.0 else
                                       f"official chainage km {'–'.join(f'{k:g}' for k in ks)} along the drawn line")
        else:
            raise ValueError(f"mark {m['id']!r} has no position (osm_junction, after_mark, station, osm, chainage_m "
                             f"or at_km)")
        out.append(row)
    return out


def cut_packages(line: dict, stations: list[dict], marks: list[dict], coords: list, sources: dict) -> list[dict]:
    cum = cumulative(coords)
    where = {s["name"]: s for s in stations}
    where.update({m["id"]: m for m in marks})
    # where the line's first station is (a node a few metres off the line's start projects a little way along it)
    first = min((s["chainage_km"] for s in stations if s.get("chainage_km") is not None and s.get("role") != "end"),
                default=0.0)
    out = []
    for p in line.get("packages") or []:
        ends = []
        for e in (p["from"], p["to"]):
            w = where.get(e)
            if not w or w.get("chainage_km") is None:
                raise ValueError(f"package {p['code']}: end {e!r} is no placed station or mark on the line")
            ends.append(w)
        a, b = sorted((ends[0]["chainage_km"], ends[1]["chainage_km"]))
        part = D.slice_line(coords, cum, a, b)
        out.append({"code": p["code"], "title": p.get("title"), "from": p["from"], "to": p["to"],
                    "from_name": ends[0].get("name"), "to_name": ends[1].get("name"),
                    "from_km": round(a, 3), "to_km": round(b, 3), "drawn_km": round(b - a, 3),
                    "record_km": p.get("km"), "contractor": p.get("contractor"), "record": p.get("record"),
                    "source": D._as_list(p.get("source")), "kind": p.get("kind"), "coords": part,
                    # a station at a package boundary belongs to the package that ends there (the line's first
                    # station to the first package), unless the spec names it as another package's (`not_stations`:
                    # an extension's package that starts at the line's existing end station)
                    "stations": [s["name"] for s in stations if s.get("chainage_km") is not None and
                                 s.get("role") != "end" and
                                 s["name"] not in D._as_list(p.get("not_stations")) and
                                 (a < s["chainage_km"] <= b or (s["chainage_km"] == a and a <= first + 0.0005))]})
    return out


def load_official_line(line: dict) -> dict:
    """The centre line taken from the agency's drawing (`official_line`: a GeoJSON written by corridor_cad, e.g. `tracker
    corridors cad-alignment`): {coords, ch_start_m, drawing}."""
    import json
    path = Path(line["official_line"])
    path = path if path.is_absolute() else D.config.REPO_ROOT / path
    fc = json.loads(path.read_text(encoding="utf-8"))
    f = next(f for f in fc["features"] if f["geometry"]["type"] == "LineString")
    pr = f.get("properties") or {}
    return {"coords": [list(c) for c in f["geometry"]["coordinates"]], "ch_start_m": float(pr.get("ch_start_m") or 0.0),
            "drawing": pr.get("drawing")}


# ---------------------------------------------------------------------------------------------- build

def build_line(spec: dict, line: dict, metro: dict, points: dict, graph=None, rt=None) -> dict:
    sources = {s["id"]: s for s in spec.get("sources", [])}
    stations = resolve(line, metro, points, sources)
    official_line = load_official_line(line) if line.get("official_line") else None
    if official_line:
        # the agency's drawing: the whole line, solid; stations it gives a chainage for are placed on it
        oc, ch0 = official_line["coords"], official_line["ch_start_m"]
        ocum = cumulative(oc)
        for st in stations:
            if st.get("chainage_m") is not None:
                at = (st["chainage_m"] - ch0) / 1000.0
                if not 0 <= at <= ocum[-1] + 1e-6:
                    raise ValueError(f"station {st['name']!r}: chainage {st['chainage_m']} m is off the drawn line")
                st["lon"], st["lat"] = point_at(oc, ocum, at)
        parts, missing = [], []
        placed = [st for st in stations if st["lon"] is not None]
        pieces = [{"kind": "official", "coords": oc, "from": placed[0]["name"] if placed else "line start",
                   "to": placed[-1]["name"] if placed else "line end", "structure": line.get("structure"),
                   "drawing": official_line.get("drawing")}]
    else:
        parts, missing = osm_parts([int(i) for i in line.get("osm_ways") or []], metro)
        pieces = assemble(line, stations, parts, graph, rt)
    coords = whole(pieces)
    cum = cumulative(coords)
    last = 0.0
    for s in stations:
        if s["lon"] is not None:
            at, d = project(coords, (s["lon"], s["lat"]), max(0.0, last - 0.05))
            s["chainage_km"], s["off_line_m"] = round(at, 3), round(d)
            last = at
    # `between` stations: evenly along the line between their placed neighbours (a run of them shares the stretch)
    i = 0
    while i < len(stations):
        if stations[i]["lon"] is not None or stations[i].get("unplaced"):
            i += 1
            continue
        j = i
        while j < len(stations) and stations[j]["lon"] is None and not stations[j].get("unplaced"):
            j += 1
        lo = next((x for x in reversed(stations[:i]) if x.get("chainage_km") is not None), None)
        hi = next((x for x in stations[j:] if x.get("chainage_km") is not None), None)
        if not lo or not hi:
            raise ValueError(f"station {stations[i]['name']!r}: `between` needs placed stations on both sides")
        for k in range(i, j):
            at = lo["chainage_km"] + (hi["chainage_km"] - lo["chainage_km"]) * (k - i + 1) / (j - i + 1)
            s = stations[k]
            if s.get("after_km") is not None:
                prev = next(x for x in reversed(stations[:k]) if x.get("chainage_km") is not None)
                at = min(prev["chainage_km"] + s["after_km"], hi["chainage_km"] - 0.05)
                cited = ", ".join(D._as_list(s.get("after_source")))
                s["position_source"] = (f"estimate: {s['after_km']:g} km along the drawn line after {prev['name']}, the "
                                        f"official distance between them{' (' + cited + ')' if cited else ''}"
                                        + (f", held short of {hi['name']}" if at < prev["chainage_km"] + s["after_km"]
                                           else ""))
            s["lon"], s["lat"] = point_at(coords, cum, at)
            s["chainage_km"], s["off_line_m"] = round(at, 3), 0
        i = j
    for s in stations:
        s.pop("_on", None)
    marks = place_marks(line, stations, coords, points, sources, metro)
    packages = cut_packages(line, stations, marks, coords, sources)
    drawn = round(cum[-1], 3)
    official = line.get("official_km")
    diff = round(100 * (drawn - official) / official, 1) if official else None
    seg_parts = [p["coords"] for p in pieces]
    checks = []
    names = {s["name"]: s for s in stations}
    names.update({m["id"]: m for m in marks})
    for c in line.get("chainages") or []:
        w = names.get(c["what"])
        ours = w.get("chainage_km") if w else None
        checks.append({"what": c["what"], "official_km": c["km"], "drawn_km": ours,
                       "diff_km": round(ours - c["km"], 3) if ours is not None else None,
                       "source": D._as_list(c.get("source")), "note": c.get("note")})
    km_by_kind: dict[str, float] = {}
    for p in pieces:
        km_by_kind[p["kind"]] = round(km_by_kind.get(p["kind"], 0) + D.line_km(p["coords"]), 3)
    return {"line": line, "stations": stations, "pieces": pieces, "marks": marks, "packages": packages,
            "summary": {"id": line["id"], "metro_line": line.get("metro_line"), "name": line.get("name"),
                        "official_km": official, "km_source": D._as_list(line.get("km_source")),
                        "drawn_km": drawn, "diff_pct": diff,
                        "check": None if official is None else ("ok" if abs(diff) <= 100 * D.TOLERANCE else "fail"),
                        "km_by_kind": km_by_kind, "gaps": gaps(seg_parts), "osm_missing": missing,
                        "chainage_checks": checks,
                        "stations": [{k: s.get(k) for k in ("order", "name", "role", "name_source",
                                                            "position_source", "confidence", "chainage_km",
                                                            "off_line_m")}
                                     for s in stations]}}


def features(spec: dict, built: list[dict]) -> dict:
    srcs = {s["id"]: s for s in spec.get("sources", [])}

    def cite(ids):
        return [{"id": i, "title": srcs[i].get("title"), "url": srcs[i].get("url")} for i in ids if i in srcs]

    feats = []
    for b in built:
        line = b["line"]
        base = {"metro_line": line.get("metro_line"), "line": line["id"], "agency": spec.get("agency"),
                "corridor": spec["id"], "corridor_name": line.get("name")}
        for k, p in enumerate(b["pieces"]):
            src = {"track": "OpenStreetMap contributors (finished track)",
                   "osm": "OpenStreetMap contributors (works or proposal)",
                   "official": "agency drawing", "estimate": "our estimate"}[p["kind"]]
            if p.get("ways"):
                src += f": way{'s' if len(p['ways']) > 1 else ''} {', '.join(map(str, p['ways']))}"
            feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": p["coords"]},
                          "properties": {**base, "feature": "segment", "piece": k + 1, "kind": p["kind"],
                                         "from": p["from"], "to": p["to"], "source": src,
                                         "structure": p.get("structure"),
                                         "estimated": p["kind"] != "official",
                                         "basis": {"osm": "osm", "track": "osm"}.get(p["kind"], p["kind"]),
                                         "drawn_km": round(D.line_km(p["coords"]), 3)}})
        for s in b["stations"]:
            if s["lon"] is None:
                continue   # listed in the line's summary, not drawn
            if s.get("role") == "end":
                # where the line ends past (or before) its end station: a mark, never a station
                feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]},
                              "properties": {**base, "feature": "mark", "id": f"end-{s['name']}", "kind": "end",
                                             "name": s["name"], "source": cite(s["name_source"]),
                                             "position_source": s["position_source"],
                                             "chainage_km": s.get("chainage_km"), "on_line": True,
                                             "note": s.get("note")}})
                continue
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]},
                          "properties": {**base, "feature": "station", "name": s["name"], "order": s["order"],
                                         "name_source": cite(s["name_source"]),
                                         "position_source": s["position_source"], "confidence": s["confidence"],
                                         "chainage_km": s.get("chainage_km"), "interchange": s["interchange"],
                                         "note": s.get("note")}})
        for m in b["marks"]:
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [m["lon"], m["lat"]]},
                          "properties": {**base, "feature": "mark", "id": m["id"], "kind": m["kind"],
                                         "name": m["name"], "source": cite(m["source"]),
                                         "position_source": m["position_source"],
                                         "chainage_km": m.get("chainage_km"), "on_line": m.get("on_line"),
                                         "note": m.get("note")}})
        for p in b["packages"]:
            feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": p["coords"]},
                          "properties": {**base, "feature": "package",
                                         **{k: v for k, v in p.items() if k not in ("coords", "source")},
                                         "source": cite(p["source"])}})
    return {"type": "FeatureCollection", "attribution": D.ATTRIBUTION, "licence": D.LICENCE,
            "estimated": True, "method": "stations", "spec": D._rel(spec.get("_path")),
            "names_credit": spec.get("names_credit"),
            "lines": [b["summary"] for b in built], "features": feats}


def build(spec: dict, metro: dict, points: dict, graph=None, rt=None) -> tuple[dict, list[dict]]:
    built = [build_line(spec, line, metro, points, graph, rt) for line in spec.get("lines", [])]
    return features(spec, built), built


def area_points(area: str) -> dict[str, dict]:
    """The named points of an OpenStreetMap area file by id (places, landmarks, stations, depots)."""
    from . import corridor_osm as O
    return {p["id"]: p for p in O.load(area).get("points") or []}


def run(spec_path: Path, log=print) -> dict:
    from . import corridor_osm as O
    spec = D.load_spec(spec_path)
    metro = O.load_metro()
    area = O.load(spec["area"])
    points = {p["id"]: p for p in area.get("points") or []}
    graph = rt = None
    if any(l.get("structure") == "elevated" or any(x.get("structure") == "elevated" for x in l.get("stretches") or [])
           for l in spec.get("lines", [])):
        # elevated stretches we estimate follow the wide roads a viaduct would (corridor_viaduct.py)
        rt = V.Routing.from_spec(spec.get("routing"))
        wide = V.wide_road_ids(area["roads"], rt)
        classes = tuple(dict.fromkeys(tuple(rt.fallback_classes) + tuple(rt.wide_classes)
                                      + tuple((rt.wide_secondary or {}).get("classes") or ())))
        graph = D.Graph(area["roads"], classes, wide=wide)
    fc, built = build(spec, metro, points, graph, rt)
    out = Path(spec["out"]) if Path(spec["out"]).is_absolute() else D.config.REPO_ROOT / spec["out"]
    D.write(fc, out)
    # one street context per metro line: a line of several reaches (Nagpur Phase 2's four) gets the streets around all
    # of them, each reach its own part (the file is the metro line's, so a reach's alone would hide the others)
    by_line: dict[str, list[dict]] = {}
    for b in built:
        if b["line"].get("metro_line"):
            by_line.setdefault(b["line"]["metro_line"], []).append(b)
    for ml, bs in by_line.items():
        from . import corridor_basemap as B
        own = {int(x) for b in bs for x in b["line"].get("osm_ways") or []}
        parts = [whole(b["pieces"]) for b in bs]
        ctx = write_context(ml, context(parts if len(parts) > 1 else parts[0], area, basemap=B.load(ml), metro=metro,
                                        skip_ways=own))
        log(f"street context {ctx} ({ctx.stat().st_size // 1024} KB)")
    for s in fc["lines"]:
        check = (f"against {s['official_km']} km official ({s['diff_pct']:+.1f} %, {s['check']})"
                 if s["official_km"] else "(no official length: not checked)")
        log(f"{s['id']}: drawn {s['drawn_km']} km {check}; by kind {s['km_by_kind']}; gaps {s['gaps'] or 'none'}")
    return {"out": out, "fc": fc, "built": built}


# ---------------------------------------------------------------------------------------------- the street context

CONTEXT_DIR = D.config.REPO_ROOT / "data" / "corridors" / "context"
CONTEXT_ROADS = {"motorway": 0, "trunk": 0, "primary": 1, "secondary": 2, "tertiary": 3,
                 "motorway_link": 3, "trunk_link": 3, "primary_link": 3}
CONTEXT_PLACES = {"place=suburb": 0, "place=quarter": 1, "place=neighbourhood": 1, "place=village": 1,
                  "place=town": 0, "place=city": 0, "place=locality": 2}


def context(coords: list, osm: dict, margin_km: float = 2.0, tol_m: float = 8.0, basemap: dict | None = None,
            metro: dict | None = None, skip_ways=None, budget_kb: float | None = None) -> dict:
    """The streets and locality names around a drawn line, for the line page's map (which has no street basemap):
    {bbox, roads [[class 0-3, name, [[lon, lat]...]]], places [[name, rank 0-2, lon, lat]], attribution}. From the
    OpenStreetMap area file; written beside the drawing (data/corridors/context/<metro line>.json) because the export
    runs where the extract is not. `coords` is one line ([[lon, lat]...]) or several parts of one metro line
    ([[[lon, lat]...]...]: the reaches of a phase), each measured on its own.

    With a basemap (style v2, corridor_basemap.py) the street map's other layers too (_richer), kept within a size
    budget (CONTEXT_BUDGET_KB gzipped): the first of the LEVELS that fits, each simplifying more and keeping the
    lesser roads, the streets and small parks closer to the line."""
    import gzip
    import json
    parts = coords if coords and isinstance(coords[0][0], (list, tuple)) else [coords]
    coords = [c for part in parts for c in part]
    lons = [c[0] for c in coords]
    lats = [c[1] for c in coords]
    dlat = margin_km / 110.574
    dlon = margin_km / (111.320 * math.cos(math.radians(sum(lats) / len(lats))))
    w, s, e, n = min(lons) - dlon, min(lats) - dlat, max(lons) + dlon, max(lats) + dlat
    box = (w, s, e, n)
    loc = V.Local((w + e) / 2, (s + n) / 2)
    places, seen = [], set()
    for p in osm.get("points") or []:
        rank = CONTEXT_PLACES.get(p.get("tag"))
        if rank is None or not (w <= p["lon"] <= e and s <= p["lat"] <= n) or (p["name"], rank) in seen:
            continue
        seen.add((p["name"], rank))
        places.append([p["name"], rank, round(p["lon"], 5), round(p["lat"], 5)])
    base = {"bbox": [round(w, 5), round(s, 5), round(e, 5), round(n, 5)], "places": places,
            "attribution": D.ATTRIBUTION, "source": osm.get("source"), "made_at": osm.get("made_at")}
    if not basemap:
        return {**base, "roads": _major_roads(osm, box, loc, tol_m)}
    near = _Near(parts, loc)
    budget = (budget_kb if budget_kb is not None else CONTEXT_BUDGET_KB) * 1024
    metro_layer = _metro_around(metro, box, skip_ways=set(skip_ways or ()), loc=loc, tol_m=tol_m) if metro else None
    out = None
    for k, lv in enumerate(LEVELS):
        out = {**base, "roads": _major_roads(osm, box, loc, lv["tol"], near, lv["cls_km"]),
               **_richer(basemap, box, loc, near, lv), "level": k}
        if metro_layer:
            out["metro"] = metro_layer
        if len(gzip.compress(json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode(), 9)) <= budget:
            break
    return out


CONTEXT_BUDGET_KB = 150   # a line page's street context, gzipped (coordinator, 9 December 2026)
# from the richest down: road simplification (m), how far from the line each lesser road class is kept (km; None:
# the whole box), streets (km, m), areas (simplification m, smallest park ha), landmarks kept
LEVELS = [
    {"tol": 10, "cls_km": {2: None, 3: 1.5}, "minor_km": 0.8, "minor_tol": 10, "area_tol": 12, "green_ha": 1.0, "lm": 100},
    {"tol": 14, "cls_km": {2: 1.5, 3: 1.0}, "minor_km": 0.6, "minor_tol": 12, "area_tol": 16, "green_ha": 2.0, "lm": 80},
    {"tol": 18, "cls_km": {2: 1.2, 3: 0.7}, "minor_km": 0.45, "minor_tol": 14, "area_tol": 20, "green_ha": 3.0, "lm": 70},
    {"tol": 22, "cls_km": {2: 1.0, 3: 0.5}, "minor_km": 0.3, "minor_tol": 16, "area_tol": 25, "green_ha": 5.0, "lm": 60},
    {"tol": 26, "cls_km": {1: 1.5, 2: 0.7, 3: 0.35}, "minor_km": 0.2, "minor_tol": 18, "area_tol": 30, "green_ha": 8.0,
     "lm": 50},
]


class _Near:
    """distances from the drawn line (local metres), on a grid for speed; `coords` one line or a list of its parts"""

    def __init__(self, coords: list, loc, cell: float = 250.0):
        self.loc, self.cell, self.grid = loc, cell, {}
        parts = coords if coords and isinstance(coords[0][0], (list, tuple)) else [coords]
        dense = []
        for part in parts:
            pts = [loc.xy(c) for c in part]
            for a, b in zip(pts, pts[1:]):
                k = max(1, int(math.dist(a, b) // 50))
                dense += [(a[0] + (b[0] - a[0]) * i / k, a[1] + (b[1] - a[1]) * i / k) for i in range(k)]
            dense += pts[-1:]
        for q in dense:
            self.grid.setdefault((int(q[0] // cell), int(q[1] // cell)), []).append(q)

    def km(self, p, limit_km: float = 3.0) -> float:
        q = self.loc.xy(p)
        r = int(limit_km * 1000 // self.cell) + 1
        gx, gy = int(q[0] // self.cell), int(q[1] // self.cell)
        best = math.inf
        for ring in range(r + 1):
            for dx in range(-ring, ring + 1):
                for dy in (range(-ring, ring + 1) if abs(dx) == ring else (-ring, ring)):
                    for a in self.grid.get((gx + dx, gy + dy), ()):
                        best = min(best, math.hypot(q[0] - a[0], q[1] - a[1]))
            if best <= ring * self.cell:
                break
        return best / 1000.0

    def within(self, pts, km: float) -> bool:
        return any(self.km(p, km) <= km for p in pts[:: max(1, len(pts) // 6)] + pts[-1:])


def _simp(pts, loc, tol):
    xy = [loc.xy(p) for p in pts]
    keep = V.simplify(xy, tol) if len(xy) > 2 else list(range(len(xy)))
    return [[round(pts[i][0], 5), round(pts[i][1], 5)] for i in keep]


def _major_roads(osm: dict, box: tuple, loc, tol: float, near: "_Near | None" = None, cls_km: dict | None = None):
    w, s, e, n = box
    roads = []
    for r in osm.get("roads") or []:
        cls = CONTEXT_ROADS.get(r.get("hw"))
        if cls is None:
            continue
        pts = [(x, y) for _i, x, y in r["nodes"]]
        if not any(w <= x <= e and s <= y <= n for x, y in pts):
            continue
        lim = (cls_km or {}).get(cls)
        if near and lim is not None and not near.within(pts, lim):
            continue
        roads.append([cls, r.get("name") or "", _simp(pts, loc, tol)])
    return roads


METRO_COLOURS = {"red": "#d6332e", "blue": "#2f6fc0", "yellow": "#f2c200", "green": "#2e9a4a", "violet": "#7d3fb8",
                 "purple": "#86379d", "pink": "#e0558f", "magenta": "#b8317b", "orange": "#e57d25", "grey": "#8a8a8a",
                 "gray": "#8a8a8a", "aqua": "#1aa2bf", "brown": "#8b5a2b", "gold": "#b8902a", "golden": "#b8902a",
                 "silver": "#9a9ea3", "rapid": "#5b6abf"}
LANDMARK_RANK = {"hospital": 0, "sight": 1, "rail": 1, "airport": 1, "education": 2, "worship": 3, "mall": 3, "bus": 4}


def _richer(bm: dict, box: tuple, loc, near: _Near, lv: dict) -> dict:
    """Style v2's street context from the basemap (corridor_basemap.py), at one level of detail (LEVELS): streets
    near the line, parks, forests and water, rivers, landmarks (the most important first) and the local-language
    names of places."""
    w, s, e, n = box

    def inside(x, y):
        return w <= x <= e and s <= y <= n
    roads = []
    for cls, name, _local, pts in bm.get("roads") or []:
        if cls < 4 or not any(inside(x, y) for x, y in pts) or not near.within(pts, lv["minor_km"]):
            continue
        roads.append([4, name or "", _simp(pts, loc, lv["minor_tol"])])
    areas = []
    for kind, rings in bm.get("areas") or []:
        if not any(inside(x, y) for r in rings for x, y in r[:: max(1, len(r) // 10)]):
            continue
        from .corridor_basemap import _area_ha
        ha = sum(_area_ha(r) for r in rings)
        small = lv["green_ha"] if kind == "green" else lv["green_ha"] / 4
        if ha < small and not (ha >= small / 4 and near.within([p for r in rings for p in r], 0.3)):
            continue
        rs = [r for r in (_simp(r, loc, lv["area_tol"]) for r in rings) if len(r) >= 4]
        if rs:
            areas.append([kind, rs])
    waterways = [[name, _simp(pts, loc, lv["area_tol"])] for name, pts in bm.get("waterways") or []
                 if any(inside(x, y) for x, y in pts)]
    cand, seen = [], set()
    for cat, name, local, x, y, wt in bm.get("landmarks") or []:
        if not inside(x, y) or (cat, name) in seen:
            continue
        seen.add((cat, name))
        d = near.km((x, y))
        # near the line first, then by weight (a mapped area, a Wikidata entry)
        cand.append(((d > 1.0, -wt, d), [cat, name, local, round(x, 5), round(y, 5), wt]))
    # a mix of kinds (a city's hospitals alone would fill the list): one of each kind in turn, the more important
    # kinds first in each turn
    by_kind: dict[str, list] = {}
    for k, r in sorted(cand, key=lambda t: t[0]):
        by_kind.setdefault(r[0], []).append(r)
    kinds = sorted(by_kind, key=lambda c: LANDMARK_RANK.get(c, 5))
    landmarks = []
    while len(landmarks) < lv["lm"] and any(by_kind.values()):
        for c in kinds:
            if by_kind[c] and len(landmarks) < lv["lm"]:
                landmarks.append(by_kind[c].pop(0))
    local_places = {p[0]: p[4] for p in bm.get("places") or [] if p[4] and inside(p[2], p[3])}
    return {"roads_minor": roads, "areas": areas, "waterways": waterways, "landmarks": landmarks,
            "local_names": {"places": local_places}, "lang": bm.get("lang")}


def _metro_around(metro: dict, box: tuple, skip_ways: set, loc, tol_m: float) -> dict:
    """The running metro lines in the box, each in its colour (its OpenStreetMap route's colour), and their stations."""
    w, s, e, n = box
    import re

    def by_name(name: str) -> str:
        m = re.search(r"\b(" + "|".join(METRO_COLOURS) + r")\s+line\b", name or "", re.I)
        return METRO_COLOURS[m.group(1).lower()] if m else ""

    colour_of: dict[int, tuple[str, str]] = {}
    for r in sorted(metro.get("relations") or [], key=lambda r: not r["tags"].get("colour")):
        col = (r["tags"].get("colour") or "").strip().lower()
        col = METRO_COLOURS.get(col, col if col.startswith("#") else "") or by_name(r["tags"].get("name") or "")
        if not col:
            continue
        for wid in r["ways"]:
            colour_of.setdefault(wid, (col, r["tags"].get("name") or ""))
    lines = []
    for wy in metro.get("ways") or []:
        t = wy["tags"]
        if t.get("railway") not in ("subway", "light_rail", "monorail") or t.get("service") or wy["id"] in skip_ways:
            continue
        pts = wy["coords"]
        if not any(w <= x <= e and s <= y <= n for x, y in pts):
            continue
        col, name = colour_of.get(wy["id"], (by_name(t.get("name") or "") or "#8a8a8a", t.get("name") or ""))
        xy = [loc.xy(p) for p in pts]
        keep = V.simplify(xy, tol_m) if len(xy) > 2 else list(range(len(xy)))
        lines.append([col, name, [[round(pts[i][0], 5), round(pts[i][1], 5)] for i in keep]])
    stations, seen = [], set()
    for st in metro.get("stations") or []:
        t = st["tags"]
        if t.get("railway") not in ("station", "halt") or not (w <= st["lon"] <= e and s <= st["lat"] <= n):
            continue
        nm = t.get("name:en") or t.get("name")
        if not nm or nm in seen:
            continue
        seen.add(nm)
        stations.append([nm, round(st["lon"], 5), round(st["lat"], 5)])
    return {"lines": lines, "stations": stations}


def write_context(metro_line: str, ctx: dict, directory: Path | None = None) -> Path:
    import json
    out = Path(directory or CONTEXT_DIR) / f"{metro_line}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(ctx, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return out


# ---------------------------------------------------------------------------------------------- drafting a spec

GENERIC_WORDS = {"metro", "station", "stn", "rly", "railway", "the", "of", "and"}


def _ntokens(s: str) -> list[str]:
    """a name's words as compared across spellings: no case or punctuation, no h, no doubled letters, digits kept,
    none of the words a station's name carries ("Chhattarpur Metro Station" -> ["catarpur"])"""
    import re
    s = re.sub(r"\(.*?\)", " ", (s or "").lower())
    out = []
    for w in re.findall(r"[a-z]+|\d+", s):
        if w in GENERIC_WORDS:
            continue
        out.append(w if w.isdigit() else re.sub(r"(.)\1+", r"\1", w.replace("h", "")))
    return out


def _name_score(official: str, osm: str) -> int | None:
    import re
    """0 the same name; 1 one name is the other's first or last words ("Anaj Mandi" of "Anaj Mandi Narela"); None
    no match. Numbers must agree ("Rohini Sector 25" is not "Rohini Sector 18, 19")."""
    a, b = _ntokens(official), _ntokens(osm)
    if not a or not b:
        return None
    def joined(t):
        return re.sub(r"(.)\1+", r"\1", "".join(t))
    if joined(a) == joined(b) or sorted(a) == sorted(b):   # "Sector-25 Rohini" = "Rohini Sector 25"; "J.J." = "JJ"
        return 0
    sa, sb = (a, b) if len(a) <= len(b) else (b, a)
    if [t for t in sa if t.isdigit()] != [t for t in sb if t.isdigit()]:
        return None
    k = len(sa)
    if len("".join(sa)) >= 4 and 2 * k >= len(sb) and (sb[:k] == sa or sb[-k:] == sa):
        return 1
    return None


def propose(names: list[str], metro: dict, points: dict, bbox: tuple, max_hop_km: float = 6.0) -> dict:
    """For an official station list (in order): the OpenStreetMap station node or named place each name matches
    (nearest the previous match where several do), and the OpenStreetMap ways that pass two or more of them, whatever
    their railway tag. A draft for a person to check, never a drawing: the spec records what is kept."""
    w, s, e, n = bbox

    def inside(o):
        return w <= o["lon"] <= e and s <= o["lat"] <= n

    nodes = [o for o in metro.get("stations") or [] if inside(o) and
             (o["tags"].get("railway") in ("station", "halt", "construction", "proposed")
              or o["tags"].get("public_transport") == "station"
              or "station" in (o["tags"].get("construction:railway"), o["tags"].get("proposed:railway")))]
    places = [p for p in points.values() if inside(p)]
    # a node matched exactly by one name is not offered to another by a looser match
    exact = {o["id"] for o in nodes for nm in names
             if _name_score(nm, o["tags"].get("name") or o["tags"].get("name:en") or "") == 0}
    used: set = set()
    out, prev = [], None
    for name in names:
        cands = []
        for o in nodes:
            if o["id"] in used:
                continue
            sc = _name_score(name, o["tags"].get("name") or o["tags"].get("name:en") or "")
            if sc is None:
                # an earlier or other name the node carries ("Gottigere" of "Kalena Agrahara"): a weaker match
                alts = [x for k in ("alt_name", "old_name", "official_name") for x in (o["tags"].get(k) or "").split(";")]
                scores = [v for v in (_name_score(name, x) for x in alts if x.strip()) if v is not None]
                sc = min(scores) + 1 if scores else None
            if sc and o["id"] in exact:
                continue
            if sc is not None:
                rw = o["tags"].get("railway")
                kind = "works" if rw in ("construction", "proposed") or "station" in (
                    o["tags"].get("construction:railway"), o["tags"].get("proposed:railway")) else "running"
                cands.append((sc, kind, o))
        pick = None
        if cands:
            def key(c):
                d = D.km_between((c[2]["lon"], c[2]["lat"]), prev) if prev else 0
                return (c[0], 0 if c[1] == "works" else 1, d)
            best = sorted(cands, key=key)
            near = [c for c in best if not prev or D.km_between((c[2]["lon"], c[2]["lat"]), prev) <= max_hop_km]
            pick = (near or best)[0]
        row = {"name": name}
        if pick:
            o = pick[2]
            row.update(osm=o["id"], osm_name=o["tags"].get("name"), kind=pick[1], score=pick[0],
                       lon=o["lon"], lat=o["lat"])
            used.add(o["id"])
            prev = (o["lon"], o["lat"])
        else:
            pl = sorted(((sc, p) for p in places if (sc := _name_score(name, p.get("name") or "")) is not None),
                        key=lambda x: (x[0], D.km_between((x[1]["lon"], x[1]["lat"]), prev) if prev else 0))
            pl = [x for x in pl if not prev or D.km_between((x[1]["lon"], x[1]["lat"]), prev) <= max_hop_km] or pl
            if pl:
                p = pl[0][1]
                row.update(near=p["id"], near_name=p.get("name"), near_tag=p.get("tag"), lon=p["lon"], lat=p["lat"])
                prev = (p["lon"], p["lat"])
            else:
                row["between"] = True
        out.append(row)
    placed = [(r["lon"], r["lat"]) for r in out if r.get("lon") is not None]
    ways = []
    skip = {"yard", "siding", "crossover", "spur"}
    for wy in metro.get("ways") or []:
        if wy["tags"].get("service") in skip or len(wy["coords"]) < 2:
            continue
        if not any(w <= c[0] <= e and s <= c[1] <= n for c in wy["coords"][::5] + [wy["coords"][-1]]):
            continue
        hits = sum(1 for p in placed if project(wy["coords"], p)[1] <= 150)
        if hits >= 2 or (hits == 1 and D.line_km(wy["coords"]) < 3):
            ways.append({"id": wy["id"], "hits": hits, "km": round(D.line_km(wy["coords"]), 2),
                         "railway": wy["tags"].get("railway"), "name": wy["tags"].get("name"),
                         "tunnel": wy["tags"].get("tunnel"), "bridge": wy["tags"].get("bridge")})
    return {"stations": out, "ways": sorted(ways, key=lambda x: -x["hits"])}
