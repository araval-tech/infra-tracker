"""NHAI's monthly "Completed & PCC/PCOD Issue" list (nhai.gov.in -> Project Information -> MIS): opening evidence.

Where: the same MIS page the award lists come from (`nhai_awards.fetch_mis`, read at most weekly) links one
"Completed Projects" PDF per month, e.g.
    https://nhai.gov.in/nhai/sites/default/files/mix_file/OandM_PCC_mis_November_2026-OCT2026.pdf
("Completed & PCC/PCOD Issue · Status as on 01-Nov-2026", 317 pages, 1,741 rows). Columns: Sr | Project Name |
NH (New) | Total Length | LoA date (civil work) | Appointed / start date (contractor) | Lanes | Concessionaire | State.
There is no completion date: a row means NHAI had issued the provisional completion certificate (EPC) or the
provisional commercial operation date (HAM / BOT) by the list's "status as on" date, i.e. the stretch is open to
traffic. The month a project first appears bounds when that happened.

Access: robots.txt on nhai.gov.in is 404 (allowed); NHAI's copyright policy asks that the source be acknowledged and
the content not be reproduced without permission, so the site shows the fact, a short quote of the row and a link to
NHAI's PDF, never the PDF. One identity (infra-tracker/0.1), >= 1.5 s between requests; the latest month's list
at most weekly, earlier months only on `--months N` (backfill), each PDF re-parsed only when its sha256 changes.
Contractor / concessionaire cells: phone numbers and e-mails are removed; a cell without a company word may be a
proprietor's own name and is not kept (nhidcl_status.contractor_of).

Rows are split and parsed with nhai_awards' list helpers (serial numbers, columns read from the right), linked to
NHAI registry packages with award_link.Index (NH, km range, place names, state, length; the LoA date breaks ties
between records of one stretch). O&M / TOT / way-side-amenity / maintenance / building rows and works much smaller
than the package are kept but never published as the package's completion (`nhai_awards.ancillary` + `NOT_WORKS`).

Published (extractor `nhai_completed`): one `completion` event per linked package, date_kind `reported`,
date = "status as on" of the first list that shows it (date_basis document_date), confidence 0.9 (accepted link) or
0.6 (weak); data: every list month that shows it and the last month that did not (`absent_in`). A row that is a
record's operation / maintenance contract is not its completion; it is published as that contract's `award` (LoA) and
`appointed_date` instead, each only when the linked record (accepted) gives the same date itself.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from datetime import date

from sqlalchemy import Boolean, Column, Float, Integer, MetaData, String, Table, Text, inspect, select

from .. import db
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from . import award_store as S
from . import nhai_awards as NA
from .award_link import Index, canon_state, km_ranges, nh_set, package_numbers, states_in
from .nhidcl_status import contractor_of

SOURCE = "nhai_completed"
KIND = "completed"
REFRESH_DAYS = 7
CONFIDENT, WEAK = 0.9, 0.6
LABEL = "Completed & PCC/PCOD issued"

nhai_completed_metadata = MetaData()

nhai_completed_docs = Table(
    "nhai_completed_docs", nhai_completed_metadata,
    Column("id", String(64), primary_key=True),  # sha256(url)
    Column("url", Text, nullable=False),
    Column("report_month", String(7)),
    Column("status_as_on", String(10)),
    Column("sha256", String(64)),
    Column("fetch_id", String(40)),
    Column("path", Text),
    Column("pages", Integer),
    Column("rows", Integer),
    Column("quality", Text),
    Column("text", Text),  # extracted text (phones / e-mails removed), for quote verification
    Column("last_modified", String(40)),
    Column("status", String(20)),  # ok | error | not_pdf
    Column("error", Text),
    Column("first_seen_at", String(40)),
    Column("last_checked_at", String(40)),
)

nhai_completed_rows = Table(
    "nhai_completed_rows", nhai_completed_metadata,
    Column("id", String(64), primary_key=True),  # sid(doc sha, sr)
    Column("doc_id", String(64), nullable=False, index=True),
    Column("doc_sha", String(64), nullable=False),
    Column("report_month", String(7)),
    Column("status_as_on", String(10)),
    Column("sr_no", Integer),
    Column("project", Text),
    Column("nh", String(80)),
    Column("length_km", Float),
    Column("loa_date", String(10)),
    Column("appointed_date", String(10)),
    Column("lanes", String(40)),
    Column("contractor", Text),  # company only (see module doc)
    Column("states", Text),  # JSON list
    Column("km_from", Float),
    Column("km_to", Float),
    Column("package_no", Integer),
    Column("quote", Text),
    Column("parse_quality", String(10)),  # full | partial | raw
    Column("entity_id", String(160), index=True),
    Column("link_score", Float),
    Column("link_status", String(20)),  # accepted | weak | unlinked
    Column("link_reasons", Text),
    Column("unlinked_reason", Text),
    Column("not_works", Text),  # why the row is not the package's own works contract (then never published)
    Column("updated_at", String(40)),
)


def ensure_tables(eng) -> None:
    S.ensure_tables(eng)
    have = set(inspect(eng).get_table_names())
    if any(t not in have for t in nhai_completed_metadata.tables):
        nhai_completed_metadata.create_all(eng)


# ---------------------------------------------------------------------------
# PDF text -> rows
# ---------------------------------------------------------------------------

_TITLE = re.compile(r"^\s*Completed\s*&\s*PCC\s*/\s*PCOD\s+Issue\s*$", re.I | re.M)
ROW = re.compile(rf"^(?P<name>.*?)\s+(?P<nh>{NA._NH})\s+(?P<len>{NA._NUM})\s+(?P<loa>{NA._DATE})\s+(?P<ad>{NA._DATE})\s+"
                 rf"(?P<lanes>{NA.LANES})\s*(?P<who>.*?)\s*(?P<state>{NA.STATES_TAIL})$", re.I)
ROW_NO_AD = re.compile(rf"^(?P<name>.*?)\s+(?P<nh>{NA._NH})\s+(?P<len>{NA._NUM})\s+(?P<loa>{NA._DATE})\s+"
                       rf"(?P<lanes>{NA.LANES})\s*(?P<who>.*?)\s*(?P<state>{NA.STATES_TAIL})$", re.I)
NOT_WORKS = re.compile(r"\b(?:TOT|OMT|tolling|way\s*side\s+amenit\w*|wayside|residential|accommodation|office|"
                       r"consultan\w*|DPR|truck\s+lay\s*bye|toll\s+plaza)\b", re.I)
# maintenance-type works: not the package's construction unless the row also names construction / widening
SOFT_NOT_WORKS = re.compile(r"\b(?:O\s*&\s*M|operation\s*(?:,|&|and)?\s*maintenance|maintenance|overlay\w*|renewal|"
                            r"periodical|repair\w*|rectification|black\s*spots?|drain\w*|lighting|plantation|"
                            r"landscaping|road\s+safety|safety\s+works?|crash\s+barrier|signage|incident\s+management|"
                            r"FOB|foot\s*over\s*bridge|ATMS|camera|solar|toilet|building)\b", re.I)
CONSTRUCTION = re.compile(r"\b(?:construction|widening|laning|lanning|[2468]\s*-?\s*L\b|four|six|eight|upgradation|"
                          r"up-gradation|development|expressway|bypass|greenfield|tunnel|bridge\s+over)\b", re.I)


def not_works(project: str | None) -> str | None:
    p = project or ""
    if NOT_WORKS.search(p):
        return "operation / tolling / amenity / building / consultancy work, not the package's construction"
    if re.search(r"\b(?:routine|major|periodic\w*)\s+maintenance|strengthening\s+and\s+(?:major\s+)?maintenance|"
                 r"^\W*(?:operation|o\s*&\s*m)\b|\bPBMC\b|\bOPRC\b", p, re.I):
        return "maintenance contract (routine / major / O&M / PBMC), not the package's construction"
    if SOFT_NOT_WORKS.search(p) and not CONSTRUCTION.search(p):
        return "maintenance / safety / ancillary work, not the package's construction"
    return None


def parse_text(text: str) -> dict:
    full = text or ""
    text = _TITLE.sub("", full)
    rows = []
    for sr, lines in NA.split_rows(text):
        s = " ".join(" ".join(lines).split())
        s = re.sub(r"(?<!\d)(\d{2}-\d{2}-)\s+(\d{4})(?!\d)", r"\1\2", s)
        s = re.sub(r"(?<!\d)(\d{2})/(\d{2})/(20\d{2})(?!\d)", r"\1-\2-\3", s)
        quote = S.redact(f"{sr}\n" + "\n".join(lines))
        row = {"sr_no": sr, "quote": quote, "parse_quality": "raw", "project": S.redact(s), "nh": None,
               "length_km": None, "loa_date": None, "appointed_date": None, "lanes": None, "contractor": None,
               "states": states_in(s[-120:])}
        m = ROW.match(s) or ROW_NO_AD.match(s)
        if m:
            g = m.groupdict()
            who = S.redact((g.get("who") or "").strip(" ,;")) or None  # the rule is applied to the whole list below
            row.update(project=S.redact(g["name"].strip(" ,;")), nh=g["nh"], length_km=NA._num(g["len"]),
                       loa_date=NA._dmy(g["loa"]), appointed_date=NA._dmy(g.get("ad")), lanes=g["lanes"],
                       contractor=who, parse_quality="full",
                       states=[x for x in (canon_state(p) for p in re.split(r"\s*(?:,|&|\band\b)\s*", g["state"])) if x]
                       or states_in(g["state"]))
        else:
            dm = re.search(rf"\s(\S+)\s+({NA._NUM})\s+({NA._DATE})", s)
            if dm:
                row.update(project=S.redact(s[:dm.start()].strip(" ,;")), nh=dm.group(1),
                           length_km=NA._num(dm.group(2)), loa_date=NA._dmy(dm.group(3)), parse_quality="partial")
        rs = km_ranges(row["project"])
        row["km_from"], row["km_to"] = rs[0] if rs else (None, None)
        pk = package_numbers(row["project"])
        row["package_no"] = pk[0] if pk else None
        rows.append(row)
    from .. import names  # no possible individual's name is stored: not in a row, its quote or the list's text
    as_on = NA.status_as_on(text)
    rows, clean, withheld = names.clean_list(rows, full, withheld=None)
    for r in rows:  # a company only; "not appointed" / blank is no contractor
        if r["contractor"] is not None:
            r["contractor"] = contractor_of(r["contractor"])[0]
    return {"status_as_on": as_on, "rows": rows, "text": clean, "names_withheld": withheld,
            "quality": dict(Counter(r["parse_quality"] for r in rows))}


# ---------------------------------------------------------------------------
# crawl
# ---------------------------------------------------------------------------

def completed_links(links: list[dict], months: int = 1) -> list[dict]:
    """The completed-list PDFs of the latest `months` report months (one per month, page order)."""
    ls = [l for l in links if l.get("kind") == KIND and l.get("report_month")]
    ms = sorted({l["report_month"] for l in ls}, reverse=True)[:max(1, months)]
    seen, out = set(), []
    for l in ls:
        if l["report_month"] in ms and l["url"] not in seen:
            seen.add(l["url"])
            out.append(l)
    return out


def fetch_list(eng, cl: PoliteClient, link: dict, *, latest: bool, force: bool = False, log=print) -> str:
    did = hashlib.sha256(link["url"].encode()).hexdigest()
    with eng.connect() as conn:
        d = conn.execute(select(nhai_completed_docs).where(nhai_completed_docs.c.id == did)).mappings().first()
    if d and d["status"] == "ok" and not force:
        age = NA._age_days(d["last_checked_at"])
        if not latest or (age is not None and age < REFRESH_DAYS):
            return "skipped"
    now = db.now_iso()
    base = {"id": did, "url": link["url"], "report_month": link.get("report_month"),
            "first_seen_at": (d or {}).get("first_seen_at") or now, "last_checked_at": now}
    try:
        f = cl.get(link["url"])
    except (FetchError, Blocked, RobotsDisallowed) as exc:
        with eng.begin() as conn:
            db.upsert(conn, nhai_completed_docs, {**base, "status": (d or {}).get("status") or "error",
                                                  "error": str(exc)[:500]}, ["id"], ["error", "last_checked_at"])
        log(f"[nhai_completed] {link['url']}: {exc}")
        return "error"
    if d and d["sha256"] == f.sha256 and d["status"] == "ok":
        with eng.begin() as conn:
            conn.execute(nhai_completed_docs.update().where(nhai_completed_docs.c.id == did).values(
                last_checked_at=now, error=None))
        return "same"
    if not f.content.startswith(b"%PDF"):
        with eng.begin() as conn:
            db.upsert(conn, nhai_completed_docs, {**base, "status": "not_pdf", "sha256": f.sha256}, ["id"],
                      ["status", "sha256", "last_checked_at"])
        return "error"
    text, pages = NA.pdf_text(f.content)
    parsed = store_list(eng, link, S.redact(text), sha=f.sha256, pages=pages, fetch_id=f.id, path=f.path,
                        last_modified=(f.headers or {}).get("last-modified"), first_seen=(d or {}).get("first_seen_at"))
    log(f"[nhai_completed] {link.get('report_month')}: {len(parsed['rows'])} rows {parsed['quality']} "
        f"(status as on {parsed['status_as_on']})")
    return "changed" if d else "new"


def store_list(eng, link: dict, text: str, *, sha: str, pages: int | None = None, fetch_id: str | None = None,
               path: str | None = None, last_modified: str | None = None, first_seen: str | None = None) -> dict:
    """Parse one list's (redacted) text and store the document + its rows (rows keyed by the copy's hash)."""
    did = hashlib.sha256(link["url"].encode()).hexdigest()
    parsed = parse_text(text)
    now = db.now_iso()
    with eng.begin() as conn:
        conn.execute(nhai_completed_rows.delete().where(nhai_completed_rows.c.doc_id == did,
                                                        nhai_completed_rows.c.doc_sha == sha))
        for r in parsed["rows"]:
            conn.execute(nhai_completed_rows.insert().values(
                id=S.sid(sha, r["sr_no"]), doc_id=did, doc_sha=sha, report_month=link.get("report_month"),
                status_as_on=parsed["status_as_on"], **{**r, "states": db.dumps(r["states"])}, updated_at=now))
        rec = {"id": did, "url": link["url"], "report_month": link.get("report_month"),
               "status_as_on": parsed["status_as_on"], "sha256": sha, "fetch_id": fetch_id, "path": path,
               "pages": pages, "rows": len(parsed["rows"]), "quality": db.dumps(parsed["quality"]), "text": parsed["text"],
               "last_modified": last_modified, "status": "ok", "error": None, "first_seen_at": first_seen or now,
               "last_checked_at": now}
        db.upsert(conn, nhai_completed_docs, rec, ["id"], [k for k in rec if k not in ("id", "first_seen_at")])
    return parsed


def reparse(eng, log=print) -> dict:
    """Parse every stored list again from its stored (cleaned) text: after a parser or a names-rule change."""
    ensure_tables(eng)
    with eng.connect() as conn:
        docs = [dict(r) for r in conn.execute(select(nhai_completed_docs).where(
            nhai_completed_docs.c.status == "ok")).mappings()]
    out = {"lists": 0, "rows": 0, "names_withheld": 0}
    for d in docs:
        if not d.get("text"):
            continue
        parsed = store_list(eng, {"url": d["url"], "report_month": d["report_month"]}, d["text"], sha=d["sha256"],
                            pages=d.get("pages"), fetch_id=d.get("fetch_id"), path=d.get("path"),
                            last_modified=d.get("last_modified"), first_seen=d.get("first_seen_at"))
        with eng.begin() as conn:  # a re-parse is not a check of the source: the weekly re-read stays due
            conn.execute(nhai_completed_docs.update().where(nhai_completed_docs.c.id == d["id"]).values(
                last_checked_at=d["last_checked_at"]))
        out["lists"] += 1
        out["rows"] += len(parsed["rows"])
        out["names_withheld"] += parsed["names_withheld"]
    log(f"[nhai_completed] reparsed {out}")
    return out


def crawl(eng, *, months: int = 1, force: bool = False, run_id: str | None = None, log=print) -> dict:
    ensure_tables(eng)
    st: Counter = Counter()
    cl = PoliteClient(SOURCE, run_id, engine=eng, timeout=90)
    try:
        try:
            links, how = NA.fetch_mis(eng, cl, force=force, log=log)
        except (FetchError, Blocked, RobotsDisallowed, ValueError) as exc:
            log(f"[nhai_completed] MIS page failed: {exc}")
            return {"status": "unreachable", "error": str(exc)[:300]}
        st[f"mis_{how}"] += 1
        todo = completed_links(links, months)
        last = max((l["report_month"] for l in todo), default=None)
        for l in todo:
            st[fetch_list(eng, cl, l, latest=(l["report_month"] == last), force=force, log=log)] += 1
    finally:
        cl.close()
    res = {"status": "works", "latest_month": last, "lists_planned": len(todo), **dict(st)}
    res.update(link_and_publish(eng, log=log))
    return res


# ---------------------------------------------------------------------------
# link + publish
# ---------------------------------------------------------------------------

def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def link_rows(eng, log=print) -> dict:
    with eng.connect() as conn:
        idx = Index.build(conn, agencies=("NHAI",))
        rows = [dict(r) for r in conn.execute(select(nhai_completed_rows)).mappings()]
        reg = {x.public_id: dict(x._mapping) for x in conn.execute(select(
            db.registry_projects.c.public_id, db.registry_projects.c.length_km, db.registry_projects.c.loa_date,
            db.registry_projects.c.cost_cr, db.registry_projects.c.name))}
    cache: dict[tuple, object] = {}
    st = Counter()
    with eng.begin() as conn:
        for r in rows:
            key = (_norm(r["project"]), r["nh"], r["states"], r["length_km"], r["loa_date"])
            lk = cache.get(key)
            if lk is None:
                lk = idx.link(r["project"] or "", nh=nh_set(r["nh"]), states=db.loads(r["states"], []) or [],
                              length_km=r["length_km"], agencies=("NHAI",), hints={"loa_date": r["loa_date"]})
                cache[key] = lk
            nw = not_works(r["project"])
            if not nw and lk.entity_kind == "project":
                nw = NA.ancillary({**r, "balance_work": False, "cost_cr": None}, reg.get(lk.entity_id))
            st[lk.status if not nw else f"{lk.status}_not_works"] += 1
            conn.execute(nhai_completed_rows.update().where(nhai_completed_rows.c.id == r["id"]).values(
                entity_id=lk.entity_id if lk.entity_kind == "project" else None, link_score=lk.score,
                link_status=lk.status if lk.entity_kind == "project" else ("corridor" if lk.entity_id else lk.status),
                link_reasons=db.dumps(lk.reasons), unlinked_reason=lk.unlinked_reason, not_works=nw,
                updated_at=db.now_iso()))
    log(f"[nhai_completed] rows linked: {dict(st)}")
    return dict(st)


def contract_events(eng, contracts: dict[str, list[dict]], docs: dict[str, dict], now: str) -> list[dict]:
    """`award` / `appointed_date` of operation and maintenance contracts (rows that are not a completion), when the
    linked record's own date is the row's and no other NHAI list has published that date for it."""
    from .. import enrich_store as es

    P = db.registry_projects
    with eng.connect() as conn:
        reg = {x.public_id: dict(x._mapping) for x in conn.execute(select(P.c.public_id, P.c.loa_date, P.c.appointed_date))}
        held = {tuple(x) for x in conn.execute(select(es.enrich_events.c.entity_id, es.enrich_events.c.event_type,
                                                      es.enrich_events.c.event_date)
                                               .where(es.enrich_events.c.extractor == NA.SOURCE))}
    events = []
    for eid, rs in contracts.items():
        rs.sort(key=lambda r: (r["status_as_on"] or "", r["sr_no"] or 0))
        for et, col in NA.REG_DATE.items():
            r = next((r for r in rs if NA.same_date(r, reg, et, r[col])), None)
            if r is None or (eid, et, r[col]) in held:
                continue
            d = docs.get(r["doc_id"]) or {}
            quote = r["quote"] or ""
            if not NA.lines_in_order(quote, d.get("text") or "") or not NA._dmy_in(r[col], quote):
                continue
            data = {"list_kind": KIND, "list_label": LABEL, "status_as_on": r["status_as_on"], "sr_no": r["sr_no"],
                    "nh": r["nh"], "length_km": r["length_km"], "contractor": r["contractor"],
                    "link_status": r["link_status"], "link_score": r["link_score"],
                    "link_reasons": db.loads(r["link_reasons"], []) or [], "doc_title": f"NHAI MIS: {LABEL}",
                    "doc_date": r["status_as_on"], "parse_quality": r["parse_quality"], "not_works": r["not_works"]}
            events.append({"id": S.sid(SOURCE, eid, et, r[col]), "entity_id": eid, "entity_kind": "project",
                           "event_type": et, "stage": S.stage_of(et), "event_date": r[col], "date_kind": "actual",
                           "date_basis": "stated", "scope": "whole", "section": None, "title": S.event_title(et),
                           "quote": quote[:1200], "quote_verified": True, "date_verified": True, "source": SOURCE,
                           "source_url": d.get("url"), "doc_id": r["doc_id"],
                           "publisher": f"NHAI MIS list: {LABEL} (status as on {r['status_as_on']})",
                           "confidence": CONFIDENT, "extractor": SOURCE, "curated": False, "data": db.dumps(data),
                           "first_seen_at": now, "updated_at": now})
    return events


def link_and_publish(eng, log=print) -> dict:
    ensure_tables(eng)
    linked = link_rows(eng, log=log)
    with eng.connect() as conn:
        docs = {d["id"]: dict(d) for d in conn.execute(select(nhai_completed_docs).where(
            nhai_completed_docs.c.status == "ok")).mappings()}
        cur = {d["id"]: d["sha256"] for d in docs.values()}
        rows = [dict(r) for r in conn.execute(select(nhai_completed_rows)).mappings() if cur.get(r["doc_id"]) == r["doc_sha"]]
    months = sorted({d["status_as_on"] for d in docs.values() if d.get("status_as_on")})
    by_entity: dict[str, list[dict]] = defaultdict(list)
    contracts: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r["entity_id"] and r["link_status"] in ("accepted", "weak") and not r["not_works"]:
            by_entity[r["entity_id"]].append(r)
        elif r["entity_id"] and r["link_status"] == "accepted":
            contracts[r["entity_id"]].append(r)
    now = db.now_iso()
    events = contract_events(eng, contracts, docs, now)
    n_contract = len(events)
    for eid, rs in by_entity.items():
        rs.sort(key=lambda r: (r["status_as_on"] or "", r["link_status"] != "accepted", r["sr_no"] or 0))
        first = rs[0]
        seen = sorted({r["status_as_on"] for r in rs if r["status_as_on"]})
        before = [m for m in months if m < (first["status_as_on"] or "")]
        d = docs.get(first["doc_id"]) or {}
        quote = first["quote"] or ""
        qv = bool(quote) and NA.lines_in_order(quote, d.get("text") or "")
        if not qv or not first["status_as_on"]:
            continue
        acc = any(r["link_status"] == "accepted" for r in rs if r["status_as_on"] == first["status_as_on"])
        publisher = f"NHAI MIS list: {LABEL} (status as on {first['status_as_on']})"
        data = {"list_kind": KIND, "list_label": LABEL, "status_as_on": first["status_as_on"], "seen_in": seen,
                "absent_in": before[-1] if before else None, "sr_no": first["sr_no"], "nh": first["nh"],
                "length_km": first["length_km"], "loa_date": first["loa_date"], "appointed_date": first["appointed_date"],
                "contractor": first["contractor"], "link_status": first["link_status"], "link_score": first["link_score"],
                "link_reasons": db.loads(first["link_reasons"], []) or [], "doc_title": f"NHAI MIS: {LABEL}",
                "doc_date": first["status_as_on"], "parse_quality": first["parse_quality"],
                "note": "listed as completed with PCC / PCOD issued by this date; the completion date itself is not "
                        "published in the list"}
        events.append({"id": S.sid(SOURCE, eid, "completion", first["status_as_on"]), "entity_id": eid,
                       "entity_kind": "project", "event_type": "completion", "stage": S.stage_of("completion"),
                       "event_date": first["status_as_on"], "date_kind": "reported", "date_basis": "document_date",
                       "scope": "whole", "section": None, "title": _title(), "quote": quote[:1200],
                       "quote_verified": qv, "date_verified": True, "source": SOURCE, "source_url": d.get("url"),
                       "doc_id": first["doc_id"], "publisher": publisher, "confidence": CONFIDENT if acc else WEAK,
                       "extractor": SOURCE, "curated": False, "data": db.dumps(data), "first_seen_at": now,
                       "updated_at": now})
    pub = S.publish(eng, SOURCE, events, [])
    done = events[n_contract:]
    out = {"linked": linked, "lists": len(docs), "packages_with_evidence": len(done),
           "accepted": sum(e["confidence"] == CONFIDENT for e in done), "contract_events": n_contract,
           **{f"published_{k}": v for k, v in pub.items()}}
    log(f"[nhai_completed] {out}")
    return out


def _title() -> str:
    try:
        from ..enrich_extract import event_title
        return event_title("completion", "actual")
    except Exception:  # noqa: BLE001
        return "Reported complete"


def summary(eng) -> dict:
    """Packages with opening evidence and how the NHAI Data Lake shows them today."""
    ensure_tables(eng)
    with eng.connect() as conn:
        from .. import enrich_store as es
        evs = [dict(r) for r in conn.execute(select(es.enrich_events).where(
            es.enrich_events.c.extractor == SOURCE)).mappings()]
        reg = {r.public_id: r.status_key for r in conn.execute(select(db.registry_projects.c.public_id,
                                                                     db.registry_projects.c.status_key))}
        docs = conn.execute(select(nhai_completed_docs.c.report_month, nhai_completed_docs.c.status_as_on,
                                   nhai_completed_docs.c.rows).where(nhai_completed_docs.c.status == "ok")).all()
    by_status = Counter(reg.get(e["entity_id"]) for e in evs if e["confidence"] >= 0.8)
    weak = Counter(reg.get(e["entity_id"]) for e in evs if e["confidence"] < 0.8)
    newly = [e for e in evs if (db.loads(e["data"], {}) or {}).get("absent_in")]
    return {"lists": [tuple(d) for d in docs], "packages_with_evidence": sum(by_status.values()),
            "by_datalake_status": dict(by_status), "weak_links": sum(weak.values()), "weak_by_status": dict(weak),
            "first_listed_after_an_earlier_list": len(newly),
            "shown_not_done": sum(v for k, v in by_status.items() if k in ("under_construction", "awarded_not_started",
                                                                            "approved_not_awarded", "terminated"))}
