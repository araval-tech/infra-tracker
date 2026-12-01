"""Land acquisition from Parliament answer tables: aggregate official figures, linked to NH packages.

Some Lok Sabha / Rajya Sabha annexure tables (stored in sansad_annexure_rows) give, per project, the hectares
required and the hectares in possession. The general row linker (enrich_match: name + NH) leaves most of those rows
unlinked or at 0.75, below the story bar, because a table names a package by its two end places in the answer's own
spelling ("Kodungallur-Edappally" for "6L of Kodugallur to Edapppally section ..."). This module links those rows
with a narrower, stricter rule and turns them into `land` evidence for road_milestones:

  which tables   (a) one "total land / area required (ha)" column and one "possession / land acquired (ha)" column
                     (road_milestones.land_from_row);
                 (b) a "Land Acquisition" column split into "Total land required | Already available | Total land to
                     be acquired | Additional requirements 3A 3D 3G 3H" (one Kerala answer). Only what such a row
                     states without doubt is used: everything required is already available (done), or nothing was
                     available and the row gives the hectares declared acquired under Section 3D (under way, said
                     so in words). Rows whose three figures do not add up are skipped.
  which package  the answer's state (from its title), every end place the row names found in the package's name
                 (spelling-tolerant), the length within 3 % (0.6 km at least), no conflicting package number, the NH
                 number when the row names only one place; and exactly one package must fit. Otherwise: no link.

Only aggregate figures are read: hectares and percentages for a whole project. Never plot, khasra or survey-number
lists, owner lists, notices or land layers; the 3A / 3G / 3H columns are not published (3D only as described).
"""
from __future__ import annotations

import re
from collections import defaultdict
from difflib import SequenceMatcher

from . import db, milestones, plain

SCORE = 0.9  # what a link made by this rule is worth (above road_milestones.ANNEXURE_SCORE)
LENGTH_TOL = 0.03
LENGTH_MIN_KM = 0.6

_STOP = frozenset("""
laning lane lanes four six two eight section sections construction widening development strengthening improvement
greenfield green field highway highways expressway bypass package packages pkg from with road roads ring national
state border project existing portion phase under mode bharatmala pariyojana including part city town junction
start end elevated corridor access controlled paved shoulder shoulders balance work works upto new old near
tamil nadu tamilnadu kerala karnataka andhra pradesh telangana maharashtra gujarat odisha bihar assam punjab
haryana rajasthan uttar madhya india section village district
""".split())
_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}


def _norm(w: str) -> str:
    w = w.lower()
    w = re.sub(r"(.)\1+", r"\1", w)  # Edapppally / Edappally
    for a, b in (("th", "t"), ("dh", "d"), ("bh", "b"), ("ph", "p"), ("kh", "k"), ("w", "v"), ("z", "j"),
                 ("ee", "i"), ("oo", "u"), ("y", "i")):
        w = w.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", w)


def place_tokens(name: str | None) -> list[str]:
    """The place words of a project name, normalised for spelling: no road words, numbers or state names."""
    out = []
    for w in re.findall(r"[A-Za-z]{4,}", name or ""):
        if w.lower() in _STOP:
            continue
        n = _norm(w)
        if n not in out:
            out.append(n)
    return out


def _same(a: str, b: str) -> bool:
    if a == b:
        return True
    if min(len(a), len(b)) >= 6 and (a.startswith(b) or b.startswith(a)):
        return True  # Doddaballapur / Doddaballapura
    return min(len(a), len(b)) >= 5 and SequenceMatcher(None, a, b).ratio() >= 0.84


def package_no(name: str | None) -> int | None:
    m = re.search(r"(?i)\b(?:package|pkg)\.?\s*[-–:]?\s*(?:no\.?\s*)?([ivx]{1,4}|\d{1,2})\b", name or "")
    if not m:
        return None
    v = m.group(1).lower()
    return int(v) if v.isdigit() else _ROMAN.get(v)


def nh_numbers(text: str | None) -> set[str]:
    return {re.sub(r"\s+", "", m).upper() for m in re.findall(r"(?i)\bNH\s*[-–]?\s*(\d{1,4}\s?[A-Z]{0,2})\b", text or "")}


def link_row(name: str, length_km: float | None, nh: str | None, candidates: list[dict]) -> tuple[dict | None, str]:
    """The one package a land-table row is about, or (None, why not). `candidates`: registry rows of the answer's
    state ({id, name, length_km, nh})."""
    toks = place_tokens(name)
    if not toks:
        return None, "no place named"
    row_nh = nh_numbers(name) | ({re.sub(r"\s+", "", nh).upper()} if nh and re.fullmatch(r"\s*\d{1,4}\s?[A-Za-z]{0,2}\s*", nh) else set())
    pk = package_no(name)
    fits = []
    for c in candidates:
        ctoks = place_tokens(c.get("name"))
        hits = sum(1 for t in toks if any(_same(t, x) for x in ctoks))
        if hits < min(2, len(toks)) or hits * 2 < len(toks):
            continue
        cl = c.get("length_km")
        if length_km and cl:
            if abs(length_km - cl) > max(LENGTH_TOL * max(length_km, cl), LENGTH_MIN_KM):
                continue
        elif hits < 2:
            continue  # no length to compare: both end places must be there
        cpk = package_no(c.get("name"))
        if pk and cpk and pk != cpk:
            continue
        c_nh = nh_numbers(c.get("name")) | ({re.sub(r"[^0-9A-Z]", "", str(c.get("nh") or "").upper().replace("NH", ""))} - {""})
        if hits < 2 and not (row_nh and c_nh and row_nh & c_nh):
            continue  # one place only: the NH number must agree too
        fits.append((hits, c))
    if not fits:
        return None, "no package of the state fits the places and the length"
    best = max(h for h, _ in fits)
    top = [c for h, c in fits if h == best]
    if len(top) != 1:
        return None, f"{len(top)} packages fit"
    return top[0], f"{best} place(s) + length"


# ---------------------------------------------------------------------------
# reading the land figures of a row
# ---------------------------------------------------------------------------

def _cells(line: str) -> list[str]:
    return [c.strip() for c in (line or "").strip().strip("|").split("|")]


def _ha(text: str | None) -> float | None:
    m = re.fullmatch(r"\s*([\d,]+(?:\.\d+)?)\s*(?:ha\.?)?\s*", text or "", re.I)
    return float(m.group(1).replace(",", "")) if m else None


def split_layout(header: list[str], sub_rows: list[list[str]]) -> dict | None:
    """Layout (b): the flattened column index of name / nh / length / required / available / to acquire / 3D, from
    the header and the table's two sub-header rows. None when the table is not of that kind."""
    la = [i for i, h in enumerate(header) if re.fullmatch(r"\s*land\s+acquisition\s*", h or "", re.I)]
    if len(la) != 1:
        return None
    sub1 = next((r for r in sub_rows if any(re.search(r"total\s+land\s+required", c or "", re.I) for c in r)), None)
    sub2 = next((r for r in sub_rows if [c for c in r if c] and all(re.fullmatch(r"3[A-H]", c) for c in r if c)), None)
    if not sub1 or not sub2:
        return None
    s1 = [c for c in sub1 if c]
    s2 = [c for c in sub2 if c]
    if len(s1) != 4 or not re.search(r"already\s+available", s1[1], re.I) or not re.search(r"to\s+be\s+acquired", s1[2], re.I) \
            or not re.search(r"additional", s1[3], re.I) or "3D" not in s2:
        return None
    base = la[0]
    flat = header[:base] + s1[:3] + s2 + header[base + 1:]
    name = next((i for i, h in enumerate(header[:base]) if re.search(r"project\s+name|name\s+of", h or "", re.I)), None)
    nh = next((i for i, h in enumerate(header[:base]) if re.fullmatch(r"\s*NH(?:\s+No\.?)?\s*", h or "", re.I)), None)
    km = next((i for i, h in enumerate(header[:base]) if re.search(r"length", h or "", re.I)), None)
    stage = next((i for i, h in enumerate(header[:base]) if re.search(r"on-?going\s+or\s+proposed", h or "", re.I)), None)
    if name is None:
        return None
    return {"n": len(flat), "name": name, "nh": nh, "km": km, "stage": stage, "required": base, "available": base + 1,
            "to_acquire": base + 2, "d3": base + 3 + s2.index("3D")}


def split_figures(cells: list[str], lay: dict) -> dict | None:
    """What a layout-(b) row states without doubt, or None."""
    if len(cells) != lay["n"]:
        return None
    req, av, acq = (_ha(cells[lay[k]]) for k in ("required", "available", "to_acquire"))
    if not req or av is None or acq is None or abs(av + acq - req) > max(0.02, req * 0.005):
        return None  # the row's own figures must add up
    if acq == 0 and av >= req * 0.999:
        return {"state": "done", "total": req, "got": av, "kind": "available"}
    d3 = _ha(cells[lay["d3"]])
    proposed = lay.get("stage") is not None and re.fullmatch(r"\s*proposed\s*", cells[lay["stage"]] or "", re.I)
    # a project still "Proposed" with no land in hand: the 3D figure is its acquisition so far. On an on-going
    # project the same columns are about additional land only, which says nothing clear about the whole: skipped
    if proposed and av == 0 and d3 and 0 < d3 <= req * 1.001:
        return {"state": "partial", "total": req, "got": min(d3, req), "kind": "declared_3d"}
    return None


def _f(v: float) -> str:
    return plain.indian_group(v, 2 if v % 1 else 0)


def _land_ev(fig: dict, *, d: str | None, url: str, quote: str) -> dict:
    def tx(key, default, **params):  # a keyed Msg when the strings file has the key (2.19)
        return plain.t(key, **params) if key in plain.strings() else default.format(**params)
    kw = {"source": "sansad", "source_label": tx("ms.src.sansad", "Parliament answer"), "url": url, "quote": quote,
          "quote_verified": True, "tier": "official"}
    total, got = fig["total"], fig["got"]
    if fig["state"] == "done":
        text = tx("ms.fig.land_all", "all {total} ha", total=_f(total))
        if fig["kind"] == "available":
            text = tx("ms.fig.land_all_available", "all {total} ha already available", total=_f(total))
        return milestones.ev("land", "done", date=d, date_kind="reported", figure=100, unit="%", figure_text=text, **kw)
    key, default = ("ms.fig.land_3d", "{done} of {total} ha declared acquired (Section 3D)") \
        if fig["kind"] == "declared_3d" else ("ms.fig.land_ha", "{done} of {total} ha")
    return milestones.ev("land", "partial", date=d, date_kind="reported", figure=round(got / total * 100, 1), unit="%",
                         figure_text=tx(key, default, done=_f(got), total=_f(total)), **kw)


# ---------------------------------------------------------------------------
# the tables we hold -> evidence per package
# ---------------------------------------------------------------------------

def _candidates(conn, states: set[str], cache: dict) -> list[dict]:
    from sqlalchemy import text
    out = []
    for st in sorted(states):
        if st not in cache:
            cache[st] = [dict(r) for r in conn.execute(text(
                "SELECT public_id AS id, name, length_km, nh FROM registry_projects WHERE present = 1 "
                "AND agency IN ('NHAI', 'MoRTH', 'NHIDCL') AND states LIKE :s"), {"s": f'%"{st}"%'}).mappings()]
        out.extend(cache[st])
    return list({c["id"]: c for c in out}.values())


def scan(conn) -> list[dict]:
    """Every land-table row we hold with what it states and the package it was linked to (or why not):
    [{doc_id, table_no, row_no, name, state, figures, entity_id, why, url, doc_date, quote}]."""
    from sqlalchemy import inspect, text

    from . import enrich_match as M
    from . import road_milestones as RM
    if not inspect(conn).has_table("sansad_annexure_rows"):
        return []
    tables: dict[tuple, list[dict]] = defaultdict(list)
    q = text("SELECT r.doc_id, r.table_no, r.row_no, r.header, r.row, r.name, r.fields, r.doc_date, d.url, d.title "
             "FROM sansad_annexure_rows r JOIN documents d ON d.id = r.doc_id "
             "WHERE r.header LIKE '%and%' OR r.header LIKE '%area%' ORDER BY r.doc_id, r.table_no, r.row_no")
    for r in conn.execute(q).mappings():
        tables[(r["doc_id"], r["table_no"])].append(dict(r))
    out, cache = [], {}
    for (doc_id, table_no), rows in tables.items():
        header = db.loads(rows[0]["header"], []) or []
        if not any(re.search(r"\bland\b|\barea\s+required", h or "", re.I) for h in header):
            continue
        cells_of = [_cells(r["row"]) for r in rows]
        lay = split_layout(header, [c for c in cells_of[:3]])
        name_i = next((i for i, h in enumerate(header) if re.search(r"project\s+name|name\s+of", h or "", re.I)), None)
        km_i = next((i for i, h in enumerate(header) if re.search(r"length", h or "", re.I)
                     and not re.search(r"complet", h or "", re.I)), None)
        nh_i = next((i for i, h in enumerate(header) if re.fullmatch(r"\s*NH(?:\s+No\.?)?\s*", h or "", re.I)), None)
        states = M.states_in(rows[0]["title"] or "")
        if not states:  # a title without a state ("Four Laning of Tumkur–Shivamogga ..."): the table's own rows
            states = set().union(*(M.states_in(r["row"] or "") for r in rows))
            states = states if len(states) == 1 else set()
        for r, cells in zip(rows, cells_of):
            fig, name, km, nh = None, None, None, None
            if lay:
                fig = split_figures(cells, lay)
                if len(cells) == lay["n"]:
                    name = cells[lay["name"]]
                    km = _ha(cells[lay["km"]]) if lay["km"] is not None else None
                    nh = cells[lay["nh"]] if lay["nh"] is not None else None
            else:
                land = RM.land_from_row(header, cells)
                if land:
                    got, total = land
                    fig = {"state": "done" if got >= total else "partial", "total": total, "got": got, "kind": "possession"}
                    name = cells[name_i] if name_i is not None else r["name"]
                    km = _ha(cells[km_i]) if km_i is not None else None
                    nh = cells[nh_i] if nh_i is not None else None
            if not fig or not name:
                continue
            rec = {"doc_id": doc_id, "table_no": table_no, "row_no": r["row_no"], "name": name, "figures": fig,
                   "url": r["url"], "doc_date": r["doc_date"], "quote": " ".join((r["row"] or "").split()),
                   "entity_id": None, "why": None}
            row_states = M.states_in(name) | states
            if not row_states:
                rec["why"] = "the answer names no state"
            else:
                c, why = link_row(name, km, nh, _candidates(conn, row_states, cache))
                rec["entity_id"], rec["why"] = (c["id"] if c else None), why
            out.append(rec)
    return out


def evidence(conn) -> dict[str, list[dict]]:
    """package id -> `land` evidence from the land tables of Parliament answers (official tier, the answer as
    source, the row as quote)."""
    out: dict[str, list[dict]] = defaultdict(list)
    for r in scan(conn):
        if r["entity_id"] and r["url"]:
            out[r["entity_id"]].append(_land_ev(r["figures"], d=r["doc_date"], url=r["url"], quote=r["quote"]))
    return dict(out)
