"""The rotating news query plan (`enrich_news_plan`): which corridors and projects get a news search, and when.

Buckets (one query per entity; an entity in several buckets keeps the first):
  corridor          every corridor (top level and sections), Bing + GDELT (GDELT only covers ~3 months)
  late              under construction and past NHAI's scheduled date
  under_construction  the other under-construction projects
  awaiting_award    approved, builder not chosen / builder chosen, work not started
  recent_completed  complete or open to traffic with a scheduled completion in the last 24 months (openings,
                    inaugurations)
Each entity is due again 7 days after its last query, so the daily quota is ceil(entities / 7) per backend; entities
never queried come first, then the oldest. Queries are "<place A> <place B> <expressway|highway>" (corridor name or a
config news query for corridors); an item is kept only when its title / snippet names the entity (both end places,
or the corridor's name / alias).
"""

from __future__ import annotations

import json
import math
import re
from datetime import date, timedelta

from sqlalchemy import select, true

from . import corridors as C
from . import db
from . import enrich_match as M
from . import enrich_store as es

REFRESH_DAYS = 7
BUCKETS = ("corridor", "late", "under_construction", "awaiting_award", "recent_completed")


def _query_for_corridor(c) -> str:
    cfg = c.config or {}
    if cfg.get("news_queries"):
        return cfg["news_queries"][0]
    name = re.sub(r"\(.*?\)", "", c.name)
    if c.kind not in ("expressway", "section") and "Expressway" not in name:
        name = re.sub(r"\s+(?:National Corridor|Economic Corridor|Inter-Corridor Route|Feeder Route|connectivity roads)$",
                      " highway", name)
    name = re.sub(r"[–—-]", " ", name)
    return " ".join(name.split())


def _terms_for_corridor(c) -> list[str]:
    out = []
    for a in [c.name, *c.aliases]:
        if re.fullmatch(r"[A-Z]{2,5}|NE[\s-]*\d+", a or ""):
            continue
        base = a or ""
        if re.search(r"[–—-]|\bto\b", base):  # "A–B Expressway": the end places are enough; else keep the whole name
            base = re.sub(r"\s+(?:Expressway|National Corridor|Economic Corridor|Inter-Corridor Route|Feeder Route)$", "",
                          base)
        p = M.phrase_re(base)
        if p is not None and len(M._words(a)) >= 2:
            out.append(p.pattern)
    return list(dict.fromkeys(out))[:6]


def build_plan(eng, today: date | None = None) -> dict:
    """Recompute the plan's entity list (keeps last-run times of entities still in it)."""
    from . import registry, plain
    today = today or date.today()
    es.ensure_tables(eng)
    with eng.connect() as conn:
        rows = [r for r in registry.load_rows(conn, present_only=True) if r["agency"] in ("NHAI", "MoRTH", "NHIDCL")]
        cors = C.load(conn)
        prev = {r.id: r for r in conn.execute(select(es.enrich_news_plan))}
    want: dict[str, dict] = {}
    for c in cors.values():
        q = _query_for_corridor(c)
        terms = _terms_for_corridor(c)
        if not terms:
            continue
        for backend in ("bing", "gdelt"):
            want[f"{c.id}#{backend}"] = {"entity_id": c.id, "entity_kind": "corridor", "bucket": "corridor",
                                         "backend": backend, "query": q, "terms": terms}
    cutoff = (today - timedelta(days=730)).isoformat()
    for r in rows:
        st = r.get("status_key")
        late, _ = plain.late_info(st, r.get("scheduled_completion_date"), today)
        if st == "under_construction":
            bucket = "late" if late else "under_construction"
        elif st in ("approved_not_awarded", "awarded_not_started"):
            bucket = "awaiting_award"
        elif st in ("completed", "open_to_traffic") and (r.get("scheduled_completion_date") or "") >= cutoff:
            bucket = "recent_completed"
        else:
            continue
        ends = C.endpoint_pair(r.get("name"))
        if not ends:
            continue
        a, b = ends
        word = "expressway" if re.search(r"expressway", r.get("name") or "", re.I) else "highway"
        terms = [M.phrase_re(a).pattern, M.phrase_re(b).pattern] if M.phrase_re(a) and M.phrase_re(b) else []
        if not terms:
            continue
        want[f"{r['public_id']}#bing"] = {"entity_id": r["public_id"], "entity_kind": "project", "bucket": bucket,
                                          "backend": "bing", "query": f"{a} {b} {word}", "terms": terms}
    now = db.now_iso()
    with eng.begin() as conn:
        conn.execute(es.enrich_news_plan.delete().where(es.enrich_news_plan.c.id.not_in(list(want)) if want else true()))
        for pid, w in want.items():
            p = prev.get(pid)
            row = {"id": pid, "entity_id": w["entity_id"], "entity_kind": w["entity_kind"], "bucket": w["bucket"],
                   "backend": w["backend"], "query": w["query"] + " ||" + json.dumps(w["terms"]), "updated_at": now}
            if p is None:
                conn.execute(es.enrich_news_plan.insert().values(**row, runs=0))
            else:
                conn.execute(es.enrich_news_plan.update().where(es.enrich_news_plan.c.id == pid).values(**row))
    by = {}
    for w in want.values():
        by.setdefault(w["backend"], {}).setdefault(w["bucket"], 0)
        by[w["backend"]][w["bucket"]] += 1
    return {"entities": len(want), "by_backend_bucket": by}


def due(eng, today: date | None = None, *, backend: str | None = None, all_: bool = False) -> list[dict]:
    """Today's queries: per backend ceil(n / 7) entities, never-run first, then the oldest last run."""
    today = today or date.today()
    with eng.connect() as conn:
        rows = [dict(r._mapping) for r in conn.execute(select(es.enrich_news_plan))]
    out = []
    for be in ("bing", "gdelt"):
        if backend and be != backend:
            continue
        rs = [r for r in rows if r["backend"] == be]
        quota = len(rs) if all_ else math.ceil(len(rs) / REFRESH_DAYS)
        rs.sort(key=lambda r: (r["last_run_at"] is not None, r["last_run_at"] or "",
                               BUCKETS.index(r["bucket"]) if r["bucket"] in BUCKETS else 9, r["id"]))
        cutoff = (today - timedelta(days=REFRESH_DAYS - 1)).isoformat()
        sel = [r for r in rs if not r["last_run_at"] or r["last_run_at"][:10] <= cutoff][:quota]
        for r in sel:
            q, _, terms = r["query"].partition(" ||")
            out.append({**r, "query": q, "terms": json.loads(terms) if terms else []})
    return out


def budget(eng) -> dict:
    with eng.connect() as conn:
        rows = [r for r in conn.execute(select(es.enrich_news_plan.c.backend))]
    n = {}
    for (be,) in rows:
        n[be] = n.get(be, 0) + 1
    return {be: {"entities": k, "per_day": math.ceil(k / REFRESH_DAYS)} for be, k in n.items()}
