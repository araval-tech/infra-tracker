"""Precedents for a story's "What Comes Next" (owner, 09-Dec-2026): how long comparable projects took between two
steps, worked out by code from our records and the primary documents behind them, so the writer can give a rough
timeline with its basis in view.

Only cases with both dates stated by a source (a day or a month): never a date we inferred, never a financial year.
Same agency first, then similar projects:
  metro    the corporation's own earlier lines: first civil contract -> first section opened, sanction (the Union
           Cabinet) -> first contract and -> first section; other metro and RRTS lines: sanction -> first section
           (lines whose sections opened before that sanction, an earlier phase's, are left out)
  highway  NHAI works of the same mode (EPC, HAM ...) and a similar length (half to double): contract awarded (LoA) ->
           appointed date (work starts), appointed date -> completion stated as done; balance-work contracts apart
Each line gives the median, the middle half of the cases and their range, how many cases, and the dates and sources of
the closest ones. A projection line applies a median to the story's own dated step, as a rough window, never a date.
Steps our records do not hold (when GMRC's earlier tenders closed, so bid closing -> award) are named as missing.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from statistics import median

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")


# ------------------------------------------------------------------------------------------------ dates and words
def _ym(iso: str) -> tuple[int, int, int | None]:
    y, m = int(iso[:4]), int(iso[5:7])
    return y, m, (int(iso[8:10]) if len(iso) >= 10 else None)


def months_between(a: str, b: str) -> float:
    """Months from a to b; day precision when both give a day, else whole months."""
    (y1, m1, d1), (y2, m2, d2) = _ym(a), _ym(b)
    n = (y2 - y1) * 12 + (m2 - m1)
    if d1 and d2:
        n += (d2 - d1) / 30.44
    return round(n, 1)


def when(iso: str) -> str:
    y, m, d = _ym(iso)
    return f"{d} {MONTHS[m - 1]} {y}" if d else f"{MONTHS[m - 1]} {y}"


def dur(m: float) -> str:
    m = round(m)
    y, r = divmod(m, 12)
    if y == 0:
        return f"{m} months"
    yrs = f"{y} year{'s' if y > 1 else ''}"
    return f"{m} months (about {yrs}{f' {r} months' if r else ''})"


def add_months(iso: str, m: float) -> str:
    y, mo, _d = _ym(iso)
    t = y * 12 + (mo - 1) + round(m)
    return f"{MONTHS[t % 12]} {t // 12}"


def _q(vals: list[float], p: float) -> float:
    s = sorted(vals)
    k = (len(s) - 1) * p
    lo = int(k)
    return s[lo] + (s[min(lo + 1, len(s) - 1)] - s[lo]) * (k - lo)


def stats(vals: list[float]) -> dict:
    return {"n": len(vals), "median": round(median(vals)), "q1": round(_q(vals, 0.25)), "q3": round(_q(vals, 0.75)),
            "lo": round(min(vals)), "hi": round(max(vals))}


def spread(s: dict) -> str:
    if s["n"] == 1:
        return "1 case"
    mid = f"; the middle half between {s['q1']} and {s['q3']} months" if s["n"] >= 4 else ""
    return f"{s['n']} cases: median {dur(s['median'])}{mid}; range {s['lo']}–{s['hi']} months"


# ------------------------------------------------------------------------------------------------ our records
@lru_cache(maxsize=4)
def _metro_lines(root: str) -> tuple:
    out = []
    for f in sorted(Path(root, "metro", "lines").glob("*.json")):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return tuple(out)


@lru_cache(maxsize=4)
def _highways(root: str) -> tuple:
    out = []
    for f in sorted(Path(root, "projects").glob("nhai-*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        ev = d.get("events") or []
        out.append({"id": d["id"], "name": d.get("name") or "", "mode": (d.get("facts") or {}).get("mode_raw"),
                    "km": (d.get("facts") or {}).get("length_km"),
                    "award": [e for e in ev if e.get("type") == "award" and e.get("date_kind") == "actual"
                              and len(e.get("date") or "") == 10],
                    "ad": [e for e in ev if e.get("type") == "appointed_date" and e.get("date_kind") == "actual"
                           and len(e.get("date") or "") == 10],
                    "done": [e for e in ev if e.get("type") in ("completion", "opened", "inauguration")
                             and e.get("date_kind") == "actual" and len(e.get("date") or "") >= 7]})
    return tuple(out)


_SRC = {"nhai_awards": "NHAI's list of awarded projects", "nhai_completed": "NHAI's list of completed projects",
        "datagov": "data.gov.in", "sansad": "a Parliament answer", "pib": "PIB", "mospi_flash": "MoSPI's Flash Report",
        "exchange_filing": "a stock-exchange filing", "curated": "an official notice", "corp": "the corporation"}


def _src(e: dict | None) -> str:
    return _SRC.get((e or {}).get("source"), (e or {}).get("source_label") or (e or {}).get("source") or "a source")


# ------------------------------------------------------------------------------------------------ metro
def _step(L: dict, key: str) -> dict | None:
    s = next((s for s in (L.get("milestones") or {}).get("steps") or [] if s.get("key") == key), None)
    return s if s and s.get("basis") == "source" and s.get("date") and len(s["date"]) >= 7 else None


def _sections(L: dict) -> list[dict]:
    """The line's opened sections by date; none when any section is known only by its financial year (then the first
    opening has no real date, and a later dated section would pass for it)."""
    secs = (L.get("metro") or {}).get("sections") or []
    if any(not (x.get("date") and len(x["date"]) >= 7) for x in secs):
        return []
    return sorted(secs, key=lambda x: x["date"])


def _sec_src(x: dict) -> str:
    s = (x.get("source") or {}).get("source")
    return {"corp": "the corporation", "pib": "PIB", "sansad": "a Parliament answer", "news": "news"}.get(s, s or "a source")


def metro(ctx, story: dict, today) -> list[str]:
    ids = {p["id"] for p in story.get("projects") or []}
    mine = [ctx.card("metro", p["id"]) or {} for p in story.get("projects") or [] if p["kind"] == "metro"]
    corp = next((c.get("facts", {}).get("corp") for c in mine if (c.get("facts") or {}).get("corp")), None)
    if not corp:
        return []
    lines = [L for L in _metro_lines(str(ctx.root)) if L.get("id") not in ids]
    same = [L for L in lines if (L.get("facts") or {}).get("corp") == corp]
    out: list[str] = []
    # first civil contract -> first section opened (the corporation's own lines; one case per contract date)
    seen, opened, waiting = set(), [], []
    for L in same:
        aw = _step(L, "awarded")
        if not aw or aw["date"] in seen:
            continue
        secs = [x for x in _sections(L) if x["date"] >= aw["date"]]
        name = re.sub(r"\s*\(.*?\)", "", L.get("name") or L["id"])
        if secs:
            seen.add(aw["date"])
            m = months_between(aw["date"], secs[0]["date"])
            opened.append(m)
            out.append(f"Precedent ({corp}'s own lines): {name}: first contract awarded {when(aw['date'])} "
                       f"({_src(aw)}), first section opened {when(secs[0]['date'])} ({_sec_src(secs[0])}): {dur(m)}")
        else:
            so = next((s for s in (L.get("milestones") or {}).get("steps") or [] if s.get("key") == "sections_open"), {})
            if so.get("state") == "not_yet" and so.get("date") and months_between(aw["date"], so["date"]) >= 24:
                seen.add(aw["date"])
                waiting.append(f"{name}: first contract awarded {when(aw['date'])} ({_src(aw)}), no section open as "
                               f"of {when(so['date'])} ({_src(so)}), {dur(months_between(aw['date'], so['date']))} on")
    if waiting:
        out.append(f"Precedent ({corp}'s own lines), still to open: " + "; ".join(waiting))
    # sanction -> first contract and -> first section (the corporation's own lines; one case per sanction)
    seen_s = set()
    for L in same:
        sa = _step(L, "sanction")
        if not sa or sa["date"] in seen_s:
            continue
        seen_s.add(sa["date"])
        name = re.sub(r"\s*\(.*?\)", "", L.get("name") or L["id"])
        aw, secs = _step(L, "awarded"), _sections(L)
        bits = []
        if aw and aw["date"] >= sa["date"]:
            bits.append(f"first contract {when(aw['date'])}, {dur(months_between(sa['date'], aw['date']))} later")
        if secs and secs[0]["date"] >= sa["date"]:
            bits.append(f"first section opened {when(secs[0]['date'])}, "
                        f"{dur(months_between(sa['date'], secs[0]['date']))} after the sanction")
        if bits:
            out.append(f"Precedent ({corp}'s own lines): {name}: sanctioned {when(sa['date'])} ({_src(sa)}); "
                       + "; ".join(bits))
    # sanction -> first section, other metro and RRTS lines (every dated section after that sanction)
    vals, cases = [], []
    for L in lines:
        if L in same:
            continue
        sa, secs = _step(L, "sanction"), _sections(L)
        if not sa or not secs or secs[0]["date"] < sa["date"]:
            continue
        m = months_between(sa["date"], secs[0]["date"])
        if m < 12:  # no metro line opens within a year of its sanction: that section belongs to an earlier phase
            continue
        vals.append(m)
        cases.append((m, re.sub(r"\s*\(.*?\)", "", L.get("name") or L["id"]), sa, secs[0]))
    if len(vals) >= 3:
        s = stats(vals)
        near = sorted(cases, key=lambda c: abs(c[0] - s["median"]))[:3]
        out.append("Precedent (other metro and RRTS lines in our records): from sanction to the first section opened, "
                   + spread(s) + ". Closest to the median: "
                   + "; ".join(f"{n} (sanctioned {when(a['date'])}, {_src(a)}; first section {when(b['date'])}, "
                               f"{_sec_src(b)})" for _m, n, a, b in near))
    if opened:
        m = round(median(opened))
        start = story.get("event_date") or ""
        if len(start) >= 7:
            out.append(f"Projection (rough, from precedent): no contract is signed yet; even counted from "
                       f"{when(start[:7])}, when these bids closed, {corp}'s own pace of {dur(m)} from first contract to "
                       f"first section would put a first section no earlier than about {add_months(start, m)}")
    out.append(f"Not in our records: the dates {corp}'s earlier tenders closed, so the time from bid closing to "
               "contract award cannot be measured for its earlier lines")
    return out


# ------------------------------------------------------------------------------------------------ highways
def _similar(h: dict, mode: str | None, km: float | None) -> bool:
    if mode and h["mode"] != mode:
        return False
    if km and h["km"]:
        return km / 2 <= h["km"] <= km * 2
    return True


def _pairs(rows, a_key: str, b_key: str, lo: float, hi: float) -> list[tuple]:
    out = []
    for h in rows:
        for a in h[a_key]:
            b = next((b for b in sorted(h[b_key], key=lambda e: e["date"]) if b["date"] > a["date"]), None)
            if b:
                m = months_between(a["date"], b["date"])
                if lo <= m <= hi:
                    out.append((m, h, a, b))
                break
    return out


def _cases_line(label: str, step: str, pairs: list[tuple], what: tuple[str, str]) -> str | None:
    if not pairs:
        return None
    s = stats([p[0] for p in pairs])
    near = sorted(pairs, key=lambda p: abs(p[0] - s["median"]))[:2]
    ex = "; ".join(f"{re.sub(r'\s+', ' ', h['name'])[:70]} ({what[0]} {when(a['date'])}, {_src(a)}; {what[1]} "
                   f"{when(b['date'])}, {_src(b)})" for _m, h, a, b in near)
    return f"Precedent ({label}): {step}, {spread(s)}. Examples: {ex}"


def highway(ctx, story: dict, today) -> list[str]:
    p = next((p for p in story.get("projects") or [] if p["kind"] == "highway"), None)
    if not p:
        return []
    card = ctx.card("highway", p["id"]) or {}
    facts = card.get("facts") or {}
    mode, km = facts.get("mode_raw"), facts.get("length_km")
    rows = [h for h in _highways(str(ctx.root)) if h["id"] != p["id"]]
    text = " ".join((story.get("facts") or {}).get("lines") or []).lower()
    balance = "balance" in text or "balance" in (card.get("name") or "").lower()
    like = [h for h in rows if _similar(h, mode, km)]
    label = f"NHAI {mode or ''} works of {round(km / 2)}–{round(km * 2)} km".replace("  ", " ") if km else f"NHAI {mode} works"
    out = []
    start_pairs = _pairs(like, "award", "ad", 0, 60)
    done_pairs = _pairs(like, "ad", "done", 3, 120)
    if len(done_pairs) < 4 and mode:  # too few finished works of that length: the same mode, any length
        alt = _pairs([h for h in rows if h["mode"] == mode], "ad", "done", 3, 120)
        if len(alt) >= 4:
            done_pairs, done_label = alt, f"NHAI {mode} works of any length"
    done_label = locals().get("done_label", label)
    for line in (_cases_line(label, "contract awarded (LoA) to appointed date (work starts)", start_pairs,
                             ("awarded", "appointed date")),
                 _cases_line(done_label, "appointed date to completion stated as done", done_pairs,
                             ("appointed date", "done"))):
        if line:
            out.append(line)
    bal_start = bal_done = []
    if balance:
        bal = [h for h in rows if "balance" in h["name"].lower()]
        bal_start = _pairs(bal, "award", "ad", 0, 60)
        bal_done = _pairs(bal, "ad", "done", 3, 120)
        for line in (_cases_line("NHAI balance-work contracts", "contract awarded to appointed date", bal_start,
                                 ("awarded", "appointed date")),
                     _cases_line("NHAI balance-work contracts", "appointed date to completion stated as done",
                                 bal_done, ("appointed date", "done"))):
            if line:
                out.append(line)
    # projections from the story's own latest dated step
    ev = card.get("events") or []
    award = max((e["date"] for e in ev if e.get("type") == "award" and e.get("date_kind") == "actual"
                 and len(e.get("date") or "") >= 7), default=None)
    ad = max((e["date"] for e in ev if e.get("type") == "appointed_date" and e.get("date_kind") == "actual"
              and len(e.get("date") or "") >= 7), default=None)
    sp = bal_start if len(bal_start) >= 4 else start_pairs
    dp = bal_done if len(bal_done) >= 4 else done_pairs
    who = "balance-work contracts" if sp is bal_start and balance else label
    if award and (not ad or ad < award) and len(sp) >= 4:
        s = stats([x[0] for x in sp])
        out.append(f"Projection (rough, from precedent): at the pace of {who} ({s['q1']}–{s['q3']} months from award "
                   f"to appointed date, median {s['median']}), work on this contract, awarded {when(award)}, would start "
                   f"between about {add_months(award, s['q1'])} and {add_months(award, s['q3'])}")
        if len(dp) >= 4:
            d = stats([x[0] for x in dp])
            dwho = "balance-work contracts" if dp is bal_done and balance else done_label
            out.append(f"Projection (rough, from precedent): adding the {d['q1']}–{d['q3']} months that {dwho} took from "
                       f"appointed date to completion (median {d['median']}) to that start, the work would be done "
                       f"between about {add_months(award, s['median'] + d['q1'])} and "
                       f"{add_months(award, s['median'] + d['q3'])}")
    elif ad and len(dp) >= 4:
        s = stats([x[0] for x in dp])
        who = "balance-work contracts" if dp is bal_done and balance else done_label
        out.append(f"Projection (rough, from precedent): at the pace of {who} ({s['q1']}–{s['q3']} months from appointed "
                   f"date to completion, median {s['median']}), this work, started {when(ad)}, would be done between "
                   f"about {add_months(ad, s['q1'])} and {add_months(ad, s['q3'])}")
    return out


def precedents(ctx, story: dict, today) -> list[str]:
    try:
        if any(p["kind"] == "metro" for p in story.get("projects") or []):
            return metro(ctx, story, today)
        return highway(ctx, story, today)
    except (KeyError, ValueError, TypeError):  # a precedent is an extra: a record we cannot read leaves it out
        return []
