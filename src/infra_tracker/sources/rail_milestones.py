"""Rail projects -> milestone evidence (milestones.py; docs/milestones.md). Mode "hsr" for agency hsr (the bullet-train
corridors), "rail" for Indian Railways works and the DFCs.

Only what the rail registry already holds feeds a step: the project's facts (rail_facts: PIB, Lok Sabha, agency
pages; each with its document, quote and whether the quote was found verbatim), the resolved row (status, sections,
progress), the tenders linked to it (tender_project_links, linker "rail", accepted) and sourced corrections
(config/corrections.toml, applied to enrich_events as extractor "curated").

    announced      `ms` facts (Budget 2026-27 lists, rail_hsr); curated "announcement" (the Budget speech)
    survey         `ms` facts (survey / DPR undertaken, LiDAR survey started, FLS completed for the MAHSR)
    dpr            `ms` facts (DPR assigned / in different stages / being prepared / not finalised)
    dpr_approved   (hsr) `ms` facts when a source says so; otherwise not yet while the DPR is under way
    sanction       Cabinet / CCEA approval (sanction_date + approving body), "sanctioned in <FY>" (sanction_fy), a
                   Cabinet release about the project (status_hint), `ms` sanction facts ("None of the above corridor
                   is sanctioned" = not yet; "sanctioned ... in December, 2015" = done); figure = sanctioned cost
    land           aggregate official figures only: `ms` land facts ("about 1193 ha of 1396 ha", "Entire land (1389.5
                   Ha.) ... acquired"), land_note facts; a section reported "land acquisition in progress"
    clearances     (hsr) `ms` facts ("All Statutory Clearances ... obtained")
    tenders        linked tenders (count, published value, items); tier "derived"
    awarded        `ms` facts ("Out of total 28 tender packages, 24 ... awarded"); curated awards
    works          Parliament "taken up" lists = under way, completed lists = done; progress % / HSR progress items
                   as the figure
    sections_open  sections reported commissioned / km commissioned ("X of Y km"), completed = done; an official
                   "first service expected in <month>" = not yet
Facts from community sources (OpenStreetMap, Wikipedia) never reach a step; news facts carry tier "news".
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from sqlalchemy import select

from .. import db, milestones as M, plain
from . import rail_plain as rp
from ..tender_status import row_status, run_day

LINKER = "rail"
NOTE_KEYS = {"not_finalised": "ms.note.not_finalised", "none_sanctioned": "ms.note.none_sanctioned",
             "lidar": "ms.note.lidar", "decision_pending": "ms.note.decision_pending"}


def mode_of(r: dict) -> str:
    return "hsr" if r.get("agency") == "hsr" else "rail"


def _tier(f: dict) -> str | None:
    k = f.get("source_kind")
    if k == "official":
        return "official"
    if k == "news":
        return "news"
    return None  # config / community facts never make a step


def _src(f: dict) -> dict:
    return {"source": f.get("source"), "source_label": rp.source_label(f.get("source")), "url": f.get("source_url"),
            "quote": f.get("evidence"), "quote_verified": f.get("quote_verified"), "tier": _tier(f)}


def _fmt_ha(v) -> str:
    return plain.indian_group(v, 1 if v and v % 1 else 0)


def ms_fact_evidence(f: dict) -> dict | None:
    """A `ms` fact (rail_hsr / the MAHSR status sentences) -> evidence."""
    v = f.get("value") or {}
    tier = _tier(f)
    if not tier or v.get("step") not in M.MODES["hsr"] or v.get("state") not in ("done", "partial", "not_yet"):
        return None
    notes = []
    if v.get("note") in NOTE_KEYS:
        notes.append(plain.t(NOTE_KEYS[v["note"]]))
    if v.get("part_of"):
        notes.append(plain.t("ms.note.part_of", corridor=v["part_of"]))
    if v.get("expected"):
        notes.append(plain.t("ms.note.expected", date=rp.fmt_date(v["expected"])))
    figure = unit = figure_text = None
    if v.get("step") == "land" and v.get("total"):
        if v.get("done") is not None:
            figure, unit = round(v["done"] / v["total"] * 100, 1), "%"
            figure_text = plain.t("ms.fig.land_ha", done=_fmt_ha(v["done"]), total=_fmt_ha(v["total"]))
        else:
            figure, unit = 100.0, "%"
            figure_text = plain.t("ms.fig.land_all", total=_fmt_ha(v["total"]))
    elif v.get("step") == "awarded" and v.get("total"):
        figure, unit = v.get("done"), "packages"
        figure_text = plain.t("ms.fig.packages_of", done=v.get("done"), total=v["total"])
    return M.ev(v["step"], v["state"], date=v.get("date") or f.get("as_of"),
                date_kind="actual" if v.get("date") else "reported", figure=figure, unit=unit, figure_text=figure_text,
                note=_semi(notes), **{k: x for k, x in _src(f).items() if k != "tier"}, tier=tier)


def _semi(notes: list) -> str | None:
    """Notes joined with "; ", as a chain of ms.join_semi ("{a}; {b}", 2.19) so the result keeps its structure."""
    notes = [n for n in notes if n]
    if not notes:
        return None
    out = notes[0]
    for n in notes[1:]:
        out = plain.t("ms.join_semi", a=out, b=n)
    return out


def evidence(r: dict, facts: list[dict], *, tenders: list[dict] | None = None, curated: list[dict] | None = None) -> list[dict]:
    """Evidence for one rail project (export row `r` from rail_export.load, its rail_facts rows)."""
    out: list[dict] = []
    for c in curated or []:
        e = curated_evidence(c)
        if e:
            out.append(e)
    by = defaultdict(list)
    for f in facts:
        by[f["field"]].append(f)
    for f in by["ms"]:
        e = ms_fact_evidence(f)
        if e:
            out.append(e)
    # sanction
    sanc_cr = round(r["sanctioned_cost_inr"] / 1e7, 2) if r.get("sanctioned_cost_inr") else None
    sanc_txt = plain.t("ms.fig.cost", cost=rp.fmt_cr_whole(sanc_cr)) if sanc_cr else None
    tgt = r.get("target_completion")
    tgt_note = plain.t("ms.note.target", date=rp.fmt_date(tgt)) if tgt else None
    for f in by["sanction_date"]:
        if _tier(f):
            out.append(M.ev("sanction", "done", date=f["value"], figure=sanc_cr, unit="crore" if sanc_cr else None,
                            figure_text=sanc_txt, note=tgt_note, **_kw(f)))
    for f in by["sanction_fy"]:
        if _tier(f):
            out.append(M.ev("sanction", "done", date=None, figure_text=plain.t("ms.fig.fy", fy=f["value"]),
                            note=tgt_note, **_kw(f)))
    for f in by["status_hint"]:
        if _tier(f) and f["value"] == "sanctioned":
            out.append(M.ev("sanction", "done", date=f.get("as_of"), date_kind="reported", figure=sanc_cr,
                            unit="crore" if sanc_cr else None, figure_text=sanc_txt, note=tgt_note, **_kw(f)))
    # land: aggregate official statements only
    for f in by["land_note"]:
        if _tier(f) == "official":
            out.append(M.ev("land", "done", date=f.get("as_of"), date_kind="reported", **_kw(f)))
    for s in r.get("sections") or []:
        if s.get("status") == "land_acquisition" and s.get("url"):
            out.append(M.ev("land", "partial", date=s.get("as_of"), date_kind="reported", note=s.get("name"),
                            source=s.get("source"), source_label=rp.source_label(s.get("source")), url=s.get("url")))
    # works
    pct = r.get("physical_pct") if r.get("commissioned_km") is not None else None  # the share of the length that is open
    for f in by["progress_pct"]:
        if _tier(f) == "official":
            out.append(M.ev("works", "partial", date=f.get("as_of"), date_kind="reported", figure=f["value"], unit="%",
                            figure_text=plain.t("ms.fig.pct", pct=rp.fmt_pct(f["value"])), **_kw(f)))
    pi = r.get("progress_items") or {}
    prog_txt = None
    if pi.get("girder") and r.get("length_km"):
        prog_txt = plain.t("rail.story.hsr_progress", piers=rp.fmt_km((pi.get("pier") or {}).get("km")) or "?",
                           girders=rp.fmt_km(pi["girder"]["km"]), track=rp.fmt_km((pi.get("track bed") or {}).get("km")) or "?",
                           total=rp.fmt_km(r["length_km"]), source=rp.source_label(pi["girder"].get("source")),
                           date=rp.fmt_date(pi["girder"].get("as_of")) or "—")
    for f in by["list_status"]:
        if not _tier(f):
            continue
        if f["value"] == "taken_up":
            out.append(M.ev("works", "partial", date=f.get("as_of"), date_kind="reported",
                            figure=pct, unit="%" if pct is not None else None,
                            figure_text=prog_txt or (plain.t("ms.fig.pct", pct=rp.fmt_pct(pct)) if pct else None),
                            note=plain.t("ms.note.taken_up") if not prog_txt else None, **_kw(f)))
        elif f["value"] == "completed":
            out.append(M.ev("works", "done", date=f.get("as_of"), date_kind="reported", **_kw(f)))
            # the first report of full completion dates the step; the length it stands for goes with it
            dk, tk = r.get("commissioned_km"), r.get("length_km")
            full = bool(dk and tk and dk >= tk - 0.5)
            out.append(M.ev("sections_open", "done", date=f.get("as_of"), date_kind="reported",
                            figure=dk if full else None, unit="km" if full else None,
                            figure_text=plain.t("ms.fig.km_of", done=rp.fmt_km(dk), total=rp.fmt_km(tk)) if full else None,
                            **_kw(f)))
    if r.get("status_key") == "sanctioned_not_started" and (r.get("status") or {}).get("url"):
        st = r["status"]
        out.append(M.ev("works", "not_yet", date=st.get("as_of"), date_kind="reported", source=st.get("source"),
                        source_label=rp.source_label(st.get("source")), url=st.get("url"), quote=st.get("quote"),
                        quote_verified=st.get("quote_verified")))
    # sections open
    done_km, total = r.get("commissioned_km"), r.get("length_km")
    open_secs = [s for s in r.get("sections") or [] if s.get("status") == "commissioned" and s.get("url")]
    if done_km and total:
        st = "done" if done_km >= total - 0.5 else "partial"
        ref = max(open_secs, key=lambda s: s.get("as_of") or "") if open_secs else {}
        # the report that gives THIS figure, not the first one that ever counted kilometres: "1506 of 1506 km" is
        # dated by the first answer that reports that much (2026), not by a 2023 answer that said 1046 km
        def _done(f):
            v = f.get("value")
            return (v.get("done") if isinstance(v, dict) else None) or 0
        km_facts = [f for f in by["commissioned_km"] if _tier(f)]
        reached = [f for f in km_facts if _done(f) >= done_km - 0.5]
        cf = (min(reached, key=lambda f: f.get("as_of") or "9999") if reached
              else max(km_facts, key=lambda f: f.get("as_of") or "") if km_facts else None)
        kw = _kw(cf) if cf else {"source": ref.get("source"), "source_label": rp.source_label(ref.get("source")),
                                 "url": ref.get("url")}
        if kw.get("url"):
            out.append(M.ev("sections_open", st, date=(cf or ref).get("as_of"), date_kind="reported",
                            figure=done_km, unit="km",
                            figure_text=plain.t("ms.fig.km_of", done=rp.fmt_km(done_km), total=rp.fmt_km(total)), **kw))
            out.append(M.ev("works", "done" if st == "done" else "partial", date=(cf or ref).get("as_of"),
                            date_kind="reported", **kw))
    # tenders linked to the project
    if tenders:
        vals = [x["value_cr"] for x in tenders if x.get("value_cr")]
        official_awards = any(e["step"] == "awarded" and e["tier"] == "official" for e in out)
        first = min((x["published_at"] for x in tenders if x.get("published_at")), default=None)
        out.append(M.ev("tenders", "done", date=None if official_awards else first, date_kind="reported",
                        figure=len(tenders), unit="tenders",
                        figure_text=(plain.t("ms.fig.tenders_value", n=len(tenders), cost=rp.fmt_cr_whole(sum(vals)))
                                     if vals else plain.t("ms.fig.tenders", n=len(tenders))),
                        note=plain.t("ms.note.in_records"), source="rail_tenders",
                        source_label=plain.t("rail.source.rail_tenders"), tier="derived", items=tenders,
                        count=len(tenders)))
    return out


def _kw(f: dict) -> dict:
    s = _src(f)
    return {k: v for k, v in s.items()}


CURATED_STEP = {"announcement": "announced", "survey": "survey", "dpr_submitted": "dpr", "dpr_approved": "dpr_approved",
                "sanction": "sanction", "land_acquisition": "land", "clearance": "clearances", "award": "awarded",
                "bid_l1": "tenders", "retender": "tenders", "tender_invited": "tenders", "foundation_stone": "works",
                "appointed_date": "works",
                "opened_trial": "sections_open", "opened": "sections_open", "inauguration": "sections_open",
                "completion": "sections_open"}
CURATED_STATE = {"announced": "done", "survey": "done", "dpr": "done", "dpr_approved": "done", "sanction": "done",
                 "land": "partial", "clearances": "done", "awarded": "partial", "tenders": "done", "works": "partial",
                 "sections_open": "partial"}


def curated_evidence(e: dict) -> dict | None:
    """An applied correction (enrich_events row, extractor curated) -> evidence. Its optional `milestone` table
    ({step, state, figure, unit, figure_text, tier}) overrides the defaults."""
    data = db.loads(e.get("data"), {}) if isinstance(e.get("data"), str) else (e.get("data") or {})
    ms = data.get("milestone") or {}
    step = ms.get("step") or CURATED_STEP.get(e.get("event_type"))
    if not step:
        return None
    state = ms.get("state") or CURATED_STATE.get(step, "done")
    if e.get("date_kind") == "planned" and not ms.get("state"):
        state = "not_yet"
    srcs = data.get("sources") or []
    return M.ev(step, state, date=e.get("event_date"), date_kind=e.get("date_kind") or "actual",
                figure=ms.get("figure"), unit=ms.get("unit"), figure_text=ms.get("figure_text"), note=data.get("note"),
                source="curated", source_label=e.get("publisher") or plain.t("rail.source.curated"),
                url=e.get("source_url") or (srcs[0].get("url") if srcs else None), quote=e.get("quote"),
                quote_verified=None, tier=ms.get("tier") if ms.get("tier") in M.TIERS else "curated")


def block(r: dict, facts: list[dict], *, tenders: list[dict] | None = None, curated: list[dict] | None = None) -> dict:
    return M.build(mode_of(r), evidence(r, facts, tenders=tenders, curated=curated))


# ---------------------------------------------------------------------------
# loaders (read-only)
# ---------------------------------------------------------------------------

def linked_tenders(conn, today: date | None = None) -> dict[str, list[dict]]:
    """public project id -> linked tenders about building it (accepted "rail" links), oldest first."""
    from .metro_milestones import _value_cr, is_build_tender
    l, t, m = db.tender_project_links, db.tenders, db.tender_meta
    q = (select(l.c.project_id, t.c.tender_id, t.c.title, t.c.org, t.c.published_at, t.c.closing_at, t.c.status,
                t.c.detail, m.c.kind)
         .select_from(l.join(t, t.c.tender_id == l.c.tender_id).outerjoin(m, m.c.tender_id == l.c.tender_id))
         .where(l.c.linker == LINKER, l.c.status == "accepted"))
    out: dict[str, list[dict]] = defaultdict(list)
    try:
        rows = conn.execute(q).fetchall()
    except Exception:  # noqa: BLE001 - a DB copy without the tender tables
        return {}
    for r in rows:
        if not is_build_tender(r.title, r.kind):
            continue
        d = db.loads(r.detail, {}) or {}
        out[r.project_id].append({"tender_id": r.tender_id, "title": r.title, "org": r.org, "kind": r.kind,
                                  "published_at": (r.published_at or "")[:10] or None,
                                  "closing_at": (r.closing_at or "")[:10] or None,
                                  "status": row_status(r.status, r.closing_at, r.published_at, today or run_day()),
                                  "value_cr": _value_cr(d),
                                  "url": None})
    for v in out.values():
        v.sort(key=lambda x: (x["published_at"] or "", x["tender_id"]))
    return dict(out)


def curated_events(conn, ids: set[str]) -> dict[str, list[dict]]:
    """public project id -> applied corrections (enrich_events, extractor curated) for rail projects."""
    from .. import enrich_store as es
    out: dict[str, list[dict]] = defaultdict(list)
    try:
        rows = conn.execute(select(es.enrich_events).where(es.enrich_events.c.extractor == "curated")).mappings().all()
    except Exception:  # noqa: BLE001 - no enrich tables on this DB
        return {}
    for e in rows:
        if e["entity_id"] in ids:
            out[e["entity_id"]].append(dict(e))
    return dict(out)
