"""Corridor cards and enriched project cards for the citizen site (contract 2.4; called by citizen_export.main).

Adds to the citizen files built by citizen_export.build (documented in app/public/data/DATA_CONTRACT.md,
"Corridors and enrichment (2.4)"):

  projects/corridor-<slug>.json   one card per corridor (packages, rollup, union geometry, events, costs, tenders,
                                  reconciliation, story, sources)
  corridors.min.json              one compact row per corridor (search: name + aliases first)
  geo/approx.geojson              approximate routes of packages NHAI publishes no route for (always flagged)
  projects/<id>.json              + corridor, events (sourced, merged with the registry's), costs, cost_summary,
                                  tenders, reconciliation, story, sources, route_approx
  projects.min.json rows          + corridor, corridor_name, route_approx, events_sourced, recon, expressway,
                                  expressway_via, expressway_unit (2.7)
  index.json                      + files.corridors, files.geo.approx, enrichment {counts, last runs, expressways}
  geo/nhai.geojson, geo/approx.geojson, routes.pmtiles (nhai layer)   + `x: 1` on expressway packages (2.7, see
                                  map_category.classify: corridor kind, MoRTH's access-controlled list, or the
                                  package's own name)

Nothing here changes a registry field: sourced facts that disagree with NHAI's list are shown next to it
(`reconciliation`), never instead of it.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date

from sqlalchemy import select

from . import corridors as C
from .tender_status import row_status
from . import db, export, geo, names, plain, registry, rejected_links, tender_history
from .enrich_extract import planned_label
from . import milestones, road_milestones as RM
from .tender_link import nh_numbers, registry_nh
from . import enrich_store as es
from . import map_category as MC

SOURCE_RANK = {"curated": 0, "pib": 1, "sansad": 2, "tender": 3, "news": 4, "nhai_dl": 5}
MILESTONES = ("sanction", "foundation_stone", "award", "appointed_date", "opened_trial", "opened", "inauguration",
              "completion", "termination", "retender", "bid_l1", "cost_revision")
OPENING = ("opened_trial", "opened", "inauguration")
NOT_DONE = ("approved_not_awarded", "awarded_not_started", "under_construction", "not_published")
DONE = ("completed", "open_to_traffic")
MAX_EVENTS = 60


def _id(*parts) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:24]


def source_label(src: str | None) -> str:
    k = f"enrich.source.{src}"
    return plain.t(k) if k in plain.strings() else (src or "")


def _sources_text(srcs: list[dict]) -> str:
    labels = list(dict.fromkeys(source_label(s["source"]) for s in srcs))
    return plain.join_list(labels[:3])


def _fd(iso: str | None) -> str | None:
    return plain.fmt_date(iso) if iso else None


# ---------------------------------------------------------------------------
# events
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# checked AI / news findings that may reach the story (app/DESIGN.md "Evidence"): `promote`
# ---------------------------------------------------------------------------

PROMOTED_CONFIDENCE = 0.85
# (c) the words that state the event, and the event types each one states
EVENT_WORDS: list[tuple[re.Pattern, tuple[str, ...]]] = [(re.compile(p, re.I), ts) for p, ts in [
    (r"\bdeclared\s+(?:as\s+)?(?:the\s+)?(?:l-?1|lowest)\b|(?<!second-)(?<!second\s)(?<!2nd\s)\blowest\s+"
     r"(?:\(l-?1\)\s+)?bidd?er\b|\bl-?1\s+bidd?er\b", ("bid_l1",)),
    (r"\bawarded\b|\bLoA\b|\bletter\s+of\s+(?:acceptance|award)\b", ("award",)),
    (r"\bterminated\b|\bforeclosed\b", ("termination",)),
    (r"\bopened\b|\bthrown\s+open\b", ("opened", "opened_trial")),
    (r"\binaugurated\b|\bdedicated\s+to\s+the\s+nation\b", ("inauguration",)),
    (r"\bcommenced\b|\bappointed\s+date\b", ("appointed_date",)),
    (r"\bcompleted\b|\bCC\s+(?:was\s+|has\s+been\s+)?issued\b|\bPCOD\b", ("completion",)),
    (r"\bfoundation\s+stones?\b", ("foundation_stone",)),
]]
_TRIAL = re.compile(r"\btrial|\btesting\b|\btest\s+basis", re.I)
_OFFICIAL_HOST = re.compile(r"(?:^|\.)(?:gov\.in|nic\.in|nhai\.org|nhai\.gov\.in)$", re.I)
_OFFICIAL_PUB = re.compile(r"^(?:PIB\b|Lok Sabha|Rajya Sabha|Parliament|NHAI\b|MoRTH\b|National Highways Authority|"
                           r"Ministry of Road)", re.I)
DATE_TOLERANCE_DAYS = 7


def _data(r: dict) -> dict:
    return db.loads(r.get("data"), {}) if isinstance(r.get("data"), str) else (r.get("data") or {})


def outlet(r: dict) -> str:
    """One key per outlet: 'Business Today on MSN' = 'Business Today'; else the source URL's host."""
    from urllib.parse import urlsplit
    pub = re.sub(r"\s+on\s+msn$", "", (r.get("publisher") or "").strip(), flags=re.I)
    k = re.sub(r"[^a-z0-9]", "", re.sub(r"^the\s+", "", pub.lower()))
    if k and k not in ("msn", "news"):
        return k
    host = urlsplit(r.get("source_url") or "").netloc.lower()
    return re.sub(r"^www\.", "", host) or (r.get("source") or "")


def is_official(r: dict) -> bool:
    from urllib.parse import urlsplit
    if r.get("source") in ("pib", "sansad"):
        return True
    host = urlsplit(r.get("source_url") or "").netloc.lower()
    return bool(_OFFICIAL_HOST.search(host) or _OFFICIAL_PUB.search(r.get("publisher") or ""))


def _cells(quote: str) -> list[str]:
    return [c for c in (quote or "").split("|") if c.strip()]


def is_table_row(quote: str | None) -> bool:
    return (quote or "").count("|") >= 3


def word_types(text: str, date_kind: str | None = None) -> set[str]:
    """(c) event types the words of `text` state ("not yet opened", "will be completed" for an actual event: none)."""
    from .enrich_extract import NEGATED, PLANNED
    out = set()
    for pat, types in EVENT_WORDS:
        for m in pat.finditer(text or ""):
            if NEGATED.search(text[max(0, m.start() - 40):m.start()]):
                continue
            if date_kind == "actual" and PLANNED.search(text[max(0, m.start() - 60):m.end() + 20]):
                continue
            ts = set(types)
            if "opened_trial" in ts and not _TRIAL.search(text):
                ts.discard("opened_trial")
            out |= ts
    return out


def promotable(r: dict) -> bool:
    """(a)-(d) of the promotion rule for one stored event (see `promote`)."""
    if not r.get("quote_verified") or r.get("extractor") == "curated":
        return False  # (a)
    q = r.get("quote") or ""
    etype = r["event_type"]
    stated = r.get("date_basis") == "stated" and bool(r.get("date_verified"))
    doc_ok = r.get("source") == "news" and etype in ("award", "bid_l1", "termination") and \
        r.get("date_basis") == "document_date" and bool(r.get("event_date"))
    if not r.get("event_date") or not (stated or doc_ok):
        return False  # (b)
    if is_table_row(q):
        # (d) a table row only when one cell holds both the event word and the date (no header to read columns by)
        from .dates import find_dates
        return any(etype in word_types(c, r.get("date_kind")) and
                   (doc_ok or any(d_[:len(r["event_date"])] == r["event_date"] or d_ == r["event_date"][:7]
                                  for d_, _, _ in find_dates(c)))
                   for c in _cells(q))
    if etype not in word_types(q, r.get("date_kind")):
        return False  # (c) no word in the quote states this event, or the words state another one
    if etype == "award" and "bid_l1" in word_types(q) and not re.search(r"\bLoA\b|letter\s+of\s+(?:acceptance|award)",
                                                                       q, re.I):
        return False  # "awarded" in an L1 sentence
    return True


def _amounts(q: str) -> list[float]:
    from .money import parse_amounts
    return [a["amount_inr"] for a in parse_amounts(q or "", min_rupees=1e8)]


def _days(a: str, b: str) -> int | None:
    da, db_ = C.to_date(a), C.to_date(b)
    if da is None or db_ is None:
        return None
    return abs((da - db_).days)


def promote(rows: list[dict]) -> Counter:
    """Checked AI (LLM) findings, and corroborated news, that may feed the story (contract 2.9 `promoted`). An
    event gets confidence 0.85 (extractor unchanged) and `_promoted` official | corroborated when ALL hold:
      (a) quote_verified;
      (b) its date is stated in the quote (news award / bid_l1 / termination: the document's own date will do; the
          app shows it as "reported <date>");
      (c) the quote has a word that states this event (awarded / LoA / letter of acceptance / letter of award,
          terminated / foreclosed, opened / thrown open, inaugurated / dedicated to the nation, commenced /
          appointed date, completed / CC issued / PCOD, foundation stone, declared L1 / lowest bidder), and no
          word that makes it another event;
      (d) it is not a headerless table row ("| 1077 | 36 | 31.03.2022 | 92 | 31.01.2026"): in a row, one cell must
          hold both the event word and the date;
      (e) the LLM read an official source (PIB, a Lok Sabha / Rajya Sabha answer, an NHAI / MoRTH / gov.in page),
          or (any quote-verified event) a second, independent outlet reports the same event: same project, same
          type, dates within 7 days, amounts within 1% when both give one. Several URLs of one outlet count once;
          curated corrections never corroborate.
    An event attached to a package by place names (or by a km range elsewhere in its document) keeps its cap
    (data.attach.cap < 0.8) and is not promoted. `rows` are the raw enrich_events rows of every entity; they are
    annotated in place (`_promoted`, `_corroborators`, `confidence`)."""
    stats = Counter()
    by_key: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        if r.get("quote_verified") and r.get("extractor") in ("rule", "llm", "tender") and r.get("event_date"):
            by_key[(r["entity_id"], r["event_type"])].append(r)
    for r in rows:
        if r.get("extractor") not in ("rule", "llm") or not promotable(r):
            continue
        cap = (_data(r).get("attach") or {}).get("cap")
        if cap is not None and cap < PROMOTED_CONFIDENCE:
            stats["held_by_attach_cap"] += 1
            continue
        kind = None
        if r["extractor"] == "llm" and is_official(r):
            kind = "official"
        mine = outlet(r)
        am = _amounts(r.get("quote") or "")
        cor = []
        for o in by_key.get((r["entity_id"], r["event_type"]), []):
            if o is r or outlet(o) == mine:
                continue
            dd = _days(r["event_date"], o["event_date"])
            if dd is None or dd > DATE_TOLERANCE_DAYS:
                continue
            if r["event_type"] not in word_types(o.get("quote") or "") and o.get("extractor") != "tender":
                continue  # the other outlet's words must state the same event
            ao = _amounts(o.get("quote") or "")
            if am and ao and not any(abs(a - b) <= 0.01 * max(a, b) for a in am for b in ao):
                continue
            cor.append(o)
        if kind is None and cor:
            kind = "corroborated"
        if kind is None:
            continue
        r["_promoted"] = kind
        r["_corroborators"] = cor
        r["confidence"] = max(r.get("confidence") or 0, PROMOTED_CONFIDENCE)
        stats[f"{kind}_{r['source']}"] += 1
    return stats


REPORT_LAG_DAYS = 14


def _event_title(r: dict) -> str:
    """The row's title from today's strings (stored titles carry the wording of the day they were extracted; every
    stored title is enrich_extract.event_title of the row's type, date kind and section)."""
    from .enrich_extract import event_title
    if not r.get("event_type") or not r.get("date_kind"):
        return r["title"]
    return event_title(r["event_type"], r["date_kind"], r.get("section"))


def group_events(rows: list[dict]) -> list[dict]:
    """Raw enrich_events rows of one entity -> one event per (type, date, kind, scope, section) with every source.
    A `reported` group (dated by its documents) of the same type, scope and section as an `actual` one, dated on it or
    up to 14 days after it, is a later report of that event and joins it: "Ashoka Buildcon received a Letter of
    Acceptance ..." in a 17-Nov story is the 9-Nov award, not a second one."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        groups[(r["event_type"], r["event_date"], r["date_kind"], r.get("scope") or "whole", r.get("section"))].append(r)
    for k in sorted([k for k in groups if k[2] == "reported" and k[1] and k[0] != "status_under_construction"],
                    key=lambda k: k[1]):
        doc_dated = all(r.get("date_basis") == "document_date" for r in groups[k])
        acts = [a for a in groups if a[0] == k[0] and a[2] == "actual" and a[3] == k[3] and a[4] == k[4] and a[1]
                and (a[1] == k[1] or (doc_dated and a[1] <= k[1] and (_days(k[1], a[1]) or 0) <= REPORT_LAG_DAYS))]
        if acts:
            a = max(acts, key=lambda a: a[1])  # the latest actual event before the report
            groups[a].extend(groups.pop(k))
    out = []
    for (etype, d, kind, scope, section), rs in groups.items():
        # curated, PIB, Parliament, tender first; another source at story confidence (an NHAI award list, a stock-
        # exchange filing) before news
        rs.sort(key=lambda r: (SOURCE_RANK.get(r["source"], 1.5 if (r["confidence"] or 0) >= 0.8 else 9),
                               -(r["confidence"] or 0)))
        best = rs[0]
        srcs = []
        extra = {}
        for r in rs:
            data = db.loads(r.get("data"), {}) if isinstance(r.get("data"), str) else (r.get("data") or {})
            if r["extractor"] == "curated" and not extra:
                extra = {"claim": data.get("claim"),
                         **({"contractor": names.public(data["contractor"])[0]} if names.public(data.get("contractor"))[0] else {}),
                         **({"contractor_withheld": True} if names.public(data.get("contractor"))[1] else {}),
                         **({"period_months": data["period_months"]} if data.get("period_months") else {}),
                         # how far a curated land / clearance statement goes (road_milestones.event_evidence)
                         **({"milestone": data["milestone"]} if isinstance(data.get("milestone"), dict) else {})}
            if r["extractor"] == "curated":
                for s in data.get("sources") or []:
                    srcs.append({"source": "curated", "label": s.get("publisher") or source_label("curated"),
                                 "url": s.get("url"), "quote": s.get("quote"), "note": s.get("note"),
                                 "extractor": "curated", "quote_verified": None})
                continue
            srcs.append({"source": r["source"], "label": r.get("publisher") or source_label(r["source"]),
                         "url": r.get("source_url"), "title": data.get("doc_title"), "doc_date": data.get("doc_date"),
                         "quote": r.get("quote"), "quote_verified": r.get("quote_verified"),
                         "extractor": r["extractor"]})
        promoted = [r for r in rs if r.get("_promoted")]
        for r in promoted:  # every outlet that corroborates a promoted event is one of its sources
            for o in r.get("_corroborators") or []:
                od = _data(o)
                srcs.append({"source": o["source"], "label": o.get("publisher") or source_label(o["source"]),
                             "url": o.get("source_url"), "title": od.get("doc_title"), "doc_date": od.get("doc_date"),
                             "quote": o.get("quote"), "quote_verified": o.get("quote_verified"),
                             "extractor": o["extractor"], "corroborates": True})
        seen, uniq = set(), []
        for s in srcs:
            if s["url"] in seen:
                continue
            seen.add(s["url"])
            uniq.append(s)
        if promoted:  # the promoted row's own source first, then its corroborators
            lead = min(promoted, key=lambda r: (r["_promoted"] != "official", SOURCE_RANK.get(r["source"], 9)))
            uniq.sort(key=lambda s: (s["url"] != lead.get("source_url") and s["source"] != "curated",
                                     s["source"] != "curated"))
        att = [(_data(r).get("attach") or {}) for r in rs]
        attached = att[0] if att and all(att) else None
        out.append({
            "id": _id(best["entity_id"], etype, d, kind, scope, section),
            "stage": best["stage"], "event_type": f"enrich_{etype}", "type": etype, "date": d, "date_kind": kind,
            "date_basis": best.get("date_basis"), "title": _event_title(best), "source": best["source"],
            "source_url": best.get("source_url"), "scope": scope, "section": section,
            "curated": any(r["extractor"] == "curated" for r in rs),
            "confidence": round(max(r["confidence"] or 0 for r in rs), 2),
            "extractor": best["extractor"], "quote": best.get("quote"), "quote_verified": best.get("quote_verified"),
            "sources": uniq[:8], "extra": extra,
            **({"promoted": "official" if any(r["_promoted"] == "official" for r in promoted) else "corroborated"}
               if promoted else {}),
            **({"attached_from": {"corridor": attached.get("from"), "how": attached.get("how"),
                                  "level": attached.get("level")}} if attached else {}),
        })
    # keep: every milestone; of `reported` statuses only the latest few per type
    out.sort(key=lambda e: (e["date"] or "", e["id"]))
    rep = defaultdict(list)
    keep = []
    for e in out:
        if e["date_kind"] == "reported":
            rep[e["type"]].append(e)
        else:
            keep.append(e)
    for t, es_ in rep.items():
        keep.extend(es_[-3:])
    keep.sort(key=lambda e: ((e["date"] or "9999"), e["id"]))
    if len(keep) > MAX_EVENTS:
        pri = sorted(keep, key=lambda e: (e["type"] not in OPENING + ("termination", "award", "sanction"),
                                          -(e["confidence"] or 0)))
        keep = sorted(pri[:MAX_EVENTS], key=lambda e: ((e["date"] or "9999"), e["id"]))
    return keep


def first_opening(events: list[dict]) -> dict | None:
    """The earliest sourced opening (trial, opening to traffic or inauguration) of the whole project."""
    op = [e for e in events if e["type"] in OPENING and e["date_kind"] == "actual" and e["scope"] == "whole" and e["date"]]
    return min(op, key=lambda e: e["date"]) if op else None


# ---------------------------------------------------------------------------
# costs
# ---------------------------------------------------------------------------

def cost_rows(entity_rows: list[dict]) -> list[dict]:
    out = []
    for c in entity_rows:
        data = db.loads(c.get("data"), {}) if isinstance(c.get("data"), str) else (c.get("data") or {})
        out.append({"id": c["id"], "cost_kind": c["cost_kind"], "basis": c["basis"], "amount_inr": c["amount_inr"],
                    "amount_cr": round(c["amount_inr"] / 1e7, 2) if c["amount_inr"] else None,
                    "as_of_date": c.get("as_of_date"), "source": c["source"], "source_label":
                    data.get("publisher") or source_label(c["source"]), "source_url": c.get("source_url"),
                    "evidence": c.get("evidence"), "scope_note": c.get("scope_note"), "extractor": c["extractor"],
                    "curated": c["extractor"] == "curated", "confidence": c.get("confidence"),
                    "note": data.get("note")})
    out.sort(key=lambda c: (c["as_of_date"] or "", c["id"]))
    return out


def registry_cost(amount_inr: int | None, *, snapshot: str | None, label: str, count: int | None = None,
                  of: int | None = None) -> dict | None:
    if not amount_inr:
        return None
    return {"id": _id("registry-cost", label, amount_inr), "cost_kind": "sanctioned", "basis": "total_project_cost",
            "amount_inr": int(amount_inr), "amount_cr": round(amount_inr / 1e7, 2), "as_of_date": None,
            "observed_on": snapshot, "source": "nhai_dl", "source_label": plain.t("source.nhai_dl"),
            "source_url": registry.DASHBOARD_URL, "evidence": label, "scope_note": None, "extractor": "registry",
            "curated": False, "confidence": 0.8, "packages": count, "packages_of": of,
            "note": plain.t("cost.registry.undated")}


def summarise_costs(reg: dict | None, figs: list[dict]) -> dict:
    """Like-for-like only: a figure is compared with the registry figure when both state the same basis and the
    figure covers this project alone. A corridor's registry figure is a sum of package costs; a reported figure for
    the whole road may cover more (land, interchanges, connectors), so the two are never called comparable."""
    comps = []
    summed = bool(reg and reg.get("packages"))
    for f in figs:
        if reg is None or f["scope_note"]:
            continue
        same = f["basis"] == reg["basis"] and f["basis"] != "unknown" and not summed
        c = {"a": f["id"], "b": reg["id"], "comparable": same, "a_amount_cr": f["amount_cr"],
             "b_amount_cr": reg["amount_cr"], "delta_cr": round(f["amount_cr"] - reg["amount_cr"], 2),
             "pct": round((f["amount_inr"] - reg["amount_inr"]) / reg["amount_inr"] * 100, 1) if reg["amount_inr"] else None}
        c["note"] = None if same else (plain.t("cmp.scope_differs") if summed and f["basis"] == reg["basis"]
                                         else plain.t("cmp.bases_differ", a=f["basis"], b=reg["basis"]))
        comps.append(c)
    note = None
    if figs and not any(c["comparable"] for c in comps):
        note = plain.t("cmp.scope_differs") if summed and any(f["basis"] == reg["basis"] for f in figs) \
            else plain.t("story.cost.not_comparable")
    return {"figures": len(figs) + (1 if reg else 0), "registry": reg, "reported": figs, "comparisons": comps,
            "note": note}


# ---------------------------------------------------------------------------
# reconciliation
# ---------------------------------------------------------------------------

def reconcile_project(r: dict, card: dict, events: list[dict], snapshot: str | None, today: date) -> list[dict]:
    st = card["status"]["key"]
    label = card["status"]["label"]
    out = []
    milestones = [e for e in events if e["date_kind"] == "actual" and e["scope"] == "whole" and e["date"]]
    latest = {}
    for e in milestones:
        if e["type"] not in latest or e["date"] > latest[e["type"]]["date"]:
            latest[e["type"]] = e

    agency = plain.t(f"agency.{(r.get('agency') or 'NHAI').lower()}") if r.get("agency") else plain.t("agency.nhai")

    def add(kind, severity, key, e, **params):
        out.append({"kind": kind, "severity": severity,
                    "text": plain.item(key, date=_fd(e["date"]), sources=_sources_text(e["sources"]),
                                       status=label, snapshot=_fd(snapshot), agency=agency, **params),
                    "event": e["id"], "event_date": e["date"], "sources": e["sources"][:4],
                    "registry": {"status": st, "label": label, "raw": card["status"]["raw"], "as_of": snapshot},
                    "note": plain.t("recon.note")})
    if st == "not_published":  # MoRTH / NHIDCL publish no status: a sourced milestone is new information
        ms_ = [e for e in latest.values() if e["type"] in ("inauguration", "opened", "opened_trial", "completion",
                                                            "termination", "award")]
        if ms_:
            e = max(ms_, key=lambda e: e["date"])
            add(f"{e['type']}_unpublished_status", "info", "recon.unpublished", e,
                event=plain.t(f"enrich.ev.{e['type']}"))
        return out
    if st in NOT_DONE:
        for t in ("inauguration", "opened", "opened_trial", "completion"):
            if t in latest:
                add(f"{t}_vs_registry", "conflict", f"recon.{t}", latest[t])
                break
    if st == "approved_not_awarded":
        for t in ("award", "foundation_stone"):
            if t in latest:
                add(f"{t}_vs_registry", "conflict", f"recon.{t}", latest[t])
                break
    if "termination" in latest and st != "terminated":
        later = [e for e in milestones if e["type"] in ("award", "retender", "bid_l1", "opened", "inauguration",
                                                        "completion")
                 and e["date"] > latest["termination"]["date"]]
        if not later:
            add("termination_vs_registry", "conflict", "recon.termination", latest["termination"])
    if st == "terminated" and "retender" in latest:
        add("terminated_retender", "info", "recon.registry_terminated_retender", latest["retender"])
    if st == "terminated" and "bid_l1" in latest and \
            ("termination" not in latest or latest["bid_l1"]["date"] >= latest["termination"]["date"]):
        # a lowest bidder in the re-tender: information (an L1 is not an award, so never an award / opening conflict)
        add("terminated_bid_l1", "info", "recon.registry_terminated_bid_l1", latest["bid_l1"])
    op = first_opening(events)
    sched = r.get("scheduled_completion_date")
    if st in DONE and op and sched and op["date"] > sched:
        add("done_opened_later", "info", "recon.registry_done_opened_later", op, scheduled=_fd(sched))
    return out


def _rollup_mid(roll: dict) -> str:
    """The roll-up text as it reads mid-sentence (lower case): the same text when it already is (a part chain that
    starts with a number), the keyed mid-sentence form of "All {n} packages done" / "Its only package is done"
    (corridor.rollup.all_complete_mid, 2.19), else the lowered English."""
    text = roll["text"]
    if text.lower() == text:
        return text
    if roll.get("all_complete"):
        n = roll["works_packages"]
        mid = plain.plural("corridor.rollup.all_complete_mid", n, n=n)
        if mid == text.lower():
            return mid
    return text.lower()


def reconcile_corridor(c, roll: dict, events: list[dict], snapshot: str | None) -> list[dict]:
    out = []
    whole = [e for e in events if e["date_kind"] == "actual" and e["scope"] == "whole" and e["date"]]
    op = first_opening(events)
    rollup_text = _rollup_mid(roll)
    # an "inauguration" before any package was due is the start of works (news often says so), not an opening
    plausible = [e for e in whole if e["type"] in OPENING and (not roll["scheduled_first"] or e["date"] >= roll["scheduled_first"][:7])]
    inaug = max(plausible, key=lambda e: e["date"], default=None)
    not_done = sum(v for k, v in roll["by_status"].items() if k in NOT_DONE)
    if inaug and not_done:
        out.append({"kind": "corridor_opened_vs_packages", "severity": "conflict",
                    "text": plain.item("recon.corridor", event=plain.t(f"enrich.ev.{inaug['type']}"),
                                       date=_fd(inaug["date"]), sources=_sources_text(inaug["sources"]),
                                       rollup=rollup_text, snapshot=_fd(snapshot)),
                    "event": inaug["id"], "event_date": inaug["date"], "sources": inaug["sources"][:4],
                    "registry": {"rollup": roll["by_status"], "as_of": snapshot}, "note": plain.t("recon.note")})
    if op and roll["works_packages"] and not not_done and roll["scheduled_last"] and op["date"] > roll["scheduled_last"]:
        out.append({"kind": "corridor_done_opened_later", "severity": "info",
                    "text": plain.item("recon.corridor_done_opened_later", rollup=rollup_text,
                                       first=_fd(roll["scheduled_first"]), last=_fd(roll["scheduled_last"]),
                                       date=_fd(op["date"]), sources=_sources_text(op["sources"])),
                    "event": op["id"], "event_date": op["date"], "sources": op["sources"][:4],
                    "registry": {"rollup": roll["by_status"], "as_of": snapshot}, "note": plain.t("recon.note")})
    _ = c
    return out


# ---------------------------------------------------------------------------
# story (What -> Where -> Status -> When ready -> Late? -> Cost -> What happened -> What's next)
# ---------------------------------------------------------------------------

STORY_KEYS = ("what", "where", "status", "when_ready", "late", "cost", "happened", "next")
REG_SRC = {"label": None, "url": registry.DASHBOARD_URL, "source": "nhai_dl"}


def _reg_src(snapshot):
    return {**REG_SRC, "label": plain.t("source.nhai_dl"), "as_of": snapshot}


def _ev_srcs(e: dict) -> list[dict]:
    return [{"source": s["source"], "label": s["label"], "url": s["url"]} for s in e["sources"][:4]]


def _story(items: dict[str, list[dict]]) -> list[dict]:
    out = []
    for k in STORY_KEYS:
        lines = items.get(k) or []
        if not lines:
            lines = [{**plain.item("story.none"), "sources": [], "gap": True}]
        out.append({"key": k, "label": plain.t(f"story.label.{k}"), "lines": lines,
                    "gap": all(l.get("gap") for l in lines)})
    return out


def _line(key: str, srcs: list[dict] | None = None, **params) -> dict:
    return {**plain.item(key, **params), "sources": srcs or []}


def _cost_line(f: dict) -> dict:
    kind = f"story.cost.kind.{f['cost_kind']}"
    basis = f"story.cost.basis.{f['basis']}"
    return _line("story.cost.reported", [{"source": f["source"], "label": f["source_label"], "url": f["source_url"]}],
                 cost=plain.fmt_cr(f["amount_cr"]), kind=plain.t(kind) if kind in plain.strings() else f["cost_kind"],
                 basis=plain.t(basis) if basis in plain.strings() else f["basis"], source=f["source_label"],
                 date=_fd(f["as_of_date"]) or plain.t("value.none"))


def _next_lines(tenders: list[dict], events: list[dict], today: date) -> list[dict]:
    lines = []
    live = [t for t in tenders if t.get("status") == "live"]
    if live:
        lines.append({**plain.plural_item("story.next.tenders", len(live), count=len(live),
                                          title=(live[0].get("title") or "")[:160]),
                      "sources": [{"source": "tender", "label": source_label("tender"), "url": live[0].get("url")}]})
    planned = [e for e in events if e["date_kind"] == "planned" and e["date"] and e["date"] >= today.isoformat()[:7]]
    for e in sorted(planned, key=lambda e: e["date"])[:2]:
        lines.append(_line("story.next.planned", _ev_srcs(e), event=planned_label(e["type"]),
                           date=_fd(e["date"]), sources=_sources_text(e["sources"])))
    return lines


def project_story(r: dict, card: dict, events: list[dict], costs_: dict, tenders: list[dict], recon: list[dict],
                  snapshot: str | None, today: date, corridor_name: str | None) -> tuple[list[dict], dict]:
    rs = _reg_src(snapshot)
    what_src = rs  # name / length / place come from the NHAI Data Lake record
    ss = r.get("status_source")
    if ss:  # status, dates, progress and cost from NHIDCL's monthly report (sources/nhidcl_status.apply_overlay) or,
        # for a MoRTH work only MoSPI's Flash Report lists, that report (registry.load_rows)
        src_key = ss.get("source") or "nhidcl_status"
        rs = {"source": src_key, "label": plain.t(f"source.{src_key}"), "url": ss["url"], "as_of": ss["as_on"]}
        snapshot = ss["as_on"]
        if r.get("layer") in registry.REGISTER_LAYERS:
            what_src = rs  # a record only the register lists: its name / length / place are the register's too
    st = card["status"]
    plain_ = card  # plain.card(): status, data_quality, what, where, who, cost, when
    items: dict[str, list[dict]] = defaultdict(list)
    items["what"].append({**plain_["what"], "sources": [what_src]})
    if corridor_name:
        items["what"].append(_line("corridor.package_of", [what_src], name=corridor_name))
    if plain_["where"]["key"] != "where.unknown":
        items["where"].append({k: plain_["where"][k] for k in ("key", "params", "text")} | {"sources": [what_src]})
    items["status"].append(_line(("story.status.mospi_flash" if ss.get("source") == "mospi_flash" else "story.status.nhidcl")
                                 if ss else "story.status.registry", [rs], status=st["label"],
                                 date=_fd(snapshot)))
    ms = [e for e in events if e["date_kind"] == "actual" and e["type"] in MILESTONES and e["date"]]
    if ms:
        last = max(ms, key=lambda e: e["date"])
        items["status"].append(_line("story.status.event", _ev_srcs(last), event=last["title"], date=_fd(last["date"]),
                                     sources=_sources_text(last["sources"])))
    op = first_opening(events)
    sched = r.get("scheduled_completion_date")
    if op:
        items["when_ready"].append(_line("story.when.open_since", _ev_srcs(op), date=_fd(op["date"]),
                                         sources=_sources_text(op["sources"])))
    else:
        planned = [e for e in events if e["date_kind"] == "planned" and e["type"] in OPENING + ("completion",)
                   and e["date"]]
        if planned:
            p = max(planned, key=lambda e: e["date"])
            items["when_ready"].append(_line("story.when.planned", _ev_srcs(p), event=planned_label(p["type"]),
                                             date=_fd(p["date"]), sources=_sources_text(p["sources"])))
        if sched:
            items["when_ready"].append(_line("story.when.scheduled", [rs], date=_fd(sched)))
    # late?
    if op and sched:
        delta = (C.to_date(op["date"]) - C.to_date(sched)).days
        if delta > 30:
            items["late"].append(_line("story.late.opened_after", _ev_srcs(op) + [rs], opened=op["title"],
                                       date=_fd(op["date"]), human=plain.human_days(delta), scheduled=_fd(sched)))
        else:
            items["late"].append(_line("story.late.opened_on_time", _ev_srcs(op) + [rs], scheduled=_fd(sched)))
    elif st["key"] == "under_construction" and st["late_text"]:
        items["late"].append({"key": "late", "params": {}, "text": st["late_text"], "sources": [rs]})
    elif st["key"] in ("approved_not_awarded", "awarded_not_started"):
        items["late"].append(_line("story.late.not_started", [rs]))
    elif st["key"] in DONE:
        items["late"].append(_line("story.late.done_no_opening", [rs]))
    # cost
    if costs_.get("registry"):
        items["cost"].append({**plain_["cost"], "sources": [rs]} if plain_["cost"]["key"] != "cost.none" else
                             _line("story.none"))
    for f in costs_["reported"][:3]:
        items["cost"].append(_cost_line(f))
    if costs_["reported"] and costs_.get("note"):
        items["cost"].append(_line("story.cost.not_comparable"))
    items["cost"] = [l for l in items["cost"] if l["key"] != "story.none"]
    # what happened
    hap = [e for e in events if e["type"] in MILESTONES and e["date_kind"] in ("actual", "reported") and e["date"]]
    for e in sorted(hap, key=lambda e: e["date"], reverse=True)[:6]:
        items["happened"].append(_line("story.status.event", _ev_srcs(e), event=e["title"], date=_fd(e["date"]),
                                       sources=_sources_text(e["sources"])))
    for x in recon:
        items["happened"].append({**x["text"], "sources": x["sources"], "reconciliation": x["kind"]})
    # what's next
    items["next"] = _next_lines(tenders, events, today)
    if st["key"] == "approved_not_awarded":
        items["next"].append(_line("story.next.award", [rs]))
    elif st["key"] == "under_construction" and sched and not op:
        items["next"].append(_line("story.next.construction", [rs], date=_fd(sched)))
    story = _story(items)
    sources = {s["key"]: _dedupe_sources([src for l in s["lines"] for src in l.get("sources") or []]) for s in story}
    return story, sources


def _dedupe_sources(srcs: list[dict]) -> list[dict]:
    seen, out = set(), []
    for s in srcs:
        k = (s.get("url"), s.get("label"))
        if k in seen:
            continue
        seen.add(k)
        out.append({k2: s.get(k2) for k2 in ("source", "label", "url") if s.get(k2) is not None})
    return out


def official_length(cid: str, official: list[dict]) -> dict | None:
    """{km, status, listed_as, source, url} from MoRTH's access-controlled list for this corridor (None when not listed):
    '31 | Varanasi - Ranchi - Kolkata | 639 km | Partially under implementation'."""
    import re
    e = next((x for x in official if x.get("corridor") == cid), None)
    if e and (e.get("patterns") or e.get("part_of_listed")):
        # the listed length is of a part of this corridor (name patterns), or this corridor is a part of the listed road
        # (06-Dec-2026 re-check: Doraha - Ludhiana - Rupnagar showed all 229 km of Bathinda - Ludhiana - Rupnagar)
        return None
    m = re.search(r"\|\s*([\d,]+(?:\.\d+)?)\s*km\b([^|]*)(?:\|\s*([^|]+))?", (e or {}).get("listed_as") or "")
    if not e or not m:
        return None
    status = (m.group(3) or "").strip() or None
    return {"km": float(m.group(1).replace(",", "")), "status": status, "note": m.group(2).strip(" ()") or None,
            "listed_as": e.get("listed_as"), "source": e.get("source"), "url": e.get("source_url")}


def corridor_story(c, roll: dict, events: list[dict], costs_: dict, tenders: list[dict], recon: list[dict],
                   snapshot: str | None, today: date, parent_name: str | None) -> tuple[list[dict], dict]:
    rs = _reg_src(snapshot)
    items: dict[str, list[dict]] = defaultdict(list)
    kind_label = plain.t(f"corridor.kind.{c.kind}") if f"corridor.kind.{c.kind}" in plain.strings() else c.kind
    if roll["length_km"]:
        items["what"].append(_line("corridor.what", [rs], kind=kind_label, n=roll["packages"],
                                   km=plain.fmt_km(roll["length_km"])))
    else:
        items["what"].append(_line("corridor.what.no_km", [rs], kind=kind_label, n=roll["packages"]))
    if parent_name:
        items["what"].append(_line("corridor.parent", [], name=parent_name))
    if c.states:
        items["where"].append(_line("corridor.where", [rs], states=plain.join_list(c.states)))
    items["status"].append({"key": "corridor.rollup", "params": {}, "text": roll["text"], "parts": roll["parts"],
                            "sources": [rs]})
    ms = [e for e in events if e["date_kind"] == "actual" and e["type"] in MILESTONES and e["date"]]
    if ms:
        last = max(ms, key=lambda e: e["date"])
        items["status"].append(_line("story.status.event", _ev_srcs(last), event=last["title"], date=_fd(last["date"]),
                                     sources=_sources_text(last["sources"])))
    op = first_opening(events)
    if op:
        items["when_ready"].append(_line("story.when.open_since", _ev_srcs(op), date=_fd(op["date"]),
                                         sources=_sources_text(op["sources"])))
    if roll["scheduled_first"]:
        if roll["scheduled_first"] == roll["scheduled_last"]:
            items["when_ready"].append(_line("corridor.when.one", [rs], date=_fd(roll["scheduled_first"])))
        else:
            items["when_ready"].append(_line("corridor.when.range", [rs], first=_fd(roll["scheduled_first"]),
                                             last=_fd(roll["scheduled_last"])))
    if op and roll["scheduled_last"] and op["date"] > roll["scheduled_last"]:
        delta = (C.to_date(op["date"]) - C.to_date(roll["scheduled_last"])).days
        items["late"].append(_line("story.late.opened_after_range", _ev_srcs(op) + [rs], opened=op["title"],
                                   date=_fd(op["date"]), human=plain.human_days(delta),
                                   first=_fd(roll["scheduled_first"]), last=_fd(roll["scheduled_last"])))
    uc = roll["by_status"].get("under_construction", 0)
    if uc:
        items["late"].append(_line("story.late.corridor" if roll["late"] else "story.late.corridor_none", [rs],
                                   late=roll["late"], n=uc))
    if roll["cost_cr"]:
        items["cost"].append(_line("corridor.cost.sum", [rs], cost=plain.fmt_cr(roll["cost_cr"]),
                                   k=roll["cost_packages"], n=roll["works_packages"]))
        if roll["cost_packages_missing"]:
            items["cost"].append({**plain.plural_item("corridor.cost.missing", roll["cost_packages_missing"],
                                                      count=roll["cost_packages_missing"]), "sources": []})
    for f in costs_["reported"][:4]:
        items["cost"].append(_cost_line(f))
    if costs_["reported"] and costs_.get("note"):
        items["cost"].append(_line("cmp.scope_differs" if costs_["note"] == plain.t("cmp.scope_differs")
                                   else "story.cost.not_comparable"))
    hap = [e for e in events if e["type"] in MILESTONES and e["date_kind"] in ("actual", "reported") and e["date"]]
    for e in sorted(hap, key=lambda e: e["date"], reverse=True)[:8]:
        items["happened"].append(_line("story.status.event", _ev_srcs(e), event=e["title"], date=_fd(e["date"]),
                                       sources=_sources_text(e["sources"])))
    for x in recon:
        items["happened"].append({**x["text"], "sources": x["sources"], "reconciliation": x["kind"]})
    items["next"] = _next_lines(tenders, events, today)
    left = sum(v for k, v in roll["by_status"].items() if k in NOT_DONE)
    if left:
        items["next"].append({**plain.plural_item("story.next.packages_left", left, count=left), "sources": [rs]})
    story = _story(items)
    sources = {s["key"]: _dedupe_sources([src for l in s["lines"] for src in l.get("sources") or []]) for s in story}
    return story, sources


# ---------------------------------------------------------------------------
# tenders
# ---------------------------------------------------------------------------

def tender_index(conn, today: date) -> tuple[dict[str, list[dict]], dict[str, dict]]:
    """(project / corridor id -> accepted tender links, tender id -> citizen tender row)."""
    from . import tender_export
    links = defaultdict(list)
    for l in conn.execute(select(db.tender_project_links).where(db.tender_project_links.c.status == "accepted")):
        links[l.project_id].append({"tender_id": l.tender_id, "linker": l.linker, "score": l.score,
                                    "reasons": db.loads(l.reasons, [])})
    need = {l["tender_id"] for ls in links.values() for l in ls}
    try:  # every linked tender, past ones too (a project's tender history, contract 2.11)
        rows, _ = tender_export.build_rows(conn, today, keep=need)
    except Exception:  # noqa: BLE001 - portals config missing etc.: basic rows below
        rows = []
    by_tid = {}
    for r in rows:
        tid = r["id"]
        by_tid[tid] = tender_export._public(r)  # ROW_KEYS, and `aggregator` on a row read from FreeTender (2.45)
    basic = {}
    if need:
        for t in conn.execute(select(db.tenders.c.tender_id, db.tenders.c.title, db.tenders.c.published_at,
                                     db.tenders.c.closing_at, db.tenders.c.status, db.tenders.c.org,
                                     db.tenders.c.source).where(db.tenders.c.tender_id.in_(list(need)))):
            basic[t.tender_id] = t
    out_rows = {}
    for tid in need:
        slug = tender_export.tender_slug(tid)
        if slug in by_tid:
            out_rows[tid] = by_tid[slug]
        elif tid in basic:
            t = basic[tid]
            out_rows[tid] = {"id": slug, "tender_id": tid.split(":", 1)[-1], "title": t.title, "org": t.org,
                             "published": (t.published_at or "")[:10] or None,
                             "closing_current": t.closing_at,
                             "status": row_status(t.status, t.closing_at, t.published_at, today),
                             "portal": (tid.split(":", 1)[0] if ":" in tid else "cppp"), "url": None}
    return dict(links), out_rows


def tenders_for(eid: str, links: dict, rows: dict, via: dict[str, str] | None = None) -> list[dict]:
    out, seen = [], set()
    ids = [(eid, None)] + [(pid, pid) for pid in (via or {})]
    for pid, v in ids:
        for l in links.get(pid, []):
            row = rows.get(l["tender_id"])
            if row is None or row["id"] in seen:
                continue
            seen.add(row["id"])
            out.append({**row, "link": {"linker": l["linker"], "score": l["score"], "reasons": l["reasons"][:5],
                                        "via": v}})
    out.sort(key=lambda t: (t.get("published") or "", t["id"]))  # oldest first (contract 2.11)
    return out


# ---------------------------------------------------------------------------
# build
# ---------------------------------------------------------------------------

def augment(result: dict, db_path, today: date, contract_version: str) -> dict:
    """Add corridor cards, enriched card fields and the corridor / approx-route files to citizen_export's result."""
    eng = export.snapshot_engine(db_path)
    es.enrich_metadata.create_all(eng)
    files = result["files"]
    stats = Counter()
    with eng.connect() as conn:
        rows = [r for r in registry.load_rows(conn, present_only=True) if r["agency"] in ("NHAI", "MoRTH", "NHIDCL")]
        cors = C.load(conn)
        # the lines drawn for records without NHAI's alignment: traced lines (route_traces.py), never a straight one
        from .route_traces import highway_routes
        routes = highway_routes(conn)
        ev_by = defaultdict(list)
        for e in conn.execute(select(es.enrich_events)).mappings():
            ev_by[e["entity_id"]].append(dict(e))
    # items a person found to be about another work (config/rejected_links.toml) leave the project they were linked to
    rj = rejected_links.current()
    if rj:
        n_ev = sum(map(len, ev_by.values()))
        ev_by = defaultdict(list, {k: [e for e in v if not rj.event(k, e)] for k, v in ev_by.items()})
        stats["rejected_events"] = n_ev - sum(map(len, ev_by.values()))
    promo = promote([r for rs_ in ev_by.values() for r in rs_])  # checked AI / corroborated news (contract 2.9)
    with eng.connect() as conn:
        cost_by = defaultdict(list)
        for c in conn.execute(select(es.enrich_costs)).mappings():
            cost_by[c["entity_id"]].append(dict(c))
        links, trows = tender_index(conn, today)
        ms_extra = RM.annexure_evidence(conn)  # Parliament tables: aggregate land figures, DPR / bidding wording
        hist_contracts = tender_history.contracts_by_project(conn)
        hist_curated = tender_history.curated_by_project(conn)
        runs = [dict(r._mapping) for r in conn.execute(select(es.enrich_runs).order_by(es.enrich_runs.c.started_at.desc())
                                                       .limit(20))]
        plan_n = conn.execute(select(es.enrich_news_plan.c.bucket)).fetchall()
    if rj:
        cost_by = defaultdict(list, {k: [c for c in v if not rj.cost(k, c)] for k, v in cost_by.items()})
        ms_extra = {k: [x for x in v if not rj.event(k, {"source": x.get("source"), "source_url": x.get("url"),
                                                           "quote": x.get("quote")})] for k, v in ms_extra.items()}
    by_rid = {r["id"]: r for r in rows}
    by_pid = {r["public_id"]: r for r in rows}
    snapshot = (files.get("index.json") or {}).get("freshness", {}).get("nhai_datalake", {}).get("last_snapshot_date")
    cards_reg = {r["id"]: plain.card(r, today) for r in rows}
    direct = {}
    for c in cors.values():
        for m in c.members:
            if m["direct"]:
                direct[m["registry_id"]] = (c.id, m)

    # expressway packages (contract 2.7, map_category.classify): corridor kind, MoRTH's access-controlled list, or the
    # package's own name (access controlled / an expressway); xw[public id] = (rule, unit counted in "N expressways")
    kind_of = lambda k: cors[k].kind if k in cors else None
    parent_of = lambda k: cors[k].parent_id if k in cors else None
    official = MC.load_official()
    new_alignment = MC.load_new_alignment()
    xw: dict[str, tuple[str, str]] = {}
    for r in rows:
        ch = MC.chain_of(direct.get(r["id"], (None, None))[0], parent_of)
        via, via_cor = MC.classify(r.get("name"), ch, kind_of, official)
        if via:
            xw[r["public_id"]] = (via, MC.expressway_unit(via_cor, ch, r["public_id"]))
    xw_pids = set(xw)
    # corridors that are expressways as a whole: kind "expressway", or on MoRTH's list without name patterns
    whole = {e["corridor"] for e in official if not e["patterns"]}
    xw_cors = {k for k in cors if any(kind_of(a) == MC.EXPRESSWAY_KIND or a in whole for a in MC.chain_of(k, parent_of))}

    def chain(cid):
        out = []
        while cid and cid in cors and cid not in [x["id"] for x in out]:
            out.append({"id": cid, "name": cors[cid].name, "kind": cors[cid].kind})
            cid = cors[cid].parent_id
        return out

    # corridor-level opening / inauguration events also show on the packages (marked inherited)
    cor_events = {cid: group_events(ev_by.get(cid, [])) for cid in cors}
    done_corridors = {cid for cid, c in cors.items()
                      if all(cards_reg[m["registry_id"]]["status"]["key"] in DONE for m in c.members
                             if m["registry_id"] in cards_reg and m["role"] == "works")}
    recon_count = Counter()
    recon_cases = []
    ms_blocks: dict[str, dict] = {}  # registry id -> "where it stands" (road_milestones, contract 2.16)
    # ---- project cards
    for r in rows:
        key = f"projects/{r['public_id']}.json"
        card = files.get(key)
        if card is None:
            continue
        reg_card = cards_reg[r["id"]]
        # a package of an expressway (its corridor's kind, MoRTH's access-controlled list, its own name) is a new road
        # unless its name says an existing road is widened (Delhi - Meerut's NH-24 package): never "Widening ..."
        # from NHAI's "Brown Field" alone (05-Dec-2026: 70 such packages, e.g. Bengaluru - Chennai Pkg IV)
        what = (card.get("plain") or {}).get("what") or {}
        if r["public_id"] in xw_pids and what.get("key") == "what.widen" and r.get("lanes") and r.get("length_km") \
                and not MC.keeps_widening(r, MC.chain_of(direct.get(r["id"], (None, None))[0], parent_of), official,
                                          new_alignment):
            card["plain"]["what"] = plain.item("what.new_expressway", km=plain.fmt_km(r["length_km"]), lanes=r["lanes"])
        evs = group_events(ev_by.get(r["public_id"], []))
        inherited = []
        cid, mem = direct.get(r["id"], (None, None))
        if cid and not cors[cid].children and cid in done_corridors:
            # the package's own (most specific) corridor only, without sections and with every works package done in
            # NHAI's data: otherwise an "opening" of the corridor is usually one stretch of it, never every package
            for e in cor_events.get(cid, []):
                if e["type"] in OPENING + ("sanction", "foundation_stone") and e["scope"] == "whole" and e["date_kind"] == "actual":
                    inherited.append({**e, "id": _id(e["id"], r["public_id"]), "inherited_from": cid,
                                      "inherited_name": cors[cid].name})
        all_evs = sorted(evs + inherited, key=lambda e: (e["date"] or "9999", e["id"]))
        reg_c = registry_cost(r.get("cost_inr"), snapshot=snapshot, label=f"{r['agency']} {r['native_id']}") \
            if r.get("cost_inr") and "cost_unit_unclear" not in (r.get("dq_flags") or []) else None
        figs = cost_rows(cost_by.get(r["public_id"], []))
        cs = summarise_costs(reg_c, figs)
        # every tender and contract of the project's stretch, oldest first (tender_history, contract 2.11)
        tend = tender_history.project_history(tenders_for(r["public_id"], links, trows),
                                              hist_contracts.get(r["public_id"]), hist_curated.get(r["public_id"]), today,
                                              road=registry_nh(r.get("nh")) | nh_numbers(r.get("name")))
        recon = reconcile_project(r, reg_card, all_evs, snapshot, today)
        for x in recon:
            recon_count[x["kind"]] += 1
            if x["severity"] == "conflict":
                recon_cases.append({"id": r["public_id"], "name": r.get("name"), "kind": x["kind"],
                                    "text": x["text"]["text"], "date": x["event_date"]})
        corridor_ref = None
        if cid:
            corridor_ref = {"id": cid, "name": cors[cid].name, "kind": cors[cid].kind, "chain": chain(cid),
                            "package_label": mem["package_label"], "package_no": mem["package_no"],
                            "km_from": mem["km_from"], "km_to": mem["km_to"], "chain_ref": mem["chain"],
                            "role": mem["role"], "packages": len(cors[cid].members)}
        story, sources = project_story(r, reg_card, all_evs, cs, tend, recon, snapshot, today,
                                       cors[cid].name if cid else None)
        ms_blocks[r["id"]] = RM.nh_block(r, reg_card["status"]["key"], all_evs, tend, snapshot=snapshot, today=today,
                                         extra=ms_extra.get(r["public_id"]))
        rt = routes.get(r["id"])
        card["events"] = sorted(card.get("events") or [], key=lambda e: (e["date"] or "9999", e["id"])) + \
            [_card_event(e) for e in all_evs]
        card["events"].sort(key=lambda e: (e["date"] or "9999", e["id"]))
        card.update({
            "corridor": corridor_ref,
            "expressway": r["public_id"] in xw_pids,
            "expressway_via": xw.get(r["public_id"], (None, None))[0],
            "expressway_unit": xw.get(r["public_id"], (None, None))[1],
            "costs": ([reg_c] if reg_c else []) + figs,
            "cost_summary": cs,
            "tenders": tend,
            "milestones": ms_blocks[r["id"]],
            "reconciliation": recon,
            "story": story,
            "sources": sources,
            "route_approx": {"geometry": json.loads(rt["geometry"]), "method": rt["method"], "note": rt["note"],
                             "confidence": rt["confidence"],
                             "label": plain.t("route.traced.label" if rt.get("traced") else "route.approx.label"),
                             "attribution": rt.get("attribution") or (plain.t("source.geonames")
                                                                      if rt["method"] in ("endpoints_geonames", "nh_network")
                                                                      else None),
                             # 2.46: a line traced where the road runs (route_traces.py), drawn solid, not dashed
                             **({"traced": True, "ends": rt.get("ends") or []} if rt.get("traced") else {})}
            if rt and not r.get("geometry") else None,
        })
        stats["cards"] += 1
        stats["cards_with_sourced_events"] += bool(evs)
        stats["cards_with_events_incl_corridor"] += bool(all_evs)
    # ---- min rows
    mn = files.get("projects.min.json")
    if mn:
        for row in mn["rows"]:
            r = by_pid.get(row["id"])
            if r is None:
                continue
            cid = direct.get(r["id"], (None, None))[0]
            card = files.get(f"projects/{row['id']}.json") or {}
            row["corridor"] = cid
            row["corridor_name"] = cors[cid].name if cid else None
            row["expressway"] = row["id"] in xw_pids
            row["expressway_via"], row["expressway_unit"] = xw.get(row["id"], (None, None))
            row["route_approx"] = bool(card.get("route_approx"))
            row["events_sourced"] = sum(1 for e in card.get("events") or [] if e.get("event_type", "").startswith("enrich_"))
            row["recon"] = any(x["severity"] == "conflict" for x in card.get("reconciliation") or [])
            row["ms"] = milestones.summary(ms_blocks.get(r["id"]))
    # ---- corridor cards
    cmin = []
    ms_corridors: list[dict] = []
    for c in cors.values():
        members = [m for m in c.members if m["registry_id"] in by_rid]
        if not members:
            continue
        roll = C.rollup(members, by_rid, cards_reg, today)
        geoms = [json.loads(by_rid[m["registry_id"]]["geometry"]) for m in members if by_rid[m["registry_id"]].get("geometry")]
        approx = [json.loads(routes[m["registry_id"]]["geometry"]) for m in members
                  if m["registry_id"] in routes and not by_rid[m["registry_id"]].get("geometry")]
        g = C.union_geometry(geoms)
        ga = C.union_geometry(approx)
        bb = geo.bbox(g) if g else (geo.bbox(ga) if ga else None)
        mid = geo.line_midpoint(g) if g else None
        evs = cor_events.get(c.id, [])
        via = {m["public_id"]: m["registry_id"] for m in members}
        tend = tenders_for(c.id, links, trows, via)
        reg_sum = registry_cost(roll["cost_inr"], snapshot=snapshot, label=plain.plural("cost.registry.sum", roll["cost_packages"], n=roll["cost_packages"]),
                                count=roll["cost_packages"], of=roll["works_packages"]) if roll["cost_inr"] else None
        figs = cost_rows(cost_by.get(c.id, []))
        cs = summarise_costs(reg_sum, figs)
        recon = reconcile_corridor(c, roll, evs, snapshot)
        # where it stands: the works packages' steps counted ("24 of 28 packages"), plus corridor-level events
        ms_members = [m for m in members if m["role"] == "works" and m["registry_id"] in ms_blocks] or \
            [m for m in members if m["registry_id"] in ms_blocks]
        ms = RM.rollup_block([ms_blocks[m["registry_id"]] for m in ms_members], evs, snapshot=snapshot, today=today,
                             all_done=c.id in done_corridors)
        for x in recon:
            recon_count[x["kind"]] += 1
            if x["severity"] == "conflict":
                recon_cases.append({"id": c.id, "name": c.name, "kind": x["kind"], "text": x["text"]["text"],
                                    "date": x["event_date"]})
        parent = cors.get(c.parent_id)
        story, sources = corridor_story(c, roll, evs, cs, tend, recon, snapshot, today, parent.name if parent else None)
        pk_rows = []
        for m in members:
            r = by_rid[m["registry_id"]]
            st = cards_reg[r["id"]]["status"]
            sub = direct.get(r["id"], (None, None))[0]
            pk_rows.append({"id": r["public_id"], "name": r.get("name"), "package_label": m["package_label"],
                            "package_no": m["package_no"], "km_from": m["km_from"], "km_to": m["km_to"],
                            "chain": m["chain"], "role": m["role"], "direct": m["direct"],
                            "section": sub if sub != c.id else None, "status": st["key"], "status_label": st["label"],
                            "late": st["late"], "late_by_days": st["late_by_days"],
                            "scheduled_completion": r.get("scheduled_completion_date"), "length_km": r.get("length_km"),
                            "cost_cr": r.get("cost_cr"), "states": r.get("states") or [], "route": bool(r.get("geometry")),
                            "route_approx": r["id"] in routes and not r.get("geometry"),
                            "events_sourced": len(ev_by.get(r["public_id"], [])),
                            "ms": milestones.summary(ms_blocks.get(r["id"]))})
        # reading order: sections as the corridor is named, main line before branches, package numbers (corridors.py)
        sec_rank = C.section_rank(c.name, {k: cors[k].name for k in c.children if k in cors})
        pk_rows = C.order_packages(pk_rows, c.name, {k: cors[k].name for k in c.children if k in cors},
                                   {k: v.parent_id for k, v in cors.items()})
        cid = c.id
        card = {
            "contract_version": contract_version, "id": cid, "type": "corridor", "kind": c.kind,
            "expressway": cid in xw_cors,
            "kind_label": plain.t(f"corridor.kind.{c.kind}") if f"corridor.kind.{c.kind}" in plain.strings() else c.kind,
            "name": c.name, "aliases": c.aliases, "programme": c.programme, "upc_code": c.upc_code,
            "nh": c.nh, "states": c.states, "source_rule": {"source": c.source, "rule": c.rule},
            "parent": {"id": parent.id, "name": parent.name} if parent else None,
            "children": [{"id": k, "name": cors[k].name, "packages": len(cors[k].members),
                          "rollup": C.rollup([m for m in cors[k].members if m["registry_id"] in by_rid], by_rid,
                                             cards_reg, today)["text"]}
                         for k in sorted(c.children, key=lambda k: sec_rank.get(k, 99))],
            "packages": pk_rows, "rollup": roll,
            # 2.35: the corridor's length and status as MoRTH lists it (Lok Sabha Q.3258 Annexure-I, config/corridors.toml
            # [[access_controlled]]); `length_km` stays the sum of the packages on record (05-Dec-2026: VRK 491 of 639 km)
            "official_length": official_length(cid, official),
            "length_km": roll["length_km"], "cost": {"cost_cr": roll["cost_cr"], "basis": roll["cost_basis"],
                                                     "packages": roll["cost_packages"],
                                                     "missing": roll["cost_packages_missing"],
                                                     "mixed_bases": roll["cost_bases_mixed"]},
            "scheduled_first": roll["scheduled_first"], "scheduled_last": roll["scheduled_last"],
            "geometry": g, "geometry_approx": ga, "geometry_approx_label": plain.t("route.approx.label") if ga else None,
            "bbox": bb, "centroid": list(mid) if mid else None,
            "events": [_card_event(e) for e in evs], "costs": ([reg_sum] if reg_sum else []) + figs,
            "cost_summary": cs, "tenders": tend, "milestones": ms, "milestones_packages": len(ms_members),
            "reconciliation": recon, "story": story, "sources": sources,
            "source": {"key": registry.SOURCE, "label": plain.t("source.nhai_dl"), "url": registry.DASHBOARD_URL,
                       "snapshot_date": snapshot},
        }
        files[f"projects/{cid}.json"] = card
        op = first_opening(evs)
        cmin.append({"id": cid, "name": c.name, "aliases": c.aliases, "kind": c.kind, "parent": c.parent_id,
                     "expressway": cid in xw_cors,
                     "children": sorted(c.children), "states": c.states, "nh": c.nh, "packages": roll["packages"],
                     "works_packages": roll["works_packages"], "by_status": roll["by_status"], "late": roll["late"],
                     "all_complete": roll["all_complete"], "rollup": roll["text"], "length_km": roll["length_km"],
                     "cost_cr": roll["cost_cr"], "scheduled_first": roll["scheduled_first"],
                     "scheduled_last": roll["scheduled_last"], "opened": op["date"] if op else None,
                     "events_sourced": len(evs), "recon": any(x["severity"] == "conflict" for x in recon),
                     "ms": milestones.summary(ms),
                     "bbox": bb, "lon": mid[0] if mid else None, "lat": mid[1] if mid else None,
                     "search": " ".join(dict.fromkeys(a.lower() for a in [c.name, *c.aliases]))})
        ms_corridors.append(ms)
        stats["corridors"] += 1
        stats["corridors_with_events"] += bool(evs)
    cmin.sort(key=lambda r: (r["parent"] is not None, -r["packages"], r["name"]))
    files["corridors.min.json"] = {"contract_version": contract_version, "count": len(cmin), "rows": cmin}
    # ---- approximate routes
    feats = []
    for rid, rt in routes.items():
        r = by_rid.get(rid)
        if r is None or r.get("geometry"):
            continue
        st = cards_reg[rid]["status"]
        feats.append({"type": "Feature", "properties": {"id": r["public_id"], "name": r.get("name"), "status": st["key"],
                                                        "late": 1 if st["late"] else 0 if st["late"] is False else None,
                                                        "agency": r["agency"], "approx": not rt.get("traced"),
                                                        "method": rt["method"], **({"traced": True} if rt.get("traced") else {}),
                                                        "corridor": direct.get(rid, (None, None))[0],
                                                        **({"x": 1} if r["public_id"] in xw_pids else {})},
                      "geometry": json.loads(rt["geometry"])})
    files["geo/approx.geojson"] = {"type": "FeatureCollection", "features": feats,
                                   "note": plain.t("route.approx.label")}
    # ---- expressway flag on the route files (2.7)
    xw_drawn = stamp_expressways(result, xw_pids)
    # ---- index
    idx = files.get("index.json")
    by_type = Counter()
    ent_types = defaultdict(set)
    for eid, rs_ in ev_by.items():
        for e in rs_:
            if e["event_type"] in MILESTONES:
                ent_types[e["event_type"]].add(eid)
    for t, s in ent_types.items():
        by_type[t] = len(s)
    if idx is not None:
        # where it stands (2.16): per step, how many packages / corridors are done, under way, not yet, not known
        idx["milestones"] = {"road": {"packages": RM.coverage(ms_blocks.values()),
                                      "by_agency": {a: RM.coverage(ms_blocks[r["id"]] for r in rows
                                                                   if r["agency"] == a and r["id"] in ms_blocks)
                                                    for a in ("NHAI", "MoRTH", "NHIDCL")},
                                      "corridors": RM.coverage(ms_corridors)}}
        idx["files"]["corridors"] = "corridors.min.json"
        idx["files"]["geo"]["approx"] = {"path": "geo/approx.geojson", "features": len(feats),
                                         "note": plain.t("geo.note.approx_segments")}
        idx["enrichment"] = {
            "corridors": len(cmin), "corridors_top_level": sum(1 for x in cmin if not x["parent"]),
            "projects_with_sourced_events": stats["cards_with_sourced_events"],
            "entities_with_events_by_type": dict(by_type),
            "reconciliation": {"conflicts": sum(1 for x in recon_cases), "by_kind": dict(recon_count)},
            "approx_routes": len(feats),
            "expressways": expressway_summary(xw, cors, by_pid, xw_drawn),
            "news_plan": dict(Counter(b for (b,) in plan_n)),
            "last_runs": [{"kind": r["kind"], "started_at": r["started_at"], "finished_at": r["finished_at"],
                           "stats": db.loads(r["stats"], {})} for r in runs[:6]],
        }
    stats["recon_conflicts"] = len(recon_cases)
    stats.update({f"promoted_{k}": v for k, v in promo.items()})
    result.setdefault("stats", {})["enrichment"] = dict(stats)
    result["recon_cases"] = recon_cases
    return dict(stats)


def expressway_summary(xw: dict[str, tuple[str, str]], cors: dict, by_pid: dict, with_route: int) -> dict:
    """index.enrichment.expressways: counts, and each group counted in "N expressways" with the rules behind it."""
    groups: dict[str, dict] = {}
    for pid, (via, unit) in xw.items():
        g = groups.setdefault(unit, {"id": unit, "name": cors[unit].name if unit in cors else (by_pid.get(pid) or {}).get("name"),
                                     "kind": cors[unit].kind if unit in cors else "package", "packages": 0,
                                     "with_route": 0, "via": Counter()})
        g["packages"] += 1
        g["with_route"] += bool((by_pid.get(pid) or {}).get("geometry"))
        g["via"][via] += 1
    rows = sorted(({**g, "via": dict(g["via"])} for g in groups.values()), key=lambda g: (-g["packages"], g["name"] or ""))
    return {"rule": "map_category.classify: corridor_kind | official_list | access_controlled_name | expressway_name",
            "units": len(groups), "packages": len(xw), "with_route": with_route,
            "by_via": dict(Counter(v for v, _u in xw.values())), "groups": rows}


def stamp_expressways(result: dict, xw_pids: set[str]) -> int:
    """`x: 1` on the expressway packages' features in geo/nhai.geojson (bytes from citizen_export.build) and in the
    PMTiles `nhai` layer; returns how many features got it. Other features carry no `x` (= not an expressway)."""
    from .citizen_export import _dump_geo
    files = result["files"]
    n = 0
    raw = files.get("geo/nhai.geojson")
    if raw is not None:
        fc = json.loads(raw) if isinstance(raw, (bytes, bytearray, str)) else raw
        for f in fc.get("features", []):
            pr = f.setdefault("properties", {})
            pr.pop("x", None)
            if pr.get("id") in xw_pids:
                pr["x"] = 1
                n += 1
        data = _dump_geo(fc)
        files["geo/nhai.geojson"] = data
        g = ((files.get("index.json") or {}).get("files") or {}).get("geo", {}).get("nhai")
        if g is not None:
            g["bytes"] = len(data)
    for f in (((result.get("pmtiles") or {}).get("layers") or {}).get("nhai") or {}).get("features", []):
        pr = f.setdefault("properties", {})
        pr.pop("x", None)
        if pr.get("id") in xw_pids:
            pr["x"] = 1
    return n


def _card_event(e: dict) -> dict:
    """An enriched event in the card's `events` shape (2.0 keys + 2.4 keys)."""
    out = {"id": e["id"], "stage": export.STAGE_ALIAS.get(e["stage"], e["stage"]), "event_type": e["event_type"],
           "date": e["date"], "date_kind": e["date_kind"], "title": e["title"], "source": e["source"],
           "source_url": e["source_url"], "extra": e.get("extra") or {},
           "type": e["type"], "date_basis": e["date_basis"], "scope": e["scope"], "section": e["section"],
           "curated": e["curated"], "confidence": e["confidence"], "extractor": e["extractor"],
           "quote": e["quote"], "quote_verified": e["quote_verified"], "sources": e["sources"]}
    if e.get("inherited_from"):
        out["inherited_from"] = e["inherited_from"]
    if e.get("promoted"):
        out["promoted"] = e["promoted"]
    if e.get("attached_from"):
        out["attached_from"] = e["attached_from"]
    return out


CORRIDOR_CARD_KEYS = ("contract_version", "id", "type", "kind", "name", "aliases", "packages", "rollup", "events",
                      "costs", "cost_summary", "tenders", "reconciliation", "story", "sources", "geometry", "milestones")
CARD_ADDED_KEYS = ("corridor", "costs", "cost_summary", "tenders", "reconciliation", "story", "sources", "route_approx",
                   "milestones")


def check(out_dir) -> list[str]:
    from pathlib import Path
    errs = []
    out = Path(out_dir)
    try:
        cm = json.loads((out / "corridors.min.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"corridors.min.json unreadable: {exc}"]
    ids = {r["id"] for r in cm.get("rows", [])}
    if cm.get("count") != len(ids):
        errs.append("corridors.min.json: count does not match rows")
    have = {p.stem for p in (out / "projects").glob(f"{C.ID_PREFIX}*.json")}
    if ids - have:
        errs.append(f"{len(ids - have)} corridors have no card, e.g. {sorted(ids - have)[:3]}")
    if have - ids:
        errs.append(f"{len(have - ids)} stale corridor cards, e.g. {sorted(have - ids)[:3]}")
    for cid in sorted(ids)[:: max(1, len(ids) // 40)]:
        try:
            c = json.loads((out / "projects" / f"{cid}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errs.append(f"projects/{cid}.json unreadable ({exc})")
            continue
        miss = [k for k in CORRIDOR_CARD_KEYS if k not in c]
        if miss:
            errs.append(f"projects/{cid}.json: missing {miss}")
        if [s["key"] for s in c.get("story") or []] != list(STORY_KEYS):
            errs.append(f"projects/{cid}.json: story keys {[(s or {}).get('key') for s in c.get('story') or []]}")
        if c.get("milestones"):
            errs.extend(f"projects/{cid}.json: {e}" for e in milestones.check(c["milestones"]))
    # 2.7: the expressway flag agrees between projects.min.json and geo/nhai.geojson
    try:
        mn = json.loads((out / "projects.min.json").read_text(encoding="utf-8"))
        # 2.16: every highway row has `ms`, and a sample of cards a valid road block that the row summarises
        rows_ = mn.get("rows", [])
        if any("ms" not in r for r in rows_):
            errs.append("projects.min.json: rows without ms")
        for r in rows_[:: max(1, len(rows_) // 150)]:
            c = json.loads((out / "projects" / f"{r['id']}.json").read_text(encoding="utf-8"))
            b = c.get("milestones")
            if not b or b.get("mode") != "road":
                errs.append(f"projects/{r['id']}.json: no road milestones block")
                continue
            errs.extend(f"projects/{r['id']}.json: {e}" for e in milestones.check(b))
            if milestones.summary(b) != r.get("ms"):
                errs.append(f"projects.min[{r['id']}]: ms does not match the card's milestones")
        xw = {r["id"] for r in mn.get("rows", []) if r.get("expressway")}
        if any("expressway" not in r for r in mn.get("rows", [])[:1]):
            errs.append("projects.min.json: rows have no expressway flag")
        nh = out / "geo" / "nhai.geojson"
        if nh.exists():
            fx = {f["properties"]["id"] for f in json.loads(nh.read_text(encoding="utf-8")).get("features", [])
                  if (f.get("properties") or {}).get("x") == 1}
            if not fx <= xw:
                errs.append(f"geo/nhai.geojson: {len(fx - xw)} features flagged x but not expressway packages")
    except (OSError, ValueError, KeyError) as exc:
        errs.append(f"expressway flag check failed: {exc}")
    return errs
