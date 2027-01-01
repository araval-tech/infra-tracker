"""Kaam Chalu Hai's own analysis for a news story, computed by code from the tracker's records (no model).

Every article must carry at least one finding of our own (config/news/prompts/writer.md). These are those findings,
each a plain sentence the writer states as a finding (with "our records" at most twice an article), its numbers worked out
here so the code check finds them in the facts:
  corridor     the packages of the story's road: how many, their status in the record, kilometres by status, the
               ones being built past their scheduled date, the stretch that is stuck (cancelled or late) around this one
  cost per km  this package's cost per kilometre against the road's other packages (record cost / length), and a
               contract's value per kilometre against other awards on the same road
  dates        how many times the record's scheduled completion date has moved since we started reading it, and by
               how much; days late against the schedule
  builder      the contractor's record in our builder index (contracts, done, open, being built, kilometres)
  tenders      a group of tenders: estimate per kilometre and per station of each package, and against the same
               agency's other works tenders this year that state a length
"""
from __future__ import annotations

import re
from datetime import date
from statistics import median

from .news_detect import Ctx, _trim, crore_text, date_text, iso10, slug

STATUS_WORDS = {"completed": "done", "open_to_traffic": "open with some work left", "partly_open": "partly open",
                "under_construction": "being built", "terminated": "contract cancelled",
                "reawarded": "contract cancelled, balance work re-awarded",
                "awarded_not_started": "builder chosen, not started", "approved_not_awarded": "approved, no builder yet"}
ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50}


def _roman(s: str) -> int | None:
    s = s.upper()
    if not s or any(c not in ROMAN for c in s):
        return None
    total = 0
    for i, c in enumerate(s):
        v = ROMAN[c]
        total += -v if i + 1 < len(s) and ROMAN[s[i + 1]] > v else v
    return total


def _pkg_no(label: str | None) -> float:
    m = re.search(r"(?i)(?:pkg|package)\s*-?\s*([IVXL]+|\d+)([AB]?)", label or "")
    if not m:
        return 999.0
    n = _roman(m.group(1)) if not m.group(1).isdigit() else int(m.group(1))
    return float(n or 999) + (0.5 if m.group(2) else 0)


def _label(p: dict) -> str:
    return (p.get("package_label") or "").replace("Pkg ", "Package ").strip() or "a package"


def corridor(ctx: Ctx, pid: str, today: date) -> list[str]:
    card = ctx.card("highway", pid) or {}
    c = card.get("corridor") or {}
    if not c.get("id"):
        return []
    cc = ctx.card("corridor", c["id"]) or {}
    pk = [dict(p) for p in cc.get("packages") or [] if p.get("package_label") and p.get("role", "works") == "works"]
    if len(pk) < 2:
        return []
    changed = []
    for p in pk:  # the record's status, corrected by later official evidence (a Parliament answer, a new award)
        was = p.get("status")
        p["status"] = effective_status(ctx, p["id"], was)
        if p["status"] != was and was != "terminated":
            changed.append((p, was))
    name = cc.get("name") or c.get("name")
    out = []
    by: dict[str, list[dict]] = {}
    for p in pk:
        by.setdefault(p.get("status") or "unknown", []).append(p)
    parts = []
    for st in ("completed", "open_to_traffic", "under_construction", "terminated", "reawarded", "awarded_not_started"):
        if by.get(st):
            km = sum(float(p.get("length_km") or 0) for p in by[st])
            parts.append(f"{len(by[st])} {STATUS_WORDS[st]}" + (f" ({_trim(round(km, 1))} km)" if km else ""))
    # what the record lists: a road may have packages that NHAI's record does not hold (Kanpur's Package IIB)
    out.append(f"NHAI's records list {len(pk)} works packages on the {name} (other packages may exist outside "
               f"these records): " + ", ".join(parts) + ".")
    for p, was in changed:
        out.append(f"{_label(p)} is counted here as {STATUS_WORDS.get(p['status'], p['status'])}: a Lok Sabha answer "
                   f"reported its contract terminated and a later award followed, though NHAI's project record still "
                   f"says {STATUS_WORDS.get(was, was)}.")
    late = []
    for p in by.get("under_construction", []):
        sc = iso10(p.get("scheduled_completion"))
        if sc and len(sc) == 10 and sc < today.isoformat():
            late.append((p, (today - date.fromisoformat(sc)).days, sc))
    if late:
        late.sort(key=lambda x: -x[1])
        out.append(f"Of the packages being built on the {name}, {len(late)} "
                   f"{'is' if len(late) == 1 else 'are'} past {'its' if len(late) == 1 else 'their'} scheduled "
                   "completion date in the record: " + "; ".join(f"{_label(p)} by {d} days (due {date_text(sc)})" for p, d, sc in late) + ".")
    # the stuck stretch around this package: neighbours in package order that are cancelled or late
    order = sorted(pk, key=lambda p: _pkg_no(p.get("package_label")))
    idx = next((i for i, p in enumerate(order) if p["id"] == pid), None)
    stuck_ids = {p["id"] for p in by.get("terminated", []) + by.get("reawarded", [])} | {p["id"] for p, _d, _s in late}
    if idx is not None and pid in stuck_ids:  # only when the story's own package is cancelled or late
        lo = hi = idx
        while lo - 1 >= 0 and order[lo - 1]["id"] in stuck_ids:
            lo -= 1
        while hi + 1 < len(order) and order[hi + 1]["id"] in stuck_ids:
            hi += 1
        run = order[lo:hi + 1]
        if len(run) > 1:
            km = sum(float(p.get("length_km") or 0) for p in run)
            out.append(f"{len(run)} neighbouring packages of the {name} are cancelled or past their date, side by "
                       f"side: " + ", ".join(f"{_label(p)} ({STATUS_WORDS.get(p.get('status'), p.get('status'))}"
                                                              f", {_trim(round(float(p.get('length_km') or 0), 1))} km)"
                                                              for p in run) + f", {_trim(round(km, 1))} km in all.")
    # cost per km in the record (NHAI's total project cost / length)
    per = [(p, float(p["cost_cr"]) / float(p["length_km"])) for p in pk if p.get("cost_cr") and p.get("length_km")]
    me = next((x for x in per if x[0]["id"] == pid), None)
    if me and len(per) >= 3:
        others = [v for p, v in per if p["id"] != pid]
        rank = 1 + sum(1 for v in others if v > me[1])
        out.append(f"Among the packages in NHAI's records, the {_label(me[0])} project costs {crore_text(me[1] * 1e7)} per km "
                   f"({crore_text(float(me[0]['cost_cr']) * 1e7)} for {_trim(round(float(me[0]['length_km']), 2))} km); "
                   f"the median of the road's other {len(others)} packages is {crore_text(median(others) * 1e7)} per km, "
                   f"so it ranks {rank} of {len(per)} by cost per km.")
    return out


OFFICIAL_EVENT_SOURCES = ("sansad", "pib", "nhai_awards", "nhidcl_status", "mospi_flash", "datagov", "nhai_completed")


def effective_status(ctx: Ctx, pid: str, status: str | None) -> str | None:
    """The record's status unless later official evidence says otherwise: a contract a Parliament answer reports as
    terminated (not a notice: sansad_annexures.status_of) after the record's own status, and re-awarded when a later
    award follows (a company's filing or a curated, sourced award). Found 09-Dec-2026: NHAI's Data Lake still showed
    Vadodara–Mumbai Expressway Package IX as being built after the Lok Sabha answer of 30-Jul-2026 said it was
    terminated and a new letter of acceptance followed on 09-Nov-2026."""
    from .sansad_annexures import status_of
    card = ctx.card("highway", pid) or {}
    term = None
    for e in card.get("events") or []:
        if e.get("type") == "termination" and e.get("source") in OFFICIAL_EVENT_SOURCES and iso10(e.get("date")):
            if status_of(e.get("quote") or "") == "terminated" or (not e.get("quote") and e.get("source") != "sansad"):
                term = max(term or "", iso10(e["date"]))
    if not term and status != "terminated":
        return status
    after = [iso10(e.get("date")) for e in card.get("events") or []
             if e.get("type") == "award" and iso10(e.get("date")) and (not term or iso10(e["date"]) > term)
             and (e.get("curated") or e.get("source") in ("exchange_filing", "nhai_awards"))]
    if after:
        return "reawarded"
    if term and status in ("under_construction", "awarded_not_started", None):
        return "terminated"
    return status


def awards_on_road(ctx: Ctx, story: dict) -> list[str]:
    """A contract's value per km against other awards on the same road (the cards' contract records)."""
    lines = story["facts"]["lines"]
    val = next((it["v"] for it in story["facts"]["items"] if it["k"] in ("contract_value", "bid_value")), None)
    m = next((re.search(r"km ([\d.]+) to km ([\d.]+)", ln) for ln in lines if ln.startswith(("Stretch", "Work 1: s"))), None)
    hw = next((p for p in story.get("projects") or [] if p["kind"] == "highway"), None)
    if not (val and m and hw):
        return []
    km = abs(float(m.group(2)) - float(m.group(1)))
    if km <= 0:
        return []
    out = [f"The contract value works out to {crore_text(val / km)} per km over the {_trim(round(km, 2))} km stretch."]
    c = (ctx.card("highway", hw["id"]) or {}).get("corridor") or {}
    cc = ctx.card("corridor", c.get("id")) if c.get("id") else None
    comp = []
    for p in (cc or {}).get("packages") or []:
        if not p.get("package_label"):
            continue
        for t in (ctx.card("highway", p["id"]) or {}).get("tenders") or []:
            a = t.get("award") or {}
            if t.get("entry") != "award" and a.get("source") != "curated":
                continue
            if not (a.get("amount_cr") and t.get("km") and len(t["km"]) == 2):
                continue
            k = abs(float(t["km"][1]) - float(t["km"][0]))
            d = iso10(a.get("date") or t.get("date"))
            if k > 0 and d and d >= "2023":
                comp.append((p, a, k, d))
    seen = set()
    for p, a, k, d in sorted(comp, key=lambda x: x[3], reverse=True):
        key = (p["id"], d)
        if key in seen or p["id"] == hw["id"] and d == story.get("event_date"):
            continue
        seen.add(key)
        out.append(f"On the same road, {_label(p)} was awarded on {date_text(d)} to {a.get('contractor')} for "
                   f"{crore_text(float(a['amount_cr']) * 1e7)} over {_trim(round(k, 2))} km, {crore_text(float(a['amount_cr']) * 1e7 / k)} per km"
                   + (" (as reported)" if a.get("source") == "curated" else " (NHAI's list)") + ".")
        if len(seen) >= 3:
            break
    return out


def _days_between(old: str, new: str) -> int | None:
    a, b = iso10(old), iso10(new)
    if not a or not b or len(a) != 10 or len(b) != 10:
        return None
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def date_moves(ctx: Ctx, pid: str, today: date) -> list[str]:
    card = ctx.card("highway", pid) or {}
    moves = []
    for h in card.get("history") or []:
        for ch in h.get("changes") or []:
            if ch.get("field") == "scheduled_completion_date" and ch.get("old") and ch.get("new"):
                moves.append((h.get("snapshot_date"), ch["old"], ch["new"]))
    out = []
    first = (card.get("source") or {}).get("first_seen")
    if moves:
        # the record gives some dates as a month only ("2026-12"): no day count for those
        days = [_days_between(o, n) for _s, o, n in moves]
        times = {1: "once", 2: "twice"}.get(len(moves), f"{len(moves)} times")
        out.append(f"The scheduled completion date has moved {times}: " + "; ".join(
                       f"on {date_text(s)} from {date_text(o)} to {date_text(n)}"
                       + ("" if d is None else f", {abs(d)} days {'later' if d >= 0 else 'earlier'}")
                       for (s, o, n), d in zip(moves, days)) + ".")
    st = card.get("status") or {}
    if st.get("late_by_days"):
        out.append(f"Against the scheduled date in the record, the work is {st['late_by_days']} days late.")
    return out


def builder(ctx: Ctx, name: str | None) -> list[str]:
    if not name:
        return []
    ix = ctx.files.get("builders/index.json") or {}
    want = slug(re.sub(r"(?i)\b(ltd|limited|pvt|private)\b\.?", "", name))
    for r in ix.get("rows") or []:
        if slug(re.sub(r"(?i)\b(ltd|limited|pvt|private)\b\.?", "", r.get("name") or "")) == want:
            bs = r.get("by_status") or {}
            parts = [f"{bs[k]} {w}" for k, w in (("done", "done"), ("open", "open with some work left"),
                                                 ("building", "being built"), ("not_started", "not started"))
                     if bs.get(k)]
            km = (r.get("km") or {}).get("km")
            return [f"{r['name']} has {r['contracts']} highway contracts in our builder index: "
                    + ", ".join(parts) + (f", {_trim(round(float(km), 1))} km in all" if km else "") + "."]
    return []


def tenders_group(ctx: Ctx, story: dict) -> list[str]:
    lines = story["facts"]["lines"]
    pk = {}
    for ln in lines:
        m = re.match(r"Package (\d+): (.+)$", ln)
        if m:
            pk.setdefault(int(m.group(1)), {})["title"] = m.group(2)
        m = re.match(r"Package (\d+) estimated cost stated in the tender: ₹([\d,.]+) crore", ln)
        if m:
            pk.setdefault(int(m.group(1)), {})["cr"] = float(m.group(2).replace(",", ""))
    rows = []
    for n, p in sorted(pk.items()):
        km = re.search(r"(?i)\bof\s+([\d.]+)\s*km", p.get("title") or "")
        stn = re.search(r"(?i)(\d+)\s*nos?\.?\s*(?:of\s+)?(?:elevated\s+)?stations?", p.get("title") or "")
        if km and p.get("cr"):
            rows.append((n, float(km.group(1)), int(stn.group(1)) if stn else None, p["cr"]))
    if len(rows) < 2:
        return []
    out = []
    per = [(n, cr / km) for n, km, _s, cr in rows]
    hi = max(per, key=lambda x: x[1])
    lo = min(per, key=lambda x: x[1])
    tot_km = sum(km for _n, km, _s, _c in rows)
    tot_cr = sum(cr for _n, _k, _s, cr in rows)
    out.append(f"Across the {len(rows)} tenders the estimates come to {crore_text(tot_cr / tot_km * 1e7)} "
               f"per km over {_trim(round(tot_km, 3))} km; per package they range from {crore_text(lo[1] * 1e7)} per km "
               f"(Package {lo[0]}) to {crore_text(hi[1] * 1e7)} per km (Package {hi[0]}).")
    out.append("Per package, estimate per km and per station: " + "; ".join(
        f"Package {n}: {crore_text(cr / km * 1e7)} per km" + (f", {crore_text(cr / s * 1e7)} per station" if s else "")
        for n, km, s, cr in rows) + ".")
    # the same agency's other works tenders this year that state a length
    org = next((ln.split(": ", 1)[1] for ln in lines if ln.startswith("Agency: ")), "")
    year = str(story.get("event_date") or "")[:4]
    from .news_detect import _tender_rows
    ours = {ln.split(": ", 1)[1] for ln in lines if re.match(r"Package \d+ tender reference", ln)}
    other = []
    for r in _tender_rows(ctx):
        if r.get("org") != org or r.get("kind") != "works" or r.get("ref") in ours:
            continue
        if not str(r.get("published") or "").startswith(year) or r.get("est_cost_basis") != "tender_value":
            continue
        km = re.search(r"(?i)\bof\s+([\d.]+)\s*km", r.get("title") or "")
        if km and r.get("est_cost_inr"):
            other.append((r, float(km.group(1)), float(r["est_cost_inr"]) / 1e7))
    for r, km, cr in other[:2]:
        t = ((r.get("title_plain") or {}).get("en") or r.get("title") or "")[:160]
        out.append(f"For comparison, the same agency's tender of {date_text(iso10(r.get('published')))} for \"{t}\" "
                   f"states {crore_text(cr * 1e7)} for {_trim(km)} km, {crore_text(cr / km * 1e7)} per km (its scope "
                   f"differs: read the title).")
    ext = [ln for ln in lines if "the deadline was extended" in ln]
    if ext:
        out.append(f"{len(ext)} of the {len(rows)} packages had their bid deadline extended before closing.")
    return out


def metro_line(ctx: Ctx, pid: str, today: date) -> list[str]:
    """A metro line's state in our records: length, stations, work done, target and lateness, cost."""
    card = ctx.card("metro", pid) or {}
    f = card.get("facts") or {}
    st = card.get("status") or {}
    name = card.get("name") or pid
    bits = []
    if f.get("length_km"):
        bits.append(f"{_trim(round(float(f['length_km']), 2))} km long")
    if f.get("stations"):
        bits.append(f"{int(f['stations'])} stations")
    if f.get("progress_pct") is not None:
        bits.append(f"{_trim(round(float(f['progress_pct']), 2))}% of the work done as of {date_text(f.get('progress_as_of'))}"
                    if f.get("progress_as_of") else f"{_trim(round(float(f['progress_pct']), 2))}% of the work done")
    if f.get("target"):
        bits.append(f"target {date_text(f['target'])}")
    out = []
    if bits:
        out.append(f"The {name}: " + ", ".join(bits) + f"; status: {(st.get('label') or '').lower()}.")
    if st.get("late_text"):
        out.append(f"{st['late_text']}.")
    return out


def analyse(ctx: Ctx, story: dict, today: date) -> list[str]:
    out: list[str] = []
    for p in [p for p in story.get("projects") or [] if p["kind"] == "metro"][:2]:
        if story["type"] in ("milestone", "press_release", "delayed", "cost_revised", "opened", "trial_run"):
            out += metro_line(ctx, p["id"], today)
    hw = [p for p in story.get("projects") or [] if p["kind"] == "highway"]
    for p in hw[:1]:
        out += corridor(ctx, p["id"], today)
        out += date_moves(ctx, p["id"], today)
    if story["type"] in ("award", "lowest_bidder"):
        out += awards_on_road(ctx, story)
        who = next((it["v"] for it in story["facts"]["items"] if it["k"] in ("builder", "bidder")), None)
        out += builder(ctx, who)
    if story["type"] == "bids_closed":
        out += tenders_group(ctx, story)
    # how long comparable projects took between steps, for "What Comes Next" (news_precedent.py)
    from .news_precedent import precedents
    out += precedents(ctx, story, today)
    return out
