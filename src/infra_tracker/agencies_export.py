"""Agency pages: the bodies that commission the work (contract 2.21, documented in app/public/data/DATA_CONTRACT.md
"Agencies and builders (2.21)"):

    agencies/index.json   one row per agency in config/agencies.toml: its records by plain status, km, how many being
                          built are late (and by how much), the contracts cancelled, the live tenders it has put out,
                          NHAI's own contract lists (awarded but not started, award to start) and NHIDCL's register;
                          plus MoRTH's older records as a note outside every figure

Every figure is computed from files the same export writes (projects.min.json, sh/ cr/ rows, metro/lines.min.json,
rail/projects.min.json, tenders/) and, for NHAI's lists and NHIDCL's register, from the DB, so an agency page says
exactly what the record pages say. Each block names its source and its as-of date.

Plain status buckets, one vocabulary for highways, state roads, metro and rail:
  building     under construction
  not_started  contract awarded / approved, work not started
  open         open with work left (partly open, partly commissioned)
  done         completed, fully open, commissioned
  cancelled    contract terminated
  planned      approved but not awarded, DPR, sanctioned, awaiting approval, announced
  unknown      no status given (MoRTH-style records, not confirmed)
Late = being built and past the date the agency published (late_by_days > 0); `of` = being built with a date.
"""

from __future__ import annotations

import json
import re
import sqlite3
import statistics
import tomllib
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

from . import config

FILE = "agencies/index.json"
CONFIG = config.REPO_ROOT / "config" / "agencies.toml"
ROW_KEYS = ("slug", "label", "long", "kind", "state", "records", "by_status", "km", "late", "cost", "states",
            "terminated", "late_list", "lines", "tenders", "sources")
BUCKETS = ("building", "not_started", "open", "done", "cancelled", "planned", "unknown")


def load(path: Path | None = None) -> list[dict]:
    p = Path(path or CONFIG)
    return tomllib.loads(p.read_text(encoding="utf-8")).get("agency", []) if p.exists() else []


def slug_lookup(agencies: list[dict] | None = None):
    """A record's / contract's agency key ("NHAI", "KSHIP", the metro corp "DMRC") -> the agency page's slug."""
    m = {}
    for a in agencies if agencies is not None else load():
        for k in a.get("match", []):
            m[k] = a["slug"]
    return lambda key: m.get(key)


def bucket(status: str | None) -> str:
    s = (status or "").lower()
    if s == "under_construction":
        return "building"
    if s in ("awarded_not_started", "approved_not_started", "sanctioned_not_started"):
        return "not_started"
    if s in ("open_to_traffic", "partly_open", "partly_commissioned"):
        return "open"
    if s in ("completed", "fully_open", "commissioned"):
        return "done"
    if s == "terminated":
        return "cancelled"
    if s in ("approved_not_awarded", "dpr", "survey", "sanctioned", "awaiting_approval", "announced"):
        return "planned"
    # rail "dropped" (Parliament: not taken forward) is no contract cancelled, nor planned: counted with the rest
    # (06-Dec-2026 re-check: Ara - Bhabua Road was listed among terminated contracts)
    return "unknown"


def _records(a: dict, files: dict[str, dict]) -> list[dict]:
    """The agency's records as {id, page, name, status, bucket, late, km, cost, states}."""
    match = set(a.get("match", []))
    out = []

    def add(r, page, km=True):
        out.append({"id": r["id"], "page": page, "name": r.get("name"), "status": r.get("status"),
                    "bucket": bucket(r.get("status")), "late": r.get("late_by_days"),
                    "km": r.get("length_km") if km else None, "cost": r.get("cost_cr"),
                    "states": r.get("states") or ([r["state"]] if r.get("state") else [])})

    if a["kind"] in ("road", "state"):
        for r in (files.get("projects.min.json") or {}).get("rows") or []:
            if r.get("agency") not in match:
                continue
            if a["kind"] == "state" and r.get("pkg_parent"):
                # a state expressway published in packages: the packages are the records; its length counts once
                out.append({"id": None, "page": None, "name": None, "status": None, "bucket": None, "late": None,
                            "km": r.get("length_km"), "cost": None, "states": [], "_km_only": True})
                continue
            if a.get("sourced_only") and bucket(r.get("status")) == "unknown":
                continue  # an older record with no published status (MoRTH 2016-18): in the "older records" note only
            unit = r.get("expressway_unit")
            add(r, "p", km=not (a["kind"] == "state" and unit and unit != r["id"]))
    if a["kind"] == "state":
        for f in ("sh/projects.min.json", "cr/projects.min.json"):
            for r in (files.get(f) or {}).get("rows") or []:
                # a programme row stands for its packages (also listed): count the works and packages, not twice
                if r.get("agency") in match and r.get("kind") != "programme":
                    add(r, "s")
    if a["kind"] == "metro":
        for r in (files.get("metro/lines.min.json") or {}).get("rows") or []:
            if r.get("corp") in match:
                out.append({"id": r["id"], "page": "m", "name": r.get("name"), "status": r.get("status"),
                            "bucket": bucket(r.get("status")), "late": r.get("late_by_days"), "km": r.get("length_km"),
                            "cost": None, "states": [r["state"]] if r.get("state") else [], "city": r.get("city"),
                            "system": r.get("system")})
    if a["kind"] == "rail":
        for r in (files.get("rail/projects.min.json") or {}).get("rows") or []:
            if r.get("agency") in match:
                add(r, "r")
    return out


def _tender_rows(files: dict[str, dict]) -> list[dict]:
    rows = []
    for k, v in files.items():
        if k.startswith("tenders/") and k != "tenders/index.json" and isinstance(v, dict):
            rows.extend(v.get("rows") or [])
    return rows


def _tenders(a: dict, rows: list[dict], as_of: str | None) -> dict | None:
    pats = [(p["portal"], re.compile(p["org"])) for p in a.get("tenders", [])]
    if not pats:
        return None
    mine = [r for r in rows if any(r.get("portal") == po and rx.search(r.get("org") or "") for po, rx in pats)]
    live = [r for r in mine if r.get("status") == "live"]
    est = [r["est_cost_cr"] for r in live if r.get("est_cost_cr")]
    by_state = Counter(r.get("state") for r in live if r.get("state"))
    return {"seen": len(mine), "live": len(live), "extended": sum(1 for r in live if (r.get("extensions") or 0) > 0),
            "est_cr": round(sum(est), 2) if est else None, "est_n": len(est),
            "by_state": [{"name": s, "n": n} for s, n in by_state.most_common()],
            "orgs": sorted({r.get("org") for r in mine if r.get("org")})[:12], "as_of": as_of}


def _median(xs):
    return round(statistics.median(xs)) if xs else None


def _days(a: str | None, b: str | None) -> int | None:
    try:
        return (date.fromisoformat(b[:10]) - date.fromisoformat(a[:10])).days
    except (TypeError, ValueError):
        return None


LATE_BINS = (("on_time", None, 0), ("lt_6m", 1, 182), ("m6_12", 183, 365), ("y1_2", 366, 730), ("y2_5", 731, 1825),
             ("gt_5y", 1826, None))


def _late_bins(dated: list[dict]) -> dict:
    """Works being built with a due date, by how far past it: on time (not past), under 6 months, 6-12 months, 1-2
    years, 2-5 years, over 5 years."""
    out = {k: 0 for k, _, _ in LATE_BINS}
    for r in dated:
        d = r["late"] or 0
        for k, lo, hi in LATE_BINS:
            if (lo is None or d >= lo) and (hi is None or d <= hi):
                out[k] += 1
                break
    return out


def nhai_lists(conn: sqlite3.Connection) -> dict | None:
    """NHAI's latest MIS lists: contracts awarded but not started (how long since the award), contracts being built
    (days from award to start), stretches approved but not yet awarded. -> None without lists."""
    m = {r[0]: r[1] for r in conn.execute("select list_kind, max(report_month) from award_rows group by list_kind")}
    if not m:
        return None
    out = {}
    for kind in ("awarded_not_started", "under_implementation", "balance_for_award"):
        if kind not in m:
            continue
        rows = [dict(zip(("loa", "appt", "km", "cr", "url", "as_of"), r)) for r in conn.execute(
            "select loa_date, appointed_date, length_km, cost_cr, url, status_as_on from award_rows "
            "where list_kind = ? and report_month = ?", (kind, m[kind]))]
        if not rows:
            continue
        as_of = max((r["as_of"] or "") for r in rows) or None
        url = rows[0]["url"]
        km = [r["km"] for r in rows if r["km"]]
        cr = [r["cr"] for r in rows if r["cr"]]
        x = {"n": len(rows), "km": round(sum(km)) if km else None, "cr": round(sum(cr)) if cr else None,
             "url": url, "as_of": as_of}
        if kind == "awarded_not_started":
            ds = [d for d in (_days(r["loa"], as_of) for r in rows) if d is not None and d >= 0]
            x["median_days_since_award"] = _median(ds)
            x["over_a_year"] = sum(1 for d in ds if d > 365)
        if kind == "under_implementation":
            ds = [d for d in (_days(r["loa"], r["appt"]) for r in rows) if d is not None and 0 <= d <= 3650]
            x["median_award_to_start_days"] = _median(ds)
            x["award_to_start_n"] = len(ds)
        out[kind] = x
    return out


def nhidcl_register(conn: sqlite3.Connection) -> dict | None:
    """NHIDCL's newest monthly register: projects by stage, how many are likely to finish after the scheduled date
    (and the median slip), the awarded cost beside the project cost."""
    r = conn.execute("select id, url, as_on from nhidcl_reports order by as_on desc limit 1").fetchone()
    if not r:
        return None
    rid, url, as_on = r
    rows = [dict(zip(("status", "sched", "likely", "actual", "awarded", "tpc"), x)) for x in conn.execute(
        "select status_key, scheduled_completion, likely_completion, actual_completion, awarded_cr, tpc_cr "
        "from nhidcl_rows where report_id = ?", (rid,))]
    building = [x for x in rows if x["status"] == "under_construction"]
    slips = [d for d in (_days(x["sched"], x["likely"]) for x in building if x["sched"] and x["likely"]) if d is not None]
    return {"n": len(rows), "by_status": {bucket(k): n for k, n in Counter(x["status"] for x in rows).items()},
            "building": len(building), "building_with_dates": len(slips),
            "likely_late": sum(1 for d in slips if d > 0), "median_slip_days": _median([d for d in slips if d > 0]),
            "awarded_cr": round(sum(x["awarded"] for x in rows if x["awarded"])) or None,
            "url": url, "as_of": as_on}


def morth_older(conn: sqlite3.Connection) -> dict | None:
    r = conn.execute("select count(*), min(source_updated_at), max(source_updated_at) from registry_projects "
                     "where agency = 'MoRTH' and layer = 'morth_link_projects'").fetchone()
    if not r or not r[0]:
        return None
    # the GeoServer layer's own update stamps: most are 2016-18 (a few later dates are the layer's re-saves); only that
    # layer's (06-Dec-2026: MoSPI's register of MoRTH works, dated 2026, made it read "2016-2026")
    years = Counter(str(x[0])[:4] for x in conn.execute(
        "select source_updated_at from registry_projects where agency = 'MoRTH' and layer = 'morth_link_projects' "
        "and source_updated_at is not null"))
    main = [y for y, n in years.items() if n >= 3]
    return {"records": r[0], "from": min(main) if main else (r[1] or "")[:4], "to": max(main) if main else (r[2] or "")[:4]}


def build_files(conn: sqlite3.Connection, files: dict[str, dict], today: date, agencies: list[dict] | None = None) -> dict:
    agencies = agencies if agencies is not None else load()
    ix = files.get("index.json") or {}
    tix = files.get("tenders/index.json") or {}
    tender_rows = _tender_rows(files)
    have = {r[0] for r in conn.execute("select name from sqlite_master where type = 'table'")}
    nh = nhai_lists(conn) if "award_rows" in have else None
    reg = nhidcl_register(conn) if {"nhidcl_reports", "nhidcl_rows"} <= have else None
    sh_ix = {a["key"]: a for f in ("sh/index.json", "cr/index.json", "sx/index.json")
             for a in (files.get(f) or {}).get("agencies") or []}
    data_date = (ix.get("freshness") or {}).get("nhai_datalake", {}).get("last_snapshot_date") or today.isoformat()
    builders = files.get("builders/index.json") or {}
    rows = []
    for a in agencies:
        allrecs = _records(a, files)
        km = [r["km"] for r in allrecs if r["km"]]
        recs = [r for r in allrecs if not r.get("_km_only")]
        by = Counter(r["bucket"] for r in recs)
        building = [r for r in recs if r["bucket"] == "building"]
        dated = [r for r in building if r["late"] is not None]
        late = [r for r in dated if (r["late"] or 0) > 0]
        cost = [r["cost"] for r in building if r["cost"]]
        states = Counter(s for r in recs for s in r["states"])
        src = _sources(a, ix, sh_ix, files, reg, data_date)
        row = {
            "slug": a["slug"], "label": a["label"], "long": a["long"], "kind": a["kind"], "state": a.get("state"),
            "match": list(a.get("match", [])),
            "records": len(recs),
            "by_status": {b: by[b] for b in BUCKETS if by[b]},
            "km": {"km": round(sum(km)) if km else None, "n": len(km)},
            "late": {"late": len(late), "of": len(dated), "median_days": _median([r["late"] for r in late]),
                     "over_a_year": sum(1 for r in late if r["late"] > 365), "bins": _late_bins(dated)},
            # the cost of the works being built, as each record gives it (NHAI: total project cost; metro lines
            # share one project cost, so none is added up for metro)
            "cost": {"cr": round(sum(cost)) if cost and a["kind"] != "metro" else None,
                     "n": len(cost) if a["kind"] != "metro" else 0, "of": len(building)},
            "states": [{"name": s, "n": n} for s, n in states.most_common()],
            "terminated": [{"id": r["id"], "page": r["page"], "name": r["name"]} for r in recs if r["bucket"] == "cancelled"],
            "late_list": [{"id": r["id"], "page": r["page"], "name": r["name"], "days": r["late"]}
                          for r in sorted(late, key=lambda r: -r["late"])[:8]],
            "lines": [{"id": r["id"], "name": r["name"], "status": r["status"], "bucket": r["bucket"], "city": r.get("city"),
                       "late": r["late"], "km": r["km"]} for r in recs] if a["kind"] == "metro" else [],
            "tenders": _tenders(a, tender_rows, tix.get("today")),
            "sources": src,
            "contracts": (builders.get("by_agency") or {}).get(a["slug"]),
        }
        if a["slug"] == "nhai" and nh:
            row["nhai_lists"] = nh
        if a["slug"] == "nhidcl" and reg:
            row["register"] = reg
        rows.append(row)
    return {FILE: {"contract_version": _cv(), "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "today": today.isoformat(), "buckets": list(BUCKETS),
                   "older": {"morth": morth_older(conn) if "registry_projects" in have else None}, "rows": rows}}


def _sources(a, ix, sh_ix, files, reg, data_date) -> list[dict]:
    out = []
    if a["kind"] == "road":
        s = ix.get("source") or {}
        out.append({"key": "nhai_dl", "label": s.get("label") or "NHAI Data Lake", "url": s.get("url"), "as_of": data_date})
        if a["slug"] == "nhidcl" and reg:
            out.append({"key": "nhidcl_register", "label": "NHIDCL monthly status register", "url": reg["url"],
                        "as_of": reg["as_of"]})
    elif a["kind"] == "state":
        for k in a.get("match", []):
            s = sh_ix.get(k)
            if s and s.get("site") and not any(o["url"] == s["site"] for o in out):
                fresh = None
                for f in ("sh/index.json", "cr/index.json", "sx/index.json"):
                    if any(x.get("key") == k for x in (files.get(f) or {}).get("agencies") or []):
                        fresh = ((files.get(f) or {}).get("freshness") or {}).get("last_snapshot_date")
                out.append({"key": "agency_site", "label": s.get("long_label") or a["long"], "url": s["site"],
                            "as_of": fresh or data_date})
        if not out:
            out.append({"key": "tenders", "label": "The department's tenders on its state's eProcurement portal",
                        "url": None, "as_of": (files.get("tenders/index.json") or {}).get("today")})
    elif a["kind"] == "metro":
        f = (files.get("metro/index.json") or {}).get("freshness") or {}
        out.append({"key": "metro", "label": "Metro corporations' own pages, PIB and Parliament answers", "url": None,
                    "as_of": f.get("last_snapshot_date") or data_date})
    elif a["kind"] == "rail":
        f = (files.get("rail/index.json") or {}).get("freshness") or {}
        out.append({"key": "rail", "label": "Ministry of Railways (PIB, Parliament answers) and the agencies' pages",
                    "url": None, "as_of": f.get("last_snapshot_date") or data_date})
    return out


def _cv() -> str:
    from .citizen_export import CONTRACT_VERSION
    return CONTRACT_VERSION


def check(out_dir: Path) -> list[str]:
    p = Path(out_dir) / FILE
    if not p.exists():
        return []
    try:
        ix = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [f"{FILE}: unreadable ({exc})"]
    errs = []
    if ix.get("contract_version") != _cv():
        errs.append(f"{FILE}: contract_version {ix.get('contract_version')!r}")
    seen = set()
    for r in ix.get("rows") or []:
        miss = [k for k in ROW_KEYS if k not in r]
        if miss:
            errs.append(f"{FILE}[{r.get('slug')}]: missing {miss}")
            continue
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", r["slug"]) or r["slug"] in seen:
            errs.append(f"{FILE}: bad or duplicate slug {r['slug']!r}")
        seen.add(r["slug"])
        if sum(r["by_status"].values()) != r["records"]:
            errs.append(f"{FILE}[{r['slug']}]: by_status does not add up")
        if not r["sources"] or any(not s.get("as_of") for s in r["sources"]):
            errs.append(f"{FILE}[{r['slug']}]: a source without its as-of date")
        if r["late"]["late"] > r["late"]["of"]:
            errs.append(f"{FILE}[{r['slug']}]: more late than being built with a date")
    return errs
