"""State & city roads registry: stored documents -> facts -> registry rows (layers `state_highway`, `city_road`).

    facts     sh_facts: one row per (layer, project, field, value, source), read by the deterministic parsers in
              sh_parse from the lender records (tier lender: World Bank projects API / ISR / restructuring papers, ADB
              IATI + project pages), the agency's own pages / PDFs (tier agency), and curated corrections (tier curated:
              config/corrections.toml entries whose entity is one of these public ids; read only, never edited here).
              Every quote is checked against the stored excerpt it came from; a fact whose quote is not found is kept
              but never sets a field.
    kinds     programme    an externally aided programme (World Bank / ADB), one per lender project
              package      a contract package or a subproject the source publishes under its programme (KSHIP packages;
                           the SH-numbered subprojects named in an ADB project's document titles), parent = programme
              work         a state road work the agency lists on its own (HSRDC, Jharkhand RCD); only "major" works are
                           kept: on a state highway, or costing >= settings.major_min_cost_cr on any published basis
    status    the highway vocabulary (plain.STATUS_KEYS):
                programme: lender status Active -> under_construction (stage implementation), Closed / completing ->
                           completed (stage closed: the lender's programme closed; not a claim that every road is done),
                           Approved, not yet effective -> approved_not_awarded, Pipeline -> not_published (stage
                           proposed), Cancelled -> terminated
                package:   terminated -> terminated; an actual completion date or "Completed" -> completed; a start date
                           or "In progress" -> under_construction; a signed contract -> awarded_not_started; an ADB
                           subproject carries its programme's status (the lender publishes status for the whole loan)
                work:      100 % -> completed; > 0 % or a start date -> under_construction; administrative approval
                           only -> approved_not_awarded
    lateness  against the date the source itself publishes, never invented: a package's completion date as per its
              contract; a programme's original closing date (the lender's own baseline) vs its current / actual one.
    costs     every ₹ figure goes to `costs` with its kind and basis; figures are compared only like for like (same
              basis key, same scope): a completed contract's final expenditure vs its contract amount; administrative
              approval vs agreement amount are different bases (shown, never compared). Lender amounts are US$ and stay
              in attrs (never converted, never mixed with ₹).
    history   each snapshot is diffed field by field with the stored row (attrs.tracked): a change writes a
              registry_project_versions row and status / target / cost / progress changes also an `events` row; dated
              facts become source events (approval, effectiveness, award, start, target, completion, termination,
              closing extensions, progress, cost figures).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .. import db, geo
from ..dates import to_date
from . import sh_common as hc
from . import sh_parse as sp

IST = ZoneInfo("Asia/Kolkata")
STATUS_STAGE = {"approved_not_awarded": "sanction", "awarded_not_started": "award", "under_construction": "construction",
                "open_to_traffic": "completion", "completed": "completion", "terminated": "construction",
                "not_published": "concept_dpr"}
TRACKED = ("name", "length_km", "states", "districts", "city", "status_key", "stage", "scheduled_completion", "closing_original",
           "actual_completion", "work_start", "award_date", "approved_date", "physical_pct", "progress_as_of", "cost_inr",
           "cost_basis_key", "contractor", "n_packages", "disbursed_pct", "terminated_date")
EVENT_FIELDS = ("status_key", "scheduled_completion", "cost_inr", "physical_pct", "actual_completion")
TIER_CONF = {"agency": 0.9, "lender": 0.95, "pib": 0.9, "curated": 0.95, "dipr": 0.55, "news": 0.5, "tender": 0.7,
             "osm": 0.4, "config": 1.0}
SOURCE_LABEL = {hc.SRC_WB: "World Bank", hc.SRC_ADB: "ADB", hc.SRC_AGENCY: "agency", "curated": "curated correction"}
LENDER_STATUS = {"active": ("under_construction", "implementation"), "suspended": ("under_construction", "suspended"),
                 "approved": ("approved_not_awarded", "sanction"), "closed": ("completed", "closed"),
                 "completing": ("completed", "closed"), "pipeline": ("not_published", "proposed"),
                 "proposed": ("not_published", "proposed"), "cancelled": ("terminated", "cancelled"),
                 "terminated": ("terminated", "cancelled"), "dropped": ("terminated", "dropped")}
UNSTATED = {"not_stated", "unknown"}


def _inr(cr) -> int | None:
    return None if cr is None else int((Decimal(str(cr)) * Decimal(10) ** 7).to_integral_value())


def costs_basis(bk: str | None) -> str:
    return {"epc_contract": "epc_contract", "total_project_cost": "total_project_cost"}.get(bk or "", "unknown")


def comparable(a: dict, b: dict) -> bool:
    ka, kb = a["value"].get("basis_key"), b["value"].get("basis_key")
    return bool(ka and ka == kb and ka not in UNSTATED and (a.get("data") or {}).get("scope", "whole") ==
                (b.get("data") or {}).get("scope", "whole"))


# ---------------------------------------------------------------------------
# facts
# ---------------------------------------------------------------------------

def _docs(conn, source: str, kinds: tuple[str, ...] | None = None) -> list[dict]:
    q = select(db.documents, db.fetches.c.fetched_at.label("content_fetched_at")).select_from(
        db.documents.outerjoin(db.fetches, db.fetches.c.id == db.documents.c.fetch_id)).where(db.documents.c.source == source)
    if kinds:
        q = q.where(db.documents.c.kind.in_(kinds))
    out = []
    for r in conn.execute(q.order_by(db.documents.c.published_at, db.documents.c.id)).fetchall():
        d = dict(r._mapping)
        d["meta"] = db.loads(d.get("meta"), {}) or {}
        d["content_date"] = (d.get("content_fetched_at") or d.get("first_seen_at") or "")[:10] or None
        out.append(d)
    return out


def _f(layer: str, rid: str, field: str, value, quote: str | None, doc: dict | None, tier: str, source: str, *,
       as_of: str | None = None, data: dict | None = None, url: str | None = None) -> dict:
    return {"layer": layer, "project_key": rid, "field": field, "value": value, "quote": quote, "as_of": as_of,
            "tier": tier, "source": source, "url": url or (doc["url"] if doc else None),
            "doc_title": doc["title"] if doc else None, "doc_id": doc["id"] if doc else None,
            "confidence": TIER_CONF[tier], "data": {**(data or {}), **({"page_date": doc["content_date"]} if doc else {})}}


def prog_rid(p: dict) -> str:
    return hc.registry_id(p["agency"], p["id"])


def collect(conn, cfg: dict, layer: str = hc.SH) -> dict[str, list[dict]]:
    """rid -> facts for every configured programme / project and every package / work its sources publish."""
    out: dict[str, list[dict]] = defaultdict(list)
    progs = {p["id"]: p for p in hc.programmes(cfg)}
    st = hc.settings(cfg)
    for p in progs.values():  # identity from the catalogue (config tier: never shown as a sourced fact)
        out[prog_rid(p)].append(_f(layer, prog_rid(p), "name", p["name"], None, None, "config", "config"))
    # ---- World Bank
    for d in _docs(conn, hc.SRC_WB):
        p = progs.get(d["meta"].get("programme"))
        if not p:
            continue
        rid = prog_rid(p)
        if d["kind"] == "wb_project":
            for f in sp.wb_project(d["meta"].get("record") or {}):
                out[rid].append(_f(layer, rid, f["field"], f["value"], f["quote"], d, "lender", hc.SRC_WB,
                                   as_of=f.get("as_of"), data={"lender": "World Bank"}))
        elif d["kind"] in ("wb_isr", "wb_restructuring", "wb_icr"):
            for f in d["meta"].get("facts") or []:
                out[rid].append(_f(layer, rid, f["field"], f["value"], f["quote"], d, "lender", hc.SRC_WB,
                                   as_of=f.get("as_of") or d.get("published_at"),
                                   data={"lender": "World Bank", "doc_kind": d["kind"], "loan": f.get("loan")}))
    # ---- ADB
    lender_docs = hc.lender_documents(cfg)
    for d in _docs(conn, hc.SRC_ADB):
        p = progs.get(d["meta"].get("programme"))
        if not p:
            continue
        rid = prog_rid(p)
        if d["kind"] == "adb_iati":
            for f in sp.iati_facts(d["meta"].get("activity") or {}):
                out[rid].append(_f(layer, rid, f["field"], f["value"], f["quote"], d, "lender", hc.SRC_ADB,
                                   data={"lender": "ADB", "doc_kind": "iati", "iati": f.get("iati")}))
        elif d["kind"] == "adb_page":
            for f in _adb_page_facts(layer, rid, p, d):
                out[f["project_key"]].append(f)
        elif d["kind"] == "adb_document":
            for f in _lender_document_facts(layer, rid, lender_docs, d):
                out[f["project_key"]].append(f)
    # ---- agency pages
    for d in _docs(conn, hc.SRC_AGENCY):
        crawler = d["meta"].get("crawler")
        rows = d["meta"].get("rows") or []
        if crawler == "rbdck":  # one crawl, two layers: flyovers are city roads, ROBs / bridges / roads state works
            _rbdck_facts(layer, out, rows, d, st)
            continue
        if (d["meta"].get("layer") or hc.SH) != layer:
            continue
        if crawler in ("hmda", "smc_bridges", "pmrda"):
            _city_facts(layer, out, rows, d, crawler, st)
        elif crawler in ("kship_present", "kship_past"):
            _kship_facts(layer, out, rows, d, progs)
        elif crawler == "hsrdc_works":
            _work_facts(layer, out, rows, d, "HSRDC", st)
        elif crawler == "jhrcd_major":
            _work_facts(layer, out, rows, d, "JHRCD", st)
    # ---- curated registry entries (config `[[project]]`: a major road no agency page of ours lists; every fact
    #      carries its own official source URL and the words it was read from; nothing else is filled in)
    for p in hc.projects(cfg):
        rid = hc.registry_id(p["agency"], p["id"])
        out[rid].append(_f(layer, rid, "name", p["name"], None, None, "config", "config"))
        for k in ("city", "structure"):
            if p.get(k):
                out[rid].append({**_f(layer, rid, k, p[k], None, None, "curated", "curated"), "confidence": TIER_CONF["config"]})
        for fa in p.get("fact") or []:
            value = fa.get("value")
            if fa["field"] == "cost":
                value = {"cost_cr": float(fa["cost_cr"]), "kind": fa.get("kind", "unspecified"),
                         "basis_key": fa.get("basis_key", "unknown"), "label": fa.get("label") or ""}
            elif fa["field"] == "progress":
                value = {"pct": float(fa["pct"])}
            f = _f(layer, rid, fa["field"], value, fa.get("quote"), None, "curated", "curated", as_of=fa.get("as_of"),
                   url=fa["url"], data={"config_project": p["id"]})
            f["doc_title"] = fa.get("publisher")
            out[rid].append(f)
    # ---- curated corrections (read-only)
    for f in curated_facts(cfg, layer):
        out[f["project_key"]].append(f)
    return out


def _adb_page_facts(layer, rid, p, d) -> list[dict]:
    pg = d["meta"].get("page") or {}
    out = []
    dq = pg.get("dates_quote")

    def add(field, value, quote, **kw):
        if value not in (None, "", {}):
            out.append(_f(layer, rid, field, value, quote, d, "lender", hc.SRC_ADB, data={"lender": "ADB", "doc_kind": "page"}, **kw))
    add("approved", pg.get("approval"), dq, as_of=pg.get("approval"))
    add("signed", pg.get("signing"), dq, as_of=pg.get("signing"))
    add("effective", pg.get("effective"), dq, as_of=pg.get("effective"))
    cl = pg.get("closing") or {}
    add("closing_original", cl.get("original"), dq)
    add("closing_revised", cl.get("revised"), dq, as_of=d["content_date"])
    add("closing_actual", cl.get("actual"), dq, as_of=cl.get("actual"))
    if pg.get("status"):
        add("lender_status", pg["status"].lower(), pg.get("title"), as_of=d["content_date"])
    if pg.get("cost_usd_m"):
        add("lender_amount", {"what": "total_project_cost", "usd_m": pg["cost_usd_m"], "lender": "ADB"}, pg.get("cost_quote"))
    if pg.get("adb_usd_m"):
        add("lender_amount", {"what": "loan", "usd_m": pg["adb_usd_m"], "lender": "ADB"}, f"| ADB | {pg['adb_usd_m']:.2f} |")
    for k, fld in (("disbursements", "disbursed_pct"), ("awards", "awards_pct")):
        v = pg.get(k) or {}
        if v.get("pct") is not None:
            add(fld, v["pct"], v.get("quote"), as_of=v.get("date"))
    # SH-numbered subprojects named in the project's own document titles
    for s in pg.get("subprojects") or []:
        prid = f"{rid}/sh-{s['sh'].lower()}"
        base = {"lender": "ADB", "doc_kind": "page_document_titles", "first_listed": s.get("first"), "last_listed": s.get("last")}
        title = (s.get("titles") or [""])[0]
        out.append(_f(layer, rid, "package", prid, title, d, "lender", hc.SRC_ADB, data=base))
        out.append(_f(layer, prid, "package_no", f"SH-{s['sh']}", title, d, "lender", hc.SRC_ADB, data=base))
        out.append(_f(layer, prid, "sh_numbers", [s["sh"]], title, d, "lender", hc.SRC_ADB, data=base))
        out.append(_f(layer, prid, "listed", {"first": s.get("first"), "last": s.get("last"), "titles": s.get("titles")},
                      title, d, "lender", hc.SRC_ADB, as_of=s.get("first"), data=base))
    return out


def _lender_document_facts(layer, rid, lender_docs, d) -> list[dict]:
    """The configured facts of one stored lender document (sh_lender_documents.toml) whose words are in it."""
    out = []
    for c in lender_docs:
        if c["url"] != d["meta"].get("document"):
            continue
        for f in c["fact"]:
            if not hc.quote_in(f["quote"], d["body"] or "") or (f.get("also") and not hc.quote_in(f["also"], d["body"] or "")):
                continue
            value = f["value"]
            if f["field"] == "cost":
                value = {"cost_cr": float(value), "kind": f["kind"], "basis_key": f["basis_key"], "label": f["label"]}
            data = {"lender": "ADB", "doc_kind": "document", **({"scope": "package"} if f["field"] == "cost" else {}),
                    **({"role": "contractor"} if f["field"] == "contractor" else {}), **({"also": f["also"]} if f.get("also") else {})}
            as_of = f["value"] if f["field"] == "actual_completion" else c["published"]
            out.append(_f(layer, f"{rid}/sh-{f['sh'].lower()}", f["field"], value, f["quote"], d, "lender", hc.SRC_ADB,
                          as_of=as_of, data=data))
    return out


def _kship_programme(r: dict, progs: dict) -> dict | None:
    for p in progs.values():
        if p["agency"] != "KSHIP":
            continue
        if r.get("past") and p.get("kship_past"):
            return p
        if not r.get("past") and p.get("kship_prefix") and re.search(p["kship_prefix"], r["key"], re.I):
            return p
    return None


def _kship_facts(layer, out, rows, d, progs) -> None:
    for r in rows:
        p = _kship_programme(r, progs)
        if p is None:
            continue
        rid = prog_rid(p)
        prid = f"{rid}/{r['key']}"
        q = r["quote"]
        A = lambda field, value, **kw: out[prid].append(_f(layer, prid, field, value, kw.pop("quote", q), d, "agency", hc.SRC_AGENCY, **kw))  # noqa: E731
        out[rid].append(_f(layer, rid, "package", prid, q, d, "agency", hc.SRC_AGENCY))
        A("package_no", r["no"])
        A("package_name", r["name"])
        if r.get("km"):
            A("length_km", r["km"])
        if r.get("sh_numbers"):
            A("sh_numbers", r["sh_numbers"])
        who, withheld = _contractor(r)
        if who:
            A("contractor", who, data={"role": r.get("contractor_role") or "contractor"})
        elif withheld:
            A("contractor_withheld", True)
        status = sp.kship_status(r.get("status"))
        done = status == "completed"
        if r.get("contract_cr") is not None:
            A("cost", {"cost_cr": r["contract_cr"], "kind": "awarded_bid", "basis_key": "epc_contract",
                       "label": "Contract amount" + (" (annuity contract cost)" if r["key"].startswith("wap") else "")},
              data={"scope": "package"})
        if r.get("construction_cr") is not None:
            A("cost", {"cost_cr": r["construction_cr"], "kind": "awarded_bid", "basis_key": "construction_cost",
                       "label": "Construction cost"}, data={"scope": "package"})
        if r.get("estimate_cr") is not None:
            A("cost", {"cost_cr": r["estimate_cr"], "kind": "dpr_estimate", "basis_key": "estimated_construction_cost",
                       "label": "Estimated construction cost"}, data={"scope": "package"})
        if r.get("expenditure_cr") is not None:
            # a completed contract's cumulative expenditure is what it cost (comparable with its contract amount);
            # a running contract's is spend to date (not comparable)
            A("cost", {"cost_cr": r["expenditure_cr"], "kind": "final" if done else "unspecified",
                       "basis_key": "epc_contract" if done and not r["key"].startswith(("wap", "wcp")) else "expenditure_to_date",
                       "label": "Cumulative expenditure" + (f" (as on {r['expenditure_as_of']})" if r.get("expenditure_as_of") else "")},
              as_of=r.get("expenditure_as_of"), data={"scope": "package"})
        if r.get("start"):
            A("work_start", r["start"], as_of=r["start"])
        if r.get("signed"):
            A("award_date", r["signed"], as_of=r["signed"])
        if r.get("scheduled"):
            A("scheduled_completion", r["scheduled"])
        if r.get("actual"):
            A("actual_completion", r["actual"], as_of=r["actual"])
        if r.get("terminated"):
            A("terminated", r["terminated"], as_of=r["terminated"])
        if status:
            A("status_hint", status, data={"raw": r.get("status")})


def _contractor(r: dict) -> tuple[str | None, bool]:
    """(company, withheld?) of a stored parsed row. The names rule is applied again here: a row parsed before the
    rule was tightened may still hold a possible individual's name, which must never become a fact."""
    from .. import names
    v = r.get("contractor")
    if isinstance(v, str) and v.strip():
        who, withheld = names.public(v)
        return who, bool(withheld or r.get("contractor_withheld"))
    return None, bool(r.get("contractor_withheld"))


def _is_major(r: dict, min_cr: float) -> bool:
    """On a state highway, or a structure / corridor (flyover, bridge, ROB / RUB, underpass, elevated, ring road,
    coastal road, sea link, grade separator, signal-free corridor, bypass) at any cost; any other work only from
    `min_cr` crore on a published basis (routine repairs and resurfacing below it are out of scope)."""
    if r.get("sh_numbers") or (r.get("road_type") or "").upper().startswith("SH"):
        return True
    if sp.structure_kind(r.get("name") or "", r.get("category")):
        return True
    figs = [r.get(k) for k in ("aa_cr", "agreement_cr") if r.get(k) is not None]
    return bool(figs) and max(figs) >= min_cr


def work_rid(agency: str, name: str) -> str:
    return hc.registry_id(agency, hc.slug(name, 9))


def _work_facts(layer, out, rows, d, agency, st) -> None:
    min_cr = float(st.get("major_min_cost_cr", 25))
    report = d["meta"].get("report_date") or d["published_at"]
    read_on = d["meta"].get("read_on") or d["content_date"]
    seen = Counter()
    for r in rows:
        if not _is_major(r, min_cr):
            continue
        rid = work_rid(agency, r["name"])
        seen[rid] += 1
        if seen[rid] > 1:
            rid = f"{rid}-{seen[rid]}"
        q = r["quote"]
        A = lambda field, value, **kw: out[rid].append(_f(layer, rid, field, value, kw.pop("quote", q), d, "agency", hc.SRC_AGENCY, **kw))  # noqa: E731
        A("work_name", r["name"])
        if r.get("km"):
            A("length_km", r["km"])
        if r.get("sh_numbers"):
            A("sh_numbers", r["sh_numbers"])
        if r.get("road_type"):
            A("road_type", r["road_type"])
        if r.get("division"):
            A("division", r["division"])
        if r.get("constituency"):
            A("constituency", r["constituency"])
        if r.get("aa_cr") is not None:
            A("cost", {"cost_cr": round(r["aa_cr"], 2), "kind": "sanctioned", "basis_key": "administrative_approval",
                       "label": "Administrative approval"}, as_of=r.get("aa_date"))
        if r.get("agreement_cr") is not None:
            A("cost", {"cost_cr": r["agreement_cr"], "kind": "awarded_bid", "basis_key": "epc_contract",
                       "label": "Agreement amount"})
        if r.get("aa_date"):
            A("approved", r["aa_date"], as_of=r["aa_date"])
        if r.get("start"):
            A("work_start", r["start"], as_of=r["start"])
        if r.get("scheduled"):
            A("scheduled_completion", r["scheduled"])
        who, withheld = _contractor(r)
        if who:
            A("contractor", who, data={"role": "contractor"})
        elif withheld:
            A("contractor_withheld", True)
        if r.get("pct") is not None:
            as_of, frm = (report, "report") if report else (read_on, "page_read")
            A("progress", {"pct": r["pct"]}, as_of=as_of, data={"date_from": frm})
        if r.get("annex") == "pipeline":
            A("status_hint", "approved" if r.get("aa_cr") else "proposed")
        elif r.get("annex") == "in_progress":
            A("status_hint", "under_construction")


RBDCK_STATUS = {"completed": "completed", "under construction": "under_construction", "tendering": "approved",
                "dpr": "proposed", "land acquisition": "approved"}


def _rbdck_facts(layer, out, rows, d, st) -> None:
    """RBDCK projects (listing + detail page): flyovers -> city_road, ROBs / river bridges / roads -> state_highway."""
    min_cr = float(st.get("major_min_cost_cr", 25))
    read_on = d["meta"].get("read_on") or d["content_date"]
    for r in rows:
        cat = r.get("category")
        if cat == "building" or (layer == hc.CR) != (cat == "flyover"):
            continue
        det = r.get("detail") or {}
        sanc = {x["kind"]: x for x in det.get("sanctions") or []}
        figs = [x.get("cr") for x in sanc.values() if x.get("cr")]
        rec = {"name": r["name"], "category": cat, "aa_cr": max(figs) if figs else None}
        if not _is_major(rec, min_cr):
            continue
        rid = hc.registry_id("RBDCK", f"project-{r['id']}")
        q = (r.get("quotes") or [r.get("quote")])[0]
        dq = r.get("detail_text") or ""
        A = lambda field, value, quote=q, **kw: out[rid].append(_f(layer, rid, field, value, quote, d, "agency", hc.SRC_AGENCY, **kw))  # noqa: E731
        A("work_name", r["name"], data={"project_id": r["id"], "detail_url": r.get("detail_url")})
        A("structure", sp.structure_kind(r["name"], cat) or cat)
        if det.get("district"):
            A("district", det["district"], quote=f"District: {det['district']}")
            if layer == hc.CR:
                A("city", det["district"], quote=f"District: {det['district']}", data={"city_from": "district"})
        if det.get("lac"):
            A("constituency", det["lac"], quote=f"LAC: {det['lac']}")
        # read from the stored line, so documents held since before the units were read give their length too
        ln = next((x for x in dq.split("\n") if x.lower().startswith("length")), None)
        metres = sp.rbdck_length(ln.partition(":")[2], cat) if ln else None
        if metres:
            A("length_km", round(metres / 1000, 3), quote=ln)
        hint = RBDCK_STATUS.get((r.get("status") or "").strip().lower())
        if hint:
            A("status_hint", hint, data={"raw": r.get("status")})
        # the list's "Physical Progress" of a project at DPR, land acquisition or tendering is not work on the ground:
        # only a project listed as under construction or completed has a construction progress
        if r.get("pct") is not None and (hint == "under_construction" or (hint == "completed" and r["pct"] >= 99.5)):
            A("progress", {"pct": r["pct"]}, as_of=read_on, data={"date_from": "page_read"})
        for kind, x in sanc.items():
            line = next((ln for ln in dq.split("\n") if ln.lower().startswith(kind.replace("_", " "))), None)
            if x.get("cr"):
                basis = "technical_sanction" if kind == "technical_sanction" else "administrative_sanction"
                A("cost", {"cost_cr": x["cr"], "kind": "revised" if kind.startswith("revised") else "sanctioned",
                           "basis_key": basis, "label": kind.replace("_", " ").capitalize()}, quote=line, as_of=x.get("date"))
            if kind == "administrative_sanction" and x.get("date"):
                A("approved", x["date"], quote=line, as_of=x["date"])
        if det.get("completion"):
            line = next((ln for ln in dq.split("\n") if ln.startswith("Completion Date")), None)
            A("actual_completion" if hint == "completed" else "scheduled_completion", det["completion"], quote=line,
              as_of=det["completion"] if hint == "completed" else None)


def _city_facts(layer, out, rows, d, crawler, st) -> None:
    """HMDA flyovers / bridges, Surat Bridge Cell PDFs, PMRDA project pages (city_road works)."""
    min_cr = float(st.get("major_min_cost_cr", 25))
    agency = {"hmda": "HMDA", "smc_bridges": "SMC", "pmrda": "PMRDA"}[crawler]
    city = {"HMDA": "Hyderabad", "SMC": "Surat", "PMRDA": "Pune"}[agency]
    seen = Counter()
    for r in rows:
        if not _is_major({**r, "category": r.get("structure"), "aa_cr": r.get("aa_cr") or r.get("cost_cr") or r.get("estimate_cr")}, min_cr):
            continue
        rid = work_rid(agency, r["name"])
        seen[rid] += 1
        if seen[rid] > 1:
            rid = f"{rid}-{seen[rid]}"
        q = r.get("quote") or r.get("text")
        u = r.get("url")
        A = lambda field, value, quote=q, **kw: out[rid].append(_f(layer, rid, field, value, quote, d, "agency", hc.SRC_AGENCY, url=u, **kw))  # noqa: E731
        A("work_name", r["name"])
        A("city", city, quote=None, data={"city_from": "agency"})
        sk = sp.structure_kind(r["name"], r.get("structure"))
        if sk:
            A("structure", sk)
        if r.get("km"):
            A("length_km", r["km"], quote=r.get("len_quote") or q)
        if crawler == "hmda":
            if r.get("cost_cr") is not None:
                A("cost", {"cost_cr": r["cost_cr"], "kind": "unspecified", "basis_key": "project_cost", "label": "Project cost"})
            if r.get("expenditure_cr") is not None:
                A("cost", {"cost_cr": r["expenditure_cr"], "kind": "final", "basis_key": "expenditure_incurred",
                           "label": "Expenditure incurred"})
            if r.get("completed"):
                A("actual_completion", r["completed"], as_of=r["completed"])
            A("status_hint", "completed")
            if r.get("connectivity"):
                A("connectivity", r["connectivity"])
        elif crawler == "smc_bridges":
            cq = next((ln for ln in (r.get("text") or "").split("\n") if ln.lower().startswith("cost")), q)
            if r.get("cost_cr") is not None:
                A("cost", {"cost_cr": r["cost_cr"], "kind": "unspecified", "basis_key": "project_cost", "label": "Cost"}, quote=cq)
            if r.get("start"):
                A("work_start", r["start"], as_of=r["start"],
                  quote=next((ln for ln in (r.get("text") or "").split("\n") if ln.lower().startswith("year of")), q))
            A("status_hint", "under_construction")
            if r.get("opened_part"):
                A("opened_part", r["opened_part"], as_of=r["opened_part"],
                  quote=next((ln for ln in (r.get("text") or "").split("\n") if ln.lower().startswith("river")), q))
            if r.get("lanes"):
                A("lanes", r["lanes"])
        elif crawler == "pmrda":
            if r.get("aa_cr") is not None:
                A("cost", {"cost_cr": r["aa_cr"], "kind": "sanctioned", "basis_key": "administrative_approval",
                           "label": "Administrative approval (total)"}, quote=r.get("aa_quote"))
            if r.get("estimate_cr") is not None:
                A("cost", {"cost_cr": r["estimate_cr"], "kind": "dpr_estimate", "basis_key": "estimated_project_cost",
                           "label": "Estimated project cost"}, quote=r.get("est_quote"))


# ---------------------------------------------------------------------------
# curated corrections (config/corrections.toml; read only)
# ---------------------------------------------------------------------------

_CURATED_FIELD = {"inauguration": "actual_completion", "opened": "actual_completion", "completion": "actual_completion",
                  "award": "award_date", "appointed_date": "work_start", "sanction": "approved", "termination": "terminated"}


def curated_facts(cfg: dict, layer: str, path=None) -> list[dict]:
    import tomllib
    from .. import config as _config
    p = path or (_config.REPO_ROOT / "config" / "corrections.toml")
    if not p.exists():
        return []
    with open(p, "rb") as fh:
        raw = tomllib.load(fh)
    keys = {a.lower() for a in hc.agencies(cfg)}
    out = []
    for c in raw.get("correction", []):
        ent = c.get("entity") or ""
        if ent.split("-", 1)[0] not in keys or not c.get("sources"):
            continue
        rid = _rid_for_public(ent, cfg)
        if rid is None:
            continue
        src = c["sources"][0]
        field = _CURATED_FIELD.get(c.get("event_type"))
        base = {"layer": layer, "project_key": rid, "tier": "curated", "source": "curated", "url": src.get("url"),
                "doc_title": src.get("publisher"), "doc_id": None, "confidence": float(c.get("confidence", 0.95)),
                "data": {"correction_id": c.get("id"), "claim": c.get("claim")}}
        if field:
            out.append({**base, "field": field, "value": c.get("date"), "quote": src.get("quote") or c.get("claim"),
                        "as_of": c.get("date")})
        for k in c.get("costs") or []:
            if (k.get("unit") or "crore") == "crore":
                out.append({**base, "field": "cost", "value": {"cost_cr": float(k["amount"]), "kind": k.get("cost_kind", "unspecified"),
                                                             "basis_key": k.get("basis", "unknown"), "label": k.get("note") or ""},
                            "quote": k.get("quote"), "as_of": k.get("as_of"), "url": k.get("source_url") or src.get("url")})
    return out


def _rid_for_public(pub: str, cfg: dict) -> str | None:
    for p in hc.programmes(cfg):
        rid = prog_rid(p)
        if pub == hc.public_id(rid):
            return rid
        if pub.startswith(hc.public_id(rid) + "-"):
            return f"{rid}/{pub[len(hc.public_id(rid)) + 1:]}"
    return pub.replace("-", ":", 1)


# ---------------------------------------------------------------------------
# resolution
# ---------------------------------------------------------------------------

def _official(facts, field):
    return [f for f in facts if f["field"] == field and f["tier"] in hc.OFFICIAL_TIERS]


def _first(facts, field, tiers=("curated", "agency", "lender", "pib")):
    for t in tiers:
        fs = [f for f in facts if f["field"] == field and f["tier"] == t]
        if fs:
            return max(fs, key=lambda f: (f.get("as_of") or "", f["data"].get("page_date") or ""))
    return None


def _latest(facts, field):
    fs = _official(facts, field)
    return max(fs, key=lambda f: (f.get("as_of") or "", f["data"].get("page_date") or "")) if fs else None


def _end_of(iso: str | None) -> date | None:
    d = to_date(iso)
    if d is None:
        return None
    if d.precision == "month":
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        return date.fromordinal(nxt.toordinal() - 1)
    if d.precision == "year":
        return date(d.year, 12, 31)
    return date(d.year, d.month, d.day)


def _days(a: str | None, b: str | None) -> int | None:
    da, db_ = _end_of(a), _end_of(b)
    return (da - db_).days if da and db_ else None


def lender_status(facts) -> dict | None:
    """The lender's current status: ADB page / WB projects API (read on the latest date) before IATI."""
    fs = _official(facts, "lender_status")
    if not fs:
        return None
    rank = {"page": 0, None: 1, "iati": 2}
    return min(fs, key=lambda f: (rank.get(f["data"].get("doc_kind"), 1), -(to_date(f["data"].get("page_date")) or date(1900, 1, 1)).toordinal()))


def resolve_status(kind: str, facts: list[dict], parent: dict | None = None) -> tuple[str, str | None, dict | None]:
    hints = {f["value"]: f for f in _official(facts, "status_hint")}
    if kind == "programme":
        f = lender_status(facts)
        if f:
            key, stage = LENDER_STATUS.get(str(f["value"]).lower(), ("not_published", None))
            if _official(facts, "closing_actual") and key == "under_construction":
                key, stage = "completed", "closed"
            return key, stage, f
        return "not_published", None, None
    if kind == "package" and not facts_own_status(facts) and parent:
        return parent["status_key"], parent.get("stage"), parent.get("status_fact")
    term = _first(facts, "terminated")
    if term or "terminated" in hints:
        return "terminated", "terminated", term or hints["terminated"]
    act = _first(facts, "actual_completion")
    prog = _latest(facts, "progress")
    if act or "completed" in hints or (prog and prog["value"]["pct"] >= 99.5):
        return "completed", "open", act or hints.get("completed") or prog
    # a hand-entered record whose official source says part of it carries traffic: open, some work left (never
    # "being built" and late against a target the source set before it opened)
    opened = next((f for f in facts if f["field"] == "opened_part" and f["tier"] == "curated"
                   and f.get("quote_verified") is not False), None)
    if opened:
        return "partly_open", "open_part", opened
    if (prog and prog["value"]["pct"] > 0) or _first(facts, "work_start") or "under_construction" in hints:
        return "under_construction", "construction", prog or _first(facts, "work_start") or hints.get("under_construction")
    if _first(facts, "award_date") or _first(facts, "contractor") or _first(facts, "contractor_withheld") or \
            any(f["field"] == "cost" and f["value"].get("kind") == "awarded_bid" for f in _official(facts, "cost")):
        return "awarded_not_started", "award", _first(facts, "award_date") or _first(facts, "contractor")
    if _first(facts, "approved") or "approved" in hints:
        return "approved_not_awarded", "sanction", _first(facts, "approved") or hints.get("approved")
    if "proposed" in hints:
        return "not_published", "proposed", hints["proposed"]
    if parent:
        return parent["status_key"], parent.get("stage"), parent.get("status_fact")
    return "not_published", None, None


def facts_own_status(facts) -> bool:
    return any(f["field"] in ("status_hint", "actual_completion", "work_start", "terminated", "progress", "award_date")
               and f["tier"] in hc.OFFICIAL_TIERS for f in facts)


def current_cost(facts: list[dict]) -> dict | None:
    """The ₹ figure shown for a row: a contract / agreement amount first, then a sanction, then an estimate."""
    fs = [f for f in _official(facts, "cost") if f["value"].get("cost_cr") is not None]
    if not fs:
        return None
    rank = {"awarded_bid": 0, "revised": 1, "sanctioned": 2, "dpr_estimate": 3, "final": 4, "unspecified": 5}
    return min(fs, key=lambda f: ({"curated": 0, "agency": 1, "lender": 2}.get(f["tier"], 3),
                                  rank.get(f["value"].get("kind"), 6), f["value"].get("basis_key") == "construction_cost"))


def cost_comparisons(facts: list[dict]) -> list[dict]:
    """Every pair of ₹ figures for the same row, comparable (same basis key and scope) or not, with why."""
    fs = [f for f in _official(facts, "cost") if f["value"].get("cost_cr") is not None]
    figs, seen = [], set()
    for f in fs:
        v = f["value"]
        k = (v["cost_cr"], v.get("basis_key"), v.get("kind"))
        if k in seen:
            continue
        seen.add(k)
        figs.append({"cost_cr": v["cost_cr"], "basis_key": v.get("basis_key") or "unknown", "kind": v.get("kind"),
                     "label": v.get("label"), "tier": f["tier"], "source": f["source"], "url": f["url"],
                     "as_of": f.get("as_of"), "scope": (f.get("data") or {}).get("scope", "whole"), "quote": f.get("quote")})
    order = {"dpr_estimate": 0, "sanctioned": 1, "awarded_bid": 2, "revised": 3, "unspecified": 4, "final": 5}
    out = []
    for i, a in enumerate(figs):
        for b in figs[i + 1:]:
            same = a["basis_key"] == b["basis_key"] and a["basis_key"] not in UNSTATED and a["scope"] == b["scope"]
            older, newer = sorted((a, b), key=lambda g: (order.get(g["kind"], 9), g.get("as_of") or ""))
            row = {"a": older, "b": newer, "comparable": same}
            if same and older["cost_cr"]:
                row["pct"] = round((newer["cost_cr"] - older["cost_cr"]) / older["cost_cr"] * 100, 1)
            else:
                row["why"] = "bases_differ" if a["basis_key"] != b["basis_key"] else "basis_not_stated"
            out.append(row)
    return out


def lender_block(facts) -> dict:
    amounts = {}
    for f in _official(facts, "lender_amount"):
        v = f["value"]
        amounts.setdefault(v["what"], {"usd_m": v["usd_m"], "lender": v.get("lender"), "url": f["url"],
                                       "quote": f.get("quote")})
    disb = _latest(facts, "disbursed_pct")
    awards = _latest(facts, "awards_pct")
    lenders = sorted({f["data"].get("lender") for f in facts if f["tier"] == "lender" and f["data"].get("lender")})
    return {"lenders": lenders, "amounts_usd_m": amounts, "disbursed_pct": disb["value"] if disb else None,
            "disbursed_as_of": disb.get("as_of") if disb else None, "awards_pct": awards["value"] if awards else None}


def _scheduled(kind, facts):
    if kind != "programme":
        return _first(facts, "scheduled_completion")
    cands = []
    for fld in ("closing_revised", "closing_current", "closing_extended"):
        for f in _official(facts, fld):
            v = f["value"]["to"] if fld == "closing_extended" else f["value"]
            cands.append((f.get("as_of") or f["data"].get("page_date") or "", v, f))
    if cands:
        cands.sort(key=lambda c: (c[0], c[1]))
        f = dict(cands[-1][2])
        f["value"] = cands[-1][1]
        return f
    return _first(facts, "closing_original")


def build_row(layer: str, rid: str, kind: str, facts: list[dict], ag: dict, cfg_entry: dict | None, today: date,
              parent: dict | None = None) -> dict:
    status, stage, sfact = resolve_status(kind, facts, parent)
    km = _first(facts, "length_km")
    sched = _scheduled(kind, facts)
    orig = _first(facts, "closing_original") if kind == "programme" else _first(facts, "scheduled_completion")
    actual = (_first(facts, "closing_actual") if kind == "programme" else _first(facts, "actual_completion"))
    term = _first(facts, "terminated")
    work = _first(facts, "work_start") or (_first(facts, "effective") if kind == "programme" else None)
    award = _first(facts, "award_date") or (_first(facts, "signed") if kind == "programme" else None)
    approved = _first(facts, "approved")
    prog = _latest(facts, "progress")
    cost = current_cost(facts)
    contractor = _first(facts, "contractor")
    shn = _first(facts, "sh_numbers")
    pk_ids = sorted({f["value"] for f in facts if f["field"] == "package"})
    late_days = None
    if status in ("under_construction", "awarded_not_started", "approved_not_awarded") and sched:
        end = _end_of(sched["value"])
        late_days = max(0, (today - end).days) if end else None
    done_vs_target = _days(actual["value"], (orig or sched)["value"]) if actual and (orig or sched) else None
    extension = None
    if kind == "programme" and orig:
        cur = actual or sched
        extension = _days(cur["value"], orig["value"]) if cur else None
    name = (cfg_entry or {}).get("name") or (_first(facts, "work_name") or {}).get("value")
    if kind == "package" and parent:
        pno = (_first(facts, "package_no") or {}).get("value") or rid.rsplit("/", 1)[1]
        name = f"{parent.get('short_name') or parent['name']} – {pno}"
    states = list((cfg_entry or {}).get("states") or (parent or {}).get("states") or ([ag["state"]] if ag.get("state") else []))
    dist = _first(facts, "district")
    return {
        "layer": layer, "rid": rid, "kind": kind, "agency": ag["key"], "agency_name": ag["name"], "name": name,
        "short_name": (cfg_entry or {}).get("short_name"),
        "package_name": (_first(facts, "package_name") or {}).get("value"),
        "parent": hc.parent_of(rid) if kind == "package" else None, "states": states,
        "districts": [dist["value"]] if dist else [], "constituency": (_first(facts, "constituency") or {}).get("value"),
        "division": (_first(facts, "division") or {}).get("value"),
        "length_km": km["value"] if km else None, "sh_numbers": shn["value"] if shn else [],
        "road_type": (_first(facts, "road_type") or {}).get("value"),
        "status_key": status, "stage": stage, "status_fact": sfact,
        "scheduled_completion": sched["value"] if sched else None, "scheduled_fact": sched,
        "closing_original": orig["value"] if kind == "programme" and orig else None,
        "actual_completion": actual["value"] if actual else None, "actual_fact": actual,
        "terminated_date": term["value"] if term else None, "terminated_fact": term,
        "work_start": work["value"] if work else None, "work_fact": work,
        "award_date": award["value"] if award else None, "award_fact": award,
        "approved_date": approved["value"] if approved else None, "approved_fact": approved,
        "physical_pct": prog["value"]["pct"] if prog else None, "progress_as_of": prog["as_of"] if prog else None,
        "progress_fact": prog, "progress_date_from": (prog or {}).get("data", {}).get("date_from"),
        "cost_inr": _inr(cost["value"]["cost_cr"]) if cost else None, "cost_fact": cost,
        "cost_basis_key": cost["value"].get("basis_key") if cost else None,
        "late_by_days": late_days, "done_vs_target_days": done_vs_target, "closing_extension_days": extension,
        "contractor": contractor["value"] if contractor else None,
        "contractor_role": (contractor or {}).get("data", {}).get("role"),
        "contractor_withheld": bool(_first(facts, "contractor_withheld")), "contractor_fact": contractor,
        "packages": pk_ids, "n_packages": len(pk_ids) or None, "length_fact": km,
        "lender": lender_block(facts) if kind == "programme" else None,
        "disbursed_pct": (lender_block(facts) or {}).get("disbursed_pct") if kind == "programme" else None,
        "listed": (_first(facts, "listed") or {}).get("value"),
        "city": (_first(facts, "city") or {}).get("value") or ag.get("city") if ag.get("city") != "by district" else
        (_first(facts, "city") or {}).get("value"),
        "structure": (_first(facts, "structure") or {}).get("value"),
        "opened_part": (_first(facts, "opened_part") or {}).get("value"),
        "connectivity": (_first(facts, "connectivity") or {}).get("value"),
    }


def tracked(row: dict) -> dict:
    return {k: row.get(k) for k in TRACKED}


def fingerprint(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _doc_text(conn, doc_id, cache) -> str:
    if not doc_id:
        return ""
    if doc_id not in cache:
        r = conn.execute(select(db.documents.c.title, db.documents.c.body).where(db.documents.c.id == doc_id)).first()
        cache[doc_id] = f"{r.title or ''}\n{r.body or ''}" if r else ""
    return cache[doc_id]


def _fref(f: dict | None) -> dict | None:
    if not f:
        return None
    return {"source": f["source"], "tier": f["tier"], "url": f.get("url"), "title": f.get("doc_title"), "as_of": f.get("as_of"),
            "quote": f.get("quote"), "quote_verified": f.get("quote_verified"), "value": f.get("value"), "field": f.get("field")}


FACT_KEYS = ("status_fact", "scheduled_fact", "actual_fact", "terminated_fact", "work_fact", "award_fact", "approved_fact",
             "progress_fact", "cost_fact", "length_fact", "contractor_fact")


def _attrs(row: dict, g: dict, comparisons: list[dict]) -> dict:
    return {"kind": row["kind"], "parent": row.get("parent"), "agency_name": row["agency_name"], "short_name": row.get("short_name"),
            "stage": row.get("stage"), "sh_numbers": row.get("sh_numbers") or [], "road_type": row.get("road_type"),
            "constituency": row.get("constituency"), "division": row.get("division"),
            "closing_original": row.get("closing_original"), "actual_completion": row.get("actual_completion"),
            "terminated_date": row.get("terminated_date"), "approved_date": row.get("approved_date"),
            "done_vs_target_days": row.get("done_vs_target_days"), "closing_extension_days": row.get("closing_extension_days"),
            "progress_as_of": row.get("progress_as_of"), "progress_date_from": row.get("progress_date_from"),
            "cost_basis_key": row.get("cost_basis_key"),
            "packages": row.get("packages") or [], "n_packages": row.get("n_packages"),
            "contractor_role": row.get("contractor_role"), "contractor_withheld": row.get("contractor_withheld"),
            "lender": row.get("lender"), "listed": row.get("listed"), "city": row.get("city"),
            "structure": row.get("structure"), "opened_part": row.get("opened_part"), "connectivity": row.get("connectivity"),
            "facts": {k: _fref(row.get(k)) for k in FACT_KEYS},
            "cost_comparisons": comparisons,
            "geometry": {k: g.get(k) for k in ("approximate", "method", "source", "licence", "osm", "note", "places", "sh")}
            if g else None,
            **({"from_tender": True, "tender_status": row.get("tender_status"), "tenders_own": row.get("tenders_own") or [],
                "km_from": row.get("km_from"), "km_to": row.get("km_to"), "length_basis": row.get("length_basis"),
                "tender_published": row.get("tender_published"), "tender_closing": row.get("tender_closing")}
               if row.get("from_tender") else {}),
            **({"curated_entry": True} if row.get("curated_entry") else {}),
            "tracked": tracked(row)}


def snapshot(engine, layer: str = hc.SH, cfg: dict | None = None, *, today: date | None = None, run_id: str | None = None,
             geometry: dict | None = None, offline_geo: bool = False, log=print) -> dict:
    """Rebuild every row of a layer from stored documents; record what changed since last time."""
    from ..costs import emit_cost
    from ..registry import _db_row, _row_out, _write_version
    from .base import emit_event
    from . import sh_geo as sg

    cfg = cfg or hc.load_config(layer)
    today = today or datetime.now(IST).date()
    snap_date = today.isoformat()
    run_id = run_id or (f"{layer[:2]}-snap-" + datetime.now().strftime("%Y%m%dT%H%M%S"))
    stats = Counter()
    ags = hc.agencies(cfg)
    with engine.connect() as conn:
        facts_by = collect(conn, cfg, layer)
        existing = {r.id: _row_out(r._mapping) for r in conn.execute(select(db.registry_projects).where(
            db.registry_projects.c.layer == layer)).fetchall()}
        cache: dict[str, str] = {}
        for rid, fs in facts_by.items():
            for f in fs:
                if f["tier"] == "config":
                    f["quote_verified"] = None
                    continue
                hay = _doc_text(conn, f.get("doc_id"), cache)
                q = f.get("quote") or ""
                if not q and f["field"] in ("city",):  # an identity fact (the agency's city), not read from a quote
                    f["quote_verified"] = None
                    continue
                f["quote_verified"] = hc.quote_in(q[:400], hay) if q and hay else (None if f["tier"] == "curated" else False)
                stats["quotes_verified" if f["quote_verified"] else "quotes_unverified"] += f["tier"] != "curated"
    has_baseline = bool(existing)
    rows: dict[str, dict] = {}
    good = lambda fs: [f for f in fs if f.get("quote_verified") is not False or f["tier"] in ("config",)]  # noqa: E731
    progs = {prog_rid(p): p for p in hc.programmes(cfg)}
    projs = {hc.registry_id(p["agency"], p["id"]): p for p in hc.projects(cfg)}
    for rid, p in progs.items():
        fs = facts_by.get(rid, [])
        if not any(f["tier"] in ("lender", "agency", "curated") and f.get("quote_verified") is not False for f in fs):
            stats["watched_only"] += 1
            continue
        rows[rid] = build_row(layer, rid, "programme", good(fs), ags[p["agency"]], p, today)
        rows[rid]["_comparisons"] = cost_comparisons(good(fs))
    for rid, fs in facts_by.items():
        if rid in rows or rid in progs:
            continue
        par = hc.parent_of(rid)
        if par:
            if par not in rows:
                stats["packages_without_parent"] += 1
                continue
            parent = rows[par]
            row = build_row(layer, rid, "package", good(fs), ags[parent["agency"]], None, today, parent=parent)
        else:
            agency = rid.split(":", 1)[0].upper()
            ag = next((a for k, a in ags.items() if k.lower() == agency.lower()), None)
            if ag is None or not any(f["tier"] in hc.OFFICIAL_TIERS and f.get("quote_verified") is not False for f in fs):
                continue
            row = build_row(layer, rid, "work", good(fs), ag, projs.get(rid), today)
            if rid in projs:
                row["curated_entry"] = True
        if not row.get("name"):
            continue
        row["_comparisons"] = cost_comparisons(good(fs))
        rows[rid] = row
    for rid, row in rows.items():  # a programme's package count is what got a row
        if row["kind"] == "programme":
            row["packages"] = sorted(p for p in row["packages"] if p in rows)
            row["n_packages"] = len(row["packages"]) or None
    stats["programmes"] = sum(1 for r in rows.values() if r["kind"] == "programme")
    stats["packages"] = sum(1 for r in rows.values() if r["kind"] == "package")
    stats["works"] = sum(1 for r in rows.values() if r["kind"] == "work")
    geoms = geometry if geometry is not None else sg.geometries(engine, rows, cfg, layer=layer, run_id=run_id,
                                                                offline=offline_geo, log=log)
    # works known only from their tender notice (sh_tender_works): added after the geometry step (no line is drawn
    # for them) and never when an agency record already covers the stretch
    from . import sh_tender_works as tw
    with engine.connect() as conn:
        trows, tstats = tw.build(conn, layer, cfg, rows, today)
    rows.update(trows)
    stats["tender_works"] = len(trows)
    stats["tender_work_duplicates"] = tstats["duplicates_of_agency_records"]
    all_facts = [f for rid, fs in facts_by.items() if rid in rows for f in fs if f["tier"] != "config"]
    with engine.begin() as conn:
        _write_facts(conn, layer, all_facts)
    stats["facts"] = len(all_facts)
    for rid, row in rows.items():
        with engine.begin() as conn:
            g = geoms.get(rid) or {}
            snap = tracked(row)
            fp = fingerprint(snap)
            prev = existing.get(rid)
            native = rid.split(":", 1)[1]
            common = {
                "id": rid, "agency": row["agency"], "native_id": native, "layer": layer, "name": row["name"],
                "package_name": row.get("package_name"), "description": None, "length_km": row["length_km"],
                "lanes": None, "lanes_raw": None, "mode_raw": None, "mode_key": "unknown", "scheme": None,
                "phase": row.get("stage"), "piu": row["agency_name"], "ro": None, "states": row["states"],
                "state_source": "source", "nh": None, "nh_old": None, "status_raw": _status_raw(row),
                "status_key": row["status_key"], "late_by_days": row.get("late_by_days"),
                "scheduled_completion_date": row.get("scheduled_completion"), "appointed_date": row.get("work_start"),
                "loa_date": row.get("award_date"), "physical_pct": row.get("physical_pct"),
                "financial_pct": row.get("disbursed_pct"), "cost_inr": row.get("cost_inr"),
                "cost_cr": round(row["cost_inr"] / 1e7, 2) if row.get("cost_inr") else None,
                "cost_basis": costs_basis(row.get("cost_basis_key")) if row.get("cost_basis_key") else None,
                "districts": row.get("districts") or [], "constituencies": [row["constituency"]] if row.get("constituency") else [],
                "field_type": None, "project_type": row["kind"],
                "corridor": rows[row["parent"]]["name"] if row.get("parent") in rows else None,
                "contractor": row.get("contractor"), "consultants": {}, "status_codes": {},
                "source_updated_at": max([f.get("as_of") or "" for f in facts_by.get(rid, []) if f["tier"] in hc.OFFICIAL_TIERS]
                                         or [""])[:10] or None,
                "dq_flags": [], "attrs": _attrs(row, g, row.get("_comparisons") or []), "fingerprint": fp, "present": True,
                "last_seen": snap_date, "last_snapshot_id": run_id, "updated_at": db.now_iso(),
                "geometry": geo.dumps(g.get("geometry")), "geom_points": g.get("points"), "geom_points_raw": g.get("points_raw"),
                "geom_sha": g.get("sha"), "centroid_lon": (g.get("centroid") or [None, None])[0],
                "centroid_lat": (g.get("centroid") or [None, None])[1], "bbox": g.get("bbox"),
            }
            if prev is None:
                kind = "listed" if has_baseline else "baseline"
                conn.execute(db.registry_projects.insert().values(**_db_row({
                    **common, "public_id": hc.public_id(rid), "version": 1, "first_seen": snap_date})))
                _write_version(conn, rid, 1, kind, snap_date, run_id, snap, [])
                stats["new"] += 1
                stats["versions"] += 1
                if kind == "listed":
                    emit_event(conn, None, **_presence_event(layer, rid, row, snap_date))
                    stats["events"] += 1
            else:
                old = (prev.get("attrs") or {}).get("tracked") or {}
                changes = [{"field": k, "old": old.get(k), "new": snap.get(k)} for k in TRACKED
                           if old.get(k) != snap.get(k)] if prev.get("fingerprint") != fp else []
                version = prev.get("version") or 1
                relisted = not prev.get("present", True)
                if changes or relisted:
                    version += 1
                    _write_version(conn, rid, version, "relisted" if relisted else "change", snap_date, run_id, snap, changes)
                    stats["versions"] += 1
                    stats["changed"] += 1
                    for ch in changes:
                        ev = change_event(layer, rid, row, ch, snap_date)
                        if ev:
                            emit_event(conn, None, **ev)
                            stats["events"] += 1
                else:
                    stats["unchanged"] += 1
                upd = _db_row({**common, "version": version})
                upd.pop("id", None)
                conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == rid).values(**upd))
            stats["events"] += source_events(conn, layer, rid, row, facts_by.get(rid, []))
            stats["costs"] += write_costs(conn, layer, rid, row, facts_by.get(rid, []), emit_cost)
    with engine.begin() as conn:
        for rid, prev in existing.items():
            if rid in rows or not prev.get("present", True):
                continue
            version = (prev.get("version") or 1) + 1
            _write_version(conn, rid, version, "delisted", snap_date, run_id, (prev.get("attrs") or {}).get("tracked") or {}, [])
            conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == rid).values(
                present=False, version=version, updated_at=db.now_iso()))
            stats["delisted"] += 1
        fp_all = fingerprint({rid: tracked(r) for rid, r in sorted(rows.items())})
        last = conn.execute(select(hc.sh_snapshots).where(hc.sh_snapshots.c.layer == layer)
                            .order_by(hc.sh_snapshots.c.taken_at.desc()).limit(1)).first()
        conn.execute(hc.sh_snapshots.insert().values(
            id=run_id, layer=layer, snapshot_date=snap_date, taken_at=db.now_iso(), fingerprint=fp_all, projects=len(rows),
            facts=len(all_facts), status="unchanged" if last is not None and last.fingerprint == fp_all else "ok",
            stats=db.dumps(dict(stats))))
    stats["with_geometry"] = sum(1 for rid in rows if (geoms.get(rid) or {}).get("geometry"))
    log(f"[{layer}/registry] {dict(stats)}")
    return dict(stats)


def _status_raw(row: dict) -> str:
    f = row.get("status_fact")
    if row.get("from_tender"):
        return f"from a tender notice: {(row.get('tender_status') or '').replace('_', ' ')}; no agency status published"
    if not f:
        return f"{row['status_key']}: no status published"
    what = {"lender_status": "lender status", "progress": "progress", "status_hint": "agency page says",
            "work_start": "works started", "award_date": "contract signed", "approved": "administrative approval",
            "actual_completion": "completed", "terminated": "terminated"}.get(f["field"], f["field"])
    v = f.get("value")
    val = f"{v['pct']}%" if f["field"] == "progress" else (v if isinstance(v, str) else "")
    when = f", {f['as_of']}" if f.get("as_of") else ""
    return f"{row['status_key']}: {what} {val} ({SOURCE_LABEL.get(f['source'], f['source'])}{when})".replace("  ", " ")


def _write_facts(conn, layer: str, facts: list[dict]) -> None:
    now = db.now_iso()
    old = {r.id: r.first_seen_at for r in conn.execute(select(hc.sh_facts.c.id, hc.sh_facts.c.first_seen_at)
                                                       .where(hc.sh_facts.c.layer == layer)).fetchall()}
    conn.execute(hc.sh_facts.delete().where(hc.sh_facts.c.layer == layer))
    seen = set()
    for f in facts:
        skey = f.get("doc_id") or f.get("url") or f["source"]
        fid = hc.fact_id(layer, f["project_key"], f["field"], f["value"], f"{f['source']}|{skey}|{(f.get('quote') or '')[:80]}")
        if fid in seen:
            continue
        seen.add(fid)
        conn.execute(hc.sh_facts.insert().values(
            id=fid, layer=layer, project_key=f["project_key"], field=f["field"], value=db.dumps(f["value"]),
            as_of=f.get("as_of"), source=f["source"], tier=f["tier"], source_url=f.get("url"), source_title=f.get("doc_title"),
            doc_id=f.get("doc_id"), evidence=(f.get("quote") or "")[:1500] or None, quote_verified=f.get("quote_verified"),
            extractor="config" if f["tier"] == "config" else "rule", confidence=f["confidence"],
            data=db.dumps(f.get("data") or {}), first_seen_at=old.get(fid, now), last_seen_at=now))


def _presence_event(layer: str, rid: str, row: dict, snap_date: str) -> dict:
    from . import sh_plain as hp
    return {"item_type": "registry", "item_id": rid, "source": hc.SOURCE[layer], "source_url": None, "confidence": 0.9,
            "extractor": "diff", "event_type": "registry_listed", "key": f"listed|{snap_date}",
            "stage": STATUS_STAGE.get(row["status_key"], "concept_dpr"), "event_date": snap_date, "date_kind": "reported",
            "title": hp.t("sh.hist.listed"), "evidence": f"{rid} first seen on {snap_date}",
            "data": {"observed_on": snap_date, "agency": row["agency"]}}


def change_event(layer: str, rid: str, row: dict, ch: dict, snap_date: str) -> dict | None:
    from . import sh_plain as hp
    f = ch["field"]
    if f not in EVENT_FIELDS:
        return None
    base = {"item_type": "registry", "item_id": rid, "source": hc.SOURCE[layer], "source_url": None, "confidence": 0.9,
            "extractor": "diff", "key": f"{f}|{ch['old']}|{ch['new']}|{snap_date}", "title": hp.change_text(f, ch["old"], ch["new"]),
            "evidence": f"{f}: {ch['old']!r} -> {ch['new']!r}", "data": {**ch, "observed_on": snap_date}}
    if f == "status_key":
        return {**base, "event_type": "registry_status_changed", "stage": STATUS_STAGE.get(ch["new"], "construction"),
                "event_date": snap_date, "date_kind": "reported",
                "data": {**base["data"], "old_status": ch["old"], "new_status": ch["new"]}}
    if f == "scheduled_completion":
        d = {**base["data"]}
        if ch["old"] and ch["new"]:
            d["delta_days"] = _days(ch["new"], ch["old"])
        return {**base, "event_type": "scheduled_completion_changed", "stage": "completion",
                "event_date": ch["new"] or snap_date, "date_kind": "planned" if ch["new"] else "reported", "data": d}
    if f == "cost_inr":
        d = {**base["data"]}
        if ch["old"] and ch["new"]:
            d.update({"delta_inr": ch["new"] - ch["old"], "pct": round((ch["new"] - ch["old"]) / ch["old"] * 100, 1)})
        return {**base, "event_type": "registry_cost_changed", "stage": "sanction", "event_date": snap_date,
                "date_kind": "reported", "data": d}
    if f == "physical_pct":
        return {**base, "event_type": "progress_reported", "stage": "construction", "event_date": snap_date, "date_kind": "reported"}
    if f == "actual_completion":
        return {**base, "event_type": "sh_completed_changed", "stage": "completion", "event_date": ch["new"] or snap_date,
                "date_kind": "actual" if ch["new"] else "reported"}
    return None


EVENT_OF = {"approved": ("sh_approved", "sanction", "actual", "sh.ev.approved"),
            "signed": ("sh_signed", "award", "actual", "sh.ev.signed"),
            "effective": ("sh_effective", "construction", "actual", "sh.ev.effective"),
            "award_date": ("sh_awarded", "award", "actual", "sh.ev.award"),
            "work_start": ("sh_work_started", "construction", "actual", "sh.ev.work_start"),
            "scheduled_completion": ("sh_target", "completion", "planned", "sh.ev.target"),
            "closing_original": ("sh_closing_original", "completion", "planned", "sh.ev.closing_original"),
            "closing_revised": ("sh_closing_revised", "completion", "planned", "sh.ev.closing_revised"),
            "closing_actual": ("sh_closed", "completion", "actual", "sh.ev.closed"),
            "actual_completion": ("sh_completed", "completion", "actual", "sh.ev.completed"),
            "terminated": ("sh_terminated", "construction", "actual", "sh.ev.terminated"),
            "opened_part": ("sh_opened_part", "completion", "actual", "sh.ev.opened_part")}


def source_events(conn, layer: str, rid: str, row: dict, facts: list[dict]) -> int:
    """Dated events read from the sources themselves; deterministic ids, so re-runs add nothing."""
    from . import sh_plain as hp
    from .base import emit_event
    n = 0

    def ev(event_type, key, stage, d, kind, title, f, data=None):
        nonlocal n
        gated = f["tier"] in hc.OFFICIAL_TIERS and f.get("quote_verified") is not False
        conf = f["confidence"] if gated else min(f["confidence"], 0.6)
        state = emit_event(conn, None, item_type="registry", item_id=rid, event_type=event_type, key=key, stage=stage,
                           event_date=d, date_kind=kind, title=title, source=f["source"], source_url=f.get("url"),
                           evidence=f.get("quote"), confidence=conf, extractor="curated" if f["tier"] == "curated" else "rule",
                           data={**(data or {}), "tier": f["tier"], "quote_verified": f.get("quote_verified"),
                                 "source_title": f.get("doc_title"), "gated": gated, "layer": layer})
        n += state != "same"

    for f in facts:
        if f["tier"] == "config" or f.get("quote_verified") is False:
            continue
        fld, v = f["field"], f["value"]
        dk = f"{f.get('doc_id') or f.get('url')}"
        src = hp.source_label(f["source"], row["agency"])
        if fld in EVENT_OF and isinstance(v, str) and v:
            et, stage, kind, key = EVENT_OF[fld]
            ev(et, f"{fld}|{v}|{dk}", stage, v, kind, hp.t(key, source=src, date=hp.fmt_date(v)), f)
        elif fld == "closing_extended":
            ev("sh_closing_extended", f"ext|{v['from']}|{v['to']}|{dk}", "completion", f.get("as_of"), "reported",
               hp.t("sh.ev.closing_extended", old=hp.fmt_date(v["from"]), new=hp.fmt_date(v["to"]), source=src), f,
               {"old": v["from"], "new": v["to"], "delta_days": _days(v["to"], v["from"])})
        elif fld == "progress" and f.get("as_of"):
            ev("sh_progress", f"progress|{v['pct']}|{f['as_of']}|{dk}", "construction", f["as_of"], "reported",
               hp.t("sh.ev.progress", pct=hp.fmt_pct(v["pct"]), source=src), f, {"pct": v["pct"]})
        elif fld == "listed" and isinstance(v, dict) and v.get("first"):
            ev("sh_listed", f"listed|{v['first']}|{dk}", "concept_dpr", v["first"], "reported", hp.t("sh.ev.listed", source=src), f)
        elif fld == "cost" and f["tier"] in hc.OFFICIAL_TIERS:
            ev("sh_cost_reported", f"cost|{v['cost_cr']}|{v.get('basis_key')}|{v.get('kind')}|{dk}", "sanction", f.get("as_of"),
               "reported", hp.t("sh.ev.cost", cost=hp.fmt_cr(v["cost_cr"]), label=v.get("label") or "", source=src), f,
               {"cost_cr": v["cost_cr"], "basis_key": v.get("basis_key"), "cost_kind": v.get("kind")})
    return n


def write_costs(conn, layer: str, rid: str, row: dict, facts: list[dict], emit_cost) -> int:
    n = 0
    for f in facts:
        if f["field"] != "cost" or f["tier"] not in hc.OFFICIAL_TIERS or f.get("quote_verified") is False:
            continue
        v = f["value"]
        bk = v.get("basis_key") or "unknown"
        emit_cost(conn, None, item_type="registry", item_id=rid, key=f"sh|{v['cost_cr']}|{bk}|{v.get('kind')}|{f.get('doc_id') or f.get('url')}",
                  cost_kind=v.get("kind") or "unspecified", amount_inr=_inr(v["cost_cr"]), basis=costs_basis(bk),
                  as_of_date=f.get("as_of"), source=f["source"], source_url=f.get("url"), evidence=f.get("quote"),
                  confidence=f["confidence"], extractor="rule", raw_text=f"{v['cost_cr']} crore",
                  scope_km=row.get("length_km"), scope_note=v.get("label"),
                  data={"basis_key": bk, "label": v.get("label"), "tier": f["tier"], "layer": layer,
                        "quote_verified": f.get("quote_verified"), "source_title": f.get("doc_title"), "registry_id": rid})
        n += 1
    return n
