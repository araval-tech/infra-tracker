"""Metro corporations' own tender pages: live tenders -> `tenders`, awarded tenders -> award facts.

Driven by config/metro_tender_pages.toml ([[corp_tender_page]], one per corporation; survey verdicts of the pages
not crawled are kept there too). `tracker metro tenders-crawl` runs every enabled corporation (daily, after the metro
step; `tracker tenders link` later links the new tenders to metro lines).

Per corporation, one polite session (the shared client: UA infra-tracker/0.1, robots.txt, >= 2 s per host):

  1. each configured page is fetched (not stored as served); every <table> whose header names a tender number and
     a work column is read. Columns are recognised by their header text (HEADER_FIELDS; a page can override one
     field's pattern). A table with a contractor column is an awards table, any other a live-tenders table. A list
     of posts without a table (NCRTC's awards: `posts` = css class -> column header, its further pages `next_url`)
     is first turned into one table of its posts.
  2. only the tables, with phone numbers / e-mail addresses (and a personal name next to them) cut out, are written
     to the raw store (data/raw/<key>/<date>/<sha>.html.gz); the full page never touches disk.
  3. live rows -> `tenders` (source = key, id "<key>:<reference-number slug>", status live), `tender_versions`
     (snapshot diff, as the GePNIC crawl), `tender_meta` (sector / kind / mode / state / district through the same
     classifier, so `tracker tenders link` and the citizen tender files treat them like GePNIC tenders), events
     (published, bid due, opening, period of work, date moves, new addenda, delisting) and, from the NIT PDF, a
     `costs` row (tender_estimate). A row whose reference number another source already holds for the same
     corporation (CPPP / GePNIC, `org_match`) is not stored again; rows listed twice on a page are merged.
  4. NIT PDFs (pages with nit_pdf = true): the first `pdf_pages` pages of each new live tender's NIT are read once
     for the approximate cost of work (with GST basis) and the completion period; only the cleaned text is stored.
  5. award rows -> one `metro_documents` row per page (source metro_corp_tenders, kind corp_awards; tier
     official) and `metro_facts` (field "award": contractor, value + basis when published, award / work-order date)
     on the line, project or system the row names (lines through config/metro.toml [[tender_hint]] patterns and line
     aliases, projects through the project column); an award whose reference number matches a held tender also
     becomes a `contract_awarded` event (and an `awarded_bid` cost when the value is published) on that tender.

No login, captcha or JavaScript page is ever fetched; a refusal (401/403/451) or robots.txt stops that corporation
for the run. Individuals named as contractors (an honorific and no firm word) are stored as "individual (name not
stored)". Rules only, no LLM.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import time
import tomllib
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser
from sqlalchemy import select

from .. import config, db
from ..dates import day, fmt
from ..http import Blocked, FetchError, RobotsDisallowed
from ..money import parse_amounts
from .base import BLOCKED, ROBOTS, UNREACHABLE, CrawlContext, SourceResult, emit_event
from .gepnic import Portal, PortalCrawler, PortalsConfig, load_portals, scrub

PAGES_FILE = Path(os.environ.get("TRACKER_METRO_TENDER_PAGES_FILE",
                                 config.REPO_ROOT / "config" / "metro_tender_pages.toml"))
DOC_SOURCE = "metro_corp_tenders"  # metro_documents.source of the awards pages; source_status key of the run
KINDS = ("live", "awarded")

# ---------------------------------------------------------------------------
# configuration
# ---------------------------------------------------------------------------


@dataclass
class Page:
    kind: str
    url: str
    nit_pdf: bool = False
    columns: dict[str, str] = field(default_factory=dict)
    posts: dict[str, str] = field(default_factory=dict)  # {css class: column header}: a list of posts, no <table>
    next_url: str = ""  # "{n}" = the list's next pages (2, 3 ...), read while the page before links to them
    max_pages: int = 1


@dataclass
class Corp:
    key: str
    name: str
    site: str
    system: str
    org: str = ""
    short: str = ""
    org_match: str = ""
    state: str | None = None
    project: str = ""  # default project name for pages without a project column (Pune)
    ref_phase: dict[str, str] = field(default_factory=dict)  # {reference regex: phase text}, e.g. {'^P2' = "Phase 2"}
    title_systems: dict[str, str] = field(default_factory=dict)
    enabled: bool = True
    status: str = "usable"
    note: str = ""
    pages: list[Page] = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.short or self.name

    @property
    def live_url(self) -> str | None:
        return next((p.url for p in self.pages if p.kind == "live"), None)


@dataclass
class PagesConfig:
    corps: dict[str, Corp]
    defaults: dict


def parse_config(raw: dict) -> PagesConfig:
    defaults = {"min_interval": 2.0, "max_pdfs": 100, "pdf_max_bytes": 8_000_000, "pdf_pages": 3,
                **(raw.get("defaults") or {})}
    corps: dict[str, Corp] = {}
    for c in raw.get("corp_tender_page", []):
        key = c["key"]
        if key in corps:
            raise ValueError(f"metro_tender_pages.toml: duplicate key {key!r}")
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,29}", key):
            raise ValueError(f"metro_tender_pages.toml: key {key!r} must be short lower-case")
        pages = []
        for p in c.get("pages", []):
            if p.get("kind") not in KINDS:
                raise ValueError(f"{key}: page kind must be one of {KINDS}")
            pages.append(Page(kind=p["kind"], url=p["url"], nit_pdf=bool(p.get("nit_pdf")),
                              columns=dict(p.get("columns") or {}), posts=dict(p.get("posts") or {}),
                              next_url=p.get("next_url", ""), max_pages=int(p.get("max_pages", 1))))
        enabled = c.get("enabled", True)
        if enabled and not c.get("org"):
            raise ValueError(f"{key}: an enabled corporation needs `org`")
        corps[key] = Corp(key=key, name=c["name"], site=c["site"], system=c["system"], org=c.get("org", ""),
                          short=c.get("short", ""), org_match=c.get("org_match", ""), state=c.get("state") or None,
                          project=c.get("project", ""), title_systems=dict(c.get("title_systems") or {}),
                          ref_phase=dict(c.get("ref_phase") or {}),
                          enabled=enabled, status=c.get("status", "usable"), note=c.get("note", ""), pages=pages)
    return PagesConfig(corps, defaults)


def load_config(path: Path | None = None) -> PagesConfig:
    with open(path or PAGES_FILE, "rb") as fh:
        return parse_config(tomllib.load(fh))


# ---------------------------------------------------------------------------
# the citizen tender export treats each corporation with a live page as one more "portal"
# ---------------------------------------------------------------------------

def expired(closing_at: str | None, observed: str) -> bool:
    """The closing day ("2024-03-21T18:00", the page's own local time) is before the day the page was read (IST)."""
    if not closing_at or not observed:
        return False
    from datetime import datetime
    from zoneinfo import ZoneInfo
    seen = datetime.fromisoformat(observed)
    return closing_at[:10] < seen.astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat()


@dataclass
class CorpPortal(Portal):
    """A corporation website in the shape of a GePNIC portal (key = tender source = id prefix)."""
    page_url: str = ""

    @property
    def source(self) -> str:
        return self.key

    @property
    def org_page(self) -> str:
        return self.page_url or self.app


def corp_portals(path: Path | None = None) -> dict[str, CorpPortal]:
    out = {}
    for c in load_config(path).corps.values():
        if c.enabled and c.live_url:
            out[c.key] = CorpPortal(key=c.key, name=f"{c.name} (own website)", app=c.site, state=c.state,
                                    short=c.label, status="open", note=c.note, page_url=c.live_url)
    return out


def with_corp_pages(cfg: PortalsConfig, path: Path | None = None) -> PortalsConfig:
    """The portals config plus the corporation websites (for tender_export / reclassify); unchanged when the pages
    file is missing."""
    try:
        extra = {k: v for k, v in corp_portals(path).items() if k not in cfg.portals}
    except OSError:
        return cfg
    return PortalsConfig({**cfg.portals, **extra}, cfg.rules, cfg.linking)


# ---------------------------------------------------------------------------
# table parsing (pure)
# ---------------------------------------------------------------------------

# header text -> field, first match wins (order matters: "Work Order Date" is a date, "Work Details & Document" work)
HEADER_FIELDS: list[tuple[str, str]] = [
    ("serial", r"^(?:sl|sr|si|s)\.?\s*(?:no\.?)?$|^s\.\s*n\.?$|^s[li]\.?\s*no"),
    ("value", r"award\w*\s+(?:contract\s+)?(?:value|amount|cost)|(?:total\s+)?contract\s+(?:value|amount)|"
              r"value\s+of\s+(?:the\s+)?(?:work|contract)"),
    ("award_date", r"work\s*order\s*date|\bloa\b.{0,10}date|date\s+of\s+(?:award|loa|work\s*order)|award(?:ed)?\s+date|"
                   r"contract\s+awarded\s+date|date\s+of\s+contract"),
    ("contractor", r"awarded\s+to|name\s+of\s+(?:the\s+)?(?:contractor|consultant|agency|firm|bidder)|^contractor|"
                   r"successful\s+bidder"),
    ("ref", r"tender\s*(?:notice\s*)?(?:no|number|ref|id)\b|\bnit\s*no|^ref|package\s*no|\bbid\s*no|e-?tender\s*id"),
    ("title", r"work\s*details|name\s*of\s*(?:the\s*)?work|description|^subject|^work$|package\s*details|"
              r"tender\s*(?:name|title)"),
    ("project", r"metro\s*rail\s*project|^project|department"),
    ("sale", r"document\s*sale|sale\s*date|download\s*period"),
    ("published", r"nit\s*date|publish|issue\s*date|start\s*date|date\s*of\s*(?:issue|nit)"),
    ("closing", r"submission|closing|due\s*date|last\s*date|close\s*date"),
    ("opening", r"opening"),
    ("mode", r"\bmode\b|type\s+of\s+tender"),
    ("completion", r"schedul\w*\s+completion|completion\s+date"),
    ("status", r"status"),
    ("docs", r"document|download|nit\s*/\s*tender|attachment"),
]
_TIME = r"(?:\s*(?:at\s*)?(\d{1,2})\s*[:.]\s*(\d{2})(?:\s*[:.]\s*\d{2})?(?![./-]?\d)\s*(hrs?\.?|am|pm)?)?"
_DMY = re.compile(r"(?<!\d)(\d{1,2})\s*([./-])\s*(\d{1,2})\s*[./-]\s*(\d{4})(?!\d)" + _TIME, re.I)
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_DMONY = re.compile(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?[\s\-./,]*(jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)"
                    r"[a-z]*\.?[\s\-./,]*(\d{4})(?!\d)" + _TIME, re.I)
# "November 21, 2026", "December 29, 2026 3:00 pm" (CMRL's NIT lists: month first, then the day and a comma)
_MONDY = re.compile(r"(?<![a-z])(jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?"
                    r"\s+(\d{4})(?!\d)" + _TIME, re.I)
_REF_PREFIX = re.compile(r"^\s*(?:tender\s*(?:notice\s*)?no\.?|ifb\s*no\.?|rfp\s*no\.?|eoi\s*no\.?|nit\s*no\.?|"
                         r"gem\s*bid\s*no\.?|bid\s*no\.?)\s*[:.\-]?\s*", re.I)
_SLASH_REF = re.compile(r"(?<![A-Za-z0-9])[A-Z][A-Za-z0-9&().+_\-]*(?:\s*/\s*[A-Za-z0-9&().+_\-]+){2,}")
_CPPP_ID = re.compile(r"\b\d{4}_[A-Z][A-Z0-9]+_\s?\d+_\d+\b")
_TENDER_ID_TXT = re.compile(r"\(?\s*(?:e\s*-?\s*)?tender\s*id\s*[:.\-]?\s*\d{4}_[A-Z][A-Z0-9]+_\s?\d+_\d+\s*\)?\s*-?",
                            re.I)
_DATE_WORD = re.compile(r"\b(?:dated|date|dt)\s*[:.\-]?\s*(?=\d)", re.I)
_CORR_DOC = re.compile(r"addend|corrigend|corregend|clarification|press[\s\-]*notification|extension|amendment|revised|"
                       r"\bcorri?\.?(?=\s*[-–_\d]|$)", re.I)
_NIT_DOC = re.compile(r"\bNIT\b|notice\s+inviting|tender\s+notice|e-?tender\s+notice|\bRFP\b|tender\s+document", re.I)
_EMPTY_ROW = re.compile(r"^\s*no\s+.*\bavailable\b", re.I)
_GST_PHRASE = re.compile(r"\(?\s*(?:including|excluding|incl\.?|excl\.?|exclude|include)\s+(?:of\s+)?gst\s*\)?", re.I)


def map_header(cells: list[str], overrides: dict[str, str] | None = None) -> dict[int, str]:
    """{column index: field} from header cell texts; a field is taken once (the first column naming it)."""
    pats = [(f, re.compile(p, re.I)) for f, p in (overrides or {}).items()] + \
           [(f, re.compile(p, re.I)) for f, p in HEADER_FIELDS]
    out: dict[int, str] = {}
    taken: set[str] = set()
    for i, c in enumerate(cells):
        c = " ".join(c.split())
        for f, rx in pats:
            if f not in taken and rx.search(c):
                out[i] = f
                taken.add(f)
                break
    return out


def _hidden(node) -> bool:
    return "display:none" in (node.attributes.get("style") or "").replace(" ", "").lower()


def own_rows(table) -> list:
    """The table's visible rows, without those of tables nested in its cells (Pune nests a document list per row).
    Hidden rows (style display:none) are skipped: Pune's page carries ~270 hidden placeholder rows."""
    out = []
    for r in table.css("tr"):
        p, hidden = r.parent, _hidden(r)
        while p is not None and p.tag != "table":
            hidden = hidden or _hidden(p)
            p = p.parent
        if p == table and not hidden:
            out.append(r)
    return out


def _cells(row) -> list:
    return [c for c in row.iter() if c.tag in ("td", "th")]


def _norm(s: str | None) -> str:
    return " ".join((s or "").replace("\xa0", " ").replace("·", ".").split())


def cell_text(cell, *, drop: str = "") -> str:
    if drop:
        frag = LexborHTMLParser(f"<div>{cell.html}</div>")
        for bad in frag.css(drop):
            bad.decompose()
        node = frag.css_first("div")
        return _norm(node.text(separator=" ")) if node is not None else ""
    return _norm(cell.text(separator=" "))


def _iso(y: int, mo: int, d: int, m: re.Match, g: int) -> str | None:
    if not (1 <= d <= 31 and 1 <= mo <= 12 and 1990 <= y <= 2100):
        return None
    iso = f"{y:04d}-{mo:02d}-{d:02d}"
    if m.group(g) is not None:
        h, mi = int(m.group(g)), int(m.group(g + 1))
        ampm = (m.group(g + 2) or "").lower()
        if ampm == "pm" and h < 12:
            h += 12
        elif ampm == "am" and h == 12:  # "12:00 am" is midnight
            h = 0
        if h < 24 and mi < 60:
            iso += f"T{h:02d}:{mi:02d}"
    return iso


def date_order(values: list[str]) -> str:
    """'dmy' | 'mdy' | 'mixed' for one column's numeric dates: CMRL's archive prints 1/25/2023 (month first) in
    some tables and 29-10-2022 in others. No evidence either way = 'dmy' (the Indian default)."""
    first = second = False
    for v in values:
        for m in _DMY.finditer(v or ""):
            a, b = int(m.group(1)), int(m.group(3))
            first |= a > 12 >= b
            second |= b > 12 >= a
    return "mixed" if first and second else ("mdy" if second else "dmy")


def parse_dates(text: str | None, order: str = "dmy") -> list[str]:
    """Every date in the text, in order, with its time when one follows: '11/12/2026 15:00:00' -> '2026-12-11T15:00',
    '16-Nov-2026', '10 Sep 2024'. order 'mdy' reads 1/25/2023 month first; 'mixed' keeps only dates whose day
    cannot be the month."""
    hits = []
    for m in _DMY.finditer(text or ""):
        a, b, y = int(m.group(1)), int(m.group(3)), int(m.group(4))
        if order == "mixed" and a <= 12 and b <= 12:
            continue
        d, mo = (b, a) if order == "mdy" or (order == "mixed" and b > 12) else (a, b)
        iso = _iso(y, mo, d, m, 5)
        if iso:
            hits.append((m.start(), iso))
    for m in _DMONY.finditer(text or ""):
        iso = _iso(int(m.group(3)), _MONTHS[m.group(2).lower()[:3]], int(m.group(1)), m, 4)
        if iso:
            hits.append((m.start(), iso))
    taken = {i for i, _ in hits}
    for m in _MONDY.finditer(text or ""):
        iso = _iso(int(m.group(3)), _MONTHS[m.group(1).lower()[:3]], int(m.group(2)), m, 4)
        if iso and not any(m.start() <= i < m.end() for i in taken):
            hits.append((m.start(), iso))
    return [iso for _, iso in sorted(hits)]


def norm_ref(ref: str | None) -> str:
    """Comparable reference number: prefix words ('Tender No.', 'IFB No:') dropped, upper case, no spaces,
    dashes unified. 'GMRC/CONS/STNS+VDCT – 5/2026' -> 'GMRC/CONS/STNS+VDCT-5/2026'."""
    t = _REF_PREFIX.sub("", ref or "")
    t = t.translate(str.maketrans({"–": "-", "—": "-", "‑": "-", "\xa0": " "}))
    t = re.sub(r"\s+", "", t.upper())
    return t.strip(",.;:")


def split_ref_cell(text: str) -> tuple[str, str | None, str]:
    """(reference number, date printed with it, rest) of a tender-number cell.

    'P2-C03(R)/2026(ICB) Date:14.11.2026' -> ('P2-C03(R)/2026(ICB)', '2026-11-14', ''); a long cell that also
    carries the work (CMRL's archive: 'Tender No. E-Tender ID: 2020_CMRL_535562_1- CMRL/CON/.../2020 dated
    12/05/2021 Tender for “Construction ...”') -> (slash reference, its date, the work)."""
    t = _norm(text)
    m = _DATE_WORD.search(t)
    if m is None:  # 'MAHA-METRO/PMRP/PROC/PR/0069 10/02/2025': a bare date after the number
        bare = re.search(r"\s(?=\d{1,2}\s*[./-]\s*\d{1,2}\s*[./-]\s*\d{2,4}\b)", t)
        m = bare if bare and bare.start() > 4 else None
    head, tail = (t[:m.start()], t[m.end():]) if m else (t, "")
    dates = parse_dates(tail[:30]) if m else []
    if m and not dates:  # two-digit year: 'Date:30.01.26', 'dt. 09/06/23'
        y2 = re.match(r"\s*(\d{1,2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{2})(?!\d)", tail)
        if y2 and 1 <= int(y2.group(2)) <= 12 and 1 <= int(y2.group(1)) <= 31:
            dates = [f"20{y2.group(3)}-{int(y2.group(2)):02d}-{int(y2.group(1)):02d}"]
    rest = ""
    if dates:
        dm = _DMY.search(tail[:30]) or _DMONY.search(tail[:30])
        rest = tail[dm.end():] if dm else ""
    ids = _CPPP_ID.findall(head)
    ref = _REF_PREFIX.sub("", _TENDER_ID_TXT.sub(" ", head)).strip(" -,:;")
    ref = _REF_PREFIX.sub("", ref).strip(" -,:;")
    if len(ref) > 70:
        sm = _SLASH_REF.search(ref)
        if sm:
            rest = rest or ref[sm.end():]
            ref = sm.group(0)
        else:
            ref = ref[:70]
    if not ref and ids:
        ref = ids[0].replace(" ", "")
    rest = re.sub(r"^\W*(?:tender\s+for|for|of)\s+", "", rest, flags=re.I).strip(" “”\"'-:")
    return ref.strip(), (dates[0] if dates else None), rest


def ref_from_title(title: str) -> tuple[str, str | None, str]:
    """(reference, date, work) from a work cell that starts with its tender number (CMRL's archive tables without a
    tender-number column: 'CMRL/CON/PHASE-II/C3-ECV-01/RT-01/2022: CONSTRUCTION OF ...')."""
    t = _REF_PREFIX.sub("", _norm(title))
    sm = _SLASH_REF.search(t[:140])
    if not sm:
        return "", None, _norm(title)
    rest = t[sm.end():]
    dates = parse_dates(rest[:40]) if _DATE_WORD.match(rest.lstrip(" (,")) else []
    rest = re.sub(r"^[\s:;,\-–—]+", "", rest)
    return sm.group(0), (dates[0] if dates else None), rest or _norm(title)


def parse_value(text: str | None) -> tuple[int | None, str | None, bool | None]:
    """(rupees, amount as written, incl. GST?) from a value cell: 'Rs. 165.88 Crores', 'INR 2293,88,00,000.00/-
    (Including ... GST)', 'NA' -> (None, None, None)."""
    t = _norm(text)
    if not t or re.fullmatch(r"(?i)n\.?a\.?|nil|-+|0(?:\.0+)?", t):
        return None, None, None
    gst = None
    if re.search(r"(?i)excl\w*\.?\s*(?:of\s+)?(?:gst|tax)|without\s+gst|\+\s*gst", t):
        gst = False
    elif re.search(r"(?i)incl\w*\.?\s*(?:of\s+)?(?:all\s+)?(?:\w+\s+(?:and|&)\s+)?(?:gst|tax)|with\s+gst", t):
        gst = True
    found = parse_amounts(t, min_rupees=1e4)
    if found:
        return int(round(found[0]["amount_inr"])), found[0]["raw"], gst
    m = re.search(r"(?:(?:rs\.?|inr|₹)\s*)?(\d[\d,]*(?:\.\d+)?)", t, re.I)
    if m:
        try:
            v = float(m.group(1).replace(",", ""))
        except ValueError:
            return None, None, gst
        if v >= 1e4:
            return int(round(v)), m.group(0).strip(), gst
    return None, None, gst


def value_basis(header: str, cell: str) -> str:
    """What an award value covers, as printed: the header minus its GST words, then the cell's own note
    ('Awarded Contract Value (Exclude GST)', 'awarded value (Including Provisional Sum & Including GST)')."""
    hdr = _norm(header)
    base = _norm(_GST_PHRASE.sub(" ", hdr)) if re.search(r"(?i)value|amount|cost", hdr) else ""
    base = re.sub(r"\(\s*\)", "", base).strip(" ,;") or "awarded value"
    note = next((p for p in re.findall(r"\(([^)]{3,80})\)", cell or "")
                 if re.search(r"(?i)gst|tax|provisional|duty|escalation|price|excl|incl", p)), None)
    if not note:
        g = _GST_PHRASE.search(hdr)
        note = _norm(g.group(0)).strip("() ") if g else None
    return f"{base} ({_norm(note)})" if note else base


def _docs(row, base_url: str) -> list[dict]:
    out, seen = [], set()
    for a in row.css("a"):
        href = (a.attributes.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript", "mailto")):
            continue
        style = (a.attributes.get("style") or "").replace(" ", "").lower()
        if "display:none" in style:
            continue  # Pune repeats each link hidden, without its folder
        url = urljoin(base_url, href.replace(" ", "%20"))
        name = _norm(a.text(separator=" ")) or Path(urlsplit(url).path).name
        if url in seen:
            continue
        seen.add(url)
        d = {"name": name[:160], "url": url}
        m = re.search(r"mtli_filesize(\d+)(kB|MB)", a.attributes.get("data-mtli") or "", re.I)
        if m:  # the WordPress link plugin prints the size without its decimal point ("36874kB" = 368.74 kB)
            d["bytes"] = int(int(m.group(1)) / 100 * (1024 if m.group(2).lower() == "kb" else 1024 * 1024))
        out.append(d)
    return out


def _qualifies(fields: set[str]) -> str | None:
    """'live' | 'awarded' | None for a table with these header fields."""
    if "contractor" in fields and ({"ref", "title"} & fields):
        return "awarded"
    if "ref" in fields and "title" in fields:
        return "live"
    return None


def undouble(text: str) -> str:
    """A cell whose whole text is printed twice in a row (MP Metro: '... Metro Rail projectAppointment of ...
    Metro Rail project'), once."""
    t = (text or "").strip()
    n = len(t)
    if n >= 40 and n % 2 == 0 and t[: n // 2] == t[n // 2:]:
        return t[: n // 2].strip()
    if n >= 41 and n % 2 == 1 and t[: n // 2] == t[n // 2 + 1:] and t[n // 2].isspace():
        return t[: n // 2].strip()
    return text


def parse_tables(html: str, base_url: str, overrides: dict[str, str] | None = None) -> dict:
    """{"live": [row], "awarded": [row], "tables": [html of each table read]} from one page."""
    tree = LexborHTMLParser(html)
    out = {"live": [], "awarded": [], "tables": []}
    for tb in tree.css("table"):
        rows = own_rows(tb)
        if len(rows) < 2:
            continue
        hdr_i, cols, kind = None, {}, None
        for i, r in enumerate(rows[:3]):
            cols = map_header([cell_text(c) for c in _cells(r)], overrides)
            kind = _qualifies(set(cols.values()))
            if kind:
                hdr_i = i
                break
        if hdr_i is None:
            continue
        out["tables"].append(tb.html)
        hdr_cells = [cell_text(c) for c in _cells(rows[hdr_i])]
        label = {f: hdr_cells[i] for i, f in cols.items() if i < len(hdr_cells)}
        body = []
        for r in rows[hdr_i + 1:]:
            cells = _cells(r)
            if len(cells) < 2 or _EMPTY_ROW.search(cell_text(r)):
                continue
            vals: dict[str, str] = {}
            for i, c in enumerate(cells):
                f = cols.get(i)
                if f in (None, "docs", "serial"):
                    continue
                if f == "title":
                    vals[f] = undouble(cell_text(c, drop="ul, ol, table, a, img"))
                elif f == "contractor":  # links in the cell are letters / "See more", not the contractor
                    vals[f] = re.sub(r"(?i)\s*see\s*more\b.*$", "", cell_text(c, drop="a, ul, ol, table, img")
                                     or cell_text(c))
                else:
                    vals[f] = cell_text(c)
            body.append((r, cells, vals))
        order = {f: date_order([v.get(f, "") for _, _, v in body]) for f in ("award_date", "published", "sale",
                                                                            "closing", "opening", "completion")}
        for r, cells, vals in body:
            if vals.get("ref"):
                ref, ref_date, rest = split_ref_cell(vals["ref"])
                title = vals.get("title") or rest
            else:
                ref, ref_date, title = ref_from_title(vals.get("title", ""))
            if not ref or (kind == "live" and not title):
                continue
            row = {"ref": ref, "ref_raw": vals.get("ref") or ref, "title": title, "project": vals.get("project") or None,
                   "docs": _docs(r, base_url), "row_text": " | ".join(t for t in (cell_text(c) for c in cells) if t)}
            if kind == "live":
                sale = parse_dates(vals.get("sale"), order["sale"])
                pub = parse_dates(vals.get("published"), order["published"])
                row.update(published_at=(sale[0] if sale else None) or (pub[0] if pub else None) or ref_date,
                           sale_from=sale[0] if sale else None, sale_to=sale[1] if len(sale) > 1 else None,
                           closing_at=(parse_dates(vals.get("closing"), order["closing"]) or [None])[0],
                           opening_at=(parse_dates(vals.get("opening"), order["opening"]) or [None])[0])
            else:
                contractor = clean_contractor(vals.get("contractor"))
                if not contractor:
                    continue
                amount, raw, gst = parse_value(vals.get("value"))
                hdr_v = label.get("value", "")
                if gst is None and amount:
                    g = _GST_PHRASE.search(hdr_v)
                    gst = None if not g else not re.search(r"(?i)excl", g.group(0))
                adates = parse_dates(vals.get("award_date"), order["award_date"])
                row.update(contractor=contractor, award_date=adates[0][:10] if adates else None,
                           award_date_raw=vals.get("award_date") or None, award_date_label=label.get("award_date"),
                           value_inr=amount, value_raw=raw, incl_gst=gst if amount else None,
                           value_basis=value_basis(hdr_v, vals.get("value", "")) if amount else None,
                           nit_date=(parse_dates(vals.get("published"), order["published"]) or [ref_date])[0],
                           mode=vals.get("mode") or None, status=vals.get("status") or None,
                           completion=(parse_dates(vals.get("completion"), order["completion"]) or [None])[0])
            out[kind].append(row)
    out["awarded"] = dedupe_awards(out["awarded"])
    return out


def posts_table(pages: list[str], classes: dict[str, str]) -> str:
    """One <table> from a list of posts that has no table (NCRTC: each award is a block whose fields sit in elements
    with their own css class, printed once for desktops and once for phones). `classes` maps the class to the column
    header; the first one starts a new post. Repeated posts and empty template blocks are left out."""
    first = next(iter(classes))
    posts: list[dict[str, str]] = []
    for html in pages:
        cur: dict[str, str] | None = None
        for node in LexborHTMLParser(html).css(", ".join(f".{c}" for c in classes)):
            names = (node.attributes.get("class") or "").split()
            key = next((c for c in classes if c in names), None)
            if key == first:
                cur = {}
                posts.append(cur)
            if cur is not None and key and key not in cur:
                cur[key] = cell_text(node)
    rows = list(dict.fromkeys(tuple(p.get(c, "") for c in classes) for p in posts if p.get(first)))
    head = "".join(f"<th>{escape(h)}</th>" for h in classes.values())
    body = "\n".join("<tr>" + "".join(f"<td>{escape(v)}</td>" for v in r) + "</tr>" for r in rows)
    return f"<table><tr>{head}</tr>\n{body}</table>"


def dedupe_awards(rows: list[dict]) -> list[dict]:
    """One row per (reference, contractor, award date, value): Pune lists many awards in two tables, one of them
    without the amount; the row with the amount is kept."""
    best: dict[tuple, dict] = {}
    order: list[tuple] = []
    for r in rows:
        k = (norm_ref(r["ref"]), _norm(r["contractor"]).lower(), r.get("award_date"))
        if k not in best:
            best[k] = r
            order.append(k)
        elif r.get("value_inr") and not best[k].get("value_inr"):
            best[k] = r
        elif r.get("value_inr") and best[k].get("value_inr") and r["value_inr"] != best[k]["value_inr"]:
            k2 = k + (r["value_inr"],)  # two published values for one award (e.g. with / without provisional sum)
            if k2 not in best:
                best[k2] = r
                order.append(k2)
    return [best[k] for k in order]


_FIRM = re.compile(r"\bm\s*/\s*s\b|\bltd\b|limited|\bpvt\b|private|\bllp\b|\binc\b|corporation|company|\bco\b\.?|"
                   r"associates|consult|engineer|infra|construct|enterprise|services|solutions|technolog|industr|"
                   r"agency|systems|projects|traders|trading|works|group|bank|joint venture|\bjv\b|consortium|"
                   r"bhel|rites|&", re.I)
_HONORIFIC = re.compile(r"^\s*(?:shri|smt|sri|kum|mr|mrs|ms|dr|adv(?:ocate)?|er)\b\.?\s", re.I)


def clean_contractor(s: str | None) -> str | None:
    """A contractor as published, minus phone numbers / e-mails; an individual (an honorific and no firm word, or a
    name the one rule of names.py takes for a possible person) is not stored by name."""
    from .. import names
    from .state_expressway_common import redact
    t, _ = redact(_norm(s))
    t = _norm(t)
    if not t or re.fullmatch(r"(?i)-+|n\.?a\.?|nil", t):
        return None
    if (_HONORIFIC.search(t) and not _FIRM.search(t)) or names.possible_individual(t):
        return "individual (name not stored)"
    return t[:300]


# ---------------------------------------------------------------------------
# NIT PDFs (pure parsing)
# ---------------------------------------------------------------------------

_COST_LABEL = re.compile(r"(?:approximate|approx\.?|estimated|tentative|probable)\s+(?:cost|value|amount)"
                         r"(?:\s+of\s+(?:the\s+)?(?:work|contract|project|tender))?|(?:cost|value)\s+of\s+(?:the\s+)?work|"
                         r"\btender\s+value|estimated\s+contract\s+value", re.I)
_PERIOD = re.compile(r"(?:completion\s+period|period\s+(?:of|for)\s+(?:the\s+)?(?:completion|contract|work)|"
                     r"contract\s+period|time\s+(?:for|of)\s+completion|duration\s+of\s+(?:the\s+)?(?:contract|work))"
                     r"(?:\s+of\s+(?:the\s+)?(?:work|contract))?\W{0,15}"
                     r"(\d{1,4}(?:\.\d)?)\s*\(?[a-z ]{0,20}\)?\s*(days?|weeks?|months?|years?)\b", re.I)
_PERIOD_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}
_EMD_LABEL = re.compile(r"\b(?:bid|tender)\s+security|earnest\s+money(?:\s+deposit)?|\bEMD\b", re.I)
# NHIDCL's and NHAI's EPC notices print the work in a table whose header carries the unit: "Estimated Cost exclusive of
# GST (Rs. In Crore) | Bid Security (Rs in Crore) | Completion period | Maintenance period", the row "... 2765.71 27.66
# 48 months 120 months" (the work's description in between)
_COST_HEAD = re.compile(r"(?:estimated|approximate)\s+(?:project\s+)?cost\b(?P<gst>[^()]{0,40})\(\s*(?:rs\.?|inr|₹)\s*in\s+"
                        r"(?P<unit>crores?|lakhs?)\s*\)(?P<rest>.{0,120}?)(?=completion|construction\s+period|period)",
                        re.I | re.S)
# a notice whose table header names the cost and then the bid security, the amounts in the row below (HRIDC's press
# notice: "Name of Work | Total Cost | Tender Security (EMD) | Cost of Tender Document | ... | Completion Period" over
# "Construction of ... | INR 151.02 Cr. | INR 3,02,04,600/- | INR 1,00,000/- | ... | 18 (Eighteen) Months")
_TABLE_HEAD = re.compile(r"(?:total|estimated|approximate|tender)\s+(?:cost|value)\b[^\d₹]{0,40}?"
                         r"(?:tender|bid)\s+security|(?:total|estimated|approximate|tender)\s+(?:cost|value)\b"
                         r"[^\d₹]{0,40}?(?:earnest\s+money|\bEMD\b)", re.I | re.S)
_ROW_PERIOD = re.compile(r"(?<![\d.])(\d{1,3})\s*(?:\(\s*[a-z -]+\s*\)\s*)?(months?|days?|years?)\b", re.I)
_COST_ROW = re.compile(r"(?<![\d.,/+-])(\d{1,6}\.\d{1,3})\s+(?:(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d{1,5}(?:\.\d{1,3})?)\s+)?"
                       r"(\d{1,3})\s*(months?|days?|years?)\b", re.I)


# a cost column's unit in its header: "Cost of Work (in Rs. Millions)" (MSRDC), "(Rs. in Crore)"
_HEAD_UNIT = re.compile(r"\(\s*(?:in\s+)?(?:rs\.?|inr|₹)?\s*(?:in\s+)?(millions?|crores?|lakhs?)\s*\)", re.I)
_UNIT_MULT = {"million": 1e6, "crore": 1e7, "lakh": 1e5}
_FEE = re.compile(r"(?i)\bfees?\b|cost\s+of\s+(?:the\s+)?(?:tender|bid|rfp)\s+document")


def parse_nit(text: str) -> dict:
    """{approx_cost_inr, approx_cost_text, incl_gst, emd, period_days, period_text} from a NIT's text (first
    pages). Pune's NITs state the EMD but no cost; GMRC's state the approximate cost of work."""
    t = re.sub(r"[ \t\r\f\v]+", " ", text or "")
    # an amount whose digit groups a line break split ("INR 1, 50,00,000/-", CMRL's NITs) is one amount
    t = re.sub(r"(?<=\d),\s+(?=\d{2},\d{2},\d{3}\b|\d{2},\d{3}\b)", ",", t)
    out: dict = {}
    for m in _COST_LABEL.finditer(t):
        window = t[m.end(): m.end() + 160]
        unit = _HEAD_UNIT.match(window.lstrip(" :-"))  # "Cost of Work (in Rs. Millions)": a column header
        found = parse_amounts(window, min_rupees=1 if unit else 1e4)
        if not found:
            continue
        a = found[0]
        after = window[a["end"]: a["end"] + 60]
        before = window[: a["start"]]  # "Approximate Value of Work (including GST) INR 152.03 Crores"
        if unit:  # its unit applies to the bare amounts below it
            several = parse_amounts(t[m.end(): m.end() + 1500], min_rupees=1)
            if len(several) >= 3:  # one notice for several works (MSRDC's 17 EPC packages): no single cost
                out["several_works"] = len(several)
                break
            if not re.search(r"(?i)crore|lakh|million|\bcr\b", a["raw"]):
                a = {**a, "raw": f"{_norm(unit.group(0))} {a['raw']}", "amount_inr": float(
                    re.sub(r"[^\d.]", "", a["raw"]) or 0) * _UNIT_MULT[unit.group(1).lower().rstrip("s")]}
        gst = None
        if re.search(r"(?i)excl\w*\.?\s*(?:of\s+)?gst|without\s+gst", after) or \
                re.search(r"(?i)\(\s*excl\w*\.?\s*(?:of\s+)?gst\s*\)", before):
            gst = False
        elif re.search(r"(?i)incl\w*\.?\s*(?:of\s+)?gst|with\s+gst", after) or \
                re.search(r"(?i)\(\s*incl\w*\.?\s*(?:of\s+)?gst\s*\)", before):
            gst = True
        paren = re.match(r"\s*/?-?\s*(\([^)]{0,40}\))", after)
        out.update(approx_cost_inr=int(round(a["amount_inr"])),
                   approx_cost_text=_norm(m.group(0) + " " + a["raw"] + (" " + paren.group(1) if paren else "")),
                   incl_gst=gst)
        break
    if "approx_cost_inr" not in out and (h := _COST_HEAD.search(t)):  # the notice's table (NHIDCL / NHAI EPC)
        row = _COST_ROW.search(t, h.end(), h.end() + 1500)
        if row:
            mult = 1e7 if h.group("unit").lower().startswith("crore") else 1e5
            gst = (False if re.search(r"(?i)excl", h.group("gst")) else True if re.search(r"(?i)incl", h.group("gst"))
                   else None)
            out.update(approx_cost_inr=int(round(float(row.group(1)) * mult)),
                       approx_cost_text=_norm(f"Estimated Cost (Rs. in {h.group('unit')}) {row.group(1)}"), incl_gst=gst)
            sec = re.search(r"(?i)(?:bid\s+security|\bEMD\b)\s*\(([^)]{0,30})\)", h.group("rest"))
            if row.group(2) and sec:  # its own unit: "(Rs in Crore)", "(in Rs)"
                u = sec.group(1).lower()
                emult = 1e7 if "crore" in u else 1e5 if "lakh" in u else 1
                out["emd"] = int(round(float(row.group(2).replace(",", "")) * emult))
            n = int(row.group(3))
            unit = row.group(4).lower().rstrip("s")
            out.update(period_days=n * _PERIOD_DAYS[unit], period_text=_norm(f"{row.group(3)} {row.group(4)}"))
    if "approx_cost_inr" not in out and (h := _TABLE_HEAD.search(t)):
        tail = t[h.end(): h.end() + 1500]
        found = [a for a in parse_amounts(tail, min_rupees=1e3)]
        if found and found[0]["amount_inr"] >= 1e5:
            cost = found[0]
            out.update(approx_cost_inr=int(round(cost["amount_inr"])),
                       approx_cost_text=_norm(f"{_norm(t[h.start(): h.start() + 30]).split(' ')[0].title()} Cost "
                                              f"{cost['raw']}"), incl_gst=None)
            if len(found) > 1 and found[1]["amount_inr"] < cost["amount_inr"]:
                out["emd"] = int(round(found[1]["amount_inr"]))
            if "period_days" not in out and (pm2 := _ROW_PERIOD.search(tail, found[-1]["end"] if found else 0)):
                n, unit = int(pm2.group(1)), pm2.group(2).lower().rstrip("s")
                if n:
                    out.update(period_days=n * _PERIOD_DAYS[unit], period_text=_norm(pm2.group(0)))
    for m in _EMD_LABEL.finditer(t):
        if "emd" in out:
            break
        found = parse_amounts(t[m.end(): m.end() + 120], min_rupees=1e3)
        # "Bid Security, receipt of online payment of RFP Fee Rs. 10,00,000/-": a fee, not the security
        if found and _FEE.search(t[m.end(): m.end() + found[0]["start"]]):
            continue
        if found:
            out["emd"] = int(round(found[0]["amount_inr"]))
            break
    pm = _PERIOD.search(t) if "period_days" not in out else None
    if pm:
        n, unit = float(pm.group(1)), pm.group(2).lower().rstrip("s")
        out.update(period_days=int(round(n * _PERIOD_DAYS[unit])), period_text=_norm(pm.group(0))[:80])
    return out


def pdf_text(content: bytes, pages: int) -> str:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(content))
    return "\n".join((p.extract_text() or "") for p in reader.pages[:pages])


# ---------------------------------------------------------------------------
# identity, de-duplication, line / project / system of a row
# ---------------------------------------------------------------------------

def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def weak_ref(ref: str | None) -> bool:
    """A reference that cannot tell tenders apart: no digit ('MAHA-METRO/PMRP/P&C/QUOT') or cut off
    ('.../PROC/Quot/'). Such rows get an id from the title too and are never matched by reference."""
    r = (ref or "").strip()
    return len(norm_ref(r)) < 4 or not re.search(r"\d", r) or r.endswith(("/", "-"))


def native_id(ref: str, title: str = "", suffix: bool = False) -> str:
    """URL-safe id from the reference number ('GMRC/DDC/UG-SES/AMD/PH-2A/2026' -> 'gmrc-ddc-ug-ses-amd-ph-2a-2026');
    long references are cut and hashed; `suffix` adds a short hash of the title (two works under one number)."""
    base = _slug(norm_ref(ref)) or "t-" + hashlib.sha1(title.encode()).hexdigest()[:10]
    if len(base) > 48:
        base = base[:41].rstrip("-") + "-" + hashlib.sha1(norm_ref(ref).encode()).hexdigest()[:6]
    if suffix:
        base += "-" + hashlib.sha1(_norm(title).lower().encode()).hexdigest()[:6]
    return base


def merge_rows(rows: list[dict]) -> list[dict]:
    """Rows listed twice (same reference and work) become one (documents merged); a reference number used for two
    different works keeps both, told apart by `_suffix`."""
    by_ref: dict[str, list[dict]] = {}
    for r in rows:
        k = norm_ref(r["ref"])
        by_ref.setdefault(k if not weak_ref(r["ref"]) else f"{k}#{_norm(r['title']).lower()}", []).append(r)
    out = []
    for ref, group in by_ref.items():
        uniq: dict[str, dict] = {}
        for r in group:
            k = _norm(r["title"]).lower()
            if k in uniq:
                u = uniq[k]
                have = {d["url"] for d in u["docs"]}
                u["docs"] += [d for d in r["docs"] if d["url"] not in have]
                for f in ("published_at", "closing_at", "opening_at", "project"):
                    u[f] = u.get(f) or r.get(f)
            else:
                uniq[k] = dict(r)
        for r in uniq.values():
            r["_suffix"] = len(uniq) > 1 or weak_ref(r["ref"])
            out.append(r)
    return out


_PHASE_MARK = re.compile(r"(?i)\bphase\W{0,3}(?:\d|i{1,3}\b|iv\b)|\bline\W{0,3}\d|\bcorridor\W{0,3}(?:\d|i{1,3}\b|iv\b|v\b)")


def project_text(corp: Corp, ref: str, project: str | None) -> str | None:
    """The row's project as printed (else the corporation's default), with the phase its reference number encodes
    (config `ref_phase`: Pune's 'P2-C03(R)/2026' is Phase 2)."""
    base = project or corp.project or ""
    for rx, phase in corp.ref_phase.items():
        if re.search(rx, ref or ""):
            base = f"{base} {phase}".strip()
            break
    return base or None


def resolve(cat, corp: Corp, text: str, project_text: str | None = None) -> dict:
    """{system, line, project, mapping} a row is about: the system (title_systems), a single line named through
    [[tender_hint]] patterns or line aliases (as the tender linker reads them), else a catalogue project named with
    an explicit phase / line / corridor (GMRC's bare "Ahmedabad Metro Rail Project" also heads Phase 3 works, which
    no catalogued project covers), else the system alone."""
    from . import metro_catalogue as mc
    from .metro_tenders import _GENERIC, raw_pattern

    full = " ".join(filter(None, [text, project_text]))
    system = corp.system
    for word, sk in corp.title_systems.items():
        if re.search(rf"(?i)\b{re.escape(word)}", full):
            system = sk
            break
    hits: set[str] = set()
    for h in cat.tender_hints:
        if h["system"] == system and re.search(h["pattern"], full):
            hits.add(h["line"])
    for line in cat.lines.values():
        if line.system != system:
            continue
        for a in line.aliases:
            if not _GENERIC.match(a) and re.search(raw_pattern(a), full, re.I):
                hits.add(line.id)
                break
    if len(hits) == 1:
        lid = next(iter(hits))
        if lid in cat.lines:
            return {"system": system, "line": lid, "project": None, "mapping": "line"}
    proj = mc.best_project(cat, full, systems=[system]) if _PHASE_MARK.search(full) else None
    if proj and hits and not hits & set(cat.projects[proj].lines):
        proj = None  # the lines named belong elsewhere
    if proj and len(cat.projects[proj].lines) == 1 and cat.projects[proj].lines[0] in cat.lines:
        return {"system": system, "line": cat.projects[proj].lines[0], "project": proj, "mapping": "project"}
    if proj:
        return {"system": system, "line": None, "project": proj, "mapping": "project"}
    return {"system": system, "line": None, "project": None, "mapping": "system"}


# ---------------------------------------------------------------------------
# crawl
# ---------------------------------------------------------------------------

def _clean_tables_html(tables: list[str], title: str) -> tuple[bytes, int]:
    from .state_expressway_common import redact
    body = "\n".join(tables)
    clean, n = redact(body)
    return (f"<!doctype html><meta charset=\"utf-8\"><title>{title}</title>\n{clean}").encode(), n


class CorpCrawler:
    """One corporation's pages in one run."""

    def __init__(self, corp: Corp, defaults: dict, *, transport=None, sleep=time.sleep, respect_robots: bool = True,
                 rules=None, cat=None):
        self.corp = corp
        self.defaults = defaults
        self.transport = transport
        self.sleep = sleep
        self.respect_robots = respect_robots
        self._rules = rules
        self._cat = cat
        self._portal = None
        self._crawler = None

    # -- helpers ------------------------------------------------------------
    @property
    def cat(self):
        if self._cat is None:
            from . import metro_catalogue as mc
            self._cat = mc.cached()
        return self._cat

    @property
    def portal(self) -> CorpPortal:
        if self._portal is None:
            c = self.corp
            self._portal = CorpPortal(key=c.key, name=c.name, app=c.site, state=c.state, short=c.label,
                                      page_url=c.live_url or c.site)
        return self._portal

    def meta_crawler(self) -> PortalCrawler:
        if self._crawler is None:
            rules = self._rules if self._rules is not None else load_portals().rules
            self._crawler = PortalCrawler(self.portal, rules)
        return self._crawler

    def tid(self, row: dict) -> str:
        return f"{self.corp.key}:{native_id(row['ref'], row['title'], suffix=row.get('_suffix', False))}"

    def _client(self, eng, run_id):
        from . import metro_store as ms
        for p in self.corp.pages:
            host = urlsplit(p.url).netloc
            iv = max(float(self.defaults.get("min_interval", 2.0)), config.DEFAULT_MIN_INTERVAL)
            if config.HOST_MIN_INTERVAL.get(host, 0) < iv:
                config.HOST_MIN_INTERVAL[host] = iv
        return ms.client(self.corp.key, run_id, eng, store=False, transport=self.transport, sleep=self.sleep,
                         respect_robots=self.respect_robots, max_retries=2, timeout=90)

    # -- run ----------------------------------------------------------------
    def run(self, eng, ctx: CrawlContext, opts: dict | None = None) -> SourceResult:
        opts = opts or {}
        c = self.corp
        counts = {k: 0 for k in ("pages", "tables", "listed", "kept", "merged", "duplicates_other_source",
                                 "new_tenders", "new_versions", "delisted", "nit_read", "nit_deferred", "nit_errors",
                                 "awards", "award_facts", "award_facts_verified", "awards_matched", "redacted_values",
                                 "expired_on_page", "errors")}
        t0 = time.monotonic()
        live_rows: list[dict] = []
        awards: list[tuple] = []
        live_ok = False
        client = self._client(eng, ctx.run_id)
        try:
            for page in c.pages:
                try:
                    f = client.get(page.url)
                except RobotsDisallowed as exc:
                    self._status(eng, "robots", str(exc), counts, t0)
                    return SourceResult("blocked", f"{c.key}: {exc}", counts, reason=ROBOTS)
                except Blocked as exc:
                    self._status(eng, "blocked", str(exc), counts, t0)
                    return SourceResult("blocked", f"{c.key}: {exc}", counts, reason=BLOCKED)
                except FetchError as exc:
                    counts["errors"] += 1
                    ctx.log(f"[{c.key}] {page.url}: {str(exc)[:160]}")
                    continue
                counts["pages"] += 1
                html = f.text
                if page.posts:
                    try:
                        html = posts_table([html, *self._next_pages(client, page, html)], page.posts)
                    except (RobotsDisallowed, Blocked, FetchError) as exc:
                        # a list cut short would drop the awards of the pages not read: keep what is stored
                        counts["errors"] += 1
                        ctx.log(f"[{c.key}] {page.next_url}: {str(exc)[:160]}")
                        continue
                parsed = parse_tables(html, str(f.url), page.columns)
                counts["tables"] += len(parsed["tables"])
                blob, n = _clean_tables_html(parsed["tables"], f"{c.name}: {page.kind} tenders")
                counts["redacted_values"] += n
                stored = client.store_content(str(f.url), blob, status=f.status, content_type="text/html",
                                              ext="html", compress=True, engine=eng)
                for r in parsed["live"]:
                    r["_page"] = page
                    r["_fetch_id"] = stored.id
                live_rows += parsed["live"]
                if page.kind == "live" and parsed["live"]:
                    live_ok = True
                if parsed["awarded"]:
                    awards.append((page, str(f.url), parsed["awarded"], stored))
            if c.live_url:
                self._store_live(eng, ctx, client, live_rows, live_ok, counts, opts)
            for page, url, rows, stored in awards:  # after the live tenders: an award can close one of them
                self._store_awards(eng, ctx, page, url, rows, stored, counts)
        finally:
            client.close()
        status = "open" if counts["pages"] == len(c.pages) and not counts["errors"] else (
            "partial" if counts["pages"] else "unreachable")
        if c.live_url and not live_ok and counts["pages"]:
            status = "partial"  # the live page answered but no table was read (layout change?)
        reason = None if status == "open" else (
            f"{counts['errors']} page errors" if counts["errors"] else "no live-tender table found")
        if counts["nit_deferred"] and status == "open":
            reason = f"{counts['nit_deferred']} NIT PDFs left for the next run"
        self._status(eng, status, reason, counts, t0)
        detail = (f"{c.key}: {counts['kept']} live tenders kept of {counts['listed']} listed ({counts['new_tenders']} new, "
                  f"{counts['delisted']} delisted, {counts['duplicates_other_source']} held from another source); "
                  f"{counts['nit_read']} NITs read; {counts['awards']} awards -> {counts['award_facts']} facts "
                  f"({counts['awards_matched']} matched to a held tender); {time.monotonic() - t0:.0f} s")
        res = "works" if status == "open" else ("partial" if status == "partial" else "unreachable")
        return SourceResult(res, detail, counts, reason=None if res == "works" else (reason or UNREACHABLE))

    def _status(self, eng, status: str, reason: str | None, counts: dict, t0: float) -> None:
        if not self.corp.live_url:
            return
        now = db.now_iso()
        row = {"portal": self.corp.key, "name": f"{self.corp.name} (own website)", "state": self.corp.state,
               "app_url": self.corp.live_url, "status": status, "reason": reason, "checked_at": now,
               "run_seconds": round(time.monotonic() - t0, 1), "counts": db.dumps(counts), "orgs_total": 1,
               "orgs_selected": 1, "tenders_total": counts.get("listed"), "tenders_selected": counts.get("kept")}
        upd = [k for k in row if k != "portal"]
        if status in ("open", "partial"):
            row["last_ok_at"] = now
            upd.append("last_ok_at")
        with eng.begin() as conn:
            db.upsert(conn, db.portal_status, row, ["portal"], upd)

    @staticmethod
    def _next_pages(client, page: Page, html: str) -> list[str]:
        out: list[str] = []
        for n in range(2, page.max_pages + 1):
            url = page.next_url.format(n=n)
            if not page.next_url or f'"{url}"' not in html:
                break
            html = client.get(url).text
            out.append(html)
        return out

    # -- live tenders ---------------------------------------------------------
    def _other_refs(self, conn) -> dict[str, str]:
        """normalised reference -> tender id, for this corporation's tenders held from other sources."""
        if not self.corp.org_match:
            return {}
        rx = re.compile(self.corp.org_match)
        out = {}
        for t in conn.execute(select(db.tenders.c.tender_id, db.tenders.c.org, db.tenders.c.org_chain,
                                     db.tenders.c.ref_no).where(db.tenders.c.source != self.corp.key)):
            if t.ref_no and not weak_ref(t.ref_no) and (rx.search(t.org or "") or rx.search(t.org_chain or "")):
                out.setdefault(norm_ref(t.ref_no), t.tender_id)
        return out

    def _store_live(self, eng, ctx, client, rows: list[dict], complete: bool, counts: dict, opts: dict) -> None:
        from ..costs import emit_cost, tender_mode
        from .cppp import _supersede, change_events, diff_snapshots, fingerprint, snapshot_of, tender_stage
        from ..tender_class import simple_kind

        c = self.corp
        counts["listed"] = len(rows)
        rows = merge_rows(rows)
        counts["merged"] = counts["listed"] - len(rows)
        src = c.key
        self.meta_crawler().gazetteer(eng)  # loaded before any write transaction
        with eng.connect() as conn:
            prev = {r.tender_id: r for r in conn.execute(select(db.tenders).where(db.tenders.c.source == src))}
            last: dict[str, tuple[int, dict]] = {}
            for v in conn.execute(select(db.tender_versions.c.tender_id, db.tender_versions.c.version,
                                         db.tender_versions.c.snapshot).where(
                    db.tender_versions.c.tender_id.in_(select(db.tenders.c.tender_id).where(db.tenders.c.source == src)))):
                if v.tender_id not in last or v.version > last[v.tender_id][0]:
                    last[v.tender_id] = (v.version, db.loads(v.snapshot))
            others = self._other_refs(conn)
        observed = db.now_iso()
        max_pdfs = int(opts.get("max_pdfs", self.defaults.get("max_pdfs", 100)))
        seen: set[str] = set()
        nit_budget = max_pdfs
        for r in rows:
            r = {**r, **scrub({k: r[k] for k in ("title", "ref", "project") if r.get(k)})}
            tid = self.tid(r)
            other = None if weak_ref(r["ref"]) else others.get(norm_ref(r["ref"]))
            if other:
                counts["duplicates_other_source"] += 1
                if tid in prev and prev[tid].status == "live":
                    self._retire_duplicate(eng, tid, other)
                continue
            seen.add(tid)
            prow = prev.get(tid)
            pdetail = (db.loads(prow.detail, {}) or {}) if prow is not None and prow.detail else {}
            page: Page = r["_page"]
            project = r.get("project") or c.project or None
            ptext = project_text(c, r["ref"], r.get("project"))
            subj = resolve(self.cat, c, r["title"], ptext)
            stage, kind_label = tender_stage(r["title"])
            detail = {
                "work_description": " | ".join(filter(None, [r["title"], ptext, f"Tender No. {r['ref']}"])),
                "location": project, "project": project, "ref_no": r["ref"],
                "published_at": r.get("published_at"), "sale_from": r.get("sale_from"), "sale_to": r.get("sale_to"),
                "bid_submission_end_at": r.get("closing_at"), "bid_opening_at": r.get("opening_at"),
                "documents": r["docs"][:30],
                "corrigenda": [{"type": "Date" if re.search(r"(?i)extension|date", d["name"]) else "Other",
                                "title": d["name"]} for d in r["docs"] if _CORR_DOC.search(d["name"])],
                "metro_system": subj["system"], "metro_line_hint": subj["line"], "metro_project": subj["project"],
                "source_page": page.url, "source_label": c.label,
            }
            nit = pdetail.get("nit") or {}
            nit_doc = next((d for d in r["docs"] if _NIT_DOC.search(d["name"]) and
                            d["url"].lower().split("?")[0].endswith(".pdf")), None)
            if page.nit_pdf and nit_doc and (nit.get("url") != nit_doc["url"] or nit.get("error")) \
                    and not opts.get("no_pdfs"):
                if nit_budget > 0:
                    nit_budget -= 1
                    nit = self._read_nit(eng, client, nit_doc, counts) or nit
                else:
                    counts["nit_deferred"] += 1
            if nit:
                detail["nit"] = nit
                detail["period_days"] = nit.get("period_days")
                detail["approx_cost_inr"] = nit.get("approx_cost_inr")
                detail["emd"] = nit.get("emd")
            # these pages keep old notices (GMRC's from 2024, Pune Metro's from 2022): one whose closing day has
            # passed is listed, not open (05-Dec-2026: 123 of 142 rows); it stays in the store as closed
            status = "closed" if expired(r.get("closing_at"), observed) else "live"
            counts["expired_on_page"] += status == "closed"
            listing = {"title": r["title"], "ref_no": r["ref"], "published_at": r.get("published_at"),
                       "closing_at": r.get("closing_at"), "opening_at": r.get("opening_at"),
                       "org_chain": f"{c.org}||{project}" if project else c.org, "status": status}
            last_v = last.get(tid)
            snap = snapshot_of(listing, detail, last_v[1] if last_v else None)
            snap["approx_cost_inr"] = detail.get("approx_cost_inr")
            snap["documents"] = sorted(d["name"] for d in r["docs"])
            meta = self.meta_crawler().meta_row(eng, tid, r["title"], listing["org_chain"], detail, None, None)
            with eng.begin() as conn:
                values = dict(source=src, org=c.org, org_chain=listing["org_chain"], ref_no=r["ref"], title=r["title"],
                              published_at=r.get("published_at"), closing_at=r.get("closing_at"),
                              opening_at=r.get("opening_at"), status=status, last_seen_at=observed,
                              detail=db.dumps(detail))
                if prow is None:
                    counts["new_tenders"] += 1
                    db.upsert(conn, db.tenders, {"tender_id": tid, "first_seen_at": observed, "current_version": 0,
                                                 **values}, ["tender_id"], list(values))
                else:
                    conn.execute(db.tenders.update().where(db.tenders.c.tender_id == tid).values(**values))
                fp = fingerprint(snap)
                if last_v is None or fingerprint(last_v[1]) != fp:
                    version = (last_v[0] if last_v else 0) + 1
                    conn.execute(db.tender_versions.insert().values(
                        id=f"{tid}#{version}", tender_id=tid, version=version, observed_at=observed, fingerprint=fp,
                        snapshot=db.dumps(snap), fetch_id=r.get("_fetch_id")))
                    conn.execute(db.tenders.update().where(db.tenders.c.tender_id == tid).values(current_version=version))
                    counts["new_versions"] += 1
                changes = [ch for ch in diff_snapshots(last_v[1] if last_v else None, snap) if ch["field"] != "status"]
                for ev in change_events(tid, r["title"], changes, observed, list_label=c.label):
                    ev["title"] = ev["title"].replace(" — detected by crawl", f" — seen on the {c.label}")
                    emit_event(conn, ctx, item_type="tender", item_id=tid, source=src, source_url=page.url, **ev)
                for ev in listing_events(tid, r, detail, c.label, stage, kind_label):
                    emit_event(conn, ctx, item_type="tender", item_id=tid, source=src, source_url=page.url,
                               replace=True, **ev)
                _supersede(conn, tid, "bid_due_current", r.get("closing_at"))
                _supersede(conn, tid, "bid_opening_current", r.get("opening_at"))
                if nit.get("approx_cost_inr"):
                    amount = nit["approx_cost_inr"]
                    mode = tender_mode(r["title"], None)
                    emit_cost(conn, ctx, item_type="tender", item_id=tid, key=f"tender_estimate:{amount}",
                              cost_kind="tender_estimate", amount_inr=amount,
                              basis="epc_contract" if mode == "EPC" else "unknown", as_of_date=day(r.get("published_at")),
                              incl_gst=nit.get("incl_gst"), source=src, source_url=nit.get("url"),
                              evidence=f"NIT: {nit.get('approx_cost_text')}", confidence=0.9, extractor="rule",
                              raw_text=nit.get("approx_cost_text"),
                              data={"note": f"approximate cost of work stated in the NIT on the {c.label}",
                                    "contract_kind": simple_kind(r["title"], None), "mode": mode})
                db.upsert(conn, db.tender_meta, meta, ["tender_id"], [k for k in meta if k != "tender_id"])
        counts["kept"] = len(seen)
        if complete:
            self._delist(eng, ctx, prev, last, seen, observed, counts)

    def _read_nit(self, eng, client, doc: dict, counts: dict) -> dict | None:
        from .state_expressway_common import redact
        limit = int(self.defaults.get("pdf_max_bytes", 8_000_000))
        if doc.get("bytes") and doc["bytes"] > limit:
            counts["nit_errors"] += 1
            return {"url": doc["url"], "skipped": "too large"}
        try:
            f = client.get(doc["url"], ext="pdf")
        except (RobotsDisallowed, Blocked, FetchError) as exc:
            counts["nit_errors"] += 1
            return {"url": doc["url"], "error": str(exc)[:120]}
        if len(f.content) > limit or not f.content.startswith(b"%PDF"):
            counts["nit_errors"] += 1
            return {"url": doc["url"], "skipped": "not a PDF or too large"}
        try:
            text = pdf_text(f.content, int(self.defaults.get("pdf_pages", 3)))
        except Exception as exc:  # noqa: BLE001 - a broken PDF must not stop the corporation
            counts["nit_errors"] += 1
            return {"url": doc["url"], "error": f"pdf: {type(exc).__name__}"}
        clean, n = redact(text)
        counts["redacted_values"] += n
        if not clean.strip():
            counts["nit_errors"] += 1
            return {"url": doc["url"], "name": doc["name"], "skipped": "no text layer (scanned PDF)"}
        stored = client.store_content(str(f.url), clean.encode(), status=f.status, content_type="text/plain",
                                      ext="txt", compress=True, engine=eng)  # the cleaned text only, never the PDF
        counts["nit_read"] += 1
        return {"url": doc["url"], "name": doc["name"], "fetch_id": stored.id, **parse_nit(clean)}

    def _retire_duplicate(self, eng, tid: str, other: str) -> None:
        """A tender held here first and now from another source: kept as history, out of the export and linker."""
        with eng.begin() as conn:
            row = conn.execute(select(db.tenders.c.detail).where(db.tenders.c.tender_id == tid)).first()
            d = (db.loads(row.detail, {}) or {}) if row else {}
            d["duplicate_of"] = other
            conn.execute(db.tenders.update().where(db.tenders.c.tender_id == tid).values(
                status="not_listed", detail=db.dumps(d)))
            conn.execute(db.tender_meta.delete().where(db.tender_meta.c.tender_id == tid))

    def _delist(self, eng, ctx, prev, last, seen, observed, counts) -> None:
        from .cppp import fingerprint, tender_stage
        c = self.corp
        for tid, prow in prev.items():
            if prow.status != "live" or tid in seen:
                continue
            snap = {**(last.get(tid, (0, {}))[1] or {}), "status": "not_listed"}
            stage, _ = tender_stage(prow.title or "")
            with eng.begin() as conn:
                version = last.get(tid, (0, None))[0] + 1
                conn.execute(db.tender_versions.insert().values(
                    id=f"{tid}#{version}", tender_id=tid, version=version, observed_at=observed,
                    fingerprint=fingerprint(snap), snapshot=db.dumps(snap), fetch_id=None))
                conn.execute(db.tenders.update().where(db.tenders.c.tender_id == tid).values(
                    status="not_listed", current_version=version))
                counts["new_versions"] += 1
                emit_event(conn, ctx, item_type="tender", item_id=tid, event_type="tender_delisted",
                           key=observed[:10], stage="tender" if stage == "operations" else stage,
                           event_date=day(observed), date_kind="reported",
                           title=f"Tender no longer on the {c.label} live list (closed, awarded or withdrawn)",
                           source=c.key, source_url=c.live_url, evidence="status live -> not_listed",
                           confidence=0.7, extractor="diff", data={"old": "live", "new": "not_listed"})
            counts["delisted"] += 1

    # -- awards -----------------------------------------------------------------
    def _held_by_ref(self, conn) -> dict[str, list[str]]:
        rx = re.compile(self.corp.org_match) if self.corp.org_match else None
        out: dict[str, list[str]] = {}
        for t in conn.execute(select(db.tenders.c.tender_id, db.tenders.c.source, db.tenders.c.org,
                                     db.tenders.c.org_chain, db.tenders.c.ref_no)):
            if not t.ref_no or weak_ref(t.ref_no):
                continue
            if t.source == self.corp.key or (rx and (rx.search(t.org or "") or rx.search(t.org_chain or ""))):
                out.setdefault(norm_ref(t.ref_no), []).append(t.tender_id)
        return out

    def _store_awards(self, eng, ctx, page: Page, url: str, rows: list[dict], stored, counts: dict) -> None:
        from ..costs import emit_cost, tender_mode
        from . import metro_extract as mx
        from . import metro_store as ms
        c = self.corp
        rows = [{**r, **scrub({k: r[k] for k in ("title", "ref", "project") if r.get(k)})} for r in rows]
        lines = [ms.redact(r["row_text"]) or "" for r in rows]
        title = f"{c.name}: awarded tenders ({len(rows)} rows)"
        did, _ = ms.store_doc(eng, source=DOC_SOURCE, kind="corp_awards", key=url, url=url, title=title,
                              published_at=db.now_iso()[:10], body="\n".join(lines),
                              meta={"corp": c.key, "system": c.system, "rows": len(rows), "page": page.url},
                              fetch_id=stored.id, sha256=stored.sha256)
        with eng.connect() as conn:
            doc = conn.execute(select(ms.metro_documents).where(ms.metro_documents.c.id == did)).mappings().first()
            held = self._held_by_ref(conn)
        doc = dict(doc)
        body = doc["body"] or ""
        facts = []
        matched_events = []
        for r, quote in zip(rows, lines):
            counts["awards"] += 1
            project = r.get("project") or c.project or None
            subj = resolve(self.cat, c, r["title"], project_text(c, r["ref"], r.get("project")))
            subject = (f"line:{subj['line']}" if subj["line"] else
                       f"project:{subj['project']}" if subj["project"] else f"system:{subj['system']}")
            tids = [] if weak_ref(r["ref"]) else held.get(norm_ref(r["ref"]), [])
            value = {"contractor": r["contractor"], "amount_inr": r.get("value_inr"),
                     "number": round(r["value_inr"] / 1e7, 4) if r.get("value_inr") else None,
                     "basis": r.get("value_basis"),
                     "incl_gst": r.get("incl_gst"), "value_raw": r.get("value_raw"),
                     "value_note": None if r.get("value_inr") else "value not published on the awards page",
                     "date": r.get("award_date"), "date_kind": r.get("award_date_label"), "ref_no": r["ref"],
                     "text": r["title"][:300], "project": project, "tender_ids": tids or None,
                     "nit_date": r.get("nit_date"), "completion": r.get("completion"), "status": r.get("status")}
            verified = bool(quote) and mx.quote_in(quote, body)
            facts.append({"subject": subject, "field": "award", "value": value, "quote": quote,
                          "verified": verified, "as_of": r.get("award_date"), "mapping": subj["mapping"],
                          "confidence": 0.95 if r.get("award_date") else 0.85,
                          "name_as_written": (project or "")[:300] or None})
            for tid in tids:
                matched_events.append((tid, r, quote))
        with eng.begin() as conn:
            st = ms.replace_doc_facts(conn, doc, "rule", facts, ctx.run_id)
            conn.execute(ms.metro_documents.update().where(ms.metro_documents.c.id == did).values(
                rule_extracted_at=db.now_iso()))
            counts["award_facts"] += st["new"] + st["kept"]
            counts["award_facts_verified"] += sum(1 for f in facts if f["verified"])
            for tid, r, quote in matched_events:
                counts["awards_matched"] += 1
                when = r.get("award_date")
                val = f"; value {r['value_raw']}" + (" incl. GST" if r.get("incl_gst") else "") if r.get("value_inr") else ""
                emit_event(conn, ctx, item_type="tender", item_id=tid, event_type="contract_awarded",
                           key=f"{when}|{_slug(r['contractor'])[:40]}", stage="award", event_date=when,
                           date_kind="actual",
                           title=f"Awarded to {r['contractor']}" + (f" ({(r.get('award_date_label') or 'award date').lower()} "
                                                                     f"{fmt(when)})" if when else "") + val,
                           source=c.key, source_url=url, evidence=quote, confidence=0.95, extractor="rule",
                           data={"contractor": r["contractor"], "amount_inr": r.get("value_inr"),
                                 "incl_gst": r.get("incl_gst"), "ref_no": r["ref"], "page": url})
                if r.get("value_inr"):
                    mode = tender_mode(r["title"], None)
                    emit_cost(conn, ctx, item_type="tender", item_id=tid, key=f"awarded_bid:{r['value_inr']}",
                              cost_kind="awarded_bid", amount_inr=r["value_inr"],
                              basis="epc_contract" if mode == "EPC" else "unknown", as_of_date=when,
                              incl_gst=r.get("incl_gst"), source=c.key, source_url=url, evidence=quote,
                              confidence=0.95, extractor="rule", raw_text=r.get("value_raw"),
                              data={"contractor": r["contractor"], "note": f"awarded value on the {c.label}"})


def listing_events(tid: str, r: dict, detail: dict, label: str, stage: str, kind: str) -> list[dict]:
    """Planned dates and publication from a corporation's live-tenders row (and its NIT)."""
    stage = "tender" if stage == "operations" else stage
    out = []
    cost = detail.get("approx_cost_inr")
    cost_txt = f"; approx. cost ₹{cost / 1e7:,.2f} cr" if cost else ""
    pub = r.get("published_at")
    if pub:
        sale = f"; documents on sale {fmt(r.get('sale_from'))} to {fmt(r.get('sale_to'))}" if r.get("sale_to") else ""
        out.append(dict(event_type="nit_published", key=day(pub), stage=stage, event_date=pub, date_kind="actual",
                        title=f"Tender published on the {label}: {kind} ({r['ref']}){cost_txt}",
                        evidence=f"{label} live tenders row{sale}", confidence=0.95, extractor="rule",
                        data={"ref_no": r["ref"], "approx_cost_inr": cost, "period_days": detail.get("period_days")}))
    if r.get("closing_at"):
        out.append(dict(event_type="bid_due_current", key=day(r["closing_at"]), stage=stage,
                        event_date=r["closing_at"], date_kind="planned",
                        title=f"Bid submission closes ({kind}) — current date",
                        evidence=f"{label} live tenders row → Submission Date", confidence=0.95, extractor="rule"))
    if r.get("opening_at"):
        out.append(dict(event_type="bid_opening_current", key=day(r["opening_at"]), stage=stage,
                        event_date=r["opening_at"], date_kind="planned", title=f"Bid opening ({kind}) — current date",
                        evidence=f"{label} live tenders row → Opening Date", confidence=0.9, extractor="rule"))
    if detail.get("period_days"):
        nit = detail.get("nit") or {}
        out.append(dict(event_type="period_of_work", key=str(detail["period_days"]),
                        stage="construction" if kind == "civil works" else stage, event_date=None, date_kind="planned",
                        title=f"Planned period of work ({kind}): {nit.get('period_text') or str(detail['period_days']) + ' days'}",
                        evidence=f"NIT → {nit.get('period_text')}", confidence=0.85, extractor="rule"))
    return out


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------

def crawl(eng, opts: dict | None = None, *, log=print, config_path: Path | None = None, transport=None,
          sleep=time.sleep, respect_robots: bool = True, rules=None, cat=None) -> dict:
    """Every enabled corporation (or opts["corps"]); returns {status, detail, corps: {key: result}}."""
    from ..pipeline import finish_run, start_run
    from . import metro_store as ms

    opts = opts or {}
    cfg = load_config(config_path)
    wanted = opts.get("corps") or [k for k, c in cfg.corps.items() if c.enabled]
    unknown = [k for k in wanted if k not in cfg.corps]
    if unknown:
        raise KeyError(f"unknown corporation(s) {unknown}; known: {', '.join(cfg.corps)}")
    run_id = start_run(eng, "metro_corp_tenders")
    ctx = CrawlContext(run_id=run_id, engine=eng, projects=[], log=log)
    results: dict[str, dict] = {}
    for k in wanted:
        corp = cfg.corps[k]
        if not corp.enabled:
            results[k] = {"status": "skipped", "detail": f"disabled in config ({corp.status}): {corp.note}"}
            continue
        try:
            res = CorpCrawler(corp, cfg.defaults, transport=transport, sleep=sleep, respect_robots=respect_robots,
                              rules=rules, cat=cat).run(eng, ctx, opts)
            results[k] = {"status": res.status, "detail": res.detail, "counts": res.counts, "reason": res.reason}
        except Exception as exc:  # noqa: BLE001 - one broken corporation must not stop the others
            results[k] = {"status": "error", "detail": f"{type(exc).__name__}: {exc}"}
        log(f"[{k}] -> {results[k]['status']}: {results[k]['detail']}")
    ran = [r for r in results.values() if r["status"] != "skipped"]
    ok = [r for r in ran if r["status"] == "works"]
    status = "works" if ran and len(ok) == len(ran) else ("partial" if any(
        r["status"] in ("works", "partial") for r in ran) else "unreachable")
    detail = "; ".join(f"{k}: {r['status']}" for k, r in results.items())
    ms.set_status(eng, DOC_SOURCE, status, detail)
    finish_run(eng, run_id, {"corps": results})
    return {"status": status, "detail": detail, "corps": results, "new_events": len(ctx.new_events)}
