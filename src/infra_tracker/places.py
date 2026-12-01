"""Populated places for the citizen map: GeoNames (CC BY 4.0) -> app/public/data/geo/places.geojson.

    uv run tracker places-fetch        # download the GeoNames originals once into data/originals/geonames/
    uv run tracker citizen-export      # then writes geo/places.geojson from the stored originals (no network)

Originals (kept as downloaded, each with a `.sha256` file; provenance in `SOURCE.json`):
    IN.zip                  every GeoNames feature in India (the `geoname` table, tab-separated)
    alternatenames-IN.zip   alternate names for those features (`alternatenamesV2` format), for Hindi / Telugu names
    admin1CodesASCII.txt    admin1 code -> name (a fallback when a point falls outside every state polygon)

Kept: populated places (feature class P) in India that are a national or state capital (PPLC, PPLA), a district
headquarters (PPLA2), or any other populated place (PPL, PPLA3, PPLA4, PPLG) of at least MIN_POPULATION people.
Sections of cities (PPLX), localities, farms, religious, historical, abandoned and destroyed places are dropped.
The state comes from NHAI's state polygons (point in polygon), so it matches the rest of the export.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import config, geo

SOURCE = "geonames"
LICENCE = "CC BY 4.0"
LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/"
ATTRIBUTION = "Places: GeoNames (geonames.org), CC BY 4.0"
DUMP = "https://download.geonames.org/export/dump/"
FILES = {
    "IN.zip": DUMP + "IN.zip",
    "alternatenames-IN.zip": DUMP + "alternatenames/IN.zip",
    "admin1CodesASCII.txt": DUMP + "admin1CodesASCII.txt",
}
ORIGINALS = config.DATA_DIR / "originals" / "geonames"

MIN_POPULATION = 20_000
ALWAYS = {"PPLC", "PPLA", "PPLA2"}  # kept whatever the population
OTHER = {"PPL", "PPLA3", "PPLA4", "PPLG"}  # kept when population >= MIN_POPULATION
LANGS = ("hi", "te")  # names kept besides English; more locales can be added without a contract change
DECIMALS = 4  # ~11 m

# geoname table columns (https://download.geonames.org/export/dump/readme.txt)
G_ID, G_NAME, G_ASCII, G_LAT, G_LON, G_CLASS, G_CODE, G_CC, G_ADMIN1, G_ADMIN2, G_POP = 0, 1, 2, 4, 5, 6, 7, 8, 10, 11, 14
# alternatenamesV2 columns
A_GID, A_LANG, A_NAME, A_PREF, A_SHORT, A_COLLOQ, A_HIST = 1, 2, 3, 4, 5, 6, 7


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# fetch (once; the export never touches the network)
# ---------------------------------------------------------------------------

def fetch(dest: Path = ORIGINALS, *, force: bool = False, transport=None) -> dict:
    """Download the GeoNames originals into `dest` with a `.sha256` per file and SOURCE.json."""
    import httpx

    dest.mkdir(parents=True, exist_ok=True)
    record = {"source": "GeoNames", "url": "https://www.geonames.org/", "dump": DUMP, "licence": LICENCE,
              "licence_url": LICENCE_URL, "attribution": ATTRIBUTION, "files": {}}
    with httpx.Client(timeout=300, follow_redirects=True, transport=transport,
                      headers={"User-Agent": "infra-tracker/0.1 (citizen map place names)"}) as client:
        for name, url in FILES.items():
            path = dest / name
            if path.exists() and not force:
                prev = _read_source(dest).get("files", {}).get(name, {})
                record["files"][name] = prev or {"url": url, "bytes": path.stat().st_size,
                                                 "sha256": sha256_file(path)}
                continue
            tmp = path.with_name(f".{name}.part")
            with client.stream("GET", url) as resp:
                resp.raise_for_status()
                with tmp.open("wb") as f:
                    for chunk in resp.iter_bytes(1 << 16):
                        f.write(chunk)
                last_modified = resp.headers.get("last-modified")
            tmp.replace(path)
            digest = sha256_file(path)
            (dest / f"{name}.sha256").write_text(f"{digest}  {name}\n")
            record["files"][name] = {"url": url, "bytes": path.stat().st_size, "sha256": digest,
                                     "last_modified": last_modified,
                                     "fetched_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat()}
    (dest / "SOURCE.json").write_text(json.dumps(record, indent=1) + "\n")
    return record


def _read_source(dest: Path) -> dict:
    try:
        return json.loads((dest / "SOURCE.json").read_text())
    except (OSError, ValueError):
        return {}


def verify(dest: Path = ORIGINALS) -> list[str]:
    """Problems with the stored originals ([] when every file is present and matches its recorded sha256)."""
    rec = _read_source(dest)
    errs = []
    for name in FILES:
        path, want = dest / name, (rec.get("files", {}).get(name) or {}).get("sha256")
        if not path.exists():
            errs.append(f"{name}: missing")
        elif want and sha256_file(path) != want:
            errs.append(f"{name}: sha256 differs from SOURCE.json")
    return errs


# ---------------------------------------------------------------------------
# build
# ---------------------------------------------------------------------------

def _zip_text(path: Path, member: str) -> io.TextIOWrapper:
    z = zipfile.ZipFile(path)
    return io.TextIOWrapper(z.open(member), encoding="utf-8", newline="")


def _rows(fh) -> "csv.reader":
    return csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)


def select_rows(rows, adm2: dict | None = None) -> list[list[str]]:
    """GeoNames rows (lists of columns) -> the populated places kept, in file order. With `adm2`, also collects
    district (ADM2) populations into it, keyed (admin1 code, admin2 code)."""
    out = []
    for r in rows:
        if len(r) <= G_POP or r[G_CC] != "IN":
            continue
        if adm2 is not None and r[G_CLASS] == "A" and r[G_CODE] == "ADM2":
            adm2[(r[G_ADMIN1], r[G_ADMIN2])] = int(r[G_POP] or 0)
            continue
        if r[G_CLASS] != "P":
            continue
        code = r[G_CODE]
        pop = int(r[G_POP] or 0)
        if code in ALWAYS or (code in OTHER and pop >= MIN_POPULATION):
            out.append(r)
    return out


def local_names(rows, ids: set[str], langs=LANGS) -> dict[str, dict[str, str]]:
    """{geonameid: {lang: name}} from alternatenamesV2 rows: the preferred name, else the first one that is not
    short, colloquial or historic. `en` is read too (only the preferred one is used, see display_name)."""
    best: dict[tuple[str, str], tuple[int, str]] = {}
    for r in rows:
        if len(r) <= A_HIST or r[A_GID] not in ids or (r[A_LANG] not in langs and r[A_LANG] != "en"):
            continue
        if r[A_COLLOQ] == "1" or r[A_HIST] == "1":
            continue
        score = 2 if r[A_PREF] == "1" else 0 if r[A_SHORT] == "1" else 1
        if r[A_LANG] == "en" and score < 2:
            continue
        key = (r[A_GID], r[A_LANG])
        name = r[A_NAME].strip()
        if name and (key not in best or score > best[key][0]):
            best[key] = (score, name)
    out: dict[str, dict[str, str]] = {}
    for (gid, lang), (_, name) in best.items():
        out.setdefault(gid, {})[lang] = name
    return out


def admin1_names(fh) -> dict[str, str]:
    """admin1CodesASCII rows "IN.40<TAB>Telangana<TAB>Telangana<TAB>1254788" -> {"40": "Telangana"}."""
    out = {}
    for r in _rows(fh):
        if len(r) >= 2 and r[0].startswith("IN."):
            out[r[0][3:]] = r[1]
    return out


# GeoNames' ASCII name is an old or garbled spelling for a few places people know by another name
NAME_OVERRIDES = {"Panjim": "Panaji", "Chanda": "Chandrapur", "Kalimpong, Kruketi": "Kalimpong"}
CODE_RANK = {"PPLC": 0, "PPLA": 1, "PPLA2": 2}  # which record wins when a town is listed twice


def display_name(row: list[str], english: str | None = None) -> str:
    """English display name: GeoNames' preferred English name when it is plain ASCII, else its ASCII name (its
    `name` column carries transliteration marks, e.g. Karīmnagar)."""
    n = english if english and english.isascii() else (row[G_ASCII] or row[G_NAME])
    n = re.sub(r"\s+", " ", n.strip())
    return NAME_OVERRIDES.get(n, n)


def _near(a: list[float], b: list[float], km: float) -> bool:
    import math
    k = math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot((a[0] - b[0]) * k, a[1] - b[1]) * 111.32 <= km


DUP_KM = 6  # the same name this close is one town listed twice (e.g. Amaravati: a PPL and the PPLA)
# Populations checked by hand and found wrong in GeoNames (2026-11): set to unknown, so the place is kept only if
# it is a capital or district HQ. Reason recorded in the output.
POPULATION_REVIEW = {
    "1258393": "Rasapudipalem: a Visakhapatnam locality listed with a city-sized population",
    "1262111": "Najafgarh: the population of the Delhi municipal zone, not of the town",
}
DISTRICT_COPY_MIN = 100_000  # a town listing exactly its district's population (>= this) has the district's figure


def checked_pop(r: list[str], adm2: dict) -> tuple[int | None, str | None]:
    """(population, reason it was dropped). GeoNames sometimes copies a district's population onto its
    headquarters town (Nowrangapur, Kallakurichi): a non-capital town with 98 %+ of its district's figure."""
    pop = int(r[G_POP] or 0) or None
    if r[G_ID] in POPULATION_REVIEW:
        return None, POPULATION_REVIEW[r[G_ID]]
    if pop and pop >= DISTRICT_COPY_MIN and r[G_CODE] not in ("PPLA", "PPLC"):
        district = adm2.get((r[G_ADMIN1], r[G_ADMIN2])) or 0
        if district and pop >= 0.98 * district:
            return None, f"population {pop:,} is its district's ({district:,})"
    return pop, None


def name_key(name: str) -> str:
    """Spelling-insensitive key for duplicate detection: consonants only, doubled letters collapsed, so
    Ramgundam / Ramagundam or Koratla / Korutla compare equal."""
    s = re.sub(r"[^a-z]", "", name.casefold())
    s = re.sub(r"[aeiouyh]", "", s)
    return re.sub(r"(.)\1+", r"\1", s)


def build(rows, alt_rows, admin1: dict[str, str], states: geo.AreaIndex | None, source: dict | None = None,
          adm2: dict | None = None) -> dict:
    """The places FeatureCollection (see DATA_CONTRACT.md, geo/places.geojson). `adm2`: district populations
    (collected from `rows` when not given)."""
    from .sources.nhai_datalake import canon_state

    adm2 = {} if adm2 is None else adm2
    kept, fixes, pops = [], [], {}
    for r in select_rows(rows, adm2):
        pop, why = checked_pop(r, adm2)
        if why:
            fixes.append({"id": int(r[G_ID]), "name": display_name(r), "reason": why})
        if r[G_CODE] in ALWAYS or (pop or 0) >= MIN_POPULATION:
            kept.append(r)
            pops[r[G_ID]] = pop
    names = local_names(alt_rows, {r[G_ID] for r in kept})
    # capitals and district HQs first, then by population, so a duplicate merges into the better record
    kept.sort(key=lambda r: (CODE_RANK.get(r[G_CODE], 9), -(pops[r[G_ID]] or 0), int(r[G_ID])))
    feats: list[dict] = []
    by_name: dict[str, list[dict]] = {}
    for r in kept:
        local = names.get(r[G_ID], {})
        name = display_name(r, local.get("en"))
        pt = [round(float(r[G_LON]), DECIMALS), round(float(r[G_LAT]), DECIMALS)]
        pop = pops[r[G_ID]]
        dup = next((f for f in by_name.get(name_key(name), []) if _near(f["geometry"]["coordinates"], pt, DUP_KM)), None)
        if dup is not None:
            p = dup["properties"]
            p["pop"] = max(p["pop"] or 0, pop or 0) or None
            for lang in LANGS:
                if lang not in p["names"] and local.get(lang):
                    p["names"][lang] = local[lang]
            continue
        state = (states.lookup(pt) if states else None) or canon_state(admin1.get(r[G_ADMIN1]))
        f = {"type": "Feature", "id": int(r[G_ID]), "geometry": {"type": "Point", "coordinates": pt},
             "properties": {"name": name, "names": {lang: local[lang] for lang in LANGS if local.get(lang)},
                            "pop": pop, "code": r[G_CODE], "state": state}}
        feats.append(f)
        by_name.setdefault(name_key(name), []).append(f)
    feats.sort(key=lambda f: (CODE_RANK.get(f["properties"]["code"], 9) > 1, -(f["properties"]["pop"] or 0), f["id"]))
    return {"type": "FeatureCollection",
            "source": {"name": "GeoNames", "url": "https://www.geonames.org/", "licence": LICENCE,
                       "licence_url": LICENCE_URL, "attribution": ATTRIBUTION,
                       "files": {k: {"sha256": v.get("sha256"), "last_modified": v.get("last_modified")}
                                 for k, v in ((source or {}).get("files") or {}).items()},
                       "rule": (f"feature class P in India: PPLC, PPLA, PPLA2 always; PPL, PPLA3, PPLA4, PPLG with "
                                f"population >= {MIN_POPULATION:,}; the same name (or spelling variant) within {DUP_KM} km "
                                "merged"),
                       "population_dropped": sorted(fixes, key=lambda f: f["id"])},
            "features": feats}


def build_from_originals(dest: Path = ORIGINALS, states_fc: dict | None = None) -> dict | None:
    """places FeatureCollection from the stored originals, or None when they haven't been fetched."""
    if any(not (dest / n).exists() for n in FILES):
        return None
    states = geo.AreaIndex((f["properties"]["name"], f["geometry"]) for f in (states_fc or {}).get("features", [])
                           if f.get("properties", {}).get("name")) if states_fc else None
    adm2: dict = {}
    with _zip_text(dest / "IN.zip", "IN.txt") as fh:
        rows = select_rows(_rows(fh), adm2)
    with zipfile.ZipFile(dest / "alternatenames-IN.zip") as z:
        member = next(n for n in z.namelist() if n.endswith(".txt") and "readme" not in n.lower())
    with _zip_text(dest / "alternatenames-IN.zip", member) as fh:
        alt = list(_alt_filter(_rows(fh), {r[G_ID] for r in rows}))
    with (dest / "admin1CodesASCII.txt").open(encoding="utf-8", newline="") as fh:
        admin1 = admin1_names(fh)
    return build(rows, alt, admin1, states, _read_source(dest), adm2)


def _alt_filter(rows, ids):
    for r in rows:
        if len(r) > A_LANG and r[A_GID] in ids and (r[A_LANG] in LANGS or r[A_LANG] == "en"):
            yield r


def _cli(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="python -m infra_tracker.places", description=__doc__.split("\n\n")[0])
    ap.add_argument("--dest", default=str(ORIGINALS))
    ap.add_argument("--force", action="store_true", help="download again even if the files are present")
    a = ap.parse_args(argv)
    rec = fetch(Path(a.dest), force=a.force)
    print(json.dumps(rec, indent=1))
    errs = verify(Path(a.dest))
    if errs:
        print("\n".join(errs), file=sys.stderr)
    return 1 if errs else 0


if __name__ == "__main__":
    raise SystemExit(_cli())
