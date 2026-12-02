"""Optional LLM pass for rail documents the deterministic parsers could not read (`tracker rail llm`, never daily).

"LLM pending" items:
  pib     Cabinet / CCEA releases whose project list the rules did not find (fewer projects than the release says, or
          none), unless a PIB explainer about the same approval supplied the list
  sansad  Lok Sabha answers about a named railway project or line that yielded no project row (prose-only answers)

Each item is one call to llm.LLM.call (cached in llm_cache by prompt + input, so a re-run never re-bills), with a
structured schema in which every figure carries the exact words it was read from. Results are kept in
`rail_llm_results`; the registry snapshot turns them into observations, keeping only figures whose quote is found
verbatim in the stored document (unverified figures are dropped, never shown). Total cap: 400 calls across runs
(counted in llm_cache, purpose `rail_extract`).

Fail fast: the first "credit balance is too low" (or any 401/403 / billing error) stops the pass; the remaining items
stay pending. The key is the one in ANTHROPIC_API_KEY or ~/.config/infra-tracker/anthropic.env, never another.
"""

from __future__ import annotations

import json
import re

from sqlalchemy import Column, Integer, String, Table, Text, func, select

from .. import db
from ..names import redact_people
from . import rail_common as rc

PURPOSE = "rail_extract"
TOTAL_CAP = 400
PROMPT_VERSION = "rail-2026-11-09.1"
_STOP = re.compile(r"credit balance|billing|insufficient|quota|\(401\)|\(403\)|authentication|permission", re.I)

rail_llm_results = Table(
    "rail_llm_results", rc.rail_metadata,
    Column("doc_id", String(64), primary_key=True),
    Column("source", String(40), nullable=False),
    Column("model", String(60)),
    Column("prompt_version", String(40)),
    Column("response", Text),  # JSON as returned (before quote checks)
    Column("projects", Integer),
    Column("created_at", String(40)),
)

SCHEMA = {
    "type": "object",
    "properties": {"projects": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "project name as written, e.g. 'Indore - Manmad new line'"},
            "name_quote": {"type": "string"},
            "kind_words": {"type": "string", "description": "new line | doubling | 3rd line | 4th line | 3rd and 4th line | gauge conversion | other"},
            "km": {"type": "number", "description": "length in km as written; 0 if not stated"},
            "km_quote": {"type": "string"},
            "cost_crore": {"type": "number", "description": "cost of THIS project alone in Rs crore as written; 0 if only a combined total is given"},
            "cost_quote": {"type": "string"},
            "states": {"type": "array", "items": {"type": "string"}},
            "districts": {"type": "array", "items": {"type": "string"}},
            "places_quote": {"type": "string"},
            "status": {"type": "string", "enum": ["sanctioned", "taken_up", "completed", "partly_commissioned", "not_stated"]},
            "status_quote": {"type": "string"},
        },
        "required": ["name", "name_quote", "kind_words", "km", "km_quote", "cost_crore", "cost_quote", "states",
                     "districts", "places_quote", "status", "status_quote"],
        "additionalProperties": False}}},
    "required": ["projects"], "additionalProperties": False,
}
SYSTEM = ("You read one official Indian government document (a PIB press release or a Lok Sabha answer of the Ministry "
          "of Railways) and list the railway capacity projects it names: new lines, doubling, 3rd / 4th lines, "
          "multi-tracking, gauge conversion. For every value copy the exact contiguous words from the document into the "
          "matching *_quote field (at most 250 characters). Use 0 / empty when the document does not state a value. "
          "Never compute, convert or infer a number; never split a combined total across projects. Skip metro, station "
          "redevelopment, electrification-only works and anything that is not a named project.")


def _doc_text(d: dict) -> str:
    return f"{d.get('title') or ''}\n{d.get('body') or ''}"


def pending(conn) -> list[dict]:
    """Documents the rules could not read, minus those already answered by the LLM."""
    from . import rail_pib, rail_sansad
    from .rail_registry import _docs, pib_observations
    done = {r.doc_id for r in conn.execute(select(rail_llm_results.c.doc_id)).fetchall()}
    covered = {o["doc_id"] for o in pib_observations(conn)}
    out = []
    for d in _docs(conn, rail_pib.SOURCE, lambda d: d["meta"].get("rail_kind") == "cabinet"):
        if d["id"] in done or not rail_pib.is_cabinet_rail_works(d["title"] or ""):
            continue
        r = rail_pib.parse_cabinet_release(d["title"] or "", d["body"] or "", d["published_at"])
        if (not r["complete"]) and d["id"] not in covered and d["kind"] != "backgrounder":
            out.append({**d, "why": f"PIB release: {len(r['projects'])} of {r['release'].get('n_projects') or '?'} projects parsed"})
    for d in _docs(conn, rail_sansad.SOURCE):
        if d["id"] in done:
            continue
        subj = d["meta"].get("subject") or ""
        if not re.search(r"[A-Z][a-z]+\s*[-–]\s*[A-Z][a-z]+|new (?:railway )?line|doubling|rail(?:way)? project", subj, re.I):
            continue
        res = rail_sansad.parse_answer(d["body"] or "", subject=subj)
        if not res["projects"]:
            out.append({**d, "why": "Lok Sabha answer with no project table"})
    return out


def calls_used(conn) -> int:
    return conn.execute(select(func.count()).select_from(db.llm_cache).where(db.llm_cache.c.purpose == PURPOSE)).scalar() or 0


def run(engine, *, max_calls: int | None = None, log=print) -> dict:
    from ..llm import LLM, LLMUnavailable
    rc.ensure_tables(engine)
    with engine.connect() as conn:
        todo = pending(conn)
        used = calls_used(conn)
    budget = max(0, min(max_calls if max_calls is not None else TOTAL_CAP, TOTAL_CAP - used))
    stats = {"pending": len(todo), "budget": budget, "calls_before": used, "done": 0, "stopped": None}
    if not todo or budget == 0:
        return stats
    stop: dict = {}

    def capture(msg: str) -> None:
        log(msg)
        if _STOP.search(msg or ""):
            stop["reason"] = msg[:200]

    try:
        llm = LLM.from_env(max_calls=budget, engine=engine, log=capture)
    except LLMUnavailable as exc:
        stats["stopped"] = f"unavailable: {exc}"
        return stats
    for d in todo:
        text = _doc_text(d)[:14000]
        user = (f"[{PROMPT_VERSION}] Document: {d['source']} ({d.get('kind')}), dated {d.get('published_at') or 'unknown'}\n"
                f"{text}")
        res = llm.call(PURPOSE, llm.extract_model, SYSTEM, user, SCHEMA, 8192)
        if stop:  # out of credit / key refused: stop at the first such error, leave the rest pending
            stats["stopped"] = stop["reason"]
            break
        if res is None:
            if llm.tally.total_calls >= llm.max_calls:
                stats["stopped"] = "call cap reached"
                break
            continue
        with engine.begin() as conn:
            db.upsert(conn, rail_llm_results, {"doc_id": d["id"], "source": d["source"], "model": llm.extract_model,
                                               "prompt_version": PROMPT_VERSION, "response": json.dumps(res),
                                               "projects": len(res.get("projects") or []), "created_at": db.now_iso()},
                      ["doc_id"], ["model", "prompt_version", "response", "projects", "created_at"])
        stats["done"] += 1
    stats["tally"] = llm.tally_line()
    stats["cost_usd"] = round(llm.tally.cost(), 4)
    with engine.connect() as conn:
        stats["calls_total"] = calls_used(conn)
    return stats


def observations(conn) -> list[dict]:
    """LLM results -> observations, keeping only values whose quote is in the stored document."""
    from .rail_registry import _DPR, _SURVEY_SANCTIONED, _fact, _obs, fine_kind, says_only_survey
    from .rail_sansad import canon_state
    try:
        rows = conn.execute(select(rail_llm_results)).fetchall()
    except Exception:  # noqa: BLE001 - table not created yet
        return []
    out = []
    for r in rows:
        d = conn.execute(select(db.documents).where(db.documents.c.id == r.doc_id)).mappings().first()
        if d is None:
            continue
        d = dict(d)
        hay = redact_people(_doc_text(d))  # quotes of a response carry no titled person's name (llm.LLM.call)
        for p in (json.loads(r.response or "{}").get("projects") or []):
            if not p.get("name") or not rc.quote_in(p.get("name_quote") or "", hay):
                continue
            o = _obs(d["source"], d, name=p["name"], kind=fine_kind(f"{p['name']} {p.get('kind_words') or ''}"),
                     quote=p["name_quote"])
            o["llm"] = True
            _fact(o, "name", o["name"], quote=p["name_quote"], confidence=0.7)
            if p.get("km") and rc.quote_in(p.get("km_quote") or "", hay) and str(int(p["km"])) in (p.get("km_quote") or ""):
                o["km"] = float(p["km"])
                _fact(o, "length_km", float(p["km"]), quote=p["km_quote"], confidence=0.7)
            sts = [canon_state(s) for s in p.get("states") or []]
            sts = [s for s in sts if s and rc.quote_in(s, hay)]
            if sts:
                o["states"] = sts
                _fact(o, "states", sts, quote=p.get("places_quote"), confidence=0.7)
            if p.get("cost_crore") and rc.quote_in(p.get("cost_quote") or "", hay) and \
                    f"{p['cost_crore']:,.0f}".split(",")[0] in (p.get("cost_quote") or "").replace(",", ""):
                field = "sanctioned_cost_cr" if d["source"] == "rail_pib" else "reported_cost_cr"
                _fact(o, field, float(p["cost_crore"]), quote=p["cost_quote"], confidence=0.7)
            st = {"sanctioned": "status_hint", "taken_up": "list_status", "completed": "list_status"}.get(p.get("status"))
            if p.get("status") == "completed" and rc.progress_only(p.get("status_quote")):
                st = None  # '94 % excavation completed' is construction progress, not a completed project
            if st and rc.quote_in(p.get("status_quote") or "", hay):
                if (st == "status_hint" and _SURVEY_SANCTIONED.search(p["status_quote"])) or \
                        (p["status"] == "taken_up" and says_only_survey(p["status_quote"])):
                    # the survey (for a project report) was sanctioned or taken up, not the work
                    _fact(o, "ms", {"step": "dpr" if _DPR.search(p["status_quote"]) else "survey", "state": "partial"},
                          quote=p["status_quote"], confidence=0.7, data={"cue": "survey"})
                else:
                    _fact(o, st, "sanctioned" if st == "status_hint" else p["status"], quote=p["status_quote"], confidence=0.7)
            for f in o["facts"]:
                f["extractor"] = "llm"
            out.append(o)
    return out
