"""Metro / RRTS lines -> milestone evidence (milestones.py, mode "metro"; docs/milestones.md).

Only what the metro registry already shows feeds a step: the line card's attrs (registry_projects.attrs, built by
metro_registry.resolve_line from verified official / news facts), the official award rows (metro corporations'
awarded-tenders pages, metro_export.award_rows) and the tenders linked to the line (tender_project_links, linker
"metro_tenders", accepted). Wikipedia / OpenStreetMap facts sit in `unverified` and are never read here.

    announced, dpr, state_approval   no metro fact covers them yet: implied done by a central sanction
    sanction        a["sanctioned"] (Union Cabinet / Government of India, PIB or Parliament), the earliest one;
                    figure = the sanctioned cost (the line's, or the whole project's with its name);
                    an official "approved, not started" status also means sanctioned (dated by its source);
                    an official "awaiting approval" status = not yet
    land            no aggregate land figure in the metro facts: not known (never from notices / plot lists)
    tenders         linked construction / design / systems tenders (licensing, advertising, commercial space,
                    O&M and similar are left out): count, published value total, items; tier "derived" (the
                    tender is official, the match to the line is ours)
    awarded         award rows on the line (and on its project when the project has only this line): count, value,
                    items; done once works are under way, otherwise under way
    works           fully open = done; under construction / partly open = under way (progress % when published,
                    with its source); on hold = under way with a note; an explicit official "approved, not
                    started" or 0 % progress = not yet
    sections_open   opened sections / open km: fully open = done, else under way "X of Y km"; a line an official
                    source lists as under construction or approved, with nothing open, = not yet
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select

from .. import db, milestones, plain
from ..dates import to_date
from ..tender_status import row_status, run_day

MODE = "metro"
LINKER = "metro_tenders"
# linked tenders that are not about building the line: licences, advertising, commercial space, upkeep
NOT_BUILD = re.compile(
    r"licen[cs]|advertis|co-?branding|commercial (?:space|utili[sz])|bare space|kiosk|property development|parking|"
    r"in-?building solution|\bIBS\b|auction|housekeeping|canteen|catering|hiring of (?:vehicle|car|taxi)|"
    r"security (?:services|guard)|manpower|furniture|operation (?:and|&) maintenance|\bO\s?&\s?M\b|"
    r"anti-?carbonation|painting|carpeting|stall|insurance|maintenance|\bC?AMC\b|cleaning", re.I)
# an award dated this long before the line's first sanction belongs to an earlier phase (attribution slip)
AWARD_BEFORE_SANCTION_DAYS = 365
BUILD_KINDS = ("works", "consultancy", "supply")
SOURCE_SHORT = {"pib": "PIB", "sansad": "Parliament", "corp": "metro corporation", "corp_tenders": "metro corporation",
                "news": "news", "tenders": "tender portal", "mospi": "MoSPI Flash Report"}


def _t(key: str, default: str, **params) -> str:
    if key in plain.strings():
        return plain.t(key, **params)  # a Msg: the export carries its key and params (2.19)
    return default.format(**params)


def src_label(ref: dict | None) -> str | None:
    if not ref:
        return None
    s = ref.get("source")
    return _t(f"ms.src.{s}", SOURCE_SHORT.get(s, s or ""))


def _ref_kw(ref: dict | None) -> dict:
    ref = ref or {}
    # metro tiers: official | specialist (a trade source the user trusts) | news pass through; Wikipedia / OSM (never
    # shown by the registry anyway) would rank as community, never as official
    t = ref.get("tier")
    tier = t if t in milestones.TIERS else ("community" if t else "official")
    return {"source": ref.get("source"), "source_label": src_label(ref), "url": ref.get("url"),
            "quote": ref.get("quote"), "quote_verified": True if ref.get("url") else None, "tier": tier}


def _ref_date(ref: dict | None) -> str | None:
    ref = ref or {}
    return (ref.get("date") or ref.get("as_of") or "")[:10] or None


def _cr(v) -> str:
    return plain.fmt_cr(v) or "?"


def _km(v) -> str:
    return plain.fmt_km(v) or "?"


# ---------------------------------------------------------------------------
# tenders linked to lines
# ---------------------------------------------------------------------------

def _value_cr(detail: dict) -> float | None:
    """The value the tender itself publishes (CPPP 'Tender Value'); never an EMD-derived estimate."""
    v = None
    if detail.get("estimated_cost") and detail.get("estimated_cost_basis") in (None, "tender_value"):
        v = detail["estimated_cost"]
    elif detail.get("tender_value"):
        v = detail["tender_value"]
    try:
        v = float(v) if v else None
    except (TypeError, ValueError):
        return None
    return round(v / 1e7, 2) if v and v > 0 else None


def is_build_tender(title: str | None, kind: str | None) -> bool:
    return (kind in BUILD_KINDS or kind is None) and not NOT_BUILD.search(title or "")


def linked_tenders(conn, today: date | None = None) -> dict[str, list[dict]]:
    """public line id -> linked construction / design / systems tenders, oldest first."""
    l, t = db.tender_project_links, db.tenders
    m = db.tender_meta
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


# ---------------------------------------------------------------------------
# evidence
# ---------------------------------------------------------------------------

def line_awards_for_ms(a: dict, own: list[dict], all_awards: list[dict]) -> list[dict]:
    """The line's own awards plus its project's when that project has only this line."""
    single = {p["key"] for p in a.get("projects") or [] if p.get("key") and len(p.get("lines") or []) == 1}
    extra = [x for x in all_awards if x.get("scope") == "project" and x.get("project") in single]
    seen, out = set(), []
    for x in [*own, *extra]:
        if x["id"] not in seen:
            seen.add(x["id"])
            out.append(x)
    return out


def evidence(a: dict, *, awards: list[dict] | None = None, tenders: list[dict] | None = None) -> list[dict]:
    ev = milestones.ev
    out: list[dict] = []
    status = a.get("status")
    st_ref = a.get("status_source")
    st_text = a.get("status_text")
    length, open_km = a.get("length_km"), a.get("open_km")
    if a.get("open_basis") == "osm":
        open_km = None  # measured on OpenStreetMap (metro_registry.open_length): not a sourced figure for a milestone
    building = status in ("under_construction", "partly_open", "fully_open", "on_hold")

    # sanction (central approval)
    sanc = [s for s in a.get("sanctioned") or [] if s.get("date") and (s.get("source") or {}).get("url")]
    if sanc:
        s = sorted(sanc, key=lambda s: s["date"])[0]
        c = a.get("cost") or {}
        first = c.get("sanctioned") or {}
        fig, ftxt = None, None
        if first.get("cost_cr"):
            fig = first["cost_cr"]
            ftxt = (_t("ms.fig.cost", "₹{cost} crore", cost=_cr(fig)) if c.get("scope") == "line" else
                    _t("ms.fig.cost_project", "₹{cost} crore, whole {project}", cost=_cr(fig),
                       project=c.get("project_name") or ""))
        later = [x["date"] for x in sanc if x is not s and x["date"][:7] != s["date"][:7]]
        note = s.get("body")
        if later:
            again = _t("ms.note.again", "again {date}", date=plain.fmt_date(later[-1]))
            note = plain.t("ms.join", a=note, b=again) if note else again  # = ", ".join (2.19)
        out.append(ev("sanction", "done", date=s["date"], figure=fig, unit="crore" if fig else None, figure_text=ftxt,
                      note=note, **_ref_kw(s["source"])))
    elif status == "approved_not_started" and st_ref and st_ref.get("url"):
        out.append(ev("sanction", "done", date=_ref_date(st_ref), date_kind="reported", **_ref_kw(st_ref)))
    if status == "awaiting_approval" and st_ref and st_ref.get("url"):
        out.append(ev("sanction", "not_yet", date=_ref_date(st_ref), date_kind="reported", **_ref_kw(st_ref)))

    # works
    prog, p_ref = a.get("progress_pct"), a.get("progress_source")
    p_note = _t("ms.note.whole_project", "whole project") if a.get("progress_scope") == "project" else \
        _t("ms.note.part_only", "{part} only", part=a["progress_part"]) if a.get("progress_part") else None
    if status == "fully_open":
        ref = st_ref or a.get("open_source")
        if ref and ref.get("url"):
            out.append(ev("works", "done", date=_ref_date(ref), date_kind="reported", **_ref_kw(ref)))
    elif building:
        if prog is not None and p_ref and p_ref.get("url"):
            state = "done" if prog >= 100 else "partial"
            out.append(ev("works", state, date=(a.get("progress_as_of") or _ref_date(p_ref)), date_kind="reported",
                          figure=prog, unit="%", figure_text=_t("ms.fig.pct", "{pct}%", pct=plain.fmt_pct(prog)),
                          note=p_note if status != "on_hold" else _t("ms.note.on_hold", "on hold"), **_ref_kw(p_ref)))
        elif st_ref and st_ref.get("url"):
            out.append(ev("works", "partial", date=_ref_date(st_ref), date_kind="reported",
                          note=_t("ms.note.on_hold", "on hold") if status == "on_hold" else None, **_ref_kw(st_ref)))
    elif status == "approved_not_started":
        if st_text == "approved_not_started" and st_ref and st_ref.get("url"):
            out.append(ev("works", "not_yet", date=_ref_date(st_ref), date_kind="reported",
                          note=_t("ms.note.preliminary", "preliminary works only"), **_ref_kw(st_ref)))
        elif prog == 0 and p_ref and p_ref.get("url"):
            out.append(ev("works", "not_yet", date=a.get("progress_as_of") or _ref_date(p_ref), date_kind="reported",
                          figure=0, unit="%", figure_text=_t("ms.fig.pct", "{pct}%", pct=plain.fmt_pct(0)),
                          **_ref_kw(p_ref)))

    # sections open
    opened = [o for o in a.get("opened") or [] if (o.get("source") or {}).get("url")]
    if status in ("partly_open", "fully_open") and (opened or (a.get("open_source") or {}).get("url")
                                                     or (st_ref or {}).get("url")):
        dated = sorted((o for o in opened if o.get("date")), key=lambda o: o["date"])
        last = dated[-1] if dated else (opened[-1] if opened else None)
        ref = (last or {}).get("source") or a.get("open_source") or st_ref
        if open_km and length:
            ftxt = _t("ms.fig.km_of", "{done} of {total} km", done=_km(open_km), total=_km(length))
        elif open_km:
            ftxt = _t("ms.fig.km", "{km} km", km=_km(open_km))
        else:
            ftxt = None
        note = None
        if len(dated) > 1:
            note = _t("ms.note.first_opened", "first section {date}", date=plain.fmt_date(dated[0]["date"]))
        date_ = (last or {}).get("date") or _ref_date(ref)
        out.append(ev("sections_open", "done" if status == "fully_open" else "partial", date=date_,
                      date_kind="actual" if (last or {}).get("date") else "reported",
                      figure=open_km, unit="km" if open_km else None, figure_text=ftxt, note=note,
                      count=len(opened) or None, **_ref_kw(ref)))
    elif status in ("under_construction", "approved_not_started") and st_ref and st_ref.get("url") and not opened \
            and not open_km:
        note = None
        if a.get("target"):
            note = _t("ms.note.expected", "expected {date}", date=plain.fmt_date(a["target"]))
        out.append(ev("sections_open", "not_yet", date=_ref_date(st_ref), date_kind="reported", note=note,
                      **_ref_kw(st_ref)))

    # tenders (linked to the line by our tender linker)
    tenders = tenders or []
    if tenders:
        vals = [x["value_cr"] for x in tenders if x.get("value_cr")]
        n = len(tenders)
        ftxt = (_t("ms.fig.tenders_value", "{n} tender(s), ₹{cost} crore", n=n, cost=_cr(round(sum(vals), 2)))
                if vals else _t("ms.fig.tenders", "{n} tender(s)", n=n))
        out.append(ev("tenders", "done", date=tenders[0]["published_at"], date_kind="reported", figure=n,
                      unit="tenders", figure_text=ftxt, note=_t("ms.note.in_records", "in our tender records"),
                      source="tenders", source_label=src_label({"source": "tenders"}), tier="derived",
                      items=tenders, count=n))

    # contracts awarded (metro corporations' awarded-tenders pages): building contracts only, none from an
    # earlier phase (dated more than a year before the line's first sanction)
    first_sanction = to_date(min(x["date"] for x in sanc)) if sanc else None
    floor = (date(first_sanction.year, first_sanction.month, 1) - timedelta(days=AWARD_BEFORE_SANCTION_DAYS)).isoformat() \
        if first_sanction else None
    awards = [x for x in awards or [] if (x.get("source") or {}).get("url") and not NOT_BUILD.search(x.get("what") or "")
              and not (floor and x.get("date") and x["date"] < floor)]
    if awards:
        vals = [x["value_cr"] for x in awards if x.get("value_cr")]
        n = len(awards)
        dated = sorted(x["date"] for x in awards if x.get("date"))
        ftxt = (_t("ms.fig.contracts_value", "{n} contract(s), ₹{cost} crore", n=n, cost=_cr(round(sum(vals), 2)))
                if vals else _t("ms.fig.contracts", "{n} contract(s)", n=n))
        items = [{"title": x.get("what"), "contractor": x.get("contractor"), "value_cr": x.get("value_cr"),
                  "date": x.get("date"), "ref_no": x.get("ref_no"), "url": x["source"]["url"]}
                 for x in sorted(awards, key=lambda x: (x.get("date") or "", x["id"]))]
        ref = awards[0]["source"]
        out.append(ev("awarded", "done" if building else "partial", date=dated[0] if dated else _ref_date(ref),
                      date_kind="actual" if dated else "reported", figure=n, unit="contracts", figure_text=ftxt,
                      items=items, count=n, **_ref_kw(ref)))
    return out


def block(a: dict, *, awards: list[dict] | None = None, tenders: list[dict] | None = None) -> dict:
    return milestones.build(MODE, evidence(a, awards=awards, tenders=tenders))
