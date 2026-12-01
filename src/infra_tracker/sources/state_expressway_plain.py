"""Plain-language fields for state expressways (strings `sx.*` and `agency.<key>` in strings/en.json; no LLM).

The card has the same shape as plain.card for NHAI packages ({status, data_quality, what, where, who, cost, when}),
so the site renders it with the same components; the status uses the highway vocabulary (plain.STATUS_KEYS) with
`stage: proposed` for expressways an agency lists as proposed. Lateness is measured against the scheduled
completion the agency itself published, never invented: "late" only while not open; for an opened expressway the
opening is compared with that date instead.
"""

from __future__ import annotations

from datetime import date

from .. import plain
from ..plain import fmt_cr, fmt_date, fmt_km, fmt_pct, human_days, item, t  # noqa: F401 - re-exported

SOURCE_KEYS = {"sx_agency": "sx.source.agency", "pib": "sx.source.pib", "sx_dipr": "sx.source.dipr", "news": "sx.source.news",
               "curated": "sx.source.curated", "sx_osm": "sx.source.osm", "state_expressways": "sx.source.registry"}
BASIS_KEYS = ("total_project_cost", "project_cost_excl_land", "project_cost_land_unstated", "epc_contract",
              "epc_contracts_sum", "not_stated", "unknown")


def source_label(source: str | None, agency: str | None = None) -> str:
    k = SOURCE_KEYS.get(source or "")
    if k == "sx.source.agency":
        return t(k, agency=agency_label(agency))
    return t(k) if k else (source or "")


def agency_label(agency: str | None) -> str:
    k = f"agency.{(agency or '').lower()}"
    return t(k) if k in plain.strings() else (agency or "")


def basis_text(bk: str | None) -> str:
    k = f"sx.basis.{bk or 'unknown'}"
    return t(k) if k in plain.strings() else t("sx.basis.unknown")


def change_text(field: str, old, new) -> str:
    def v(x):
        if x in (None, "", [], {}):
            return t("value.none")
        if field == "cost_inr":
            return f"₹{fmt_cr(x / 1e7)} crore"
        if field == "physical_pct":
            return f"{fmt_pct(x)}%"
        if field in ("scheduled_completion", "opened_date"):
            return fmt_date(x) or str(x)
        if field == "status_key":
            return t(f"status.{x}")
        return str(x)
    return t("sx.change", field=t(f"sx.field.{field}"), old=v(old), new=v(new))


def status_block(r: dict, today: date) -> dict:
    a = r.get("attrs") or {}
    key = r.get("status_key") or "not_published"
    stage = a.get("stage")
    label = t("sx.status.proposed") if key == "not_published" and stage == "proposed" else t(f"status.{key}")
    late = days = None
    text = caveat = None
    sched = r.get("scheduled_completion_date")
    if key in ("under_construction", "awarded_not_started", "approved_not_awarded"):
        from .state_expressway_registry import _end_of
        end = _end_of(sched)
        if end is None:
            text = t("sx.late.no_date", agency=agency_label(r.get("agency")))
        else:
            days = (today - end).days
            late = days > 0
            if late:
                by = t("late.by_human", human=human_days(days), days=days) if days >= 30 else plain.plural("late.by_days", days, days=days)
                caveat = t("sx.late.caveat", agency=agency_label(r.get("agency")))
                text = t("late.full", late_by=by, caveat=caveat)
            else:
                days, text = 0, t("late.on_time")
    elif key in ("open_to_traffic", "completed") and a.get("opened_vs_target_days") is not None:
        d = a["opened_vs_target_days"]
        if d > 0:
            text = t("sx.opened_late", human=human_days(d) if d >= 30 else plain.plural("unit.day", d, n=d),
                     target=fmt_date(sched), agency=agency_label(r.get("agency")))
        else:
            text = t("sx.opened_on_time", target=fmt_date(sched))
    return {"key": key, "stage": stage, "label": label, "label_long": label, "raw": r.get("status_raw"), "late": late,
            "late_by_days": days if late is not None else None, "late_text": text, "late_caveat": caveat}


def what(r: dict) -> dict:
    a = r.get("attrs") or {}
    km = fmt_km(r.get("length_km"))
    if a.get("kind") == "expressway_package":
        return item("sx.what.package_km" if km else "sx.what.package", km=km or "", parent=r.get("corridor") or "")
    if r.get("lanes") and km:
        return item("sx.what.expressway_lanes", km=km, lanes=r["lanes"])
    if km:
        return item("sx.what.expressway", km=km)
    return item("sx.what.expressway_no_length")


def where(r: dict) -> dict:
    out = plain.where({**r, "constituencies": []})
    a = r.get("attrs") or {}
    if a.get("start_point") and a.get("end_point"):
        out["ends"] = item("sx.where.ends", start=a["start_point"], end=a["end_point"])
    return out


def who(r: dict) -> dict:
    a = r.get("attrs") or {}
    mk = r.get("mode_key") or "unknown"
    mode = t(f"mode.{mk}")
    ag = agency_label(r.get("agency"))
    if r.get("contractor"):
        role = "sx.who.concessionaire" if a.get("contractor_role") == "concessionaire" else "sx.who.developer"
        main = item(role, agency=ag, contractor=r["contractor"], mode=mode)
    else:
        main = item("sx.who.agency_proposed" if a.get("stage") == "proposed" else "sx.who.agency", agency=ag, agency_long=t(f"agency.{(r.get('agency') or '').lower()}.long")
                    if f"agency.{(r.get('agency') or '').lower()}.long" in plain.strings() else ag, mode=mode)
    grant = None
    if a.get("grant_cr") is not None:
        grant = item("sx.who.grant", grant=fmt_cr(a["grant_cr"]))
    return {**main, "mode_key": mk, "mode_label": mode, "mode_explainer": t(f"mode.{mk}.explain"),
            "mode_raw": r.get("mode_raw"), "contractor": r.get("contractor"), "corridor": r.get("corridor"),
            "agency": r.get("agency"), "agency_label": ag, "grant": grant, "unit": None, "consultants": []}


def cost(r: dict) -> dict:
    a = r.get("attrs") or {}
    cr = r.get("cost_cr")
    if cr is None:
        return {**item("cost.none"), "cost_cr": None, "amount_inr": None, "basis": None, "basis_key": None}
    f = (a.get("facts") or {}).get("cost_fact") or {}
    v = f.get("value") or {}
    bk = a.get("cost_basis_key")
    key = "sx.cost.package" if a.get("kind") == "expressway_package" else "sx.cost.whole"
    return {**item(key, cost=fmt_cr(cr), approx=t("sx.cost.approx") if v.get("approx") else "", basis=basis_text(bk),
                   source=source_label(f.get("source"), r.get("agency"))),
            "cost_cr": round(cr, 2), "amount_inr": r.get("cost_inr"), "basis": r.get("cost_basis"), "basis_key": bk,
            "approx": bool(v.get("approx"))}


def when(r: dict) -> dict:
    a = r.get("attrs") or {}
    lines = []
    if a.get("foundation_date"):
        lines.append(item("sx.when.foundation", date=fmt_date(a["foundation_date"])))
    if r.get("loa_date"):
        lines.append(item("when.awarded", date=fmt_date(r["loa_date"])))
    if r.get("appointed_date"):
        lines.append(item("sx.when.work_start", date=fmt_date(r["appointed_date"])))
    if r.get("scheduled_completion_date"):
        lines.append(item("when.scheduled", date=fmt_date(r["scheduled_completion_date"])))
    if a.get("opened_date"):
        lines.append(item("sx.when.opened", date=fmt_date(a["opened_date"])))
    if r.get("physical_pct") is not None:
        lines.append(item("sx.when.progress", pct=fmt_pct(r["physical_pct"]), date=fmt_date(a.get("progress_as_of")) or "?"))
    return {"award": r.get("loa_date"), "start": r.get("appointed_date"), "scheduled_completion": r.get("scheduled_completion_date"),
            "opened": a.get("opened_date"), "progress_pct": r.get("physical_pct"), "progress_as_of": a.get("progress_as_of"),
            "financial_progress_pct": None, "updated": r.get("source_updated_at"), "lines": lines}


def dq_flags(r: dict, today: date) -> list[dict]:
    a = r.get("attrs") or {}
    out = []
    from ..dates import to_date
    pa = to_date(a.get("progress_as_of"))
    if r.get("status_key") == "under_construction" and pa and (today - pa).days > 365:
        out.append({"flag": "progress_old", **item("sx.dq.progress_old", date=fmt_date(a.get("progress_as_of")))})
    if r.get("status_key") == "open_to_traffic" and r.get("physical_pct") is not None and r["physical_pct"] < 100:
        out.append({"flag": "opened_below_100", **item("sx.dq.opened_below_100", pct=fmt_pct(r["physical_pct"]))})
    if a.get("stage") == "proposed":
        out.append({"flag": "proposed_only", **item("sx.dq.proposed_only", agency=agency_label(r.get("agency")))})
    from . import state_expressway_common as sc
    ag = sc.agencies(sc.load_config()).get(r.get("agency") or "") or {}
    if ag and not ag.get("usable"):
        out.append({"flag": "agency_site_unreadable", **item("sx.dq.agency_site_unreadable", agency=agency_label(r.get("agency")))})
    return out


def card(r: dict, today: date) -> dict:
    flags = dq_flags(r, today)
    return {"status": status_block(r, today),
            "data_quality": {"flagged": bool(flags), "headline": t("sx.dq.headline", agency=agency_label(r.get("agency")))
                             if flags else None, "flags": flags},
            "what": what(r), "where": where(r), "who": who(r), "cost": cost(r), "when": when(r)}
