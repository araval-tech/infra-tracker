"""Plain-language fields for the state & city roads layers (strings `sh.*` in strings/en.json; no LLM).

The card has the shape of plain.card for NHAI packages ({status, data_quality, what, where, who, cost, when}) so the
site can reuse its components; the status uses the highway vocabulary (plain.STATUS_KEYS). Lateness is measured
against the date the source itself publishes (a contract's completion date, a programme's original closing date),
never invented. A lender programme that has "closed" is the lender's loan closing, not a claim that every road in it
is finished: the card says so.
"""

from __future__ import annotations

from datetime import date

from .. import plain
from ..plain import fmt_cr, fmt_date, fmt_km, fmt_pct, human_days  # noqa: F401 - re-exported

# every string this layer needs; strings/en.json holds the same keys (en.json wins when both have one)
STRINGS = {
    "sh.label": "State highways",
    "cr.label": "City roads",
    "scr.label": "State & city roads",
    "sh.note": "Built from the state body's own pages and the World Bank / ADB records of the programmes that pay for these roads.",
    "sh.source.lender_wb": "World Bank",
    "sh.source.lender_adb": "Asian Development Bank",
    "sh.source.agency": "{agency} website",
    "sh.source.curated": "curated correction",
    "sh.source.osm": "OpenStreetMap",
    "sh.kind.programme": "Programme",
    "sh.kind.package": "Package",
    "sh.kind.work": "Road work",
    "sh.status.closed": "Programme closed",
    "sh.status.proposed": "Proposed",
    "sh.what.programme": "A {lender}-assisted state road programme",
    "sh.what.programme_n": "A {lender}-assisted state road programme with {n} packages listed here",
    "sh.what.package_km": "A {km} km package of {parent}",
    "sh.what.package": "A package of {parent}",
    "sh.what.package_sh": "Work on SH-{sh} under {parent}",
    "sh.what.work_km": "A {km} km state road work",
    "sh.what.work": "A state road work",
    "sh.what.on_sh": " on SH-{sh}",
    "sh.who.agency": "{agency} is building it",
    "sh.who.contractor": "{agency} is building it; the contractor is {contractor}",
    "sh.who.concessionaire": "{agency} is building it; the concessionaire is {contractor}",
    "sh.who.withheld": "{agency} is building it; the contractor is an individual (name not shown)",
    "sh.who.lender": "Paid partly by a {lender} loan",
    "sh.cost.inr": "₹{cost} crore ({label}, {source})",
    "sh.cost.usd": "US${usd} million ({what}, {lender})",
    "sh.cost.usd.total_project_cost": "total programme cost",
    "sh.cost.usd.loan": "loan",
    "sh.when.approved": "Approved {date}",
    "sh.when.work_start": "Work started {date}",
    "sh.when.award": "Contract awarded {date}",
    "sh.when.loan_signed": "Loan signed {date}",
    "sh.when.scheduled": "Due {date}",
    "sh.when.closing_original": "Loan due to close {date}",
    "sh.when.closing_now": "Loan now due to close {date}",
    "sh.when.closed": "Loan closed {date}",
    "sh.when.completed": "Completed {date}",
    "sh.when.terminated": "Contract terminated {date}",
    "sh.when.progress": "{pct}% done (as on {date})",
    "sh.when.disbursed": "{pct}% of the loan paid out",
    "sh.late.no_date": "{agency} has not published a completion date.",
    "sh.late.by": "Late by {human}, against the date {agency} published.",
    "sh.late.on_time": "Not past its published completion date.",
    "sh.done.late": "Finished {human} after its contract completion date ({target}).",
    "sh.done.on_time": "Finished by its contract completion date ({target}).",
    "sh.prog.extended": "The loan's closing date moved by {human}: from {old} to {new}.",
    "sh.prog.past_closing": "The loan's closing date ({date}, {lender}) has passed; the lender still lists the programme as active.",
    "sh.prog.closing_ahead": "The loan is due to close {date} ({lender}).",
    "sh.prog.closed_note": "The lender's loan has closed; that does not mean every road in it is finished.",
    "sh.dq.headline": "Read this with care",
    "sh.dq.progress_old": "The last progress figure is from {date}.",
    "sh.dq.programme_closed": "Programme closed at the lender; road-by-road completion is not published here.",
    "sh.dq.status_from_parent": "Status is the programme's; the lender does not publish it per road.",
    "sh.dq.agency_site_unreadable": "{agency}'s own website could not be read; the facts come from lender records.",
    "sh.dq.curated_entry": "Entered by hand from an official page (see the sources); {agency}'s own website could not be read, so anything not stated there is not known.",
    "sh.source.tender": "tender portal (the tender notice)",
    "sh.tender.tender_out": "Tender out",
    "sh.tender.bids_closed": "Bids closed",
    "sh.tender.awarded": "Awarded",
    "sh.tender.tender_out.long": "Tender out: bids are being invited",
    "sh.tender.bids_closed.long": "Bids closed: the result is not published on the portal's open pages",
    "sh.tender.awarded.long": "Awarded, as the tender record shows",
    "sh.what.from_tender": "From a tender notice: {what}",
    "sh.who.tender": "{agency} invited the tender; no builder is known yet",
    "sh.cost.tender": "₹{cost} crore (the value published in the tender notice: an estimate, not a contract amount)",
    "sh.when.tender_published": "Tender published {date}",
    "sh.when.tender_closing": "Bids due {date}",
    "sh.dq.from_tender": "This record comes from a tender notice only. No agency has published its progress, so work started, progress and completion are not known.",
    "cr.structure.sea_link": "sea bridge",
    "cr.structure.elevated": "elevated road",
    "cr.structure.underpass": "underpass",
    "sh.dq.progress_page_date": "The page gives no date for this progress figure; it is the date we read the page.",
    "sh.hist.listed": "First listed here",
    "sh.change": "{field}: {old} → {new}",
    "sh.field.status_key": "Status", "sh.field.scheduled_completion": "Due date", "sh.field.cost_inr": "Cost",
    "sh.field.physical_pct": "Progress", "sh.field.actual_completion": "Completed on",
    "sh.ev.approved": "Approved ({source})", "sh.ev.signed": "Loan signed ({source})",
    "sh.ev.effective": "Loan became effective ({source})", "sh.ev.award": "Contract awarded ({source})",
    "sh.ev.work_start": "Work started ({source})", "sh.ev.target": "Due by {date} ({source})",
    "sh.ev.closing_original": "Loan first due to close {date} ({source})",
    "sh.ev.closing_revised": "Loan now due to close {date} ({source})", "sh.ev.closed": "Loan closed ({source})",
    "sh.ev.completed": "Completed ({source})", "sh.ev.terminated": "Contract terminated ({source})",
    "sh.ev.closing_extended": "Loan closing date moved from {old} to {new} ({source})",
    "sh.ev.progress": "{pct}% done ({source})", "sh.ev.listed": "Listed as a subproject ({source})",
    "sh.ev.cost": "₹{cost} crore: {label} ({source})",
    "sh.ev.opened_part": "Part opened to traffic ({source})",
    "sh.when.opened_part": "Part opened to traffic {date}",
    "cr.what.structure_km": "A {km} km {structure} in {city}",
    "cr.what.structure": "A {structure} in {city}",
    "cr.structure.flyover": "flyover", "cr.structure.rob": "rail over-bridge", "cr.structure.rub": "rail under-bridge / underpass",
    "cr.structure.bridge": "bridge", "cr.structure.river_bridge": "river bridge", "cr.structure.ring_road": "ring road",
    "cr.structure.coastal_road": "coastal road", "cr.structure.grade_separator": "grade separator",
    "cr.structure.corridor": "road corridor", "cr.structure.tunnel": "tunnel", "cr.structure.road": "road",
    "sh.cmp.comparable": "₹{a} crore → ₹{b} crore ({pct}%), same basis",
    "sh.cmp.not_comparable": "₹{a} crore ({a_label}) and ₹{b} crore ({b_label}) are different kinds of figure; not compared",
    "sh.geometry.none": "No line drawn: the route is not mapped yet.",
    "sh.geometry.osm_sh": "Line: the state highway as mapped by OpenStreetMap, cut to the stretch between the places named.",
    "sh.geometry.approximate": "Approximate line between the places named; not the alignment.",
    "sh.geometry.osm_named": "Line: the structure as mapped by OpenStreetMap.",
}


def t(key: str, **params) -> str:
    s = plain.strings()
    if key in s:
        return plain.t(key, **params)
    tmpl = STRINGS.get(key, key)
    try:
        return tmpl.format(**params)
    except (KeyError, IndexError):
        return tmpl


def item(key: str, **params) -> dict:
    return {"key": key, "params": params, "text": t(key, **params)}


LENDER_SOURCES = {"sh_wb": "sh.source.lender_wb", "sh_adb": "sh.source.lender_adb"}


def source_label(source: str | None, agency: str | None = None) -> str:
    if source in LENDER_SOURCES:
        return t(LENDER_SOURCES[source])
    if source == "sh_agency":
        return t("sh.source.agency", agency=agency_label(agency))
    if source == "curated":
        return t("sh.source.curated")
    if source == "sh_osm":
        return t("sh.source.osm")
    return source or ""


def agency_label(agency: str | None) -> str:
    k = f"agency.{(agency or '').lower()}"
    return plain.t(k) if k in plain.strings() else (agency or "")


def change_text(field: str, old, new) -> str:
    def v(x):
        if x in (None, "", [], {}):
            return plain.t("value.none")
        if field == "cost_inr":
            return f"₹{fmt_cr(x / 1e7)} crore"
        if field == "physical_pct":
            return f"{fmt_pct(x)}%"
        if field in ("scheduled_completion", "actual_completion"):
            return fmt_date(x) or str(x)
        if field == "status_key":
            return plain.t(f"status.{x}")
        return str(x)
    return t("sh.change", field=t(f"sh.field.{field}"), old=v(old), new=v(new))


def _human(days: int) -> str:
    return human_days(days) if days >= 30 else plain.plural("unit.day", days, n=days)


def status_block(r: dict, today: date) -> dict:
    a = r.get("attrs") or {}
    key = r.get("status_key") or "not_published"
    stage = a.get("stage")
    kind = a.get("kind")
    if kind == "programme" and key == "completed":
        label = t("sh.status.closed")
    elif key == "not_published" and stage == "proposed":
        label = t("sh.status.proposed")
    else:
        label = plain.t(f"status.{key}")
    late = days = text = None
    sched = r.get("scheduled_completion_date")
    if kind == "programme" and key in ("under_construction", "approved_not_awarded"):
        from .sh_registry import _end_of
        end = _end_of(sched)
        lender = _lender_name(a) or "lender"
        if end is not None:
            days = (today - end).days
            late = days > 0
            text = t("sh.prog.past_closing", date=fmt_date(sched), lender=lender) if late else \
                t("sh.prog.closing_ahead", date=fmt_date(sched), lender=lender)
            days = days if late else 0
    elif key in ("under_construction", "awarded_not_started", "approved_not_awarded"):
        from .sh_registry import _end_of
        end = _end_of(sched)
        if end is None:
            text = t("sh.late.no_date", agency=agency_label(r.get("agency")))
        else:
            days = (today - end).days
            late = days > 0
            text = t("sh.late.by", human=_human(days), agency=agency_label(r.get("agency"))) if late else t("sh.late.on_time")
            days = days if late else 0
    elif key == "completed" and kind != "programme" and a.get("done_vs_target_days") is not None:
        d = a["done_vs_target_days"]
        text = t("sh.done.late", human=_human(d), target=fmt_date(sched)) if d > 0 else t("sh.done.on_time", target=fmt_date(sched))
    if kind == "programme" and a.get("closing_extension_days"):
        ext = a["closing_extension_days"]
        new = a.get("actual_completion") or sched
        if ext > 0:
            moved = t("sh.prog.extended", human=_human(ext), old=fmt_date(a.get("closing_original")), new=fmt_date(new))
            text = t("sh.prog.then", a=text, b=moved) if text else moved  # = " ".join (2.19)
    if a.get("from_tender"):  # known only from its tender notice: say so, and only what the tender shows
        ts = a.get("tender_status") or "bids_closed"
        return {"key": key, "stage": stage, "label": t(f"sh.tender.{ts}"), "label_long": t(f"sh.tender.{ts}.long"),
                "raw": r.get("status_raw"), "late": None, "late_by_days": None, "late_text": None,
                "extension_days": None, "done_vs_target_days": None, "from_tender": True, "tender_status": ts}
    return {"key": key, "stage": stage, "label": label, "label_long": label, "raw": r.get("status_raw"), "late": late,
            "late_by_days": days if late is not None else None, "late_text": text,
            "extension_days": a.get("closing_extension_days"), "done_vs_target_days": a.get("done_vs_target_days")}


def _lender_name(a: dict) -> str:
    ls = ((a.get("lender") or {}).get("lenders") or [])
    return " and ".join(ls) if ls else ""


def what(r: dict) -> dict:
    a = r.get("attrs") or {}
    km = fmt_km(r.get("length_km"))
    kind = a.get("kind")
    shs = a.get("sh_numbers") or []
    if kind == "programme":
        n = a.get("n_packages")
        return item("sh.what.programme_n" if n else "sh.what.programme", lender=_lender_name(a) or "lender", n=n or 0)
    if kind == "package":
        if shs and not km:
            return item("sh.what.package_sh", sh=", ".join(shs), parent=r.get("corridor") or "")
        return item("sh.what.package_km" if km else "sh.what.package", km=km or "", parent=r.get("corridor") or "")
    if r.get("layer") == "city_road" or a.get("city"):
        sk = a.get("structure") or "road"
        it = item("cr.what.structure_km" if km else "cr.what.structure", km=km or "", structure=t(f"cr.structure.{sk}"),
                  city=a.get("city") or (r.get("districts") or [""])[0] or "")
        if a.get("from_tender"):
            it["text"] = t("sh.what.from_tender", what=it["text"])
        return it
    base = item("sh.what.work_km" if km else "sh.what.work", km=km or "")
    if shs:
        base["text"] = t("sh.what.with_sh", what=base["text"], sh=", SH-".join(shs))  # = text + sh.what.on_sh (2.19)
    if a.get("from_tender"):
        base["text"] = t("sh.what.from_tender", what=base["text"])
    return base


def where(r: dict) -> dict:
    return plain.where({**r, "constituencies": []})


def who(r: dict) -> dict:
    a = r.get("attrs") or {}
    ag = agency_label(r.get("agency"))
    if a.get("from_tender"):  # the body that invited the tender, by its full name; no builder is known
        ag = a.get("agency_name") or ag
        return {**item("sh.who.tender", agency=ag), "agency": r.get("agency"), "agency_label": ag, "contractor": None,
                "contractor_withheld": False, "lender": None, "corridor": None}
    if r.get("contractor"):
        main = item("sh.who.concessionaire" if a.get("contractor_role") == "concessionaire" else "sh.who.contractor",
                    agency=ag, contractor=r["contractor"])
    elif a.get("contractor_withheld"):
        main = item("sh.who.withheld", agency=ag)
    else:
        main = item("sh.who.agency", agency=ag)
    lender = item("sh.who.lender", lender=_lender_name(a)) if _lender_name(a) else None
    return {**main, "agency": r.get("agency"), "agency_label": ag, "contractor": r.get("contractor"),
            "contractor_withheld": bool(a.get("contractor_withheld")), "lender": lender, "corridor": r.get("corridor")}


def cost(r: dict) -> dict:
    a = r.get("attrs") or {}
    cr = r.get("cost_cr")
    lines = []
    if cr is not None and a.get("from_tender"):
        it = item("sh.cost.tender", cost=fmt_cr(cr))
        return {**it, "cost_cr": round(cr, 2), "amount_inr": r.get("cost_inr"), "basis_key": "tender_value",
                "currency": "INR", "lines": [it]}
    if cr is not None:
        f = (a.get("facts") or {}).get("cost_fact") or {}
        v = f.get("value") or {}
        lines.append(item("sh.cost.inr", cost=fmt_cr(cr), label=v.get("label") or "", source=source_label(f.get("source"), r.get("agency"))))
    for what_, amt in ((a.get("lender") or {}).get("amounts_usd_m") or {}).items():
        lines.append(item("sh.cost.usd", usd=f"{amt['usd_m']:,.1f}".rstrip("0").rstrip("."), what=t(f"sh.cost.usd.{what_}"),
                          lender=amt.get("lender") or ""))
    if not lines:
        return {**plain.item("cost.none"), "cost_cr": None, "amount_inr": None, "basis_key": None, "lines": []}
    return {**lines[0], "cost_cr": round(cr, 2) if cr is not None else None, "amount_inr": r.get("cost_inr"),
            "basis_key": a.get("cost_basis_key"), "lines": lines}


def when(r: dict) -> dict:
    a = r.get("attrs") or {}
    kind = a.get("kind")
    lines = []
    if a.get("from_tender"):
        if a.get("tender_published"):
            lines.append(item("sh.when.tender_published", date=fmt_date(a["tender_published"])))
        if a.get("tender_closing"):
            lines.append(item("sh.when.tender_closing", date=fmt_date(a["tender_closing"])))
    if a.get("approved_date"):
        lines.append(item("sh.when.approved", date=fmt_date(a["approved_date"])))
    if r.get("loa_date"):
        lines.append(item("sh.when.loan_signed" if kind == "programme" else "sh.when.award", date=fmt_date(r["loa_date"])))
    if r.get("appointed_date") and kind != "programme":
        lines.append(item("sh.when.work_start", date=fmt_date(r["appointed_date"])))
    if kind == "programme":
        if a.get("closing_original"):
            lines.append(item("sh.when.closing_original", date=fmt_date(a["closing_original"])))
        if r.get("scheduled_completion_date") and r["scheduled_completion_date"] != a.get("closing_original") and not a.get("actual_completion"):
            lines.append(item("sh.when.closing_now", date=fmt_date(r["scheduled_completion_date"])))
        if a.get("actual_completion"):
            lines.append(item("sh.when.closed", date=fmt_date(a["actual_completion"])))
        disb = (a.get("lender") or {}).get("disbursed_pct")
        if disb is not None:
            lines.append(item("sh.when.disbursed", pct=fmt_pct(disb)))
    else:
        if r.get("scheduled_completion_date"):
            lines.append(item("sh.when.scheduled", date=fmt_date(r["scheduled_completion_date"])))
        if a.get("actual_completion"):
            lines.append(item("sh.when.completed", date=fmt_date(a["actual_completion"])))
        if a.get("terminated_date"):
            lines.append(item("sh.when.terminated", date=fmt_date(a["terminated_date"])))
        if a.get("opened_part"):
            lines.append(item("sh.when.opened_part", date=fmt_date(a["opened_part"])))
        if r.get("physical_pct") is not None:
            lines.append(item("sh.when.progress", pct=fmt_pct(r["physical_pct"]), date=fmt_date(a.get("progress_as_of")) or "?"))
    return {"approved": a.get("approved_date"), "award": r.get("loa_date"), "start": r.get("appointed_date"),
            "scheduled_completion": r.get("scheduled_completion_date"), "completed": a.get("actual_completion"),
            "closing_original": a.get("closing_original"), "progress_pct": r.get("physical_pct"),
            "progress_as_of": a.get("progress_as_of"), "updated": r.get("source_updated_at"), "lines": lines}


def dq_flags(r: dict, today: date, usable: bool) -> list[dict]:
    from ..dates import to_date
    a = r.get("attrs") or {}
    out = []
    pa = to_date(a.get("progress_as_of"))
    if r.get("status_key") == "under_construction" and pa and (today - pa).days > 365:
        out.append({"flag": "progress_old", **item("sh.dq.progress_old", date=fmt_date(a.get("progress_as_of")))})
    if r.get("physical_pct") is not None and a.get("progress_date_from") == "page_read":
        out.append({"flag": "progress_page_date", **item("sh.dq.progress_page_date")})
    if a.get("kind") == "programme" and r.get("status_key") == "completed":
        out.append({"flag": "programme_closed", **item("sh.dq.programme_closed")})
    if a.get("kind") == "package" and (r.get("status_raw") or "").startswith(r.get("status_key") or "?") and \
            ((a.get("facts") or {}).get("status_fact") or {}).get("field") == "lender_status":
        out.append({"flag": "status_from_parent", **item("sh.dq.status_from_parent")})
    if a.get("from_tender"):
        return [{"flag": "from_tender", **item("sh.dq.from_tender")}]
    if a.get("curated_entry"):
        out.append({"flag": "curated_entry", **item("sh.dq.curated_entry", agency=agency_label(r.get("agency")))})
    elif not usable:
        out.append({"flag": "agency_site_unreadable", **item("sh.dq.agency_site_unreadable", agency=agency_label(r.get("agency")))})
    return out


def card(r: dict, today: date, usable: bool = True) -> dict:
    flags = dq_flags(r, today, usable)
    return {"status": status_block(r, today),
            "data_quality": {"flagged": bool(flags), "headline": t("sh.dq.headline") if flags else None, "flags": flags},
            "what": what(r), "where": where(r), "who": who(r), "cost": cost(r), "when": when(r)}
