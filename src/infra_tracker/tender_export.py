"""Citizen tender files (contract 2.2, documented in app/public/data/DATA_CONTRACT.md "Tenders"):

    tenders/index.json         totals by sector / kind / state, per-portal coverage, the most-extended tenders,
                               and the file of each state
    tenders/<state-slug>.json  one compact row per transport tender in that state (road, bridge, metro, rail,
                               other transport): org, title, sector, kind, district, published, original vs
                               current closing, extensions, days slipped, est. cost (estimate-flagged), linked
                               project id, source URL; and the state's districts
    tenders/<state-slug>/<district-slug>.json   only for a state whose file would exceed SPLIT_BYTES (UP, MP, ...):
                               its rows move to one file per district (phones), the state file keeps the districts
    tenders/d/<id>.json        one detail file per listed tender (tender_detail.py, contract 2.22; served from R2)

Rows: live tenders of every selected org on every crawled GePNIC portal, plus tenders that left the live list in
the last CLOSED_DAYS days (status "closed"). Since 2.38 (issue #65) a tender is "live" only while its closing date
has not passed on the run date (no closing date: published in the last 90 days), whatever its source last gave
(tender_status.py); the site says "Bids closed <date>" for the others. The index, its states and the state / district files say when their
tenders were last really read and whether the portals are down (contract 2.29, `portals_out`, `reading`). Tenders of
a selected org that are not transport (a PWD's building works) are counted in the index (`non_transport`) but not
listed. Read-only on the DB (in-memory copy); every file is written atomically, index last; state files that are no
longer produced are removed.

Also here: `reclassify` (tracker tenders classify) and `summary` (tracker tenders stats).
"""

from __future__ import annotations

import json
import os
import re
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from . import config, db, export, plain
from .costs import calibrate_emd, calibration_org, rupees
from .tender_class import RULES_VERSION, SECTORS, SIMPLE_KINDS, TRANSPORT_SECTORS
from .tender_geo import canon_district, official_districts, slug
from .tender_status import row_status
from .names import MARKER
from .title_mask import mask

IST = ZoneInfo("Asia/Kolkata")
CLOSED_DAYS = 60
DIR = "tenders"
INDEX = f"{DIR}/index.json"
SPLIT_BYTES = 400_000  # a state file larger than this is split into one file per district
UNKNOWN_DISTRICT = "district-unknown"  # slug of the rows whose district is not known


def contract_version() -> str:
    """The citizen contract's version (citizen_export.CONTRACT_VERSION; tenders/ arrived in 2.2)."""
    from .citizen_export import CONTRACT_VERSION
    return CONTRACT_VERSION


def _encode(obj) -> bytes:
    return json.dumps(export._clean(plain.annotate(obj)), ensure_ascii=False, separators=(",", ":"),  # 2.19
                      default=str).encode("utf-8")
NHAI = "National Highways Authority of India"
# labels from the strings file (2.19: tender.sector.<key> / tender.kind.<key>, so `label_i18n` carries the key)
SECTOR_LABELS = {k: plain.t(f"tender.sector.{k}") for k in SECTORS}
KIND_LABELS = {k: plain.t(f"tender.kind.{k}") for k in SIMPLE_KINDS}


def _portals():
    """config/portals.toml plus the metro corporations' own tender pages (config/metro_tender_pages.toml), the
    agencies' own lists (config/state_tender_pages.toml) and FreeTender's open data (config/freetender.toml, 2.45)."""
    from .sources.freetender import with_freetender
    from .sources.gepnic import load_portals
    from .sources.metro_corp_tenders import with_corp_pages
    from .sources.state_tender_pages import with_site_pages
    return with_freetender(with_site_pages(with_corp_pages(load_portals())))


def state_coverage(cfg, path: Path | None = None) -> dict[str, dict]:
    """{state: {portal, url, why}} for the states whose own tender portal we do not read (05-Dec-2026: Karnataka,
    Andhra Pradesh, Telangana, Bihar, Gujarat, Chhattisgarh, Maharashtra, Manipur; Karnataka's KPPP read since
    10-Dec-2026): their tender pages hold only what
    the central portal (CPPP) and the agencies' own sites we read list, and say so. why: custom | login | robots |
    unsupported (config/portals.toml [[state_portal_not_read]], and the disabled [[portal]] entries)."""
    import tomllib
    from .sources.gepnic import PORTALS_FILE
    out: dict[str, dict] = {}
    for k, p in cfg.portals.items():
        if not p.enabled and p.state and k in gepnic_keys(cfg):
            out[p.state] = {"portal": p.name, "url": p.app, "why": p.status if p.status in ("robots", "unsupported")
                            else "custom"}
    with open(path or PORTALS_FILE, "rb") as fh:
        for e in tomllib.load(fh).get("state_portal_not_read", []):
            out[e["state"]] = {"portal": e["name"], "url": e.get("url"), "why": e.get("why") or "custom"}
    return out


def tender_slug(tender_id: str) -> str:
    """URL-safe id: "rj:2026_CEPWD_605686_1" -> "rj-2026-cepwd-605686-1"; CPPP ids get a "cppp-" prefix."""
    tid = tender_id if ":" in tender_id else f"cppp:{tender_id}"
    return slug(tid)


def _d(v: str | None) -> str | None:
    return v[:10] if v else None


def extension_view(t, detail: dict, corrs: list, diffs: list[dict]) -> dict:
    """Original vs current closing, number of extensions and days slipped; same rules as the analyst export
    (export.build_tender_rows): exact from the corrigendum history ("history"), 0 when the detail page lists no
    date corrigendum ("none_listed"), from crawl diffs ("diff"), else only the corrigendum count in the titles."""
    current = detail.get("bid_submission_end_at") or t.closing_at
    original, chain = export._date_history(corrs)
    ext, basis, slipped, steps = None, None, None, []
    date_corr = [c for c in (detail.get("corrigenda") or []) if (c.get("type") or "").lower() == "date"]
    if original is not None or chain:
        steps = [c["delta_days"] for c in chain if (c["delta_days"] or 0) > 0]
        ext, basis = len(steps), "history"
        slipped = export._days(current, original) if original else None
    elif diffs:
        olds = sorted(x.get("old") for x in diffs if x.get("old"))
        original = olds[0] if olds else None
        ext, basis = len(diffs), "diff"
        slipped = export._days(current, original) if original else None
    elif t.detail and not date_corr:
        ext, basis, slipped, original = 0, "none_listed", 0, current
    seen = None
    if date_corr:
        nums = [n for n in (export.corrigendum_number(c.get("title")) for c in date_corr) if n]
        seen = max(nums) if nums else len(date_corr)
        if ext is None:
            basis = "detail_titles"
    return {"original": original, "current": current, "extensions": ext, "basis": basis, "slipped": slipped,
            "corrigenda_seen": seen, "steps": steps}


def site_closed(p, closing: str | None, last_seen: str | None) -> bool:
    """A tender on an agency's own website (a metro corporation's or a state department's page: CorpPortal) whose
    closing day had passed on the day the page was last read. Those pages keep old notices (GMRC's from 2024, Pune
    Metro's from 2022: 123 of 142 "live" rows on 05-Dec-2026). The export no longer needs it (since 2.38 every tender
    past its closing date on the run date is closed, tender_status.row_status); the audit's check uses it."""
    from .sources.metro_corp_tenders import CorpPortal
    if not isinstance(p, CorpPortal) or not closing:
        return False
    read = _ist_day(last_seen)
    return bool(read) and closing[:10] < read


def _twins_not_listed(conn, cfg) -> set[str]:
    """Copies of one tender are listed once (`same_as`): an agency's own website (config/state_tender_pages.toml) and
    a GePNIC portal's copy, and since 2.45 FreeTender's (sources/freetender.py) and either of them. Of a group, the
    copy with the latest closing day is listed; on a tie the agency's own list first, then the portal's copy, then
    FreeTender's. NHAI's website keeps a tender's first closing date (Kharar-Ludhiana NH-95 reads 29-Jun-2026 there,
    29-Dec-2026 on CPPP); the portals are behind a captcha since 24-Nov-2026, their copies frozen at the last read,
    while FreeTender's open data carries most later dates. Returns the tender ids not to list."""
    from .sources.freetender import SOURCE as FT
    from .sources.state_tender_pages import SitePortal
    site_sources = {p.source for p in cfg.portals.values() if isinstance(p, SitePortal)}
    edges = []
    for t in conn.execute(select(db.tenders.c.tender_id, db.tenders.c.detail).where(
            db.tenders.c.source.in_(site_sources | {FT}), db.tenders.c.detail.like('%"same_as"%'))):
        twin = (db.loads(t.detail, {}) or {}).get("same_as")
        if twin:
            edges.append((t.tender_id, twin))
    if not edges:
        return set()
    parent: dict[str, str] = {}

    def find(x):
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x
    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    members = {x for e in edges for x in e}
    info = {r.tender_id: (r.closing_at, r.source) for r in conn.execute(
        select(db.tenders.c.tender_id, db.tenders.c.closing_at, db.tenders.c.source)
        .where(db.tenders.c.tender_id.in_(list(members))))}
    groups: dict[str, list[str]] = defaultdict(list)
    for x in members:
        if x in info:
            groups[find(x)].append(x)
    rank = lambda src: 0 if src in site_sources else (2 if src == FT else 1)  # noqa: E731
    out = set()
    for ids in groups.values():
        if len(ids) < 2:
            continue
        best = max(ids, key=lambda x: ((info[x][0] or "")[:10], -rank(info[x][1]), x))
        out |= set(ids) - {best}
    return out


def aggregator_of(p, d: dict, last_seen: str | None) -> dict | None:
    """A row read from FreeTender's open data (2.45): who gave it, under which licence, its notice page there, the
    portal it was read from, the day we last read it, and that it is not checked against that portal (the portal shows
    us a captcha); None for every other row."""
    from .sources.freetender import AggregatorPortal
    if not isinstance(p, AggregatorPortal):
        return None
    ft = d.get("freetender") or {}
    page = d.get("source_page")
    return {"name": p.short or p.name, "site": p.app, "licence": p.licence, "licence_url": p.licence_url,
            "credit": p.credit, "page": page if isinstance(page, str) and page.startswith("https://") else None,
            "origin": d.get("origin_name") or d.get("origin"), "read": ft.get("last_seen") or _ist_day(last_seen),
            "checked": False, "corrigenda": bool(p.carries_corrigenda)}


def build_rows(conn, today: date, keep: set[str] | None = None) -> tuple[list[dict], dict]:
    """(rows of every exported tender incl. non-transport, context) from a DB connection. `keep`: tender ids to
    return whatever their age (a project's tender history, contract 2.11), not only the live ones and those closed in
    the last CLOSED_DAYS days; the state files never pass it."""
    from .tender_link import accepted_links

    cfg = _portals()
    by_source = {p.source: p for p in cfg.portals.values()}
    meta = {m.tender_id: m for m in conn.execute(select(db.tender_meta))}
    corr: dict[str, list] = defaultdict(list)
    for c in conn.execute(select(db.corrigenda).where(db.corrigenda.c.tender_id.in_(select(db.tender_meta.c.tender_id)))):
        corr[c.tender_id].append(c)
    diffs = export._diff_extensions(conn)
    costs = export._cost_rows_by_item(conn)
    cal = calibrate_emd(conn.engine)
    links = accepted_links(conn)
    excluded_orgs = {(o.portal, o.sub_org or o.org) for o in conn.execute(
        select(db.portal_orgs.c.portal, db.portal_orgs.c.org, db.portal_orgs.c.sub_org)
        .where(db.portal_orgs.c.decision == "exclude"))}
    cutoff = (today - timedelta(days=CLOSED_DAYS)).isoformat()
    official = official_districts()  # one spelling per district; another state's district is "not known"
    superseded = _twins_not_listed(conn, cfg)
    rows = []
    for t in conn.execute(select(db.tenders).where(db.tenders.c.tender_id.in_(select(db.tender_meta.c.tender_id)))):
        m = meta.get(t.tender_id)
        p = by_source.get(t.source)
        if m is None or p is None or t.tender_id in superseded:
            continue
        if m.org_decision == "exclude" or (m.portal, m.org_unit or t.org) in excluded_orgs:
            continue  # the org's decision changed to exclude since it was crawled
        d = db.loads(t.detail, {}) or {}
        ext = extension_view(t, d, corr.get(t.tender_id, []), diffs.get(t.tender_id, []))
        # open only while its closing date has not passed on the run date (issue #65): a portal behind its captcha
        # (or an agency's page that keeps old notices) still lists it "live" as last read; no closing date: the
        # 90-day rule (tender_status.py)
        status = row_status(t.status, ext["current"], t.published_at, today)
        if status != "live" and (ext["current"] or "") < cutoff and t.tender_id not in (keep or ()):
            continue
        cost = export.est_cost(d, costs.get(t.tender_id, []), cal, calibration_org(t.source, t.org), t.title)
        lk = links.get(t.tender_id) or []
        agg = aggregator_of(p, d, t.last_seen_at)
        rows.append({
            "id": tender_slug(t.tender_id),
            "tender_id": m.native_id,
            "ref": t.ref_no,
            "portal": m.portal,
            "org": m.org_unit or t.org,
            # private people's names withheld with today's rules (title_mask), whatever the rules were at ingest
            "title": mask(t.title) if t.title else t.title,
            "sector": m.sector,
            "kind": m.kind,
            "mode": m.mode,
            "state": m.state,
            "district": canon_district(m.state, m.district, official),
            "published": _d(t.published_at),
            "closing_original": ext["original"],
            "closing_current": ext["current"],
            "extensions": ext["extensions"],
            "extensions_basis": ext["basis"],
            "corrigenda_seen": ext["corrigenda_seen"],
            "days_slipped": ext["slipped"],
            "est_cost_inr": cost["amount_inr"],
            "est_cost_cr": round(cost["amount_inr"] / 1e7, 2) if cost["amount_inr"] else None,
            "est_cost_is_estimate": cost["is_estimate"],
            "est_cost_basis": cost["basis"],
            "status": status,
            "project": lk[0]["project_id"] if lk else None,
            # FreeTender's notice page (it links the portal's notice); a portal's public organisation page otherwise
            "url": agg["page"] if agg and agg.get("page") else p.org_page,
            "aggregator": agg,
            "_steps": ext["steps"],
            "_tid": t.tender_id,
            "_nhai": t.source == "cppp" and t.org == NHAI,
        })
    # the readable title per language beside the official one (contract 2.34, tender_titles.py)
    # and the same private names withheld in all of them (tender_titles.withhold: the rules may read the English one
    # better than the official one)
    from .tender_titles import plain_field, readable_all, withhold
    plain = readable_all(conn, [r["title"] or "" for r in rows])
    for r in rows:
        r["title"], r["title_plain"] = withhold(r["title"], plain_field(plain[r["title"] or ""]))
    rows.sort(key=lambda r: (r["published"] or "", r["id"]), reverse=True)
    return rows, {"cfg": cfg}


# ---------------------------------------------------------------------------
# when the tenders were last really read, and whether the portals are down (contract 2.29)
# ---------------------------------------------------------------------------

# portal_status of a run that read no list. "blocked" is not one: the portal refused us, which is not an outage.
# ("robots" on an enabled portal is a robots.txt that answered with a server error; "captcha": a portal behind its
# captcha, only probed, config/portals.toml `captcha_since`.)
NOT_READ = ("maintenance", "unreachable", "unsupported", "robots", "captcha")
STALE_AFTER = timedelta(days=2)  # a portal not read for this long before its last check is down on its own


def _when(v: str | None) -> datetime | None:
    if not v:
        return None
    d = datetime.fromisoformat(v)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _ist_day(v: str | None) -> str | None:
    d = _when(v)
    return d.astimezone(IST).date().isoformat() if d else None


def gepnic_keys(cfg) -> set[str]:
    """The GePNIC portals of the config (CPPP + state / UT), not the metro corporations' or the state departments' own
    websites (state_tender_pages.SitePortal is a CorpPortal)."""
    from .sources.metro_corp_tenders import CorpPortal
    return {k for k, p in cfg.portals.items() if not isinstance(p, CorpPortal)}


def portals_out(cfg, status: dict) -> dict[str, str]:
    """{portal key: "maintenance" | "unread"}: the enabled GePNIC portals that are down, from their stored
    portal_status alone (no date is configured). A portal whose last run read no list (NOT_READ, or any status but
    "ok" once its last good read is STALE_AFTER old) is down when
      - that run met its maintenance notice, or
      - more than half of the enabled portals read no list on their last run (then a 503 or a timeout counts the
        same as the notice), or
      - its last good read is STALE_AFTER or more before that run (also a portal that refused us: "blocked").
    A single portal that fails once is not down."""
    keys = gepnic_keys(cfg)
    ran = {k: status[k] for k, p in cfg.portals.items() if p.enabled and k in keys and k in status}

    def stale(st) -> bool:
        ok, seen = _when(st.last_ok_at), _when(st.checked_at)
        return bool(ok and seen and seen - ok >= STALE_AFTER)

    # a portal that refused us ("blocked") long enough is down too: its tenders were last read on that day, whatever
    # the reason (05-Dec-2026: Rajasthan's and Uttarakhand's portals answered with their maintenance page and an expired
    # session; their 343 open tenders, last read on 28-Nov, were dated "as of" today)
    unread = {k: st for k, st in ran.items() if st.status in NOT_READ or (st.status != "ok" and stale(st))}
    wide = 2 * len(unread) > len(ran)
    out = {}
    for k, st in unread.items():
        if st.status == "maintenance" or wide or stale(st):
            out[k] = "maintenance" if st.status == "maintenance" else "unread"
    return out


def _mode_day(days: list[str]) -> str | None:
    """The day most often in `days` (the earlier one on a tie)."""
    c = Counter(d for d in days if d)
    return min((d for d, n in c.items() if n == max(c.values())), default=None)


def reading(rows: list[dict], out: dict[str, str], read_on: dict[str, str | None], gepnic: set[str], *,
            whole: bool = False) -> dict:
    """{last_read, outage} of a list of rows (open transport tenders; all of them when none is open).

    last_read  the day most of its GePNIC-portal tenders were last read (null when it has none)
    outage     null, or, when some of its tenders come from portals that are down (`out`; for the whole index: at
               least half of them), {reason: maintenance | unread (what most of those portals' last run met: one vote
               per portal for the whole index, per tender for a state or district),
               read: the day most of those tenders were last read, tenders: how many, others: the other tenders
               (metro corporations' own sites, portals that are up), others_read: the earliest day those were read}"""
    rows = [r for r in rows if r["sector"] != "non_transport"]
    rows = [r for r in rows if r["status"] == "live"] or rows
    last = _mode_day([read_on.get(r["portal"]) for r in rows if r["portal"] in gepnic])
    hit = [r for r in rows if r["portal"] in out and read_on.get(r["portal"])]
    if not hit or (whole and 2 * len(hit) < len(rows)):
        return {"last_read": last, "outage": None}
    rest = [r for r in rows if not (r["portal"] in out and read_on.get(r["portal"]))]
    if whole:
        # the national headline: what most of the down portals met, one vote each (06-Dec-2026: CPPP and 20 portals
        # showed their maintenance notice, 7 refused us; by tenders the refusals of Rajasthan, Tamil Nadu, West Bengal
        # and Uttarakhand outweighed them and the headline read "could not be read")
        down = {r["portal"] for r in hit}
        said, n = sum(1 for k in down if out[k] == "maintenance"), len(down)
    else:  # a state's or district's tenders: what the portals most of them come from met
        said, n = sum(1 for r in hit if out[r["portal"]] == "maintenance"), len(hit)
    return {"last_read": last, "outage": {
        "reason": "maintenance" if 2 * said >= n else "unread",
        "read": _mode_day([read_on[r["portal"]] for r in hit]), "tenders": len(hit), "others": len(rest),
        "others_read": min((read_on[r["portal"]] for r in rest if read_on.get(r["portal"])), default=None)}}


ROW_KEYS = ("id", "tender_id", "ref", "portal", "org", "title", "title_plain", "sector", "kind", "mode", "state", "district",
            "published", "closing_original", "closing_current", "extensions", "extensions_basis", "corrigenda_seen",
            "days_slipped", "est_cost_inr", "est_cost_cr", "est_cost_is_estimate", "est_cost_basis", "status",
            "project", "url")


def _public(r: dict) -> dict:
    out = {k: r[k] for k in ROW_KEYS}
    if r.get("aggregator"):  # 2.45: only on the rows read from FreeTender's open data
        out["aggregator"] = r["aggregator"]
    return out


def _agg(rows: list[dict]) -> dict:
    transport = [r for r in rows if r["sector"] != "non_transport"]
    ext = [r for r in transport if r["extensions_basis"] in ("history", "diff") and (r["extensions"] or 0) > 0]
    slips = [r["days_slipped"] for r in ext if r["days_slipped"] is not None]
    return {
        "tenders": len(transport),
        "live": sum(1 for r in transport if r["status"] == "live"),
        "non_transport": len(rows) - len(transport),
        "by_sector": {s: sum(1 for r in transport if r["sector"] == s) for s in TRANSPORT_SECTORS},
        "by_kind": {k: sum(1 for r in transport if r["kind"] == k) for k in SIMPLE_KINDS},
        "extended": len(ext),
        # 2.35: of the live ones only (the page's "N live" sits beside it; `extended` also counts those closed in the
        # last CLOSED_DAYS days: 4,254 against 2,167 live on 05-Dec-2026)
        "extended_live": sum(1 for r in ext if r["status"] == "live"),
        "extensions_verified": sum(1 for r in transport if r["extensions_basis"] in ("history", "diff", "none_listed")),
        "days_slipped_median": statistics.median(slips) if slips else None,
        "with_est_cost": sum(1 for r in transport if r["est_cost_inr"]),
        # 2.45: of these, read from FreeTender's open data (shown "via FreeTender", not checked against the portals)
        "via_aggregator": sum(1 for r in transport if r.get("aggregator")),
        "via_aggregator_live": sum(1 for r in transport if r.get("aggregator") and r["status"] == "live"),
        "est_cost_estimated": sum(1 for r in transport if r["est_cost_is_estimate"]),
        "est_cost_cr_total": round(sum(r["est_cost_inr"] or 0 for r in transport) / 1e7, 2),
        "linked": sum(1 for r in transport if r["project"]),
    }


def most_extended(rows: list[dict], limit: int = 20, exclude_nhai: bool = False) -> list[dict]:
    c = [r for r in rows if r["sector"] != "non_transport" and r["extensions_basis"] in ("history", "diff")
         and (r["extensions"] or 0) > 0 and (not exclude_nhai or not r["_nhai"])]
    c.sort(key=lambda r: (-(r["extensions"] or 0), -(r["days_slipped"] or 0), r["id"]))
    return [{**{k: r[k] for k in ("id", "portal", "state", "org", "title", "title_plain", "sector", "extensions",
                                  "days_slipped", "closing_original", "closing_current", "project")},
             **({"aggregator": r["aggregator"]} if r.get("aggregator") else {})} for r in c[:limit]]


def build(engine, today: date | None = None) -> dict:
    """{relative path: obj} for the tenders/ directory (index last when written)."""
    today = today or datetime.now(IST).date()
    from . import tender_detail
    from .sources.freetender import AggregatorPortal
    with engine.connect() as conn:
        rows, ctx = build_rows(conn, today)
        details = tender_detail.build_files(conn, rows)  # tenders/d/<id>.json (contract 2.22), stable day to day
        status = {r.portal: r for r in conn.execute(select(db.portal_status))}
        corr_by_portal = dict(conn.execute(
            select(db.tender_meta.c.portal, func.count(func.distinct(db.corrigenda.c.tender_id)))
            .join(db.corrigenda, db.corrigenda.c.tender_id == db.tender_meta.c.tender_id)
            .group_by(db.tender_meta.c.portal)).all())
    cfg = ctx["cfg"]
    out = portals_out(cfg, status)
    coverage = state_coverage(cfg)
    read_on = {k: _ist_day(st.last_ok_at) for k, st in status.items()}
    gep = gepnic_keys(cfg)
    cv = contract_version()
    generated = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    by_state: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_state[r["state"] or "Unknown"].append(r)
    files: dict[str, dict] = {}
    states = []
    for st in sorted(by_state):
        srows = by_state[st]
        name = None if st == "Unknown" else st
        s = "unknown" if st == "Unknown" else slug(st)
        path = f"{DIR}/{s}.json"
        pub = [_public(r) for r in srows if r["sector"] != "non_transport"]
        rd = reading(srows, out, read_on, gep)
        # 2.35: the state's own tender portal is not read (null when it is, or for no state)
        cov = {"own_portal_not_read": coverage.get(name)} if name else {}
        head = {"contract_version": cv, "generated_at": generated, "today": today.isoformat(), "state": name,
                "slug": s, "count": len(pub), **rd, **cov}
        by_d: dict[str | None, list[dict]] = defaultdict(list)
        for r in pub:
            by_d[r["district"]].append(r)
        split = len(_encode({**head, "rows": pub})) > SPLIT_BYTES
        districts = []
        for d in sorted(by_d, key=lambda x: (x is None, x or "")):
            drows = by_d[d]
            ds = slug(d) if d else UNKNOWN_DISTRICT
            entry = {"name": d, "slug": ds, "tenders": len(drows), "live": sum(1 for r in drows if r["status"] == "live"),
                     "extended": sum(1 for r in drows if r["extensions_basis"] in ("history", "diff")
                                     and (r["extensions"] or 0) > 0),
                     "extended_live": sum(1 for r in drows if r["status"] == "live"
                                          and r["extensions_basis"] in ("history", "diff") and (r["extensions"] or 0) > 0)}
            if split:
                dpath = f"{DIR}/{s}/{ds}.json"
                files[dpath] = {**head, "state_slug": s, "district": d, "slug": ds, "count": len(drows), "rows": drows}
                entry.update(file=dpath, bytes=len(_encode(files[dpath])))
            districts.append(entry)
        files[path] = {**head, "split": split, "districts": districts, "rows": [] if split else pub}
        states.append({"name": name, "slug": s, "file": path, "bytes": len(_encode(files[path])), "split": split,
                       **rd, **cov, **_agg(srows),
                       "districts": [{"name": d["name"], "slug": d["slug"], "tenders": d["tenders"], "live": d["live"]}
                                     for d in districts]})
    portals = []
    for k, p in cfg.portals.items():
        st = status.get(k)
        prow = [r for r in rows if r["portal"] == k]
        portals.append({"key": k, "name": p.name, "state": p.state, "url": p.org_page,
                        "status": (st.status if st else ("not_run" if p.enabled else p.status)),
                        "reason": (st.reason if st and st.reason else (None if p.enabled else p.note)) or None,
                        "note": p.note or None, "enabled": p.enabled,
                        "orgs_total": st.orgs_total if st else None, "orgs_selected": st.orgs_selected if st else None,
                        "tenders_total": st.tenders_total if st else None,
                        "tenders_kept": st.tenders_selected if st else None,
                        "tenders": sum(1 for r in prow if r["sector"] != "non_transport"),
                        "with_corrigenda_history": corr_by_portal.get(k, 0),
                        "checked_at": st.checked_at if st else None, "last_ok_at": st.last_ok_at if st else None,
                        "last_read": read_on.get(k), "outage": out.get(k)})
    index = {
        "contract_version": cv, "generated_at": generated, "today": today.isoformat(),
        "rules_version": RULES_VERSION,
        **reading(rows, out, read_on, gep, whole=True),
        "totals": _agg(rows),
        "sectors": [{"key": s, "label": SECTOR_LABELS[s]} for s in SECTORS],
        "kinds": [{"key": k, "label": KIND_LABELS[k]} for k in SIMPLE_KINDS],
        "states": states,
        "portals": portals,
        "most_extended": most_extended(rows),
        # 2.45: the aggregators some rows were read from (FreeTender): name, site, licence, and whether its closing
        # dates follow the portals' corrigenda
        "aggregators": [{"key": k, "name": p.short or p.name, "site": p.app, "licence": p.licence,
                         "licence_url": p.licence_url, "credit": p.credit, "corrigenda": bool(p.carries_corrigenda),
                         "last_read": read_on.get(k)}
                        for k, p in cfg.portals.items() if isinstance(p, AggregatorPortal)],
        "files": {"state": f"{DIR}/{{slug}}.json", "detail": f"{tender_detail.DIR}/{{id}}.json"},
        "details": len(details),
        "closed_days": CLOSED_DAYS,
    }
    files.update(details)
    files[INDEX] = index
    return files


def build_files(db_path: Path | None = None, today: date | None = None) -> dict[str, dict]:
    """tenders/ files from an in-memory copy of the DB, for citizen_export.main; {} (with a warning) on failure so
    the rest of the citizen export is never blocked by the tender files."""
    import sys
    import traceback

    try:
        engine = export.snapshot_engine(db_path or export._sqlite_path(config.DB_URL))
        return build(engine, today=today)
    except Exception as exc:  # noqa: BLE001
        print(f"warning: tender files not written: {type(exc).__name__}: {exc}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        return {}


def remove_stale(out_dir: Path, files: dict[str, dict]) -> int:
    """Delete tenders/ files (state and district) that this build did not produce."""
    root = Path(out_dir)
    keep = {rel for rel in files if rel.startswith(DIR + "/")}
    removed = 0
    for p in sorted((root / DIR).rglob("*.json")):
        if p.relative_to(root).as_posix() not in keep:
            p.unlink()
            removed += 1
    for d in sorted((root / DIR).glob("*/"), reverse=True):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    return removed


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def write(files: dict[str, dict], out_dir: Path) -> dict:
    """Standalone write of tenders/ (`tracker tenders export`); citizen-export writes them with its own files."""
    sizes = {}
    for rel, obj in files.items():
        if rel == INDEX:
            continue
        data = _encode(obj)
        _write_atomic(out_dir / rel, data)
        sizes[rel] = len(data)
    removed = remove_stale(out_dir, files)
    data = _encode(files[INDEX])
    _write_atomic(out_dir / INDEX, data)
    sizes[INDEX] = len(data)
    return {"sizes": sizes, "removed": removed}


def check(out_dir: Path) -> list[str]:
    """Contract check of tenders/ (run by citizen-export)."""
    errs: list[str] = []
    try:
        index = json.loads((out_dir / DIR / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"{DIR}/index.json unreadable: {exc}"]
    if index.get("contract_version") != contract_version():
        errs.append(f"{DIR}/index.json: contract_version {index.get('contract_version')!r}")
    for k in ("generated_at", "totals", "sectors", "kinds", "states", "portals", "most_extended", "files", "last_read",
              "outage"):
        if k not in index:
            errs.append(f"{DIR}/index.json: missing {k}")
    ids: set[str] = set()

    def read(rel: str):
        try:
            return json.loads((out_dir / rel).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            errs.append(f"{rel}: unreadable ({exc})")
            return None

    for s in index.get("states", []):
        f = read(s["file"])
        if f is None:
            continue
        parts = [(s["file"], f)]
        if f.get("split"):
            if f.get("rows"):
                errs.append(f"{s['file']}: split, but rows are inline")
            parts = [(d["file"], read(d["file"])) for d in f.get("districts", [])]
            parts = [(rel, x) for rel, x in parts if x is not None]
            if sum(x.get("count", 0) for _, x in parts) != f.get("count"):
                errs.append(f"{s['file']}: district files do not add up to the state count")
        if f.get("count") != s["tenders"] or f.get("contract_version") != index.get("contract_version") or \
                sum(d["tenders"] for d in f.get("districts", [])) != f.get("count"):
            errs.append(f"{s['file']}: count mismatch")
        for rel, x in parts:
            if x.get("count") != len(x.get("rows", [])) or x.get("contract_version") != index.get("contract_version"):
                errs.append(f"{rel}: count or version mismatch")
            errs.extend(_check_rows(rel, x.get("rows", []), ids))
    missing = [i for i in ids if not (out_dir / DIR / "d" / f"{i}.json").exists()]
    if missing:
        errs.append(f"{DIR}/d: {len(missing)} listed tenders without a detail file (e.g. {sorted(missing)[:3]})")
    for r in index.get("most_extended", []):
        errs.extend(_marker_check(f"{DIR}/index.json most_extended", r))
    for i in sorted(ids):
        p = out_dir / DIR / "d" / f"{i}.json"
        if p.exists():
            d = read(f"{DIR}/d/{i}.json")
            if isinstance(d, dict):
                errs.extend(_marker_check(f"{DIR}/d/{i}.json", d))
    return errs


def _check_rows(rel: str, rows: list[dict], ids: set[str]) -> list[str]:
    errs: list[str] = []
    for r in rows:
        miss = [k for k in ROW_KEYS if k not in r]
        if miss:
            errs.append(f"{rel}[{r.get('id')}]: missing {miss}")
            break
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", r["id"]) or r["id"] in ids:
            errs.append(f"{rel}: bad or duplicate id {r['id']!r}")
        ids.add(r["id"])
        if r["sector"] not in TRANSPORT_SECTORS or r["kind"] not in SIMPLE_KINDS:
            errs.append(f"{rel}[{r['id']}]: bad sector/kind")
        texts = [r["title"] or ""] + list((r.get("title_plain") or {}).values())
        if any(re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+|(?<!\d)[6-9]\d{9}(?!\d)", x) for x in texts):
            errs.append(f"{rel}[{r['id']}]: contact details in the title")
        tp = r.get("title_plain")
        if tp is not None and (not isinstance(tp, dict) or set(tp) - {"en", "hi", "bn", "mr", "te", "ta", "gu"}
                               or not all(isinstance(v, str) and v for v in tp.values())):
            errs.append(f"{rel}[{r['id']}]: bad title_plain")
        errs.extend(_marker_check(rel, r))
    return errs


def _marker_check(rel: str, r: dict) -> list[str]:
    """The official title and each readable title withhold the same names: the same count of "[name withheld]"."""
    tp = r.get("title_plain") if isinstance(r.get("title_plain"), dict) else {}
    counts = [(r.get("title") or "").count(MARKER)] + [v.count(MARKER) for v in tp.values() if isinstance(v, str)]
    if len(set(counts)) > 1:
        return [f"{rel}[{r.get('id')}]: names withheld differ between the official and readable titles {counts}"]
    return []


def write_tenders(out_dir: Path, *, db_path: Path | None = None, engine=None, today: date | None = None) -> dict:
    """Build from an in-memory copy of the DB and write tenders/ under out_dir; returns sizes + check errors."""
    if engine is None:
        engine = export.snapshot_engine(db_path or export._sqlite_path(config.DB_URL))
    files = build(engine, today=today)
    w = write(files, Path(out_dir))
    errs = check(Path(out_dir))
    idx = files[f"{DIR}/index.json"]
    return {"files": len(w["sizes"]), "bytes_total": sum(w["sizes"].values()), "index_bytes": w["sizes"][f"{DIR}/index.json"],
            "largest": sorted(((v, k) for k, v in w["sizes"].items()), reverse=True)[:5], "removed": w["removed"],
            "tenders": idx["totals"]["tenders"], "errors": errs}


# ---------------------------------------------------------------------------
# tracker tenders classify / stats
# ---------------------------------------------------------------------------

def reclassify(engine, batch: int = 500) -> dict:
    """Recompute tender_meta (sector, kind, mode, state, district) for every GePNIC tender from what is stored."""
    from .sources.gepnic import PortalCrawler
    from .tender_geo import gazetteer

    cfg = _portals()
    by_source = {p.source: p for p in cfg.portals.values()}
    crawlers = {s: PortalCrawler(p, cfg.rules) for s, p in by_source.items()}
    gaz = gazetteer(engine)
    with engine.connect() as conn:
        tenders = conn.execute(select(db.tenders.c.tender_id, db.tenders.c.source, db.tenders.c.org,
                                      db.tenders.c.org_chain, db.tenders.c.title, db.tenders.c.detail)).fetchall()
    stats = Counter()
    for i in range(0, len(tenders), batch):
        with engine.begin() as conn:
            for t in tenders[i:i + batch]:
                c = crawlers.get(t.source)
                if c is None:
                    continue
                c._gaz = gaz
                dec, unit = c.decision_for(t.org or "", t.org_chain)
                meta = c.meta_row(engine, t.tender_id, t.title, t.org_chain, db.loads(t.detail, None), dec, unit)
                db.upsert(conn, db.tender_meta, meta, ["tender_id"], [k for k in meta if k != "tender_id"])
                stats[meta["sector"]] += 1
    # the stored org decisions follow the current rules too (until the next crawl rewrites them)
    from .sources.gepnic import decide_org, UMBRELLA_DEFAULT, DEFAULT_EXCLUDE
    changed = 0
    with engine.begin() as conn:
        for o in conn.execute(select(db.portal_orgs)).fetchall():
            p = cfg.portals.get(o.portal)
            if p is None:
                continue
            d = decide_org(o.sub_org or o.org, p, cfg.rules, sub_org=bool(o.sub_org))
            if o.sub_org and d == DEFAULT_EXCLUDE:
                d = UMBRELLA_DEFAULT
            if (d.decision, d.rule, d.sector) != (o.decision, o.rule, o.sector):
                conn.execute(db.portal_orgs.update().where(db.portal_orgs.c.id == o.id).values(
                    decision=d.decision, rule=d.rule, reason=d.reason, sector=d.sector, updated_at=db.now_iso()))
                changed += 1
    return {"classified": sum(stats.values()), "by_sector": dict(stats), "rules_version": RULES_VERSION,
            "org_decisions_changed": changed}


def summary(engine) -> dict[str, list[dict]]:
    today = datetime.now(IST).date()
    from . import tender_detail
    with engine.connect() as conn:
        rows, ctx = build_rows(conn, today)
        details = tender_detail.build_files(conn, rows)  # tenders/d/<id>.json (contract 2.22), stable day to day
        status = {r.portal: r for r in conn.execute(select(db.portal_status))}
        held = dict(conn.execute(select(db.tender_meta.c.portal, func.count()).group_by(db.tender_meta.c.portal)).all())
        corr = dict(conn.execute(select(db.tender_meta.c.portal, func.count(func.distinct(db.corrigenda.c.tender_id)))
                                 .join(db.corrigenda, db.corrigenda.c.tender_id == db.tender_meta.c.tender_id)
                                 .group_by(db.tender_meta.c.portal)).all())
        detailed = dict(conn.execute(select(db.tender_meta.c.portal, func.count())
                                     .join(db.tenders, db.tenders.c.tender_id == db.tender_meta.c.tender_id)
                                     .where(db.tenders.c.detail.is_not(None)).group_by(db.tender_meta.c.portal)).all())
    out: dict[str, list[dict]] = {}
    out["Portals"] = [{"portal": k, "state": p.state or "central",
                       "status": status[k].status if k in status else ("not run" if p.enabled else p.status),
                       "orgs": status[k].orgs_total if k in status else None,
                       "selected": status[k].orgs_selected if k in status else None,
                       "kept (last listing)": status[k].tenders_selected if k in status else None,
                       "held": held.get(k, 0), "with detail": detailed.get(k, 0), "with corrigenda": corr.get(k, 0),
                       "transport exported": sum(1 for r in rows if r["portal"] == k and r["sector"] != "non_transport"),
                       "secs": status[k].run_seconds if k in status else None}
                      for k, p in ctx["cfg"].portals.items()]
    out["By sector"] = [{"sector": s, "tenders": sum(1 for r in rows if r["sector"] == s),
                         "extended": sum(1 for r in rows if r["sector"] == s and (r["extensions"] or 0) > 0
                                         and r["extensions_basis"] in ("history", "diff"))} for s in SECTORS]
    st = Counter(r["state"] or "Unknown" for r in rows if r["sector"] != "non_transport")
    out["By state (transport)"] = [{"state": k, "tenders": v} for k, v in st.most_common()]
    out["Most extended outside NHAI"] = [{"portal": r["portal"], "state": r["state"], "org": r["org"][:40],
                                          "title": r["title"][:90], "ext": r["extensions"], "slip d": r["days_slipped"]}
                                         for r in most_extended(rows, 10, exclude_nhai=True)]
    return out
