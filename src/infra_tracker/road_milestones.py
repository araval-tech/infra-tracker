"""Roads -> milestone evidence (milestones.py, mode "road"; docs/milestones.md, "Phase 2").

One module for every road layer. Only what we already hold feeds a step; a step no source speaks about stays
"not known".

National-highway packages (NHAI / MoRTH / NHIDCL records; `nh_evidence`)

    announced       the programme the record itself names (Bharatmala, NH(O), SARDP-NE ...); a curated announcement
    dpr             a Parliament table row that says "DPR stage" / "DPR in progress" (annexure_evidence); a specialist
                    report that the DPR tender was invited (under way); otherwise implied by the sanction
    sanction        a sanction event at story confidence (NHIDCL's register "date of sanction", Parliament tables via
                    data.gov.in, PIB, curated); NHIDCL's register sanction date; the record's status "Balance for
                    Award" / "Sanctioned not awarded" (approved, undated)
    land            (see also land_tables.py: those tables linked by end places + length; curated `land_acquisition`
                    entries citing an official statement)
                    aggregate official figures only: a Parliament table with "total land required" and "possession"
                    columns in hectares (annexure_evidence). Never notices, 3A / 3D / 3G columns, plot or owner lists
    clearances      a curated `clearance` entry citing an official statement (PIB, a Parliament answer); no table we
                    hold has clearance columns
    tenders         the card's tender history: construction tenders (new road, widening, upgrade, concrete, structure)
                    published before the award, or while the record is not awarded / the contract was terminated
                    (tier "derived": the tender is official, the match is ours); `tender_invited`, `retender` and
                    `bid_l1` events
    awarded         the record's LoA / award date (NHAI Data Lake, NHIDCL register), award events (NHAI's monthly award
                    lists, NHIDCL, exchange filings, curated), a contractor the record names, the record's status;
                    "Balance for Award" = not yet; a lowest bidder named = under way
    works           the appointed date (record or event), a status of under construction or later; "Awarded, Not
                    Appointed" = not yet
    progress        physical progress % with the snapshot date; completed (status, or an actual-completion event) = done
    opened          opening / inauguration events (a section = part), NHAI's completed / PCOD list, the status "PCC
                    issued", a firm official completion of the whole work (a Parliament answer, PIB, NHIDCL's register,
                    a curated entry: "reported completed (Parliament answer)"); a status before that = not yet (with
                    the scheduled date)
    completion_certificate   the status "completed" (CC issued); "PCC issued, CC pending" and earlier = not yet

Events count only at story confidence (curated, or confidence >= 0.8: the official registers and lists, promoted
findings). Tiers: official (NHAI Data Lake, NHIDCL, NHAI lists, Parliament, data.gov.in, PIB), curated, specialist
(The Metro Rail Guy, a contractor's stock-exchange filing), derived (tender links), news (only when promoted).
A foundation stone is not a step: it is often laid before the award, so it would wrongly imply one.

Corridors (`rollup_block`): one line per step counted over the works packages' own blocks ("24 of 28 packages"),
built without implied steps (a count implies nothing about the other packages); a corridor-level announcement or
sanction event, and an opening of the whole corridor once every works package is done, are added as they stand.

State expressways, state highways, city roads (`state_evidence`): the row's resolved facts (attrs.facts: agency page,
PIB, curated; each with its quote), never a lender's loan dates except the board approval (sanction).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date

from sqlalchemy import select

from . import db, milestones, plain, registry

MODE = "road"
STORY_CONFIDENCE = 0.8
ANNEXURE_SCORE = 0.85  # the link score at which a Parliament table row is published at story confidence
BUILD_WORKS = ("new_road", "widening", "upgrade", "concrete", "structure")
EVENT_TIER = {"pib": "official", "sansad": "official", "datagov": "official", "nhidcl_status": "official",
              "nhai_awards": "official", "nhai_completed": "official", "ihmcl": "official", "nhai_dl": "official",
              "tender": "derived", "tmrg": "specialist", "exchange_filing": "specialist", "news": "news"}
OPENING = ("opened", "inauguration", "opened_trial")
# a firm completion from these sources (whole work, actual date) also marks the road open, as NHAI's PCOD list does
COMPLETION_OPENS = ("sansad", "datagov", "pib", "nhidcl_status", "curated")
BY_KEY = {"sansad": "enrich.source.sansad", "pib": "enrich.source.pib", "nhidcl_status": "enrich.source.nhidcl_status",
          "datagov": "enrich.source.sansad", "curated": "enrich.source.curated"}
_OFFICIAL_HOST = (("sansad", re.compile(r"sansad\.in|rajyasabha|loksabha", re.I)), ("pib", re.compile(r"pib\.gov\.in", re.I)))
NOT_AWARDED = "approved_not_awarded"
NOT_STARTED = "awarded_not_started"
BUILDING = ("under_construction", "open_to_traffic", "partly_open", "completed")
_DPR_WORDS = re.compile(r"\bDPR\b|detailed project report|feasibility|consultan", re.I)
_DPR_UNDER = re.compile(r"\bDPR\b.{0,30}(?:stage|in progress|under (?:preparation|progress)|being prepared)|"
                        r"under\s+DPR", re.I)
_DPR_DONE = re.compile(r"\bDPR\b\s+(?:completed|finali[sz]ed|approved)", re.I)
_BIDDING = re.compile(r"under\s+bidding|bids?\s+invited|bids?\s+received|tender(?:s)?\s+invited", re.I)
_LAND_NEED = re.compile(r"total\s+(?:land|area)\s+required", re.I)
_LAND_HAVE = re.compile(r"possession|land\s+acquired", re.I)
_NOTICE = re.compile(r"\b3\s?[ADGH]\b|khasra|survey\s+no|plot", re.I)


def _t(key: str, default: str, **params) -> str:
    if key in plain.strings():
        return plain.t(key, **params)  # a Msg: the export carries its key and params (2.19)
    return default.format(**params)


def _fd(iso: str | None) -> str:
    return plain.fmt_date(iso) or (iso or "")


def source_label(src: str | None) -> str:
    for k in (f"ms.src.{src}", f"enrich.source.{src}"):
        if k in plain.strings():
            return plain.t(k)
    return src or ""


def company(name: str | None) -> str | None:
    """A contractor's name for a step's figure, only when it carries a company word (Ltd, Pvt, JV, Infra,
    Construction ...) or is a known firm: a bare name may be a proprietor's own (the one rule: names.classify)."""
    from . import names
    return names.public(name)[0]


def _join(*notes: str | None) -> str | None:
    """Notes joined with ", ", as a chain of ms.join ("{a}, {b}", 2.19) so the result keeps its structure."""
    notes = [n for n in notes if n]
    if not notes:
        return None
    out = notes[0]
    for n in notes[1:]:
        out = plain.t("ms.join", a=out, b=n)
    return out


# ---------------------------------------------------------------------------
# national-highway packages
# ---------------------------------------------------------------------------

def registry_ref(r: dict, snapshot: str | None) -> tuple[dict, str | None]:
    """(source keywords, as-of date) of the record itself: NHIDCL's monthly report when it supplies the status,
    else the NHAI Data Lake."""
    ss = r.get("status_source")
    a = r.get("attrs") or {}
    if ss and ss.get("url"):
        key = ss.get("source") or "nhidcl_status"
        return ({"source": key, "source_label": plain.t(f"source.{key}"), "url": ss["url"],
                 "tier": "official"}, ss.get("as_on"))
    src = registry.REGISTER_LAYERS.get(r.get("layer"))
    if src and a.get("report_url"):  # a record only NHIDCL's register / MoSPI's Flash Report lists
        return ({"source": src, "source_label": plain.t(f"source.{src}"), "url": a["report_url"],
                 "tier": "official"}, a.get("report_as_on") or a.get("report_month"))
    return ({"source": "nhai_dl", "source_label": plain.t("source.nhai_dl"), "url": registry.DASHBOARD_URL,
             "tier": "official"}, snapshot)


def firm(e: dict) -> bool:
    """May this grouped event feed a step? (the story rule: curated, or confidence >= 0.8)"""
    return bool(e.get("curated")) or (e.get("confidence") or 0) >= STORY_CONFIDENCE


def completion_by(e: dict) -> str | None:
    """Which kind of source states a firm completion that marks the road open (COMPLETION_OPENS): its source key, or
    for a curated entry the kind of its first source's site (sansad / pib; "curated" otherwise); None when it does
    not qualify."""
    src = e.get("source")
    if src not in COMPLETION_OPENS:
        return None
    if src != "curated":
        return src
    url = ((e.get("sources") or [{}])[0].get("url") if e.get("sources") else None) or e.get("source_url") or ""
    return next((k for k, rx in _OFFICIAL_HOST if rx.search(url)), "curated")


def opening_shown(e: dict, today: date) -> bool:
    """Does this event mark a road's Opened step done on its page? A firm (curated or confidence >= 0.8) opening,
    trial opening or inauguration, or a firm completion from COMPLETION_OPENS, of the whole work, with an actual date
    on or before today. `e`: an enrich_events row or a grouped event (event_type / type, event_date / date)."""
    t = e.get("type") or e.get("event_type")
    d = str(e.get("date") or e.get("event_date") or "")[:10]
    if not d or d > today.isoformat() or e.get("date_kind") != "actual" or e.get("scope") == "section" or not firm(e):
        return False
    return t in OPENING or (t == "completion" and completion_by(e) is not None)


def _event_kw(e: dict) -> dict | None:
    s0 = (e.get("sources") or [{}])[0]
    url = s0.get("url") or e.get("source_url")
    tier = "curated" if e.get("curated") else EVENT_TIER.get(e.get("source"), "news")
    if not url and tier != "derived":
        return None
    label = (s0.get("label") if e.get("curated") else None) or source_label(e.get("source"))
    return {"source": e.get("source"), "source_label": label, "url": url,
            "quote": s0.get("quote") or e.get("quote"),
            "quote_verified": s0.get("quote_verified") if s0 else e.get("quote_verified"), "tier": tier}


def event_evidence(events: list[dict], today: date, *, whole_open: bool = True, corridor: bool = False) -> list[dict]:
    """Grouped enrich events (enrich_export.group_events) -> evidence. `corridor`: only what is true of a corridor
    as a whole (announcement, sanction, and an opening when `whole_open`)."""
    ev = milestones.ev
    out: list[dict] = []
    tday = today.isoformat()
    for e in events or []:
        if not firm(e):
            continue
        kw = _event_kw(e)
        if kw is None:
            continue
        t, d, kind = e.get("type"), e.get("date"), e.get("date_kind")
        if d and kind == "actual" and d[:10] > tday:
            continue
        part = _t("ms.note.part_of", "as part of {corridor}", corridor=e["inherited_name"]) \
            if e.get("inherited_name") else None
        if t == "announcement" and kind == "actual":
            out.append(ev("announced", "done", date=d, note=part, **kw))
        elif t == "sanction" and kind == "actual":
            out.append(ev("sanction", "done", date=d, note=part, **kw))
        elif t in OPENING and kind == "actual":
            if corridor and not whole_open:
                continue
            section = e.get("scope") == "section"
            note = _join(e.get("section") if section else None,
                         _t("ms.note.trial", "trial opening") if t == "opened_trial" else None, part)
            out.append(ev("opened", "partial" if section else "done", date=d, note=note, **kw))
        elif corridor:
            continue
        elif t in ("land_acquisition", "clearance"):
            # curated only (enrich_extract.CURATED_ONLY): an aggregate official statement ("around 96 percent of
            # the land acquisition ... has been completed", "Stage-1 forest clearance obtained, wildlife clearance
            # awaited"). The entry's `milestone` table says how far (state, figure) and may raise the tier to
            # official when it cites an official document; without one the step is "under way"
            ms = (e.get("extra") or {}).get("milestone") or {}
            step = "land" if t == "land_acquisition" else "clearances"
            state = ms.get("state") if ms.get("state") in ("done", "partial", "not_yet") else "partial"
            kw2 = {**kw, "tier": ms.get("tier") or kw["tier"]}
            out.append(ev(step, state, date=d, date_kind="reported", figure=ms.get("figure"), unit=ms.get("unit"),
                          figure_text=ms.get("figure_text"), note=part, **kw2))
        elif t == "tender_invited" and kind in ("actual", "reported"):
            if _DPR_WORDS.search(e.get("quote") or ""):
                out.append(ev("dpr", "partial", date=d, date_kind="reported",
                              note=_t("ms.note.dpr_tender", "tender for the project report invited"), **kw))
            else:
                out.append(ev("tenders", "done", date=d, date_kind="actual" if kind == "actual" else "reported", **kw))
        elif t == "retender" and kind == "actual":
            out.append(ev("tenders", "done", date=d, note=_t("ms.note.retendered", "put out to bid again"), **kw))
        elif t == "bid_l1" and kind in ("actual", "reported"):
            out.append(ev("tenders", "done", date=d, date_kind="actual" if kind == "actual" else "reported", **kw))
            out.append(ev("awarded", "partial", date=d, date_kind="reported",
                          note=_t("ms.note.l1", "lowest bidder named, award awaited"), **kw))
        elif t == "award" and kind == "actual":
            out.append(ev("awarded", "done", date=d, figure_text=company((e.get("extra") or {}).get("contractor")), **kw))
        elif t == "appointed_date" and kind == "actual":
            out.append(ev("works", "done", date=d, **kw))
        elif t == "status_under_construction" and d:
            out.append(ev("works", "done", note=_t("ms.note.reported_building", "reported under construction {date}",
                                                   date=_fd(d)), **kw))
        elif t == "completion" and kind == "actual":
            out.append(ev("progress", "done", date=d, note=_t("ms.note.work_completed", "work completed"), **kw))
            by = completion_by(e)
            if by and e.get("scope") != "section" and not e.get("inherited_name"):
                # an official "completed" (a Parliament answer, PIB, NHIDCL's register): the road is open, as on
                # NHAI's completed / PCOD list
                by_label = (kw.get("source_label") or source_label(by)) if by == "curated" else \
                    plain.t(BY_KEY[by]) if BY_KEY[by] in plain.strings() else source_label(by)
                out.append(ev("opened", "done", date=d, note=_t("ms.note.reported_completed_by",
                                                                "reported completed ({by})", by=by_label), **kw))
        elif t == "completion" and kind == "reported" and d:
            if e.get("source") == "nhai_completed":
                out.append(ev("opened", "done", note=_t("ms.note.pcod_list", "on NHAI's completed / PCOD list of {date}",
                                                        date=_fd(d)), **kw))
            else:
                out.append(ev("progress", "done", note=_t("ms.note.reported_completed", "reported completed {date}",
                                                          date=_fd(d)), **kw))
    return out


def tender_evidence(history: list[dict], status: str | None, loa: str | None, *, any_work: bool = False) -> list[dict]:
    """The card's tender history (tender_history.project_history) -> the `tenders` step: construction tenders of
    this project, i.e. published before its award, or while it is not awarded / its contract was terminated."""
    open_ = status in (NOT_AWARDED, "terminated")
    picked = []
    for t in history or []:
        if t.get("entry") != "tender" or not t.get("published") or (t.get("work") not in BUILD_WORKS and not any_work):
            continue
        if open_ or (loa and t["published"][:10] <= loa):
            picked.append(t)
    if not picked:
        return []
    picked.sort(key=lambda t: (t["published"], str(t.get("id"))))
    items = [{"tender_id": t.get("tender_id") or t.get("id"), "title": t.get("title"), "org": t.get("org"),
              "kind": t.get("work"), "published_at": t["published"][:10],
              "closing_at": (t.get("closing_current") or "")[:10] or None,
              "status": "live" if (t.get("outcome") or {}).get("key") == "open"
              or (not t.get("outcome") and t.get("status") == "live") else "closed",
              "value_cr": t.get("est_cost_cr") if not t.get("est_cost_is_estimate") else None, "url": t.get("url")}
             for t in picked]
    n = len(items)
    vals = [x["value_cr"] for x in items if x["value_cr"]]
    ftxt = (_t("ms.fig.tenders_value", "{n} tender(s), ₹{cost} crore", n=n, cost=plain.fmt_cr(round(sum(vals), 2)))
            if vals else _t("ms.fig.tenders", "{n} tender(s)", n=n))
    live = [x for x in items if x["status"] == "live" and x["closing_at"]]
    re_ = any((t.get("outcome") or {}).get("key") == "retendered" for t in picked)
    note = _join(_t("ms.note.retendered", "put out to bid again") if re_ else None,
                 _t("ms.note.bids_due", "bids due {date}", date=_fd(live[-1]["closing_at"])) if live else None,
                 _t("ms.note.in_records", "in our tender records"))
    return [milestones.ev("tenders", "done", date=items[0]["published_at"], date_kind="reported", figure=n,
                          unit="tenders", figure_text=ftxt, note=note, source="tenders",
                          source_label=_t("ms.src.tenders", "tender portal"), tier="derived", items=items, count=n)]


BHARATMALA_APPROVED = "2017-10-24"


def scheme_too_late(r: dict) -> bool:
    """The record names Bharatmala but its contract was awarded or work began before the programme was approved."""
    if not re.search(r"bharatmala", str(r.get("scheme") or ""), re.I):
        return False
    started = min((str(d)[:10] for d in (r.get("loa_date"), r.get("appointed_date")) if d), default=None)
    return bool(started) and started < BHARATMALA_APPROVED


def nh_evidence(r: dict, status: str | None, events: list[dict] | None, history: list[dict] | None, *,
                snapshot: str | None, today: date, extra: list[dict] | None = None) -> list[dict]:
    """Evidence for one NHAI / MoRTH / NHIDCL record. `events`: its grouped enrich events (with corridor events it
    inherits); `history`: its tender history; `extra`: evidence found elsewhere (annexure_evidence)."""
    ev = milestones.ev
    ref, as_of = registry_ref(r, snapshot)
    a = r.get("attrs") or {}
    out: list[dict] = list(extra or [])
    tday = today.isoformat()
    raw = (r.get("status_raw") or "").strip()
    said = _t("ms.note.status_says", "status: “{raw}”", raw=raw) if raw else None
    asof = _t("ms.note.as_of", "as of {date}", date=_fd(as_of)) if as_of else None

    # announced / in plan: the programme the record names. Bharatmala Pariyojana was approved on 24-Oct-2017 (PIB; Lok
    # Sabha Q.752, 23-Jul-2026): a contract awarded or started before that is not one of its works, whatever NHAI's
    # `scheme` field says (05-Dec-2026: 406 pages, 295 of them awarded 1995-2014, said "Announced: Bharatmala")
    if r.get("scheme") and not scheme_too_late(r):
        out.append(ev("announced", "done", note=str(r["scheme"]).strip(), **ref))

    # sanction
    if a.get("sanction_date"):
        cost = a.get("tpc_cr")
        out.append(ev("sanction", "done", date=a["sanction_date"], figure=cost, unit="crore" if cost else None,
                      figure_text=_t("ms.fig.cost", "₹{cost} crore", cost=plain.fmt_cr(cost)) if cost else None, **ref))
    if status == NOT_AWARDED:
        out.append(ev("sanction", "done", note=said, **ref))
        out.append(ev("awarded", "not_yet", note=said, **ref))

    # awarded
    loa = r.get("loa_date")
    if loa and loa <= tday:
        out.append(ev("awarded", "done", date=loa, figure_text=company(r.get("contractor")),
                      note=_t("ms.note.terminated", "contract later terminated") if status == "terminated" else None,
                      **ref))
    elif status in (NOT_STARTED, "terminated", *BUILDING):
        out.append(ev("awarded", "done", figure_text=company(r.get("contractor")),
                      note=_join(said, _t("ms.note.terminated", "contract later terminated")
                                 if status == "terminated" else None, asof), **ref))
    elif r.get("contractor"):
        out.append(ev("awarded", "done", figure_text=company(r["contractor"]),
                      note=_join(_t("ms.note.contractor_named", "contractor named in the record"),
                                 _t("ms.note.record_of", "record of {date}", date=_fd(r["source_updated_at"]))
                                 if r.get("source_updated_at") else None), **ref))

    # works started
    ad = r.get("appointed_date")
    if ad and ad <= tday:
        out.append(ev("works", "done", date=ad, **ref))
    elif status in BUILDING:
        out.append(ev("works", "done", note=_join(said, asof), **ref))
    elif status == NOT_STARTED:
        out.append(ev("works", "not_yet", note=said, **ref))

    # progress
    pct = r.get("physical_pct")
    if status == "completed":
        out.append(ev("progress", "done", figure=100 if pct is not None and pct >= 100 else None,
                      unit="%" if pct is not None and pct >= 100 else None, note=asof, **ref))
    elif pct is not None and status in ("under_construction", "open_to_traffic", "terminated"):
        out.append(ev("progress", "done" if pct >= 100 else "partial", date=as_of, date_kind="reported", figure=pct,
                      unit="%", figure_text=_t("ms.fig.pct", "{pct}%", pct=plain.fmt_pct(pct)),
                      note=_t("ms.note.terminated", "contract later terminated") if status == "terminated" else None,
                      **ref))
    elif status in ("under_construction", "open_to_traffic"):
        out.append(ev("progress", "partial", note=asof, **ref))

    # opened / completion certificate
    sched = r.get("scheduled_completion_date")
    # a step that has not happened carries no "as of": the page's date line already says how fresh the record is
    due = (_t("ms.note.was_due", "was due {date}", date=_fd(sched)) if sched < tday
           else _t("ms.note.due", "due {date}", date=_fd(sched))) if sched else None
    if status == "open_to_traffic":
        out.append(ev("opened", "done", note=_join(said, asof), **ref))
        out.append(ev("completion_certificate", "not_yet", note=said, **ref))
    elif status == "completed":
        out.append(ev("completion_certificate", "done", note=_join(said, asof), **ref))
    elif status in (NOT_AWARDED, NOT_STARTED, "under_construction"):
        out.append(ev("opened", "not_yet", note=due, **ref))
        out.append(ev("completion_certificate", "not_yet", **ref))

    for e in event_evidence(events or [], today):
        # a tender / lowest-bid report dated after this record's award is another work's (or a wrong match), unless
        # the contract was terminated and the work put out to bid again
        late = loa and e.get("date") and e["date"][:len(loa)] > loa[:len(e["date"])]
        if late and status != "terminated" and (e["step"] == "tenders" or (e["step"] == "awarded" and e["state"] == "partial")):
            continue
        out.append(e)
    out += tender_evidence(history or [], status, loa)
    return out


def nh_block(r: dict, status: str | None, events: list[dict] | None, history: list[dict] | None, *,
             snapshot: str | None, today: date, extra: list[dict] | None = None) -> dict:
    return milestones.build(MODE, nh_evidence(r, status, events, history, snapshot=snapshot, today=today, extra=extra))


# ---------------------------------------------------------------------------
# Parliament annexure tables: DPR / bidding wording and aggregate land figures
# ---------------------------------------------------------------------------

def _cells(line: str) -> list[str]:
    return [c.strip() for c in (line or "").strip().strip("|").split("|")]


def _num(text: str | None) -> float | None:
    m = re.fullmatch(r"\s*([\d,]+(?:\.\d+)?)\s*(?:ha\.?)?\s*", text or "", re.I)
    return float(m.group(1).replace(",", "")) if m else None


def land_from_row(header: list[str], cells: list[str]) -> tuple[float, float] | None:
    """(hectares in possession, hectares required) from one table row whose header has one "total land / area
    required" column and one "possession" / "land acquired" column, both in hectares, one cell per header (a table
    with sub-columns, e.g. 3A / 3D / 3G stages, never qualifies)."""
    if len(header) != len(cells) or any(_NOTICE.search(h or "") for h in header):
        return None
    need = [i for i, h in enumerate(header) if _LAND_NEED.search(h or "") and re.search(r"\bha\b", h, re.I)]
    have = [i for i, h in enumerate(header) if _LAND_HAVE.search(h or "") and re.search(r"\bha\b", h, re.I)
            and i not in need]
    if len(need) != 1 or len(have) != 1:
        return None
    total, got = _num(cells[need[0]]), _num(cells[have[0]])
    if not total or got is None or got < 0 or got > total * 1.02:
        return None
    return got, total


def annexure_row_evidence(row: dict, url: str | None) -> list[dict]:
    """Evidence from one linked Parliament table row (sansad_annexure_rows): aggregate land figures and the
    "DPR stage" / "under bidding" wording of its status cell. `row` keys: header, row, fields, doc_date, house."""
    if not url:
        return []
    ev = milestones.ev
    header = db.loads(row.get("header"), []) if isinstance(row.get("header"), str) else (row.get("header") or [])
    fields = db.loads(row.get("fields"), {}) if isinstance(row.get("fields"), str) else (row.get("fields") or {})
    line = " ".join((row.get("row") or "").split())
    kw = {"source": "sansad", "source_label": source_label("sansad"), "url": url, "quote": line,
          "quote_verified": True, "tier": "official"}
    d = row.get("doc_date")
    out = []
    land = land_from_row(header, _cells(row.get("row") or ""))
    if land:
        got, total = land
        pct = round(got / total * 100, 1)
        f = lambda v: plain.indian_group(v, 2 if v % 1 else 0)  # noqa: E731
        if got >= total:
            out.append(ev("land", "done", date=d, date_kind="reported", figure=100, unit="%",
                          figure_text=_t("ms.fig.land_all", "all {total} ha", total=f(total)), **kw))
        else:
            out.append(ev("land", "partial", date=d, date_kind="reported", figure=pct, unit="%",
                          figure_text=_t("ms.fig.land_ha", "{done} of {total} ha", done=f(got), total=f(total)), **kw))
    text = fields.get("status_text") or ""
    if _DPR_DONE.search(text):
        out.append(ev("dpr", "done", note=_t("ms.note.reported_on", "reported {date}", date=_fd(d)), **kw))
    elif _DPR_UNDER.search(text):
        out.append(ev("dpr", "partial", date=d, date_kind="reported", **kw))
    elif _BIDDING.search(text):
        out.append(ev("tenders", "done", note=_join(text.strip(" .")[:60],
                                                    _t("ms.note.reported_on", "reported {date}", date=_fd(d))), **kw))
    return out


def annexure_evidence(conn) -> dict[str, list[dict]]:
    """entity id -> evidence from Parliament table rows linked at story confidence (score >= 0.85)."""
    from sqlalchemy import inspect, text
    if not inspect(conn).has_table("sansad_annexure_rows"):
        return {}
    out: dict[str, list[dict]] = defaultdict(list)
    q = text("SELECT r.entity_id, r.header, r.row, r.fields, r.doc_date, r.house, d.url FROM sansad_annexure_rows r "
             "JOIN documents d ON d.id = r.doc_id WHERE r.entity_id IS NOT NULL AND r.score >= :s")
    for r in conn.execute(q, {"s": ANNEXURE_SCORE}).mappings():
        for e in annexure_row_evidence(dict(r), r["url"]):
            out[r["entity_id"]].append(e)
    from . import land_tables  # land tables linked by place names + length (rows the general linker leaves out)
    for eid, evs in land_tables.evidence(conn).items():
        have = {(e["step"], e.get("url"), e.get("figure")) for e in out.get(eid, [])}
        out[eid].extend(e for e in evs if (e["step"], e.get("url"), e.get("figure")) not in have)
    return dict(out)


# ---------------------------------------------------------------------------
# corridors: a roll-up over the packages
# ---------------------------------------------------------------------------

def rollup_evidence(blocks: list[dict], fallback: dict) -> list[dict]:
    """One evidence item per step from the works packages' blocks: all done = done ("all 28 packages"), some done or
    under way = under way ("24 of 28 packages"), none but some "not yet" = not yet; no package with evidence = nothing.
    The source cited is the one most of the counted packages cite."""
    ev = milestones.ev
    n = len(blocks)
    out = []
    if not n:
        return out
    for i, key in enumerate(milestones.MODES[MODE]):
        steps = [b["steps"][i] for b in blocks]
        c = Counter(s["state"] for s in steps)
        done, part, nyet, unk = c["done"], c["partial"], c["not_yet"], c["unknown"]
        if done == n:
            state, counted = "done", ("done",)
            ftxt = _t("ms.fig.packages_all", "all {total} packages", total=n) if n > 1 else None
            note = None
        elif done or part:
            state, counted = "partial", ("done", "partial")
            ftxt = _t("ms.fig.packages_of", "{done} of {total} packages", done=done, total=n)
            note = _join(_t("ms.note.pk_under_way", "{n} under way", n=part) if part else None,
                         _t("ms.note.pk_unknown", "{n} not known", n=unk) if unk else None)
        elif nyet:
            state, counted = "not_yet", ("not_yet",)
            ftxt = _t("ms.fig.packages_none", "none of {total} packages", total=n) if n > 1 and not unk else None
            note = _t("ms.note.pk_unknown", "{n} not known", n=unk) if unk else None
        else:
            continue
        if all(s["basis"] == "implied" for s in steps if s["state"] in counted):
            note = _join(note, _t("ms.note.pk_implied", "implied by the later steps"))
        srcs = Counter((s.get("source"), s.get("source_label"), s.get("url"), s.get("tier")) for s in steps
                       if s["state"] in counted and s.get("url"))
        if srcs:
            src, label, url, tier = srcs.most_common(1)[0][0]
            kw = {"source": src, "source_label": label, "url": url,
                  "tier": tier if tier in milestones.TIERS else "official"}
        else:
            kw = dict(fallback)
        out.append(ev(key, state, figure=done if state != "not_yet" else None,
                      unit="packages" if state != "not_yet" else None, figure_text=ftxt, note=note, count=n, **kw))
    return out


def rollup_block(blocks: list[dict], events: list[dict] | None, *, snapshot: str | None, today: date,
                 all_done: bool = False) -> dict:
    """A corridor's block: the roll-up of its works packages plus what is said of the corridor as a whole."""
    fallback = {"source": "nhai_dl", "source_label": plain.t("source.nhai_dl"), "url": registry.DASHBOARD_URL,
                "tier": "official"}
    evidence = rollup_evidence(blocks, fallback) + event_evidence(events or [], today, whole_open=all_done,
                                                                 corridor=True)
    return milestones.build(MODE, evidence, imply=False)


# ---------------------------------------------------------------------------
# state expressways, state highways, city roads
# ---------------------------------------------------------------------------

STATE_TIERS = {"agency": "official", "pib": "official", "lender": "official", "curated": "curated"}
_STAGE_ROW = {"dpr": "dpr", "land acquisition": "land", "under construction": "works", "completed": "done",
              "tendering": "tenders", "tender": "tenders"}


def _fact_kw(f: dict | None, label) -> dict | None:
    """Source keywords of one resolved fact (attrs.facts), or None when it may not feed a step."""
    if not f or f.get("tier") not in STATE_TIERS or f.get("quote_verified") is False or not f.get("url"):
        return None
    return {"source": f.get("source"), "source_label": label(f.get("source")), "url": f["url"],
            "quote": f.get("quote"), "quote_verified": f.get("quote_verified"), "tier": STATE_TIERS[f["tier"]]}


def _is_date(v) -> bool:
    return isinstance(v, str) and bool(re.fullmatch(r"\d{4}(-\d{2}){0,2}", v))


def stage_row(quote: str | None) -> tuple[str, float | None] | None:
    """An agency table row "| n | work | stage | 64% |" (RBDCK's project list) -> (step, %): the agency's own stage
    word, so a work listed at "Land Acquisition" or "DPR" is not counted as under construction."""
    cells = _cells(quote or "")
    if len(cells) != 4:
        return None
    step = _STAGE_ROW.get(cells[2].strip().lower())
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*%", cells[3])
    return (step, float(m.group(1)) if m else None) if step else None


def state_evidence(r: dict, label, *, today: date, tenders: list[dict] | None = None) -> list[dict]:
    """Evidence for one state-expressway / state-highway / city-road row (registry row, lists decoded). `label`:
    source key -> label (the layer's own, with the agency's name); `tenders`: citizen tender rows linked to it."""
    ev = milestones.ev
    a = r.get("attrs") or {}
    facts = a.get("facts") or {}
    status = r.get("status_key")
    tday = today.isoformat()
    out: list[dict] = []

    def kw(name):
        return _fact_kw(facts.get(name), label)

    st = facts.get("status_fact") or {}
    k = kw("status_fact")
    if k and isinstance(st.get("value"), dict) and st["value"].get("as") == "proposed":
        out.append(ev("announced", "done", note=st["value"].get("list"), date=st.get("as_of"), date_kind="reported", **k))

    f, k = facts.get("approved_fact") or {}, kw("approved_fact")
    if k and _is_date(f.get("value")):
        out.append(ev("sanction", "done", date=f["value"],
                      note=_t("ms.note.loan_approved", "lender's board approval") if f.get("tier") == "lender" else None,
                      **k))

    term = facts.get("terminated_fact") or {}
    ended = _t("ms.note.terminated_on", "contract terminated {date}", date=_fd(term["value"])) \
        if _is_date(term.get("value")) else None
    f, k = facts.get("award_fact") or {}, kw("award_fact")
    named = company(r.get("contractor")) if not a.get("contractor_withheld") else None
    if k and f.get("tier") != "lender" and _is_date(f.get("value")) and f["value"] <= tday:
        out.append(ev("awarded", "done", date=f["value"], figure_text=named, note=ended, **k))
    f, k = facts.get("contractor_fact") or {}, kw("contractor_fact")
    if k and f.get("tier") != "lender" and r.get("contractor"):
        out.append(ev("awarded", "done", figure_text=named, note=ended, **k))

    # the agency's own stage word beside its percentage (a work at "DPR" or "Land Acquisition" is not being built)
    pf, pk = facts.get("progress_fact") or {}, kw("progress_fact")
    stage = stage_row(pf.get("quote")) if pk else None
    hint = stage_row(st.get("quote")) if kw("status_fact") else None
    pre = (stage or hint or (None,))[0] in ("dpr", "land", "tenders")
    for sr, k in ((stage, pk), (hint, kw("status_fact"))):
        if sr and k and sr[0] in ("dpr", "land", "tenders"):
            word = _cells((pf if sr is stage else st).get("quote") or "")[2]
            note = _t("ms.note.stage_pct", "listed at stage “{stage}”, {pct}%", stage=word, pct=plain.fmt_pct(sr[1])) \
                if sr[1] is not None else _t("ms.note.stage", "listed at stage “{stage}”", stage=word)
            out.append(ev(sr[0], "partial", date=(pf if sr is stage else st).get("as_of"), date_kind="reported",
                          note=note, **k))
            break

    f, k = facts.get("work_fact") or {}, kw("work_fact")
    if k and f.get("tier") != "lender" and _is_date(f.get("value")) and f["value"] <= tday:
        out.append(ev("works", "done", date=f["value"], **k))
    k = kw("status_fact")
    if k and st.get("tier") != "lender" and status in BUILDING and not pre:
        out.append(ev("works", "done", **k))

    pct = (pf.get("value") or {}).get("pct") if isinstance(pf.get("value"), dict) else None
    if pk and pct is not None and not pre:
        out.append(ev("progress", "done" if pct >= 100 else "partial", date=pf.get("as_of"), date_kind="reported",
                      figure=pct, unit="%", figure_text=_t("ms.fig.pct", "{pct}%", pct=plain.fmt_pct(pct)), **pk))
    f, k = facts.get("actual_fact") or {}, kw("actual_fact")
    if k and f.get("tier") != "lender" and _is_date(f.get("value")) and f["value"] <= tday:
        out.append(ev("progress", "done", date=f["value"], note=_t("ms.note.work_completed", "work completed"), **k))

    f, k = facts.get("opened_fact") or {}, kw("opened_fact")
    if k and _is_date(f.get("value")) and f["value"] <= tday:
        out.append(ev("opened", "done", date=f["value"], **k))

    if a.get("from_tender"):  # a record made from a tender: its own tender(s), whatever kind of work they are
        out += tender_evidence([{**t, "entry": "tender", "work": _work(t.get("title"))} for t in tenders or []],
                               NOT_AWARDED, None, any_work=True)
        return out
    out += tender_evidence([{**t, "entry": "tender", "work": _work(t.get("title"))} for t in tenders or []],
                           status, r.get("loa_date"))
    return out


def _work(title: str | None) -> str:
    from .tender_class import work_type
    return work_type(title)


def state_block(r: dict, label, *, today: date, tenders: list[dict] | None = None) -> dict:
    return milestones.build(MODE, state_evidence(r, label, today=today, tenders=tenders))


# ---------------------------------------------------------------------------
# coverage
# ---------------------------------------------------------------------------

def coverage(blocks) -> dict:
    """How many blocks have each step done / under way / not yet / not known, and where they stand."""
    blocks = [b for b in blocks if b]
    steps = {k: {s: 0 for s in milestones.STATES} for k in milestones.MODES[MODE]}
    reached, nxt = Counter(), Counter()
    for b in blocks:
        for s in b["steps"]:
            steps[s["key"]][s["state"]] += 1
        reached[b["reached"] or "none"] += 1
        nxt[b["next"] or "none"] += 1
    return {"mode": MODE, "projects": len(blocks), "steps": steps, "reached": dict(reached), "next": dict(nxt)}
