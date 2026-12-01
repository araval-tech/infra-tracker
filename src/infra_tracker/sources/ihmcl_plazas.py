"""IHMCL's list of National Highway fee plazas -> "tolling" evidence on the packages they stand on.

Where: https://ihmcl.co.in/nh-toll-plaza/ links one PDF, wp-content/uploads/YYYY/MM/NH-Fee-Plazas-N.pdf (Excel printed
to PDF, 17 pages, about 1,220 plazas): S. No. | NETC Plaza Code | Fee Plaza Name | State | District | Section of
Highway | National Highway | PIU | NHAI Regional Office. No dates: an edition is dated by the file's Last-Modified
header (else the upload month in its URL, else the day we first saw it). A new edition gets a new URL.

Access: robots.txt allows the page and the file; its Content-Signal line says `search=yes, ai-train=no,
use=reference`. We keep facts with a link back (reference use) and never pass this file to a language model: the
parser and the matching here are rules only. The page is read at most weekly, the PDF only when its URL is new. One
identity (infra-tracker/0.1), >= 2 s between requests. The file carries no personal data (plaza, place and office
names); cells are still cleaned of phone numbers / e-mail addresses.

Why: a fee plaza on a section means the section is tolled, which usually means it is open to traffic. It is evidence,
not proof: an existing four-lane road stays tolled while it is widened to six lanes, so a plaza on an
"under construction" widening package says nothing about the new work. So this source never changes a status. It

  links   each plaza to a package with award_link.Index (the section text, the NH number, the state; NHAI / MoRTH /
          NHIDCL records): accepted >= 0.60 and 0.15 clear of the runner-up, weak >= 0.35, else unlinked with the reason;
  publishes (extractor `ihmcl_plaza`, source `ihmcl`) one `tolling` event per linked plaza and package: date_kind
          `reported`, dated by the first edition that lists the plaza (first_listed), confidence 0.9 (accepted) / 0.6
          (weak), data.kind = "opened_evidence", the row as the quote (checked against the stored edition text);
  flags   mismatches in the audit (audit.check_tolling_vs_status): a plaza on a package shown as being built, awarded or
          approved, with greenfield / brownfield said when the name tells.

Tables (prefix ihmcl_): ihmcl_editions (one row per PDF: URL, edition date, sha256, text), ihmcl_plazas (one row per
edition x NETC code: cells, link, why).
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import urljoin

from sqlalchemy import Column, Float, Integer, MetaData, String, Table, Text, inspect, select

from .. import db
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from . import award_store as S
from .award_link import Index, canon_state, nh_set

SOURCE = "ihmcl"
EXTRACTOR = "ihmcl_plaza"
PAGE = "https://ihmcl.co.in/nh-toll-plaza/"
REFRESH_DAYS = 7
AGENCIES = ("NHAI", "MoRTH", "NHIDCL")
PUBLISHER = "IHMCL list of National Highway fee plazas"

logging.getLogger("pdfminer").setLevel(logging.ERROR)

ihmcl_metadata = MetaData()
ihmcl_editions = Table(
    "ihmcl_editions", ihmcl_metadata,
    Column("id", String(64), primary_key=True),  # sha256 of the PDF
    Column("url", Text, nullable=False),
    Column("edition_date", String(10)),
    Column("date_basis", String(20)),  # last_modified | url_month | first_seen
    Column("last_modified", String(40)),
    Column("pages", Integer),
    Column("rows", Integer),
    Column("fetch_id", String(40)),
    Column("text", Text),  # the rows, one per line, cells joined by " | " (quote verification)
    Column("first_seen_at", String(40)),
    Column("last_checked_at", String(40)),
)
ihmcl_plazas = Table(
    "ihmcl_plazas", ihmcl_metadata,
    Column("id", String(40), primary_key=True),  # sid(edition id, NETC code, sl)
    Column("edition_id", String(64), nullable=False, index=True),
    Column("edition_date", String(10)),
    Column("sl", Integer),
    Column("netc_code", String(20), index=True),
    Column("plaza", Text),
    Column("state_raw", String(80)),
    Column("state", String(60)),
    Column("district", String(80)),
    Column("section", Text),
    Column("nh_raw", String(60)),
    Column("piu", String(80)),
    Column("ro", String(80)),
    Column("quote", Text),
    Column("first_listed", String(10)),  # date of the first edition we hold that lists this NETC code
    Column("entity_id", String(160), index=True),
    Column("entity_kind", String(20)),
    Column("registry_id", String(160)),
    Column("match", String(20)),  # accepted | weak | unlinked
    Column("score", Float),
    Column("reasons", Text),
    Column("unlinked_reason", Text),
    Column("updated_at", String(40)),
)


def ensure_tables(eng) -> None:
    from .. import enrich_store as es

    es.ensure_tables(eng)
    have = set(inspect(eng).get_table_names())
    if any(t not in have for t in ihmcl_metadata.tables):
        ihmcl_metadata.create_all(eng)


# ---------------------------------------------------------------------------
# page -> PDF link; PDF -> rows
# ---------------------------------------------------------------------------

_HREF = re.compile(r"href=\"([^\"]+?\.pdf)\"", re.I)
COLS = ("sl", "netc_code", "plaza", "state", "district", "section", "nh", "piu", "ro")
_HEAD = (r"s\.?\s*no", r"netc|plaza\s+code", r"plaza\s+name", r"^state", r"district", r"section", r"national\s+highway",
         r"^piu", r"regional\s+office")


def plaza_links(html: str, base: str = PAGE) -> list[str]:
    out = []
    for m in _HREF.finditer(html or ""):
        url = urljoin(base, unescape(m.group(1)).strip())
        if re.search(r"fee[-_ ]?plaza", url.rsplit("/", 1)[-1], re.I) and url not in out:
            out.append(url)
    return out


def clean(v) -> str:
    return " ".join(str(v or "").split())


def extract_rows(content: bytes) -> tuple[list[list[str]], int]:
    """PDF bytes -> (rows as 9 cleaned cells in COLS order, page count). Only rows under the expected header."""
    import pdfplumber

    rows, ok = [], False
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        pages = len(pdf.pages)
        for page in pdf.pages:
            for t in page.extract_tables():
                for r in t:
                    cells = [clean(c) for c in r]
                    if len(cells) == len(COLS) and all(re.search(p, c, re.I) for p, c in zip(_HEAD, cells)):
                        ok = True
                        continue
                    if ok and len(cells) == len(COLS) and re.fullmatch(r"\d{1,5}", cells[0]) and cells[2]:
                        rows.append([S.redact(c) or "" for c in cells])
    return rows, pages


def edition_date(url: str, last_modified: str | None, today: str) -> tuple[str, str]:
    if last_modified:
        try:
            return parsedate_to_datetime(last_modified).date().isoformat(), "last_modified"
        except (TypeError, ValueError):
            pass
    m = re.search(r"/uploads/(20\d{2})/(\d{2})/", url)
    if m:
        return f"{m.group(1)}-{m.group(2)}-01", "url_month"
    return today, "first_seen"


def nh_of(raw: str) -> set[str]:
    """'48 (old NH-8)' -> {'48', '8'}; '22 & 21' -> {'22', '21'}; 'NE-4' -> {'NE4'}-style keys of award_link.nh_set."""
    out: set[str] = set()
    for part in re.split(r"[&,/()]|\band\b", raw or ""):
        part = re.sub(r"\b(?:old|new)\b|nh\s*-?", " ", part, flags=re.I).strip(" -")
        if part:
            out |= nh_set(part)
    return out


def state_of(raw: str) -> str | None:
    s = clean(raw).replace("Panjab", "Punjab")
    return canon_state(s) or canon_state(s.title())


def ingest_pdf(eng, url: str, content: bytes, *, last_modified: str | None = None, fetch_id: str | None = None,
               log=print) -> dict:
    sha = hashlib.sha256(content).hexdigest()
    cells, pages = extract_rows(content)
    now = db.now_iso()
    ed, basis = edition_date(url, last_modified, now[:10])
    text = "\n".join(" | ".join(c for c in r if c) for r in cells)
    with eng.begin() as conn:
        db.upsert(conn, ihmcl_editions, {"id": sha, "url": url, "edition_date": ed, "date_basis": basis,
                                         "last_modified": last_modified, "pages": pages, "rows": len(cells),
                                         "fetch_id": fetch_id, "text": text, "first_seen_at": now,
                                         "last_checked_at": now}, ["id"],
                  ["url", "edition_date", "date_basis", "last_modified", "pages", "rows", "fetch_id", "text",
                   "last_checked_at"])
        conn.execute(ihmcl_plazas.delete().where(ihmcl_plazas.c.edition_id == sha))
        for r in cells:
            g = dict(zip(COLS, r))
            conn.execute(ihmcl_plazas.insert().values(
                id=S.sid(sha, g["netc_code"], g["sl"]), edition_id=sha, edition_date=ed, sl=int(g["sl"]),
                netc_code=g["netc_code"] or None, plaza=g["plaza"], state_raw=g["state"], state=state_of(g["state"]),
                district=g["district"], section=g["section"], nh_raw=g["nh"], piu=g["piu"], ro=g["ro"],
                quote=" | ".join(c for c in r if c), updated_at=now))
    log(f"[ihmcl] {url.rsplit('/', 1)[-1]}: {len(cells)} plazas, edition {ed} ({basis})")
    return {"edition": sha, "rows": len(cells), "edition_date": ed}


# ---------------------------------------------------------------------------
# crawl
# ---------------------------------------------------------------------------

def _age_days(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        t = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).total_seconds() / 86400


def crawl(eng, *, force: bool = False, run_id: str | None = None, log=print) -> dict:
    ensure_tables(eng)
    st: Counter = Counter()
    res: dict = {"status": "works"}
    with eng.connect() as conn:
        known = {r.url: dict(r._mapping) for r in conn.execute(select(ihmcl_editions.c.url, ihmcl_editions.c.last_checked_at))}
    age = _age_days(max((k["last_checked_at"] or "" for k in known.values()), default=None))
    if force or age is None or age >= REFRESH_DAYS:
        cl = PoliteClient(SOURCE, run_id, engine=eng, timeout=90)
        try:
            try:
                page = cl.get(PAGE)
                links = plaza_links(page.text)
                st["page_read"] += 1
            except RobotsDisallowed as exc:
                links, res = [], {"status": "blocked", "error": str(exc)[:300]}
            except (FetchError, Blocked) as exc:
                links, res = [], {"status": "unreachable", "error": str(exc)[:300]}
            res["links"] = links
            for url in links:
                if url in known and not force:
                    with eng.begin() as conn:
                        conn.execute(ihmcl_editions.update().where(ihmcl_editions.c.url == url).values(
                            last_checked_at=db.now_iso()))
                    st["pdf_known"] += 1
                    continue
                try:
                    f = cl.get(url, ext="pdf")
                except (FetchError, Blocked, RobotsDisallowed) as exc:
                    log(f"[ihmcl] {url}: {exc}")
                    st["pdf_failed"] += 1
                    continue
                if not f.content.startswith(b"%PDF"):
                    st["pdf_not_pdf"] += 1
                    continue
                ingest_pdf(eng, url, f.content, last_modified=(f.headers or {}).get("last-modified"), fetch_id=f.id,
                           log=log)
                st["pdf_parsed"] += 1
            res["requests"] = cl.request_count
        finally:
            cl.close()
    else:
        st["page_fresh"] += 1
    res.update(dict(st))
    res.update(link_and_publish(eng, log=log))
    return res


# ---------------------------------------------------------------------------
# link + publish
# ---------------------------------------------------------------------------

def latest_edition(conn) -> dict | None:
    r = conn.execute(select(ihmcl_editions).order_by(ihmcl_editions.c.edition_date.desc(),
                                                     ihmcl_editions.c.first_seen_at.desc()).limit(1)).mappings().first()
    return dict(r) if r else None


def link_text(row: dict) -> str:
    """What the linker reads: the section of highway (the plaza's own name is a village, not a project end)."""
    return clean(row.get("section"))


_GENERAL = re.compile(r"expressway|\bNE\s*-?\s*(?:\d|I)", re.I)
_PINNED = re.compile(r"\bkm\b|\bch\.?\b|\d\+\d{3}|\bpkg\b|\bpackage\b|\bphase\b", re.I)


def confirm(section: str, ln, name: str | None) -> tuple[str, str | None]:
    """The linker's `accepted` is kept only when the plaza's section pins this package: a km range overlapping the
    package's, its package number, or BOTH of the section's end places written in the package's own name. A section
    that only names an expressway / corridor ("Delhi-Vadodara-Mumbai Expressway NE-4 in the state of Madhya Pradesh")
    pins no package. Otherwise the link is downgraded to `weak` (stored and flagged at lower weight)."""
    from .award_link import endpoints

    if ln.status != "accepted":
        return ln.status, ln.unlinked_reason
    why = " ".join(ln.reasons)
    if re.search(r"km overlap|package \d|pkg", why, re.I):
        return "accepted", None
    if _GENERAL.search(section) and not _PINNED.search(section):
        return "weak", "the section names a whole expressway / corridor, not one package"
    ends = endpoints(section)[:2]
    low = (name or "").lower()

    def has(e: str) -> bool:
        words = [w for w in re.findall(r"[a-z]{4,}", e.lower())]
        return bool(words) and all(w in low for w in words)
    if len(ends) >= 2 and all(has(e) for e in ends):
        return "accepted", None
    return "weak", "the section's two end places are not both in the package's name"


def link_rows(eng) -> dict:
    st: Counter = Counter()
    with eng.connect() as conn:
        idx = Index.build(conn, agencies=AGENCIES)
        rows = [dict(r) for r in conn.execute(select(ihmcl_plazas)).mappings()]
        names = {r.public_id: f"{r.name or ''} {r.package_name or ''}" for r in conn.execute(select(
            db.registry_projects.c.public_id, db.registry_projects.c.name, db.registry_projects.c.package_name))}
        first: dict[str, str] = {}
        for r in conn.execute(select(ihmcl_plazas.c.netc_code, ihmcl_plazas.c.edition_date)):
            if r.netc_code and r.edition_date and (r.netc_code not in first or r.edition_date < first[r.netc_code]):
                first[r.netc_code] = r.edition_date
    cache: dict[tuple, object] = {}
    now = db.now_iso()
    with eng.begin() as conn:
        for r in rows:
            key = (r["section"], r["nh_raw"], r["state"])
            ln = cache.get(key)
            if ln is None:
                ln = idx.link(link_text(r), nh=nh_of(r["nh_raw"]), states=[r["state"]] if r["state"] else None,
                              agencies=AGENCIES)
                cache[key] = ln
            status, why = confirm(link_text(r), ln, names.get(ln.entity_id))
            st[status] += 1
            conn.execute(ihmcl_plazas.update().where(ihmcl_plazas.c.id == r["id"]).values(
                entity_id=ln.entity_id, entity_kind=ln.entity_kind, registry_id=ln.registry_id,
                match=status, score=ln.score, reasons=db.dumps(ln.reasons),
                unlinked_reason=why, first_listed=first.get(r["netc_code"]) or r["edition_date"],
                updated_at=now))
    return dict(st)


def build_publication(rows: list[dict], edition: dict) -> list[dict]:
    """One `tolling` event per linked plaza x package of the newest edition."""
    text = " ".join((edition.get("text") or "").split()).lower()
    now = db.now_iso()
    out = {}
    for r in rows:
        if r.get("match") not in ("accepted", "weak") or not r.get("entity_id") or r.get("entity_kind") != "project":
            continue
        quote = r["quote"] or ""
        if not quote or " ".join(quote.split()).lower() not in text:
            continue
        d = r.get("first_listed") or edition.get("edition_date")
        if not d:
            continue
        publisher = f"{PUBLISHER} (edition of {edition.get('edition_date')})"
        eid = S.sid(EXTRACTOR, r["entity_id"], r["netc_code"] or r["plaza"])
        out[eid] = {
            "id": eid, "entity_id": r["entity_id"], "entity_kind": "project", "event_type": "tolling",
            "stage": "completion", "event_date": d, "date_kind": "reported", "date_basis": "document_date",
            "scope": "whole", "section": None, "title": f"Fee plaza listed on this stretch: {r['plaza']}"[:200],
            "quote": quote[:1200], "quote_verified": True, "date_verified": False, "source": SOURCE,
            "source_url": edition["url"], "doc_id": edition["id"], "publisher": publisher,
            "confidence": S.CONFIDENT if r["match"] == "accepted" else S.WEAK, "extractor": EXTRACTOR,
            "curated": False,
            "data": db.dumps({"kind": "opened_evidence", "netc_code": r["netc_code"], "plaza": r["plaza"],
                              "district": r["district"], "section": r["section"], "nh": r["nh_raw"],
                              "edition_date": edition.get("edition_date"), "edition_date_basis": edition.get("date_basis"),
                              "first_listed": r.get("first_listed"), "link_score": r["score"],
                              "link_reasons": db.loads(r.get("reasons"), []) or [], "doc_title": publisher,
                              "doc_date": edition.get("edition_date"),
                              "note": "a fee plaza is listed on this section: evidence that it is tolled, not a "
                                      "status; a road being widened stays tolled"}),
            "first_seen_at": now, "updated_at": now}
    return list(out.values())


def link_and_publish(eng, log=print) -> dict:
    ensure_tables(eng)
    linked = link_rows(eng)
    with eng.connect() as conn:
        ed = latest_edition(conn)
        if not ed:
            return {"linked": linked, "published_events": 0}
        rows = [dict(r) for r in conn.execute(select(ihmcl_plazas).where(ihmcl_plazas.c.edition_id == ed["id"])).mappings()]
    events = build_publication(rows, ed)
    pub = S.publish(eng, EXTRACTOR, events, [])
    out = {"linked_all_editions": linked, "edition": ed["edition_date"], "plazas": len(rows),
           "by_match": dict(Counter(r["match"] for r in rows)), "published_events": pub["events"],
           "packages_with_plaza": len({e["entity_id"] for e in events})}
    log(f"[ihmcl] {out}")
    return out


def summary(eng) -> dict:
    ensure_tables(eng)
    with eng.connect() as conn:
        ed = latest_edition(conn)
        if not ed:
            return {"editions": 0}
        rows = [dict(r) for r in conn.execute(select(ihmcl_plazas).where(ihmcl_plazas.c.edition_id == ed["id"])).mappings()]
        status = {r.public_id: r.status_key for r in conn.execute(select(db.registry_projects.c.public_id,
                                                                         db.registry_projects.c.status_key))}
        n_ed = len(conn.execute(select(ihmcl_editions.c.id)).all())
    acc = {r["entity_id"] for r in rows if r["match"] == "accepted" and r["entity_kind"] == "project"}
    return {"editions": n_ed, "edition": ed["edition_date"], "url": ed["url"], "plazas": len(rows),
            "by_match": dict(Counter(r["match"] for r in rows)), "packages_accepted": len(acc),
            "accepted_by_registry_status": dict(Counter(status.get(e) or "?" for e in acc))}
