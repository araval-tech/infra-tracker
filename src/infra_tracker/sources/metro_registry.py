"""Metro / RRTS registry: resolve sourced facts into one row per line, snapshot daily, diff -> versions + events.

Same model as the NHAI registry (registry.py): rows in `registry_projects` (agency `metro` | `rrts`, id
`metro:<line id>`, public id `metro-<line id>`), field-level history in `registry_project_versions`, and an
`events` row for each change to status, target date, cost, progress, open length or sanction. The first snapshot
is the baseline (no events); lines that appear later are "listed", lines that disappear are "delisted".

Resolution rules (per line):
  * a fact is SHOWN only when its quote was found in the stored source (verified) and the source is official
    (PIB, Parliament, the metro corporation) or news; Wikipedia / OSM facts go to `unverified` and never into plain
    text, and an official figure whose quote was not found is not used at all;
  * among shown facts: official before news, then the newest document, then confidence;
  * a project's figures (sanction, cost, progress, target) apply to a line directly when the project has only that
    line; for a multi-line project they are shown as the project's, with its scope (e.g. "₹63,246 crore for the
    whole Chennai Metro Phase II, 118.9 km"), never split by line;
  * status: any opening evidence makes a line at least "partly open"; "fully open" needs the open length to reach
    the line's length, or an explicit official statement; then construction progress, then sanction;
  * late: an official target date that has passed while the line is not fully open.
"""

from __future__ import annotations

import hashlib
import uuid
import json
import re
from collections import defaultdict
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .. import db, geo, plain, registry
from ..dates import days_between, to_date
from . import metro_catalogue as mc
from . import metro_store as ms

SOURCE = "metro"
LAYER = "metro_catalogue"
IST = ZoneInfo("Asia/Kolkata")
STATUS_KEYS = ("awaiting_approval", "approved_not_started", "under_construction", "partly_open", "fully_open",
               "on_hold", "not_confirmed")
STATUS_STAGE = {"awaiting_approval": "concept_dpr", "approved_not_started": "sanction",
                "under_construction": "construction", "partly_open": "completion", "fully_open": "completion",
                "on_hold": "construction", "not_confirmed": "concept_dpr"}
OPEN_FULL_RATIO = 0.97
# open length (open_length): a line's operational figure is not used when it is longer than the line (its length
# x OPEN_CAP_LENGTH, else its OpenStreetMap route x OPEN_CAP_ROUTE, which may miss a branch or a new stretch); a
# city / project figure taken for the only running line must fit its route x OPEN_CAP_WIDER; a fully open line with
# no sourced length counts a stated open length only when it covers OPEN_COVER of the route, else the route itself
OPEN_CAP_LENGTH = 1.05
OPEN_CAP_ROUTE = 1.5
OPEN_CAP_WIDER = 1.3
OPEN_COVER = 0.85
SHOWN_TIERS = ("official", "news")
MOSPI = "mospi"  # facts from MoSPI's Flash Report (sources/mospi_transit.py): read live, never stored in metro_facts

TRACKED = ("name", "length_km", "stations", "status_key", "open_km", "scheduled_completion_date", "sanction_date",
           "cost_inr", "cost_scope", "physical_pct", "progress_as_of", "construction_type", "funding", "opened",
           "route", "progress_part")
EVENT_FIELDS = ("status_key", "scheduled_completion_date", "cost_inr", "physical_pct", "open_km", "sanction_date")


# ---------------------------------------------------------------------------
# fact selection
# ---------------------------------------------------------------------------

def _fdate(f: dict) -> str:
    return (f.get("as_of") or (f.get("published_at") or "")[:10] or "")[:10]


def shown(f: dict) -> bool:
    return bool(f.get("verified")) and f.get("tier") in SHOWN_TIERS


def _rank(f: dict) -> tuple:
    return (ms.TIER_RANK.get(f["tier"], 9), _neg_date(_fdate(f)), -float(f.get("confidence") or 0))


def _neg_date(d: str) -> str:
    # sort newest first with ascending tuple order
    return "".join(chr(0x7F - ord(c)) if c.isdigit() else c for c in (d or "0000-00-00"))


def best(facts: list[dict], field: str) -> dict | None:
    cands = [f for f in facts if f["field"] == field and shown(f)]
    return sorted(cands, key=_rank)[0] if cands else None


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= max(0.5, abs(b) * 0.02)


def consensus(facts: list[dict], field: str) -> dict | None:
    """For lengths and station counts: the value most documents agree on (within 2% / 0.5), the newest fact of that
    group; a PIB Cabinet figure counts double. A single misread table row cannot outvote the rest."""
    cands = [f for f in facts if f["field"] == field and shown(f) and _num(f) is not None]
    if not cands:
        return None
    groups: list[list[dict]] = []
    for f in sorted(cands, key=_rank):
        for g in groups:
            if _same(_num(f), _num(g[0])):
                g.append(f)
                break
        else:
            groups.append([f])

    def support(g):
        return sum(2 if f["source"] == "pib" else 1 for f in {f["doc_id"]: f for f in g}.values())
    best_g = max(groups, key=lambda g: (support(g), max(_fdate(f) for f in g)))
    return sorted(best_g, key=lambda f: (_fdate(f), -ms.TIER_RANK.get(f["tier"], 9)))[-1]


def latest(facts: list[dict], field: str) -> dict | None:
    """Newest shown fact (official preferred on the same date)."""
    cands = [f for f in facts if f["field"] == field and shown(f)]
    if not cands:
        return None
    return sorted(cands, key=lambda f: (_fdate(f), -ms.TIER_RANK.get(f["tier"], 9), f.get("confidence") or 0))[-1]


def src_ref(f: dict | None) -> dict | None:
    if not f:
        return None
    return {"source": f["source"], "tier": f["tier"], "url": f.get("source_url"), "title": f.get("source_title"),
            "date": (f.get("published_at") or "")[:10] or None, "as_of": f.get("as_of"), "quote": f.get("quote"),
            "extractor": f.get("extractor"), "fact_id": f["id"]}


def source_label(f: dict | None) -> str:
    if not f:
        return ""
    key = {"pib": "metro.source.pib", "sansad": "metro.source.sansad", "corp": "metro.source.corp",
           "news": "metro.source.news", "wikipedia": "metro.source.wikipedia", "osm": "metro.source.osm",
           "mospi": "metro.source.mospi"}[f["source"]]
    return plain.t(key, date=plain.fmt_date((f.get("published_at") or "")[:10]) or "")


def _num(f: dict | None) -> float | None:
    return None if f is None else (f["value"] or {}).get("number")


def _distinct_values(facts: list[dict], field: str, tol: float = 0.02, min_support: int = 1) -> list[float]:
    """Official values that disagree (beyond 2% / tol), each backed by min_support documents (PIB counts twice)."""
    groups: list[tuple[float, set, bool]] = []
    for f in facts:
        if f["field"] != field or not shown(f) or f["tier"] != "official":
            continue
        n = _num(f)
        if n is None:
            continue
        for i, (v, docs, pib) in enumerate(groups):
            if abs(n - v) <= max(tol, abs(v) * 0.02):
                docs.add(f["doc_id"])
                groups[i] = (v, docs, pib or f["source"] == "pib")
                break
        else:
            groups.append((n, {f["doc_id"]}, f["source"] == "pib"))
    vals = [v for v, docs, pib in groups if len(docs) + (1 if pib else 0) >= min_support]
    top = max(vals, default=0)
    return [v for v in vals if v >= top * 0.25]  # a far smaller figure is an open / partial length, not a rival


# ---------------------------------------------------------------------------
# resolving one line
# ---------------------------------------------------------------------------

def _project_ctx(cat: mc.Catalogue, key: str, pfacts: list[dict]) -> dict:
    p = cat.projects[key]
    sanc = []
    for f in sorted([f for f in pfacts if f["field"] == "sanctioned" and shown(f)],
                    key=lambda f: ((f["value"] or {}).get("date") or "", 0 if f["source"] == "pib" else 1)):
        d = (f["value"] or {}).get("date")
        if d and not any((x["value"] or {}).get("date", "")[:7] == d[:7] for x in sanc):
            sanc.append(f)
    costs = sorted([f for f in pfacts if f["field"] == "cost" and shown(f)], key=lambda f: (_fdate(f), f["id"]))
    lineage = _cost_lineage(costs)
    prog = latest(pfacts, "progress_pct")
    # MoSPI's Flash Report dates fill a gap only, as on the road pages (app/scripts/lead-rules.mjs reportTarget): a
    # target another official source states stays; the report's (promise and revised date) are used when none does
    tf = [f for f in pfacts if f["field"] == "target_date" and shown(f)]
    own_t = [f for f in tf if f["source"] != MOSPI]
    # an official date (Parliament, PIB, the corporation) leads; the report's next; a news sentence only when neither
    # gives one, and it is never counted for lateness (RC4: a newer news sentence must not move an official target)
    off_t = [f for f in own_t if f["tier"] == "official"]
    rep_t = [f for f in tf if f["source"] == MOSPI]
    news_t = [f for f in own_t if f["tier"] != "official"]
    tgt_hist = _target_history(off_t or rep_t or news_t)
    tgt_tier = "official" if off_t else "report" if rep_t else "news" if news_t else None
    period = best(pfacts, "completion_period_years")
    return {
        "key": key, "name": p.name, "lines": list(p.lines),
        "sanctioned": [{"date": f["value"].get("date"), "body": f["value"].get("body"), "source": src_ref(f)}
                       for f in sanc],
        "length_km": _num(consensus(pfacts, "length_km")), "length_source": src_ref(consensus(pfacts, "length_km")),
        "stations": _num(consensus(pfacts, "stations")), "stations_source": src_ref(consensus(pfacts, "stations")),
        "cost_lineage": lineage, "progress_pct": _num(prog), "progress_as_of": _fdate(prog) if prog else None,
        "progress_source": src_ref(prog), "targets": tgt_hist,
        "targets_from_report": bool(tf) and not own_t,
        "targets_tier": tgt_tier,
        "part": bool(getattr(p, "part", False)),
        "completion_period_years": _num(period), "completion_period_source": src_ref(period),
        "operational_km": _num(latest(pfacts, "operational_km")),
        "operational_source": src_ref(latest(pfacts, "operational_km")),
        "status": (latest(pfacts, "status") or {}).get("value", {}).get("text"),
        "status_source": src_ref(latest(pfacts, "status")),
        "funding": _funding(pfacts), "construction_type": (best(pfacts, "construction_type") or {}).get("value", {}).get("text"),
        "conflicts": {k: v for k, v in (("length_km", _distinct_values(pfacts, "length_km", tol=0.5, min_support=2)),
                                        ("cost", _distinct_values([f for f in pfacts if (f["value"] or {}).get("kind")
                                                                  in ("sanctioned", "unspecified")], "cost", tol=1.0)))
                      if len(v) > 1},
    }


def _cost_lineage(costs: list[dict]) -> list[dict]:
    """Every distinct official / news cost figure in date order, with its kind and source; the first sanctioned
    figure is the baseline and later different figures are revisions (kind as the source states it)."""
    out: list[dict] = []
    for f in costs:
        v = f["value"]
        amt = v.get("number")
        if amt is None:
            continue
        d = _fdate(f) or None
        same = lambda o: abs(o["cost_cr"] - amt) <= max(1.0, o["cost_cr"] * 0.001)  # rounding: 6,230 vs 6,230.99
        if out and any(same(o) for o in out):
            # the same figure again: keep the earliest, record the later source as a repeat
            for o in out:
                if same(o):
                    o.setdefault("repeated_in", []).append(src_ref(f))
                    break
            continue
        out.append({"cost_cr": round(amt, 2), "amount_inr": int(round(amt * 1e7)), "kind": v.get("kind") or "unspecified",
                    "basis_text": v.get("basis_text"), "as_of": d, "source": src_ref(f)})
    base = next((o for o in out if o["kind"] in ("sanctioned", "completion")), out[0] if out else None)
    for o in out:
        if base and o is not base and base["cost_cr"]:
            o["vs_first"] = {"delta_cr": round(o["cost_cr"] - base["cost_cr"], 2),
                             "pct": round((o["cost_cr"] - base["cost_cr"]) / base["cost_cr"] * 100, 1)}
    return out


def _target_history(tfacts: list[dict]) -> list[dict]:
    """Target dates in the order they were stated: the date in the sanction order first (a table column "scheduled
    date of completion as per sanction order"), then each later document's expected date; a later document with a
    later date is a slip (moved_by_days)."""
    orig = sorted([f for f in tfacts if (f["value"] or {}).get("basis") == "sanction"],
                  key=lambda f: ((f.get("published_at") or "")[:10], f["id"]))
    stated = sorted([f for f in tfacts if (f["value"] or {}).get("basis") != "sanction"],
                    key=lambda f: ((f.get("published_at") or "")[:10], f["id"]))
    out: list[dict] = []
    if orig:
        f = orig[0]
        out.append({"date": f["value"].get("date"), "text": f["value"].get("text"), "basis": "sanction",
                    "stated_on": (f.get("published_at") or "")[:10] or None, "source": src_ref(f)})
    for f in stated:
        d = f["value"].get("date")
        if not d:
            continue
        if out and out[-1]["date"] == d:
            # the same date restated later: cite the newest statement (the first one stays in repeated_in)
            out[-1].setdefault("repeated_in", []).append(out[-1]["source"])
            out[-1]["source"] = src_ref(f)
            out[-1]["restated_on"] = (f.get("published_at") or "")[:10] or None
            continue
        e = {"date": d, "text": f["value"].get("text"), "basis": "stated",
             "stated_on": (f.get("published_at") or "")[:10] or None, "source": src_ref(f)}
        if out:
            e["moved_by_days"] = days_between(d, out[-1]["date"])
        out.append(e)
    return out


def _funding(facts: list[dict]) -> dict:
    lenders, texts, srcs = [], [], []
    for f in facts:
        if f["field"] != "funding" or not shown(f):
            continue
        for l in f["value"].get("lenders") or []:
            if l not in lenders:
                lenders.append(l)
        t = f["value"].get("text")
        if t and t not in texts and t != "multilateral / bilateral loan":
            texts.append(t)
        srcs.append(src_ref(f))
    return {"lenders": lenders, "notes": texts[:3], "sources": srcs[:4]}


def resolve_line(cat: mc.Catalogue, line: mc.Line, facts_by_subject: dict[str, list[dict]],
                 geoms: dict[str, dict], stations: dict[str, list[dict]], today: date) -> dict | None:
    lf = facts_by_subject.get(f"line:{line.id}", [])
    sysm = cat.systems[line.system]
    projects = [_project_ctx(cat, k, facts_by_subject.get(f"project:{k}", [])) for k in line.projects]
    # the line's own project = the newest sanctioned one (else the last listed)
    # a project that builds a part of the line (an extension: catalogue `part`) is chosen only when the line has no
    # other: its cost, sanction and progress are the part's, shown as that project's, never as the whole line's
    own = sorted(projects, key=lambda p: (0 if p.get("part") else 1,
                                          p["sanctioned"][-1]["date"] if p["sanctioned"] else ""))
    current = own[-1] if own else None
    single = current is not None and len(current["lines"]) == 1 and not current.get("part")
    # a line with an extension project of its own is longer than its first project: that project's length and station
    # count are not the line's (Kochi Phase 1, Aluva - Petta, of Line 1 to Thrippunithura)
    whole = single and not any(p.get("part") for p in projects)
    # a line shown only once sanctioned: the sanction must come from a source of its own (MoSPI's Flash Report fills
    # facts of lines we show; it never makes one appear)
    if line.only_if_sanctioned and not any((s.get("source") or {}).get("source") != MOSPI
                                           for p in projects for s in p["sanctioned"]) and not \
            any(f["field"] == "sanctioned" and shown(f) and f["source"] != MOSPI for f in lf):
        return None

    sys_lines = [l for l in cat.lines.values() if l.system == line.system and not l.only_if_sanctioned]
    sys_single = len(sys_lines) == 1 and sys_lines[0].id == line.id

    def pick(field):
        fn = latest if field in ("progress_pct", "operational_km", "status") else \
            consensus if field in ("length_km", "stations") else best
        f = fn(lf, field)
        if f is None and (whole if field in ("length_km", "stations") else single):
            f = fn(facts_by_subject.get(f"project:{current['key']}", []), field)
        if f is None and sys_single:  # a city-wise figure for a system that has only this line
            f = fn(facts_by_subject.get(f"system:{line.system}", []), field)
        return f

    f_len, f_st = pick("length_km"), pick("stations")
    # a line-level length far from the OpenStreetMap route's length is a section's (e.g. "Mundka to Brigadier
    # Hoshiyar Singh 11.18" filed under the Green Line): skip it for the next candidate. OSM is only a check here.
    g_osm = geoms.get(line.id) or {}
    if g_osm.get("source") == "osm_route" and g_osm.get("length_km"):
        cands = sorted([f for f in lf if f["field"] == "length_km" and shown(f)], key=_rank)
        if whole:
            cands += sorted([f for f in facts_by_subject.get(f"project:{current['key']}", [])
                             if f["field"] == "length_km" and shown(f)], key=_rank)
        ok = [f for f in cands if 0.55 <= (_num(f) or 0) / g_osm["length_km"] <= 1.8]
        f_len = consensus(ok, "length_km") if ok else None
    length = _num(f_len)
    n_stations = _num(f_st)
    # openings
    def _okey(f):
        v = f["value"]
        if v.get("date"):
            return v["date"]
        fy = re.match(r"(20\d\d)", v.get("fy") or "")
        return f"{int(fy.group(1)) + 1}-03" if fy else ""
    def _sec(o):
        # a table row's first station carries the project's name ('Nagpur Metro Automotive Square'): compare without it
        cut = lambda x: re.sub(r"^.*\b(?:metro|rrts|project)\s+(?:rail\s+project\s+)?(?=\S)", "", (x or "").lower())[:12]
        return (cut(o.get("from")), (o.get("to") or "").lower()[:12])

    def _km_differ(a, b):
        return bool(a.get("km") and b.get("km") and abs(a["km"] - b["km"]) > 0.2)

    def _km_same(a, b):
        return bool(a.get("km") and b.get("km") and abs(a["km"] - b["km"]) <= 0.2)

    def _two_sections(a, b):
        # both named by their ends, differently, with lengths that are not the same figure: 'Krishnarajapura to
        # Baiyappanahalli 2.1' and 'Kengeri to Challaghatta 2.05' were commissioned the same day
        sa, sb = _sec(a), _sec(b)
        return bool(a.get("from") and a.get("to") and b.get("from") and b.get("to") and sa != sb and sa != sb[::-1]
                    and a.get("km") and b.get("km") and abs(a["km"] - b["km"]) > 0.001)

    def _in_fy(d, fy):
        y0 = int(fy[:4])
        return bool(d) and f"{y0}-04-01" <= d <= f"{y0 + 1}-03-31"

    opened = []
    for f in sorted([f for f in lf if f["field"] == "opened" and shown(f)], key=_okey):
        v = f["value"]
        sec = _sec(v)
        dup = next((o for o in opened if sec != ("", "") and _sec(o) == sec), None)
        if dup is None and v.get("date"):
            # the same day again (another document; with the section's name or without): one opening, unless the
            # two state different lengths (two sections opened that day)
            dup = next((o for o in opened if o["date"] == v["date"] and not _km_differ(o, v)
                        and not _two_sections(o, v)), None)
            if dup is None:
                # a table row 'opened in FY 2018-19' read before this dated statement of the same opening
                dup = next((o for o in opened if not o.get("date") and o.get("fy") and _in_fy(v["date"], o["fy"])
                            and (not v.get("from") or _km_same(o, v)) and not _km_differ(o, v)), None)
            if dup is not None:
                if not dup.get("from") and v.get("from"):
                    dup.update({"from": v.get("from"), "to": v.get("to")})
        if dup is None and v.get("fy") and not v.get("date"):
            dup = next((o for o in opened if o.get("date") and (not o.get("from") or _km_same(o, v))
                        and not _km_differ(o, v) and _in_fy(o["date"], v["fy"])), None)
            if dup is not None and not dup.get("from"):
                dup.update({"from": v.get("from"), "to": v.get("to")})
        if dup is not None:
            # the same section again (another source, or the release and the Parliament table): keep one
            if dup.get("from") and v.get("from") and _sec(dup) == sec and len(v["from"]) < len(dup["from"]):
                dup["from"] = v["from"]  # 'KR Pura' for the table row's 'Bangalore Metro KR Pura'
            if not dup.get("km") and v.get("km"):
                dup["km"] = v["km"]
            ref = src_ref(f)
            if bool(dup.get("date")) != bool(v.get("date")) and (ref.get("date") or "") > (dup["source"].get("date") or ""):
                # a table row (financial year) and a dated statement of one opening: cite the newer document
                ref, dup["source"] = dup["source"], ref
            if not dup.get("date") and v.get("date"):
                dup["date"] = v["date"]
            dup.setdefault("also_in", []).append(ref)
            continue
        opened.append({"date": v.get("date"), "fy": v.get("fy"), "from": v.get("from"), "to": v.get("to"),
                       "km": v.get("km"), "source": src_ref(f)})
    # an operational length a source states for the line (else for its only project / system), never one that cannot
    # be the line's: a network or city total filed under one line ("At present, 280 kilometers long metro line is
    # operational in Delhi", read for the Green Line) is longer than the line itself (its length, else its route on
    # OpenStreetMap with room for the parts not drawn); the newest figure that fits is used
    g_len = g_osm.get("length_km") if g_osm.get("source") == "osm_route" else None
    open_cap = length * OPEN_CAP_LENGTH if length else (g_len * OPEN_CAP_ROUTE if g_len else None)

    def _fits(f, cap):
        return cap is None or (_num(f) or 0) <= cap

    f_opkm = None
    levels = [lf] + ([facts_by_subject.get(f"project:{current['key']}", [])] if single else []) + \
        ([facts_by_subject.get(f"system:{line.system}", [])] if sys_single else [])
    for facts in levels:
        f_opkm = latest([f for f in facts if f["field"] == "operational_km" and _fits(f, open_cap)], "operational_km")
        if f_opkm is not None:
            break
    km_sum = round(sum(o["km"] for o in opened if o.get("km")), 3) or None
    f_status = latest(lf, "status") or (latest(facts_by_subject.get(f"project:{current['key']}", []), "status")
                                        if current else None)
    st_text = (f_status or {}).get("value", {}).get("text")
    if opened or f_opkm or st_text in ("operational", "partly_operational"):
        # a city-wise operational length (the project's, else the system's) is this line's when it is the only line
        # of that project / system with anything open: "Presently 15 km of metro network in Kanpur ... operational"
        # after the 9 km section of 2021 means 15 km of Line 1. Used only when it is the larger and the newer figure,
        # the figure fits inside the line (its length, else its route on OpenStreetMap: a city total of several
        # running lines never does), and no other line is known to run (no opening fact, no route in service on
        # OpenStreetMap). A line stated to run with no length or section of its own takes it too (Lucknow's 22.87 km
        # of the Red Line, its only running line).
        def _nothing_open(ids):
            return not any((geoms.get(i) or {}).get("source") == "osm_route" for i in ids if i != line.id) and \
                not any(f["field"] in ("opened", "operational_km") and shown(f) or
                        (f["field"] == "status" and shown(f) and (f["value"] or {}).get("text")
                         in ("operational", "partly_operational"))
                        for i in ids if i != line.id for f in facts_by_subject.get(f"line:{i}", []))
        wider = [latest(facts_by_subject.get(f"project:{p['key']}", []), "operational_km")
                 for p in projects if len(p["lines"]) > 1 and _nothing_open(p["lines"])]
        if len(sys_lines) > 1 and _nothing_open([l.id for l in sys_lines]):
            wider.append(latest(facts_by_subject.get(f"system:{line.system}", []), "operational_km"))
        own_dates = [_fdate(f_opkm)] if f_opkm else []
        own_dates += [o["date"] or (f"{int(o['fy'][:4]) + 1}-03-31" if o.get("fy") else "") for o in opened]
        wide_cap = length * 1.02 if length else (g_len * OPEN_CAP_WIDER if g_len else None)
        wider = [f for f in wider if f is not None and (_num(f) or 0) > max(_num(f_opkm) or 0, km_sum or 0) + 0.2
                 and _fdate(f) > max(own_dates, default="") and wide_cap and _num(f) <= wide_cap]
        if wider:
            f_opkm = sorted(wider, key=_fdate)[-1]
    if f_opkm is not None and f_opkm.get("tier") != "official" and km_sum and km_sum >= (_num(f_opkm) or 0) * 0.9 \
            and all((o.get("source") or {}).get("tier") == "official" for o in opened if o.get("km")):
        f_opkm = None  # the sections official text lists (2.8 + 9.9 km) over a news total for them ("13 kilometres")
    open_km = max([x for x in (_num(f_opkm), km_sum) if x], default=None)
    if open_km and length and open_km > length:
        open_km = length  # never more than the line's length (a section read twice, a rounded figure)
    status_line_level = f_status in lf
    f_prog = pick("progress_pct")
    prog_line_level = f_prog is not None and (f_prog in lf or single or sys_single)
    if f_prog is None and current and current.get("progress_pct") is not None:
        f_prog = latest(facts_by_subject.get(f"project:{current['key']}", []), "progress_pct")
    prog = _num(f_prog)
    # the part of the line a work-done figure covers, as its source says ("97.25% (For Phase-I, Thane - Bhiwandi)")
    prog_part = ((f_prog or {}).get("value") or {}).get("part")
    sanc = (current or {}).get("sanctioned") or [] if not (current or {}).get("part") else []
    if not sanc:
        sanc = [{"date": f["value"].get("date"), "body": f["value"].get("body"), "source": src_ref(f)}
                for f in lf if f["field"] == "sanctioned" and shown(f)]
    # OpenStreetMap shows the line as a route in service, but no official / news record says it opened: a status
    # drawn only from a multi-line project's progress, or from a sanction, would misdescribe a running line
    g0 = geoms.get(line.id) or {}
    osm_running = g0.get("source") == "osm_route" and not line.parent
    # status
    basis = None
    # every stretch a source says is open, as sections or as the line's own operational figures with their two ends
    both_ends = reaches_both_ends(line, [(o.get("from"), o.get("to")) for o in opened] +
                                  [((f["value"] or {}).get("from"), (f["value"] or {}).get("to")) for f in lf
                                   if f["field"] == "operational_km" and shown(f) and (f["value"] or {}).get("from")
                                   and _fits(f, open_cap)])
    has_open = bool(opened) or (open_km or 0) > 0 or st_text in ("operational", "partly_operational")
    open_dates = [o["date"] or (f"{o['fy'][:4]}-04" if o.get("fy") else "") for o in opened] + \
        ([_fdate(f_opkm)] if f_opkm else [])
    # services suspended (the operator's own newer statement: 'Monorail services ... will remain suspended until further
    # notice') stop a running line: on hold, whatever older tables say about its opening (RC5)
    suspended = has_open and st_text in ("on_hold", "cancelled") and status_line_level and \
        _fdate(f_status)[:7] >= max([d[:7] for d in open_dates if d] or [""])
    if suspended:
        status, basis = "on_hold", f_status
    elif has_open:
        # an explicit "fully operational" for this line wins over a smaller open length only when it is the newer
        # statement (an older km figure must not hold back a line the Ministry has since called fully operational)
        km_dates = [_fdate(f_opkm)] if f_opkm else []
        # a table row 'opened in FY 2018-19' dates its length to that year, not to the day the table was published
        km_dates += [o["date"] or (f"{o['fy'][:4]}-04" if o.get("fy") else (o.get("source") or {}).get("date") or "")
                     for o in opened if o.get("km")]
        newer = bool(f_status) and bool(km_dates) and _fdate(f_status)[:7] > max(d[:7] for d in km_dates)
        if st_text == "operational" and status_line_level and (
                newer or not (length and open_km and open_km < length * 0.9)):
            status, basis = "fully_open", f_status
        elif open_km and length and open_km >= length * OPEN_FULL_RATIO:
            status, basis = "fully_open", f_opkm or (opened and _fact_of(lf, opened[-1]))
        elif both_ends and not (st_text == "partly_operational" and status_line_level and newer):
            # the sections opened reach both of the line's ends ('Noapara - Dakshineswar' and 'Kavi Subash - Noapara'
            # for Dakshineswar - Kavi Subhash): the whole line runs, whatever its length (RC1)
            status, basis = "fully_open", (_fact_of(lf, opened[-1]) if opened else f_opkm)
        else:
            status = "partly_open"
            basis = f_opkm or (_fact_of(lf, opened[-1]) if opened else f_status)
    elif st_text in ("on_hold", "cancelled"):
        status, basis = "on_hold", f_status
    elif ((prog or 0) > 0 or st_text == "under_construction") and not (osm_running and not prog_line_level
                                                                      and not status_line_level):
        status, basis = "under_construction", f_prog if (prog or 0) > 0 else f_status
    elif (sanc or st_text == "approved_not_started" or prog == 0) and not osm_running:
        status = "approved_not_started"
        basis = f_status if st_text == "approved_not_started" else (f_prog if prog == 0 else None)
    elif st_text == "awaiting_approval":
        status, basis = "awaiting_approval", f_status
    else:
        status = "not_confirmed"
    if status == "approved_not_started" and basis is None and sanc:
        basis = {"source_ref": sanc[-1]["source"]}
    suspended_km = (length or open_km) if status == "on_hold" and suspended else None
    # the day the source says this state began ('temporary suspension of Monorail services from 20th September 2025')
    status_since = ((f_status or {}).get("value") or {}).get("date") if basis is f_status and f_status else None
    open_km, open_basis = open_length(status, length, open_km, f_opkm, km_sum, opened, g_len)
    # who states the open length: an official source, news only, or the map (the site says "about" unless official)
    if open_basis == "osm":
        open_tier = "osm"
    elif open_basis == "length":
        open_tier = (f_len or {}).get("tier")
    elif open_basis == "figure":
        open_tier = (f_opkm or {}).get("tier")
    elif open_basis == "sections":
        open_tier = "news" if any(o.get("km") and (o.get("source") or {}).get("tier") == "news" for o in opened) \
            else "official"
    else:
        open_tier = None
    # target date: the line's own, else its current project's (the newest stated); derived from the sanction
    # period only when no date is published
    lt = [f for f in lf if f["field"] == "target_date" and shown(f)]
    lt_off = [f for f in lt if f["source"] != MOSPI and f["tier"] == "official"]
    lt_rep = [f for f in lt if f["source"] == MOSPI]
    lt_news = [f for f in lt if f["source"] != MOSPI and f["tier"] != "official"]
    p_targets = (current or {}).get("targets") or []
    p_tier = (current or {}).get("targets_tier")
    # the newest official date leads (the line's own, else its project's); then the report's (the line's, else the
    # project's); a news date only when no official or report date exists, and never counted for lateness (RC4)
    t_line, target_tier = [], None
    if lt_off:
        t_line, target_tier = _target_history(lt_off), "official"
    elif p_targets and p_tier == "official":
        target_tier = "official"
    elif lt_rep:
        t_line, target_tier = _target_history(lt_rep), "report"
    elif p_targets and p_tier == "report":
        target_tier = "report"
    elif lt_news:
        t_line, target_tier = _target_history(lt_news), "news"
    elif p_targets:
        target_tier = p_tier
    targets = t_line or p_targets
    target, target_src, target_derived = (targets[-1]["date"], targets[-1]["source"], False) if targets else (None, None, False)
    if target is None and current and current.get("completion_period_years") and sanc and sanc[-1].get("date"):
        sd = to_date(sanc[-1]["date"])
        yrs = int(current["completion_period_years"])
        try:
            target = date(sd.year + yrs, sd.month, sd.day).isoformat()
        except ValueError:
            target = date(sd.year + yrs, sd.month, 28).isoformat()
        target_src, target_derived = current["completion_period_source"], True
    # whose date it is: the line's own, or the date of a project (phase) of several lines, which is never this line's
    # alone ('Bangalore Metro Phase II ... March, 2025' covers four lines)
    target_scope = None if not target else ("line" if (t_line or whole) else "project")
    target_project = current["name"] if target_scope == "project" else None
    late = None
    late_days = None
    target_passed_extent_unknown = False
    if status in ("approved_not_started", "under_construction", "partly_open") and target:
        td = to_date(target)
        # a month-only target counts as the end of that month
        if td.precision == "month":
            nm = date(td.year + (td.month == 12), td.month % 12 + 1, 1)
            td = date.fromordinal(nm.toordinal() - 1)
        d = (today - td).days
        late, late_days = (True, d) if d > 0 else (False, 0)
        if status == "partly_open" and not (open_km and length):
            # some of it runs, how much is not confirmed: the target (the whole line's) has passed all the same, so
            # the line is late (RC1); the flag still says the open extent is not known
            target_passed_extent_unknown = d > 0
        if target_tier == "news" and not target_derived:
            # a date only news reports is shown, never counted late
            late, late_days = None, None
    # a target date that has passed on a line that is not fully open (whatever its status): said as such, never
    # shown as if it were still ahead
    target_passed = False
    if target and status != "fully_open":
        tp = to_date(target)
        if tp.precision == "month":
            nm = date(tp.year + (tp.month == 12), tp.month % 12 + 1, 1)
            tp = date.fromordinal(nm.toordinal() - 1)
        target_passed = (today - tp).days > 0
    # costs
    cost = None
    line_lineage = _cost_lineage(sorted([f for f in lf if f["field"] == "cost" and shown(f)],
                                        key=lambda f: (_fdate(f), f["id"])))
    if current and current["cost_lineage"]:
        lin = current["cost_lineage"]
        if whole and line_lineage:
            # the line is its project: a cost a source states for the line (Mumbai Line 3's revised ₹37,276 crore in LS
            # Q.192) belongs to the same lineage, so a newer official figure leads instead of being ignored
            lin = _cost_lineage(sorted([f for f in facts_by_subject.get(f"project:{current['key']}", []) + lf
                                        if f["field"] == "cost" and shown(f)], key=lambda f: (_fdate(f), f["id"])))
        first = next((o for o in lin if o["kind"] in ("sanctioned", "completion")), lin[0])
        last = lin[-1]
        # line: the whole line's own project; part: an extension of the line (its cost is that stretch's, the line is
        # longer); project: a project of several lines (this line is part of it)
        scope = "line" if whole else "part" if (current.get("part") or len(current["lines"]) == 1) else "project"
        cost = {"scope": scope, "project": current["key"], "project_name": current["name"],
                "project_km": current.get("length_km"), "sanctioned": first, "latest": last,
                "revised": last is not first and abs(last["cost_cr"] - first["cost_cr"]) > max(1.0, first["cost_cr"] * 0.001), "lineage": lin}
    elif line_lineage:  # a line built outside any catalogued project (e.g. the state-funded Mumbai lines)
        first = next((o for o in line_lineage if o["kind"] in ("sanctioned", "completion")), line_lineage[0])
        last = line_lineage[-1]
        cost = {"scope": "line", "project": None, "project_name": None, "project_km": None, "sanctioned": first,
                "latest": last, "revised": last is not first and abs(last["cost_cr"] - first["cost_cr"]) > max(1.0, first["cost_cr"] * 0.001),
                "lineage": line_lineage}
    dq = []
    for p in projects:
        for field, vals in (p.get("conflicts") or {}).items():
            dq.append({"key": "conflicting", "params": {"field": field, "values": ", ".join(plain.fmt_cr(v) if field == "cost"
                                                                                         else f"{v:g}" for v in vals),
                                                       "project": p["name"]}})
    if status == "under_construction" and not target:
        dq.append({"key": "no_target", "params": {}})
    unverified = [{"field": f["field"], "value": f["value"], "source": src_ref(f)}
                  for f in lf if f["tier"] in ("wikipedia", "osm")]
    if status == "not_confirmed" and osm_running:
        dq.append({"key": "osm_in_service", "params": {}})
    elif status == "not_confirmed" and unverified:
        dq.append({"key": "only_unverified", "params": {}})
    g = geoms.get(line.id)
    route = "none"
    if g:
        route = "osm"
        if g["source"] == "corridor":  # drawn from the agency's tender drawings and / or our estimate
            route = "corridor"
        elif g["source"] != "osm_route":
            route = "approximate"
        elif length and g.get("length_km") and not (0.6 <= g["length_km"] / length <= 1.6):
            route = "approximate"
    funding = {"lenders": [], "notes": [], "sources": []}
    for p in projects:
        for l in p["funding"]["lenders"]:
            if l not in funding["lenders"]:
                funding["lenders"].append(l)
        funding["notes"] += [n for n in p["funding"]["notes"] if n not in funding["notes"]]
        funding["sources"] += p["funding"]["sources"]
    ctype = (best(lf, "construction_type") or {}).get("value", {}).get("text") or \
        ((current or {}).get("construction_type") if single else None)
    last_fact = max((_fdate(f) for f in lf if shown(f)), default=None)
    for p in projects:
        for s in p["sanctioned"]:
            last_fact = max(filter(None, [last_fact, s.get("date")]), default=None)
    return {
        "line": line, "system": sysm, "kind": line.kind_of(cat), "projects": projects, "current": current,
        "single": single, "length_km": length, "length_source": src_ref(f_len), "stations": n_stations,
        "stations_source": src_ref(f_st), "status": status, "status_text": st_text,
        "status_source": basis.get("source_ref") if isinstance(basis, dict) and "source_ref" in basis else src_ref(basis),
        "open_km": open_km, "open_basis": open_basis, "open_tier": open_tier, "target_tier": target_tier,
        "suspended_km": suspended_km,
        "status_since": status_since,
        "open_source": src_ref(f_opkm) if f_opkm else None, "opened": opened,
        "progress_pct": prog, "progress_as_of": _fdate(f_prog) if f_prog else None, "progress_source": src_ref(f_prog),
        "progress_part": prog_part,
        "progress_scope": ("line" if (f_prog in lf or whole) else "project") if f_prog else None,
        "target": target, "target_source": target_src, "target_derived": target_derived,
        "target_scope": target_scope, "target_project": target_project,
        "target_history": targets, "late": late, "late_by_days": late_days,
        "target_passed_extent_unknown": target_passed_extent_unknown, "target_passed": target_passed,
        "sanctioned": sanc, "cost": cost,
        "funding": funding, "construction_type": ctype, "dq": dq, "unverified": unverified, "geom": g,
        "route": route, "stations_osm": stations.get(line.id, []), "last_fact_date": last_fact,
    }


def _place_is(place: str | None, end: str) -> bool:
    """A place written in a source is this end of a line ('Ghaziabad' for 'Shaheed Sthal (New Bus Adda)' is not; 'Kavi
    Subash' for 'Kavi Subhash', 'LB Nagar' for 'L.B. Nagar', 'Tripunithura' for 'Thrippunithura' are): the names, their
    bracketed or slash-separated alternatives, compared without spaces and letter doubling."""
    def key(x: str) -> str:
        k = mc.norm_name(x).replace(" ", "")
        k = re.sub(r"(.)\1+", r"\1", k)          # Thrippunithura / Tripunithura, Aluva / Aaluva
        return k.replace("h", "")                 # Subhash / Subash, Dhansa / Dansa (spelling of the same name)
    p = key(place or "")
    if len(p) < 4:
        return False
    alts = [a for part in re.split(r"[/()]", end or "") for a in [part.strip()] if a]
    return any(len(key(a)) >= 4 and (key(a) == p or (len(p) >= 6 and (key(a).startswith(p) or p.startswith(key(a)))))
               for a in alts)


def reaches_both_ends(line: mc.Line, pairs: list[tuple[str | None, str | None]]) -> bool:
    """The sections a source says opened name both of the line's two ends (catalogue termini) between them."""
    ends = [t for t in line.termini if t and t != "several"]
    places = [x for a, b in pairs for x in (a, b) if x]
    return len(ends) == 2 and all(any(_place_is(x, e) for x in places) for e in ends)


def open_length(status: str, length: float | None, sourced: float | None, f_opkm: dict | None,
                km_sum: float | None, opened: list[dict], route_km: float | None) -> tuple[float | None, str | None]:
    """(open km, basis): what a line adds to its city's running length, and where the figure comes from.

      fully open   its whole length ("length"); without a sourced length, the open length a source states (an
                   operational figure, "figure", or the sum of the sections opened, "sections") when it covers the
                   line's route on OpenStreetMap (OPEN_COVER of it), else that route's measured length ("osm": an
                   approximation, labelled as such; the sections a source lists can miss the line's first stretch)
      partly open  the sections or operational length a source states ("figure" / "sections"), never more than the
                   line's length (capped by the caller)
      otherwise    nothing; a running line with no length and no figure anywhere stays None (reported, not guessed)
    """
    basis = None
    if sourced:
        basis = "sections" if km_sum and opened and abs(km_sum - sourced) < 1e-6 else "figure"
    if status == "fully_open":
        if length:
            return length, "length"
        if sourced and not (route_km and sourced < route_km * OPEN_COVER):
            return sourced, basis
        if route_km:
            return round(route_km, 2), "osm"
        return sourced, basis
    if status == "partly_open":
        return sourced, basis
    return None, None


def _fact_of(facts: list[dict], opened: dict) -> dict | None:
    fid = (opened.get("source") or {}).get("fact_id")
    return next((f for f in facts if f["id"] == fid), None)


# ---------------------------------------------------------------------------
# registry rows
# ---------------------------------------------------------------------------

def row_for(cat: mc.Catalogue, res: dict) -> dict:
    line, sysm = res["line"], res["system"]
    cost = res["cost"]
    cost_inr = cost["latest"]["amount_inr"] if cost else None
    tracked_extra = {
        "stations": res["stations"], "open_km": res["open_km"],
        "sanction_date": (res["sanctioned"][-1]["date"] if res["sanctioned"] else None),
        "cost_scope": cost["scope"] if cost else None, "progress_as_of": res["progress_as_of"],
        "progress_part": res.get("progress_part"),
        "construction_type": res["construction_type"], "funding": res["funding"]["lenders"],
        "opened": [o["date"] for o in res["opened"]], "route": res["route"],
    }
    g = res["geom"] or {}
    geom = json.loads(g["geometry"]) if isinstance(g.get("geometry"), str) else g.get("geometry")
    mid = geo.line_midpoint(geom) if geom else None
    return {
        "agency": res["kind"], "native_id": line.id, "layer": LAYER,
        "name": line.name if (line.name.lower().startswith(sysm.name.lower()) or "namo bharat" in line.name.lower())
        else f"{sysm.name} {line.name}",
        "package_name": " – ".join(t for t in line.termini if t != "several") or None,
        "description": "; ".join(p["name"] for p in res["projects"]) or None,
        "length_km": res["length_km"], "lanes": None, "lanes_raw": None, "mode_raw": None, "mode_key": None,
        "scheme": None, "phase": res["current"]["name"] if res["current"] else None, "piu": line.corp or sysm.corp,
        "ro": None,
        "states": [sysm.state], "state_source": "catalogue", "nh": None, "nh_old": None,
        "status_raw": res["status"] if not res["status_text"] else f"{res['status']} ({res['status_text']})",
        "status_key": res["status"], "late_by_days": res["late_by_days"] if res["late"] else (0 if res["late"] is False else None),
        "scheduled_completion_date": res["target"], "appointed_date": None, "loa_date": None,
        "physical_pct": res["progress_pct"], "financial_pct": None, "cost_inr": cost_inr,
        "cost_cr": round(cost_inr / 1e7, 2) if cost_inr else None,
        "cost_basis": "total_project_cost" if cost_inr else None, "districts": [sysm.city], "constituencies": [],
        "field_type": None, "project_type": res["construction_type"], "corridor": sysm.name,
        "contractor": None, "consultants": {}, "status_codes": {}, "source_updated_at": res["last_fact_date"],
        "dq_flags": [d["key"] for d in res["dq"]],
        "centroid_lon": mid[0] if mid else None, "centroid_lat": mid[1] if mid else None,
        "bbox": geo.bbox(geom) if geom else None, "geometry": geo.dumps(geom) if geom else None,
        "geom_points_raw": None, "geom_points": g.get("points"), "geom_sha": g.get("geom_sha"),
        "geom_snapshot_id": g.get("snapshot_id"),
        "attrs": card_attrs(res), "_tracked_extra": tracked_extra,
    }


def card_attrs(res: dict) -> dict:
    """Everything the card shows, with a source on every figure (JSON in registry_projects.attrs)."""
    line, sysm = res["line"], res["system"]
    return {
        "line_id": line.id, "kind": res["kind"], "system": sysm.key, "system_name": sysm.name, "city": sysm.city,
        "state": sysm.state, "corp": line.corp or sysm.corp, "corp_long": line.corp_long or sysm.corp_long,
        "parent": line.parent,
        "termini": line.termini, "length_km": res["length_km"], "length_source": res["length_source"],
        "stations": res["stations"], "stations_source": res["stations_source"],
        "status": res["status"], "status_text": res["status_text"], "status_source": res["status_source"],
        "open_km": res["open_km"], "open_basis": res.get("open_basis"), "open_tier": res.get("open_tier"),
        "open_source": res["open_source"],
        "target_tier": res.get("target_tier"), "suspended_km": res.get("suspended_km"),
        "status_since": res.get("status_since"),
        "opened": res["opened"],
        "progress_pct": res["progress_pct"], "progress_as_of": res["progress_as_of"],
        "progress_scope": res["progress_scope"], "progress_source": res["progress_source"],
        "progress_part": res.get("progress_part"),
        "target": res["target"], "target_source": res["target_source"], "target_derived": res["target_derived"],
        "target_scope": res.get("target_scope"), "target_project": res.get("target_project"),
        "target_history": res["target_history"], "sanctioned": res["sanctioned"], "cost": res["cost"],
        "late": res["late"], "late_by_days": res["late_by_days"],
        "target_passed_extent_unknown": res["target_passed_extent_unknown"],
        "target_passed": res.get("target_passed", False),
        "projects": res["projects"], "funding": res["funding"], "construction_type": res["construction_type"],
        "dq": res["dq"], "unverified": res["unverified"], "route": res["route"],
        "route_source": (res["geom"] or {}).get("source"), "route_osm_ids": (res["geom"] or {}).get("osm_ids"),
        "route_length_km": (res["geom"] or {}).get("length_km"), "stations_osm": len(res["stations_osm"]),
        "route_corridor": (res["geom"] or {}).get("corridor"),
    }


def tracked(row: dict) -> dict:
    snap = {k: row.get(k) for k in TRACKED if k in row}
    snap.update(row.get("_tracked_extra") or {})
    return {k: snap.get(k) for k in TRACKED}


def diff(old: dict, new: dict) -> list[dict]:
    return [{"field": k, "old": old.get(k), "new": new.get(k)} for k in TRACKED if old.get(k) != new.get(k)]


def change_text(field: str, old, new) -> str:
    if field == "status_key":
        return plain.t("hist.status", old=plain.t(f"metro.status.{old or 'not_confirmed'}"),
                       new=plain.t(f"metro.status.{new or 'not_confirmed'}"))
    if field == "scheduled_completion_date":
        if old and new:
            return plain.t("hist.scheduled_moved", old=plain.fmt_date(old), new=plain.fmt_date(new),
                           delta=plain.human_delta(days_between(new, old) or 0))
        return plain.t("hist.scheduled_set", new=plain.fmt_date(new)) if new else \
            plain.t("hist.scheduled_removed", old=plain.fmt_date(old))
    if field == "cost_inr":
        return registry.change_text(field, old, new)  # "Cost set to ₹3,064.00 crore", with its units
    if field == "physical_pct":
        if new is None:
            return plain.t("metro.hist.progress_removed", old=plain.fmt_pct(old)) if old is not None else ""
        return registry.change_text(field, old, new)
    if field == "open_km":
        return plain.t("metro.hist.open_km", old=plain.fmt_km(old) or "0", new=plain.fmt_km(new) or "0")
    if field == "sanction_date":
        return plain.t("metro.hist.sanctioned", date=plain.fmt_date(new)) if new else plain.t("metro.hist.sanction_removed")
    label = plain.t(f"field.{field}") if f"field.{field}" in plain.strings() else field
    fmt = lambda v: plain.t("value.none") if v in (None, "", [], {}) else (plain.join_list([str(x) for x in v])
                                                                           if isinstance(v, list) else str(v))
    if old in (None, "", [], {}):
        return plain.t("hist.field_set", label=label, new=fmt(new))
    if new in (None, "", [], {}):
        return plain.t("hist.field_removed", label=label, old=fmt(old))
    return plain.t("hist.field", label=label, old=fmt(old), new=fmt(new))


def _tier_of(ref: dict | None) -> str | None:
    """'official' | 'report' | 'news' for a target's source reference (MoSPI's report apart from other official text)."""
    if not ref:
        return None
    return "report" if ref.get("source") == MOSPI else ("official" if ref.get("tier") == "official" else ref.get("tier"))


def target_correction(old, new, prev_attrs: dict | None, res: dict) -> dict | None:
    """{correction, old_tier, new_tier} when the target shown changed because another kind of source now leads (an
    official date over a news one, RC4), not because anyone re-dated the work; else None."""
    old_tier, new_tier = _tier_of((prev_attrs or {}).get("target_source")), _tier_of(res.get("target_source"))
    if old and new and old_tier and new_tier and old_tier != new_tier:
        return {"correction": "source_precedence", "old_tier": old_tier, "new_tier": new_tier}
    return None


CORRECTION_AGE_DAYS = 60  # a status from a source older than this before the last snapshot: newly read, not news


def _ref_day(ref: dict | None) -> str:
    return ((ref or {}).get("as_of") or (ref or {}).get("date") or "")[:10]


def events_for_change(rid: str, ch: dict, snapshot_date: str, res: dict, changes: list[dict] | None = None,
                      prev_attrs: dict | None = None, prev_seen: str | None = None) -> list[dict]:
    f, old, new = ch["field"], ch["old"], ch["new"]
    if f not in EVENT_FIELDS:
        return []
    if f == "scheduled_completion_date" and not new:
        return []  # a date no longer shown (a phase's date in place of an extension's) is not a re-dating
    if f == "cost_inr" and old and new:
        prev_latest = ((prev_attrs or {}).get("cost") or {}).get("latest") or {}
        new_latest = (res.get("cost") or {}).get("latest") or {}
        if abs(new - old) <= max(1e7, abs(old) * 0.001):
            return []  # the same figure rounded another way (₹12,020.32 / ₹12,020.35 crore)
        if prev_latest and _ref_day(new_latest.get("source")) and \
                _ref_day(new_latest.get("source")) <= _ref_day(prev_latest.get("source")):
            # the figure shown changed to one stated no later than the old one (a copied figure set aside, RC9): a
            # correction of ours, not a revision by a source
            return []
    if f == "status_key" and new in ("partly_open", "fully_open") and res.get("opened"):
        from datetime import timedelta
        last_open = max([(o.get("date") or "")[:10] for o in res["opened"] if o.get("date")], default="")
        if last_open and (to_date(snapshot_date) - timedelta(days=CORRECTION_AGE_DAYS)).isoformat()[:10] > last_open:
            return []  # nothing opened lately: an old opening newly counted (the opening events carry the dates)
    if f == "status_key" and prev_seen:
        from datetime import timedelta
        day = _ref_day(res.get("status_source"))
        if day and day < (to_date(prev_seen) - timedelta(days=CORRECTION_AGE_DAYS)).isoformat()[:10] \
                and not res.get("status_since"):
            # an older document newly read (a line running for years now recorded as fully open): a correction, the
            # record's history keeps it
            return []
    # an event says a source reported something new in the world, never that our counting changed (the history keeps
    # every change): an opening is an event of its own, read from the sections a source says opened (opening_events);
    # a changed open length, a work-done or cost figure that appears or disappears, and a cost or work-done figure whose
    # scope changed (a phase's cost in place of an extension's, one phase's progress in place of the line's) are not events
    if f == "open_km":
        return []
    if f in ("physical_pct", "cost_inr") and (old is None or new is None):
        return []
    if f == "cost_inr" and any(c["field"] == "cost_scope" for c in (changes or [])):
        return []
    if f == "physical_pct" and any(c["field"] == "progress_part" for c in (changes or [])):
        return []  # a phase's work-done figure in place of the line's (Line 5's Phase I 97.25 % after 72.25 %): not a jump
    src = {"status_key": res["status_source"], "scheduled_completion_date": res["target_source"],
           "cost_inr": ((res["cost"] or {}).get("latest") or {}).get("source"), "physical_pct": res["progress_source"],
           "open_km": res["open_source"] or ((res["opened"][-1]["source"]) if res["opened"] else None),
           "sanction_date": (res["sanctioned"][-1]["source"] if res["sanctioned"] else None)}.get(f) or {}
    base = {"item_type": "registry", "item_id": rid, "source": SOURCE, "source_url": src.get("url"),
            "confidence": 0.85, "extractor": "diff", "key": f"{f}|{old}|{new}|{snapshot_date}",
            "evidence": (src.get("quote") or f"{f}: {old!r} -> {new!r}")[:1500], "title": change_text(f, old, new)}
    data = {"field": f, "old": old, "new": new, "observed_on": snapshot_date, "source": src.get("source"),
            "source_title": src.get("title")}
    if f == "status_key":
        data.update({"old_status": old, "new_status": new})
        since = res.get("status_since")  # the day the source says the new state began ('suspended from 20th September 2025')
        return [{**base, "event_type": "registry_status_changed", "stage": STATUS_STAGE.get(new, "construction"),
                 "event_date": since or snapshot_date, "date_kind": "actual" if since else "reported", "data": data}]
    if f == "scheduled_completion_date":
        if old and new:
            data["delta_days"] = days_between(new, old)
        # the date shown changed because another kind of source now leads: kept in the record's history (worded as
        # a correction), never a "pushed back" entry in the feed or on the line page
        data.update(target_correction(old, new, prev_attrs, res) or {})
        return [{**base, "event_type": "scheduled_completion_changed", "stage": "completion",
                 "event_date": new or snapshot_date, "date_kind": "planned" if new else "reported", "data": data}]
    if f == "cost_inr":
        if old and new:
            data.update({"delta_inr": new - old, "pct": round((new - old) / old * 100, 1)})
        return [{**base, "event_type": "registry_cost_changed", "stage": "sanction", "event_date": snapshot_date,
                 "date_kind": "reported", "data": data}]
    if f == "physical_pct":
        return [{**base, "event_type": "progress_reported", "stage": "construction", "event_date": snapshot_date,
                 "date_kind": "reported", "data": data}]
    if f == "open_km":
        return [{**base, "event_type": "metro_section_opened", "stage": "completion",
                 "event_date": (res["opened"][-1]["date"] if res["opened"] else snapshot_date),
                 "date_kind": "actual" if res["opened"] else "reported", "data": data}]
    if f == "sanction_date" and new:
        return [{**base, "event_type": "metro_sanctioned", "stage": "sanction", "event_date": new,
                 "date_kind": "actual", "data": data}]
    return []


OPENING_EVENT_DAYS = 180  # an opening dated this close to the snapshot is news (an event); older ones are history only


def opening_events(rid: str, res: dict, snapshot_date: str) -> tuple[list[dict], set[str]]:
    """(events to write, keys of every dated opening): one event per section a source says opened on a date, dated that
    day, with the section and its km as the source states them (never a total we computed)."""
    from datetime import timedelta

    cutoff = (to_date(snapshot_date) - timedelta(days=OPENING_EVENT_DAYS)).isoformat()
    evs, keys = [], set()
    for o in res.get("opened") or []:
        d = o.get("date")
        if not d:
            continue
        section = plain.t("metro.section", a=o["from"], b=o["to"]) if o.get("from") and o.get("to") else \
            plain.t("metro.section.unnamed")
        key = f"opening|{d}|{o.get('from') or ''}|{o.get('to') or ''}"
        keys.add(key)
        if d[:10] < cutoff[: len(d[:10])]:
            continue
        src = o.get("source") or {}
        title = plain.t("metro.when.opened_km", section=section, km=plain.fmt_km(o["km"]), date=plain.fmt_date(d)) \
            if o.get("km") else plain.t("metro.when.opened", section=section, date=plain.fmt_date(d))
        evs.append({"item_type": "registry", "item_id": rid, "source": SOURCE, "source_url": src.get("url"),
                    "confidence": 0.85, "extractor": "diff", "key": key, "evidence": (src.get("quote") or title)[:1500],
                    "title": title, "event_type": "metro_section_opened", "stage": "completion", "event_date": d,
                    "date_kind": "actual",
                    "data": {"opening": True, "section": section, "km": o.get("km"), "from": o.get("from"),
                             "to": o.get("to"), "observed_on": snapshot_date, "source": src.get("source"),
                             "source_title": src.get("title")}})
    return evs, keys


def _sync_openings(conn, ctx, rid: str, res: dict, snapshot_date: str) -> int:
    """Write the opening events of one line and drop every other section-opened event it has (written by an earlier
    rule from a change in the counted length: '72 km now open, was 30', 'now 0 km, was 20'). Returns events written."""
    from .base import emit_event, event_id

    evs, keys = opening_events(rid, res, snapshot_date)
    keep = {event_id("registry", rid, "metro_section_opened", k) for k in keys}
    for r in conn.execute(select(db.events.c.id).where(db.events.c.item_type == "registry", db.events.c.item_id == rid,
                                                       db.events.c.event_type == "metro_section_opened")).fetchall():
        if r.id not in keep:
            conn.execute(db.events.delete().where(db.events.c.id == r.id))
    # a "now partly / fully open" written long after the line's newest recorded opening (a late recording of an old
    # opening: the opening events carry the real dates) is not a change in the world
    last_open = max([(o.get("date") or "")[:10] for o in res.get("opened") or [] if o.get("date")], default="")
    if last_open:
        from datetime import timedelta
        for r in conn.execute(select(db.events.c.id, db.events.c.data, db.events.c.event_date).where(
                db.events.c.item_type == "registry", db.events.c.item_id == rid,
                db.events.c.event_type == "registry_status_changed")).fetchall():
            d = db.loads(r.data, {}) or {}
            if (d.get("new_status") or d.get("new")) in ("partly_open", "fully_open") and r.event_date and \
                    (to_date(r.event_date[:10]) - timedelta(days=CORRECTION_AGE_DAYS)).isoformat()[:10] > last_open:
                conn.execute(db.events.delete().where(db.events.c.id == r.id))
    if res.get("status") not in ("partly_open", "fully_open", "on_hold") and not res.get("opened"):
        # nothing of this line is recorded open: an earlier "now partly / fully open" (Kolkata's Pink Line credited with
        # the Blue Line's stretch) said something no source says
        for r in conn.execute(select(db.events.c.id, db.events.c.data).where(
                db.events.c.item_type == "registry", db.events.c.item_id == rid,
                db.events.c.event_type == "registry_status_changed")).fetchall():
            d = db.loads(r.data, {}) or {}
            if (d.get("new_status") or d.get("new")) in ("partly_open", "fully_open"):
                conn.execute(db.events.delete().where(db.events.c.id == r.id))
    return sum(emit_event(conn, ctx, **ev) == "new" for ev in evs)


def _presence_event(rid: str, kind: str, row: dict, snapshot_date: str) -> dict:
    return {"item_type": "registry", "item_id": rid, "source": SOURCE, "source_url": None, "confidence": 0.85,
            "extractor": "diff", "event_type": f"registry_{kind}", "key": f"{kind}|{snapshot_date}",
            "stage": STATUS_STAGE.get(row.get("status_key"), "concept_dpr"), "event_date": snapshot_date,
            "date_kind": "reported", "title": plain.t(f"metro.hist.{kind}"),
            "evidence": f"{rid} {kind} in the metro registry on {snapshot_date}",
            "data": {"observed_on": snapshot_date}}


def apply(conn, ctx, rows: dict[str, dict], results: dict[str, dict], *, snapshot_date: str, snapshot_id: str) -> dict:
    """Upsert the resolved rows of every metro / RRTS line; versions + events for each change (cf. registry.apply_snapshot)."""
    from .base import emit_event

    stats = {"rows": len(rows), "new": 0, "changed": 0, "unchanged": 0, "delisted": 0, "relisted": 0, "versions": 0,
             "events": 0}
    existing = {r.id: registry._row_out(r._mapping) for r in conn.execute(
        select(db.registry_projects).where(db.registry_projects.c.agency.in_(("metro", "rrts")))).fetchall()}
    has_baseline = bool(existing)
    used_public = {r.public_id for r in conn.execute(select(db.registry_projects.c.public_id)).fetchall()}
    for rid, row in rows.items():
        snap = tracked(row)
        fp = registry.fingerprint(snap)
        prev = existing.get(rid)
        common = {k: v for k, v in row.items() if not k.startswith("_")}
        common.update({"id": rid, "last_seen": snapshot_date, "last_snapshot_id": snapshot_id, "present": True,
                       "fingerprint": fp, "updated_at": db.now_iso()})
        if prev is None:
            pid = registry.public_id(rid)
            if pid in used_public:
                pid = f"{pid}-{hashlib.sha256(rid.encode()).hexdigest()[:6]}"
            used_public.add(pid)
            kind = "listed" if has_baseline else "baseline"
            conn.execute(db.registry_projects.insert().values(**registry._db_row({
                **common, "public_id": pid, "version": 1, "first_seen": snapshot_date})))
            registry._write_version(conn, rid, 1, kind, snapshot_date, snapshot_id, snap, [])
            stats["new"] += 1
            stats["versions"] += 1
            if kind == "listed":
                emit_event(conn, ctx, **_presence_event(rid, "listed", row, snapshot_date))
                stats["events"] += 1
            continue
        old_snap = _prev_snapshot(conn, rid) or {}
        changes = diff(old_snap, snap) if prev.get("fingerprint") != fp else []
        for ch in changes:
            if ch["field"] == "scheduled_completion_date":
                ch.update(target_correction(ch["old"], ch["new"], prev.get("attrs") or {}, results[rid]) or {})
        relisted = not prev.get("present", True)
        version = prev.get("version") or 1
        if changes or relisted:
            version += 1
            registry._write_version(conn, rid, version, "relisted" if relisted else "change", snapshot_date,
                                    snapshot_id, snap, changes)
            stats["versions"] += 1
            stats["relisted" if relisted else "changed"] += 1
            if relisted:
                emit_event(conn, ctx, **_presence_event(rid, "relisted", row, snapshot_date))
                stats["events"] += 1
            for ch in changes:
                for ev in events_for_change(rid, ch, snapshot_date, results[rid], changes, prev.get("attrs") or {},
                                            prev.get("last_seen")):
                    emit_event(conn, ctx, **ev)
                    stats["events"] += 1
        else:
            stats["unchanged"] += 1
        stats["events"] += _sync_openings(conn, ctx, rid, results[rid], snapshot_date)
        upd = registry._db_row({**common, "version": version})
        upd.pop("id", None)
        conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == rid).values(**upd))
    if has_baseline:
        for rid, prev in existing.items():
            if rid in rows or not prev.get("present", True):
                continue
            version = (prev.get("version") or 1) + 1
            registry._write_version(conn, rid, version, "delisted", snapshot_date, snapshot_id,
                                    _prev_snapshot(conn, rid) or {}, [])
            conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == rid).values(
                present=False, version=version, updated_at=db.now_iso()))
            emit_event(conn, ctx, **_presence_event(rid, "delisted", prev, snapshot_date))
            stats["delisted"] += 1
            stats["versions"] += 1
            stats["events"] += 1
    return stats


def _prev_snapshot(conn, rid: str) -> dict | None:
    v = conn.execute(select(db.registry_project_versions.c.snapshot).where(
        db.registry_project_versions.c.registry_id == rid).order_by(
        db.registry_project_versions.c.version.desc()).limit(1)).first()
    return db.loads(v.snapshot, {}) if v else None


# ---------------------------------------------------------------------------
# snapshot
# ---------------------------------------------------------------------------

def repeated_costs(by_subject: dict[str, list[dict]], tol: float = 0.05) -> set:
    """Cost facts held back (RC9): one document gives the same figure to two projects (a table row copied into the
    next: LS Q.845 prints 6,230.99 for both 'Delhi Metro Phase IV (02 Remaining Corridors)' and 'Rithala Kundli'), and
    for a project where every other document's cost differs from it by more than `tol` it is that copy, not a revision
    (Q.1943 a week later restates 8,400 for the two corridors)."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for subj, fs in by_subject.items():
        if subj.startswith("project:"):
            for f in fs:
                if f["field"] == "cost" and shown(f) and _num(f):
                    groups[(f.get("doc_id"), round(_num(f), 2))].append(f)
    held = set()
    for fs in groups.values():
        if len({f["subject"] for f in fs}) < 2:
            continue
        for f in fs:
            others = [_num(g) for g in by_subject.get(f["subject"], []) if g["field"] == "cost" and shown(g)
                      and g.get("doc_id") != f.get("doc_id") and _num(g)]
            if others and all(abs(_num(f) - o) > tol * o for o in others):
                held.add(f["id"])
    return held


def load_inputs(conn, *, with_mospi: bool = True) -> tuple[dict, dict, dict]:
    """Facts by subject (with the facts MoSPI's Flash Report gives the projects and lines its metro rows are linked
    to: sources/mospi_transit.py), line geometries, stations."""
    facts = ms.load_facts(conn)
    by_subject: dict[str, list[dict]] = defaultdict(list)
    for f in facts:
        by_subject[f["subject"]].append(f)
    if with_mospi:
        from . import mospi_transit
        for f in mospi_transit.metro_facts(conn, by_subject):
            by_subject[f["subject"]].append(f)
    held = repeated_costs(by_subject)
    if held:
        for subj in list(by_subject):
            by_subject[subj] = [f for f in by_subject[subj] if f["id"] not in held]
    geoms = {}
    for g in conn.execute(select(ms.metro_line_geoms)).mappings().all():
        geoms[g["line_id"]] = {**dict(g), "geometry": json.loads(g["geometry"]) if g["geometry"] else None,
                               "osm_ids": db.loads(g["osm_ids"], [])}
    stations: dict[str, list[dict]] = defaultdict(list)
    for s in conn.execute(select(ms.metro_stations)).mappings().all():
        for lid in db.loads(s["lines"], []):
            stations[lid].append(dict(s))
    # lines OpenStreetMap does not map: their drawn corridors (data/corridors/, tracker corridors draw)
    from .. import corridor_lines
    corridor_lines.merge(geoms, stations)
    return by_subject, geoms, stations


def resolve_all(cat: mc.Catalogue, conn, today: date) -> dict[str, dict]:
    by_subject, geoms, stations = load_inputs(conn)
    out = {}
    for line in cat.lines.values():
        res = resolve_line(cat, line, by_subject, geoms, stations, today)
        if res is not None:
            out[line.registry_id(cat)] = res
    return out


def sync_costs(conn, cat: mc.Catalogue, results: dict[str, dict], run_id: str | None) -> int:
    """Every project's cost lineage into the shared `costs` table (item_type metro_project; derived, replaced)."""
    from ..costs import emit_cost

    conn.execute(db.costs.delete().where(db.costs.c.item_type == "metro_project"))
    n = 0
    done = set()
    for res in results.values():
        for p in res["projects"]:
            if p["key"] in done:
                continue
            done.add(p["key"])
            for i, c in enumerate(p["cost_lineage"]):
                s = c["source"] or {}
                kind = {"sanctioned": "sanctioned", "completion": "sanctioned", "revised": "revised",
                        "anticipated": "anticipated"}.get(c["kind"], "unspecified" if i else "sanctioned")
                bt = (c.get("basis_text") or "").lower()
                basis = "total_project_cost" if re.search(r"completion|total|project cost|capital", bt) else "unknown"
                emit_cost(conn, None, item_type="metro_project", item_id=p["key"], key=s.get("fact_id") or str(i),
                          cost_kind=kind, amount_inr=c["amount_inr"], basis=basis, as_of_date=c.get("as_of"),
                          source=s.get("source") or "metro", source_url=s.get("url"), evidence=s.get("quote"),
                          confidence=0.85 if s.get("tier") == "official" else 0.6,
                          extractor=s.get("extractor") or "rule", raw_text=f"{c['cost_cr']} crore",
                          scope_km=p.get("length_km"),
                          scope_note=None if len(p["lines"]) == 1 else f"whole project: {len(p['lines'])} lines / corridors",
                          data={"project": p["key"], "lines": p["lines"], "basis_text": c.get("basis_text"),
                                "source_title": s.get("title"), "fact_id": s.get("fact_id")})
                n += 1
    return n


def snapshot(eng, cat: mc.Catalogue, *, run_id: str | None = None, today: date | None = None, log=print) -> dict:
    from .base import CrawlContext

    today = today or datetime.now(IST).date()
    snapshot_date = today.isoformat()
    with eng.connect() as conn:
        results = resolve_all(cat, conn, today)
    rows = {rid: row_for(cat, res) for rid, res in results.items()}
    sha = hashlib.sha256(json.dumps({k: tracked(v) for k, v in sorted(rows.items())}, sort_keys=True,
                                    default=str).encode()).hexdigest()
    sid = hashlib.sha256(f"{snapshot_date}|{sha}|{db.now_iso()}|{uuid.uuid4()}".encode()).hexdigest()[:32]
    ctx = CrawlContext(run_id=run_id or f"metro-{snapshot_date}", engine=eng, projects=[], log=log)
    with eng.begin() as conn:
        stats = apply(conn, ctx, rows, results, snapshot_date=snapshot_date, snapshot_id=sid)
    with eng.connect() as conn:
        nfacts = len(ms.load_facts(conn))
    with eng.begin() as conn:
        stats["cost_rows"] = sync_costs(conn, cat, results, run_id)
        by_status = defaultdict(int)
        for r in rows.values():
            by_status[r["status_key"]] += 1
        stats["by_status"] = dict(by_status)
        conn.execute(ms.metro_snapshots.insert().values(
            id=sid, run_id=run_id, snapshot_date=snapshot_date, created_at=db.now_iso(), lines=len(rows),
            facts=nfacts, sha256=sha, stats=db.dumps(stats)))
    log(f"[metro] snapshot {snapshot_date}: {len(rows)} lines; {stats}")
    return stats


def reset(eng) -> dict:
    """Remove every metro / RRTS registry row, its versions, events, snapshots and cost rows (so the next snapshot is
    a fresh baseline). Backs up the SQLite file first. For development / re-baselining only."""
    from sqlalchemy import or_

    backup = db.backup_sqlite(str(eng.url), label="bak-metro-reset")
    with eng.begin() as conn:
        ids = [r.id for r in conn.execute(select(db.registry_projects.c.id).where(
            db.registry_projects.c.agency.in_(("metro", "rrts")))).fetchall()]
        n_ev = conn.execute(db.events.delete().where(db.events.c.item_type == "registry", or_(
            db.events.c.item_id.like("metro:%"), db.events.c.item_id.like("rrts:%")))).rowcount
        n_v = conn.execute(db.registry_project_versions.delete().where(or_(
            db.registry_project_versions.c.registry_id.like("metro:%"),
            db.registry_project_versions.c.registry_id.like("rrts:%")))).rowcount
        conn.execute(db.registry_projects.delete().where(db.registry_projects.c.agency.in_(("metro", "rrts"))))
        conn.execute(ms.metro_snapshots.delete())
        conn.execute(db.costs.delete().where(db.costs.c.item_type == "metro_project"))
    return {"backup": backup, "rows": len(ids), "versions": n_v, "events": n_ev}
