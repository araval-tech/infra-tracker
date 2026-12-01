"""Registry records for projects that only NHIDCL's monthly status register lists (layer `nhidcl_status_register`).

The NHAI GeoServer layer of NHIDCL works (`nhidcl_link_projects`, 224 records) was last updated in 2016-18. The
register (sources/nhidcl_status.py) lists about 400 projects; a row that matches no record of ours (match `unlinked`
or `weak` after the 1:1 matching there) is a project we do not hold. This module gives each of them a registry row:

  id / key     `nhidcl:<PMIS id>` when NHIDCL's own project id was printed for the UPN in any edition we hold (it was,
               up to Feb-2026; the same id family as the GeoServer records' bpid), else `nhidcl:<UPN>` (the PMP UPN is
               printed in every edition and is stable). The key is decided once and kept: a record is found again by
               the UPN stored in its attrs.
  fields       name (boilerplate tail cut when long; the full name is the description), state, NH (new / old from the
               "old/new" cell), length, lanes / mode / scheme read from the name, PMU, status (the register's stage
               words + nhidcl_status.status_of), award / appointed / scheduled dates, physical / financial %, TPC as the
               record's cost (basis total_project_cost), contractor (company names only, as cleaned at ingest).
               attrs: UPN, PMIS id, sanction date, likely / actual completion, constructed km, awarded cost (kept apart
               from the project cost), the report's URL and "as on" date, and `possible_duplicate_of` (doubtful
               matches, see below).
  no geometry  the register has none. `tracker enrich corridors` draws an approximate line from the NH number and the
               end places where its gazetteer finds both (corridors.approximate_routes); otherwise list-only.
  history      version 1 on the day we first record it ("baseline" for the first run, "listed" later, with the
               presence event); each newer edition is diffed field by field like a Data Lake snapshot: a version row,
               and `events` rows for status / scheduled completion / cost / progress / appointed-date changes (source
               nhidcl_status, the report's URL). A record whose UPN leaves the register is marked delisted.
  events       the register's own dated facts (award, appointed date, likely / actual completion, termination, costs,
               sanction) are published by nhidcl_status.build_publication once the row is linked to its record.

De-duplication against MoRTH and NHAI records (same NH, overlapping places / km): `cross_match`. A register row is
MERGED into an existing MoRTH / NHAI record (no new record; the row is linked to that record and its status overlay /
events go there) only when the same scorer as the NHIDCL matching says "same stretch" with >= 0.90, 0.15 clear of the
runner-up, two of the record's place names in the row's name, a length within 0.75-1.33x, and the record is not a
DPR / consultancy study. Anything weaker but plausible (>= 0.75 and "same stretch", or NHIDCL's own `weak` match) is
DOUBTFUL: the new record is created and carries `possible_duplicate_of`, for a person to decide.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .. import db, registry
from .award_link import endpoints, km_ranges, nh_in_text, nh_set

LAYER = "nhidcl_status_register"
SOURCE = "nhidcl_status"
IST = ZoneInfo("Asia/Kolkata")
MERGE_SCORE, MERGE_MARGIN, DOUBT_SCORE = 0.90, 0.15, 0.75
_STUDY = re.compile(r"consultan|\bdpr\b|detailed\s+project\s+report|feasibility", re.I)


# ---------------------------------------------------------------------------
# the register row -> a normalised registry row
# ---------------------------------------------------------------------------

_TAIL = re.compile(r"\s*(?:[,(\[-]\s*)?(?:\bin\s+the\s+(?:state|union\s+territory|ut)\s+of\s+[A-Za-z& ]+?|"
                   r"\bin\s+(?:the\s+)?(?:state|ut)\s+of\s+[A-Za-z& ]+?|\bon\s+(?:EPC|HAM|item\s+rate|hybrid\s+annuity)"
                   r"(?:\s+(?:mode|basis))?|\bunder\s+(?:SARDP-NE|NH\s*\(O\)(?:-NE)?|Bharatmala(?:\s+Pariyojana)?)"
                   r"(?:\s*\([^)]*\))?)\s*[.)\]]*\s*$", re.I)


def short_name(name: str, limit: int = 150) -> str:
    """The project name; when longer than `limit`, the boilerplate tail ("in the State of X", "on EPC mode", "under
    SARDP-NE") is cut, then the text at a word boundary. Never invents words."""
    s = " ".join((name or "").split())
    if len(s) <= limit:
        return s
    for _ in range(6):
        t = _TAIL.sub("", s)
        if t == s or len(t) < 30:
            break
        s = t
        if len(s) <= limit:
            return s
    return re.sub(r"\s+\S*$", "", s[:limit - 1]).rstrip(" ,;(-") + "…"


def nh_fields(nh_raw: str | None) -> tuple[str | None, str | None]:
    """The register's "NH (old/new)" cell -> (nh, nh_old): "223/ 4" -> ("4", "223"); one number or a joined list
    ("37 & 306") -> (the cell, None)."""
    s = " ".join((nh_raw or "").split())
    if not s or s in ("-", "NA"):
        return None, None
    m = re.fullmatch(r"([0-9]+\s?[A-Za-z]{0,2})\s*/\s*([0-9]+\s?[A-Za-z]{0,2})", s)
    if m:
        return m.group(2).replace(" ", ""), m.group(1).replace(" ", "")
    return s, None


def _lanes(name: str) -> tuple[int | None, str | None]:
    m = re.search(r"\b(\d)\s*-?\s*lan(?:e|ing)", name, re.I) or re.search(r"\b(\d)\s*-\s*L\b", name)
    if m:
        ps = bool(re.search(r"paved\s+shoulder|\bPS\b", name, re.I))
        return int(m.group(1)), f"{m.group(1)}L" + (" + PS" if ps else "")
    if re.search(r"intermediate\s+lane", name, re.I):
        return None, "Intermediate lane"
    return None, None


def _mode(name: str) -> str | None:
    for raw, pat in (("HAM", r"\bHAM\b|hybrid\s+annuity"), ("EPC", r"\bEPC\b"), ("Item Rate", r"\bitem\s+rate\b"),
                     ("BOT", r"\bBOT\b")):
        if re.search(pat, name, re.I):
            return raw
    return None


def _scheme(name: str) -> str | None:
    m = re.search(r"SARDP-NE|Bharatmala(?:\s+Pariyojana)?|NH\s*\(O\)(?:-NE)?|JICA", name, re.I)
    return " ".join(m.group(0).split()) if m else None


def record_row(r: dict, report: dict, *, native_id: str, pmis_id: str | None, sanction_date: str | None,
               doubtful: list[dict] | None = None) -> dict:
    """One register row (nhidcl_rows) -> the normalised registry row (registry.apply-style: lists not yet JSON)."""
    full = " ".join((r.get("name") or "").split())
    name = short_name(full)
    nh, nh_old = nh_fields(r.get("nh_raw"))
    lanes, lanes_raw = _lanes(full)
    tpc = r.get("tpc_cr") if (r.get("tpc_cr") or 0) > 0 else None
    cost_inr = registry.crore_to_inr(tpc) if tpc else None
    attrs = {"upn": r["upn"], "pmis_id": pmis_id, "pmu": r.get("pmu"), "stage": r.get("stage_raw"),
             "nh_old_new": r.get("nh_raw"), "sanction_date": sanction_date,
             "likely_completion": r.get("likely_completion"), "actual_completion": r.get("actual_completion"),
             "constructed_km": r.get("constructed_km"), "tpc_cr": tpc,
             "awarded_cost_cr": r.get("awarded_cr") if (r.get("awarded_cr") or 0) > 0 else None,
             "note": r.get("note"), "contractor_withheld": bool(r.get("contractor_withheld")) or None,
             "report_url": report["url"], "report_as_on": report.get("as_on"), "report_sl": r.get("sl"),
             "possible_duplicate_of": doubtful or None}
    return {
        "agency": "NHIDCL", "native_id": native_id, "name": name, "package_name": None,
        "description": full if full != name else None, "length_km": r.get("length_km") or None,
        "lanes_raw": lanes_raw, "lanes": lanes, "mode_raw": _mode(full), "scheme": _scheme(full), "phase": None,
        "piu": r.get("pmu") or None, "ro": None, "states": [r["state"]] if r.get("state") else [],
        "state_source": "source" if r.get("state") else None, "nh": nh, "nh_old": nh_old,
        "status_raw": r.get("stage_raw") or None, "_status_key": r.get("status_key") or "not_published",
        "scheduled_completion_date": r.get("scheduled_completion"), "appointed_date": r.get("appointed_date"),
        "loa_date": r.get("award_date"), "physical_pct": r.get("physical_pct"), "financial_pct": r.get("financial_pct"),
        "cost_inr": cost_inr, "cost_basis": "total_project_cost" if cost_inr else None,
        "districts": [], "constituencies": [],
        "field_type": "Greenfield" if re.search(r"green\s?field", full, re.I) else None, "project_type": None,
        "corridor": None, "contractor": r.get("contractor") or None, "consultants": {}, "status_codes": {},
        "source_updated_at": report.get("as_on"), "_text": full,
        "attrs": {k: v for k, v in attrs.items() if v not in (None, "", [])},
    }


# ---------------------------------------------------------------------------
# de-duplication against MoRTH / NHAI records
# ---------------------------------------------------------------------------

def cross_records(conn) -> list:
    """MoRTH and NHAI records as nhidcl_status.Rec (the same scorer as the NHIDCL matching)."""
    from . import nhidcl_status as N

    out = []
    q = select(db.registry_projects).where(db.registry_projects.c.agency.in_(["MoRTH", "NHAI"]),
                                           db.registry_projects.c.present.is_(True))
    for r in conn.execute(q).mappings():
        attrs = db.loads(r["attrs"], {}) or {}
        name = r["name"] or ""
        full = " ".join(filter(None, [attrs.get("name"), attrs.get("chainage"), r["description"], r["package_name"]]))
        ends = [e for e in endpoints(name) if e.lower() not in N._STATE_WORDS
                and not all(w.lower() in N._STATE_WORDS for w in e.split())]
        out.append(N.Rec(r["id"], r["public_id"], name, f"{name} {full}",
                         nh_set(r["nh"]) | nh_set(r["nh_old"]) | nh_in_text(f"{name} {full}"),
                         db.loads(r["states"], []) or [], r["length_km"], r["cost_cr"], r["contractor"],
                         km_ranges(f"{name} {attrs.get('chainage') or ''} {r['package_name'] or ''}"), ends,
                         [N._end_re(e) for e in ends], bool(_STUDY.search(f"{name} {full}"))))
    return out


def cross_match(row: dict, recs: list) -> tuple[dict | None, list[dict]]:
    """(merge, doubtful). merge: {registry_id, public_id, score, reasons} when the row is that MoRTH / NHAI record's
    project (the strict rule in the module docstring), else None. doubtful: plausible records, best first (<= 3)."""
    from . import nhidcl_status as N

    scored = []
    for rec in recs:
        sc, why, same = N.score(row, rec)
        if sc >= 0.5:
            scored.append((sc, rec, why, same))
    if not scored:
        return None, []
    scored.sort(key=lambda x: (-x[0], x[1].registry_id))
    best, rec, why, same = scored[0]
    runner = scored[1][0] if len(scored) > 1 else 0.0
    two_places = any(w.startswith("places:") and "," in w for w in why)
    ratio = (row["length_km"] / rec.length_km) if row.get("length_km") and rec.length_km else None
    if (same and not rec.study and best >= MERGE_SCORE and best - runner >= MERGE_MARGIN - 1e-9 and two_places
            and ratio is not None and 0.75 <= ratio <= 1.33):
        return {"registry_id": rec.registry_id, "public_id": rec.public_id, "score": best, "reasons": why}, []
    doubt = [{"id": x.public_id, "score": s, "why": w[:4]} for s, x, w, sm in scored if sm and s >= DOUBT_SCORE][:3]
    return None, doubt


# ---------------------------------------------------------------------------
# reading / writing the records
# ---------------------------------------------------------------------------

def own_by_upn(conn) -> dict[str, dict]:
    """UPN -> {registry_id, public_id, report_as_on, present} for every register-layer record."""
    out = {}
    for r in conn.execute(select(db.registry_projects).where(db.registry_projects.c.layer == LAYER)).mappings():
        a = db.loads(r["attrs"], {}) or {}
        if a.get("upn"):
            out[a["upn"]] = {"registry_id": r["id"], "public_id": r["public_id"],
                             "report_as_on": a.get("report_as_on"), "present": bool(r["present"])}
    return out


def _event(conn, rid: str, kw: dict, report: dict, extra_data: dict | None = None) -> None:
    from .base import emit_event

    kw = dict(kw)
    kw.update(source=SOURCE, source_url=report["url"], extractor=SOURCE,
              evidence=f"{kw.get('evidence') or ''}".replace("NHAI Data Lake, NHIDCL",
                                                             f"NHIDCL monthly status report as on {report.get('as_on')}"))
    kw["data"] = {**(kw.get("data") or {}), "report_as_on": report.get("as_on"), **(extra_data or {})}
    emit_event(conn, None, **kw)


def materialise(eng, *, today: date | None = None, log=print) -> dict:
    """Create / update the register-layer records from the newest edition. Call after nhidcl_status.link_rows (the
    rows' `match` decides which UPNs need a record) and link again afterwards. Idempotent per edition."""
    from . import nhidcl_status as N

    today = today or datetime.now(IST).date()
    snap = today.isoformat()
    st = {"created": 0, "updated": 0, "unchanged": 0, "delisted": 0, "relisted": 0, "versions": 0, "events": 0,
          "doubtful": 0}
    with eng.begin() as conn:
        rep = N.latest_report(conn)
        if not rep:
            return st
        allrows = [dict(r) for r in conn.execute(select(N.nhidcl_rows)).mappings()]
        latest = {r["upn"]: r for r in allrows if r["report_id"] == rep["id"] and r.get("upn")}
        pmis_of = {r["upn"]: r["pmis_id"] for r in allrows if r.get("upn") and r.get("pmis_id")}
        sanction_of: dict[str, str] = {}
        for r in sorted(allrows, key=lambda r: r.get("as_on") or ""):
            if r.get("upn") and r.get("sanction_date"):
                sanction_of[r["upn"]] = r["sanction_date"]
        own = own_by_upn(conn)
        had_layer = bool(own)
        used_native = {r.native_id for r in conn.execute(select(db.registry_projects.c.native_id).where(
            db.registry_projects.c.agency == "NHIDCL"))}
        used_public = {r.public_id for r in conn.execute(select(db.registry_projects.c.public_id))}
        xrecs = None
        want = sorted(u for u, r in latest.items() if u in own or r.get("match") in ("unlinked", "weak"))
        for upn in want:
            r = latest[upn]
            have = own.get(upn)
            if have and have["present"] and (have["report_as_on"] or "") >= (rep.get("as_on") or ""):
                st["unchanged"] += 1
                continue
            prev = None
            if have:
                prev = registry._row_out(conn.execute(select(db.registry_projects).where(
                    db.registry_projects.c.id == have["registry_id"])).mappings().first())
                native = prev["native_id"]
                doubtful = (prev.get("attrs") or {}).get("possible_duplicate_of")
            else:
                pm = pmis_of.get(upn)
                native = pm if pm and pm not in used_native else upn
                used_native.add(native)
                if xrecs is None:
                    xrecs = cross_records(conn)
                _, doubtful = cross_match(r, xrecs)
                if r.get("match") == "weak" and r.get("entity_id"):  # NHIDCL's own 2016-18 record, weakly matched
                    doubtful = [{"id": r["entity_id"], "score": r.get("score"),
                                 "why": (db.loads(r.get("reasons"), []) or [])[:4]}] + doubtful
                st["doubtful"] += bool(doubtful)
            row = registry.derive(record_row(r, rep, native_id=native, pmis_id=pmis_of.get(upn),
                                             sanction_date=sanction_of.get(upn), doubtful=doubtful), today)
            rid = registry.registry_id("NHIDCL", native)
            tr = registry.tracked(row)
            fp = registry.fingerprint(tr)
            common = {**row, "id": rid, "layer": LAYER, "last_seen": snap, "last_snapshot_id": rep["id"][:40],
                      "present": True, "fingerprint": fp, "updated_at": db.now_iso()}
            if prev is None:
                pid = registry.public_id(rid)
                if pid in used_public:
                    pid = f"{pid}-{N.S.sid(rid)[:6]}"
                used_public.add(pid)
                kind = "listed" if had_layer else "baseline"
                conn.execute(db.registry_projects.insert().values(**registry._db_row({
                    **common, "public_id": pid, "version": 1, "first_seen": snap})))
                registry._write_version(conn, rid, 1, kind, snap, rep["id"][:40], tr, [])
                st["created"] += 1
                st["versions"] += 1
                if kind == "listed":
                    _event(conn, rid, registry._presence_event(rid, "NHIDCL", "listed", row, snap), rep)
                    st["events"] += 1
                continue
            old = {k: prev.get(k) for k in registry.TRACKED}
            changes = registry.diff(old, tr) if prev.get("fingerprint") != fp else []
            real = [c for c in changes if c["field"] != "source_updated_at"]  # a new edition alone is not history
            relisted = not prev.get("present", True)
            version = prev.get("version") or 1
            if real or relisted:
                version += 1
                registry._write_version(conn, rid, version, "relisted" if relisted else "change", snap,
                                        rep["id"][:40], tr, changes)
                st["versions"] += 1
                st["relisted" if relisted else "updated"] += 1
                if relisted:
                    _event(conn, rid, registry._presence_event(rid, "NHIDCL", "relisted", row, snap), rep)
                    st["events"] += 1
                for ch in real:
                    for ev in registry.events_for_change(rid, "NHIDCL", ch, snap, row):
                        extra = ({"old_status": prev.get("status_key"), "new_status": row["status_key"]}
                                 if ch["field"] == "status_raw" else None)
                        _event(conn, rid, ev, rep, extra)
                        st["events"] += 1
            else:
                st["unchanged"] += 1
            upd = registry._db_row({**common, "version": version})
            upd.pop("id", None)
            conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == rid).values(**upd))
        # a record whose UPN is no longer in the register
        for upn, have in own.items():
            if upn in latest or not have["present"] or (have["report_as_on"] or "") >= (rep.get("as_on") or ""):
                continue
            prev = registry._row_out(conn.execute(select(db.registry_projects).where(
                db.registry_projects.c.id == have["registry_id"])).mappings().first())
            version = (prev.get("version") or 1) + 1
            registry._write_version(conn, prev["id"], version, "delisted", snap, rep["id"][:40],
                                    {k: prev.get(k) for k in registry.TRACKED}, [])
            conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == prev["id"]).values(
                present=False, version=version, updated_at=db.now_iso()))
            _event(conn, prev["id"], registry._presence_event(prev["id"], "NHIDCL", "delisted", prev, snap), rep)
            st["delisted"] += 1
            st["versions"] += 1
            st["events"] += 1
    log(f"[nhidcl] register-only records: {st}")
    return st


def summary(conn) -> dict:
    rows = [dict(r) for r in conn.execute(select(db.registry_projects.c.status_key, db.registry_projects.c.present,
                                                 db.registry_projects.c.attrs)
                                          .where(db.registry_projects.c.layer == LAYER)).mappings()]
    from collections import Counter
    live = [r for r in rows if r["present"]]
    return {"register_only_records": len(live), "by_status": dict(Counter(r["status_key"] for r in live)),
            "doubtful": sum(bool((db.loads(r["attrs"], {}) or {}).get("possible_duplicate_of")) for r in live),
            "delisted": len(rows) - len(live)}
