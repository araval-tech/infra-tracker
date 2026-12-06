"""Enrichment runs: the daily step (`tracker enrich daily`, in scripts/daily.sh) and the one-off backfill.

daily     corridors + approximate routes; PIB (last 14 days, MoRTH / PMO / Cabinet + road keyword searches);
          Parliament (MoRTH answers of the last 60 days, <= 40; Rajya Sabha answers by title, <= 40 new ones, and the
          annexure tables of every stored answer: sansad_annexures); news (today's share of the rotating plan:
          ceil(n / 7) per backend); tender links (corridors -> packages, re-tender events); corrections; rule
          extraction over every stored PIB / Parliament / news document; the model on candidate documents: headless
          Claude Code (`claude -p`, the default) for at most --llm-calls runs (default 100), 3 at a time, none
          started after 20 minutes, or the paid API only when TRACKER_LLM_BACKEND=api (the owner asked for it)
          within --llm-budget (default $1); it stops at the first usage-limit / credit / auth error; then stored LLM
          events re-checked by the current rules and corridor events attached to the packages they name (`attach`,
          offline).
backfill  the same with PIB from 2021-11 (5 years), up to 500 Parliament answers, the whole news plan once, and at
          most 1,000 Claude Code runs in 4 hours (or an API budget of $15).
Each run is recorded in enrich_runs with its query counts, documents, events and LLM calls / tokens / $.
"""

from __future__ import annotations

import time
from datetime import date, timedelta

from . import corridors as C
from . import enrich_extract as X
from . import enrich_plan as P
from . import enrich_sources as S
from . import enrich_store as es

PIB_KEYWORDS = ("expressway", "highway", "bharatmala", "corridor", "tunnel", "ring road", "bypass", "NH-")


def link_tenders(eng, log=print) -> dict:
    from .tender_link import link_tenders as lt
    res = {"corridors": lt(eng, "corridors", C.tender_targets(eng))}
    res["corridor_packages"] = C.link_packages(eng, log=log)
    res["events"] = X.tender_events(eng, log=log)
    return res


def run(eng, *, mode: str = "daily", llm_budget: float = 1.0, llm_calls: int = X.LLM_DAILY_CALLS,
        llm_minutes: float | None = None, pib_since: date | None = None, sansad_max: int = 40, news: str = "due",
        llm: bool = True, steps: tuple[str, ...] | None = None, log=print) -> dict:
    es.ensure_tables(eng)
    rid = es.start_run(eng, f"enrich-{mode}")
    stats: dict = {"mode": mode}
    t0 = time.monotonic()
    today = date.today()

    def want(s):
        return steps is None or s in steps

    def step(name, fn):
        if not want(name):
            return
        t = time.monotonic()
        try:
            stats[name] = fn()
        except Exception as exc:  # noqa: BLE001 - one failing step must not stop the others
            stats[name] = {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}
            log(f"[enrich] {name} FAILED: {exc}")
        stats.setdefault("seconds", {})[name] = round(time.monotonic() - t, 1)

    step("corridors", lambda: {**C.rebuild(eng, log=log), **C.approximate_routes(eng, log=log)})
    step("pib", lambda: S.crawl_pib(eng, start=pib_since or (today - timedelta(days=14)), run_id=rid, log=log))
    step("pib_keywords", lambda: S.crawl_pib_keywords(eng, PIB_KEYWORDS, start=pib_since or (today - timedelta(days=14)),
                                                      run_id=rid, log=log))
    step("sansad", lambda: S.crawl_sansad(eng, max_docs=sansad_max, run_id=rid, log=log,
                                          since=None if mode == "backfill" else (today - timedelta(days=60)).isoformat()))

    # Rajya Sabha: the road ministry's answers by title (the title search each day; only answers not held are read)
    step("sansad_rs", lambda: S.crawl_rajya_sabha(eng, max_docs=sansad_max if mode != "backfill" else 400,
                                                  run_id=rid, log=log))

    def news_step():
        plan = P.build_plan(eng, today)
        rows = P.due(eng, today, all_=(news == "all"))
        res = S.crawl_news(eng, rows, run_id=rid, log=log, max_articles=300 if news == "all" else 60)
        return {"plan": plan, "planned_today": len(rows), **res, "budget_per_day": P.budget(eng)}
    if news != "off":
        step("news", news_step)
    step("tenders", lambda: link_tenders(eng, log=log))
    step("corrections", lambda: X.apply_corrections(eng, log=log))
    step("extract", lambda: X.extract(eng, log=log))

    def annexures_step():  # annexure tables of every stored Parliament answer: package lists, revised targets, status
        from . import sansad_annexures
        return sansad_annexures.run(eng, log=log)
    step("annexures", annexures_step)
    from .claude_cli import api_enabled
    if llm and (llm_budget > 0 if api_enabled() else llm_calls > 0):
        step("llm", lambda: X.enrich_llm(eng, budget_usd=llm_budget, max_calls=llm_calls, minutes=llm_minutes, log=log))
    # stored LLM rows by today's rules, then corridor events onto the packages they name (after rules and LLM)
    step("attach", lambda: {**X.revise_llm_events(eng, log=log), **X.attach_packages(eng, log=log)})
    stats["total_seconds"] = round(time.monotonic() - t0, 1)
    es.finish_run(eng, rid, stats)
    return stats
