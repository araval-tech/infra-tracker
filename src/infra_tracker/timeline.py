"""Assemble a project timeline from linked events."""

from __future__ import annotations

from sqlalchemy import select

from . import db, plain
from .config import get_project
from .dates import day, fmt, to_date
from .extract import STAGE_INDEX, STAGES
from .sources.cppp import tender_stage
from .tender_class import classify as classify_tender


def item_titles(engine) -> dict[tuple[str, str], str]:
    out = {}
    with engine.connect() as conn:
        for t in conn.execute(select(db.tenders.c.tender_id, db.tenders.c.title)).fetchall():
            out[("tender", t.tender_id)] = t.title or ""
        for d in conn.execute(select(db.documents.c.id, db.documents.c.title)).fetchall():
            out[("document", d.id)] = d.title or ""
        for r in conn.execute(select(db.registry_projects.c.id, db.registry_projects.c.agency,
                                     db.registry_projects.c.name)).fetchall():
            out[("registry", r.id)] = plain.t("timeline.registry_record", agency=r.agency, name=r.name or r.id)
    return out


def _snapshot_paths(conn) -> tuple[dict, dict, dict]:
    fetch_path = {r.id: r.path for r in conn.execute(select(db.fetches.c.id, db.fetches.c.path)).fetchall()}
    tender_snap: dict[str, str] = {}
    for r in conn.execute(select(db.tender_versions.c.tender_id, db.tender_versions.c.version,
                                 db.tender_versions.c.fetch_id).order_by(db.tender_versions.c.version)).fetchall():
        if r.fetch_id and fetch_path.get(r.fetch_id):
            tender_snap[r.tender_id] = fetch_path[r.fetch_id]
    corr_snap: dict[str, str] = {}
    for r in conn.execute(select(db.corrigenda.c.tender_id, db.corrigenda.c.corr_type, db.corrigenda.c.fetch_id)).fetchall():
        if r.fetch_id and fetch_path.get(r.fetch_id):
            corr_snap[f"{r.tender_id}#{r.corr_type}"] = fetch_path[r.fetch_id]
    return fetch_path, tender_snap, corr_snap


def build_timeline(engine, slug: str) -> dict:
    project = get_project(slug)
    with engine.connect() as conn:
        evs = [dict(r) for r in conn.execute(select(db.events).where(db.events.c.project_id == slug)).mappings().all()]
        links = conn.execute(select(db.links).where(db.links.c.project_id == slug)).fetchall()
        tenders = {t.tender_id: t for t in conn.execute(select(db.tenders)).fetchall()}
        docs = {d.id: d for d in conn.execute(select(db.documents)).fetchall()}
        corr = conn.execute(select(db.corrigenda)).fetchall()
        statuses = conn.execute(select(db.source_status)).fetchall()
        fetch_path, tender_snap, corr_snap = _snapshot_paths(conn)
        last_crawl = conn.execute(select(db.runs).where(db.runs.c.command == "crawl", db.runs.c.finished_at.is_not(None))
                                  .order_by(db.runs.c.finished_at.desc()).limit(1)).first()
        reg = {r.id: r for r in conn.execute(select(db.registry_projects.c.id, db.registry_projects.c.name,
                                                    db.registry_projects.c.agency,
                                                    db.registry_projects.c.last_snapshot_id)).fetchall()}

    for e in evs:
        e["data"] = db.loads(e["data"], {}) or {}
        e["superseded"] = bool(e["data"].get("superseded"))
        # archived copy of what the event was read from
        snap = None
        if e["item_type"] == "tender":
            if e["extractor"] == "corrigendum":
                snap = corr_snap.get(f"{e['item_id']}#{e['data'].get('corr_type', 'Date')}")
            snap = snap or tender_snap.get(e["item_id"])
        elif e["item_type"] == "registry":
            r = reg.get(e["item_id"])
            snap = fetch_path.get(r.last_snapshot_id) if r is not None and r.last_snapshot_id else None
        else:
            d = docs.get(e["item_id"])
            snap = fetch_path.get(d.fetch_id) if d is not None and d.fetch_id else None
        e["snapshot"] = snap
        if e["item_type"] == "tender":
            e["item_label"] = e["item_id"]
        elif e["item_type"] == "registry":
            r = reg.get(e["item_id"])
            e["item_label"] = f"{r.agency} Data Lake: {r.name} ({e['item_id'].split(':', 1)[1]})" if r else e["item_id"]
        else:
            d = docs.get(e["item_id"])
            e["item_label"] = (d.title if d else "")[:120]

    # LLM events replace rule events for the same document (when the LLM step ran)
    llm_items = {e["item_id"] for e in evs if e["extractor"] == "llm"}
    shown = [e for e in evs if not (e["extractor"] == "rule" and e["item_type"] == "document" and e["item_id"] in llm_items)]
    # a diff-detected extension that a corrigendum already explains is redundant
    corr_dues = {(e["item_id"], day(e["data"].get("new"))) for e in shown if e["extractor"] == "corrigendum"}
    shown = [e for e in shown if not (e["extractor"] == "diff" and (e["item_id"], day(e["data"].get("new"))) in corr_dues)]

    # identical events from duplicate records (e.g. the same PIB release under two ministries)
    best: dict[tuple, dict] = {}
    for e in shown:
        k = (e["stage"], day(e["event_date"]), " ".join((e["title"] or "").lower().split()), e["date_kind"])
        if k not in best or e["confidence"] > best[k]["confidence"]:
            if k in best:
                e["data"]["duplicates"] = best[k]["data"].get("duplicates", 0) + 1
            best[k] = e
        else:
            best[k]["data"]["duplicates"] = best[k]["data"].get("duplicates", 0) + 1
    shown = list(best.values())

    def sort_key(e):
        return (e["event_date"] or "9999", e["title"])

    stages = []
    for key, label in STAGES:
        se = sorted([e for e in shown if e["stage"] == key], key=sort_key)
        planned = [e for e in se if e["date_kind"] == "planned" and not e["superseded"]]
        actual = [e for e in se if e["date_kind"] in ("actual", "reported")]
        planned_dated = [e for e in planned if e["event_date"]]
        planned_text = "; ".join(dict.fromkeys(
            [f"{fmt(day(e['event_date']))} — {_short(e).split(':')[0]}" for e in planned_dated][:5]
            + [_short(e) for e in planned if not e["event_date"]][:2])) or "—"
        actual_dated = [e for e in actual if e["event_date"]]
        if actual_dated:
            first, last = actual_dated[0], actual_dated[-1]
            actual_text = fmt(day(first["event_date"])) + (f" → {fmt(day(last['event_date']))}" if last is not first else "")
        else:
            actual_text = "—"
        stages.append({"key": key, "label": label, "events": se, "planned": planned, "actual": actual,
                       "planned_text": planned_text, "actual_text": actual_text,
                       "status": _stage_status(key, se)})

    # tender extension history (linked tenders)
    tender_items = []
    accepted_tenders = [l.item_id for l in links if l.item_type == "tender" and l.status == "accepted"]
    for tid in accepted_tenders:
        t = tenders.get(tid)
        if t is None:
            continue
        detail = db.loads(t.detail, {}) or {}
        rows = sorted([c for c in corr if c.tender_id == tid and c.corr_type == "Date"], key=lambda c: c.corr_no)
        others = sorted([c for c in corr if c.tender_id == tid and c.corr_type != "Date"], key=lambda c: c.published_at or "")
        chain = []
        prev_due = None
        original_due = None
        for c in rows:
            cd = db.loads(c.critical_dates, {}) or {}
            due = cd.get("bid_submission_end_at")
            if c.corr_no == 0:
                original_due = due
                prev_due = due
                continue
            delta = (to_date(due) - to_date(prev_due)).days if due and prev_due else None
            chain.append({"corr_no": c.corr_no, "title": c.title, "description": c.description,
                          "published_at": c.published_at, "doc_name": c.doc_name, "old_due": prev_due, "new_due": due,
                          "delta_days": delta, "opening": cd.get("bid_opening_at")})
            prev_due = due
        current_due = detail.get("bid_submission_end_at") or t.closing_at
        if original_due is None and not chain:
            original_due = current_due
        slip = (to_date(current_due) - to_date(original_due)).days if current_due and original_due else 0
        stage, kind = tender_stage(t.title or "")
        tc = classify_tender(t.title, detail, project_mode_hint=project.mode)
        tender_items.append({
            "tender_id": tid, "title": t.title, "ref_no": t.ref_no, "kind": kind, "status": t.status,
            "contract_kind": tc["kind"], "mode": tc["mode"], "project_mode": tc["project_mode"],
            "mode_label": tc["mode_label"],
            "published_at": t.published_at, "original_due": original_due, "current_due": current_due,
            "opening_at": t.opening_at, "slip_days": slip,
            # an extension moves the deadline later; a corrigendum that only changes the time or brings it forward is not one
            "extensions": [c for c in chain if (c["delta_days"] or 0) > 0],
            "chain": chain, "other_corrigenda": [{"corr_no": c.corr_no, "title": c.title, "published_at": c.published_at,
                                                  "doc_name": c.doc_name} for c in others],
            "tender_value": detail.get("tender_value"), "emd": detail.get("emd"),
            "estimated_cost": detail.get("estimated_cost"), "estimated_cost_basis": detail.get("estimated_cost_basis"),
            "period_days": detail.get("period_days"), "form_of_contract": detail.get("form_of_contract"),
            "bid_validity_days": detail.get("bid_validity_days"), "first_seen_at": t.first_seen_at,
            "last_seen_at": t.last_seen_at, "snapshot": tender_snap.get(tid),
            "history_snapshot": corr_snap.get(f"{tid}#Date"),
        })
    tender_items.sort(key=lambda x: x["published_at"] or "")

    titles = item_titles(engine)
    review = []
    rejected = []
    for l in sorted(links, key=lambda l: -l.score):
        url = None
        if l.item_type == "document" and l.item_id in docs:
            url = docs[l.item_id].url
        entry = {"item_type": l.item_type, "item_id": l.item_id, "score": l.score,
                 "reasons": db.loads(l.reasons, []), "title": titles.get((l.item_type, l.item_id), ""),
                 "url": url, "linked_by": l.linked_by, "note": l.llm_note,
                 "source": docs[l.item_id].source if l.item_id in docs else "cppp",
                 "date": (docs[l.item_id].published_at if l.item_id in docs else
                          (tenders[l.item_id].published_at if l.item_id in tenders else None))}
        if l.status == "review":
            review.append(entry)
        elif l.status == "rejected":
            rejected.append(entry)
    accepted = [l for l in links if l.status == "accepted"]

    # costs: every figure (lineage), plus derived metrics
    from .costs import cost_summary, overrun_signals
    with engine.connect() as conn:
        cost_rows = [dict(r) for r in conn.execute(select(db.costs).where(db.costs.c.project_id == slug)).mappings().all()]
    for c in cost_rows:
        c["data"] = db.loads(c["data"], {}) or {}
        if c["item_type"] == "tender" and c["item_id"] in tenders:
            t = tenders[c["item_id"]]
            # a consultancy tender's own value is a related figure, never the project's cost (costs.cost_summary)
            c["related_contract"] = classify_tender(t.title, db.loads(t.detail, {}) or {})["kind"] == "consultancy"
        d = docs.get(c["item_id"]) if c["item_type"] == "document" else None
        r = reg.get(c["item_id"]) if c["item_type"] == "registry" else None
        if r is not None:
            c["item_label"] = f"{r.agency} Data Lake: {r.name} ({c['item_id'].split(':', 1)[1]})"[:140]
            c["snapshot"] = fetch_path.get(r.last_snapshot_id) if r.last_snapshot_id else None
            continue
        c["item_label"] = (d.title if d is not None else c["item_id"])[:140]
        c["snapshot"] = (fetch_path.get(d.fetch_id) if d is not None and d.fetch_id else tender_snap.get(c["item_id"]))
    cost_rows.sort(key=lambda c: (c.get("as_of_date") or "", c["cost_kind"], -(c["amount_inr"] or 0)))
    # LLM figures replace rule figures for the same document when the LLM step ran
    llm_cost_items = {c["item_id"] for c in cost_rows if c["extractor"] == "llm"}
    cost_rows = [c for c in cost_rows if not (c["extractor"] == "rule" and c["item_id"] in llm_cost_items)]
    signals = overrun_signals(engine)
    return {
        "project": project.__dict__,
        "stages": stages,
        "tenders": tender_items,
        "review": review,
        "rejected": rejected,
        "rejected_count": len(rejected),
        "accepted_count": len(accepted),
        "accepted_by": {k: sum(1 for l in accepted if l.linked_by == k) for k in ("rule", "llm", "manual")},
        "events_count": len(shown),
        "llm_events": sum(1 for e in shown if e["extractor"] == "llm"),
        "sources": [{"source": s.source, "status": s.status, "detail": s.detail, "checked_at": s.checked_at}
                    for s in statuses],
        "last_crawl": dict(last_crawl._mapping) if last_crawl else None,
        "costs": cost_rows,
        "cost_summary": cost_summary(cost_rows, project),
        "overrun_signals": {"linked": [x for x in signals if x["project_id"] == slug],
                            "dataset_count": len(signals), "dataset_sample": signals[:15]},
    }


def _short(e: dict) -> str:
    t = e["title"]
    if " — " in t and len(t) > 70:
        t = t.split(" — ")[0]
    t = t.replace("Original bid due date (as first published)", "original bid due")
    t = t.replace("Bid submission closes", "bids close").replace("Bid validity ends", "bid validity ends")
    t = t.replace("Planned construction period: ", "construction ").replace("Planned period of work", "period of work")
    t = t.split("; Appointed Date")[0].split(": award")[0]
    return t[:80]


def _stage_status(key: str, events: list[dict]) -> str:
    if not events:
        return "no records"
    kinds = {e["date_kind"] for e in events}
    if key == "tender":
        if any(e["event_type"] == "tender_delisted" for e in events):
            return "bids closed / delisted"
        if any(e["event_type"] in ("bid_due_current",) and not e["superseded"] for e in events):
            return "bidding open"
    if key in ("award", "concession", "construction", "completion") and kinds == {"planned"}:
        return "planned only"
    if "actual" in kinds:
        return "happened"
    if "reported" in kinds:
        return "reported"
    return "planned only"
