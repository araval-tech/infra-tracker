"""FreeTender's open data (freetender.net/open-data, CC BY 4.0): India's transport works tenders that FreeTender read
from the GePNIC portals (and PMGSY's) which put a captcha in front of every tender list on 24-Nov-2026.

The owner decided on 17-Dec-2026 to use it ("use its data"). FreeTender publishes the notices it collects as one gzipped
CSV per month (`config/freetender.toml`: the files, the licence, which of its sources are kept); its developers page asks
for the files and never its search pages, at most one poll every 15 minutes, with caching. `tracker tenders freetender`
(daily, after `tracker tenders sites`, before `tracker tenders link`) reads them once a day:

  1. the list of files (GET /svc/open-data/, robots.txt first, the shared client: UA infra-tracker/0.1, no Referer,
     >= 2.5 s between requests, TLS verified), then this month's file and the `months_back` before it: FreeTender
     refreshes a past month's file too (on 17-Dec-2026 the November file was rewritten that day, and its rows carried
     closing dates moved after our last read of the portals), so a tender published last month keeps its latest
     closing date. A file whose size and row count did not change since the last read is not fetched again. The CSV
     is read as a stream (Nov-2026: 61 MB gzipped, 383 MB of text); only the rows kept, cleaned, and only when new
     or changed, reach the raw store (data/raw/freetender/<date>/<sha>.json.gz).
  2. a row is kept when it is India's, comes from a source mapped to one of our portals ([[portal]]: the GePNIC
     portal FreeTender read it from; GeM bids, Defence, PSUs, banks, the World Bank and the like are not), is a
     notice inviting tenders (not an award, grant or auction), and passes that portal's org rules and the title
     classifier exactly as a tender read from the portal would (config/portals.toml: overrides, then the rules; a
     PWD's buildings and a development authority's non-transport works are dropped: only transport works are stored).
  3. the title and the buyer (FreeTender joins the GePNIC org chain with " · ") go through the same cleaning as a
     portal's rows (gepnic.scrub: phone numbers and e-mail addresses cut, private people's names withheld) before
     anything is stored.
  4. duplicates: FreeTender's notice address ends with the portal's Tender ID ("...-2026_uprrd_150191_1"); a row
     whose Tender ID we already hold (a GePNIC copy read up to 28-Nov-2026, or an agency's own list that prints the
     CPPP id) is stored with `same_as` = that tender, else one with the same title and closing day. The citizen
     export lists one copy of such a group (tender_export._twins_not_listed): the one with the latest closing date,
     an agency's own list or the portal's copy before FreeTender's on a tie.
  5. rows -> `tenders` (source "freetender", id "freetender:<FreeTender id>", the org chain from the buyer, status
     live until its closing date passes, then closed), `tender_versions` (a snapshot per change: a later closing date
     in a later file is a bid_due_extended event, as a portal's corrigendum read by the daily crawl is),
     `tender_meta` (portal "freetender"; native_id the portal's Tender ID) and the stated value as a
     `tender_estimate` cost. `detail` keeps where it came from: FreeTender's notice page, its id, the portal it read
     the notice from, the file, the days the row was first and last seen and every closing date seen.

FreeTender is an aggregator: we cannot check its copy against the portal (the portal shows us a captcha), and the site
says so on every row it gives (contract 2.45, `aggregator` on rows and detail files). Whether its closing dates follow
the portals' corrigenda was measured on 17-Dec-2026 (docs/research/tender-sources-2026-12-17.md); `carries_corrigenda`
records the answer: without it a row past its closing date reads "closing date passed, per FreeTender as last read on
<date>", never "bids closed", and no news story is built from its rows. FreeTender carries no Indian award notices: no
award is read from it.

Rules only, no LLM.
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import os
import re
import time
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .. import config, db
from ..dates import day
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from .base import BLOCKED, ROBOTS, UNREACHABLE, CrawlContext, SourceResult, emit_event
from .gepnic import OrgRule, Portal, PortalCrawler, PortalsConfig, keep_row, load_portals, scrub
from .metro_corp_tenders import CorpPortal, expired

CONFIG_FILE = Path(os.environ.get("TRACKER_FREETENDER_FILE", config.REPO_ROOT / "config" / "freetender.toml"))
SOURCE = "freetender"
IST = ZoneInfo("Asia/Kolkata")
# notice types kept: what invites bids (FreeTender's `notice_type`; an empty one is a tender)
KEEP_TYPES = {"", "tender", "rfp", "eoi", "rfq", "prequalification", "itb", "consultancy"}
_ID_IN_URL = re.compile(r"(?<![a-z0-9])(\d{4}_[a-z][a-z0-9]*_\d+_\d+)/?$", re.I)
csv.field_size_limit(10 ** 7)


# ---------------------------------------------------------------------------
# configuration
# ---------------------------------------------------------------------------

@dataclass
class FTPortal:
    source: str  # FreeTender's `source` text
    key: str  # our portal key (config/portals.toml), or a portal of this file's own (PMGSY)
    name: str = ""
    app: str = ""
    include_all: str = ""  # every notice of the portal is a transport work of this sector (PMGSY: road)
    states: list[tuple[re.Pattern, str]] = field(default_factory=list)  # buyer pattern -> state (a portal with none)


@dataclass
class FTConfig:
    name: str
    site: str
    open_data: str
    files: str
    file_url: str
    licence: str
    licence_url: str
    credit: str
    min_interval: float = 2.5
    max_bytes: int = 200_000_000
    months_back: int = 1
    carries_corrigenda: bool = False
    portals: dict[str, FTPortal] = field(default_factory=dict)


def parse_config(raw: dict) -> FTConfig:
    s = raw.get("source") or {}
    portals = {}
    for p in raw.get("portal", []):
        if p["source"] in portals:
            raise ValueError(f"freetender.toml: source {p['source']!r} listed twice")
        portals[p["source"]] = FTPortal(source=p["source"], key=p["key"], name=p.get("name", ""), app=p.get("app", ""),
                                        include_all=p.get("include_all", ""),
                                        states=[(re.compile(x["pattern"]), x["state"]) for x in p.get("states", [])])
    cfg = FTConfig(name=s["name"], site=s["site"], open_data=s["open_data"], files=s["files"], file_url=s["file_url"],
                   licence=s["licence"], licence_url=s["licence_url"], credit=s["credit"],
                   min_interval=max(float(s.get("min_interval", 2.5)), 2.0), max_bytes=int(s.get("max_bytes", 2e8)),
                   months_back=int(s.get("months_back", 1)),
                   carries_corrigenda=bool(s.get("carries_corrigenda", False)), portals=portals)
    if "{month}" not in cfg.file_url:
        raise ValueError("freetender.toml: file_url needs {month}")
    return cfg


def load_config(path: Path | None = None) -> FTConfig:
    with open(path or CONFIG_FILE, "rb") as fh:
        return parse_config(tomllib.load(fh))


# ---------------------------------------------------------------------------
# the citizen export: FreeTender is a "portal" of its own (an aggregator), never a GePNIC one
# ---------------------------------------------------------------------------

@dataclass
class AggregatorPortal(CorpPortal):
    """FreeTender in the shape of a portal (key = tender source = id prefix); each row names the portal it was read
    from. A CorpPortal so that the export never counts it among the GePNIC portals (outages, last read)."""
    licence: str = ""
    licence_url: str = ""
    credit: str = ""
    carries_corrigenda: bool = False


def aggregator_portal(path: Path | None = None) -> AggregatorPortal | None:
    try:
        c = load_config(path)
    except OSError:
        return None
    return AggregatorPortal(key=SOURCE, name=f"{c.name} open data (an aggregator; {c.licence})", app=c.site, state=None,
                            short=c.name, status="aggregator",
                            note=f"tenders read from FreeTender's open data ({c.open_data}, {c.licence}): FreeTender "
                                 "read them from the GePNIC portals, which show us a captcha; not checked against them",
                            page_url=c.open_data, licence=c.licence, licence_url=c.licence_url, credit=c.credit,
                            carries_corrigenda=c.carries_corrigenda)


def with_freetender(cfg: PortalsConfig, path: Path | None = None) -> PortalsConfig:
    p = aggregator_portal(path)
    if p is None or p.key in cfg.portals:
        return cfg
    return PortalsConfig({**cfg.portals, p.key: p}, cfg.rules, cfg.linking)


def origin_names(path: Path | None = None) -> dict[str, str]:
    """{FreeTender source text: the portal's name as we show it} (config/portals.toml's names; PMGSY's own)."""
    try:
        c = load_config(path)
    except OSError:
        return {}
    known = load_portals().portals
    return {s: (p.name or (known[p.key].name if p.key in known else s)) for s, p in c.portals.items()}


# ---------------------------------------------------------------------------
# rows (pure)
# ---------------------------------------------------------------------------

def months_to_read(today: date, months_back: int = 1) -> list[str]:
    """This month's file and the `months_back` months before it, oldest first."""
    out, d = [], today.replace(day=1)
    for _ in range(months_back + 1):
        out.append(d.strftime("%Y-%m"))
        d = (d - timedelta(days=1)).replace(day=1)
    return out[::-1]


def gepnic_id(url: str | None) -> str | None:
    """The portal's Tender ID at the end of FreeTender's notice address ('...-2026_uprrd_150191_1' ->
    '2026_UPRRD_150191_1'), or None."""
    m = _ID_IN_URL.search((url or "").strip())
    return m.group(1).upper() if m else None


def ft_day(text: str | None) -> str | None:
    """The closing day of '2026-12-21T10:30:00+00:00': '2026-12-21', the date as printed, without its time. Measured on
    17-Dec-2026 against the 4,489 copies of the same tenders we read from the portals: FreeTender labels every time
    "+00:00", but about a third are the portal's own time in India (10:30 for 10:30) and two thirds the time in UTC
    (05:30 for 11:00 in India), and a row does not say which. The printed date is the day in India for both, except a
    UTC time from 18:30 on (a deadline after midnight in India: none among the portals' usual times), so only the day
    is kept."""
    t = (text or "").strip()
    return day(t[:10]) if t else None


def norm_title(t: str | None) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).split())[:160]


def buyer_chain(buyer: str | None) -> str:
    """FreeTender joins the portal's org chain with ' · ': 'UPRRDA · CE-PWD · SE-PWD' -> 'UPRRDA||CE-PWD||SE-PWD'."""
    parts = [" ".join(p.split()) for p in re.split(r"\s+·\s+", buyer or "") if p.strip()]
    return "||".join(parts)


def value_inr(row: dict) -> int | None:
    if (row.get("currency") or "").upper() not in ("INR", ""):
        return None
    try:
        v = float((row.get("value_amount") or "").replace(",", ""))
    except ValueError:
        return None
    return int(round(v)) if v >= 1000 else None


def read_rows(content: bytes):
    """India's rows of one monthly file (gzipped, or already decompressed when the server sent it with a gzip
    content-encoding), as a stream of dicts (the file is never held as text)."""
    raw = io.BytesIO(content)
    body = gzip.GzipFile(fileobj=raw) if content[:2] == b"\x1f\x8b" else raw
    stream = io.TextIOWrapper(body, encoding="utf-8", errors="replace", newline="")
    for row in csv.DictReader(stream):
        if (row.get("country") or "").strip().upper() in ("IN", "INDIA"):
            yield row


# ---------------------------------------------------------------------------
# the run
# ---------------------------------------------------------------------------

class FreeTender:
    def __init__(self, cfg: FTConfig | None = None, *, transport=None, sleep=time.sleep, respect_robots: bool = True,
                 rules=None, today: date | None = None):
        self.cfg = cfg or load_config()
        self.transport = transport
        self.sleep = sleep
        self.respect_robots = respect_robots
        pcfg = load_portals()
        self.portals = pcfg.portals
        self.rules = rules if rules is not None else pcfg.rules
        self.today = today
        self._crawlers: dict[str, PortalCrawler] = {}

    # -- portals -----------------------------------------------------------------
    def portal_of(self, p: FTPortal) -> Portal:
        if p.key in self.portals:
            return self.portals[p.key]
        inc = [OrgRule(id=f"freetender:{p.key}:all", decision="include", pattern=re.compile(r".*"),
                       reason=f"every notice of {p.name or p.key} is a {p.include_all} work", sector=p.include_all or None)]
        return Portal(key=p.key, name=p.name or p.key, app=p.app or self.cfg.site, state=None, short=p.name,
                      enabled=False, include=inc if p.include_all else [])

    def crawler(self, p: FTPortal, org: str | None = None) -> PortalCrawler:
        """The portal's crawler (its org rules and state); a portal with no state of its own (PMGSY) takes the state
        its buyer names (`states`), for the classifier's place search."""
        state = next((st for rx, st in p.states if org and rx.search(org)), None) if p.states else None
        key = (p.key, state)
        if key not in self._crawlers:
            portal = self.portal_of(p)
            if state:
                from dataclasses import replace
                portal = replace(portal, state=state)
            self._crawlers[key] = PortalCrawler(portal, self.rules)
        return self._crawlers[key]

    def _client(self, eng, run_id) -> PoliteClient:
        host = re.sub(r"^https?://", "", self.cfg.site).split("/")[0]
        if config.HOST_MIN_INTERVAL.get(host, 0) < self.cfg.min_interval:
            config.HOST_MIN_INTERVAL[host] = self.cfg.min_interval
        return PoliteClient(SOURCE, run_id, engine=eng, store=False, transport=self.transport, sleep=self.sleep,
                            respect_robots=self.respect_robots, max_retries=2, timeout=300)

    # -- what we hold ---------------------------------------------------------------
    @staticmethod
    def held(eng) -> tuple[dict[str, str], dict[tuple[str, str], str], dict[str, str | None]]:
        """({portal Tender ID: tender id}, {(title, closing day): tender id}, {tender id: closing}) of the tenders held
        from every other source: the GePNIC copies (their ids), the agencies' own lists (the CPPP id they print), and
        every tender closing from 1-Oct-2026 on by its title and closing day."""
        by_id: dict[str, str] = {}
        by_title: dict[tuple[str, str], str] = {}
        closing_of: dict[str, str | None] = {}
        idrx = re.compile(r"\d{4}_[A-Z][A-Z0-9]*_\d+_\d+")
        with eng.connect() as conn:
            for t in conn.execute(select(db.tenders.c.tender_id, db.tenders.c.source, db.tenders.c.title,
                                         db.tenders.c.closing_at, db.tenders.c.detail)
                                  .where(db.tenders.c.source != SOURCE)):
                closing_of[t.tender_id] = t.closing_at
                native = t.tender_id.split(":", 1)[-1].upper()
                if idrx.fullmatch(native):
                    by_id.setdefault(native, t.tender_id)
                if t.detail and '"cppp_tender_id"' in t.detail:
                    cid = ((db.loads(t.detail, {}) or {}).get("cppp_tender_id") or "").replace(" ", "").upper()
                    if idrx.fullmatch(cid):
                        by_id.setdefault(cid, t.tender_id)
                if t.closing_at and t.closing_at[:10] >= "2026-10-01" and len(norm_title(t.title)) >= 25:
                    by_title.setdefault((norm_title(t.title), t.closing_at[:10]), t.tender_id)
        return by_id, by_title, closing_of

    # -- reading -------------------------------------------------------------------
    def run(self, eng, ctx: CrawlContext, opts: dict | None = None) -> SourceResult:
        opts = opts or {}
        c = self.cfg
        counts: Counter = Counter()
        t0 = time.monotonic()
        observed = db.now_iso()
        today = self.today or datetime.fromisoformat(observed).astimezone(IST).date()
        state = self._state(eng)
        months = opts.get("months") or months_to_read(today, c.months_back)
        client = self._client(eng, ctx.run_id)
        read_files: dict[str, dict] = {}
        try:
            try:
                listing = client.get(c.files)
                files = self._listing(listing.content)
                counts["requests"] += 1
            except (RobotsDisallowed, Blocked):
                raise
            except (FetchError, ValueError) as exc:
                ctx.log(f"[{SOURCE}] list of files: {str(exc)[:160]}; reading the files by name")
                files = {}
            for month in months:
                url = c.file_url.format(month=month)
                meta = files.get(month) or {}
                last = (state.get("files") or {}).get(month) or {}
                if meta and last and meta == last.get("meta") and not opts.get("force"):
                    counts["files_unchanged"] += 1
                    ctx.log(f"[{SOURCE}] {month}: unchanged since {last.get('read')}: not fetched")
                    continue
                if meta.get("bytes") and meta["bytes"] > c.max_bytes:
                    counts["files_too_large"] += 1
                    continue
                try:  # the file as stored (no transfer decoding of a .gz)
                    f = client.get(url, ext="gz", headers={"Accept-Encoding": "identity"})
                    counts["requests"] += 1
                except (RobotsDisallowed, Blocked):
                    raise
                except FetchError as exc:
                    counts["errors"] += 1
                    ctx.log(f"[{SOURCE}] {url}: {str(exc)[:160]}")
                    continue
                if len(f.content) > c.max_bytes * 8 or not (f.content[:2] == b"\x1f\x8b" or f.content[:3] == b"id,"):
                    counts["errors"] += 1
                    ctx.log(f"[{SOURCE}] {url}: not the expected CSV ({len(f.content)} bytes)")
                    continue
                got = self.read_file(eng, ctx, client, f.content, month, url, observed, counts)
                read_files[month] = {"meta": meta, "read": observed[:10], "rows": got}
        except RobotsDisallowed as exc:
            self._status(eng, "robots", str(exc), counts, t0)
            return SourceResult("blocked", f"{SOURCE}: {exc}", dict(counts), reason=ROBOTS)
        except Blocked as exc:
            self._status(eng, "blocked", str(exc), counts, t0)
            return SourceResult("blocked", f"{SOURCE}: {exc}", dict(counts), reason=BLOCKED)
        finally:
            client.close()
        files_state = {**(state.get("files") or {}), **read_files}
        ok = bool(read_files) or counts["files_unchanged"] == len(months)
        status = "aggregator" if ok and not counts["errors"] else ("partial" if ok else "unreachable")
        self._status(eng, status, None if status == "aggregator" else f"{counts['errors']} file errors", counts, t0,
                     read=bool(read_files), files=files_state)
        detail = (f"{SOURCE}: files {', '.join(read_files) or 'none read'}; {counts['india_rows']} India rows, "
                  f"{counts['kept']} transport tenders kept ({counts['new_tenders']} new, {counts['same_as_held']} also "
                  f"held from a portal or an agency's list: {counts['same_as_by_id']} by Tender ID, "
                  f"{counts['same_as_by_title']} by title and closing day), {counts['closing_moved']} closing dates "
                  f"moved since the last read; dropped: {counts['other_source']} other sources (GeM bids "
                  f"{counts['gem']}), {counts['not_a_tender']} not a notice inviting tenders, {counts['org_excluded']} "
                  f"org not selected, {counts['not_transport']} not transport; {time.monotonic() - t0:.0f} s")
        res = "works" if status == "aggregator" else ("partial" if status == "partial" else "unreachable")
        return SourceResult(res, detail, dict(counts), reason=None if res == "works" else UNREACHABLE)

    @staticmethod
    def _listing(content: bytes) -> dict[str, dict]:
        """{YYYY-MM: {bytes, updated}} from FreeTender's list of files (its own JSON; only those two fields are kept)."""
        data = json.loads(content)
        items = data.get("files") if isinstance(data, dict) else data
        out = {}
        for x in items or []:
            if not isinstance(x, dict):
                continue
            name = str(x.get("file") or x.get("name") or x.get("url") or "")
            m = re.search(r"(\d{4}-\d{2})\.csv\.gz", name) or re.fullmatch(r"(\d{4}-\d{2})", str(x.get("month") or ""))
            if not m:
                continue
            size = x.get("bytes") or x.get("size") or x.get("size_bytes")
            out[m.group(1)] = {"bytes": int(size) if str(size or "").isdigit() else None,
                               "rows": x.get("rows") or x.get("notices")}
        return out

    def read_file(self, eng, ctx, client, content: bytes, month: str, url: str, observed: str, counts) -> int:
        """Keep, clean, dedupe and store the transport tenders of one monthly file; returns the rows kept."""
        by_id, by_title, closing_of = self.held(eng)
        mapped = self.cfg.portals
        kept: list[dict] = []
        for row in read_rows(content):
            counts["india_rows"] += 1
            p = mapped.get((row.get("source") or "").strip())
            if p is None:
                counts["other_source"] += 1
                counts["gem"] += "gem" in (row.get("source") or "").lower()
                continue
            if (row.get("notice_type") or "").strip().lower() not in KEEP_TYPES:
                counts["not_a_tender"] += 1
                continue
            title = " ".join((row.get("title") or "").split())
            chain = buyer_chain(row.get("buyer"))
            if not title or not row.get("id"):
                counts["no_title"] += 1
                continue
            cl = scrub({"title": title, "org_chain": chain})
            title, chain = cl["title"], cl["org_chain"]
            parts = chain.split("||") if chain else []
            org = parts[0] if parts else (p.name or p.key)
            cr = self.crawler(p)
            decision, unit = cr.decision_for(org, chain)
            if decision.decision not in ("include", "transport_only"):
                counts["org_excluded"] += 1
                continue
            keep, _sec = keep_row(decision, title)
            if not keep:
                counts["not_transport"] += 1
                continue
            kept.append({"row": row, "p": p, "title": title, "chain": chain or org, "org": org, "decision": decision,
                         "unit": unit})
        # the evidence: the kept rows that are new or changed since the last read, as read (cleaned)
        with eng.connect() as conn:
            held_now = {r.tender_id: (r.title, (r.closing_at or "")[:10], r.published_at) for r in conn.execute(
                select(db.tenders.c.tender_id, db.tenders.c.title, db.tenders.c.closing_at, db.tenders.c.published_at)
                .where(db.tenders.c.source == SOURCE))}
        store_rows = [{"id": k["row"]["id"], "url": k["row"].get("url"), "title": k["title"], "buyer": k["chain"],
                       "source": k["row"].get("source"), "published": k["row"].get("published_date"),
                       "closing": k["row"].get("closing_date"), "value": k["row"].get("value_amount"),
                       "currency": k["row"].get("currency"), "notice_type": k["row"].get("notice_type")} for k in kept
                      if held_now.get(f"{SOURCE}:{k['row']['id'].strip()}") !=
                      (k["title"], ft_day(k["row"].get("closing_date")) or "", day((k["row"].get("published_date") or "")[:10]))]
        counts["evidence_rows"] += len(store_rows)
        stored = client.store_content(url, json.dumps(store_rows, ensure_ascii=False).encode(), status=200,
                                      content_type="application/json", ext="json", compress=True,
                                      engine=eng) if store_rows else None
        self._store(eng, ctx, kept, by_id, by_title, closing_of, month, url, observed,
                    stored.id if stored else None, counts)
        return len(kept)

    def _store(self, eng, ctx, kept, by_id, by_title, closing_of, month, url, observed, fetch_id, counts) -> None:
        from ..costs import emit_cost, tender_mode
        from ..tender_class import simple_kind
        from .cppp import _supersede, change_events, diff_snapshots, fingerprint, snapshot_of, tender_stage

        c = self.cfg
        names = origin_names()
        seen_day = datetime.fromisoformat(observed).astimezone(IST).date().isoformat()
        with eng.connect() as conn:
            prev = {r.tender_id: r for r in conn.execute(select(db.tenders).where(db.tenders.c.source == SOURCE))}
            last: dict[str, tuple[int, dict]] = {}
            for v in conn.execute(select(db.tender_versions.c.tender_id, db.tender_versions.c.version,
                                         db.tender_versions.c.snapshot).where(
                    db.tender_versions.c.tender_id.in_(select(db.tenders.c.tender_id).where(db.tenders.c.source == SOURCE)))):
                if v.tender_id not in last or v.version > last[v.tender_id][0]:
                    last[v.tender_id] = (v.version, db.loads(v.snapshot))
        for k in kept:
            row, p = k["row"], k["p"]
            tid = f"{SOURCE}:{row['id'].strip()}"
            native = gepnic_id(row.get("url"))
            closing = ft_day(row.get("closing_date"))
            published = day((row.get("published_date") or "")[:10])
            twin = by_id.get(native) if native else None
            how = "id" if twin else None
            if twin is None and closing:
                twin = by_title.get((norm_title(k["title"]), closing[:10]))
                how = "title" if twin else None
            counts["same_as_held"] += bool(twin)
            if twin:
                counts[f"same_as_by_{how}"] += 1
            value = value_inr(row)
            prow = prev.get(tid)
            pdet = (db.loads(prow.detail, {}) or {}) if prow is not None and prow.detail else {}
            ftp = dict(pdet.get("freetender") or {})
            history = list(ftp.get("closing_seen") or [])
            if closing and (not history or history[-1][1] != closing):
                if history:
                    counts["closing_moved"] += 1
                history.append([seen_day, closing])
            ftp.update(id=row["id"].strip(), file=month, file_url=url, first_seen=ftp.get("first_seen") or seen_day,
                       last_seen=seen_day, closing_seen=history[-20:])
            origin = (row.get("source") or "").strip()
            detail = {
                "source_kind": "aggregator", "aggregator": SOURCE, "source_page": row.get("url"),
                "source_label": c.name, "origin": origin, "origin_name": names.get(origin, origin),
                "origin_portal": p.key, "origin_licence": (row.get("source_licence") or "").strip() or None,
                "native_id": native, "work_description": k["title"],
                "location": (row.get("city") or "").strip() or None, "published_at": published,
                "bid_submission_end_at": closing, "tender_value": value,
                "tender_value_from": "FreeTender (the value the portal's notice states)" if value else None,
                "notice_type": (row.get("notice_type") or "").strip() or None, "same_as": twin,
                "same_as_by": how, "freetender": ftp,
            }
            detail = {kk: vv for kk, vv in detail.items() if vv is not None}
            status = "closed" if expired(closing, observed) else "live"
            if status == "live" and not closing and (not published or published < (date.fromisoformat(seen_day)
                                                                                   - timedelta(days=90)).isoformat()):
                status = "closed"
            chain = k["chain"]
            listing = {"title": k["title"], "ref_no": None, "published_at": published, "closing_at": closing,
                       "opening_at": None, "org_chain": chain, "status": status}
            last_v = last.get(tid)
            snap = snapshot_of(listing, detail, last_v[1] if last_v else None)
            meta = self.crawler(p, k["org"]).meta_row(eng, tid, k["title"], chain, detail, k["decision"], k["unit"])
            meta.update(portal=SOURCE, native_id=native or row["id"].strip())
            stage, _ = tender_stage(k["title"])
            with eng.begin() as conn:
                values = dict(source=SOURCE, org=k["org"], org_chain=chain, ref_no=None, title=k["title"],
                              published_at=published, closing_at=closing, opening_at=None, status=status,
                              last_seen_at=observed, detail=db.dumps(detail))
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
                        snapshot=db.dumps(snap), fetch_id=fetch_id))
                    conn.execute(db.tenders.update().where(db.tenders.c.tender_id == tid).values(current_version=version))
                    counts["new_versions"] += 1
                changes = [ch for ch in diff_snapshots(last_v[1] if last_v else None, snap) if ch["field"] != "status"]
                for ev in change_events(tid, k["title"], changes, observed, list_label=c.name):
                    ev["title"] = ev["title"].replace(" — detected by crawl", f" — seen in {c.name}'s open data")
                    emit_event(conn, ctx, item_type="tender", item_id=tid, source=SOURCE, source_url=row.get("url"), **ev)
                if prow is None and published:
                    emit_event(conn, ctx, item_type="tender", item_id=tid, event_type="tender_published",
                               key=published, stage="tender" if stage == "operations" else stage, event_date=published,
                               date_kind="actual", title=f"Tender published (via {c.name}, read from {names.get(origin, origin)})",
                               source=SOURCE, source_url=row.get("url"),
                               evidence=f"{c.name} open data {month}: published_date {row.get('published_date')}",
                               confidence=0.8, extractor="rule", data={"via": SOURCE, "origin": origin})
                _supersede(conn, tid, "bid_due_current", closing)
                twin_close = (closing_of.get(twin) or "")[:10] if twin else ""
                if twin_close and closing and closing > twin_close:  # the portal's frozen copy closed earlier
                    counts["later_than_twin"] += 1
                    delta = (date.fromisoformat(closing) - date.fromisoformat(twin_close)).days
                    emit_event(conn, ctx, item_type="tender", item_id=tid, event_type="bid_due_extended", key=closing,
                               stage="tender" if stage == "operations" else stage, event_date=seen_day,
                               date_kind="reported",
                               title=f"Bid due date extended: {twin_close} → {closing} ({delta:+d} d) — "
                                     f"{c.name}'s copy against the portal's as we last read it",
                               source=SOURCE, source_url=row.get("url"),
                               evidence=f"the portal's copy ({twin}) closes {twin_close}; {c.name}'s open data "
                                        f"({month}) gives {closing}", confidence=0.8, extractor="twin",
                               data={"old": twin_close, "new": closing, "delta_days": delta, "basis": "twin",
                                     "twin": twin, "via": SOURCE})
                if value:
                    counts["with_value"] += 1
                    mode = tender_mode(k["title"], None)
                    emit_cost(conn, ctx, item_type="tender", item_id=tid, key=f"tender_estimate:{value}",
                              cost_kind="tender_estimate", amount_inr=value,
                              basis="epc_contract" if mode == "EPC" else "unknown",
                              as_of_date=published or seen_day, incl_gst=None, source=SOURCE,
                              source_url=row.get("url"),
                              evidence=f"{c.name} open data {month}: value_amount {row.get('value_amount')} INR",
                              confidence=0.8, extractor="rule", raw_text=row.get("value_amount"),
                              data={"note": f"the value the notice states, as {c.name} read it from "
                                            f"{names.get(origin, origin)} ({c.licence}); not checked against the portal",
                                    "contract_kind": simple_kind(k["title"], None), "mode": mode, "via": SOURCE})
                db.upsert(conn, db.tender_meta, meta, ["tender_id"], [kk for kk in meta if kk != "tender_id"])
            counts["kept"] += 1

    # -- bookkeeping -----------------------------------------------------------------
    @staticmethod
    def _state(eng) -> dict:
        with eng.connect() as conn:
            row = conn.execute(select(db.portal_status.c.counts).where(db.portal_status.c.portal == SOURCE)).first()
        counts = (db.loads(row.counts, {}) or {}) if row and row.counts else {}
        return {"files": counts.get("files") or {}}

    def _status(self, eng, status: str, reason: str | None, counts, t0: float, read: bool = False,
                files: dict | None = None) -> None:
        """portal_status of FreeTender (the export's portals list: status "aggregator", last_ok_at = the last day a
        file was read whole); its counts keep what each file was when last read (size, rows), so an unchanged file
        is not fetched again."""
        now = db.now_iso()
        if files is None:
            files = self._state(eng).get("files") or {}
        row = {"portal": SOURCE, "name": f"{self.cfg.name} open data ({self.cfg.licence})", "state": None,
               "app_url": self.cfg.open_data, "status": status, "reason": reason, "checked_at": now,
               "run_seconds": round(time.monotonic() - t0, 1), "counts": db.dumps({**dict(counts), "files": files}),
               "orgs_total": None, "orgs_selected": None, "tenders_total": counts.get("india_rows"),
               "tenders_selected": counts.get("kept")}
        upd = [k for k in row if k != "portal"]
        if read:
            row["last_ok_at"] = now
            upd.append("last_ok_at")
        with eng.begin() as conn:
            db.upsert(conn, db.portal_status, row, ["portal"], upd)


def crawl(eng, opts: dict | None = None, *, log=print, transport=None, sleep=time.sleep, respect_robots: bool = True,
          rules=None, config_path: Path | None = None, today: date | None = None) -> dict:
    from ..pipeline import finish_run, start_run

    run_id = start_run(eng, SOURCE)
    ctx = CrawlContext(run_id=run_id, engine=eng, projects=[], log=log)
    ft = FreeTender(load_config(config_path), transport=transport, sleep=sleep, respect_robots=respect_robots,
                    rules=rules, today=today)
    try:
        res = ft.run(eng, ctx, opts)
        out = {"status": res.status, "detail": res.detail, "counts": res.counts, "reason": res.reason}
    except Exception as exc:  # noqa: BLE001 - the daily run goes on
        out = {"status": "error", "detail": f"{type(exc).__name__}: {exc}"}
    log(f"[{SOURCE}] -> {out['status']}: {out['detail']}")
    with eng.begin() as conn:
        db.set_source_status(conn, SOURCE, out["status"] if out["status"] != "error" else "unreachable",
                             out["detail"][:2000])
    finish_run(eng, run_id, out)
    return {**out, "new_events": len(ctx.new_events)}
