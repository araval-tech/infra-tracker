"""State expressways as tender-linking targets (tender_link.py's provider hook).

`tender_targets(engine)` is listed under [linking] providers in config/portals.toml, so `tracker tenders link` (daily)
links the state agencies' tenders on the GePNIC portals (UPEIDA's on etender.up.nic.in) to their expressways; linker
`state_expressways` (rows replaced every run). A target per expressway in the registry: its agency's organisation
(`tender_org` in config/state_expressways.toml), the expressway's `tender_terms` (short forms used in tender titles,
e.g. "FLE", "ALE_PE Link") or else its aliases, and its states. Tenders that name several expressways, or only
"UPEIDA expressways", stay unlinked or in review (the hook needs a clear winner).
"""

from __future__ import annotations

from sqlalchemy import select

from .. import db
from . import state_expressway_common as sc

LINKER = "state_expressways"


def tender_targets(engine) -> list:
    from ..tender_link import Target
    cfg = sc.load_config()
    ags = sc.agencies(cfg)
    with engine.connect() as conn:
        present = {r.id: r for r in conn.execute(select(db.registry_projects.c.id, db.registry_projects.c.public_id,
                                                        db.registry_projects.c.name).where(
            db.registry_projects.c.layer == sc.LAYER, db.registry_projects.c.present.is_(True)))}
    out = []
    for e in sc.expressways(cfg):
        rid = sc.registry_id(e["agency"], e["id"])
        org = ags[e["agency"]].get("tender_org")
        if rid not in present or not org:
            continue
        terms = list(e.get("tender_terms") or e.get("aliases") or [])
        out.append(Target(project_id=present[rid].public_id, terms=terms, orgs=[org], states=list(e.get("states") or []),
                          registry_id=rid, name=present[rid].name))
    return out


def link(engine) -> dict:
    from ..tender_link import link_tenders
    return link_tenders(engine, LINKER, tender_targets(engine))
