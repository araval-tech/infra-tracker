"""CPPP / etenders.gov.in: pure helpers shared by every GePNIC portal crawl (sources/gepnic.py).

Change detection (snapshot diff -> events), the corrigendum-history plan (`history_wanted`), the detail-page
policy (`want_detail`) and the events read from detail pages and corrigendum histories. The crawler itself is
`gepnic.PortalCrawler`; `CpppNhai` (source "cppp", etenders.gov.in) is re-exported from there.

Session model: GePNIC is Apache Tapestry. Links carry `session=T&sp=...` and are only valid inside the cookie
session that rendered them, so the crawler keeps one cookie jar per portal, follows links from the page just fetched
and never stores links for reuse; a "Stale Session" page triggers one re-walk from the org list.

Gated (captcha) on these portals, therefore NOT scraped: site search, Tenders in Archive, Tender Status / AOC
(results), Cancelled/Retendered, Latest Corrigendums search, and document downloads.

Corrigendum histories (default `corrigenda="auto"`): the detail page's "Latest Corrigendum List" shows the newest
corrigendum of each type. A type's history page is fetched when the tracker does not hold that history yet, when the
listed newest title is not in the stored history, or (Date type) when the listing row's dates changed. Seed-matched
tenders always get every history.
"""

from __future__ import annotations

import hashlib
import re

from sqlalchemy import select

from .. import db
from ..dates import day, fmt, to_date

BASE = "https://etenders.gov.in"
ORG_PAGE = BASE + "/eprocure/app?page=FrontEndTendersByOrganisation&service=page"
ORG_NAME = "National Highways Authority of India"
SOURCE = "cppp"

TRACKED_LISTING = ("title", "ref_no", "published_at", "closing_at", "opening_at", "org_chain", "status")
TRACKED_DETAIL = ("tender_value", "emd", "period_days", "bid_submission_end_at", "bid_opening_at",
                  "prebid_at", "form_of_contract", "corrigenda_list")


# ---------------------------------------------------------------------------
# pure helpers (unit-tested)
# ---------------------------------------------------------------------------

def tender_stage(title: str) -> tuple[str, str]:
    """Map a tender title to (lifecycle stage, tender kind)."""
    t = title.lower()
    if re.search(r"\bdpr\b|detailed project report|feasibility|preparation of (?:detailed|dpr)|consultancy services for (?:preparation|feasibility)", t):
        return "concept_dpr", "DPR consultancy"
    if re.search(r"\bie services\b|independent engineer|authority.?s engineer|\bae services\b|supervision consult", t):
        return "tender", "IE/AE services"
    if re.search(r"operation and maintenance|\bo&m\b|user fee|toll plaza|short term maintenance|incident management", t):
        return "operations", "O&M / tolling"
    return "tender", "civil works"


CORR_MODES = ("auto", "all", "matched", "none")


def _norm_title(t: str | None) -> str:
    return " ".join((t or "").lower().split())


def history_wanted(listed: list[dict], stored: dict[str, set[str]], *, mode: str = "auto", seed: bool = False,
                   dates_changed: bool = False) -> list[str]:
    """Corrigendum types whose history page should be fetched for one tender.

    listed: the detail page's corrigendum list ({type, title}, newest of each type);
    stored: {corr_type: {normalised titles}} of the history the DB already holds."""
    if mode == "none":
        return []
    out: list[str] = []
    for c in listed or []:
        t = c.get("type") or "Date"
        if t in out:
            continue
        if mode == "all" or seed:
            out.append(t)
        elif mode == "auto":
            have = stored.get(t)
            if not have or _norm_title(c.get("title")) not in have or (t == "Date" and dates_changed):
                out.append(t)
    return out


def want_detail(details_mode: str, *, flagged: bool, listing_changed: bool, is_new: bool, has_detail: bool,
                history_needed: bool) -> bool:
    """Whether to fetch a tender's detail page this run (history links live only on that page)."""
    if details_mode == "all":
        return True
    if details_mode == "matched":
        return flagged
    if details_mode == "none":
        return False
    # auto: new or changed rows, every seed-matched tender, and tenders whose corrigendum history is missing
    return flagged or listing_changed or is_new or not has_detail or history_needed


def snapshot_of(listing: dict, detail: dict | None, previous: dict | None) -> dict:
    snap = {k: listing.get(k) for k in TRACKED_LISTING}
    if detail is not None:
        for k in TRACKED_DETAIL:
            if k == "corrigenda_list":
                snap[k] = [f"{c['type']}: {c['title']}" for c in detail.get("corrigenda", [])]
            else:
                snap[k] = detail.get(k)
    elif previous:
        for k in TRACKED_DETAIL:
            snap[k] = previous.get(k)
    return snap


def fingerprint(snap: dict) -> str:
    return hashlib.sha256(db.dumps(snap).encode()).hexdigest()


def diff_snapshots(old: dict | None, new: dict) -> list[dict]:
    """Field-level changes between two snapshots of the same tender."""
    if not old:
        return []
    changes = []
    for k in sorted(set(old) | set(new)):
        a, b = old.get(k), new.get(k)
        if a == b:
            continue
        if k in TRACKED_DETAIL and (b is None or a is None):
            continue  # detail not fetched this time / first detail fetch: not a change
        if k == "corrigenda_list":
            added = [c for c in (b or []) if c not in (a or [])]
            if added:
                changes.append({"field": k, "old": a, "new": b, "added": added})
            continue
        changes.append({"field": k, "old": a, "new": b})
    return changes


def change_events(tender_id: str, title: str, changes: list[dict], observed_at: str, list_label: str = "NHAI") -> list[dict]:
    """Turn snapshot diffs into event dicts (see emit_event for fields). `list_label` names the listing a delisted
    tender left ("NHAI", or "<org> (<portal>)")."""
    stage, _ = tender_stage(title or "")
    stage = "tender" if stage == "operations" else stage
    out = []
    seen_due: set[str] = set()
    for ch in changes:
        f = ch["field"]
        if f in ("closing_at", "bid_submission_end_at") and ch["old"] and ch["new"]:
            if ch["new"] in seen_due:
                continue
            seen_due.add(ch["new"])
            delta = (to_date(ch["new"]) - to_date(ch["old"])).days if to_date(ch["new"]) and to_date(ch["old"]) else None
            later = ch["new"] > ch["old"]
            out.append(dict(
                event_type="bid_due_extended" if later else "bid_due_advanced", key=day(ch["new"]) or ch["new"],
                stage=stage, event_date=day(observed_at), date_kind="reported",
                title=f"Bid due date {'extended' if later else 'moved'}: {fmt(ch['old'])} → {fmt(ch['new'])}"
                      + (f" ({delta:+d} d)" if delta is not None else "") + " — detected by crawl",
                evidence=f"{f} changed from {ch['old']} to {ch['new']}", confidence=0.95,
                extractor="diff", data={"old": ch["old"], "new": ch["new"], "delta_days": delta}))
        elif f == "corrigenda_list":
            for c in ch.get("added", []):
                out.append(dict(
                    event_type="corrigendum_listed", key=c, stage=stage, event_date=day(observed_at),
                    date_kind="reported", title=f"New corrigendum listed: {c}",
                    evidence=f"Latest Corrigendum List now includes '{c}'", confidence=0.9, extractor="diff",
                    data={"corrigendum": c}))
        elif f == "status" and ch["new"] == "not_listed":
            out.append(dict(
                event_type="tender_delisted", key=observed_at[:10], stage=stage, event_date=day(observed_at),
                date_kind="reported",
                title=f"Tender no longer in the live {list_label} list (closed, cancelled or under evaluation; results are captcha-gated)",
                evidence=f"status {ch['old']} -> {ch['new']}", confidence=0.7, extractor="diff", data=ch))
        elif f in ("tender_value", "emd") and ch["old"] and ch["new"]:
            out.append(dict(
                event_type=f"{f}_revised", key=str(ch["new"]), stage=stage, event_date=day(observed_at),
                date_kind="reported", title=f"{'Tender value' if f == 'tender_value' else 'EMD'} revised: ₹{ch['old']:,} → ₹{ch['new']:,}",
                evidence=f"{f} {ch['old']} -> {ch['new']}", confidence=0.9, extractor="diff", data=ch))
        elif f == "opening_at" and ch["old"] and ch["new"]:
            out.append(dict(
                event_type="bid_opening_moved", key=day(ch["new"]) or ch["new"], stage=stage,
                event_date=day(observed_at), date_kind="reported",
                title=f"Bid opening moved: {fmt(ch['old'])} → {fmt(ch['new'])} — detected by crawl",
                evidence=f"opening_at {ch['old']} -> {ch['new']}", confidence=0.9, extractor="diff", data=ch))
    return out


def history_events(history: dict, title: str) -> list[dict]:
    """Events from a parsed corrigendum-history page."""
    stage, _ = tender_stage(title or "")
    stage = "tender" if stage == "operations" else stage
    entries = sorted(history.get("entries", []), key=lambda e: e["corr_no"])
    by_no = {e["corr_no"]: e for e in entries}
    corr_type = history.get("corr_type") or "Date"
    out = []
    orig = by_no.get(0)
    if orig and orig["critical_dates"].get("bid_submission_end_at"):
        due = orig["critical_dates"]["bid_submission_end_at"]
        out.append(dict(event_type="bid_due_original", key=day(due), stage=stage, event_date=due,
                        date_kind="planned", title=f"Original bid due date (as first published): {fmt(due)}",
                        evidence="Corrigendum history → 'Details Before Corrigendum'", confidence=0.98,
                        extractor="rule", data={"critical_dates": orig["critical_dates"]}))
    for e in entries:
        if e["corr_no"] == 0:
            continue
        prev = by_no.get(e["corr_no"] - 1)
        new_due = e["critical_dates"].get("bid_submission_end_at")
        old_due = prev["critical_dates"].get("bid_submission_end_at") if prev else None
        label = f"{e.get('title') or 'Corrigendum ' + str(e['corr_no'])}"
        desc = e.get("description") or ""
        evidence = f"{label} — {desc}; published {e.get('published_at')}; document {e.get('doc_name')}"
        if new_due and old_due and new_due != old_due:
            delta = (to_date(new_due) - to_date(old_due)).days
            out.append(dict(
                event_type="bid_due_extended" if new_due > old_due else "bid_due_advanced", key=day(new_due),
                stage=stage, event_date=e.get("published_at"), date_kind="actual",
                title=f"{label} ({desc.title() if desc.isupper() else desc}): bid due {fmt(old_due)} → {fmt(new_due)} ({delta:+d} d)",
                evidence=evidence, confidence=0.98, extractor="corrigendum",
                data={"old": old_due, "new": new_due, "delta_days": delta, "corr_no": e["corr_no"],
                      "corr_type": corr_type, "published_at": e.get("published_at")}))
        else:
            out.append(dict(
                event_type="corrigendum", key=f"{corr_type}:{e['corr_no']}", stage=stage,
                event_date=e.get("published_at"), date_kind="actual",
                title=f"{label} ({corr_type}): {desc}", evidence=evidence, confidence=0.95,
                extractor="corrigendum", data={"corr_no": e["corr_no"], "corr_type": corr_type}))
    return out


def detail_events(tender_id: str, detail: dict, title: str, portal_label: str = "CPPP") -> list[dict]:
    """Planned dates and facts straight from the tender detail page."""
    stage, kind = tender_stage(title or "")
    stage = "tender" if stage == "operations" else stage
    out = []
    pub = detail.get("published_at")
    cost = detail.get("estimated_cost")
    cost_txt = ""
    if cost:
        cost_txt = f"; est. cost ₹{cost / 1e7:,.2f} cr ({detail.get('estimated_cost_basis')})"
    if pub:
        out.append(dict(event_type="nit_published", key=day(pub), stage=stage, event_date=pub, date_kind="actual",
                        title=f"NIT published on {portal_label}: {kind} ({tender_id}){cost_txt}",
                        evidence=f"Ref {detail.get('ref_no')}; form of contract {detail.get('form_of_contract')}; "
                                 f"EMD ₹{(detail.get('emd') or 0):,}; period of work {detail.get('period_days')} days",
                        confidence=0.99, extractor="rule",
                        data={k: detail.get(k) for k in ("ref_no", "tender_value", "emd", "estimated_cost",
                                                          "estimated_cost_basis", "period_days", "form_of_contract")}))
    if detail.get("prebid_at"):
        out.append(dict(event_type="prebid_meeting", key=day(detail["prebid_at"]), stage=stage,
                        event_date=detail["prebid_at"], date_kind="planned",
                        title=f"Pre-bid meeting ({kind}) at {detail.get('prebid_place') or 'NA'}",
                        evidence="Tender detail → Pre Bid Meeting Date", confidence=0.95, extractor="rule"))
    due = detail.get("bid_submission_end_at")
    if due:
        out.append(dict(event_type="bid_due_current", key=day(due), stage=stage, event_date=due, date_kind="planned",
                        title=f"Bid submission closes ({kind}) — current date", evidence="Tender detail → Bid Submission End Date",
                        confidence=0.99, extractor="rule"))
    if detail.get("bid_opening_at"):
        out.append(dict(event_type="bid_opening_current", key=day(detail["bid_opening_at"]), stage=stage,
                        event_date=detail["bid_opening_at"], date_kind="planned",
                        title=f"Technical bid opening ({kind}) — current date",
                        evidence="Tender detail → Bid Opening Date", confidence=0.95, extractor="rule"))
    if due and detail.get("bid_validity_days"):
        d = to_date(due)
        from datetime import timedelta
        validity_end = (d + timedelta(days=int(detail["bid_validity_days"]))).isoformat()
        out.append(dict(event_type="bid_validity_end", key=validity_end, stage="award", event_date=validity_end,
                        date_kind="planned",
                        title=f"Bid validity ends ({detail['bid_validity_days']} days after current due date): award ({kind}) normally expected before this",
                        evidence="Derived: Bid Submission End Date + Bid Validity(Days)", confidence=0.5, extractor="rule",
                        data={"derived": True}))
    if detail.get("period_days"):
        target_stage = "construction" if kind == "civil works" else stage
        out.append(dict(event_type="period_of_work", key=str(detail["period_days"]), stage=target_stage,
                        event_date=None, date_kind="planned",
                        title=(f"Planned construction period: {detail['period_days']} days from Appointed Date "
                               f"(≈{detail['period_days'] / 365:.1f} yr); Appointed Date not yet known")
                        if kind == "civil works" else f"Planned period of work ({kind}): {detail['period_days']} days",
                        evidence="Tender detail → Period Of Work(Days)", confidence=0.9, extractor="rule"))
    return out


def _supersede(conn, tid: str, event_type: str, current: str | None, keep_latest: bool = False) -> None:
    """Mark older 'current date' events of a tender as superseded (kept for history)."""
    rows = conn.execute(select(db.events.c.id, db.events.c.event_date, db.events.c.data).where(
        db.events.c.item_id == tid, db.events.c.event_type == event_type)).fetchall()
    if not rows:
        return
    if keep_latest or current is None:
        latest = max((r.event_date or "") for r in rows)
    else:
        latest = current
    for r in rows:
        data = db.loads(r.data, {})
        sup = (r.event_date or "") != (latest or "") and day(r.event_date) != day(latest)
        if data.get("superseded") != sup:
            data["superseded"] = sup
            conn.execute(db.events.update().where(db.events.c.id == r.id).values(data=db.dumps(data)))


def __getattr__(name: str):
    """`CpppNhai` lives in gepnic.py (the generic GePNIC crawler); imported lazily to avoid an import cycle."""
    if name in ("CpppNhai", "StaleSession"):
        from . import gepnic
        return getattr(gepnic, name)
    raise AttributeError(name)
