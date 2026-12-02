"""State & city roads pipeline: crawl (lender records, agency pages) -> snapshot (facts, rows, versions, events, costs,
geometry) -> tender links. `tracker sh run` / `tracker cr run` (daily) do all three; every source is re-read at most
once per settings.page_refresh_days, so most daily runs only rebuild from stored documents. Each run records its
result in `runs` and `source_status` (source `state_highways` / `city_roads`), so `tracker sources` lists it.
"""

from __future__ import annotations

import time

from .. import db
from . import sh_common as hc

STEPS = {hc.SH: ("wb", "adb", "agency"), hc.CR: ("agency",)}


def crawl(engine, layer: str = hc.SH, steps: list[str] | None = None, *, force: bool = False, run_id: str | None = None,
          log=print) -> dict:
    from . import sh_crawl as cw
    from ..http import Blocked, FetchError, RobotsDisallowed
    cfg = hc.load_config(layer)
    run_id = run_id or (f"{layer[:2]}-" + time.strftime("%Y%m%dT%H%M%S"))
    out = {"run_id": run_id}
    for name in STEPS[layer]:
        if steps and name not in steps:
            continue
        t0 = time.monotonic()
        try:
            if name == "wb":
                res = cw.crawl_wb(engine, cfg, run_id=run_id, force=force, log=log)
            elif name == "adb":
                res = cw.crawl_adb(engine, cfg, run_id=run_id, force=force, log=log)
                # the host gated the pages: do not ask it for the PDFs today
                docs = {} if res.get("blocked") else cw.crawl_lender_documents(engine, cfg, run_id=run_id, log=log)
                res = {**res, "documents": docs, "errors": res.get("errors", 0) + docs.get("errors", 0),
                       "blocked": res.get("blocked", 0) + docs.get("blocked", 0)}
            else:
                res = cw.crawl_agency(engine, cfg, run_id=run_id, force=force, log=log, layer=layer)
            res = {"status": "blocked" if res.get("blocked") and not (res.get("pages") or res.get("new_docs") or res.get("records"))
                   else "partial" if res.get("errors") or res.get("blocked") else "works", **res}
        except (RobotsDisallowed, Blocked) as exc:
            res = {"status": "blocked", "error": str(exc)[:200]}
        except FetchError as exc:
            res = {"status": "partial", "error": str(exc)[:200]}
        except Exception as exc:  # noqa: BLE001 - one broken source must not stop the others
            res = {"status": "error", "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        res["seconds"] = round(time.monotonic() - t0, 1)
        out[name] = res
    return out


def snapshot(engine, layer: str = hc.SH, *, offline_geo: bool = False, log=print) -> dict:
    from . import sh_registry as sr
    t0 = time.monotonic()
    stats = sr.snapshot(engine, layer, hc.load_config(layer), offline_geo=offline_geo, log=log)
    stats["seconds"] = round(time.monotonic() - t0, 1)
    return stats


def link(engine, layer: str = hc.SH, log=print) -> dict:
    from . import sh_tenders as st
    return st.link(engine, layer, log=log)


def run(engine, layer: str = hc.SH, steps: list[str] | None = None, *, force: bool = False, log=print) -> dict:
    from ..pipeline import finish_run, start_run
    src = hc.SOURCE[layer]
    run_id = start_run(engine, src)
    c = crawl(engine, layer, steps, force=force, run_id=run_id, log=log)
    s = snapshot(engine, layer, log=log)
    try:
        tl = link(engine, layer, log=log)
    except Exception as exc:  # noqa: BLE001 - tender tables missing on a fresh DB
        tl = {"error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    ok = [k for k in STEPS[layer] if (c.get(k) or {}).get("status") == "works"]
    ran = [k for k in STEPS[layer] if k in c]
    status = "works" if len(ok) == len(ran) else ("partial" if ok else "unreachable")
    detail = (f"{layer}: {s.get('programmes', 0)} programmes, {s.get('packages', 0)} packages, {s.get('works', 0)} works "
              f"from {s.get('facts')} facts; {s.get('versions', 0)} versions, {s.get('events', 0)} events this run; "
              f"{tl.get('accepted', 0)} tender links; sources ok: {', '.join(ok) or 'none'}")
    with engine.begin() as conn:
        db.set_source_status(conn, src, status, detail)
    finish_run(engine, run_id, {"sources": {src: {"status": status, "detail": detail, "counts": {
        k: s.get(k) or 0 for k in ("programmes", "packages", "works", "versions", "events")}}},
        "crawl": {k: v for k, v in c.items() if k != "run_id"}, "snapshot": s, "tenders": tl})
    return {"crawl": c, "snapshot": s, "tenders": tl, "status": status}
