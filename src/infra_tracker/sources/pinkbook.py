"""The Railway Board's "Pink Book" (Works, Machinery & Rolling Stock Programme of Railways), 2024-25: every sanctioned
work of each zonal railway and production unit, with its cost, the money spent on it and the year's outlay.

Where: the Railway Board's old site lists one PDF per zone / unit on the "Pink_book_2024-25R" page
    https://ir.indianrailways.gov.in/railwayboard/view_section.jsp?lang=0&id=0,1,304,366,539,3032
    -> /railwayboard/uploads/directorate/finance_budget/PINK_BOOK_2024-25R/<k>_<ZONE>.pdf      (29 files, ~118 MB)
2024-25 is the last edition with one row per work: from 2025-26 the book lists only umbrella works. Older editions
(2023-24 and before) are not read (their download would take the total past the 200 MB cap of the first run).

Access: robots.txt answers 404 (nothing disallowed). The server offers TLS 1.2 with RSA key exchange only, so the host
is listed in config/tls/hosts.toml with OpenSSL's DEFAULT cipher list; the certificate chain and host name are verified
as always. One identity (infra-tracker/0.1), >= 3 s between requests; a PDF is downloaded only when its URL is new or
the server's Last-Modified / size changed (`--force` re-reads). Reuse: the site says material "may be reproduced …
after taking proper permission by sending a mail"; permission was asked on 26-Nov-2026 (reminder 04-Dec-2026), and on
19-Dec-2026 the owner decided to go ahead without a reply. Every page that shows these figures credits the Ministry of
Railways (Railway Board) and links the zone's PDF. The PDFs carry no personal data (works, places, money).

Raw store: the PDFs as served (data/raw/rail_pinkbook/<day>/<sha256>.pdf), with their URL, sha256 and Last-Modified
in pinkbook_books.

Parsing (`parse_pdf`): the book prints each work as a block of lines:
    <item no> <year sanctioned> <title (may wrap over lines)>         [the "Particulars" column]
    <allocation>  <cost>  <spent to 31-03-2023>  <outlay 2023-24 (RE)>  <outlay 2024-25 (BE)> ...
one money line per funding source ("allocation": GBS, EBR-IF, DF, DRF, ... ) and, for a work funded from more than one
source, a total line. Amounts are in ₹ thousand. A work's figures are its total line when one is printed, else the sum
of its funding lines (`lines` keeps every printed line). Nothing is rounded in storage: the thousands are stored as
printed and crore = thousands / 10,000.

Linking (`link`): a work is linked to one of our rail projects (registry_projects, agency rail) only when exactly one
fits: every place of the project's name is in the work's title (spelling-tolerant, rail_common.place_tokens), at
least half of the work's places are in the project's name, the kind of work agrees (new line / doubling / 3rd line /
gauge conversion ...), the lengths agree when both are stated, and the zone agrees when the project names one. A work
that fits two projects, or a project that two works fit, is held with its reason. Unmatched works still appear in the
list. Nothing is written into the rail registry: the rail export reads the linked figures (card_block / card_costs).

Tables (prefix pinkbook_): pinkbook_books (one row per PDF: year, zone, URL, sha256, raw path, pages, works),
pinkbook_works (one row per work and book: plan head, item, title, length, cost, spent, outlays, funding lines, the
printed lines, the page, and the rail project it is linked to, with why).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import Counter, defaultdict
from html import unescape
from pathlib import Path
from urllib.parse import urljoin

from sqlalchemy import Boolean, Column, Float, Integer, MetaData, String, Table, Text, delete, inspect, select

from .. import config, db

SOURCE = "rail_pinkbook"
HOST = "ir.indianrailways.gov.in"
YEAR = "2024-25"
EDITION = "2024-25R"
INDEX_PAGES = {
    "2024-25R": "https://ir.indianrailways.gov.in/railwayboard/view_section.jsp?lang=0&id=0,1,304,366,539,3032",
}
MAX_TOTAL_BYTES = 200_000_000  # the whole edition; more than this and nothing is downloaded
PUBLISHER = "Ministry of Railways (Railway Board)"
BOOK_TITLE = "Works, Machinery & Rolling Stock Programme 2024-25 (Pink Book)"
CREDIT = f"{PUBLISHER}, {BOOK_TITLE}"
MIN_INTERVAL = 3.0

logging.getLogger("pdfminer").setLevel(logging.ERROR)

# the zonal railways and units, by the code in the file name (<k>_<CODE>.pdf); `zone` is the code our rail ids use
UNITS: dict[str, dict] = {
    "CR": {"name": "Central Railway", "zone": "cr"},
    "ER": {"name": "Eastern Railway", "zone": "er"},
    "NR": {"name": "Northern Railway", "zone": "nr"},
    "NER": {"name": "North Eastern Railway", "zone": "ner"},
    "NFR": {"name": "Northeast Frontier Railway", "zone": "nfr"},
    "SR": {"name": "Southern Railway", "zone": "sr"},
    "SCR": {"name": "South Central Railway", "zone": "scr"},
    "SER": {"name": "South Eastern Railway", "zone": "ser"},
    "WR": {"name": "Western Railway", "zone": "wr"},
    "ECR": {"name": "East Central Railway", "zone": "ecr"},
    "ECOR": {"name": "East Coast Railway", "zone": "ecor"},
    "NCR": {"name": "North Central Railway", "zone": "ncr"},
    "NWR": {"name": "North Western Railway", "zone": "nwr"},
    "SECR": {"name": "South East Central Railway", "zone": "secr"},
    "SWR": {"name": "South Western Railway", "zone": "swr"},
    "WCR": {"name": "West Central Railway", "zone": "wcr"},
    "METRO": {"name": "Metro Railway, Kolkata", "zone": "metro", "kind": "metro"},
    "CLW": {"name": "Chittaranjan Locomotive Works", "kind": "unit"},
    "BLW": {"name": "Banaras Locomotive Works", "kind": "unit"},
    "ICF": {"name": "Integral Coach Factory", "kind": "unit"},
    "RWF": {"name": "Rail Wheel Factory", "kind": "unit"},
    "PLW": {"name": "Patiala Locomotive Works", "kind": "unit"},
    "RCFK": {"name": "Rail Coach Factory, Kapurthala", "kind": "unit"},
    "MCF": {"name": "Modern Coach Factory, Raebareli", "kind": "unit"},
    "RWPB": {"name": "Rail Wheel Plant, Bela", "kind": "unit"},
    "CORE": {"name": "Central Organisation for Railway Electrification", "kind": "unit"},
    "RDSO": {"name": "Research Designs & Standards Organisation", "kind": "unit"},
    "MTPC": {"name": "Metropolitan Transport Project, Chennai", "kind": "unit"},
    "RB": {"name": "Railway Board", "kind": "unit"},
}

pb_metadata = MetaData()

pinkbook_books = Table(
    "pinkbook_books", pb_metadata,
    Column("id", String(80), primary_key=True),  # <edition>:<CODE>, e.g. 2024-25R:SER
    Column("edition", String(12), nullable=False),  # 2024-25R
    Column("year", String(8), nullable=False),  # 2024-25
    Column("code", String(8), nullable=False),  # SER
    Column("unit", Text),  # South Eastern Railway
    Column("file_no", Integer),  # the <k> of <k>_<CODE>.pdf (the book's own order)
    Column("url", Text, nullable=False),
    Column("pdf_sha256", String(64)),
    Column("pdf_bytes", Integer),
    Column("last_modified", String(40)),
    Column("raw_path", Text),  # raw store path of the PDF
    Column("fetch_id", String(40)),
    Column("pages", Integer),
    Column("works", Integer),
    Column("stats", Text),  # JSON: parse counts, totals
    Column("fetched_at", String(40)),
    Column("parsed_at", String(40)),
)

pinkbook_works = Table(
    "pinkbook_works", pb_metadata,
    Column("id", String(64), primary_key=True),  # sha256(book id | plan head | item | title)[:32]
    Column("book_id", String(80), nullable=False, index=True),
    Column("edition", String(12)),
    Column("year", String(8)),
    Column("code", String(8), index=True),  # zone / unit code (SER)
    Column("plan_head_no", String(8)),  # "14" (Doubling)
    Column("plan_head", Text),  # "Doubling" (the book's heading)
    Column("item_no", String(20)),  # the item number printed in the book ("30")
    Column("section", String(20)),  # works | machinery | rolling_stock (the book's three programmes)
    Column("stage", String(20)),  # in_progress | new (works); programmed | new_acquisition (machinery, rolling stock)
    Column("pending_approval", Boolean),  # "#": spent only after due processes / mandatory approvals and sanctions
    Column("pb_ref", String(60)),  # the umbrella / earlier Pink Book item it is sanctioned under ("PB#22/2019-20/NR")
    Column("title", Text, nullable=False),  # the work as printed (English), lines joined
    Column("length_km", Float),  # stated in the title ("(155 km)")
    Column("cost_k", Float),  # ₹ thousand, as printed (the total line, else the sum of the funding lines)
    Column("spent_k", Float),  # expenditure to 31-03 of the year before the previous, ₹ thousand
    Column("outlay_prev_k", Float),  # the previous year's outlay (revised estimate), ₹ thousand
    Column("outlay_k", Float),  # the year's outlay (budget estimate), ₹ thousand
    Column("spent_upto", String(10)),  # ISO date the expenditure is up to (2023-03-31)
    Column("lines", Text),  # JSON list: [{alloc, cost_k, spent_k, outlay_prev_k, outlay_k, total}] as printed
    Column("page", Integer),  # 1-based page of the PDF the work starts on
    Column("quote", Text),  # the work's printed lines, joined " | "
    Column("registry_id", String(160), index=True),
    Column("public_id", String(160)),
    Column("match", String(20)),  # linked | held | unlinked | not_a_line
    Column("score", Float),
    Column("reasons", Text),  # JSON list
    Column("unlinked_reason", Text),
    Column("updated_at", String(40)),
)


def ensure_tables(eng) -> None:
    """Create the pinkbook_ tables (new empty tables only) and add columns added since their first release."""
    from sqlalchemy import text

    have = set(inspect(eng).get_table_names())
    if any(t not in have for t in pb_metadata.tables):
        pb_metadata.create_all(eng)
    for t in pb_metadata.tables.values():
        cols = {c["name"] for c in inspect(eng).get_columns(t.name)}
        for c in t.columns:
            if c.name not in cols:
                with eng.begin() as conn:
                    conn.execute(text(f'ALTER TABLE {t.name} ADD COLUMN "{c.name}" {c.type.compile(eng.dialect)}'))


def cr(thousands: float | None) -> float | None:
    """₹ thousand -> ₹ crore (1 crore = 10,000 thousand), unrounded."""
    return None if thousands is None else thousands / 10_000


# ---------------------------------------------------------------------------
# fetching
# ---------------------------------------------------------------------------

_PDF_HREF = re.compile(r"href\s*=\s*\"([^\"]+?\.pdf)\"", re.I)


def book_links(html: str, edition: str = EDITION, base: str | None = None) -> list[dict]:
    """The edition's PDFs on its index page: [{url, file_no, code}] in the book's own order (<k>_<CODE>.pdf)."""
    base = base or INDEX_PAGES.get(edition) or f"https://{HOST}/"
    pat = re.compile(rf"/PINK_BOOK_{re.escape(edition)}/(\d+)_([A-Za-z]+)\.pdf$", re.I)
    out, seen = [], set()
    for m in _PDF_HREF.finditer(html or ""):
        url = urljoin(base, unescape(m.group(1)).strip())
        k = pat.search(url)
        if not k or url in seen:
            continue
        seen.add(url)
        code = k.group(2).upper()
        out.append({"url": url, "file_no": int(k.group(1)), "code": code})
    return sorted(out, key=lambda x: x["file_no"])


def client(eng, run_id: str | None = None):
    from . import rail_common as rc
    return rc.polite_client(SOURCE, run_id, eng, hosts=(HOST,), timeout=120)


def fetch(eng, *, edition: str = EDITION, force: bool = False, codes: list[str] | None = None,
          run_id: str | None = None, log=print, http=None) -> dict:
    """Read the edition's index page, check the total size of its PDFs (HEAD), then download the PDFs that are new or
    changed into the raw store. Returns counts; status `too_big` (nothing downloaded) past MAX_TOTAL_BYTES."""
    from ..http import Blocked, FetchError, RobotsDisallowed

    ensure_tables(eng)
    own = http is None
    http = http or client(eng, run_id)
    res: dict = {"status": "works", "edition": edition, "books": 0, "downloaded": 0, "unchanged": 0, "bytes": 0}
    try:
        try:
            page = http.get(INDEX_PAGES[edition])
        except (Blocked, RobotsDisallowed) as exc:
            return {**res, "status": "blocked", "error": str(exc)}
        except FetchError as exc:
            return {**res, "status": "unreachable", "error": str(exc)}
        links = book_links(page.text, edition)
        if codes:
            links = [x for x in links if x["code"] in {c.upper() for c in codes}]
        res["books"] = len(links)
        if not links:
            return {**res, "status": "partial", "error": "no PDF links on the index page"}
        with eng.connect() as conn:
            have = {r["url"]: dict(r) for r in conn.execute(select(pinkbook_books)).mappings()}
        heads, total = {}, 0
        store, http.store = http.store, False  # a HEAD answer has no body to keep
        try:
            for x in links:
                h = http.request("HEAD", x["url"])
                size = int((h.headers or {}).get("content-length") or 0)
                heads[x["url"]] = {"bytes": size, "last_modified": (h.headers or {}).get("last-modified")}
                total += size
        finally:
            http.store = store
        res["total_bytes"] = total
        if total > MAX_TOTAL_BYTES:
            log(f"pinkbook: {len(links)} PDFs, {total / 1e6:.1f} MB > {MAX_TOTAL_BYTES / 1e6:.0f} MB: nothing downloaded")
            return {**res, "status": "too_big"}
        for x in links:
            old, hd = have.get(x["url"]), heads[x["url"]]
            if (old and not force and old.get("raw_path") and (config.REPO_ROOT / old["raw_path"]).exists()
                    and old.get("last_modified") == hd["last_modified"] and old.get("pdf_bytes") == hd["bytes"]):
                res["unchanged"] += 1
                continue
            f = http.get(x["url"], ext="pdf")
            if not f.content.startswith(b"%PDF"):
                log(f"pinkbook: {x['url']} is not a PDF ({f.content_type})")
                res.setdefault("errors", []).append(x["url"])
                continue
            unit = UNITS.get(x["code"], {})
            row = {"id": f"{edition}:{x['code']}", "edition": edition, "year": edition[:7], "code": x["code"],
                   "unit": unit.get("name"), "file_no": x["file_no"], "url": x["url"], "pdf_sha256": f.sha256,
                   "pdf_bytes": len(f.content), "last_modified": (f.headers or {}).get("last-modified") or hd["last_modified"],
                   "raw_path": f.path, "fetch_id": f.id, "fetched_at": db.now_iso()}
            with eng.begin() as conn:
                db.upsert(conn, pinkbook_books, row, ["id"], [k for k in row if k != "id"])
            res["downloaded"] += 1
            res["bytes"] += len(f.content)
            log(f"pinkbook: {x['code']:6} {len(f.content) / 1e6:5.1f} MB  {x['url']}")
    finally:
        if own:
            http.close()
    return res


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------

# the plan heads (budget heads of the works programme) by the words of their heading in the book; numbers as on the
# book's summary page
PLAN_HEADS: list[tuple[str, str, str]] = [  # (number, label, normalised heading words)
    ("11", "New lines", "NEWLINES"),
    ("14", "Gauge conversion", "GAUGECONVERSION"),
    ("15", "Doubling", "DOUBLING"),
    ("16", "Traffic facilities, yard remodelling and others", "TRAFFICFACILITIES"),
    ("17", "Computerisation", "COMPUTERISATION"),
    ("18", "Railway research", "RAILWAYRESEARCH"),
    ("21", "Rolling stock", "ROLLINGSTOCK"),
    ("22", "Leased assets, payment of capital component", "LEASEDASSETS"),
    ("29", "Road safety works, level crossings", "ROADSAFETYWORKSLEVELCROSSINGS"),
    ("30", "Road safety works, road over / under bridges", "ROADSAFETYWORKSROADOVERUNDERBRIDGES"),
    ("31", "Track renewals", "TRACKRENEWALS"),
    ("32", "Bridge works, tunnels and approaches", "BRIDGEWORKS"),
    ("33", "Signalling and telecommunication", "SIGNALLINGANDTELECOMMUNICATION"),
    ("35", "Electrification projects", "ELECTRIFICATIONPROJECTS"),
    ("36", "Other electrical works, incl. traction distribution", "OTHERELECTRICALWORKS"),
    ("41", "Machinery and plant", "MACHINERYANDPLANT"),
    ("42", "Workshops, incl. production units", "WORKSHOPSINCLUDINGPRODUCTIONUNITS"),
    ("51", "Staff welfare", "STAFFWELFARE"),
    ("53", "Customer amenities", "CUSTOMERAMENITIES"),
    ("62", "Investment in PSUs, joint ventures and SPVs", "INVINPSU"),
    ("64", "Other specified works", "OTHERSPECIFIEDWORKS"),
    ("65", "Training / HRD", "TRAININGHRD"),
    ("81", "Metropolitan transport projects", "METROPOLITANTRANSPORTPROJECTS"),
]
PLAN_HEAD_LABEL = {n: label for n, label, _ in PLAN_HEADS}
# plan heads whose works are railway lines (the only ones linked to our rail projects)
LINE_HEADS = ("11", "14", "15", "81")
SECTION_HEAD = {"machinery": "41", "rolling_stock": "21"}
HEAD_KIND = {"11": "new line", "14": "gauge conversion", "15": "doubling"}  # a title that names no kind of work

_DEV = re.compile(r"[\u0900-\u097F]")
# fonts the book sets only its Hindi in (the Hindi title's numbers and references are in them too); the English title
# is in Arial
_HINDI_FONT = re.compile(r"kokila|surekh|mangal|nirmala|utsaah|aparajita|kruti", re.I)
_LATIN = re.compile(r"[A-Za-z]")
_MONEY = re.compile(r"^-?\d+(?:,\d\d)*$|^\.\.$")  # thousands, Indian grouping: 14064,02,88 | 4,86,00 | 1 | ..
_ITEM = re.compile(r"^(\d{1,4})(#?)$")
_STAGE = re.compile(r"^\s*[AB]\s*-\s*(works in progress|new works|programmed deliveries|new acquisition)\b", re.I)
_STAGE_ANY = re.compile(r"\b[AB]\s*-\s*(works in progress|new works|programmed deliveries|new acquisition)\b", re.I)
_STAGE_KEY = {"works in progress": "in_progress", "new works": "new", "programmed deliveries": "programmed",
              "new acquisition": "new_acquisition"}
_TOTAL = re.compile(r"^\W*total\b", re.I)
_GARBLED_TOTAL = re.compile(r"^\W*(?:•ÖÖ|जोड़\s*[-–])")  # "जोड़ - चालू कार्य" (a total), never "जोड़ों" (joints)
_FOOTNOTE = re.compile(r"^\W*Expenditure on this project will be made only after", re.I)
_LUMP = re.compile(r"works? costing (?:below|less than)|lump\s*-?\s*sum provision", re.I)
_LUMP_HI = re.compile(r"एकमुश्|से कम ल\s*ा?\s*गत")  # the same two lines printed in Hindi only
_PB_REF = re.compile(r"\(?\s*(?:umbrella\s*work\s*)?PB\s*#\s*([\w/ .-]+?)\s*\)", re.I)
_KM = re.compile(r"(\d+(?:\.\d+)?)\s*(?:r\.?\s*km|t\.?\s*km|kms?|rkm|tkm)\b", re.I)
_PAGE_ID = re.compile(r"^\d{1,2}\.(\d)\.\d{1,3}$")


def money_k(tok: str) -> int | None:
    """A printed amount (₹ thousand, Indian grouping "1751,77,54") as an integer number of thousands; ".." -> None."""
    t = (tok or "").strip()
    if not t or t == "..":
        return None
    return int(t.replace(",", ""))


def _merge_spaced(words: list[dict]) -> list[dict]:
    """Join the characters a few lines print one by one ("R R S K", "4 , 1 9 , 0 1"): touching words on one line."""
    out: list[dict] = []
    for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])):
        last = out[-1] if out else None
        if last and abs(last["top"] - w["top"]) < 0.8 and -0.3 <= w["x0"] - last["x1"] < 0.5:
            last.update(text=last["text"] + w["text"], x1=w["x1"])
            continue
        out.append(dict(w))
    return out


def page_tokens(page) -> list[dict]:
    """The words of a page as {text, x0, x1, top}: split at gaps over 1 pt (the book's English titles are set with
    narrow word gaps), then letter-spaced runs joined again."""
    ws = page.extract_words(x_tolerance=1, y_tolerance=1, keep_blank_chars=False, extra_attrs=["fontname"])
    return _merge_spaced([{"text": w["text"], "x0": w["x0"], "x1": w["x1"], "top": w["top"],
                           "font": re.sub(r"^[A-Z]{6}\+", "", w.get("fontname") or "")} for w in ws])


def layout(tokens: list[dict]) -> dict | None:
    """Where the columns are on a works page, from its own header; None for any other page (summary, accounts)."""
    head = [t for t in tokens if t["top"] < 200]
    def first(text, **kw):
        c = [t for t in head if t["text"] == text and all(f(t) for f in kw.values())]
        return min(c, key=lambda t: t["top"]) if c else None
    item, alloc, exp, rev = first("Item"), first("Allocation"), first("Exp."), first("Revised")
    if not (item and alloc and exp and rev and first("Sanctioned")):
        return None
    be = [t for t in head if t["text"] == "Outlay" and abs(t["top"] - rev["top"]) < 2 and t["x0"] > rev["x1"]]
    if not be:
        return None
    years = [t["top"] for t in head if t["text"] in ("2023-24", "2024-25") and t["x0"] > exp["x0"]]
    body_top = (max(years) if years else rev["top"] + 20) + 4
    pid = [t["text"] for t in tokens if t["top"] < 32 and _PAGE_ID.match(t["text"])]
    title = " ".join(t["text"] for t in head if _LATIN.search(t["text"]))
    section = ("rolling_stock" if re.search(r"Rolling Stock Programme", title, re.I)
               else "machinery" if re.search(r"Machinery and Plant", title, re.I)
               else "works")
    return {"item_left": item["x0"] + 15, "part_right": alloc["x0"] - 34, "alloc_left": alloc["x0"] + 12,
            "num_left": alloc["x1"] + 12, "b1": exp["x0"] + 4, "b2": rev["x0"] + 4, "b3": be[0]["x0"],
            "body_top": body_top, "section": section, "page_id": pid[0] if pid else None}


def _rows(tokens: list[dict], top: float) -> list[list[dict]]:
    """Body tokens grouped into printed rows (a Hindi title sits ~2 pt above the amounts of its row)."""
    rows: list[list[dict]] = []
    for t in sorted((t for t in tokens if t["top"] > top), key=lambda t: t["top"]):
        if rows and t["top"] - rows[-1][0]["top"] < 4.5:
            rows[-1].append(t)
        else:
            rows.append([t])
    return [sorted(r, key=lambda t: t["x0"]) for r in rows]


def _sublines(tokens: list[dict]) -> list[list[dict]]:
    out: list[list[dict]] = []
    for t in sorted(tokens, key=lambda t: (t["top"], t["x0"])):
        for s in out:
            if abs(s[0]["top"] - t["top"]) < 1.05:
                s.append(t)
                break
        else:
            out.append([t])
    return [sorted(s, key=lambda t: t["x0"]) for s in sorted(out, key=lambda s: s[0]["top"])]


def _heading(text: str) -> tuple[str, str] | None:
    """A plan head's heading: printed in capitals ("DOUBLING", "- / LEASED ASSETS - PAYMENT OF ..."), never a title's
    last line that happens to end in the same words ("Bahrahat (9.75 km) - new lines")."""
    t = re.sub(r"^[^A-Za-z]+", "", text or "")
    if not t or not t.isupper():
        return None
    key = re.sub(r"[^A-Z]", "", t)
    for no, label, words in PLAN_HEADS:
        if key.startswith(words):
            return no, label
    return None


def _clean_title(lines: list[str]) -> str:
    s = " ".join(x.strip() for x in lines if x.strip())
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\s+([,)])", r"\1", s)
    return re.sub(r"\(\s+", "(", s).strip()


def km_of(title: str) -> tuple[float | None, list[float]]:
    """(the length when the title states exactly one, every km figure it states)."""
    kms = [float(m.group(1)) for m in _KM.finditer(title or "")]
    uniq = sorted(set(kms))
    return (uniq[0] if len(uniq) == 1 else None), kms


class _Work:
    __slots__ = ("item", "pending", "page", "head", "section", "stage", "hindi", "eng", "lines", "quote")

    def __init__(self, item: str, pending: bool, page: int, head, section: str, stage: str | None):
        self.item, self.pending, self.page, self.head, self.section, self.stage = item, pending, page, head, section, stage
        self.hindi, self.eng, self.lines, self.quote = [], [], [], []


def parse_pages(pages: list[list[dict]], code: str = "") -> tuple[list[dict], dict]:
    """Works from the token lists of a book's pages (page_tokens). Returns (works, stats)."""
    works: list[dict] = []
    stats = Counter()
    head_outlay: Counter = Counter()  # the year's outlay by plan head, listed works + smaller works together
    summary: dict[str, int] = {}
    head: tuple[str, str] | None = None
    stage: str | None = None
    section_seen = None
    cur: _Work | None = None

    def close():
        nonlocal cur
        if cur is None:
            return
        w, cur = cur, None
        title = _clean_title(w.eng)
        sums = {}
        for k in ("cost_k", "spent_k", "outlay_prev_k", "outlay_k"):
            vals = [ln[k] for ln in w.lines if ln[k] is not None]
            sums[k] = sum(vals) if vals else None
        hk = w.head[0] if w.head else "?"
        # the summary page adds up the budget's own sources (capital, DRF, DF, SF, RRSK): no extra-budgetary money or deposits
        head_outlay[hk] += sum(ln["outlay_k"] or 0 for ln in w.lines
                               if not re.match(r"EBR|DEP", (ln["alloc"] or "").upper()))
        if _LUMP.search(title) or (not title and _LUMP_HI.search(" ".join(w.hindi))):
            stats["lumps"] += 1
            stats["lump_outlay_k"] += sums["outlay_k"] or 0
            return
        ref = _PB_REF.search(title)
        length, kms = km_of(title)
        if not title:
            stats["title_in_hindi_only"] += 1  # kept: the work is real; the list says its name is printed in Hindi
        works.append({"item_no": w.item, "pending_approval": w.pending, "page": w.page,
                      "plan_head_no": w.head[0] if w.head else None, "plan_head": w.head[1] if w.head else None,
                      "section": w.section, "stage": w.stage, "title": title,
                      "pb_ref": re.sub(r"\s+", "", ref.group(1)) if ref else None, "length_km": length, "kms": kms,
                      "lines": w.lines, "quote": " | ".join(w.quote), **sums})
        stats["works"] += 1

    for pno, tokens in enumerate(pages, start=1):
        L = layout(tokens)
        if not L:
            if not summary:
                summary = summary_totals(tokens)
            continue
        stats["pages"] += 1
        if L["section"] != section_seen:
            close()
            section_seen = L["section"]
            head = (SECTION_HEAD[L["section"]], PLAN_HEAD_LABEL[SECTION_HEAD[L["section"]]]) if L["section"] in SECTION_HEAD else None
            stage = None
        for row in _rows(tokens, L["body_top"]):
            item = [t for t in row if t["x0"] < L["item_left"] and _ITEM.match(t["text"])]
            part = [t for t in row if t["x1"] <= L["part_right"] and t not in item]
            alloc = [t for t in row if L["alloc_left"] <= t["x0"] and t["x1"] < L["num_left"] + 10
                     and not _DEV.search(t["text"]) and not _MONEY.match(t["text"])]
            nums = [t for t in row if t["x0"] >= L["num_left"] - 6 and _MONEY.match(t["text"])]
            eng_text = " ".join(t["text"] for t in part if not _DEV.search(t["text"]))
            all_text = " ".join(t["text"] for t in row)
            if _FOOTNOTE.search(eng_text) or (row and row[0]["text"].startswith("#") and row[0]["x0"] < L["item_left"]):
                continue
            if not nums and not item:
                # a heading, its English after its Hindi on the same line ("नई लाइनें / NEW LINES")
                h = _heading(" ".join(t["text"] for t in row if not _DEV.search(t["text"])))
                m = _STAGE.search(re.sub(r"^[\W]+", "", eng_text)) or _STAGE_ANY.search(all_text)
                if h and L["section"] == "works":
                    close()
                    if h != head:  # a heading repeated at the top of the next page keeps the stage
                        head, stage = h, None
                    continue
                if m:
                    close()
                    stage = _STAGE_KEY[m.group(1).lower()]
                    continue
            if not item and (_TOTAL.search(eng_text) or _GARBLED_TOTAL.search(all_text)):
                close()
                stats["total_rows"] += 1
                continue
            if item:
                close()
                m = _ITEM.match(item[0]["text"])
                cur = _Work(m.group(1), bool(m.group(2)) or any(t["text"] == "#" for t in row[:3]), pno, head,
                            L["section"], stage)
            if cur is None:
                if nums:
                    stats["orphan_money_rows"] += 1
                continue
            # the particulars: Hindi lines first, then the English title (the first line with a Latin letter on)
            for sl in _sublines(part):
                text = " ".join(t["text"] for t in sl)
                if (any(_DEV.search(t["text"]) for t in sl) or "(cid:" in text
                        or all(_HINDI_FONT.search(t.get("font") or "") for t in sl)):
                    cur.hindi.append(text)
                    continue
                if not cur.eng and not re.search(r"[A-Za-z]{3,}", _PB_REF.sub("", text)):
                    continue  # the Hindi title's own number / reference lines ("(PB#129/NR/2022-23)")
                cur.eng.append(text)
            if nums:
                cols = {"cost_k": None, "spent_k": None, "outlay_prev_k": None, "outlay_k": None}
                for t in nums:
                    k = ("cost_k" if t["x1"] < L["b1"] else "spent_k" if t["x1"] < L["b2"]
                         else "outlay_prev_k" if t["x1"] < L["b3"] else "outlay_k")
                    v = money_k(t["text"])
                    if cols[k] is not None and v is not None:
                        stats["two_amounts_in_a_cell"] += 1
                    cols[k] = v if cols[k] is None else cols[k] + (v or 0)
                cur.lines.append({"alloc": " ".join(t["text"] for t in alloc) or None, **cols})
                cur.quote.append(" ".join(x for x in [" ".join(t["text"] for t in alloc)] +
                                          [t["text"] for t in nums] if x))
        if cur is not None and cur.eng:
            pass  # a work may run on to the next page
    close()
    # check: the year's outlay of every plan head, added up from its items, against the book's own summary page
    checked = {h: (head_outlay.get(h, 0), summary[h]) for h in summary if h in head_outlay}
    stats["heads_checked"] = len(checked)
    stats["heads_matching"] = sum(1 for a, b in checked.values() if a == b)
    out = dict(stats)
    out["head_mismatch"] = {h: {"items_k": a, "summary_k": b} for h, (a, b) in checked.items() if a != b}
    return works, out


def summary_totals(tokens: list[dict]) -> dict[str, int]:
    """The summary page (x.1.1): {plan head number: TOTAL outlay of the year, ₹ thousand}; {} for any other page."""
    if not any(t["text"] == "TOTAL" for t in tokens if t["top"] < 200):
        return {}
    out = {}
    for row in _rows(tokens, 0):
        m = re.match(r"^(\d{2})(?!\d)", row[0]["text"]) if row else None
        nums = [t for t in row if _MONEY.match(t["text"]) and t["x0"] > 250]
        if m and nums and row[0]["x0"] < 80:
            v = money_k(nums[-1]["text"])
            if v is not None:
                out[m.group(1)] = v
    return out


def parse_pdf(path: str | Path, code: str = "") -> tuple[list[dict], dict]:
    """Works of one stored PDF (pdfplumber)."""
    import pdfplumber

    with pdfplumber.open(str(path)) as pdf:
        pages = [page_tokens(pg) for pg in pdf.pages]
        n = len(pdf.pages)
    works, stats = parse_pages(pages, code)
    stats["pdf_pages"] = n
    return works, stats


# ---------------------------------------------------------------------------
# storing the parsed works
# ---------------------------------------------------------------------------

def work_id(book_id: str, item_no: str) -> str:
    """Stable across re-parses: a book's item numbers are unique and printed."""
    return hashlib.sha256(f"{book_id}|{item_no}".encode()).hexdigest()[:32]


def spent_upto(edition: str = EDITION) -> str:
    """'2024-25R' -> '2023-03-31': the book gives the expenditure to the end of March two years before its year ends."""
    y = int(edition[:4])
    return f"{y - 1}-03-31"


def parse_all(eng, *, codes: list[str] | None = None, log=print) -> dict:
    """Read every stored PDF of the edition into pinkbook_works (the book's rows replaced; links kept by work id)."""
    ensure_tables(eng)
    with eng.connect() as conn:
        books = [dict(r) for r in conn.execute(select(pinkbook_books).order_by(pinkbook_books.c.file_no)).mappings()]
        old = {r["id"]: dict(r) for r in conn.execute(select(
            pinkbook_works.c.id, pinkbook_works.c.registry_id, pinkbook_works.c.public_id, pinkbook_works.c.match,
            pinkbook_works.c.score, pinkbook_works.c.reasons, pinkbook_works.c.unlinked_reason)).mappings()}
    if codes:
        books = [b for b in books if b["code"] in {c.upper() for c in codes}]
    res: dict = {"books": 0, "works": 0, "pages": 0, "heads_checked": 0, "heads_matching": 0, "mismatch": {}}
    for b in books:
        path = config.REPO_ROOT / (b["raw_path"] or "")
        if not b.get("raw_path") or not path.exists():
            log(f"pinkbook: {b['code']}: no stored PDF (run `tracker pinkbook fetch`)")
            continue
        works, stats = parse_pdf(path, b["code"])
        now = db.now_iso()
        rows = []
        for w in works:
            wid = work_id(b["id"], w["item_no"])
            keep = old.get(wid) or {}
            rows.append({"id": wid, "book_id": b["id"], "edition": b["edition"], "year": b["year"], "code": b["code"],
                         "plan_head_no": w["plan_head_no"], "plan_head": w["plan_head"], "item_no": w["item_no"],
                         "section": w["section"], "stage": w["stage"], "pending_approval": w["pending_approval"],
                         "pb_ref": w["pb_ref"], "title": w["title"], "length_km": w["length_km"],
                         "cost_k": w["cost_k"], "spent_k": w["spent_k"], "outlay_prev_k": w["outlay_prev_k"],
                         "outlay_k": w["outlay_k"], "spent_upto": spent_upto(b["edition"]),
                         "lines": db.dumps(w["lines"]), "page": w["page"], "quote": w["quote"],
                         "registry_id": keep.get("registry_id"), "public_id": keep.get("public_id"),
                         "match": keep.get("match"), "score": keep.get("score"), "reasons": keep.get("reasons"),
                         "unlinked_reason": keep.get("unlinked_reason"), "updated_at": now})
        with eng.begin() as conn:
            conn.execute(delete(pinkbook_works).where(pinkbook_works.c.book_id == b["id"]))
            if rows:
                conn.execute(pinkbook_works.insert(), rows)
            conn.execute(pinkbook_books.update().where(pinkbook_books.c.id == b["id"]).values(
                pages=stats.get("pdf_pages"), works=len(rows), stats=db.dumps(stats), parsed_at=now))
        res["books"] += 1
        res["works"] += len(rows)
        res["pages"] += stats.get("pdf_pages") or 0
        res["heads_checked"] += stats.get("heads_checked") or 0
        res["heads_matching"] += stats.get("heads_matching") or 0
        if stats.get("head_mismatch"):
            res["mismatch"][b["code"]] = stats["head_mismatch"]
        log(f"pinkbook: {b['code']:6} {len(rows):4} works, {stats.get('lumps', 0)} lump lines, heads "
            f"{stats.get('heads_matching', 0)}/{stats.get('heads_checked', 0)} agree with the summary page")
    return res


# ---------------------------------------------------------------------------
# linking to our rail projects
# ---------------------------------------------------------------------------

def linkable(w: dict) -> str | None:
    """Why a work is not a line we could hold as a rail project; None when it may be one."""
    if w.get("plan_head_no") not in LINE_HEADS and w.get("plan_head_no") != "16":
        return "not_a_line"
    if UNITS.get(w.get("code") or "", {}).get("kind") in ("unit", "metro"):
        return "not_a_line"
    return None


def match_work(w: dict, recs: list[dict]) -> dict:
    """{status: linked | held | not_a_line, registry_id, public_id, score, reasons, why} for one work: the MoSPI
    report's rules (sources/mospi_transit.match_rail: all the project's places in the title, half the title's places
    in the project's name, kind, length, the zone when the project names one, cost within 25 % when both have one)."""
    from . import mospi_transit as mt

    if linkable(w):
        return {"status": "not_a_line", "why": "not a railway line (plan head " + (w.get("plan_head") or "?") + ")"}
    title = w.get("title") or ""
    if not title:
        return {"status": "held", "why": "the work's name is printed in Hindi only"}
    title = re.sub(r"^(?:[A-Z][a-z]+\s+){1,3}Railways?\s*[-–]\s*", "", title)  # "South Eastern Railway - ..."
    from .rail_registry import fine_kind
    if fine_kind(title) in ("unknown", None) and w.get("plan_head_no") in HEAD_KIND:
        # the plan head says what kind of work a bare "Katni-Singrauli (261 km)" is: under Doubling it is the doubling,
        # never the 3rd and 4th line of the same places
        title = f"{title} {HEAD_KIND[w['plan_head_no']]}"
    zone = (w.get("code") or "").upper()
    row = {"name": title, "agency": f"{zone} mor" if zone in mt._ZONES else "",
           "cost_original_cr": cr(w.get("cost_k")) if (w.get("cost_k") or 0) > 0 else None, "cost_revised_cr": None,
           "states": None, "state": None}
    m = mt.match_rail(row, recs)
    st = {"accepted": "linked", "held": "held", "skipped": "not_a_line"}[m["status"]]
    return {"status": st, "registry_id": m.get("registry_id"), "public_id": m.get("entity_id"), "score": m.get("score"),
            "reasons": m.get("reasons"), "why": m.get("why")}


def link(eng, log=print) -> dict:
    """Link every stored work to at most one rail project, and a rail project to at most one work of an edition."""
    from . import mospi_transit as mt

    ensure_tables(eng)
    with eng.connect() as conn:
        works = [dict(r) for r in conn.execute(select(pinkbook_works)).mappings()]
        recs = mt.rail_records(conn)
    decided = [(w, match_work(w, recs)) for w in works]
    taken = Counter((w["edition"], m["public_id"]) for w, m in decided if m["status"] == "linked")
    st: Counter = Counter()
    with eng.begin() as conn:
        for w, m in decided:
            if m["status"] == "linked" and taken[(w["edition"], m["public_id"])] > 1:
                m = {"status": "held", "why": f"two works of the book fit {m['public_id']}"}
            st[m["status"]] += 1
            conn.execute(pinkbook_works.update().where(pinkbook_works.c.id == w["id"]).values(
                registry_id=m.get("registry_id"), public_id=m.get("public_id"), match=m["status"],
                score=m.get("score"), reasons=db.dumps(m.get("reasons") or []), unlinked_reason=m.get("why"),
                updated_at=db.now_iso()))
    lines = st["linked"] + st["held"]
    res = {"works": len(works), "linked": st["linked"], "held": st["held"], "not_a_line": st["not_a_line"],
           "line_works": lines,
           "match_rate_of_line_works": round(st["linked"] / lines, 3) if lines else None}
    log(f"pinkbook: linked {st['linked']} of {lines} line works ({res['match_rate_of_line_works']:.0%}); "
        f"{st['held']} held, {st['not_a_line']} not lines" if lines else "pinkbook: no works to link")
    return res


def summary(eng) -> dict:
    """Counts and totals of the stored edition (₹ crore, unrounded sums of the printed thousands)."""
    ensure_tables(eng)
    with eng.connect() as conn:
        books = [dict(r) for r in conn.execute(select(pinkbook_books)).mappings()]
        works = [dict(r) for r in conn.execute(select(pinkbook_works)).mappings()]
    by = Counter(w["match"] or "not_linked_yet" for w in works)
    tot = lambda k, ws=works: sum(w[k] or 0 for w in ws)  # noqa: E731
    lines = [w for w in works if not linkable(w)]
    return {"edition": EDITION, "books": len(books), "books_parsed": sum(1 for b in books if b.get("parsed_at")),
            "bytes": sum(b.get("pdf_bytes") or 0 for b in books), "works": len(works),
            "sanctioned_cr": round(cr(tot("cost_k")), 2), "spent_cr": round(cr(tot("spent_k")), 2),
            "outlay_cr": round(cr(tot("outlay_k")), 2), "by_match": dict(by),
            "line_works": len(lines), "line_works_linked": sum(1 for w in lines if w["match"] == "linked"),
            "rail_projects_linked": len({w["public_id"] for w in works if w["match"] == "linked"})}


# ---------------------------------------------------------------------------
# citizen export (contract 2.46): pinkbook/ + the figures on linked rail cards
# ---------------------------------------------------------------------------

EXPORT_DIR = "pinkbook"  # its own folder: tender_export prunes every file under tenders/ it did not write
INDEX_FILE = f"{EXPORT_DIR}/index.json"
WORKS_FILE = f"{EXPORT_DIR}/works.json"
WORK_COLS = ["id", "zone", "item", "head", "stage", "pending", "title", "km", "cost_cr", "spent_cr", "outlay_prev_cr",
             "outlay_cr", "page", "project", "ref"]
STAGES = ("in_progress", "new", "programmed", "new_acquisition")


def _crx(k) -> float | None:
    """₹ thousand -> ₹ crore, exact to the thousand (4 decimals; nothing else rounded)."""
    return None if k is None else round(k / 10_000, 4)


def _http_date(s: str | None) -> str | None:
    from email.utils import parsedate_to_datetime
    try:
        return parsedate_to_datetime(s).date().isoformat() if s else None
    except (TypeError, ValueError):
        return None


def _years(edition: str) -> tuple[str, str]:
    """'2024-25R' -> ('2024-25', '2023-24'): the year of the outlay and the year before (revised outlay)."""
    y = int(edition[:4])
    return f"{y}-{(y + 1) % 100:02d}", f"{y - 1}-{y % 100:02d}"


def load_export(conn, edition: str = EDITION) -> tuple[list[dict], list[dict]]:
    if not inspect(conn).has_table(pinkbook_works.name):
        return [], []
    books = [dict(r) for r in conn.execute(select(pinkbook_books).where(pinkbook_books.c.edition == edition)
                                           .order_by(pinkbook_books.c.file_no)).mappings()]
    works = [dict(r) for r in conn.execute(select(pinkbook_works).where(pinkbook_works.c.edition == edition))
             .mappings()]
    order = {b["id"]: b.get("file_no") or 99 for b in books}
    # the book's own order: zone by zone (its file numbers), item by item
    works.sort(key=lambda w: (order.get(w["book_id"], 99), int(w["item_no"]) if str(w["item_no"]).isdigit() else 0,
                              w["item_no"]))
    return books, works


# plan heads whose "sanctioned cost" is not the cost of a work (lease payments to IRFC, investments in companies): never
# "spent more than sanctioned"
NOT_A_COST = ("22", "62")


def _flags(w: dict) -> dict:
    """over: spent to 31-Mar of the year before more than the sanctioned cost (all funding lines); pending: "#", money
    only after approvals; new: a new work of the year; unspent: nothing spent by then."""
    cost, spent = w.get("cost_k") or 0, w.get("spent_k") or 0
    return {"over": bool(cost > 0 and spent > cost and w.get("plan_head_no") not in NOT_A_COST),
            "pending": bool(w.get("pending_approval")),
            "new": w.get("stage") in ("new", "new_acquisition"), "unspent": bool(cost > 0 and not spent)}


def build_files(eng, today, contract_version: str, rail_pages: set[str] | None = None,
                edition: str = EDITION) -> dict:
    """{path: obj} of pinkbook/ (index + works); {} when the book was never fetched. A work links to a rail
    page only when the export has that page (`rail_pages`)."""
    from datetime import datetime, timezone

    with eng.connect() as conn:
        books, works = load_export(conn, edition)
    if not books or not works:
        return {}
    year, prev = _years(edition)
    by_book = {b["id"]: b for b in books}
    published = max((_http_date(b.get("last_modified")) for b in books if b.get("last_modified")), default=None)
    rows, zones, heads = [], {}, {}
    totals = Counter()
    for w in works:
        b = by_book.get(w["book_id"]) or {}
        page = w["public_id"] if w.get("match") == "linked" and (rail_pages is None or w["public_id"] in rail_pages) else None
        f = _flags(w)
        rows.append([w["id"], w["code"], w["item_no"], w["plan_head_no"], w["stage"],
                     1 if w["pending_approval"] else 0, w["title"] or None, w["length_km"], _crx(w["cost_k"]),
                     _crx(w["spent_k"]), _crx(w["outlay_prev_k"]), _crx(w["outlay_k"]), w["page"], page, w["pb_ref"]])
        for acc, key, base in ((zones, w["code"], {"code": w["code"], "name": b.get("unit") or w["code"],
                                                     "kind": UNITS.get(w["code"], {}).get("kind", "zone"),
                                                     "url": b.get("url"), "file_no": b.get("file_no")}),
                               (heads, w["plan_head_no"] or "?", {"no": w["plan_head_no"],
                                                                  "label": w["plan_head"] or None})):
            a = acc.setdefault(key, {**base, "works": 0, "cost_k": 0, "spent_k": 0, "outlay_k": 0, "linked": 0,
                                     "over": 0, "pending": 0, "new": 0})
            a["works"] += 1
            a["cost_k"] += w["cost_k"] or 0
            a["spent_k"] += w["spent_k"] or 0
            a["outlay_k"] += w["outlay_k"] or 0
            a["linked"] += bool(page)
            for k in ("over", "pending", "new"):
                a[k] += f[k]
        totals["works"] += 1
        totals["cost_k"] += w["cost_k"] or 0
        totals["spent_k"] += w["spent_k"] or 0
        totals["outlay_k"] += w["outlay_k"] or 0
        totals["outlay_prev_k"] += w["outlay_prev_k"] or 0
        totals["linked"] += bool(page)
        totals["line_works"] += linkable(w) is None
        for k, v in f.items():
            totals[k] += v

    def money(a: dict) -> dict:
        out = {k: v for k, v in a.items() if not k.endswith("_k")}
        for k in ("cost", "spent", "outlay", "outlay_prev"):
            if f"{k}_k" in a:
                out[{"cost": "sanctioned"}.get(k, k) + "_cr"] = _crx(a[f"{k}_k"])
        return out

    head_order = {no: i for i, (no, _, _) in enumerate(PLAN_HEADS)}
    checks = Counter()
    for b in books:
        st = db.loads(b.get("stats"), {}) or {}
        checks["heads_checked"] += st.get("heads_checked") or 0
        checks["heads_matching"] += st.get("heads_matching") or 0
    index = {
        "contract_version": contract_version,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "today": today.isoformat(),
        "edition": edition, "year": year, "outlay_year": year, "outlay_prev_year": prev,
        "spent_upto": spent_upto(edition), "published": published,
        "publisher": PUBLISHER, "title": BOOK_TITLE, "credit": CREDIT, "source_page": INDEX_PAGES.get(edition),
        "amounts": "crore = the book's thousands / 10,000; sums of the printed figures, nothing rounded",
        "totals": money(dict(totals)),
        "zones": [money(z) for z in sorted(zones.values(), key=lambda z: z.get("file_no") or 99)],
        "heads": [money(h) for h in sorted(heads.values(), key=lambda h: head_order.get(h["no"], 99))],
        "checks": dict(checks),
        "files": {"works": WORKS_FILE},
    }
    return {INDEX_FILE: index,
            WORKS_FILE: {"contract_version": contract_version, "edition": edition, "count": len(rows),
                         "cols": WORK_COLS, "rows": rows}}


def card_blocks(conn, edition: str = EDITION) -> dict[str, dict]:
    """public id -> the `pink_book` block of a linked rail card (contract 2.46)."""
    books, works = load_export(conn, edition)
    if not works:
        return {}
    year, prev = _years(edition)
    by_book = {b["id"]: b for b in books}
    out = {}
    for w in works:
        if w.get("match") != "linked" or not w.get("public_id"):
            continue
        b = by_book.get(w["book_id"]) or {}
        lines = db.loads(w.get("lines"), []) or []
        out[w["public_id"]] = {
            "edition": edition, "year": year, "zone": w["code"], "zone_name": b.get("unit"), "item": w["item_no"],
            "title": w["title"] or None, "plan_head": w["plan_head"], "plan_head_no": w["plan_head_no"],
            "stage": w["stage"], "pending_approval": bool(w["pending_approval"]), "km": w["length_km"],
            "sanctioned_cr": _crx(w["cost_k"]), "spent_cr": _crx(w["spent_k"]), "spent_upto": w["spent_upto"],
            "outlay_prev_cr": _crx(w["outlay_prev_k"]), "outlay_prev_year": prev,
            "outlay_cr": _crx(w["outlay_k"]), "outlay_year": year,
            "lines": [{"alloc": ln.get("alloc"), "sanctioned_cr": _crx(ln.get("cost_k")), "spent_cr": _crx(ln.get("spent_k")),
                       "outlay_prev_cr": _crx(ln.get("outlay_prev_k")), "outlay_cr": _crx(ln.get("outlay_k"))}
                      for ln in lines],
            "url": b.get("url"), "page": w["page"], "published": _http_date(b.get("last_modified")),
            "credit": CREDIT, "source_page": INDEX_PAGES.get(edition), "quote": w["quote"],
        }
    return out


def attach_rail(files: dict, eng, edition: str = EDITION) -> dict:
    """Give every linked rail card its `pink_book` block, the sanctioned cost as a cost-lineage row (source
    rail_pinkbook) and the zone's book in `sources`. Cards without a link get `pink_book: null`."""
    from . import rail_plain as rp

    with eng.connect() as conn:
        blocks = card_blocks(conn, edition)
    n = 0
    for rel, card in files.items():
        if not (rel.startswith("rail/projects/") and rel.endswith(".json") and isinstance(card, dict)):
            continue
        pb = blocks.get(card.get("id"))
        card["pink_book"] = pb
        if not pb:
            continue
        n += 1
        label = rp.source_label(SOURCE)
        if pb["sanctioned_cr"]:
            row = {"kind": "sanctioned", "amount_inr": round(pb["sanctioned_cr"] * 1e7), "cost_cr": round(pb["sanctioned_cr"], 2),
                   "basis": "total_project_cost", "as_of": pb["published"], "source": SOURCE, "source_label": label,
                   "source_url": pb["url"], "evidence": pb["quote"], "scope_note": None, "combined": False,
                   "header": None, "list": None, "quote_verified": True}
            card["cost_lineage"] = sorted([*(card.get("cost_lineage") or []), row], key=lambda c: c.get("as_of") or "")
        card.setdefault("sources", []).insert(0, {
            "source": SOURCE, "label": label, "kind": "official", "url": pb["url"],
            "title": f"{BOOK_TITLE}: {pb['zone_name'] or pb['zone']}, item {pb['item']} (page {pb['page']})",
            "date": pb["published"],
            "facts": [{"field": k, "value": pb[v], "quote": pb["quote"], "quote_verified": True, "scope": "project",
                       "unverified": False}
                      for k, v in (("sanctioned_cost_cr", "sanctioned_cr"), ("expenditure_cr", "spent_cr"),
                                   ("outlay_cr", "outlay_cr")) if pb[v] is not None]})
    return {"rail_cards": n}


def check(out_dir) -> list[str]:
    """The exported files agree with themselves: counts, totals, every linked work's rail card carries its block."""
    import json as _json

    out_dir = Path(out_dir)
    ip = out_dir / INDEX_FILE
    if not ip.exists():
        return []
    errs = []
    try:
        ix = _json.loads(ip.read_text(encoding="utf-8"))
        wk = _json.loads((out_dir / WORKS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"pinkbook: cannot read {exc}"]
    if wk.get("cols") != WORK_COLS:
        errs.append("pinkbook/works.json: cols differ from the contract")
    rows = wk.get("rows") or []
    if wk.get("count") != len(rows) or ix["totals"]["works"] != len(rows):
        errs.append("pinkbook: works count does not match")
    if sum(z["works"] for z in ix.get("zones", [])) != len(rows) or sum(h["works"] for h in ix.get("heads", [])) != len(rows):
        errs.append("pinkbook: zone / plan head counts do not add up")
    if not ix.get("credit") or not all(z.get("url") for z in ix.get("zones", [])):
        errs.append("pinkbook: the credit or a zone's PDF link is missing")
    c = WORK_COLS.index("project")
    for pid in {r[c] for r in rows if r[c]}:
        p = out_dir / "rail" / "projects" / f"{pid}.json"
        if not p.exists():
            errs.append(f"pinkbook: work links {pid}, which has no rail card")
            break
        if not (_json.loads(p.read_text(encoding="utf-8")).get("pink_book") or {}).get("url"):
            errs.append(f"rail/projects/{pid}.json: linked from the Pink Book but no pink_book block")
            break
    return errs
