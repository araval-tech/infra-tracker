"""Plain-language fields for rail projects (deterministic; every sentence is a key in strings/en.json, `rail.*`).

Status (rail.status.<key>):
  sanctioned              approved (Cabinet / CCEA); no source reports work on the ground yet
  sanctioned_not_started  a source says work has not started: the newest status cell says it is under land
                          acquisition, and nothing reports work (progress, a section under way or open)
  under_construction      Parliament lists it among projects "taken up"; with sections commissioned it is partly
                          commissioned instead
  partly_commissioned     some sections reported commissioned: "X of Y km open"
  commissioned            listed as completed / fully commissioned by an official source
  dropped                 the newest official answer says it is not taken forward; never late
  not_published           no status in any source
  announced               announced by the government (Budget speech / PIB / Parliament); not sanctioned
  survey                  Parliament lists it among the surveys taken up; no project report or sanction yet
  dpr                     the detailed project report is being prepared (an official source says so); not sanctioned
  Announced and DPR-stage projects have no completion date and are never late.
Late: a project that is not commissioned is late when its current official target has passed: the newest official
statement of the completion date (rail_registry.current_target): MoSPI's Flash Report's current date where the report
lists the work, else PIB's "to be completed by 2029-30" (= end of March 2030) or "in N years" from the approval date.
Always with the caveat that a revised target may have been set since.
"""

from __future__ import annotations

from datetime import date

from .. import plain
from ..dates import to_date

t = plain.t
item = plain.item
fmt_cr = plain.fmt_cr
fmt_km = plain.fmt_km
fmt_date = plain.fmt_date
fmt_pct = plain.fmt_pct


def fmt_cr_whole(cr: float | None) -> str | None:
    """₹ crore without trailing zeros: 2192.0 -> '2,192', 1332.47 -> '1,332.47'."""
    if cr is None:
        return None
    return plain.indian_group(cr, 2 if round(cr, 2) % 1 else 0)


def fmt_cr_words(cr: float | None) -> str | None:
    """A large figure as spoken: 1600000 crore -> '16 lakh crore'; below one lakh crore -> '12,345 crore'."""
    if cr is None:
        return None
    if cr >= 1e5:
        v = cr / 1e5
        return f"{v:g} lakh crore" if v == round(v, 2) else f"{round(v, 2)} lakh crore"
    return f"{fmt_cr_whole(cr)} crore"


def source_label(source: str | None) -> str:
    key = f"rail.source.{source}"
    return t(key) if key in plain.strings() else (source or "")


def body_label(body: str | None) -> str:
    return t({"CCEA": "rail.body.ccea", "Union Cabinet": "rail.body.cabinet"}.get(body or "", "rail.body.government"))


def target_text(v: dict | None) -> str:
    if not v or not v.get("date"):
        return t("rail.when.target_none")
    if v.get("basis") == "fy_end" and v.get("fy"):
        return t("rail.when.target_fy", fy=v["fy"], date=fmt_date(v["date"]))
    if v.get("basis") == "years_from_approval" and v.get("years"):
        return t("rail.when.target_years", years=v["years"], date=fmt_date(v["date"]))
    if v.get("basis") == "original" or v.get("of") == "original":
        # MoSPI's Flash Report: the original date of completion (sources/mospi_transit.py), also where it is the
        # report's current date because its revised date was not a possible one (current_doc)
        return t("rail.when.target_original", date=fmt_date(v["date"]))
    return t("rail.when.target", date=fmt_date(v["date"]))


def change_text(field: str, old, new) -> str:
    def cr(v):
        return fmt_cr(v / 1e7) if v else t("value.none")
    if field == "status_key":
        return t("rail.hist.status", old=t(f"rail.status.{old}") if old else t("value.none"), new=t(f"rail.status.{new}"))
    if field == "target_completion":
        if old and new:
            from ..dates import days_between
            return t("rail.hist.target_moved", old=fmt_date(old), new=fmt_date(new), delta=plain.human_delta(days_between(new, old) or 0))
        return t("rail.hist.target_set", new=fmt_date(new)) if new else t("rail.hist.target_removed", old=fmt_date(old))
    if field in ("latest_cost_inr", "sanctioned_cost_inr"):
        label = t(f"rail.field.{field}")
        if old and new:
            return t("rail.hist.cost_changed", label=label, old=cr(old), new=cr(new), pct=f"{(new - old) / old * 100:+.1f}")
        return t("rail.hist.cost_set", label=label, new=cr(new)) if new else t("rail.hist.cost_removed", label=label, old=cr(old))
    if field == "commissioned_km":
        return t("rail.hist.commissioned", old=fmt_km(old) or "0", new=fmt_km(new) or "0")
    label = t(f"rail.field.{field}") if f"rail.field.{field}" in plain.strings() else field
    fmt = (lambda v: plain.join_list([str(x) for x in v]) if isinstance(v, list) else
           (fmt_date(v) if isinstance(v, str) and field.endswith(("date", "as_of", "completion")) else str(v)))
    if old in (None, "", []):
        return t("hist.field_set", label=label, new=fmt(new))
    if new in (None, "", []):
        return t("hist.field_removed", label=label, old=fmt(old))
    return t("hist.field", label=label, old=fmt(old), new=fmt(new))


# ---------------------------------------------------------------------------
# card fields
# ---------------------------------------------------------------------------

NOT_APPROVED = ("announced", "survey", "dpr")


def what(r: dict) -> dict:
    kind = r.get("kind") or "unknown"
    km = fmt_km(r.get("length_km"))
    planned = ".planned" if r.get("status_key") in NOT_APPROVED and f"rail.what.{kind}.planned" in plain.strings() else ""
    key = f"rail.what.{kind}{planned}" if km else f"rail.what.{kind}{planned}.no_km"
    if key not in plain.strings():
        key = "rail.what.unknown" if km else "rail.what.unknown.no_km"
    base = item(key, km=km) if km else item(key)
    out = {**base, "kind": kind, "kind_label": t(f"rail.kind.{kind}")}
    if km and r.get("length_tentative"):
        lf = r.get("length") or {}
        out["note"] = t("rail.what.length_tentative", source=source_label(lf.get("source")),
                        date=fmt_date(lf.get("as_of")) or "—")
        out["text"] = t("rail.what.with_note", what=out["text"], note=out["note"])  # "{what}. {note}" (2.19)
    return out


def where(r: dict) -> dict:
    states, districts = r.get("states") or [], r.get("districts") or []
    out = plain.where({"states": states, "districts": districts, "constituencies": []})
    if r.get("states_partly"):
        out["note"] = t("rail.where.fully_or_partly")
    elif r.get("state_source") == "map":
        out["note"] = t("rail.where.from_map")
    return out


def who(r: dict) -> dict:
    lines = []
    if r.get("approving_body") and r.get("sanction_date"):
        lines.append(item("rail.who.approved", body=body_label(r["approving_body"]), date=fmt_date(r["sanction_date"])))
    elif r.get("sanction_fy"):
        lines.append(item("rail.who.sanctioned_fy", fy=r["sanction_fy"]))
    if r.get("budget_fy") and not r.get("sanction_date"):
        lines.append(item("rail.who.budget_fy", fy=r["budget_fy"]))
    if r.get("executing_agency"):
        lines.append(item("rail.who.agency", agency=r["executing_agency"]))
    elif r.get("dpr_agency"):
        lines.append(item("rail.who.dpr_by", agency=r["dpr_agency"]))
    if r.get("zone") and r["zone"] != "ir":
        lines.append(item("rail.who.zone", zone=t(f"rail.zone.{r['zone']}") if f"rail.zone.{r['zone']}" in plain.strings()
                          else r["zone"].upper()))
    main = lines[0] if lines else item("rail.who.none")
    return {**main, "lines": lines, "executing_agency": r.get("executing_agency"), "dpr_agency": r.get("dpr_agency"),
            "zone": r.get("zone"),
            "approving_body": r.get("approving_body"), "sanction_date": r.get("sanction_date")}


def cost(r: dict) -> dict:
    sanc, latest = r.get("sanctioned_cost_inr"), r.get("latest_cost_inr")
    lines = []
    sf, lf, cf = r.get("sanctioned") or {}, r.get("latest_cost") or {}, r.get("combined") or {}
    if sanc:
        lines.append(item("rail.cost.sanctioned", cost=fmt_cr(sanc / 1e7), source=source_label(sf.get("source")),
                          date=fmt_date(sf.get("as_of")) or "—"))
    if latest:
        lines.append(item("rail.cost.latest", cost=fmt_cr(latest / 1e7), source=source_label(lf.get("source")),
                          date=fmt_date(lf.get("as_of")) or "—"))
    rev = None
    # a revision: the newer official figure differs by at least ₹1 crore and 0.5% (rounding in Parliament tables
    # turns 1,332.47 into 1,332)
    if sanc and latest and abs(latest - sanc) >= max(1e7, 0.005 * sanc) and (lf.get("as_of") or "") >= (sf.get("as_of") or ""):
        pct = (latest - sanc) / sanc * 100
        # Cabinet releases often give the completion cost (with escalation); Lok Sabha tables list the project's
        # cost estimate. A later, higher figure is a revision on any basis; a lower one may only be that difference.
        comparable = pct > 0
        rev = {"delta_cr": round((latest - sanc) / 1e7, 2), "pct": round(pct, 1), "comparable": comparable,
               "note": None if comparable else t("rail.cost.basis_note")}
        lines.append(item("rail.cost.revised_up", delta=fmt_cr(abs(latest - sanc) / 1e7), pct=f"{abs(pct):.1f}")
                     if comparable else item("rail.cost.differs_down", delta=fmt_cr(abs(latest - sanc) / 1e7),
                                             pct=f"{abs(pct):.1f}"))
    if not sanc and cf.get("value"):
        v = cf["value"]
        lines.append(item("rail.cost.combined_reported", cost=fmt_cr(v["cost_cr"]), corridors=v["corridors"],
                          source=source_label(cf.get("source")), date=fmt_date(cf.get("as_of")) or "—")
                     if v.get("corridors") else
                     item("rail.cost.combined", cost=fmt_cr(v["cost_cr"]), n=v.get("n_projects") or "?",
                          date=fmt_date(cf.get("as_of")) or "—"))
    est = (r.get("combined_estimate") or {}).get("value") if r.get("combined_estimate") else None
    if not sanc and not latest and est:
        ef = r["combined_estimate"]
        lines.append(item("rail.cost.estimate_combined", n=est.get("n") or "?", cost=fmt_cr_words(est["cost_cr"]),
                          km=plain.indian_group(est["km"], 0) if est.get("km") else "?", source=source_label(ef.get("source")),
                          date=fmt_date(ef.get("as_of")) or "—"))
    shown = latest or sanc
    main = lines[0] if lines else item("rail.cost.none")
    if latest and sanc:
        main = lines[1]
    return {**main, "lines": lines, "cost_cr": round(shown / 1e7, 2) if shown else None, "amount_inr": shown,
            "basis": "total_project_cost" if shown else None, "sanctioned_cr": round(sanc / 1e7, 2) if sanc else None,
            "latest_cr": round(latest / 1e7, 2) if latest else None, "revision": rev,
            "combined_cr": (cf.get("value") or {}).get("cost_cr") if cf else None,
            "estimate_combined": ({**est, "source": r["combined_estimate"].get("source"),
                                   "url": r["combined_estimate"].get("url"), "as_of": r["combined_estimate"].get("as_of"),
                                   "quote": r["combined_estimate"].get("quote")} if est and not sanc and not latest else None)}


def when(r: dict) -> dict:
    lines = []
    if r.get("sanction_date"):
        lines.append(item("rail.when.sanctioned", date=fmt_date(r["sanction_date"])))
    tv = (r.get("target") or {}).get("value") if r.get("target") else None
    if tv:
        lines.append({**item("rail.when.target_line", target=target_text(tv),
                             source=source_label((r.get("target") or {}).get("source")))})
    if r.get("commissioned_km") is not None and r.get("length_km"):
        lines.append(item("rail.when.commissioned_km", done=fmt_km(r["commissioned_km"]), total=fmt_km(r["length_km"])))
    for s in r.get("sections") or []:
        key = {"commissioned": "rail.when.section_commissioned", "land_acquisition": "rail.when.section_land",
               "in_progress": "rail.when.section_progress"}.get(s.get("status"), "rail.when.section_other")
        lines.append(item(key, section=s["name"], km=fmt_km(s.get("km")) or "?", status=s.get("status_raw") or ""))
    if r.get("expenditure_inr"):
        ef = r.get("expenditure") or {}
        upto = (ef.get("value") or {}).get("upto")
        lines.append(item("rail.when.expenditure", cost=fmt_cr(r["expenditure_inr"] / 1e7),
                          upto=upto or fmt_date(ef.get("as_of")) or "—"))
    if r.get("source_updated_at"):
        lines.append(item("rail.when.updated", date=fmt_date(r["source_updated_at"][:10])))
    return {"sanctioned": r.get("sanction_date"), "target_completion": r.get("target_completion"),
            "commissioned_km": r.get("commissioned_km"), "progress_pct": r.get("physical_pct"),
            "updated": r.get("source_updated_at"), "lines": lines}


def status_block(r: dict, today: date) -> dict:
    key = r.get("status_key") or "not_published"
    sf = r.get("status") or {}
    as_of = sf.get("as_of") or r.get("status_as_of")
    story = None
    done, total = r.get("commissioned_km"), r.get("length_km")
    pi = r.get("progress_items") or {}
    if key == "under_construction" and pi.get("girder") and total:
        story = item("rail.story.hsr_progress", piers=fmt_km((pi.get("pier") or {}).get("km")) or "?",
                     girders=fmt_km(pi["girder"]["km"]), track=fmt_km((pi.get("track bed") or {}).get("km")) or "?",
                     total=fmt_km(total), source=source_label(pi["girder"].get("source")),
                     date=fmt_date(pi["girder"].get("as_of")) or "—")
    elif key == "under_construction":
        story = item("rail.story.under_construction_km", done=fmt_km(done), total=fmt_km(total)) if done and total else \
            item("rail.story.under_construction", source=source_label(sf.get("source")), date=fmt_date(as_of) or "—")
    elif key == "partly_commissioned":
        story = item("rail.story.partly", done=fmt_km(done) or "?", total=fmt_km(total) or "?")
    elif key == "commissioned":
        story = item("rail.story.commissioned", source=source_label(sf.get("source")), date=fmt_date(as_of) or "—")
    elif key == "sanctioned" and not r.get("sanction_date"):
        # approved by a list of the Railways (land-delayed works), no approval date published
        story = item("rail.story.sanctioned_listed", source=source_label(sf.get("source")), date=fmt_date(as_of) or "—")
    elif key == "sanctioned":
        story = item("rail.story.sanctioned", body=body_label(r.get("approving_body")),
                     date=fmt_date(r.get("sanction_date")) or "—")
    elif key == "sanctioned_not_started":
        # the cell said "Under land acquisition", or only "Recently sanctioned" (no land claimed then)
        recent = (sf.get("value") if isinstance(sf, dict) else None) == "recent"
        story = item("rail.story.recently_sanctioned" if recent else "rail.story.land_stage",
                     source=source_label(sf.get("source")), date=fmt_date(as_of) or "—")
    elif key == "dropped":
        story = item("rail.story.dropped", source=source_label(sf.get("source")), date=fmt_date(as_of) or "—")
    elif key in NOT_APPROVED:
        story = item(f"rail.story.{key}", source=source_label(sf.get("source")), date=fmt_date(as_of) or "—")
    late, days = r.get("late"), r.get("late_by_days")
    out = {"key": key, "label": t(f"rail.status.{key}"), "label_long": t(f"rail.status.{key}.long"), "raw": r.get("status_raw"),
           "as_of": as_of, "source": sf.get("source"), "source_url": sf.get("url"), "story": story,
           "late": late, "late_by_days": days, "late_text": None, "late_caveat": None}
    tv = (r.get("target") or {}).get("value") if r.get("target") else None
    if key in NOT_APPROVED:
        out["late"], out["late_by_days"] = None, None
        out["late_text"] = t("rail.late.not_approved")
    elif key == "dropped":
        out["late"], out["late_by_days"] = None, None
    elif key not in ("commissioned", "not_published"):
        if late is None:
            out["late_text"] = t("rail.late.no_target")
        elif late:
            by = t("late.by_human", human=plain.human_days(days), days=days) if days >= 30 else plain.plural("late.by_days", days, days=days)
            cav = t("rail.late.caveat", source=source_label((r.get("target") or {}).get("source")),
                    date=fmt_date((r.get("target") or {}).get("as_of")) or "—")
            out["late_text"] = t("rail.late.full", late_by=by, target=target_text(tv), caveat=cav)
            out["late_caveat"] = cav
        else:
            out["late_text"] = t("rail.late.on_time", target=target_text(tv))
    return out


def card(r: dict, today: date) -> dict:
    return {"status": status_block(r, today), "what": what(r), "where": where(r), "who": who(r), "cost": cost(r),
            "when": when(r)}
