"""Names, places and tender titles in hi bn mr te ta gu, translated and judged by Claude Code (contract 2.37).

No paid model API is called here. Every translation and every second reading is one run of headless Claude Code
(`claude -p`, the owner's logged-in Claude Code, no tools, JSON out): a fresh session each time, so the reviewer never
sees the translator's work beyond its output. ANTHROPIC_API_KEY and the other API settings are taken out of the child's
environment, so a run can never fall back to a paid key.

One run (`run`) takes the texts the export wants (`name_i18n.collect`) that have no translation the export would show
(`name_i18n.choose`: checked, judged OK, not on the reject list) and no Claude Code attempt yet, and for each language:

  1. translate: a batch of texts of one kind into one language (the rules of PR #49's prompts, per language, plus what
     the independent checks of 06-Dec-2026 found wrong), stored in `name_translations` with prompt version
     `name_i18n.CC_VERSION` and model "claude-code/<model>";
  2. the deterministic gates of name_i18n (`check_place`, `check_name`, `check_title`: numbers, road numbers, codes and
     "[name withheld]" markers identical, the language's script only, every name found again by its consonants) and the
     reviewers' reject list (config/i18n_rejected.toml);
  3. judge: another fresh session (prompt `judge_system`) reads the source and the translation that passed the gates and
     says OK or WRONG with a reason, stored in `name_judgements` with judge version `name_i18n.CC_JUDGE_VERSION`;
  4. with `retries`, a text refused by a gate or by the judge is translated once more with the reason (then gated and
     judged again by a fresh session).

The export shows a model translation only with a passing verdict (`name_i18n.choose`). A run is capped (texts per kind,
minutes) and never raises: a failed call leaves its texts in English until a later run.
"""
from __future__ import annotations

import json
import os
import queue
import re
import threading
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable, Iterable

from . import claude_cli, db, names
from . import name_i18n as ni

MODEL = os.environ.get("I18N_CC_MODEL", "sonnet")  # the translator
JUDGE_MODEL = os.environ.get("I18N_CC_JUDGE_MODEL", "opus")  # the second reading: another model than the translator
JUDGE_EFFORT = os.environ.get("I18N_CC_JUDGE_EFFORT", "low")
RECHECK_EFFORT = os.environ.get("I18N_CC_RECHECK_EFFORT", "high")  # the strict reading thinks longest
# items per call: large batches (the plan's limits are shared with the daily pipeline and the owner's sessions)
PER_CALL = {"place": 100, "name": 50, "title": 50}
JUDGE_PER_CALL = {"place": 100, "name": 60, "title": 50}
RECHECK_PER_CALL = {"place": 100, "name": 60, "title": 60}
CALL_TIMEOUT_S = 900
LANG_ORDER = ("ta", "bn", "te", "mr", "gu", "hi")

# ------------------------------------------------------------------------------------------------ prompts
LANG_NOTES = {
    "hi": "Write as Hindi newspapers do, with the Hindi names the government uses for places.",
    "mr": "Write in Marathi, not Hindi: Marathi words (रस्ता, पूल, रुंदीकरण, बांधकाम, दुपदरीकरण) and the spellings of "
          "Marathi newspapers (पुणे, नाशिक, सोलापूर).",
    "bn": "Write in Bengali: Bengali words (সড়ক, রাস্তা, সেতু, নির্মাণ, প্রশস্তকরণ) and the spellings of Bengali "
          "newspapers. Bengali writes b and v alike (ব) and w as ও / য় where Bengali does.",
    "te": "Write in Telugu: Telugu words (రహదారి, రోడ్డు, వంతెన, నిర్మాణం, విస్తరణ) and the spellings of Telugu "
          "newspapers; a name that ends in a consonant takes its virama (్) unless Telugu has an established form "
          "(Gudur: గూడూరు).",
    "ta": "Write in Tamil: Tamil words (சாலை, பாலம், கட்டுமானம், அகலப்படுத்துதல்) and the spellings of Tamil "
          "newspapers. Use the established Tamil spelling of a known place (Kharagpur: காரக்பூர், Cherthala: "
          "சேர்த்தலை). For any other name write each syllable of the source as it is said, adding or dropping none; "
          "use ஜ, ஸ, ஷ, ஹ for j, s, sh, h where Tamil newspapers do. Tamil writes k / g / kh / gh, t / d and p / b "
          "with one letter each: that is expected.",
    "gu": "Write in Gujarati: Gujarati words (રસ્તો, પુલ, બાંધકામ, પહોળો કરવો) and the spellings of Gujarati "
          "newspapers (અમદાવાદ, વડોદરા).",
}

_RETURN = ('Return JSON {"items": [{"id": <the item\'s number>, "text": "<the translation>"}]}: one item for every '
           "numbered input, in order.")

TITLE_EXTRA = """7. Keep the title's structure. In road titles of UP, MP and other states "X road to Y link road" (or \
"X to Y via Z link road") is ONE link road running from X to Y (via Z): never make Y, or "Y link road", an end point or \
another road. A count stays with what it counts ("1000 mm and 2 Nos. 600 mm" is one pipe of 1000 mm and two of \
600 mm). Do not add a district, state, purpose or kind of work, and never drop "construction", "repair", "special \
repair", "maintenance" or "survey". Keep every syllable and aspirate of a village's name (Ramgarhdeeha, not \
Ramgadeeha); a name misspelt in the source is written as the source has it.
8. Some titles come with a checked Hindi version: use it to hear how the names are said; translate the source."""


def _rules(system: str, start: str, end: str) -> str:
    a = system.index(start)
    b = system.index(end, a)
    return system[a:b].strip()


def translate_system(kind: str, lang: str) -> str:
    """The rules of PR #49's prompts (name_i18n.SYSTEM_NAME / SYSTEM_PLACE / SYSTEM_TITLE), for one language."""
    L = f"{ni.LANG_NAMES[lang]} ({lang})"
    if kind == "name":
        head = (f"You translate the names of Indian road, rail and metro projects into {L}. The names are official "
                "titles from government lists (NHAI, the road ministry, the railways, metro corporations, state road "
                f"agencies). Readers see your translation as the project's name on a page in {ni.LANG_NAMES[lang]}, "
                "with the official English name beside it. A program checks every translation against the English "
                "name and throws away any that breaks a rule, and a reviewer reads each one, so follow the rules "
                "exactly.")
        body = _rules(ni.SYSTEM_NAME, "1. Numbers", "Example:")
        src, out = ni._EXAMPLE_NAME
        ex = f'Example: "{src}" -> "{out[lang]}"'
    elif kind == "place":
        head = (f"You write Indian place names in {L} script, for the pages of a public website in "
                f"{ni.LANG_NAMES[lang]}. Each place comes with what it is (a district, a city or town, a Lok Sabha "
                "constituency, a state) and its state.")
        body = _rules(ni.SYSTEM_PLACE, "- Write the name", "Return JSON")
        ex = ""
    else:
        head = (f"You translate the titles of Indian government tenders (road, bridge, building, metro and rail works) "
                f"from English or Hindi into {L}. Ordinary readers see your translation as the tender's title, with "
                "the official title beside it. A program checks every translation against the source and throws away "
                "any that breaks a rule, and a reviewer reads each one, so follow the rules exactly.")
        body = _rules(ni.SYSTEM_TITLE, "1. Numbers", "Return JSON") + "\n" + TITLE_EXTRA
        ex = ""
    hint = ("Some items show an earlier translation that was refused and why: write the translation again without "
            "that error (where the reason itself is mistaken, write what is right).")
    parts = [head, body, ex, f"{ni.LANG_NAMES[lang]}: {LANG_NOTES[lang]}", hint, _RETURN]
    return "\n\n".join(p for p in parts if p)


def translate_prompt(kind: str, lang: str, items: list[dict]) -> str:
    lines = []
    for i, it in enumerate(items, 1):
        ctx = it["ctx"]
        if kind == "place":
            lines.append(f"{i}. {it['text']} ({ctx.get('kind')}{', ' + ctx['state'] if ctx.get('state') else ''})")
        elif kind == "name":
            lines.append(f"{i}. {it['text']}  [{ctx.get('kind')}{', ' + ctx['state'] if ctx.get('state') else ''}]")
        else:
            src_lang = "Hindi" if ctx.get("lang") == "hi" else "English"
            lines.append(f"{i}. ({src_lang}) {it['text']}")
            if ctx.get("hi_ref") and ctx["hi_ref"] != it["text"] and lang != "hi":
                lines.append(f"   checked Hindi version: {ctx['hi_ref']}")
        if it.get("refused"):
            prev, why = it["refused"]
            lines.append(f"   earlier translation, refused: {prev}\n   why: {why[:300]}")
    what = {"place": "Write these places", "name": "Translate these names (the kind of project and its state in "
            "brackets are context, not part of the name)", "title": "Translate these tender titles"}[kind]
    return f"{what} into {ni.LANG_NAMES[lang]} ({lang}):\n" + "\n".join(lines)


TRANSLATE_SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {
    "type": "object", "properties": {"id": {"type": "integer"}, "text": {"type": "string"}},
    "required": ["id", "text"], "additionalProperties": False}}}, "required": ["items"], "additionalProperties": False}

JUDGE_SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {
    "type": "object", "properties": {"id": {"type": "integer"}, "ok": {"type": "boolean"}, "why": {"type": "string"}},
    "required": ["id", "ok", "why"], "additionalProperties": False}}}, "required": ["items"],
    "additionalProperties": False}


def judge_system(lang: str) -> str:
    """name_i18n.SYSTEM_JUDGE (version .3 of PR #49), for one language, with a verdict for every item."""
    body = ni.SYSTEM_JUDGE[: ni.SYSTEM_JUDGE.index("Return JSON")].strip().replace(
        "Never list a translation whose reason says it is fine, acceptable, ok or only unsure.",
        "Never mark a translation WRONG with a reason that says it is fine, acceptable, ok or only unsure.")
    return (f"{body}\n\nYou read {ni.LANG_NAMES[lang]} ({lang}) as a native reader does. Each item has one "
            f"{ni.LANG_NAMES[lang]} translation. Return JSON {{\"items\": [{{\"id\": <item number>, \"ok\": true or "
            "false, \"why\": \"<the concrete error when ok is false, else empty>\"}]}: a verdict for every item.")


RECHECK = """You are an independent, sceptical reviewer of machine translations into {L} shown on a public Indian \
website about road, rail and metro projects and government tenders. Your job is to find errors, not to approve: only \
what you pass is shown. Readers trust the translation; a wrong one misleads them.

Read every item as a native {N} reader would, word by word and each name syllable by syllable, against the source (and \
for a tender title the official title). It is WRONG when any of these holds:
- the meaning differs from the source, even slightly; a number, code or road number is changed, dropped or added, or \
now counts something else;
- a name of a place, village, road, river, station, scheme or office is dropped, added, swapped, replaced by another, \
older or newer name, or misspelt: a syllable, a doubled consonant (Atipattu: அத்திப்பட்டு), a consonant or an aspirate \
added or dropped, a long vowel for a short one (Bawani as बावनी), a source misspelling "corrected"; a place of a state \
that writes the language is spelt as that state writes it (Kalewadi in Maharashtra: काळेवाडी);
- an ordinary word is written as if it were a name, or a name translated as a word. Hindi words in the source, in \
Latin or Devanagari letters, are words, not names: me / mein (in), ka / ke / ki (of), se (from), tak (to), sampark \
marg (link road), pulpahunch marg / पुलपहुंच मार्ग (bridge approach road), rapta (causeway), \
nala (drain), they must be translated; but inside a place's own name they are part of the name and stay as said \
(Naresh Ka Dera, Nausi ka Majra, Kapiya Tola are villages: not "Naresh's camp");
- an English word is left in Latin letters, or only written in the script, where {N} has an ordinary word (Phase as \
"பேஸ்", General as "জেনারেল", a tender's "2nd call" as a phone call, Pkg or "of" left in Latin letters, "Bal" works \
for balance works); a borrowed word that {N} readers commonly use for it is fine;
- a word is rendered by a word whose everyday meaning in {N} is different (a budget head "Non-Plan" as "unplanned", a \
road's paved shoulder as a body's shoulder);
- the kind of work is changed, dropped or added (construction, repair, special repair, maintenance, survey, widening, \
supply, consultancy ...);
- a relation is changed: from / to / up to / via / near / including / across, which road a section, a km, an ODR or SH \
number, a phase, a lot or a package belongs to (each modifier stays attached to what the source attaches it to); "X \
road to Y link road" is one link road from X to Y, not an end point Y;
- something is added that the source does not say (a word, a place, a district, a state, a purpose), or something is \
left out;
- the text is garbled or ungrammatical enough to be misread.
Codes, road numbers (NH-24), short forms in Latin capitals (EPC, ROB, CC, VR), "[name withheld]", digits and "km" are \
expected and are not errors. What the script cannot write (Tamil's one letter for k / g / kh / gh, t / d, p / b; \
Bengali's b for v) and the established {N} spelling of a known place are not errors. A translation that faithfully \
repeats a messy or repeated source is not wrong for that.

Call a translation WRONG for a concrete error you can name, and when you have a concrete doubt about the meaning, a \
relation, a number or which place is meant. Return JSON {{"items": [{{"id": <item number>, "ok": true or false, \
"why": "<the concrete error when ok is false, else empty>"}}]}}: a verdict for every item."""


def recheck_system(lang: str) -> str:
    """The third reading (judge version CC_JUDGE2_VERSION): what the first judge passed, read again by a fresh session
    that thinks longer, with the errors the independent check of 06-Dec-2026 found after the first judge."""
    return RECHECK.format(L=f"{ni.LANG_NAMES[lang]} ({lang})", N=ni.LANG_NAMES[lang])


def judge_prompt(kind: str, lang: str, units: list[dict]) -> str:
    lines = []
    for i, u in enumerate(units, 1):
        ctx = u["ctx"]
        head = {"place": f"place ({ctx.get('kind')}{', ' + ctx['state'] if ctx.get('state') else ''})",
                "name": f"name of a {ctx.get('kind')}", "title": "tender title"}[kind]
        lines.append(f"{i}. [{head}] source: {u['text']}")
        if kind == "title" and ctx.get("official") and ctx["official"] != u["text"]:
            lines.append(f"   official title: {ctx['official']}")
        if kind == "title" and ctx.get("hi_ref") and ctx["hi_ref"] != u["text"] and lang != "hi":
            lines.append(f"   checked Hindi version (how the names sound): {ctx['hi_ref']}")
        lines.append(f"   {lang}: {u['out']}")
    return f"Judge these {ni.LANG_NAMES[lang]} translations:\n" + "\n".join(lines)


# ------------------------------------------------------------------------------------------------ one call
class Limit(Exception):
    """Claude Code says a usage or rate limit is reached."""


_CLI: list = []  # the checked `claude_cli.ClaudeCLI` of this process (`cli`)


def cli():
    """The machine's Claude Code, checked once to be logged in with a Claude subscription (claude_cli.from_env: never an
    API key or a cloud provider); raises claude_cli.Unavailable."""
    if not _CLI:
        _CLI.append(claude_cli.ClaudeCLI.from_env())
    return _CLI[0]


def call(system: str, prompt: str, schema: dict, model: str, *, effort: str = "low",
         timeout: float = CALL_TIMEOUT_S) -> tuple[dict | None, dict]:
    """(structured output or None, meta {model, usage, error}) of one headless Claude Code run (claude_cli.ClaudeCLI:
    no tools, no session saved, the user's customisations off, this system prompt only, no API key in its
    environment). Raises Limit at a usage or rate limit or a login problem."""
    c = cli()
    res = claude_cli.ClaudeCLI(c.binary, timeout=timeout, effort=effort, run=c.run).ask(system, prompt, schema,
                                                                                       model=model)
    meta: dict = {"model": res.model or model, "usage": {"input_tokens": res.input_tokens,
                                                          "output_tokens": res.output_tokens}, "error": res.error}
    if res.limit or (res.error and re.search(r"hit your|weekly limit|overloaded", res.error, re.I)):
        raise Limit(res.error or "limit")
    return (res.data, meta) if res.ok else (None, meta)


def _items(out: dict | None, n: int, key: str) -> dict[int, object]:
    got: dict[int, object] = {}
    for it in (out or {}).get("items") or []:
        try:
            i = int(it.get("id")) - 1
        except (TypeError, ValueError, AttributeError):
            continue
        if 0 <= i < n and i not in got and key in it:
            got[i] = it[key]
    return got


# ------------------------------------------------------------------------------------------------ what to do
def _check(kind: str, text: str, ctx: dict, out: str, lang: str) -> list[str]:
    if kind == "place":
        return ni.check_place(text, out, lang)
    if kind == "name":
        return ni.check_name(text, out, lang)
    return ni.check_title(ctx["official"], text, out, lang)


def _candidates(r: dict | None) -> list[dict]:
    return [r, *r.get("_alts", ())] if r else []


RETRY_MARK = "-r"  # a retry's batch id ends with it (a refused retry is not tried again)


def work(store: dict, wanted: dict, judged: dict, kinds: Iterable[str] = ("place", "name", "title"),
         langs: Iterable[str] = ni.LANGS, hints: bool = True, retry_since: str | None = None) -> dict[str, list[dict]]:
    """{"translate": [...], "judge": [...]}: each {kind, lang, text, ctx[, refused (text, why)][, out]} the export
    wants and does not show (not checked and judged OK, not rejected by a reviewer), and Claude Code has not tried:
    with no Claude Code translation yet (translate; `refused` is the earlier model translation and why it was not
    shown), or with one that passes the gates and has no Claude Code verdict (judge). With `retry_since` (an ISO
    time), a Claude Code translation made since then that a gate or the judge refused and that is not itself a retry
    is translated once more with the reason (a run stopped before its retries)."""
    st = ni.state_strings()
    rej = ni.rejected()
    ch = ni.choose(store, wanted, judged)
    langs = tuple(langs)
    out: dict[str, list[dict]] = {"translate": [], "judge": [], "judge2": [], "judge3": []}
    for kind in kinds:
        for text, ctx in (wanted.get(kind) or {}).items():
            want = [l for l in langs if l in (ctx.get("langs") or ())] if kind == "title" else list(langs)
            h = ni.text_hash(text)
            for l in want:
                if kind == "title" and l == "hi" and ctx.get("lang") == "hi":
                    continue  # a title written in Hindi: the Hindi page shows it as published
                if text in ch[kind][l] or (l, text) in rej:
                    continue
                if kind == "place" and st.get(l, {}).get(text):
                    continue
                cands = _candidates(store.get((kind, h, l)))
                cc = next((c for c in cands if c.get("prompt_version") == ni.CC_VERSION), None)
                if cc is None:
                    item = {"kind": kind, "lang": l, "text": text, "ctx": ctx}
                    prev = next((c for c in cands if c.get("origin") == "model" and c.get("text")), None)
                    if hints and prev is not None and kind != "title":
                        p = _check(kind, text, ctx, prev["text"], l)
                        j = judged.get((kind, h, l, ni._jhash(ni.ascii_digits(prev["text"]))))
                        why = "; ".join(p) if p else (j.get("why") or "judged wrong") if j and not j["ok"] else None
                        if why:
                            item["refused"] = (prev["text"], why)
                    out["translate"].append(item)
                    continue
                again = (retry_since is not None and (cc.get("created_at") or "") >= retry_since
                         and not str(cc.get("batch_id") or "").endswith(RETRY_MARK))
                p = _check(kind, text, ctx, cc["text"], l)
                if p:
                    if again:  # refused by a gate, never retried
                        out["translate"].append({"kind": kind, "lang": l, "text": text, "ctx": ctx, "retry": 1,
                                                 "refused": (cc["text"], "; ".join(p))})
                    continue  # tried; refused by a gate
                key = (kind, h, l, ni._jhash(ni.ascii_digits(cc["text"])))
                j = judged.get(key)  # the newest verdict that counts
                unit = {"kind": kind, "lang": l, "text": text, "ctx": ctx, "out": ni.ascii_digits(cc["text"]),
                        **({"retry": 1} if str(cc.get("batch_id") or "").endswith(RETRY_MARK) else {})}
                v = (j or {}).get("version")
                need = ni.second_pass_version(kind, l) if (kind, l) in ni.CC_SECOND_PASS else None
                if j is None or v not in (ni.CC_JUDGE_VERSION, ni.CC_JUDGE2_VERSION, ni.CC_JUDGE3_VERSION,
                                          ni.CC_JUDGE4_VERSION):
                    out["judge2" if l in ni.CC_RECHECK_LANGS else "judge"].append(unit)
                elif v == ni.CC_JUDGE_VERSION and j["ok"]:
                    if l in ni.CC_RECHECK_LANGS:
                        out["judge2"].append(unit)  # passed the second reading, not read a third time yet
                elif need and v != need and ((v == ni.CC_JUDGE2_VERSION and j["ok"])
                                             or v in (ni.CC_JUDGE3_VERSION, ni.CC_JUDGE4_VERSION)):
                    # passed the strict reading, or read a second strict time by an earlier version of that reading
                    out["judge3"].append(unit)
                elif again and not j["ok"]:  # refused by the judge, never retried
                    out["translate"].append({"kind": kind, "lang": l, "text": text, "ctx": ctx, "retry": 1,
                                             "refused": (ni.ascii_digits(cc["text"]), j.get("why") or "judged wrong")})
    return out


# ------------------------------------------------------------------------------------------------ the run
class Run:
    """A pool of workers over one queue of calls, languages in LANG_ORDER first to last (so each language finishes
    in turn). Translate calls queue their checked output for the judge; refusals queue a retry (with `retries`)."""

    def __init__(self, engine, *, workers: int = 8, minutes: float = 30.0, retries: int = 1, model: str = MODEL,
                 judge_model: str = JUDGE_MODEL, log_dir: Path | None = None, log: Callable[[str], None] = print,
                 on_lang_done: Callable[[str, dict], None] | None = None):
        self.engine, self.workers, self.retries = engine, max(1, workers), retries
        self.model, self.judge_model = model, judge_model
        self.deadline = time.monotonic() + minutes * 60
        self.log, self.on_lang_done = log, on_lang_done
        self.q: queue.PriorityQueue = queue.PriorityQueue()
        self.seq = 0
        self.lock = threading.Lock()
        self.db_lock = threading.Lock()
        self.pending: Counter = Counter()  # lang -> tasks queued or running
        self.buf: dict[tuple[str, str, str], list] = defaultdict(list)  # (op, kind, lang) -> follow-up items
        self.stats: dict[str, Counter] = defaultdict(Counter)
        self.pause_until = 0.0
        self.stopped: str | None = None
        self.log_dir = Path(log_dir) if log_dir else None
        self.run_id = "cc-" + time.strftime("%Y%m%dT%H%M%S")
        if self.log_dir:
            self.log_dir.mkdir(parents=True, exist_ok=True)

    # -- queue
    def _put_locked(self, task: dict) -> None:
        self.seq += 1
        self.pending[task["lang"]] += 1
        rank = LANG_ORDER.index(task["lang"]) if task["lang"] in LANG_ORDER else 9
        # within a language: judge before translate (finishes what is begun)
        self.q.put(((rank, 0 if task["op"] in ("judge", "judge2", "judge3") else 1, self.seq), task))

    def put(self, task: dict) -> None:
        with self.lock:
            self._put_locked(task)

    @staticmethod
    def _size(op: str, kind: str) -> int:
        return {"translate": PER_CALL, "judge": JUDGE_PER_CALL, "judge2": RECHECK_PER_CALL, "judge3": RECHECK_PER_CALL}[op][kind]

    def emit(self, items: Iterable[dict], op: str) -> None:
        """Follow-up work (a judge of what was translated, a retry of what was refused): gathered into full calls; the
        rest of a language is sent when nothing else of it is left (`_done`)."""
        with self.lock:
            for it in items:
                key = (op, it["kind"], it["lang"])
                lst = self.buf[key]
                lst.append(it)
                if len(lst) >= self._size(op, it["kind"]):
                    self._put_locked({"op": op, "kind": it["kind"], "lang": it["lang"], "items": list(lst), "attempt": 0})
                    lst.clear()

    def _done(self, lang: str) -> None:
        with self.lock:
            self.pending[lang] -= 1
            finished = self.pending[lang] == 0
            if finished and not self.stopped:
                for (op, kind, l), lst in self.buf.items():
                    if l == lang and lst:
                        self._put_locked({"op": op, "kind": kind, "lang": l, "items": list(lst), "attempt": 0})
                        lst.clear()
                        finished = False
        if finished and self.on_lang_done and not self.stopped:
            self.on_lang_done(lang, dict(self.stats[lang]))

    def _jsonl(self, name: str, rec: dict) -> None:
        if self.log_dir:
            with self.db_lock, open(self.log_dir / f"{name}.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def add(self, items: Iterable[dict], op: str) -> int:
        by: dict[tuple[str, str], list] = defaultdict(list)
        for it in items:
            by[(it["kind"], it["lang"])].append(it)
        n = 0
        for (kind, lang), lst in by.items():
            size = self._size(op, kind)
            for i in range(0, len(lst), size):
                self.put({"op": op, "kind": kind, "lang": lang, "items": lst[i:i + size], "attempt": 0})
                n += 1
        return n

    # -- workers
    def run(self) -> dict:
        threads = [threading.Thread(target=self._worker, daemon=True) for _ in range(self.workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        res = {"run": self.run_id, "stopped": self.stopped,
               "by_lang": {l: dict(c) for l, c in sorted(self.stats.items())}}
        return res

    def _worker(self) -> None:
        while True:
            try:
                _, task = self.q.get(timeout=2)
            except queue.Empty:
                with self.lock:
                    if sum(self.pending.values()) <= 0:
                        return
                continue
            try:
                if self.stopped or time.monotonic() > self.deadline:
                    self.stopped = self.stopped or "time limit"
                    self.stats[task["lang"]]["left_" + task["op"]] += len(task["items"])
                    continue
                wait = self.pause_until - time.monotonic()
                if wait > 0:
                    time.sleep(min(wait, max(0.0, self.deadline - time.monotonic())))
                self._task(task)
            except Limit as exc:  # a usage limit: stop cleanly (no retry loop); what is not done stays English
                self.log(f"[i18n-cc] limit: {exc}; stopping")
                self.stopped = f"limit: {str(exc)[:120]}"
                self.stats[task["lang"]]["left_" + task["op"]] += len(task["items"])
            except Exception as exc:  # noqa: BLE001 - a run never fails the export; the texts stay English
                self.log(f"[i18n-cc] {task['op']} {task['kind']} {task['lang']}: {type(exc).__name__}: {exc}")
                self.stats[task["lang"]]["errors"] += 1
            finally:
                self._done(task["lang"])

    def _task(self, task: dict) -> None:
        if task["op"] == "translate":
            self._translate(task)
        else:
            self._judge(task)

    def _translate(self, task: dict) -> None:
        kind, lang, items = task["kind"], task["lang"], task["items"]
        out, meta = call(translate_system(kind, lang), translate_prompt(kind, lang, items), TRANSLATE_SCHEMA,
                         self.model)
        got = _items(out, len(items), "text")
        st = self.stats[lang]
        if not got:
            st["failed_calls"] += 1
            if task["attempt"] < 1:
                self.put({**task, "attempt": task["attempt"] + 1})
            else:
                st["left_translate"] += len(items)
            self.log(f"[i18n-cc] translate {kind} {lang}: {meta.get('error') or 'no items'}")
            return
        now = db.now_iso()
        n = max(1, len(got))
        rows, to_judge, retry = [], [], []
        for i, it in enumerate(items):
            v = got.get(i)
            if not isinstance(v, str) or not v.strip():
                st[f"{kind}_missing"] += 1
                continue
            v = unicodedata.normalize("NFC", v).strip()
            if kind == "title":
                v = names.redact_people(v)  # a titled person's name is never shown (as for the Hindi rewrites)
            rows.append({"kind": kind, "source_hash": ni.text_hash(it["text"]), "lang": lang,
                         "prompt_version": ni.CC_VERSION, "source": it["text"], "text": v, "origin": "model",
                         "ref": None, "model": f"claude-code/{meta['model']}",
                         "input_tokens": int(meta["usage"].get("input_tokens", 0)) // n,
                         "output_tokens": int(meta["usage"].get("output_tokens", 0)) // n,
                         "batch_id": self.run_id + (RETRY_MARK if it.get("retry") else ""), "created_at": now})
            st[f"{kind}_translated"] += 1
            p = _check(kind, it["text"], it["ctx"], v, lang)
            if p:
                st[f"{kind}_gate_refused"] += 1
                if it.get("retry", 0) < self.retries:
                    retry.append({**it, "refused": (v, "; ".join(p)), "retry": it.get("retry", 0) + 1})
                continue
            to_judge.append({**it, "out": ni.ascii_digits(v)})
        with self.db_lock:
            ni._store(self.engine, rows)
        self._jsonl(f"translate-{lang}", {"kind": kind, "lang": lang, "model": meta["model"], "attempt": task["attempt"],
                                          "items": [{"source": r["source"], "out": r["text"]} for r in rows]})
        if to_judge:  # where the strict reading decides (CC_RECHECK_LANGS), it is the one judge pass
            self.emit(to_judge, "judge2" if lang in ni.CC_RECHECK_LANGS else "judge")
        if retry:
            self.emit(retry, "translate")

    def _judge(self, task: dict) -> None:
        """The second reading (op judge, low effort) or the third (op judge2: what the second passed, read again by a
        fresh session that thinks longer). A translation is shown only when the newest verdict passes it."""
        kind, lang, units, op = task["kind"], task["lang"], task["items"], task["op"]
        third = op in ("judge2", "judge3")  # the strict reading (judge3: its second, by another fresh session)
        version = {"judge": ni.CC_JUDGE_VERSION, "judge2": ni.CC_JUDGE2_VERSION,
                   "judge3": ni.second_pass_version(kind, lang)}[op]
        out, meta = call(recheck_system(lang) if third else judge_system(lang), judge_prompt(kind, lang, units),
                         JUDGE_SCHEMA, self.judge_model, effort=RECHECK_EFFORT if third else JUDGE_EFFORT)
        ok = _items(out, len(units), "ok")
        why = _items(out, len(units), "why")
        st = self.stats[lang]
        if len(ok) < len(units):  # the verdicts given are kept; the rest is asked once more
            st["failed_judge_calls"] += 1
            missing = [u for i, u in enumerate(units) if i not in ok]
            if task["attempt"] < 1:
                self.put({**task, "items": missing, "attempt": task["attempt"] + 1})
            else:
                st["left_" + op] += len(missing)
            self.log(f"[i18n-cc] {op} {kind} {lang}: {meta.get('error') or f'{len(ok)} of {len(units)} verdicts'}")
            if not ok:
                return
        now = db.now_iso()
        n = max(1, len(units))
        rows, retry, passed = [], [], []
        for i, u in enumerate(units):
            if i not in ok:
                continue
            good = bool(ok[i])
            reason = str(why.get(i) or "")[:300]
            rows.append({"kind": kind, "source_hash": ni.text_hash(u["text"]), "lang": lang, "text_hash": ni._jhash(u["out"]),
                         "judge_version": version, "ok": 1 if good else 0,
                         "why": None if good else reason, "model": f"claude-code/{meta['model']}",
                         "input_tokens": int(meta["usage"].get("input_tokens", 0)) // n,
                         "output_tokens": int(meta["usage"].get("output_tokens", 0)) // n,
                         "batch_id": self.run_id, "created_at": now})
            st[f"{kind}_{ {'judge': 'judged', 'judge2': 'rechecked', 'judge3': 'rechecked2'}[op]}_{'ok' if good else 'wrong'}"] += 1
            if good and op != "judge3":
                passed.append(u)
            if not good and u.get("retry", 0) < self.retries:
                retry.append({k: v for k, v in u.items() if k != "out"} | {"refused": (u["out"], reason or "judged wrong"),
                                                                            "retry": u.get("retry", 0) + 1})
        with self.db_lock:
            ni._store_judgements(self.engine, rows)
        self._jsonl(f"{ {'judge': 'judge', 'judge2': 'recheck', 'judge3': 'recheck2'}[op]}-{lang}", {"kind": kind, "lang": lang, "model": meta["model"],
                                      "items": [{"source": u["text"], "out": u["out"], "ok": bool(ok[i]),
                                                 "why": why.get(i)} for i, u in enumerate(units) if i in ok]})
        if passed and op == "judge" and lang in ni.CC_RECHECK_LANGS:
            self.emit(passed, "judge2")
        elif passed and op == "judge2" and (kind, lang) in ni.CC_SECOND_PASS:
            self.emit(passed, "judge3")
        if retry:
            self.emit(retry, "translate")


def run(engine, wanted: dict, *, kinds: Iterable[str] = ("place", "name", "title"), langs: Iterable[str] = ni.LANGS,
        max_items: int | None = None, workers: int = 8, minutes: float = 30.0, retries: int = 1,
        model: str = MODEL, judge_model: str = JUDGE_MODEL, log_dir: Path | None = None, work_file: Path | None = None,
        dry_run: bool = False, retry_since: str | None = None, shard: tuple[int, int] | None = None,
        log: Callable[[str], None] = print,
        on_lang_done: Callable[[str, dict], None] | None = None) -> dict:
    """Translate and judge, with Claude Code, what the export wants and does not show yet (`work`); at most `max_items`
    translations of each kind (in language order), for at most `minutes`. Never raises."""
    stats: dict = {"translate": 0, "judge": 0}
    try:
        try:
            cli()
        except claude_cli.Unavailable as exc:
            stats["stopped"] = f"no claude: {exc}"
            return stats
        with engine.connect() as conn:
            store = ni.load(conn)
            judged = ni.load_judgements(conn)
        w = work(store, wanted, judged, kinds, langs, retry_since=retry_since)
        del store, judged  # (the run reads nothing more from them)
        if shard:  # (i, n): this process takes the texts whose hash falls in share i of n (runs side by side)
            i, n = shard
            w = {op: [it for it in lst if int(ni.text_hash(it["text"])[:8], 16) % n == i] for op, lst in w.items()}
        order = {l: i for i, l in enumerate(LANG_ORDER)}
        stats["work"] = {op: dict(Counter(f"{it['kind']} {it['lang']}" for it in lst)) for op, lst in w.items()}
        if work_file:
            Path(work_file).parent.mkdir(parents=True, exist_ok=True)
            with open(work_file, "w", encoding="utf-8") as f:
                for op, lst in w.items():
                    for it in lst:
                        f.write(json.dumps({"op": op, "kind": it["kind"], "lang": it["lang"], "text": it["text"],
                                            **({"refused": it["refused"]} if it.get("refused") else {})},
                                           ensure_ascii=False) + "\n")
        for op in w:
            w[op].sort(key=lambda it: (order.get(it["lang"], 9), it["kind"]))
            if max_items is not None:
                kept, seen = [], Counter()
                for it in w[op]:
                    if seen[it["kind"]] < max_items:
                        kept.append(it)
                        seen[it["kind"]] += 1
                w[op] = kept
        stats["translate"], stats["judge"], stats["judge2"] = len(w["translate"]), len(w["judge"]), len(w["judge2"])
        stats["judge3"] = len(w["judge3"])
        if dry_run:
            return stats
        if not any(w.values()):
            return stats
        r = Run(engine, workers=workers, minutes=minutes, retries=retries, model=model, judge_model=judge_model,
                log_dir=log_dir, log=log, on_lang_done=on_lang_done)
        r.add(w["judge3"], "judge3")
        r.add(w["judge2"], "judge2")
        r.add(w["judge"], "judge")
        r.add(w["translate"], "translate")
        stats.update(r.run())
    except Exception as exc:  # noqa: BLE001 - never fails the export: what is not done stays English
        stats["stopped"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        log(f"[i18n-cc] stopped: {stats['stopped']}")
    return stats
