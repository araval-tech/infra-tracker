"""Rail pipeline: crawl (PIB, Lok Sabha, agency pages) -> snapshot (registry, facts, events, costs, geometry) -> tender
links. `tracker rail run` (daily) does all three; each step records its result in `runs` and `source_status`
(source `rail`), so `tracker sources` shows the rail registry next to the others."""

from __future__ import annotations

import time

from .. import db
from . import rail_common as rc


def _ctx(engine, options: dict | None = None, log=print):
    from .base import CrawlContext
    from ..pipeline import start_run
    run_id = start_run(engine, "rail")
    return CrawlContext(run_id=run_id, engine=engine, projects=[], options=options or {}, log=log)


def crawl(engine, sources: list[str] | None = None, options: dict | None = None, log=print) -> dict:
    from . import rail_official, rail_pib, rail_sansad
    from ..http import Blocked, FetchError, RobotsDisallowed
    cfg = rc.load_config()
    ctx = _ctx(engine, options, log)
    out = {"run_id": ctx.run_id}
    for name, mod in (("pib", rail_pib), ("sansad", rail_sansad), ("official", rail_official)):
        if sources and name not in sources:
            continue
        t0 = time.monotonic()
        try:
            res = mod.crawl(ctx, cfg, log=log)
            res = {"status": "works", **res}
        except RobotsDisallowed as exc:
            res = {"status": "blocked", "error": str(exc)[:200]}
        except Blocked as exc:
            res = {"status": "blocked", "error": str(exc)[:200]}
        except FetchError as exc:
            res = {"status": "partial", "error": str(exc)[:200]}
        except Exception as exc:  # noqa: BLE001 - one broken source must not stop the others
            res = {"status": "error", "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        res["seconds"] = round(time.monotonic() - t0, 1)
        out[name] = res
        log(f"[rail] {name}: {res}")
    return out


def snapshot(engine, *, offline_geo: bool = False, log=print) -> dict:
    from . import rail_geo, rail_registry, rail_tenders
    cfg = rc.load_config()
    if offline_geo:
        cfg = {**cfg, "osm": {**cfg.get("osm", {}), "offline": True}}
    run_id = "rail-snap-" + time.strftime("%Y%m%dT%H%M%S")
    t0 = time.monotonic()
    stats = rail_registry.snapshot(engine, cfg, run_id=run_id, log=log)
    stats["seconds"] = round(time.monotonic() - t0, 1)
    stats["tender_links"] = rail_tenders.link(engine)
    return stats


def run(engine, sources: list[str] | None = None, options: dict | None = None, log=print) -> dict:
    from ..pipeline import finish_run
    c = crawl(engine, sources, options, log)
    s = snapshot(engine, log=log)
    ok = [k for k in ("pib", "sansad", "official") if (c.get(k) or {}).get("status") == "works"]
    status = "works" if len(ok) == 3 else ("partial" if ok else "unreachable")
    detail = (f"rail registry: {s.get('projects')} projects from {s.get('observations')} observations; "
              f"{s.get('versions')} versions, {s.get('events')} events this run; sources ok: {', '.join(ok) or 'none'}")
    with engine.begin() as conn:
        db.set_source_status(conn, rc.SOURCE, status, detail)
    finish_run(engine, c["run_id"], {"sources": {rc.SOURCE: {"status": status, "detail": detail, "counts": {
        "projects": s.get("projects") or 0, "versions": s.get("versions") or 0, "events": s.get("events") or 0}}},
        "crawl": {k: v for k, v in c.items() if k != "run_id"}, "snapshot": s})
    return {"crawl": c, "snapshot": s, "status": status}
