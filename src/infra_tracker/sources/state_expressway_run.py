"""State-expressway pipeline: crawl (agency pages + progress PDFs, PIB, Mahasamvad, news) -> snapshot (facts, registry
rows, versions, events, costs, geometry). `tracker sx run` (daily) does both; agency pages are re-read at most once
per settings.page_refresh_days, so most daily runs only search PIB / news and rebuild from stored documents. Each
run records its result in `runs` and `source_status` (source `state_expressways`), so `tracker sources` lists it.
"""

from __future__ import annotations

import time

from .. import db
from . import state_expressway_common as sc

STEPS = ("agency", "pib", "dipr", "news")


def crawl(engine, steps: list[str] | None = None, *, force: bool = False, run_id: str | None = None, log=print) -> dict:
    from . import state_expressway_agency as ag
    from . import state_expressway_corroborate as co
    from ..http import Blocked, FetchError, RobotsDisallowed
    cfg = sc.load_config()
    run_id = run_id or ("sx-" + time.strftime("%Y%m%dT%H%M%S"))
    out = {"run_id": run_id}
    for name in STEPS:
        if steps and name not in steps:
            continue
        t0 = time.monotonic()
        try:
            if name == "agency":
                res = ag.crawl(engine, cfg, run_id=run_id, force=force, log=log)
            elif name == "pib":
                res = co.crawl_pib(engine, cfg, run_id=run_id, log=log)
            elif name == "dipr":
                res = co.crawl_dipr(engine, cfg, run_id=run_id, log=log)
            else:
                res = co.crawl_news(engine, cfg, run_id=run_id, log=log)
            res = {"status": "blocked" if res.get("blocked") else "partial" if res.get("error") or res.get("errors") else "works", **res}
        except (RobotsDisallowed, Blocked) as exc:
            res = {"status": "blocked", "error": str(exc)[:200]}
        except FetchError as exc:
            res = {"status": "partial", "error": str(exc)[:200]}
        except Exception as exc:  # noqa: BLE001 - one broken source must not stop the others
            res = {"status": "error", "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        res["seconds"] = round(time.monotonic() - t0, 1)
        out[name] = res
    return out


def snapshot(engine, *, offline_geo: bool = False, log=print) -> dict:
    from . import state_expressway_registry as sr
    cfg = sc.load_config()
    run_id = "sx-snap-" + time.strftime("%Y%m%dT%H%M%S")
    t0 = time.monotonic()
    stats = sr.snapshot(engine, cfg, run_id=run_id, offline_geo=offline_geo, log=log)
    stats["seconds"] = round(time.monotonic() - t0, 1)
    return stats


def run(engine, steps: list[str] | None = None, *, force: bool = False, log=print) -> dict:
    from ..pipeline import finish_run, start_run
    run_id = start_run(engine, sc.SOURCE)
    c = crawl(engine, steps, force=force, run_id=run_id, log=log)
    s = snapshot(engine, log=log)
    ok = [k for k in STEPS if (c.get(k) or {}).get("status") == "works"]
    ran = [k for k in STEPS if k in c]
    status = "works" if len(ok) == len(ran) else ("partial" if ok else "unreachable")
    detail = (f"state expressways: {s.get('projects')} expressways + {s.get('packages')} packages from {s.get('facts')} facts; "
              f"{s.get('versions', 0)} versions, {s.get('events', 0)} events this run; sources ok: {', '.join(ok) or 'none'}")
    with engine.begin() as conn:
        db.set_source_status(conn, sc.SOURCE, status, detail)
    finish_run(engine, run_id, {"sources": {sc.SOURCE: {"status": status, "detail": detail, "counts": {
        "projects": s.get("projects") or 0, "packages": s.get("packages") or 0, "versions": s.get("versions") or 0,
        "events": s.get("events") or 0}}}, "crawl": {k: v for k, v in c.items() if k != "run_id"}, "snapshot": s})
    return {"crawl": c, "snapshot": s, "status": status}
