"""Parliament answers of the Ministry of Railways (Lok Sabha, sansad.in): project lists, costs, sections, progress.

Search: the Lok Sabha JSON API (`api_ls/question/qetFilteredQuestionsAns`, keyword = subject match), Lok Sabha 17 and
18, kept when the ministry is RAILWAYS and the subject is about projects / lines / corridors. Answers are read from
the Word file the API links (`questionsDocPath`, .docx: real tables), else the PDF (pypdf text, line-parsed). Until
mid-2024 the Word files carry no tables: the rows of those answers' appendices are read from their PDF (`pdf_tables`)
and kept after the answer's text (`TABLES_MARK`); answers stored before that was read are read again, a few a day
(`reread_tables`).
Member names are never stored (the brief keeps personal data out); the question number, date and subject identify
the answer.

The Railways' standard reply per state / zone carries tables such as

    Details of some of the recently completed projects falling fully/partly in the State of Bihar ...
    | SN. | Project | Cost (In Crores of Rs) |
    | 1 | Patna bridge (28 Km) | 3,310 |
    Some of the projects falling fully/partly in the State of Bihar which have been taken up are as under:
    | 1 | Sakri-Hasanpur new line (76 Km) | 802 |

and per-project paragraphs + section tables (`| Section | Status |`). `parse_answer` turns those into project
observations (name, kind, km, cost, list = completed | taken_up, state / zone context, sections), deterministically.
An answer about one project written as prose ('Railway has taken up the work on X (289 km). ... So far, 105 km length
... of the project has been commissioned') gives that project's open length (`single_project_progress`).
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
import xml.etree.ElementTree as ET

from sqlalchemy import select

from .. import db
from ..dates import parse_loose
from ..http import Blocked, FetchError, RobotsDisallowed
from . import rail_common as rc

SOURCE = "rail_sansad"
HOSTS = ("sansad.in",)
LS_API = "https://sansad.in/api_ls/question/qetFilteredQuestionsAns"
DOCX_MAX = 20_000_000  # uncompressed document.xml limit (zip-bomb guard)
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

STATES = ["Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana",
          "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur",
          "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana",
          "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Delhi", "Jammu and Kashmir", "Ladakh",
          "Puducherry", "Chandigarh", "Dadra and Nagar Haveli and Daman and Diu", "Andaman and Nicobar Islands"]
_STATE_ALIASES = {"orissa": "Odisha", "uttaranchal": "Uttarakhand", "j&k": "Jammu and Kashmir",
                  "jammu & kashmir": "Jammu and Kashmir", "nct of delhi": "Delhi", "pondicherry": "Puducherry",
                  "maharasthra": "Maharashtra", "chattisgarh": "Chhattisgarh", "telengana": "Telangana"}
_STATE_RE = re.compile(r"\b(" + "|".join(sorted([re.escape(s) for s in STATES] + [re.escape(a) for a in _STATE_ALIASES],
                                                key=len, reverse=True)) + r")\b", re.I)


def canon_state(s: str | None) -> str | None:
    if not s:
        return None
    k = " ".join(s.split()).lower()
    if k in _STATE_ALIASES:
        return _STATE_ALIASES[k]
    for st in STATES:
        if st.lower() == k:
            return st
    return None


def states_in(text: str) -> list[str]:
    out = []
    for m in _STATE_RE.finditer(text or ""):
        s = canon_state(m.group(1))
        if s and s not in out:
            out.append(s)
    return out


# ---------------------------------------------------------------------------
# documents -> structured text
# ---------------------------------------------------------------------------

def docx_text(content: bytes) -> str:
    """A .docx as text: paragraphs as lines, table rows as '| a | b |'. Raises ValueError on unsafe/invalid files."""
    z = zipfile.ZipFile(io.BytesIO(content))
    info = z.getinfo("word/document.xml")
    if info.file_size > DOCX_MAX:
        raise ValueError("document.xml too large")
    raw = z.read("word/document.xml")
    if b"<!DOCTYPE" in raw[:4096] or b"<!ENTITY" in raw:
        raise ValueError("DTD in document.xml")
    root = ET.fromstring(raw)
    body = root.find(W + "body")
    lines: list[str] = []

    def ptext(p) -> str:
        return "".join((t.text or "") if t.tag == W + "t" else "\t" if t.tag == W + "tab" else ""
                       for t in p.iter() if t.tag in (W + "t", W + "tab"))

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
            elif child.tag in (W + "sdt", W + "sdtContent", W + "customXml"):
                walk(child)

    walk(body if body is not None else root)
    return "\n".join(lines)


def pdf_text(content: bytes, max_pages: int = 60) -> str:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(content))
        return "\n".join((p.extract_text() or "") for p in reader.pages[:max_pages])
    except Exception as exc:  # noqa: BLE001 - malformed PDFs are common
        return f"[pdf text extraction failed: {type(exc).__name__}]"


TABLES_MARK = "[Tables in the PDF of this answer]"
_PAGE_FURNITURE = re.compile(r"^[\W\d]*(?:contd\.?)?[\W\d]*$", re.I)
_UNIT_LINE = re.compile(r"\W*(?:(?:Rs\.?|`|₹)\s*)?in\s+(?:crores?|cr\.?|lakhs?)\W*", re.I)


def _cell_text(c) -> str:
    """A PDF table cell on one line. A number broken over two lines of a narrow column is put together again
    ('1012.' / '15' -> '1012.15', '178.69' / '37' -> '178.6937'); nothing else is joined."""
    s = " ".join(str(c or "").split())
    if re.fullmatch(r"[\d,]+\.\d* \d{1,4}", s):
        s = s.replace(" ", "")
    return s


def pdf_tables(content: bytes, max_pages: int = 60, above: int = 5) -> str:
    """The ruled tables of an answer's PDF as '| a | b |' rows, each after the lines of text right above it joined into
    one (its heading). Until mid-2024 the Word file of a Railways answer is a converted PDF whose appendix tables lost
    their columns; the PDF itself has them. A table that goes on over the page continues without its heading, and one
    that goes on under a new heading without its header row gets the header again, so its rows keep their columns.
    Only tables of three columns or more: narrower boxes hold running text."""
    import logging

    logging.getLogger("pdfminer").setLevel(logging.ERROR)
    import pdfplumber

    out: list[str] = []
    header: list[str] | None = None
    ctx = ""
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        for page in pdf.pages[:max_pages]:
            top = page.bbox[1]
            for t in sorted(page.find_tables(), key=lambda t: t.bbox[1]):
                rows = [r for r in ([_cell_text(c) for c in row] for row in t.extract()) if any(r)]
                if not rows or len(rows[0]) < 3:
                    continue
                lines: list[str] = []
                if t.bbox[1] - top > 4:
                    text = page.crop((page.bbox[0], top, page.bbox[2], min(t.bbox[1], page.bbox[3]))).extract_text() or ""
                    lines = [ln for ln in (" ".join(l.split()) for l in text.splitlines()) if ln and not _PAGE_FURNITURE.match(ln)]
                top = max(top, t.bbox[3])
                if all(_UNIT_LINE.fullmatch(ln) for ln in lines) and header:
                    lines = []  # the same table on the next page, under nothing but '(Rs. in crore)'
                is_header = any(_HDR_NAME.search(c) for c in rows[0]) and not re.fullmatch(r"\d+\.?", rows[0][0])
                if lines:
                    ctx = " ".join(lines[-above:])
                    out.append(ctx)
                    if not is_header and header and len(header) == len(rows[0]):
                        out.append("| " + " | ".join(header) + " |")
                first = rows[0]
                if is_header and not lines and first == header:
                    rows = rows[1:]  # the header row printed again on the next page
                if is_header:
                    header = first
                out += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(out)


# ---------------------------------------------------------------------------
# parsing an answer
# ---------------------------------------------------------------------------

KIND_PATTERNS = [  # (kind, regex) - first match wins; order matters
    ("gauge_conversion", re.compile(r"gauge\s*conversion|\bgc\b", re.I)),
    ("semi_high_speed", re.compile(r"semi[- ]high[- ]speed", re.I)),
    ("high_speed", re.compile(r"\bhigh[- ]speed rail|bullet train|\bhsr\b", re.I)),
    ("freight_corridor", re.compile(r"freight corridor|\bdfc\b", re.I)),
    ("new_line", re.compile(r"new\s*(?:bg\s*)?(?:rail(?:way)?\s*)?lines?|\bnl\b|rail link|new rail(?:way)? line|"
                            r"rail corridor", re.I)),
    ("quadrupling", re.compile(r"quadrupl|4th line|fourth line|3rd (?:and|&) 4th|third and fourth|5th (?:and|&) 6th", re.I)),
    ("third_line", re.compile(r"3rd line|third line|tripling", re.I)),
    ("multitracking", re.compile(r"multi[- ]?tracking|multitrack|multritrack", re.I)),
    ("doubling", re.compile(r"doubling|double line|\bdl\b", re.I)),
    ("bypass", re.compile(r"by[e]?[- ]?pass|chord|flyover|detour", re.I)),
    ("bridge", re.compile(r"\bbridge\b", re.I)),
]
KIND_FAMILY = {"new_line": "new_line", "gauge_conversion": "gauge_conversion", "doubling": "multitrack",
               "third_line": "multitrack", "quadrupling": "multitrack", "multitracking": "multitrack",
               "high_speed": "high_speed", "semi_high_speed": "new_line", "freight_corridor": "freight_corridor",
               "bridge": "bridge", "bypass": "multitrack", "unknown": "unknown"}


def kind_of(text: str, default: str = "unknown") -> str:
    for k, pat in KIND_PATTERNS:
        if pat.search(text or ""):
            return k
    return default


_KM_IN_NAME = re.compile(r"\(\s*(\d{1,4}(?:[.,]\d+)?)\s*(?:km|kms|k\.m\.?)\s*\.?\s*\)", re.I)
_KM_ANY = re.compile(r"(\d{1,4}(?:\.\d+)?)\s*(?:km|kms|k\.m\.?)\b", re.I)


def split_name_km(cell: str) -> tuple[str, float | None]:
    """'Sakri-Hasanpur new line (76 Km)' -> ('Sakri-Hasanpur new line', 76.0)."""
    m = _KM_IN_NAME.search(cell or "")
    if not m:
        return rc.clean_name(cell), None
    km = float(m.group(1).replace(",", "."))
    name = (cell[:m.start()] + cell[m.end():])
    return rc.clean_name(name), km


def parse_crore(cell: str) -> float | None:
    """'3,407' / '₹3,407 Cr.' / '42,278' -> crore as float; None for blanks, '-' or text."""
    s = (cell or "").replace("₹", "").replace("`", "").replace("Rs.", "").replace("Rs", "")
    m = re.search(r"(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)", s)
    if not m or re.search(r"[a-z]{4,}", s.lower().replace("crore", "").replace("cr", "")):
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


_HDR_NAME = re.compile(r"\b(?:name of (?:the )?(?:project|work)|project(?:s)?(?: name)?|name of work|work|section|route)\b", re.I)
_HDR_COST = re.compile(r"\bcost\b", re.I)
_HDR_NOT_COST = re.compile(r"paid|deposit|land|compensation|expend|outlay|allot|released|utili[sz]", re.I)
_HDR_NOT_MONEY = re.compile(r"\(\s*(?:in\s+)?(?:ha|hectares?|acres?)\s*\)|\bhectares?\b|\bacres?\b|\bin ha\b", re.I)
_HDR = {
    "km": re.compile(r"length|\bkm\b", re.I), "exp": re.compile(r"expend|\bexp\b", re.I),
    # 'BE 2026-27', 'B.E.' (budget estimate); never 'Balance Land to be acquired (in ha)' (05-Dec-2026: 278 hectare
    # figures were read as Rs crore outlays)
    "outlay": re.compile(r"outlay|allocation|allotment|\bB\.?E\.?\s*(?:\(|20\d\d|for\b|$)", re.I),
    "status": re.compile(r"status|progress", re.I),
    "target": re.compile(r"target|completion", re.I), "year": re.compile(r"year of sanction|sanction(?:ed)? (?:year|in)", re.I),
    "orig_cost": re.compile(r"original|sanctioned cost", re.I), "rev_cost": re.compile(r"revised|anticipated|latest", re.I),
    "zone": re.compile(r"\bzone\b|railway$", re.I), "state": re.compile(r"\bstate", re.I),
    "budget_year": re.compile(r"year\s+of\s+inclusion|includ\w*\s+in\s+(?:the\s+)?budget|inclusion\s+in\s+(?:the\s+)?budget", re.I),
}
_UPTO = re.compile(r"up\s*-?\s*to\s+(?:the\s+)?([A-Z][a-z]{2,8}\.?,?\s*\d{4}|\d{1,2}[./]\d{1,2}[./]\d{4})", re.I)
_FY_CELL = re.compile(r"((?:19|20)\d\d)\s*[-–]\s*((?:19|20)?\d\d)")

_COMPLETED_CTX = re.compile(r"\bcompleted\b|commissioned", re.I)
_TAKEN_UP_CTX = re.compile(r"taken up|ongoing|on-going|in progress|under (?:execution|construction|progress)|sanctioned", re.I)
_ZONE_CTX = re.compile(r"falling (?:fully/partly |fully or partly |partly |fully )?(?:in|on) (?:the )?([A-Z][A-Za-z ]+? Railway)\b")
_STATE_HEADING = re.compile(r"^\s*([A-Za-z &]+?)\s*:\s*$")
_STATE_CTX = re.compile(r"(?:in|of) (?:the )?(?:State|UT) of ([A-Z][A-Za-z &]+?)(?:\s+(?:are|is|which|have|has|during)\b|[,.:;)]|$)")
_PROJECT_HEAD = re.compile(r"^(?P<name>[^|]{4,140}?)\s*\(\s*(?P<km>\d{1,4}(?:\.\d+)?)\s*km\s*\)\s*(?P<kind>[^|]{0,60}?)(?:project)?\s*:?\s*$", re.I)
_SANCTION_COST = re.compile(r"sanctioned[^.]{0,120}?(?:at|with) (?:a |the )?(?:total |estimated |anticipated |revised )?cost of\s*(?:₹|Rs\.?|`)\s*([\d,]+(?:\.\d+)?)\s*(?:crore|cr)", re.I)
_EXPENDITURE = re.compile(r"expenditure of\s*(?:₹|Rs\.?|`)\s*([\d,]+(?:\.\d+)?)\s*(?:crore|cr)\.?[^.]{0,60}?(?:incurred|spent)[^.]{0,40}?(?:up\s*to|till|upto)\s*([A-Za-z]+[’' ]*\s*'?\d{2,4}|\d{2}\.\d{2}\.\d{4})", re.I)
_OUTLAY = re.compile(r"outlay of\s*(?:₹|Rs\.?|`)\s*([\d,]+(?:\.\d+)?)\s*(?:crore|cr)[^.]{0,60}?(?:for|in)\s*(?:the )?(?:FY|financial year)?\s*(20\d{2}\s*-\s*\d{2,4})", re.I)


def fy_cell(cell: str) -> str | None:
    """A financial year as a table prints it ('2007- 08', '1999-2000') -> '2007-08', '1999-2000'; None unless the two
    years follow each other and nothing else is in the cell."""
    m = _FY_CELL.fullmatch(" ".join((cell or "").split()))
    if not m or (int(m.group(1)) + 1) % 100 != int(m.group(2)) % 100:
        return None
    y = int(m.group(1))
    return f"{y}-{y + 1}" if (y + 1) % 100 == 0 else f"{y}-{(y + 1) % 100:02d}"


_ELECTRIFICATION = re.compile(r"electrification", re.I)


def electrification_only(text: str) -> bool:
    return bool(_ELECTRIFICATION.search(text)) and kind_of(text) == "unknown"


# a list of surveys: 'following surveys have been sanctioned for preparation of Detailed Project Report', 'Final Location
# Survey ... has been sanctioned'. A survey is not a work taken up. 'following works/surveys have been taken up' mixes
# both, so the list says nothing about any one row.
_SURVEY_CTX = re.compile(r"\bsurveys?\b", re.I)
_WORKS_AND_SURVEYS = re.compile(r"\b(?:works?|projects?)\s*(?:/|and|&)\s*surveys?\b|\bsurveys?\s*(?:/|and|&)\s*(?:works?|projects?)\b", re.I)


_LAND_DELAYED_CTX = re.compile(r"delayed\s+(?:mainly\s+)?(?:due\s+to|on\s+account\s+of)\s+(?:\w+\s+){0,3}land\s+acquisition",
                               re.I)


def list_kind(ctx: str) -> str:
    """What a table's heading says about its rows: completed | taken_up | survey | mixed | land_delayed (sanctioned
    works delayed by land acquisition) | table (nothing)."""
    last = [x for x in re.split(r"(?<=[.;])\s+", ctx) if x.strip()]
    if _LAND_DELAYED_CTX.search(last[-1] if last else ctx):
        return "land_delayed"
    if _SURVEY_CTX.search(ctx):
        last = [x for x in re.split(r"(?<=[.;])\s+", ctx) if x.strip()]
        ctx_last = last[-1] if last else ctx
        if _WORKS_AND_SURVEYS.search(ctx_last):
            return "mixed"
        if _SURVEY_CTX.search(ctx_last):
            return "survey"
    # 'projects where physical progress of 90 % is completed' is a progress list, not a completed one
    if _COMPLETED_CTX.search(ctx) and not _TAKEN_UP_CTX.search(ctx.replace("sanctioned and completed", "")) \
            and not rc.progress_only(ctx):
        return "completed"
    return "taken_up" if _TAKEN_UP_CTX.search(ctx) else "table"


def _section_status(s: str) -> str:
    """A section counts as commissioned only on explicit opening wording ('Already Completed and Commissioned.').
    Works reported done are progress, not opening: 'Tunnel (10.8 km) 94 % excavation completed Lining taken up',
    'Tunnel (14.6 km) Completed', 'All Works of Earthwork, Bridges etc completed' are in_progress."""
    t = (s or "").lower()
    if rc.says_opened(s):
        return "commissioned"
    if "land" in t and ("acqui" in t or "taken up" in t):
        return "land_acquisition"
    if "progress" in t or "taken up" in t or "under" in t or rc.PROGRESS_WORDS.search(t):
        return "in_progress"
    if "dpr" in t or "survey" in t or "fls" in t:
        return "planning"
    if "complet" in t or "commission" in t:
        return "in_progress"  # works completed, or commissioning still ahead: opening not reported
    return "other"


def parse_answer(text: str, *, subject: str = "", answered_on: str | None = None, kind_rows: bool = False) -> dict:
    """Project observations in one Railways answer (structured text from docx_text / pdf_text).

    Returns {projects: [obs], context_states: [...], context_zones: [...]} where obs =
    {name, raw, kind, km, cost_cr, list ('completed' | 'taken_up' | 'survey' | 'mixed' | 'table'), state, zone, quote,
    ctx (the table's heading), extra{...}}. `kind_rows`: a row that holds only a kind of work ('Gauge conversion')
    gives its kind to the rows below it (the appendices of older answers, read from their PDF)."""
    lines = [l for l in (text or "").splitlines()]
    # skip the question: the answer starts at 'ANSWER', a 'STATEMENT REFERRED TO' or the first '(a) to (x):' reply
    start = next((i for i, l in enumerate(lines) if re.match(r"^\s*(?:ANSWER\b|STATEMENT REFERRED|\(a\)\s*(?:to|&|and)\s*\([a-z]\)\s*:)", l, re.I)), 0)
    lines = lines[start:]
    out: list[dict] = []
    subj_states = states_in(subject)
    subj_state = subj_states[0] if len(subj_states) == 1 else None
    # the subject's state applies only when the answer names no other state
    answer_states = set(states_in("\n".join(l for l in lines if not l.startswith("|"))))
    cur_state = subj_state if subj_state and answer_states <= {subj_state} else None
    # a zone in the subject applies only when the subject names nothing else (no state, no second zone)
    subj_zones = {code for name, code in rc._ZONE_WORDS if name in " ".join(subject.lower().split())}
    cur_zone = next(iter(subj_zones)) if len(subj_zones) == 1 and not subj_states else None
    ctx_line = ""
    header: dict | None = None
    head_project: dict | None = None  # per-project paragraph block ('Nadikude - Srikalahasti (309 km) New Line project')
    states_seen, zones_seen = list(subj_states), [cur_zone] if cur_zone else []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if not line.startswith("|"):
            header = None
            mh = _STATE_HEADING.match(line) or re.match(r"^\s*([A-Z][A-Z &]+[A-Z])\s*:?\s*$", line)
            if mh and canon_state(mh.group(1)):
                cur_state = canon_state(mh.group(1))
                states_seen.append(cur_state)
                head_project = None
                continue
            ms = _STATE_CTX.search(line)
            if ms and canon_state(ms.group(1)) and re.search(r"falling|falls|in the state of|state-wise|located", line, re.I):
                cur_state = canon_state(ms.group(1))
                states_seen.append(cur_state)
            else:
                other = [x for x in states_in(line) if x != cur_state]
                if other:  # another state is named: the current state no longer clearly applies
                    cur_state = other[0] if (len(other) == 1 and re.match(r"^\s*[A-Z][A-Za-z &]+(?:\s*\(.*\))?\s*:", line)
                                             and len(line) < 80) else None
            mz = _ZONE_CTX.search(line)
            if mz and rc.zone_from_text(mz.group(1)):
                cur_zone = rc.zone_from_text(mz.group(1))
                zones_seen.append(cur_zone)
            elif states_in(line) and re.search(r"falling|falls|state of", line, re.I):
                cur_zone = None  # a state-wise passage: the previous zone no longer applies
            mp = _PROJECT_HEAD.match(line)
            if mp and kind_of(line) != "unknown" and len(line) < 160:
                head_project = {"name": rc.clean_name(mp.group("name") + " " + (mp.group("kind") or "")),
                                "km": float(mp.group("km")), "kind": kind_of(line)}
            elif head_project is not None and _about_head(line, head_project):
                # facts written in prose about the project named in the block heading
                m = _SANCTION_FY.search(line)
                if m:
                    out.append({**_obs(head_project, cur_state, cur_zone, "block"),
                                "sanction_fy": re.sub(r"\s", "", m.group(1)), "quote": m.group(0)})
                for rx, field in ((_SANCTION_COST, "sanction_cost_cr"),):
                    m = rx.search(line)
                    if m:
                        out.append({**_obs(head_project, cur_state, cur_zone, "block"), field: float(m.group(1).replace(",", "")),
                                    "quote": m.group(0)})
                m = _EXPENDITURE.search(line)
                if m:
                    out.append({**_obs(head_project, cur_state, cur_zone, "block"),
                                "expenditure_cr": float(m.group(1).replace(",", "")), "expenditure_upto": m.group(2),
                                "quote": m.group(0)})
                m = _OUTLAY.search(line)
                if m:
                    out.append({**_obs(head_project, cur_state, cur_zone, "block"),
                                "outlay_cr": float(m.group(1).replace(",", "")), "outlay_year": re.sub(r"\s", "", m.group(2)),
                                "quote": m.group(0)})
            ctx_line = line
            continue
        cells = _cells(line)
        low = [c.lower() for c in cells]
        # header row?
        if header is None and any(_HDR_NAME.search(c) for c in cells) and not any(re.fullmatch(r"\d+\.?", c) for c in cells[:1]):
            name_i = next((i for i, c in enumerate(cells) if _HDR_NAME.search(c)), None)
            cols = {"name": name_i}
            for i, c in enumerate(cells):
                if i == name_i:
                    continue
                if _HDR["budget_year"].search(c):
                    cols.setdefault("budget_year", i)
                elif _HDR_NOT_MONEY.search(c):
                    cols.setdefault("other", i)  # hectares, acres: never money
                elif _HDR_NOT_COST.search(c) and not _HDR["exp"].search(c) and not _HDR["outlay"].search(c):
                    cols.setdefault("other_money", i)  # e.g. 'Amount Paid to State (in Cr.)': never a project cost
                elif _HDR["rev_cost"].search(c) and _HDR_COST.search(c):
                    cols.setdefault("rev_cost", i)
                elif _HDR["orig_cost"].search(c) and _HDR_COST.search(c):
                    cols.setdefault("orig_cost", i)
                elif _HDR["exp"].search(c):
                    cols.setdefault("exp", i)
                elif _HDR["outlay"].search(c):
                    cols.setdefault("outlay", i)
                elif _HDR_COST.search(c):
                    cols.setdefault("cost", i)
                elif _HDR["status"].search(c):
                    cols.setdefault("status", i)
                elif _HDR["target"].search(c):
                    cols.setdefault("target", i)
                elif _HDR["km"].search(c):
                    cols.setdefault("km", i)
                elif _HDR["zone"].search(c):
                    cols.setdefault("zone", i)
                elif _HDR["state"].search(c):
                    cols.setdefault("state", i)
            is_section = bool(re.search(r"^(?:name of )?sections?$", cells[name_i].strip(), re.I))
            ctx_states = states_in(ctx_line) if re.search(r"falling|falls|state of|in the state|located", ctx_line, re.I) else []
            tstate = ctx_states[0] if len(ctx_states) == 1 else cur_state
            mzc = _ZONE_CTX.search(ctx_line)
            tzone = (rc.zone_from_text(mzc.group(1)) if mzc else None) or cur_zone
            header = {"cols": cols, "ctx": ctx_line, "section": is_section, "hdr": cells, "state": tstate, "zone": tzone,
                      "list": list_kind(ctx_line), "kind": None}
            continue
        if header is None:
            continue
        cols = header["cols"]
        if kind_rows:
            filled = [c for c in cells if c]
            if len(filled) == 1 and len(filled[0]) < 60 and not re.search(r"\d\s*km", filled[0], re.I) \
                    and (kind_of(filled[0]) != "unknown" or electrification_only(filled[0])):
                header["kind"] = filled[0]
                continue
            if electrification_only(header["kind"] or header["ctx"][-160:]):
                continue  # an electrification list: another work on the same lines, with its own cost and km
        ni = cols.get("name")
        if ni is None or ni >= len(cells):
            continue
        name_cell = cells[ni]
        if not name_cell or re.fullmatch(r"(?i)total|grand total|\d+", name_cell):
            continue
        name, km = split_name_km(name_cell)
        if "km" in cols and cols["km"] < len(cells) and km is None:
            try:
                km = float(re.sub(r"[^\d.]", "", cells[cols["km"]]) or "x")
            except ValueError:
                km = None
        if header["section"]:
            if head_project is None:
                continue
            st = cells[cols["status"]] if "status" in cols and cols["status"] < len(cells) else ""
            if "target" in cols and cols["target"] < len(cells) and cells[cols["target"]]:
                st = (st + "; target " + cells[cols["target"]]).strip("; ")
            out.append({**_obs(head_project, cur_state, cur_zone, "section"),
                        "section": {"name": name, "km": km, "status_raw": st, "status": _section_status(st)},
                        "quote": line})
            continue
        k = kind_of(name_cell)
        if k == "unknown" and km is None:
            continue  # not a project row (e.g. a summary table keyed by category)
        raw_name = f"{name_cell} {header['kind']}" if k == "unknown" and header["kind"] else name_cell
        o = {"name": name, "raw": raw_name, "kind": kind_of(raw_name), "km": km, "list": header["list"], "state": header["state"],
             "zone": header["zone"], "quote": line, "header": header["hdr"], "ctx": header["ctx"]}
        for key in ("cost", "orig_cost", "rev_cost", "exp", "outlay"):
            if key in cols and cols[key] < len(cells):
                v = parse_crore(cells[cols[key]])
                if v is not None:
                    o[{"cost": "cost_cr", "orig_cost": "orig_cost_cr", "rev_cost": "rev_cost_cr", "exp": "expenditure_cr",
                       "outlay": "outlay_cr"}[key]] = v
                    o.setdefault("cost_header", {})[key] = header["hdr"][cols[key]]
        if o.get("expenditure_cr") is not None:
            m = _UPTO.search(header["hdr"][cols["exp"]])
            if m:
                o["expenditure_upto"] = " ".join(m.group(1).split())
        if "budget_year" in cols and cols["budget_year"] < len(cells) and fy_cell(cells[cols["budget_year"]]):
            o["budget_fy"] = fy_cell(cells[cols["budget_year"]])
        for key in ("status", "target", "zone", "state"):
            if key in cols and cols[key] < len(cells) and cells[cols[key]]:
                o[f"{key}_cell"] = cells[cols[key]]
        if o.get("zone_cell") and rc.zone_from_text(o["zone_cell"]):
            o["zone"] = rc.zone_from_text(o["zone_cell"])
        if o.get("state_cell"):
            sts = states_in(o["state_cell"])
            if sts:
                o["states"] = sts
        out.append(o)
    return {"projects": out, "context_states": list(dict.fromkeys(s for s in states_seen if s)),
            "context_zones": list(dict.fromkeys(z for z in zones_seen if z))}


_SANCTION_FY = re.compile(r"sanctioned in (?:the year\s+)?(?:FY\s*)?((?:19|20)\d\d\s*-\s*\d{2,4})", re.I)


def _about_head(line: str, head: dict) -> bool:
    """A prose line belongs to the block's project only when it names it (a place of its name) or speaks of 'the
    project' in the singular; lines about several projects ('41 projects … sanctioned at cost of …') never do."""
    if re.search(r"\bprojects\b|\bworks\b", line, re.I):
        return False
    toks = rc.place_tokens(head["name"])
    low = rc.ascii_fold(line).lower()
    return any(t in low for t in toks) or bool(re.match(r"\s*(?:the|this) (?:project|work|new line|line|doubling)\b", line, re.I))


def _obs(head: dict, state, zone, lst: str) -> dict:
    return {"name": head["name"], "raw": head["name"], "kind": head["kind"], "km": head["km"], "list": lst,
            "state": state, "zone": zone}


# --- an answer about one project, written as prose ------------------------------------------------------------------
# 'Railway has taken up the work on Khurda Road-Bolangir New Line (289 km). ... So far, 105 km length (Khurda Road to
# Nuagaon (90 km) and Bolangir to Bichhupali (15 km)) of the project has been commissioned.'
_SINGLE_HEAD = re.compile(r"\b(?:Railways?|Ministry\s+of\s+Railways)\s+(?:has|have)\s+taken\s+up\s+(?:the\s+)?work\s+(?:on|of|for)\s+"
                          r"(?:the\s+)?(?P<name>[A-Z][^.()|\n]{4,110}?)\s*\(\s*(?P<km>\d{1,4}(?:\.\d+)?)\s*kms?\.?\s*\)", re.I)
_SINGLE_OPEN = re.compile(r"(?:So\s+far,?\s*)?(?P<done>\d{1,4}(?:\.\d+)?)\s*kms?\.?\s+(?:length\s+)?"
                          r"(?:\((?P<secs>(?:[^()|\n]|\([^()|\n]*\)){3,300})\)\s*)?of\s+(?:the|this)\s+project\s+"
                          r"(?:has|have)\s+(?:already\s+)?been\s+commissioned\b", re.I)
_HEAD_DATE = re.compile(r"TO\s+BE\s+ANSWERED\s+(?:IN\s+LOK\s+SABHA\s+)?ON\s+(\d{1,2})[./-](\d{1,2})[./-](\d{4})", re.I)


def single_project_progress(text: str, *, answered_on: str | None = None) -> dict | None:
    """The open length of the one project a prose answer is about: {name, kind, km, done_km, quote, name_quote}.
    Only when the answer (the question's own words are skipped) introduces exactly one project by name and length
    ('Railway has taken up the work on X (289 km)') and a sentence says how much 'of the project has been
    commissioned'. The figure is a part of the project: it never makes the whole line open by itself. None when the
    text carries another answer's statement (its heading names a different date than this answer's)."""
    lines = (text or "").splitlines()
    start = next((i for i, l in enumerate(lines)
                  if re.search(r"\bANSWER\b|STATEMENT REFERRED|\(a\)\s*(?:to|&|and)\s*\([a-z]\)\s*:", l)), 0)
    body = "\n".join(lines[start:])
    m0 = re.search(r"\bANSWER\b", lines[start]) if lines[start:] else None
    if m0:
        body = body[m0.start():]
    heads = {(rc.clean_name(m.group("name")).lower(), float(m.group("km"))) for m in _SINGLE_HEAD.finditer(body)}
    if len(heads) != 1:
        return None
    head = _SINGLE_HEAD.search(body)
    name, km = rc.clean_name(head.group("name")), float(head.group("km"))
    if kind_of(name) == "unknown":
        return None
    found = [m for m in _SINGLE_OPEN.finditer(body) if m.start() > head.end()]
    if not found or len({float(m.group("done")) for m in found}) != 1:
        return None
    m = found[0]
    done = float(m.group("done"))
    if not 0 < done <= km + 0.5:
        return None
    if answered_on:
        stated = [f"{y}-{int(mo):02d}-{int(d):02d}" for d, mo, y in _HEAD_DATE.findall(body[:m.start()])]
        if stated and stated[-1] != answered_on[:10]:
            return None
    return {"name": name, "kind": kind_of(name), "km": km, "done_km": done, "quote": " ".join(m.group(0).split()),
            "name_quote": " ".join(head.group(0).split())}


# --- a project the answer says is not taken forward; a section of a named project commissioned (06-Dec-2026) ---------
#   'Ara-Bhabua Road (122 km) new line not taken forward due to sanctioned work of Ara-Sasaram new line work.'
#   'Vijaywada – Gudur 3rd line (287 Km) has been sanctioned. The section from Gudur to Peddavadlapudi (280 Km) has
#    been commissioned.'
_NOT_FORWARD = re.compile(r"(?P<name>[A-Z][^.:;|()\n]{3,90}?)\s*\(\s*(?P<km>\d{1,4}(?:\.\d+)?)\s*kms?\.?\s*\)\s*"
                          r"(?P<kind>[A-Za-z &]{0,40}?)\s*(?:project\s+)?(?:(?:has|have|had|was|is)\s+)?(?:been\s+)?"
                          r"not\s+(?:been\s+)?taken\s+forward\b[^.|\n]{0,160}", re.I)
_PROJECT_SAID = re.compile(r"(?P<name>[A-Z][^.:;|()\n]{3,90}?)\s*\(\s*(?P<km>\d{1,4}(?:\.\d+)?)\s*kms?\.?\s*\)\s*"
                           r"(?P<kind>[A-Za-z &]{0,40}?)\s*(?:project\s+)?(?:has|have)\s+been\s+(?:sanctioned|taken\s+up)\b", re.I)
_SECTION_FROM = re.compile(r"\b(?:the\s+)?section\s+from\s+(?P<a>[A-Z][A-Za-z .]{2,40}?)\s+to\s+(?P<b>[A-Z][A-Za-z .]{2,40}?)\s*"
                           r"\(\s*(?P<km>\d{1,4}(?:\.\d+)?)\s*kms?\.?\s*\)\s*(?:has|have)\s+been\s+commissioned\b", re.I)


_SECTION_AB = re.compile(r"(?<![A-Za-z])(?P<a>[A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\s*[-–]\s*(?P<b>[A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\s*"
                         r"\(\s*(?P<km>\d{1,4}(?:\.\d+)?)\s*kms?\.?\s*\)\s*section\s+(?:of\s+this\s+project\s+)?"
                         r"(?:has|have)\s+been\s+commissioned\b", re.I)
_DPR_DONE = re.compile(r"(?:Detailed\s+Project\s+Report\s*\(DPR\)|\bDPR\b)\s+for\s+(?P<name>[A-Z][^.:;|\n]{3,140}?)\s*"
                       r"\(\s*(?P<km>\d{1,4}(?:\.\d+)?)\s*kms?\.?\s*\)\s*(?P<kind>[A-Za-z &]{0,40}?)\s*(?:project\s+)?"
                       r"has\s+been\s+(?:prepared|completed)\b", re.I)


_DPR_MANY = re.compile(r"(?:Detailed\s+Project\s+Reports?\s*\(DPRs?\)|\bDPRs?\b)\s+for\s+(?P<list>[^.]{10,400}?)\s+"
                       r"have\s+been\s+(?:prepared|completed)\b", re.I)
_DPR_ITEM = re.compile(r"(?P<name>[A-Z][^,]{3,140}?)\s*\(\s*(?P<km>\d{1,4}(?:\.\d+)?)\s*kms?\.?\s*\)", re.I)


def named_sections_commissioned(text: str) -> list[dict]:
    """'On this project, Kadur-Chikmagalur (46 Km) section has been commissioned' (LS Q.3941, 17-Jul-2019): the section
    named by its two ends and its length is open. [{name, km, quote}] (a page for exactly that section takes it)."""
    m0 = re.search(r"\bANSWER\b", text or "")
    body = (text or "")[m0.start():] if m0 else (text or "")
    return [{"name": f"{m.group('a').strip()} – {m.group('b').strip()}", "km": float(m.group("km")),
             "quote": " ".join(m.group(0).split())} for m in _SECTION_AB.finditer(body)
            if all(w[:1].isupper() for w in (m.group("a") + " " + m.group("b")).split())]


def dpr_prepared(text: str) -> list[dict]:
    """'Detailed Project Report (DPR) for Kolhapur - Vaibhavwadi (...) (108 km) new line project has been prepared'
    (LS Q.5311, 25-Mar-2026): the project waits for its sanction. [{name, kind, km, quote}]."""
    m0 = re.search(r"\bANSWER\b", text or "")
    body = (text or "")[m0.start():] if m0 else (text or "")
    out = []
    for m in _DPR_DONE.finditer(body):
        name = rc.clean_name(re.sub(r"\([^)]*\)", " ", m.group("name")) + " " + (m.group("kind") or ""))
        if len(rc.place_tokens(name)) >= 2:
            out.append({"name": name, "kind": kind_of(name), "km": float(m.group("km")), "quote": " ".join(m.group(0).split())})
    # 'DPR for Agthori (Guwahati) - Dekargaon (Tezpur) New Line Project (130 Km) and Dekargaon (Tezpur) - Silghat New
    #  Line Project (28 Km) have been prepared' (LS Q.907, 04-Feb-2026): each project of the sentence
    for m in _DPR_MANY.finditer(body):
        for part in _DPR_ITEM.finditer(m.group("list")):
            raw = re.sub(r"^(?:and|&)\s+", "", re.sub(r"\([^)]*\)", " ", part.group("name")).strip(), flags=re.I)
            name = rc.clean_name(raw.replace(" Project", ""))
            if len(rc.place_tokens(name)) >= 2 and kind_of(name) != "unknown":
                out.append({"name": name, "kind": kind_of(name), "km": float(part.group("km")),
                            "quote": " ".join(m.group(0).split())})
    return out


def not_taken_forward(text: str) -> list[dict]:
    """Projects an answer says are not taken forward, by name and length: [{name, kind, km, quote}]. A row of a
    question's own words is not an answer: only text after the answer starts is read."""
    m0 = re.search(r"\bANSWER\b", text or "")
    body = (text or "")[m0.start():] if m0 else (text or "")
    out = []
    for m in _NOT_FORWARD.finditer(body):
        name = rc.clean_name(m.group("name").split(", ")[-1] + " " + (m.group("kind") or ""))
        name = re.sub(r"(?i)^(?:the\s+)?(?:work\s+(?:of|between)\s+)", "", name)
        if len(rc.place_tokens(name)) < 2:
            continue
        out.append({"name": name, "kind": kind_of(name), "km": float(m.group("km")),
                    "quote": " ".join(m.group(0).split())})
    return out


def sections_commissioned(text: str) -> list[dict]:
    """'The section from A to B (N km) has been commissioned' right after a sentence that names one project with its
    length ('X - Y 3rd line (287 Km) has been sanctioned'), in the same paragraph: N km of that project open, when A or
    B is one of its places and N is less than its length. [{name, kind, km, done_km, quote, name_quote}]."""
    m0 = re.search(r"\bANSWER\b", text or "")
    body = (text or "")[m0.start():] if m0 else (text or "")
    out = []
    for para in body.splitlines():
        heads = list(_PROJECT_SAID.finditer(para))
        for sm in _SECTION_FROM.finditer(para):
            prev = [h for h in heads if h.end() <= sm.start()]
            if not prev:
                continue
            h = prev[-1]
            # 'To improve connectivity of Ongole, Vijaywada – Gudur 3rd line (287 Km)': the name is after the clause
            name = rc.clean_name(h.group("name").split(", ")[-1] + " " + (h.group("kind") or ""))
            km, done = float(h.group("km")), float(sm.group("km"))
            places = set(rc.canon_places(name))
            ends = set(rc.canon_places(f"{sm.group('a')} - {sm.group('b')}"))
            if kind_of(name) == "unknown" or not 0 < done < km or not places & ends:
                continue
            out.append({"name": name, "kind": kind_of(name), "km": km, "done_km": done,
                        "quote": " ".join(sm.group(0).split()), "name_quote": " ".join(h.group(0).split())})
    return out


# --- when one named project was sanctioned / put in the Budget, in a sentence ---------------------------------------
#   'Deshpran-Nandigram (18.5 Km) Line was sanctioned in 2009-10 at cost of ₹ 121.44 crores.'
#   'Lalitpur-Satna-Rewa-Singrauli (541 km) new line project was included in the Budget 1997-98.'
#   '... (240 kms) new line project was included in the Budget 2016-17 and sanctioned on 31.10.2018 at a cost of `4939.78 crore.'
_SAID = re.compile(r"(?P<name>[A-Z][^.:;|\n]{4,110}?)\s*\(\s*(?P<km>\d{1,4}(?:\.\d+)?)\s*kms?\.?\s*\)(?P<tail>[^.:;|()\n]{0,60}?)\s+"
                   r"(?:was|has\s+been)\s+(?=(?:sanctioned|included)\b)(?P<rest>[^|\n]{0,220})", re.I)
_SAID_FY = re.compile(r"^sanctioned\s+in\s+(?:the\s+)?(?:year\s+)?(?:FY\s*)?((?:19|20)\d\d\s*[-–]\s*\d{2,4})\b", re.I)
_SAID_BUDGET = re.compile(r"^included\s+in\s+(?:the\s+)?(?:Railway\s+)?Budget\s+(?:of\s+)?((?:19|20)\d\d\s*[-–]\s*\d{2,4})\b", re.I)
_SAID_ON = re.compile(r"^[^.]{0,90}?\bsanctioned\s+on\s+(\d{1,2})[./-](\d{1,2})[./-]((?:19|20)\d\d)\b", re.I)
_SAID_COST = re.compile(r"^sanctioned\b[^.]{0,90}?\bat\s+(?:an?\s+|the\s+)?(?:estimated\s+|anticipated\s+)?cost\s+of\s*(?:₹|Rs\.?|`)\s*([\d,]+(?:\.\d+)?)\s*(?:crore|cr)", re.I)
# words before the project's name in the same sentence
_LEAD_IN = re.compile(r"^.*(?:\b(?:work\s+(?:of|on|for)|construction\s+of|projects?\s+(?:of|namely|viz\.?)|parts?\s+of|leg\s+of|sanctioning\s+of)|"
                      r"\([a-z]\)\s*(?:(?:to|&|and|,)\s*\([a-z]\)\s*)?:?|^to\s+(?:improve|augment|enhance)[^,]{3,90},|"
                      r"^(?:however|further|moreover|meanwhile|subsequently|in\s+addition),)\s+(?:the\s+)?", re.I)
_CAPS_HEADING = re.compile(r"^(?:[A-Z]{2,}[A-Z0-9&,.()–\- ]*\s)+(?=[A-Z][a-z])")
_SAID_NOT_WORK = re.compile(r"\bsurvey|\bFLS\b|\bDPR\b|detailed\s+project\s+report|\bland\s+acquisition\b", re.I)


def said_about_one(text: str) -> list[dict]:
    """What sentences of an answer say about one project named with its length: the year (or day) it was sanctioned,
    the Railway Budget it was included in, the cost at sanction. The question's own words are skipped."""
    lines = (text or "").splitlines()
    start = next((i for i, l in enumerate(lines) if re.search(r"\bANSWER\b|STATEMENT REFERRED|\(a\)\s*(?:to|&|and|,)", l)), 0)
    out = []
    for line in lines[start:]:
        if line.startswith("|"):
            continue
        for m in _SAID.finditer(line):
            rest = m.group("rest")
            end = re.search(r"(?<!Rs)\.(?:\s|$)", rest)
            said = rest[:end.start() if end else len(rest)]
            if _SAID_NOT_WORK.search(m.group("name")) or _SAID_NOT_WORK.search(said):
                continue  # a survey, a project report or a sum for land was sanctioned, not the project
            name = _CAPS_HEADING.sub("", _LEAD_IN.sub("", " ".join(m.group("name").split())))
            o = {"name": rc.clean_name(name), "raw": f"{name} {m.group('tail')}", "km": float(m.group("km"))}
            for key, rx in (("sanction_fy", _SAID_FY), ("budget_fy", _SAID_BUDGET)):
                x = rx.search(said)
                if x and fy_cell(x.group(1)):
                    o[key] = fy_cell(x.group(1))
            x = _SAID_ON.search(said)
            if x:
                o["sanction_date"] = f"{x.group(3)}-{int(x.group(2)):02d}-{int(x.group(1)):02d}"
            x = _SAID_COST.search(said)
            if x:
                o["sanctioned_cost_cr"] = float(x.group(1).replace(",", ""))
            if len(o) > 3 and len(rc.place_tokens(o["name"])) >= 2:
                o["quote"] = (line[m.start():m.start("rest")] + said).strip()
                out.append(o)
    return out


_PDF_ROW = re.compile(r"^\s*(\d{1,3})[.)]?\s+(?P<name>.+?\(\s*\d{1,4}(?:\.\d+)?\s*km\s*\)[^\d|]{0,40}?)\s+(?P<cost>\d{1,3}(?:,\d{2,3})+|\d{1,6})(?:\.\d+)?\s*$", re.I)


def pdf_to_struct(text: str) -> str:
    """Make a PDF answer look like docx_text output where rows are recognisable ('1 X new line (76 Km) 802')."""
    out = []
    in_table = False
    for line in (text or "").splitlines():
        m = _PDF_ROW.match(line)
        if m:
            if not in_table:
                out.append("| SN | Project | Cost (Rs. in Cr.) |")
                in_table = True
            out.append(f"| {m.group(1)} | {m.group('name').strip()} | {m.group('cost')} |")
        else:
            if line.strip():
                in_table = False if not re.match(r"^\s*\d+\s*$", line) else in_table
                out.append(line.strip())
    return "\n".join(out)


# ---------------------------------------------------------------------------
# crawl
# ---------------------------------------------------------------------------

def keep(q: dict, subject_re: re.Pattern) -> bool:
    return "RAILWAY" in (q.get("ministry") or "").upper() and bool(subject_re.search(q.get("subjects") or ""))


def has_rows(body: str | None) -> bool:
    return any(l.startswith("|") for l in (body or "").splitlines())


def lists_projects(body: str | None) -> bool:
    """An answer that gives a list: three lengths or more, or an appendix / 'as under' list."""
    b = body or ""
    return len(_KM_ANY.findall(b)) >= 3 or bool(re.search(r"annex|append|statement showing|as under|as follows", b, re.I))


def with_tables(body: str, tables: str) -> str:
    return f"{body}\n{TABLES_MARK}\n{strip_names(tables)}"


def split_tables(body: str | None) -> tuple[str, str]:
    """(the answer's text, the rows read from its PDF)."""
    text, _, tables = (body or "").partition(f"\n{TABLES_MARK}\n")
    return text, tables


def fetch_tables(client, url: str, log=print) -> str | None:
    """The tables of an answer's PDF; '' when it has none, None when it could not be fetched or read (tried again)."""
    try:
        f = client.get(url, ext="pdf")
    except (Blocked, RobotsDisallowed):
        raise
    except FetchError as exc:
        log(f"[rail_sansad] {url.split('/')[-1][:60]}: {str(exc)[:100]}")
        return None
    if not f.content.startswith(b"%PDF"):
        return None
    try:
        return pdf_tables(f.content)
    except Exception as exc:  # noqa: BLE001 - malformed PDFs are common
        log(f"[rail_sansad] {url.split('/')[-1][:60]}: unreadable ({type(exc).__name__})")
        return ""


def reread_tables(ctx, client, max_docs: int, log=print) -> dict:
    """Stored answers that list projects but have no table row: read the tables from the PDF of the same answer, once
    per answer, newest first. The text stays as it is (the rows are added after TABLES_MARK), and the answer's `meta`
    says where they came from (`tables_url`) or that the PDF has none."""
    counts = {"reread": 0, "with_tables": 0, "left": 0}
    d = db.documents
    with ctx.engine.connect() as conn:
        rows = conn.execute(select(d.c.id, d.c.title, d.c.body, d.c.meta).where(d.c.source == SOURCE)
                            .order_by(d.c.published_at.desc())).fetchall()
    todo = []
    for r in rows:
        meta = db.loads(r.meta, {}) or {}
        if meta.get("pdf_url") and "tables_url" not in meta and not has_rows(r.body) and lists_projects(r.body):
            todo.append((r, meta))
    for r, meta in todo[:max_docs]:
        tables = fetch_tables(client, meta["pdf_url"], log)
        if tables is None:
            continue
        counts["reread"] += 1
        counts["with_tables"] += bool(tables)
        body = with_tables(r.body, tables) if tables else r.body
        meta["tables_url"] = meta["pdf_url"] if tables else None
        with ctx.engine.begin() as conn:
            conn.execute(d.update().where(d.c.id == r.id).values(
                body=body, meta=db.dumps(meta), content_hash=hashlib.sha256(f"{r.title}\n{body}".encode()).hexdigest()))
    counts["left"] = len(todo) - counts["reread"]
    return counts


def crawl(ctx, cfg: dict, log=print) -> dict:
    from .docs import already_have, store_document

    scfg = cfg.get("sansad", {})
    subject_re = re.compile(scfg.get("subject_re", r"project|line|doubling|corridor|bullet|high speed|gauge"), re.I)
    max_docs = int(ctx.options.get("max_answers", scfg.get("max_answers", 400)))
    counts = {"searches": 0, "candidates": 0, "fetched": 0, "docx": 0, "pdf": 0, "new_docs": 0, "errors": 0}
    cands: dict[str, dict] = {}
    with rc.polite_client(SOURCE, ctx.run_id, ctx.engine, hosts=HOSTS, timeout=60) as client:
        for ls in scfg.get("lok_sabhas", [18, 17]):
            for term in scfg.get("terms", []):
                page = 1
                while True:
                    f = client.get(LS_API, params={"loksabhaNo": ls, "pageNo": page, "pageSize": 500, "locale": "en",
                                                   "keyWord": term})
                    counts["searches"] += 1
                    try:
                        payload = json.loads(f.text)
                    except ValueError:
                        break
                    block = payload[0] if isinstance(payload, list) and payload else (payload or {})
                    items = block.get("listOfQuestions") or []
                    total = int(block.get("totalRecordSize") or len(items))
                    for q in items:
                        if not keep(q, subject_re) or not (q.get("questionsDocPath") or q.get("questionsFilePath")):
                            continue
                        key = f"LS{q.get('lokNo')}-{(q.get('type') or '')[:1]}{q.get('quesNo')}-{q.get('date')}"
                        cands.setdefault(key, {"q": q, "terms": []})["terms"].append(term)
                    if page * 500 >= total or not items:
                        break
                    page += 1
        counts["candidates"] = len(cands)
        log(f"[rail_sansad] {len(cands)} Railways answers match the subject filter")
        ordered = sorted(cands.items(), key=lambda kv: parse_loose(kv[1]["q"].get("date")) or "", reverse=True)
        for key, c in ordered:
            if already_have(ctx, SOURCE, key) and not ctx.options.get("refetch"):
                continue
            if counts["fetched"] >= max_docs:
                break
            q = c["q"]
            body, fmt, fetch, url = None, None, None, None
            for fmt_, u in (("docx", q.get("questionsDocPath")), ("pdf", q.get("questionsFilePath"))):
                if not u:
                    continue
                try:
                    fetch = client.get(u, ext=fmt_)
                except (Blocked, RobotsDisallowed):
                    raise
                except FetchError as exc:
                    counts["errors"] += 1
                    log(f"[rail_sansad] {key} {fmt_}: {str(exc)[:100]}")
                    continue
                try:
                    body = docx_text(fetch.content) if fmt_ == "docx" else pdf_to_struct(pdf_text(fetch.content))
                except (ValueError, KeyError, zipfile.BadZipFile, ET.ParseError) as exc:
                    log(f"[rail_sansad] {key} {fmt_}: unreadable ({type(exc).__name__})")
                    body = None
                    continue
                fmt, url = fmt_, u
                break
            if body is None:
                continue
            counts["fetched"] += 1
            counts[fmt] += 1
            subject = " ".join((q.get("subjects") or "").split())
            title = f"Lok Sabha {q.get('lokNo')} {(q.get('type') or '').title()} Q.{q.get('quesNo')}: {subject}"
            body = _strip_members(body)
            extra = {}
            pdf_url = q.get("questionsFilePath")
            if fmt == "docx" and pdf_url and not has_rows(body) and lists_projects(body):
                tables = fetch_tables(client, pdf_url, log)
                if tables is not None:
                    extra = {"tables_url": pdf_url if tables else None}
                    body = with_tables(body, tables) if tables else body
            _, state = store_document(
                ctx, source=SOURCE, kind="parliament_question", key=key, url=url, title=title,
                published_at=parse_loose(q.get("date")), body=body,
                meta={"house": "Lok Sabha", "lok_sabha": q.get("lokNo"), "session": q.get("sessionNo"),
                      "number": q.get("quesNo"), "type": q.get("type"), "ministry": q.get("ministry"),
                      "subject": subject, "format": fmt, "terms": c["terms"],
                      "pdf_url": pdf_url, **extra}, fetch_id=fetch.id)
            counts["new_docs"] += state == "new"
        counts["tables"] = reread_tables(ctx, client, int(ctx.options.get("max_tables", scfg.get("max_tables", 60))), log)
    return counts


_MEMBER_LINE = re.compile(r"^[†*]?\s*\*?\d{1,5}\.\s+(?:(?:SHRI|SMT|DR|KUMARI|ADV|PROF|SUSHRI|SHRIMATI|MS|MR)\.?\s)", re.I)


_MINISTER_LINE = re.compile(r"^\(?(?:SHRI|SMT|DR|KUMARI|SUSHRI|SHRIMATI)\.?\s+[A-Z .]+\)?$")

# The one-line layouts (a Word answer whose question is a single paragraph, and every 'statement laid on the Table'):
#   '... NEW RAILWAY LINE PROJECT †*392. SHRI X: Will the Minister ...'      askers after the question number
#   '... RAIL PROJECTS IN ANDHRA PRADESH SHRI X: 864. Will the Minister ...'  askers before it
#   '... ANSWER MINISTER OF RAILWAYS ... (SHRI X) (a) to (e): ...'            the minister, in brackets
#   'STARRED QUESTION NO. 392 BY SHRI X AND DR. Y TO BE ANSWERED IN LOK SABHA ON ...'   the statement's heading
_HON = (r"(?:SHRIMATI|SHRI|SMT|SUSHRI|KUMARI|KUNWAR|KUM|DR|ADV|ADVOCATE|PROF|MS|MR|COL|CAPT|CAPTAIN|SARDAR|THIRU|TMT|"
        r"SELVI|SADHVI|MAULANA|SH|KM|ER|MAJ|GEN|LT|JUSTICE|MAHANT|SWAMI|SANT|CHAUDHARY)")
_NAME_WORD = r"[A-Z“”\"][A-Z.'’“”\"\-]*"
_NOT_NAME = r"(?!(?:AND|TO|REGARDING|WILL|BE|IN|ON|BY|FOR)\b)"
_NAME = (rf"(?<![A-Za-z]){_HON}\b\.?\s*(?:\(\s*{_HON}\.?\s*\)\s*)?{_NOT_NAME}{_NAME_WORD}"
         rf"(?:[ \t]+{_NOT_NAME}(?:\(\s*)?{_NAME_WORD}(?:\s*\))?){{0,7}}"
         rf"(?:[ \t]+alias(?:[ \t]+{_NOT_NAME}{_NAME_WORD}){{1,4}})?")
_NAMES = rf"{_NAME}(?:[ \t]*(?:,|:|;|AND\b|&)[ \t]*{_NAME})*"
# a questioner line carries the question number or ends in ':' / ',' ('2549 SHRI X', 'SMT. Y:'); a subject line in
# capitals that happens to start with 'DR.' / 'SHRI' ('DR. AMBEDKAR NAGAR ...') has neither and is kept
_ASKER_LINE = re.compile(rf"^(?:[†*\s]*\d{{1,5}}\s*\.?\s*{_NAMES}\s*[:,;]?|{_NAMES}\s*[:,;])$")
_ASKER_LINE_MIXED = re.compile(rf"^(?:[†*\s]*\d{{1,5}}\s*\.?\s*)?{_HON}\b\.?\s+[A-Za-z][A-Za-z.'’\- ]{{1,70}}:$", re.I)
_INLINE_ASKERS = re.compile(rf"(?P<num>[†*]*\s*\*?\d{{1,5}}(?:\s*\.)?)\s*{_NAMES}\s*:?\s*(?=Will\b|WILL\b)")
_INLINE_ASKERS_FIRST = re.compile(rf"{_NAMES}\s*(?::\s*-?\s*)+(?=(?:[†*]*\s*\*?\d{{1,5}}\s*\.\s*)?(?:Will\b|WILL\b|\(a\)))")
# (the heading is in capitals: 'NO. 12 BY ... TO BE'; a sentence 'no. 2 by RVNL to be commissioned' is not one)
_BY_ASKERS = re.compile(r"(?P<q>\bN[Oo]\s*\.?\s*[†*]*\d{1,5})\s+(?:ASKED\s+)?BY\s+[A-Za-z][A-Za-z.,:;'’“”\"()&\s\-]{2,2500}?\s*"
                        r"(?=TO\s+BE\b|REGARDING|FOR\s+ANSWER|FOR\s+REPLY|ANSWERED\s+ON|DUE\s+FOR)")
_BY_ASKERS_CUT = re.compile(rf"(?P<q>\bN[Oo]\s*\.?\s*[†*]*\d{{1,5}})\s+(?:ASKED\s+)?BY\s+{_NAMES}(?:[ \t]+AND\b)?")
# a name the Word text broke around the question number: 'SHRI X †2974.alias Y: Will the Minister'
_ASKER_AROUND_NUM = re.compile(rf"{_NAME}\s*(?P<num>[†*]*\d{{1,5}}\s*\.)\s*alias(?:[ \t]+{_NAME_WORD}){{1,4}}\s*:\s*")
_INLINE_MINISTER = re.compile(rf"(?P<pre>MINIST(?:ER|RY)\b[^()\n]{{0,260}}?)\(\s*{_NAME}\s*\)[ \t]*")
_MP_IN_PROSE = re.compile(r"(?P<who>Hon['’]ble\s+Members?\s+of\s+Parliament),?\s+(?:Shri|Smt|Dr|Sushri|Kumari|Prof|Adv|Ms|Mr)\.?"
                          r"\s+[A-Z][A-Za-z.]*(?:\s+[A-Z][A-Za-z.]*){0,4}")
_MP_BEFORE_TITLE = re.compile(r"(?:Shri|Smt|Dr|Sushri|Kumari|Prof|Adv|Ms|Mr)\.?\s+[A-Z][A-Za-z.]*(?:\s+[A-Z][A-Za-z.]*){0,4},?\s+"
                              r"(?=Hon['’]ble\s+(?:MP\b|Members?\s+of\s+Parliament))")


def _strip_members(text: str) -> str:
    """Drop the questioners and the answering minister's name, so no personal names are stored with the answer:
    their own lines ('588. DR. X:', '(SHRI X)'), and the same names written inside a line (the one-paragraph question
    of a Word answer, the heading of a statement laid on the Table: 'QUESTION NO. 392 BY SHRI X TO BE ANSWERED ...').
    The question number, date and subject stay. Running it again over its own output changes nothing."""
    text = _BY_ASKERS.sub(lambda m: m.group("q") + " ", text)
    text = _BY_ASKERS_CUT.sub(lambda m: m.group("q"), text)
    text = _MP_BEFORE_TITLE.sub("", _MP_IN_PROSE.sub(lambda m: m.group("who"), text))
    lines = text.splitlines()
    # questioner lines stand above 'Will the Minister ...': below it a line that starts with 'Shri' / 'Dr.' is the
    # answer's own text (a station, a train) and is kept
    ask = next((i for i, l in enumerate(lines) if re.search(r"\bWill\s+the\s+Minister\b", l, re.I)), -1)
    out = []
    for i, l in enumerate(lines):
        s = l.strip()
        if _MEMBER_LINE.match(s) or _MINISTER_LINE.match(s) or (i < ask and (_ASKER_LINE.match(s)
                                                                              or _ASKER_LINE_MIXED.match(s))):
            continue
        l = _ASKER_AROUND_NUM.sub(lambda m: m.group("num") + " ", l)
        l = _INLINE_ASKERS.sub(lambda m: m.group("num") + " ", l)
        l = _INLINE_ASKERS_FIRST.sub("", l)
        out.append(_INLINE_MINISTER.sub(lambda m: m.group("pre"), l))
    return "\n".join(out)


def scrub_stored(engine) -> dict:
    """Run `_strip_members` over the answers already stored (bodies kept from before a layout was covered), in place.
    The content hash is recomputed the way `docs.store_document` does, so a later re-fetch of the same answer (whose
    text goes through `_strip_members` too) compares equal and does not bring the names back."""
    changed = 0
    with engine.begin() as conn:
        rows = conn.execute(select(db.documents.c.id, db.documents.c.title, db.documents.c.body)
                            .where(db.documents.c.source == SOURCE)).fetchall()
        for r in rows:
            body = _strip_members(r.body or "")
            if body != (r.body or ""):
                conn.execute(db.documents.update().where(db.documents.c.id == r.id).values(
                    body=body, content_hash=hashlib.sha256(f"{r.title}\n{body}".encode()).hexdigest()))
                changed += 1
    return {"documents": len(rows), "changed": changed}


# --- every other place a Parliament answer is stored (road ministry, metro, the data.gov.in source links) ----------
# Those are PDF texts of both Houses: wrapped lines, mixed-case names, annexure headings ('... ASKED BY SHRI X AND
# DR. Y REGARDING ...'), and for a few starred questions the oral supplementaries ('SHRI X : Sir, ...').
_HON_ANY = rf"(?i:{_HON}|MRS)"
_WORD_ANY = r"[A-Za-z][A-Za-z.'’\-]*"
_NAME_ANY = (rf"(?<![A-Za-z]){_HON_ANY}\b\.?[ \t]*(?:\(\s*{_HON_ANY}\.?\s*\)[ \t]*)?"
             rf"(?P<n>[A-Z][A-Za-z.'’\-]*(?:[ \t]\.)?(?:[ \t]+(?:{_WORD_ANY}|\([A-Za-z. ]{{1,30}}\))){{0,8}}?)")
# a questioner in the heading: the name ends at ':' / ',' / ';', before the next questioner or 'Will the Minister'
_HEAD_NAME = re.compile(rf"{_NAME_ANY}[ \t]*(?=[:,;]|[ \t]+(?:AND|and)[ \t]+{_HON_ANY}\b|[ \t]*&|[ \t]+W\s?ill\b)")
_HEAD_NAME_EOL = re.compile(rf"{_NAME_ANY}[ \t]*$")
_NUM_PREFIX = re.compile(r"^(?:N[Oo]\.?\s*)?[†*#\s]*\d{1,5}[#*]?\s*[.:]?\s*")
_ASK = re.compile(r"(?:\bW\s?|^\s*)ill\s+the\s+Minister\b", re.I)  # (a PDF may break 'W' / 'ill the Minister')
_MINISTER_ANY = re.compile(rf"(?i:MINIST(?:ER|RY))\b[^()\[\]]{{0,300}}?[(\[]\s*{_HON_ANY}\b\.?\s*"
                           rf"(?P<n>[A-Z][A-Za-z.'’\-\s]{{1,70}}?)\s*[)\]]")  # (the name may wrap inside the brackets)
_BRACKET_NAME_LINE = re.compile(rf"^\|?[ \t]*[(\[][ \t]*{_NAME_ANY}[ \t]*[)\]][ \t]*(?:\|[ \t]*)*$", re.M)
_SPEAKER = re.compile(rf"^(?:\d{{1,3}}[ \t]+)?(?P<all>(?:{_HON})\b\.?[ \t]*(?P<n>[A-Z][A-Z.'’\-]*(?:[ \t]+[A-Z][A-Z.'’\-]*){{0,6}}))[ \t]*:[ \t]*(?=\S)", re.M)
_ASKED_BY = re.compile(rf"[ \t]*,?[ \t]*\bASKED(?:[\s|]+BY\b[\s|]*|[\s|]+(?={_HON}\b))")
_ASKED_STOP = {"REGARDING", "DETAILS", "DETAIL", "THE", "LENGTH", "STATUS", "ON", "OF", "IN", "FOR", "TO", "STATE",
               "STATEMENT", "LIST", "YEAR", "NUMBER", "NATIONAL", "METRO", "PROJECTS", "PROJECT", "ANNEXURE", "AND",
               "TOTAL", "FUNDS", "NAME", "SL", "SR", "S", "NH", "NHS", "ROAD", "ROADS", "CONSTRUCTION", "DEVELOPMENT"}
_SEP = re.compile(r"(?:[\s|]*(?:,|;|&|\bAND\b|\band\b))?[\s|]*")
_HON_AT = re.compile(rf"{_HON_ANY}\b\.?\s*(?:\(\s*{_HON_ANY}\.?\s*\)\s*)?")
# '2794. DR. X: Will the Minister of ...' on one line of a PDF: the question's first words stay
_LINE_ASKER_WILL = re.compile(rf"^(?P<num>[†*#]*[ \t]*\*?\d{{1,5}}[.:]?)[ \t]+{_HON_ANY}\b[^\n:]{{1,120}}?:[ \t]*(?=W\s?ill\b)", re.M)
_NAME_TAIL = re.compile(r"^[A-Z][A-Za-z.'’\- ]{1,40}?\s*[:,;]\s*\[?$")  # a wrapped name's last words: 'RAJENIMBALKAR:'
# a person named with an office or a qualification in the answer's own prose
_NAME_MIXED = r"(?:Shrimati|Shri|Smt|Sushri|Kumari|Dr|Prof|Ms|Mrs|Mr)\b\.?[ \t]+[A-Z][A-Za-z.]*(?:[ \t]+[A-Z][A-Za-z.]*){0,3}"
_PERSON_CTX = re.compile(
    rf"(?P<pre>(?:Prime\s+Minister|Chief\s+Minister|Minister|President|Governor|the\s+then|Professor\s+from\s+[A-Za-z\-]+),?\s+)"
    rf"{_NAME_MIXED}|{_NAME_MIXED}(?=\s*\((?:PhD|Ph\.D|Retd)|,\s+(?:the\s+)?(?:former|then|Sr\.|Retd|retired|ex-))")
_HINDI_HON = r"(?:श्रीमती|श्रीभती|श्री|डॉ\.?|डा\.|कुमारी|सुश्री)"
_HINDI_ASKER = re.compile(rf"^[†*\t ]*(?:\d{{1,5}}[ \t]*\.?[ \t]*)?{_HINDI_HON}[ \t]*[^\n:|]{{2,60}}:\S?[ \t]*", re.M)
_HINDI_BRACKET = re.compile(rf"\([ \t]*{_HINDI_HON}[^()\n]{{2,60}}\)")
# the oral supplementaries of a starred question (from the first speaker on): people are named in the talk itself
_ORAL_NAME = re.compile(r"(?<![A-Za-z])(?:Shrimati|Shri|Smt|Sushri|Kumari|Dr|Prof|Ms|Mrs|Mr)\b\.?[ \t]+"
                        r"(?!(?:Deputy|Chairman|Vice|Speaker|Minister|Chairperson)\b)"
                        r"[A-Z][A-Za-z.]*(?:(?<!\.)[ \t]+(?!(?:Sir|Madam|I|The|We|My)\b)[A-Z][A-Za-z.]*){0,3}")
_ORAL_LABEL = re.compile(r"^(?:\d{1,3}[ \t]+)?(?=[^\n:]*(?:[ऀ-ॿ]|\(cid:))[^\n:|]{2,45}[ \t]:[ \t]+", re.M)
_REMOVED = "[name removed]"
_OFFICES = {"CHAIRMAN", "DEPUTY", "VICE", "SPEAKER", "CHAIRPERSON", "MINISTER", "THE", "OF", "STATE", "PRIME"}
# the Hindi half of a Rajya Sabha answer (often stored with a broken font mapping, so the titles cannot be relied on):
# the questioner line 'NNN. <name>:', a line that is one bracket (the minister), '<title> <name> द्वारा' (asked by)
_HINDI_NUM_LINE = re.compile(r"^(?P<num>[†*#\t ]*\d{1,5}[.#]?)[ \t]+(?=[^\n]*[\u0900-\u097F])[^\n|]{2,60}[:ः]\S{0,2}[ \t]*$", re.M)
_HINDI_BRACKET_LINE = re.compile(r"^[ \t]*\((?=[^()\n]*[\u0900-\u097F])[^()\n]{3,50}\)[ \t]*$", re.M)
_HINDI_BY = re.compile(rf"{_HINDI_HON}[ \t\u200d]*[^\n|]{{2,45}}?(?=[ \t\u200d]*द्वारा)")
_WRAP = r"(?:[\s.\-'’()]|\|)*"


def _name_tokens(name: str) -> tuple[str, ...]:
    return tuple(t.upper() for t in re.findall(r"[A-Za-z]+", name))


def _learn_names(text: str) -> set[tuple[str, ...]]:
    """The names a Parliament answer itself marks as people: its questioners (the lines right above 'Will the
    Minister', 'ASKED BY ... REGARDING'), the answering minister in brackets, the speakers of the oral
    supplementaries."""
    found: set[tuple[str, ...]] = set()
    lines = text.splitlines()
    asks = [i for i, l in enumerate(lines) if _ASK.search(l)]
    for i, l in enumerate(lines[:asks[0] + 1] if asks else []):
        found.update(_name_tokens(m.group("n")) for m in _HEAD_NAME.finditer(l.strip()))
    for j in asks:
        found.update(_name_tokens(m.group("n")) for m in _HEAD_NAME.finditer(_ASK.split(lines[j])[0] + " Will"))
        # the block of questioner lines right above the question ('3101. Shri A B' / 'Shri C D' / 'Smt. E:'); it
        # counts when one of its lines carries the question number or ends in ':' / ',' (a subject line has neither)
        block, sure, i, blank = [], False, j - 1, 0
        while i >= 0 and blank <= 3:
            s = lines[i].strip()
            i -= 1
            if not s or s == "W":
                blank += 1
                continue
            num = _NUM_PREFIX.match(s)
            rest = s[num.end():] if num else s
            if not _HON_AT.match(rest) and _NAME_TAIL.match(s) and i >= 0:  # the line above holds the name's start
                up = lines[i].strip()
                up = up[_NUM_PREFIX.match(up).end():] if _NUM_PREFIX.match(up) else up
                if _HON_AT.match(up):
                    num, rest, i = _NUM_PREFIX.match(lines[i].strip()), f"{up} {s.rstrip('[ ')}", i - 1
            if not _HON_AT.match(rest) or len(rest) > 200 or re.search(r"[a-z]{3,}\s+[a-z]{3,}\s+[a-z]{3,}", rest):
                break
            blank = 0
            block.append(rest)
            sure = sure or bool(num) or rest.rstrip().endswith((":", ",", ";"))
        if sure:
            for rest in block:
                found.update(_name_tokens(m.group("n")) for m in _HEAD_NAME.finditer(rest))
                found.update(_name_tokens(m.group("n")) for m in _HEAD_NAME_EOL.finditer(rest))
    found.update(_name_tokens(m.group("n")) for m in _MINISTER_ANY.finditer(text))
    found.update(_name_tokens(m.group("n")) for m in _BRACKET_NAME_LINE.finditer(text))
    found.update(_name_tokens(m.group("n")) for m in _SPEAKER.finditer(text))
    for m in _ASKED_BY.finditer(text):
        found.update(_asked_by_end(text, m.end(), ())[1])
    return {n for n in found if n and not (len(n) == 1 and len(n[0]) < 3) and not set(n) <= _OFFICES}


def _known_at(text: str, pos: int, known) -> int | None:
    """End of a known name (its words in order, however the line was wrapped) starting at `pos`, else None."""
    for toks in known:  # longest first
        m = re.compile(_WRAP.join(re.escape(t) for t in toks) + r"\b\.?", re.I).match(text, pos)
        if m:
            return m.end()
    return None


def _asked_by_end(text: str, pos: int, known) -> tuple[int, list[tuple[str, ...]]]:
    """Where the list of names after 'ASKED BY' ends: 'SHRI X, SMT. Y AND DR. Z' up to 'REGARDING' / the subject."""
    names = []
    end = pos
    while True:
        h = _HON_AT.match(text, pos)
        if not h:
            break
        e = _known_at(text, h.end(), known)
        if e is None:  # not a name seen in the heading: words in capitals on this line, up to the subject's words
            e, toks = h.end(), []
            for w in re.compile(rf"\s*({_WORD_ANY})").finditer(text, h.end()):
                if w.start() != e or ("\n" in w.group(0) and toks) or len(toks) >= 6 or not w.group(1)[0].isupper() or \
                        w.group(1).rstrip(".").upper() in _ASKED_STOP:
                    break
                toks.append(w.group(1))
                e = w.end()
            if not toks:
                break
            names.append(_name_tokens(" ".join(toks)))
        end = e
        sep = _SEP.match(text, end)
        if not _HON_AT.match(text, sep.end()):
            break
        pos = sep.end()
    return end, names


def strip_names(text: str) -> str:
    """`_strip_members` for any stored Parliament answer (PDF text of either House), plus the layouts those carry:
    the questioner after 'NO. 3087', names in mixed case, 'ASKED BY ... REGARDING' in annexure headings, the minister
    in brackets on a line or in a table cell, speakers of the oral supplementaries. A name the answer marks as a
    person in one of those places is then removed wherever it is written with its title ('asked by Shri X'); a
    place or train ('Dr. Ambedkar Nagar', 'Shri Mata Vaishno Devi Katra') is never marked that way and stays.
    Running it again over its own output changes nothing."""
    tail = text[len(text.rstrip("\n")):]  # (splitting into lines below would eat it, one newline a run)
    text = text[:len(text) - len(tail)] if tail else text
    if not text:
        return text + tail
    known = sorted(_learn_names(text), key=lambda t: (-len(t), t))
    # 'ASKED BY <names>' goes whole (the words too: nothing is left to ask by)
    out, last = [], 0
    for m in _ASKED_BY.finditer(text):
        if m.start() < last:
            continue
        end, _ = _asked_by_end(text, m.end(), known)
        if end == m.end():
            continue
        out.append(text[last:m.start()])
        last = end
    text = "".join(out) + text[last:]
    text = _strip_members(_LINE_ASKER_WILL.sub(lambda m: m.group("num") + " ", text))
    text = _HINDI_BRACKET.sub("", _HINDI_ASKER.sub("", text))
    text = _HINDI_BY.sub("", _HINDI_BRACKET_LINE.sub("", _HINDI_NUM_LINE.sub(lambda m: m.group("num"), text)))
    text = _BRACKET_NAME_LINE.sub("", text)
    text = _MINISTER_ANY.sub(lambda m: m.group(0)[:max(m.group(0).rfind("("), m.group(0).rfind("["))].rstrip(" \t"), text)
    oral = _SPEAKER.search(text)
    if oral:
        head, talk = text[:oral.start()], text[oral.start():]
        talk = _ORAL_LABEL.sub("", _SPEAKER.sub(lambda m: m.group(0) if set(_name_tokens(m.group("n"))) <= _OFFICES else "", talk))
        text = head + talk
    cut = "\x00"  # where a name stood: only those lines are tidied below
    if known:
        hon = rf"(?<![A-Za-z]){_HON_ANY}\b\.?\s*(?:\(\s*{_HON_ANY}\.?\s*\)\s*)?"
        for toks in known:
            # (an alias in brackets closes inside the name: 'SHRI A B (C D):'; the bracket around '(SHRI A B)' is not ours)
            rx = re.compile(hon + _WRAP.join(re.escape(t) for t in toks) + r"\b\.?(?P<close>[ \t]*\))?(?:[ \t]*[:;])?", re.I)
            text = rx.sub(lambda m: cut + (")" if m.group("close") and m.group(0).count(")") > m.group(0).count("(") else ""), text)
    if oral:
        at = min(oral.start(), len(text))
        talk = _ORAL_NAME.sub(_REMOVED, text[at:])
        for toks in known:  # the talk also uses a known person's name without the title ('Nitin Xji', 'Xji')
            if len(toks) >= 2 and len(toks[-1]) >= 4:
                first, last = toks[-2].capitalize(), toks[-1].capitalize()
                talk = re.sub(rf"\b(?:{re.escape(first)}\s+)?{re.escape(last)}(?:ji|jee)?\b", _REMOVED, talk)
        text = text[:at] + talk
    text = _PERSON_CTX.sub(lambda m: (m.group("pre") or "") + _REMOVED, text)
    if cut in text:
        # what a removed name leaves behind: 'NO. 3087 :', 'X, Y AND', empty brackets
        sep = r"(?:[:,;&]|\bAND\b|\band\b)"
        lines = text.split("\n")
        for i, l in enumerate(lines):
            if cut not in l:
                continue
            l = re.sub(rf"[(\[]\s*{cut}\s*[)\]]", cut, l)
            l = re.sub(rf"{cut}(?:[ \t]*{sep})*[ \t]*(?={cut})", "", l)
            l = re.sub(rf"(?:[ \t]*{sep})*[ \t]*{cut}(?:[ \t]*{sep})*[ \t]*$", "", l)
            lines[i] = l.replace(cut, "")
        text = "\n".join(lines)
    return text + tail


def clean_meta(meta: dict | None) -> dict:
    """An answer's metadata without the questioners (the Lok Sabha / Rajya Sabha search returns them)."""
    return {k: v for k, v in (meta or {}).items() if k not in ("members", "member", "name", "asked_by")}


def scrub_answers(engine, table, source: str, *, rehash: bool = True) -> dict:
    """`strip_names` + `clean_meta` over the stored answers of one source (`documents` or `metro_documents`), in
    place. rehash: the content hash is recomputed the way the store functions do (sha256 of title + body), so a
    re-fetch, which stores the stripped text, compares equal. (The data.gov.in source links keep the hash of the
    fetched file instead: rehash=False.)"""
    import hashlib

    from sqlalchemy import select

    from .. import db

    bodies = metas = 0
    with engine.begin() as conn:
        rows = conn.execute(select(table.c.id, table.c.title, table.c.body, table.c.meta)
                            .where(table.c.source == source)).fetchall()
        for r in rows:
            vals = {}
            body = strip_names(r.body or "")
            if body != (r.body or ""):
                vals["body"] = body
                if rehash:
                    vals["content_hash"] = hashlib.sha256(f"{r.title}\n{body}".encode()).hexdigest()
                bodies += 1
            meta = db.loads(r.meta, {}) or {}
            if clean_meta(meta) != meta:
                vals["meta"] = db.dumps(clean_meta(meta))
                metas += 1
            if vals:
                conn.execute(table.update().where(table.c.id == r.id).values(**vals))
    return {"documents": len(rows), "bodies": bodies, "meta": metas}
