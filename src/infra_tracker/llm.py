"""The model calls of the tracker's steps (`LLM.call`): headless Claude Code by default, the paid API only on request.

Used by the awards' filings, `tracker enrich`, `tracker link --llm` (opt-in; LLM_ENABLED=1) and the rail and metro
passes:

* claude-sonnet-5-5: event extraction from unstructured text (PIB, Parliament answers,
  news) and link decisions for borderline (review-band) non-news items.
* claude-haiku-5-5: cheap yes/no relevance triage of review-band news items.

Backend (claude_cli.py, one setting): by default every call is a headless Claude Code run (`claude -p`, the
machine's Claude subscription login, no tools, JSON out; the model's alias: sonnet / haiku), never a paid API call.
The paid Anthropic API is used only with TRACKER_LLM_BACKEND=api, which is set only when the owner asks for the
API; its key comes from ANTHROPIC_API_KEY, else a KEY=value file at ~/.config/infra-tracker/anthropic.env, and is
never printed or logged.

Results are cached in `llm_cache` by a hash of (prompt version, purpose, model, input) whichever backend answered, so
re-runs don't ask again. A titled person's name in a response is replaced before it is cached or returned
(names.redact_people), so neither the cache nor what is made from it keeps one. A per-run hard cap limits calls
(`max_calls`; with Claude Code the steps' budgets are call caps); a tally is printed at the end. With Claude Code a
step may `prefetch` its requests a few at a time within a time limit; a usage limit or login problem stops the
asking for the rest of the run (`halt_reason`).

Thinking (API): both models think adaptively by default and thinking counts against
max_tokens. We keep effort at "low" (the documented lever for less thinking; Sonnet 5.5
rejects thinking=disabled), give max_tokens headroom, check stop_reason and retry once
with a larger budget on truncation. Claude Code runs at `--effort low` too.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select

from . import claude_cli, db
from .config import ProjectConfig
from .costs import BASES, COST_KINDS, classify_basis
from .extract import STAGE_INDEX, STAGES, project_patterns
from .money import to_rupees
from .names import redact_people, redact_people_tree

PROMPT_VERSION = "2026-11-07.2"
KEY_FILE = Path(os.path.expanduser("~/.config/infra-tracker/anthropic.env"))
EXTRACT_MODEL = os.environ.get("LLM_EXTRACT_MODEL", "claude-sonnet-5-5")
TRIAGE_MODEL = os.environ.get("LLM_TRIAGE_MODEL", "claude-haiku-5-5")
# USD per million tokens (input, output), Anthropic first-party list prices.
PRICES = {"claude-sonnet-5-5": (2.00, 10.00), "claude-haiku-5-5": (0.10, 0.50), "claude-opus-5-5": (4.00, 20.00)}
# Server-side refusal fallback is only meaningful for Sonnet/Opus on the Claude API; Haiku has none.
FALLBACK_MODELS = {"claude-sonnet-5-5", "claude-opus-5-5"}
MAX_DOC_CHARS = 14000


LLMUnavailable = claude_cli.Unavailable  # no model to ask (claude missing / not logged in, or the API not enabled)
CLI_PREFIX = "claude-code/"  # llm_cache.model of an answer from Claude Code: claude-code/<alias>


def load_api_key() -> str | None:
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key.strip()
    if KEY_FILE.exists():
        for line in KEY_FILE.read_text().splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[7:]
            if line.startswith("ANTHROPIC_API_KEY="):
                val = line.split("=", 1)[1].strip().strip('"').strip("'")
                return val or None
    return None


@dataclass
class Tally:
    calls: dict[str, int] = field(default_factory=dict)
    input_tokens: dict[str, int] = field(default_factory=dict)
    output_tokens: dict[str, int] = field(default_factory=dict)
    cache_hits: int = 0
    retries: int = 0
    refusals: int = 0
    failures: int = 0
    skipped: int = 0  # not asked: call cap, time limit or a halt (Claude Code)
    seconds: float = 0.0  # Claude Code run time, summed

    def add(self, model: str, usage) -> None:
        self.calls[model] = self.calls.get(model, 0) + 1
        self.input_tokens[model] = self.input_tokens.get(model, 0) + int(getattr(usage, "input_tokens", 0) or 0)
        self.output_tokens[model] = self.output_tokens.get(model, 0) + int(getattr(usage, "output_tokens", 0) or 0)

    def add_cli(self, model: str, res: "claude_cli.Result") -> None:
        """A Claude Code run (no dollar price: `cost` counts it as 0)."""
        self.calls[model] = self.calls.get(model, 0) + 1
        self.input_tokens[model] = self.input_tokens.get(model, 0) + res.input_tokens
        self.output_tokens[model] = self.output_tokens.get(model, 0) + res.output_tokens
        self.seconds = round(self.seconds + res.seconds, 1)

    @property
    def total_calls(self) -> int:
        return sum(self.calls.values())

    def cost(self) -> float:
        total = 0.0
        for m in self.calls:
            pin, pout = PRICES.get(m, (0.0, 0.0))
            total += self.input_tokens.get(m, 0) / 1e6 * pin + self.output_tokens.get(m, 0) / 1e6 * pout
        return total


# ---------------------------------------------------------------------------
# schemas + prompts
# ---------------------------------------------------------------------------

STAGE_KEYS = [k for k, _ in STAGES]

EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "about_project": {"type": "boolean"},
        "events": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "stage": {"type": "string", "enum": STAGE_KEYS},
                    "event_date": {"type": "string", "description": "YYYY-MM-DD, YYYY-MM or empty string if unknown"},
                    "date_kind": {"type": "string", "enum": ["planned", "actual", "reported"]},
                    "title": {"type": "string"},
                    "evidence_quote": {"type": "string"},
                    "confidence": {"type": "number"},
                },
                "required": ["stage", "event_date", "date_kind", "title", "evidence_quote", "confidence"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["about_project", "events", "costs"],
    "additionalProperties": False,
}
EXTRACT_SCHEMA["properties"]["costs"] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "cost_kind": {"type": "string", "enum": COST_KINDS},
            "basis": {"type": "string", "enum": BASES},
            "amount": {"type": "number", "description": "number exactly as written, without unit conversion"},
            "unit": {"type": "string", "enum": ["rupees", "thousand", "lakh", "crore", "lakh crore", "million", "billion"]},
            "as_of": {"type": "string", "description": "YYYY-MM-DD or YYYY-MM the figure refers to; document date if not stated"},
            "incl_gst": {"type": "string", "enum": ["yes", "no", "not_stated"]},
            "scope": {"type": "string", "enum": ["this_project", "combined_with_other_sections", "other_project"]},
            "scope_km": {"type": "number", "description": "length the figure covers in km, 0 if not stated"},
            "quote": {"type": "string"},
            "confidence": {"type": "number"},
        },
        "required": ["cost_kind", "basis", "amount", "unit", "as_of", "incl_gst", "scope", "scope_km", "quote", "confidence"],
        "additionalProperties": False,
    },
}

LINK_SCHEMA = {
    "type": "object",
    "properties": {
        "is_about_project": {"type": "boolean"},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
    },
    "required": ["is_about_project", "confidence", "reason"],
    "additionalProperties": False,
}

TRIAGE_SCHEMA = {
    "type": "object",
    "properties": {"relevant": {"type": "boolean"}, "reason": {"type": "string"}},
    "required": ["relevant", "reason"],
    "additionalProperties": False,
}


def project_brief(p: ProjectConfig) -> str:
    return (
        f"Project: {p.name}. State: {p.state}. Agency: {p.agency} ({p.division}). Mode: {p.mode}. "
        f"Length {p.length_km} km; design chainage {p.chainage_design[0]}–{p.chainage_design[1]}, existing chainage "
        f"{p.chainage_existing[0]}–{p.chainage_existing[1]} on old NH-{'/'.join(p.old_nh_numbers)}. "
        f"Aliases: {', '.join(p.aliases)}. NOT this project: other NH-563 or NH-63 sections such as "
        "Karimnagar–Warangal, Warangal–Khammam, or Armoor–Jagtial–Mancherial (NH-63), unless the text also covers "
        "Jagtial–Karimnagar itself."
    )


EXTRACT_SYSTEM = (
    "You extract dated lifecycle events for one Indian highway project from a government or news document. "
    "Stages: " + "; ".join(f"{k} = {v}" for k, v in STAGES) + ". "
    "Only extract events about the named project. Use the document's own words for evidence_quote (copy an exact "
    "contiguous span, at most 300 characters). date_kind: 'actual' for something that happened on that date, "
    "'planned' for a target or scheduled date, 'reported' for a status stated as of the document date. If the "
    "document gives no date for an event, use the document date with date_kind 'reported'. Confidence is 0–1. "
    "Return an empty events list if the document is not about the project. "
    "Also list every money figure about the project's cost in `costs`: copy the number and unit as written "
    "(do not convert), say what it is (cost_kind) and what it covers (basis: total_project_cost = total capital "
    "cost incl. land; civil_cost; epc_contract; bid_project_cost; land; unknown when not stated). If a figure "
    "covers several sections or projects, set scope to combined_with_other_sections and scope_km to the stated "
    "total length. Never compute or infer a figure that is not written in the text."
)

LINK_SYSTEM = (
    "You decide whether a record (tender, press release, Parliament answer or news item) is about one specific "
    "Indian highway project. Answer with is_about_project, a confidence between 0 and 1, and a one-sentence reason."
)

TRIAGE_SYSTEM = (
    "You triage news items for one Indian highway project. relevant=true only if the item is about this road "
    "project (its approval, tender, award, land acquisition, construction, delays or completion). Reply briefly."
)


def _excerpt(project: ProjectConfig, text: str) -> tuple[str, bool]:
    """Whole text when short; otherwise the head plus windows around project mentions.
    Returns (text, was_excerpted) so prompts can say so explicitly."""
    if len(text) <= MAX_DOC_CHARS:
        return text, False
    pat = project_patterns(project)
    parts = [text[:3000]]
    for m in pat.finditer(text):
        parts.append(text[max(0, m.start() - 900): m.end() + 900])
        if sum(len(p) for p in parts) > MAX_DOC_CHARS:
            break
    return "\n…\n".join(parts)[:MAX_DOC_CHARS], True


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


# ---------------------------------------------------------------------------
# client
# ---------------------------------------------------------------------------

class LLM:
    """`client`: a `claude_cli.ClaudeCLI` (headless Claude Code), an Anthropic client (the paid API, only built by
    `from_env` with TRACKER_LLM_BACKEND=api), or None (cached answers only)."""

    def __init__(self, client, *, engine=None, extract_model: str = EXTRACT_MODEL, triage_model: str = TRIAGE_MODEL,
                 max_calls: int = 200, use_fallbacks: bool = True, log=print):
        self.client = client
        self.engine = engine or db.get_engine()
        self.extract_model = extract_model
        self.triage_model = triage_model
        self.max_calls = max_calls
        self.use_fallbacks = use_fallbacks and os.environ.get("LLM_FALLBACKS", "1") != "0"
        self.tally = Tally()
        self.log = log
        self._cap_logged = False
        self.cache_only = False  # set after a prefetch: `call` answers from the cache and asks nothing more
        self.halt_reason: str | None = None  # Claude Code: a usage limit or login problem stopped the asking
        self._prefetched: set[str] = set()  # cache keys answered by `prefetch` (counted as calls, not cache hits)

    @classmethod
    def from_env(cls, max_calls: int = 200, **kw) -> "LLM":
        """Headless Claude Code (default), or the paid API when TRACKER_LLM_BACKEND=api. Raises LLMUnavailable."""
        if not claude_cli.api_enabled():
            return cls(claude_cli.ClaudeCLI.from_env(), max_calls=max_calls, **kw)
        key = load_api_key()
        if not key:
            raise LLMUnavailable(f"no ANTHROPIC_API_KEY in the environment or {KEY_FILE}")
        import anthropic

        client = anthropic.Anthropic(api_key=key, max_retries=2, timeout=180.0)
        return cls(client, max_calls=max_calls, **kw)

    @property
    def uses_cli(self) -> bool:
        return isinstance(self.client, claude_cli.ClaudeCLI)

    @staticmethod
    def key(purpose: str, model: str, system: str, user: str) -> str:
        return hashlib.sha256(f"{PROMPT_VERSION}|{purpose}|{model}|{system}|{user}".encode()).hexdigest()

    def _cached(self, key: str) -> dict | None:
        with self.engine.connect() as conn:
            row = conn.execute(select(db.llm_cache.c.response).where(db.llm_cache.c.key == key)).first()
        return None if row is None else json.loads(row.response)

    def _store(self, key: str, purpose: str, model: str, data: dict, tokens: tuple[int, int]) -> dict:
        # no titled person's name is kept or passed on (names.redact_people); the users' quote checks compare
        # against the document text with the same names removed
        data = redact_people_tree(data)
        with self.engine.begin() as conn:
            db.upsert(conn, db.llm_cache, {
                "key": key, "purpose": purpose, "model": model, "response": json.dumps(data),
                "input_tokens": int(tokens[0] or 0), "output_tokens": int(tokens[1] or 0),
                "created_at": db.now_iso()}, ["key"])
        return data

    # -- core call -------------------------------------------------------
    def call(self, purpose: str, model: str, system: str, user: str, schema: dict, max_tokens: int) -> dict | None:
        key = self.key(purpose, model, system, user)
        cached = self._cached(key)
        if cached is not None:
            if key in self._prefetched:
                self._prefetched.discard(key)  # asked by `prefetch` in this run: counted there
            else:
                self.tally.cache_hits += 1
            return redact_people_tree(cached)
        if self.cache_only or self.halt_reason:
            self.tally.skipped += 1
            return None
        if self.tally.total_calls >= self.max_calls:
            self.tally.skipped += 1
            if not self._cap_logged:
                self.log(f"[llm] call cap reached ({self.max_calls}); remaining items stay rule-based")
                self._cap_logged = True
            return None
        if self.client is None:
            self.tally.skipped += 1
            return None
        if self.uses_cli:
            return self._take(key, purpose, model, self.client.ask(system, user, schema, model=model))
        import anthropic

        budget = max_tokens
        for attempt in range(2):
            kwargs = dict(
                model=model, max_tokens=budget, system=system,
                messages=[{"role": "user", "content": user}],
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
            )
            try:
                if self.use_fallbacks and model in FALLBACK_MODELS:
                    resp = self.client.beta.messages.create(
                        betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
                else:
                    resp = self.client.messages.create(**kwargs)
            except anthropic.BadRequestError as exc:
                self.tally.failures += 1
                self.log(f"[llm] {purpose}: bad request ({exc.status_code}): {str(exc.message)[:200]}")
                return None
            except (anthropic.RateLimitError, anthropic.APIStatusError, anthropic.APIConnectionError) as exc:
                self.tally.failures += 1
                self.log(f"[llm] {purpose}: API error: {type(exc).__name__}")
                return None
            self.tally.add(model, resp.usage)
            if resp.stop_reason == "refusal":
                self.tally.refusals += 1
                self.log(f"[llm] {purpose}: refusal ({getattr(resp.stop_details, 'category', None)})")
                return None
            if resp.stop_reason == "max_tokens":
                self.tally.retries += 1
                budget *= 2
                if self.tally.total_calls >= self.max_calls:
                    return None
                continue
            text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), None)
            if text is None:
                self.tally.failures += 1
                return None
            try:
                data = json.loads(text)
            except ValueError:
                self.tally.failures += 1
                return None
            return self._store(key, purpose, model, data,
                               (resp.usage.input_tokens or 0, resp.usage.output_tokens or 0))
        self.tally.failures += 1
        self.log(f"[llm] {purpose}: still truncated after retry")
        return None

    # -- headless Claude Code ----------------------------------------------
    def _take(self, key: str, purpose: str, model: str, res: "claude_cli.Result") -> dict | None:
        """Tally one Claude Code answer, cache it (keyed as the API's would be, so either backend reuses it)."""
        label = CLI_PREFIX + (claude_cli.cli_model(model) or "default")
        self.tally.add_cli(label, res)
        if not res.ok:
            self.tally.failures += 1
            if res.limit and not self.halt_reason:
                self.halt_reason = (res.error or "usage limit")[:200]
            self.log(f"[llm] {purpose}: {res.error}{' (stopping: limit or login)' if res.limit else ''}")
            return None
        return self._store(key, purpose, label, res.data, (res.input_tokens, res.output_tokens))

    def prefetch(self, requests: list[tuple], *, parallel: int = claude_cli.PARALLEL,
                 minutes: float = claude_cli.STEP_MINUTES) -> dict:
        """Claude Code only: ask the requests [(purpose, model, system, user, schema, max_tokens)] that have no cached
        answer, in order, `parallel` at a time, until the call cap, `minutes` (no run starts after it), a usage limit
        or two failed runs in a row. Answers go to the cache, where `call` finds them (they count as calls, not cache
        hits). Then `cache_only` is set: `call` asks nothing more this run. -> counts."""
        t0 = time.monotonic()
        st = {"requests": len(requests), "cached": 0, "asked": 0, "answered": 0, "failed": 0, "not_asked": 0}
        if not self.uses_cli:
            return st
        todo, seen = [], set()
        for r in requests:
            k = self.key(r[0], r[1], r[2], r[3])
            if k in seen:
                continue
            seen.add(k)
            if self._cached(k) is not None:
                st["cached"] += 1
            else:
                todo.append((k, r))
        deadline = t0 + minutes * 60
        failed_in_row = 0
        with ThreadPoolExecutor(max_workers=max(1, parallel)) as ex:
            running: dict = {}
            while todo or running:
                while (todo and len(running) < max(1, parallel) and self.tally.total_calls + len(running) < self.max_calls
                       and time.monotonic() < deadline and not self.halt_reason and failed_in_row < 2):
                    k, r = todo.pop(0)
                    running[ex.submit(self.client.ask, r[2], r[3], r[4], model=r[1])] = (k, r)
                if not running:
                    break
                done, _ = wait(list(running), return_when=FIRST_COMPLETED)
                for f in done:
                    k, r = running.pop(f)
                    st["asked"] += 1
                    try:
                        res = f.result()
                    except Exception as exc:  # noqa: BLE001 - `ask` does not raise; a bug must not stop the run
                        res = claude_cli.Result(error=f"{type(exc).__name__}: {str(exc)[:200]}")
                    if self._take(k, r[0], r[1], res) is None:
                        st["failed"] += 1
                        failed_in_row += 1
                    else:
                        st["answered"] += 1
                        failed_in_row = 0
                        self._prefetched.add(k)
        st["not_asked"] = len(todo)
        if todo:
            why = (self.halt_reason or ("two failed runs in a row" if failed_in_row >= 2 else None)
                   or ("call cap" if self.tally.total_calls >= self.max_calls else f"time limit ({minutes:g} min)"))
            st["stopped"] = why
            self.log(f"[llm] prefetch stopped ({why}): {len(todo)} requests left for a later run")
        self.cache_only = True
        st["seconds"] = round(time.monotonic() - t0, 1)
        return st

    # -- tasks -------------------------------------------------------------
    def triage_news(self, project: ProjectConfig, title: str, text: str) -> dict | None:
        user = (f"{project_brief(project)}\n\nNews item title: {title}\n\nSnippet/article text:\n{text[:4000]}"
                + ("\n[text truncated to 4000 characters]" if len(text) > 4000 else ""))
        return self.call("news_triage", self.triage_model, TRIAGE_SYSTEM, user, TRIAGE_SCHEMA, 2048)

    def decide_link(self, project: ProjectConfig, title: str, text: str) -> dict | None:
        body, cut = _excerpt(project, text)
        user = (f"{project_brief(project)}\n\nRecord title: {title}\n\nRecord text"
                + (" (excerpt: head plus passages around project mentions)" if cut else "") + f":\n{body}")
        return self.call("link_decision", self.extract_model, LINK_SYSTEM, user, LINK_SCHEMA, 4096)

    def extract(self, project: ProjectConfig, doc: dict) -> dict | None:
        body, cut = _excerpt(project, doc.get("body") or "")
        user = (f"{project_brief(project)}\n\nDocument source: {doc['source']} ({doc.get('kind')})\n"
                f"Document date: {doc.get('published_at') or 'unknown'}\nTitle: {doc.get('title')}\n\nText"
                + (" (excerpt: head plus passages around project mentions)" if cut else "") + f":\n{body}")
        return self.call("extract_events", self.extract_model, EXTRACT_SYSTEM, user, EXTRACT_SCHEMA, 8192)

    # -- pipeline hooks ----------------------------------------------------
    def decide_review_queue(self, engine, projects: list[ProjectConfig], log=print) -> int:
        by_slug = {p.slug: p for p in projects}
        decided = 0
        with engine.connect() as conn:
            queue = conn.execute(select(db.links).where(db.links.c.status == "review")).fetchall()
            docs = {d.id: d for d in conn.execute(select(db.documents)).fetchall()}
            tenders = {t.tender_id: t for t in conn.execute(select(db.tenders)).fetchall()}
        log(f"[llm] review queue: {len(queue)} item(s)")
        for link in queue:
            project = by_slug.get(link.project_id)
            if project is None:
                continue
            if link.item_type == "document" and link.item_id in docs:
                d = docs[link.item_id]
                title, text, kind = d.title or "", d.body or "", d.kind
            elif link.item_type == "tender" and link.item_id in tenders:
                t = tenders[link.item_id]
                title, text, kind = t.title or "", f"{t.title}\nRef: {t.ref_no}\n{t.detail or ''}", "tender"
            else:
                continue
            if kind == "news":
                res = self.triage_news(project, title, text)
                if res is None:
                    continue
                status = "accepted" if res["relevant"] else "rejected"
                note = f"{self.triage_model}: {res['reason']}"
            else:
                res = self.decide_link(project, title, text)
                if res is None:
                    continue
                conf = float(res.get("confidence") or 0)
                if conf < 0.6:
                    status = "review"
                else:
                    status = "accepted" if res["is_about_project"] else "rejected"
                note = f"{self.extract_model} ({conf:.2f}): {res['reason']}"
            with engine.begin() as conn:
                conn.execute(db.links.update().where(db.links.c.id == link.id).values(
                    status=status, linked_by="llm", llm_note=note[:1000], updated_at=db.now_iso()))
            decided += 1
        return decided

    def extract_accepted(self, engine, projects: list[ProjectConfig], log=print) -> int:
        from .costs import emit_cost
        from .sources.base import emit_event

        by_slug = {p.slug: p for p in projects}
        with engine.connect() as conn:
            accepted = conn.execute(select(db.links).where(db.links.c.status == "accepted",
                                                           db.links.c.item_type == "document")).fetchall()
            docs = {d.id: d for d in conn.execute(select(db.documents)).fetchall()}
        made = 0
        targets = [l for l in accepted if l.item_id in docs and docs[l.item_id].source in ("pib", "sansad", "news")]
        log(f"[llm] extracting events from {len(targets)} accepted document(s)")
        for link in targets:
            project = by_slug.get(link.project_id)
            d = docs[link.item_id]
            doc = {"id": d.id, "source": d.source, "kind": d.kind, "title": d.title, "published_at": d.published_at,
                   "body": d.body, "url": d.url}
            res = self.extract(project, doc)
            if res is None:
                continue
            hay = _norm(redact_people(f"{d.title}\n{d.body}"))
            with engine.begin() as conn:
                for ev in res.get("events", [])[:12]:
                    stage = ev.get("stage")
                    if stage not in STAGE_INDEX:
                        continue
                    date = (ev.get("event_date") or "").strip() or None
                    if date and not re.match(r"^\d{4}-\d{2}(-\d{2})?$", date):
                        date = None
                    quote = ev.get("evidence_quote") or ""
                    verified = bool(quote) and _norm(quote)[:200] in hay
                    conf = max(0.0, min(1.0, float(ev.get("confidence") or 0)))
                    if not verified:
                        conf *= 0.5
                    title = (ev.get("title") or "").strip()[:300]
                    tkey = hashlib.sha256(title.lower().encode()).hexdigest()[:10]
                    emit_event(conn, None, item_type="document", item_id=d.id, event_type=f"llm_{stage}",
                               key=f"{project.slug}:{stage}:{date}:{tkey}", stage=stage, event_date=date,
                               date_kind=ev.get("date_kind") or "reported", title=f"{title}",
                               source=d.source, source_url=d.url, evidence=quote, confidence=round(conf, 2),
                               extractor="llm", replace=True, project_id=project.slug,
                               data={"project_hint": project.slug, "quote_verified": verified,
                                     "model": self.extract_model, "about_project": res.get("about_project")})
                    made += 1
                for c in res.get("costs", [])[:20]:
                    if c.get("scope") == "other_project":
                        continue
                    amount = to_rupees(c.get("amount") or 0, c.get("unit") if c.get("unit") != "rupees" else None)
                    if not amount or amount < 1e5:
                        continue
                    quote = c.get("quote") or ""
                    verified = bool(quote) and _norm(quote)[:200] in hay
                    conf = max(0.0, min(1.0, float(c.get("confidence") or 0))) * (1.0 if verified else 0.5)
                    combined = c.get("scope") == "combined_with_other_sections"
                    as_of = (c.get("as_of") or "").strip()
                    if not re.match(r"^\d{4}-\d{2}(-\d{2})?$", as_of):
                        as_of = (d.published_at or "")[:10] or None
                    gst = {"yes": True, "no": False}.get(c.get("incl_gst"))
                    # basis guard: the basis must be supported by the quoted words, otherwise it's an inference
                    basis = c.get("basis") if c.get("basis") in BASES else "unknown"
                    llm_basis = basis
                    if basis != "unknown" and classify_basis(quote) != basis:
                        basis = "unknown"
                    emit_cost(conn, None, item_type="document", item_id=d.id,
                              key=f"{project.slug}:llm:{c.get('cost_kind')}:{round(amount)}:{hashlib.sha256(quote.encode()).hexdigest()[:8]}",
                              cost_kind=c.get("cost_kind"), amount_inr=amount, basis=basis, as_of_date=as_of,
                              incl_gst=gst, scope_km=(c.get("scope_km") or None),
                              scope_note="combined figure: also covers other sections" if combined else None,
                              raw_text=f"{c.get('amount')} {c.get('unit')}", source=d.source, source_url=d.url,
                              evidence=quote, confidence=round(conf, 2), extractor="llm", project_id=project.slug,
                              data={"project_hint": project.slug, "quote_verified": verified, "model": self.extract_model,
                                    "llm_basis": llm_basis, "basis_supported_by_quote": basis == llm_basis})
        return made

    def tally_line(self) -> str:
        t = self.tally
        parts = [f"{m}: {t.calls[m]} calls, {t.input_tokens.get(m, 0):,} in / {t.output_tokens.get(m, 0):,} out tokens"
                 for m in t.calls]
        via = "Claude Code runs" if self.uses_cli else "API calls"
        return (f"LLM tally: {t.total_calls} {via} (cap {self.max_calls}), {t.cache_hits} cache hits, "
                f"{t.retries} truncation retries, {t.refusals} refusals, {t.failures} failures, {t.skipped} not asked; "
                + ("; ".join(parts) if parts else f"no {via}")
                + (f"; {t.seconds:.0f} s of Claude Code" if self.uses_cli else f"; est. cost ${t.cost():.4f}"))
