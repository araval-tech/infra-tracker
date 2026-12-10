"""Agencies' own tender pages (not GePNIC): state departments' and authorities', and since 09-Dec-2026 the central
highway and rail agencies' (NHAI, NHIDCL, NHSRCL, RVNL, K-RIDE): live notices -> `tenders`, award lists -> award
evidence (`award_items`).

Driven by config/state_tender_pages.toml ([[site]], one per publisher; the verdicts of the pages read and not built
are kept there too). `tracker tenders sites` reads every enabled site (daily, before `tracker tenders link`).
The state pages were found in the state-development source registry of Hisaab (https://github.com/theadiram/Hisaab,
MIT licence, (c) 2026 theadiram and Hisaab contributors; data/state-development-sources.json). No Hisaab code is used.
The central agencies' pages were surveyed on 09-Dec-2026 (the verdicts, built or not, are the config's notes), when
the GePNIC portals (CPPP and the state portals) had put a captcha in front of every tender list (since 24-Nov-2026).

A page is read by a reader (`reader` in the config):
  table        (default) an HTML table, its columns recognised by their header text; links in a row (and in the
               continuation rows a merged-cell table puts under it: K-RIDE's documents) are kept: the row's own page
               (`link_text`) and the corrigenda / addenda by their link text
  nhai_api     NHAI's tender list: the JSON its Angular page loads (POST /nhai/api/tenderlist, the page's own form
               with captcha_page=0: the list and its paging carry no captcha; only the search form has one, never
               used), paged as the page pages it (`per_page` up to the page's own 50)
  rvnl_api     RVNL's active tenders: the JSON its page loads (GET /RVNL_cms/frontend/getActiveTenders/en); only
               the tender code, number, work, type and the sale dates are read (the record also carries the
               uploader's and the contact officer's names, e-mail and phone: never read or stored); the estimate and
               the bid due date are read out of the notice summary, which is not stored
  nhsrcl_list  NHSRCL's "Active Tenders" tab (a list of tender items, not a table): number, work, date of NIT, last
               date of submission, the addenda by name
  rites_api    RITES's active tenders: the DataTables JSON its Tenders page loads (POST /Home/GetTenderForPublic);
               only the tender id, ref, CPPP id, English work description, announcement / submission / opening dates,
               estimate and document labels (corrigenda) are read; uploader / IP fields are never read or stored.
               Its own overseas partner EOIs ("Associate and Partner" for Europe, the Americas, the SADC region,
               Central & West Africa) are not works in India: dropped, counted `overseas_eoi_dropped`
  kppp_api     KPPP, the Karnataka Public Procurement Portal (since 10-Dec-2026): the JSON its Angular "Live Tenders"
               search loads (POST .../portal-service/{works,services}/search-eproc-tenders, status PUBLISHED, every
               department and tender type, paged by `page` / `size`, the total in its X-Total-Count header). The
               page's own script adds a fixed bearer token (a development realm's, expired 2023) to every call; the
               search answers without it and none is sent. Only the tender number, title (the description when the
               title is empty), department, office, category, published / closing date-times and the ECV are read;
               the list carries no officer, phone or e-mail field (the tender's full view does: never called). Each
               row's org is its department as KPPP names it (the org rules decide per department; the site's
               `include` / `transport_only` / `exclude` overrides first), its office the second level of the org chain
and a live row may get its own page read too (`detail`): nhai_api (NHAI's tender detail call: dates, corrigendum
documents by name) or nhidcl_page (NHIDCL's tender page: NIT date, revised dates, the corrigenda by name), for open
rows only, at most `max_details` a run.

A central agency's site (`central = true`) has no state of its own: a row's state is its state column (NHIDCL) or is
read from the title like a CPPP tender's. `org_match` names the agency's tenders held from another source (CPPP /
GePNIC, frozen since the captcha): a row with the same reference number or CPPP tender id is stored with
`same_as` = that tender, and the citizen export lists one copy: the agency's own, unless the portal's last read gave
a later closing date (tender_export._twins_not_listed).

Per site, one polite session (the shared client: UA infra-tracker/0.1, robots.txt per origin, >= 2 s between requests
to one host, retries with backoff, TLS verified; a refusal (401/403/451) or robots.txt stops the site for the run):

  1. each configured page is fetched once (a page listed twice, live and awarded, is fetched once): one GET, no form
     post-back, no login, no captcha, no document download. The table the config names is read, its columns
     recognised by their header text (`columns = {field = header regex}`). Only those fields are read from a row (a
     whitelist: no official's name, no phone number reaches the store).
  2. only the tables, with phone numbers / e-mail addresses cut out, are written to the raw store
     (data/raw/<key>/<date>/<sha>.html.gz); the full page never touches disk.
  3. live rows -> `tenders` (source = key, id "<key>:<slug of the row's identity>", status live; org from the config,
     or the row's own when its reader gives one (KPPP's department), the row's division / department / office as
     the second level of the org chain), `tender_versions` (snapshot diff, as the
     GePNIC crawl), events (published, bid due, opening, date moves, value revision, delisting), `tender_meta` through
     the same classifier and org rules (config/portals.toml, after the site's own overrides: a transport_only org keeps
     only its transport titles), and
     the published estimate as `tender_value` + a `costs` row (tender_estimate): CG PWD's "PAC (In Lacs)" (lakh ->
     rupees), APCRDA's "Estimate Cost Rs. ..." printed in a description. A row gone from a list that was read whole
     becomes not_listed (the list page answered with its marker; an empty list delists every live row).
  4. award rows -> one `award_documents` row per page (source = key, kind site_awards, the cleaned rows as its text)
     and `award_items` (event award: contractor, the publisher's tender id, the work; the page prints no date or
     value), each with the reason it links to no record of ours (`unlinked` in the config). Individuals named as
     contractors are not stored by name (metro_corp_tenders.clean_contractor).

A JSON reader's evidence copy in the raw store holds the whitelisted fields of its rows only. A list that keeps old
notices (NHAI's goes back a year) stores a row whose closing day has passed as closed, as the metro corporations'
pages do; a closing date printed before the publication date is not taken (kept as printed in the detail).

Rules only, no LLM.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
import tomllib
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser
from sqlalchemy import select

from .. import config, db
from ..dates import day
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from ..money import parse_amounts
from ..tender_status import UNDATED_OPEN_DAYS
from ..tender_status import undated_old as _undated_old
from .base import BLOCKED, ROBOTS, UNREACHABLE, CrawlContext, SourceResult, emit_event
from .gepnic import OrgRule, PortalCrawler, PortalsConfig, _rule, keep_row, load_portals, scrub
from .metro_corp_tenders import _CORR_DOC, _CPPP_ID, CorpPortal, _cells, _norm, cell_text, clean_contractor, \
    expired, listing_events, norm_ref, own_rows, parse_dates, weak_ref

PAGES_FILE = Path(os.environ.get("TRACKER_STATE_TENDER_PAGES_FILE",
                                 config.REPO_ROOT / "config" / "state_tender_pages.toml"))
RUN_SOURCE = "state_tender_pages"  # source_status key of the run
KINDS = ("live", "awarded")
FIELDS = ("ref", "nit_no", "tender_no", "node", "unit", "title", "cost", "period", "tenderer_class", "published",
          "sale_to", "closing", "opening", "contractor", "state", "category")
# the fields each non-table reader gives a row (its `ref` / `ident` templates may name these)
READER_FIELDS = {
    "nhai_api": {"node", "ref", "title", "published", "closing", "opening"},
    "rvnl_api": {"node", "ref", "title", "category", "published", "sale_to", "closing", "cost"},
    "nhsrcl_list": {"ref", "title", "published", "closing"},
    "rites_api": {"node", "ref", "tender_no", "title", "published", "closing", "opening", "cost"},
    "kppp_api": {"node", "ref", "title", "org", "unit", "category", "published", "closing", "cost"},
}
OVERRIDES = ("include", "transport_only", "exclude")  # a site's own org decisions, before config/portals.toml's rules
READERS = ("table", *READER_FIELDS)
DETAILS = ("nhai_api", "nhidcl_page")
MIN_INTERVAL = 2.0

# ---------------------------------------------------------------------------
# configuration
# ---------------------------------------------------------------------------


@dataclass
class Page:
    kind: str
    url: str
    columns: dict[str, str]
    table: str = ""
    list_marker: str = ""
    cost_unit: str = ""
    ref: str = "{ref}"
    ident: str = "{ref}"
    unlinked: str = ""
    reader: str = "table"
    link_text: str = ""  # regex of the link text that opens the row's own page ("View Details"); "" = none
    detail: str = ""  # reader of a row's own page (DETAILS), open rows only
    max_details: int = 40
    per_page: int = 50  # rows asked for per request (paged readers)
    max_pages: int = 20


@dataclass
class Site:
    key: str
    name: str
    site: str
    org: str = ""
    short: str = ""
    state: str | None = None
    location: str = ""
    via: str = ""
    enabled: bool = True
    status: str = "usable"
    note: str = ""
    central: bool = False  # a central agency: no state of its own (a row's state column, else the title)
    org_match: str = ""  # regex: the agency's tenders held from another source (CPPP / GePNIC)
    tls: str = ""  # "pinned": certifi roots + the CA-published intermediates in config/tls (nhidcl_status.ssl_context)
    pages: list[Page] = field(default_factory=list)
    # the site's own org decisions (a portal's overrides in config/portals.toml), for a site whose rows carry their
    # own org (KPPP's departments): checked before the global rules
    include: list[OrgRule] = field(default_factory=list)
    transport_only: list[OrgRule] = field(default_factory=list)
    exclude: list[OrgRule] = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.short or self.name

    @property
    def live_url(self) -> str | None:
        return next((p.url for p in self.pages if p.kind == "live"), None)


@dataclass
class SitesConfig:
    sites: dict[str, Site]
    defaults: dict


def _fields_of(template: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", template))


def parse_config(raw: dict) -> SitesConfig:
    defaults = {"min_interval": MIN_INTERVAL, **(raw.get("defaults") or {})}
    sites: dict[str, Site] = {}
    for s in raw.get("site", []):
        key = s["key"]
        if key in sites:
            raise ValueError(f"state_tender_pages.toml: duplicate key {key!r}")
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,29}", key):
            raise ValueError(f"state_tender_pages.toml: key {key!r} must be short lower-case")
        enabled = s.get("enabled", True)
        pages = []
        for p in s.get("pages", []):
            if p.get("kind") not in KINDS:
                raise ValueError(f"{key}: page kind must be one of {KINDS}")
            reader = p.get("reader", "table")
            if reader not in READERS:
                raise ValueError(f"{key}: unknown reader {reader!r}; known: {READERS}")
            if p.get("detail") and p["detail"] not in DETAILS:
                raise ValueError(f"{key}: unknown detail reader {p['detail']!r}; known: {DETAILS}")
            cols = dict(p.get("columns") or {})
            bad = [f for f in cols if f not in FIELDS]
            if bad:
                raise ValueError(f"{key}: unknown column field(s) {bad}; known: {FIELDS}")
            page = Page(kind=p["kind"], url=p["url"], columns=cols, table=p.get("table", ""),
                        list_marker=p.get("list_marker", ""), cost_unit=p.get("cost_unit", ""),
                        ref=p.get("ref", "{ref}"), ident=p.get("ident", p.get("ref", "{ref}")),
                        unlinked=p.get("unlinked", ""), reader=reader, link_text=p.get("link_text", ""),
                        detail=p.get("detail", ""), max_details=int(p.get("max_details", 40)),
                        per_page=int(p.get("per_page", 50)), max_pages=int(p.get("max_pages", 20)))
            have = set(cols) if reader == "table" else READER_FIELDS[reader]
            missing = (_fields_of(page.ref) | _fields_of(page.ident) | {"title"}) - have
            if missing:
                raise ValueError(f"{key}: {page.kind} page needs column(s) {sorted(missing)}")
            if page.kind == "awarded" and (reader != "table" or "contractor" not in cols):
                raise ValueError(f"{key}: an awarded page needs a contractor column")
            pages.append(page)
        central = bool(s.get("central", False))
        if enabled and not (s.get("org") and (s.get("state") or central) and pages):
            raise ValueError(f"{key}: an enabled site needs org, state and pages (or central = true)")
        if s.get("tls") not in (None, "", "pinned"):
            raise ValueError(f"{key}: tls must be \"pinned\" or absent")
        over = {d: [_rule(x, d, f"{key}:{d}") for x in s.get(d, [])] for d in OVERRIDES}
        sites[key] = Site(key=key, name=s["name"], site=s["site"], org=s.get("org", ""), short=s.get("short", ""),
                          state=s.get("state") or None, location=s.get("location", ""), via=s.get("via", ""),
                          enabled=enabled, status=s.get("status", "usable"), note=s.get("note", ""), central=central,
                          org_match=s.get("org_match", ""), tls=s.get("tls", ""), pages=pages, **over)
    return SitesConfig(sites, defaults)


def load_config(path: Path | None = None) -> SitesConfig:
    with open(path or PAGES_FILE, "rb") as fh:
        return parse_config(tomllib.load(fh))


# ---------------------------------------------------------------------------
# the citizen tender export treats each site with a live page as one more "portal" (like a metro corporation's)
# ---------------------------------------------------------------------------

@dataclass
class SitePortal(CorpPortal):
    """A department's own website in the shape of a GePNIC portal (key = tender source = id prefix)."""


def site_portals(path: Path | None = None) -> dict[str, SitePortal]:
    out = {}
    for s in load_config(path).sites.values():
        if s.enabled and s.live_url:
            out[s.key] = SitePortal(key=s.key, name=f"{s.name} (own website)", app=s.site, state=s.state,
                                    short=s.label, status="open", note=s.note, page_url=s.live_url,
                                    **{d: getattr(s, d) for d in OVERRIDES})
    return out


def with_site_pages(cfg: PortalsConfig, path: Path | None = None) -> PortalsConfig:
    """The portals config plus the departments' own websites (tender_export / reclassify); unchanged when the file is
    missing."""
    try:
        extra = {k: v for k, v in site_portals(path).items() if k not in cfg.portals}
    except OSError:
        return cfg
    return PortalsConfig({**cfg.portals, **extra}, cfg.rules, cfg.linking)


def site_states(path: Path | None = None) -> dict[str, str]:
    """{site key: state} of the enabled sites (sh_tenders.portal_states; "" for a central agency's)."""
    try:
        return {k: s.state or "" for k, s in load_config(path).sites.items() if s.enabled}
    except OSError:
        return {}


# ---------------------------------------------------------------------------
# table parsing (pure)
# ---------------------------------------------------------------------------

def _row_links(row, base: str) -> list[list[str]]:
    """[[link text, absolute URL]] of a table row's links (javascript: and empty links left out)."""
    out = []
    for a in row.css("a"):
        href = (a.attributes.get("href") or "").strip()
        if not href or href.startswith(("javascript:", "#", "mailto:")):
            continue
        out.append([_norm(a.text(separator=" ")), urljoin(base, href)])
    return out


def read_table(html: str, page: Page) -> tuple[list[dict[str, str]], str | None]:
    """(rows as {field: cell text}, html of the table read) from one page: the table `page.table` names (else the
    first table whose header row names the title column), its header row the first of its first three rows that maps
    the title column. Only the configured fields are read; empty rows and repeated header rows are skipped. A row's
    links go to `_links`, with those of the continuation rows under it (a row with fewer cells than the header and no
    title: K-RIDE lists each tender's documents and corrigenda in rows below the tender's merged cells)."""
    tree = LexborHTMLParser(html)
    tables = tree.css(page.table) if page.table else tree.css("table")
    pats = {f: re.compile(p, re.I) for f, p in page.columns.items()}
    for tb in tables:
        if tb.tag != "table":
            continue
        rows = own_rows(tb)
        for i, r in enumerate(rows[:3]):
            heads = [" ".join(cell_text(c).split()) for c in _cells(r)]
            cols: dict[int, str] = {}
            for f, rx in pats.items():
                j = next((j for j, h in enumerate(heads) if j not in cols and rx.search(h)), None)
                if j is not None:
                    cols[j] = f
            if "title" not in cols.values():
                continue
            out = []
            for r2 in rows[i + 1:]:
                cells = _cells(r2)
                vals = {f: cell_text(cells[j]) for j, f in cols.items() if j < len(cells)}
                if not vals.get("title") or [cell_text(c) for c in cells] == heads:
                    if out and not vals.get("title") and 0 < len(cells) < len(heads):
                        out[-1]["_links"] += _row_links(r2, page.url)
                    continue
                vals["_links"] = _row_links(r2, page.url)
                out.append(vals)
            return out, tb.html
    return [], None


def _fill(template: str, vals: dict[str, str]) -> str:
    return _norm(re.sub(r"\{(\w+)\}", lambda m: vals.get(m.group(1)) or "", template)).strip(" /-")


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def native_id(ident: str) -> str:
    """URL-safe id of a row ("Division Kanker-6-T0034" -> "division-kanker-6-t0034"); long ones cut and hashed;
    a row with nothing ASCII in its identity gets a hash."""
    base = _slug(ident)
    if not base:
        return "t-" + hashlib.sha1(ident.encode()).hexdigest()[:10]
    if len(base) > 60:
        base = base[:53].rstrip("-") + "-" + hashlib.sha1(ident.encode()).hexdigest()[:6]
    return base


_UNIT = {"lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "crore": 1e7, "crores": 1e7, "cr": 1e7}
_ESTIMATE = re.compile(r"\bestimat\w*\b(?:\s+(?:cost|value|amount))?(?:\s+(?:of|for|is|:|-|–))*\s*", re.I)


def parse_cost(text: str | None, unit: str = "") -> tuple[int | None, str | None]:
    """(rupees, text as printed) of a cost cell: '8.48' with unit lakh -> 848000; 'Rs. 4.5 crore' -> 45000000.
    Zero, blank or NA is no cost."""
    t = _norm(text)
    if not t or re.fullmatch(r"(?i)n\.?a\.?|nil|-+", t):
        return None, None
    m = re.fullmatch(r"(?:rs\.?|inr|₹)?\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-)?", t, re.I)
    if m and unit:
        v = float(m.group(1).replace(",", "")) * _UNIT.get(unit.lower(), 1)
        return (int(round(v)), t) if v > 0 else (None, None)
    found = parse_amounts(t, min_rupees=1e4)
    return (int(round(found[0]["amount_inr"])), found[0]["raw"]) if found else (None, None)


def title_estimate(title: str | None) -> tuple[int | None, str | None]:
    """The estimate a description prints: '... – Estimate Cost Rs.4,77,00,000/-' -> (47700000, 'Rs.4,77,00,000');
    '... - Estimate for Rs.99.00 lakhs' -> (9900000, 'Rs.99.00 lakhs')."""
    for m in _ESTIMATE.finditer(title or ""):
        found = parse_amounts((title or "")[m.end(): m.end() + 60], min_rupees=1e4)
        if found and found[0]["start"] < 5:
            return int(round(found[0]["amount_inr"])), found[0]["raw"]
    return None, None


def parse_period(text: str | None) -> tuple[int | None, str | None]:
    """(days, words) of a 'Time Allowed For Month-Day' cell: '02-00' -> (60, '2 months'), '01-15' -> (45, '1 month
    15 days'), '00-15' -> (15, '15 days'); anything else ('0-S') is kept as printed with no days."""
    t = _norm(text)
    if not t:
        return None, None
    m = re.fullmatch(r"(\d{1,2})\s*-\s*(\d{1,2})", t)
    if not m:
        return None, t
    mo, d = int(m.group(1)), int(m.group(2))
    if not mo and not d:
        return None, t
    words = " ".join(filter(None, [f"{mo} month{'s' if mo != 1 else ''}" if mo else "",
                                   f"{d} day{'s' if d != 1 else ''}" if d else ""]))
    return mo * 30 + d, words


_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2})?")
_TITLE_LEAD = re.compile(r"^(?:tender\s+details?|tender\s+title|name\s+of\s+work)\s*[:\-–]\s*", re.I)
def clean_title(title: str | None) -> str:
    """A work as listed, without a leading label ("Tender Details : ...") or the quotes around it
    ('"Providing of Skilled Manpower ... (Offices/Field Works)".' -> 'Providing of ... (Offices/Field Works)')."""
    t = _TITLE_LEAD.sub("", _norm(title)).strip()
    if len(t) > 1 and t[0] in "\"“'‘":
        t = re.sub(r"[\"”'’]\s*\.?\s*$", "", t[1:])
    return t.strip()


def undated_old(r: dict, observed: str) -> bool:
    """A listed notice with no closing day is taken as open only when it was published in the last UNDATED_OPEN_DAYS
    days: an agency's list keeps old notices (K-RIDE's of 2024 and 2025 with an empty last-date cell, two with no date
    at all), and a notice we cannot date is not an open tender (the export applies the same rule:
    tender_status.undated_old)."""
    from datetime import date
    return _undated_old(r.get("closing_at"), r.get("published_at"), date.fromisoformat(observed[:10]))


def corrigenda_of(labels: list[str]) -> list[dict]:
    """Corrigenda / addenda by name, in the shape of a GePNIC detail's list: {type: Date | Other, title}."""
    out, seen = [], set()
    for x in labels:
        x = _norm(x)
        if not x or not _CORR_DOC.search(x) or x.lower() in seen:
            continue
        seen.add(x.lower())
        out.append({"type": "Date" if re.search(r"(?i)extension|\bdate", x) else "Other", "title": x[:160]})
    return out


def live_row(vals: dict, page: Page) -> dict | None:
    """One live notice from a row's fields (a table row's, or a reader's; None without a title or an identity)."""
    title = clean_title(vals.get("title"))
    ident = _fill(page.ident, vals)
    if not title or not ident:
        return None
    # no number of its own (NHIDCL's NIQs): the identity, unless that is the work itself
    ref = _fill(page.ref, vals) or (ident if len(ident) <= 60 else "")
    cost, cost_text = parse_cost(vals.get("cost"), page.cost_unit) if vals.get("cost") else (None, None)
    cost_label = vals.get("_cost_label") or "cost column"
    if cost is None:
        cost, cost_text = title_estimate(title)
        cost_label = "description"
    period_days, period_text = parse_period(vals.get("period"))

    def one(f):
        v = _norm(vals.get(f))
        if _ISO_DAY.fullmatch(v):
            return v
        d = parse_dates(v)
        return d[0] if d else None

    links = vals.get("_links") or []
    url = vals.get("url")
    if not url and page.link_text:
        url = next((h for t, h in links if re.search(page.link_text, t, re.I)), None)
    published, closing = one("published"), one("closing")
    closing_text = None
    if closing and published and closing[:10] < published[:10]:  # K-RIDE: published 07.12.2026, last date 06.01.2026
        closing_text, closing = _norm(vals.get("closing")), None
    return {"ident": ident, "ref": ref, "title": title, "unit": _norm(vals.get("unit")) or None,
            "node": _norm(vals.get("node")) or None, "org": _norm(vals.get("org")) or None,
            "published_at": published, "sale_to": one("sale_to"), "closing_at": closing,
            "closing_text": closing_text, "closing_from": vals.get("_closing_from"),
            "opening_at": one("opening"), "cost_inr": cost, "cost_text": cost_text,
            "cost_from": cost_label if cost else None, "period_days": period_days, "period_text": period_text,
            "tenderer_class": _norm(vals.get("tenderer_class")) or None,
            "state": _norm(vals.get("state")) or None, "category": _norm(vals.get("category")) or None,
            "url": url, "tender_no": _norm(vals.get("tender_no")) or None,
            "corrigenda": corrigenda_of(list(vals.get("_corrigenda") or []) + [t for t, _ in links])}


def award_row(vals: dict[str, str], page: Page) -> dict | None:
    """One awarded work: {ref, title, contractor, row_text} (None without a title or a contractor)."""
    title = _norm(vals.get("title"))
    contractor = clean_contractor(vals.get("contractor"))
    if not title or not contractor:
        return None
    return {"ref": _fill(page.ref, vals) or None, "title": title, "contractor": contractor,
            "row_text": " | ".join(v for v in (_norm(vals.get("ref")), title, contractor) if v)}


def dedupe(rows: list[dict]) -> list[dict]:
    """Rows listed twice (same identity and title) become one; one identity with two titles keeps both (the second
    gets a suffix from its title)."""
    seen: dict[str, dict] = {}
    out = []
    for r in rows:
        k = native_id(r["ident"])
        prev = seen.get(k)
        if prev is not None and _norm(prev["title"]).lower() == _norm(r["title"]).lower():
            continue
        if prev is not None:
            r = {**r, "ident": f"{r['ident']}-{hashlib.sha1(r['title'].encode()).hexdigest()[:6]}"}
        seen.setdefault(k, r)
        out.append(r)
    return out


# ---------------------------------------------------------------------------
# the agencies' own lists that are not an HTML table (pure parsers + the requests their pages make)
# ---------------------------------------------------------------------------

@dataclass
class PageRead:
    rows: list[dict]  # {field: text} (+ url, _corrigenda, _cost_label, _closing_from)
    evidence: bytes | None  # what goes to the raw store: the whitelisted rows (JSON) or the list's own html
    ext: str
    url: str
    is_list: bool  # the answer was the list (an empty list included), not an error or another page
    complete: bool = True  # every row of the list was read (else nothing is delisted)


def _text_of(html_text: str | None) -> str:
    """Plain text of an HTML fragment (RVNL's rich-text fields)."""
    if not html_text:
        return ""
    node = LexborHTMLParser(f"<div>{html_text}</div>").css_first("div")
    return _norm(unescape(node.text(separator=" "))) if node is not None else ""


def _evidence(rows: list[dict]) -> bytes:
    keep = [{k: v for k, v in r.items() if not k.startswith("_") or k == "_corrigenda"} for r in rows]
    return json.dumps(keep, ensure_ascii=False, indent=0).encode()


# -- NHAI (nhai.gov.in -> Tenders: the Angular page's own call) -------------------------------------------------------

NHAI_FORM = {"language": "en", "tender_no": "", "title": "", "bid_from_date": "", "bid_to_date": "", "category_id": "",
             "department_id": "", "captcha_page": "0", "verification": ""}  # the page's form as it loads and pages


def nhai_tender_url(node: str) -> str:
    """The tender's own page as NHAI's list opens it: "/#/tender-detail/" + encodeURI(btoa(id))."""
    return "https://nhai.gov.in/#/tender-detail/" + quote(base64.b64encode(node.encode()).decode(), safe="=+/")


def nhai_rows(data: dict) -> list[dict]:
    """Rows of one answer of NHAI's tender list: {node, ref, title, published, closing, opening, url}. The list's
    publish times read "05:30:00" (midnight UTC shown in IST): the day only is kept."""
    out = []
    for x in data.get("list") or []:
        node = str(x.get("id") or "").strip()
        if not node.isdigit():
            continue
        day_of = lambda k: (_norm(x.get(k)) or "")[:10]  # noqa: E731
        out.append({"node": node, "ref": _norm(unescape(x.get("tender_no") or "")),
                    "title": _norm(unescape(x.get("title") or "")), "published": day_of("publish_date"),
                    "closing": day_of("bid_submission_end_date"), "opening": day_of("bid_opening_date"),
                    "url": nhai_tender_url(node)})
    return out


def read_nhai(client: PoliteClient, page: Page) -> PageRead:
    rows: list[dict] = []
    total = listed = n = 0
    while n < page.max_pages:
        form = {**NHAI_FORM, "index": str(n), "totalrecord": str(page.per_page)}
        f = client.post(page.url, files={k: (None, v) for k, v in form.items()})
        try:
            data = json.loads(f.content)
        except ValueError:
            return PageRead(rows, None, "json", page.url, is_list=False)
        if not isinstance(data, dict) or not data.get("_resultflag"):
            return PageRead(rows, None, "json", page.url, is_list=False)
        total = int(data.get("total_count") or 0)
        listed += len(data.get("list") or [])
        rows += nhai_rows(data)
        n += 1
        if not data.get("list") or n * page.per_page >= total:
            break
    return PageRead(rows, _evidence(rows), "json", page.url, is_list=True, complete=listed >= total)


def nhai_detail(data: dict) -> dict:
    """What a tender's detail adds to its list row: the publication day and the corrigenda / addenda by name."""
    d = data.get("detail") or {}
    dates = (d.get("important_dates") or [{}])[0] or {}
    labels = [_norm(x.get("description")) for x in d.get("other_documents") or [] if isinstance(x, dict)]
    pub = _norm(dates.get("Date Published"))[:10]
    return {"published_at": pub if _ISO_DAY.fullmatch(pub) else None, "corrigenda": [x for x in labels if x]}


def fetch_nhai_detail(client: PoliteClient, page: Page, row: dict) -> dict:
    f = client.post(urljoin(page.url, "tenderdetail"), files={"language": (None, "en"), "nid": (None, row["node"])})
    data = json.loads(f.content)
    if not isinstance(data, dict) or not data.get("_resultflag"):
        raise FetchError(f"NHAI tender detail {row['node']}: {str(data)[:80]}")
    return nhai_detail(data)


# -- RVNL (rvnl.org -> Tenders -> Active Tenders: the page's own JSON) -----------------------------------------------

_ESTIMATE_RVNL = re.compile(r"(?:estimated|approximate)\s+cost(?:\s+of\s+(?:the\s+)?work)?\s*[:\-]?\s*"
                            r"((?:₹|rs\.?|inr)\s*[\d,]+(?:\.\d+)?(?:\s*(?:/-|lakhs?|crores?|cr))?)", re.I)
_BID_DUE_RVNL = re.compile(r"submi\w*.{0,140}?(\d{1,2}/\d{1,2}/\d{4})", re.I | re.S)


def rvnl_rows(data: list) -> list[dict]:
    """Rows of RVNL's active tenders: {node, ref, title, category, published, sale_to, closing, cost}. Only these are
    read; the notice summary is read for the estimate and the bid due date and then dropped (it carries the contact
    officer's e-mail and phone). The page's own dates are the document sale's ("Opening / Closing Date of Sale");
    the bid due date is the summary's ("Dead-line for submission of bids ... 18/12/2026"), else the sale's close."""
    out = []
    for x in data if isinstance(data, list) else []:
        if not isinstance(x, dict) or str(x.get("is_active", "1")) != "1":
            continue
        summary = re.sub(r"\s*/\s*", "/", _text_of(x.get("Summary")))
        est = _ESTIMATE_RVNL.search(summary)
        due = _BID_DUE_RVNL.search(summary)
        due_iso = parse_dates(due.group(1)) if due else []
        row = {"node": _norm(str(x.get("Tendercode") or "")), "ref": _norm(x.get("Tenderno")),
               "title": _text_of(x.get("Tender_Detail")), "category": _norm(x.get("Tender_Item")),
               "published": _norm(x.get("ODOS")), "sale_to": _norm(x.get("CDOS")),
               "closing": due_iso[0] if due_iso else _norm(x.get("CDOS")),
               "_closing_from": "the notice" if due_iso else "the closing date of sale",
               "cost": est.group(1) if est else "", "_cost_label": "notice"}
        if row["node"] and row["title"]:
            out.append(row)
    return out


def read_rvnl(client: PoliteClient, page: Page) -> PageRead:
    f = client.get(page.url)
    try:
        data = json.loads(f.content)
    except ValueError:
        return PageRead([], None, "json", page.url, is_list=False)
    if not isinstance(data, list):
        return PageRead([], None, "json", page.url, is_list=False)
    rows = rvnl_rows(data)
    for r in rows:
        r["url"] = "https://rvnl.org/active-tenders"
    return PageRead(rows, _evidence(rows), "json", page.url, is_list=True)


# -- NHSRCL (nhsrcl.in -> Tenders -> Active Tenders: one tab of tender items) ---------------------------------------

_NHSRCL_NIT = re.compile(r"date\s+of\s+nit\s*:?\s*(.+)", re.I)
_NHSRCL_DUE = re.compile(r"last\s+date\s+of\s+submission\s*:?\s*(.+)", re.I)


def nhsrcl_rows(html: str) -> tuple[list[dict], bool]:
    """(rows, is the list) of NHSRCL's "Active Tenders" tab (#tab1): {ref, title, published, closing, _corrigenda}
    (the addenda by name from the item's document list)."""
    tree = LexborHTMLParser(html)
    tab = tree.css_first("#tab1")
    if tab is None or "active tenders" not in _norm(tab.text(separator=" ")).lower():
        return [], False
    out = []
    for item in tab.css(".tender-item"):
        h3 = item.css_first("h3")
        p = item.css_first("p")
        if h3 is None or p is None:
            continue
        ptxt = _norm(p.text(separator=" "))
        title = re.split(r"(?i)for detailed tender document", re.sub(r"(?i)^tender title\s*-\s*", "", ptxt))[0]
        row = {"ref": _norm(h3.text()), "title": _norm(title).strip(" -")}
        for span in item.css(".tender-meta span"):
            t = _norm(span.text(separator=" "))
            if m := _NHSRCL_NIT.search(t):
                row["published"] = m.group(1)
            elif m := _NHSRCL_DUE.search(t):
                row["closing"] = m.group(1)
        docs = []
        for a in item.css("[data-pdfs]"):
            try:
                docs += [d.get("name") or "" for d in json.loads(a.attributes.get("data-pdfs") or "[]")]
            except ValueError:
                pass
        row["_corrigenda"] = docs
        if row["ref"] and row["title"]:
            out.append(row)
    return out, True


def read_nhsrcl(client: PoliteClient, page: Page) -> PageRead:
    f = client.get(page.url)
    rows, is_list = nhsrcl_rows(f.text)
    for r in rows:
        r["url"] = str(f.url)
    return PageRead(rows, _evidence(rows) if is_list else None, "json", str(f.url), is_list=is_list)


# -- NHIDCL (nhidcl.com -> a tender's own page: key dates and corrigenda) -------------------------------------------

def nhidcl_detail(html: str) -> dict:
    """{published_at (the NIT date), corrigenda (the additional documents by name), dates: {what: (date, revised)}}
    from an NHIDCL tender page."""
    tree = LexborHTMLParser(html)
    out: dict = {"published_at": None, "corrigenda": [], "dates": {}}
    for tb in tree.css("table"):
        heads = [cell_text(c).lower() for c in tb.css("th")]
        if heads[:3] == ["title", "date", "revised date"]:
            cells = [cell_text(c) for c in tb.css("td")]
            for i in range(0, len(cells) - 2, 3):
                what, d0, d1 = cells[i:i + 3]
                p0, p1 = parse_dates(d0), parse_dates(d1)
                out["dates"][what] = (p0[0] if p0 else None, p1[0] if p1 else None)
                if re.fullmatch(r"(?i)nit", what) and p0:
                    out["published_at"] = p0[0]
        elif heads and "additional documents" in heads[0]:
            out["corrigenda"] += [_norm(a.text()) for a in tb.css("a") if _norm(a.text())]
    return out


def fetch_detail(client: PoliteClient, page: Page, row: dict) -> dict:
    if page.detail == "nhai_api":
        return fetch_nhai_detail(client, page, row)
    return nhidcl_detail(client.get(row["url"]).text)


# -- RITES (www.rites.com/tender -> POST /Home/GetTenderForPublic) -------------------------------------------------

RITES_FORM = {
    "columns[0][data]": "", "columns[0][name]": "", "columns[0][searchable]": "true",
    "columns[0][orderable]": "false", "columns[0][search][value]": "", "columns[0][search][regex]": "false",
    "columns[1][data]": "tenderId", "columns[1][name]": "", "columns[1][searchable]": "true",
    "columns[1][orderable]": "true", "columns[1][search][value]": "", "columns[1][search][regex]": "false",
    "order[0][column]": "1", "order[0][dir]": "desc",
    "search[value]": "", "search[regex]": "false",
}


# RITES's list also carries its own overseas partner EOIs ("Request for Expression of Interest for selection of
# professional entity as RITES' Associate and Partner ... for the business of which RITES may be interested in ...
# Europe / the Americas / the SADC region / Central & West Africa"): they are not works in India, so they are not
# live tenders (review 2026-12-10). Matched on the title, which is the English work description.
_RITES_OVERSEAS = re.compile(r"associate\s+and\s+partner|\b(?:europe|americas?|sadc|west\s+africa)\b", re.I)


def rites_tender_url(node: str) -> str:
    """The tender's own page as RITES's Tenders list opens it: "/tender?TID=" + tenderId."""
    return f"https://www.rites.com/tender?TID={quote(node, safe='')}"


def _rites_doc_labels(download_html: str | None) -> list[str]:
    dl = unescape(download_html or "")
    if not dl:
        return []
    tree = LexborHTMLParser(f"<div>{dl}</div>")
    labels = [_norm(d.text(separator=" ")) for d in tree.css(".row > div:first-child")]
    if not labels:
        labels = [_norm(a.text(separator=" ")) for a in tree.css("a")]
    return [x for x in labels if x and x.lower() not in {"view", "download", "view or download"}]


def rites_rows(data: dict) -> list[dict]:
    """Rows of RITES's DataTables tender list: {node, ref, tender_no, title, published, closing, opening, cost,
    _corrigenda}. Whitelisted fields only (never createdBy, cipAddress, updatedBy, uipAddress)."""
    out = []
    for x in data.get("data") or []:
        if not isinstance(x, dict):
            continue
        node = str(x.get("tenderId") or "").strip()
        if not node.isdigit():
            continue
        title = _norm(unescape(x.get("workDescription") or x.get("tenderTitle") or ""))
        if not title:
            continue
        ref = _norm(unescape(x.get("tenderRefNo") or ""))
        idnew = _norm(unescape(x.get("tenderidnew") or ""))
        cppp_m = _CPPP_ID.search(idnew)
        val = _norm(str(x.get("tenderValue") or ""))
        vtype = _norm(x.get("tenderValueType") or "") or "INR"
        cost = f"{vtype} {val}" if val and not re.fullmatch(r"0+(?:\.0+)?", val) else ""
        labels = _rites_doc_labels(x.get("download"))
        if ct := _norm(unescape(x.get("corrigendumTitle") or "")):
            labels.append(ct)
        out.append({
            "node": node, "ref": ref, "tender_no": cppp_m.group(0) if cppp_m else "", "title": title,
            "published": _norm(x.get("firstAnnouncementDate") or x.get("publishedDate") or ""),
            "closing": _norm(x.get("lastDateForSubmission") or ""),
            "opening": _norm(x.get("openingDate") or ""),
            "cost": cost, "_cost_label": "API", "_corrigenda": labels, "url": rites_tender_url(node),
        })
    return out


def read_rites(client: PoliteClient, page: Page) -> PageRead:
    rows: list[dict] = []
    total = listed = n = 0
    while n < page.max_pages:
        form = {**RITES_FORM, "draw": str(n + 1), "start": str(n * page.per_page), "length": str(page.per_page)}
        f = client.post(page.url, data=form)
        try:
            data = json.loads(f.content)
        except ValueError:
            return PageRead(rows, None, "json", page.url, is_list=False)
        if not isinstance(data, dict) or not isinstance(data.get("data"), list) or "recordsTotal" not in data:
            return PageRead(rows, None, "json", page.url, is_list=False)
        total = int(data.get("recordsTotal") or 0)
        batch = data["data"]
        listed += len(batch)
        rows += rites_rows(data)
        n += 1
        if not batch or listed >= total:
            break
    return PageRead(rows, _evidence(rows), "json", page.url, is_list=True, complete=listed >= total)


# -- KPPP (kppp.karnataka.gov.in -> Live Tenders: the Angular search's own JSON) ------------------------------------

KPPP_LIVE = "https://kppp.karnataka.gov.in/#/portal/searchTender/live"  # the public page (no per-tender address)
# the search form as the Live Tenders page sends it, with every department and tender type (OPEN, RESERVED,
# RESTRICTED: the page asks one at a time) and no other filter
KPPP_SEARCH = {"tenderNumber": None, "status": "PUBLISHED", "deptId": None, "publishedFromDate": None,
               "publishedToDate": None, "tenderType": None, "title": None, "ecv": None, "location": None,
               "tenderClosureFromDate": None, "tenderClosureToDate": None}
_KPPP_TIME = re.compile(r"(\d{2})-(\d{2})-(\d{4})(?:\s+(\d{2}):(\d{2}))?")


def _kppp_time(text) -> str:
    """'24-12-2026 16:00:00' -> '2026-12-24T16:00' (KPPP prints day-month-year and IST time); '' when absent."""
    m = _KPPP_TIME.fullmatch(_norm(str(text or ""))[:16])
    if not m:
        return ""
    d, mo, y, hh, mm = m.groups()
    return f"{y}-{mo}-{d}" + (f"T{hh}:{mm}" if hh else "")


def kppp_category(url: str) -> str:
    """WORKS | SERVICES from the search URL (.../portal-service/works/search-eproc-tenders)."""
    return "SERVICES" if "/services/" in url else "WORKS"


def kppp_rows(data: list) -> list[dict]:
    """Rows of one answer of KPPP's tender search: {node, ref, title, org, unit, category, published, closing, cost}.
    Whitelisted fields only (tenderNumber, title / description, deptName, locationName, categoryText, publishedDate,
    tenderClosureDate, ecv, nitId); a hidden ECV (null) is no estimate."""
    out = []
    for x in data if isinstance(data, list) else []:
        if not isinstance(x, dict) or (x.get("status") or "PUBLISHED") != "PUBLISHED":
            continue
        ref = _norm(x.get("tenderNumber"))
        title = _norm(unescape(x.get("title") or "")) or _norm(unescape(x.get("description") or ""))
        if not ref or not title:
            continue
        ecv = x.get("ecv")
        cost = f"INR {ecv}" if isinstance(ecv, (int, float)) and not isinstance(ecv, bool) and ecv > 0 else ""
        out.append({"node": _norm(str(x.get("nitId") or "")), "ref": ref, "title": title,
                    "org": _norm(x.get("deptName")), "unit": _norm(x.get("locationName")),
                    "category": _norm(x.get("categoryText")), "published": _kppp_time(x.get("publishedDate")),
                    "closing": _kppp_time(x.get("tenderClosureDate")), "cost": cost, "_cost_label": "ECV",
                    "url": KPPP_LIVE})
    return out


def read_kppp(client: PoliteClient, page: Page) -> PageRead:
    """Every published tender of one category, `per_page` at a time (newest first). A read is whole when it saw as
    many distinct tenders as the list's X-Total-Count header says. A tender published or withdrawn while paging
    shifts the pages (a row read twice, or one skipped): the list is then read once more, and is whole only if that
    second read is; else nothing is delisted that run. The rows are those of both reads."""
    body = {**KPPP_SEARCH, "category": kppp_category(page.url)}
    if body["category"] == "WORKS":
        body["workCategoryId"] = None  # the works form's sub-category (the page drops it for services)
    rows: dict[str, dict] = {}
    complete = False
    for _read in range(2):
        seen: set[str] = set()  # the tenders this read listed (by number), whatever kppp_rows keeps of them
        total, n = -1, 0
        while n < page.max_pages:
            f = client.post(page.url, params={"page": n, "size": page.per_page, "order-by-tender-publish": "true"},
                            json=body, headers={"Accept": "application/json"})
            try:
                data = json.loads(f.content)
            except ValueError:
                return PageRead(list(rows.values()), None, "json", page.url, is_list=False)
            count = {k.lower(): v for k, v in (f.headers or {}).items()}.get("x-total-count", "")
            if not isinstance(data, list) or not str(count).strip().isdigit():
                return PageRead(list(rows.values()), None, "json", page.url, is_list=False)
            total = int(count)
            for r in kppp_rows(data):
                rows.setdefault(r["ref"], r)
            seen |= {_norm(x.get("tenderNumber")) or str(x.get("nitId")) for x in data if isinstance(x, dict)}
            n += 1
            if not data or n * page.per_page >= total:
                break
        complete = len(seen) >= total
        if complete:
            break
    out = list(rows.values())
    return PageRead(out, _evidence(out), "json", page.url, is_list=True, complete=complete)


API_READERS = {"nhai_api": read_nhai, "rvnl_api": read_rvnl, "nhsrcl_list": read_nhsrcl, "rites_api": read_rites,
               "kppp_api": read_kppp}


# ---------------------------------------------------------------------------
# crawl
# ---------------------------------------------------------------------------

def _clean_table_html(table_html: str, title: str) -> tuple[bytes, int]:
    from .state_expressway_common import redact
    clean, n = redact(table_html)
    return (f"<!doctype html><meta charset=\"utf-8\"><title>{title}</title>\n{clean}").encode(), n


class SiteCrawler:
    """One site's pages in one run."""

    def __init__(self, site: Site, defaults: dict, *, transport=None, sleep=time.sleep, respect_robots: bool = True,
                 rules=None):
        self.site = site
        self.defaults = defaults
        self.transport = transport
        self.sleep = sleep
        self.respect_robots = respect_robots
        self._rules = rules
        self._crawler = None

    @property
    def portal(self) -> SitePortal:
        s = self.site
        return SitePortal(key=s.key, name=s.name, app=s.site, state=s.state, short=s.label,
                          page_url=s.live_url or s.site, **{d: getattr(s, d) for d in OVERRIDES})

    def meta_crawler(self) -> PortalCrawler:
        if self._crawler is None:
            rules = self._rules if self._rules is not None else load_portals().rules
            self._crawler = PortalCrawler(self.portal, rules)
        return self._crawler

    def tid(self, row: dict) -> str:
        return f"{self.site.key}:{native_id(row['ident'])}"

    def _client(self, eng, run_id) -> PoliteClient:
        iv = max(float(self.defaults.get("min_interval", MIN_INTERVAL)), MIN_INTERVAL)
        for p in self.site.pages:
            host = urlsplit(p.url).netloc
            if config.HOST_MIN_INTERVAL.get(host, 0) < iv:
                config.HOST_MIN_INTERVAL[host] = iv
        transport = self.transport
        if transport is None and self.site.tls == "pinned":
            import httpx

            from .nhidcl_status import ssl_context
            transport = httpx.HTTPTransport(verify=ssl_context(), retries=0)
        return PoliteClient(self.site.key, run_id, engine=eng, store=False, transport=transport, sleep=self.sleep,
                            respect_robots=self.respect_robots, max_retries=2, timeout=60)

    def _read_api(self, eng, client, page: Page, counts: dict) -> tuple[list[dict], bool, object]:
        """(rows, is the list, stored evidence) of a page read by a non-table reader."""
        got = API_READERS[page.reader](client, page)
        counts["pages"] += 1
        stored = None
        if got.is_list and got.evidence is not None:
            blob, n = (got.evidence, 0) if got.ext == "json" else _clean_table_html(got.evidence.decode(), self.site.name)
            counts["redacted_values"] += n
            stored = client.store_content(got.url, blob, status=200, content_type=f"application/{got.ext}",
                                          ext=got.ext, compress=True, engine=eng)
        if got.is_list and not got.complete:
            counts["incomplete_lists"] = counts.get("incomplete_lists", 0) + 1
        return got.rows, got.is_list and got.complete, stored

    def _details(self, eng, ctx, client, rows: list[dict], counts: dict) -> None:
        """A live row's own page (page.detail), for open rows only: publication day, corrigenda, revised dates. A row
        whose page is not read this run keeps what the last read gave (carried from the stored detail)."""
        s = self.site
        with eng.connect() as conn:
            held = {t.tender_id: db.loads(t.detail, {}) or {} for t in conn.execute(
                select(db.tenders.c.tender_id, db.tenders.c.detail).where(db.tenders.c.source == s.key))}
        observed = db.now_iso()
        budget: dict[int, int] = {}
        for r in rows:
            page: Page = r["_page"]
            if not page.detail:
                continue
            prev = held.get(self.tid(r)) or {}
            fetch = (not expired(r.get("closing_at"), observed) and (r.get("url") or r.get("node"))
                     and budget.get(id(page), 0) < page.max_details)
            got = None
            if fetch:
                budget[id(page)] = budget.get(id(page), 0) + 1
                try:
                    got = fetch_detail(client, page, r)
                    counts["details"] = counts.get("details", 0) + 1
                except (Blocked, RobotsDisallowed):
                    raise
                except (FetchError, ValueError, KeyError) as exc:
                    counts["detail_errors"] = counts.get("detail_errors", 0) + 1
                    ctx.log(f"[{s.key}] detail of {r['ref']}: {str(exc)[:120]}")
            if got is None:  # not read this run: what the last read gave
                if prev.get("corrigenda") and not r["corrigenda"]:
                    r["corrigenda"] = prev["corrigenda"]
                r["published_at"] = r.get("published_at") or prev.get("published_at")
                continue
            r["published_at"] = r.get("published_at") or got.get("published_at")
            r["corrigenda"] = corrigenda_of([c["title"] for c in r["corrigenda"]] + list(got.get("corrigenda") or []))

    def _twins(self, eng) -> dict[str, str]:
        """{reference number or CPPP tender id: tender id} of the agency's tenders held from other sources (org_match)."""
        if not self.site.org_match:
            return {}
        rx = re.compile(self.site.org_match)
        out: dict[str, str] = {}
        with eng.connect() as conn:
            for t in conn.execute(select(db.tenders.c.tender_id, db.tenders.c.org, db.tenders.c.ref_no)
                                  .where(db.tenders.c.source != self.site.key)):
                if not rx.search(t.org or ""):
                    continue
                native = t.tender_id.split(":", 1)[-1]
                if _CPPP_ID.fullmatch(native):
                    out.setdefault(native, t.tender_id)
                if t.ref_no and not weak_ref(t.ref_no):
                    out.setdefault(norm_ref(t.ref_no), t.tender_id)
        return out

    @staticmethod
    def twin_of(r: dict, twins: dict[str, str]) -> str | None:
        """The held tender a row is the same as: its CPPP tender id (a column, or printed in the reference or the
        title), else its reference number."""
        for text in (r.get("tender_no"), r.get("ref"), r.get("title")):
            for m in _CPPP_ID.finditer(text or ""):
                hit = twins.get(m.group(0).replace(" ", ""))
                if hit:
                    return hit
        ref = r.get("ref")
        return twins.get(norm_ref(ref)) if ref and not weak_ref(ref) else None

    def run(self, eng, ctx: CrawlContext, opts: dict | None = None) -> SourceResult:
        s = self.site
        counts = {k: 0 for k in ("pages", "listed", "kept", "not_transport_dropped", "overseas_eoi_dropped",
                                 "new_tenders", "new_versions", "delisted", "with_cost", "awards", "redacted_values",
                                 "errors", "expired_on_page", "same_as_held")}
        t0 = time.monotonic()
        fetched: dict[str, object] = {}
        live_rows: list[dict] = []
        live_read = live_failed = False  # every live page read as the list (else nothing is delisted)
        awards: list[tuple[Page, str, list[dict], object]] = []
        client = self._client(eng, ctx.run_id)
        try:
            for page in s.pages:
                if page.reader != "table":
                    try:
                        vals, whole, stored = self._read_api(eng, client, page, counts)
                    except RobotsDisallowed as exc:
                        self._status(eng, "robots", str(exc), counts, t0)
                        return SourceResult("blocked", f"{s.key}: {exc}", counts, reason=ROBOTS)
                    except Blocked as exc:
                        self._status(eng, "blocked", str(exc), counts, t0)
                        return SourceResult("blocked", f"{s.key}: {exc}", counts, reason=BLOCKED)
                    except FetchError as exc:
                        counts["errors"] += 1
                        live_failed = True
                        ctx.log(f"[{s.key}] {page.url}: {str(exc)[:160]}")
                        continue
                    if not whole:
                        counts["errors"] += 1
                        live_failed = True
                        ctx.log(f"[{s.key}] {page.url}: the answer was not the whole list ({len(vals)} rows read)")
                        if not vals:
                            continue
                    live_read = True
                    rows = [r for r in (live_row(v, page) for v in vals) if r]
                    for r in rows:
                        r["_page"], r["_fetch_id"] = page, stored.id if stored else None
                    live_rows += rows
                    continue
                f = fetched.get(page.url)
                if f is None:
                    try:
                        f = client.get(page.url)
                    except RobotsDisallowed as exc:
                        self._status(eng, "robots", str(exc), counts, t0)
                        return SourceResult("blocked", f"{s.key}: {exc}", counts, reason=ROBOTS)
                    except Blocked as exc:
                        self._status(eng, "blocked", str(exc), counts, t0)
                        return SourceResult("blocked", f"{s.key}: {exc}", counts, reason=BLOCKED)
                    except FetchError as exc:
                        counts["errors"] += 1
                        live_failed |= page.kind == "live"
                        ctx.log(f"[{s.key}] {page.url}: {str(exc)[:160]}")
                        continue
                    fetched[page.url] = f
                    counts["pages"] += 1
                html = f.text
                vals, table_html = read_table(html, page)
                is_list = bool(table_html) or bool(page.list_marker and re.search(page.list_marker, html))
                if not is_list:
                    counts["errors"] += 1
                    live_failed |= page.kind == "live"
                    ctx.log(f"[{s.key}] {page.url}: no {page.kind} table and not the list page (layout change?)")
                    continue
                stored = None
                if table_html:
                    blob, n = _clean_table_html(table_html, f"{s.name}: {page.kind}")
                    counts["redacted_values"] += n
                    stored = client.store_content(str(f.url), blob, status=f.status, content_type="text/html",
                                                  ext="html", compress=True, engine=eng)
                if page.kind == "live":
                    live_read = True
                    rows = [r for r in (live_row(v, page) for v in vals) if r]
                    for r in rows:
                        r["_page"], r["_fetch_id"] = page, stored.id if stored else None
                    live_rows += rows
                else:
                    awards.append((page, str(f.url), [r for r in (award_row(v, page) for v in vals) if r], stored))
            live_complete = live_read and not live_failed
            if any(p.detail for p in s.pages):
                self._details(eng, ctx, client, live_rows, counts)
            if s.live_url:
                self._store_live(eng, ctx, live_rows, live_complete, counts)
            for page, url, rows, stored in awards:
                if rows:  # an award list that reads empty today removes nothing: an award once listed stays true
                    self._store_awards(eng, page, url, rows, stored, counts)
        finally:
            client.close()
        wanted = len({p.url for p in s.pages})
        status = "open" if counts["pages"] == wanted and not counts["errors"] else (
            "partial" if counts["pages"] else "unreachable")
        reason = None if status == "open" else (f"{counts['errors']} page errors" if counts["errors"] else UNREACHABLE)
        self._status(eng, status, reason, counts, t0, read=live_complete)
        old = counts["expired_on_page"]
        detail = (f"{s.key}: {counts['kept'] - old} live tenders kept of {counts['listed']} listed ({counts['new_tenders']} new, "
                  f"{counts['delisted']} delisted, {counts['not_transport_dropped']} not transport, "
                  + (f"{counts['overseas_eoi_dropped']} overseas partner EOI, "
                     if counts["overseas_eoi_dropped"] else "")
                  + f"{counts['with_cost']} with a published estimate"
                  + (f", {old - counts.get('undated_old', 0)} listed past their closing day" if old else "")
                  + (f", {counts['undated_old']} with no closing day and published over {UNDATED_OPEN_DAYS} days ago or "
                     "not dated" if counts.get("undated_old") else "") + (" (stored as closed)" if old else "")
                  + (f", {counts['same_as_held']} also held from CPPP / GePNIC" if counts["same_as_held"] else "")
                  + f"); {counts['awards']} awards; "
                  + (f"{counts.get('details', 0)} tender pages read; " if any(p.detail for p in s.pages) else "")
                  + f"{time.monotonic() - t0:.0f} s")
        res = "works" if status == "open" else ("partial" if status == "partial" else "unreachable")
        return SourceResult(res, detail, counts, reason=None if res == "works" else (reason or UNREACHABLE))

    def _status(self, eng, status: str, reason: str | None, counts: dict, t0: float, read: bool = False) -> None:
        """portal_status of the site (the citizen tender files' portal); last_ok_at moves only when its live list was
        really read (a page that answered without the list is not a read)."""
        if not self.site.live_url:
            return
        now = db.now_iso()
        row = {"portal": self.site.key, "name": f"{self.site.name} (own website)", "state": self.site.state,
               "app_url": self.site.live_url, "status": status, "reason": reason, "checked_at": now,
               "run_seconds": round(time.monotonic() - t0, 1), "counts": db.dumps(counts), "orgs_total": 1,
               "orgs_selected": 1, "tenders_total": counts.get("listed"), "tenders_selected": counts.get("kept")}
        upd = [k for k in row if k != "portal"]
        if read:
            row["last_ok_at"] = now
            upd.append("last_ok_at")
        with eng.begin() as conn:
            db.upsert(conn, db.portal_status, row, ["portal"], upd)

    # -- live notices -----------------------------------------------------------
    def _store_live(self, eng, ctx, rows: list[dict], complete: bool, counts: dict) -> None:
        from ..costs import emit_cost, tender_mode
        from ..tender_class import simple_kind
        from .cppp import _supersede, change_events, diff_snapshots, fingerprint, snapshot_of, tender_stage

        s = self.site
        src = s.key
        counts["listed"] = len(rows)
        rows = dedupe(rows)
        mc = self.meta_crawler()
        mc.gazetteer(eng)  # loaded before any write transaction
        decisions: dict[str, object] = {}  # per org: the site's, or each row's own (KPPP's departments)
        with eng.connect() as conn:
            prev = {r.tender_id: r for r in conn.execute(select(db.tenders).where(db.tenders.c.source == src))}
            last: dict[str, tuple[int, dict]] = {}
            for v in conn.execute(select(db.tender_versions.c.tender_id, db.tender_versions.c.version,
                                         db.tender_versions.c.snapshot).where(
                    db.tender_versions.c.tender_id.in_(select(db.tenders.c.tender_id).where(db.tenders.c.source == src)))):
                if v.tender_id not in last or v.version > last[v.tender_id][0]:
                    last[v.tender_id] = (v.version, db.loads(v.snapshot))
        twins = self._twins(eng)
        observed = db.now_iso()
        seen: set[str] = set()
        for r in rows:
            r = {**r, **scrub({k: r[k] for k in ("title", "ref", "unit") if r.get(k)})}
            page: Page = r["_page"]
            if page.reader == "rites_api" and _RITES_OVERSEAS.search(r["title"]):
                counts["overseas_eoi_dropped"] += 1
                continue
            org = r.get("org") or s.org
            if org not in decisions:
                decisions[org] = mc.decision_for(org)[0]
            decision = decisions[org]
            keep, _sec = keep_row(decision, r["title"])
            if not keep:
                counts["not_transport_dropped"] += 1
                continue
            tid = self.tid(r)
            seen.add(tid)
            chain = f"{org}||{r['unit']}" if r.get("unit") else org
            same_as = self.twin_of(r, twins)
            counts["same_as_held"] += bool(same_as)
            detail = {
                "source_kind": "site", "source_page": r.get("url") or page.url, "source_label": s.label,
                "work_description": r["title"], "ref_no": r["ref"] or None, "location": r.get("state") or s.location or None,
                "office": r.get("unit"), "published_at": r.get("published_at"), "sale_to": r.get("sale_to"),
                "bid_submission_end_at": r.get("closing_at"), "bid_opening_at": r.get("opening_at"),
                "closing_as_printed": r.get("closing_text"), "closing_from": r.get("closing_from"),
                "tender_value": r.get("cost_inr"), "tender_value_text": r.get("cost_text"),
                "tender_value_from": r.get("cost_from"), "period_days": r.get("period_days"),
                "period_text": r.get("period_text"), "tenderer_class": r.get("tenderer_class"),
                "tender_category": r.get("category"), "cppp_tender_id": r.get("tender_no"), "same_as": same_as,
                "corrigenda": r.get("corrigenda") or [],
            }
            detail = {k: v for k, v in detail.items() if v is not None}
            status = "closed" if expired(r.get("closing_at"), observed) else "live"  # an old notice still listed
            if status == "live" and undated_old(r, observed):  # no closing day, and old or undated (K-RIDE's 2024-25)
                status = "closed"
                counts["undated_old"] = counts.get("undated_old", 0) + 1
            counts["expired_on_page"] += status == "closed"
            listing = {"title": r["title"], "ref_no": r["ref"] or None, "published_at": r.get("published_at"),
                       "closing_at": r.get("closing_at"), "opening_at": r.get("opening_at"), "org_chain": chain,
                       "status": status}
            last_v = last.get(tid)
            snap = snapshot_of(listing, detail, last_v[1] if last_v else None)
            snap["sale_to"] = r.get("sale_to")
            meta = mc.meta_row(eng, tid, r["title"], chain, detail, decision, org)
            stage, kind_label = tender_stage(r["title"])
            prow = prev.get(tid)
            with eng.begin() as conn:
                values = dict(source=src, org=org, org_chain=chain, ref_no=r["ref"] or None, title=r["title"],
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
                for ev in change_events(tid, r["title"], changes, observed, list_label=s.label):
                    ev["title"] = ev["title"].replace(" — detected by crawl", f" — seen on the {s.label}")
                    emit_event(conn, ctx, item_type="tender", item_id=tid, source=src, source_url=page.url, **ev)
                period = {"period_days": r.get("period_days"), "nit": {"period_text": r.get("period_text")}}
                for ev in listing_events(tid, {**r, "ref": r["ref"] or "no reference number"},
                                         period if r.get("period_days") else {}, s.label, stage, kind_label):
                    ev["evidence"] = ev["evidence"].replace("live tenders row", "list row").replace(
                        "NIT →", f"{s.label} list row → Time Allowed:")
                    emit_event(conn, ctx, item_type="tender", item_id=tid, source=src, source_url=page.url,
                               replace=True, **ev)
                _supersede(conn, tid, "bid_due_current", r.get("closing_at"))
                _supersede(conn, tid, "bid_opening_current", r.get("opening_at"))
                if r.get("cost_inr"):
                    counts["with_cost"] += 1
                    amount = r["cost_inr"]
                    mode = tender_mode(r["title"], None)
                    head = "PAC" if r.get("cost_from") == "cost column" else "estimate"
                    emit_cost(conn, ctx, item_type="tender", item_id=tid, key=f"tender_estimate:{amount}",
                              cost_kind="tender_estimate", amount_inr=amount,
                              basis="epc_contract" if mode == "EPC" else "unknown",
                              as_of_date=day(r.get("published_at")) or day(observed), incl_gst=None, source=src,
                              source_url=page.url, evidence=f"{s.label} list row: {head} {r.get('cost_text')}",
                              confidence=0.9, extractor="rule", raw_text=r.get("cost_text"),
                              data={"note": f"the published estimate put to tender, from the {r.get('cost_from')} "
                                            f"of the {s.label} list" + (f" ({page.cost_unit})" if page.cost_unit and
                                                                       r.get("cost_from") == "cost column" else ""),
                                    "contract_kind": simple_kind(r["title"], None), "mode": mode})
                db.upsert(conn, db.tender_meta, meta, ["tender_id"], [k for k in meta if k != "tender_id"])
        counts["kept"] = len(seen)
        if complete:
            self._delist(eng, ctx, prev, last, seen, observed, counts)

    def _delist(self, eng, ctx, prev, last, seen, observed, counts) -> None:
        from .cppp import fingerprint, tender_stage
        s = self.site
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
                           title=f"Tender no longer on the {s.label} list (closed, awarded or withdrawn)",
                           source=s.key, source_url=s.live_url, evidence="status live -> not_listed",
                           confidence=0.7, extractor="diff", data={"old": "live", "new": "not_listed"})
            counts["delisted"] += 1

    # -- awards ------------------------------------------------------------------
    def _store_awards(self, eng, page: Page, url: str, rows: list[dict], stored, counts: dict) -> None:
        from ..tender_class import sector
        from . import award_store as S

        s = self.site
        S.ensure_tables(eng)
        rows = [{**r, **scrub({k: r[k] for k in ("title", "ref") if r.get(k)})} for r in rows]
        lines = [r["row_text"] for r in rows]
        body = "\n".join(lines)
        now = db.now_iso()
        did = S.sid(s.key, url, "awarded")
        sha = hashlib.sha256(body.encode()).hexdigest()
        with eng.begin() as conn:
            old = conn.execute(select(S.award_documents).where(S.award_documents.c.id == did)).mappings().first()
            db.upsert(conn, S.award_documents, {
                "id": did, "source": s.key, "url": url, "kind": "site_awards",
                "title": f"{s.name}: awarded works ({len(rows)} rows)", "listing_url": page.url, "sha256": sha,
                "fetch_id": stored.id if stored else None, "path": stored.path if stored else None,
                "text": body, "parse": db.dumps({"rows": len(rows), "via": s.via}),
                "first_seen_at": old["first_seen_at"] if old else now, "last_checked_at": now,
                "last_changed_at": now if not old or old["sha256"] != sha else old["last_changed_at"],
                "status": "ok"}, ["id"], ["title", "sha256", "fetch_id", "path", "text", "parse", "last_checked_at",
                                          "last_changed_at", "status", "listing_url"])
            held = {r.id: r.first_seen_at for r in conn.execute(
                select(S.award_items.c.id, S.award_items.c.first_seen_at).where(S.award_items.c.doc_id == did))}
            done = set()
            for r in rows:  # upserted, never deleted: an award a later list leaves out stays true
                iid = S.sid(s.key, r.get("ref"), r["title"], r["contractor"])
                if iid in done:
                    continue
                done.add(iid)
                item = dict(
                    id=iid, source=s.key, doc_id=did, event_type="award", event_date=None, date_basis=None,
                    agency=s.label[:60], project=r["title"][:500], states=db.dumps([s.state] if s.state else []),
                    contractor=r["contractor"], quote=r["row_text"], quote_verified=r["row_text"] in body,
                    extractor="rule", entity_id=None, entity_kind=None, link_score=None, link_status="unlinked",
                    link_reasons=db.dumps([]), unlinked_reason=page.unlinked or "no record of ours names this work",
                    data=db.dumps({"tender_id": r.get("ref"), "sector": sector(r["title"]), "page": page.url,
                                   "last_listed": now[:10], "date_note": "the page prints no award date or value",
                                   "via": s.via}),
                    first_seen_at=held.get(iid) or now, updated_at=now)
                db.upsert(conn, S.award_items, item, ["id"], [k for k in item if k not in ("id", "first_seen_at")])
                counts["awards"] += 1


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------

def crawl(eng, opts: dict | None = None, *, log=print, config_path: Path | None = None, transport=None,
          sleep=time.sleep, respect_robots: bool = True, rules=None) -> dict:
    """Every enabled site (or opts["sites"]); returns {status, detail, sites: {key: result}}."""
    from ..pipeline import finish_run, start_run

    opts = opts or {}
    cfg = load_config(config_path)
    wanted = opts.get("sites") or [k for k, s in cfg.sites.items() if s.enabled]
    unknown = [k for k in wanted if k not in cfg.sites]
    if unknown:
        raise KeyError(f"unknown site(s) {unknown}; known: {', '.join(cfg.sites)}")
    run_id = start_run(eng, RUN_SOURCE)
    ctx = CrawlContext(run_id=run_id, engine=eng, projects=[], log=log)
    results: dict[str, dict] = {}
    for k in wanted:
        site = cfg.sites[k]
        if not site.enabled:
            results[k] = {"status": "skipped", "detail": f"disabled in config ({site.status}): {site.note}"}
            continue
        try:
            res = SiteCrawler(site, cfg.defaults, transport=transport, sleep=sleep, respect_robots=respect_robots,
                              rules=rules).run(eng, ctx, opts)
            results[k] = {"status": res.status, "detail": res.detail, "counts": res.counts, "reason": res.reason}
        except Exception as exc:  # noqa: BLE001 - one broken site must not stop the others
            results[k] = {"status": "error", "detail": f"{type(exc).__name__}: {exc}"}
        log(f"[{k}] -> {results[k]['status']}: {results[k]['detail']}")
    ran = [r for r in results.values() if r["status"] != "skipped"]
    ok = [r for r in ran if r["status"] == "works"]
    status = "works" if ran and len(ok) == len(ran) else ("partial" if any(
        r["status"] in ("works", "partial") for r in ran) else "unreachable")
    detail = "; ".join(f"{k}: {r['status']}" for k, r in results.items())
    with eng.begin() as conn:
        db.set_source_status(conn, RUN_SOURCE, status, detail[:2000])
    finish_run(eng, run_id, {"sites": results})
    return {"status": status, "detail": detail, "sites": results, "new_events": len(ctx.new_events)}
