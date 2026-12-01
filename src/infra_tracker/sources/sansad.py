"""Parliament questions (sansad.in), Lok Sabha 17/18 + Rajya Sabha title search.

Lok Sabha: GET https://sansad.in/api_ls/question/qetFilteredQuestionsAns
  (loksabhaNo, pageNo, pageSize, locale, keyWord). keyWord matches the SUBJECT only,
  so we search broad subjects ("563", "Telangana", place names), keep road-ministry
  questions about highways, download the answer PDF and look for the project inside.
Rajya Sabha: GET https://integration.rajyasabha.digital/rsdebate/api/question/search-questions
  (title search). The rsdoc.nic.in full-text endpoint takes a raw SQL WHERE fragment
  from the browser; we deliberately do not use it.
"""

from __future__ import annotations

import io
import re

from ..dates import parse_loose
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from .base import BLOCKED, ROBOTS, CrawlContext, SourceResult
from .docs import already_have, store_document
from .rail_sansad import strip_names

SOURCE = "sansad"
LS_API = "https://sansad.in/api_ls/question/qetFilteredQuestionsAns"
RS_API = "https://integration.rajyasabha.digital/rsdebate/api/question/search-questions"
LS_TERMS = ["563", "Telangana", "Jagtial", "Jagityal", "Karimnagar"]
RS_TERMS = ["Jagtial", "Jagityal", "Karimnagar", "563"]
LOK_SABHAS = [17, 18]

_ROAD = re.compile(r"highway|\bnh\b|\bnhs\b|road|563|jag|karimnagar|bharatmala|corridor", re.I)
_SAFE = re.compile(r"^[A-Za-z0-9 \-]{2,40}$")


def pdf_text(content: bytes, max_pages: int = 40) -> str:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(content))
        pages = reader.pages[:max_pages]
        return "\n".join((p.extract_text() or "") for p in pages)
    except Exception as exc:  # malformed PDFs are common; never fatal
        return f"[pdf text extraction failed: {type(exc).__name__}]"


def ls_candidates(payload) -> tuple[list[dict], int]:
    block = payload[0] if isinstance(payload, list) and payload else (payload or {})
    items = block.get("listOfQuestions") or []
    total = int(block.get("totalRecordSize") or len(items))
    return items, total


def keep_ls(q: dict) -> bool:
    ministry = (q.get("ministry") or "").upper()
    subj = q.get("subjects") or ""
    return ("ROAD TRANSPORT" in ministry or "HIGHWAY" in ministry) and bool(_ROAD.search(subj))


class Sansad:
    name = SOURCE
    label = "Parliament Q&A (sansad.in LS API + Rajya Sabha title search)"

    def crawl(self, ctx: CrawlContext) -> SourceResult:
        counts = {"ls_searches": 0, "ls_candidates": 0, "rs_searches": 0, "rs_candidates": 0,
                  "pdfs_fetched": 0, "new_docs": 0, "mentions": 0}
        max_pdfs = int(ctx.options.get("max_pdfs", 60))
        cands: dict[str, dict] = {}
        notes = []
        try:
            with PoliteClient(SOURCE, ctx.run_id, engine=ctx.engine) as client:
                # ---- Lok Sabha
                for ls in LOK_SABHAS:
                    for term in LS_TERMS:
                        page = 1
                        while True:
                            f = client.get(LS_API, params={"loksabhaNo": ls, "pageNo": page, "pageSize": 500,
                                                           "locale": "en", "keyWord": term})
                            counts["ls_searches"] += 1
                            items, total = ls_candidates(_json(f))
                            for q in items:
                                if not keep_ls(q) or not q.get("questionsFilePath"):
                                    continue
                                key = f"LS{q.get('lokNo')}-{q.get('type', '')[:1]}{q.get('quesNo')}-{q.get('date')}"
                                cands.setdefault(key, {"house": "LS", "q": q, "terms": []})["terms"].append(term)
                            if page * 500 >= total or not items:
                                break
                            page += 1
                # ---- Rajya Sabha (title search)
                for term in RS_TERMS:
                    if not _SAFE.match(term):
                        continue
                    try:
                        f = client.get(RS_API, params={"sessionFrom": 200, "sessionTo": 275, "searchParam": term,
                                                       "searchOn": "title", "matchesOn": "anyWords", "page": 1,
                                                       "size": 200})
                    except FetchError as exc:  # incl. Blocked: recorded, never retried with other headers
                        notes.append(f"RS search failed: {exc}")
                        break
                    counts["rs_searches"] += 1
                    for r in (_json(f) or {}).get("records", []) or []:
                        if "ROAD" not in (r.get("min_name") or "").upper() or not r.get("files"):
                            continue
                        key = f"RS{r.get('ses_no')}-{(r.get('qtype') or '').strip()[:1]}{r.get('qno')}-{r.get('ans_date')}"
                        cands.setdefault(key, {"house": "RS", "q": r, "terms": []})["terms"].append(term)
                counts["ls_candidates"] = sum(1 for c in cands.values() if c["house"] == "LS")
                counts["rs_candidates"] = sum(1 for c in cands.values() if c["house"] == "RS")
                ctx.log(f"[sansad] {counts['ls_candidates']} LS + {counts['rs_candidates']} RS road-ministry questions to check")
                # ---- answers: newest first, skip ones already stored
                ordered = sorted(cands.items(), key=lambda kv: _qdate(kv[1]) or "", reverse=True)
                for key, c in ordered:
                    if already_have(ctx, SOURCE, key) and not ctx.options.get("refetch"):
                        continue
                    if counts["pdfs_fetched"] >= max_pdfs:
                        notes.append(f"stopped after {max_pdfs} answer PDFs (raise --max-pdfs)")
                        break
                    q = c["q"]
                    url = q.get("questionsFilePath") if c["house"] == "LS" else q.get("files")
                    try:
                        pf = client.get(url, ext="pdf")
                    except FetchError as exc:
                        notes.append(f"{key}: {exc}")
                        continue
                    counts["pdfs_fetched"] += 1
                    text = strip_names(pdf_text(pf.content))  # no questioner / minister names are stored
                    if re.search(r"jag[i]?t[i]?y?a?al|58\.866", text, re.I):
                        counts["mentions"] += 1
                    if c["house"] == "LS":
                        title = f"Lok Sabha {q.get('lokNo')} {q.get('type', '').title()} Q.{q.get('quesNo')}: {(q.get('subjects') or '').strip()}"
                        meta = {"house": "Lok Sabha", "lok_sabha": q.get("lokNo"), "session": q.get("sessionNo"),
                                "number": q.get("quesNo"), "type": q.get("type"),
                                "ministry": q.get("ministry"), "terms": c["terms"]}
                    else:
                        title = f"Rajya Sabha session {q.get('ses_no')} {(q.get('qtype') or '').strip().title()} Q.{q.get('qno')}: {q.get('qtitle')}"
                        meta = {"house": "Rajya Sabha", "session": q.get("ses_no"), "number": q.get("qno"),
                                "type": (q.get("qtype") or "").strip(),
                                "ministry": q.get("min_name"), "terms": c["terms"]}
                    _, state = store_document(ctx, source=SOURCE, kind="parliament_question", key=key, url=url,
                                              title=title, published_at=_qdate(c), body=text, meta=meta,
                                              fetch_id=pf.id)
                    counts["new_docs"] += state == "new"
        except RobotsDisallowed as exc:
            return SourceResult("blocked", str(exc), counts, reason=ROBOTS)
        except Blocked as exc:
            return SourceResult("blocked", str(exc), counts, reason=BLOCKED)
        except FetchError as exc:
            return SourceResult("partial", str(exc), counts)
        detail = (f"LS 17–18 subject search + RS title search; {counts['pdfs_fetched']} answer PDFs read, "
                  f"{counts['mentions']} mention Jagtial/58.866 km")
        if notes:
            detail += "; " + "; ".join(notes[:3])
        return SourceResult("works", detail, counts)


def _json(f):
    import json

    try:
        return json.loads(f.text)
    except ValueError:
        return None


def _qdate(c: dict) -> str | None:
    q = c["q"]
    return parse_loose(q.get("date") if c["house"] == "LS" else q.get("ans_date"))
