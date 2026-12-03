"""Common source interface and event emission."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.engine import Connection, Engine

from .. import db
from ..config import ProjectConfig


@dataclass
class SourceResult:
    status: str  # works | partial | gated | skipped | unreachable | blocked
    detail: str  # raw run detail (kept in the DB / JSON; not shown on the public page)
    counts: dict[str, int] = field(default_factory=dict)
    reason: str | None = None  # short human reason when the source is not fully working, e.g. "captcha-gated"


# The short reasons the UI shows instead of raw probe text.
CAPTCHA = "captcha-gated"
BLOCKED = "blocked by the site"
ROBOTS = "blocked by robots.txt"
TLS = "site certificate error"
NOT_BUILT = "not built yet"
UNREACHABLE = "site unreachable"
MAINTENANCE = "site under maintenance"


def short_reason(status: str | None, detail: str | None) -> str | None:
    """Best short reason for a recorded status when the source did not give one (older rows)."""
    st, d = (status or "").lower(), (detail or "").lower()
    if st == "works":
        return None
    if "under maintenance" in d and st == "partial":
        return MAINTENANCE
    if "robots" in d and ("disallow" in d or "blocked" in d):
        return ROBOTS
    if st == "blocked":
        return BLOCKED
    if "certificate" in d or "tls" in d:
        return TLS
    if st == "gated" or ("captcha" in d and st == "partial"):
        return CAPTCHA
    if st == "skipped":
        return NOT_BUILT
    if st in ("unreachable", "error", "failed"):
        return UNREACHABLE
    return None


@dataclass
class CrawlContext:
    run_id: str
    engine: Engine
    projects: list[ProjectConfig]
    options: dict[str, Any] = field(default_factory=dict)
    new_events: list[dict] = field(default_factory=list)
    changed_events: list[dict] = field(default_factory=list)
    new_costs: list[dict] = field(default_factory=list)
    log: Any = print


class Source(Protocol):
    name: str
    label: str

    def crawl(self, ctx: CrawlContext) -> SourceResult: ...


def event_id(item_type: str, item_id: str, event_type: str, key: str) -> str:
    return hashlib.sha256(f"{item_type}|{item_id}|{event_type}|{key}".encode()).hexdigest()[:32]


_COMPARE = ("stage", "event_date", "date_kind", "title", "source_url", "evidence", "confidence")
_BOOKKEEPING = ("superseded",)


def emit_event(conn: Connection, ctx: CrawlContext | None, *, item_type: str, item_id: str,
               event_type: str, key: str, stage: str, event_date: str | None, date_kind: str,
               title: str, source: str, source_url: str | None, evidence: str | None = None,
               confidence: float = 0.9, extractor: str = "rule", data: dict | None = None,
               replace: bool = False, project_id: str | None = None) -> str:
    """Insert an event with a deterministic id.

    Returns 'new', 'changed' or 'same'. With replace=True an existing event with the
    same id is overwritten when its content differs (used when a richer source such as
    the corrigendum history supersedes a diff-detected event).
    """
    eid = event_id(item_type, item_id, event_type, key)
    row = {
        "id": eid, "project_id": project_id, "item_type": item_type, "item_id": item_id,
        "stage": stage, "event_type": event_type, "event_date": event_date, "date_kind": date_kind,
        "title": title, "source": source, "source_url": source_url,
        "evidence": (evidence or "")[:1500] or None, "confidence": round(float(confidence), 3),
        "linked_by": "rule", "extractor": extractor, "data": db.dumps(data or {}),
        "first_seen_run": ctx.run_id if ctx else None, "created_at": db.now_iso(),
    }
    existing = conn.execute(select(db.events).where(db.events.c.id == eid)).mappings().first()
    if existing is None:
        if project_id is None:
            # inherit the project of an already-linked item so new events land on the timeline
            linked = conn.execute(select(db.links.c.project_id).where(
                db.links.c.item_type == item_type, db.links.c.item_id == item_id,
                db.links.c.status == "accepted")).first()
            if linked:
                row["project_id"] = linked.project_id
        conn.execute(db.events.insert().values(**row))
        if ctx is not None:
            ctx.new_events.append(row)
        return "new"
    old_data = db.loads(existing["data"], {}) or {}
    new_data = data or {}

    def _content(dct):  # bookkeeping keys written by other steps are not content changes
        return {k: v for k, v in dct.items() if k not in _BOOKKEEPING}

    changed = any(existing[c] != row[c] for c in _COMPARE) or _content(old_data) != _content(new_data)
    if replace and changed:
        row["data"] = db.dumps({**new_data, **{k: old_data[k] for k in _BOOKKEEPING if k in old_data}})
        upd = {c: row[c] for c in (*_COMPARE, "data", "extractor")}
        conn.execute(db.events.update().where(db.events.c.id == eid).values(**upd))
        if ctx is not None:
            ctx.changed_events.append({**dict(existing), **upd})
        return "changed"
    return "same"
