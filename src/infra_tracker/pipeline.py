"""Crawl orchestration and the link step."""

from __future__ import annotations

import time
import uuid

from sqlalchemy import select

from sqlalchemy import func

from . import db, linking
from .config import ProjectConfig, load_projects
from .http import Blocked, RobotsDisallowed
from .sources import get_sources
from .sources.base import BLOCKED, ROBOTS, UNREACHABLE, CrawlContext, SourceResult, short_reason


def start_run(engine, command: str) -> str:
    run_id = time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
    with engine.begin() as conn:
        conn.execute(db.runs.insert().values(id=run_id, command=command, started_at=db.now_iso()))
    return run_id


def finish_run(engine, run_id: str, stats: dict) -> None:
    with engine.begin() as conn:
        conn.execute(db.runs.update().where(db.runs.c.id == run_id).values(finished_at=db.now_iso(),
                                                                             stats=db.dumps(stats)))


def sync_projects(engine, projects: list[ProjectConfig]) -> None:
    with engine.begin() as conn:
        for p in projects:
            db.upsert(conn, db.projects, {
                "id": p.slug, "name": p.name, "state": p.state, "agency": p.agency,
                "nh_numbers": db.dumps(p.nh_numbers), "aliases": db.dumps(p.aliases),
                "chainage_design": db.dumps(p.chainage_design), "chainage_existing": db.dumps(p.chainage_existing),
                "length_km": p.length_km, "config": db.dumps(p.__dict__), "updated_at": db.now_iso(),
            }, ["id"], ["name", "state", "agency", "nh_numbers", "aliases", "chainage_design",
                        "chainage_existing", "length_km", "config", "updated_at"])


def crawl(engine, source_names: list[str] | None, options: dict, log=print) -> tuple[CrawlContext, dict]:
    projects = load_projects()
    sync_projects(engine, projects)
    run_id = start_run(engine, "crawl")
    ctx = CrawlContext(run_id=run_id, engine=engine, projects=projects, options=options, log=log)
    results: dict[str, dict] = {}
    for src in get_sources(source_names):
        t0 = time.monotonic()
        log(f"== {src.name}: {src.label}")
        try:
            res = src.crawl(ctx)
        except RobotsDisallowed as exc:
            res = SourceResult("blocked", str(exc), {}, reason=ROBOTS)
        except Blocked as exc:  # the site refused us: recorded as blocked, never retried with other headers
            res = SourceResult("blocked", str(exc), {}, reason=BLOCKED)
        except Exception as exc:  # one broken source must not stop the others
            res = SourceResult("error", f"{type(exc).__name__}: {exc}", {}, reason=UNREACHABLE)
        elapsed = round(time.monotonic() - t0, 1)
        reason = res.reason if res.reason is not None else short_reason(res.status, res.detail)
        results[src.name] = {"status": res.status, "detail": res.detail, "counts": res.counts, "seconds": elapsed,
                             "reason": reason}
        with engine.begin() as conn:
            db.set_source_status(conn, src.name, res.status, res.detail)
        log(f"   -> {res.status} in {elapsed}s: {res.detail}")
    stats = {"sources": results, "new_events": len(ctx.new_events), "changed_events": len(ctx.changed_events)}
    finish_run(engine, run_id, stats)
    return ctx, stats


# ---------------------------------------------------------------------------
# source status: last run + cumulative state
# ---------------------------------------------------------------------------

DOC_SOURCES = ("pib", "sansad", "news", "nhai")


def source_overview(conn) -> list[dict]:
    """Every recorded source with its last run *and* what the tracker holds from it.

    `source_status` only says how the last run went (e.g. PIB "8 matched, 0 fetched" when nothing was new);
    this adds the cumulative state: records held, the last successful fetch, and the last run's counts and
    short human reason (from `runs.stats`, falling back to one derived from the recorded status)."""
    rows = conn.execute(select(db.source_status)).fetchall()
    held_docs = dict(conn.execute(select(db.documents.c.source, func.count()).group_by(db.documents.c.source)).fetchall())
    held_tenders = dict(conn.execute(select(db.tenders.c.source, func.count()).group_by(db.tenders.c.source)).fetchall())
    live_tenders = dict(conn.execute(select(db.tenders.c.source, func.count()).where(db.tenders.c.status == "live")
                                     .group_by(db.tenders.c.source)).fetchall())
    corr_tenders = conn.execute(select(func.count(func.distinct(db.corrigenda.c.tender_id)))).scalar() or 0
    last_ok = dict(conn.execute(select(db.fetches.c.source, func.max(db.fetches.c.fetched_at))
                                .where(db.fetches.c.status >= 200, db.fetches.c.status < 300)
                                .group_by(db.fetches.c.source)).fetchall())
    last_run: dict[str, dict] = {}
    for r in conn.execute(select(db.runs.c.finished_at, db.runs.c.stats).where(
            db.runs.c.command == "crawl", db.runs.c.finished_at.is_not(None))
            .order_by(db.runs.c.finished_at.desc())).fetchall():
        for name, res in ((db.loads(r.stats, {}) or {}).get("sources") or {}).items():
            last_run.setdefault(name, {**res, "finished_at": r.finished_at})
    out = []
    for r in rows:
        run = last_run.get(r.source, {})
        if r.source == "cppp":
            held = {"tenders": held_tenders.get("cppp", 0), "live_tenders": live_tenders.get("cppp", 0),
                    "tenders_with_corrigendum_history": corr_tenders}
        elif r.source == "nhai_dl":
            held = {"registry_projects": conn.execute(select(func.count()).select_from(db.registry_projects)
                                                      .where(db.registry_projects.c.present.is_(True),
                                                             db.registry_projects.c.agency.in_(("NHAI", "MoRTH", "NHIDCL")))
                                                      ).scalar() or 0,
                    "snapshots": conn.execute(select(func.count()).select_from(db.registry_snapshots)
                                              .where(db.registry_snapshots.c.status != "error")).scalar() or 0}
        elif r.source in DOC_SOURCES or held_docs.get(r.source):
            held = {"documents": held_docs.get(r.source, 0)}
        else:
            held = {}
        reason = run.get("reason") if run.get("status") == r.status and "reason" in run else short_reason(r.status, r.detail)
        out.append({"source": r.source, "status": r.status, "reason": reason, "detail": r.detail,
                    "checked_at": r.checked_at, "held": held, "last_success_at": last_ok.get(r.source),
                    "last_run": {"counts": run.get("counts") or {}, "seconds": run.get("seconds"),
                                 "finished_at": run.get("finished_at")} if run else None})
    return out


# ---------------------------------------------------------------------------
# linking
# ---------------------------------------------------------------------------

def _tender_text(row) -> tuple[str, str]:
    detail = db.loads(row.detail, {}) or {}
    text = " ".join(filter(None, [row.title, row.ref_no, detail.get("work_description"), detail.get("location")]))
    return text, row.ref_no or ""


def candidate_items(engine):
    """Yield (item_type, item_id, text, ref_no, source, kind, title, url)."""
    with engine.connect() as conn:
        for r in conn.execute(select(db.tenders)).fetchall():
            text, ref = _tender_text(r)
            yield "tender", r.tender_id, text, ref, r.source, "tender", r.title, None
        for d in conn.execute(select(db.documents)).fetchall():
            yield "document", d.id, f"{d.title or ''}\n{d.body or ''}", "", d.source, d.kind, d.title, d.url


def link_all(engine, projects: list[ProjectConfig] | None = None, llm=None, log=print) -> dict:
    projects = projects or load_projects()
    sync_projects(engine, projects)
    stats = {"candidates": 0, "accepted": 0, "review": 0, "rejected": 0, "events_linked": 0, "llm_decisions": 0}
    items = list(candidate_items(engine))
    with engine.begin() as conn:
        existing = {r.id: r for r in conn.execute(select(db.links)).fetchall()}
        for p in projects:
            for item_type, item_id, text, ref, source, kind, title, url in items:
                agency_hint = "NHAI" if source == "cppp" else ""
                sc = linking.score_text(p, text, agency_hint=agency_hint, ref_no=ref)
                if not sc.is_candidate:
                    continue
                stats["candidates"] += 1
                lid = f"{p.slug}#{item_type}#{item_id}"
                prev = existing.get(lid)
                status, linked_by, note = sc.status, "rule", None
                if prev is not None and prev.linked_by in ("manual", "llm"):
                    status, linked_by, note = prev.status, prev.linked_by, prev.llm_note  # keep human/LLM verdicts
                db.upsert(conn, db.links, {
                    "id": lid, "project_id": p.slug, "item_type": item_type, "item_id": item_id,
                    "score": sc.score, "reasons": db.dumps(sc.reasons), "status": status,
                    "linked_by": linked_by, "llm_note": note, "updated_at": db.now_iso(),
                }, ["id"], ["score", "reasons", "status", "linked_by", "llm_note", "updated_at"])

    # registry records (NHAI Data Lake) named in each project's `registry_ids`: links + their cost figures
    from .registry import link_projects
    with engine.begin() as conn:
        reg = link_projects(conn, projects)
    stats["registry_links"] = {k: v for k, v in reg.items() if v}

    if llm is not None:
        stats["llm_decisions"] = llm.decide_review_queue(engine, projects, log=log)
        llm.extract_accepted(engine, projects, log=log)

    from .costs import derive_tender_costs
    cost_stats = derive_tender_costs(engine)
    stats["tender_costs"] = {k: v for k, v in cost_stats.items() if k != "calibration_groups"}
    stats["emd_calibration"] = cost_stats.get("calibration_groups", {})

    with engine.begin() as conn:
        rows = conn.execute(select(db.links)).fetchall()
        for p in projects:
            for r in rows:
                if r.project_id != p.slug:
                    continue
                stats[r.status] = stats.get(r.status, 0) + 1
        # assign events of accepted items to the project; detach events of non-accepted items
        accepted_rows = {(r.item_type, r.item_id): r for r in rows if r.status == "accepted"}
        accepted = {k: r.project_id for k, r in accepted_rows.items()}
        for ev in conn.execute(select(db.events.c.id, db.events.c.item_type, db.events.c.item_id,
                                      db.events.c.project_id, db.events.c.data, db.events.c.linked_by,
                                      db.events.c.extractor)).fetchall():
            pid = accepted.get((ev.item_type, ev.item_id))
            hint = (db.loads(ev.data, {}) or {}).get("project_hint")
            if pid and hint and hint != pid:
                pid = None
            link_row = accepted_rows.get((ev.item_type, ev.item_id))
            linked_by = "llm" if ev.extractor == "llm" else (link_row.linked_by if link_row else "rule")
            if ev.project_id != pid or (pid and ev.linked_by != linked_by):
                conn.execute(db.events.update().where(db.events.c.id == ev.id).values(project_id=pid, linked_by=linked_by))
            if pid:
                stats["events_linked"] += 1
        # same for cost figures
        stats["costs_linked"] = 0
        for c in conn.execute(select(db.costs.c.id, db.costs.c.item_type, db.costs.c.item_id, db.costs.c.project_id,
                                     db.costs.c.data, db.costs.c.extractor, db.costs.c.linked_by)).fetchall():
            pid = accepted.get((c.item_type, c.item_id))
            hint = (db.loads(c.data, {}) or {}).get("project_hint")
            if pid and hint and hint != pid:
                pid = None
            link_row = accepted_rows.get((c.item_type, c.item_id))
            linked_by = "llm" if c.extractor == "llm" else (link_row.linked_by if link_row else "rule")
            if c.project_id != pid or (pid and c.linked_by != linked_by):
                conn.execute(db.costs.update().where(db.costs.c.id == c.id).values(project_id=pid, linked_by=linked_by))
            if pid:
                stats["costs_linked"] += 1
    # one row per figure: duplicate copies of a release are folded into one (data.copies); whole rupees
    from .costs import dedupe_costs
    stats["cost_dedupe"] = dedupe_costs(engine)
    return stats


def reextract(engine, projects: list[ProjectConfig] | None = None) -> dict:
    """Re-run rule-based extraction over stored documents (offline). Use after changing rules.

    Rule events of documents are derived data: they are deleted and re-emitted. Tender events,
    diff/corrigendum events, LLM events and links are untouched; run `link` afterwards."""
    from .extract import extract_events
    from .sources.base import CrawlContext, emit_event

    projects = projects or load_projects()
    ctx = CrawlContext(run_id="reextract-" + time.strftime("%Y%m%dT%H%M%S"), engine=engine, projects=projects)
    with engine.begin() as conn:
        before = conn.execute(select(db.events.c.id).where(db.events.c.item_type == "document",
                                                           db.events.c.extractor == "rule")).fetchall()
        conn.execute(db.events.delete().where(db.events.c.item_type == "document", db.events.c.extractor == "rule"))
        for d in conn.execute(select(db.documents)).fetchall():
            doc = {"id": d.id, "source": d.source, "kind": d.kind, "url": d.url, "title": d.title,
                   "published_at": d.published_at, "body": d.body, "meta": db.loads(d.meta, {})}
            for p in projects:
                for ev in extract_events(p, doc):
                    emit_event(conn, ctx, item_type="document", item_id=d.id, source=d.source, source_url=d.url,
                               replace=True, **ev)
    from .costs import emit_cost, extract_costs
    with engine.begin() as conn:
        conn.execute(db.costs.delete().where(db.costs.c.item_type == "document", db.costs.c.extractor == "rule"))
        for d in conn.execute(select(db.documents)).fetchall():
            doc = {"id": d.id, "source": d.source, "kind": d.kind, "url": d.url, "title": d.title,
                   "published_at": d.published_at, "body": d.body, "meta": db.loads(d.meta, {})}
            for p in projects:
                for c in extract_costs(p, doc):
                    emit_cost(conn, ctx, item_type="document", item_id=d.id, source=d.source, source_url=d.url, **c)
    old_ids = {r.id for r in before}
    new_ids = {e["id"] for e in ctx.new_events}
    return {"before": len(old_ids), "after": len(new_ids), "added": len(new_ids - old_ids),
            "removed": len(old_ids - new_ids), "document_costs": len(ctx.new_costs)}


def set_manual(engine, project_slug: str, item_type: str, item_id: str, status: str) -> bool:
    lid = f"{project_slug}#{item_type}#{item_id}"
    with engine.begin() as conn:
        res = conn.execute(db.links.update().where(db.links.c.id == lid).values(
            status=status, linked_by="manual", updated_at=db.now_iso()))
        return res.rowcount > 0
