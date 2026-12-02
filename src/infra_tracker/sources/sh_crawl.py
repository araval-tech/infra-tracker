"""Crawlers for the state & city roads layers. Nothing raw is kept: every response is parsed first and only the cleaned
excerpt the facts are read from (whitelisted record fields, table rows with land columns dropped, key-date lines) is
written to the raw store and to `documents`, so lender staff names, officers' contacts and land tables never reach
the database.

  wb       World Bank projects API (one request for every Indian project; the configured ones are kept) and, per
           configured programme, the documents API: the latest Implementation Status & Results Report and the latest
           restructuring paper, read from their text versions (documents.worldbank.org) -> key-date / disbursement /
           closing-extension lines only. Source sh_wb.
  adb      ADB's IATI activity file (weekly; every Indian activity; configured projects kept, other road activities
           listed as candidates) and each configured project's page (data sheet rows + document titles; documents are
           never opened). A bot-challenge page is recorded as blocked and never passed. Source sh_adb.
  agency   the configured agency pages (config [[page]]): KSHIP package tables, the HSRDC 'All Works' PDF (linked from
           its Projects page), Jharkhand RCD tables; city agencies' pages for the city_road layer. Source sh_agency.

Everything is re-read at most once per settings.page_refresh_days (daily runs skip what is fresh).
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlsplit

from sqlalchemy import select

from .. import db
from ..http import Blocked, FetchError, RobotsDisallowed
from . import sh_common as hc
from . import sh_parse as sp

PDF_MAX_BYTES = 12_000_000
IATI_MAX_BYTES = 80_000_000


def _ctx(eng, run_id: str, log=print):
    from .base import CrawlContext
    return CrawlContext(run_id=run_id, engine=eng, projects=[], log=log)


def _fresh(eng, source: str, key: str, days: int) -> bool:
    from .docs import doc_id
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with eng.connect() as conn:
        r = conn.execute(select(db.documents.c.last_seen_at).where(db.documents.c.id == doc_id(source, key))).first()
    return bool(r and (r.last_seen_at or "") >= cutoff)


def _held(eng, source: str, key: str) -> bool:
    from .docs import doc_id
    with eng.connect() as conn:
        return conn.execute(select(db.documents.c.id).where(db.documents.c.id == doc_id(source, key))).first() is not None


def _store(client, eng, ctx, *, source, kind, key, url, title, published_at, body, meta) -> str:
    """Write the cleaned excerpt to the raw store (fetches row) and upsert the document; returns the state."""
    from .docs import store_document
    clean, n = hc.redact(body or "")
    meta = hc.redact_obj(meta or {})  # parsed rows carry their table row as a quote: contacts cut there too
    stored = client.store_content(url, clean.encode(), status=200, content_type="text/plain", ext="txt", engine=eng)
    _, state = store_document(ctx, source=source, kind=kind, key=key, url=url, title=title, published_at=published_at,
                              body=clean, meta={**meta, "redacted_values": n}, fetch_id=stored.id)
    return state


# ---------------------------------------------------------------------------
# World Bank
# ---------------------------------------------------------------------------

WB_FL = ",".join(sp.WB_FIELDS)


def crawl_wb(eng, cfg: dict, *, run_id: str, force: bool = False, log=print) -> dict:
    st = hc.settings(cfg)
    days = int(st.get("page_refresh_days", 6))
    progs = [p for p in hc.programmes(cfg) if p.get("wb")]
    counts = {"programmes": len(progs), "records": 0, "docs_listed": 0, "texts": 0, "skipped_fresh": 0, "new_docs": 0,
              "errors": 0}
    if not progs:
        return counts
    ctx = _ctx(eng, run_id, log)
    api, docs_api = st.get("wb_projects_api"), st.get("wb_docs_api")
    hosts = ("search.worldbank.org", "documents.worldbank.org", "documents1.worldbank.org")
    with hc.polite_client(hc.SRC_WB, run_id, eng, hosts=hosts, store=False, max_retries=2, timeout=90) as client:
        key_all = "wb:projects:IN"
        if force or not all(_fresh(eng, hc.SRC_WB, f"wb:project:{p['wb']}", days) for p in progs):
            url = f"{api}?format=json&countrycode_exact=IN&rows=1000&os=0&fl={WB_FL}"
            f = client.get(url, ext="json")
            payload = json.loads(f.content)
            recs = {pid: hc.scrub_record(r, sp.WB_FIELDS) for pid, r in (payload.get("projects") or {}).items()}
            counts["records"] = len(recs)
            for p in progs:
                r = recs.get(p["wb"])
                if not r:
                    counts["errors"] += 1
                    log(f"[sh/wb] {p['wb']} not in the projects API answer")
                    continue
                purl = f"https://projects.worldbank.org/en/projects-operations/project-detail/{p['wb']}"
                state = _store(client, eng, ctx, source=hc.SRC_WB, kind="wb_project", key=f"wb:project:{p['wb']}",
                               url=purl, title=r.get("project_name") or p["name"], published_at=None,
                               body=sp.wb_record_text(r), meta={"programme": p["id"], "agency": p["agency"],
                                                                "record": r, "api": key_all})
                counts["new_docs"] += state == "new"
            cands = _wb_candidates(payload, {p["wb"] for p in progs})
            with eng.begin() as conn:
                hc.set_state(conn, "wb_candidates", cands)
        else:
            counts["skipped_fresh"] += len(progs)
        for p in progs:
            lkey = f"wb:docs:{p['wb']}"
            if not force and _fresh(eng, hc.SRC_WB, lkey, days):
                counts["skipped_fresh"] += 1
                continue
            try:
                f = client.get(f"{docs_api}?format=json&proid={p['wb']}&rows=100&fl=docdt,docty,display_title,txturl,repnb",
                               ext="json")
                docs = [d for d in (json.loads(f.content).get("documents") or {}).values() if isinstance(d, dict)]
            except (FetchError, ValueError) as exc:
                counts["errors"] += 1
                log(f"[sh/wb] docs {p['wb']}: {str(exc)[:120]}")
                continue
            counts["docs_listed"] += len(docs)
            picks = _wb_pick(docs)
            listing = "\n".join(f"{(d.get('docdt') or '')[:10]} | {d.get('docty')} | {' '.join((d.get('display_title') or '').split())}"
                                for d in sorted(docs, key=lambda d: d.get("docdt") or "", reverse=True)[:60])
            _store(client, eng, ctx, source=hc.SRC_WB, kind="wb_doc_list", key=lkey,
                   url=f"https://projects.worldbank.org/en/projects-operations/document-detail/{p['wb']}",
                   title=f"{p['name']}: World Bank documents", published_at=None, body=listing,
                   meta={"programme": p["id"], "agency": p["agency"], "n": len(docs)})
            for d in picks:
                turl = (d.get("txturl") or "").replace("http://", "https://")
                if not turl or (not force and _held(eng, hc.SRC_WB, turl)):
                    continue
                try:
                    tf = client.get(turl, ext="txt")
                except (FetchError, RobotsDisallowed) as exc:
                    counts["errors"] += 1
                    log(f"[sh/wb] {turl}: {str(exc)[:120]}")
                    continue
                text = tf.content.decode("utf-8", "replace")
                docdt = (d.get("docdt") or "")[:10] or None
                excerpt = sp.wb_excerpt(text)
                kind = "wb_isr" if "Implementation Status" in (d.get("docty") or "") else \
                    "wb_icr" if "Completion" in (d.get("docty") or "") else "wb_restructuring"
                state = _store(client, eng, ctx, source=hc.SRC_WB, kind=kind, key=turl, url=turl,
                               title=" ".join((d.get("display_title") or "").split()), published_at=docdt, body=excerpt,
                               meta={"programme": p["id"], "agency": p["agency"], "docty": d.get("docty"),
                                     "facts": sp.wb_doc_facts(text, d.get("docty") or "", docdt)})
                counts["texts"] += 1
                counts["new_docs"] += state == "new"
    log(f"[sh/wb] {counts}")
    return counts


def _wb_pick(docs: list[dict]) -> list[dict]:
    """The latest ISR, the latest restructuring paper and the completion report (if any)."""
    out = []
    by = sorted(docs, key=lambda d: d.get("docdt") or "", reverse=True)
    for pat in (r"Implementation Status", r"Restructuring", r"Implementation Completion"):
        d = next((d for d in by if re.search(pat, f"{d.get('docty')} {d.get('display_title')}", re.I) and d.get("txturl")), None)
        if d:
            out.append(d)
    return out


_ROAD_TITLE = re.compile(r"road|highway|corridor|connectivity|bridge|transport", re.I)
_NOT_STATE = re.compile(r"rural|pmgsy|national\s+highway|grand\s+trunk|freight|railway|metro|urban\s+transport|"
                        r"bus|safety|logistics|ports?\b|inland|aviation|lucknow-muzaffarpur", re.I)


def _wb_candidates(payload: dict, have: set[str]) -> list[dict]:
    out = []
    for pid, r in (payload.get("projects") or {}).items():
        name = r.get("project_name") or ""
        if pid in have or not _ROAD_TITLE.search(name) or _NOT_STATE.search(name):
            continue
        st = (r.get("projectstatusdisplay") or r.get("status") or "")
        if st.lower() == "dropped":
            continue
        out.append({"id": pid, "name": name, "status": st, "approved": (r.get("boardapprovaldate") or "")[:10]})
    return sorted(out, key=lambda c: c["approved"] or "")


# ---------------------------------------------------------------------------
# ADB
# ---------------------------------------------------------------------------

def crawl_adb(eng, cfg: dict, *, run_id: str, force: bool = False, log=print) -> dict:
    st = hc.settings(cfg)
    days = int(st.get("page_refresh_days", 6))
    progs = [p for p in hc.programmes(cfg) if p.get("adb")]
    counts = {"programmes": len(progs), "iati_activities": 0, "pages": 0, "skipped_fresh": 0, "new_docs": 0, "errors": 0,
              "blocked": 0}
    if not progs:
        return counts
    ctx = _ctx(eng, run_id, log)
    with hc.polite_client(hc.SRC_ADB, run_id, eng, hosts=("www.adb.org",), store=False, max_retries=1, timeout=180) as client:
        iati_url = st.get("adb_iati")
        if force or not all(_fresh(eng, hc.SRC_ADB, f"adb:iati:{p['adb']}", days) for p in progs):
            try:
                f = client.get(iati_url, ext="xml")
                if len(f.content) > IATI_MAX_BYTES:
                    raise FetchError(f"IATI file {len(f.content)} bytes")
                text = f.content.decode("utf-8", "replace")
                if hc.is_challenge(text):
                    raise Blocked("bot challenge on the IATI file")
                acts = sp.iati_activities(text)
                counts["iati_activities"] = len(acts)
                for p in progs:
                    a = acts.get(p["adb"])
                    if not a:
                        log(f"[sh/adb] {p['adb']} not in the IATI file")
                        continue
                    state = _store(client, eng, ctx, source=hc.SRC_ADB, kind="adb_iati", key=f"adb:iati:{p['adb']}",
                                   url=iati_url, title=a.get("title") or p["name"], published_at=None, body=sp.iati_text(a),
                                   meta={"programme": p["id"], "agency": p["agency"], "activity": a})
                    counts["new_docs"] += state == "new"
                with eng.begin() as conn:
                    hc.set_state(conn, "adb_candidates", _adb_candidates(acts, {p["adb"] for p in progs}))
            except (Blocked, RobotsDisallowed) as exc:
                counts["blocked"] += 1
                log(f"[sh/adb] IATI: {exc}")
            except (FetchError, ValueError) as exc:
                counts["errors"] += 1
                log(f"[sh/adb] IATI: {str(exc)[:160]}")
        else:
            counts["skipped_fresh"] += 1
        tmpl = st.get("adb_project")
        for p in progs:
            url = tmpl.format(id=p["adb"])
            if not force and _fresh(eng, hc.SRC_ADB, url, days):
                counts["skipped_fresh"] += 1
                continue
            try:
                f = client.get(url, ok_statuses=(200,))
            except (Blocked, RobotsDisallowed) as exc:
                counts["blocked"] += 1
                log(f"[sh/adb] {url}: {exc}")
                if counts["blocked"] >= 3:
                    break  # the host is gating us today: stop, never retry around it
                continue
            except FetchError as exc:
                counts["errors"] += 1
                log(f"[sh/adb] {url}: {str(exc)[:120]}")
                continue
            if hc.is_challenge(f.text):
                counts["blocked"] += 1
                log(f"[sh/adb] {url}: bot challenge; stopping the ADB pages for today")
                break
            page = sp.adb_page(f.text)
            counts["pages"] += 1
            state = _store(client, eng, ctx, source=hc.SRC_ADB, kind="adb_page", key=url, url=str(f.url),
                           title=page.get("title") or p["name"], published_at=None, body=page["text"],
                           meta={"programme": p["id"], "agency": p["agency"],
                                 "page": {k: v for k, v in page.items() if k != "text"}})
            counts["new_docs"] += state == "new"
    log(f"[sh/adb] {counts}")
    return counts


def crawl_lender_documents(eng, cfg: dict, *, run_id: str, log=print) -> dict:
    """Fetch each PDF of config/sh_lender_documents.toml once (again only when its quotes change), look for every quote
    on the configured pages and store the ones found, nothing else of the document."""
    docs = hc.lender_documents(cfg)
    counts = {"documents": len(docs), "fetched": 0, "held": 0, "quotes": 0, "quotes_missing": 0, "new_docs": 0,
              "errors": 0, "blocked": 0}
    todo = [(d, hc.lender_quotes(d)) for d in docs]
    todo = [(d, q, f"{d['url']}#{_quotes_sha(q)}") for d, q in todo]
    counts["held"] = sum(_held(eng, hc.SRC_ADB, key) for _, _, key in todo)
    todo = [t for t in todo if not _held(eng, hc.SRC_ADB, t[2])]
    if not todo:
        return counts
    ctx = _ctx(eng, run_id, log)
    with hc.polite_client(hc.SRC_ADB, run_id, eng, hosts=("www.adb.org",), store=False, max_retries=1, timeout=180) as client:
        for d, quotes, key in todo:
            try:
                f = client.get(d["url"], ext="pdf", ok_statuses=(200,))
                if len(f.content) > PDF_MAX_BYTES or not f.content.startswith(b"%PDF"):
                    raise FetchError(f"not a PDF, or {len(f.content)} bytes")
                text = pdf_page_text(f.content, d["pages"])
            except (Blocked, RobotsDisallowed) as exc:
                counts["blocked"] += 1
                log(f"[sh/adb] {d['url']}: {exc}")
                break  # the host is gating us today: stop, never retry around it
            except Exception as exc:  # noqa: BLE001 - one unreadable PDF must not stop the others
                counts["errors"] += 1
                log(f"[sh/adb] {d['url']}: {str(exc)[:120]}")
                continue
            counts["fetched"] += 1
            found = [q for q in quotes if hc.quote_in(q, text)]
            for q in quotes:
                if q not in found:
                    log(f"[sh/adb] {d['programme']}: quote not found: {q[:90]}")
            counts["quotes"] += len(found)
            counts["quotes_missing"] += len(quotes) - len(found)
            if not found:
                continue
            state = _store(client, eng, ctx, source=hc.SRC_ADB, kind="adb_document", key=key, url=d["url"], title=d["title"],
                           published_at=None, body="\n".join(found),
                           meta={"programme": d["programme"], "document": d["url"], "published": d["published"]})
            counts["new_docs"] += state == "new"
    log(f"[sh/adb documents] {counts}")
    return counts


def _quotes_sha(quotes: list[str]) -> str:
    return hashlib.sha256("\n".join(quotes).encode()).hexdigest()[:12]


def pdf_page_text(content: bytes, pages: list[int]) -> str:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        return "\n".join(pdf.pages[n - 1].extract_text() or "" for n in pages if 0 < n <= len(pdf.pages))


def _adb_candidates(acts: dict, have: set[str]) -> list[dict]:
    out = []
    for num_, a in acts.items():
        t = a.get("title") or ""
        if num_ in have or not _ROAD_TITLE.search(t) or _NOT_STATE.search(t) or a.get("status") == "cancelled":
            continue
        out.append({"id": num_, "name": t, "status": a.get("status"), "dates": a.get("dates")})
    return sorted(out, key=lambda c: c["id"])


# ---------------------------------------------------------------------------
# agency pages
# ---------------------------------------------------------------------------

def crawl_agency(eng, cfg: dict, *, run_id: str, force: bool = False, log=print, layer: str = hc.SH) -> dict:
    from . import sh_agency_parsers as ap
    st = hc.settings(cfg)
    days = int(st.get("page_refresh_days", 6))
    ags = hc.agencies(cfg)
    pgs = [p for p in hc.pages(cfg) if ags[p["agency"]].get("usable")]
    counts = {"pages": 0, "rows": 0, "skipped_fresh": 0, "skipped_land": 0, "new_docs": 0, "errors": 0, "blocked": 0,
              "redacted_values": 0}
    ctx = _ctx(eng, run_id, log)
    hosts = tuple(sorted({urlsplit(p["url"]).netloc for p in pgs}))
    with hc.polite_client(hc.SRC_AGENCY, run_id, eng, hosts=hosts, store=False, max_retries=2, timeout=90) as client:
        for pg in pgs:
            url = pg["url"]
            if hc.is_land_material(url):
                counts["skipped_land"] += 1
                continue
            if not force and _fresh(eng, hc.SRC_AGENCY, url, days):
                counts["skipped_fresh"] += 1
                continue
            parser = ap.PARSERS.get(pg["crawler"])
            if parser is None:
                log(f"[sh/agency] no parser {pg['crawler']}")
                continue
            try:
                res = parser(client, url, pg, log=log)
            except (Blocked, RobotsDisallowed) as exc:
                counts["blocked"] += 1
                log(f"[sh/agency] {url}: {exc}")
                continue
            except FetchError as exc:
                counts["errors"] += 1
                log(f"[sh/agency] {url}: {str(exc)[:120]}")
                continue
            if res is None:
                continue
            counts["pages"] += 1
            counts["rows"] += len(res["rows"])
            counts["skipped_land"] += res.get("skipped_land", 0)
            state = _store(client, eng, ctx, source=hc.SRC_AGENCY, kind=res.get("kind", "agency_table"), key=url,
                           url=res.get("url") or url, title=res.get("title") or url, published_at=res.get("report_date"),
                           body=res["text"], meta={"agency": pg["agency"], "crawler": pg["crawler"], "layer": layer,
                                                   "rows": res["rows"], "report_date": res.get("report_date"),
                                                   "source_url": res.get("url") or url, **(res.get("meta") or {})})
            counts["new_docs"] += state == "new"
    log(f"[sh/agency] {counts}")
    return counts


def pdf_tables(content: bytes, max_pages: int = 80) -> list[tuple[int, list[list]]]:
    import pdfplumber
    out = []
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        for i, page in enumerate(pdf.pages[:max_pages]):
            for t in page.extract_tables() or []:
                out.append((i + 1, t))
    return out


def find_link(html: str, base: str, pattern: str) -> str | None:
    for m in re.finditer(r"""href\s*=\s*["']([^"']+)["']""", html or "", re.I):
        if re.search(pattern, m.group(1), re.I):
            return urljoin(base, m.group(1).strip())
    return None
