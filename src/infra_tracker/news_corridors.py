"""Drawn corridors for news stories: data/corridors/<name>.geojson (`tracker corridors draw`, corridor_draw.py).

A story whose tenders are drawn there (matched by tender number) gets:
  - the drawn lines for its map (news_pictures.corridor_map): GMRC's own route from its tender drawings where the
    feature says `estimated: false`, our estimate from the stations the tenders name otherwise;
  - facts for the writer and the checks: the stations of each package, in order, from the tender documents the GeoJSON
    cites per station (drawings, addenda), with those documents as sources. Cited as "GMRC tender documents"; the
    drawings themselves are never reproduced or linked, only the agency's own tender page or addendum.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import config

DIR = config.REPO_ROOT / "data" / "corridors"
_REF = re.compile(r"tender reference: (.+)$", re.I)
_URL = re.compile(r"https?://\S+?(?=[)\s]|$)")


def _norm(ref: str | None) -> str:
    return re.sub(r"[\s–—-]+", "", ref or "").upper()


def _stations(p: dict) -> list[dict]:
    st = p.get("stations") or []
    return json.loads(st) if isinstance(st, str) else st


def _ordered(stations: list[dict]) -> list[dict]:
    """Along the line: by chainage when every station has one (a drawing's own order), else the GeoJSON's order."""
    if stations and all(s.get("chainage_m") is not None for s in stations):
        return sorted(stations, key=lambda s: s["chainage_m"])
    return sorted(stations, key=lambda s: s.get("order") or 0)


def for_story(story: dict, root: Path | None = None) -> dict | None:
    """{name, fc, features} for the drawn corridor whose tender numbers the story's facts name, else None."""
    refs = {_norm(m.group(1)) for ln in (story.get("facts") or {}).get("lines") or [] if (m := _REF.search(ln))}
    if not refs:
        return None
    for path in sorted((root or DIR).glob("*.geojson")):
        if path.stem.endswith("-official"):
            continue
        try:
            fc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        feats = [f for f in fc.get("features") or [] if _norm((f.get("properties") or {}).get("tender_no")) in refs]
        if feats:
            feats.sort(key=lambda f: (f.get("properties") or {}).get("package") or 0)
            return {"name": path.stem, "fc": fc, "features": feats}
    return None


def _public_url(src: dict) -> str | None:
    """The agency's own page for a document: a drawing kept on a file host is cited by the addendum that links it."""
    url = src.get("url") or ""
    if "gujaratmetrorail.com" in url or url.endswith(".pdf") and "drive.google" not in url:
        return url
    m = _URL.search(src.get("where") or "")
    return m.group(0) if m else None


def _doc_name(src: dict) -> str:
    t = src.get("title") or ""
    kind = ("alignment drawing" if re.search(r"(?i)alignment", t) else "pier location plan"
            if re.search(r"(?i)pier location", t) else "addendum" if re.search(r"(?i)addendum", t) else
            "notice inviting tender" if re.search(r"(?i)notice inviting", t) else "")
    m = re.search(r"STNS\+VDCT\s*[–-]\s*(\d+)/(\d{4})", t)
    return "GMRC tender documents" + (f": tender {m.group(1)}/{m.group(2)}" if m else "") + (f", {kind}" if kind else "")


def facts(cor: dict) -> tuple[list[dict], list[dict]]:
    """(fact lines for the writer, the documents they come from) from the drawn corridor's own properties."""
    lines, docs = [], {}
    ring: list[tuple[int, list[str]]] = []
    # a station cites a document by id; the corridor's own list has its full record (and where a drawing is linked)
    full = {s.get("id"): s for s in cor["fc"].get("sources") or [] if s.get("id")}
    for f in cor["features"]:
        p = f.get("properties") or {}
        n = p.get("package")
        st = _ordered([s for s in _stations(p) if s.get("role", "station") == "station"])
        names = [s["name"] for s in st]
        srcs = [{**x, **full.get(x.get("id"), {})} for s in st for x in s.get("sources") or []]
        for s in srcs:
            if _public_url(s):
                docs.setdefault(_public_url(s), {"name": _doc_name(s), "url": _public_url(s), "tier": "official",
                                                 "date": s.get("date")})
        url = next((_public_url(s) for s in srcs if _public_url(s)), None)
        if not names:
            continue
        if p.get("estimated") is False:
            what = "pier location plan" if re.search(r"(?i)pier", json.dumps(p.get("drawing") or "")) else \
                "alignment drawing"
            lines.append({"claim": f"Package {n} stations along the line, from GMRC's {what} in the tender documents "
                                   f"({p.get('tender_no')}): {', '.join(names)}",
                          "tier": "official", "source_name": "GMRC tender documents", "source_url": url})
        else:
            ring.append((n, names))
            lines.append({"claim": f"Package {n} stations, named in Addendum no. 1 to its tender ({p.get('tender_no')}): "
                                   f"{', '.join(names)}",
                          "tier": "official", "source_name": "GMRC tender documents", "source_url": url})
    if len(ring) > 1:
        total = sum(len(x) for _n, x in ring)
        nums = sorted(n for n, _x in ring)
        lines.append({"claim": f"Stations named in the addenda to packages {nums[0]} to {nums[-1]} together: {total}",
                      "tier": "official", "source_name": "GMRC tender documents", "source_url": None})
    official = [p["package"] for f in cor["features"] if (p := f.get("properties") or {}).get("estimated") is False]
    if official:
        lines.append({"claim": "On Kaam Chalu Hai's map, " + ("Packages " if len(official) > 1 else "Package ")
                               + " and ".join(str(n) for n in official)
                               + " follow GMRC's tender drawings; the other packages are our estimate from the stations "
                                 "GMRC names, not the official alignment",
                      "tier": "tracker", "source_name": "Kaam Chalu Hai's corridor drawing", "source_url": None})
    return lines, list(docs.values())
