"""Where a project stands, step by step: one milestone model for every mode (docs/milestones.md).

A layer (rail, metro, highways, ...) turns what it already holds into *evidence*, one dict per thing a source says
about one step, and calls `build(mode, evidence)`. The result is the export block `milestones`:

    {"model": 1, "mode": "hsr", "steps": [step, ...], "next": "<key> | None", "reached": "<key> | None",
     "badge": {"key": "<key>", "kind": "now" | "next"} | None, "counts": {"done": n, "partial": n, "not_yet": n,
     "unknown": n}}

    step = {"key", "label", "state", "state_label", "date", "date_kind", "figure", "unit", "figure_text", "note",
            "source", "source_label", "url", "quote", "quote_verified", "tier", "basis", "implied_by", "items", "count"}

States: done | partial (under way; a figure when one is published) | not_yet | unknown ("not known"). A step with no
evidence is unknown: it is never hidden and never guessed. Two rules fill a gap from a neighbouring step, both marked
`basis: "implied"` with the step they come from (`implied_by`) and that step's source:

    done      a step that is done or under way implies the steps listed for it in IMPLIES are done
              (works under way => the project was sanctioned); the implied step has no date of its own
    not_yet   a GATE step (an approval: DPR, sanction, ...) that is not yet done, or under way, means the steps that
              depend on it (IMPLIES the other way round) have not happened either: no sanction => no land
              acquisition, no works, no sections open

Direct evidence always wins over an implied state. Among direct evidence for one step: done > partial > not_yet, then
the better tier (official > curated > specialist > derived > news > community), then the earliest date for
a done step and the newest for one under way or not yet.

Land acquisition is only ever an aggregate official figure ("1389.5 ha, entire land acquired", "45 % acquired");
layers must never read land notices, plot / survey-number lists or owner lists into evidence.
"""

from __future__ import annotations

from . import plain

MODEL_VERSION = 1

STATES = ("done", "partial", "not_yet", "unknown")

# step vocabulary per mode, in order
MODES: dict[str, tuple[str, ...]] = {
    "road": ("announced", "dpr", "sanction", "land", "clearances", "tenders", "awarded", "works", "progress", "opened",
             "completion_certificate"),
    "rail": ("announced", "survey", "dpr", "sanction", "land", "tenders", "awarded", "works", "sections_open"),
    "hsr": ("announced", "survey", "dpr", "dpr_approved", "sanction", "land", "clearances", "tenders", "awarded",
            "works", "sections_open"),
    "metro": ("announced", "dpr", "state_approval", "sanction", "land", "tenders", "awarded", "works", "sections_open"),
}

# approval-type steps: when one is not done (not yet, or still under way) the steps that depend on it are not yet
GATES = frozenset({"announced", "survey", "dpr", "dpr_approved", "state_approval", "sanction"})

# step -> earlier steps it implies are done (direct only; the closure is taken in build)
IMPLIES: dict[str, dict[str, tuple[str, ...]]] = {
    "road": {"dpr": ("announced",), "sanction": ("dpr",), "land": ("sanction",), "awarded": ("tenders", "sanction"),
             "works": ("awarded",), "progress": ("works",), "opened": ("works",),
             "completion_certificate": ("opened",)},
    "rail": {"survey": ("announced",), "dpr": ("announced",), "sanction": ("dpr", "survey"), "land": ("sanction",),
             "awarded": ("tenders",), "works": ("sanction",), "sections_open": ("works",)},
    "hsr": {"survey": ("announced",), "dpr": ("announced",), "dpr_approved": ("dpr", "survey"), "sanction": ("dpr_approved",),
            "land": ("sanction",), "awarded": ("tenders",), "works": ("sanction",), "sections_open": ("works",)},
    "metro": {"dpr": ("announced",), "state_approval": ("dpr",), "sanction": ("state_approval",),
              "land": ("sanction",), "awarded": ("tenders",), "works": ("sanction",), "sections_open": ("works",)},
}

# evidence tiers, best first: official (PIB, Parliament, agencies, NHAI data), curated (sourced corrections),
# specialist (a trade source the user trusts, e.g. The Metro Rail Guy: attributed, never overrides official),
# derived (our own joins: tender links), news, community (Wikipedia / OSM: never makes a step done on its own)
TIERS = ("official", "curated", "specialist", "derived", "news", "community")
_STATE_RANK = {"done": 0, "partial": 1, "not_yet": 2}
EVIDENCE_KEYS = ("step", "state", "date", "date_kind", "figure", "unit", "figure_text", "note", "source", "source_label",
                 "url", "quote", "quote_verified", "tier", "items", "count")


def ev(step: str, state: str, *, date: str | None = None, date_kind: str = "actual", figure: float | None = None,
       unit: str | None = None, figure_text: str | None = None, note: str | None = None, source: str | None = None,
       source_label: str | None = None, url: str | None = None, quote: str | None = None,
       quote_verified: bool | None = None, tier: str = "official", items: list | None = None,
       count: int | None = None) -> dict:
    """One piece of evidence (what one source says about one step)."""
    if state not in _STATE_RANK:
        raise ValueError(f"evidence state must be done | partial | not_yet, not {state!r}")
    if tier not in TIERS:
        raise ValueError(f"tier must be one of {TIERS}")
    return {"step": step, "state": state, "date": (date or None) and str(date)[:10], "date_kind": date_kind,
            "figure": figure, "unit": unit, "figure_text": figure_text, "note": note, "source": source,
            "source_label": source_label, "url": url, "quote": (quote or None) and quote[:600],
            "quote_verified": quote_verified, "tier": tier, "items": items, "count": count}


def _rank(e: dict) -> tuple:
    # best first: state, tier, then date: the earliest for a done step (when it happened; later sources restate it),
    # the newest for one under way or not yet (the latest position); an undated item after every dated one
    d = "".join(ch for ch in str(e.get("date") or "") if ch.isdigit())[:8]
    n = int(d.ljust(8, "0")) if d else None
    when = (0, n if e["state"] == "done" else -n) if n is not None else (1, 0)
    return (_STATE_RANK[e["state"]], TIERS.index(e.get("tier") or "community"), when)


def _closure(mode: str) -> dict[str, set[str]]:
    direct = IMPLIES.get(mode, {})
    out: dict[str, set[str]] = {}
    for step in MODES[mode]:
        seen: set[str] = set()
        todo = list(direct.get(step, ()))
        while todo:
            s = todo.pop()
            if s in seen:
                continue
            seen.add(s)
            todo.extend(direct.get(s, ()))
        out[step] = seen
    return out


def label(step: str, mode: str | None = None) -> str:
    key = f"ms.{mode}.step.{step}"
    if mode and key in plain.strings():
        return plain.t(key)
    key = f"ms.step.{step}"
    return plain.t(key) if key in plain.strings() else step.replace("_", " ")


def state_label(state: str) -> str:
    key = f"ms.state.{state}"
    return plain.t(key) if key in plain.strings() else state.replace("_", " ")


def _step(mode: str, key: str, state: str, e: dict | None, basis: str, implied_by: str | None = None) -> dict:
    e = e or {}
    out = {"key": key, "label": label(key, mode), "state": state, "state_label": state_label(state),
           "basis": basis, "implied_by": implied_by}
    for k in EVIDENCE_KEYS[2:]:
        out[k] = e.get(k)
    if basis == "implied":
        # an implied step borrows its neighbour's source, never its date or figure
        for k in ("date", "date_kind", "figure", "unit", "figure_text", "items", "count", "note"):
            out[k] = None
    return out


def build(mode: str, evidence: list[dict], *, imply: bool = True) -> dict:
    """The milestone block for one project from its evidence (see the module docstring). `imply=False` skips both
    implied rules: for a roll-up whose steps are counts over many packages ("24 of 28 packages awarded"), where a
    count says nothing about the steps before or after it (road_milestones.rollup_block)."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}")
    order = MODES[mode]
    best: dict[str, dict] = {}
    for e in evidence or []:
        if e.get("step") not in order or e.get("state") not in _STATE_RANK:
            continue
        cur = best.get(e["step"])
        if cur is None or _rank(e) < _rank(cur):
            best[e["step"]] = e
    steps = {k: _step(mode, k, best[k]["state"], best[k], "source") for k in best}
    closure = _closure(mode)
    # done / under way => the steps it implies are done; earliest implying step first, so an implied step borrows the
    # source of the nearest later step (DPR implied by the sanction, not by a later works report)
    for k in order if imply else ():
        s = steps.get(k)
        if s is None or s["state"] not in ("done", "partial"):
            continue
        for imp in sorted(closure[k], key=order.index, reverse=True):
            if imp not in steps:
                steps[imp] = _step(mode, imp, "done", s, "implied", k)
    # a gate not done => what depends on it has not happened either (latest gate first: the nearest one is cited)
    for k in reversed(order) if imply else ():
        s = steps.get(k)
        if s is None or k not in GATES or s["state"] not in ("not_yet", "partial"):
            continue
        for dep in order:
            if dep not in steps and k in closure[dep]:
                steps[dep] = _step(mode, dep, "not_yet", s, "implied", k)
    out = [steps.get(k) or _step(mode, k, "unknown", None, "none") for k in order]
    # the furthest step done or under way, before the first gate that has not happened (pre-sanction survey / DPR
    # tenders do not make a corridor "at the tenders stage")
    stop = next((i for i, s in enumerate(out) if s["key"] in GATES and s["state"] == "not_yet"), len(out))
    reached = next((s["key"] for s in reversed(out[:stop]) if s["state"] in ("done", "partial")), None)
    # the next pending step: the first one not done, skipping steps that are not known but lie before the furthest
    # step reached (land not published on a line already being built is a gap in the record, not the next step)
    ri = order.index(reached) if reached else -1
    nxt = next((s["key"] for i, s in enumerate(out)
                if s["state"] != "done" and not (s["state"] == "unknown" and i < ri)), None)
    counts = {st: sum(1 for s in out if s["state"] == st) for st in STATES}
    return {"model": MODEL_VERSION, "mode": mode, "steps": out, "next": nxt, "reached": reached,
            "badge": _badge(out, stop, ri, rollup=not imply), "counts": counts}


def _badge(out: list[dict], stop: int, ri: int, *, rollup: bool) -> dict | None:
    """The one step the page marks, and with which word: {"key", "kind": "now" | "next"}.

    "now"   a step that is under way: the furthest one at or after the step reached (works under way, not the
            contracts still being awarded behind it); on a roll-up of packages, the first step some packages are
            still in
    "next"  nothing is under way: the first step after the one reached that a source says has not happened yet
    A step that is not known is never marked: with nothing under way and no known pending step there is no badge."""
    live = [i for i, s in enumerate(out[:stop]) if s["state"] == "partial" and (rollup or i >= ri)]
    if live:
        return {"key": out[live[0] if rollup else live[-1]]["key"], "kind": "now"}
    nxt = next((s for s in out[ri + 1:] if s["state"] == "not_yet"), None)
    return {"key": nxt["key"], "kind": "next"} if nxt else None


def summary(block: dict | None) -> dict | None:
    """The compact form for list rows: {mode, reached, next, done, known, total}."""
    if not block:
        return None
    c = block["counts"]
    return {"mode": block["mode"], "reached": block["reached"], "next": block["next"], "done": c["done"],
            "known": len(block["steps"]) - c["unknown"], "total": len(block["steps"])}


def check(block: dict) -> list[str]:
    """Contract checks for one exported block (used by the exporters' `check`)."""
    errs = []
    if block.get("mode") not in MODES:
        return [f"milestones: unknown mode {block.get('mode')!r}"]
    keys = [s.get("key") for s in block.get("steps") or []]
    if keys != list(MODES[block["mode"]]):
        errs.append(f"milestones: steps {keys} != {list(MODES[block['mode']])}")
    for s in block.get("steps") or []:
        if s.get("state") not in STATES:
            errs.append(f"milestones: step {s.get('key')} has state {s.get('state')!r}")
        if s.get("state") in ("done", "partial", "not_yet") and not s.get("url") and s.get("tier") != "derived":
            errs.append(f"milestones: step {s.get('key')} is {s.get('state')} without a source url")
    return errs
