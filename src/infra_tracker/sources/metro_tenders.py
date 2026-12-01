"""Metro / RRTS lines as tender-linking targets (the TENDERS work's generic hook, tender_link.py).

`tender_targets(engine)` is the provider listed under [linking] providers in config/portals.toml, so `tracker tenders
link` (daily) links tenders to metro lines; `link(engine)` does the same on demand (`tracker metro link-tenders`).
Linker name: metro_tenders (its rows are replaced on every run).

A target per line in the registry: the organisations of its system (config/metro.toml [[tender_org]] `org`
patterns), its catalogue aliases rewritten for raw tender text (line name, termini, corridor words), and the line's
[[tender_hint]] patterns (raw regexes: "Phase-2A", "NS corridor", a reference-number code), sector metro.
A system with a single line also matches on the city name. Tenders that name several lines (or only the system)
stay in `review` or unlinked: the hook accepts a link only 0.15 ahead of the runner-up.
"""

from __future__ import annotations

import re

from sqlalchemy import select

from .. import db
from . import metro_catalogue as mc

LINKER = "metro_tenders"
# aliases too generic to tie a tender to one line ("airport", "line 1", "phase 2", "east west", short codes)
_GENERIC = re.compile(r"^(?:airport.*|line \\?.*|line \d.*|east ?west|north ?south|phase.*|priority corridor|"
                      r"corridor.*|super priority|.{0,5})$")


def raw_pattern(alias: str) -> str:
    """An alias written for normalised text ('kalena agrahara', 'r ?k ashram') -> one for raw titles."""
    return alias.replace(" ?", r"[\s.\-–—_/,()]*").replace(" ", r"[\s.\-–—_/,()]+")


def _org_patterns(cat: mc.Catalogue, system: str) -> list[str]:
    pats = []
    for rule in cat.tender_orgs:
        systems = {rule["system"], *(rule.get("title_systems") or {}).values()}
        if system in systems:
            p = re.sub(r"^\(\?i\)", "", rule["org"])
            if p not in pats:
                pats.append(p)
    return pats


def tender_targets(engine) -> list:
    from ..tender_link import Target

    cat = mc.cached()
    with engine.connect() as conn:
        rows = conn.execute(select(db.registry_projects.c.id, db.registry_projects.c.public_id,
                                   db.registry_projects.c.native_id, db.registry_projects.c.name).where(
            db.registry_projects.c.agency.in_(("metro", "rrts")), db.registry_projects.c.present.is_(True))).fetchall()
    per_system: dict[str, int] = {}
    for r in rows:
        if r.native_id in cat.lines:
            per_system[cat.lines[r.native_id].system] = per_system.get(cat.lines[r.native_id].system, 0) + 1
    out = []
    for r in rows:
        line = cat.lines.get(r.native_id)
        if line is None:
            continue
        orgs = _org_patterns(cat, line.system)
        if not orgs:
            continue
        terms = [raw_pattern(a) for a in line.aliases if not _GENERIC.match(a)]
        terms += [re.sub(r"^\(\?i\)", "", h["pattern"]) for h in cat.tender_hints
                  if h["line"] == line.id and h["system"] == line.system]
        if per_system.get(line.system) == 1:
            s = cat.systems[line.system]
            terms.append(raw_pattern(mc.norm_name(s.city.split(" and ")[0])))
        terms = list(dict.fromkeys(t for t in terms if len(t) >= 4))
        out.append(Target(project_id=r.public_id, terms=terms, orgs=orgs, sectors=["metro"], registry_id=r.id,
                          name=r.name))
    return out


def link(engine) -> dict:
    from ..tender_link import link_tenders
    return link_tenders(engine, LINKER, tender_targets(engine))
