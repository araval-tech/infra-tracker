"""Package rosters (config/package_rosters.toml): the contract packages of a road as published sources list them,
matched to the tracker's records. docs/architecture.md, "Contract package rosters".

The tracker's cards start from what NHAI's Data Lake feed (and the agencies' pages) list; a contract package missing
there would never be seen. A roster starts from the other side. `attach` (citizen_export, contract 2.24) puts a
`package_roster` block on the road's card and on its section cards: every package with its sourced facts and what the
tracker holds for it:
    record   one record of the tracker is this package (`record` = its card id)
    listed   no record, but the source is a list that says what it is waiting for (`listed`: balance_for_award,
             awarded_not_started, tender; list_rosters.py also under_implementation, completed_list; `listed_on` its
             date), or the builder says it is done (`listed` completed,
             `listed_on` the day it gives or null, `listed_by` the kind of source that says so)
    none     no record and no status data found (`listed` progress_report: the last progress report found, `listed_on`)
The block is the only thing added: no rollup, total, status count, length, map layer or min row reads it, so a package
without a record is never counted as complete, late or under construction.

Matching is by rule, inside one road (one section, where the roster names it), one to one; anything not certain stays
unmatched with the reason in `why`: none_found | differs (same number, another stretch) | ambiguous (two records, or
two packages for one record) | overlaps (list_rosters.py: a record covers part of its km) | record_missing.
"""

from __future__ import annotations

import re
import tomllib
import unicodedata
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from . import config, names
from . import corridors as C

CONFIG_FILE = config.REPO_ROOT / "config" / "package_rosters.toml"
# best first: the government and its agencies; filings to an exchange or SEBI; the builder's own documents and pages;
# credit rating notes; specialist sites; news
KINDS = ("cabinet", "pib", "parliament", "audit", "appraisal", "nhai_list", "nhai_tender", "agency", "exchange_filing",
         "contractor_filing", "rating", "specialist", "news")
NOT_PRIMARY = ("specialist", "news")
LISTS = ("balance_for_award", "awarded_not_started", "tender", "progress_report")
WHY = ("none_found", "differs", "ambiguous", "overlaps", "record_missing")
SOURCE_KEYS = {"id", "kind", "publisher", "title", "url", "date", "list", "tender"}
ROAD_KEYS = {"id", "page", "sections", "totals", "no_total", "packages"}
PACKAGE_KEYS = {"label", "section", "from", "to", "km", "length_km", "contractor", "awarded", "value_cr", "source",
                "quote", "also", "correction", "record", "record_why", "agreement", "started", "completed", "parts"}
CORRIDOR_KEYS = {"page", "rows", "totals"}
TOTAL_KEYS = {"count", "scope", "source", "quote", "also", "parts", "table", "unexplained"}
PART_KEYS = {"label", "from", "to", "km", "source", "quote"}
_WORDS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
_MONTHS = {m: n for n, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def load(path: Path | None = None) -> dict:
    with open(path or CONFIG_FILE, "rb") as fh:
        return tomllib.load(fh)


# ---------------------------------------------------------------------------
# checks: every fact stands in a quote
# ---------------------------------------------------------------------------

def _norm(s: str) -> str:
    s = re.sub(r"[‐‑‒–—−]", "-", unicodedata.normalize("NFKC", s))
    return re.sub(r"\s+", " ", re.sub(r"\bm/s\.?\s*", "", s, flags=re.I)).strip().casefold()


def _numbers(text: str) -> set[float]:
    """Every number in a text: 1,234.5 -> 1234.5, a chainage 225+770 -> 225.77, "(-)0+270" -> -0.27."""
    t = _norm(text)
    out = set()
    for m in re.finditer(r"(\(-\)\s*)?(\d[\d,]*(?:\.\d+)?)(?:\+(\d{3}))?", t):
        v = float(m.group(2).replace(",", "")) + (int(m.group(3)) / 1000 if m.group(3) else 0)
        out.add(round(-v if m.group(1) else v, 4))
    return out | {float(n) for w, n in _WORDS.items() if re.search(rf"\b{w}\b", t)}


def _dates(text: str) -> set[str]:
    """Dates written 05-03-2021, 12/05/2021, 16.12.2021 (day first), 31-Jul-20, 7th March 2022 or October 12, 2022."""
    out = set()
    found = re.findall(r"(?<!\d)(\d{1,2})[-/.](\d{1,2}|[A-Za-z]{3})[-/.](\d{4}|\d{2})(?!\d)", text)
    found += re.findall(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9}),?\s+(\d{4})(?!\d)", text)
    found += [(d, m, y) for m, d, y in re.findall(r"([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})(?!\d)", text)]
    for d, m, y in found:
        mo = int(m) if m.isdigit() else _MONTHS.get(m[:3].lower(), 0)
        try:
            out.add(date(int(y) + (2000 if len(y) == 2 else 0), mo, int(d)).isoformat())
        except ValueError:
            continue
    return out


def ranges(p: dict) -> list[list[float]]:
    km = p.get("km") or []
    return [list(r) for r in km] if km and isinstance(km[0], list) else [list(km)] if km else []


def _source_errors(s: dict) -> list[str]:
    # an undated document has no date here (never the day it was read); a status list is nothing without its date
    errs = [f"missing {k}" for k in ("id", "kind", "publisher", "url", *(["date"] if s.get("list") else [])) if not s.get(k)]
    errs += [f"unknown key {k}" for k in sorted(set(s) - SOURCE_KEYS)]
    if s.get("kind") and s["kind"] not in KINDS:
        errs.append(f"unknown kind {s['kind']!r}")
    if s.get("url") and not str(s["url"]).startswith("https://"):
        errs.append("url must be https")
    if s.get("list") and s["list"] not in LISTS:
        errs.append(f"unknown list {s['list']!r}")
    try:
        if s.get("date") is not None:
            date.fromisoformat(str(s["date"]))
    except ValueError:
        errs.append("date must be YYYY-MM-DD")
    return errs


def _quote_errors(where: dict, sources: dict) -> list[str]:
    errs = []
    if not str(where.get("source") or "").strip():
        errs.append("missing source")
    elif where["source"] not in sources:
        errs.append(f"unknown source {where['source']!r}")
    q = str(where.get("quote") or "").strip()
    if len(q) < 8:
        errs.append("missing quote")
    elif names.redact_people(q) != q:
        errs.append("quote names a person")
    return errs


def _package_errors(p: dict, road: dict, sources: dict, corrections: dict) -> list[str]:
    errs = [f"unknown key {k}" for k in sorted(set(p) - PACKAGE_KEYS)]
    if not p.get("label"):
        errs.append("missing label")
    if p.get("section") and p["section"] not in (road.get("sections") or {}):
        errs.append(f"unknown section {p['section']!r}")
    if bool(p.get("record")) != bool(p.get("record_why")):
        errs.append("record and record_why go together")
    if p.get("correction"):
        c = corrections.get(p["correction"])
        if not c or not (c.get("package") or {}).get("quote"):
            errs.append(f"no package in corrections.toml entry {p['correction']!r}")
        elif _number(p.get("label") or "") != str(c["package"].get("no")):
            errs.append("label and the correction's package number differ")
        if not p.get("source"):  # the correction's own facts and sources, nothing repeated here
            return errs + (["without a source of its own, a correction entry takes only label and correction"]
                           if set(p) - {"label", "correction"} else [])
    errs += _quote_errors(p, sources)
    for a in p.get("also") or []:
        errs += [f"also: {e}" for e in _quote_errors(a, sources)]
    text = " | ".join(str(x.get("quote") or "") for x in [p, *(p.get("also") or [])])
    norm, nums = _norm(text), _numbers(text)
    for k in ("label", "from", "to", "contractor"):
        if p.get(k) and _norm(p[k]) not in norm:
            errs.append(f"{k} {p[k]!r} is not in a quote")
    for r in ranges(p):
        if len(r) != 2 or r[0] >= r[1]:
            errs.append(f"km must be [from, to]: {r}")
        errs += [f"km {v} is not in a quote" for v in r if round(float(v), 4) not in nums]
    for k in ("length_km", "value_cr"):
        if p.get(k) is not None and round(float(p[k]), 4) not in nums:
            errs.append(f"{k} {p[k]} is not in a quote")
    errs += [f"{k} {p[k]} is not in a quote" for k in ("awarded", "agreement", "started") if p.get(k) and p[k] not in _dates(text)]
    errs += _completed_errors(p, sources) + _part_errors(p, sources)
    if p.get("contractor") and names.possible_individual(p["contractor"]):
        errs.append("contractor may be a private individual")
    return errs


def _completed_errors(p: dict, sources: dict) -> list[str]:
    """What the builder says of a package being done: its own words name this package, and its day if one is given."""
    c = p.get("completed")
    if not c:
        return []
    errs = [f"completed: {e}" for e in _quote_errors(c, sources)] + [f"completed: unknown key {k}" for k in sorted(set(c) - {"on", "source", "quote"})]
    quote = str(c.get("quote") or "")
    if "complet" not in _norm(quote + " " + str((sources.get(c.get("source")) or {}).get("title") or "")):
        errs.append("completed: neither the quote nor the document's title says so")
    if _number(quote) != _number(p.get("label") or ""):
        errs.append("completed: the quote does not name this package")
    if c.get("on") and c["on"] not in _dates(quote):
        errs.append(f"completed: {c['on']} is not in the quote")
    return errs


def _part_errors(p: dict, sources: dict) -> list[str]:
    """Another document's packages on the same km: each in its own quote, together exactly the package's km."""
    parts, errs = p.get("parts") or [], []
    for x in parts:
        errs += [f"part {x.get('label')}: {e}" for e in _quote_errors(x, sources)]
        errs += [f"part {x.get('label')}: unknown key {k}" for k in sorted(set(x) - PART_KEYS)]
        text = str(x.get("quote") or "")
        errs += [f"part {x.get('label')}: {k} is not in the quote" for k in ("label", "from", "to") if _norm(x.get(k) or "?") not in _norm(text)]
        errs += [f"part {x.get('label')}: km {v} is not in the quote" for v in x.get("km") or [] if round(float(v), 4) not in _numbers(text)]
    edges = [x.get("km") or [None, None] for x in parts]
    if parts and (len(ranges(p)) != 1 or [edges[0][0], edges[-1][1]] != [float(v) for v in ranges(p)[0]]
                  or any(a[1] != b[0] for a, b in zip(edges, edges[1:]))):
        errs.append("parts do not make up the package's km exactly")
    return errs


def _cites(p: dict, source: str) -> bool:
    return any(x.get("source") == source for x in [p, *(p.get("also") or [])])


def _total_errors(t: dict, road: dict, sources: dict) -> list[str]:
    """A stated total has its number in the quote. `table`: the document states none and lists the packages one by one;
    the roster then has exactly that many packages that cite it."""
    errs = _quote_errors(t, sources) + [f"unknown key {k}" for k in sorted(set(t) - TOTAL_KEYS)]
    for a in t.get("also") or []:
        errs += [f"also: {e}" for e in _quote_errors(a, sources)]
    text = " | ".join(str(x.get("quote") or "") for x in [t, *(t.get("also") or [])])
    if t.get("scope") not in ("whole", "part", *(road.get("sections") or {})):
        errs.append(f"unknown scope {t.get('scope')!r}")
    if not isinstance(t.get("count"), int):
        errs.append("count must be a number")
    elif t.get("table"):
        n = sum(1 for p in road.get("packages") or [] if _cites(p, t.get("source")))
        if n != t["count"]:
            errs.append(f"{n} packages cite the list, not {t['count']}")
    elif float(t["count"]) not in _numbers(str(t.get("quote") or "")):
        errs.append(f"count {t.get('count')} is not in the quote")
    for x in t.get("parts") or []:
        if _norm(x.get("name") or "?") not in _norm(text) or float(x.get("count") or 0) not in _numbers(text):
            errs.append(f"part {x.get('name')!r} {x.get('count')} is not in a quote")
    if t.get("parts") and sum(x.get("count") or 0 for x in t["parts"]) != t.get("count"):
        errs.append("parts do not add up to the count")
    return errs


def validate(cfg: dict, corrections: list[dict] | None = None) -> list[str]:
    """Every problem in a roster file, as "where: what". A package without a source or a quote is one."""
    if corrections is None:
        from .enrich_extract import load_corrections
        corrections = load_corrections()
    by_corr = {c.get("id"): c for c in corrections}
    sources = {s.get("id"): s for s in cfg.get("source", [])}
    errs = [f"source {s.get('id')}: {e}" for s in cfg.get("source", []) for e in _source_errors(s)]
    ids = [s.get("id") for s in cfg.get("source", [])] + [r.get("id") for r in cfg.get("road", [])]
    errs += [f"duplicate id {i}" for i in sorted({i for i in ids if ids.count(i) > 1}, key=str)]
    for road in cfg.get("road", []):
        rid = road.get("id")
        errs += [f"road {rid}: unknown key {k}" for k in sorted(set(road) - ROAD_KEYS)]
        errs += [f"road {rid}: missing {k}" for k in ("id", "page", "packages") if not road.get(k)]
        totals = road.get("totals") or []
        if bool(road.get("no_total")) == any(t.get("scope") == "whole" for t in totals):
            errs.append(f"road {rid}: give the stated total for the whole road, or no_total (why there is none)")
        for t in totals:
            errs += [f"road {rid}, total {t.get('count')}: {x}" for x in _total_errors(t, road, sources)]
        seen = set()
        for p in road.get("packages") or []:
            key = (p.get("section"), _norm(p.get("label") or ""), str(p.get("km")))
            if key in seen:
                errs.append(f"road {rid}, {p.get('label')}: listed twice")
            seen.add(key)
            errs += [f"road {rid}, {p.get('label')}: {e}" for e in _package_errors(p, road, sources, by_corr)]
    pages = [r.get("page") for r in [*cfg.get("road", []), *cfg.get("corridor", [])]]
    errs += [f"page {i} is there twice" for i in sorted({i for i in pages if pages.count(i) > 1}, key=str)]
    for x in cfg.get("corridor", []):  # what list_rosters.py adds to the lists it reads
        where = f"corridor {x.get('page')}"
        errs += [f"{where}: unknown key {k}" for k in sorted(set(x) - CORRIDOR_KEYS)]
        if not x.get("page") or not (x.get("rows") or x.get("totals")):
            errs.append(f"{where}: give page, and rows or totals")
        errs += [f"{where}: row {t!r} is too short" for t in x.get("rows") or [] if len(t) < 20]
        errs += [f"{where}, total {t.get('count')}: {e}" for t in x.get("totals") or [] for e in _total_errors(t, x, sources)]
    return errs


# ---------------------------------------------------------------------------
# matching
# ---------------------------------------------------------------------------

_NO = re.compile(r"(?<![a-z])(?:pkg|package|pack|group)[\s.:-]*(?:no\.?\s*)?([ivxl]{1,6}|\d{1,3})(?:[\s-]?([ab]))?(?![a-z0-9])", re.I)


def _number(text: str) -> str | None:
    """The package number a label or a record's name carries: "Pkg-IV" -> "4", "Package VII B" -> "7B"."""
    m = _NO.search(_norm(text))
    if not m:
        return None
    n = int(m.group(1)) if m.group(1).isdigit() else C.roman_to_int(m.group(1))
    return f"{n}{(m.group(2) or '').upper()}" if n else None


def _overlap(a: list[float], b: list[float]) -> bool:
    o = min(a[1], b[1]) - max(a[0], b[0])
    la, lb = a[1] - a[0], b[1] - b[0]
    return o > 0 and o >= 0.9 * min(la, lb) and o >= 0.75 * max(la, lb)


def _agree(p: dict, r: dict) -> tuple[bool, bool, bool]:
    """(stretch agrees, both km ends agree, something contradicts) between a roster package and a record."""
    pk, rk = ranges(p), r["km"]
    km = bool(pk and rk) and any(_overlap(a, rk) for a in pk)
    ends = bool(pk and rk) and any(abs(a[0] - rk[0]) <= 1 and abs(a[1] - rk[1]) <= 1 for a in pk)
    a, b = p.get("length_km"), r["length_km"]
    length = bool(a and b) and abs(a - b) <= max(0.5, 0.02 * max(a, b))
    place = bool(p.get("from") and r["places"]) and (
        C.same_place(p["from"], r["places"][0]) and C.same_place(p["to"], r["places"][1]))
    against = bool((pk and rk and not km) or (a and b and not length))
    return km or place or (length and not (pk and rk)), ends or (place and length), against


def _same(p: dict, r: dict, *, only_series: bool) -> str:
    """"yes" | "differs" | "no". Same number and an agreeing stretch; without a number on one side, both km ends (or
    both end places and the length); on an expressway whose packages are one series, the number alone when nothing
    contradicts it."""
    stretch, ends, against = _agree(p, r)
    a, b = _number(p["label"]), r["number"]
    if a and b:
        if a != b:
            return "no"
        if stretch or (only_series and not against):
            return "yes"
        return "differs"
    if ends:
        return "yes"
    if not a and not b and not against and p.get("length_km") and r["length_km"]:
        la, lb = C.name_stem(p["label"]), C.name_stem(r["name"])
        return "yes" if la and la == lb else "no"
    return "no"


def records_of(card: dict) -> list[dict]:
    """The records a road's card lists as its packages, in one shape."""
    out = []
    for x in card.get("packages") or []:
        if x.get("role") == "works":
            km = [x["km_from"], x["km_to"]] if x.get("km_from") is not None and x.get("km_to") is not None else None
            out.append({"id": x["id"], "name": x.get("name") or "", "section": x.get("section"), "km": km,
                        "length_km": x.get("length_km"), "places": C.endpoint_pair(x.get("name"))})
    for x in (card.get("sx") or {}).get("packages") or []:
        km = C.km_ranges(x.get("package_name"))
        out.append({"id": x["id"], "name": x.get("name") or "", "section": None, "km": list(km[0]) if km else None,
                    "length_km": x.get("length_km"), "places": None})
    for r in out:
        r["number"] = _number(r["name"])
    return out


def match(road: dict, card: dict, known: set[str], corrections: dict[str, dict]) -> list[tuple[str | None, str | None]]:
    """(record id, why not) for every package of a road, in order. `known` = the ids of all exported cards."""
    recs, sections = records_of(card), road.get("sections") or {}
    series = bool(card.get("sx"))
    out: list[tuple[str | None, str | None]] = []
    for p in road["packages"]:
        # a correction entry is where the tracker's own record of that package comes from (with a source of its own the
        # package is matched like any other); `record` is a reviewed link
        fixed = corrections[p["correction"]]["entity"] if p.get("correction") and not p.get("source") else p.get("record")
        if fixed:
            out.append((fixed, None) if fixed in known else (None, "record_missing"))
            continue
        sec = sections.get(p.get("section"))
        found = {r["id"]: _same(p, r, only_series=series) for r in recs if not sec or r["section"] == sec}
        yes = [i for i, v in found.items() if v == "yes"]
        differs = "differs" in found.values() and (sec or series or not sections and not _repeats(recs))
        # ... and the rule must then reach the same record as the correction entry
        if p.get("correction") and yes and yes != [corrections[p["correction"]]["entity"]]:
            yes, differs = [], True
        out.append((yes[0], None) if len(yes) == 1 else
                   (None, "ambiguous" if yes else "differs" if differs else "none_found"))
    ids = [i for i, _ in out if i]
    return [(None, "ambiguous") if i and ids.count(i) > 1 else (i, w) for i, w in out]


def _repeats(recs: list[dict]) -> bool:
    """Package numbers repeat on this road (per state or phase), so the same number says nothing."""
    nos = [r["number"] for r in recs if r["number"]]
    return len(nos) != len(set(nos))


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------

def _src(s: dict, quote: str) -> dict:
    return {"kind": s["kind"], "publisher": s["publisher"], "title": s.get("title"), "url": s["url"],
            "date": s.get("date"), "news": s["kind"] in NOT_PRIMARY, "quote": quote}


def _corr_kind(url: str, cfg: dict) -> str:
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    return next((k for k in KINDS if host in cfg.get(f"{k}_hosts", [])), "contractor_filing")


def _from_correction(p: dict, c: dict, cfg: dict) -> dict:
    """A roster package whose facts stand in config/corrections.toml: the same facts, one source per quote."""
    k = c["package"]
    stretch = str(k.get("stretch") or "")
    srcs = [(k.get("source_url"), k.get("publisher"), k.get("quote")),
            (k.get("length_source_url"), k.get("length_publisher"), k.get("length_quote")),
            (c.get("contractor_source_url"), c.get("contractor_publisher"), c.get("contractor_quote")),
            *((s.get("url"), s.get("publisher"), s.get("quote")) for s in c.get("sources") or [])]
    seen, out = set(), []
    for url, pub, quote in srcs:
        if url and quote and (url, quote) not in seen:
            seen.add((url, quote))
            out.append(_src({"kind": _corr_kind(url, cfg), "publisher": pub or "", "url": url}, quote))
    return {"label": p["label"], "place": re.sub(r",?\s*km [\d.]+[–-][\d.]+$", "", stretch) or None,
            "km": [list(r) for r in C.km_ranges(stretch)], "length_km": k.get("length_km"),
            "contractor": c.get("contractor"),
            "awarded": str(c["date"]) if c.get("event_type") == "award" and c.get("date_kind") == "actual" else None,
            "value_cr": None, "sources": out}


def _entry(p: dict, cfg: dict, sources: dict, corrections: dict, tenders: set[str]) -> dict:
    old = _from_correction(p, corrections[p["correction"]], cfg) if p.get("correction") else None
    quoted = [p, *(p.get("also") or []), *([p["completed"]] if p.get("completed") else [])] if p.get("source") else []
    cited = [sources[x["source"]] for x in quoted]
    if quoted:
        e = {"label": p["label"], "place": f"{p['from']} – {p['to']}" if p.get("from") else None, "km": ranges(p),
             "length_km": p.get("length_km"), "contractor": p.get("contractor"), "awarded": p.get("awarded"),
             "value_cr": p.get("value_cr"), "sources": [_src(sources[x["source"]], x["quote"]) for x in quoted]}
        if old:  # the correction's facts where the better sources give none, and its sources after them
            have = {(s["url"], s["quote"]) for s in e["sources"]}
            e = {**e, **{k: v for k, v in old.items() if k != "sources" and not e[k]},
                 "sources": e["sources"] + [s for s in old["sources"] if (s["url"], s["quote"]) not in have]}
    else:
        e = old
    tid = next(("cppp-" + s["tender"].lower().replace("_", "-") for s in cited if s.get("tender")), None)
    lst = next((s for s in cited if s.get("list")), {})
    done = p.get("completed")
    return {**e, "agreement": p.get("agreement"), "started": p.get("started"),
            "parts": [{**{k: x.get(k) for k in ("label", "km")}, "place": f"{x['from']} – {x['to']}",
                       **_src(sources[x["source"]], x["quote"])} for x in p.get("parts") or []],
            "tender": tid if tid in tenders else None, "listed": "completed" if done else lst.get("list"),
            "listed_on": done.get("on") if done else lst.get("date"),
            "listed_by": sources[done["source"]]["kind"] if done else None}


def _block(road: dict, entries: list[dict], sources: dict, scope: str | None) -> dict:
    own = "whole" if scope is None else scope  # on a section's card its own totals are the whole
    totals = [{"count": t["count"], "scope": "whole" if t["scope"] == own else "part",
               **_src(sources[t["source"]], t["quote"]), "also": [{**_src(sources[a["source"]], a["quote"]), "show": bool(a.get("show"))} for a in t.get("also") or []],
               "parts": t.get("parts") or [], "unexplained": bool(t.get("unexplained")), "table": bool(t.get("table")),
               "not_in": [e["label"] for e in entries if t.get("table") and sources[t["source"]]["url"] not in {s["url"] for s in e["sources"]}]}
              for t in road.get("totals") or [] if scope is None or t["scope"] == scope]
    whole = {t["count"] for t in totals if t["scope"] == "whole"}
    return {"listed": len(entries), "with_record": sum(1 for e in entries if e["state"] == "record"),
            "without_record": sum(1 for e in entries if e["state"] != "record"),
            "totals": totals, "totals_differ": len(whole) > 1,
            "no_total": scope is None and not whole, "packages": entries}


def attach(files: dict, cfg: dict | None = None, corrections: list[dict] | None = None) -> dict:
    """Put `package_roster` on every roster road's card and on its section cards. Nothing else in `files` changes."""
    cfg = cfg or load()
    if corrections is None:
        from .enrich_extract import load_corrections
        corrections = load_corrections()
    by_corr = {c.get("id"): c for c in corrections}
    sources = {s["id"]: s for s in cfg["source"]}
    cards = {rel[len("projects/"):-len(".json")]: c for rel, c in files.items()
             if rel.startswith("projects/") and isinstance(c, dict)}
    tenders = {rel[len("tenders/d/"):-len(".json")] for rel in files if rel.startswith("tenders/d/")}
    stats = {}
    for road in cfg["road"]:
        card = cards.get(road["page"])
        if not card:
            stats[road["id"]] = "no card"
            continue
        secs, entries = road.get("sections") or {}, []
        for p, (rid, why) in zip(road["packages"], match(road, card, set(cards), by_corr)):
            e = _entry(p, cfg, sources, by_corr, tenders)
            state = "record" if rid else "listed" if e["listed"] not in (None, "progress_report") else "none"
            entries.append({"section": secs.get(p.get("section")), **e, "state": state, "record": rid, "why": why})
        card["package_roster"] = _block(road, entries, sources, None)
        for ch in card.get("children") or []:
            sub = cards.get(ch["id"] if isinstance(ch, dict) else ch)
            if not sub:
                continue
            ids = {x["id"] for x in sub.get("packages") or []}
            mine = [e for e in entries if e["section"] == sub["id"] or (e["record"] in ids and e["record"])]
            if mine:
                alias = next((k for k, v in secs.items() if v == sub["id"]), "")
                sub["package_roster"] = _block(road, mine, sources, alias)
        b, used = card["package_roster"], {e["record"] for e in entries}
        stats[road["id"]] = {"listed": b["listed"], "with_record": b["with_record"], "without_record": b["without_record"],
                             "not_in_roster": [r["id"] for r in records_of(card) if r["id"] not in used]}
    return stats


def check(out_dir: Path) -> list[str]:
    """Contract check of the written cards: counts add up, every package has a source and a quote, and a package
    without a record names none."""
    import json
    errs, pages = [], {r["page"] for r in load()["road"]}
    for path in sorted((Path(out_dir) / "projects").glob("*.json")):
        page = path.stem
        if page not in pages and not page.startswith("corridor-"):
            continue
        b = json.loads(path.read_text(encoding="utf-8")).get("package_roster")
        if not b:
            errs += [f"package_roster: {page} has none"] if page in pages else []
            continue
        if b["listed"] != len(b["packages"]) or b["listed"] != b["with_record"] + b["without_record"]:
            errs.append(f"package_roster: {page} counts do not add up")
        for e in b["packages"]:
            if not e["sources"] or any(not s["url"] or not s["quote"] for s in e["sources"]):
                errs.append(f"package_roster: {page} {e['label']}: no source or quote")
            if (e["state"] == "record") != bool(e["record"]) or (e["state"] != "record" and e["why"] not in WHY):
                errs.append(f"package_roster: {page} {e['label']}: state and record disagree")
    return errs
