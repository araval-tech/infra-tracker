"""State-expressway registry: stored documents -> facts -> one registry row per expressway and per published package.

    facts      sx_facts: one row per (project, field, value, source), read by the deterministic parsers in
               state_expressway_parse from the agency's own pages and progress PDFs (tier agency), PIB releases whose
               title names the expressway (tier pib), curated corrections (tier curated, config/corrections.toml
               entries whose entity is one of these ids; an entity "<id>-package-N" with a `package` table creates
               that package when the agency's own pages cannot be read, e.g. MSRDC: number, stretch, length,
               contractor, contract value and award date, each from its source), and mentions in state press
               releases (tier dipr) and news
               (tier news). Every quote is checked against the stored text it came from.
    rows       registry_projects (layer state_expressway, agency = the state body, e.g. UPEIDA): each field resolved
               from official facts only (agency first, then PIB, then curated); DIPR and news never set a field.
    status     the highway vocabulary (plain.STATUS_KEYS):
                 opened (agency page or PIB title) and progress >= 99.5 % or "completed" on the agency page -> completed
                 opened otherwise                                                               -> open_to_traffic
                 "completed" on the agency page                                                 -> completed
                 progress < 100 %, works started, or "under progress" on the agency page        -> under_construction
                 contracts / concessions awarded, no start published                            -> awarded_not_started
                 approval published, no award                                                   -> approved_not_awarded
                 listed only (e.g. UPEIDA's "Proposed Plans")                                   -> not_published (stage proposed)
               Packages carry their expressway's status (the agency publishes status for the whole road only).
    history    each snapshot is diffed field by field with the stored row (attrs.tracked): a change writes a
               registry_project_versions row, and status / scheduled completion / cost / progress / opening changes
               also an `events` row; dated facts from the sources themselves become events too (opened, foundation
               stone, award, works started, target, progress reports, cost figures, mentions).
    costs      every figure goes to `costs` (item_type registry) with its kind and basis; the land treatment the agency
               states ("including / excluding the cost of land") is part of the basis key, and figures are compared
               only like for like (same basis key, same scope). Package contract values are construction contracts
               (basis epc_contract), never compared with a whole-project figure.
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
from ..dates import days_between, to_date
from . import state_expressway_common as sc
from . import state_expressway_parse as sp

IST = ZoneInfo("Asia/Kolkata")
STATUS_STAGE = {"approved_not_awarded": "sanction", "awarded_not_started": "award", "under_construction": "construction",
                "open_to_traffic": "completion", "completed": "completion", "terminated": "construction",
                "not_published": "concept_dpr"}
TRACKED = ("name", "length_km", "states", "districts", "lanes", "mode_raw", "status_key", "stage", "opened_date",
           "scheduled_completion", "work_start", "award_date", "physical_pct", "progress_as_of", "cost_inr",
           "cost_basis_key", "contractor", "n_packages")
EVENT_FIELDS = ("status_key", "scheduled_completion", "cost_inr", "physical_pct", "opened_date")
TIER_CONF = {"agency": 0.9, "pib": 0.9, "curated": 0.95, "dipr": 0.55, "news": 0.5, "osm": 0.4, "config": 1.0}
SOURCE_LABEL = {"sx_agency": "agency", "pib": "PIB", "sx_dipr": "state press release", "news": "news",
                "curated": "curated correction"}


def _inr(cr) -> int | None:
    if cr is None:
        return None
    return int((Decimal(str(cr)) * Decimal(10) ** 7).to_integral_value())


def basis_key(fact: dict) -> str:
    """The comparison basis of a cost fact: total_project_cost (land included) | project_cost_excl_land |
    project_cost_land_unstated | epc_contract | not_stated (PIB / news wording) | <curated basis>."""
    v = fact["value"]
    if fact.get("tier") == "curated":
        return v.get("basis") or "unknown"
    if v.get("basis_key"):
        return v["basis_key"]
    if fact.get("tier") == "pib":
        return "not_stated"
    land = v.get("land")
    return {"included": "total_project_cost", "excluded": "project_cost_excl_land"}.get(land, "project_cost_land_unstated")


def costs_basis(bk: str) -> str:
    """basis column of the shared costs table (costs.BASES) for a basis key."""
    return {"total_project_cost": "total_project_cost", "epc_contract": "epc_contract"}.get(bk, bk if bk in (
        "civil_cost", "bid_project_cost", "land") else "unknown")


def comparable(a: dict, b: dict) -> bool:
    ka, kb = basis_key(a), basis_key(b)
    if ka != kb or ka in ("unknown", "not_stated", "project_cost_land_unstated"):
        return False
    return (a.get("data") or {}).get("scope", "whole") == (b.get("data") or {}).get("scope", "whole")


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


def _fact(rid: str, f: dict, doc: dict | None, tier: str, source: str, *, as_of: str | None = None,
          confidence: float | None = None, data: dict | None = None) -> dict:
    return {"project_key": rid, "field": f["field"], "value": f["value"], "quote": f.get("quote"),
            "as_of": as_of, "tier": tier, "source": source, "url": doc["url"] if doc else f.get("url"),
            "doc_title": doc["title"] if doc else f.get("doc_title"), "doc_id": doc["id"] if doc else None,
            "confidence": confidence if confidence is not None else TIER_CONF[tier],
            "data": {**{k: v for k, v in f.items() if k not in ("field", "value", "quote")}, **(data or {})}}


def collect(conn, cfg: dict) -> dict[str, list[dict]]:
    """rid -> facts, for every configured expressway (and the packages its agency publishes)."""
    by_id = {e["id"]: e for e in sc.expressways(cfg)}
    out: dict[str, list[dict]] = defaultdict(list)
    rid_of = {e["id"]: sc.registry_id(e["agency"], e["id"]) for e in by_id.values()}
    for e in by_id.values():  # identity from the catalogue (config tier: never shown as a sourced fact)
        out[rid_of[e["id"]]].append({"project_key": rid_of[e["id"]], "field": "name", "value": e["name"], "quote": None,
                                     "as_of": None, "tier": "config", "source": "config", "url": None, "doc_title": None,
                                     "doc_id": None, "confidence": 1.0, "data": {}})
    # agency pages
    for d in _docs(conn, sc.SRC_AGENCY, ("agency_page",)):
        e = by_id.get(d["meta"].get("expressway"))
        if not e:
            continue
        rid = rid_of[e["id"]]
        for f in sp.page_facts(d["body"] or "", d["title"] or ""):
            if f["field"] in ("packages", "concessions"):
                for p in f["value"]:
                    key = sp.package_key(p["no"] if f["field"] == "concessions" else f"package-{p['no']}"
                                         if re.fullmatch(r"\d+", p["no"] or "") else p["no"])
                    prid = f"{rid}/{key}"
                    q = p.get("quote") or f["quote"]
                    base = {"quote": q}
                    out[prid].append(_fact(prid, {**base, "field": "package_no", "value": p["no"]}, d, "agency", sc.SRC_AGENCY,
                                           data={"page_date": d["content_date"]}))
                    if p.get("name"):
                        out[prid].append(_fact(prid, {**base, "field": "package_name", "value": p["name"]}, d, "agency", sc.SRC_AGENCY))
                    if p.get("party"):
                        out[prid].append(_fact(prid, {**base, "field": "contractor", "value": p["party"]}, d, "agency", sc.SRC_AGENCY,
                                               data={"role": "concessionaire" if f["field"] == "concessions" else "developer"}))
                    if p.get("km"):
                        out[prid].append(_fact(prid, {**base, "field": "length_km", "value": p["km"]}, d, "agency", sc.SRC_AGENCY))
                    if p.get("cost_cr") is not None:
                        out[prid].append(_fact(prid, {**base, "field": "cost", "value": {
                            "cost_cr": p["cost_cr"], "kind": "awarded_bid", "basis_key": "epc_contract", "land": None,
                            "approx": False, "label": "Contracted Cost"}}, d, "agency", sc.SRC_AGENCY, data={"scope": "package"}))
                    if p.get("grant_cr") is not None:
                        out[prid].append(_fact(prid, {**base, "field": "grant", "value": {"grant_cr": p["grant_cr"]}}, d,
                                               "agency", sc.SRC_AGENCY))
                    out[rid].append(_fact(rid, {"field": "package", "value": prid, "quote": q}, d, "agency", sc.SRC_AGENCY))
                continue
            out[rid].append(_fact(rid, f, d, "agency", sc.SRC_AGENCY, as_of=f["value"] if f["field"] in (
                "opened", "foundation_stone", "work_start", "award_date") else None, data={"page_date": d["content_date"]}))
    # progress reports
    for d in _docs(conn, sc.SRC_AGENCY, ("progress_report",)):
        e = by_id.get(d["meta"].get("expressway"))
        if not e:
            continue
        parsed = sp.parse_progress_pdf(d["body"] or "")
        if not parsed:
            continue
        as_of = parsed.get("as_of") or d["meta"].get("uploaded") or d["published_at"]
        rid = rid_of[e["id"]]
        out[rid].append(_fact(rid, {"field": "progress", "quote": parsed["quote"], "value": {
            "pct": parsed["overall_pct"], "items": parsed["items"], "structures_total": parsed["structures_total"],
            "structures_done": parsed["structures_done"]}}, d, "agency", sc.SRC_AGENCY, as_of=as_of,
            data={"uploaded": d["meta"].get("uploaded"), "date_from": "report" if parsed.get("as_of") else "upload"}))
    # agency lists ("Proposed Plans")
    for d in _docs(conn, sc.SRC_AGENCY, ("agency_list",)):
        rows = d["meta"].get("rows") or []
        for e in by_id.values():
            lst = e.get("listed_on")
            if not lst or lst["url"] != d["url"]:
                continue
            pat = re.compile(lst["title"], re.I)
            hit = next((r for r in rows if pat.search(r["subject"] or "")), None)
            line = hit["subject"] if hit else next((ln for ln in (d["body"] or "").split("\n") if pat.search(ln)), None)
            if line:
                rid = rid_of[e["id"]]
                out[rid].append(_fact(rid, {"field": "listed", "value": {"list": d["title"], "as": "proposed"},
                                            "quote": line if not hit else hit["subject"]}, d, "agency", sc.SRC_AGENCY,
                                      as_of=(hit or {}).get("date"), data={"page_date": d["content_date"]}))
    # PIB releases whose title names the expressway
    for d in _docs(conn, sc.SRC_PIB):
        title = d["title"] or ""
        for e in by_id.values():
            if not sc.names_expressway(title, e):
                continue
            rid = rid_of[e["id"]]
            pub = (d["published_at"] or "")[:10] or None
            for f in sp.pib_facts(title, d["body"] or "", pub):
                out[rid].append(_fact(rid, f, d, "pib", "pib", as_of=pub, data={"title_names": True}))
            out[rid].append(_fact(rid, {"field": "mention", "value": {"kind": "pib"}, "quote": title}, d, "pib", "pib",
                                  as_of=pub))
    # state press releases and news: mentions only (event log)
    for src, tier in ((sc.SRC_DIPR, "dipr"), (sc.SRC_NEWS, "news")):
        for d in _docs(conn, src):
            title = d["title"] or ""
            hint = d["meta"].get("expressway") or (d["meta"].get("entity_hint") or "").removeprefix("sx:")
            for e in by_id.values():
                named = sc.names_expressway(title, e) or (tier == "dipr" and hint == e["id"] and any(
                    t.replace(" ", "") in title.replace(" ", "") for t in e.get("dipr") or []))
                if not named:
                    continue
                rid = rid_of[e["id"]]
                out[rid].append(_fact(rid, {"field": "mention", "value": {"kind": tier, "publisher": d["meta"].get("publisher")},
                                            "quote": title}, d, tier, src, as_of=(d["published_at"] or "")[:10] or None))
    # curated corrections (config/corrections.toml entries whose entity is one of our public ids)
    for f in curated_facts(cfg):
        out[f["project_key"]].append(f)
    return out


_CURATED_FIELD = {"inauguration": "opened", "opened": "opened", "opened_trial": "opened", "foundation_stone": "foundation_stone",
                  "award": "award_date", "appointed_date": "work_start", "completion": "status_hint", "sanction": "approved",
                  "termination": "terminated"}


_PACKAGE_KEY = re.compile(r"(?:package|group)-\d{1,3}[a-z]?")


def curated_rid(entity: str, cfg: dict) -> str | None:
    """The registry id a corrections.toml entity names: an expressway's public id ("msrdc-samruddhi-mahamarg"), or
    one of its packages ("msrdc-samruddhi-mahamarg-package-7" -> "msrdc:samruddhi-mahamarg/package-7"). A curated
    package entry creates that package under its expressway, like a package read from the agency's own page."""
    for e in sc.expressways(cfg):
        rid = sc.registry_id(e["agency"], e["id"])
        pub = sc.public_id(rid)
        if entity == pub:
            return rid
        if entity.startswith(pub + "-") and _PACKAGE_KEY.fullmatch(entity[len(pub) + 1:]):
            return f"{rid}/{entity[len(pub) + 1:]}"
    if entity.split("-", 1)[0] in {a.lower() for a in sc.agencies(cfg)}:
        return entity.replace("-", ":", 1)
    return None


def _curated_package_facts(c: dict, prid: str, conf: float) -> list[dict]:
    """A curated package (corrections.toml `package = {...}`): its number, stretch, length and contractor, each with
    the words of the source that states it; the expressway gets a `package` fact pointing at it."""
    pk = c.get("package") or {}
    src = c["sources"][0]
    parent = prid.split("/", 1)[0]

    def fact(rid, fld, val, quote, url, title, data=None):
        return {"project_key": rid, "field": fld, "value": val, "quote": quote, "as_of": None, "tier": "curated",
                "source": "curated", "url": url, "doc_title": title, "doc_id": None, "confidence": conf,
                "data": {"correction_id": c["id"], "claim": c.get("claim"), **(data or {})}}
    url, title = pk.get("source_url") or src.get("url"), pk.get("publisher") or src.get("publisher")
    q = pk.get("quote") or src.get("quote") or c.get("quote")
    out = [fact(parent, "package", prid, q, url, title),
           fact(prid, "package_no", str(pk.get("no") or prid.rsplit("-", 1)[1]), q, url, title)]
    if pk.get("stretch"):
        out.append(fact(prid, "package_name", pk["stretch"], q, url, title))
    if pk.get("length_km") is not None:
        out.append(fact(prid, "length_km", float(pk["length_km"]), pk.get("length_quote") or q,
                        pk.get("length_source_url") or url, pk.get("length_publisher") or title))
    if c.get("contractor"):
        out.append(fact(prid, "contractor", c["contractor"].strip(), c.get("contractor_quote") or c.get("quote") or q,
                        c.get("contractor_source_url") or src.get("url"), c.get("contractor_publisher") or src.get("publisher"),
                        {"role": pk.get("role") or "contractor"}))
    return out


def curated_facts(cfg: dict, path=None) -> list[dict]:
    import tomllib
    from .. import config as _config
    p = path or (_config.REPO_ROOT / "config" / "corrections.toml")
    if not p.exists():
        return []
    with open(p, "rb") as fh:
        raw = tomllib.load(fh)
    out = []
    for c in raw.get("correction", []):
        rid = curated_rid(c.get("entity") or "", cfg)
        if rid is None or not c.get("sources"):
            continue
        src = c["sources"][0]
        doc = {"url": src.get("url"), "doc_title": src.get("publisher")}
        if "/" in rid:
            out.extend(_curated_package_facts(c, rid, float(c.get("confidence", 0.95))))
        if c.get("n_packages"):  # how many packages the road was built as, when a source says (more than are listed)
            out.append({"project_key": rid, "field": "n_packages", "value": int(c["n_packages"]),
                        "quote": src.get("quote") or c.get("quote"), "as_of": None, "tier": "curated", "source": "curated",
                        "url": doc["url"], "doc_title": doc["doc_title"], "doc_id": None,
                        "confidence": float(c.get("confidence", 0.95)), "data": {"correction_id": c["id"], "claim": c.get("claim")}})
        field = _CURATED_FIELD.get(c.get("event_type"))
        if field:
            val = "completed" if field == "status_hint" else c.get("date")
            out.append({"project_key": rid, "field": field, "value": val, "quote": src.get("quote") or c.get("quote") or c.get("claim"),
                        "as_of": c.get("date"), "tier": "curated", "source": "curated", "url": doc["url"],
                        "doc_title": doc["doc_title"], "doc_id": None, "confidence": float(c.get("confidence", 0.95)),
                        "data": {"correction_id": c["id"], "claim": c.get("claim"), "scope": c.get("scope", "whole"),
                                 "date_kind": c.get("date_kind", "actual")}})
        for k in c.get("costs") or []:
            if (k.get("unit") or "crore") != "crore":
                continue
            out.append({"project_key": rid, "field": "cost", "value": {"cost_cr": float(k["amount"]), "kind": k.get("cost_kind", "unspecified"),
                                                                     "basis": k.get("basis", "unknown"), "land": None, "approx": False,
                                                                     "label": k.get("note") or ""},
                        "quote": k.get("quote"), "as_of": k.get("as_of"), "tier": "curated", "source": "curated",
                        "url": k.get("source_url") or doc["url"], "doc_title": k.get("publisher") or doc["doc_title"],
                        "doc_id": None, "confidence": 0.95,
                        "data": {"correction_id": c["id"], **({"scope": "package"} if "/" in rid else {})}})
    return out


# ---------------------------------------------------------------------------
# resolution
# ---------------------------------------------------------------------------

def _official(facts, field):
    return [f for f in facts if f["field"] == field and f["tier"] in sc.OFFICIAL_TIERS]


def _first(facts, field, tiers=("agency", "curated", "pib")):
    for t in tiers:
        for f in facts:
            if f["field"] == field and f["tier"] == t:
                return f
    return None


def _consensus_km(facts) -> dict | None:
    for tier in ("agency", "curated", "pib"):
        fs = [f for f in facts if f["field"] == "length_km" and f["tier"] == tier]
        if fs:
            cnt = Counter(round(f["value"], 1) for f in fs)
            top = max(cnt.items(), key=lambda kv: (kv[1], max(len(str(f["value"])) for f in fs if round(f["value"], 1) == kv[0])))[0]
            return max((f for f in fs if round(f["value"], 1) == top), key=lambda f: len(str(f["value"])))
    return None


def _end_of(iso: str | None) -> date | None:
    """The last day a date means: a month-only date ('2021-10') ends on its last day."""
    d = to_date(iso)
    if d is None:
        return None
    if d.precision == "month":
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        return date.fromordinal(nxt.toordinal() - 1)
    return date(d.year, d.month, d.day)


def resolve_status(facts: list[dict]) -> tuple[str, str | None, dict | None, dict]:
    """(status_key, stage, the fact it rests on, extra) from official facts only."""
    opened = sorted((f for f in _official(facts, "opened") if (f["data"].get("scope") or "whole") == "whole" and f["value"]),
                    key=lambda f: (f["value"], {"agency": 0, "curated": 1, "pib": 2}[f["tier"]]))
    sections = [f for f in _official(facts, "opened") if (f["data"].get("scope") or "whole") == "section"]
    progress = sorted(_official(facts, "progress"), key=lambda f: f["as_of"] or "")
    latest_p = progress[-1] if progress else None
    hint = {f["value"]: f for f in _official(facts, "status_hint")}
    extra = {"sections_opened": [{"date": f["value"], "section": f["data"].get("section"), "source": f["source"],
                                  "url": f["url"]} for f in sections]}
    if opened:
        o = opened[0]
        done = (latest_p and latest_p["value"]["pct"] >= 99.5) or "completed" in hint
        return ("completed" if done else "open_to_traffic"), "open", o, extra
    if "completed" in hint:
        return "completed", "open", hint["completed"], extra
    if (latest_p and latest_p["value"]["pct"] < 100) or _official(facts, "work_start") or "under_construction" in hint or sections:
        f = latest_p or (_official(facts, "work_start") or [None])[0] or hint.get("under_construction") or sections[0]
        return "under_construction", "construction", f, extra
    if _official(facts, "award_date") or any(f["field"] == "package" for f in facts if f["tier"] == "agency"):
        return "awarded_not_started", "award", (_official(facts, "award_date") or [None])[0], extra
    if _official(facts, "approved"):
        return "approved_not_awarded", "sanction", _official(facts, "approved")[0], extra
    if _official(facts, "listed"):
        return "not_published", "proposed", _official(facts, "listed")[0], extra
    return "not_published", None, None, extra


def current_cost(facts: list[dict]) -> dict | None:
    """The figure shown as the project's cost: the agency's own whole-project figure (land included first), else a
    curated one, else PIB's (wording only, basis not stated)."""
    fs = [f for f in facts if f["field"] == "cost" and f["tier"] in sc.OFFICIAL_TIERS
          and (f.get("data") or {}).get("scope", "whole") == "whole"]
    if not fs:
        return None
    rank = {"total_project_cost": 0, "project_cost_excl_land": 1, "project_cost_land_unstated": 2}
    return min(fs, key=lambda f: ({"agency": 0, "curated": 1, "pib": 2}[f["tier"]], rank.get(basis_key(f), 3),
                                  f["value"]["kind"] != "sanctioned", -(to_date(f["as_of"]) or date(1900, 1, 1)).toordinal()))


def cost_comparisons(facts: list[dict], packages: list[dict]) -> list[dict]:
    """Every pair of whole-project figures (and the sum of package contracts), comparable or not, with why."""
    fs = [f for f in facts if f["field"] == "cost" and f["tier"] in sc.OFFICIAL_TIERS
          and (f.get("data") or {}).get("scope", "whole") == "whole"]
    figs = [{"cost_cr": f["value"]["cost_cr"], "basis_key": basis_key(f), "kind": f["value"]["kind"], "tier": f["tier"],
             "source": f["source"], "url": f["url"], "as_of": f["as_of"], "approx": f["value"].get("approx"),
             "quote": f["quote"]} for f in fs]
    pk = [p for p in packages if p.get("cost_cr") is not None]
    if pk:
        figs.append({"cost_cr": round(sum(p["cost_cr"] for p in pk), 2), "basis_key": "epc_contracts_sum", "kind": "awarded_bid",
                     "tier": "agency", "source": sc.SRC_AGENCY, "url": pk[0].get("url"), "as_of": None, "approx": False,
                     "quote": None, "n_packages": len(pk)})
    seen, uniq = set(), []
    for g in figs:
        k = (g["cost_cr"], g["basis_key"], g["tier"])
        if k not in seen:
            seen.add(k)
            uniq.append(g)
    out = []
    for i, a in enumerate(uniq):
        for b in uniq[i + 1:]:
            if a["cost_cr"] == b["cost_cr"] and a["basis_key"] == b["basis_key"]:
                continue
            same = a["basis_key"] == b["basis_key"] and a["basis_key"] not in ("not_stated", "project_cost_land_unstated",
                                                                               "unknown")
            row = {"a": a, "b": b, "comparable": same}
            if same:
                older, newer = sorted((a, b), key=lambda g: g.get("as_of") or "")
                row["pct"] = round((newer["cost_cr"] - older["cost_cr"]) / older["cost_cr"] * 100, 1) if older["cost_cr"] else None
            else:
                row["why"] = "bases_differ" if a["basis_key"] != b["basis_key"] else "basis_not_stated"
            out.append(row)
    return out


def build_row(e: dict, facts: list[dict], agency: dict, today: date) -> dict:
    status, stage, sfact, extra = resolve_status(facts)
    km = _consensus_km(facts)
    lanes = _first(facts, "lanes")
    mode = _first(facts, "mode")
    districts = _first(facts, "districts")
    opened = sorted(_official(facts, "opened"), key=lambda f: f["value"] or "9999")
    opened_whole = [f for f in opened if (f["data"].get("scope") or "whole") == "whole"]
    sched = _first(facts, "scheduled_completion")
    work = _first(facts, "work_start")
    award = _first(facts, "award_date")
    found = _first(facts, "foundation_stone", ("agency", "curated", "pib"))
    progress = sorted(_official(facts, "progress"), key=lambda f: f["as_of"] or "")
    latest_p = progress[-1] if progress else None
    cost = current_cost(facts)
    pk_ids = sorted({f["value"] for f in facts if f["field"] == "package"})
    npk = _first(facts, "n_packages")
    late_days = None
    if status in ("under_construction", "awarded_not_started", "approved_not_awarded") and sched:
        end = _end_of(sched["value"])
        late_days = max(0, (today - end).days) if end else None
    opened_vs_target = None
    if opened_whole and sched:
        end = _end_of(sched["value"])
        od = to_date(opened_whole[0]["value"])
        if end and od:
            opened_vs_target = (date(od.year, od.month, od.day) - end).days
    return {
        "agency": e["agency"], "agency_name": agency["name"], "name": e["name"], "short_name": e.get("short_name"),
        "kind": "expressway", "parent": None, "states": list(e.get("states") or []),
        "districts": districts["value"] if districts else [], "length_km": km["value"] if km else None,
        "lanes": lanes["value"] if lanes else None, "mode_raw": mode["value"] if mode else None,
        "status_key": status, "stage": stage, "status_fact": sfact, "status_extra": extra,
        "opened_date": opened_whole[0]["value"] if opened_whole else None, "opened_fact": opened_whole[0] if opened_whole else None,
        "scheduled_completion": sched["value"] if sched else None, "scheduled_fact": sched,
        "work_start": work["value"] if work else None, "work_fact": work,
        "award_date": award["value"] if award else None, "award_fact": award,
        "foundation_date": found["value"] if found else None, "foundation_fact": found,
        "physical_pct": latest_p["value"]["pct"] if latest_p else None, "progress_as_of": latest_p["as_of"] if latest_p else None,
        "progress_fact": latest_p, "progress_history": [{"as_of": f["as_of"], "pct": f["value"]["pct"], "url": f["url"]} for f in progress],
        "cost_inr": _inr(cost["value"]["cost_cr"]) if cost else None, "cost_fact": cost,
        "cost_basis_key": basis_key(cost) if cost else None,
        "late_by_days": late_days, "opened_vs_target_days": opened_vs_target,
        "contractor": None, "packages": pk_ids, "n_packages": (npk["value"] if npk else (len(pk_ids) or None)),
        "length_fact": km, "districts_fact": districts, "start_point": (_first(facts, "start_point") or {}).get("value"),
        "end_point": (_first(facts, "end_point") or {}).get("value"),
    }


def build_package_row(prid: str, facts: list[dict], parent: dict, e: dict) -> dict:
    no = _first(facts, "package_no")
    pname = _first(facts, "package_name")
    party = _first(facts, "contractor")
    km = _first(facts, "length_km")
    cost = _first(facts, "cost")
    grant = _first(facts, "grant")
    # a curated package's own award (an LoA date the source states, not the day a filing reported it); else its road's
    award = next((f for f in facts if f["field"] == "award_date" and f["tier"] == "curated"
                  and (f.get("data") or {}).get("date_kind", "actual") == "actual"), None)
    key = prid.split("/", 1)[1]
    label = key.replace("-", " ").title()
    base = parent.get("short_name") or re.sub(r"\s*\([^)]*\)", "", parent["name"])
    return {
        "agency": parent["agency"], "agency_name": parent["agency_name"], "name": f"{base} – {label}",
        "short_name": None, "package_name": pname["value"] if pname else None, "kind": "expressway_package",
        "parent": sc.registry_id(e["agency"], e["id"]), "states": parent["states"], "districts": [],
        "length_km": km["value"] if km else None, "lanes": parent.get("lanes"), "mode_raw": parent.get("mode_raw"),
        "status_key": parent["status_key"], "stage": parent["stage"], "status_fact": parent.get("status_fact"),
        "status_extra": {"from_parent": True}, "opened_date": parent.get("opened_date"), "opened_fact": parent.get("opened_fact"),
        "scheduled_completion": parent.get("scheduled_completion"), "scheduled_fact": parent.get("scheduled_fact"),
        "work_start": parent.get("work_start"), "work_fact": parent.get("work_fact"),
        "award_date": award["value"] if award else parent.get("award_date"),
        "award_fact": award or parent.get("award_fact"),
        "foundation_date": None, "foundation_fact": None,
        "physical_pct": None, "progress_as_of": None, "progress_fact": None, "progress_history": [],
        "cost_inr": _inr(cost["value"]["cost_cr"]) if cost else None, "cost_fact": cost,
        "cost_basis_key": basis_key(cost) if cost else None, "grant_cr": grant["value"]["grant_cr"] if grant else None,
        "grant_fact": grant, "late_by_days": parent.get("late_by_days"), "opened_vs_target_days": parent.get("opened_vs_target_days"),
        "contractor": party["value"] if party else None, "contractor_role": (party or {}).get("data", {}).get("role"),
        "contractor_fact": party, "packages": [], "n_packages": None, "length_fact": km, "districts_fact": None,
        "package_no": no["value"] if no else None, "start_point": None, "end_point": None,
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
            "quote": f.get("quote"), "quote_verified": f.get("quote_verified"), "value": f.get("value")}


def _attrs(row: dict, g: dict, comparisons: list[dict]) -> dict:
    return {"kind": row["kind"], "parent": row.get("parent"), "agency_name": row["agency_name"], "short_name": row.get("short_name"),
            "stage": row.get("stage"), "opened_date": row.get("opened_date"), "work_start": row.get("work_start"),
            "award_date": row.get("award_date"), "foundation_date": row.get("foundation_date"),
            "scheduled_completion": row.get("scheduled_completion"), "opened_vs_target_days": row.get("opened_vs_target_days"),
            "progress_as_of": row.get("progress_as_of"), "progress_history": row.get("progress_history") or [],
            "cost_basis_key": row.get("cost_basis_key"), "grant_cr": row.get("grant_cr"), "packages": row.get("packages") or [],
            "n_packages": row.get("n_packages"), "package_no": row.get("package_no"), "contractor_role": row.get("contractor_role"),
            "start_point": row.get("start_point"), "end_point": row.get("end_point"),
            "status_extra": row.get("status_extra") or {},
            "facts": {k: _fref(row.get(k)) for k in ("status_fact", "opened_fact", "scheduled_fact", "work_fact", "award_fact",
                                                     "foundation_fact", "progress_fact", "cost_fact", "length_fact",
                                                     "districts_fact", "grant_fact", "contractor_fact")},
            "cost_comparisons": comparisons,
            "geometry": {k: g.get(k) for k in ("approximate", "method", "source", "licence", "osm", "note", "places",
                                               "osm_status")} if g else None,
            "tracked": tracked(row)}


def snapshot(engine, cfg: dict | None = None, *, today: date | None = None, run_id: str | None = None,
             geometry: dict | None = None, offline_geo: bool = False, log=print) -> dict:
    """Rebuild every state expressway (and package) from stored documents; record what changed since last time."""
    from ..costs import emit_cost
    from ..plain import mode_key
    from ..registry import _db_row, _row_out, _write_version
    from .base import emit_event
    from . import state_expressway_geo as sg

    cfg = cfg or sc.load_config()
    today = today or datetime.now(IST).date()
    snap_date = today.isoformat()
    run_id = run_id or ("sx-snap-" + datetime.now().strftime("%Y%m%dT%H%M%S"))
    stats = Counter()
    ags = sc.agencies(cfg)
    with engine.connect() as conn:
        facts_by = collect(conn, cfg)
        existing = {r.id: _row_out(r._mapping) for r in conn.execute(select(db.registry_projects).where(
            db.registry_projects.c.layer == sc.LAYER)).fetchall()}
        cache: dict[str, str] = {}
        for rid, fs in facts_by.items():
            for f in fs:
                if f["tier"] == "config":
                    f["quote_verified"] = None
                    continue
                hay = _doc_text(conn, f.get("doc_id"), cache)
                q = f.get("quote") or ""
                f["quote_verified"] = sc.quote_in(q[:400], hay) if q and hay else (None if f["tier"] == "curated" else False)
                stats["quotes_verified" if f["quote_verified"] else "quotes_unverified"] += f["tier"] != "curated"
    has_baseline = bool(existing)
    rows: dict[str, dict] = {}
    by_id = {e["id"]: e for e in sc.expressways(cfg)}
    for e in by_id.values():
        rid = sc.registry_id(e["agency"], e["id"])
        fs = facts_by.get(rid, [])
        # an official source must name it before it gets a row (the catalogue alone is not evidence)
        if not any(f["tier"] in ("agency", "pib", "curated", "dipr") for f in fs):
            stats["watched_only"] += 1
            continue
        if any(f["quote_verified"] is False and f["tier"] in ("agency", "pib") for f in fs):
            stats["projects_with_unverified_quotes"] += 1
        row = build_row(e, [f for f in fs if f["quote_verified"] is not False or f["tier"] in ("dipr", "news")],
                        ags[e["agency"]], today)
        rows[rid] = row
        pkgs = []
        for prid in row["packages"]:
            prow = build_package_row(prid, [f for f in facts_by.get(prid, []) if f["quote_verified"] is not False], row, e)
            rows[prid] = prow
            pkgs.append({"rid": prid, "cost_cr": (prow["cost_fact"] or {}).get("value", {}).get("cost_cr"),
                         "url": (prow["cost_fact"] or {}).get("url")})
        row["_comparisons"] = cost_comparisons(fs, pkgs)
    stats["projects"] = sum(1 for r in rows.values() if r["kind"] == "expressway")
    stats["packages"] = sum(1 for r in rows.values() if r["kind"] == "expressway_package")
    geoms = geometry if geometry is not None else sg.geometries(engine, rows, cfg, run_id=run_id, offline=offline_geo, log=log)
    # ---- write facts
    all_facts = [f for rid, fs in facts_by.items() if rid in rows for f in fs if f["tier"] != "config"]
    with engine.begin() as conn:
        _write_facts(conn, all_facts)
    stats["facts"] = len(all_facts)
    for rid, row in rows.items():
        with engine.begin() as conn:
            g = geoms.get(rid) or {}
            snap = tracked(row)
            fp = fingerprint(snap)
            prev = existing.get(rid)
            agency, native = rid.split(":", 1)
            common = {
                "id": rid, "agency": row["agency"], "native_id": native, "layer": sc.LAYER, "name": row["name"],
                "package_name": row.get("package_name"), "description": None, "length_km": row["length_km"],
                "lanes": row.get("lanes"), "lanes_raw": f"{row['lanes']} lanes" if row.get("lanes") else None,
                "mode_raw": row.get("mode_raw"), "mode_key": mode_key(row.get("mode_raw")) if row.get("mode_raw") else "unknown",
                "scheme": None, "phase": row.get("stage"), "piu": row["agency_name"], "ro": None, "states": row["states"],
                "state_source": "source", "nh": None, "nh_old": None, "status_raw": _status_raw(row),
                "status_key": row["status_key"], "late_by_days": row.get("late_by_days"),
                "scheduled_completion_date": row.get("scheduled_completion"), "appointed_date": row.get("work_start"),
                "loa_date": row.get("award_date"), "physical_pct": row.get("physical_pct"), "financial_pct": None,
                "cost_inr": row.get("cost_inr"), "cost_cr": round(row["cost_inr"] / 1e7, 2) if row.get("cost_inr") else None,
                "cost_basis": costs_basis(row["cost_basis_key"]) if row.get("cost_basis_key") else None,
                "districts": row.get("districts") or [], "constituencies": [], "field_type": "Greenfield",
                "project_type": row["kind"], "corridor": rows[row["parent"]]["name"] if row.get("parent") in rows else None,
                "contractor": row.get("contractor"), "consultants": {}, "status_codes": {},
                "source_updated_at": max([f.get("as_of") or "" for f in facts_by.get(rid, []) if f["tier"] in sc.OFFICIAL_TIERS]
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
                    **common, "public_id": sc.public_id(rid), "version": 1, "first_seen": snap_date})))
                _write_version(conn, rid, 1, kind, snap_date, run_id, snap, [])
                stats["new"] += 1
                stats["versions"] += 1
                if kind == "listed":
                    emit_event(conn, None, **_presence_event(rid, row, snap_date))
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
                        ev = change_event(rid, row, ch, snap_date)
                        if ev:
                            emit_event(conn, None, **ev)
                            stats["events"] += 1
                else:
                    stats["unchanged"] += 1
                upd = _db_row({**common, "version": version})
                upd.pop("id", None)
                conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == rid).values(**upd))
            stats["events"] += source_events(conn, rid, row, facts_by.get(rid, []))
            stats["costs"] += write_costs(conn, rid, row, facts_by.get(rid, []), emit_cost)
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
        last = conn.execute(select(sc.sx_snapshots).order_by(sc.sx_snapshots.c.taken_at.desc()).limit(1)).first()
        conn.execute(sc.sx_snapshots.insert().values(
            id=run_id, snapshot_date=snap_date, taken_at=db.now_iso(), fingerprint=fp_all, projects=len(rows),
            facts=len(all_facts), status="unchanged" if last is not None and last.fingerprint == fp_all else "ok",
            stats=db.dumps(dict(stats))))
    log(f"[sx/registry] {dict(stats)}")
    return dict(stats)


def _status_raw(row: dict) -> str:
    """What the status rests on, in the source's terms (kept beside the plain status)."""
    f = row.get("status_fact")
    if not f:
        return f"{row['status_key']}: no status published"
    what = {"opened": "opened / inaugurated", "progress": "progress report", "status_hint": "agency page says",
            "work_start": "works started", "award_date": "award", "listed": "listed by the agency as proposed",
            "approved": "approved"}.get(f["field"], f["field"])
    v = f.get("value")
    val = f"{v['pct']}%" if f["field"] == "progress" else (v if isinstance(v, str) else "")
    when = f", {f['as_of']}" if f.get("as_of") else ""
    return f"{row['status_key']}: {what} {val} ({SOURCE_LABEL.get(f['source'], f['source'])}{when})".replace("  ", " ")


def _write_facts(conn, facts: list[dict]) -> None:
    now = db.now_iso()
    old = {r.id: r.first_seen_at for r in conn.execute(select(sc.sx_facts.c.id, sc.sx_facts.c.first_seen_at)).fetchall()}
    conn.execute(sc.sx_facts.delete())
    seen = set()
    for f in facts:
        skey = f.get("doc_id") or f.get("url") or f["source"]
        fid = sc.fact_id(f["project_key"], f["field"], f["value"], f"{f['source']}|{skey}|{(f.get('quote') or '')[:80]}")
        if fid in seen:
            continue
        seen.add(fid)
        conn.execute(sc.sx_facts.insert().values(
            id=fid, project_key=f["project_key"], field=f["field"], value=db.dumps(f["value"]), as_of=f.get("as_of"),
            source=f["source"], tier=f["tier"], source_url=f.get("url"), source_title=f.get("doc_title"),
            doc_id=f.get("doc_id"), evidence=(f.get("quote") or "")[:1500] or None, quote_verified=f.get("quote_verified"),
            extractor="config" if f["tier"] == "config" else "rule", confidence=f["confidence"],
            data=db.dumps(f.get("data") or {}), first_seen_at=old.get(fid, now), last_seen_at=now))


def _presence_event(rid: str, row: dict, snap_date: str) -> dict:
    from .. import plain
    return {"item_type": "registry", "item_id": rid, "source": sc.SOURCE, "source_url": None, "confidence": 0.9,
            "extractor": "diff", "event_type": "registry_listed", "key": f"listed|{snap_date}",
            "stage": STATUS_STAGE.get(row["status_key"], "concept_dpr"), "event_date": snap_date, "date_kind": "reported",
            "title": plain.t("sx.hist.listed"), "evidence": f"{rid} first seen on {snap_date}",
            "data": {"observed_on": snap_date, "agency": row["agency"]}}


def change_event(rid: str, row: dict, ch: dict, snap_date: str) -> dict | None:
    from . import state_expressway_plain as spl
    f = ch["field"]
    if f not in EVENT_FIELDS:
        return None
    base = {"item_type": "registry", "item_id": rid, "source": sc.SOURCE, "source_url": None, "confidence": 0.9,
            "extractor": "diff", "key": f"{f}|{ch['old']}|{ch['new']}|{snap_date}", "title": spl.change_text(f, ch["old"], ch["new"]),
            "evidence": f"{f}: {ch['old']!r} -> {ch['new']!r}", "data": {**ch, "observed_on": snap_date}}
    if f == "status_key":
        return {**base, "event_type": "registry_status_changed", "stage": STATUS_STAGE.get(ch["new"], "construction"),
                "event_date": snap_date, "date_kind": "reported",
                "data": {**base["data"], "old_status": ch["old"], "new_status": ch["new"]}}
    if f == "scheduled_completion":
        d = {**base["data"]}
        if ch["old"] and ch["new"]:
            d["delta_days"] = days_between(ch["new"], ch["old"])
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
    if f == "opened_date":
        return {**base, "event_type": "sx_opened_changed", "stage": "completion", "event_date": ch["new"] or snap_date,
                "date_kind": "actual" if ch["new"] else "reported"}
    return None


def source_events(conn, rid: str, row: dict, facts: list[dict]) -> int:
    """Dated events read from the sources themselves; deterministic ids, so re-runs add nothing."""
    from . import state_expressway_plain as spl
    from .base import emit_event
    n = 0

    def ev(event_type, key, stage, d, kind, title, f, data=None):
        nonlocal n
        gated = f["tier"] in sc.OFFICIAL_TIERS and f.get("quote_verified") is not False
        conf = f["confidence"] if gated else min(f["confidence"], 0.6)
        state = emit_event(conn, None, item_type="registry", item_id=rid, event_type=event_type, key=key, stage=stage,
                           event_date=d, date_kind=kind, title=title, source=f["source"], source_url=f.get("url"),
                           evidence=f.get("quote"), confidence=conf, extractor="curated" if f["tier"] == "curated" else "rule",
                           data={**(data or {}), "tier": f["tier"], "quote_verified": f.get("quote_verified"),
                                 "source_title": f.get("doc_title"), "gated": gated,
                                 "possible_match": f["tier"] in ("dipr", "news")})
        n += state != "same"

    src = lambda f: spl.source_label(f["source"], row["agency"])  # noqa: E731
    for f in facts:
        fld, v = f["field"], f["value"]
        dk = f"{f.get('doc_id') or f.get('url')}"
        if fld == "opened" and v:
            scope = f["data"].get("scope") or "whole"
            ev("sx_opened", f"opened|{v}|{scope}|{dk}", "completion", v, "actual",
               spl.t("sx.ev.opened_section" if scope == "section" else "sx.ev.opened", source=src(f),
                     section=f["data"].get("section") or ""), f, {"scope": scope, "section": f["data"].get("section")})
        elif fld == "foundation_stone" and v:
            ev("sx_foundation_stone", f"found|{v}|{dk}", "construction", v, "actual", spl.t("sx.ev.foundation", source=src(f)), f)
        elif fld == "work_start" and v:
            ev("sx_work_started", f"start|{v}|{dk}", "construction", v, "actual", spl.t("sx.ev.work_start", source=src(f)), f)
        elif fld == "award_date" and v:  # a curated "reported" award: the day a filing / release reported the LoA
            ev("sx_awarded", f"award|{v}|{dk}", "award", v, (f.get("data") or {}).get("date_kind") or "actual",
               spl.t("sx.ev.award", source=src(f)), f)
        elif fld == "scheduled_completion" and v:
            ev("sx_target", f"target|{v}|{dk}", "completion", v, "planned", spl.t("sx.ev.target", date=spl.fmt_date(v), source=src(f)), f)
        elif fld == "progress" and f.get("as_of"):
            ev("sx_progress", f"progress|{v['pct']}|{f['as_of']}|{dk}", "construction", f["as_of"], "reported",
               spl.t("sx.ev.progress", pct=spl.fmt_pct(v["pct"]), source=src(f)), f, {"pct": v["pct"]})
        elif fld == "listed":  # undated rows stay undated (the page's read date is kept as observed_on)
            ev("sx_listed_proposed", f"listed|{dk}", "concept_dpr", f.get("as_of"), "reported", spl.t("sx.ev.listed", source=src(f)),
               f, {"observed_on": f["data"].get("page_date")})
        elif fld == "cost" and f["tier"] in ("agency", "pib", "curated") and (f.get("data") or {}).get("scope", "whole") == "whole":
            ev("sx_cost_reported", f"cost|{v['cost_cr']}|{dk}", "sanction", f.get("as_of"), "reported",
               spl.t("sx.ev.cost", cost=spl.fmt_cr(v["cost_cr"]), source=src(f), basis=spl.basis_text(basis_key(f))), f,
               {"cost_cr": v["cost_cr"], "basis_key": basis_key(f), "approx": v.get("approx"),
                "observed_on": f["data"].get("page_date")})
        elif fld == "mention" and f["tier"] in ("dipr", "news"):
            ev("sx_mention", f"mention|{dk}", "construction", f.get("as_of"), "reported",
               spl.t("sx.ev.mention", title=(f.get("quote") or "")[:200]), f, {"publisher": (v or {}).get("publisher")})
    return n


def write_costs(conn, rid: str, row: dict, facts: list[dict], emit_cost) -> int:
    n = 0
    for f in facts:
        if f["field"] != "cost" or f["tier"] not in ("agency", "pib", "curated") or f.get("quote_verified") is False:
            continue
        v = f["value"]
        bk = basis_key(f)
        land_note = {"total_project_cost": "including the cost of land (as published)",
                     "project_cost_excl_land": "excluding the cost of land (as published)"}.get(bk)
        emit_cost(conn, None, item_type="registry", item_id=rid,
                  key=f"sx|{v['cost_cr']}|{bk}|{f.get('doc_id') or f.get('url')}", cost_kind=v.get("kind") or "unspecified",
                  amount_inr=_inr(v["cost_cr"]), basis=costs_basis(bk), as_of_date=f.get("as_of"), source=f["source"],
                  source_url=f.get("url"), evidence=f.get("quote"), confidence=f["confidence"], extractor="rule",
                  raw_text=f"{'approx. ' if v.get('approx') else ''}{v['cost_cr']} crore",
                  scope_km=row.get("length_km"), scope_note=land_note,
                  data={"basis_key": bk, "approx": v.get("approx"), "label": v.get("label"), "tier": f["tier"],
                        "quote_verified": f.get("quote_verified"), "source_title": f.get("doc_title"), "registry_id": rid,
                        "page_date": (f.get("data") or {}).get("page_date")})
        n += 1
    return n
