"""Project tender history (citizen contract 2.11; card key `tenders`, oldest first).

One road section has many tenders and contracts over time: the original construction, overlay / repair contracts,
annual maintenance, safety works, re-tenders. A project card lists every one we hold, past ones too:

- every tender linked to the project (tender_project_links, accepted; tender_link's same-stretch rule puts a tender on
  every record of its stretch), whatever its status, with the full citizen row (tender_export.build_rows, `keep`);
- the contracts NHAI's MIS award lists give for the project or its stretch (award_rows, one contract per work however
  many monthly lists repeat it): the row's own link (award_link) plus the same-stretch rule (tender_link.RegistryMatcher)
  on the NHAI registry records; shown on its own when no tender of ours matches it, else as that tender's award;
- curated awards / lowest bids (config/corrections.toml, enrich_events extractor "curated").

Each entry: `entry` (tender | award | curated), `date` (published, else the award date) and the citizen tender row
keys, plus `work` / `work_label` (tender_class.work_type), `km` [from, to] (tender_link.stretch_ranges; None when not
stated), `award` ({contractor, date, start, amount_cr, source, source_url, list} or None), `outcome` ({key, date,
contractor, amount_cr}: open | bids_closed (the closing date passed on the run date, 2.38) | closed | awarded | l1 |
retendered | to_award | cancelled; an award, lowest bid or re-tender comes before bids_closed) and `sources`
[{label, url}].
Only what a source states: a field the source does not give stays None.
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from datetime import date
from functools import lru_cache

from sqlalchemy import inspect, select

from . import db, names, plain
from .tender_class import WORK_LABELS, simple_kind, work_type
from .sources import award_store
from .tender_link import SAME_STRETCH, RegistryMatcher, TenderView, _nhkey, load_registry, stretch_ranges
from .tender_status import bids_closed

NHAI = "National Highways Authority of India"
# labels from the strings file (2.19): tender.list.<list>, tender.portal.<portal>, tender.work.<work>
LIST_LABEL = {k: plain.t(f"tender.list.{k}") for k in ("balance_for_award", "awarded_not_started", "awarded_in_fy",
                                                      "under_implementation", "completed")}
PORTAL_LABEL = {k: plain.t(f"tender.portal.{k}") for k in ("cppp", "eprocure", "gmrc", "punemetro", "cmrl")}
WORK_LABEL = {k: plain.t(f"tender.work.{k}") for k in WORK_LABELS}
MATCH_SIM = 0.6  # word overlap (Jaccard) for a tender and an award row to be the same work
SAME_SIM = 0.75  # for two award-list rows to be one contract (list texts differ by line breaks and dropped words)
_RETENDER_WORDS = re.compile(r"\(?\b(?:\d+(?:st|nd|rd|th)|second|third|fourth|fifth)\s+call\b\)?|\bre-?\s?tender(?:ed|ing)?\b|"
                             r"\bre-?\s?invit\w*|\bcall\s*[-–:]?\s*\d+\b", re.I)
_STOP = {"the", "of", "and", "in", "on", "for", "to", "from", "at", "with", "state", "section", "km", "nh", "mode",
         "basis", "work", "works", "a", "an", "by", "under", "existing", "gujarat", "length"}


def _words(text: str | None) -> set[str]:
    t = _RETENDER_WORDS.sub(" ", (text or "").lower())
    return {w for w in re.findall(r"[a-z]{3,}|\d+(?:\.\d+)?", t) if w not in _STOP}


def _norm(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _sim(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _same_work(a: set[str], b: set[str]) -> bool:
    """Two award-list texts of one work: similar words, or one text inside the other (a parsed row can carry the
    table's next cells: "... (PKG-IV) in the State of Maharashtra 753BE 44 4L TBD Maharashtra")."""
    if _sim(a, b) >= SAME_SIM:
        return True
    return min(len(a), len(b)) >= 8 and len(a & b) / min(len(a), len(b)) >= 0.9


def _km(text: str | None, road: set[str] | None = None) -> list[float] | None:
    """The km range a title states for this project's road: a range written next to another NH ("Ahmedabad Dholera
    Expressway NE-08 (km 0.000 to km 109.019) ... and Ahmedabad to Godhra section of NH 47") is not shown on the
    NH-47 page."""
    rs = stretch_ranges(text)
    if road:
        on = [r for r in rs if r[2] and _nhkey(r[2]) in road]
        if on:
            return [on[0][0], on[0][1]]
        rs = [r for r in rs if r[2] is None]
    return [rs[0][0], rs[0][1]] if rs else None


# table cells a parsed award-list row can carry after the project name ("... in the State of Maharashtra 753BE 40
# TBD 4L Gujarat, Maharashtr a"): the NH, length and mode columns, cut from the text shown
_TAIL = re.compile(r"\s+(?:NH-?\s?)?\d{1,4}\s?[A-Z]{0,2}\s+\d+(?:\.\d+)?\s+(?:\d\s?/?\s?\d?\s?L\s+)?"
                   r"(?:TBD|EPC|HAM|BOT|Item\s+Rate|NA)\b.*$", re.I)


def _clean(text: str) -> str:
    return _TAIL.sub("", text).strip() or text


def _id(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:20]


# ---------------------------------------------------------------------------
# NHAI MIS award rows -> contracts -> the projects of their stretch
# ---------------------------------------------------------------------------

def award_contracts(conn) -> list[dict]:
    """award_rows merged into one contract per work: the same row comes back in many monthly lists (to be awarded ->
    awarded, not started -> under implementation), with small text differences. Latest list first for each field."""
    ar = award_store.award_rows
    if not inspect(conn).has_table(ar.name):
        return []  # no award lists fetched yet (`tracker awards`)
    rows = [dict(r._mapping) for r in conn.execute(select(ar).order_by(ar.c.report_month.desc(), ar.c.sr_no))]
    groups: list[dict] = []
    by_key: dict[tuple, list[dict]] = defaultdict(list)
    from .sources.award_link import nh_in_text, nh_set
    for r in rows:
        text = " ".join((r["project"] or "").split())
        if not text:
            continue
        if r["list_kind"] == "balance_for_award":
            r = {**r, "contractor": None}  # that list's firm column is the DPR consultant, not a builder
        elif r["contractor"]:
            # a possible individual's name never leaves the store (names.py): the constant marker stands for it, so
            # two awards to withheld names still read as "a builder is named"
            r = {**r, "contractor": names.stored(r["contractor"])}
        ws = _words(text)
        key = ",".join(sorted(nh_set(r["nh"]) or nh_in_text(text)))  # the NH cell is empty on some parsed rows
        # one contract: similar text, and no different builder (lists repeat a contract with a corrected LoA date)
        g = next((g for g in by_key[key] if _same_work(ws, g["_w"])
                  and not (r["contractor"] and g["contractor"] and _norm(r["contractor"]) != _norm(g["contractor"]))
                  and not (r["loa_date"] and g["loa"] and r["loa_date"] != g["loa"]
                           and not (r["contractor"] and g["contractor"]))), None)
        if g is None:
            g = {"_w": ws, "text": _clean(text), "nh": r["nh"], "states": db.loads(r["states"], []) or [], "loa": None,
                 "start": None, "amount_cr": None, "contractor": None, "km": None, "lists": [], "months": [],
                 "url": r["url"], "list": r["list_kind"], "month": r["report_month"], "entities": set(),
                 "rows": 0}
            by_key[key].append(g)
            groups.append(g)
        g["rows"] += 1
        g["_w"] |= ws
        if len(_clean(text)) > len(g["text"]):
            g["text"] = _clean(text)  # the fullest wording ("Strengthening and Upgradation ..." over "Upgradation ...")
        for k, v in (("loa", r["loa_date"]), ("start", r["appointed_date"]), ("amount_cr", r["cost_cr"]),
                     ("contractor", r["contractor"])):
            if g[k] is None and v not in (None, ""):
                g[k] = v
        if g["km"] is None and r["km_from"] is not None and r["km_to"] is not None and r["km_from"] != r["km_to"]:
            g["km"] = [r["km_from"], r["km_to"]]
        if r["list_kind"] not in g["lists"]:
            g["lists"].append(r["list_kind"])
        g["months"].append(r["report_month"])
        if r["entity_id"] and r["entity_kind"] == "project" and r["link_status"] == "accepted":
            g["entities"].add(r["entity_id"])
    for g in groups:
        g["id"] = "award-" + _id(g["text"], g["loa"])
        g["first_month"] = min(m for m in g["months"] if m) if any(g["months"]) else None
    return groups


def contracts_by_project(conn) -> dict[str, list[dict]]:
    """project public id -> the NHAI MIS contracts of its stretch: the award row's own link, plus every NHAI registry
    record the same-stretch rule puts it on (tender_link.RegistryMatcher, reason SAME_STRETCH)."""
    groups = award_contracts(conn)
    reg = load_registry(conn)
    matcher = RegistryMatcher(reg.get("NHAI") or [])
    out: dict[str, list[dict]] = defaultdict(list)
    for g in groups:
        text = g["text"]
        if g["nh"] and not re.search(r"\bN\.?\s?H\b", text, re.I):
            text += f" (NH-{g['nh']})"
        tv = TenderView(g["id"], "nhai_mis", NHAI, NHAI, g["text"], text,
                        g["states"][0] if len(g["states"]) == 1 else None, None, "road", None)
        pids = set(g["entities"])
        for pid, _s, status, _rid, reasons in matcher.decide(tv):
            if status == "accepted" and SAME_STRETCH in reasons:
                pids.add(pid)
        for pid in pids:
            out[pid].append(g)
    return dict(out)


def curated_by_project(conn) -> dict[str, list[dict]]:
    """Curated awards and lowest bids (config/corrections.toml) per project, with their amount when one is given."""
    from . import enrich_store as es
    if not inspect(conn).has_table(es.enrich_events.name):
        return {}
    costs = {}
    for c in conn.execute(select(es.enrich_costs).where(es.enrich_costs.c.extractor == "curated")).mappings():
        costs.setdefault(c["item_id"], c)
    out: dict[str, list[dict]] = defaultdict(list)
    for e in conn.execute(select(es.enrich_events).where(es.enrich_events.c.extractor == "curated",
                                                         es.enrich_events.c.event_type.in_(["award", "bid_l1"]))).mappings():
        d = db.loads(e["data"], {}) or {}
        c = costs.get(d.get("correction_id"))
        out[e["entity_id"]].append({
            "id": "curated-" + _id(e["id"]), "type": e["event_type"], "date": e["event_date"], "claim": d.get("claim"),
            "contractor": names.stored(d.get("contractor")), "amount_cr": round(c["amount_inr"] / 1e7, 2) if c else None,
            "source_url": e["source_url"], "publisher": e["publisher"] or d.get("publisher")})
    return dict(out)


# ---------------------------------------------------------------------------
# one project's history
# ---------------------------------------------------------------------------

def _award_view(g: dict) -> dict:
    return {"contractor": g["contractor"], "date": g["loa"], "start": g["start"], "amount_cr": g["amount_cr"],
            "source": "nhai_mis", "source_label": LIST_LABEL.get(g["list"]) or plain.t("tender.list.none"), "source_url": g["url"],
            "list": g["list"], "list_month": g["month"]}


@lru_cache(maxsize=1)
def _site_portals() -> dict:
    from .sources.state_tender_pages import site_portals
    try:
        return site_portals()
    except OSError:
        return {}


def _portal_label(portal: str) -> str:
    """The source a tender row links to: the portal's name, an agency's own website by the agency's short name
    (config/state_tender_pages.toml `short`), else "<KEY> eProcurement portal"."""
    if portal in PORTAL_LABEL:
        return PORTAL_LABEL[portal]
    if not portal:
        return plain.t("tender.portal.none")
    site = _site_portals().get(portal)
    if site is not None:
        return plain.t("tender.portal.site", name=re.sub(r"\s+website$", "", site.short or site.name))
    return plain.t("tender.portal.other", portal=portal.upper())


def _tender_entry(row: dict, today: date, road: set[str] | None = None) -> dict:
    """A tender we hold. Outcome: open while the row is live (tender_status: its closing date not passed on the run
    date); bids_closed once its closing date has passed, whatever its source last said (issue #65); closed when its
    source delisted it before its closing date (or gave none). An award, a lowest bid or a re-tender found later
    (project_history) replaces the outcome: those come before "bids closed"."""
    title = row.get("title")
    due = (row.get("closing_current") or "")[:10] or None
    agg = row.get("aggregator")
    if row.get("status") == "live" and not bids_closed(due, today):
        outcome = {"key": "open", "date": due}
    elif bids_closed(due, today) and agg and not agg.get("corrigenda"):
        # read from FreeTender's open data (2.45): its date as last read, never "bids closed"
        outcome = {"key": "closing_passed", "date": due, "read": agg.get("read")}
    elif bids_closed(due, today):
        outcome = {"key": "bids_closed", "date": due}
    else:
        outcome = {"key": "closed", "date": due}
    portal = row.get("portal") or ""
    label = (plain.t("tender.portal.aggregator", name=agg.get("name") or "FreeTender", licence=agg.get("licence") or "",
                     origin=agg.get("origin") or "") if agg else _portal_label(portal))
    srcs = [{"label": label, "url": row.get("url")}] if row.get("url") else []
    return {**row, "entry": "tender", "date": row.get("published"), "work": work_type(title),
            "work_label": WORK_LABEL[work_type(title)], "km": _km(title, road), "award": None, "outcome": outcome,
            "sources": srcs, "_w": _words(title)}


def _award_entry(g: dict, road: set[str] | None = None) -> dict:
    w = work_type(g["text"])
    a = _award_view(g)
    if g["loa"]:
        outcome = {"key": "awarded", "date": g["loa"], "contractor": g["contractor"], "amount_cr": g["amount_cr"]}
    elif g["lists"] == ["balance_for_award"]:
        outcome = {"key": "to_award", "date": g["month"]}  # the latest list that still shows it (YYYY-MM)
    else:
        outcome = {"key": "awarded", "date": None, "contractor": g["contractor"], "amount_cr": g["amount_cr"]}
    return {"id": g["id"], "entry": "award", "date": g["loa"] or g["start"], "listed_since": g["first_month"],
            "title": g["text"], "work": w,
            "work_label": WORK_LABEL[w], "km": g["km"] or _km(g["text"], road), "status": "awarded" if g["loa"] else "planned",
            "published": None, "closing_current": None, "est_cost_cr": None, "est_cost_is_estimate": False,
            "url": g["url"], "award": a, "outcome": outcome,
            "sources": [{"label": plain.t("tender.list.month", label=a["source_label"], month=g["month"])
                         if g["month"] else a["source_label"], "url": g["url"]}],
            "_w": g["_w"]}


def project_history(tenders: list[dict], contracts: list[dict] | None, curated: list[dict] | None,
                    today: date, road: set[str] | None = None) -> list[dict]:
    """Every tender of the project (tender rows from enrich_export.tenders_for), its stretch's NHAI MIS contracts and
    curated awards, as one list, oldest first. `road`: the project's NH numbers (tender_link._nhkey spelling), so a
    km range is shown only when it is on this road."""
    road = {_nhkey(n) for n in road} if road else None
    out = [_tender_entry(t, today, road) for t in tenders]
    tenders_ = sorted(out, key=lambda e: (e["date"] or "", e["id"]))
    # a later tender for the same work (2nd call, re-tender) means the earlier one was put out to bid again
    for i, a in enumerate(tenders_):
        for b in tenders_[i + 1:]:
            if (b["date"] or "") > (a["date"] or "") and _sim(a["_w"], b["_w"]) >= 0.85:
                a["outcome"] = {"key": "retendered", "date": b["date"]}
                break
    used = set()
    for g in sorted(contracts or [], key=lambda g: g["loa"] or ""):
        best, best_s = None, 0.0
        g_consult = work_type(g["text"]) == "consultancy"
        for e in tenders_:
            if e["award"] is not None or (g["loa"] and e["date"] and g["loa"] < e["date"][:10]):
                continue
            if (e["work"] == "consultancy") != g_consult:
                continue  # the Authority's Engineer tender is not the works contract it supervises
            s = _sim(e["_w"], g["_w"])
            if s >= MATCH_SIM and s > best_s:
                best, best_s = e, s
        if best is not None:
            # the tender of this listed work: its award when NHAI's list gives one (else the list only confirms it)
            if g["loa"] or g["contractor"]:
                best["award"] = _award_view(g)
            if g["loa"]:
                best["outcome"] = {"key": "awarded", "date": g["loa"], "contractor": g["contractor"],
                                   "amount_cr": g["amount_cr"]}
            best["sources"] = best["sources"] + [{"label": LIST_LABEL.get(g["list"]) or plain.t("tender.list.none"),
                                                  "url": g["url"]}]
            used.add(g["id"])
    out += [_award_entry(g, road) for g in contracts or [] if g["id"] not in used]
    # curated: an award supersedes the lowest-bid entry of the same contractor; attach to the latest works tender
    # published before it (within a year) when there is one, else its own entry
    cur = sorted(curated or [], key=lambda c: (c["date"] or "", c["type"] != "bid_l1"))
    awarded_by = {(c["contractor"] or "").lower() for c in cur if c["type"] == "award"}
    for c in cur:
        if c["type"] == "bid_l1" and (c["contractor"] or "").lower() in awarded_by:
            continue
        key = "awarded" if c["type"] == "award" else "l1"
        oc = {"key": key, "date": c["date"], "contractor": c["contractor"], "amount_cr": c["amount_cr"]}
        src = {"label": c["publisher"] or plain.t("tender.source.news"), "url": c["source_url"]}
        cand = [e for e in tenders_ if e["award"] is None and e["date"] and c["date"] and e["date"][:10] <= c["date"]
                and (date.fromisoformat(c["date"][:10]) - date.fromisoformat(e["date"][:10])).days <= 366
                and simple_kind(e.get("title")) == "works"]
        # else the work NHAI's list still shows as to be awarded (the balance work of a re-tendered package)
        cand = cand or [e for e in out if e["entry"] == "award" and e["outcome"]["key"] == "to_award"
                        and (e.get("listed_since") or "") <= (c["date"] or "")[:7]]
        if cand:
            e = cand[-1]
            e["award"] = {"contractor": c["contractor"], "date": c["date"] if key == "awarded" else None, "start": None,
                          "amount_cr": c["amount_cr"], "source": "curated", "source_label": src["label"],
                          "source_url": c["source_url"], "list": None, "list_month": None, "lowest_bid": key == "l1"}
            e["outcome"] = oc
            e["sources"] = e["sources"] + [src]
            if e["entry"] == "award":
                e["date"] = c["date"]
            continue
        w = "other"
        out.append({"id": c["id"], "entry": "curated", "date": c["date"], "title": c["claim"], "work": w,
                    "work_label": None, "km": None, "status": key, "published": None, "closing_current": None,
                    "est_cost_cr": None, "est_cost_is_estimate": False, "url": c["source_url"],
                    "award": {"contractor": c["contractor"], "date": c["date"] if key == "awarded" else None,
                              "start": None, "amount_cr": c["amount_cr"], "source": "curated",
                              "source_label": src["label"], "source_url": c["source_url"], "list": None,
                              "list_month": None, "lowest_bid": key == "l1"},
                    "outcome": oc, "sources": [src]})
    for e in out:
        e.pop("_w", None)
    # oldest first; a contract still to be awarded (no date) by the month NHAI first listed it
    out.sort(key=lambda e: (e["date"] or e.get("listed_since") or "9999", e["id"]))
    return out
