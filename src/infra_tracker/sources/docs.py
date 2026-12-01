"""Shared helpers for document-type sources (PIB, Parliament, news, NHAI)."""

from __future__ import annotations

import hashlib

from sqlalchemy import select

from .. import db
from ..costs import emit_cost, extract_costs
from ..extract import extract_events
from .base import CrawlContext, emit_event


def doc_id(source: str, key: str) -> str:
    return hashlib.sha256(f"{source}|{key}".encode()).hexdigest()


def store_document(ctx: CrawlContext, *, source: str, kind: str, key: str, url: str, title: str,
                   published_at: str | None, body: str, meta: dict | None = None,
                   fetch_id: str | None = None) -> tuple[str, str]:
    """Upsert a document and derive rule-based events for every configured project.

    Returns (doc_id, 'new' | 'updated' | 'same').
    """
    did = doc_id(source, key)
    chash = hashlib.sha256(f"{title}\n{body}".encode()).hexdigest()
    now = db.now_iso()
    with ctx.engine.begin() as conn:
        existing = conn.execute(select(db.documents.c.content_hash).where(db.documents.c.id == did)).first()
        if existing is None:
            conn.execute(db.documents.insert().values(
                id=did, source=source, kind=kind, url=url, title=title, published_at=published_at, body=body,
                meta=db.dumps(meta or {}), content_hash=chash, first_seen_at=now, last_seen_at=now, fetch_id=fetch_id))
            state = "new"
        elif existing.content_hash != chash:
            conn.execute(db.documents.update().where(db.documents.c.id == did).values(
                title=title, published_at=published_at, body=body, meta=db.dumps(meta or {}),
                content_hash=chash, last_seen_at=now, fetch_id=fetch_id))
            state = "updated"
        else:
            conn.execute(db.documents.update().where(db.documents.c.id == did).values(last_seen_at=now))
            state = "same"
        if state != "same":
            doc = {"id": did, "source": source, "kind": kind, "url": url, "title": title,
                   "published_at": published_at, "body": body, "meta": meta or {}}
            for project in ctx.projects:
                for ev in extract_events(project, doc):
                    emit_event(conn, ctx, item_type="document", item_id=did, source=source, source_url=url,
                               replace=True, **ev)
                for c in extract_costs(project, doc):
                    emit_cost(conn, ctx, item_type="document", item_id=did, source=source, source_url=url, **c)
    return did, state


def already_have(ctx: CrawlContext, source: str, key: str) -> bool:
    with ctx.engine.connect() as conn:
        return conn.execute(select(db.documents.c.id).where(db.documents.c.id == doc_id(source, key))).first() is not None
