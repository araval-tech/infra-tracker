"""Cost tracking: every figure kept with its kind, basis, date and scope (the lineage).

Main trap: figures on different bases (total capital cost incl. land vs. civil cost vs. the
Authority's tender estimate vs. a bid price) look like overruns when compared naively. The
summary only computes overruns between figures on the same basis and scope, and says so
explicitly otherwise.
"""

from __future__ import annotations

import hashlib
import re
import statistics

from sqlalchemy import select

from . import db
from .config import ProjectConfig
from .dates import day
from .tender_class import classify as classify_tender
from .extract import line_windows, mentions_project, project_patterns, sentences
from .money import crore, parse_amounts

COST_KINDS = ["dpr_estimate", "sanctioned", "tender_estimate", "emd_derived_estimate", "awarded_bid", "revised",
              "anticipated", "final", "land_compensation", "balance_work", "unspecified"]
BASES = ["total_project_cost", "civil_cost", "epc_contract", "bid_project_cost", "land", "unknown"]

KIND_RULES = [
    ("balance_work", re.compile(r"balance works?|risk (?:and|&) cost", re.I)),
    ("awarded_bid", re.compile(r"\bawarded\b|letter of award|\bloa\b|bid (?:price|amount)|quoted|lowest bid|\bl-?1\b|"
                               r"order (?:worth|valued)|bagged|wins? .{0,30}(?:contract|order)", re.I)),
    ("revised", re.compile(r"\brevised\b|escalat|cost overrun|increased (?:to|from)|enhanced (?:to|cost)", re.I)),
    ("anticipated", re.compile(r"anticipated|likely cost|expected to cost|completion cost", re.I)),
    ("final", re.compile(r"final cost|completed at a cost|actual cost", re.I)),
    ("land_compensation", re.compile(r"compensation (?:to|of|paid|for)|land compensation|paid to (?:land|farmers)", re.I)),
    ("dpr_estimate", re.compile(r"\bdpr\b|detailed project report|feasibility", re.I)),
    ("sanctioned", re.compile(r"approv|sanction|cabinet|\bccea\b|cleared (?:by|a|the)\b|accorded|greenlit|okay", re.I)),
    ("tender_estimate", re.compile(r"tender (?:value|cost)|estimated (?:project )?cost|bids? (?:invited|for)", re.I)),
]
BASIS_RULES = [
    ("land", re.compile(r"land and other pre-?construction|land acquisition|land cost|pre-?construction cost|compensation", re.I)),
    ("civil_cost", re.compile(r"civil cost|construction cost|civil works? cost", re.I)),
    ("bid_project_cost", re.compile(r"bid project cost|\bbpc\b", re.I)),
    ("epc_contract", re.compile(r"\bepc\b (?:contract|cost)|contract (?:value|price)", re.I)),
    ("total_project_cost", re.compile(r"total (?:capital|project) cost|\btpc\b|capital cost", re.I)),
]
_GST_IN = re.compile(r"incl(?:uding|usive of|\.)?\s*(?:of\s*)?gst|with gst", re.I)
_GST_EX = re.compile(r"excl(?:uding|usive of|\.)?\s*(?:of\s*)?gst|plus gst|\+\s*gst|without gst", re.I)
_KM = re.compile(r"(\d{1,4}(?:\.\d+)?)\s*km\b", re.I)


def classify_kind(ctx: str) -> str:
    for kind, pat in KIND_RULES:
        if pat.search(ctx):
            return kind
    return "unspecified"


def classify_basis(ctx: str) -> str:
    for basis, pat in BASIS_RULES:
        if pat.search(ctx):
            return basis
    return "unknown"


def gst_flag(ctx: str) -> bool | None:
    if _GST_EX.search(ctx):
        return False
    if _GST_IN.search(ctx):
        return True
    return None


def cost_id(item_type: str, item_id: str, key: str) -> str:
    return hashlib.sha256(f"{item_type}|{item_id}|cost|{key}".encode()).hexdigest()[:32]


def rupees(amount) -> int | None:
    """Whole rupees (no float noise such as 3945299999.9999995 for ₹394.53 cr)."""
    if amount is None:
        return None
    return int(round(float(amount)))


def _own_scope(scope_note: str | None) -> bool:
    return not scope_note or scope_note.startswith("per-section")


# which copy of a duplicated figure to keep: higher confidence, then the more official source
_SOURCE_RANK = {"pib": 0, "sansad": 1, "nhai": 2, "cppp": 3, "news": 4}


def _keep_rank(row) -> tuple:
    return (-(row["confidence"] or 0), _SOURCE_RANK.get(row["source"], 9), row["item_id"] or "", row["id"])


def figure_key(row) -> tuple:
    """Two document figures with this key are the same figure (e.g. one PIB release published under two
    ministries, or a news copy of it): same project, kind, basis, amount, date, scope class and extractor."""
    data = row["data"] if isinstance(row["data"], dict) else (db.loads(row["data"], {}) or {})
    return (row["project_id"] or data.get("project_hint"), row["cost_kind"], row["basis"], rupees(row["amount_inr"]),
            day(row["as_of_date"]), _own_scope(row["scope_note"]), row["extractor"])


def _copy_ref(row) -> dict:
    return {"item_id": row["item_id"], "source": row["source"], "source_url": row["source_url"],
            "confidence": row["confidence"]}


def _merge_copies(keep_data: dict, *rows) -> dict:
    copies = {c["item_id"]: c for c in keep_data.get("copies", [])}
    for r in rows:
        rd = r["data"] if isinstance(r["data"], dict) else (db.loads(r["data"], {}) or {})
        for c in rd.get("copies", []):
            copies.setdefault(c["item_id"], c)
        copies.setdefault(r["item_id"], _copy_ref(r))
    return {**keep_data, "copies": sorted(copies.values(), key=lambda c: (c["item_id"] or ""))}


def emit_cost(conn, ctx, *, item_type: str, item_id: str, key: str, cost_kind: str, amount_inr: float | None,
              basis: str, as_of_date: str | None, source: str, source_url: str | None, evidence: str | None,
              confidence: float, extractor: str, incl_gst: bool | None = None, scope_km: float | None = None,
              scope_note: str | None = None, raw_text: str | None = None, data: dict | None = None,
              project_id: str | None = None, replace: bool = True) -> str:
    """Insert a cost figure (never merges different figures: the id includes the amount/key).

    Amounts are stored in whole rupees. A document figure that duplicates one already held from another copy
    of the same release (see `figure_key`) is not stored twice: the better copy is kept and the other is
    listed in its `data.copies`. Returns 'new' | 'changed' | 'same' | 'duplicate'."""
    cid = cost_id(item_type, item_id, key)
    amount_inr = rupees(amount_inr)
    row = {"id": cid, "project_id": project_id, "item_type": item_type, "item_id": item_id,
           "cost_kind": cost_kind if cost_kind in COST_KINDS else "unspecified",
           "amount_inr": amount_inr, "basis": basis if basis in BASES else "unknown", "as_of_date": as_of_date,
           "incl_gst": incl_gst, "scope_km": scope_km, "scope_note": scope_note, "raw_text": (raw_text or "")[:200] or None,
           "source": source, "source_url": source_url, "evidence": (evidence or "")[:1500] or None,
           "confidence": round(float(confidence), 3), "extractor": extractor, "linked_by": "rule",
           "data": db.dumps(data or {}), "first_seen_run": getattr(ctx, "run_id", None), "created_at": db.now_iso()}
    existing = conn.execute(select(db.costs).where(db.costs.c.id == cid)).mappings().first()
    if existing is None:
        if project_id is None:
            linked = conn.execute(select(db.links.c.project_id).where(
                db.links.c.item_type == item_type, db.links.c.item_id == item_id, db.links.c.status == "accepted")).first()
            if linked:
                row["project_id"] = linked.project_id
        if item_type == "document" and amount_inr is not None:
            twin = _duplicate_of(conn, row)
            if twin is not None:
                if _keep_rank(twin) <= _keep_rank(row):  # the copy already held is as good: note this one on it
                    data_twin = _merge_copies(db.loads(twin["data"], {}) or {}, row)
                    conn.execute(db.costs.update().where(db.costs.c.id == twin["id"]).values(data=db.dumps(data_twin)))
                    return "duplicate"
                # this copy is better (e.g. PIB over a news reprint): keep it, absorb the old one
                row["data"] = db.dumps(_merge_copies(db.loads(row["data"], {}) or {}, twin))
                conn.execute(db.costs.delete().where(db.costs.c.id == twin["id"]))
        conn.execute(db.costs.insert().values(**row))
        if ctx is not None and hasattr(ctx, "new_costs"):
            ctx.new_costs.append(row)
        return "new"
    fields = ("cost_kind", "amount_inr", "basis", "as_of_date", "incl_gst", "scope_km", "scope_note", "evidence",
              "confidence", "data")
    old_data = db.loads(existing["data"], {}) or {}
    if old_data.get("copies"):  # copies noted by the dedupe are bookkeeping, not content
        row["data"] = db.dumps({**(db.loads(row["data"], {}) or {}), "copies": old_data["copies"]})
    if replace and any(existing[f] != row[f] for f in fields):
        conn.execute(db.costs.update().where(db.costs.c.id == cid).values(**{f: row[f] for f in fields}))
        return "changed"
    return "same"


def _duplicate_of(conn, row: dict):
    """An existing document figure from another item with the same figure_key, or None."""
    cand = conn.execute(select(db.costs).where(
        db.costs.c.item_type == "document", db.costs.c.item_id != row["item_id"],
        db.costs.c.cost_kind == row["cost_kind"], db.costs.c.basis == row["basis"],
        db.costs.c.extractor == row["extractor"],
        db.costs.c.amount_inr >= row["amount_inr"] - 0.5, db.costs.c.amount_inr <= row["amount_inr"] + 0.5)).mappings().all()
    key = figure_key(row)
    same = [c for c in cand if figure_key(c) == key]
    return min(same, key=_keep_rank) if same else None


def dedupe_costs(engine) -> dict:
    """Clean figures already stored: whole-rupee amounts, and one row per duplicated document figure (the
    others recorded in its data.copies). Idempotent; run by `tracker link` and `tracker dedupe-costs`."""
    stats = {"rounded": 0, "duplicate_rows_removed": 0, "figures_with_copies": 0}
    with engine.begin() as conn:
        rows = [dict(r) for r in conn.execute(select(db.costs)).mappings().all()]
        for r in rows:
            a = r["amount_inr"]
            if a is not None and (not isinstance(a, int) or a != rupees(a)):
                conn.execute(db.costs.update().where(db.costs.c.id == r["id"]).values(amount_inr=rupees(a)))
                r["amount_inr"] = rupees(a)
                stats["rounded"] += 1
        groups: dict[tuple, list[dict]] = {}
        for r in rows:
            if r["item_type"] == "document" and r["amount_inr"] is not None:
                groups.setdefault(figure_key(r), []).append(r)
        for grp in groups.values():
            if len(grp) < 2:
                continue
            grp.sort(key=_keep_rank)
            keep, drop = grp[0], grp[1:]
            data = _merge_copies(db.loads(keep["data"], {}) or {}, *[d for d in drop if d["item_id"] != keep["item_id"]])
            conn.execute(db.costs.update().where(db.costs.c.id == keep["id"]).values(data=db.dumps(data)))
            for d in drop:
                conn.execute(db.costs.delete().where(db.costs.c.id == d["id"]))
            stats["duplicate_rows_removed"] += len(drop)
            stats["figures_with_copies"] += 1
    return stats


# ---------------------------------------------------------------------------
# documents
# ---------------------------------------------------------------------------

def parse_section_table(text: str) -> list[dict]:
    """PIB 'Appendix: Project Details' style tables flattened to one cell per line:
    'Description' / <col headers...> / <row label> / <one value per column> / ...
    Returns [{"columns": [...], "rows": {label: [values]}}]."""
    lines = [" ".join(l.split()) for l in (text or "").splitlines()]
    lines = [l for l in lines if l]
    tables = []
    for i, l in enumerate(lines):
        if l.lower() not in ("description", "particulars", "item"):
            continue
        cols = []
        j = i + 1
        while j < len(lines) and not re.match(r"^(length|total length)\b", lines[j], re.I) and len(cols) < 8:
            cols.append(lines[j])
            j += 1
        k = len(cols)
        if k < 1 or j >= len(lines):
            continue
        rows: dict[str, list[str]] = {}
        while j + k < len(lines) + 1:
            label = lines[j]
            vals = lines[j + 1: j + 1 + k]
            if len(vals) < k or re.match(r"^[\d.,]+$", label):
                break
            rows[label] = vals
            j += 1 + k
            if len(rows) > 20:
                break
        if rows:
            tables.append({"columns": cols, "rows": rows})
    return tables


def _num(v: str) -> float | None:
    v = v.replace(",", "").strip()
    try:
        return float(v)
    except ValueError:
        return None


def extract_costs(project: ProjectConfig, doc: dict) -> list[dict]:
    """Rule-based cost figures from a document. Returns kwargs for emit_cost (minus item/source)."""
    body = doc.get("body") or ""
    title = doc.get("title") or ""
    pub = day(doc.get("published_at"))
    kind_hint = "sanctioned" if re.search(r"cabinet|ccea|approv|sanction", title, re.I) else None
    out: list[dict] = []
    seen: set[tuple] = set()
    seen_amounts: set[int] = set()

    # 1. per-section tables (PIB Cabinet releases carry one column per section)
    for t in parse_section_table(body):
        col = next((i for i, c in enumerate(t["columns"]) if mentions_project(project, c)), None)
        if col is None:
            continue
        length = None
        for label, vals in t["rows"].items():
            if re.match(r"^length", label, re.I):
                length = _num(vals[col])
        for label, vals in t["rows"].items():
            m = re.search(r"\((?:rs|₹|inr)\.?\s*(cr|crore|lakh)", label, re.I)
            if not m:
                continue
            v = _num(vals[col])
            if v is None:
                continue
            amount = rupees(v * (1e7 if m.group(1).lower().startswith("cr") else 1e5))
            basis = classify_basis(label)
            kind = kind_hint or classify_kind(label + " " + title)
            key = (kind, basis, round(amount))
            if key in seen:
                continue
            seen.add(key)
            seen_amounts.add(round(amount))
            out.append(dict(
                key=f"{project.slug}:table:{kind}:{basis}:{round(amount)}", cost_kind=kind, amount_inr=amount,
                basis=basis, as_of_date=pub, incl_gst=None, scope_km=length or project.length_km,
                scope_note=f"per-section figure (column '{t['columns'][col]}')", raw_text=f"{vals[col]} ({label})",
                evidence=f"{label}: {vals[col]} — column '{t['columns'][col]}' of the project details table",
                confidence=0.9, extractor="rule", data={"project_hint": project.slug, "table_label": label}))

    # 2. sentences / table-row windows that name this project and carry an amount
    pat = project_patterns(project)
    units = line_windows(body, pat) if doc.get("kind") == "parliament_question" else sentences(body)
    units = units + [title]  # body first: it carries the basis ("total capital cost ..."), the title rarely does
    for s in units:
        named = mentions_project(project, s)
        combined = bool(re.search(r"\bcombined\b|\btotal of\b|\bpackages\b", s, re.I)) and bool(pat.search(s) or
                                                                                              mentions_project(project, title + " " + body[:600]))
        if not (named or combined):
            continue
        for a in parse_amounts(s, min_rupees=1e7):  # ≥ ₹1 crore
            ctx = s[max(0, a["start"] - 160): a["end"] + 60]
            kind = classify_kind(ctx)
            if kind == "unspecified":
                kind = classify_kind(s)  # the cue is often earlier in the sentence ("approved ... at a cost of")
            if kind == "unspecified" and kind_hint:
                kind = kind_hint
            basis = classify_basis(ctx)
            others = [c for c in project.conflict_terms if re.search(rf"\b{re.escape(c)}\b", s, re.I)]
            scope_note, scope_km = None, None
            if combined or others:
                scope_note = "combined figure: also covers " + (", ".join(others) if others else "other sections")
                kms = [float(k) for k in _KM.findall(s)]
                scope_km = max(kms) if kms else None
            key = (kind, basis, round(a["amount_inr"]))
            if key in seen or round(a["amount_inr"]) in seen_amounts:
                continue
            seen.add(key)
            seen_amounts.add(round(a["amount_inr"]))
            out.append(dict(
                key=f"{project.slug}:text:{kind}:{basis}:{round(a['amount_inr'])}", cost_kind=kind,
                amount_inr=a["amount_inr"], basis=basis, as_of_date=pub, incl_gst=gst_flag(ctx), scope_km=scope_km,
                scope_note=scope_note, raw_text=a["raw"], evidence=s[:800],
                confidence=(0.6 if doc.get("source") in ("pib", "sansad") else 0.45) * (0.7 if scope_note else 1.0),
                extractor="rule", data={"project_hint": project.slug, "as_of_kind": "document date"}))
    return out


# ---------------------------------------------------------------------------
# tenders: tender value, EMD-derived estimate (calibrated), balance-work / retender signals
# ---------------------------------------------------------------------------

BALANCE_RE = re.compile(r"balance works?|risk (?:and|&) cost|at the risk|terminated contract", re.I)


def tender_mode(title: str, form_of_contract: str | None = None) -> str:
    """EMD-calibration group of a tender. Consultancy (IE/AE/DPR/supervision) is checked first: an
    "IE services ... on BOT mode" tender is a consultancy contract, not a BOT works contract."""
    t = title or ""
    if classify_tender(t)["kind"] == "consultancy":
        return "consultancy"
    if re.search(r"\bham\b|hybrid annuity", t, re.I):
        return "HAM"
    if re.search(r"dbfot|\bbot\b|build[- ]operate|\btot\b|toll[- ]operate", t, re.I):
        return "BOT/TOT"
    if re.search(r"\bepc\b|engineering,? procurement", t, re.I):
        return "EPC"
    if re.search(r"\bie services|independent engineer|consultan|authority.?s engineer|\bdpr\b", t, re.I):
        return "consultancy"
    if re.search(r"maintenance|o\s*&\s*m|operation and maintenance|user fee|toll plaza", t, re.I):
        return "O&M/fee"
    return (form_of_contract or "other").strip() or "other"


def calibration_org(source: str | None, org: str | None) -> str:
    """EMD calibration groups are per portal and org: CPPP orgs keep their plain name (as before); another portal's
    org is "<source>|<org>" ("Public Works Department" on two state portals are different organisations)."""
    return (org or "") if source in (None, "", "cppp") else f"{source}|{org or ''}"


_PORTAL_URLS: dict[str, str] | None = None


def tender_source_url(source: str | None) -> str:
    """The public entry page of the portal a tender came from (session links are not reusable)."""
    global _PORTAL_URLS
    if _PORTAL_URLS is None:
        try:
            from .sources.gepnic import load_portals
            from .sources.metro_corp_tenders import with_corp_pages
            from .sources.state_tender_pages import with_site_pages
            # GePNIC portals, the metro corporations' and the state departments' own tender pages
            _PORTAL_URLS = {p.source: p.org_page for p in with_site_pages(with_corp_pages(load_portals())).portals.values()}
        except OSError:
            _PORTAL_URLS = {}
    return _PORTAL_URLS.get(source or "cppp") or \
        "https://etenders.gov.in/eprocure/app?page=FrontEndTendersByOrganisation&service=page"


def calibrate_emd(engine) -> dict:
    """Median EMD / tender value per (portal + org, mode), from tenders that publish both (see calibration_org)."""
    groups: dict[tuple, list[float]] = {}
    with engine.connect() as conn:
        for t in conn.execute(select(db.tenders.c.source, db.tenders.c.org, db.tenders.c.title,
                                     db.tenders.c.detail)).fetchall():
            d = db.loads(t.detail, {}) or {}
            v, e = d.get("tender_value"), d.get("emd")
            if not v or not e or v <= 0 or e <= 0:
                continue
            r = e / v
            if not (0.0005 <= r <= 0.2):
                continue  # obvious data-entry outliers
            mode = tender_mode(t.title, d.get("form_of_contract"))
            org = calibration_org(t.source, t.org)
            groups.setdefault((org, mode), []).append(r)
            groups.setdefault((org, "*"), []).append(r)
    return {k: {"ratio": statistics.median(v), "n": len(v), "min": min(v), "max": max(v)} for k, v in groups.items()}


def derive_tender_costs(engine, ctx=None, min_n: int = 3, batch: int = 500) -> dict:
    cal = calibrate_emd(engine)
    stats = {"tender_estimate": 0, "emd_derived_estimate": 0, "balance_work": 0, "unknown_no_calibration": 0}
    with engine.connect() as conn:
        tenders = conn.execute(select(db.tenders)).fetchall()
    for i in range(0, len(tenders), batch):  # short write transactions: other crawls share the SQLite file
        with engine.begin() as conn:
            for t in tenders[i:i + batch]:
                d = db.loads(t.detail, {}) or {}
                if d.get("source_kind") == "site":
                    continue  # a state department's own list: its crawler records the published estimate itself
                mode = tender_mode(t.title, d.get("form_of_contract"))
                v, e = d.get("tender_value"), d.get("emd")
                pub = day(t.published_at)
                common = dict(item_type="tender", item_id=t.tender_id, as_of_date=pub, source=t.source or "cppp",
                              source_url=tender_source_url(t.source))
                cal_org = calibration_org(t.source, t.org)
                tc = classify_tender(t.title, d)
                amount, kind, basis, conf, data = None, None, "unknown", 0.0, {"mode": mode, "contract_kind": tc["kind"]}
                if tc["kind"] == "consultancy":
                    # the consultancy contract's own value: kept as a related figure, never the project's cost
                    data["related_contract"] = True
                    data["project_mode"] = tc["project_mode"]
                if v and v > 0:
                    amount, kind, conf = float(v), "tender_estimate", 0.85
                    basis = "epc_contract" if mode == "EPC" else "unknown"
                    data["note"] = ("CPPP 'Tender Value' (Authority's estimate in the NIT). For NHAI BOT/HAM RFPs this is "
                                    "usually the estimated project cost excluding land; not directly comparable with a "
                                    "Cabinet 'total capital cost' that includes land.") if mode in ("BOT/TOT", "HAM") else \
                        "CPPP 'Tender Value' (Authority's estimate in the NIT)"
                    evidence = f"Tender Value ₹{v:,.0f}; EMD ₹{(e or 0):,.0f}" + (f" ({e / v:.2%} of value)" if e else "")
                elif e and e > 0:
                    c = cal.get((cal_org, mode))
                    if not c or c["n"] < min_n:
                        c2 = cal.get((cal_org, "*"))
                        c = c2 if c2 and c2["n"] >= min_n and mode not in ("consultancy", "O&M/fee") else None
                    if c:
                        amount, kind, conf = float(e) / c["ratio"], "emd_derived_estimate", 0.3
                        data.update({"emd": e, "ratio_used": round(c["ratio"], 5), "calibration_n": c["n"],
                                     "calibration_range": [round(c["min"], 5), round(c["max"], 5)]})
                        evidence = (f"EMD ₹{e:,.0f} ÷ median EMD/value ratio {c['ratio']:.3%} "
                                    f"(n={c['n']} {t.org} tenders, mode {mode}); Tender Value not published")
                    else:
                        stats["unknown_no_calibration"] += 1
                if amount:
                    is_balance = bool(BALANCE_RE.search(t.title or ""))
                    k = "balance_work" if is_balance else kind
                    if is_balance:
                        data["estimate_kind"] = kind
                    emit_cost(conn, ctx, key=f"{k}:{round(amount)}", cost_kind=k, amount_inr=amount, basis=basis,
                              evidence=evidence, confidence=conf, extractor="derived", scope_km=None,
                              scope_note=None, raw_text=None, data=data, **common)
                    stats[k] = stats.get(k, 0) + 1
    stats["calibration_groups"] = {f"{k[0]} / {k[1]}": {"ratio": round(v["ratio"], 5), "n": v["n"]}
                                   for k, v in cal.items() if v["n"] >= min_n}
    return stats


def overrun_signals(engine) -> list[dict]:
    """Balance-work / risk-and-cost tenders and re-tenders (tender id suffix > 1) in the dataset."""
    out = []
    with engine.connect() as conn:
        links = {(l.item_id): l for l in conn.execute(select(db.links).where(db.links.c.item_type == "tender",
                                                                             db.links.c.status == "accepted")).fetchall()}
        for t in conn.execute(select(db.tenders)).fetchall():
            m = re.search(r"_(\d+)$", t.tender_id)
            retender = bool(m and int(m.group(1)) > 1)
            balance = bool(BALANCE_RE.search(t.title or ""))
            if not (retender or balance):
                continue
            d = db.loads(t.detail, {}) or {}
            out.append({"tender_id": t.tender_id, "title": t.title, "published_at": t.published_at,
                        "signal": " + ".join(x for x, f in (("balance work / risk & cost", balance),
                                                            (f"re-tender #{m.group(1) if m else ''}", retender)) if f),
                        "tender_value": d.get("tender_value"), "project_id": links[t.tender_id].project_id
                        if t.tender_id in links else None})
    return sorted(out, key=lambda x: x["published_at"] or "", reverse=True)


# ---------------------------------------------------------------------------
# derived metrics
# ---------------------------------------------------------------------------

def _pct(a: float, b: float) -> float:
    return round((a - b) / b * 100, 1) if b else 0.0


KIND_ORDER = {k: i for i, k in enumerate(["dpr_estimate", "sanctioned", "tender_estimate", "emd_derived_estimate",
                                          "awarded_bid", "revised", "anticipated", "final"])}
BASIS_ORDER = {b: i for i, b in enumerate(["total_project_cost", "civil_cost", "epc_contract", "bid_project_cost",
                                           "unknown", "land"])}


def is_related_contract(c: dict) -> bool:
    """A consultancy (IE/AE/DPR/supervision) tender's own contract value: related to the project, not its cost."""
    data = c.get("data") or {}
    return bool(c.get("related_contract") or data.get("related_contract") or data.get("contract_kind") == "consultancy")


def cost_summary(costs: list[dict], project: ProjectConfig) -> dict:
    """Derived metrics from one project's cost rows. Overruns only between figures on the same basis.

    A consultancy tender's own value (IE/AE/DPR services) is never treated as the project's cost: it is
    listed under `related_contracts` and left out of every comparison."""
    def own_scope(c):
        return not c.get("scope_note") or c["scope_note"].startswith("per-section")

    related = [c for c in costs if is_related_contract(c) and c.get("amount_inr")]
    costs = [c for c in costs if not is_related_contract(c)]
    # registry figures (NHAI Data Lake TCC of a linked record) are compared like-for-like with the sanctioned
    # figure below, but never become the project's sanctioned / latest figure themselves (NHAI does not date them)
    registry_figs = [c for c in costs if c.get("extractor") == "registry" and c.get("amount_inr")]
    costs = [c for c in costs if c.get("extractor") != "registry"]
    # identical figures from duplicate records (same PIB release under two ministries) count once
    uniq: dict[tuple, dict] = {}
    for c in costs:
        if not c.get("amount_inr"):
            continue
        k = (c["cost_kind"], c["basis"], round(c["amount_inr"]), (c.get("as_of_date") or "")[:10], own_scope(c))
        if k not in uniq or c["confidence"] > uniq[k]["confidence"]:
            uniq[k] = c
    figs = sorted(uniq.values(), key=lambda c: ((c.get("as_of_date") or "")[:10], KIND_ORDER.get(c["cost_kind"], 9),
                                                -BASIS_ORDER.get(c["basis"], 9)))
    warnings: list[str] = []
    own = [c for c in figs if own_scope(c)]

    def best_of(rows):
        return sorted(rows, key=lambda c: ((c.get("as_of_date") or "")[:10], KIND_ORDER.get(c["cost_kind"], 0),
                                           -BASIS_ORDER.get(c["basis"], 9), c["confidence"]))[-1] if rows else None

    sanctioned = [c for c in own if c["cost_kind"] == "sanctioned" and c["basis"] != "land"]
    sanc = best_of([c for c in sanctioned if c["basis"] != "unknown"]) or best_of(sanctioned)
    latest = best_of([c for c in own if c["cost_kind"] in KIND_ORDER and c["basis"] != "land"])

    def compare(a, b, label):
        if not a or not b:
            return {"label": label, "comparable": False, "note": "missing figure"}
        same = a["basis"] == b["basis"] and a["basis"] != "unknown"
        res = {"label": label, "a": _brief(a), "b": _brief(b), "comparable": same,
               "delta_inr": rupees(a["amount_inr"] - b["amount_inr"]), "pct": _pct(a["amount_inr"], b["amount_inr"])}
        if not same:
            res["note"] = f"bases differ ({a['basis']} vs {b['basis']}): the difference is NOT an overrun measure"
        return res

    if latest is None or sanc is None:
        latest_vs_sanc = {"label": "latest known vs sanctioned", "comparable": False, "note": "missing figure"}
    elif latest["id"] == sanc["id"]:
        latest_vs_sanc = {"label": "latest known vs sanctioned", "comparable": False,
                          "note": "the latest known figure is the sanctioned figure"}
    else:
        latest_vs_sanc = compare(latest, sanc, "latest known vs sanctioned")

    awards = [c for c in own if c["cost_kind"] == "awarded_bid"]
    tenders = [c for c in own if c["cost_kind"] in ("tender_estimate", "emd_derived_estimate")]
    if awards and tenders:
        award_vs_tender = compare(awards[-1], tenders[-1], "award vs tender estimate")
    else:
        award_vs_tender = {"label": "award vs tender estimate", "comparable": False,
                           "note": "no award figure yet" + (" (CPPP AOC is captcha-gated; for BOT (Toll) bids are on "
                                                            "grant/premium, not price)" if tenders else "")}

    # lineage: approval-type figures over time (distinct dates only)
    lineage = []
    appr = [c for c in own if c["cost_kind"] in ("dpr_estimate", "sanctioned", "revised", "anticipated", "final")
            and c["basis"] != "land"]
    by_date: dict[str, dict] = {}
    for c in appr:
        d = (c.get("as_of_date") or "")[:10]
        if d not in by_date or BASIS_ORDER.get(c["basis"], 9) < BASIS_ORDER.get(by_date[d]["basis"], 9):
            by_date[d] = c
    dated = [by_date[d] for d in sorted(by_date)]
    for prev, cur in zip(dated, dated[1:]):
        lineage.append(compare(cur, prev, f"{cur['cost_kind']} {cur.get('as_of_date')} vs {prev['cost_kind']} {prev.get('as_of_date')}"))

    # indicative: NHAI BOT/HAM tender value vs Cabinet total capital cost minus land & pre-construction
    indicative = []
    tv = best_of([c for c in tenders if c["cost_kind"] == "tender_estimate"])
    if tv and (tv.get("data") or {}).get("mode") in ("BOT/TOT", "HAM"):
        # a total-capital-cost and a land figure for this project from the same source document
        tpc = land = None
        sanc_own = [c for c in own if c["cost_kind"] == "sanctioned"]
        for item in sorted({c.get("item_id") for c in sanc_own if c["basis"] == "land"} - {None}):
            t_ = best_of([c for c in sanc_own if c.get("item_id") == item and c["basis"] == "total_project_cost"])
            l_ = best_of([c for c in sanc_own if c.get("item_id") == item and c["basis"] == "land"])
            if t_ and l_:
                tpc, land = t_, l_
        if tpc and land:
            ex_land = tpc["amount_inr"] - land["amount_inr"]
            indicative.append({
                "label": "tender value vs (sanctioned total capital cost − land & pre-construction)",
                "comparable": False, "indicative": True,
                "a": _brief(tv), "b_amount_inr": rupees(ex_land), "delta_inr": rupees(tv["amount_inr"] - ex_land),
                "pct": _pct(tv["amount_inr"], ex_land),
                "note": ("indicative only: assumes the CPPP Tender Value is the Authority's estimated project cost "
                         "excluding land (consistent with the 1.00% EMD ratio NHAI BOT/HAM tenders use); not a stated basis"),
            })

    registry_cmp = registry_comparisons(registry_figs, sanc, project)

    per_km = []
    for c in figs:
        km = c.get("scope_km") if not own_scope(c) else (c.get("scope_km") or project.length_km)
        if km:
            per_km.append({**_brief(c), "km": km, "per_km_inr": rupees(c["amount_inr"] / km),
                           "scope": "this project" if own_scope(c) else "combined"})
    if any(not own_scope(c) for c in figs):
        warnings.append("Some figures are combined for several sections (e.g. the Cabinet total for NH-63 + NH-563); "
                        "they are listed but excluded from project-level comparisons.")
    if any(c["basis"] == "unknown" for c in figs):
        warnings.append("Figures with basis 'unknown' are never used to claim an overrun.")
    if related:
        warnings.append(f"{len(related)} consultancy contract {'value is' if len(related) == 1 else 'values are'} "
                        "(IE/AE/DPR services) listed as related figures, never as the project's cost.")
    if registry_figs:
        warnings.append("NHAI Data Lake figures are undated: they are compared like-for-like with the sanctioned figure "
                        "(registry_comparisons) and never replace it.")
    return {"figures": len(figs), "sanctioned": _brief(sanc) if sanc else None, "latest": _brief(latest) if latest else None,
            "latest_vs_sanctioned": latest_vs_sanc, "award_vs_tender": award_vs_tender, "lineage": lineage,
            "indicative": indicative, "per_km": per_km, "warnings": warnings,
            "related_contracts": [_brief(c) for c in related],
            "registry_comparisons": registry_cmp}


_SOURCE_LABEL = {"pib": "PIB", "sansad": "Parliament", "news": "news", "cppp": "CPPP", "nhai": "nhai.gov.in",
                 "nhai_dl": "NHAI Data Lake"}


def registry_comparisons(registry_figs: list[dict], sanc: dict | None, project: ProjectConfig) -> list[dict]:
    """Sanctioned figure vs each linked registry record's latest total capital cost, like-for-like only.

    delta = sanctioned − registry (positive: the sanctioned figure is higher than the one in NHAI's data). When the
    registry lists another contract mode than the project's (e.g. HAM in NHAI's data, BOT (Toll) approved by the
    Cabinet), the comparison says so."""
    from . import plain

    out = []
    latest: dict[str, dict] = {}
    for c in sorted(registry_figs, key=lambda c: (c.get("as_of_date") or "", c["id"])):
        latest[c["item_id"]] = c  # undated first figure, then dated revisions
    for rid, r in latest.items():
        data = r.get("data") or {}
        reg_mode = data.get("mode")
        res = {"registry_id": rid, "registry": _brief(r), "registry_mode": reg_mode, "project_mode": project.mode}
        if sanc is None:
            res.update({"comparable": False, "label": plain.t("cmp.no_sanctioned"), "note": plain.t("cmp.no_sanctioned")})
            out.append(res)
            continue
        same = sanc["basis"] == r["basis"] and r["basis"] != "unknown"
        label = plain.t("cmp.registry_vs_sanctioned", sanctioned_source=_SOURCE_LABEL.get(sanc.get("source"), sanc.get("source")),
                        sanctioned_date=plain.fmt_date(sanc.get("as_of_date")) or "undated",
                        registry_source=_SOURCE_LABEL["nhai_dl"])
        res.update({"label": label, "sanctioned": _brief(sanc), "comparable": same,
                    "delta_inr": rupees(sanc["amount_inr"] - r["amount_inr"]),
                    "delta_cr": round((sanc["amount_inr"] - r["amount_inr"]) / 1e7, 2),
                    "pct": _pct(sanc["amount_inr"], r["amount_inr"])})
        notes = []
        if not same:
            notes.append(plain.t("cmp.bases_differ", a=sanc["basis"], b=r["basis"]))
        fam_reg, fam_proj = plain.mode_family(reg_mode), plain.mode_family(project.mode)
        if fam_reg and fam_proj and fam_reg != fam_proj:
            res["mode_changed"] = {"from": reg_mode, "to": project.mode, "from_family": fam_reg, "to_family": fam_proj}
            notes.append(plain.t("cmp.mode_changed", registry_source=_SOURCE_LABEL["nhai_dl"], from_mode=reg_mode,
                                 to_mode=project.mode))
        res["note"] = " ".join(notes) or None
        out.append(res)
    return out


def _brief(c: dict | None) -> dict | None:
    if not c:
        return None
    return {"id": c["id"], "item_id": c.get("item_id"), "cost_kind": c["cost_kind"], "basis": c["basis"],
            "amount_inr": rupees(c["amount_inr"]),
            "amount_cr": round(c["amount_inr"] / 1e7, 2), "as_of_date": c.get("as_of_date"), "source": c.get("source"),
            "label": f"{crore(c['amount_inr'])} {c['cost_kind']} ({c['basis']}, {c.get('as_of_date') or 'undated'})"}
