"""Rail tenders: organisation -> agency mapping (config/rail.toml [[tender_org]]) and the TENDERS linking hook.

Each rail project becomes a `tender_link.Target`:
  orgs     the organisation patterns of its executing agency (NHSRCL, DFCCIL, RVNL, IRCON, K-RIDE, KRCL, ...);
           projects whose builder is not published accept any rail organisation in the mapping
  terms    its place names as regexes; both ends must appear (min_terms 2) except for the flagships, which use
           corridor words (bullet train / MAHSR packages, WDFC / EDFC section names)
`link(engine)` writes the "rail" linker's rows in `tender_project_links` (replaced on every run, so a project that
disappears unlinks its tenders). IREPS, where zonal railways publish most works tenders, is robots-blocked and
login-gated, so zonal works tenders are not available to link.
"""

from __future__ import annotations

import re

from sqlalchemy import select

from .. import db
from . import rail_common as rc

FLAGSHIP_TERMS = {
    "hsr:nhsrcl-mumbai-ahmedabad-hsr": [r"bullet train", r"high[- ]speed rail", r"\bMAHSR\b", r"\bMAHSR[- ]?[CTPE]-?\d"],
    "dfc:dfccil-western-dfc": [r"western (?:dedicated )?freight corridor", r"\bWDFC\b", r"\bJNPT\b", r"vaitarna", r"rewari", r"dadri"],
    "dfc:dfccil-eastern-dfc": [r"eastern (?:dedicated )?freight corridor", r"\bEDFC\b", r"sahnewal", r"son ?nagar", r"khurja", r"bhaupur"],
}


def org_patterns(cfg: dict) -> dict[str, list[str]]:
    """executing agency -> org regexes, from [[tender_org]]."""
    out: dict[str, list[str]] = {}
    for t in cfg.get("tender_org", []):
        out.setdefault(t["executing_agency"], []).extend(re.escape(p) for p in t["patterns"])
    return out


def agency_for_org(org: str, cfg: dict | None = None) -> dict | None:
    """The [[tender_org]] entry an organisation name belongs to ({agency, executing_agency, project?}), or None."""
    cfg = cfg or rc.load_config()
    o = (org or "").lower()
    for t in cfg.get("tender_org", []):
        if any(p.lower() in o for p in t["patterns"]):
            return {k: t.get(k) for k in ("agency", "executing_agency", "project")}
    return None


def _term(place: str) -> str:
    words = [re.escape(w) for w in place.split()]
    return r"\b" + r"[\s-]*".join(words) + r"\b"


def tender_targets(engine) -> list:
    from ..tender_link import Target
    cfg = rc.load_config()
    orgs = org_patterns(cfg)
    any_rail = sorted({p for v in orgs.values() for p in v})
    pinned = {t["project"]: t for t in cfg.get("tender_org", []) if t.get("project")}
    out = []
    with engine.connect() as conn:
        rows = conn.execute(select(db.registry_projects.c.id, db.registry_projects.c.public_id, db.registry_projects.c.name,
                                   db.registry_projects.c.piu, db.registry_projects.c.states, db.registry_projects.c.attrs)
                            .where(db.registry_projects.c.agency.in_(rc.AGENCIES), db.registry_projects.c.present.is_(True))).fetchall()
    hsr_flags = {f["key"]: f for f in cfg.get("flagship", []) if f["key"].startswith("hsr:")
                 and not f.get("progress_sentences", True)}
    for r in rows:
        if r.id in hsr_flags:
            out.append(hsr_target(r, hsr_flags[r.id], orgs.get("NHSRCL") or []))
            continue
        if r.id in FLAGSHIP_TERMS:
            org = pinned.get(r.id, {}).get("patterns") or ([("DFCCIL"), "Dedicated Freight Corridor"] if r.id.startswith("dfc:") else [])
            out.append(Target(project_id=r.public_id, registry_id=r.id, name=r.name, terms=FLAGSHIP_TERMS[r.id],
                              orgs=[re.escape(o) for o in org], min_terms=1))
            continue
        places = rc.place_tokens(r.name or "")
        if len(places) < 2:
            continue
        agency = (r.piu or "").split(" (")[0]
        out.append(Target(project_id=r.public_id, registry_id=r.id, name=r.name,
                          terms=[_term(places[0]), _term(places[-1])] + [_term(p) for p in places[1:-1]][:2],
                          orgs=orgs.get(agency) or any_rail, min_terms=2))
    return out


_PLACE_ALT = {"bengaluru": ["bengaluru", "bangalore"], "mysuru": ["mysuru", "mysore"], "nashik": ["nashik", "nasik"],
              "ahmedabad": ["ahmedabad", "amdavad"]}
HSR_WORDS = r"high[\s-]*speed|\bHSR\b|bullet"


def hsr_target(r, f: dict, nhsrcl_orgs: list[str]):
    """An announced HSR corridor: NHSRCL tenders naming both end cities and high-speed rail (min 3 terms), plus the
    corridor's own short forms (`tender_terms`, e.g. CBHSR). The MAHSR target never names these cities, so a
    corridor's DPR / survey tender is not taken for the bullet train under construction."""
    from ..tender_link import Target
    from .rail_hsr import canon
    st = f.get("stations") or f.get("endpoints") or []
    ends = [canon(st[0]), canon(st[-1])] if len(st) >= 2 else []
    terms = [r"\b(?:" + "|".join(_PLACE_ALT.get(e, [e])) + r")\b" for e in ends] + [HSR_WORDS] + list(f.get("tender_terms") or [])
    return Target(project_id=r.public_id, registry_id=r.id, name=r.name, terms=terms, orgs=nhsrcl_orgs, min_terms=3)


def link(engine) -> dict:
    try:
        from ..tender_link import link_tenders
        targets = tender_targets(engine)
        return {"targets": len(targets), **(link_tenders(engine, "rail", targets) or {})}
    except Exception as exc:  # noqa: BLE001 - the tenders tables may not exist yet on this DB
        return {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
