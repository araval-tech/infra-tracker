"""Curated metro facts (config/metro_curated.toml): a fact read by a person from a named source, kept only while
its exact quote is found in the stored copy of that source.

Why: the rule extractors read approval releases and Parliament tables well, but not every official sentence
("...marking the full commissioning of Ahmedabad Metro Phase-II" on a corporation's own page). Instead of leaving a
line stale until an extractor learns the sentence, the fact is written down here with its URL and quote. It then goes
through the same check as every other fact (`metro_extract.verify`: the quote occurs in the stored document and
carries the figure / date stated) and is resolved by the same rules (official before news, newest first). When the
page changes and the quote is gone, the fact stops being shown: a curated fact can go stale, never silently wrong.

    [[doc]]
    url = "https://..."            # a document already stored (any metro source), or one this module may fetch
    source = "corp"                # pib | corp | news: only needed to fetch a document not stored yet (corp may be
                                   # an agency's PDF report: its text is stored, `pages` = how many pages to read)
    title = "..."                  # for a fetched news article
    published = "2026-10-02"       # for a fetched news article
      [[doc.fact]]
      subject = "line:<id>" | "project:<key>" | "system:<key>"
      field = "status"             # a metro_extract.FIELDS name
      value = { text = "operational" }
      quote = "exact words from the document"
      as_of = "2026-01"            # optional
      note = "..."                 # optional

Facts are stored with extractor "curated" (replaced per document; curated facts of a document dropped from the file
are removed). No LLM, and no request for a document that is already stored.
"""

from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path

from sqlalchemy import select

from .. import config
from ..http import Blocked, FetchError, RobotsDisallowed
from . import metro_catalogue as mc
from . import metro_extract as mx
from . import metro_store as ms

CURATED_FILE = Path(os.environ.get("TRACKER_METRO_CURATED_FILE", config.REPO_ROOT / "config" / "metro_curated.toml"))
EXTRACTOR = "curated"
DOC_SOURCES = {"pib": "metro_pib", "corp": "metro_corp", "news": "metro_news"}
CONFIDENCE = 0.9
_DATE = re.compile(r"\d{4}(?:-\d{2}(?:-\d{2})?)?")


def load(path: Path | None = None) -> list[dict]:
    path = path or CURATED_FILE
    if not path.exists():
        return []
    with open(path, "rb") as fh:
        return tomllib.load(fh).get("doc", [])


def validate(docs: list[dict], cat: mc.Catalogue) -> list[str]:
    errs = []
    seen_urls: set[str] = set()
    for d in docs:
        url = d.get("url") or ""
        if not url.startswith("https://"):
            errs.append(f"doc {url!r}: url must be https")
        if url in seen_urls:
            # facts are replaced per document: a second entry for the same URL would silently drop the first's
            errs.append(f"doc {url}: listed twice (put every fact of one document under one [[doc]])")
        seen_urls.add(url)
        if d.get("source") and d["source"] not in DOC_SOURCES:
            errs.append(f"doc {url}: source {d['source']!r} not in {sorted(DOC_SOURCES)}")
        for f in d.get("fact", []):
            where = f"{url} {f.get('subject')}/{f.get('field')}"
            if cat.subject(f.get("subject") or "") is None and not (
                    (f.get("subject") or "").startswith("system:") and f["subject"][7:] in cat.systems):
                errs.append(f"{where}: unknown subject")
            if f.get("field") not in mx.FIELDS:
                errs.append(f"{where}: unknown field")
            v = f.get("value")
            if not isinstance(v, dict) or not v:
                errs.append(f"{where}: value must be a table")
                continue
            if f.get("field") == "status" and v.get("text") not in mx.STATUS_WORDS:
                errs.append(f"{where}: status {v.get('text')!r} not in {mx.STATUS_WORDS}")
            if v.get("date") and not _DATE.fullmatch(str(v["date"])):
                errs.append(f"{where}: date must be YYYY, YYYY-MM or YYYY-MM-DD")
            if len((f.get("quote") or "").strip()) < 8:
                errs.append(f"{where}: a quote of at least 8 characters is required")
    return errs


def find_doc(conn, url: str) -> dict | None:
    """The stored document with this URL (the newest when several sources hold it)."""
    r = conn.execute(select(ms.metro_documents).where(ms.metro_documents.c.url == url)
                     .order_by(ms.metro_documents.c.last_seen_at.desc())).mappings().first()
    return dict(r) if r else None


def fetch_doc(eng, run_id: str | None, entry: dict) -> str | None:
    """Fetch and store a document that is not held yet (polite client: robots.txt, >= 2 s per host). Returns its
    document id, or None when it cannot be read."""
    from . import metro_pib, metro_web
    from .news import article_text
    from .pib import parse_release

    kind = entry.get("source")
    if kind not in DOC_SOURCES:
        return None
    url = entry["url"]
    with ms.client(DOC_SOURCES[kind], run_id, eng) as c:
        try:
            f = c.get(url)
        except (RobotsDisallowed, Blocked, FetchError):
            return None
    title, published = entry.get("title"), entry.get("published")
    if kind == "corp" and ("pdf" in (f.content_type or "") or f.content[:5] == b"%PDF-"):
        # an agency's own report as a PDF (DMRC's EIA, say): its text, the pages the entry names (default the first 60)
        from ..enrich_sources import pdf_text
        body = pdf_text(f.content, max_pages=int(entry.get("pages", 60)))
        if not body or body.startswith("[pdf text extraction failed"):
            return None
        did, _ = ms.store_doc(eng, source=DOC_SOURCES[kind], kind="corp_report", key=url, url=url, title=title or url,
                              published_at=published or ms.db.now_iso()[:10], body=body,
                              meta={"curated": True, "pdf": True}, fetch_id=f.id, sha256=f.sha256)
        return did
    if "html" not in (f.content_type or "html"):
        return None
    if kind == "pib":
        rel = parse_release(f.text)
        body = metro_pib.release_text(f.text) or rel["body"]
        title, published = rel["title"] or title, rel["published_at"] or published
        key, dkind = (re.search(r"PRID=(\d+)", url) or [None, url])[1], mx.kind_of_release(title or "", body)
    elif kind == "news":
        body, key, dkind = article_text(f.text), url, "news"
    else:
        body, key, dkind = metro_web.page_text(f.text), url, "corp_page"
    if not body:
        return None
    did, _ = ms.store_doc(eng, source=DOC_SOURCES[kind], kind=dkind, key=key, url=url, title=title or url,
                          published_at=published or ms.db.now_iso()[:10], body=body,
                          meta={"curated": True}, fetch_id=f.id, sha256=f.sha256)
    return did


def facts_of(entry: dict, doc: dict) -> list[dict]:
    out = []
    for f in entry.get("fact", []):
        out.append({"subject": f["subject"], "field": f["field"], "value": dict(f["value"]),
                    "quote": " ".join(f["quote"].split())[:600], "mapping": "curated", "confidence": CONFIDENCE,
                    "as_of": f.get("as_of"), "note": f.get("note"), "name_as_written": None, "verified": False})
    return mx.finalize(out, doc)


def apply(eng, cat: mc.Catalogue, run_id: str | None = None, *, fetch: bool = True, path: Path | None = None,
          log=print) -> dict:
    """Store the curated facts of every configured document; drop curated facts whose document left the file."""
    docs = load(path)
    stats = {"docs": len(docs), "facts": 0, "verified": 0, "unverified": [], "missing_docs": [], "fetched": 0,
             "removed": 0}
    errs = validate(docs, cat)
    if errs:
        raise ValueError("config/metro_curated.toml: " + "; ".join(errs[:10]))
    kept_docs = set()
    for entry in docs:
        with eng.connect() as conn:
            doc = find_doc(conn, entry["url"])
        if doc is None and fetch and fetch_doc(eng, run_id, entry):
            stats["fetched"] += 1
            with eng.connect() as conn:
                doc = find_doc(conn, entry["url"])
        if doc is None:
            stats["missing_docs"].append(entry["url"])
            continue
        kept_docs.add(doc["id"])
        facts = facts_of(entry, doc)
        with eng.begin() as conn:
            ms.replace_doc_facts(conn, doc, EXTRACTOR, facts, run_id)
        stats["facts"] += len(facts)
        stats["verified"] += sum(1 for f in facts if f["verified"])
        stats["unverified"] += [f"{entry['url']} {f['subject']}/{f['field']}" for f in facts if not f["verified"]]
    with eng.begin() as conn:
        stale = [r.id for r in conn.execute(select(ms.metro_facts.c.id, ms.metro_facts.c.doc_id).where(
            ms.metro_facts.c.extractor == EXTRACTOR)).fetchall() if r.doc_id not in kept_docs]
        for fid in stale:
            conn.execute(ms.metro_facts.delete().where(ms.metro_facts.c.id == fid))
        stats["removed"] = len(stale)
    if stats["unverified"] or stats["missing_docs"]:
        log(f"[metro_curated] not shown: {len(stats['unverified'])} facts whose quote is not in the stored source, "
            f"{len(stats['missing_docs'])} documents not held")
    return stats
