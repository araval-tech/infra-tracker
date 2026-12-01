"""Enrichment crawlers: PIB (MoRTH / NHAI / PMO / Cabinet releases, ~5 years), Parliament (MoRTH answers) and
news (a rotating query plan). Documents are stored in the shared `documents` table with the same source names and
keys as the seed crawlers (`pib` / `sansad` / `news`), so a release already held is never fetched twice.

Politeness (on top of http.PoliteClient: UA `infra-tracker/0.1`, robots.txt per origin, no Referer, a 401 / 403 / 451
recorded as blocked and never retried with other headers): at least 2.5 s between requests to PIB and sansad.in,
3 s to Bing, 6 s to GDELT, 2 s to any publisher; no captcha pages, no logins.

PIB: the JSON endpoint behind PIB's Advanced Search ("Show More": POST AdvanceSearch.aspx/SearchRecord with a
ministry id and a date window; titles only), paged 50 at a time, one year window at a time; then each release page
whose title passes the ministry's title filter. Backgrounders / factsheets are returned for every ministry by that
endpoint, so records are kept only when their MinistryId is the one searched (or the title is about roads).
Parliament: the Lok Sabha JSON API (subject keyword search, LS 17 + 18), MoRTH answers only, newest first; the
answer's Word file (real tables) else its PDF.
News: Bing News RSS (allowed by robots.txt; personal / non-commercial notice, see docs/architecture.md) and GDELT
DOC (corridors only), queries from the plan in enrich_plan.py; publisher articles fetched only for items that name the
entity and an event word.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from urllib.parse import quote_plus, urlsplit

from selectolax.lexbor import LexborHTMLParser

from . import config, db
from .config import load_projects
from .dates import parse_loose
from .http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from .sources.base import CrawlContext
from .sources.docs import already_have, store_document
from .sources.rail_sansad import strip_names

PIB_BASE = "https://www.pib.gov.in"
PIB_SEARCH_PAGE = PIB_BASE + "/AdvanceSearch.aspx?reg=3&lang=1"
PIB_SEARCH_API = PIB_BASE + "/AdvanceSearch.aspx/SearchRecord"
PIB_PAGE_SIZE = 50
PIB_MAX_PAGES = 80

LS_API = "https://sansad.in/api_ls/question/qetFilteredQuestionsAns"
BING = "https://www.bing.com/news/search?q={q}&format=rss&setlang=en-IN&cc=IN&count=50"
GDELT = ("https://api.gdeltproject.org/api/v2/doc/doc?query={q}&mode=artlist&format=json&maxrecords=75"
         "&timespan=3m&sort=datedesc")

HOST_INTERVALS = {"www.pib.gov.in": 2.5, "pib.gov.in": 2.5, "sansad.in": 2.5, "www.bing.com": 3.0,
                  "api.gdeltproject.org": 6.0, "newindiasamachar.pib.gov.in": 2.5,
                  "integration.rajyasabha.digital": 2.5, "bucketapi.rajyasabha.digital": 2.5}
MIN_INTERVAL = 2.0  # any other host (publishers)


def polite(source: str, run_id: str | None, engine) -> PoliteClient:
    for h, s in HOST_INTERVALS.items():
        if config.HOST_MIN_INTERVAL.get(h, 0) < s:
            config.HOST_MIN_INTERVAL[h] = s
    if config.DEFAULT_MIN_INTERVAL < MIN_INTERVAL:
        config.DEFAULT_MIN_INTERVAL = MIN_INTERVAL
    return PoliteClient(source, run_id, engine=engine)


def _ctx(eng, run_id: str, log=print) -> CrawlContext:
    try:
        projects = load_projects()
    except OSError:
        projects = []
    return CrawlContext(run_id=run_id, engine=eng, projects=projects, log=log)


# ---------------------------------------------------------------------------
# PIB
# ---------------------------------------------------------------------------

# ministry id -> (label, keep-title regex, drop-title regex)
_ROADISH = (r"highway|expressway|corridor|\bN\.?H\.?[\s-]*\d|\bNH\b|national highways?|\broads?\b|bridge|tunnel|bypass|"
            r"flyover|\blane|laning|ring road|interchange|setu|bharatmala|ropeway|elevated|greenfield|"
            r"inaugurat|foundation stone|dedicat\w* to the nation|lays?\b|projects? worth|development works|"
            r"infrastructure projects|connectivity")
PIB_MINISTRIES: dict[int, tuple[str, str, str]] = {
    69: ("MoRTH", _ROADISH + r"|projects?|crore|\bkm\b|construction|completed|progress|nhai|nhidcl|gadkari",
         r"vehicle|licen[cs]e|road safety|fastag|motor vehicles? (?:act|rules)|emission|scrapp|e-?challan|"
         r"insurance|helmet|seat ?belt|driving|swachh|yoga|vigilance|hindi pakhwada|hackathon|bus body|"
         r"hydrogen|ethanol|flex|biofuel|cng|lng|battery|trucks? drivers?|startup|road accidents?|good samaritan"),
    3: ("Prime Minister's Office", r"inaugurat|foundation stone|dedicat|lays?\b|development works|projects? worth|"
                                   r"expressway|highway|corridor|tunnel|bridge|\broads?\b|connectivity",
        r"english rendering|text of|speech|remarks|greets|condol|tweet|interacts?|meets?\b|calls? on|wishes|bows|"
        r"pays? (?:tribute|homage)|telephone|phone call|bilateral|joint statement|mann ki baat|shares glimpses|"
        r"birth anniversary|anniversary|olympic|cricket|chess|medal"),
    61: ("Cabinet", _ROADISH, r"rail|metro|airport|\bport\b|shipping|telecom|power|solar|bonus|mou\b|cadre"),
    62: ("Cabinet Committee Decisions", _ROADISH, r"rail|metro|airport|\bport\b|shipping|telecom|bonus|mou\b"),
    63: ("CCEA", _ROADISH, r"rail|metro|airport|\bport\b|shipping|telecom|bonus|msp|mou\b"),
    70: ("Cabinet Committee on Infrastructure", _ROADISH, r"rail|metro|airport|\bport\b"),
}
_ROAD_TITLE = re.compile(r"highway|expressway|\bN\.?H\.?[\s-]*\d|national highway|bharatmala|ring road|tunnel|"
                         r"\broads? (?:project|network|connectivity)", re.I)


def pib_release_url(module_id: int, note_id: int) -> str:
    if module_id == 6:
        return f"{PIB_BASE}/PressReleasePage.aspx?PRID={note_id}"
    if module_id == 16:
        return f"{PIB_BASE}/FactsheetDetails.aspx?Id={note_id}&ModuleId=16"
    page = {3: "PressNoteDetails", 4: "FaqDetails", 2: "FeaturesDeatils"}.get(module_id, "PressNoteDetails")
    return f"{PIB_BASE}/{page}.aspx?NoteId={note_id}&ModuleId={module_id}"


def pib_key(module_id: int, note_id: int) -> str:
    """Document key: the PRID for press releases (same key as the seed PIB crawler), note-<id> otherwise."""
    return str(note_id) if module_id == 6 else f"note-{note_id}"


def keep_pib(rec: dict, ministry_id: int) -> bool:
    label, keep, drop = PIB_MINISTRIES[ministry_id]
    title = rec.get("title") or ""
    if rec.get("ministry_id") not in (None, ministry_id) and not _ROAD_TITLE.search(title):
        return False  # a backgrounder of another ministry that the endpoint returns for every ministry
    return bool(re.search(keep, title, re.I)) and not re.search(drop, title, re.I)


def _norm(s: str) -> str:
    s = " ".join((s or "").replace("\xa0", " ").split())
    return re.sub(r"\b(\d)\s+(st|nd|rd|th)\b", r"\1\2", s)


def parse_search_records(text: str) -> list[dict]:
    try:
        d = json.loads(text).get("d")
        recs = json.loads(d) if isinstance(d, str) else (d or [])
    except (ValueError, AttributeError, TypeError):
        return []
    out = []
    for r in recs:
        try:
            nid = int(r["PressNoteID"])
        except (KeyError, TypeError, ValueError):
            continue
        mid = r.get("MinistryId")
        out.append({"note_id": nid, "module_id": int(r.get("PressModuleId") or 6), "title": _norm(r.get("Press_Title") or ""),
                    "published_at": parse_loose(r.get("Published_Date")),
                    "ministry_id": int(mid) if str(mid or "").isdigit() else None,
                    "ministry": _norm(r.get("MinstryName") or "")})
    return out


def release_text(html: str) -> dict:
    """{title, ministry, published_at, posted, text}: paragraphs, '- ' list items and '| a | b |' table rows, so
    project lists in <ul> / <table> markup survive."""
    tree = LexborHTMLParser(html)
    ministry = tree.css_first("div.MinistryNameSubhead")
    dt = tree.css_first("div.ReleaseDateSubHeaddateTime")
    posted = _norm(dt.text()) if dt else ""
    m = re.search(r"(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})", posted)
    container = (tree.css_first("div.innner-page-main-about-us-content-right-part") or tree.css_first("div.content-area")
                 or tree.css_first("div#printArea") or tree.body)
    title, lines = "", []
    if container is not None:
        for bad in container.css("script, style, noscript"):
            bad.decompose()
        h = container.css_first("h2") or container.css_first("h1")
        if h is not None:
            title = _norm(h.text())
        for node in container.css("p, li, tr, h3, h4"):
            if node.tag == "tr":
                cells = [_norm(c.text(separator=" ")) for c in node.css("td, th")]
                if any(cells):
                    lines.append("| " + " | ".join(cells) + " |")
                continue
            anc = node.parent
            nested = False
            while anc is not None:
                if anc.tag in ("td", "th") or (node.tag == "p" and anc.tag == "li"):
                    nested = True
                    break
                anc = anc.parent
            if nested:
                continue
            t = _norm(node.text(separator=" "))
            if t and t != title:
                lines.append(("- " if node.tag == "li" else "") + t)
    if not title:
        t = tree.css_first("title")
        title = _norm(t.text()) if t else ""
    if not m and tree.body is not None:
        m = re.search(r"(?:Posted On|Release Date)\s*:?\s*(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})", _norm(tree.body.text()))
    return {"title": title, "ministry": _norm(ministry.text()) if ministry else None,
            "published_at": parse_loose(m.group(1)) if m else None, "posted": posted, "text": "\n".join(dict.fromkeys(lines))}


def _year_windows(start: date, end: date) -> list[tuple[date, date]]:
    out, s = [], start
    while s <= end:
        e = min(date(s.year, 12, 31), end)
        out.append((s, e))
        s = e + timedelta(days=1)
    return out


def pib_search(client, ministry_id: int, start: date, end: date, log=print) -> tuple[list[dict], int]:
    """Every record of one ministry in [start, end] (one year window at a time). Returns (records, requests)."""
    out, n = [], 0
    for s, e in _year_windows(start, end):
        for page in range(1, PIB_MAX_PAGES + 1):
            body = {"moduleid": 0, "ministryId": ministry_id, "text": "", "sday": s.day, "smonth": s.month,
                    "syear": s.year, "eday": e.day, "emonth": e.month, "eyear": e.year, "pageindex": page,
                    "pagesize": PIB_PAGE_SIZE, "langid": 1, "regionid": 3}
            f = client.post(PIB_SEARCH_API, json=body)
            n += 1
            recs = parse_search_records(f.text)
            out.extend(recs)
            if len(recs) < PIB_PAGE_SIZE:
                break
        log(f"[enrich/pib] ministry {ministry_id} {s.year}: "
            f"{sum(1 for r in out if (r['published_at'] or '')[:4] == str(s.year))} records")
    return out, n


def crawl_pib(eng, *, start: date, end: date | None = None, ministries: tuple[int, ...] = (69, 3, 61, 62, 63, 70),
              max_fetch: int | None = None, run_id: str = "enrich-pib", log=print) -> dict:
    end = end or date.today()
    ctx = _ctx(eng, run_id, log)
    counts = {"search_requests": 0, "records": 0, "kept": 0, "already_held": 0, "fetched": 0, "new_docs": 0,
              "errors": 0}
    hits: dict[str, dict] = {}
    try:
        with polite("pib", run_id, eng) as client:
            client.get(PIB_SEARCH_PAGE)
            for mid in ministries:
                recs, n = pib_search(client, mid, start, end, log=log)
                counts["search_requests"] += n
                counts["records"] += len(recs)
                for r in recs:
                    if keep_pib(r, mid):
                        hits.setdefault(pib_key(r["module_id"], r["note_id"]), {**r, "searched_ministry": mid})
            counts["kept"] = len(hits)
            log(f"[enrich/pib] {counts['records']} records, {len(hits)} pass the title filters")
            todo = []
            for key, h in sorted(hits.items(), key=lambda kv: kv[1].get("published_at") or "", reverse=True):
                if already_have(ctx, "pib", key):
                    counts["already_held"] += 1
                    continue
                todo.append((key, h))
            for key, h in todo[: max_fetch or len(todo)]:
                url = pib_release_url(h["module_id"], h["note_id"])
                try:
                    f = client.get(url)
                except (Blocked, RobotsDisallowed):
                    raise
                except FetchError as exc:
                    counts["errors"] += 1
                    log(f"[enrich/pib] {url}: {str(exc)[:120]}")
                    continue
                counts["fetched"] += 1
                st = release_text(f.text)
                _, state = store_document(
                    ctx, source="pib", kind="press_release" if h["module_id"] == 6 else "backgrounder", key=key,
                    url=url, title=st["title"] or h["title"], published_at=st["published_at"] or h["published_at"],
                    body=st["text"], meta={"prid": h["note_id"], "module_id": h["module_id"], "ministry": st["ministry"]
                                           or h["ministry"], "ministry_id": h.get("ministry_id"), "posted": st["posted"],
                                           "list_title": h["title"], "enrich": True,
                                           "searched_ministry": h["searched_ministry"]}, fetch_id=f.id)
                counts["new_docs"] += state == "new"
                if counts["fetched"] % 100 == 0:
                    log(f"[enrich/pib] fetched {counts['fetched']} of {len(todo)}")
    except (Blocked, RobotsDisallowed) as exc:
        counts["blocked"] = str(exc)[:200]
    except FetchError as exc:
        counts["error"] = str(exc)[:200]
    return counts


def crawl_pib_keywords(eng, keywords, *, start: date, end: date | None = None, max_fetch: int | None = None,
                       run_id: str = "enrich-pib-kw", log=print) -> dict:
    """Title searches across every ministry (PIB backgrounders, PMO and state-office releases about a road project
    that the ministry searches miss). Kept when the title passes the road filter."""
    end = end or date.today()
    ctx = _ctx(eng, run_id, log)
    counts = {"search_requests": 0, "records": 0, "kept": 0, "already_held": 0, "fetched": 0, "new_docs": 0,
              "errors": 0}
    hits: dict[str, dict] = {}
    try:
        with polite("pib", run_id, eng) as client:
            client.get(PIB_SEARCH_PAGE)
            for kw in keywords:
                for s, e in _year_windows(start, end):
                    for page in range(1, PIB_MAX_PAGES + 1):
                        body = {"moduleid": 0, "ministryId": None, "text": kw, "sday": s.day, "smonth": s.month,
                                "syear": s.year, "eday": e.day, "emonth": e.month, "eyear": e.year, "pageindex": page,
                                "pagesize": PIB_PAGE_SIZE, "langid": 1, "regionid": 3}
                        f = client.post(PIB_SEARCH_API, json=body)
                        counts["search_requests"] += 1
                        recs = parse_search_records(f.text)
                        counts["records"] += len(recs)
                        for r in recs:
                            if _ROAD_TITLE.search(r["title"]) and not re.search(PIB_MINISTRIES[69][2], r["title"], re.I):
                                hits.setdefault(pib_key(r["module_id"], r["note_id"]), {**r, "searched_ministry": None,
                                                                                        "keyword": kw})
                        if len(recs) < PIB_PAGE_SIZE:
                            break
                log(f"[enrich/pib] keyword '{kw}': {len(hits)} road titles so far")
            counts["kept"] = len(hits)
            todo = [(k, h) for k, h in sorted(hits.items(), key=lambda kv: kv[1].get("published_at") or "", reverse=True)
                    if not already_have(ctx, "pib", k)]
            counts["already_held"] = len(hits) - len(todo)
            for key, h in todo[: max_fetch or len(todo)]:
                url = pib_release_url(h["module_id"], h["note_id"])
                try:
                    f = client.get(url)
                except (Blocked, RobotsDisallowed):
                    raise
                except FetchError as exc:
                    counts["errors"] += 1
                    log(f"[enrich/pib] {url}: {str(exc)[:120]}")
                    continue
                counts["fetched"] += 1
                st = release_text(f.text)
                _, state = store_document(
                    ctx, source="pib", kind="press_release" if h["module_id"] == 6 else "backgrounder", key=key,
                    url=url, title=st["title"] or h["title"], published_at=st["published_at"] or h["published_at"],
                    body=st["text"], meta={"prid": h["note_id"], "module_id": h["module_id"],
                                           "ministry": st["ministry"] or h["ministry"], "ministry_id": h.get("ministry_id"),
                                           "posted": st["posted"], "list_title": h["title"], "enrich": True,
                                           "keyword": h["keyword"]}, fetch_id=f.id)
                counts["new_docs"] += state == "new"
    except (Blocked, RobotsDisallowed) as exc:
        counts["blocked"] = str(exc)[:200]
    except FetchError as exc:
        counts["error"] = str(exc)[:200]
    return counts


# ---------------------------------------------------------------------------
# Parliament (Lok Sabha, MoRTH answers)
# ---------------------------------------------------------------------------

LS_TERMS = ["Highway", "Expressway", "Bharatmala", "National Highways", "Road Projects", "Highway Projects",
            "Corridor", "NH", "Projects", "Delay", "Roads"]
_SUBJECT_KEEP = re.compile(r"highway|expressway|bharatmala|corridor|\bnh|road|project|bridge|tunnel|bypass|lane|"
                           r"delay|cost|completion|construction|connectivity|ring road|flyover|toll", re.I)
_SUBJECT_DROP = re.compile(r"accident|safety|vehicle|licen[cs]e|fastag|driver|emission|scrapp|helmet|challan|"
                           r"electric|insurance|permit|registration", re.I)
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DOCX_MAX = 20_000_000


def docx_text(content: bytes) -> str:
    """Word answer as text: paragraphs as lines, table rows as '| a | b |'. ValueError for unsafe / invalid files."""
    z = zipfile.ZipFile(io.BytesIO(content))
    info = z.getinfo("word/document.xml")
    if info.file_size > DOCX_MAX:
        raise ValueError("document.xml too large")
    raw = z.read("word/document.xml")
    if b"<!DOCTYPE" in raw[:4096] or b"<!ENTITY" in raw:
        raise ValueError("DTD in document.xml")
    root = ET.fromstring(raw)
    lines: list[str] = []

    def ptext(p) -> str:
        return "".join((t.text or "") if t.tag == W + "t" else " " for t in p.iter() if t.tag in (W + "t", W + "tab"))

    def walk(el):
        for child in el:
            if child.tag == W + "p":
                t = " ".join(ptext(child).split())
                if t:
                    lines.append(t)
            elif child.tag == W + "tbl":
                for tr in child.findall(W + "tr"):
                    cells = [" ".join(" ".join(ptext(p) for p in tc.iter(W + "p")).split()) for tc in tr.findall(W + "tc")]
                    if any(cells):
                        lines.append("| " + " | ".join(cells) + " |")
            elif child.tag in (W + "body", W + "sdt", W + "sdtContent", W + "customXml"):
                walk(child)

    walk(root)
    return "\n".join(lines)


def pdf_text(content: bytes, max_pages: int = 60) -> str:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(content))
        return "\n".join((p.extract_text() or "") for p in reader.pages[:max_pages])
    except Exception as exc:  # noqa: BLE001 - malformed PDFs are common
        return f"[pdf text extraction failed: {type(exc).__name__}]"


def ls_key(q: dict) -> str:
    """Same key as sources/sansad.py: LS<lok>-<U|S><no>-<dd.mm.yyyy>."""
    return f"LS{q.get('lokNo')}-{(q.get('type') or '')[:1]}{q.get('quesNo')}-{q.get('date')}"


def keep_ls(q: dict) -> bool:
    ministry = (q.get("ministry") or "").upper()
    subj = q.get("subjects") or ""
    return ("ROAD TRANSPORT" in ministry or "HIGHWAY" in ministry) and bool(_SUBJECT_KEEP.search(subj)) \
        and not _SUBJECT_DROP.search(subj)


def crawl_sansad(eng, *, lok_sabhas=(18, 17), terms=LS_TERMS, max_docs: int = 400, since: str | None = None,
                 run_id: str = "enrich-sansad", log=print) -> dict:
    ctx = _ctx(eng, run_id, log)
    counts = {"searches": 0, "candidates": 0, "already_held": 0, "fetched": 0, "new_docs": 0, "errors": 0}
    cands: dict[str, dict] = {}
    try:
        with polite("sansad", run_id, eng) as client:
            for ls in lok_sabhas:
                for term in terms:
                    page = 1
                    while page <= 6:
                        f = client.get(LS_API, params={"loksabhaNo": ls, "pageNo": page, "pageSize": 500,
                                                       "locale": "en", "keyWord": term})
                        counts["searches"] += 1
                        try:
                            payload = json.loads(f.text)
                        except ValueError:
                            break
                        block = payload[0] if isinstance(payload, list) and payload else (payload or {})
                        items = block.get("listOfQuestions") or []
                        total = int(block.get("totalRecordSize") or len(items))
                        for q in items:
                            if keep_ls(q) and (q.get("questionsDocPath") or q.get("questionsFilePath")):
                                cands.setdefault(ls_key(q), q)
                        if page * 500 >= total or not items:
                            break
                        page += 1
            counts["candidates"] = len(cands)
            log(f"[enrich/sansad] {len(cands)} MoRTH answers on highway subjects")

            def qdate(q):
                return parse_loose(q.get("date")) or ""
            ordered = sorted(cands.items(), key=lambda kv: qdate(kv[1]), reverse=True)
            for key, q in ordered:
                if since and qdate(q) < since:
                    continue
                if already_have(ctx, "sansad", key):
                    counts["already_held"] += 1
                    continue
                if counts["fetched"] >= max_docs:
                    break
                text, url, fetch_id = "", None, None
                for kind, u in (("docx", q.get("questionsDocPath")), ("pdf", q.get("questionsFilePath"))):
                    if not u:
                        continue
                    try:
                        pf = client.get(u, ext=kind)
                    except (Blocked, RobotsDisallowed):
                        raise
                    except FetchError as exc:
                        counts["errors"] += 1
                        log(f"[enrich/sansad] {key}: {str(exc)[:100]}")
                        continue
                    try:
                        text = docx_text(pf.content) if kind == "docx" else pdf_text(pf.content)
                    except (ValueError, KeyError, zipfile.BadZipFile, ET.ParseError):
                        text = ""
                    if text and not text.startswith("[pdf text extraction failed"):
                        url, fetch_id = q.get("questionsFilePath") or u, pf.id
                        break
                if not text:
                    continue
                text = strip_names(text)
                counts["fetched"] += 1
                title = (f"Lok Sabha {q.get('lokNo')} {(q.get('type') or '').title()} Q.{q.get('quesNo')}: "
                         f"{(q.get('subjects') or '').strip()}")
                meta = {"house": "Lok Sabha", "lok_sabha": q.get("lokNo"), "session": q.get("sessionNo"),
                        "number": q.get("quesNo"), "type": q.get("type"), "ministry": q.get("ministry"),
                        "subject": q.get("subjects"), "enrich": True}  # member names are not stored
                _, state = store_document(ctx, source="sansad", kind="parliament_question", key=key, url=url,
                                          title=title, published_at=qdate(q) or None, body=text, meta=meta,
                                          fetch_id=fetch_id)
                counts["new_docs"] += state == "new"
                if counts["fetched"] % 50 == 0:
                    log(f"[enrich/sansad] fetched {counts['fetched']}")
    except (Blocked, RobotsDisallowed) as exc:
        counts["blocked"] = str(exc)[:200]
    except FetchError as exc:
        counts["error"] = str(exc)[:200]
    return counts


# ---------------------------------------------------------------------------
# Rajya Sabha answers of the road ministry (title search; the answer PDF carries its annexures)
# ---------------------------------------------------------------------------

RS_API = "https://integration.rajyasabha.digital/rsdebate/api/question/search-questions"
RS_TERMS = ["Highways", "Highway", "Expressway", "Expressways", "Bharatmala", "Corridor", "Corridors", "Road", "Roads",
            "NH", "NHs", "Bypass", "Bridge", "Bridges", "Tunnel", "Tunnels", "Projects", "Flyover", "Ring"]
RS_SESSION_FROM = 263  # the first session of the 18th Lok Sabha's term (2024); older sessions on request
_RS_SAFE = re.compile(r"^[A-Za-z0-9 \-]{2,40}$")


def rs_key(r: dict) -> str:
    """Same key as sources/sansad.py: RS<session>-<U|S><no>-<dd.mm.yyyy>."""
    return f"RS{r.get('ses_no')}-{(r.get('qtype') or '').strip()[:1]}{r.get('qno')}-{r.get('ans_date')}"


def keep_rs(r: dict) -> bool:
    title = r.get("qtitle") or ""
    return "ROAD TRANSPORT" in (r.get("min_name") or "").upper() and bool(r.get("files")) \
        and bool(_SUBJECT_KEEP.search(title)) and not _SUBJECT_DROP.search(title)


def pdf_text_with_tables(content: bytes, max_pages: int = 80) -> str:
    """An answer PDF as text: the narrative as lines and every ruled table row as '| a | b |' (the form docx_text
    gives for Word answers), so annexure tables keep their columns. Falls back to plain text when the PDF has no
    readable tables or pdfplumber fails."""
    import logging

    logging.getLogger("pdfminer").setLevel(logging.ERROR)
    try:
        import pdfplumber

        out: list[str] = []
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages[:max_pages]:
                tables = page.find_tables()
                boxes = [t.bbox for t in tables]

                def outside(obj, boxes=boxes):
                    x, y = (obj["x0"] + obj["x1"]) / 2, (obj["top"] + obj["bottom"]) / 2
                    return not any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in boxes)
                text = (page.filter(outside) if boxes else page).extract_text() or ""
                out.extend(ln for ln in (" ".join(l.split()) for l in text.splitlines()) if ln)
                for t in tables:
                    for row in t.extract():
                        cells = [" ".join(str(c or "").split()) for c in row]
                        if any(cells):
                            out.append("| " + " | ".join(cells) + " |")
        text = "\n".join(out)
        if text.strip():
            return text
    except Exception:  # noqa: BLE001 - malformed PDFs are common; the plain reader is the fallback
        pass
    return pdf_text(content, max_pages)


def crawl_rajya_sabha(eng, *, terms=RS_TERMS, session_from: int = RS_SESSION_FROM, session_to: int = 300,
                      max_docs: int = 150, run_id: str = "enrich-sansad-rs", log=print) -> dict:
    """Road-ministry answers in the Rajya Sabha whose title is about highways: the title search (one request per
    term and page), then each answer PDF not held yet. Stored like the Lok Sabha answers (source `sansad`, kind
    `parliament_question`, the same key as sources/sansad.py); member names are not stored."""
    ctx = _ctx(eng, run_id, log)
    counts = {"searches": 0, "candidates": 0, "already_held": 0, "fetched": 0, "new_docs": 0, "errors": 0,
              "with_tables": 0}
    cands: dict[str, dict] = {}
    try:
        with polite("sansad", run_id, eng) as client:
            for term in terms:
                if not _RS_SAFE.match(term):
                    continue
                page = 1
                while page <= 5:
                    try:
                        f = client.get(RS_API, params={"sessionFrom": session_from, "sessionTo": session_to,
                                                       "searchParam": term, "searchOn": "title",
                                                       "matchesOn": "anyWords", "page": page, "size": 200})
                    except (Blocked, RobotsDisallowed):
                        raise
                    except FetchError as exc:
                        counts["errors"] += 1
                        log(f"[enrich/sansad-rs] search {term!r}: {str(exc)[:100]}")
                        break
                    counts["searches"] += 1
                    try:
                        payload = json.loads(f.text) or {}
                    except ValueError:
                        break
                    recs = payload.get("records") or []
                    for r in recs:
                        if keep_rs(r):
                            cands.setdefault(rs_key(r), r)
                    if page >= int((payload.get("_metadata") or {}).get("totalPages") or 1) or not recs:
                        break
                    page += 1
            counts["candidates"] = len(cands)
            log(f"[enrich/sansad-rs] {len(cands)} MoRTH answers on highway titles (sessions {session_from}+)")
            ordered = sorted(cands.items(), key=lambda kv: kv[1].get("adate") or "", reverse=True)
            for key, r in ordered:
                if already_have(ctx, "sansad", key):
                    counts["already_held"] += 1
                    continue
                if counts["fetched"] >= max_docs:
                    break
                try:
                    pf = client.get(r["files"], ext="pdf")
                except (Blocked, RobotsDisallowed):
                    raise
                except FetchError as exc:
                    counts["errors"] += 1
                    log(f"[enrich/sansad-rs] {key}: {str(exc)[:100]}")
                    continue
                if not pf.content.startswith(b"%PDF"):
                    counts["errors"] += 1
                    continue
                text = pdf_text_with_tables(pf.content)
                if not text or text.startswith("[pdf text extraction failed"):
                    counts["errors"] += 1
                    continue
                text = strip_names(text)
                counts["fetched"] += 1
                counts["with_tables"] += "\n| " in text
                qtype = (r.get("qtype") or "").strip()
                title = f"Rajya Sabha session {r.get('ses_no')} {qtype.title()} Q.{r.get('qno')}: {(r.get('qtitle') or '').strip()}"
                meta = {"house": "Rajya Sabha", "session": r.get("ses_no"), "number": r.get("qno"), "type": qtype,
                        "ministry": r.get("min_name"), "subject": r.get("qtitle"), "enrich": True}  # no member names
                _, state = store_document(ctx, source="sansad", kind="parliament_question", key=key, url=r["files"],
                                          title=title, published_at=(r.get("adate") or "")[:10] or
                                          parse_loose(r.get("ans_date")), body=text, meta=meta, fetch_id=pf.id)
                counts["new_docs"] += state == "new"
                if counts["fetched"] % 25 == 0:
                    log(f"[enrich/sansad-rs] fetched {counts['fetched']}")
    except (Blocked, RobotsDisallowed) as exc:
        counts["blocked"] = str(exc)[:200]
    except FetchError as exc:
        counts["error"] = str(exc)[:200]
    return counts


# ---------------------------------------------------------------------------
# News (query plan)
# ---------------------------------------------------------------------------

EVENT_WORDS = re.compile(r"inaugurat|opened|open(?:s|ing)? (?:to|for) (?:traffic|public|vehicles)|thrown open|trial run|"
                         r"testing basis|dedicat|foundation stone|completed|completion|awarded|letter of award|\bloa\b|"
                         r"terminat|re-?tender|sanction|approv|cost|crore|delay|deadline|appointed date|commission",
                         re.I)


def _strip_html(s: str) -> str:
    if not s:
        return ""
    if "<" in s:
        s = LexborHTMLParser(s).text(separator=" ")
    return " ".join(s.split())


def parse_bing(xml_text: str) -> list[dict]:
    from .sources.news import parse_bing_rss
    return parse_bing_rss(xml_text)


def parse_gdelt(text: str) -> list[dict]:
    from .sources.news import parse_gdelt as pg
    return pg(text)


def crawl_news(eng, plan: list[dict], *, max_articles: int = 60, gdelt: bool = True, run_id: str = "enrich-news",
               relevant=None, log=print) -> dict:
    """plan: [{id, entity_id, backend, query, terms: [regex]}]. Stores items whose title + snippet match the entity's
    terms; fetches the article (robots checked per host) for those that also carry an event word.
    `relevant(item_text, plan_row) -> bool` overrides the default term test."""
    from .sources.news import article_text
    from . import enrich_store as es

    ctx = _ctx(eng, run_id, log)
    counts = {"queries_bing": 0, "queries_gdelt": 0, "items": 0, "relevant": 0, "articles": 0, "new_docs": 0,
              "errors": 0}
    status: dict[str, str] = {}
    fetched_articles = 0
    with polite("news", run_id, eng) as client:
        for row in plan:
            backend = row["backend"]
            if status.get(backend, "").startswith(("blocked", "stopped")):
                continue
            if backend == "gdelt" and not gdelt:
                continue
            q = row["query"]
            url = (BING.format(q=quote_plus(q)) if backend == "bing"
                   else GDELT.format(q=quote_plus(q).replace("+", "%20")))
            try:
                f = client.get(url)
            except RobotsDisallowed:
                status[backend] = "blocked by robots.txt"
                continue
            except Blocked as exc:
                status[backend] = f"blocked by the site ({str(exc)[:40]})"
                continue
            except FetchError as exc:
                counts["errors"] += 1
                if backend == "gdelt":
                    status[backend] = f"stopped after an error ({str(exc)[:40]})"
                continue
            counts[f"queries_{backend}"] += 1
            try:
                items = parse_bing(f.text) if backend == "bing" else parse_gdelt(f.text)
            except ET.ParseError:
                items = []
                if "limit requests" in f.text.lower():
                    status[backend] = "stopped: rate limited"
            counts["items"] += len(items)
            kept = 0
            for it in items:
                if not it.get("url"):
                    continue
                text = f"{it.get('title') or ''}. {it.get('description') or ''}"
                ok = relevant(text, row) if relevant else any(re.search(t, text, re.I) for t in row.get("terms") or [])
                if not ok:
                    continue
                kept += 1
                counts["relevant"] += 1
                if already_have(ctx, "news", it["url"]):
                    continue
                body, fetch_id = it.get("description") or "", None
                if fetched_articles < max_articles and EVENT_WORDS.search(text):
                    try:
                        af = client.get(it["url"])
                        fetched_articles += 1
                        if "html" in (af.content_type or ""):
                            txt = article_text(af.text)
                            if txt:
                                body = (it.get("description") or "") + "\n" + txt
                        fetch_id = af.id
                    except (RobotsDisallowed, FetchError):
                        pass
                _, state = store_document(
                    ctx, source="news", kind="news", key=it["url"], url=it["url"], title=it.get("title") or "",
                    published_at=it.get("published_at"), body=body,
                    meta={"publisher": it.get("publisher"), "backend": backend, "query": q, "enrich": True,
                          "entity_hint": row["entity_id"]}, fetch_id=fetch_id)
                counts["new_docs"] += state == "new"
            with eng.begin() as conn:
                conn.execute(es.enrich_news_plan.update().where(es.enrich_news_plan.c.id == row["id"]).values(
                    last_run_at=db.now_iso(), last_items=kept, runs=(row.get("runs") or 0) + 1, updated_at=db.now_iso()))
    counts["articles"] = fetched_articles
    counts["backends"] = status or {"bing": "ok", "gdelt": "ok" if gdelt else "off"}
    return counts


def fetch_page(eng, url: str, *, source: str = "curated", run_id: str = "enrich-curated") -> tuple[str | None, str | None]:
    """One polite GET (robots-checked); returns (text, fetch_id) or (None, None)."""
    try:
        with polite(source, run_id, eng) as client:
            f = client.get(url)
            return f.text, f.id
    except (FetchError, RobotsDisallowed):
        return None, None


def host_of(url: str | None) -> str:
    return urlsplit(url or "").netloc.lower()

