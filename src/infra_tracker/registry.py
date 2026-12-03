"""Project registries from the NHAI Data Lake: normalise, diff snapshots, record versions and events, link.

One row per (agency, project id) in `registry_projects`:
  NHAI    UPC-keyed projects (layer adv_upc_wise_alignments_wfs_layers; route geometry from
          upc_based_allignment_of_nhai_projects, else from adv_upc_wise_alignments_layers: fill_geometry)
  MoRTH   works by state PWDs / MoRTH ROs (morth_link_projects), keyed by PMIS project id
  NHIDCL  NHIDCL works (nhidcl_link_projects), keyed by PMIS project id

Each snapshot is compared field by field with the stored row. A change to a tracked field writes a new
`registry_project_versions` row (the field-level history); a change to status, scheduled completion, cost,
progress or appointed date also becomes an `events` row (stage + date_kind, like every other event). That
history is the delay / overrun signal over time. The first snapshot of a layer is the baseline: version 1, no
events. Projects that appear later are "listed", ones that vanish from a complete snapshot are "delisted".
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from sqlalchemy import select

from . import db, geo, plain
from .config import ProjectConfig
from .dates import days_between, to_date

SOURCE = "nhai_dl"
DASHBOARD_URL = "https://datalakeg.nhai.gov.in/nhai/MISC/DataLakeGISDashboard"
AGENCIES = ("NHAI", "MoRTH", "NHIDCL")
# layers of these agencies that are not Data Lake layers: projects only another register lists, keyed by the layer,
# valued by the source that keeps them (sources/nhidcl_records.py: NHIDCL's monthly status register;
# sources/mospi_flash.py: MoRTH works only MoSPI's monthly Flash Report lists). They are list-only on the site.
REGISTER_LAYERS = {"nhidcl_status_register": "nhidcl_status", "mospi_flash_register": "mospi_flash"}
FOREIGN_LAYERS = tuple(REGISTER_LAYERS)

# fields whose change is history (a version); geometry is tracked by hash separately
TRACKED = ("name", "package_name", "description", "length_km", "lanes_raw", "mode_raw", "scheme", "phase", "piu", "ro",
           "states", "nh", "nh_old", "status_raw", "scheduled_completion_date", "appointed_date", "loa_date",
           "physical_pct", "financial_pct", "cost_inr", "districts", "constituencies", "field_type", "project_type",
           "corridor", "contractor", "consultants", "status_codes", "source_updated_at")
# fields whose change is also an event
EVENT_FIELDS = ("status_raw", "scheduled_completion_date", "cost_inr", "physical_pct", "financial_pct", "appointed_date")
JSON_FIELDS = ("states", "districts", "constituencies", "consultants", "status_codes", "dq_flags", "bbox", "attrs")

STATUS_STAGE = {"approved_not_awarded": "tender", "awarded_not_started": "award", "under_construction": "construction",
                "open_to_traffic": "completion", "completed": "completion", "terminated": "construction"}


# ---------------------------------------------------------------------------
# ids
# ---------------------------------------------------------------------------

def registry_id(agency: str, native_id) -> str:
    return f"{agency.lower()}:{native_id}"


def public_id(rid: str) -> str:
    """'nhai:N/05032/01001/TS' -> 'nhai-n-05032-01001-ts' (URL-safe, lower case)."""
    return re.sub(r"[^a-z0-9]+", "-", rid.lower()).strip("-")


def parse_rid(rid: str) -> tuple[str, str]:
    agency, _, native = rid.partition(":")
    return {a.lower(): a for a in AGENCIES}.get(agency.lower(), agency.upper()), native


# ---------------------------------------------------------------------------
# value parsing
# ---------------------------------------------------------------------------

def _str(v) -> str | None:
    if v is None:
        return None
    s = str(v).replace("Â\xa0", " ").replace("\xa0", " ").replace("Â ", " ")  # mis-encoded no-break spaces
    s = " ".join(s.split())
    return s or None


def _float(v) -> float | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        f = float(str(v).replace(",", "").strip())
    except ValueError:
        return None
    return f


def crore_to_inr(v) -> int | None:
    """'2151.35' (₹ crore) -> 21513500000 whole rupees (Decimal, no float noise)."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        d = Decimal(str(v).replace(",", "").strip())
    except InvalidOperation:
        return None
    return int((d * Decimal(10) ** 7).to_integral_value())


def parse_dmy(v) -> str | None:
    """NHAI 'DD-MM-YYYY' -> ISO 'YYYY-MM-DD' (None for blank / invalid / placeholder years)."""
    s = _str(v)
    if not s:
        return None
    m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s)
    if not m:
        d = to_date(s[:10])
        return d.isoformat() if d else None
    try:
        d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None
    return d.isoformat() if 1950 <= d.year <= 2100 else None


def detect_slash_order(values) -> str:
    """'mdy' or 'dmy' for 'a/b/yyyy hh:mm' values across a layer: a first part > 12 means day-first."""
    first_gt12 = second_gt12 = 0
    for v in values:
        m = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})", str(v or ""))
        if not m:
            continue
        first_gt12 += int(m.group(1)) > 12
        second_gt12 += int(m.group(2)) > 12
    return "dmy" if first_gt12 > second_gt12 else "mdy"


def parse_slash_datetime(v, order: str = "mdy") -> str | None:
    """'9/1/2018 12:15' -> '2018-09-01T12:15' (mdy) / '2018-01-09T12:15' (dmy)."""
    m = re.match(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})(?:\s+(\d{1,2}):(\d{2}))?", str(v or ""))
    if not m:
        return None
    a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    mo, d = (a, b) if order == "mdy" else (b, a)
    try:
        dt = datetime(y, mo, d, int(m.group(4) or 0), int(m.group(5) or 0))
    except ValueError:
        return None
    return dt.strftime("%Y-%m-%dT%H:%M") if m.group(4) else dt.strftime("%Y-%m-%d")


def parse_lanes(v) -> int | None:
    m = re.search(r"(\d+)\s*-?\s*l", str(v or ""), re.I)
    return int(m.group(1)) if m else None


def split_list(v, sep: str = "|") -> list[str]:
    s = _str(v)
    if not s:
        return []
    return list(dict.fromkeys(p.strip() for p in s.split(sep) if p.strip()))


def split_states(v) -> list[str]:
    s = _str(v)
    if not s:
        return []
    return list(dict.fromkeys(p.strip() for p in re.split(r"\s*[,|]\s*", s) if p.strip()))


def _nh(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = _str(v)
    if s in (None, "0", "0.0"):
        return None
    return s


# ---------------------------------------------------------------------------
# normalisers (one per layer family). Input: cleaned feature properties (contact fields already removed).
# ---------------------------------------------------------------------------

def normalise_nhai(p: dict) -> dict:
    status_raw = _str(p.get("current_st"))
    mode_raw = _str(p.get("adv_mode") or p.get("mode"))
    name = _str(p.get("adv_project_name") or p.get("project_na") or p.get("adv_pkg_name"))
    lanes_raw = _str(p.get("adv_lanes") or p.get("lane"))
    cost_inr = crore_to_inr(p.get("adv_total_capital_cost"))
    row = {
        "agency": "NHAI", "native_id": _str(p.get("upc")), "name": name,
        "package_name": _str(p.get("adv_pkg_name")), "description": None,
        "length_km": _float(p.get("adv_length") or p.get("length")),
        "lanes_raw": lanes_raw, "lanes": parse_lanes(lanes_raw), "mode_raw": mode_raw,
        "scheme": _str(p.get("scheme")), "phase": _str(p.get("phase")), "piu": _str(p.get("piu")), "ro": _str(p.get("ro")),
        "states": split_states(p.get("state")), "state_source": "source",
        "nh": _nh(p.get("nh_new")), "nh_old": None,
        "status_raw": status_raw,
        "scheduled_completion_date": parse_dmy(p.get("adv_scheduled_completion_date")),
        "appointed_date": parse_dmy(p.get("adv_appointed_date")), "loa_date": parse_dmy(p.get("loa_date")),
        "physical_pct": _float(p.get("adv_cumphysical_progress_tilllastmonth")),
        "financial_pct": _float(p.get("adv_cumfinancial_progress_tilllastmonth")),
        "cost_inr": cost_inr, "cost_basis": "total_project_cost" if cost_inr is not None else None,
        "districts": split_list(p.get("district_name")), "constituencies": split_list(p.get("parliaments_name")),
        "field_type": _str(p.get("green_brown_field")), "project_type": _str(p.get("project_ty")),
        "corridor": _str(p.get("concession")), "contractor": None, "consultants": {}, "status_codes": {},
        "source_updated_at": None,
    }
    return row


def normalise_link(p: dict, agency: str, slash_order: str = "mdy") -> dict:
    """MoRTH / NHIDCL 'link projects' (PMIS schema). No status labels are published (only internal codes)."""
    full = _str(p.get("fullname")) or _str(p.get("name"))
    short = _str(p.get("projectnam"))
    name = short if short and len(short) <= 120 else (full if full and len(full) <= 160 else (short or full))
    lanes_raw = _str(p.get("numberofla"))
    cost_cr = _float(p.get("totalproje"))
    cost_inr = crore_to_inr(p.get("totalproje")) if cost_cr else None
    codes = {k: p.get(k) for k in ("stage_of_p", "detailed_s", "stage_id", "constructi") if p.get(k) is not None}
    consultants = {k: v for k, v in (("dpr", _str(p.get("dpr_consul"))), ("ae_ie", _str(p.get("ae_ie_cmpn")))) if v}
    nh_old = p.get("nhno_old")
    return {
        "agency": agency, "native_id": _str(int(p["projectid"]) if isinstance(p.get("projectid"), float)
                                            and float(p["projectid"]).is_integer() else p.get("projectid")),
        "name": name, "package_name": None, "description": full if full != name else None,
        "length_km": _float(p.get("total_leng")), "lanes_raw": lanes_raw, "lanes": parse_lanes(lanes_raw),
        "mode_raw": None, "scheme": _str(p.get("nhdpphase_")), "phase": None, "piu": _str(p.get("piu")), "ro": None,
        "states": [], "state_source": None, "nh": _nh(p.get("nhno_new")), "nh_old": _nh(nh_old),
        "status_raw": None, "scheduled_completion_date": None, "appointed_date": None, "loa_date": None,
        "physical_pct": None, "financial_pct": None,
        "cost_inr": cost_inr, "cost_basis": "total_project_cost" if cost_inr else None,
        "districts": [], "constituencies": [], "field_type": None, "project_type": None,
        "corridor": None, "contractor": _str(p.get("concession")).rstrip(",") if _str(p.get("concession")) else None,
        "consultants": consultants, "status_codes": codes,
        "source_updated_at": parse_slash_datetime(p.get("updated_da"), slash_order),
        "_text": " ".join(filter(None, [full, short])),
    }


def derive(row: dict, today: date) -> dict:
    """Derived (untracked) fields: plain status, mode key, late_by_days, data-quality flags, cost in crore."""
    row["status_key"] = row.pop("_status_key", None) or plain.status_key(row.get("status_raw"))
    row["mode_key"] = plain.mode_key(row.get("mode_raw"), row.pop("_text", None) or row.get("description") or row.get("name"))
    row["cost_cr"] = round(row["cost_inr"] / 1e7, 2) if row.get("cost_inr") is not None else None
    late, days = plain.late_info(row["status_key"], row.get("scheduled_completion_date"), today)
    row["late_by_days"] = days if late else (0 if late is False else None)
    row["dq_flags"] = [f["key"] for f in plain.dq_flags(row, today)]
    return row


def tracked(row: dict) -> dict:
    snap = {k: row.get(k) for k in TRACKED}
    if row.get("state_source") == "map":
        snap["states"] = None  # map-derived states depend on the boundary layer, not on this record
    return snap


def fingerprint(snap: dict) -> str:
    return hashlib.sha256(json.dumps(snap, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


# ---------------------------------------------------------------------------
# geometry
# ---------------------------------------------------------------------------

def geometry_fields(raw_geom: dict | None) -> dict:
    simp = geo.simplify_lines(raw_geom, geo.DETAIL_TOLERANCE, geo.DETAIL_DECIMALS)
    mid = geo.line_midpoint(simp) if simp else None
    return {"geometry": geo.dumps(simp), "geom_points_raw": geo.count_points(raw_geom),
            "geom_points": geo.count_points(simp), "geom_sha": geo.geom_sha(raw_geom),
            "centroid_lon": mid[0] if mid else None, "centroid_lat": mid[1] if mid else None,
            "bbox": geo.bbox(simp) if simp else None}


def group_features(features: list[dict], key_fn) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for f in features:
        k = key_fn(f.get("properties") or {})
        if k is not None:
            out.setdefault(k, []).append(f)
    return out


def _richest(feats: list[dict]) -> dict:
    """Of duplicate records for one id, the one with the most non-empty attributes (ties: the first)."""
    return max(feats, key=lambda f: sum(v not in (None, "", 0) for v in (f.get("properties") or {}).values()))["properties"]


# ---------------------------------------------------------------------------
# applying a snapshot: versions + events
# ---------------------------------------------------------------------------

def _row_out(r) -> dict:
    d = dict(r)
    for k in JSON_FIELDS:
        if k in d:
            d[k] = db.loads(d[k], [] if k in ("states", "districts", "constituencies", "dq_flags") else {})
    return d


def _db_row(row: dict) -> dict:
    out = {}
    cols = set(db.registry_projects.c.keys())
    for k, v in row.items():
        if k not in cols:
            continue
        out[k] = db.dumps(v) if k in JSON_FIELDS and v is not None else v
    return out


def _fmt(field: str, v) -> str:
    if v in (None, "", [], {}):
        return plain.t("value.none")
    if field.endswith("_date") or field == "source_updated_at":
        return plain.fmt_date(str(v)[:10]) or str(v)
    if field == "cost_inr":
        return plain.fmt_cr(v / 1e7)
    if field in ("physical_pct", "financial_pct"):
        return plain.fmt_pct(v)
    if isinstance(v, list):
        return plain.join_list([str(x) for x in v])
    if isinstance(v, dict):
        return ", ".join(f"{k}: {x}" for k, x in v.items())
    return str(v)


def change_text(field: str, old, new, agency: str = "NHAI") -> str:
    """One plain sentence for a field-level change (strings from the dictionary)."""
    if field == "status_raw":
        o, n = plain.status_key(old), plain.status_key(new)
        if o != n:
            return plain.t("hist.status", old=plain.t(f"status.{o}"), new=plain.t(f"status.{n}"))
        return plain.t("hist.status", old=old or plain.t("value.none"), new=new or plain.t("value.none"))
    if field == "scheduled_completion_date":
        if old and new:
            delta = days_between(new, old) or 0
            return plain.t("hist.scheduled_moved", old=_fmt(field, old), new=_fmt(field, new), delta=plain.human_delta(delta))
        return plain.t("hist.scheduled_set", new=_fmt(field, new)) if new else plain.t("hist.scheduled_removed", old=_fmt(field, old))
    if field == "cost_inr":
        if old and new:
            pct = (new - old) / old * 100
            return plain.t("hist.cost_changed", old=_fmt(field, old), new=_fmt(field, new), pct=f"{pct:+.1f}")
        return plain.t("hist.cost_set", new=_fmt(field, new)) if new else plain.t("hist.cost_removed", old=_fmt(field, old))
    if field == "physical_pct":
        return plain.t("hist.progress", old=_fmt(field, old), new=_fmt(field, new)) if old is not None \
            else plain.t("hist.progress_set", new=_fmt(field, new))
    if field == "financial_pct":
        return plain.t("hist.financial", old=_fmt(field, old), new=_fmt(field, new))
    if field == "appointed_date":
        if old and new:
            return plain.t("hist.appointed_moved", old=_fmt(field, old), new=_fmt(field, new))
        return plain.t("hist.appointed_set", new=_fmt(field, new)) if new else plain.t("hist.appointed_removed", old=_fmt(field, old))
    if field == "geometry":
        return plain.t("hist.geometry")
    label = plain.t(f"field.{field}") if f"field.{field}" in plain.strings() else field
    if old in (None, "", [], {}):
        return plain.t("hist.field_set", label=label, new=_fmt(field, new))
    if new in (None, "", [], {}):
        return plain.t("hist.field_removed", label=label, old=_fmt(field, old))
    return plain.t("hist.field", label=label, old=_fmt(field, old), new=_fmt(field, new))


def diff(old: dict, new: dict) -> list[dict]:
    """Field-level changes between two tracked snapshots: [{field, old, new}] in TRACKED order."""
    out = []
    for k in TRACKED:
        a, b = old.get(k), new.get(k)
        if k == "states" and (a is None or b is None):
            continue  # map-derived on one side
        if a != b:
            out.append({"field": k, "old": a, "new": b})
    return out


def events_for_change(rid: str, agency: str, change: dict, snapshot_date: str, new_row: dict) -> list[dict]:
    """Event kwargs (for sources.base.emit_event) for one field-level change; [] for fields that are history only."""
    f, old, new = change["field"], change["old"], change["new"]
    if f not in EVENT_FIELDS:
        return []
    base = {"item_type": "registry", "item_id": rid, "source": SOURCE, "source_url": DASHBOARD_URL,
            "confidence": 0.9, "extractor": "diff", "evidence": f"{f}: {old!r} -> {new!r} (NHAI Data Lake, {agency})"}
    key = f"{f}|{old}|{new}|{snapshot_date}"
    title = change_text(f, old, new, agency)
    data = {"field": f, "old": old, "new": new, "observed_on": snapshot_date, "agency": agency}
    if f == "status_raw":
        st_new = plain.status_key(new)
        stage = STATUS_STAGE.get(st_new) or STATUS_STAGE.get(plain.status_key(old)) or "concept_dpr"
        data.update({"old_status": plain.status_key(old), "new_status": st_new})
        return [{**base, "event_type": "registry_status_changed", "key": key, "stage": stage,
                 "event_date": snapshot_date, "date_kind": "reported", "title": title, "data": data}]
    if f == "scheduled_completion_date":
        if old and new:
            data["delta_days"] = days_between(new, old)
        return [{**base, "event_type": "scheduled_completion_changed", "key": key, "stage": "completion",
                 "event_date": new or snapshot_date, "date_kind": "planned" if new else "reported", "title": title,
                 "data": data}]
    if f == "cost_inr":
        if old and new:
            data.update({"delta_inr": new - old, "pct": round((new - old) / old * 100, 1)})
        return [{**base, "event_type": "registry_cost_changed", "key": key, "stage": "sanction",
                 "event_date": snapshot_date, "date_kind": "reported", "title": title, "data": data}]
    if f in ("physical_pct", "financial_pct"):
        return [{**base, "event_type": "progress_reported" if f == "physical_pct" else "financial_progress_reported",
                 "key": key, "stage": "construction", "event_date": snapshot_date, "date_kind": "reported",
                 "title": title, "data": data}]
    if f == "appointed_date":
        return [{**base, "event_type": "appointed_date_changed", "key": key, "stage": "concession",
                 "event_date": new or snapshot_date, "date_kind": "actual" if new else "reported", "title": title,
                 "data": data}]
    return []


def _presence_event(rid: str, agency: str, kind: str, row: dict, snapshot_date: str) -> dict:
    st = plain.status_key(row.get("status_raw"))
    return {"item_type": "registry", "item_id": rid, "source": SOURCE, "source_url": DASHBOARD_URL,
            "confidence": 0.9, "extractor": "diff", "event_type": f"registry_{kind}", "key": f"{kind}|{snapshot_date}",
            "stage": STATUS_STAGE.get(st, "concept_dpr"), "event_date": snapshot_date, "date_kind": "reported",
            "title": plain.t(f"hist.{kind}", agency=plain.t(f"agency.{agency.lower()}")),
            "evidence": f"{rid} {kind} in the {agency} layer on {snapshot_date}",
            "data": {"observed_on": snapshot_date, "agency": agency}}


def _write_version(conn, rid: str, version: int, kind: str, snapshot_date: str, snapshot_id: str | None,
                   snap: dict, changes: list[dict]) -> None:
    conn.execute(db.registry_project_versions.insert().values(
        id=f"{rid}#{version}", registry_id=rid, version=version, kind=kind, snapshot_date=snapshot_date,
        observed_at=db.now_iso(), snapshot_id=snapshot_id, fingerprint=fingerprint(snap),
        snapshot=db.dumps(snap), changes=db.dumps(changes)))


def apply_snapshot(conn, ctx, agency: str, rows: dict[str, dict], *, snapshot_date: str, snapshot_id: str | None,
                   layer: str, has_baseline: bool, complete: bool = True, geoms: dict[str, dict] | None = None,
                   today: date | None = None) -> dict:
    """Upsert normalised rows for one agency and record versions + events for every change.

    rows: native_id -> normalised row (normalise_* output). geoms: native_id -> geometry fields (geometry_fields
    output) when this snapshot carries geometry; ids without an entry keep their stored geometry.
    complete=False (e.g. a partial response) never marks missing projects as delisted."""
    from .sources.base import emit_event

    today = today or date.fromisoformat(snapshot_date)
    stats = {"rows": len(rows), "new": 0, "changed": 0, "unchanged": 0, "delisted": 0, "relisted": 0,
             "versions": 0, "events": 0, "geometry_changed": 0}
    # records of the same agency kept by another module in their own layer (NHIDCL's status register) are not part
    # of this snapshot: never diffed against it, never delisted by it
    existing = {r.id: _row_out(r._mapping) for r in conn.execute(
        select(db.registry_projects).where(db.registry_projects.c.agency == agency)).fetchall()
        if r.layer == layer or r.layer not in FOREIGN_LAYERS}
    used_public = {r.public_id for r in conn.execute(select(db.registry_projects.c.public_id)).fetchall()}
    for native, row in rows.items():
        rid = registry_id(agency, native)
        row = derive(dict(row), today)
        snap = tracked(row)
        fp = fingerprint(snap)
        g = (geoms or {}).get(native)
        prev = existing.get(rid)
        common = {**row, "id": rid, "layer": layer, "last_seen": snapshot_date, "last_snapshot_id": snapshot_id,
                  "present": True, "fingerprint": fp, "updated_at": db.now_iso(), "attrs": row.get("attrs")}
        if g is not None:
            common.update({**g, "geom_snapshot_id": snapshot_id})
        if prev is None:
            pid = public_id(rid)
            if pid in used_public:  # two native ids that slug to the same id: disambiguate deterministically
                pid = f"{pid}-{hashlib.sha256(rid.encode()).hexdigest()[:6]}"
            used_public.add(pid)
            kind = "listed" if has_baseline else "baseline"
            conn.execute(db.registry_projects.insert().values(**_db_row({
                **common, "public_id": pid, "version": 1, "first_seen": snapshot_date})))
            _write_version(conn, rid, 1, kind, snapshot_date, snapshot_id, snap, [])
            stats["new"] += 1
            stats["versions"] += 1
            if kind == "listed":
                emit_event(conn, ctx, **_presence_event(rid, agency, "listed", row, snapshot_date))
                stats["events"] += 1
            continue
        old_snap = {k: prev.get(k) for k in TRACKED}
        if prev.get("state_source") == "map":
            old_snap["states"] = None
        changes = diff(old_snap, snap) if prev.get("fingerprint") != fp else []
        geom_changed = g is not None and prev.get("geom_sha") and g.get("geom_sha") != prev.get("geom_sha")
        if geom_changed:
            changes.append({"field": "geometry", "old": (prev.get("geom_sha") or "")[:12], "new": (g["geom_sha"] or "")[:12]})
            stats["geometry_changed"] += 1
        relisted = not prev.get("present", True)
        version = prev.get("version") or 1
        if changes or relisted:
            version += 1
            kind = "relisted" if relisted else "change"
            _write_version(conn, rid, version, kind, snapshot_date, snapshot_id, snap, changes)
            stats["versions"] += 1
            stats["relisted" if relisted else "changed"] += 1
            if relisted:
                emit_event(conn, ctx, **_presence_event(rid, agency, "relisted", row, snapshot_date))
                stats["events"] += 1
            for ch in changes:
                for ev in events_for_change(rid, agency, ch, snapshot_date, row):
                    emit_event(conn, ctx, **ev)
                    stats["events"] += 1
        else:
            stats["unchanged"] += 1
        upd = _db_row({**common, "version": version})
        upd.pop("id", None)
        conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == rid).values(**upd))
    if complete and has_baseline:
        seen = {registry_id(agency, n) for n in rows}
        for rid, prev in existing.items():
            if rid in seen or not prev.get("present", True):
                continue
            version = (prev.get("version") or 1) + 1
            snap = {k: prev.get(k) for k in TRACKED}
            _write_version(conn, rid, version, "delisted", snapshot_date, snapshot_id, snap, [])
            conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == rid).values(
                present=False, version=version, updated_at=db.now_iso()))
            emit_event(conn, ctx, **_presence_event(rid, agency, "delisted", prev, snapshot_date))
            stats["delisted"] += 1
            stats["versions"] += 1
            stats["events"] += 1
    return stats


def apply_geometry(conn, agency: str, geoms: dict[str, dict], *, snapshot_date: str, snapshot_id: str | None) -> dict:
    """Update route geometry only (the NHAI geometry layer, fetched separately from the attributes)."""
    stats = {"matched": 0, "unmatched": 0, "changed": 0}
    existing = {r.id: r for r in conn.execute(select(db.registry_projects.c.id, db.registry_projects.c.geom_sha,
                                                     db.registry_projects.c.version, db.registry_projects.c.fingerprint)
                                              .where(db.registry_projects.c.agency == agency)).fetchall()}
    for native, g in geoms.items():
        rid = registry_id(agency, native)
        prev = existing.get(rid)
        if prev is None:
            stats["unmatched"] += 1
            continue
        stats["matched"] += 1
        if prev.geom_sha == g.get("geom_sha"):
            continue
        values = {**g, "geom_snapshot_id": snapshot_id, "updated_at": db.now_iso()}
        if prev.geom_sha:  # a change, not the first geometry: one history version
            version = (prev.version or 1) + 1
            snap = {"geom_sha": g.get("geom_sha")}
            _write_version(conn, rid, version, "change", snapshot_date, snapshot_id, snap,
                           [{"field": "geometry", "old": prev.geom_sha[:12], "new": (g.get("geom_sha") or "")[:12]}])
            values["version"] = version
            stats["changed"] += 1
        conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == rid).values(
            **{k: (db.dumps(v) if k == "bbox" and v is not None else v) for k, v in values.items()}))
    return stats


# a filled route is drawn when its own length is within these shares of the record's length (the layer gives some codes
# the whole road the work is on: a flyover, a tunnel, the rest of a terminated contract)
FILL_LENGTH = (2 / 3, 3 / 2)


def route_misfit(row, geometry: dict | None, index: geo.AreaIndex | None) -> str | None:
    """Why an alignment is not shown as this record's route: "length" (it and the record's length differ, or the record
    gives none to compare) or "state" (its middle and its ends are all outside the record's states); None when it fits."""
    km = geo.length_km(geometry)
    if not row["length_km"] or not FILL_LENGTH[0] <= km / row["length_km"] <= FILL_LENGTH[1]:
        return "length"
    states = db.loads(row["states"], []) if isinstance(row["states"], str) else (row["states"] or [])
    if index is not None and states:
        pts = [geo.line_midpoint(geometry), *(p for part in geo.line_parts(geometry) for p in (part[0], part[-1]))]
        if not any(index.lookup(p) in states for p in pts):
            return "state"
    return None


def fill_geometry(conn, agency: str, geoms: dict[str, dict], *, layer: str, index: geo.AreaIndex | None,
                  snapshot_date: str, snapshot_id: str | None) -> dict:
    """Routes for records the agency's first alignment layer has none for, from `layer` (another layer of the same
    source, keyed by the same project code). A route the first layer gave is never replaced, and an alignment that
    does not fit its record (route_misfit) is not drawn."""
    from_layer = {r.id: r.layer for r in conn.execute(select(db.registry_snapshots.c.id, db.registry_snapshots.c.layer))}
    P = db.registry_projects
    rows = conn.execute(select(P.c.native_id, P.c.geom_sha, P.c.geom_snapshot_id, P.c.length_km, P.c.states)
                        .where(P.c.agency == agency)).mappings()
    stats = {"held_length": 0, "held_state": 0, "held": {}}
    fits = {}
    for r in rows:
        g = geoms.get(r["native_id"])
        if not g or not g.get("geometry") or r["geom_sha"] and from_layer.get(r["geom_snapshot_id"]) != layer:
            continue
        why = route_misfit(r, json.loads(g["geometry"]), index)
        if why:
            stats[f"held_{why}"] += 1
            stats["held"][r["native_id"]] = why
        else:
            fits[r["native_id"]] = g
    st = apply_geometry(conn, agency, fits, snapshot_date=snapshot_date, snapshot_id=snapshot_id)
    return {**stats, "drawn": st["matched"], "changed": st["changed"]}


# ---------------------------------------------------------------------------
# linking registry records to tracker projects (config: [[project]] registry_ids)
# ---------------------------------------------------------------------------

def link_projects(conn, projects: list[ProjectConfig], ctx=None) -> dict:
    """Link registry rows named in each project's `registry_ids`; record their cost figures for the project."""
    from .costs import emit_cost
    from .sources.base import emit_event

    stats = {"linked": 0, "missing": [], "unlinked": 0, "costs": 0}
    wanted: dict[str, str] = {}
    for p in projects:
        for rid in p.registry_ids or []:
            agency, native = parse_rid(rid)
            wanted[registry_id(agency, native)] = p.slug
    # unlink rows no longer in config
    for r in conn.execute(select(db.registry_projects.c.id, db.registry_projects.c.linked_project_id)
                          .where(db.registry_projects.c.linked_project_id.is_not(None))).fetchall():
        if wanted.get(r.id) != r.linked_project_id:
            conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == r.id).values(linked_project_id=None))
            stats["unlinked"] += 1
    for l in conn.execute(select(db.links).where(db.links.c.item_type == "registry")).fetchall():
        if wanted.get(l.item_id) != l.project_id:
            conn.execute(db.links.delete().where(db.links.c.id == l.id))
            conn.execute(db.events.update().where(db.events.c.item_type == "registry", db.events.c.item_id == l.item_id)
                         .values(project_id=None))
            conn.execute(db.costs.update().where(db.costs.c.item_type == "registry", db.costs.c.item_id == l.item_id)
                         .values(project_id=None))
    for rid, slug in wanted.items():
        row = conn.execute(select(db.registry_projects).where(db.registry_projects.c.id == rid)).mappings().first()
        if row is None:
            stats["missing"].append(rid)
            continue
        row = _row_out(row)
        db.upsert(conn, db.links, {
            "id": f"{slug}#registry#{rid}", "project_id": slug, "item_type": "registry", "item_id": rid, "score": 1.0,
            "reasons": db.dumps(["config: registry_ids"]), "status": "accepted", "linked_by": "manual",
            "llm_note": None, "updated_at": db.now_iso()}, ["id"], ["project_id", "score", "reasons", "status",
                                                                   "linked_by", "updated_at"])
        conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == rid).values(linked_project_id=slug))
        conn.execute(db.events.update().where(db.events.c.item_type == "registry", db.events.c.item_id == rid)
                     .values(project_id=slug))
        stats["linked"] += 1
        # the first observation as an event on the project's timeline
        agency_label = plain.t(f"agency.{row['agency'].lower()}")
        mode = plain.t(f"mode.{row.get('mode_key') or 'unknown'}")
        first = conn.execute(select(db.registry_project_versions).where(
            db.registry_project_versions.c.registry_id == rid).order_by(db.registry_project_versions.c.version)).first()
        first_snap = db.loads(first.snapshot, {}) if first else {}
        first_date = first.snapshot_date if first else row.get("first_seen")
        f_status = first_snap.get("status_raw", row.get("status_raw"))
        f_cost = first_snap.get("cost_inr", row.get("cost_inr"))
        f_mode_raw = first_snap.get("mode_raw", row.get("mode_raw"))
        title = (plain.t("hist.observed", agency=agency_label, status=f_status or plain.t("value.none"),
                         mode=f_mode_raw or mode, cost=f"₹{plain.fmt_cr(f_cost / 1e7)} crore")
                 if f_cost else plain.t("hist.observed_no_cost", agency=agency_label,
                                        status=f_status or plain.t("value.none"), mode=f_mode_raw or mode))
        emit_event(conn, ctx, item_type="registry", item_id=rid, event_type="registry_observed", key=f"observed|{rid}",
                   stage=STATUS_STAGE.get(plain.status_key(f_status), "concept_dpr"), event_date=first_date,
                   date_kind="reported", title=title, source=SOURCE, source_url=DASHBOARD_URL,
                   evidence=f"{rid}: current_st={f_status!r}, mode={f_mode_raw!r}, total capital cost ₹ cr="
                            f"{(f_cost or 0) / 1e7 if f_cost else None}", confidence=0.9, extractor="registry",
                   data={"observed_on": first_date, "agency": row["agency"]}, project_id=slug)
        # cost figures: the first published figure is the registry's sanctioned figure; later values are revisions
        seen_amounts: list[tuple[int, str, dict]] = []
        for v in conn.execute(select(db.registry_project_versions).where(
                db.registry_project_versions.c.registry_id == rid).order_by(db.registry_project_versions.c.version)).fetchall():
            snap = db.loads(v.snapshot, {}) or {}
            if "cost_inr" not in snap:
                continue  # a geometry-only version
            amt = snap.get("cost_inr")
            if amt and (not seen_amounts or seen_amounts[-1][0] != amt):
                seen_amounts.append((amt, v.snapshot_date, snap))
        for i, (amt, observed, snap) in enumerate(seen_amounts):
            emit_cost(conn, ctx, item_type="registry", item_id=rid, key=f"registry_cost|{amt}|{observed if i else 'first'}",
                      cost_kind="sanctioned" if i == 0 else "revised", amount_inr=amt, basis="total_project_cost",
                      as_of_date=None if i == 0 else observed, source=SOURCE, source_url=DASHBOARD_URL,
                      evidence=plain.t("registry.cost_evidence", layer=row["layer"], agency=row["agency"],
                                       native_id=row["native_id"], cost=plain.fmt_cr(amt / 1e7),
                                       mode=snap.get("mode_raw") or "—", status=snap.get("status_raw") or "—",
                                       observed=observed),
                      confidence=0.8, extractor="registry", raw_text=f"{amt / 1e7:.2f}",
                      data={"basis_label": "Total Capital Cost", "mode": snap.get("mode_raw"),
                            "status": snap.get("status_raw"), "registry_id": rid, "agency": row["agency"],
                            "observed_on": observed, "layer": row["layer"], "undated": i == 0},
                      project_id=slug)
            stats["costs"] += 1
    return stats


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------

def load_rows(conn, present_only: bool = True) -> list[dict]:
    q = select(db.registry_projects)
    if present_only:
        q = q.where(db.registry_projects.c.present.is_(True))
    out = [_row_out(r._mapping) for r in conn.execute(q.order_by(db.registry_projects.c.id)).fetchall()]
    # Read-time overlay: NHIDCL records (no status labels in the GeoServer layer, last updated 2016-18) take status,
    # dates, progress, TPC and contractor from NHIDCL's newest monthly status report when a row matches 1:1
    # (sources/nhidcl_status.py; provenance in row["status_source"]). The stored row is never changed.
    try:
        from .sources.nhidcl_status import apply_overlay
        apply_overlay(conn, out)
    except Exception:  # noqa: BLE001 - an overlay problem must never break reading the registry
        pass
    try:  # a record without an NH number of its own: the one MoSPI's Flash Report gives its work (nh_report)
        from .sources.mospi_flash import apply_nh_overlay
        apply_nh_overlay(conn, out)
    except Exception:  # noqa: BLE001 - an overlay problem must never break reading the registry
        pass
    for r in out:  # a MoRTH work only MoSPI's Flash Report lists: its status is that report's (sources/mospi_flash.py)
        if r.get("layer") == "mospi_flash_register" and not r.get("status_source"):
            a = r.get("attrs") or {}
            r["status_source"] = {"source": "mospi_flash", "label": "MoSPI Flash Report", "url": a.get("report_url"),
                                  "as_on": a.get("report_month"), "code": a.get("paimana_code"),
                                  "sl": a.get("report_sl"), "quote": None, "replaced": {}}
    return out


def history(conn, rid: str) -> list[dict]:
    out = []
    agency = parse_rid(rid)[0]
    for v in conn.execute(select(db.registry_project_versions).where(db.registry_project_versions.c.registry_id == rid)
                          .order_by(db.registry_project_versions.c.version)).fetchall():
        changes = db.loads(v.changes, []) or []
        if v.kind in ("baseline", "listed", "delisted", "relisted"):
            head = plain.t(f"hist.{v.kind}", agency=plain.t(f"agency.{agency.lower()}")) if v.kind != "baseline" \
                else plain.t("hist.baseline")
        else:
            head = None
        out.append({"version": v.version, "kind": v.kind, "snapshot_date": v.snapshot_date, "text": head,
                    "changes": [{**c, "label": plain.t(f"field.{c['field']}") if f"field.{c['field']}" in plain.strings()
                                 else c["field"], "text": change_text(c["field"], c["old"], c["new"], agency)}
                                for c in changes]})
    return out
