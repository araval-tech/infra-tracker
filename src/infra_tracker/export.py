"""Export the tracker DB as a static JSON contract and a single self-contained HTML page.

    uv run python -m infra_tracker.export --out web/public/data      # JSON + web/dist/tracker.html
    uv run python -m infra_tracker.export --check web/public/data    # validate files already written

Writes (contract documented in web/DATA_CONTRACT.md):
    <out>/index.json              sources, project summaries, tender totals, slip watch
    <out>/projects/<slug>.json    stages, events, linked tenders, costs, review queue
    <out>/tenders.json            compact rows for every crawled tender
    web/dist/tracker.html         web/template.html with all of the above embedded inline

Read-only by construction: the SQLite file is opened with ``mode=ro`` and copied into an in-memory
database with the sqlite backup API (a consistent snapshot even while a crawl is writing). All
derivation runs against that copy. When the backend's link step has not run yet (no rows in
``links``), the backend's own ``pipeline.link_all`` is run on the in-memory copy so the page can
show linked tenders, events and cost figures now; the output says so (``linking.mode =
"provisional"``). Nothing is ever written to data/tracker.db.

Public mode (always used for the HTML; ``public_bundle``): the page embeds only what it renders.
Project matching internals (aliases, regex patterns, conflict terms, queries, notes), the LLM usage
block (model ids, token counts), archive paths (``saved_copy``), raw source-probe text and export
warnings are left out. The JSON files keep full detail.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import statistics
import sys
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, func, inspect, select
from sqlalchemy.pool import StaticPool

from . import config, db, tender_class
from .costs import rupees
from .dates import day, days_between, precision, to_date

CONTRACT_VERSION = "1.2"

# Lifecycle order of the contract. The backend calls the 6th stage "concession"; the contract key is
# "appointed_date". Labels come from the backend (extract.STAGES) where it has them.
STAGE_KEYS = ["concept_dpr", "sanction", "land_clearances", "tender", "award", "appointed_date",
              "construction", "completion"]
STAGE_ALIAS = {"concession": "appointed_date"}
DEFAULT_LABELS = {
    "concept_dpr": "Concept / DPR", "sanction": "Sanction / approval",
    "land_clearances": "Land acquisition & clearances", "tender": "Tender",
    "award": "Award / LoA", "appointed_date": "Concession / Appointed Date",
    "construction": "Construction", "completion": "Completion / COD",
}
STAGE_STATUSES = ("done", "in_progress", "not_started", "unknown")
DATE_KINDS = ("planned", "actual", "reported")
SOURCE_ORDER = [
    ("cppp", "CPPP eTenders (NHAI)"), ("pib", "PIB press releases"), ("sansad", "Parliament Q&A"),
    ("news", "News (Bing RSS)"), ("nhai", "nhai.gov.in"), ("egazette", "eGazette (NH Act 3A/3D)"),
    ("mospi", "MoSPI PAIMANA"), ("bse", "BSE filings"), ("cag", "CAG audit reports"),
]
SOURCE_STATUS_MAP = {"works": "works", "ok": "works", "partial": "partial", "gated": "gated", "blocked": "blocked",
                     "skipped": "skipped", "unreachable": "failed", "error": "failed", "failed": "failed"}
SOURCE_STATUSES = ("works", "partial", "gated", "blocked", "skipped", "failed", "not_checked")
COST_KINDS = ("dpr_estimate", "sanctioned", "tender_estimate", "emd_derived_estimate", "awarded_bid", "revised",
              "anticipated", "final", "land_compensation", "balance_work", "unspecified")
LINEAGE = [("dpr_estimate", "DPR estimate"), ("sanctioned", "Sanctioned"), ("tender_estimate", "Tender estimate"),
           ("awarded_bid", "Award"), ("revised", "Revised"), ("anticipated", "Anticipated"), ("final", "Final")]
MODES = tender_class.MODES  # EPC HAM BOT DBFOT TOT consultancy other
KINDS = tender_class.KINDS
EXT_BASES = ("history", "none_listed", "diff", "detail_titles", None)
KIND_LABEL = {"civil_works": "civil works", "consultancy": "consultancy", "fee_plaza": "fee plaza",
              "maintenance": "maintenance", "other": "other"}
CPPP_URL = "https://etenders.gov.in/eprocure/app?page=FrontEndTendersByOrganisation&service=page"

REPO_ROOT = config.REPO_ROOT
TEMPLATE = REPO_ROOT / "web" / "template.html"
DEFAULT_HTML = REPO_ROOT / "web" / "dist" / "tracker.html"


# ---------------------------------------------------------------------------
# snapshot
# ---------------------------------------------------------------------------

def _sqlite_path(url: str) -> Path | None:
    if not url.startswith("sqlite:///"):
        return None
    return Path(url[len("sqlite:///"):].split("?")[0])


def snapshot_engine(db_path: Path | None):
    """In-memory copy of the DB (read-only open + backup API). Missing tables are created in the copy."""
    mem = sqlite3.connect(":memory:", check_same_thread=False)
    if db_path is not None and db_path.exists():
        src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=120)
        try:
            src.backup(mem)
        finally:
            src.close()
    eng = create_engine("sqlite://", creator=lambda: mem, poolclass=StaticPool, future=True)
    db.metadata.create_all(eng)  # e.g. a `costs` table the file does not have yet: created in memory only
    return eng


def _count(conn, table) -> int:
    return conn.execute(select(func.count()).select_from(table)).scalar() or 0


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# month-precision 'YYYY-MM' dates are handled by dates.to_date (a PreciseDate that keeps its precision)
_days = days_between


def _division(org_chain: str | None, org: str | None) -> str:
    parts = [p.strip() for p in (org_chain or "").split("||") if p.strip()]
    if len(parts) >= 2:
        return " / ".join(p.replace(" - NHAI", "") for p in parts[1:])
    return org or ""


_ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}


def _roman(s: str) -> int | None:
    s = s.lower()
    if not s or any(ch not in _ROMAN for ch in s):
        return None
    total, prev = 0, 0
    for ch in reversed(s):
        v = _ROMAN[ch]
        total = total - v if v < prev else total + v
        prev = max(prev, v)
    return total


_CORR_NO = re.compile(r"(?:corrigendum|corr\.?|addendum|amendment)[\s\-_.]*(?:no\.?\s*)?([ivxlc]+|\d{1,3})\b", re.I)


def corrigendum_number(title: str | None) -> int | None:
    m = _CORR_NO.search(title or "")
    if not m:
        return None
    g = m.group(1)
    return int(g) if g.isdigit() else _roman(g)


def tender_mode(title: str | None) -> str:
    """Mode words in a title (backend tender_class.contract_mode)."""
    return tender_class.contract_mode(title)


def tender_kind(title: str | None, detail: dict) -> str:
    """Coarse kind (backend tender_class.tender_kind): consultancy wording wins over the works it describes."""
    return tender_class.tender_kind(title, detail)


BALANCE_RE = re.compile(r"balance works?|risk (?:and|&) cost|at (?:the )?risk|terminated contract", re.I)
RETENDER_RE = re.compile(r"re-?tender|re-?invit|\b2nd call\b|\bsecond call\b|\b3rd call\b|\bthird call\b|re-?bid", re.I)


_NUM = r"(\d{1,4}(?:\.\d{1,3})?)(?!\d)"
# stated lengths, strongest first: an explicit total beats a design length beats a plain "length"
_STATED = [
    ("total", re.compile(r"\b(?:total\s+(?:tentative\s+)?length|tl)\b\s*(?:of\s*)?[:=(\-–]?\s*(?:approx\.?\s*)?" + _NUM + r"\s*km", re.I)),
    ("design", re.compile(r"\b(?:design\s+l(?:ength)?|dl)\b\s*(?:of\s*)?[:=(\-–]?\s*(?:approx\.?\s*)?" + _NUM + r"\s*km", re.I)),
    ("length", re.compile(r"\b(?:project\s+)?(?:length|lgth)\s*(?:of\s*)?[:=(\-–]?\s*(?:approx\.?\s*)?" + _NUM + r"\s*km", re.I)),
    ("L", re.compile(r"(?<![A-Za-z0-9])L\s*[:=]?\s*" + _NUM + r"\s*km", re.I if False else 0)),
    ("paren", re.compile(r"\(\s*" + _NUM + r"\s*km\s*\)", re.I)),
    ("stretch", re.compile(_NUM + r"\s*km\s+(?:long\s+)?(?:stretch|length)\b", re.I)),
]
# a chainage point: "Km 12.300", "km12.300", "Ch. 0.000", "Design Ch. Km. 83.000", "km 0/000", "km 254 000"
_CH = r"(\d{1,4}(?:[./]\d{1,4}|\s\d{3}(?!\d))?)(?![\d/])"
_POINT = re.compile(r"(?:\bkm|\bch(?:ainage)?)(?![a-z])\.?\s*(?:km(?![a-z])\.?\s*)?[:.]?\s*" + _CH, re.I)
_TO_POINT = re.compile(r"\b(?:to|till|upto)\s+(?:design\s+)?(\d{1,4}[./]\d{1,4})(?![\d/])", re.I)
_CONNECT = re.compile(r"\bto\b|\btill\b|\bupto\b|[-–]", re.I)
_MULTI = re.compile(r"\bspurs?\b|\bpackages\b|\bpkgs\b|\bsections\b|\bstretches\b|\bexcluding\b|\bexcept\b|"
                    r"\bpatches\b", re.I)
_SPOTS = re.compile(r"\blocations?\b|\b\d+\s*nos?\b\.?|black\s*spots?|\bat\s+\d+\s+places\b", re.I)
_STRUCTURE = re.compile(r"tunnel|elevated|bridge|viaduct|flyover", re.I)
MAX_PLAUSIBLE_CR_PER_KM = 300


def title_length_km(title: str | None) -> tuple[float | None, str | None, str | None]:
    """(km, basis, note) from a tender title. basis is 'stated length' or 'chainage range'; note says why there
    is no usable length. A stated length ("Total Length", "TL", "DL", "L xx km", "length xx km") wins. A chainage
    range is used only when the title gives exactly one section (or the same section in two chainage systems):
    several sections, packages, spurs, exclusions or separate locations leave the length unclear."""
    t = title or ""
    for _, pat in _STATED:
        vals = []
        for m in pat.finditer(t):
            v = float(m.group(1))
            if 0.2 <= v <= 1500 and v not in vals:
                vals.append(v)
        if len(vals) == 1:
            return vals[0], "stated length", None
        if len(vals) > 1:
            return None, None, "length unclear: the title states several lengths"
    found = {}
    for kind, pat in (("ch", _POINT), ("to", _TO_POINT)):
        for m in pat.finditer(t):
            found.setdefault(m.start(1), (m.end(1), float(re.sub(r"[/\s]", ".", m.group(1))), kind))
    marks = sorted((a, b, v, k) for a, (b, v, k) in found.items())
    pts = [v for _, _, v, _ in marks]
    if len(pts) < 2:
        return None, None, "no length in the title"
    if _MULTI.search(t):
        return None, None, "length unclear: the title lists several sections, packages or spurs"
    if _SPOTS.search(t):
        return None, None, "length unclear: the works are at separate locations"
    if len(pts) % 2:
        return None, None, "length unclear: the title lists several sections, packages or spurs"
    # each pair must read as a range ("Km 10 to Km 20", "Km 10-20"), not two separate points ("at Km 10 and at Km 20")
    for (_, e0, _, k0), (s1, _, _, _) in zip(marks[::2], marks[1::2]):
        if k0 != "ch":  # a range starts at a marked chainage ("Km 10 to 20"), not at a bare "to 117.700"
            return None, None, "length unclear: the title lists several sections, packages or spurs"
        if not _CONNECT.search(t[e0:s1]):
            return None, None, "length unclear: the works are at separate locations"
    spans = [round(abs(b - a), 3) for a, b in zip(pts[::2], pts[1::2])]
    if any(abs(x - spans[0]) > 0.05 for x in spans):
        return None, None, "length unclear: the title lists several sections, packages or spurs"
    if not 0.5 <= spans[0] <= 600:
        return None, None, "length unclear"
    return spans[0], "chainage range", None


def per_km(title: str | None, amount_inr: float | None) -> tuple[float | None, str | None, float | None, str | None]:
    """(length_km, length_basis, cr_per_km, note). Blank (None + note) rather than a wrong number: no clear length,
    or above ₹300 cr/km without a tunnel, elevated section or bridge in the title."""
    km, basis, note = title_length_km(title)
    if not amount_inr or not km:
        return km, basis, None, note
    v = round(amount_inr / 1e7 / km, 2)
    if v > MAX_PLAUSIBLE_CR_PER_KM and not _STRUCTURE.search(title or ""):
        return km, basis, None, (f"₹{v:,.0f} cr/km is implausible without a tunnel, elevated section or bridge in "
                                 "the title; the length probably covers only part of the work")
    return km, basis, v, None


def _clean(v: Any) -> Any:
    """JSON-safe: drop sets, convert tuples, leave everything else."""
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_clean(x) for x in v]
    if isinstance(v, float) and v != v:  # NaN
        return None
    return v


# ---------------------------------------------------------------------------
# tenders (all crawled)
# ---------------------------------------------------------------------------

def _corrigenda_by_tender(conn) -> dict[str, list]:
    out: dict[str, list] = {}
    for c in conn.execute(select(db.corrigenda)).fetchall():
        out.setdefault(c.tender_id, []).append(c)
    return out


def _diff_extensions(conn) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    q = select(db.events.c.item_id, db.events.c.data, db.events.c.extractor, db.events.c.event_type).where(
        db.events.c.item_type == "tender", db.events.c.event_type == "bid_due_extended")
    for r in conn.execute(q).fetchall():
        d = db.loads(r.data, {}) or {}
        out.setdefault(r.item_id, []).append({"extractor": r.extractor, **d})
    return out


def _cost_rows_by_item(conn) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    try:
        rows = conn.execute(select(db.costs).where(db.costs.c.item_type == "tender")).mappings().all()
    except Exception:  # noqa: BLE001
        return out
    for r in rows:
        d = dict(r)
        d["data"] = db.loads(d.get("data"), {}) or {}
        out.setdefault(d["item_id"], []).append(d)
    return out


def _date_history(corrs: list) -> tuple[str | None, list[dict]]:
    """(original due, chain of date changes) from a tender's 'Date' corrigendum history."""
    rows = sorted([c for c in corrs if c.corr_type == "Date"], key=lambda c: c.corr_no)
    original, prev, chain = None, None, []
    for c in rows:
        cd = db.loads(c.critical_dates, {}) or {}
        due = cd.get("bid_submission_end_at")
        if c.corr_no == 0:
            original = prev = due
            continue
        chain.append({"corr_no": c.corr_no, "title": c.title, "description": c.description,
                      "published_at": c.published_at, "doc_name": c.doc_name, "old_due": prev, "new_due": due,
                      "delta_days": _days(due, prev) if due and prev else None,
                      "opening_at": cd.get("bid_opening_at")})
        prev = due
    return original, chain


def est_cost(detail: dict, cost_rows: list[dict], emd_cal: dict, org: str | None, title: str | None) -> dict:
    """Estimated cost of a tender. Prefers the backend's costs rows; falls back to the CPPP Tender Value,
    then to EMD ÷ a ratio calibrated on this crawl (never a fixed 2%)."""
    for kind in ("tender_estimate", "balance_work", "emd_derived_estimate"):
        for c in cost_rows:
            if c.get("amount_inr") and (c["cost_kind"] == kind):
                derived = c["cost_kind"] == "emd_derived_estimate" or (c["data"] or {}).get("estimate_kind") == "emd_derived_estimate"
                return {"amount_inr": rupees(c["amount_inr"]),
                        "basis": "emd_derived" if derived else "tender_value",
                        "is_estimate": bool(derived),
                        "emd_ratio": (c["data"] or {}).get("ratio_used"),
                        "calibration_n": (c["data"] or {}).get("calibration_n"),
                        "note": c.get("evidence") or c.get("scope_note"),
                        "from": "backend costs table"}
    tv, emd = detail.get("tender_value"), detail.get("emd")
    if tv and tv > 0:
        return {"amount_inr": rupees(tv), "basis": "tender_value", "is_estimate": False, "emd_ratio": None,
                "calibration_n": None, "note": "CPPP 'Tender Value' published with the NIT", "from": "tender detail"}
    if emd and emd > 0:
        from .costs import tender_mode as calibration_mode
        mode = calibration_mode(title, detail.get("form_of_contract"))
        cal = emd_cal.get((org or "", mode)) or emd_cal.get((org or "", "*"))
        if cal and cal["n"] >= 3:
            return {"amount_inr": rupees(float(emd) / cal["ratio"]), "basis": "emd_derived", "is_estimate": True,
                    "emd_ratio": round(cal["ratio"], 5), "calibration_n": cal["n"],
                    "note": (f"EMD ₹{emd:,.0f} ÷ median EMD/value ratio {cal['ratio']:.2%} of {cal['n']} tenders that "
                             f"publish both; Tender Value not published"), "from": "export calibration"}
    return {"amount_inr": None, "basis": None, "is_estimate": None, "emd_ratio": None, "calibration_n": None,
            "note": "Tender Value not published and EMD is nil", "from": None}


def _calibrate(conn) -> dict:
    """Median EMD/value per (org, calibration mode) from tenders publishing both (fallback when costs is empty).
    Same grouping as the backend's costs.calibrate_emd."""
    from .costs import tender_mode as calibration_mode
    groups: dict[tuple, list[float]] = {}
    for t in conn.execute(select(db.tenders.c.org, db.tenders.c.title, db.tenders.c.detail)).fetchall():
        d = db.loads(t.detail, {}) or {}
        v, e = d.get("tender_value"), d.get("emd")
        if not v or not e or v <= 0 or e <= 0 or not (0.0005 <= e / v <= 0.2):
            continue
        for key in ((t.org or "", calibration_mode(t.title, d.get("form_of_contract"))), (t.org or "", "*")):
            groups.setdefault(key, []).append(e / v)
    return {k: {"ratio": statistics.median(v), "n": len(v)} for k, v in groups.items()}


def build_tender_rows(conn, linked: dict[str, str], project_modes: dict[str, str] | None = None) -> list[dict]:
    """One row per crawled tender. Extension counts and slip are exact where CPPP's corrigendum history is held
    (`extensions_basis` "history"), or where the detail page lists no date corrigendum at all ("none_listed": 0).
    Only when a listed date corrigendum's history could not be fetched does the count fall back to the number in
    the corrigendum title ("detail_titles", shown as "~n")."""
    corr = _corrigenda_by_tender(conn)
    diffs = _diff_extensions(conn)
    costs = _cost_rows_by_item(conn)
    cal = _calibrate(conn)
    project_modes = project_modes or {}
    rows = []
    for t in conn.execute(select(db.tenders)).fetchall():
        # analyst scope: NHAI on CPPP (as before) plus any tender linked to a tracker project; the other GePNIC
        # portals' tenders go to the citizen tender files (tender_export.py)
        if not (t.source == "cppp" and t.org == "National Highways Authority of India") and t.tender_id not in linked:
            continue
        d = db.loads(t.detail, {}) or {}
        current = d.get("bid_submission_end_at") or t.closing_at
        original, chain = _date_history(corr.get(t.tender_id, []))
        ext, basis, slipped, corr_seen, steps = None, None, None, None, []
        date_corr = [c for c in (d.get("corrigenda") or []) if (c.get("type") or "").lower() == "date"]
        if original is not None or chain:
            steps = [c["delta_days"] for c in chain if (c["delta_days"] or 0) > 0]
            ext = len(steps)  # an extension moves the deadline later
            basis = "history"
            slipped = _days(current, original) if original else None
        elif diffs.get(t.tender_id):
            dd = diffs[t.tender_id]
            olds = sorted(x.get("old") for x in dd if x.get("old"))
            original = olds[0] if olds else None
            ext = len(dd)
            basis = "diff"
            slipped = _days(current, original) if original else None
        elif t.detail and not date_corr:
            # the detail page lists no date corrigendum, so none was issued: the deadline is the one first published
            ext, basis, slipped, original = 0, "none_listed", 0, current
        if date_corr:
            nums = [n for n in (corrigendum_number(c.get("title")) for c in date_corr) if n]
            corr_seen = max(nums) if nums else len(date_corr)
            if ext is None:
                basis = "detail_titles"
        cost = est_cost(d, costs.get(t.tender_id, []), cal, t.org, t.title)
        tc = tender_class.classify(t.title, d, project_mode_hint=project_modes.get(linked.get(t.tender_id) or ""))
        kind = tc["kind"]
        length = length_basis = cr_per_km = cr_note = None
        if kind in ("civil_works", "maintenance"):
            length, length_basis, cr_per_km, cr_note = per_km(t.title, cost["amount_inr"])
        m = re.search(r"_(\d+)$", t.tender_id)
        retender = bool((m and int(m.group(1)) > 1) or RETENDER_RE.search(t.title or ""))
        rows.append({
            "id": t.tender_id,
            "ref": t.ref_no,
            "title": t.title,
            "org": t.org,
            "division": _division(t.org_chain, t.org),
            "status": t.status,
            "published": t.published_at,
            "original_close": original,
            "current_close": current,
            "opening": d.get("bid_opening_at") or t.opening_at,
            "extensions": ext,
            "corrigenda_seen": corr_seen,
            "extensions_basis": basis,
            "date_corrigenda": len(chain) if basis == "history" else (corr_seen if date_corr else 0),
            "days_slipped": slipped,
            "window_days": _days(current, t.published_at),
            "emd_inr": d.get("emd"),
            "est_cost_inr": cost["amount_inr"],
            "est_cost_basis": cost["basis"],
            "est_cost_estimate": cost["is_estimate"],
            "emd_ratio": cost["emd_ratio"],
            "est_cost_note": cost["note"],
            "length_km": length,
            "length_basis": length_basis,
            "cr_per_km": cr_per_km,
            "cr_per_km_note": cr_note,
            "period_days": d.get("period_days"),
            "mode": tc["mode"],
            "project_mode": tc["project_mode"],
            "mode_label": tc["mode_label"],
            "kind": kind,
            "balance_work": bool(BALANCE_RE.search(t.title or "")),
            "retender": retender,
            "project": linked.get(t.tender_id),
            "first_seen": t.first_seen_at,
            "url": CPPP_URL,
            "_steps": steps,  # per-extension days (totals only; not exported)
        })
    rows.sort(key=lambda r: r["published"] or "", reverse=True)
    return rows


def tender_totals(rows: list[dict]) -> dict:
    windows = sorted(r["window_days"] for r in rows if r["window_days"] is not None)
    by_kind: dict[str, list[int]] = {}
    for r in rows:
        if r["window_days"] is not None:
            by_kind.setdefault(r["kind"], []).append(r["window_days"])

    def q(v: list[int], p: float) -> int | None:
        if not v:
            return None
        v = sorted(v)
        return v[min(len(v) - 1, int(round(p * (len(v) - 1))))]

    live = [r for r in rows if r["status"] == "live"]
    extended = [r for r in live if r["extensions_basis"] in ("history", "diff") and (r["extensions"] or 0) > 0]
    slips = [r["days_slipped"] for r in extended if r["days_slipped"] is not None]
    steps = [d for r in extended for d in r.get("_steps", [])]
    return {
        "count": len(rows),
        "live": len(live),
        "with_date_corrigenda": sum(1 for r in rows if r["corrigenda_seen"] or r["extensions"] or r.get("date_corrigenda")),
        "with_full_history": sum(1 for r in rows if r["extensions_basis"] == "history"),
        # slip watch, verified: from each tender's CPPP corrigendum history (or a crawl diff)
        "extended": len(extended),
        "extended_unverified": sum(1 for r in live if r["extensions_basis"] == "detail_titles"),
        "extensions_verified_for": sum(1 for r in live if r["extensions_basis"] in ("history", "diff", "none_listed")),
        "extension_count_total": sum(r["extensions"] for r in extended),
        "days_slipped_median": statistics.median(slips) if slips else None,
        "days_slipped_p75": q(slips, 0.75),
        "days_slipped_max": max(slips) if slips else None,
        "extension_step_median": statistics.median(steps) if steps else None,
        "balance_work": sum(1 for r in rows if r["balance_work"]),
        "retender": sum(1 for r in rows if r["retender"]),
        "with_est_cost": sum(1 for r in rows if r["est_cost_inr"]),
        "est_cost_estimated": sum(1 for r in rows if r["est_cost_estimate"]),
        "est_cost_total_inr": rupees(sum(r["est_cost_inr"] or 0 for r in rows)),
        "window_days": {"median": q(windows, 0.5), "p25": q(windows, 0.25), "p75": q(windows, 0.75),
                        "p90": q(windows, 0.9), "max": windows[-1] if windows else None},
        "window_median_by_kind": {k: q(v, 0.5) for k, v in sorted(by_kind.items())},
        "by_mode": {m: sum(1 for r in rows if r["mode"] == m) for m in MODES},
        "by_kind": {k: sum(1 for r in rows if r["kind"] == k) for k in KINDS},
    }


def slip_watch(rows: list[dict], limit: int = 15) -> list[dict]:
    """Live tenders whose bid deadline was extended (verified from the corrigendum history; or, where that history
    could not be fetched, a date corrigendum on the CPPP page), longest bid window first."""
    cands = [r for r in rows if r["status"] == "live" and r["window_days"] is not None and
             ((r["extensions"] or 0) > 0 or (r["extensions_basis"] == "detail_titles" and r["corrigenda_seen"]))]
    cands.sort(key=lambda r: (-(r["window_days"] or 0), -(r["days_slipped"] or 0)))
    return [{"id": r["id"], "rank": i + 1, "window_days": r["window_days"], "extensions": r["extensions"],
             "corrigenda_seen": r["corrigenda_seen"], "extensions_basis": r["extensions_basis"],
             "days_slipped": r["days_slipped"], "project": r["project"]} for i, r in enumerate(cands[:limit])]


# ---------------------------------------------------------------------------
# project
# ---------------------------------------------------------------------------

def _stage_labels() -> dict[str, str]:
    labels = dict(DEFAULT_LABELS)
    try:
        from .extract import STAGES
        for k, label in STAGES:
            labels[STAGE_ALIAS.get(k, k)] = label
    except Exception:  # noqa: BLE001
        pass
    labels["tender"] = "Tender"  # the backend label lists its sub-steps; the page shows them per tender
    return labels


# Routine tender bookkeeping: shown under "All events", not under "Key milestones". A tender's run of deadline
# extensions is summarised in one milestone row instead (extension_summaries).
ROUTINE_EVENTS = {"bid_due_current", "bid_opening_current", "bid_validity_end", "prebid_meeting", "bid_due_original",
                  "bid_due_extended", "bid_due_advanced", "corrigendum", "corrigendum_listed", "period_of_work",
                  "bid_opening_moved", "emd_revised"}


def is_milestone(e: dict) -> bool:
    """Key milestones: sanction/approval, award, cost figures, Parliament / PIB / news / NHAI items, a tender's
    publication, delisting and value revisions. Not the routine bid-validity, bid-opening and submission rows."""
    if e.get("event_type") in ROUTINE_EVENTS:
        return False
    if e.get("item_type") == "document":
        return True
    return e.get("stage") in ("sanction", "award", "concession", "appointed_date", "construction", "completion") \
        or e.get("event_type") in ("nit_published", "tender_delisted", "tender_value_revised")


def _event(e: dict) -> dict:
    data = e.get("data") or {}
    extra = {k: data[k] for k in ("old", "new", "delta_days", "corr_no", "corr_type", "amounts", "stated_on",
                                  "quote_verified") if k in data}
    return {
        "id": e["id"],
        "stage": STAGE_ALIAS.get(e["stage"], e["stage"]),
        "event_type": e["event_type"],
        "date": e.get("event_date"),
        "date_precision": precision(e.get("event_date")),
        "date_kind": e["date_kind"],
        "title": e["title"],
        "source": e["source"],
        "source_url": e.get("source_url"),
        "deep_link": e["source"] != "cppp",
        "evidence": e.get("evidence"),
        "confidence": e.get("confidence"),
        "linked_by": e.get("linked_by"),
        "extractor": e.get("extractor"),
        "item_type": e.get("item_type"),
        "item_id": e.get("item_id"),
        "item_label": e.get("item_label"),
        "saved_copy": e.get("snapshot"),
        "superseded": bool(e.get("superseded")),
        "derived": bool(data.get("derived")),
        "duplicates": data.get("duplicates", 0),
        "milestone": is_milestone(e),
        "extra": extra,
    }


def extension_summaries(linked: list[dict], events: list[dict]) -> list[dict]:
    """One event-shaped milestone row per linked tender whose bid deadline was extended (its whole history)."""
    out = []
    for t in linked:
        ext = [c for c in t["corrigenda"] if (c.get("delta_days") or 0) > 0]
        if not ext:
            continue
        last = max(ext, key=lambda c: c.get("published_at") or "")
        label = t.get("kind_label") or KIND_LABEL.get(t.get("kind"), "tender")
        n = len(ext)
        title = (f"Bid deadline for the {label} tender extended {n} {'time' if n == 1 else 'times'}: "
                 f"{_fd(t['original_closing'])} → {_fd(t['current_closing'])}"
                 + (f" ({t['days_slipped']:+d} days)" if t.get("days_slipped") is not None else ""))
        ids = [e["id"] for e in events if e["item_id"] == t["tender_id"] and e["event_type"] == "bid_due_extended"]
        out.append({
            "id": f"extension-summary:{t['tender_id']}", "stage": "tender", "event_type": "extension_summary",
            "date": last.get("published_at"), "date_precision": precision(last.get("published_at")),
            "date_kind": "actual", "title": title, "source": "cppp", "source_url": CPPP_URL, "deep_link": False,
            "evidence": "; ".join(f"{c.get('title') or 'Corrigendum ' + str(c.get('corr_no'))} "
                                  f"({_fd(c.get('published_at'))}): {_fd(c.get('old_due'))} → {_fd(c.get('new_due'))}"
                                  for c in ext),
            "confidence": 0.98, "linked_by": "rule", "extractor": "corrigendum", "item_type": "tender",
            "item_id": t["tender_id"], "item_label": t["tender_id"], "superseded": False, "derived": False,
            "duplicates": 0, "milestone": True, "summary_of": ids,
            "extra": {"extensions": n, "days_slipped": t.get("days_slipped")},
        })
    return out


def _fd(v: str | None) -> str:
    d = to_date(v)
    if d is None:
        return "—"
    return d.strftime("%b-%Y") if d.precision == "month" else d.strftime("%d-%b-%Y")


_DUR = re.compile(r"(\d{2,5})\s*days", re.I)


def build_stages(tl_stages: list[dict], today: date) -> tuple[list[dict], dict]:
    labels = _stage_labels()
    by_key: dict[str, dict] = {k: {"events": [], "backend_status": None} for k in STAGE_KEYS}
    for st in tl_stages:
        k = STAGE_ALIAS.get(st["key"], st["key"])
        if k not in by_key:
            by_key[k] = {"events": [], "backend_status": None}
        by_key[k]["events"].extend(st["events"])
        by_key[k]["backend_status"] = st.get("status")

    def actual_events(evs):
        return [e for e in evs if e["date_kind"] in ("actual", "reported") and not (e.get("data") or {}).get("derived")]

    has_actual = [bool(actual_events(by_key[k]["events"])) for k in STAGE_KEYS]
    last_actual = max((i for i, h in enumerate(has_actual) if h), default=None)
    any_events = any(by_key[k]["events"] for k in STAGE_KEYS)

    out, prev_planned_end = [], None
    construction_days = None
    for i, k in enumerate(STAGE_KEYS):
        evs = by_key[k]["events"]
        backend_status = by_key[k]["backend_status"]
        planned = [e for e in evs if e["date_kind"] == "planned" and not e.get("superseded")]
        baseline = [e for e in planned if e["event_type"].endswith("_original") and e.get("event_date")]
        planned_dated = [e for e in planned if e.get("event_date") and e not in baseline]
        actual = actual_events(evs)
        actual_dated = sorted([e for e in actual if e.get("event_date")], key=lambda e: e["event_date"])
        planned_start = min((day(e["event_date"]) for e in planned_dated), default=None, key=lambda v: to_date(v))
        planned_end = max((day(e["event_date"]) for e in planned_dated), default=None, key=lambda v: to_date(v))
        inferred_start = False
        baseline_end = min((day(e["event_date"]) for e in baseline), default=None)
        if k == "tender":
            nits = [day(e["event_date"]) for e in evs if e["event_type"] == "nit_published" and e.get("event_date")]
            if nits:
                planned_start = min(nits)
            closes = [day(e["event_date"]) for e in planned_dated
                      if e["event_type"] in ("bid_due_current", "bid_opening_current")]
            if closes:
                planned_end = max(closes)
        elif planned_end and prev_planned_end and (planned_start == planned_end or k == "award"):
            if prev_planned_end < planned_end:
                planned_start, inferred_start = prev_planned_end, True
        durations = [int(m.group(1)) for e in planned if not e.get("event_date") and k == "construction"
                     for m in [_DUR.search(e["title"] or "")] if m]
        duration = max(durations) if durations else None
        if k == "construction" and duration:
            construction_days = duration

        # status
        note = None
        if k == "tender" and backend_status == "bidding open":
            status, note = "in_progress", "Bidding open on CPPP"
        elif has_actual[i] and last_actual is not None and i < last_actual:
            status = "done"
        elif has_actual[i]:
            status = "done" if k == "completion" else "in_progress"
            if backend_status == "bids closed / delisted":
                note = "Bids closed or tender delisted from CPPP; award not yet visible"
        elif last_actual is not None and i < last_actual:
            status = "unknown"
            note = ("No public record found. Land acquisition often runs in parallel with tendering, so its state "
                    "cannot be inferred." if k == "land_clearances" else
                    "No public record found. A later stage has begun, so this stage was presumably passed.")
        elif not any_events:
            status, note = "unknown", "No records linked to this project yet"
        else:
            status = "not_started"
            note = "Planned dates only" if planned else "Not yet published"
        if k == "land_clearances" and status == "done" and not has_actual[STAGE_KEYS.index("completion")]:
            # activity on record (notifications, tree felling, compensation) never proves acquisition is complete
            status, note = "in_progress", "Activity on record; completion of land acquisition is not on record"

        def first_date(evs_):
            """Earliest date, preferring day precision over a month-only date in the same month."""
            ds = sorted({e["event_date"] for e in evs_ if e.get("event_date")}, key=lambda v: (to_date(v), len(v) < 10))
            if not ds:
                return None
            best = ds[0]
            if precision(best) == "month":
                same = [v for v in ds if v[:7] == best[:7] and precision(v) != "month"]
                best = same[0] if same else best
            return day(best)

        official = [e for e in actual if e["date_kind"] == "actual"]
        reported = [e for e in actual if e["date_kind"] == "reported"]
        actual_start = first_date(official) or first_date(reported)
        last = max((day(e["event_date"]) for e in actual_dated), default=None, key=lambda v: to_date(v))
        actual_end = last if status == "done" else None
        out.append({
            "key": k, "label": labels.get(k, k), "status": status, "status_note": note,
            "backend_status": backend_status,
            "planned_start": planned_start, "planned_end": planned_end, "planned_start_inferred": inferred_start,
            "baseline_end": baseline_end, "actual_start": actual_start, "actual_end": actual_end,
            "actual_start_kind": ("actual" if first_date(official) else "reported") if actual_start else None,
            "first_reported": first_date(reported),
            "planned_duration_days": duration,
            "overdue": bool(planned_end and to_date(planned_end) < today and status in ("not_started", "unknown")),
            "evidence_event_ids": [e["id"] for e in evs],
            "event_count": len(evs),
        })
        if planned_end:
            prev_planned_end = planned_end
    return out, {"construction_days": construction_days}


def completion_view(stages: list[dict], events: list[dict], tenders: list[dict], extra: dict,
                    today: date) -> dict:
    """Planned vs latest-known completion, delay, and a floor when neither is published."""
    comp = [e for e in events if e["stage"] == "completion" and e["date"] and e["date_kind"] == "planned"
            and not e["superseded"]]
    comp.sort(key=lambda e: ((e["extra"].get("stated_on") or e["date"] or ""), e["date"]))
    planned = latest = None
    if comp:
        first, last = comp[0], comp[-1]
        planned = {"date": day(first["date"]), "basis": first["title"], "event_id": first["id"]}
        latest = {"date": day(last["date"]), "basis": last["title"], "event_id": last["id"]}
    appointed = next((s for s in stages if s["key"] == "appointed_date"), None)
    days_ = extra.get("construction_days")
    if planned is None and appointed and days_ and (appointed["actual_start"] or appointed["planned_end"]):
        base = appointed["actual_start"] or appointed["planned_end"]
        planned = {"date": to_date(base).shifted(days_).iso(),  # keeps month precision of a month-only base
                   "basis": f"Appointed Date {base} + {days_}-day construction period", "event_id": None}
    delay = _days(latest["date"], planned["date"]) if planned and latest and latest is not planned else None
    if planned and latest and latest["event_id"] == planned["event_id"]:
        latest = None
    floor = None
    if planned is None and days_:
        works = [t for t in tenders if t["kind"] == "civil_works" and t["current_closing"]]
        anchor = max([to_date(t["current_closing"]) for t in works] + [today])
        floor = {"date": (anchor + timedelta(days=days_)).isoformat(),
                 "basis": (f"No completion date published. Floor = {'civil-works bid due date' if works else 'today'} "
                           f"{anchor.isoformat()} + {days_}-day construction period, as if award and Appointed Date "
                           f"happened that day. Real completion will be later.")}
    note = None
    if delay is None:
        note = ("No completion target is published yet, so delay cannot be computed." if planned is None else
                "Only one completion target is on record; delay needs a later restated date.")
    return {"planned": planned, "latest_known": latest, "delay_days": delay, "delay_note": note, "floor": floor}


def _cost(c: dict) -> dict:
    from .costs import is_related_contract
    data = c.get("data") or {}
    est = c["cost_kind"] == "emd_derived_estimate" or data.get("estimate_kind") == "emd_derived_estimate"
    return {
        "id": c["id"], "cost_kind": c["cost_kind"],
        "amount_inr": rupees(c.get("amount_inr")), "basis": c.get("basis"),
        "as_of_date": c.get("as_of_date"), "incl_gst": c.get("incl_gst"), "scope_km": c.get("scope_km"),
        "scope_note": c.get("scope_note"), "raw_text": c.get("raw_text"), "source": c.get("source"),
        "source_url": c.get("source_url"), "deep_link": c.get("source") != "cppp", "evidence": c.get("evidence"),
        "confidence": c.get("confidence"), "extractor": c.get("extractor"), "linked_by": c.get("linked_by"),
        "item_type": c.get("item_type"), "item_id": c.get("item_id"), "item_label": c.get("item_label"),
        "saved_copy": c.get("snapshot"),
        "is_estimate": bool(est or (c.get("confidence") or 0) < 0.5 and c.get("extractor") == "derived"),
        "emd_ratio": data.get("ratio_used"), "calibration_n": data.get("calibration_n"),
        "related_contract": is_related_contract(c),  # the backend's rule (costs.is_related_contract)
        "copies": [{"source": x.get("source"), "source_url": x.get("source_url")} for x in data.get("copies", [])],
    }


def build_costs(tl: dict, project) -> tuple[list[dict], dict, dict]:
    rows = tl.get("costs") or []
    costs = [_cost(c) for c in rows]
    first_of: dict[tuple, str] = {}
    for c in sorted(costs, key=lambda c: -(c["confidence"] or 0)):
        key = (c["cost_kind"], c["basis"], round(c["amount_inr"] or 0), (c["as_of_date"] or "")[:10], c["scope_note"] or "")
        c["duplicate_of"] = first_of.get(key)
        first_of.setdefault(key, c["id"])
    backend = None
    try:
        from .costs import cost_summary
        backend = cost_summary(rows, project)  # the backend leaves consultancy contract values out itself
    except Exception as exc:  # noqa: BLE001
        backend = {"warnings": [f"backend cost_summary unavailable: {type(exc).__name__}"]}
    km = project.length_km
    sanc = (backend or {}).get("sanctioned")
    latest = (backend or {}).get("latest")
    lvs = (backend or {}).get("latest_vs_sanctioned") or {}
    avt = (backend or {}).get("award_vs_tender") or {}
    comparable = lvs.get("comparable") if (sanc and latest and latest.get("id") != sanc.get("id")) else None
    by_id = {c["id"]: c for c in costs}

    def brief(b):
        if not b:
            return None
        c = by_id.get(b["id"], {})
        return {"id": b["id"], "cost_kind": b["cost_kind"], "basis": b["basis"], "amount_inr": b["amount_inr"],
                "as_of_date": b.get("as_of_date"), "source": b.get("source"), "is_estimate": c.get("is_estimate", False)}

    notes = list((backend or {}).get("warnings") or [])
    for comp in (lvs, avt):
        if comp.get("note") and comp.get("note") not in notes:
            notes.append(f"{comp.get('label')}: {comp['note']}")
    summary = {
        "sanctioned": brief(sanc),
        "latest_known": brief(latest),
        "overrun_inr": lvs.get("delta_inr") if comparable else None,
        "overrun_pct": lvs.get("pct") if comparable else None,
        "bases_comparable": comparable,
        "award_vs_estimate_pct": avt.get("pct") if avt.get("comparable") else None,
        "cost_per_km_inr": round(latest["amount_inr"] / km) if latest and km else None,
        "cost_per_km_basis": (f"{latest['cost_kind']} ÷ {km} km" if latest and km else None),
        "figures": len([c for c in costs if c["amount_inr"]]),
        "indicative": [{"label": x.get("label"), "comparable": False, "indicative": True,
                        "a_cost_id": (x.get("a") or {}).get("id"), "a_amount_inr": (x.get("a") or {}).get("amount_inr"),
                        "b_amount_inr": x.get("b_amount_inr"), "delta_inr": x.get("delta_inr"), "pct": x.get("pct"),
                        "note": x.get("note")} for x in ((backend or {}).get("indicative") or [])],
        "related_contracts": [x.get("id") for x in ((backend or {}).get("related_contracts") or [])],
        "notes": notes,
    }
    # lineage steps for the chart
    steps, prev = [], None
    own = [c for c in costs if not c["related_contract"] and c["amount_inr"] and
           (not c["scope_note"] or str(c["scope_note"]).startswith("per-section") or c["source"] == "cppp")]
    for kind, label in LINEAGE:
        kinds = (kind, "emd_derived_estimate") if kind == "tender_estimate" else (kind,)
        cands = [c for c in own if c["cost_kind"] in kinds and c["basis"] != "land"]
        cands.sort(key=lambda c: (c["cost_kind"] != kind, c["basis"] == "unknown", -(c["confidence"] or 0),
                                  c["as_of_date"] or ""))
        fig = cands[0] if cands else None
        step = {"kind": kind, "label": label, "cost_id": fig["id"] if fig else None,
                "amount_inr": fig["amount_inr"] if fig else None, "basis": fig["basis"] if fig else None,
                "as_of_date": fig["as_of_date"] if fig else None, "is_estimate": fig["is_estimate"] if fig else None,
                "source": fig["source"] if fig else None, "source_url": fig["source_url"] if fig else None,
                "alternatives": len(cands) - 1 if cands else 0,
                "delta_inr": None, "delta_pct": None, "comparable": None, "compare_note": None}
        if fig and prev:
            step["delta_inr"] = round(fig["amount_inr"] - prev["amount_inr"])
            step["delta_pct"] = round((fig["amount_inr"] - prev["amount_inr"]) / prev["amount_inr"] * 100, 1)
            same = fig["basis"] == prev["basis"] and fig["basis"] not in (None, "unknown")
            step["comparable"] = bool(same and not fig["is_estimate"] and not prev["is_estimate"])
            if not same:
                step["compare_note"] = f"Not like-for-like: {prev['basis']} vs {fig['basis']}"
            elif fig["is_estimate"] or prev["is_estimate"]:
                step["compare_note"] = "Not like-for-like: one figure is an estimate"
        if fig:
            step["components"] = [
                {"cost_id": c["id"], "basis": c["basis"], "amount_inr": c["amount_inr"], "cost_kind": c["cost_kind"]}
                for c in {(x["basis"], round(x["amount_inr"])): x for x in own
                          if x["item_id"] == fig["item_id"] and x["id"] != fig["id"] and x["basis"] != fig["basis"]
                          and x["cost_kind"] == fig["cost_kind"]}.values()]
        else:
            step["components"] = []
        steps.append(step)
        if fig:
            prev = fig
    side = {"land_compensation": [c["id"] for c in costs if c["cost_kind"] == "land_compensation"],
            "balance_work": [c["id"] for c in costs if c["cost_kind"] == "balance_work"],
            "related_contracts": [c["id"] for c in costs if c["related_contract"]],
            "other": [c["id"] for c in costs if c["cost_kind"] == "unspecified"]}
    lineage = {"steps": steps, "side": side}
    return costs, summary, lineage


def build_linked_tenders(tl: dict, rows_by_id: dict[str, dict]) -> list[dict]:
    out = []
    for t in tl.get("tenders") or []:
        r = rows_by_id.get(t["tender_id"], {})
        out.append({
            "tender_id": t["tender_id"], "ref_no": t.get("ref_no"), "title": t.get("title"),
            "kind": r.get("kind") or t.get("contract_kind") or "other", "kind_label": t.get("kind"),
            "mode": r.get("mode") or t.get("mode") or tender_mode(t.get("title")),
            "project_mode": r.get("project_mode", t.get("project_mode")),
            "mode_label": r.get("mode_label", t.get("mode_label")),
            "status": t.get("status"), "published_at": t.get("published_at"),
            "original_closing": t.get("original_due"), "current_closing": t.get("current_due"),
            "opening_at": t.get("opening_at"),
            "extensions_count": len(t.get("extensions") or []), "days_slipped": t.get("slip_days"),
            "extensions_basis": r.get("extensions_basis"),
            "corrigenda": [{k: c.get(k) for k in ("corr_no", "title", "description", "published_at", "doc_name",
                                                  "old_due", "new_due", "delta_days")} for c in t.get("chain") or []],
            "other_corrigenda": t.get("other_corrigenda") or [],
            "emd_inr": t.get("emd"), "tender_value_inr": t.get("tender_value"),
            "est_cost": {"amount_inr": r.get("est_cost_inr"), "basis": r.get("est_cost_basis"),
                         "is_estimate": r.get("est_cost_estimate"), "emd_ratio": r.get("emd_ratio"),
                         "note": r.get("est_cost_note")},
            "length_km": r.get("length_km"), "cr_per_km": r.get("cr_per_km"),
            "period_days": t.get("period_days"), "form_of_contract": t.get("form_of_contract"),
            "bid_validity_days": t.get("bid_validity_days"), "first_seen_at": t.get("first_seen_at"),
            "last_seen_at": t.get("last_seen_at"), "balance_work": r.get("balance_work", False),
            "retender": r.get("retender", False), "source_url": CPPP_URL,
            "saved_copy": t.get("snapshot"), "history_saved_copy": t.get("history_snapshot"),
        })
    return out


def _sources(conn) -> list[dict]:
    """Per source: last run status with a short human `reason`, plus the cumulative state (`held`,
    `last_success_at`) from the backend's pipeline.source_overview. `detail` is the raw run text (JSON only)."""
    from .pipeline import source_overview
    rows = {r["source"]: r for r in source_overview(conn)}
    out = []
    for key, label in SOURCE_ORDER:
        out.append(_source_row(key, label, rows.pop(key, None)))
    for key, r in sorted(rows.items()):
        out.append(_source_row(key, key, r))
    return out


def _source_row(key: str, label: str, r: dict | None) -> dict:
    if r is None:
        return {"source": key, "label": label, "status": "not_checked", "raw_status": None, "reason": "not checked yet",
                "detail": "Not checked in a finished crawl yet", "checked_at": None, "held": {},
                "last_success_at": None, "last_run": None, "last_run_new": None}
    counts = (r.get("last_run") or {}).get("counts") or {}
    new = None
    for k in ("new_docs", "new_tenders"):
        if k in counts:
            new = (new or 0) + int(counts[k] or 0)
    return {"source": key, "label": label, "status": SOURCE_STATUS_MAP.get((r["status"] or "").lower(), "failed"),
            "raw_status": r["status"], "reason": r["reason"], "detail": r["detail"], "checked_at": r["checked_at"],
            "held": r["held"], "last_success_at": r["last_success_at"], "last_run": r["last_run"],
            "last_run_new": new}


def _llm_usage(conn) -> dict | None:
    rows = conn.execute(select(db.llm_cache.c.purpose, db.llm_cache.c.model, func.count(),
                               func.sum(db.llm_cache.c.input_tokens), func.sum(db.llm_cache.c.output_tokens))
                        .group_by(db.llm_cache.c.purpose, db.llm_cache.c.model)).fetchall()
    if not rows:
        return None
    items = [{"purpose": p, "model": m, "calls": n, "input_tokens": i or 0, "output_tokens": o or 0}
             for p, m, n, i, o in rows]
    return {"items": items, "calls": sum(x["calls"] for x in items),
            "input_tokens": sum(x["input_tokens"] for x in items),
            "output_tokens": sum(x["output_tokens"] for x in items)}


def _crawl_state(conn) -> dict:
    fin = conn.execute(select(db.runs).where(db.runs.c.command == "crawl", db.runs.c.finished_at.is_not(None))
                       .order_by(db.runs.c.finished_at.desc()).limit(1)).first()
    run = conn.execute(select(db.runs).where(db.runs.c.command == "crawl", db.runs.c.finished_at.is_(None))
                       .order_by(db.runs.c.started_at.desc()).limit(1)).first()
    return {"last_finished_at": fin.finished_at if fin else None,
            "in_progress_since": run.started_at if run else None}


def build_project(eng, p, tender_rows: list[dict], today: date, warnings: list[str]) -> dict:
    from .timeline import build_timeline
    try:
        tl = build_timeline(eng, p.slug)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"{p.slug}: backend build_timeline failed ({type(exc).__name__}: {exc}); "
                        f"project exported without timeline")
        traceback.print_exc(file=sys.stderr)
        tl = {"stages": [], "tenders": [], "review": [], "rejected_count": 0, "accepted_count": 0, "costs": []}
    rows_by_id = {r["id"]: r for r in tender_rows}
    stage_events = [e for st in tl.get("stages", []) for e in st["events"]]
    events = sorted((_event(e) for e in stage_events), key=lambda e: (e["date"] or "9999", e["title"]))
    stages, extra = build_stages(tl.get("stages", []), today)
    linked = build_linked_tenders(tl, rows_by_id)
    costs, cost_summary, lineage = build_costs(tl, p)
    completion = completion_view(stages, events, linked, extra, today)
    exts = sum(t["extensions_count"] for t in linked)
    worst = max(linked, key=lambda t: t["days_slipped"] or 0, default=None)
    current = next((s for s in reversed(stages) if s["status"] in ("in_progress", "done")), None)
    review = [{"item_type": r["item_type"], "item_id": r["item_id"], "score": r["score"], "reasons": r["reasons"],
               "title": r["title"], "source": r["source"], "source_url": r.get("url"), "date": r.get("date"),
               "linked_by": r.get("linked_by"), "note": r.get("note")} for r in tl.get("review", [])]
    cfg = {k: _clean(v) for k, v in p.__dict__.items()}
    return {
        "contract_version": CONTRACT_VERSION,
        "slug": p.slug,
        "project": cfg,
        "current_stage": {"key": current["key"], "label": current["label"], "status": current["status"]}
        if current else None,
        "completion": completion,
        "slip_signals": {"extensions": exts,
                         "worst_tender_extensions": worst["extensions_count"] if worst and worst["days_slipped"] else 0,
                         "worst_tender_kind": (worst.get("kind_label") or worst.get("kind")) if worst and worst["days_slipped"] else None,
                         "retenders": sum(1 for t in linked if t["retender"]),
                         "balance_work": sum(1 for t in linked if t["balance_work"]),
                         "days_slipped": worst["days_slipped"] if worst and worst["days_slipped"] else 0,
                         "worst_tender": worst["tender_id"] if worst and worst["days_slipped"] else None},
        "stages": stages,
        "events": events,
        "extension_summaries": extension_summaries(linked, events),
        "tenders": linked,
        "costs": costs,
        "cost_summary": cost_summary,
        "cost_lineage": lineage,
        "review_queue": review,
        "counts": {"events": len(events), "milestones": sum(1 for e in events if e["milestone"]),
                   "linked_records": tl.get("accepted_count", 0),
                   "tenders": len(linked), "documents": sum(1 for e in events if e["item_type"] == "document"),
                   "review": len(review), "rejected": tl.get("rejected_count", 0), "costs": len(costs)},
        "last_event_at": max((e["date"] for e in events if e["date_kind"] != "planned" and e["date"]), default=None),
    }


def _project_summary(pj: dict) -> dict:
    p = pj["project"]
    return {
        "slug": pj["slug"], "name": p.get("name"), "state": p.get("state"), "agency": p.get("agency"),
        "division": p.get("division"), "mode": p.get("mode"), "length_km": p.get("length_km"),
        "nh_numbers": p.get("nh_numbers") or [],
        "current_stage": pj["current_stage"],
        "stage_track": [{"key": s["key"], "label": s["label"], "status": s["status"]} for s in pj["stages"]],
        "planned_completion": pj["completion"]["planned"],
        "latest_known_completion": pj["completion"]["latest_known"],
        "completion_floor": pj["completion"]["floor"],
        "delay_days": pj["completion"]["delay_days"],
        "delay_note": pj["completion"]["delay_note"],
        "slip_signals": pj["slip_signals"],
        "cost_summary": pj["cost_summary"],
        "last_event_at": pj["last_event_at"],
        "counts": pj["counts"],
    }


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def build(db_path: Path | None = None, today: date | None = None) -> dict:
    today = today or date.today()
    if db_path is None:
        db_path = _sqlite_path(config.DB_URL)
    warnings: list[str] = []
    eng = snapshot_engine(db_path)
    from .config import load_projects
    projects = load_projects()
    with eng.connect() as conn:
        n_links, n_costs = _count(conn, db.links), _count(conn, db.costs)
        counts_db = {"tenders": _count(conn, db.tenders), "corrigenda": _count(conn, db.corrigenda),
                     "events": _count(conn, db.events), "documents": _count(conn, db.documents),
                     "links": n_links, "costs": n_costs}
    linking = {"mode": "backend", "detail": "Links, events and cost figures as recorded by the backend's link step."}
    if n_links == 0 or n_costs == 0:
        try:
            from .pipeline import link_all
            link_all(eng, log=lambda *a, **k: None)
            linking = {"mode": "provisional",
                       "detail": ("The backend's link step has not run on this database yet"
                                  + (" (no links)" if n_links == 0 else " (no cost figures)") +
                                  ". The exporter ran the backend's own rule-based link step on an in-memory copy, "
                                  "so links, events and costs shown here are provisional until the link step runs.")}
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"provisional link step failed: {type(exc).__name__}: {exc}")
            linking = {"mode": "none", "detail": "No links recorded and the provisional link step failed."}
    with eng.connect() as conn:
        linked = {r.item_id: r.project_id for r in conn.execute(
            select(db.links.c.item_id, db.links.c.project_id).where(
                db.links.c.item_type == "tender", db.links.c.status == "accepted")).fetchall()}
        tender_rows = build_tender_rows(conn, linked, {p.slug: p.mode for p in projects})
        sources = _sources(conn)
        llm = _llm_usage(conn)
        crawl = _crawl_state(conn)
        try:
            from .costs import calibrate_emd
            cal = calibrate_emd(eng)
            emd_calibration = [{"org": k[0], "mode": k[1], "ratio": round(v["ratio"], 5), "n": v["n"]}
                               for k, v in sorted(cal.items(), key=lambda kv: -kv[1]["n"]) if v["n"] >= 3 and "|" not in k[0]][:20]
        except Exception:  # noqa: BLE001
            emd_calibration = [{"org": k[0], "mode": k[1], "ratio": round(v["ratio"], 5), "n": v["n"]}
                               for k, v in sorted(_calibrate(conn).items(), key=lambda kv: -kv[1]["n"]) if v["n"] >= 3][:20]
    project_files = {}
    for p in projects:
        pj = build_project(eng, p, tender_rows, today, warnings)
        pj["sources"] = sources
        pj["llm_usage"] = llm
        pj["linking"] = linking
        project_files[p.slug] = pj
    generated = _iso_now()
    totals = tender_totals(tender_rows)
    totals["emd_calibration"] = emd_calibration
    for r in tender_rows:
        r.pop("_steps", None)
    index = {
        "contract_version": CONTRACT_VERSION,
        "generated_at": generated,
        "today": today.isoformat(),
        "crawl": crawl,
        "db_counts": counts_db,
        "linking": linking,
        "sources": sources,
        "projects": [_project_summary(pj) for pj in project_files.values()],
        "tender_totals": totals,
        "slip_watch": slip_watch(tender_rows),
        "warnings": warnings,
    }
    tenders = {"contract_version": CONTRACT_VERSION, "generated_at": generated, "count": len(tender_rows),
               "rows": tender_rows}
    return {"index": index, "projects": project_files, "tenders": tenders}


def _dump(obj: Any) -> str:
    return json.dumps(_clean(obj), ensure_ascii=False, indent=1, sort_keys=False, default=str)


def write(bundle: dict, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "projects").mkdir(exist_ok=True)
    paths = [out_dir / "index.json", out_dir / "tenders.json"]
    paths[0].write_text(_dump(bundle["index"]), encoding="utf-8")
    paths[1].write_text(_dump(bundle["tenders"]), encoding="utf-8")
    for slug, pj in bundle["projects"].items():
        p = out_dir / "projects" / f"{slug}.json"
        p.write_text(_dump(pj), encoding="utf-8")
        paths.append(p)
    return paths


def embed_json(obj: Any) -> str:
    """JSON safe inside <script type="application/json">: no '<', '>' or '&' outside escapes."""
    s = json.dumps(_clean(obj), ensure_ascii=False, separators=(",", ":"), default=str)
    return s.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026") \
        .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


# ---------------------------------------------------------------------------
# public mode: the page embeds only what it renders
# ---------------------------------------------------------------------------

# explorer fields the page never shows: left out of the embedded copy (tenders.json keeps them)
_HTML_DROP = ("org", "first_seen", "url", "opening", "emd_inr", "period_days", "emd_ratio", "date_corrigenda")
# project config fields the page renders; matching internals (aliases, regex patterns, conflict terms, unique
# tokens, ref prefixes, queries, notes) stay out
PUBLIC_PROJECT_FIELDS = ("slug", "name", "state", "agency", "division", "mode", "length_km", "nh_numbers",
                         "old_nh_numbers", "chainage_design", "chainage_existing")
_PUBLIC_SOURCE_FIELDS = ("source", "label", "status", "raw_status", "reason", "checked_at", "held", "last_success_at",
                         "last_run_new")
_ARCHIVE_KEYS = ("saved_copy", "history_saved_copy")


def _strip_archive(obj: dict) -> dict:
    return {k: v for k, v in obj.items() if k not in _ARCHIVE_KEYS}


def public_bundle(bundle: dict) -> dict:
    """The bundle as published in the HTML: no project internals, no LLM usage (model ids, tokens), no archive
    paths, no raw source probe text, no export warnings or DB counts. Pure: the input is not modified."""
    idx = bundle["index"]
    sources = [{k: x.get(k) for k in _PUBLIC_SOURCE_FIELDS} for x in idx.get("sources", [])]
    index = {k: v for k, v in idx.items() if k not in ("warnings", "db_counts")}
    index["sources"] = sources
    index["tender_totals"] = {k: v for k, v in idx.get("tender_totals", {}).items() if k != "emd_calibration"}
    projects = {}
    for slug, pj in bundle["projects"].items():
        q = {k: v for k, v in pj.items() if k not in ("llm_usage", "sources")}
        q["project"] = {k: pj["project"].get(k) for k in PUBLIC_PROJECT_FIELDS if k in pj["project"]}
        q["events"] = [_strip_archive(e) for e in pj.get("events", [])]
        q["costs"] = [_strip_archive(c) for c in pj.get("costs", [])]
        q["tenders"] = [_strip_archive(t) for t in pj.get("tenders", [])]
        projects[slug] = q
    t = bundle["tenders"]
    tenders = {**t, "rows": [{k: v for k, v in r.items() if k not in _HTML_DROP} for r in t["rows"]]}
    return {"index": index, "projects": projects, "tenders": tenders}


def render_html(bundle: dict, html_out: Path, template: Path = TEMPLATE) -> Path:
    """Write the page with the data embedded. Always public mode (see public_bundle)."""
    tpl = template.read_text(encoding="utf-8")
    bundle = public_bundle(bundle)
    marker = "{{TRACKER_DATA}}"
    if marker not in tpl:
        raise ValueError(f"{template} has no {marker} placeholder")
    html_out.parent.mkdir(parents=True, exist_ok=True)
    html_out.write_text(tpl.replace(marker, embed_json(bundle)), encoding="utf-8")
    return html_out


# ---------------------------------------------------------------------------
# self-check (no pytest)
# ---------------------------------------------------------------------------

class ContractError(ValueError):
    pass


def _is_date(v: Any) -> bool:
    return v is None or (isinstance(v, str) and to_date(v) is not None)


def check_bundle(index: dict, projects: dict[str, dict], tenders: dict) -> list[str]:
    errs: list[str] = []

    def need(obj: dict, keys: list[str], where: str):
        for k in keys:
            if k not in obj:
                errs.append(f"{where}: missing '{k}'")

    need(index, ["contract_version", "generated_at", "sources", "projects", "tender_totals", "slip_watch",
                 "linking", "crawl"], "index")
    for s in index.get("sources", []):
        need(s, ["source", "status", "reason", "detail", "checked_at", "held", "last_success_at"],
             f"index.sources[{s.get('source')}]")
        if s.get("status") not in SOURCE_STATUSES:
            errs.append(f"index.sources[{s.get('source')}]: bad status {s.get('status')!r}")
    for p in index.get("projects", []):
        w = f"index.projects[{p.get('slug')}]"
        need(p, ["slug", "name", "state", "agency", "mode", "length_km", "current_stage", "planned_completion",
                 "latest_known_completion", "delay_days", "slip_signals", "cost_summary", "last_event_at", "counts"], w)
        need(p.get("slip_signals") or {}, ["extensions", "retenders", "days_slipped"], w + ".slip_signals")
        need(p.get("cost_summary") or {}, ["sanctioned", "latest_known", "overrun_inr", "overrun_pct",
                                           "award_vs_estimate_pct", "cost_per_km_inr", "bases_comparable"],
             w + ".cost_summary")
        if p.get("slug") not in projects:
            errs.append(f"{w}: no projects/{p.get('slug')}.json")
    for slug, pj in projects.items():
        w = f"projects/{slug}"
        need(pj, ["project", "stages", "events", "tenders", "costs", "cost_summary", "cost_lineage",
                  "review_queue", "sources", "linking", "completion", "slip_signals"], w)
        keys = [s.get("key") for s in pj.get("stages", [])]
        if keys != STAGE_KEYS:
            errs.append(f"{w}: stages must be {STAGE_KEYS}, got {keys}")
        ev_ids = {e.get("id") for e in pj.get("events", [])}
        for s in pj.get("stages", []):
            if s.get("status") not in STAGE_STATUSES:
                errs.append(f"{w}.stages[{s.get('key')}]: bad status {s.get('status')!r}")
            for k in ("planned_start", "planned_end", "actual_start", "actual_end", "baseline_end"):
                if not _is_date(s.get(k)):
                    errs.append(f"{w}.stages[{s.get('key')}].{k}: not a date: {s.get(k)!r}")
            missing = [i for i in s.get("evidence_event_ids", []) if i not in ev_ids]
            if missing:
                errs.append(f"{w}.stages[{s.get('key')}]: {len(missing)} evidence ids not in events")
        for e in pj.get("events", []) + pj.get("extension_summaries", []):
            need(e, ["id", "stage", "event_type", "date", "date_kind", "title", "source", "source_url", "evidence",
                     "confidence", "linked_by", "extractor", "milestone"], f"{w}.events[{e.get('id')}]")
            if e.get("date_kind") not in DATE_KINDS:
                errs.append(f"{w}.events[{e.get('id')}]: bad date_kind {e.get('date_kind')!r}")
            if e.get("stage") not in STAGE_KEYS and e.get("stage") != "operations":
                errs.append(f"{w}.events[{e.get('id')}]: unknown stage {e.get('stage')!r}")
            if not _is_date(e.get("date")):
                errs.append(f"{w}.events[{e.get('id')}]: bad date {e.get('date')!r}")
        for t in pj.get("tenders", []):
            need(t, ["tender_id", "original_closing", "current_closing", "corrigenda", "extensions_count",
                     "days_slipped", "emd_inr", "est_cost", "period_days"], f"{w}.tenders[{t.get('tender_id')}]")
        for c in pj.get("costs", []):
            need(c, ["cost_kind", "amount_inr", "basis", "as_of_date", "incl_gst", "source", "source_url",
                     "evidence", "confidence"], f"{w}.costs[{c.get('id')}]")
            if c.get("amount_inr") is not None and c["amount_inr"] != int(c["amount_inr"]):
                errs.append(f"{w}.costs[{c.get('id')}]: amount not in whole rupees: {c['amount_inr']!r}")
            if c.get("cost_kind") not in COST_KINDS:
                errs.append(f"{w}.costs[{c.get('id')}]: bad cost_kind {c.get('cost_kind')!r}")
        steps = [s.get("kind") for s in (pj.get("cost_lineage") or {}).get("steps", [])]
        if steps != [k for k, _ in LINEAGE]:
            errs.append(f"{w}: cost_lineage.steps must be {[k for k, _ in LINEAGE]}")
    need(tenders, ["count", "rows"], "tenders")
    if tenders.get("count") != len(tenders.get("rows", [])):
        errs.append("tenders: count does not match rows")
    row_keys = ["id", "ref", "title", "org", "division", "published", "original_close", "current_close",
                "extensions", "extensions_basis", "days_slipped", "est_cost_inr", "est_cost_estimate", "cr_per_km",
                "cr_per_km_note", "mode", "project_mode", "mode_label", "kind", "balance_work", "url"]
    for r in tenders.get("rows", [])[:5000]:
        missing = [k for k in row_keys if k not in r]
        if missing:
            errs.append(f"tenders[{r.get('id')}]: missing {missing}")
            break
        if r["mode"] not in MODES or r["kind"] not in KINDS:
            errs.append(f"tenders[{r.get('id')}]: bad mode/kind {r['mode']!r}/{r['kind']!r}")
        if r["extensions_basis"] not in EXT_BASES:
            errs.append(f"tenders[{r.get('id')}]: bad extensions_basis {r['extensions_basis']!r}")
        if r["kind"] == "consultancy" and r["mode"] != "consultancy":
            errs.append(f"tenders[{r.get('id')}]: consultancy tender with works mode {r['mode']!r}")
        if isinstance(r.get("est_cost_inr"), float) and r["est_cost_inr"] != int(r["est_cost_inr"]):
            errs.append(f"tenders[{r.get('id')}]: amount not in whole rupees: {r['est_cost_inr']!r}")
    ids = {r.get("id") for r in tenders.get("rows", [])}
    for s in index.get("slip_watch", []):
        if s.get("id") not in ids:
            errs.append(f"index.slip_watch: {s.get('id')} not in tenders.json")
    return errs


def check_dir(out_dir: Path) -> list[str]:
    try:
        index = json.loads((out_dir / "index.json").read_text(encoding="utf-8"))
        tenders = json.loads((out_dir / "tenders.json").read_text(encoding="utf-8"))
        projects = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (out_dir / "projects").glob("*.json")}
    except (OSError, ValueError) as exc:
        return [f"cannot read contract files in {out_dir}: {exc}"]
    return check_bundle(index, projects, tenders)


def main(out_dir: str, html_out: str | None = None, *, html: bool = True, db_path: str | None = None) -> None:
    """Export the JSON contract to out_dir and (by default) web/dist/tracker.html. Raises ContractError when the
    written files fail the shape self-check."""
    out = Path(out_dir)
    bundle = build(Path(db_path) if db_path else None)
    paths = write(bundle, out)
    errs = check_dir(out)
    if errs:
        raise ContractError("contract self-check failed:\n  " + "\n  ".join(errs[:50]))
    if html:
        target = render_html(bundle, Path(html_out) if html_out else DEFAULT_HTML)
        paths.append(target)
    idx = bundle["index"]
    print(f"exported {len(bundle['projects'])} project(s), {bundle['tenders']['count']} tenders "
          f"(linking: {idx['linking']['mode']}) -> " + ", ".join(str(p) for p in paths))
    for w in idx["warnings"]:
        print(f"warning: {w}", file=sys.stderr)


def _cli(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m infra_tracker.export", description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=str(REPO_ROOT / "web" / "public" / "data"), help="JSON output directory")
    ap.add_argument("--html", default=None, help=f"HTML output path (default {DEFAULT_HTML.relative_to(REPO_ROOT)})")
    ap.add_argument("--no-html", action="store_true", help="write the JSON contract only")
    ap.add_argument("--db", default=None, help="SQLite file to read (default: TRACKER_DB_URL / data/tracker.db)")
    ap.add_argument("--check", nargs="?", const="", default=None, metavar="DIR",
                    help="only validate an existing export (default: --out) and exit")
    a = ap.parse_args(argv)
    if a.check is not None:
        target = Path(a.check or a.out)
        errs = check_dir(target)
        if errs:
            print("contract check FAILED:\n  " + "\n  ".join(errs), file=sys.stderr)
            return 1
        print(f"contract check OK: {target}")
        return 0
    try:
        main(a.out, a.html, html=not a.no_html, db_path=a.db)
    except ContractError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
