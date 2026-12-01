"""Staleness checks over every metro corporation (`tracker metro staleness`): what a reader would find out of date.

Per city, from the registry rows of the last snapshot and the stored documents (read-only):
  * target_passed   lines not fully open whose target date is in the past (with the status shown and the date the
                    target was stated on: a target stated years ago is the stale one);
  * no_route / approximate_route   lines without OpenStreetMap geometry, or with construction ways only;
  * not_confirmed   lines no official or news source gives a status for;
  * awards          award rows of the corporation's page and how many sit on no line; packages (metro_packages) on
                    no line;
  * approvals       Union Cabinet approval releases (PIB) since `since`: the project each was read as, and a flag
                    when it matched nothing or a project that already had an earlier sanction (a new corridor the
                    catalogue does not hold yet is usually read as its parent project).
Nothing is written to the database; the report goes to reports/metro-staleness-<date>.json.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select

from .. import config, db, registry
from . import metro_catalogue as mc
from . import metro_packages as mp
from . import metro_store as ms


def report(eng, cat: mc.Catalogue | None = None, *, today: date | None = None, since: str | None = None) -> dict:
    cat = cat or mc.cached()
    today = today or date.today()
    since = since or (today - timedelta(days=180)).isoformat()
    cities: dict[str, dict] = defaultdict(lambda: {"lines": 0, "target_passed": [], "no_route": [],
                                                    "approximate_route": [], "not_confirmed": [], "awards": 0,
                                                    "awards_no_line": 0, "packages": 0, "packages_no_line": 0})
    with eng.connect() as conn:
        rows = [registry._row_out(r._mapping) for r in conn.execute(select(db.registry_projects).where(
            db.registry_projects.c.agency.in_(("metro", "rrts")), db.registry_projects.c.present.is_(True))).fetchall()]
        packages = mp.load(conn, cat)
        pk_by_award = {p["award_id"]: p for p in packages if p["award_id"]}
        for f in conn.execute(select(ms.metro_facts.c.id, ms.metro_facts.c.subject).where(
                ms.metro_facts.c.field == "award", ms.metro_facts.c.verified.is_(True))).fetchall():
            kind, _, key = f.subject.partition(":")
            line = cat.lines.get(key) if kind == "line" else None
            proj = cat.projects.get(key) if kind == "project" else None
            sysk = line.system if line else proj.system if proj else key
            if sysk not in cat.systems:
                continue
            c = cities[cat.systems[sysk].city]
            c["awards"] += 1
            c["awards_no_line"] += not (line or (pk_by_award.get(f.id) or {}).get("lines"))
        sanctions: dict[str, list] = defaultdict(list)
        for f in conn.execute(select(ms.metro_facts).where(ms.metro_facts.c.field == "sanctioned",
                                                           ms.metro_facts.c.source == "pib")).mappings().all():
            sanctions[f["subject"]].append((json.loads(f["value"]).get("date"), f["doc_id"]))
        approvals = []
        for d in ms.docs(conn, "metro_pib"):
            if d.get("kind") != "cabinet_approval" or (d.get("published_at") or "")[:10] < since:
                continue
            subj = sorted({s for s, lst in sanctions.items() if any(doc == d["id"] for _, doc in lst)})
            flag = None
            if not subj:
                flag = "matched no catalogue project"
            elif any(dt and dt[:10] < (d["published_at"] or "")[:10] and doc != d["id"]
                     for s in subj for dt, doc in sanctions[s]):
                flag = "its project already had an earlier Cabinet approval: a new corridor read as its parent?"
            approvals.append({"date": (d.get("published_at") or "")[:10], "title": d.get("title"), "url": d.get("url"),
                              "read_as": subj, "flag": flag})
    for p in packages:
        c = cities[cat.systems[p["system"]].city]
        c["packages"] += 1
        c["packages_no_line"] += not p["lines"]
    for r in rows:
        a = r.get("attrs") or {}
        c = cities[a.get("city") or "?"]
        c["lines"] += 1
        pid = r["public_id"]
        if a.get("target_passed") or (a.get("target") and a.get("status") != "fully_open"
                                      and str(a["target"])[:7] < today.isoformat()[:7]):
            hist = a.get("target_history") or []
            c["target_passed"].append({"id": pid, "status": a.get("status"), "target": a.get("target"),
                                       "stated_on": (hist[-1].get("restated_on") or hist[-1].get("stated_on"))
                                       if hist else None,
                                       "source": (a.get("target_source") or {}).get("url")})
        if a.get("route") == "none":
            c["no_route"].append(pid)
        elif a.get("route") == "approximate":
            c["approximate_route"].append(pid)
        if a.get("status") == "not_confirmed":
            c["not_confirmed"].append(pid)
    return {"today": today.isoformat(), "since": since, "catalogue_updated": cat.meta.get("updated"),
            "cities": dict(sorted(cities.items())), "approvals": sorted(approvals, key=lambda x: x["date"])}


def table(rep: dict) -> str:
    out = ["city | lines | target passed | no route | approx. route | not confirmed | awards (no line) | packages (no line)",
           "---|---|---|---|---|---|---|---"]
    for city, c in rep["cities"].items():
        out.append(f"{city} | {c['lines']} | {len(c['target_passed'])} | {len(c['no_route'])} | "
                   f"{len(c['approximate_route'])} | {len(c['not_confirmed'])} | {c['awards']} ({c['awards_no_line']}) | "
                   f"{c['packages']} ({c['packages_no_line']})")
    return "\n".join(out)


def main(eng, out_dir=None) -> dict:
    rep = report(eng)
    out = (out_dir or config.REPO_ROOT / "reports")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"metro-staleness-{rep['today']}.json"
    path.write_text(json.dumps(rep, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    return {"path": str(path), "table": table(rep), "approvals_flagged": [a for a in rep["approvals"] if a["flag"]]}
