"""NHAI Data Lake: the open GeoServer WFS behind NHAI's public GIS dashboard.

    https://datalakew.nhai.gov.in/geoserver/NHAI/ows?service=WFS&version=2.0.0&request=GetFeature
        &typeNames=NHAI:<layer>&outputFormat=application/json

No auth, no captcha. One GET per layer per run, >= 2.5 s apart, User-Agent infra-tracker/0.1, no retries (a
failed layer is simply missed until the next daily run). robots.txt on the host returns 404 (= allowed).

Privacy at ingest: the attribute layers carry phone numbers (RO / PD contact numbers, PD/EE contacts,
concessionaire and DPR-consultant contact numbers) and some personal names / login ids. Those fields are removed
from the parsed response in memory, before anything is written: the raw store keeps the response minus those
fields (and minus GeoServer's volatile timeStamp and random feature ids, so identical data hashes identically).
The removed field NAMES (never values) are recorded per snapshot. Besides the explicit list, any field whose
values look like phone numbers or e-mail addresses is dropped.

Never fetched: land / plot / arbitration / owner layers (e.g. Land_Arbitration_Plot_Layer*) and *_UAT layers.
"""

from __future__ import annotations

import gzip
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from .. import config as cfg, db, geo, names, registry
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from .base import BLOCKED, ROBOTS, UNREACHABLE, CrawlContext, SourceResult

SOURCE = "nhai_dl"
BASE = "https://datalakew.nhai.gov.in/geoserver/NHAI/ows"
IST = ZoneInfo("Asia/Kolkata")
TIMEOUT = 300.0


@dataclass(frozen=True)
class Layer:
    name: str
    role: str  # nhai_attrs | nhai_geom | nhai_geom_fill | link | states | constituencies
    agency: str | None = None
    property_names: tuple[str, ...] = field(default_factory=tuple)  # request only these (geometry too only if named)
    refresh_days: int = 0  # 0 = every run; otherwise re-fetch only when the stored snapshot is older than this


LAYERS = (
    # State boundaries: tbl_india_state_boundary is the current set (28 states + 8 UTs incl. Ladakh and the merged
    # Dadra and Nagar Haveli and Daman and Diu). India_State_Boundary_New is lighter (~1 MB) but pre-2019 (one
    # "Jammu & Kashmir" incl. Ladakh; DNH and Daman & Diu separate), so it is not used. Boundaries change rarely.
    Layer("tbl_india_state_boundary", "states", refresh_days=30),
    Layer("Adv_India_Parliament_Info", "constituencies", refresh_days=30,
          property_names=("pc_id", "st_code", "st_name", "pc_no", "pc_name", "pc_categor", "status")),  # names only
    Layer("adv_upc_wise_alignments_wfs_layers", "nhai_attrs", "NHAI"),
    Layer("upc_based_allignment_of_nhai_projects", "nhai_geom", "NHAI"),
    # The alignment of every project code (the layer the dashboard's "Advance GIS" view draws): the route of a project
    # the layer above has none for (registry.fill_geometry). It also carries contact numbers, so only these two fields
    # are requested. ~200 MB, so monthly.
    Layer("adv_upc_wise_alignments_layers", "nhai_geom_fill", "NHAI", refresh_days=30, property_names=("upc", "geom")),
    Layer("morth_link_projects", "link", "MoRTH"),
    Layer("nhidcl_link_projects", "link", "NHIDCL"),
)

# layers this source must never request
FORBIDDEN_LAYER = re.compile(r"land|plot|arbitration|owner|cadast|khasra|_uat$|uat_|_uat_", re.I)

# fields never stored (contact numbers, personal names of officers / consultant staff, login ids)
SENSITIVE_FIELDS = {
    "adv_ro_contact_no", "adv_pd_contact_no",  # NHAI RO / PD phone numbers
    "pd_ee_cont", "concessi_1", "dpr_cons_1",  # PMIS: PD/EE, concessionaire and DPR-consultant contact numbers
    "pd_ee_name", "ae_ie_rep_", "ae_ie_team", "teamleader",  # PMIS: individual people
    "userlogini", "userid", "updated_by", "owner",  # PMIS: who edited the record
}
SENSITIVE_NAME = re.compile(r"contact|phone|mobile|\bmob\b|mob_no|e_?mail|login|passw|aadha|_cont$|cont_no|fax", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?|0)?[6-9]\d{9}(?!\d)|(?<!\d)0\d{2,4}[\s-]\d{6,8}(?!\d)")
PHONE_SHARE = 0.2  # a field is dropped when this share of its non-empty values looks like phone numbers


def assert_allowed(layer: str) -> None:
    if FORBIDDEN_LAYER.search(layer):
        raise ValueError(f"layer {layer!r} is never fetched (land/plot/owner data or a UAT layer)")


def layer_url(layer: Layer) -> str:
    assert_allowed(layer.name)
    q = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": f"NHAI:{layer.name}",
         "outputFormat": "application/json"}
    if layer.property_names:
        q["propertyName"] = ",".join(layer.property_names)
    return BASE + "?" + urlencode(q, safe=":,/")


def _phone_like(v) -> bool:
    if isinstance(v, bool) or v is None:
        return False
    if isinstance(v, (int, float)):
        if isinstance(v, float) and not v.is_integer():
            return False
        s = str(int(v))
        return len(s) == 10 and s[0] in "6789"
    return bool(_PHONE.search(str(v)))


def sensitive_fields(features: list[dict]) -> set[str]:
    """Field names to drop: the explicit list, sensitive-looking names, and fields whose values look like phone
    numbers or e-mail addresses."""
    keys: set[str] = set()
    for f in features:
        keys.update((f.get("properties") or {}).keys())
    drop = {k for k in keys if k in SENSITIVE_FIELDS or SENSITIVE_NAME.search(k)}
    for k in keys - drop:
        vals = [(f.get("properties") or {}).get(k) for f in features]
        vals = [v for v in vals if v not in (None, "", 0, 0.0)]
        if not vals:
            continue
        if any(isinstance(v, str) and _EMAIL.search(v) for v in vals):
            drop.add(k)
            continue
        phones = sum(_phone_like(v) for v in vals)
        if phones >= 3 and phones / len(vals) >= PHONE_SHARE:
            drop.add(k)
    return drop


# a phone number inside free text (e.g. "M/s X Ltd, Madurai (98xxxxxxxx)"), with an optional "Mob:" style label
_LABEL = r"(?:mob(?:ile)?|ph(?:one)?|tel(?:ephone)?|contact|cell)\s*(?:no\.?)?"
_PHONE_IN_TEXT = re.compile(
    rf"(?:{_LABEL}\s*[:.\-]\s*|\b{_LABEL}\s+)?"  # "Mob: " even when glued to a word ("HaryanaMob:")
    r"(?:(?<!\d)(?:\+?91[\s-]?|0)?[6-9]\d{9}(?!\d)|(?<!\d)0\d{2,4}[\s-]\d{6,8}(?!\d))", re.I)
_EMPTY_PARENS = re.compile(r"\(\s*(?:[,;/&]\s*)*\)")


def redact_text(s: str) -> str:
    """Remove phone numbers and e-mail addresses from a free-text value (company names, descriptions)."""
    out = _EMAIL.sub("", _PHONE_IN_TEXT.sub("", s))
    if out == s:
        return s
    out = _EMPTY_PARENS.sub("", out)
    out = re.sub(r"[\s,;:/&-]+$", "", out)
    return re.sub(r"[ \t]{2,}", " ", out).strip()


def scrub(payload: dict) -> tuple[dict, list[str], int]:
    """The response minus sensitive fields, phone numbers / e-mails inside other values, GeoServer's timeStamp
    and random 'fid-' feature ids. Returns (clean payload, dropped field names, number of values redacted)."""
    feats = payload.get("features") or []
    drop = sensitive_fields(feats)
    redacted = 0
    clean_feats = []
    for f in feats:
        g = dict(f)
        props = {}
        pmis = "projectid" in (f.get("properties") or {})
        for k, v in (f.get("properties") or {}).items():
            if k in drop:
                continue
            if isinstance(v, str):
                r = redact_text(v)
                if r != v:
                    redacted += 1
                    v = r or None
                # PMIS layers (MoRTH / NHIDCL): `concession` is the contractor (dpr_consul / ae_ie_cmpn: consultants); a person's own name is not
                # stored (names.classify), only a constant marker. On NHAI's layer the field is a corridor's name.
                if k in names.PMIS_NAME_FIELDS and v and pmis and names.classify(v) == "individual":
                    redacted += 1
                    v = names.MARKER
            elif _phone_like(v):
                redacted += 1
                v = None
            props[k] = v
        g["properties"] = props
        if isinstance(g.get("id"), str) and ".fid-" in g["id"]:
            g.pop("id")
        clean_feats.append(g)
    out = {k: v for k, v in payload.items() if k not in ("features", "timeStamp")}
    out["features"] = clean_feats
    return out, sorted(drop), redacted


def canonical_bytes(obj: dict) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def snapshot_date_ist(now: datetime | None = None) -> str:
    return (now or datetime.now(IST)).astimezone(IST).date().isoformat()


def load_snapshot(conn, layer: str, snapshot_id: str | None = None) -> dict | None:
    """The stored (cleaned) payload of a layer's latest ok snapshot, or of `snapshot_id`."""
    q = select(db.registry_snapshots.c.id, db.fetches.c.path).join(
        db.fetches, db.fetches.c.id == db.registry_snapshots.c.id).where(
        db.registry_snapshots.c.layer == layer, db.registry_snapshots.c.status.in_(("ok", "unchanged")))
    if snapshot_id:
        q = q.where(db.registry_snapshots.c.id == snapshot_id)
    row = conn.execute(q.order_by(db.registry_snapshots.c.fetched_at.desc()).limit(1)).first()
    if row is None or not row.path:
        return None
    path = cfg.REPO_ROOT / row.path  # absolute paths stay absolute
    if not path.exists():
        return None
    data = path.read_bytes()
    if row.path.endswith(".gz"):
        data = gzip.decompress(data)
    return json.loads(data)


def _last_sha(conn, layer: str) -> str | None:
    r = conn.execute(select(db.registry_snapshots.c.sha256).where(
        db.registry_snapshots.c.layer == layer, db.registry_snapshots.c.status.in_(("ok", "unchanged")))
        .order_by(db.registry_snapshots.c.fetched_at.desc()).limit(1)).first()
    return r.sha256 if r else None


def _has_baseline(conn, layer: str) -> bool:
    return conn.execute(select(db.registry_snapshots.c.id).where(
        db.registry_snapshots.c.layer == layer, db.registry_snapshots.c.status.in_(("ok", "unchanged"))).limit(1)).first() is not None


# ---------------------------------------------------------------------------
# state names: NHAI attribute spellings and the boundary layer's st_nm differ; one canonical spelling
# ---------------------------------------------------------------------------

STATE_CANON = {
    "ANDAMANNICOBARISLAND": "Andaman and Nicobar Islands", "ANDAMANNICOBARISLANDS": "Andaman and Nicobar Islands",
    "ANDAMANANDNICOBARISLANDS": "Andaman and Nicobar Islands", "ANDAMANANDNICOBAR": "Andaman and Nicobar Islands",
    "JAMMUKASHMIR": "Jammu and Kashmir", "JAMMUANDKASHMIR": "Jammu and Kashmir",
    "DADRANAGARHAVELIDAMANDIU": "Dadra and Nagar Haveli and Daman and Diu",
    "DADRAANDNAGARHAVELIANDDAMANANDDIU": "Dadra and Nagar Haveli and Daman and Diu",
    "DADRANAGARHAVELIANDDAMANDIU": "Dadra and Nagar Haveli and Daman and Diu",
    "NCTOFDELHI": "Delhi", "DELHI": "Delhi", "ORISSA": "Odisha", "PONDICHERRY": "Puducherry", "UTTARANCHAL": "Uttarakhand",
    "TELANGANA": "Telangana", "TELENGANA": "Telangana", "ARUNANCHALPRADESH": "Arunachal Pradesh",
    "ANDAMANANDNICOBARISLAND": "Andaman and Nicobar Islands", "CHHATTISHGARH": "Chhattisgarh",
    "TAMILNADU": "Tamil Nadu", "DAMANANDDIUANDDADRAANDNAGARHAVELI": "Dadra and Nagar Haveli and Daman and Diu",
    "DADARANAGARHAVELLI": "Dadra and Nagar Haveli", "DAMANDIU": "Daman and Diu",
}


def state_name(props: dict) -> str | None:
    """Canonical state / UT name of a boundary feature (st_nm in one layer, name in the other)."""
    return canon_state(props.get("st_nm") or props.get("name") or props.get("st_name"))


def canon_state(name: str | None) -> str | None:
    if not name:
        return name
    key = re.sub(r"[^A-Z]", "", name.upper())
    if key in STATE_CANON:
        return STATE_CANON[key]
    n = " ".join(name.split())
    if n.isupper() or n.islower():
        n = " ".join(w if w.lower() in ("and", "of") else w.capitalize() for w in n.lower().split())
        n = n[0].upper() + n[1:]
    return n.replace(" & ", " and ")


# ---------------------------------------------------------------------------
# the source
# ---------------------------------------------------------------------------

class NhaiDataLake:
    name = SOURCE
    label = "NHAI Data Lake (open GeoServer WFS: NHAI, MoRTH and NHIDCL projects)"

    def __init__(self, layers: tuple[Layer, ...] = LAYERS, transport=None, sleep=time.sleep):
        for layer in layers:
            assert_allowed(layer.name)
        self.layers = layers
        self.transport = transport
        self.sleep = sleep

    def fetch(self, ctx: CrawlContext, client: PoliteClient, layer: Layer) -> dict:
        """One request; returns {"status", "snapshot_id", "payload", ...}. Contact fields never reach disk."""
        url = layer_url(layer)
        fetched_at = db.now_iso()
        snap_date = snapshot_date_ist()
        sid = None
        try:
            f = client.get(url)
            payload = json.loads(f.content)
            if not isinstance(payload, dict) or "features" not in payload:
                raise ValueError("not a GeoJSON FeatureCollection")
        except (FetchError, ValueError) as exc:
            detail = f"{type(exc).__name__}: {exc}"[:500]
            with ctx.engine.begin() as conn:
                conn.execute(db.registry_snapshots.insert().values(
                    id=f"err-{int(time.time() * 1000)}-{layer.name}"[:40], run_id=ctx.run_id, source=SOURCE,
                    layer=layer.name, snapshot_date=snap_date, fetched_at=fetched_at, url=url, status="error",
                    detail=detail))
            return {"status": "error", "detail": detail}
        clean, dropped, redacted = scrub(payload)
        del payload, f  # the uncleaned response is not kept
        content = canonical_bytes(clean)
        with ctx.engine.connect() as conn:
            prev_sha = _last_sha(conn, layer.name)
        stored = client.store_content(url, content, status=200, content_type="application/json", ext="json",
                                      compress=True, engine=ctx.engine)
        sid = stored.id
        status = "unchanged" if prev_sha == stored.sha256 else "ok"
        with ctx.engine.begin() as conn:
            conn.execute(db.registry_snapshots.insert().values(
                id=sid, run_id=ctx.run_id, source=SOURCE, layer=layer.name, snapshot_date=snap_date,
                fetched_at=fetched_at, url=url, sha256=stored.sha256, features=len(clean["features"]),
                bytes=len(content), dropped_fields=db.dumps(dropped), status=status,
                detail=f"{redacted} value(s) had phone numbers / e-mails / personal names removed" if redacted else None))
        return {"status": status, "snapshot_id": sid, "payload": clean, "dropped": dropped, "redacted": redacted,
                "bytes": len(content), "snapshot_date": snap_date, "sha256": stored.sha256}

    def crawl(self, ctx: CrawlContext) -> SourceResult:
        counts: dict[str, int] = {}
        details: list[str] = []
        fetched: dict[str, dict] = {}
        try:
            client = PoliteClient(SOURCE, ctx.run_id, engine=ctx.engine, store=False, max_retries=0, timeout=TIMEOUT,
                                  transport=self.transport, sleep=self.sleep)
            with client:
                for layer in self.layers:
                    if layer.refresh_days and _fresh(ctx.engine, layer):
                        ctx.log(f"[nhai_dl] {layer.name}: stored snapshot is younger than {layer.refresh_days} days; "
                                "not fetched")
                        continue
                    res = self.fetch(ctx, client, layer)
                    fetched[layer.name] = res
                    if res["status"] == "error":
                        details.append(f"{layer.name}: {res['detail']}")
                        ctx.log(f"[nhai_dl] {layer.name}: {res['detail']}")
                        continue
                    n = len(res["payload"]["features"])
                    counts[f"features_{layer.name}"] = n
                    ctx.log(f"[nhai_dl] {layer.name}: {n} features, {res['bytes'] / 1e6:.1f} MB cleaned"
                            + (f", dropped fields: {', '.join(res['dropped'])}" if res["dropped"] else "")
                            + (f", {res['redacted']} value(s) redacted" if res.get("redacted") else "")
                            + (" (unchanged)" if res["status"] == "unchanged" else ""))
        except RobotsDisallowed as exc:
            return SourceResult("blocked", str(exc), counts, reason=ROBOTS)
        except Blocked as exc:
            return SourceResult("blocked", str(exc), counts, reason=BLOCKED)
        stats = ingest(ctx, fetched, self.layers)
        for k, v in stats.items():
            if isinstance(v, int):
                counts[k] = v
        errors = [n for n, r in fetched.items() if r["status"] == "error"]
        ok = len(fetched) - len(errors)
        if not fetched:  # every layer was fresh
            return SourceResult("works", "all layers fresh; nothing fetched", counts)
        detail = (f"{ok}/{len(fetched)} layers fetched; {stats.get('registry_rows', 0)} registry projects "
                  f"({stats.get('versions', 0)} new versions, {stats.get('events', 0)} events)")
        if details:
            detail += "; errors: " + "; ".join(details)
        if ok == 0:
            return SourceResult("unreachable", detail, counts, reason=UNREACHABLE)
        return SourceResult("works" if not errors else "partial", detail, counts,
                            reason=None if not errors else f"{len(errors)} layer(s) failed")


def rescrub_stored(engine) -> dict:
    """Re-apply `scrub` to every stored NHAI Data Lake snapshot (after the privacy rules change). A blob whose
    cleaned bytes differ is rewritten under its new hash, its fetches / registry_snapshots rows are updated and the
    old file is deleted. Run `tracker snapshot nhai --offline` afterwards to refresh registry_projects.attrs."""
    stats = {"checked": 0, "rewritten": 0, "values_redacted": 0, "files_deleted": 0}
    with engine.begin() as conn:
        rows = conn.execute(select(db.fetches).where(db.fetches.c.source == SOURCE, db.fetches.c.path.is_not(None))).fetchall()
        for r in rows:
            path = cfg.REPO_ROOT / r.path
            if not path.exists():
                continue
            stats["checked"] += 1
            raw = path.read_bytes()
            data = gzip.decompress(raw) if r.path.endswith(".gz") else raw
            clean, dropped, redacted = scrub(json.loads(data))
            content = canonical_bytes(clean)
            if content == data:
                continue
            import hashlib
            sha = hashlib.sha256(content).hexdigest()
            new_path = path.with_name(f"{sha}.json.gz")
            new_path.write_bytes(gzip.compress(content, mtime=0))
            rel = str(new_path.relative_to(cfg.REPO_ROOT)) if new_path.is_relative_to(cfg.REPO_ROOT) else str(new_path)
            conn.execute(db.fetches.update().where(db.fetches.c.id == r.id).values(sha256=sha, bytes=len(content), path=rel))
            snap = conn.execute(select(db.registry_snapshots.c.dropped_fields).where(db.registry_snapshots.c.id == r.id)).first()
            if snap is not None:
                merged = sorted(set(db.loads(snap.dropped_fields, []) or []) | set(dropped))
                conn.execute(db.registry_snapshots.update().where(db.registry_snapshots.c.id == r.id).values(
                    sha256=sha, bytes=len(content), dropped_fields=db.dumps(merged),
                    detail=f"{redacted} value(s) had phone numbers / e-mails / personal names removed (re-cleaned)"))
            stats["rewritten"] += 1
            stats["values_redacted"] += redacted
            others = conn.execute(select(db.fetches.c.id).where(db.fetches.c.path == r.path, db.fetches.c.id != r.id)).first()
            if others is None and path != new_path:
                path.unlink()
                stats["files_deleted"] += 1
    return stats


def stored_snapshots(engine, layers: tuple[Layer, ...] = LAYERS) -> dict[str, dict]:
    """The latest stored snapshot of each layer, shaped like `NhaiDataLake.fetch` results (for offline re-ingest)."""
    out = {}
    with engine.connect() as conn:
        for layer in layers:
            row = conn.execute(select(db.registry_snapshots).where(
                db.registry_snapshots.c.layer == layer.name, db.registry_snapshots.c.status.in_(("ok", "unchanged")))
                .order_by(db.registry_snapshots.c.fetched_at.desc()).limit(1)).first()
            if row is None:
                continue
            payload = load_snapshot(conn, layer.name, row.id)
            if payload is None:
                continue
            out[layer.name] = {"status": "ok", "snapshot_id": row.id, "payload": payload, "dropped": [],
                               "bytes": row.bytes, "snapshot_date": row.snapshot_date, "sha256": row.sha256}
    return out


def _fresh(engine, layer: Layer) -> bool:
    with engine.connect() as conn:
        r = conn.execute(select(db.registry_snapshots.c.snapshot_date).where(
            db.registry_snapshots.c.layer == layer.name, db.registry_snapshots.c.status.in_(("ok", "unchanged")))
            .order_by(db.registry_snapshots.c.fetched_at.desc()).limit(1)).first()
    if r is None:
        return False
    from datetime import date
    return (date.fromisoformat(snapshot_date_ist()) - date.fromisoformat(r.snapshot_date)).days < layer.refresh_days


def _record_stats(conn, snapshot_id: str | None, stats: dict) -> None:
    if snapshot_id:
        conn.execute(db.registry_snapshots.update().where(db.registry_snapshots.c.id == snapshot_id)
                     .values(stats=db.dumps(stats)))


def ingest(ctx: CrawlContext, fetched: dict[str, dict], layers: tuple[Layer, ...] = LAYERS) -> dict:
    """Normalise fetched layers into registry_projects (+ versions, events). Offline: works on cleaned payloads."""
    from datetime import date

    out = {"versions": 0, "events": 0}
    by_role = {l.role: l for l in layers if l.role != "link"}
    with ctx.engine.begin() as conn:
        # state polygons for point-in-polygon (MoRTH / NHIDCL carry no state field)
        states_payload = None
        st_layer = by_role.get("states")
        if st_layer is not None:
            res = fetched.get(st_layer.name) or {}
            states_payload = res.get("payload") or load_snapshot(conn, st_layer.name)
        index = geo.AreaIndex(
            (state_name(f.get("properties") or {}), geo.simplify_polygons(f.get("geometry"), 5e-4, 5))
            for f in (states_payload or {}).get("features", [])) if states_payload else None

        # NHAI attributes (+ geometry layer)
        attrs_layer, geom_layer = by_role.get("nhai_attrs"), by_role.get("nhai_geom")
        if attrs_layer is not None:
            res = fetched.get(attrs_layer.name) or {}
            if res.get("payload") and res["status"] == "unchanged" and _registry_has(conn, "NHAI"):
                _touch(conn, "NHAI", res)
            elif res.get("payload"):
                today = date.fromisoformat(res["snapshot_date"])
                groups = registry.group_features(res["payload"]["features"], lambda p: registry._str(p.get("upc")))
                rows = {}
                for upc, feats in groups.items():
                    props = registry._richest(feats)
                    row = registry.normalise_nhai(props)
                    row["states"] = [canon_state(s) for s in row["states"]]
                    row["attrs"] = props
                    rows[upc] = row
                has_base = _registry_has(conn, "NHAI")
                st = registry.apply_snapshot(conn, ctx, "NHAI", rows, snapshot_date=res["snapshot_date"],
                                             snapshot_id=res["snapshot_id"], layer=attrs_layer.name,
                                             has_baseline=has_base, today=today)
                _record_stats(conn, res["snapshot_id"], st)
                out["versions"] += st["versions"]
                out["events"] += st["events"]
                out["nhai_rows"] = st["rows"]
        if geom_layer is not None:
            res = fetched.get(geom_layer.name) or {}
            if res.get("payload") and (res["status"] != "unchanged" or _missing_geometry(conn, "NHAI")):
                groups = registry.group_features(res["payload"]["features"], lambda p: registry._str(p.get("upc")))
                geoms = {upc: registry.geometry_fields(geo.merge_lines(f.get("geometry") for f in feats))
                         for upc, feats in groups.items()}
                st = registry.apply_geometry(conn, "NHAI", geoms, snapshot_date=res["snapshot_date"],
                                             snapshot_id=res["snapshot_id"])
                st["points_raw"] = sum(g["geom_points_raw"] for g in geoms.values())
                st["points_simplified"] = sum(g["geom_points"] for g in geoms.values())
                st["features"] = len(res["payload"]["features"])
                st["upcs"] = len(groups)
                _record_stats(conn, res["snapshot_id"], st)
                out["versions"] += st.get("changed", 0)
                out["nhai_geometry_upcs"] = st["matched"]
        fill_layer = by_role.get("nhai_geom_fill")
        if fill_layer is not None:
            res = fetched.get(fill_layer.name) or {}
            if res.get("payload"):
                groups = registry.group_features(res["payload"]["features"], lambda p: registry._str(p.get("upc")))
                geoms = {upc: registry.geometry_fields(geo.merge_lines(f.get("geometry") for f in feats))
                         for upc, feats in groups.items()}
                st = registry.fill_geometry(conn, "NHAI", geoms, layer=fill_layer.name, index=index,
                                            snapshot_date=res["snapshot_date"], snapshot_id=res["snapshot_id"])
                _record_stats(conn, res["snapshot_id"], st)
                out["versions"] += st["changed"]
                out["nhai_geometry_filled"] = st["drawn"]
                out["nhai_geometry_held"] = st["held_length"] + st["held_state"]

        # MoRTH / NHIDCL link projects (attributes + geometry in one layer)
        for layer in (l for l in layers if l.role == "link"):
            res = fetched.get(layer.name) or {}
            if not res.get("payload"):
                continue
            if res["status"] == "unchanged" and _registry_has(conn, layer.agency):
                _touch(conn, layer.agency, res)
                continue
            today = date.fromisoformat(res["snapshot_date"])
            feats = res["payload"]["features"]
            order = registry.detect_slash_order((f.get("properties") or {}).get("updated_da") for f in feats)
            groups = registry.group_features(feats, lambda p: registry._str(
                int(p["projectid"]) if isinstance(p.get("projectid"), float) and p["projectid"].is_integer()
                else p.get("projectid")))
            rows, geoms = {}, {}
            for pid, fs in groups.items():
                props = registry._richest(fs)
                row = registry.normalise_link(props, layer.agency, order)
                g = registry.geometry_fields(geo.merge_lines(f.get("geometry") for f in fs))
                if index is not None and g.get("centroid_lon") is not None:
                    st_name = index.lookup([g["centroid_lon"], g["centroid_lat"]])
                    if st_name:
                        row["states"], row["state_source"] = [st_name], "map"
                row["attrs"] = props
                rows[pid], geoms[pid] = row, g
            has_base = _registry_has(conn, layer.agency)
            st = registry.apply_snapshot(conn, ctx, layer.agency, rows, snapshot_date=res["snapshot_date"],
                                         snapshot_id=res["snapshot_id"], layer=layer.name, has_baseline=has_base,
                                         geoms=geoms, today=today)
            st["points_raw"] = sum(g["geom_points_raw"] for g in geoms.values())
            st["points_simplified"] = sum(g["geom_points"] for g in geoms.values())
            st["features"] = len(feats)
            st["slash_date_order"] = order
            _record_stats(conn, res["snapshot_id"], st)
            out["versions"] += st["versions"]
            out["events"] += st["events"]
            out[f"{layer.agency.lower()}_rows"] = st["rows"]
        out["registry_rows"] = conn.execute(select(func.count()).select_from(db.registry_projects)
                                            .where(db.registry_projects.c.present.is_(True))).scalar() or 0
        from ..config import load_projects
        try:
            projects = ctx.projects or load_projects()
        except Exception:  # noqa: BLE001
            projects = []
        link = registry.link_projects(conn, projects, ctx)
        out["linked"] = link["linked"]
    return out


def _registry_has(conn, agency: str) -> bool:
    return conn.execute(select(db.registry_projects.c.id).where(db.registry_projects.c.agency == agency).limit(1)).first() is not None


def _missing_geometry(conn, agency: str) -> bool:
    """True when no row of the agency has a route yet (many NHAI projects never have one, so 'any row without a
    route' would re-process an unchanged geometry layer every day)."""
    return conn.execute(select(db.registry_projects.c.id).where(
        db.registry_projects.c.agency == agency, db.registry_projects.c.geom_sha.is_not(None)).limit(1)).first() is None


def _touch(conn, agency: str, res: dict) -> None:
    """An unchanged snapshot (same content hash): every present project was seen again today."""
    conn.execute(db.registry_projects.update().where(db.registry_projects.c.agency == agency,
                                                     db.registry_projects.c.present.is_(True))
                 .values(last_seen=res["snapshot_date"], last_snapshot_id=res["snapshot_id"]))
