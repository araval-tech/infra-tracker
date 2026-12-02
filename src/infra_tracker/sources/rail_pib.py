"""PIB: Cabinet / CCEA approvals of railway projects, Ministry of Railways releases and PIB backgrounders.

Search: the same JSON endpoint PIB's Advanced Search page calls for "Show More"
(POST AdvanceSearch.aspx/SearchRecord {text, ministryId, dates, pageindex, pagesize}); no captcha, title matches only.
Releases: PressReleasePage.aspx?PRID=… (press releases), PressNoteDetails.aspx?NoteId=…&ModuleId=3 (backgrounders).
Each page is stored in the raw store (data/raw/rail_pib/…, sha256) and as a `documents` row (source `rail_pib`) whose
body is a structured text rendering: paragraphs, "- " list items and "| a | b |" table rows, so project lists in
<ol>/<table> markup survive (the seed's PIB parser keeps <p> only).

Parsing a Cabinet release into projects is `parse_cabinet_release` (deterministic; tested on saved releases).
"""

from __future__ import annotations

import json
import re
from datetime import date

from selectolax.lexbor import LexborHTMLParser

from ..dates import parse_loose
from ..http import Blocked, FetchError, RobotsDisallowed
from . import rail_common as rc

SOURCE = "rail_pib"
HOST = "www.pib.gov.in"
BASE = "https://www.pib.gov.in"
SEARCH_PAGE = BASE + "/AdvanceSearch.aspx?reg=3&lang=1"
SEARCH_API = BASE + "/AdvanceSearch.aspx/SearchRecord"
MINISTRY_IDS = {"cabinet": 61, "cabinet_decisions": 62, "ccea": 63, "cci": 70, "railways": 23}
PAGE_SIZE = 10
MAX_PAGES = 40

# A Cabinet release about railway works (new lines, doubling, multitracking, gauge conversion, DFC, HSR)
_RAIL_WORKS = re.compile(r"\brail|doubling|double line|electrified line|multi[- ]?tracking|tripling|quadrupling|\bgauge conversion|freight corridor|"
                         r"high[- ]speed|bullet|\b(?:new|3rd|third|4th|fourth) lines?\b|\blines? projects?\b", re.I)
_NOT_WORKS = re.compile(r"metro|rrts|regional rapid|bonus|\bplb\b|memorandum|\bmou\b|cadre|spectrum|zone\b|zone at|"
                        r"leas(?:e|ing)|warehous|vice chancellor|employees|condole|restructur|station(?:s)? (?:re)?develop|"
                        r"redevelopment|cooperation|divisional jurisdiction|underwater tunnel|road underwater|"
                        r"administrative arrangement|status to|pact with|kisan rail|convention committee|university|"
                        r"guarantee|doubling (?:of )?(?:farmers|investment|income)", re.I)
_APPROVAL = re.compile(r"\bapprove[ds]?\b|\bapproval\b", re.I)


def release_url(module_id: int, note_id: int) -> str:
    if module_id == 6:
        return f"{BASE}/PressReleasePage.aspx?PRID={note_id}"
    if module_id == 16:
        return f"{BASE}/FactsheetDetails.aspx?Id={note_id}&ModuleId=16"
    page = {3: "PressNoteDetails", 4: "FaqDetails", 2: "FeaturesDeatils"}.get(module_id, "PressNoteDetails")
    return f"{BASE}/{page}.aspx?NoteId={note_id}&ModuleId={module_id}"


def is_cabinet_rail_works(title: str, *, by_cabinet: bool = False) -> bool:
    """Cabinet/CCEA approval of railway works (not metro/RRTS, bonuses, MoUs, stations or organisation). `by_cabinet`:
    the release was issued by the Cabinet / CCEA, so its title need not say 'approves' ('Bhatni-Aurnihar Line Doubling
    with Electrification')."""
    t = title or ""
    return bool((by_cabinet or _APPROVAL.search(t)) and _RAIL_WORKS.search(t) and not _NOT_WORKS.search(t))


# ---------------------------------------------------------------------------
# page -> structured text
# ---------------------------------------------------------------------------

def _norm(s: str) -> str:
    s = " ".join((s or "").replace("\xa0", " ").split())
    return re.sub(r"\b(\d)\s+(st|nd|rd|th)\b", r"\1\2", s)  # '4<sup>th</sup>' rendered as '4 th'


def _inside(node, tags: tuple[str, ...]) -> bool:
    a = node.parent
    while a is not None:
        if a.tag in tags:
            return True
        a = a.parent
    return False


def struct_text(html: str) -> dict:
    """{title, ministry, published_at, posted, text}: text has paragraphs, '- ' list items and '| a | b |' table rows."""
    tree = LexborHTMLParser(html)
    ministry = tree.css_first("div.MinistryNameSubhead")
    dt = tree.css_first("div.ReleaseDateSubHeaddateTime")
    posted = _norm(dt.text()) if dt else ""
    m = re.search(r"(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})", posted)
    container = (tree.css_first("div.innner-page-main-about-us-content-right-part") or tree.css_first("div.content-")
                 or tree.css_first("div#printArea") or tree.css_first("div.content-area") or tree.body)
    title = ""
    lines: list[str] = []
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
            elif node.tag == "li":
                if _inside(node, ("td", "th")):
                    continue
                t = _norm(node.text(separator=" "))
                if t:
                    lines.append("- " + t)
            else:
                if _inside(node, ("td", "th", "li")):
                    continue
                t = _norm(node.text(separator=" "))
                if t and t != title:
                    lines.append(t)
    if not title:
        t = tree.css_first("title")
        title = _norm(t.text()) if t else ""
    if not m:  # backgrounders put the date elsewhere
        mm = re.search(r"(?:Posted On|Release Date)\s*:?\s*(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})", _norm(tree.body.text()) if tree.body else "")
        m = mm
    return {"title": title, "ministry": _norm(ministry.text()) if ministry else None,
            "published_at": parse_loose(m.group(1)) if m else None, "posted": posted, "text": "\n".join(lines)}


# ---------------------------------------------------------------------------
# crawl: search + fetch + store
# ---------------------------------------------------------------------------

def search(client, text: str, ministry_id: int | None, start: date, end: date, log=print) -> list[dict]:
    """Every result for one title search (paged JSON). [{note_id, module_id, title, published_at}]"""
    out = []
    for page in range(1, MAX_PAGES + 1):
        body = {"moduleid": 0, "ministryId": ministry_id, "text": text, "sday": start.day, "smonth": start.month,
                "syear": start.year, "eday": end.day, "emonth": end.month, "eyear": end.year, "pageindex": page,
                "pagesize": PAGE_SIZE, "langid": 1, "regionid": 3}
        f = client.post(SEARCH_API, json=body)
        try:
            d = json.loads(f.text).get("d")
            recs = json.loads(d) if isinstance(d, str) else (d or [])
        except (ValueError, AttributeError):
            recs = []
        for r in recs:
            out.append({"note_id": int(r["PressNoteID"]), "module_id": int(r.get("PressModuleId") or 6),
                        "title": _norm(r.get("Press_Title") or ""), "published_at": parse_loose(r.get("Published_Date"))})
        if len(recs) < PAGE_SIZE:
            break
    return out


def crawl(ctx, cfg: dict, log=print) -> dict:
    """Search PIB for the configured queries, fetch every matching release not stored yet, store it.
    Returns counts + the list of (doc id, kind) stored or already held."""
    from .docs import already_have, doc_id, store_document

    pcfg = cfg.get("pib", {})
    start = date.fromisoformat(pcfg.get("start", "2019-01-01"))
    end = date.today()
    counts = {"searches": 0, "results": 0, "matched": 0, "fetched": 0, "new_docs": 0, "errors": 0}
    hits: dict[int, dict] = {}
    with rc.polite_client(SOURCE, ctx.run_id, ctx.engine, hosts=(HOST, "pib.gov.in")) as client:
        client.get(SEARCH_PAGE)
        for q in pcfg.get("queries", []):
            mid = MINISTRY_IDS.get(q.get("ministry")) if q.get("ministry") else None
            res = search(client, q["text"], mid, start, end, log=log)
            counts["searches"] += 1
            kind = q.get("kind", "cabinet")
            for r in res:
                if kind == "cabinet" and not is_cabinet_rail_works(r["title"], by_cabinet=bool(mid) and r["module_id"] == 6):
                    continue
                if kind != "cabinet" and q.get("title_re") and not re.search(q["title_re"], r["title"], re.I):
                    continue
                h = hits.setdefault(r["note_id"], {**r, "kinds": set(), "queries": []})
                h["kinds"].add(kind)
                h["queries"].append(f"{q['text']}@{q.get('ministry') or 'all'}")
            log(f"[rail_pib] '{q['text']}' ({q.get('ministry') or 'all'}): {len(res)} results")
        counts["results"] = len(hits)
        for nid, h in sorted(hits.items()):
            key = str(nid) if h["module_id"] == 6 else f"note-{nid}"
            counts["matched"] += 1
            if already_have(ctx, SOURCE, key) and not ctx.options.get("refetch"):
                continue
            url = release_url(h["module_id"], nid)
            try:
                f = client.get(url)
            except (Blocked, RobotsDisallowed):
                raise
            except FetchError as exc:
                counts["errors"] += 1
                log(f"[rail_pib] {url}: {exc}")
                continue
            counts["fetched"] += 1
            st = struct_text(f.text)
            kind = "cabinet" if "cabinet" in h["kinds"] else sorted(h["kinds"])[0]
            _, state = store_document(
                ctx, source=SOURCE, kind="press_release" if h["module_id"] == 6 else "backgrounder", key=key, url=url,
                title=st["title"] or h["title"], published_at=st["published_at"] or h["published_at"], body=st["text"],
                meta={"note_id": nid, "module_id": h["module_id"], "ministry": st["ministry"], "posted": st["posted"],
                      "queries": h["queries"], "rail_kind": kind, "list_title": h["title"]}, fetch_id=f.id)
            counts["new_docs"] += state == "new"
    return counts


# ---------------------------------------------------------------------------
# Cabinet release -> projects (deterministic)
# ---------------------------------------------------------------------------

_NUM_WORDS = {"one": 1, "a": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
              "nine": 9, "ten": 10}
_CR = r"(?:Rs\.?|₹|INR)\s*([\d,]+(?:\.\d+)?)\s*(?:crore|cr\b|crores)"
_TOTAL_COST = re.compile(r"(?:with|at|of)?\s*(?:a |an |the )?(?:total|estimated|totalcost|total estimated|estimated total)?"
                         r"\s*(?:estimated |completion )?cost(?:\s+of\s+(?:the\s+|this\s+)?projects?)?(?:\s+(?:is|will be|of))?"
                         r"\s*(?:around |approximately |about |approx\.?\s*)?" + _CR, re.I)
_COMPLETION_COST = re.compile(r"(?:escalated\s*/\s*)?completion cost(?: of the project)? is\s*" + _CR, re.I)
_TOTAL_LEN = re.compile(r"total length of [^.]{0,40}?(?:is|will be)\s*~?\s*(\d{1,4}(?:\.\d+)?)\s*km", re.I)
_EST_COST = re.compile(r"(?:estimated|completion|total)\s*cost\s*:?\s*(?:of\s*)?(?:around |approximately |about )?" + _CR, re.I)
_N_PROJECTS = re.compile(r"(?:approved|approves?)\s+(?:the\s+)?(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s*"
                         r"(?:\(\s*(?:\d+|[a-z]+)\s*\))?\s*(?:new line |new |multi[- ]?tracking |railway |rail |important |significant )?"
                         r"(?:railway )?projects?", re.I)
_TOTAL_KM = re.compile(r"(?:increase|increasing) the existing network of Indian Railways by\s*(?:about\s*)?([\d,]+(?:\.\d+)?)\s*km", re.I)
_DISTRICT_COUNT = re.compile(r"covering\s+(\d+|[a-z]+)\s*(?:\(\s*\w+\s*\))?\s*Districts?", re.I)
_STATES_LIST = re.compile(r"(?:states? (?:of|i\.?e\.?,?)|States? i\.?e\.?,?|in the state of|in the states of|across the states of)\s+"
                          r"([A-Z][A-Za-z ,&]+?)(?:,? will\b| increasing\b|\.|$)", re.I)
_FY_TARGET = re.compile(r"(?:will be |to be |planned to be |expected to be |are expected to be |is expected to be )?completed\s*"
                        r"(?:up\s*to|upto|by|in|within)\s*(?:the\s*)?(?:fiscal year\s*|financial year\s*|FY\s*)?"
                        r"(20\d\d)\s*[-–]\s*(\d{2,4})(?:\s*fiscal year)?", re.I)
_YEARS_TARGET = re.compile(r"completed\s*(?:with)?in\s*(\d+|one|two|three|four|five|six|seven)\s*years", re.I)
_KM_ITEM = re.compile(r"(?:[–—-]\s*|\(\s*|covering\s+)(\d{1,4}(?:\.\d+)?)\s*(?:km|kms|kilometres|kilometers)\b\.?", re.I)
_ITEM_COST = re.compile(r";\s*" + _CR, re.I)
_ENUM = re.compile(r"^(?:-\s+|\(?\d{1,2}[.)]\s*|\(?(?:i|ii|iii|iv|v|vi|vii|viii|ix|x)[.)]\s+|\(?[a-h]\)\s*)", re.I)
_ORD = re.compile(r"\b(\d)\s+(st|nd|rd|th)\b")
_HAS_KIND = re.compile(r"\bline\b|doubling|multi[- ]?tracking|quadrupling|tripling|gauge|bypass|chord|new line|rail link|"
                       r"double line|high[- ]speed", re.I)
_PLACE_SEP = re.compile(r"\s[–—-]\s|[A-Za-z)][–—-][A-Z(]|\bbetween\b|\bof\b [A-Z]")
_DISTRICTS_OF = re.compile(r"((?:[A-Z][\w.]*(?:\s+[A-Z][\w.]*)*)(?:\s*,\s*[A-Z][\w.]*(?:\s+[A-Z][\w.]*)*)*"
                           r"(?:\s+and\s+[A-Z][\w.]*(?:\s+[A-Z][\w.]*)*)?)\s+districts?\s+(?:of|in)\s+(?:the\s+)?(?:state of\s+)?"
                           r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)")


def _num(s: str) -> int | None:
    s = (s or "").strip().lower()
    if s.isdigit():
        return int(s)
    return _NUM_WORDS.get(s)


def _crore(s: str) -> float:
    return float(s.replace(",", ""))


def fy_end(fy_start: str, fy_end_part: str) -> str:
    """('2029', '30') -> '2030-03' (end of the Indian financial year 2029-30)."""
    y = int(fy_start) + 1
    return f"{y:04d}-03"


def _add_years(iso: str, n: int) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d.year + n:04d}-{d.month:02d}"


def _split_names(cell: str) -> list[str]:
    parts = re.split(r"\s*(?:,|&|\band\b)\s*", cell or "")
    return [rc.clean_name(p) for p in parts if rc.clean_name(p) and len(rc.clean_name(p)) > 2]


def districts_in(sentence: str) -> list[tuple[str, str]]:
    """'traverses through NTR Vijayawada and Guntur districts of Andhra Pradesh and Khammam district of Telangana'
    -> [('NTR Vijayawada', 'Andhra Pradesh'), ('Guntur', 'Andhra Pradesh'), ('Khammam', 'Telangana')]"""
    from .rail_sansad import canon_state
    out = []
    for m in _DISTRICTS_OF.finditer(sentence or ""):
        st = canon_state(m.group(2)) or canon_state(" ".join(sentence[m.start(2):].split()[:3]))
        if st is None:
            continue
        names = re.sub(r"^(?:through|traverses|passes|covering|covers|the|and)\s+", "", m.group(1).strip())
        names = re.sub(r"^.*\b(?:through|traverses|passes|covering|covers|in)\s+", "", names)
        for n in _split_names(names):
            if n.lower() in ("the", "project", "line"):
                continue
            out.append((n, st))
    return out


def _item_from_line(line: str) -> dict | None:
    """One enumerated project line -> {name, km, cost_cr, states}; None when the line is not a project item."""
    from .rail_sansad import kind_of, states_in
    body = _ENUM.sub("", line.strip(), count=1).strip()
    if not body or len(body) > 260 or not _HAS_KIND.search(body[:140]):
        return None
    head = re.split(r"\s+[–—-]\s+(?=The |This |It |Project )|\.\s+(?=[A-Z])", body, maxsplit=1)[0]
    km = None
    m = _KM_ITEM.search(head)
    if m:
        km = float(m.group(1))
    cost = None
    mc = _ITEM_COST.search(head) or re.search(r"\b" + _CR, head, re.I)
    if mc:
        cost = _crore(mc.group(1))
    states = states_in(" ".join(re.findall(r"\(([^)]*)\)", head)))
    name = re.sub(r"\(\s*\d[^)]*\)", "", head)  # '(121 km; Rs. 2170 Cr)'
    name = _KM_ITEM.sub("", name)
    for st in states:
        name = re.sub(r"\(\s*[^)]*" + re.escape(st) + r"[^)]*\)", "", name)
    name = re.sub(r"\s*[–—-]\s*$", "", name)
    name = rc.clean_name(re.sub(r"^(?:the\s+)?", "", name, flags=re.I))
    if (not _PLACE_SEP.search(name) and not re.search(r"\bof\b", name)) or re.search(r"\bdistricts of\b", name):
        return None
    if kind_of(name) == "unknown":
        return None
    return {"name": name, "km": km, "cost_cr": cost, "states": states, "quote": line.strip()}


def _table_projects(lines: list[str]) -> list[dict]:
    from .rail_sansad import kind_of, states_in
    out = []
    header = None
    for line in lines:
        if not line.startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            hdr = [c.lower() for c in cells]
            if any(re.search(r"name|route|section|project", h) for h in hdr):
                header = {
                    "name": next((i for i, h in enumerate(hdr) if re.search(r"name|route|section|project", h)
                                  and not re.search(r"nature|length", h)), None),
                    "km": next((i for i, h in enumerate(hdr) if re.search(r"length|km", h) and "track" not in h), None),
                    "cost": next((i for i, h in enumerate(hdr) if re.search(r"cost|rs|₹|crore", h)), None),
                    "districts": next((i for i, h in enumerate(hdr) if "district" in h), None),
                    "states": next((i for i, h in enumerate(hdr) if re.search(r"\bstates?\b", h)), None),
                    "nature": next((i for i, h in enumerate(hdr) if re.search(r"nature|type", h)), None),
                    "kind_hint": " ".join(cells),
                }
                continue
            # a header-less list rendered as a table ('| 1. | Ratlam- Nagda 3rd and 4th line | | |')
            name_cell = next((c for c in cells if _HAS_KIND.search(c) and len(c) > 6), None)
            if name_cell:
                it = _item_from_line(name_cell)
                if it:
                    it["quote"] = line
                    out.append(it)
            continue
        ni = header["name"]
        if ni is None or ni >= len(cells):
            continue
        name = cells[ni]
        if not name or re.fullmatch(r"(?i)total|grand total", name):
            continue
        rec = {"name": rc.clean_name(re.sub(r"\(\s*new line\s*\)", "new line", name, flags=re.I)), "quote": line}
        if header["nature"] is not None and header["nature"] < len(cells):
            rec["nature"] = cells[header["nature"]]
        elif kind_of(rec["name"]) == "unknown":
            hint = header.get("kind_hint", "")
            rec["nature"] = "new line" if re.search(r"new (?:railway )?line", hint, re.I) else (
                "doubling" if re.search(r"doubling", hint, re.I) else "")
        km_cell = cells[header["km"]] if header["km"] is not None and header["km"] < len(cells) else ""
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", km_cell)]
        rec["km"] = round(sum(nums), 2) if nums else None
        if header["cost"] is not None and header["cost"] < len(cells):
            c = re.sub(r"[^\d.]", "", cells[header["cost"]].replace(",", ""))
            rec["cost_cr"] = float(c) if c and c != "." else None
        if header["districts"] is not None and header["districts"] < len(cells):
            rec["districts"] = _split_names(cells[header["districts"]])
        if header["states"] is not None and header["states"] < len(cells):
            rec["states"] = states_in(cells[header["states"]])
        if kind_of(rec["name"] + " " + rec.get("nature", "")) == "unknown" and not rec.get("km"):
            continue
        out.append(rec)
    return out


_PROSE_ITEMS = re.compile(r"\(([a-h])\)\s*(.+?)(?=\s*(?:and\s*)?\([a-h]\)|\.\s|$)", re.I)


def _prose_projects(text: str) -> list[dict]:
    """'(a) doubling of X covering 256 kms and (b) construction of new line between X and Y via Z covering 57 kms'"""
    out = []
    for line in text.splitlines():
        if line.count("(a)") != 1 or "(b)" not in line:
            continue
        for m in _PROSE_ITEMS.finditer(line):
            body = m.group(2)
            km = _KM_ITEM.search(body)
            body2 = re.sub(r"\s*covering\s+\d[\d.]*\s*kms?.*$", "", body, flags=re.I)
            body2 = re.sub(r"\s*to be completed.*$", "", body2, flags=re.I)
            mm = re.match(r"(?:construction of\s+)?(new line|doubling|3rd line|4th line|third line|multi[- ]?tracking)\s+"
                          r"(?:between\s+|of\s+)?(.+)$", body2, re.I)
            if mm:
                places = re.sub(r"\s+and\s+", " – ", mm.group(2)) if mm.group(1).lower() == "new line" else mm.group(2)
                name = rc.clean_name(f"{places} {mm.group(1)}")
            else:
                name = rc.clean_name(body2)
            name = re.sub(r"\s+Section\b", "", name, flags=re.I)
            out.append({"name": name, "km": float(km.group(1)) if km else None, "quote": m.group(0)})
    return out


_SINGLE = re.compile(r"approved\s+(?:the\s+)?(?P<body>(?:doubling|construction|3rd|4th|third|fourth|new|multi[- ]?tracking)"
                     r".{5,200}?|[A-Z][^.]{5,160}?(?:Line|line|Doubling|doubling) project)\s+(?:of Ministry of Railways\s+)?"
                     r"(?:in\s+[A-Z][A-Za-z ,&]+?\s+)?with\s+total", re.I)
_TITLE_SINGLE = re.compile(r"(?:approves?|approved)\s+(?:the\s+)?(?P<body>(?:doubling of|construction of|the 3rd line|3rd line|"
                           r"new line|a \d+\s*km long new line).+|[A-Z][^:]{3,80}?\bnew rail line\b|[A-Z][^:]{3,80}?"
                           r"\bRail Corridor Project from [^:]+)", re.I)


_KIND_PHRASE = (r"(?:lines?\s+doubling|doubling|double\s+line|(?:electrified\s+)?(?:new|3rd|4th|third|fourth)"
                r"(?:\s+(?:bg|broad gauge|railway|rail|electrified))*\s+line)")
_APPROVED_WORK = re.compile(r"(?:has|have)\s+(?:given\s+(?:its\s+)?approv\w+|approved)\s+(?P<body>[^\n]{10,400})", re.I)
_KM_LONG = re.compile(r"(\d{1,4}(?:\.\d+)?)\s*km(?:\s+long)?\s+([A-Z][\w .()-]{3,70}?)(?=\s+(?:&|and)\s+\d|\s+" + _KIND_PHRASE + ")", re.I)
_LINE_BETWEEN = re.compile(r"(?P<kind>" + _KIND_PHRASE + r")\s+(?:with electrification\s+)?between\s+(?P<places>[A-Z][^.\d]{4,120}?)"
                           r"(?=\s+(?:with\s+(?:an?\s+)?(?:approximate|estimated)|totall?ing|of\s+\d)|\s*\(\s*(?:length\s+|excluding\s+)?\d|\.\s|\.?$)", re.I)
_THE_A_B_KIND = re.compile(r"construct the\s+(?P<places>[A-Z][\w ]{2,40}? and [A-Z][\w ]{2,60}?)\s+(?P<kind>doubling)\s*\(\s*\d", re.I)
_LEN_NEAR = re.compile(r"(?:length(?:\s+of)?|totall?ing|of|\()\s*(\d{1,4}(?:\.\d+)?)\s*kms?\b", re.I)

_LINE_FROM_TO = re.compile(r"\bnew (?:broad gauge|bg) electrified line of (\d{1,4}(?:\.\d+)?) route kms? from ([A-Z][a-z]+) to ([A-Z][a-z]+)", re.I)


def _approved_works(text: str) -> list[dict]:
    """The works named in the sentence 'the Cabinet … has approved …' of a release on one line (2017-2019 releases):
    '130 Km long Jeypore-Malkangiri New Line project', 'new line between Budni to Indore (Mangaliyagaon) with approximate
    length of 205.5 Km', 'two lines … at completion costs of Rs. X crore, Rs. Y crore respectively'."""
    ft = _LINE_FROM_TO.search(text or "")
    if ft:
        return [{"name": f"{ft.group(2)} – {ft.group(3)} new line", "km": float(ft.group(1)), "quote": ft.group(0)}]
    m = _APPROVED_WORK.search(text or "")
    if not m:
        return []
    body = m.group("body")
    km_long = _KM_LONG.findall(body)
    kind = re.search(_KIND_PHRASE, body, re.I)
    if km_long and kind:
        costs = [_crore(c) for c in re.findall(_CR, body)] if re.search(r"\brespectively\b", body) else []
        out = []
        for i, (km, places) in enumerate(km_long):
            p = {"name": rc.clean_name(f"{places} {kind.group(0)}"), "km": float(km), "quote": m.group(0)[:400]}
            if len(km_long) > 1 and len(costs) == len(km_long):
                p |= {"cost_cr": costs[i], "cost_quote": m.group(0)[:400]}
            out.append(p)
        return out
    w = _LINE_BETWEEN.search(body) or _THE_A_B_KIND.search(body)
    if not w:
        return []
    places = re.sub(r"\s+in\s+[A-Z][a-z]+(?:\s[A-Z][a-z]+)?(?=\s+(?:and|&)\s|$)|\(now\b.*$|\(excluding.*$", "", w.group("places"))
    places, _, via = places.partition(" via ")
    if re.search(r"[A-Za-z]-\s?[A-Z]", places):  # 'A-B and C-D': two lines, the pairs stay pairs
        name = places
    else:
        name = re.sub(r"\s+(?:&|and|to)\s+|\s+-\s+", " – ", places, count=1)
    km = _LEN_NEAR.search(body[w.start():w.end() + 80])
    kind_words = re.sub(r"\b(?:railway|rail|electrified)\s+", "", w.group("kind"), flags=re.I)
    return [{"name": rc.clean_name(f"{name} {kind_words}"), "km": float(km.group(1)) if km else None, "quote": m.group(0)[:400]}]


def _single_project(title: str, text: str) -> dict | None:
    from .rail_sansad import kind_of
    for src in (text, title):
        m = _SINGLE.search(src)
        if m:
            body = m.group("body")
            break
    else:
        m = _TITLE_SINGLE.search((title or "").split(":")[0])
        if not m:
            return None
        body = m.group("body")
    body = re.sub(r"^(?:the\s+)?construction of\s+(?:the\s+)?", "", body, flags=re.I)
    body = re.sub(r"\(now [^)]*\)", "", body, flags=re.I)
    body = re.sub(r"\s+to be constructed by .*$|\s+at an estimated cost.*$|\s+to provide .*$", "", body, flags=re.I)
    mc = re.match(r"(?:the\s+)?(.+?)\s+Rail Corridor Project from\s+(.+?)\s+to\s+(.+?)(?:\s+via\s+(.+))?$", body, re.I)
    if mc:
        via = f" (via {mc.group(4)})" if mc.group(4) else ""
        body = f"{mc.group(2)} – {mc.group(3)}{via} {mc.group(1)} Rail Corridor new line"
    km = _KM_ITEM.search(body) or re.search(r"\((\d{1,4}(?:\.\d+)?)\s*km", body, re.I)
    name = re.sub(r"\(\s*\d[^)]*\)", "", body)
    name = re.sub(r"\s+(?:single |double )?(?:railway |rail )?line\s+section\b", " section", name, flags=re.I)
    name = re.sub(r"\s+(?:on|in)\s+(?:the\s+)?[A-Z][A-Za-z ]+Railway\b.*$", "", name)
    name = re.sub(r"\s+in\s+[A-Z][A-Za-z ,&]+$", "", name)
    name = re.sub(r"\s*railway line\b", "", name, flags=re.I)
    name = re.sub(r"\s*of Ministry of Railways\b", "", name, flags=re.I)
    mm = re.match(r"(?:the\s+)?(doubling|3rd and 4th line|3rd line|4th line|new line)\s+(of|between)\s+(.+)$", name.strip(), re.I)
    if mm:
        places = re.sub(r"\s+(?:&|and)\s+", " – ", mm.group(3)) if mm.group(2).lower() == "between" else mm.group(3)
        name = f"{places} {mm.group(1)}"
    mm = re.match(r"(?:the\s+)?(3rd|4th|third|fourth|new)\s+line\s+between\s+(.+?)\s*(?:&|and)\s*(.+)$", name.strip(), re.I)
    if mm:
        name = f"{mm.group(2)} – {mm.group(3)} {mm.group(1)} line"
    mm = re.match(r"(?:line with electrification|(electrified )?(third line|doubling line)|(double line) with electrification)\s+between\s+(.+?)"
                  r"(?:\s+(doubling))?$", name.strip(), re.I)  # 2017 releases
    if mm:
        places = mm.group(4) if re.search(r" – |-", mm.group(4)) else re.sub(r"\s+and\s+", " – ", mm.group(4))
        name = f"{places} {mm.group(2) or mm.group(3) or mm.group(5)}"
    name = re.sub(r"\bsection\b", "", name, flags=re.I)
    name = rc.clean_name(name)
    if kind_of(name) == "unknown":
        return None
    return {"name": name, "km": float(km.group(1)) if km else None, "quote": body}


def parse_cabinet_release(title: str, text: str, published: str | None) -> dict:
    """{release: {...}, projects: [{name, kind, km, cost_cr, districts, states, quote}], complete: bool}.

    `complete` is False when fewer projects were found than the release says it approved (then an LLM pass may
    fill the gap)."""
    from .rail_sansad import kind_of, states_in
    text = _ORD.sub(r"\1\2", text or "")
    title = _ORD.sub(r"\1\2", title or "")
    full = f"{title}\n{text}"
    rel: dict = {"title": title, "published": published}
    m = re.search(r"Cabinet Committee on Economic Affairs|\bCCEA\b", full)
    rel["approving_body"] = "CCEA" if m else ("Union Cabinet" if re.search(r"Union Cabinet|\bCabinet\b", full)
                                              else "Government of India")
    rel["approved_on"] = published
    if published and re.search(r"\byesterday\b", text[:600]):
        d = date.fromisoformat(published[:10])
        rel["approved_on"] = date.fromordinal(d.toordinal() - 1).isoformat()
    m = _TOTAL_COST.search(text) or _TOTAL_COST.search(title)
    if m:
        rel["total_cost_cr"] = _crore(m.group(1))
        rel["total_cost_quote"] = m.group(0).strip()
    m = _COMPLETION_COST.search(text)
    if m:
        rel["completion_cost_cr"] = _crore(m.group(1))
        rel["completion_cost_quote"] = m.group(0).strip()
    m = _N_PROJECTS.search(text[:1500]) or _N_PROJECTS.search(title)
    rel["n_projects"] = _num(m.group(1)) if m else None
    m = _TOTAL_LEN.search(text)
    if m:
        rel["stated_km"] = float(m.group(1))
        rel["stated_km_quote"] = m.group(0)
    m = _TOTAL_KM.search(text) or _TOTAL_KM.search(title)
    if m:
        rel["total_km"] = float(m.group(1).replace(",", ""))
        rel["total_km_quote"] = m.group(0)
    m = _DISTRICT_COUNT.search(full)
    rel["district_count"] = _num(m.group(1)) if m else None
    sts = []
    for m in _STATES_LIST.finditer(full):
        for s in states_in(m.group(1)):
            if s not in sts:
                sts.append(s)
    rel["states"] = sts
    m = _FY_TARGET.search(full)
    if m:
        rel["target"] = {"date": fy_end(m.group(1), m.group(2)), "fy": f"{m.group(1)}-{m.group(2)[-2:]}",
                         "basis": "fy_end", "quote": m.group(0).strip()}
    else:
        m = _YEARS_TARGET.search(full)
        if m and _num(m.group(1)) and (rel.get("approved_on") or published):
            n = _num(m.group(1))
            rel["target"] = {"date": _add_years(rel.get("approved_on") or published, n), "years": n,
                             "basis": "years_from_approval", "quote": m.group(0).strip()}
    zone = rc.zone_from_text(full)
    if zone:
        rel["zone"] = zone

    lines = text.splitlines()
    projects = _table_projects(lines)
    if not projects:
        seen = set()
        for line in lines:
            if line.startswith("|"):
                continue
            if not (_ENUM.match(line) or re.search(r"\(\s*\d{1,4}\s*km\s*;", line)):
                continue
            it = _item_from_line(line)
            if it and rc.name_key(it["name"]) not in seen:
                seen.add(rc.name_key(it["name"]))
                projects.append(it)
    if not projects:
        projects = _prose_projects(text)
    if not projects and (rel.get("n_projects") in (1, None)):
        sp = _single_project(title, text)
        projects = [sp] if sp else _approved_works(text)
    # per-project blocks: 'X 3rd and 4th Line (403 Km)' then '- Estimated Cost: Rs.14,926 crore' / districts sentences
    keys = [(i, set(rc.place_tokens(p["name"]))) for i, p in enumerate(projects)]
    cur = None
    for line in lines:
        toks = set(rc.place_tokens(line[:160])) if not line.startswith("|") else set()
        best = None
        for i, k in keys:
            if k and len(k & toks) >= min(2, len(k)):
                best = i
                break
        if best is not None and (len(line) < 200 or line.startswith(("1.", "2.", "3.", "4.", "5."))):
            cur = best
        if cur is None:
            continue
        p = projects[cur]
        mc = _EST_COST.search(line)
        if mc and p.get("cost_cr") is None and len(projects) > 1:
            p["cost_cr"] = _crore(mc.group(1))
            p["cost_quote"] = mc.group(0)
        for dname, st in districts_in(line):
            p.setdefault("districts_by_state", [])
            if (dname, st) not in p["districts_by_state"]:
                p["districts_by_state"].append((dname, st))
    for p in projects:
        p["kind"] = kind_of(f"{p['name']} {p.get('nature', '')}")
        if p.get("districts_by_state"):
            p.setdefault("districts", [d for d, _ in p["districts_by_state"]])
            p.setdefault("states", list(dict.fromkeys(s for _, s in p["districts_by_state"])))
    single = len(projects) == 1 and rel.get("n_projects") in (1, None)
    if single:
        p = projects[0]
        if p.get("km") is None and rel.get("stated_km"):
            p["km"] = rel["stated_km"]
        if p.get("cost_cr") is None and rel.get("total_cost_cr") is not None:
            p["cost_cr"] = rel["total_cost_cr"]
            p["cost_quote"] = rel.get("total_cost_quote")
        if not p.get("states") and rel.get("states"):
            p["states"] = rel["states"]
        if p.get("km") is None and rel.get("total_km"):
            p["km"] = rel["total_km"]
    n = rel.get("n_projects")
    return {"release": rel, "projects": projects, "complete": bool(projects) and (n is None or len(projects) >= n)}
