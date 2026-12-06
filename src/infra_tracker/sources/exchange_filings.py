"""Contractors' stock-exchange disclosures (SEBI LODR regulation 30): L1, Letter of Award / Acceptance, appointed date,
termination - read from each company's OWN investor-relations page (config/contractors.toml).

Why the company sites: BSE's announcement API (api.bseindia.com) refuses this client (HTTP 403 for User-Agent
infra-tracker/0.1; we never retry with other headers) and NSE's terms of use prohibit "any systematic or automated
data collection activities (including scraping, data mining, data extraction and data harvesting)". The companies
host the same PDFs under the same LODR duty (regulation 46 asks them to keep these disclosures on their website).
Verdicts per route and company: docs/research/award-sources.md.

Listing adapters (`adapter` in the config):
  html       any page whose entries are a PDF link inside a block with the title (li / tr / Elementor section /
             accordion link); the entry's own words (title, date shown on the page, a <time datetime>) are kept
  kec_json   KEC: the entries are a JSON object embedded in the page (`var data = {"2026": [...]}`)
  rvnl_api   RVNL: the page's own public JSON calls (getYearGeneralDisclosures / getGeneralDisclosures); the
             uploader names in the JSON are dropped before anything is stored
Listing pages are cleaned of phone numbers and e-mail addresses before they are written to the raw store. Filing
PDFs are kept as published in the raw store (the evidence); their extracted text is stored only after phone
numbers, e-mails and signatory lines (names of company secretaries, membership numbers, DINs) are cut out.

Extraction: rules first - the SEBI "Annexure I" table (name of the awarding entity, nature of the order, time
period, broad consideration) and the letter's own sentences ("declared as the Lowest Bidder (L-1)" -> bid_l1, never
an award; "received Letter of Acceptance" -> award; "Appointed Date" -> appointed_date; "termination" ->
termination). The model (llm.py: headless Claude Code by default, the paid API only with TRACKER_LLM_BACKEND=api;
cached in llm_cache) reads only filings the rules could not settle, within a call cap (daily 20 `claude -p` runs, 3 at
a time, none started after 20 minutes; with the API a dollar budget: daily $0.50, one-time backfill of 24 months
$3). Every figure and date kept must occur in a
quote that is in the stored text; the event date is the date the text states ("received on ...", "today"), else the
letter's own date, else the date the company's listing shows for it; an item with no such date stays unpublished.
"""

from __future__ import annotations

import io
import json
import logging
import re
import tomllib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from sqlalchemy import select

from .. import config, db
from ..costs import gst_flag
from ..dates import find_dates
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from ..money import parse_amounts
from ..names import redact_people
from . import award_store as S
from .award_link import Index, km_ranges, nh_in_text, package_numbers, states_in

SOURCE = "exchange_filing"
CONFIG_FILE = config.REPO_ROOT / "config" / "contractors.toml"
PROMPT_VERSION = "award-filing-2026-11-25.1"
MAX_PDFS_DAILY = 15  # per company per run (new entries only)
MAX_TEXT = 12000

logging.getLogger("pypdf").setLevel(logging.ERROR)


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

@dataclass
class Company:
    key: str
    name: str
    site: str = ""
    listing_urls: list[str] = field(default_factory=list)
    adapter: str = "html"
    enabled: bool = True
    pdfs: bool = True  # False: robots.txt (or the site) does not let us read the PDFs; titles only
    title_filter: str = "orders"  # orders: only titles that look like order / L1 / LoA filings; all: every entry
    sectors: list[str] = field(default_factory=list)
    nse: str = ""
    bse: str = ""
    verdict: str = ""
    notes: str = ""


def load_companies(path: Path | None = None) -> list[Company]:
    with open(path or CONFIG_FILE, "rb") as fh:
        raw = tomllib.load(fh)
    out = []
    for c in raw.get("company", []):
        known = {k: v for k, v in c.items() if k in Company.__dataclass_fields__}
        out.append(Company(**known))
    return out


# ---------------------------------------------------------------------------
# listing adapters
# ---------------------------------------------------------------------------

@dataclass
class Entry:
    url: str
    title: str
    text: str  # the entry's own words on the listing page (title + date shown), as stored
    date: str | None  # ISO date the listing shows (when it shows one)
    listing_url: str


_BUTTON = re.compile(r"\b(?:read\s+more|download|view|click\s+here|pdf|new)\b", re.I)


_DMY_DASH = re.compile(r"(?<!\d)(\d{1,2})-(\d{1,2})-(20\d{2})(?!\d)")


def dates_in(text: str) -> list[tuple[str, int, int]]:
    """dates.find_dates plus dd-mm-yyyy (the form many listing pages use)."""
    out = [d for d in find_dates(text or "") if len(d[0]) == 10]
    for m in _DMY_DASH.finditer(text or ""):
        try:
            iso = date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        except ValueError:
            continue
        if not any(s <= m.start() < e for _, s, e in out):
            out.append((iso, m.start(), m.end()))
    return sorted(out, key=lambda d: d[1])


def _entry_date(text: str) -> str | None:
    ds = dates_in(text)
    return ds[0][0] if ds else None


def parse_html_listing(html: str, base_url: str) -> list[Entry]:
    """Every PDF link with the words of the smallest page block that holds it and no other PDF link."""
    from selectolax.lexbor import LexborHTMLParser

    tree = LexborHTMLParser(html)
    anchors = [a for a in tree.css("a[href]") if re.search(r"\.pdf(?:$|[?#])", a.attributes.get("href") or "", re.I)]
    out, seen = [], set()
    for a in anchors:
        href = urljoin(base_url, (a.attributes.get("href") or "").strip())
        if href in seen:
            continue
        seen.add(href)
        block = a
        node = a.parent
        while node is not None and node.tag not in ("body", "html"):
            n_pdf = sum(1 for x in node.css("a[href]") if re.search(r"\.pdf(?:$|[?#])", x.attributes.get("href") or "", re.I))
            if n_pdf > 1:
                break
            block = node
            if node.tag in ("li", "tr", "section", "article"):
                break
            node = node.parent
        words = " ".join(block.text(separator=" ").split())
        times = [t.attributes.get("datetime") for t in block.css("time[datetime]") if t.attributes.get("datetime")]
        title = " ".join(_BUTTON.sub(" ", words).split()) or (a.attributes.get("title") or "").strip()
        if not title:
            title = Path(urlsplit(href).path).name
        text = words + (" " + " ".join(f"datetime={t[:10]}" for t in times) if times else "")
        d = _entry_date(words) or next((t[:10] for t in times if re.match(r"\d{4}-\d{2}-\d{2}", t)), None)
        out.append(Entry(href, title[:500], S.redact(text)[:1200], d, base_url))
    return out


def parse_kec(html: str, base_url: str) -> list[Entry]:
    m = re.search(r"var\s+data\s*=\s*(\{\s*\"\d{4}\".*?\});", html, re.S)
    if not m:
        return []
    data = json.loads(m.group(1))
    out = []
    for _, rows in data.items():
        for r in rows or []:
            link = r.get("link") or r.get("stockExchangeFiles")
            if not link:
                continue
            title = " ".join((r.get("title") or "").split())
            d = (r.get("publishDate") or "")[:10] or None
            out.append(Entry(urljoin(base_url, link), title, S.redact(f"{title} publishDate={d}"), d, base_url))
    return out


RVNL_API = "https://rvnl.org/RVNL_cms/frontend/"
RVNL_PDF = "https://rvnl.org/RVNL_cms/uploads/boardmeeting/"
_RVNL_KEEP = ("id", "year", "title", "file", "type", "created_on", "lang")


def scrub_rvnl(payload) -> list[dict]:
    """RVNL's JSON minus who uploaded / edited each entry (created_by / modified_by carry staff names)."""
    return [{k: r.get(k) for k in _RVNL_KEEP} for r in (payload or []) if isinstance(r, dict)]


def parse_rvnl(rows: list[dict], listing_url: str) -> list[Entry]:
    out = []
    for r in rows:
        if not r.get("file"):
            continue
        title = " ".join((r.get("title") or "").split())
        d = (r.get("created_on") or "")[:10] or None  # upload time; the letter's own date is preferred later
        out.append(Entry(RVNL_PDF + r["file"], title, S.redact(f"{title} created_on={d}"), d, listing_url))
    return out


def _store_clean(client: PoliteClient, url: str, text: str, ctype: str):
    return client.store_content(url, text.encode("utf-8"), content_type=ctype)


def fetch_listing(client: PoliteClient, store_client: PoliteClient, c: Company, *, months: int) -> list[Entry]:
    """The company's listing entries (fetched without storing, cleaned, then stored)."""
    out: list[Entry] = []
    if c.adapter == "rvnl_api":
        years = json.loads(client.get(RVNL_API + "getYearGeneralDisclosures/en").text)
        fys = [y.get("year") if isinstance(y, dict) else str(y) for y in years or []]
        fys = [y for y in fys if y][: max(1, (months + 11) // 12 + 1)]
        for fy in fys:
            url = RVNL_API + f"getGeneralDisclosures/en/{fy}"
            rows = scrub_rvnl(json.loads(client.get(url).text))
            _store_clean(store_client, url, json.dumps(rows, ensure_ascii=False), "application/json")
            out += parse_rvnl(rows, c.listing_urls[0] if c.listing_urls else url)
        return out
    for url in c.listing_urls:
        f = client.get(url)
        html = S.redact(f.text)
        _store_clean(store_client, url, html, "text/html")
        out += parse_kec(html, url) if c.adapter == "kec_json" else parse_html_listing(html, url)
    return out


ORDER_TITLE = re.compile(r"\bL\s?-?\s?1\b|lowest\s+bid|letter\s+of\s+(?:award|acceptance|intent)|\bLo[AI]s?\b|"
                         r"notification\s+of\s+award|\baward|\border|contract|appointed\s+date|terminat|foreclos|"
                         r"bagging|work\s+order|concession\s+agreement|new\s+project|project\s+win|emerges?\s+as|"
                         r"declared\s+as|regulation\s+30\b(?!.*(?:trading|board\s+meeting|result|newspaper))", re.I)
SKIP_TITLE = re.compile(r"credit\s+rating|rating|trading\s+window|board\s+meeting|financial\s+results?|\bresults?\b|"
                        r"newspaper|investor|analyst|con(?:ference)?\s*call|earnings|transcript|presentation|\bAGM\b|"
                        r"annual\s+(?:general|report)|shareholding|dividend|\bESOP|allotment|record\s+date|postal\s+ballot|"
                        r"book\s+closure|insider|\bKMP\b|auditor|resignation|appointment\s+of\s+(?:director|auditor|"
                        r"company\s+secretary|cfo|ceo|independent)|esg|commercial\s+paper|\bCPs?\b|redemption|NCD|"
                        r"debenture|subsidiar|scrutini[sz]er|voting|loss\s+of\s+share|duplicate\s+share|"
                        r"monitoring\s+agency|deviation|statement\s+of|closure\s+of|intimation\s+of\s+cut|"
                        r"related\s+party|tax|gst\s+demand|penalty|cyber", re.I)


def wanted(e: Entry, c: Company) -> bool:
    t = e.title or ""
    if SKIP_TITLE.search(t) and not re.search(r"\bL\s?-?1\b|letter\s+of\s+(?:award|acceptance)|\bLoA\b|appointed\s+date|"
                                             r"terminat|order", t, re.I):
        return False
    return c.title_filter == "all" or bool(ORDER_TITLE.search(t))


def _url_year(url: str) -> int | None:
    m = re.search(r"/(20\d{2})[/-](?:\d{2})/", url) or re.search(r"(?<!\d)\d{2}[._-]?\d{2}[._-]?(20\d{2})(?!\d)", url)
    return int(m.group(1)) if m else None


def _upload_date(url: str) -> str | None:
    """Welspun's file names carry the upload time as a Unix timestamp (cd_<10 digits>.pdf): for windowing only."""
    ts = re.search(r"cd_(1[6-9]\d{8})\.pdf", url)
    if not ts:
        return None
    from datetime import datetime, timezone
    return datetime.fromtimestamp(int(ts.group(1)), timezone.utc).date().isoformat()


def in_window(e: Entry, since: str) -> bool:
    up = _upload_date(e.url)
    if up:
        return up >= since
    if e.date:
        return e.date >= since
    y = _url_year(e.url)
    return y is None or y >= int(since[:4])


def window_entries(entries: list[Entry], since: str) -> list[Entry]:
    """Entries in the window. An undated entry counts only while its listing (newest first) has not yet shown two
    dated entries older than the window - so a page without dates on old rows does not pull in years of filings."""
    out, older = [], defaultdict(int)
    for e in entries:
        wd = _upload_date(e.url) or e.date
        if wd:
            if wd >= since:
                out.append(e)
            else:
                older[e.listing_url] += 1
            continue
        if older[e.listing_url] < 2 and in_window(e, since):
            out.append(e)
    return out


# ---------------------------------------------------------------------------
# filing text
# ---------------------------------------------------------------------------

_DESIG = (r"(?:company\s+secretary|compliance\s+officer|chief\s+financial\s+officer|\bcfo\b|managing\s+director|"
          r"whole[\s-]?time\s+director|joint\s+managing\s+director|executive\s+director|director|authori[sz]ed\s+signatory|"
          r"vice\s+president|general\s+manager|chairman|chief\s+executive|\bceo\b|head\s*[-–]?\s*legal|"
          r"group\s+company\s+secretary|deputy\s+company\s+secretary|assistant\s+company\s+secretary)")
_NAME_LINE = re.compile(r"^\s*\(?\s*(?:(?:Mr|Ms|Mrs|Shri|Smt|Dr|CS|CA)\.?\s+)?[A-Z][A-Za-z.']+(?:\s+[A-Z][A-Za-z.']*){0,4}"
                        r"\s*\)?\s*,?\s*$")
_MEMBERSHIP = re.compile(r"(?:ICSI\s+)?(?:M(?:embership)?\.?\s*No\.?|Mem\.?\s*No\.?)\s*[:.\-]?\s*(?:[AF]CS\s*[-:]?\s*)?\d{3,6}|"
                         r"\b[AF]CS\s*[-:]?\s*\d{3,6}\b|\bDIN\s*[:.\-]?\s*\d{8}\b", re.I)
_HONORIFIC = re.compile(r"\b(?:Mr|Ms|Mrs|Shri|Smt)\.?\s+(?:[A-Z][a-z]+\.?\s*|[A-Z]\.?\s*){1,4}")


def redact_filing(text: str) -> str:
    """Phone numbers / e-mails (S.redact), plus signatories: a name line just before a designation line, a name in
    front of a designation on one line, honorific + name, ICSI membership numbers and DINs."""
    t = S.redact(text or "") or ""
    lines = t.splitlines()
    drop = set()
    for i, l in enumerate(lines):
        if re.search(_DESIG, l, re.I) and len(l) < 120:
            for j in (i - 1, i - 2):
                if j >= 0 and _NAME_LINE.match(lines[j] or "") and not re.search(r"limited|ltd|private|infra|"
                                                                                 r"construct|engineer|for\b", lines[j], re.I):
                    drop.add(j)
                    break
            m = re.match(rf"^\s*\(?([A-Z][A-Za-z.']+(?:\s+[A-Z][A-Za-z.']*){{1,4}})\)?\s*[,\-–]\s*(?={_DESIG})", l, re.I)
            if m and not re.search(r"limited|ltd", m.group(1), re.I):
                lines[i] = l[m.end():]
    out = "\n".join(l for i, l in enumerate(lines) if i not in drop)
    out = _MEMBERSHIP.sub("", out)
    return withhold_partners(_HONORIFIC.sub("", out))


_MS_PARTY = re.compile(r"(?<![A-Za-z])M/[sS]\.?[ \t]+([A-Z][^,;:]{1,90})")  # a name may wrap over a line
_MS_CUT = re.compile(r"\s+(?:for|and|in|as|has|have|is|are|was|were|vide|through|with|being|towards|by|on|at|from|to)\b")


def withhold_partners(text: str) -> str:
    """A party a filing names after "M/s" that may be an individual (a proprietor as joint-venture partner or
    sub-contractor) is replaced by the constant marker. Deliberately narrow: the words up to the next comma / line
    end must carry no company word at all (names.classify), so a company is never touched."""
    from .. import names

    def rep(m):
        whole = " ".join(m.group(1).split())
        if names.classify(whole) != "individual" or names._COMPANY.search(whole) or re.search(
                r"(?i)\b(?:firm|company|llp|partnership|spv|consortium|joint\s+venture)\b", text[m.end():m.end() + 60]):
            return m.group(0)
        cand = _MS_CUT.split(m.group(1), maxsplit=1)[0].strip()
        if "\n" in cand:
            return m.group(0)
        if names.classify(cand) != "individual" or names.sweep_key(cand) is None:
            return m.group(0)
        return m.group(0).replace(cand, names.MARKER, 1).replace("M/s " + names.MARKER, names.MARKER).replace(
            "M/s. " + names.MARKER, names.MARKER)
    return _MS_PARTY.sub(rep, text or "")


def filing_text(content: bytes) -> tuple[str, int, dict]:
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(content))
    text = "\n".join((p.extract_text() or "") for p in r.pages)
    meta = {}
    try:
        md = r.metadata or {}
        for k in ("/CreationDate", "/ModDate"):
            v = md.get(k)
            if v and re.match(r"D:(\d{8})", str(v)):
                meta[k.strip("/").lower()] = re.sub(r"D:(\d{4})(\d{2})(\d{2}).*", r"\1-\2-\3", str(v))
    except Exception:  # noqa: BLE001 - metadata is optional
        pass
    return text, len(r.pages), meta


# ---------------------------------------------------------------------------
# rules
# ---------------------------------------------------------------------------

def fz(phrase: str) -> str:
    """A regex for a phrase that tolerates the stray spaces PDF text puts inside words ('Le tter', 'Oblig ations');
    a word ending in '(s)' takes an optional plural s."""
    out = []
    for w in phrase.split():
        plural = w.endswith("(s)")
        w = w[:-3] if plural else w
        out.append(r"\s?".join(re.escape(ch) for ch in w) + (r"s?" if plural else ""))
    return r"\s+".join(out)


L1 = re.compile(rf"{fz('lowest bidder')}|\bL\s?-\s?1\b|\bL1\b|{fz('lowest bid')}|{fz('emerged as')}\s+(?:the\s+)?L|"
                rf"{fz('lowest')}\s+\(?L", re.I)
LOA = re.compile(rf"{fz('letter(s) of acceptance')}|{fz('letter(s) of award')}|{fz('letter(s) of intent')}|"
                 rf"{fz('notification of award')}|\bLo\s?[AI]\b|{fz('work order')}|{fz('letter of contract acceptance')}|"
                 rf"{fz('has been awarded')}|{fz('awarded the')}\s+(?:contract|project|work)", re.I)
RECEIVED = re.compile(rf"(?:{fz('received')}|{fz('receipt of')}|{fz('issued')}|{fz('has been awarded')}|{fz('accepted')})"
                      rf"[^.]{{0,80}}?(?:{LOA.pattern})|(?:{LOA.pattern})[^.]{{0,60}}?(?:{fz('received')}|{fz('issued')})",
                      re.I)
APPOINTED = re.compile(rf"{fz('appointed date')}", re.I)
SIGNED = re.compile(rf"{fz('execution of')}\s+(?:the\s+)?(?:{fz('concession agreement')}|{fz('contract agreement')}|"
                    rf"{fz('agreement')})|{fz('signing of')}\s+(?:the\s+)?(?:\w+\s+)?{fz('agreement')}|"
                    rf"(?:{fz('concession agreement')}|{fz('contract agreement')})\s+(?:\w+\s+){{0,3}}{fz('signed')}", re.I)
TERMINATION_BODY = re.compile(rf"{fz('notice of termination')}|{fz('terminated the')}\s+(?:\w+\s+)?(?:contract|agreement|"
                              rf"concession|LoA)|{fz('termination of')}\s+(?:the\s+)?(?:\w+\s+){{0,2}}(?:contract|agreement|"
                              rf"concession|LoA|letter)|{fz('foreclos')}\w*\s+(?:of\s+)?(?:the\s+)?(?:contract|agreement)|"
                              rf"(?:contract|agreement|LoA)\s+(?:\w+\s+){{0,3}}(?:has\s+been|was|stands)\s+{fz('terminated')}",
                              re.I)
TERMINATION = re.compile(rf"{fz('terminat')}\w*|{fz('foreclos')}\w*|{fz('withdrawal of')}\s+(?:the\s+)?(?:letter|LoA)|"
                         rf"{fz('cancell')}\w*\s+of\s+(?:the\s+)?(?:letter|LoA|contract|agreement)", re.I)


def classify(text: str, title: str = "") -> str | None:
    """bid_l1 | award | appointed_date | termination | None. The subject line (or the listing title) decides when it
    names the event; else the body. 'declared L1' / 'lowest bidder' is a bid_l1 unless the letter says an LoA was
    received."""
    head = " ".join(f"{title} {_subject(text) or ''}".split()) or " ".join((text or "")[:600].split())
    body = " ".join((text or "")[:6000].split())
    if TERMINATION.search(head):
        return "termination"
    if APPOINTED.search(head):
        return "appointed_date"
    if LOA.search(head) and not L1.search(head):
        return "award"
    if L1.search(head):
        return "award" if RECEIVED.search(body) else "bid_l1"
    if RECEIVED.search(body):
        return "award"
    if L1.search(body):
        return "bid_l1"
    if SIGNED.search(head):
        return "award"  # contract / concession agreement signed (the award stage)
    if APPOINTED.search(body):
        return "appointed_date"
    if TERMINATION_BODY.search(body):
        return "termination"
    if LOA.search(body) or SIGNED.search(body):
        return "award"
    return None


def _subject(text: str) -> str | None:
    m = re.search(r"\b(?:Sub(?:ject)?|Re)\s*[:.\-]\s*(.{5,300}?)(?:\n\s*\n|\bDear\b|\bSir\b|\bMadam\b|\bPursuant\b|$)",
                  text or "", re.I | re.S)
    return " ".join(m.group(1).split()) if m else None


_ANNEX = [
    ("agency", r"name\s+of\s+the\s+entity\s+awarding\s+the\s+(?:order|contract)\S*(?:\s*/\s*(?:order|contract)\S*)?"),
    ("terms", r"significant\s+terms\s+and\s+conditions"),
    ("domestic", r"whether\s+(?:order|contract)\S*\s*(?:/\s*\S+\s*)?(?:have\s+been\s+)?awarded\s+by\s+domestic"),
    ("nature", r"nature\s+of\s+(?:the\s+)?(?:order|contract)\S*(?:\s*/\s*(?:order|contract)\S*)?"),
    ("domestic2", r"whether\s+domestic\s+or\s+international"),
    ("period", r"time\s+period\s+(?:by\s+)?(?:which|within\s+which)\s+the\s+(?:order|contract)"),
    ("value", r"broad\s+consideration\s+or\s+size"),
    ("promoter", r"whether\s+the\s+promoter"),
    ("rpt", r"whether\s+the\s+(?:order|contract)\S*\s*(?:/\s*\S+\s*)?would\s+fall\s+within\s+related"),
]


def annexure(text: str) -> dict[str, str]:
    """The SEBI Annexure I table (master circular): field -> its cell text (in the stored text's own words)."""
    t = text or ""
    hits = []
    for key, pat in _ANNEX:
        m = re.search(fz_loose(pat), t, re.I)
        if m:
            hits.append((m.start(), m.end(), key))
    hits.sort()
    out = {}
    for i, (s, e, key) in enumerate(hits):
        end = hits[i + 1][0] if i + 1 < len(hits) else min(len(t), e + 900)
        cell = t[e:end]
        cell = re.sub(r"^[\s:.\-–]*(?:awarded\b)?[\s:.\-–]*", "", cell, flags=re.I)
        cell = re.sub(r"(?:\n\s*)?\d{1,2}\s*$", "", cell.strip())  # the next row's serial number
        out[key] = cell.strip()
    return out


def fz_loose(pat: str) -> str:
    """Let a pattern's literal spaces match line breaks too (table cells wrap)."""
    return pat.replace(r"\s+", r"\s+")


_AGENCIES = [
    ("NHAI", re.compile(rf"{fz('national highways authority of india')}|\bNHAI\b", re.I)),
    ("NHIDCL", re.compile(rf"{fz('national highways and infrastructure development')}|\bNHIDCL\b", re.I)),
    ("MoRTH", re.compile(rf"{fz('ministry of road transport')}|\bMoRT\s?&?\s?H\b|{fz('national highway')}s?\s+(?:circle|division|wing)", re.I)),
    ("NHSRCL", re.compile(rf"{fz('national high speed rail')}|\bNHSRCL\b", re.I)),
    ("NCRTC", re.compile(rf"{fz('national capital region transport')}|\bNCRTC\b", re.I)),
    ("DFCCIL", re.compile(rf"{fz('dedicated freight corridor')}|\bDFCCIL\b", re.I)),
    ("RVNL", re.compile(rf"{fz('rail vikas nigam')}|\bRVNL\b", re.I)),
    ("IRCON", re.compile(rf"\bIRCON\b", re.I)),
    ("metro", re.compile(r"metro\s*(?:rail)?\s*(?:corporation|ltd|limited)|\bMMRDA\b|\bMMRCL\b|\bMahaMetro\b|\bDMRC\b|"
                         r"\bBMRCL\b|\bCMRL\b|\bUPMRC\b|\bGMRC\b|\bKMRL\b|\bMPMRCL\b|\bRMRC\b|\bPMRDA\b|\bJMRC\b", re.I)),
    ("rail", re.compile(r"(?:central|western|eastern|northern|southern|north\s+\w+|south\s+\w+|east\s+\w+|west\s+\w+)\s+"
                        r"railway|indian\s+railways?|konkan\s+railway|railway\s+board|\bRLDA\b|\bCORE\b|"
                        r"central\s+organisation\s+for\s+railway", re.I)),
    ("MSRDC", re.compile(r"maharashtra\s+state\s+road\s+development|\bMSRDC\b|maharashtra\s+state\s+infrastructure\s+development|"
                         r"\bMSIDC\b", re.I)),
    ("UPEIDA", re.compile(r"uttar\s+pradesh\s+expressways?\s+industrial|\bUPEIDA\b", re.I)),
    ("HSIIDC", re.compile(r"\bHSIIDC\b|haryana\s+state\s+industrial", re.I)),
    ("state_road", re.compile(r"public\s+works\s+department|\bPWD\b|road\s+development\s+corporation|\bRDC\b|"
                              r"state\s+highways?\s+authority|road\s+infrastructure|expressway\s+(?:authority|"
                              r"corporation)|\bMPRDC\b|\bGSRDC\b|\bKRDCL\b|\bAPRDC\b|\bTSRDC\b|\bBSRDCL\b|"
                              r"rajya\s+pul\s+nirman", re.I)),
]
REGISTRY_AGENCIES = {"NHAI": ("NHAI",), "NHIDCL": ("NHIDCL",), "MoRTH": ("MoRTH", "NHAI", "NHIDCL"),
                     "NHSRCL": ("hsr",), "NCRTC": ("rrts",), "DFCCIL": ("dfc",), "RVNL": ("rail",), "IRCON": ("rail",),
                     "metro": ("metro", "rrts"), "rail": ("rail", "dfc", "hsr"), "MSRDC": ("MSRDC",),
                     "UPEIDA": ("UPEIDA",), "HSIIDC": ("HSIIDC",)}


def agency_of(s: str | None) -> str | None:
    for key, rx in _AGENCIES:
        if rx.search(s or ""):
            return key
    return None


_MODE = [("HAM", re.compile(rf"{fz('hybrid annuity')}|\bHAM\b", re.I)),
         ("TOT", re.compile(rf"{fz('toll operate transfer')}|\bTOT\b", re.I)),
         ("BOT", re.compile(rf"{fz('build operate')}|\bBOT\b|\bDBFOT\b", re.I)),
         ("EPC", re.compile(rf"{fz('engineering procurement')}|{fz('engineering, procurement')}|\bEPC\b", re.I)),
         ("Item Rate", re.compile(rf"{fz('item rate')}|{fz('percentage rate')}", re.I))]


def mode_of(s: str | None) -> str | None:
    for key, rx in _MODE:
        if rx.search(s or ""):
            return key
    return None


_VALUE_CUE = re.compile(rf"price|{fz('cost')}|value|consideration|{fz('size of')}|amount|worth|quoted|accepted|"
                        rf"{fz('bid project')}", re.I)


def _norm(s: str) -> str:
    return " ".join((s or "").split()).lower()


def _value(text: str, ann: dict) -> dict | None:
    """The order value: Annexure 'Broad consideration' first, else the first crore figure next to a value cue."""
    for src in ([ann.get("value")] if ann.get("value") else []) + [text]:
        for a in parse_amounts(src, min_rupees=1e6):
            ctx = src[max(0, a["start"] - 160): a["end"] + 80]
            if src is text and not _VALUE_CUE.search(ctx):
                continue
            quote = " ".join(src[max(0, a["start"] - 120): a["end"] + 40].split())
            basis = ("bid_project_cost" if re.search(rf"{fz('bid project cost')}|\bBPC\b", ctx, re.I) else
                     "bid" if re.search(rf"{fz('quoted')}|{fz('bid price')}|\bL\s?-?1\b|{fz('lowest')}", ctx, re.I) else
                     "loa" if re.search(rf"{fz('accepted')}|{fz('awarded')}|\bLoA\b|{fz('contract price')}|"
                                        rf"{fz('contract value')}", ctx, re.I) else None)
            return {"value_cr": round(a["amount_inr"] / 1e7, 2), "quote": quote, "basis": basis,
                    "incl_gst": gst_flag(ctx), "raw": a["raw"]}
    return None


def _duration(ann: dict, text: str) -> float | None:
    src = ann.get("period") or ""
    m = re.search(r"(\d{1,3}(?:\.\d)?)\s*(months?|days?|years?)", src, re.I) or \
        re.search(r"(?:period|within|completion)\D{0,40}?(\d{1,3})\s*(months?|days?|years?)", text or "", re.I)
    if not m:
        return None
    n = float(m.group(1))
    unit = m.group(2).lower()
    return round(n / 30.4, 1) if unit.startswith("day") else n * 12 if unit.startswith("year") else n


_REF_TOKEN = re.compile(r"(?:Ref\.?\s*(?:No\.?)?\s*[:.]?\s*)?[A-Z0-9][\w/&.\-]*[/\d][\w/&.\-]*|[A-Z][a-z]+|Date[d]?", re.I)


def letter_date(text: str) -> tuple[str, str] | None:
    """The letter's own date: 'Date: ...' / 'Dated ...', or a short line that is only a date next to a place name or a
    reference number ('IRCON/SECY/STEX/124  12th October, 2026'), in the first 60 lines. Returns (iso, the line)."""
    for line in (text or "").splitlines()[:60]:
        l = " ".join(line.split())
        if not l:
            continue
        m = re.search(r"(?:^|\s)(?:Date|Dated|DATE|DATED)\s*[:\-.]?\s*", l)
        if m and not re.search(r"circular|notification|regulation|letter\s+dated|announcement\s+dated", l, re.I):
            ds = [d for d in dates_in(l[m.end():]) if d[1] <= 3]
            if ds and len(ds[0][0]) == 10:
                return ds[0][0], l
        if len(l) <= 60 and not re.search(r"dated|circular|regulation|letter", l, re.I):
            ds = dates_in(l)
            if ds and len(ds[0][0]) == 10:
                rest = (l[:ds[0][1]] + l[ds[0][2]:]).strip(" ,.:-")
                if not rest or _REF_TOKEN.fullmatch(rest):
                    return ds[0][0], l
    return None


_STATED = re.compile(rf"(?:{fz('received')}|{fz('issued')}|{fz('declared')}|{fz('signed')}|{fz('terminated')}|"
                     rf"{fz('fixed')}|{fz('achieved')})"
                     rf"[^.]{{0,100}}?\b(?:on|dated|w\.?\s?e\.?\s?f\.?)\s+(?P<when>.{{6,40}})", re.I)
_APPOINTED_ON = re.compile(rf"{fz('appointed date')}[^.]{{0,80}}?\b(?:as|is|of|on|from|w\.?\s?e\.?\s?f\.?)\s+"
                           rf"(?P<when>.{{6,40}})", re.I)
_TODAY = re.compile(r"\btoday\b|\bthis\s+day\b", re.I)


def event_date(text: str, etype: str, ldate: tuple[str, str] | None, entry: Entry | None,
               doc_date_ok: bool = True) -> tuple[str | None, str | None, str | None]:
    """(iso, basis, the words that carry it): a date the text states for the event, else the letter's date, else the
    listing's date for the entry (both `document_date`)."""
    flat = " ".join((text or "").split())
    pats = [_APPOINTED_ON] if etype == "appointed_date" else []
    pats.append(_STATED)
    for rx in pats:
        for m in rx.finditer(flat):
            ds = [x for x in dates_in(m.group("when")) if x[1] <= 4]
            if ds and len(ds[0][0]) == 10:
                quote = flat[max(0, m.start() - 40): m.end()]
                return ds[0][0], "stated", quote
    if ldate and doc_date_ok:
        if _TODAY.search(flat):
            return ldate[0], "stated", ldate[1]
        return ldate[0], "document_date", ldate[1]
    if entry and entry.date:
        return entry.date, "document_date", entry.text
    return None, None, None


def _project_text(text: str, ann: dict, title: str) -> str:
    if ann.get("nature"):
        return " ".join(ann["nature"].split())[:700]
    flat = " ".join((text or "").split())
    m = re.search(r"(?:for\s+the\s+(?:following\s+)?(?:project|work)s?\s*(?:of|:|namely|viz\.?)?|project\s+(?:namely|titled|viz\.?))"
                  r"\s*[:\-“\"']?\s*(.{20,600}?)(?:[\"”']|\.\s|\bThe\s+(?:bid|quoted|accepted|contract|order)\b)", flat, re.I)
    if m:
        return m.group(1).strip()
    return _subject(text) or title


def multi_project(text: str, ann: dict) -> bool:
    flat = " ".join((text or "").split())
    n_nature = len(re.findall(fz_loose(_ANNEX[3][1]), text or "", re.I))
    return n_nature > 1 or bool(re.search(r"\b(?:following|below)\s+(?:\w+\s+){0,2}(?:projects|orders|contracts)\b|"
                                          r"\b(?:two|three|four|five|six|seven|eight|nine|ten|[2-9]|\d\d)\s*(?:\(\d+\)\s*)?(?:projects|orders|LoAs|"
                                          r"letters|contracts|packages|works)\b", flat, re.I))


def _sentence(flat: str, a: int, b: int, limit: int = 420) -> str:
    """The sentence of `flat` around [a, b): back to the previous '. ' / 'Subject:', on to the next '. '."""
    starts = [m.end() for m in re.finditer(r"\.\s|\bSub(?:ject)?\s*:\s*|:\s(?=[A-Z])", flat[:a])]
    s = starts[-1] if starts else max(0, a - 200)
    s = max(s, a - limit // 2)
    m = re.search(r"\.\s", flat[b:])
    e = b + m.start() + 1 if m else min(len(flat), b + 200)
    e = min(e, b + limit // 2)
    return flat[s:e].strip()


def rule_items(text: str, title: str, entry: Entry | None, meta: dict | None = None) -> tuple[list[dict], str | None]:
    """Items from one filing by rules. Returns (items, reason the rules could not settle it, or None)."""
    etype = classify(text, title)
    if etype is None:
        return [], "no L1 / LoA / appointed date / termination wording"
    ann = annexure(text)
    if multi_project(text, ann):
        return [], "several projects in one filing"
    ld = letter_date(text)
    d, basis, dquote = event_date(text, etype, ld, entry)
    agency_src = ann.get("agency") or text[:3000]
    agency = agency_of(agency_src) or agency_of(text)
    project = _project_text(text, ann, title)
    val = _value(text, ann) if etype in ("bid_l1", "award") else None
    flat = " ".join((text or "").split())
    cue = (L1 if etype == "bid_l1" else LOA if etype == "award" else APPOINTED if etype == "appointed_date" else
           TERMINATION).search(flat)
    cue_quote = _sentence(flat, cue.start(), cue.end()) if cue else (_subject(text) or "")
    quotes = [q for q in (cue_quote, project if project and _norm(project) in _norm(text) else None,
                          val["quote"] if val else None, dquote if basis != "document_date" or (ld and dquote == ld[1]) else None)
              if q]
    item = {"event_type": etype, "event_date": d, "date_basis": basis, "agency": agency,
            "agency_text": " ".join((ann.get("agency") or "").split())[:200] or None, "project": project,
            "mode": mode_of(ann.get("terms") or "") or mode_of(project) or mode_of(flat[:3000]),
            "value_cr": val["value_cr"] if val else None, "value_basis": (val or {}).get("basis"),
            "incl_gst": (val or {}).get("incl_gst"), "duration_months": _duration(ann, text),
            "balance_work": bool(re.search(rf"{fz('balance work')}", project or "", re.I)),
            "quote": " … ".join(dict.fromkeys(" ".join(q.split()) for q in quotes))[:1500], "extractor": "rule"}
    if item["balance_work"] and item["value_basis"] in ("bid", "loa", None):
        item["value_basis_detail"] = "balance work"
    reason = None
    if not project or project == title:
        reason = "project not found by rules"
    elif etype in ("bid_l1", "award") and val is None:
        reason = "value not found by rules"
    return [item], reason


# ---------------------------------------------------------------------------
# LLM (only for filings the rules could not settle), budget-capped, cached
# ---------------------------------------------------------------------------

LLM_SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "event_type": {"type": "string", "enum": ["bid_l1", "award", "appointed_date", "termination", "other"]},
            "event_date": {"type": "string", "description": "YYYY-MM-DD the text states for this event, or ''"},
            "date_quote": {"type": "string", "description": "exact words from the text that contain that date, or ''"},
            "agency": {"type": "string", "description": "the awarding body as written"},
            "project": {"type": "string", "description": "project / section as written in the text"},
            "mode": {"type": "string", "enum": ["EPC", "HAM", "BOT", "TOT", "Item Rate", "other", "not_stated"]},
            "value": {"type": "number", "description": "the figure exactly as written (no unit conversion), 0 if none"},
            "unit": {"type": "string", "enum": ["crore", "lakh", "rupees", "million", "billion"]},
            "value_quote": {"type": "string", "description": "exact words from the text that contain the figure, or ''"},
            "value_basis": {"type": "string", "enum": ["bid", "loa", "contract_price", "bid_project_cost", "not_stated"]},
            "incl_gst": {"type": "string", "enum": ["yes", "no", "not_stated"]},
            "balance_work": {"type": "boolean"},
            "duration_months": {"type": "number", "description": "0 if not stated"},
            "quote": {"type": "string", "description": "the exact sentence(s) from the text that state this event"},
        },
        "required": ["event_type", "event_date", "date_quote", "agency", "project", "mode", "value", "unit",
                     "value_quote", "value_basis", "incl_gst", "balance_work", "duration_months", "quote"],
        "additionalProperties": False}}},
    "required": ["items"], "additionalProperties": False,
}
LLM_SYSTEM = (
    f"Prompt version {PROMPT_VERSION}. You read one Indian listed company's stock-exchange disclosure (SEBI LODR "
    "regulation 30) about a contract. List each project it reports. event_type: bid_l1 when the company says it was "
    "declared / emerged as lowest bidder (L1) - never award for that; award when it says it received a Letter of "
    "Award / Acceptance / Intent or a work order or signed the contract; appointed_date when it reports the appointed "
    "date (start date) of a project; termination when a contract or LoA was terminated, foreclosed or withdrawn; else "
    "other. Copy quotes character for character from the text (they are checked). event_date only when the text "
    "states the date of the event itself, or says 'today' (then the letter's date); otherwise ''. value: the order "
    "value as written with its unit; value_basis: bid (quoted / L1 price), loa (accepted / awarded price), "
    "contract_price, bid_project_cost (HAM / BOT bid project cost). Do not guess; leave fields empty or 0.")


LLM_DAILY_CALLS = 20  # Claude Code runs a day (most days the rules settle every new filing: 0)


def llm_request(text: str, title: str, company: Company, *, model: str) -> tuple:
    """The `llm.LLM.call` arguments for one filing."""
    body = text if len(text) <= MAX_TEXT else text[:MAX_TEXT]
    user = f"Company: {company.name}\nListing title: {title}\n\nDisclosure text:\n{body}"
    return ("award_filing", model, LLM_SYSTEM, user, LLM_SCHEMA, 4000)


def llm_items(llm, text: str, title: str, company: Company, *, model: str) -> list[dict] | None:
    res = llm.call(*llm_request(text, title, company, model=model))
    if not res:
        return None
    flat = _norm(redact_people(text))  # the response carries no titled person's name (llm.LLM.call)
    out = []
    from ..money import to_rupees
    for it in res.get("items", [])[:8]:
        if it.get("event_type") not in ("bid_l1", "award", "appointed_date", "termination"):
            continue
        quote = (it.get("quote") or "").strip()
        if not quote or _norm(quote).strip(" .…\"'") not in flat:
            continue  # the event must be read from words that are in the stored text
        val = None
        vq = (it.get("value_quote") or "").strip()
        num = it.get("value") or 0
        if num and vq and _norm(vq) in flat and re.search(re.escape(f"{num:g}".split(".")[0]), vq.replace(",", "")):
            amt = to_rupees(num, None if it.get("unit") == "rupees" else it.get("unit"))
            if amt and amt >= 1e6:
                val = round(amt / 1e7, 2)
        d, basis = None, None
        ds, dq = (it.get("event_date") or "").strip(), (it.get("date_quote") or "").strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", ds) and dq and _norm(dq) in flat and any(x == ds for x, _, _ in dates_in(dq)):
            d, basis = ds, "stated"
        out.append({"event_type": it["event_type"], "event_date": d, "date_basis": basis,
                    "agency": agency_of(it.get("agency")) or agency_of(text), "agency_text": (it.get("agency") or "")[:200],
                    "project": (it.get("project") or "").strip()[:700] or title,
                    "mode": it.get("mode") if it.get("mode") not in ("other", "not_stated") else None,
                    "value_cr": val, "value_basis": it.get("value_basis") if it.get("value_basis") != "not_stated" else None,
                    "incl_gst": {"yes": True, "no": False}.get(it.get("incl_gst")),
                    "duration_months": it.get("duration_months") or None, "balance_work": bool(it.get("balance_work")),
                    "quote": " … ".join(q for q in (quote, vq if val else None, dq if d else None) if q)[:1500],
                    "extractor": "llm"})
    return out


# ---------------------------------------------------------------------------
# crawl
# ---------------------------------------------------------------------------

def _doc(conn, did):
    r = conn.execute(select(S.award_documents).where(S.award_documents.c.id == did)).mappings().first()
    return dict(r) if r else None


def crawl(eng, *, months: int = 1, llm_budget: float = 0.5, llm_calls: int = LLM_DAILY_CALLS,
          companies: list[str] | None = None, force: bool = False, max_pdfs: int | None = None,
          run_id: str | None = None, llm=None, model: str | None = None, log=print) -> dict:
    """Read every enabled company's listing, fetch new order-like filings in the window, extract, link, publish."""
    S.ensure_tables(eng)
    since = (date.today() - timedelta(days=int(months * 30.5))).isoformat()
    cos = [c for c in load_companies() if c.enabled and (not companies or c.key in companies)]
    stats: dict = {"companies": {}, "since": since}
    budget = {"usd": llm_budget, "llm": llm, "halt": None, "model": model}
    for c in cos:
        st = Counter()
        with PoliteClient(SOURCE, run_id, engine=eng, store=False) as client, \
                PoliteClient(SOURCE, run_id, engine=eng) as store_client:
            try:
                entries = fetch_listing(client, store_client, c, months=months)
            except RobotsDisallowed as exc:
                stats["companies"][c.key] = {"status": "blocked", "reason": "robots.txt", "detail": str(exc)[:200]}
                continue
            except Blocked as exc:
                stats["companies"][c.key] = {"status": "blocked", "reason": "site refused", "detail": str(exc)[:200]}
                continue
            except (FetchError, ValueError) as exc:
                stats["companies"][c.key] = {"status": "unreachable", "detail": str(exc)[:200]}
                continue
            st["entries"] = len(entries)
            todo = [e for e in window_entries(entries, since) if wanted(e, c)]
            st["wanted"] = len(todo)
            cap = max_pdfs if max_pdfs is not None else (MAX_PDFS_DAILY if months <= 2 else 400)
            for e in todo:
                did = S.doc_key(SOURCE, e.url)
                with eng.connect() as conn:
                    d = _doc(conn, did)
                if d and d.get("status") in ("ok", "scanned", "robots", "listing_only", "missing", "not_pdf") and not force:
                    st["have"] += 1
                    continue
                if not c.pdfs:
                    _store_listing_only(eng, did, c, e, d, "robots")
                    st["listing_only"] += 1
                    continue
                if st["fetched"] >= cap:
                    st["deferred"] += 1
                    continue
                st[_fetch_filing(eng, store_client, c, e, d, log=log)] += 1
                st["fetched"] += 1
        stats["companies"][c.key] = {"status": "works", **dict(st)}
        log(f"[filings] {c.key}: {dict(st)}")
    stats["extract"] = extract_all(eng, llm_budget=budget["usd"], llm_calls=llm_calls, llm=budget["llm"],
                                   model=budget["model"], log=log)
    stats.update(link_and_publish(eng, log=log))
    return stats


def _store_listing_only(eng, did, c: Company, e: Entry, d, status: str):
    now = db.now_iso()
    with eng.begin() as conn:
        db.upsert(conn, S.award_documents, {
            "id": did, "source": SOURCE, "url": e.url, "kind": "filing", "title": S.redact(e.title), "company": c.key,
            "doc_date": e.date, "listing_url": e.listing_url, "listing_text": e.text, "status": status,
            "text": None, "first_seen_at": (d or {}).get("first_seen_at") or now, "last_checked_at": now},
            ["id"], ["title", "doc_date", "listing_url", "listing_text", "status", "last_checked_at"])


def _fetch_filing(eng, client: PoliteClient, c: Company, e: Entry, d, log=print) -> str:
    did = S.doc_key(SOURCE, e.url)
    now = db.now_iso()
    try:
        f = client.get(e.url)
    except RobotsDisallowed:
        _store_listing_only(eng, did, c, e, d, "robots")
        return "robots"
    except (FetchError, Blocked) as exc:
        with eng.begin() as conn:
            db.upsert(conn, S.award_documents, {"id": did, "source": SOURCE, "url": e.url, "kind": "filing",
                                                "title": S.redact(e.title), "company": c.key, "doc_date": e.date,
                                                "listing_url": e.listing_url, "listing_text": e.text,
                                                "status": "missing" if "HTTP 404" in str(exc) else "error",
                                                "error": str(exc)[:300],
                                                "first_seen_at": (d or {}).get("first_seen_at") or now,
                                                "last_checked_at": now}, ["id"], ["status", "error", "last_checked_at"])
        return "missing" if "HTTP 404" in str(exc) else "error"
    status, text, pages, meta = "ok", None, None, {}
    if not f.content.startswith(b"%PDF"):
        status = "not_pdf"
    else:
        try:
            raw, pages, meta = filing_text(f.content)
        except Exception as exc:  # noqa: BLE001 - a broken PDF is recorded, not fatal
            raw, status = "", "error"
            meta = {"error": str(exc)[:200]}
        text = redact_filing(raw)
        if status == "ok" and len(re.sub(r"\s", "", text)) < 200:
            status = "scanned"  # no text layer (scanned or glyphs drawn as curves): needs OCR, not done here
    with eng.begin() as conn:
        db.upsert(conn, S.award_documents, {
            "id": did, "source": SOURCE, "url": e.url, "kind": "filing", "title": S.redact(e.title), "company": c.key,
            "doc_date": e.date, "listing_url": e.listing_url, "listing_text": e.text, "sha256": f.sha256,
            "fetch_id": f.id, "path": f.path, "pages": pages, "text": text, "status": status,
            "parse": db.dumps({"pdf_meta": meta}), "error": None,
            "first_seen_at": (d or {}).get("first_seen_at") or now, "last_checked_at": now, "last_changed_at": now},
            ["id"], ["title", "doc_date", "listing_url", "listing_text", "sha256", "fetch_id", "path", "pages", "text",
                     "status", "parse", "error", "last_checked_at", "last_changed_at"])
    return status


# ---------------------------------------------------------------------------
# extraction over stored filings -> award_items (staging)
# ---------------------------------------------------------------------------

def _entry_of(d: dict) -> Entry:
    return Entry(d["url"], d.get("title") or "", d.get("listing_text") or "", d.get("doc_date"), d.get("listing_url") or "")


def extract_all(eng, *, llm_budget: float = 0.0, llm_calls: int = 0, llm=None, model: str | None = None, doc_ids=None,
                parallel: int | None = None, minutes: float | None = None, log=print) -> dict:
    """(Re-)extract items from every stored filing (no network except the model): rules, then the model for filings
    the rules could not settle: headless Claude Code (the default) for at most `llm_calls` runs, `parallel` at a time,
    none started after `minutes`; the paid API (only with TRACKER_LLM_BACKEND=api) within `llm_budget` US$. With
    neither, earlier answers are reused from the cache. Items of a filing are replaced each time."""
    from .. import claude_cli
    from ..llm import EXTRACT_MODEL, LLM, LLMUnavailable

    cos = {c.key: c for c in load_companies()}
    with eng.connect() as conn:
        q = select(S.award_documents).where(S.award_documents.c.source == SOURCE, S.award_documents.c.kind == "filing")
        docs = [dict(r) for r in conn.execute(q).mappings() if doc_ids is None or r["id"] in doc_ids]
    st = Counter()
    pending = []
    staged: dict[str, list[dict]] = {}
    for d in docs:
        c = cos.get(d["company"]) or Company(d["company"] or "?", d["company"] or "?")
        e = _entry_of(d)
        if d["status"] != "ok" or not d.get("text"):
            items = title_items(d, c)
            st[f"title_only_{d['status']}"] += 1
            staged[d["id"]] = items
            continue
        items, reason = rule_items(d["text"], d.get("title") or "", e)
        if reason is None:
            st["rules"] += 1
        elif reason.startswith("no L1"):
            st["not_order"] += 1
        else:
            st["rules_partial"] += 1
            pending.append((d, c, items, reason))
        staged[d["id"]] = items
    spend = {"usd": 0.0, "calls": 0, "cache_hits": 0}
    if pending:
        halt = {"reason": None}

        def watch(msg):
            if re.search(r"credit balance|billing|insufficient|authentication|invalid x-api-key|permission", msg, re.I):
                halt["reason"] = msg[:200]
            log(msg)
        api = claude_cli.api_enabled()
        if llm is None and (llm_budget > 0 if api else llm_calls > 0):
            try:
                llm = LLM.from_env(max_calls=100000 if api else llm_calls, engine=eng, log=watch)
            except LLMUnavailable as exc:
                log(f"[filings/llm] off: {exc}; cached answers only")
        if llm is None:
            llm = LLM(None, engine=eng, max_calls=0, log=watch)  # cache only: earlier answers are reused, never billed
        else:
            llm.log = watch
        m = model or EXTRACT_MODEL
        if llm.uses_cli:  # Claude Code: the uncached filings a few at a time, within the call cap and the time limit
            st["llm_prefetch"] = llm.prefetch(
                [llm_request(d["text"], d.get("title") or "", c, model=m) for d, c, items, reason in pending],
                parallel=parallel or claude_cli.PARALLEL, minutes=claude_cli.STEP_MINUTES if minutes is None else minutes)
            halt["reason"] = halt["reason"] or llm.halt_reason
        for d, c, items, reason in pending:
            if not llm.uses_cli and llm.max_calls and llm.tally.cost() >= llm_budget:
                llm.max_calls = llm.tally.total_calls  # budget spent: cached answers only from here on
            if halt["reason"]:
                llm.max_calls = llm.tally.total_calls
            s0 = llm.tally.skipped
            got = llm_items(llm, d["text"], d.get("title") or "", c, model=m)
            if got is None:
                st["llm_deferred" if llm.tally.skipped > s0 or llm.tally.total_calls >= llm.max_calls else "llm_failed"] += 1
                continue
            st["llm_read"] += 1
            if got:
                for g in got:
                    if not g.get("event_date"):  # the letter's / listing's own date, by rule
                        dd, basis, _ = event_date(d["text"], g["event_type"], letter_date(d["text"]), _entry_of(d))
                        g["event_date"], g["date_basis"] = dd, basis
                staged[d["id"]] = got
        spend = {"usd": round(llm.tally.cost(), 4), "calls": llm.tally.total_calls, "cache_hits": llm.tally.cache_hits,
                 "halt": halt["reason"]}
        if llm.uses_cli:
            spend.update(backend="claude-cli", failures=llm.tally.failures, claude_seconds=llm.tally.seconds)
    now = db.now_iso()
    rows = []
    by_id = {x["id"]: x for x in docs}
    for did, items in staged.items():
        d = by_id[did]
        for i, it in enumerate(items):
            rows.append(_item_row(d, it, i, now))
    with eng.begin() as conn:
        ids = list(staged)
        for k in range(0, len(ids), 500):
            conn.execute(S.award_items.delete().where(S.award_items.c.source == SOURCE,
                                                      S.award_items.c.doc_id.in_(ids[k:k + 500])))
        for r in {r["id"]: r for r in rows}.values():
            conn.execute(S.award_items.insert().values(**r))
    out = {**dict(st), "items": len(rows), "llm": spend}
    log(f"[filings] extract: {out}")
    return out


def title_items(d: dict, c: Company) -> list[dict]:
    """A filing whose PDF we may not / cannot read (robots, no text layer): an item from the listing title alone when
    it names the event, so it is kept (unpublished unless it can be linked) with its reason."""
    title = d.get("title") or ""
    etype = classify("", title)
    if etype is None:
        return []
    e = _entry_of(d)
    return [{"event_type": etype, "event_date": e.date, "date_basis": "document_date" if e.date else None,
             "agency": agency_of(title), "agency_text": None, "project": title, "mode": mode_of(title),
             "value_cr": None, "value_basis": None, "incl_gst": None, "duration_months": None,
             "balance_work": bool(re.search(r"balance\s+work", title, re.I)), "quote": e.text or title,
             "extractor": "rule", "title_only": d["status"]}]


def _item_row(d: dict, it: dict, i: int, now: str) -> dict:
    proj = it.get("project") or ""
    rs = km_ranges(proj)
    pk = package_numbers(proj)
    states = states_in(proj) or states_in(it.get("agency_text") or "")
    text = d.get("text") or d.get("listing_text") or ""
    qv = all(_norm(q).strip(" .…\"'") in _norm(text) for q in (it.get("quote") or "").split(" … ") if q.strip())
    data = {"title": d.get("title"), "listing_text": d.get("listing_text"), "listing_url": d.get("listing_url"),
            "agency_text": it.get("agency_text"), "value_basis_detail": it.get("value_basis_detail"),
            "title_only": it.get("title_only"), "doc_status": d["status"],
            "pdf_meta": (db.loads(d.get("parse"), {}) or {}).get("pdf_meta")}
    return {"id": S.sid(SOURCE, d["id"], i, it["event_type"]), "source": SOURCE, "doc_id": d["id"],
            "company": d.get("company"), "event_type": it["event_type"], "event_date": it.get("event_date"),
            "date_basis": it.get("date_basis"), "agency": it.get("agency"), "project": (S.redact(proj) or "")[:1000],
            "nh": "/".join(sorted(nh_in_text(proj))) or None, "states": db.dumps(states),
            "km_from": rs[0][0] if rs else None, "km_to": rs[0][1] if rs else None,
            "package": str(pk[0]) if pk else None, "mode": it.get("mode"), "value_cr": it.get("value_cr"),
            "value_basis": it.get("value_basis"), "incl_gst": it.get("incl_gst"), "balance_work": it.get("balance_work"),
            "duration_months": it.get("duration_months"), "contractor": None, "quote": (S.redact(it.get("quote")) or "")[:1500],
            "quote_verified": qv, "extractor": it.get("extractor") or "rule", "entity_id": None, "entity_kind": None,
            "link_score": None, "link_status": None, "link_reasons": None, "unlinked_reason": None,
            "data": db.dumps(data), "first_seen_at": now, "updated_at": now}


# ---------------------------------------------------------------------------
# link + publish
# ---------------------------------------------------------------------------

UNTRACKED = "awarding body is not a road / metro / rail body tracked here"
# systems / upgrade works along a line that are not the line project itself
SYSTEMS_WORK = re.compile(r"traction\s+sub\s*-?\s*station|\bTSS\b|\bOHE\b|over\s*head\s+equipment|2\s*x\s*25\s*kv|"
                          r"signall?ing|\bS\s*&\s*T\b|\bMSDAC\b|automatic\s+block|\bkavach\b|telecom|"
                          r"\bAFTC|interlocking|\bSCADA\b", re.I)


def link_and_publish(eng, log=print) -> dict:
    S.ensure_tables(eng)
    cos = {c.key: c for c in load_companies()}
    with eng.connect() as conn:
        items = [dict(r) for r in conn.execute(select(S.award_items).where(S.award_items.c.source == SOURCE)).mappings()]
        docs = {d.id: d for d in conn.execute(select(S.award_documents.c.id, S.award_documents.c.url,
                                                     S.award_documents.c.company, S.award_documents.c.title,
                                                     S.award_documents.c.doc_date))}
        indexes: dict[tuple, Index] = {}

        def index_for(ag: tuple) -> Index:
            if ag not in indexes:
                indexes[ag] = Index.build(conn, agencies=ag)
            return indexes[ag]
        st = Counter()
        updates = []
        for it in items:
            ag = REGISTRY_AGENCIES.get(it.get("agency") or "")
            if not ag:
                lk = None
                named = (db.loads(it.get("data"), {}) or {}).get("agency_text")
                reason = (f"{UNTRACKED} ({it.get('agency')})" if it.get("agency") else
                          f"{UNTRACKED}: '{' '.join(named.split())[:80]}'" if named else
                          "awarding body not recognised in the filing")
                if it.get("agency") == "state_road":
                    reason = "state road body: no registry of its projects yet"
            else:
                lk = index_for(ag).link(it.get("project") or "", states=db.loads(it.get("states"), []) or [],
                                        agencies=ag)
                reason = lk.unlinked_reason
            status = lk.status if lk else "unlinked"
            if lk and status in ("accepted", "weak") and (lk.entity_id or "").startswith(("rail-", "metro-")) and \
                    SYSTEMS_WORK.search(it.get("project") or ""):
                status, reason = "unlinked", (f"a systems / upgrade work along {lk.entity_id}, not the line project; "
                                              "kept, not shown as its award")
            st[status] += 1
            updates.append((it["id"], {"entity_id": lk.entity_id if lk else None,
                                       "entity_kind": lk.entity_kind if lk else None,
                                       "link_score": lk.score if lk else None, "link_status": status,
                                       "link_reasons": db.dumps(lk.reasons if lk else []),
                                       "unlinked_reason": reason if status == "unlinked" or lk is None else
                                       (reason if status == "weak" else None)}))
    with eng.begin() as conn:
        for iid, vals in updates:
            conn.execute(S.award_items.update().where(S.award_items.c.id == iid).values(**vals, updated_at=db.now_iso()))
    with eng.connect() as conn:
        items = [dict(r) for r in conn.execute(select(S.award_items).where(S.award_items.c.source == SOURCE)).mappings()]
    now = db.now_iso()
    events, costs = [], []
    for it in items:
        if it["link_status"] not in ("accepted", "weak") or not it["entity_id"] or not it["quote_verified"]:
            continue
        if not it["event_date"]:
            st["unpublished_no_date"] += 1
            continue
        d = docs.get(it["doc_id"])
        c = cos.get(it["company"])
        conf = S.CONFIDENT if it["link_status"] == "accepted" else S.WEAK
        publisher = f"{c.name if c else it['company']} (stock-exchange disclosure)"
        data = {"company": it["company"], "agency": it["agency"], "project": it["project"], "mode": it["mode"],
                "value_cr": it["value_cr"], "value_basis": it["value_basis"], "incl_gst": it["incl_gst"],
                "duration_months": it["duration_months"], "balance_work": it["balance_work"],
                "link_status": it["link_status"], "link_score": it["link_score"],
                "link_reasons": db.loads(it["link_reasons"], []) or [], "doc_title": d.title if d else None,
                "doc_date": d.doc_date if d else None, "extractor_detail": it["extractor"]}
        events.append({"id": S.sid("filing-ev", it["entity_id"], it["id"]), "entity_id": it["entity_id"],
                       "entity_kind": it["entity_kind"] or "project", "event_type": it["event_type"],
                       "stage": S.stage_of(it["event_type"]), "event_date": it["event_date"],
                       "date_kind": "planned" if it["event_date"] > date.today().isoformat() else "actual",
                       "date_basis": it["date_basis"], "scope": "whole", "section": None,
                       "title": S.event_title(it["event_type"]), "quote": it["quote"], "quote_verified": True,
                       "date_verified": it["date_basis"] == "stated", "source": SOURCE,
                       "source_url": d.url if d else None, "doc_id": it["doc_id"], "publisher": publisher,
                       "confidence": conf, "extractor": SOURCE, "curated": False, "data": db.dumps(data),
                       "first_seen_at": now, "updated_at": now})
        if it["value_cr"] and it["event_type"] in ("bid_l1", "award"):
            amt = int(round(it["value_cr"] * 1e7))
            kind = "balance_work" if it["balance_work"] else "awarded_bid"
            basis = ("bid_project_cost" if it["value_basis"] == "bid_project_cost" or it["mode"] in ("HAM", "BOT", "TOT")
                     else "epc_contract" if it["mode"] in ("EPC", "Item Rate") or it["value_basis"] in ("contract_price",)
                     else "unknown")
            costs.append({"id": S.sid("filing-cost", it["entity_id"], amt, it["id"]), "entity_id": it["entity_id"],
                          "entity_kind": it["entity_kind"] or "project", "item_type": "document",
                          "item_id": it["doc_id"], "cost_kind": kind, "amount_inr": amt, "basis": basis,
                          "as_of_date": it["event_date"], "incl_gst": it["incl_gst"], "scope_km": None,
                          "scope_note": ("balance work; " if it["balance_work"] else "") +
                                        ("L1 bid (not yet awarded)" if it["event_type"] == "bid_l1" else "LoA value"),
                          "raw_text": f"{it['value_cr']:g} crore", "source": SOURCE,
                          "source_url": d.url if d else None, "evidence": it["quote"][:800], "quote_verified": True,
                          "confidence": conf, "extractor": SOURCE,
                          "data": db.dumps({"publisher": publisher, "value_basis": it["value_basis"],
                                            "event_type": it["event_type"]}), "created_at": now})
    pub = S.publish(eng, SOURCE, events, costs)
    out = {"linked": dict(st), **{f"published_{k}": v for k, v in pub.items()}}
    log(f"[filings] {out}")
    return out
