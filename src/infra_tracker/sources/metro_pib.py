"""PIB releases about metro rail and RRTS: Cabinet approvals, revised costs, inaugurations.

Search: the JSON endpoint behind PIB's Advanced Search "Show more" button (`AdvanceSearch.aspx/SearchRecord`,
POST, titles only, 2017 -> today, 50 per page), the same data the page renders; no captcha. Each release:
`PressReleasePage.aspx?PRID=N` (parsed with sources.pib.parse_release). The same release published under two
ministries (two PRIDs, same title and date) is fetched once.
"""

from __future__ import annotations

import json
import re
from datetime import date

from ..http import Blocked, FetchError, RobotsDisallowed
from . import metro_catalogue as mc
from . import metro_extract as mx
from . import metro_store as ms
from .pib import RELEASE, parse_release

SOURCE = "metro_pib"
SEARCH_JSON = "https://www.pib.gov.in/AdvanceSearch.aspx/SearchRecord"
QUERIES = ("Metro", "RRTS", "Namo Bharat", "Rapid Transit", "Boost to Urban", "Boost to Public Transport", "Mass Rapid")
_METRO_TITLE = re.compile(r"metro|rrts|namo bharat|rapid (?:rail|transit|metro)|mass rapid|monorail|"
                          r"boost to (?:urban )?public transport|connectivity in", re.I)
_NOT_METRO = re.compile(r"metrolog|metropolit|metro cash|metro cities|metro city|metros\b|legal metrology|metro\s+tv", re.I)
_WANT = re.compile(r"cabinet|approv|sanction|revised|inaugurat|dedicat|flag|opens|opening|commission|foundation|"
                   r"bhoomi|loan|sign|connectivity|boost|expansion|progress|completed|trial|operation", re.I)


def search_body(text: str, page: int, today: date) -> dict:
    return {"moduleid": 0, "ministryId": None, "text": text, "sday": 1, "smonth": 1, "syear": 2017,
            "eday": today.day, "emonth": today.month, "eyear": today.year, "pageindex": page, "pagesize": 50,
            "langid": 1, "regionid": 3}


def parse_search_json(text: str) -> tuple[list[dict], int]:
    """(press releases, number of records on the page incl. other modules) from one SearchRecord response."""
    try:
        d = json.loads(text).get("d")
        recs = json.loads(d) if isinstance(d, str) else d
    except (ValueError, AttributeError):
        return [], 0
    out = []
    for r in recs or []:
        if r.get("PressModuleId") not in (6, None) or not r.get("PressNoteID"):
            continue
        from ..dates import parse_loose
        out.append({"prid": str(r["PressNoteID"]), "title": " ".join((r.get("Press_Title") or "").split()),
                    "published_at": parse_loose(r.get("Published_Date"))})
    return out, len(recs or [])


def release_text(html: str) -> str:
    """The release body with its tables: paragraphs, list items and table rows ("cell | cell") in page order.
    (sources.pib.parse_release keeps paragraphs only; Cabinet releases put length, stations and cost in tables.)"""
    from selectolax.lexbor import LexborHTMLParser

    tree = LexborHTMLParser(html)
    box = tree.css_first("div.innner-page-main-about-us-content-right-part")
    if box is None:
        return ""
    for bad in box.css("script, style"):
        bad.decompose()
    out = []
    for n in box.css("p, li, tr"):
        if n.tag in ("p", "li"):
            par, inside = n.parent, False
            while par is not None:
                if par.tag in ("td", "th", "li") and par is not n:
                    inside = True
                    break
                par = par.parent
            if inside:
                continue
            t = " ".join(n.text().split())
        else:
            cells = [" ".join(c.text(separator=" ").split()) for c in n.css("td, th")]
            t = " | ".join(c for c in cells if c)
        if t and (not out or out[-1] != t):
            out.append(t)
    return "\n".join(out)


def reparse_stored(eng) -> int:
    """Rebuild stored release bodies from the raw HTML in the raw store (no network); returns bodies changed."""
    from pathlib import Path

    from sqlalchemy import select

    from .. import config, db
    changed = 0
    with eng.connect() as conn:
        rows = conn.execute(select(ms.metro_documents.c.id, ms.metro_documents.c.body, db.fetches.c.path).select_from(
            ms.metro_documents.join(db.fetches, db.fetches.c.id == ms.metro_documents.c.fetch_id)).where(
            ms.metro_documents.c.source == SOURCE)).fetchall()
    for r in rows:
        p = Path(r.path) if r.path else None
        p = p if p is None or p.is_absolute() else config.REPO_ROOT / p
        if p is None or not p.exists():
            continue
        body = ms.redact(release_text(p.read_text(encoding="utf-8", errors="replace")))
        if body and body != r.body:
            with eng.begin() as conn:
                conn.execute(ms.metro_documents.update().where(ms.metro_documents.c.id == r.id).values(
                    body=body, rule_extracted_at=None))
            changed += 1
    return changed


def wanted(title: str) -> bool:
    return bool(_METRO_TITLE.search(title)) and not _NOT_METRO.search(title) and bool(_WANT.search(title))


def crawl(eng, run_id: str, cat: mc.Catalogue, opts: dict, log=print) -> dict:
    counts = {"searches": 0, "results": 0, "candidates": 0, "fetched": 0, "new_docs": 0, "facts": 0}
    today = date.today()
    hits: dict[str, dict] = {}
    max_fetch = int(opts.get("max_pib", 400))
    try:
        with ms.client(SOURCE, run_id, eng) as c:
            for q in QUERIES:
                for page in range(1, 20):
                    f = c.post(SEARCH_JSON, json=search_body(q, page, today))
                    counts["searches"] += 1
                    recs, n_page = parse_search_json(f.text)
                    for r in recs:
                        hits.setdefault(r["prid"], r)
                    if n_page < 50:
                        break
            counts["results"] = len(hits)
            # one PRID per (title, date): the same release under two ministries
            seen_td: dict[tuple, str] = {}
            cands = []
            for prid, r in sorted(hits.items(), key=lambda kv: int(kv[0])):
                if not wanted(r["title"]):
                    continue
                k = (r["title"].lower().strip(), r["published_at"])
                if k in seen_td:
                    continue
                seen_td[k] = prid
                cands.append(r)
            counts["candidates"] = len(cands)
            log(f"[metro_pib] {len(hits)} search results, {len(cands)} metro releases to keep")
            for r in sorted(cands, key=lambda r: r["published_at"] or "", reverse=True):
                if ms.have_doc(eng, SOURCE, r["prid"]) and not opts.get("refetch"):
                    continue
                if counts["fetched"] >= max_fetch:
                    break
                url = RELEASE.format(prid=r["prid"])
                try:
                    f = c.get(url)
                except Blocked:
                    raise
                except FetchError as exc:
                    log(f"[metro_pib] {r['prid']}: {exc}")
                    continue
                counts["fetched"] += 1
                rel = parse_release(f.text)
                rel["body"] = release_text(f.text) or rel["body"]
                title = rel["title"] or r["title"]
                kind = mx.kind_of_release(title, rel["body"])
                _, state = ms.store_doc(eng, source=SOURCE, kind=kind, key=r["prid"], url=url, title=title,
                                        published_at=rel["published_at"] or r["published_at"], body=rel["body"],
                                        meta={"prid": r["prid"], "ministry": rel["ministry"], "posted": rel["posted"]},
                                        fetch_id=f.id, sha256=f.sha256)
                counts["new_docs"] += state == "new"
    except RobotsDisallowed as exc:
        return {"status": "blocked", "detail": str(exc), "counts": counts}
    except Blocked as exc:
        return {"status": "blocked", "detail": str(exc), "counts": counts}
    except FetchError as exc:
        status = "partial" if counts["searches"] else "unreachable"
        return {"status": status, "detail": str(exc), "counts": counts}
    counts["facts"] = rule_extract(eng, run_id, cat)
    return {"status": "works", "detail": f"{len(QUERIES)} title searches (2017 -> today): {counts['results']} results, "
                                         f"{counts['candidates']} metro releases, {counts['fetched']} fetched", "counts": counts}


def rule_extract(eng, run_id: str, cat: mc.Catalogue, force: bool = False) -> int:
    """Deterministic facts for every stored PIB metro release (derived data: replaced per document)."""
    made = 0
    with eng.connect() as conn:
        docs = ms.docs(conn, SOURCE)
    for d in docs:
        if d.get("rule_extracted_at") and not force:
            continue
        from . import metro_openings, metro_tables
        opened = metro_openings.doc_facts(d, cat)  # whole-line statements, dated sections, several lines at once
        facts = mx.finalize(metro_openings.without_repeats(mx.rule_pib(d, cat), opened)
                            + metro_tables.sentence_facts(d, cat) + opened, d)
        with eng.begin() as conn:
            st = ms.replace_doc_facts(conn, d, "rule", facts, run_id)
            conn.execute(ms.metro_documents.update().where(ms.metro_documents.c.id == d["id"]).values(
                rule_extracted_at=ms.db.now_iso(), kind=mx.kind_of_release(d.get("title") or "", d.get("body") or "")))
        made += st["new"] + st["kept"]
    return made
