"""Parliament answers on metro rail and RRTS (Lok Sabha 17 + 18 subject search; Rajya Sabha title search).

The Ministry of Housing and Urban Affairs answers on metro projects (and the Railways ministry on Kolkata Metro)
usually carry annexure tables: project, length, cost, physical progress, operational length, sanction date,
expected completion. The answer PDFs are read with pypdf and stored; their tables are turned into facts by the
LLM pass (metro_extract.llm_extract, quote-verified), since the PDF table text is too irregular for rules.
Same endpoints as sources.sansad (the rsdoc.nic.in SQL-fragment endpoint is never used).
"""

from __future__ import annotations

import json
import re

from ..dates import parse_loose
from ..http import Blocked, FetchError, RobotsDisallowed
from . import metro_store as ms
from .rail_sansad import strip_names
from .sansad import LS_API, RS_API, ls_candidates, pdf_text

SOURCE = "metro_sansad"
LS_TERMS = ("Metro", "RRTS", "Rapid Rail", "Namo Bharat", "Metrolite", "Metro Neo")
RS_TERMS = ("Metro", "RRTS", "Namo Bharat")
LOK_SABHAS = (17, 18)
_MINISTRY = re.compile(r"HOUSING|URBAN|RAILWAY", re.I)
_SUBJECT = re.compile(r"metro|rrts|rapid rail|namo bharat|mrts|mass rapid", re.I)
_NOT = re.compile(r"metro cit|metropolit|metrolog|slum|drinking water|women|pollution|flood|housing for|"
                  r"cash and carry|metro areas", re.I)


def keep(subject: str, ministry: str) -> bool:
    return bool(_MINISTRY.search(ministry or "")) and bool(_SUBJECT.search(subject or "")) and not _NOT.search(subject or "")


def _json(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return None


def crawl(eng, run_id: str, cat, opts: dict, log=print) -> dict:
    counts = {"ls_searches": 0, "rs_searches": 0, "candidates": 0, "pdfs": 0, "new_docs": 0}
    max_pdfs = int(opts.get("max_pdfs", 120))
    cands: dict[str, dict] = {}
    notes = []
    try:
        with ms.client(SOURCE, run_id, eng) as c:
            for ls in LOK_SABHAS:
                for term in LS_TERMS:
                    page = 1
                    while True:
                        f = c.get(LS_API, params={"loksabhaNo": ls, "pageNo": page, "pageSize": 500, "locale": "en",
                                                  "keyWord": term})
                        counts["ls_searches"] += 1
                        items, total = ls_candidates(_json(f.text))
                        for q in items:
                            if not keep(q.get("subjects"), q.get("ministry")) or not q.get("questionsFilePath"):
                                continue
                            key = f"LS{q.get('lokNo')}-{(q.get('type') or '').strip()[:1]}{q.get('quesNo')}-{q.get('date')}"
                            cands.setdefault(key, {"house": "LS", "q": q})
                        if page * 500 >= total or not items:
                            break
                        page += 1
            for term in RS_TERMS:
                try:
                    f = c.get(RS_API, params={"sessionFrom": 240, "sessionTo": 275, "searchParam": term,
                                              "searchOn": "title", "matchesOn": "anyWords", "page": 1, "size": 300})
                except FetchError as exc:
                    notes.append(f"RS search: {str(exc)[:80]}")
                    break
                counts["rs_searches"] += 1
                for r in (_json(f.text) or {}).get("records", []) or []:
                    if not keep(r.get("qtitle"), r.get("min_name")) or not r.get("files"):
                        continue
                    key = f"RS{r.get('ses_no')}-{(r.get('qtype') or '').strip()[:1]}{r.get('qno')}-{r.get('ans_date')}"
                    cands.setdefault(key, {"house": "RS", "q": r})
            counts["candidates"] = len(cands)
            log(f"[metro_sansad] {len(cands)} metro questions (LS 17-18 subject search, RS title search)")
            ordered = sorted(cands.items(), key=lambda kv: _qdate(kv[1]) or "", reverse=True)
            for key, cd in ordered:
                if ms.have_doc(eng, SOURCE, key) and not opts.get("refetch"):
                    continue
                if counts["pdfs"] >= max_pdfs:
                    notes.append(f"stopped after {max_pdfs} answer PDFs")
                    break
                q = cd["q"]
                url = q.get("questionsFilePath") if cd["house"] == "LS" else q.get("files")
                try:
                    pf = c.get(url, ext="pdf")
                except Blocked:
                    raise
                except FetchError as exc:
                    notes.append(f"{key}: {str(exc)[:60]}")
                    continue
                counts["pdfs"] += 1
                text = strip_names(pdf_text(pf.content, max_pages=60))  # no questioner / minister names are stored
                if cd["house"] == "LS":
                    title = (f"Lok Sabha {q.get('lokNo')} {(q.get('type') or '').strip().title()} Q.{q.get('quesNo')}: "
                             f"{(q.get('subjects') or '').strip()}")
                    meta = {"house": "Lok Sabha", "lok_sabha": q.get("lokNo"), "number": q.get("quesNo"),
                            "type": (q.get("type") or "").strip(), "ministry": q.get("ministry"),
                            "subject": (q.get("subjects") or "").strip()}
                else:
                    title = (f"Rajya Sabha session {q.get('ses_no')} {(q.get('qtype') or '').strip().title()} "
                             f"Q.{q.get('qno')}: {q.get('qtitle')}")
                    meta = {"house": "Rajya Sabha", "session": q.get("ses_no"), "number": q.get("qno"),
                            "type": (q.get("qtype") or "").strip(), "ministry": q.get("min_name"),
                            "subject": q.get("qtitle")}
                _, state = ms.store_doc(eng, source=SOURCE, kind="parliament_answer", key=key, url=url, title=title,
                                        published_at=_qdate(cd), body=text, meta=meta, fetch_id=pf.id, sha256=pf.sha256)
                counts["new_docs"] += state == "new"
    except (RobotsDisallowed, Blocked) as exc:
        return {"status": "blocked", "detail": str(exc), "counts": counts}
    except FetchError as exc:
        return {"status": "partial" if counts["ls_searches"] else "unreachable", "detail": str(exc), "counts": counts}
    detail = (f"{counts['candidates']} metro / RRTS questions; {counts['pdfs']} answer PDFs read this run"
              + ("; " + "; ".join(notes[:3]) if notes else ""))
    return {"status": "works", "detail": detail, "counts": counts}


def _qdate(cd: dict) -> str | None:
    q = cd["q"]
    return parse_loose(q.get("date") if cd["house"] == "LS" else q.get("ans_date"))


# answers worth the LLM pass first: status / progress / project-wise tables, newest first
_PRIORITY = re.compile(r"status|progress|projects|network|phase|completion|delay|cost|sanction|approval|expansion|"
                       r"proposal|rrts|namo|corridor", re.I)


def llm_priority(doc: dict) -> tuple:
    subj = (doc.get("meta") or {}).get("subject") or doc.get("title") or ""
    body = doc.get("body") or ""
    table = len(re.findall(r"annexure", body, re.I))
    return (bool(_PRIORITY.search(subj)), table > 0, doc.get("published_at") or "")


_NOT_USEFUL = re.compile(r"safety audit|screen door|encroachment|structural health|passenger rush|\bfares?\b|women|"
                         r"security|ticket|smart card|parking|advertis|employment|recruit|accident|suicide|cctv|wi-?fi|"
                         r"toilet|lift|escalator|feeder|last mile|land of|vibration|noise|power|solar|energy|"
                         r"crime|ridership|footfall|coach|rolling stock|make in india|indigenous", re.I)


def llm_useful(doc: dict) -> bool:
    subj = (doc.get("meta") or {}).get("subject") or doc.get("title") or ""
    return not _NOT_USEFUL.search(subj)
