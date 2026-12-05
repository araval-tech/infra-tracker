"""Metro / RRTS steps, for `tracker metro <step>` (cli.py) and `python -m infra_tracker.sources.metro_run`.

    crawl      fetch sources (default: pib sansad corp news osm; wiki on request) and run the rule extractors
    extract    the LLM pass over stored documents (opt-in: --llm; cached; hard cap shared by all runs, default 150)
    snapshot   resolve facts -> one registry row per line (agency metro | rrts) + versions + change events
    export     citizen files: app/public/data/metro/ + geo/metro.geojson + geo/metro-stations.geojson
    daily      crawl (rules only, no LLM) + snapshot; what scripts/daily.sh runs
    status     sources, documents, facts, lines by status
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from sqlalchemy import func, select

from . import metro_catalogue as mc
from . import metro_store as ms

SOURCES = ("pib", "sansad", "corp", "news", "osm", "wiki")
DEFAULT_SOURCES = ("pib", "sansad", "corp", "news", "osm")
LLM_TOTAL_CAP = 150  # all metro LLM calls ever made (counted from llm_cache), not per run


def _start(eng, command: str) -> str:
    from ..pipeline import start_run
    return start_run(eng, command)


def _finish(eng, run_id: str, stats: dict) -> None:
    from ..pipeline import finish_run
    finish_run(eng, run_id, stats)


def crawl(eng, sources=None, opts: dict | None = None, log=print) -> dict:
    from . import metro_osm, metro_pib, metro_sansad, metro_web

    opts = opts or {}
    cat = mc.cached()
    run_id = _start(eng, "metro_crawl")
    fns = {"pib": metro_pib.crawl, "sansad": metro_sansad.crawl, "corp": metro_web.crawl_corp,
           "news": metro_web.crawl_news, "osm": metro_osm.crawl, "wiki": metro_web.crawl_wiki}
    results = {}
    for name in sources or DEFAULT_SOURCES:
        t0 = time.monotonic()
        log(f"== metro_{name}")
        try:
            res = fns[name](eng, run_id, cat, opts, log=log)
        except Exception as exc:  # one broken source must not stop the others
            res = {"status": "error", "detail": f"{type(exc).__name__}: {exc}"}
        res = {k: v for k, v in res.items() if k not in ("payload", "stats")} | (
            {"stats": {k: v for k, v in (res.get("stats") or {}).items() if k != "relations_unmatched"}}
            if res.get("stats") else {})
        res["seconds"] = round(time.monotonic() - t0, 1)
        ms.set_status(eng, f"metro_{name}", res["status"], res.get("detail") or "")
        log(f"   -> {res['status']} in {res['seconds']}s: {res.get('detail')}")
        results[f"metro_{name}"] = res
    _finish(eng, run_id, {"sources": results})
    return results


def llm_calls_used(eng) -> int:
    from .. import db
    with eng.connect() as conn:
        return conn.execute(select(func.count()).select_from(db.llm_cache).where(
            db.llm_cache.c.purpose.like("metro_extract%"))).scalar() or 0


# The deterministic rules' version: when it changes, the next `extract` (the daily run's too) reads every stored
# document again once, so the stored facts follow the new rules without a manual `extract --force`. The version read
# last is kept in source_status ("metro_rules"). 2026-12-05.1: a stretch of another line, split station counts, decorated
# trains (docs/architecture.md "Status, targets and costs").
RULES_VERSION = "2026-12-05.1"
RULES_STATUS = "metro_rules"


def rules_stale(eng) -> bool:
    from .. import db
    with eng.connect() as conn:
        r = conn.execute(select(db.source_status.c.detail).where(db.source_status.c.source == RULES_STATUS)).first()
    return (r.detail if r else None) != RULES_VERSION


def rule_docs(eng, run_id: str, cat, force: bool = False) -> int:
    """Deterministic facts (annexure tables, narrative sentences) for Parliament answers, corporation pages and news;
    derived data, replaced per document. Wikipedia keeps its own (discovery-only) facts."""
    from . import metro_tables

    made = 0
    with eng.connect() as conn:
        docs = [d for d in ms.docs(conn) if d["source"] in ("metro_sansad", "metro_corp", "metro_news")]
    for d in docs:
        if d.get("rule_extracted_at") and not force:
            continue
        if (d.get("meta") or {}).get("own_extractor"):
            continue  # a page with its own parser (sources/metro_mmrda.py): the generic rules are not run over it
        facts = metro_tables.doc_facts(d, cat)
        with eng.begin() as conn:
            st = ms.replace_doc_facts(conn, d, "rule", facts, run_id)
            conn.execute(ms.metro_documents.update().where(ms.metro_documents.c.id == d["id"]).values(
                rule_extracted_at=ms.db.now_iso()))
        made += st["new"] + st["kept"]
    return made


def extract(eng, *, use_llm: bool = False, max_calls: int | None = None, sources=None, log=print,
            only_docs: list[str] | None = None, force: bool = False) -> dict:
    """Rule extraction always; the LLM pass when use_llm (cached; capped by LLM_TOTAL_CAP over all runs)."""
    from . import metro_extract as mx
    from . import metro_pib, metro_sansad

    cat = mc.cached()
    run_id = _start(eng, "metro_extract")
    stale = rules_stale(eng)
    force = force or stale  # the rules changed since the stored facts were read: read every document again once
    stats = {"rules_reread": stale, "rule_facts": metro_pib.rule_extract(eng, run_id, cat, force=force),
             "table_facts": rule_docs(eng, run_id, cat, force=force), "llm_docs": 0, "llm_facts": 0,
             "llm_verified": 0, "llm_dropped_unverified": 0}
    # curated facts (config/metro_curated.toml): each kept only while its quote is in the stored source
    if stale:
        ms.set_status(eng, RULES_STATUS, "works", RULES_VERSION)  # every stored document has been read by these rules
    from . import metro_curated
    try:
        stats["curated"] = metro_curated.apply(eng, cat, run_id, log=log)
    except ValueError as exc:  # a bad entry must not stop the daily run
        stats["curated"] = {"error": str(exc)[:500]}
        log(f"[metro] curated facts skipped: {exc}")
    if use_llm:
        from ..llm import LLM, LLMUnavailable

        used = llm_calls_used(eng)
        budget = max(0, min(max_calls if max_calls is not None else LLM_TOTAL_CAP, LLM_TOTAL_CAP - used))
        try:
            llm = LLM.from_env(max_calls=budget, engine=eng, log=log)
        except LLMUnavailable as exc:
            log(f"[metro] LLM pass unavailable ({exc}); rules only")
            llm = None
        if llm is not None:
            log(f"[metro] LLM budget this run: {budget} calls ({used} used before, total cap {LLM_TOTAL_CAP})")
            with eng.connect() as conn:
                # awards tables (metro_corp_tenders) are read by rules only; never sent to the LLM
                docs = [d for d in ms.docs(conn) if d["source"] not in ("metro_wiki", "metro_corp_tenders")]
            if only_docs:
                docs = [d for d in docs if d["id"] in only_docs]
            order = {"metro_sansad": 0, "metro_pib": 1, "metro_corp": 2, "metro_news": 3}
            docs = [d for d in docs if not sources or d["source"].removeprefix("metro_") in sources]
            docs = [d for d in docs if d["source"] != "metro_pib" or d.get("kind") in
                    ("cabinet_approval", "cabinet_revision", "opening", "opening_mention")]
            # sansad: priority subjects (status / progress tables) newest first; then PIB, corporation pages, news
            sans = sorted([d for d in docs if d["source"] == "metro_sansad" and metro_sansad.llm_useful(d)],
                          key=metro_sansad.llm_priority, reverse=True)
            rest = [d for d in docs if d["source"] != "metro_sansad"]
            rest = [d for d in rest if d["source"] != "metro_news" or _news_useful(d)]
            rest.sort(key=lambda d: (order.get(d["source"], 9), -(int((d.get("published_at") or "0000")[:4]))))
            todo = [d for d in sans + rest if not d.get("llm_extracted_at") or only_docs]
            groups = []
            for src in ("metro_sansad", "metro_pib", "metro_corp", "metro_news"):
                groups += mx.batches([d for d in todo if d["source"] == src])
            log(f"[metro] LLM pass: {len(todo)} documents in {len(groups)} batches")
            fails = 0
            for batch in groups:
                before = llm.tally.failures
                res = mx.llm_extract_batch(llm, batch, cat)
                if res is None:
                    if llm.tally.total_calls >= llm.max_calls:
                        break
                    fails = fails + 1 if llm.tally.failures > before else 0
                    if fails >= 2:  # e.g. no credit / bad key: stop instead of sending every batch
                        log("[metro] LLM pass stopped after 2 failed calls in a row")
                        stats["llm_stopped"] = "2 consecutive API failures"
                        break
                    continue
                fails = 0
                with eng.begin() as conn:
                    for d in batch:
                        facts = res.get(d["id"], [])
                        ms.replace_doc_facts(conn, d, "llm", facts, run_id)
                        conn.execute(ms.metro_documents.update().where(ms.metro_documents.c.id == d["id"]).values(
                            llm_extracted_at=ms.db.now_iso()))
                        stats["llm_docs"] += 1
                        stats["llm_facts"] += len(facts)
                        stats["llm_verified"] += sum(1 for f in facts if f["verified"])
                        stats["llm_dropped_unverified"] += sum(1 for f in facts if not f["verified"])
            stats["llm"] = llm.tally_line()
            stats["llm_calls_total"] = llm_calls_used(eng)
            log(llm.tally_line())
    _finish(eng, run_id, stats)
    return stats


def snapshot(eng, today=None, log=print) -> dict:
    from . import metro_registry
    run_id = _start(eng, "metro_snapshot")
    res = metro_registry.snapshot(eng, mc.cached(), run_id=run_id, today=today, log=log)
    _finish(eng, run_id, res)
    return res


def export(out_dir: str | None = None, today=None, log=print) -> dict:
    from . import metro_export
    return metro_export.main(out_dir, today=today)


def status(eng) -> dict:
    from .. import db
    with eng.connect() as conn:
        docs = dict(conn.execute(select(ms.metro_documents.c.source, func.count())
                                 .group_by(ms.metro_documents.c.source)).fetchall())
        facts = conn.execute(select(ms.metro_facts.c.tier, ms.metro_facts.c.verified, func.count())
                             .group_by(ms.metro_facts.c.tier, ms.metro_facts.c.verified)).fetchall()
        st = conn.execute(select(db.source_status).where(db.source_status.c.source.like("metro_%"))).fetchall()
        lines = dict(conn.execute(select(db.registry_projects.c.status_key, func.count()).where(
            db.registry_projects.c.agency.in_(("metro", "rrts")), db.registry_projects.c.present.is_(True))
            .group_by(db.registry_projects.c.status_key)).fetchall())
    return {"documents": docs, "facts": [{"tier": t, "verified": bool(v), "n": n} for t, v, n in facts],
            "sources": {r.source: {"status": r.status, "detail": r.detail, "checked_at": r.checked_at} for r in st},
            "lines_by_status": lines, "llm_calls_total": llm_calls_used(eng)}


_NEWS_USEFUL = None


def _news_useful(d: dict) -> bool:
    import re
    t = f"{d.get('title') or ''} {(d.get('body') or '')[:400]}"
    return bool(re.search(r"open|inaugurat|commenc|launch|deadline|delay|target|cost|revis|escalat|complet|cmrs|"
                          r"approv|sanction|progress|operational|passenger service", t, re.I)) and len(d.get("body") or "") > 400


def daily(eng, log=print) -> dict:
    """Rules only (no LLM): crawl the official sources, news and OSM, then snapshot."""
    res = crawl(eng, DEFAULT_SOURCES, {"max_pdfs": 40, "max_articles": 25}, log=log)
    res["extract"] = extract(eng, use_llm=False, log=log)
    res["snapshot"] = snapshot(eng, log=log)
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tracker metro", description=__doc__.split("\n\n")[0])
    ap.add_argument("step", choices=("crawl", "extract", "snapshot", "export", "daily", "status"))
    ap.add_argument("-s", "--source", action="append", choices=SOURCES)
    ap.add_argument("--llm", action="store_true", help="extract: run the LLM pass (needs the Anthropic key)")
    ap.add_argument("--max-calls", type=int, default=None)
    ap.add_argument("--offline", action="store_true", help="crawl osm: re-parse the stored response")
    ap.add_argument("--refetch", action="store_true")
    ap.add_argument("--force", action="store_true", help="extract: re-run the rules over every stored document")
    ap.add_argument("--max-pdfs", type=int, default=120)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    eng = ms.engine()
    if a.step == "crawl":
        res = crawl(eng, a.source, {"offline": a.offline, "refetch": a.refetch, "max_pdfs": a.max_pdfs})
    elif a.step == "extract":
        res = extract(eng, use_llm=a.llm, max_calls=a.max_calls, sources=a.source, force=a.force)
    elif a.step == "snapshot":
        res = snapshot(eng)
    elif a.step == "export":
        res = export(a.out)
    elif a.step == "daily":
        res = daily(eng)
    else:
        res = status(eng)
    print(json.dumps(res, indent=1, default=str, ensure_ascii=False))
    bad = a.step in ("crawl", "daily") and all(r.get("status") not in ("works", "partial")
                                                 for k, r in res.items() if k.startswith("metro_"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
