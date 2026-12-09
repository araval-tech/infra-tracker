"""GePNIC multi-portal crawler: CPPP and the state / UT eProcurement portals that run NIC's GePNIC software.

Every portal is configured in config/portals.toml (base URL, state, org overrides); the org-selection rules are
global [[rule]]s there. Per portal, one cookie session (GePNIC is Apache Tapestry: links carry `session=T&sp=...`
and only work inside the session that rendered them, so links are followed from the page just fetched and never
stored):

  1. organisation list (FrontEndTendersByOrganisation)   -> every org + its tender count -> `portal_orgs` with a
                                                              decision (include | transport_only | umbrella | exclude)
  2. listing of each selected org (all rows on one page)  -> kept rows (transport_only: transport titles only;
                                                              umbrella: decided per second-level org)
  3. detail pages of new / changed tenders                 -> tenders + tender_versions + events + tender_meta
  4. corrigendum histories, `auto`: only where the history is missing, has a new corrigendum, or (Date type) the
     listing's dates moved                                 -> corrigenda + extension events

Time budget (`max_minutes`, default 110 per portal per run): listings always finish; then details by priority
(seed-matched, new / changed transport tenders, other tenders of included orgs); corrigendum histories are fetched
with a detail only while the remaining details still fit in the budget, and history-only backfills come last. What
does not fit is picked up by the next run (a tender without a detail page, or with a listed corrigendum whose history
is not held, is fetched again), so the first full crawl resumes over the following days.

Gated (captcha) on GePNIC, therefore never fetched: search, archive, results / AOC, document downloads. A portal
that refuses us (HTTP 401/403/451) is recorded as blocked and is not retried; robots.txt is respected per host.
A portal that serves its maintenance notice (a redirect to /Announcement.html, "Portal Under Maintenance") is recorded
as `maintenance`: the run stops there, stored tenders stay as they are, last_ok_at does not move, and the next daily
run tries again as usual.

Captcha (since ~24-Nov-2026): the redesigned NIC portals (eprocure.gov.in / etenders.gov.in, now an Angular app, and
the state /nicgep/app portals) put a captcha in front of every published tender list; the Tapestry list URLs answer
"session expired", a maintenance notice or 403. We never get past a captcha. A portal marked `captcha_since` in
config/portals.toml is not crawled: each run only probes it (`PortalCrawler.probe`: its home page and its
organisation list, two requests) to notice when the list is served without a captcha again, and records
portal_status `captcha` ("captcha (since <date>)"); its stored tenders stay as they were last read. A probe that
finds the list says so in the log (`captcha_gone`); crawling resumes only when the mark is removed from the config.
A portal that refused us (blocked) is not probed either, unless --retry-blocked.
"""

from __future__ import annotations

import os
import re
import threading
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from sqlalchemy import select

from .. import config, db, linking
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from ..tender_class import RULES_VERSION, sector, simple_kind, simple_mode
from .base import BLOCKED, CAPTCHA, MAINTENANCE, ROBOTS, UNREACHABLE, CrawlContext, SourceResult, emit_event
from .cppp import (
    CORR_MODES,
    _norm_title,
    _supersede,
    change_events,
    detail_events,
    diff_snapshots,
    fingerprint,
    history_events,
    history_wanted,
    snapshot_of,
    want_detail,
    TRACKED_LISTING,
)
from .cppp_parse import (
    is_stale_session,
    parse_corrigendum_history,
    parse_org_list,
    parse_tender_detail,
    parse_tender_list,
)
from .nhai_datalake import redact_text

PORTALS_FILE = Path(os.environ.get("TRACKER_PORTALS_FILE", config.REPO_ROOT / "config" / "portals.toml"))
ORG_PAGE_QUERY = "?page=FrontEndTendersByOrganisation&service=page"
NHAI = "National Highways Authority of India"
DECISIONS = ("include", "transport_only", "umbrella", "exclude")


class StaleSession(Exception):
    pass


class Maintenance(Exception):
    """The portal serves its maintenance notice instead of the page asked for (not a FetchError: it ends the run)."""


_NOTICE_PATH = re.compile(r"/announcement\.html?$", re.I)
_NOTICE_TITLE = re.compile(r"<title>\s*portal\s+(?:is\s+)?(?:under\s+)?maintenance\s*</title>", re.I)
_NOTICE_TEXT = re.compile(r"portal\s+(?:is\s+)?under\s+maintenance", re.I)


def maintenance_notice(url: str, html: str, *, no_list: bool = False) -> str | None:
    """Why a response is the portal's maintenance notice, else None. The words alone count only on an organisation page
    without a list (`no_list`): a working page may announce a maintenance window."""
    if _NOTICE_PATH.search(urlsplit(url).path):
        return "redirects to its maintenance notice (/Announcement.html)"
    if _NOTICE_TITLE.search(html[:3000]):
        return "serves its maintenance notice (Portal Maintenance)"
    if no_list and _NOTICE_TEXT.search(html):
        return "the organisation page says the portal is under maintenance"
    return None


# ---------------------------------------------------------------------------
# configuration
# ---------------------------------------------------------------------------

@dataclass
class OrgRule:
    id: str
    decision: str
    pattern: re.Pattern
    reason: str = ""
    sector: str | None = None


@dataclass
class Portal:
    key: str
    name: str
    app: str
    state: str | None = None
    short: str = ""
    enabled: bool = True
    status: str = "open"
    note: str = ""
    include: list[OrgRule] = field(default_factory=list)
    transport_only: list[OrgRule] = field(default_factory=list)
    exclude: list[OrgRule] = field(default_factory=list)
    umbrella: list[OrgRule] = field(default_factory=list)
    min_interval: float = config.DEFAULT_MIN_INTERVAL
    max_minutes: float | None = 110
    org_page_retries: int = 1
    compress_raw: bool = True
    captcha_since: str | None = None  # the day its tender lists went behind a captcha: probed, not crawled

    @property
    def source(self) -> str:
        return "cppp" if self.key == "cppp" else f"gepnic_{self.key}"

    @property
    def org_page(self) -> str:
        return self.app + ORG_PAGE_QUERY

    @property
    def host(self) -> str:
        return urlsplit(self.app).netloc

    @property
    def label(self) -> str:
        return self.short or self.name

    def tender_id(self, native: str) -> str:
        """CPPP keeps its own Tender ID (as before); other portals' ids are only unique per portal."""
        return native if self.key == "cppp" else f"{self.key}:{native}"

    def native_id(self, tender_id: str) -> str:
        return tender_id.split(":", 1)[1] if ":" in tender_id else tender_id


@dataclass
class PortalsConfig:
    portals: dict[str, Portal]
    rules: list[OrgRule]
    linking: dict = field(default_factory=dict)


def _rule(d: dict, decision: str, rid: str) -> OrgRule:
    return OrgRule(id=d.get("id") or rid, decision=d.get("decision") or decision,
                   pattern=re.compile(d["pattern"], re.I), reason=d.get("reason", ""), sector=d.get("sector") or None)


def load_portals(path: Path | None = None) -> PortalsConfig:
    path = path or PORTALS_FILE
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    return parse_portals(raw)


def parse_portals(raw: dict) -> PortalsConfig:
    defaults = raw.get("defaults", {})
    rules = []
    for i, r in enumerate(raw.get("rule", [])):
        if r.get("decision") not in DECISIONS:
            raise ValueError(f"rule {r.get('id') or i}: decision must be one of {DECISIONS}")
        rules.append(_rule(r, r["decision"], f"rule{i}"))
    portals: dict[str, Portal] = {}
    for p in raw.get("portal", []):
        key = p["key"]
        if key in portals:
            raise ValueError(f"duplicate portal key {key!r}")
        since = p.get("captcha_since")
        if since is not None:
            since = str(since)
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", since):
                raise ValueError(f"portal {key}: captcha_since must be a date (YYYY-MM-DD)")
        over = {d: [_rule(x, d, f"{key}:{d}") for x in p.get(d, [])] for d in ("include", "transport_only", "exclude", "umbrella")}
        portals[key] = Portal(
            key=key, name=p["name"], app=p["app"].rstrip("/"), state=p.get("state") or None, short=p.get("short", ""),
            enabled=p.get("enabled", True), status=p.get("status", "open"), note=p.get("note", ""), **over,
            min_interval=max(config.DEFAULT_MIN_INTERVAL, float(p.get("min_interval", defaults.get("min_interval", 1.5)))),
            max_minutes=p.get("max_minutes", defaults.get("max_minutes", 110)),
            org_page_retries=int(p.get("org_page_retries", defaults.get("org_page_retries", 1))),
            compress_raw=bool(p.get("compress_raw", defaults.get("compress_raw", True))), captcha_since=since)
    return PortalsConfig(portals, rules, raw.get("linking", {}))


# ---------------------------------------------------------------------------
# org selection (pure, unit-tested)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OrgDecision:
    decision: str
    rule: str
    reason: str
    sector: str | None = None

    @property
    def selected(self) -> bool:
        return self.decision != "exclude"


DEFAULT_EXCLUDE = OrgDecision("exclude", "default", "not a road, bridge, metro, rail or urban-transport organisation")
# a department under an umbrella org that no rule names (e.g. "Chandigarh Administration || Engineering Department")
UMBRELLA_DEFAULT = OrgDecision("transport_only", "umbrella_default",
                               "department under an umbrella org that no rule names: transport tenders only")


def decide_org(name: str, portal: Portal, rules: list[OrgRule], *, sub_org: bool = False) -> OrgDecision:
    """The portal's own overrides first (exclude, include, transport_only, umbrella), then the global rules in order;
    the first match wins; no match = exclude. A second-level org under an umbrella cannot itself be an umbrella."""
    for decision in ("exclude", "include", "transport_only", "umbrella"):
        if sub_org and decision == "umbrella":
            continue
        for r in getattr(portal, decision):
            if r.pattern.search(name or ""):
                return OrgDecision(decision, f"{portal.key}:{decision}", r.reason or f"{portal.label} override", r.sector)
    for r in rules:
        if sub_org and r.decision == "umbrella":
            continue
        if r.pattern.search(name or ""):
            return OrgDecision(r.decision, r.id, r.reason, r.sector)
    return DEFAULT_EXCLUDE


def keep_row(decision: OrgDecision, title: str | None) -> tuple[bool, str]:
    """(keep?, title sector) for one listing row of a selected org."""
    sec = sector(title, None, decision.sector)
    if decision.decision == "include":
        return True, sec
    if decision.decision == "transport_only":
        return sec != "non_transport", sec
    return False, sec


def chain_parts(org_chain: str | None) -> list[str]:
    return [c.strip() for c in (org_chain or "").split("||") if c.strip()]


def _clean_text(s: str) -> str:
    """Phone numbers / e-mails cut, and a private person named in a location phrase ("from the house of Shri X to
    ...") withheld (title_mask): the name never reaches the store, only the constant marker."""
    from ..title_mask import mask
    return mask(redact_text(s))


def scrub_row(r: dict) -> dict:
    """A listing row with phone numbers / e-mails cut from its text fields and private people's names withheld
    from the title (links untouched)."""
    return {**r, **{k: _clean_text(r[k]) for k in ("title", "ref_no", "org_chain") if isinstance(r.get(k), str)}}


def scrub(value):
    """Phone numbers and e-mail addresses out of every text field (as the NHAI Data Lake ingest does), and private
    people's names out of titles / work descriptions (title_mask)."""
    if isinstance(value, str):
        return _clean_text(value)
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


# ---------------------------------------------------------------------------
# time budget
# ---------------------------------------------------------------------------

class Budget:
    """Seconds left before the portal's deadline, and an estimate of one request's cost."""

    def __init__(self, max_minutes: float | None, per_request: float, clock=time.monotonic):
        self.clock = clock
        self.start = clock()
        self.deadline = self.start + max_minutes * 60 if max_minutes else None
        self.per_request = per_request
        self._n = 0

    def left(self) -> float:
        return float("inf") if self.deadline is None else self.deadline - self.clock()

    def fits(self, requests: float) -> bool:
        return self.left() > requests * self.per_request

    def observe(self, requests: int, seconds: float) -> None:
        if requests <= 0:
            return
        per = seconds / requests
        self._n += requests
        w = min(0.2, requests / max(self._n, 1))
        self.per_request = max(self.per_request * (1 - w) + per * w, 0.5)


# ---------------------------------------------------------------------------
# one portal
# ---------------------------------------------------------------------------

class PortalCrawler:
    """Crawl one GePNIC portal (see the module docstring)."""

    name = "gepnic"
    label = "GePNIC portal"

    def __init__(self, portal: Portal, rules: list[OrgRule], *, details: str = "auto", corrigenda: str = "auto",
                 transport=None, sleep=time.sleep, respect_robots: bool = True, gazetteer=None):
        self.portal = portal
        self.rules = rules
        self.details = details
        self.corrigenda = corrigenda
        self.transport = transport
        self.sleep = sleep
        self.respect_robots = respect_robots
        self._gaz = gazetteer
        self._gaz_lock = threading.Lock()
        self._orgs: dict[str, dict] = {}
        self._org_url = portal.org_page
        self._sub_decisions: dict[str, OrgDecision] = {}

    # -- helpers ----------------------------------------------------------
    def gazetteer(self, engine):
        with self._gaz_lock:
            if self._gaz is None:
                from ..tender_geo import gazetteer
                self._gaz = gazetteer(engine)
            return self._gaz

    def _log(self, ctx: CrawlContext, msg: str) -> None:
        ctx.log(f"[{self.portal.source}] {msg}")

    def decision_for(self, org: str, org_chain: str | None = None) -> tuple[OrgDecision, str]:
        """(decision, org unit) for a tender of `org` (resolving an umbrella org through the org chain)."""
        dec = decide_org(org, self.portal, self.rules)
        if dec.decision != "umbrella":
            return dec, org
        parts = chain_parts(org_chain)
        sub = parts[1] if len(parts) > 1 else org
        if sub not in self._sub_decisions:
            d = decide_org(sub, self.portal, self.rules, sub_org=True)
            self._sub_decisions[sub] = UMBRELLA_DEFAULT if d == DEFAULT_EXCLUDE else d
        return self._sub_decisions[sub], sub

    # -- fetching ---------------------------------------------------------
    @staticmethod
    def _get(client: PoliteClient, url: str):
        f = client.get(url)
        why = maintenance_notice(f.url, f.text)
        if why:
            raise Maintenance(why)
        return f

    def _open_orgs(self, client: PoliteClient) -> list[dict]:
        f = self._get(client, self.portal.org_page)
        if is_stale_session(f.text):
            raise StaleSession("org page")
        orgs = parse_org_list(f.text)
        why = None if orgs else maintenance_notice(f.url, f.text, no_list=True)
        if why:
            raise Maintenance(why)
        self._org_url = f.url
        self._orgs = {o["name"]: o for o in orgs}
        return orgs

    def _open_listing(self, client: PoliteClient, org: str, _retry: bool = True) -> tuple[list[dict], int, str]:
        o = self._orgs.get(org)
        if not o or not o.get("href"):
            raise FetchError(f"{org!r} not on the organisation page")
        f = self._get(client, urljoin(self._org_url, o["href"]))
        if is_stale_session(f.text):
            if not _retry:
                raise StaleSession(f"listing {org}")
            self._open_orgs(client)
            return self._open_listing(client, org, _retry=False)
        return parse_tender_list(f.text), o["count"], f.url

    def _fetch_detail(self, client, ctx, row, hrefs, counts, history_types, budget_ok, _retry: bool = True):
        """Detail page + the corrigendum histories `history_types(detail)` asks for (while `budget_ok(n)`)."""
        native = row["tender_id"]
        href, base = hrefs.get(native, (None, None))
        if not href:
            raise FetchError(f"no link for {native}")
        try:
            f = self._get(client, urljoin(base, href))
            if is_stale_session(f.text):
                raise StaleSession(native)
            detail = scrub(parse_tender_detail(f.text))
            detail["_fetch_id"], detail["_url"] = f.id, f.url
            counts["details_fetched"] += 1
            histories = []
            wanted = list(dict.fromkeys(history_types(detail))) if history_types else []
            if wanted and not budget_ok(len(wanted)):
                counts["histories_deferred"] += len(wanted)
                wanted = []
            seen = set()
            for c in detail.get("corrigenda", []):
                ctype = c.get("type") or "Date"
                if not c.get("href") or ctype in seen or ctype not in wanted:
                    continue
                seen.add(ctype)  # one history page per corrigendum type lists all of that type
                try:
                    hf = self._get(client, urljoin(f.url, c["href"]))
                except Blocked:
                    raise
                except FetchError as exc:  # keep the detail; this history stays unfetched (title fallback)
                    counts["history_errors"] += 1
                    self._log(ctx, f"history ({ctype}) failed for {native}: {exc}")
                    continue
                if is_stale_session(hf.text):
                    raise StaleSession(native + " history")
                h = parse_corrigendum_history(hf.text)
                h["corr_type"] = ctype  # stored under the listed type, so later runs know it is held
                h["_fetch_id"], h["_url"] = hf.id, hf.url
                histories.append(h)
                counts["histories_fetched"] += 1
            return detail, histories
        except StaleSession:
            if not _retry:
                raise
            counts["stale_recoveries"] += 1
            self._log(ctx, f"stale session at {native}; re-opening {row.get('_org')}")
            self._open_orgs(client)
            rows, _, url = self._open_listing(client, row.get("_org") or "")
            for r in rows:
                if r.get("tender_id"):
                    hrefs[r["tender_id"]] = (r["href"], url)
            return self._fetch_detail(client, ctx, row, hrefs, counts, history_types, budget_ok, _retry=False)

    # -- state ------------------------------------------------------------
    def _load_state(self, engine):
        src = self.portal.source
        ids = select(db.tenders.c.tender_id).where(db.tenders.c.source == src)
        with engine.connect() as conn:
            prev_rows = {r.tender_id: r for r in conn.execute(select(db.tenders).where(db.tenders.c.source == src))}
            last_snap: dict[str, tuple[int, dict]] = {}
            for r in conn.execute(select(db.tender_versions.c.tender_id, db.tender_versions.c.version,
                                         db.tender_versions.c.snapshot).where(db.tender_versions.c.tender_id.in_(ids))):
                if r.tender_id not in last_snap or r.version > last_snap[r.tender_id][0]:
                    last_snap[r.tender_id] = (r.version, db.loads(r.snapshot))
            stored_corr: dict[str, dict[str, set[str]]] = {}
            for c in conn.execute(select(db.corrigenda.c.tender_id, db.corrigenda.c.corr_type, db.corrigenda.c.title)
                                  .where(db.corrigenda.c.tender_id.in_(ids))):
                stored_corr.setdefault(c.tender_id, {}).setdefault(c.corr_type or "Date", set()).add(_norm_title(c.title))
        return prev_rows, last_snap, stored_corr

    def _record_orgs(self, engine, orgs: list[dict], decisions: dict[str, OrgDecision]) -> None:
        today = datetime.now(timezone.utc).date().isoformat()
        now = db.now_iso()
        with engine.begin() as conn:
            for o in orgs:
                d = decisions[o["name"]]
                db.upsert(conn, db.portal_orgs, {
                    "id": f"{self.portal.key}#{o['name']}", "portal": self.portal.key, "org": o["name"], "sub_org": None,
                    "tender_count": o["count"], "decision": d.decision, "sector": d.sector, "rule": d.rule,
                    "reason": d.reason, "first_seen": today, "last_seen": today, "updated_at": now,
                    **({} if d.selected else {"listed": None, "kept": None}),
                }, ["id"], ["tender_count", "decision", "sector", "rule", "reason", "last_seen", "updated_at",
                            *(() if d.selected else ("listed", "kept"))])

    def _record_listing(self, engine, org: str, listed: int, kept: int, subs: dict[str, list]) -> None:
        today = datetime.now(timezone.utc).date().isoformat()
        now = db.now_iso()
        with engine.begin() as conn:
            conn.execute(db.portal_orgs.update().where(db.portal_orgs.c.id == f"{self.portal.key}#{org}")
                         .values(listed=listed, kept=kept, updated_at=now))
            for sub, (dec, n, k) in subs.items():
                db.upsert(conn, db.portal_orgs, {
                    "id": f"{self.portal.key}#{org}#{sub}", "portal": self.portal.key, "org": org, "sub_org": sub,
                    "tender_count": n, "decision": dec.decision, "sector": dec.sector, "rule": dec.rule,
                    "reason": dec.reason, "listed": n, "kept": k, "first_seen": today, "last_seen": today,
                    "updated_at": now,
                }, ["id"], ["tender_count", "decision", "sector", "rule", "reason", "listed", "kept", "last_seen",
                            "updated_at"])

    def _record_status(self, engine, status: str, reason: str | None, *, orgs=None, decisions=None, kept=None,
                       seconds=None, counts=None) -> None:
        now = db.now_iso()
        row = {"portal": self.portal.key, "name": self.portal.name, "state": self.portal.state,
               "app_url": self.portal.app, "status": status, "reason": reason, "checked_at": now,
               "run_seconds": round(seconds, 1) if seconds is not None else None,
               "counts": db.dumps(counts or {})}
        upd = ["name", "state", "app_url", "status", "reason", "checked_at", "run_seconds", "counts"]
        if orgs is not None:
            row.update(orgs_total=len(orgs), orgs_selected=sum(1 for o in orgs if decisions[o["name"]].selected),
                       tenders_total=sum(o["count"] for o in orgs), tenders_selected=kept)
            upd += ["orgs_total", "orgs_selected", "tenders_total", "tenders_selected"]
        if status in ("open", "partial"):
            row["last_ok_at"] = now
            upd.append("last_ok_at")
        with engine.begin() as conn:
            db.upsert(conn, db.portal_status, row, ["portal"], upd)

    # -- crawl ------------------------------------------------------------
    def crawl(self, ctx: CrawlContext) -> SourceResult:
        return self.probe(ctx) if self.portal.captcha_since else self.run(ctx)

    def probe(self, ctx: CrawlContext) -> SourceResult:
        """A portal behind its captcha (`captcha_since`): not crawled. Its home page and its organisation list are
        asked for once (nothing stored, no listing, no detail page); the run says plainly whether the list is still
        not served or answers again (then the captcha may be gone: remove `captcha_since` to crawl it)."""
        p = self.portal
        engine = ctx.engine
        t0 = time.monotonic()
        mark = f"captcha (since {p.captcha_since})"
        config.HOST_MIN_INTERVAL[p.host] = max(config.HOST_MIN_INTERVAL.get(p.host, config.DEFAULT_MIN_INTERVAL),
                                               p.min_interval)
        client = PoliteClient(p.source, ctx.run_id, store=False, transport=self.transport, sleep=self.sleep,
                              respect_robots=self.respect_robots, max_retries=0, timeout=45)
        any_status = tuple(range(200, 600))
        counts = {"probe_requests": 0}

        def ask(url: str) -> tuple[str, object]:
            f = client.get(url, ok_statuses=any_status)
            counts["probe_requests"] += 1
            why = maintenance_notice(f.url, f.text)
            if why:
                return "its maintenance notice", f
            return f"HTTP {f.status}", f

        try:
            try:
                home, _ = ask(p.app)
                said, f = ask(p.org_page)
            except RobotsDisallowed as exc:
                self._record_status(engine, "robots", f"{mark}; robots.txt disallows the probe: {exc}")
                return SourceResult("blocked", f"{p.name}: {mark}; {exc}", counts, reason=ROBOTS)
            except Blocked as exc:
                self._record_status(engine, "blocked", f"{mark}; the probe was refused: {exc}")
                return SourceResult("blocked", f"{p.name}: {mark}; the probe was refused ({exc})", counts,
                                    reason=BLOCKED)
            except FetchError as exc:
                why = f"{mark}; probe: {str(exc)[:200]}"
                self._record_status(engine, "captcha", why, seconds=time.monotonic() - t0, counts=counts)
                return SourceResult("gated", f"{p.name}: {mark}, not crawled; probe failed ({str(exc)[:160]})",
                                    counts, reason=CAPTCHA)
        finally:
            client.close()
        orgs = parse_org_list(f.text) if f.status == 200 else []
        seconds = time.monotonic() - t0
        if orgs:
            why = (f"{mark}: the probe found the organisation list served again ({len(orgs)} organisations) on "
                   f"{db.now_iso()[:10]}; not crawled until captcha_since is removed from config/portals.toml")
            self._record_status(engine, "captcha_gone", why, seconds=seconds, counts=counts)
            return SourceResult("partial", f"{p.name}: captcha gone? the organisation list answered with {len(orgs)} "
                                f"organisations (home page {home}); not crawled until captcha_since is removed",
                                {**counts, "captcha_gone": 1}, reason="captcha gone? not crawled until the config says")
        if said == "HTTP 200":
            said = "a page with no organisation list" + (" (session expired)" if is_stale_session(f.text) else "")
        why = f"{mark}; probe: home page {home}, organisation list: {said}"
        self._record_status(engine, "captcha", why, seconds=seconds, counts=counts)
        return SourceResult("gated", f"{p.name}: {mark}, not crawled; probe: home page {home}, organisation list "
                            f"not served ({said})", counts, reason=CAPTCHA)

    def run(self, ctx: CrawlContext) -> SourceResult:
        p = self.portal
        engine = ctx.engine
        details_mode = ctx.options.get("details", self.details)
        corr_mode = ctx.options.get("corrigenda", self.corrigenda)
        if corr_mode not in CORR_MODES:
            raise ValueError(f"corrigenda must be one of {CORR_MODES}, got {corr_mode!r}")
        limit = ctx.options.get("limit")
        max_minutes = ctx.options.get("max_minutes", p.max_minutes)
        counts = {k: 0 for k in ("orgs", "orgs_selected", "listings", "listing_errors", "listed", "kept",
                                 "details_fetched", "histories_fetched", "histories_deferred", "details_deferred",
                                 "new_tenders", "new_versions", "flagged", "stale_recoveries", "errors",
                                 "history_backfill", "history_errors", "delisted")}
        t0 = time.monotonic()
        self.gazetteer(engine)  # loaded before any write transaction
        budget = Budget(max_minutes, per_request=max(p.min_interval, 1.6))
        host_iv = config.HOST_MIN_INTERVAL.get(p.host, config.DEFAULT_MIN_INTERVAL)
        config.HOST_MIN_INTERVAL[p.host] = max(host_iv, p.min_interval)
        client = PoliteClient(p.source, ctx.run_id, engine=engine, transport=self.transport, sleep=self.sleep,
                              respect_robots=self.respect_robots, compress=p.compress_raw,
                              max_retries=p.org_page_retries)
        try:
            try:
                orgs = self._open_orgs(client)
            except RobotsDisallowed as exc:
                self._record_status(engine, "robots", f"robots.txt disallows the org page: {exc}")
                return SourceResult("blocked", str(exc), counts, reason=ROBOTS)
            except Blocked as exc:
                self._record_status(engine, "blocked", str(exc))
                return SourceResult("blocked", str(exc), counts, reason=BLOCKED)
            except (FetchError, StaleSession) as exc:
                self._record_status(engine, "unreachable", f"organisation page: {exc}"[:500],
                                    seconds=time.monotonic() - t0)
                return SourceResult("unreachable", f"{p.name}: {exc}", counts, reason=UNREACHABLE)
            client.max_retries = 3
            if not orgs:
                self._record_status(engine, "unsupported", "organisation page served no organisation list "
                                    "(redirect or login page)", seconds=time.monotonic() - t0)
                return SourceResult("partial", f"{p.name}: no organisation list", counts,
                                    reason="organisation list not served")
            decisions = {o["name"]: decide_org(o["name"], p, self.rules) for o in orgs}
            self._record_orgs(engine, orgs, decisions)
            counts["orgs"] = len(orgs)
            selected = [o for o in orgs if decisions[o["name"]].selected]
            counts["orgs_selected"] = len(selected)
            self._log(ctx, f"{len(orgs)} orgs, {len(selected)} selected "
                           f"({sum(o['count'] for o in selected)} of {sum(o['count'] for o in orgs)} tenders)")

            # 1. listings (always complete)
            rows: list[dict] = []
            hrefs: dict[str, tuple[str, str]] = {}
            listed_ids: dict[str, set[str]] = {}
            complete: set[str] = set()
            for o in selected:
                t1 = time.monotonic()
                try:
                    lrows, expected, url = self._open_listing(client, o["name"])
                except Blocked:
                    raise
                except (FetchError, StaleSession) as exc:
                    counts["listing_errors"] += 1
                    self._log(ctx, f"listing failed for {o['name']}: {exc}")
                    continue
                budget.observe(1, time.monotonic() - t1)
                counts["listings"] += 1
                lrows = [scrub_row(r) for r in lrows if r.get("tender_id")]  # compared with stored (scrubbed) rows
                listed_ids[o["name"]] = {p.tender_id(r["tender_id"]) for r in lrows}
                if len(lrows) == expected:
                    complete.add(o["name"])
                subs: dict[str, list] = {}
                kept = 0
                for r in lrows:
                    dec, unit = self.decision_for(o["name"], r["org_chain"])
                    keep, tsec = keep_row(dec, r["title"])
                    if decisions[o["name"]].decision == "umbrella":
                        s = subs.setdefault(unit, [dec, 0, 0])
                        s[1] += 1
                        s[2] += int(keep)
                    if not keep:
                        continue
                    if r["tender_id"] in hrefs:  # listed twice (two orgs' listings, or twice in one listing)
                        counts["duplicates"] = counts.get("duplicates", 0) + 1
                        continue
                    kept += 1
                    r.update(_org=o["name"], _unit=unit, _decision=dec, _title_sector=tsec)
                    hrefs[r["tender_id"]] = (r["href"], url)
                    rows.append(r)
                counts["listed"] += len(lrows)
                self._record_listing(engine, o["name"], len(lrows), kept, subs)
            counts["kept"] = len(rows)
            self._log(ctx, f"{counts['listings']} listings, {counts['listed']} rows, {len(rows)} kept")

            # 2. what to fetch
            prev_rows, last_snap, stored_corr = self._load_state(engine)
            observed = db.now_iso()
            work = []
            for r in rows:
                tid = p.tender_id(r["tender_id"])
                flags = self._flag(ctx, r)
                r["_flags"] = flags
                prev = last_snap.get(tid, (0, None))[1]
                listing_changed = prev is None or any(prev.get(k) != r.get(k) for k in TRACKED_LISTING if k != "status")
                r["_dates_changed"] = prev is not None and any(prev.get(k) != r.get(k) for k in ("closing_at", "opening_at"))
                prow = prev_rows.get(tid)
                prev_detail = (db.loads(prow.detail, {}) or {}) if prow is not None and prow.detail else {}
                backfill = corr_mode in ("auto", "all") and r["_title_sector"] != "non_transport" and bool(
                    history_wanted(prev_detail.get("corrigenda", []), stored_corr.get(tid, {}), mode=corr_mode))
                need_detail = flags or listing_changed or prow is None or not prev_detail
                want = want_detail(details_mode, flagged=bool(flags), listing_changed=listing_changed,
                                   is_new=prow is None, has_detail=bool(prev_detail), history_needed=backfill)
                if not want:
                    prio = None
                elif flags:
                    prio = 0
                elif need_detail and r["_title_sector"] != "non_transport":
                    prio = 1
                elif need_detail:
                    prio = 2
                else:
                    prio = 3  # detail only to reach a missing corrigendum history
                work.append((prio, r, tid, prow))
            work.sort(key=lambda w: (w[0] if w[0] is not None else 9, -(_ts(w[1].get("published_at")))))
            n_detail_left = sum(1 for w in work if w[0] in (0, 1, 2))

            # 3. rows needing no detail page: stored now (listing data, change events)
            for prio, r, tid, prow in work:
                if prio is None:
                    self._store(ctx, r, None, [], last_snap.get(tid), prow, observed, counts)

            # 4. details by priority, histories while the remaining details still fit
            fetched = 0
            for prio, r, tid, prow in work:
                if prio is None:
                    continue
                if r["_flags"]:
                    counts["flagged"] += 1
                detail, histories = None, []
                go = (limit is None or fetched < int(limit))
                if prio == 3:
                    go = go and budget.fits(2 + n_detail_left * 1.1)
                else:
                    go = go and budget.fits(1.5)
                    n_detail_left -= 1
                if go:
                    if prio == 3:
                        counts["history_backfill"] += 1
                    t1 = time.monotonic()
                    n0 = client.request_count
                    try:
                        sector_ok = r["_title_sector"] != "non_transport" or bool(r["_flags"])
                        detail, histories = self._fetch_detail(
                            client, ctx, r, hrefs, counts,
                            history_types=(lambda d, r=r, tid=tid: history_wanted(
                                d.get("corrigenda", []), stored_corr.get(tid, {}), mode=corr_mode,
                                seed=bool(r["_flags"]), dates_changed=r["_dates_changed"])) if sector_ok else None,
                            budget_ok=lambda n, left=n_detail_left: budget.fits(n + left * 1.1 + 1))
                        fetched += 1
                    except Blocked:
                        raise
                    except (FetchError, StaleSession) as exc:
                        counts["errors"] += 1
                        self._log(ctx, f"detail failed for {tid}: {exc}")
                    budget.observe(client.request_count - n0, time.monotonic() - t1)
                    if fetched and fetched % 100 == 0:
                        self._log(ctx, f"{fetched} detail pages, {counts['histories_fetched']} histories; "
                                       f"{budget.left() / 60:.0f} min left, {budget.per_request:.1f} s/request")
                elif prio != 3:
                    counts["details_deferred"] += 1
                self._store(ctx, r, detail, histories, last_snap.get(tid), prow, observed, counts)
            if counts["details_deferred"]:
                self._log(ctx, f"time budget: {counts['details_deferred']} detail pages left for the next run")

            # 5. tenders gone from a complete listing (or whose org left the org page)
            self._delist(ctx, prev_rows, last_snap, listed_ids, complete, set(self._orgs), observed, counts)
        except Blocked as exc:  # refused mid-crawl: recorded as blocked, not retried with other headers
            self._record_status(engine, "blocked", str(exc), seconds=time.monotonic() - t0, counts=counts)
            return SourceResult("blocked", str(exc), counts, reason=BLOCKED)
        except Maintenance as exc:  # at the org page or mid-crawl: nothing is delisted, the next run starts over
            self._record_status(engine, "maintenance", f"portal under maintenance: {exc}",
                                seconds=time.monotonic() - t0, counts=counts)
            return SourceResult("partial", f"{p.name}: portal under maintenance ({exc})", counts, reason=MAINTENANCE)
        finally:
            client.close()
        seconds = time.monotonic() - t0
        partial = counts["errors"] or counts["listing_errors"] or counts["details_deferred"]
        status = "partial" if partial else "open"
        reason = None
        if counts["details_deferred"]:
            reason = f"time budget: {counts['details_deferred']} detail pages deferred to the next run"
        elif counts["errors"] or counts["listing_errors"]:
            reason = f"{counts['listing_errors']} listing and {counts['errors']} detail errors"
        self._record_status(engine, status, reason, orgs=orgs, decisions=decisions, kept=len(rows), seconds=seconds,
                            counts=counts)
        detail_txt = (f"{p.name}: {len(selected)}/{len(orgs)} orgs selected, {len(rows)} tenders kept of "
                      f"{counts['listed']} listed; {counts['details_fetched']} detail pages, "
                      f"{counts['histories_fetched']} corrigendum histories ({counts['histories_deferred']} deferred), "
                      f"{counts['details_deferred']} details deferred; {seconds:.0f} s")
        return SourceResult("works" if status == "open" else "partial", detail_txt, counts, reason=reason)

    def _flag(self, ctx: CrawlContext, r: dict) -> list:
        out = []
        text = (r.get("title") or "") + " " + (r.get("ref_no") or "")
        org = r.get("_org") or (chain_parts(r.get("org_chain")) or [""])[0]
        hint = "NHAI" if org == NHAI else ""
        for proj in ctx.projects:
            sc = linking.score_text(proj, text, agency_hint=hint, ref_no=r.get("ref_no") or "")
            if sc.is_candidate and sc.score >= linking.REVIEW:
                out.append((proj.slug, sc))
        return out

    def _delist(self, ctx, prev_rows, last_snap, listed_ids, complete, org_names, observed, counts) -> None:
        gone = []
        for tid, prow in prev_rows.items():
            if prow.status != "live":
                continue
            if prow.org in complete and tid not in listed_ids.get(prow.org, set()):
                gone.append((tid, prow))
            elif org_names and prow.org not in org_names:  # the org has no live tender on the portal any more
                gone.append((tid, prow))
        if not gone:
            return
        label = self.portal.label
        with ctx.engine.begin() as conn:
            for tid, prow in gone:
                snap = dict(last_snap.get(tid, (0, {}))[1] or {})
                new = {**snap, "status": "not_listed"}
                self._write_version(conn, tid, new, last_snap.get(tid), observed, None, counts)
                conn.execute(db.tenders.update().where(db.tenders.c.tender_id == tid).values(status="not_listed"))
                for ev in change_events(tid, prow.title, diff_snapshots(snap, new), observed,
                                        list_label=f"{prow.org} ({label})" if prow.org != NHAI else "NHAI"):
                    emit_event(conn, ctx, item_type="tender", item_id=tid, source=self.portal.source,
                               source_url=self.portal.org_page, **ev)
                counts["delisted"] += 1

    def _write_version(self, conn, tid, snap, last, observed, fetch_id, counts) -> bool:
        fp = fingerprint(snap)
        last_version, last_snapshot = last if last else (0, None)
        if last_snapshot is not None and fingerprint(last_snapshot) == fp:
            return False
        version = last_version + 1
        conn.execute(db.tender_versions.insert().values(
            id=f"{tid}#{version}", tender_id=tid, version=version, observed_at=observed,
            fingerprint=fp, snapshot=db.dumps(snap), fetch_id=fetch_id))
        counts["new_versions"] = counts.get("new_versions", 0) + 1
        return True

    def meta_row(self, engine, tid: str, title, org_chain, detail: dict | None, decision: OrgDecision | None,
                 unit: str | None) -> dict:
        org = chain_parts(org_chain)[:1]
        if decision is None:
            decision, unit = self.decision_for(org[0] if org else "", org_chain)
        return meta_for(self.portal, tid, title, org_chain, detail, decision, unit, self.gazetteer(engine))

    def _store(self, ctx, r, detail, histories, last, prev_row, observed, counts) -> None:
        p = self.portal
        native = r["tender_id"]
        tid = p.tender_id(native)
        r = scrub(r)
        detail = scrub(detail) if detail is not None else None
        last_snapshot = last[1] if last else None
        snap = snapshot_of(r, detail, last_snapshot)
        listing_url = p.org_page  # session links are not reusable; point at the public entry page
        org = chain_parts(r.get("org_chain"))[:1]
        org = org[0] if org else (r.get("_org") or "")
        # classification (sector, kind, mode, state, district); the detail held earlier counts when not refetched
        cls_detail = detail if detail is not None else (db.loads(prev_row.detail, {}) if prev_row is not None
                                                         and prev_row.detail else None)
        meta = self.meta_row(ctx.engine, tid, r.get("title"), r.get("org_chain"), cls_detail, r.get("_decision"),
                             r.get("_unit"))
        with ctx.engine.begin() as conn:
            if prev_row is None:
                counts["new_tenders"] = counts.get("new_tenders", 0) + 1
            values = dict(source=p.source, org=org, org_chain=r.get("org_chain"), ref_no=r.get("ref_no"),
                          title=r.get("title"), published_at=r.get("published_at"), closing_at=r.get("closing_at"),
                          opening_at=r.get("opening_at"), status="live", last_seen_at=observed)
            if detail is not None:
                values["detail"] = db.dumps({k: v for k, v in detail.items() if not k.startswith("_")})
            if prev_row is None:  # (an upsert: a tender listed by two orgs must not fail the portal)
                db.upsert(conn, db.tenders, {"tender_id": tid, "first_seen_at": observed, "current_version": 0, **values},
                          ["tender_id"], list(values))
            else:
                conn.execute(db.tenders.update().where(db.tenders.c.tender_id == tid).values(**values))
            wrote = self._write_version(conn, tid, snap, last, observed, detail.get("_fetch_id") if detail else None, counts)
            if wrote:
                conn.execute(db.tenders.update().where(db.tenders.c.tender_id == tid)
                             .values(current_version=(last[0] if last else 0) + 1))
            for ev in change_events(tid, r.get("title"), diff_snapshots(last_snapshot, snap), observed):
                emit_event(conn, ctx, item_type="tender", item_id=tid, source=p.source, source_url=listing_url, **ev)
            if detail is not None:
                for ev in detail_events(tid, detail, r.get("title"), portal_label=p.label):
                    emit_event(conn, ctx, item_type="tender", item_id=tid, source=p.source, source_url=listing_url,
                               replace=True, **ev)
                _supersede(conn, tid, "bid_due_current", detail.get("bid_submission_end_at"))
                _supersede(conn, tid, "bid_opening_current", detail.get("bid_opening_at"))
                _supersede(conn, tid, "bid_validity_end", None, keep_latest=True)
            elif prev_row is None or not prev_row.detail:
                # no detail page: at least record publication and current closing from the listing
                for ev in detail_events(tid, {"published_at": r.get("published_at"),
                                              "bid_submission_end_at": r.get("closing_at"),
                                              "bid_opening_at": r.get("opening_at")}, r.get("title"),
                                        portal_label=p.label):
                    ev["evidence"] = f"{org or p.label} listing row (detail page not fetched)" if org != NHAI \
                        else "NHAI listing row (detail page not fetched)"
                    emit_event(conn, ctx, item_type="tender", item_id=tid, source=p.source, source_url=listing_url, **ev)
            for h in histories:
                ctype = h.get("corr_type") or "Date"
                for e in h.get("entries", []):
                    e = scrub(e)
                    db.upsert(conn, db.corrigenda, {
                        "id": f"{tid}#{ctype}#{e['corr_no']}", "tender_id": tid, "corr_type": ctype,
                        "corr_no": e["corr_no"], "title": e.get("title"), "description": e.get("description"),
                        "published_at": e.get("published_at"), "doc_name": e.get("doc_name"),
                        "critical_dates": db.dumps(e.get("critical_dates", {})), "fetch_id": h.get("_fetch_id"),
                    }, ["id"], ["title", "description", "published_at", "doc_name", "critical_dates", "fetch_id"])
                for ev in history_events(h, r.get("title")):
                    emit_event(conn, ctx, item_type="tender", item_id=tid, source=p.source, source_url=listing_url,
                               replace=True, **ev)
            db.upsert(conn, db.tender_meta, meta, ["tender_id"], [k for k in meta if k != "tender_id"])


def _ts(v: str | None) -> float:
    try:
        return datetime.fromisoformat(v).timestamp() if v else 0.0
    except ValueError:
        return 0.0


def meta_for(portal: Portal, tid: str, title, org_chain, detail: dict | None, decision: OrgDecision, unit: str | None,
             gaz) -> dict:
    """tender_meta row: sector, kind, mode, state, district (pure apart from the gazetteer)."""
    from ..tender_geo import locate

    loc = locate(gaz, portal_state=portal.state, title=title, detail=detail, org_chain=org_chain)
    return {"tender_id": tid, "portal": portal.key, "native_id": portal.native_id(tid), "org_unit": unit,
            "org_decision": decision.decision, "sector": sector(title, detail, decision.sector),
            "kind": simple_kind(title, detail), "mode": simple_mode(title, detail), **loc,
            "rules_version": RULES_VERSION, "updated_at": db.now_iso()}


# ---------------------------------------------------------------------------
# CPPP etenders.gov.in (source "cppp", part of the main crawl) and every other portal (source "gepnic")
# ---------------------------------------------------------------------------

_CPPP_FALLBACK = {"key": "cppp", "name": "CPPP etenders.gov.in (central PSUs)", "short": "CPPP",
                  "app": "https://etenders.gov.in/eprocure/app", "state": "", "compress_raw": False}


class CpppNhai(PortalCrawler):
    """CPPP etenders.gov.in: every selected central infrastructure org (NHAI, metro rail corporations, NCRTC,
    NHSRCL, IRCON, K-RIDE, ...). Same crawl as every GePNIC portal; tender ids stay CPPP's own."""

    name = "cppp"
    label = "CPPP etenders.gov.in — central infrastructure orgs (NHAI, metro, RRTS, rail)"

    def __init__(self, details: str = "auto", corrigenda: str = "auto", **kw):
        try:
            cfg = load_portals()
            portal, rules = cfg.portals["cppp"], cfg.rules
        except (OSError, KeyError):
            cfg = parse_portals({"portal": [_CPPP_FALLBACK], "rule": [
                {"id": "nhai", "decision": "include", "sector": "road", "pattern": "National Highways Authority"}]})
            portal, rules = cfg.portals["cppp"], cfg.rules
        super().__init__(portal, rules, details=details, corrigenda=corrigenda, **kw)


class GepnicPortals:
    """Every enabled portal except CPPP etenders (crawled by `cppp`), in parallel: one thread per host.

    Not in the default `tracker crawl` (it runs beside it in scripts/daily.sh): `tracker tenders crawl` or
    `tracker crawl -s gepnic`. Options: portals=[keys], max_minutes, retry_blocked, workers."""

    name = "gepnic"
    label = "GePNIC state / UT and central eProcurement portals (infrastructure orgs)"
    default = False

    def __init__(self, transport=None, sleep=time.sleep, respect_robots: bool = True, config_path: Path | None = None):
        self.transport = transport
        self.sleep = sleep
        self.respect_robots = respect_robots
        self.config_path = config_path

    def crawl(self, ctx: CrawlContext) -> SourceResult:
        cfg = load_portals(self.config_path)
        wanted = ctx.options.get("portals") or [k for k, p in cfg.portals.items() if k != "cppp"]
        unknown = [k for k in wanted if k not in cfg.portals]
        if unknown:
            raise KeyError(f"unknown portal(s) {unknown}; known: {', '.join(cfg.portals)}")
        with ctx.engine.connect() as conn:
            last = {r.portal: r for r in conn.execute(select(db.portal_status))}
        run, skipped = [], {}
        for k in wanted:
            p = cfg.portals[k]
            if not p.enabled:
                skipped[k] = p.status
                PortalCrawler(p, cfg.rules)._record_status(ctx.engine, p.status if p.status in ("robots", "blocked")
                                                           else "unsupported", p.note or "disabled in config")
                continue
            prev = last.get(k)
            if prev is not None and prev.status == "blocked" and not ctx.options.get("retry_blocked"):
                skipped[k] = "blocked"  # refused us before: not retried
                if p.captcha_since:
                    ctx.log(f"[{p.source}] captcha (since {p.captcha_since}), not crawled; not probed either: it "
                            f"refused us on {(prev.checked_at or '')[:10]} ({(prev.reason or '')[:60]}); "
                            "--retry-blocked to probe it")
                continue
            run.append(p)
        from ..tender_geo import gazetteer
        gaz = gazetteer(ctx.engine) if any(not p.captcha_since for p in run) else None  # (a probe needs none)
        by_host: dict[str, list[Portal]] = {}
        for p in run:
            by_host.setdefault(p.host, []).append(p)
        results: dict[str, SourceResult] = {}
        lock = threading.Lock()

        def crawl_host(portals: list[Portal]) -> None:
            for p in portals:
                c = PortalCrawler(p, cfg.rules, details=ctx.options.get("details", "auto"),
                                  corrigenda=ctx.options.get("corrigenda", "auto"), transport=self.transport,
                                  sleep=self.sleep, respect_robots=self.respect_robots, gazetteer=gaz)
                try:
                    res = c.crawl(ctx)  # a portal behind its captcha is only probed
                except Exception as exc:  # noqa: BLE001 - one broken portal must not stop the others
                    res = SourceResult("error", f"{p.name}: {type(exc).__name__}: {exc}", {}, reason=UNREACHABLE)
                    ctx.log(f"[{p.source}] error: {type(exc).__name__}: {exc}")
                with lock:
                    results[p.key] = res
                ctx.log(f"[{p.source}] -> {res.status}: {res.detail}")

        workers = int(ctx.options.get("workers") or 12)
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(by_host) or 1))) as ex:
            list(ex.map(crawl_host, sorted(by_host.values(), key=lambda ps: ps[0].key)))
        counts: dict[str, int] = {}
        for res in results.values():
            for k, v in (res.counts or {}).items():
                counts[k] = counts.get(k, 0) + int(v or 0)
        probed = {k for k in results if cfg.portals[k].captcha_since}
        crawled = {k: r for k, r in results.items() if k not in probed}
        gone = sorted(k for k in probed if (results[k].counts or {}).get("captcha_gone"))
        gated = sorted(k for k in probed if results[k].status == "gated")
        refused = sorted(k for k in probed if k not in gone and k not in gated)  # the probe was refused / robots
        not_probed = sorted(k for k, v in skipped.items() if v == "blocked" and cfg.portals[k].captcha_since)
        ok = [k for k, r in crawled.items() if r.status == "works"]
        maint = [k for k, r in crawled.items() if r.reason == MAINTENANCE]
        part = [k for k, r in crawled.items() if r.status == "partial" and k not in maint]
        bad = [k for k, r in crawled.items() if r.status not in ("works", "partial")]
        counts.update(portals_ok=len(ok), portals_partial=len(part), portals_failed=len(bad), portals_skipped=len(skipped),
                      portals_maintenance=len(maint), portals_captcha=len(probed) + len(not_probed),
                      portals_captcha_gone=len(gone))
        parts = []
        if probed or not_probed:
            since = sorted({cfg.portals[k].captcha_since for k in (*probed, *not_probed)})
            parts.append(f"{len(probed) + len(not_probed)} portals behind a captcha since {', '.join(since)}, not "
                         f"crawled: {len(probed)} probed (home page + organisation list): the list still not served "
                         f"on {len(gated)}" + (f", the probe refused on {len(refused)} ({', '.join(refused)})" if refused
                                               else "")
                         + (f", CAPTCHA GONE? the list answered on {len(gone)} ({', '.join(gone)}): remove captcha_since "
                            "in config/portals.toml to crawl" if gone else ", captcha gone on none")
                         + (f"; not probed, they refused us before: {', '.join(not_probed)}" if not_probed else ""))
        others = {k: v for k, v in skipped.items() if k not in not_probed}
        if crawled or not parts:
            parts.append(f"{len(crawled)} portals crawled: {len(ok)} complete, {len(part)} partial ({', '.join(part) or '-'}), "
                         f"{len(bad)} failed ({', '.join(f'{k}: {results[k].status}' for k in bad) or '-'}), "
                         f"{len(maint)} under maintenance ({', '.join(maint) or '-'}); {counts.get('kept', 0)} tenders kept, "
                         f"{counts.get('details_fetched', 0)} detail pages, {counts.get('histories_fetched', 0)} histories")
        parts.append(f"skipped {', '.join(f'{k} ({v})' for k, v in others.items()) or '-'}")
        detail = "; ".join(parts)
        if crawled:
            status = "works" if not part and not bad and not maint else ("partial" if ok or part or maint else "error")
        else:
            status = "gated" if probed or not_probed else "error"
        if gone:
            status, reason = "partial", f"captcha gone? {len(gone)} portal{'' if len(gone) == 1 else 's'} answered the probe"
        elif status == "works":
            reason = None
        elif status == "gated":
            reason = CAPTCHA
        elif status == "error":
            reason = UNREACHABLE
        elif maint:
            reason = f"{len(maint)} portal{'' if len(maint) == 1 else 's'} under maintenance"
        else:
            reason = "some portals partial or unreachable"
        return SourceResult(status, detail, counts, reason=reason)
