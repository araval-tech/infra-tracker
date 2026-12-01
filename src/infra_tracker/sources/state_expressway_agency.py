"""Agency crawlers for state expressways: UPEIDA expressway pages + their Progress Report PDFs + the "Proposed Plans"
list, and single static project pages (HSIIDC's KMP Expressway page).

Every page is fetched without storing, cleaned (navigation, header, footer and contact blocks cut; phone numbers,
e-mail addresses and the personal names next to them removed) and only then written to the raw store
(data/raw/sx_agency/<date>/<sha256>.html) and to `documents` (source sx_agency, kind agency_page | agency_list),
so no web manager's name or number is ever stored. Document rows on a page are classified first; land-acquisition,
plot, khasra and land-record rows are never requested (by URL and by title). Progress Report PDFs that name the
expressway are fetched once each (kind progress_report); a PDF whose text carries a phone number or e-mail is kept
only as its cleaned text.

Pages change slowly: a page read within `page_refresh_days` (config) is not re-read by the daily run.
"""

from __future__ import annotations

import io
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from sqlalchemy import select

from .. import db
from ..http import Blocked, FetchError, RobotsDisallowed
from . import state_expressway_common as sc
from . import state_expressway_parse as sp

PDF_MAX_BYTES = 8_000_000


def _ctx(eng, run_id: str, log=print):
    from .base import CrawlContext
    return CrawlContext(run_id=run_id, engine=eng, projects=[], log=log)


def _recent(eng, key_url: str, days: int) -> bool:
    """The page was read (its document seen) within `days` days."""
    from .docs import doc_id
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with eng.connect() as conn:
        r = conn.execute(select(db.documents.c.last_seen_at).where(
            db.documents.c.id == doc_id(sc.SRC_AGENCY, key_url))).first()
    return bool(r and (r.last_seen_at or "") >= cutoff)


def _held(eng, key: str) -> bool:
    from .docs import doc_id
    with eng.connect() as conn:
        return conn.execute(select(db.documents.c.id).where(db.documents.c.id == doc_id(sc.SRC_AGENCY, key))).first() is not None


def pdf_text(content: bytes, max_pages: int = 20) -> str:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(content))
    return "\n".join((p.extract_text() or "") for p in reader.pages[:max_pages])


def fetch_page(client, eng, url: str, counts: dict) -> tuple[dict | None, str | None]:
    """GET (not stored), clean, store the cleaned copy; returns (parsed page, fetch id)."""
    if sc.is_land_material(url):
        counts["skipped_land"] += 1
        return None, None
    f = client.get(url)
    clean, n = sp.clean_html_for_store(f.text)
    counts["redacted_values"] += n
    stored = client.store_content(str(f.url), clean, status=f.status, content_type="text/html", ext="html", engine=eng)
    page = sp.parse_page(f.text, str(f.url))
    return page, stored.id


def crawl(eng, cfg: dict, *, run_id: str, force: bool = False, log=print) -> dict:
    """Read every configured agency page (and the PDFs / lists they point to) that is due."""
    from .docs import store_document
    st = sc.settings(cfg)
    days = int(st.get("page_refresh_days", 6))
    ctx = _ctx(eng, run_id, log)
    ags = sc.agencies(cfg)
    counts = {"pages": 0, "pages_skipped_recent": 0, "lists": 0, "pdfs": 0, "pdfs_held": 0, "skipped_land": 0,
              "rows": 0, "redacted_values": 0, "errors": 0, "blocked": 0}
    hosts = tuple(sorted({urlsplit(u).netloc for e in sc.expressways(cfg) for u in (e.get("pages") or [])} |
                         {urlsplit((e.get("listed_on") or {}).get("url", "")).netloc for e in sc.expressways(cfg)} - {""}))
    lists_done: set[str] = set()
    with sc.polite_client(sc.SRC_AGENCY, run_id, eng, hosts=hosts, store=False, max_retries=2) as client:
        for e in sc.expressways(cfg):
            ag = ags[e["agency"]]
            if not ag.get("usable"):
                continue
            for url in e.get("pages") or []:
                if not force and _recent(eng, url, days):
                    counts["pages_skipped_recent"] += 1
                    continue
                try:
                    page, fid = fetch_page(client, eng, url, counts)
                except (Blocked, RobotsDisallowed) as exc:
                    counts["blocked"] += 1
                    log(f"[sx/agency] {url}: {exc}")
                    continue
                except FetchError as exc:
                    counts["errors"] += 1
                    log(f"[sx/agency] {url}: {str(exc)[:120]}")
                    continue
                if page is None:
                    continue
                counts["pages"] += 1
                rows = [r for r in page["rows"] if r["kind"] != "land"]
                counts["skipped_land"] += sum(1 for r in page["rows"] if r["kind"] == "land")
                counts["rows"] += len(rows)
                store_document(ctx, source=sc.SRC_AGENCY, kind="agency_page", key=url, url=url,
                               title=page["title"] or e["name"], published_at=None, body=page["text"],
                               meta={"expressway": e["id"], "agency": e["agency"], "rows": rows}, fetch_id=fid)
                for r in rows:
                    if r["kind"] != "progress_report" or not sc.names_expressway(r["subject"], e):
                        continue
                    if sc.is_land_material(r["href"], r["subject"]):
                        counts["skipped_land"] += 1
                        continue
                    if _held(eng, r["href"]) and not force:
                        counts["pdfs_held"] += 1
                        continue
                    try:
                        _fetch_pdf(client, eng, ctx, e, r, counts)
                    except (Blocked, RobotsDisallowed) as exc:
                        counts["blocked"] += 1
                        log(f"[sx/agency] {r['href']}: {exc}")
                    except FetchError as exc:
                        counts["errors"] += 1
                        log(f"[sx/agency] {r['href']}: {str(exc)[:120]}")
            lst = e.get("listed_on")
            if lst and ag.get("usable") and lst["url"] not in lists_done:
                lists_done.add(lst["url"])
                if not force and _recent(eng, lst["url"], days):
                    counts["pages_skipped_recent"] += 1
                    continue
                try:
                    page, fid = fetch_page(client, eng, lst["url"], counts)
                except (Blocked, RobotsDisallowed, FetchError) as exc:
                    counts["errors"] += 1
                    log(f"[sx/agency] {lst['url']}: {str(exc)[:120]}")
                    continue
                if page is None:
                    continue
                counts["lists"] += 1
                rows = [r for r in page["rows"] if r["kind"] != "land"]
                store_document(ctx, source=sc.SRC_AGENCY, kind="agency_list", key=lst["url"], url=lst["url"],
                               title=page["title"], published_at=None, body=page["text"],
                               meta={"agency": e["agency"], "rows": rows}, fetch_id=fid)
    log(f"[sx/agency] {counts}")
    return counts


def _fetch_pdf(client, eng, ctx, e: dict, r: dict, counts: dict) -> None:
    from .docs import store_document
    f = client.get(r["href"], ext="pdf")
    if len(f.content) > PDF_MAX_BYTES or not f.content.startswith(b"%PDF"):
        counts["errors"] += 1
        return
    text = pdf_text(f.content)
    clean, n = sc.redact(text)
    counts["redacted_values"] += n
    if n == 0:
        stored = client.store_content(str(f.url), f.content, status=f.status, content_type="application/pdf", ext="pdf",
                                      engine=eng)
    else:  # contact data inside the PDF: keep only the cleaned text
        stored = client.store_content(str(f.url), clean.encode(), status=f.status, content_type="text/plain", ext="txt",
                                      engine=eng)
    parsed = sp.parse_progress_pdf(clean)
    counts["pdfs"] += 1
    store_document(ctx, source=sc.SRC_AGENCY, kind="progress_report", key=r["href"], url=r["href"],
                   title=r["subject"], published_at=(parsed or {}).get("as_of") or r.get("date"), body=clean,
                   meta={"expressway": e["id"], "agency": e["agency"], "uploaded": r.get("date"),
                         "page_section": r.get("section"), "parsed": parsed}, fetch_id=stored.id)
