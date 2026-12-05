"""State departments' and authorities' own tender pages (not GePNIC): live notices -> `tenders`, award lists -> award
evidence (`award_items`).

Driven by config/state_tender_pages.toml ([[site]], one per publisher; the verdicts of the pages read and not built
are kept there too). `tracker tenders sites` reads every enabled site (daily, before `tracker tenders link`).
The pages were found in the state-development source registry of Hisaab (https://github.com/theadiram/Hisaab, MIT
licence, (c) 2026 theadiram and Hisaab contributors; data/state-development-sources.json). No Hisaab code is used.

Per site, one polite session (the shared client: UA infra-tracker/0.1, robots.txt per origin, >= 2 s between requests
to one host, retries with backoff, TLS verified; a refusal (401/403/451) or robots.txt stops the site for the run):

  1. each configured page is fetched once (a page listed twice, live and awarded, is fetched once): one GET, no form
     post-back, no login, no captcha, no document download. The table the config names is read, its columns
     recognised by their header text (`columns = {field = header regex}`). Only those fields are read from a row (a
     whitelist: no official's name, no phone number reaches the store).
  2. only the tables, with phone numbers / e-mail addresses cut out, are written to the raw store
     (data/raw/<key>/<date>/<sha>.html.gz); the full page never touches disk.
  3. live rows -> `tenders` (source = key, id "<key>:<slug of the row's identity>", status live; org from the config,
     the row's division / department as the second level of the org chain), `tender_versions` (snapshot diff, as the
     GePNIC crawl), events (published, bid due, opening, date moves, value revision, delisting), `tender_meta` through
     the same classifier and org rules (config/portals.toml: a transport_only org keeps only its transport titles), and
     the published estimate as `tender_value` + a `costs` row (tender_estimate): CG PWD's "PAC (In Lacs)" (lakh ->
     rupees), APCRDA's "Estimate Cost Rs. ..." printed in a description. A row gone from a list that was read whole
     becomes not_listed (the list page answered with its marker; an empty list delists every live row).
  4. award rows -> one `award_documents` row per page (source = key, kind site_awards, the cleaned rows as its text)
     and `award_items` (event award: contractor, the publisher's tender id, the work; the page prints no date or
     value), each with the reason it links to no record of ours (`unlinked` in the config). Individuals named as
     contractors are not stored by name (metro_corp_tenders.clean_contractor).

Rules only, no LLM.
"""

from __future__ import annotations

import hashlib
import os
import re
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from selectolax.lexbor import LexborHTMLParser
from sqlalchemy import select

from .. import config, db
from ..dates import day
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from ..money import parse_amounts
from .base import BLOCKED, ROBOTS, UNREACHABLE, CrawlContext, SourceResult, emit_event
from .gepnic import PortalCrawler, PortalsConfig, keep_row, load_portals, scrub
from .metro_corp_tenders import CorpPortal, _cells, _norm, cell_text, clean_contractor, expired, listing_events, \
    own_rows, parse_dates

PAGES_FILE = Path(os.environ.get("TRACKER_STATE_TENDER_PAGES_FILE",
                                 config.REPO_ROOT / "config" / "state_tender_pages.toml"))
RUN_SOURCE = "state_tender_pages"  # source_status key of the run
KINDS = ("live", "awarded")
FIELDS = ("ref", "nit_no", "tender_no", "unit", "title", "cost", "period", "tenderer_class", "published", "sale_to",
          "closing", "opening", "contractor")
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
    pages: list[Page] = field(default_factory=list)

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
            cols = dict(p.get("columns") or {})
            bad = [f for f in cols if f not in FIELDS]
            if bad:
                raise ValueError(f"{key}: unknown column field(s) {bad}; known: {FIELDS}")
            page = Page(kind=p["kind"], url=p["url"], columns=cols, table=p.get("table", ""),
                        list_marker=p.get("list_marker", ""), cost_unit=p.get("cost_unit", ""),
                        ref=p.get("ref", "{ref}"), ident=p.get("ident", p.get("ref", "{ref}")),
                        unlinked=p.get("unlinked", ""))
            missing = (_fields_of(page.ref) | _fields_of(page.ident) | {"title"}) - set(cols)
            if missing:
                raise ValueError(f"{key}: {page.kind} page needs column(s) {sorted(missing)}")
            if page.kind == "awarded" and "contractor" not in cols:
                raise ValueError(f"{key}: an awarded page needs a contractor column")
            pages.append(page)
        if enabled and not (s.get("org") and s.get("state") and pages):
            raise ValueError(f"{key}: an enabled site needs org, state and pages")
        sites[key] = Site(key=key, name=s["name"], site=s["site"], org=s.get("org", ""), short=s.get("short", ""),
                          state=s.get("state") or None, location=s.get("location", ""), via=s.get("via", ""),
                          enabled=enabled, status=s.get("status", "usable"), note=s.get("note", ""), pages=pages)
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
                                    short=s.label, status="open", note=s.note, page_url=s.live_url)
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
    """{site key: state} of the enabled sites (sh_tenders.portal_states)."""
    try:
        return {k: s.state or "" for k, s in load_config(path).sites.items() if s.enabled}
    except OSError:
        return {}


# ---------------------------------------------------------------------------
# table parsing (pure)
# ---------------------------------------------------------------------------

def read_table(html: str, page: Page) -> tuple[list[dict[str, str]], str | None]:
    """(rows as {field: cell text}, html of the table read) from one page: the table `page.table` names (else the
    first table whose header row names the title column), its header row the first of its first three rows that maps
    the title column. Only the configured fields are read; empty rows and repeated header rows are skipped."""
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
                    continue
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


def live_row(vals: dict[str, str], page: Page) -> dict | None:
    """One live notice from a table row's fields (None without a title or an identity)."""
    title = _norm(vals.get("title"))
    ident = _fill(page.ident, vals)
    if not title or not ident:
        return None
    ref = _fill(page.ref, vals) or ident
    cost, cost_text = parse_cost(vals.get("cost"), page.cost_unit) if "cost" in page.columns else (None, None)
    cost_label = "cost column"
    if cost is None:
        cost, cost_text = title_estimate(title)
        cost_label = "description"
    period_days, period_text = parse_period(vals.get("period"))

    def one(f):
        d = parse_dates(vals.get(f))
        return d[0] if d else None

    return {"ident": ident, "ref": ref, "title": title, "unit": _norm(vals.get("unit")) or None,
            "published_at": one("published"), "sale_to": one("sale_to"), "closing_at": one("closing"),
            "opening_at": one("opening"), "cost_inr": cost, "cost_text": cost_text,
            "cost_from": cost_label if cost else None, "period_days": period_days, "period_text": period_text,
            "tenderer_class": _norm(vals.get("tenderer_class")) or None}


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
                          page_url=s.live_url or s.site)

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
        return PoliteClient(self.site.key, run_id, engine=eng, store=False, transport=self.transport, sleep=self.sleep,
                            respect_robots=self.respect_robots, max_retries=2, timeout=60)

    def run(self, eng, ctx: CrawlContext, opts: dict | None = None) -> SourceResult:
        s = self.site
        counts = {k: 0 for k in ("pages", "listed", "kept", "not_transport_dropped", "new_tenders", "new_versions",
                                 "delisted", "with_cost", "awards", "redacted_values", "errors")}
        t0 = time.monotonic()
        fetched: dict[str, object] = {}
        live_rows: list[dict] = []
        live_read = live_failed = False  # every live page read as the list (else nothing is delisted)
        awards: list[tuple[Page, str, list[dict], object]] = []
        client = self._client(eng, ctx.run_id)
        try:
            for page in s.pages:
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
        detail = (f"{s.key}: {counts['kept']} live tenders kept of {counts['listed']} listed ({counts['new_tenders']} new, "
                  f"{counts['delisted']} delisted, {counts['not_transport_dropped']} not transport, "
                  f"{counts['with_cost']} with a published estimate); {counts['awards']} awards; "
                  f"{time.monotonic() - t0:.0f} s")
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
        decision, _ = mc.decision_for(s.org)
        with eng.connect() as conn:
            prev = {r.tender_id: r for r in conn.execute(select(db.tenders).where(db.tenders.c.source == src))}
            last: dict[str, tuple[int, dict]] = {}
            for v in conn.execute(select(db.tender_versions.c.tender_id, db.tender_versions.c.version,
                                         db.tender_versions.c.snapshot).where(
                    db.tender_versions.c.tender_id.in_(select(db.tenders.c.tender_id).where(db.tenders.c.source == src)))):
                if v.tender_id not in last or v.version > last[v.tender_id][0]:
                    last[v.tender_id] = (v.version, db.loads(v.snapshot))
        observed = db.now_iso()
        seen: set[str] = set()
        for r in rows:
            r = {**r, **scrub({k: r[k] for k in ("title", "ref", "unit") if r.get(k)})}
            keep, _sec = keep_row(decision, r["title"])
            if not keep:
                counts["not_transport_dropped"] += 1
                continue
            tid = self.tid(r)
            seen.add(tid)
            page: Page = r["_page"]
            chain = f"{s.org}||{r['unit']}" if r.get("unit") else s.org
            detail = {
                "source_kind": "site", "source_page": page.url, "source_label": s.label,
                "work_description": r["title"], "ref_no": r["ref"], "location": s.location or None,
                "office": r.get("unit"), "published_at": r.get("published_at"), "sale_to": r.get("sale_to"),
                "bid_submission_end_at": r.get("closing_at"), "bid_opening_at": r.get("opening_at"),
                "tender_value": r.get("cost_inr"), "tender_value_text": r.get("cost_text"),
                "tender_value_from": r.get("cost_from"), "period_days": r.get("period_days"),
                "period_text": r.get("period_text"), "tenderer_class": r.get("tenderer_class"), "corrigenda": [],
            }
            detail = {k: v for k, v in detail.items() if v is not None}
            status = "closed" if expired(r.get("closing_at"), observed) else "live"  # an old notice still listed
            listing = {"title": r["title"], "ref_no": r["ref"], "published_at": r.get("published_at"),
                       "closing_at": r.get("closing_at"), "opening_at": r.get("opening_at"), "org_chain": chain,
                       "status": status}
            last_v = last.get(tid)
            snap = snapshot_of(listing, detail, last_v[1] if last_v else None)
            snap["sale_to"] = r.get("sale_to")
            meta = mc.meta_row(eng, tid, r["title"], chain, detail, decision, s.org)
            stage, kind_label = tender_stage(r["title"])
            prow = prev.get(tid)
            with eng.begin() as conn:
                values = dict(source=src, org=s.org, org_chain=chain, ref_no=r["ref"], title=r["title"],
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
                for ev in listing_events(tid, r, period if r.get("period_days") else {}, s.label, stage, kind_label):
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
