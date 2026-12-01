"""High-speed rail corridors that are announced or in the project-report stage: facts read from the PIB releases and
Lok Sabha answers the rail crawl already holds (deterministic, quote-checked like every rail fact).

Official statements name these corridors in lists ("the following seven new High-Speed Rail (HSR) corridors ...
(i) Mumbai–Pune (ii) Pune–Hyderabad ..."; "the Survey and preparation of Detailed Project Report (DPR) for the
following seven (7) High Speed Rail (HSR) corridors has been undertaken: ..."). Each list item is a chain of places
joined by dashes ("Delhi-Noida-Agra-Kanpur-Lucknow-Varanasi"). A chain belongs to the configured corridor
(config/rail.toml [[flagship]] with `progress_sentences = false`) whose end places it starts and ends with, or, when it
equals one of the corridor's `also_listed_as` chains, to that corridor "as part of" the longer one. Status words in
the same document then apply to the corridors of the nearest list:

    announced      "announced the development of ... seven ... High-Speed Rail corridors", "seven high-speed rail
                   corridors ... identified"                                    -> announced: done
    survey + DPR   "undertake survey and prepare the Detailed Project Report", "assigned the work for survey and
                   preparation of DPR"                                          -> survey, dpr: under way
    DPR            "assigned the task of preparing DPR ... to NHSRCL", "DPRs are in different stages of study",
                   "preparation of DPRs is still in progress", "cost updation, alignment finalization & land survey
                   etc. have been taken up in DPR"                              -> dpr: under way
    not final      "can be firmed up only after DPR is finalised"               -> dpr: under way, not finalised
    not sanctioned "None of the above corridor is sanctioned as yet"; "the decision to sanction any HSR
                   Corridor/Project depends on ... outcome of DPR" (right after the list)  -> sanction: not yet
    combined       "span nearly 4,000 kilometres ... approximately ₹16 lakh crore"   -> combined_estimate (all of them)

Facts: field `ms` {step, state, note?, part_of?, date?}, `dpr_agency`, `combined_estimate`, `length_km` (tentative).
Lok Sabha documents are read from their ANSWER on (the question's wording is the member's, not the government's).
The progress / cost sentence rules for the Mumbai–Ahmedabad HSR (rail_registry._flagship_sentence) never run here.
"""

from __future__ import annotations

import re

from . import rail_common as rc

SYNONYMS = {"bangalore": "bengaluru", "bangaluru": "bengaluru", "mysore": "mysuru", "nasik": "nashik",
            "amdavad": "ahmedabad", "newdelhi": "delhi", "calcutta": "kolkata", "bombay": "mumbai"}
_PLACE = r"[A-Z][a-z]+"  # one word: "Delhi-Varanasi Mumbai-Nagpur" (an unpunctuated list) stays two chains
CHAIN = re.compile(rf"(?<![A-Za-z])({_PLACE}(?:\s*[-–—‑]\s*{_PLACE}){{1,6}})(?![A-Za-z])")
# "from Varanasi via Patna to Siliguri", "between Delhi and Varanasi"
VIA = re.compile(rf"\bfrom ({_PLACE}) via ({_PLACE}) to ({_PLACE})\b|\bbetween ({_PLACE}) and ({_PLACE})\b")

SEVEN = r"(?:seven|7)\s*(?:\(\s*7\s*\)\s*)?(?:new\s+)?(?:High[- ‑]?Speed\s+Rail|high[- ‑]?speed rail|HSR)"
CUES: list[tuple[str, re.Pattern, list[tuple[str, str, str | None]]]] = [
    ("announced", re.compile(rf"(?:announced (?:the )?development of|will develop|announcement of|introduction of)"
                             rf"[^.]{{0,60}}?{SEVEN}|{SEVEN}[^.]{{0,60}}?(?:have been identified|as .?growth connectors)",
                             re.I), [("announced", "done", None)]),
    ("survey_dpr", re.compile(r"(?:decided to undertake|undertaken the work for|assigned the work for)\s+(?:the\s+)?survey"
                              r"\s*(?:/|and)\s*(?:prepar\w+\s+(?:of\s+)?)?(?:the\s+)?Detailed Project Reports?"
                              r"|Survey and preparation of Detailed Project Report[^.]{0,120}?(?:has|have) been undertaken",
                              re.I), [("survey", "partial", None), ("dpr", "partial", None)]),
    ("dpr_assigned", re.compile(r"(?:assigned|entrusted)\s+(?:with\s+)?the (?:task|work) (?:of|for)\s+(?:the\s+)?"
                                r"(?:survey and\s+)?prepar\w+\s+(?:of\s+)?(?:the\s+)?Detailed Project Reports?"
                                r"|decided to prepare (?:the\s+)?Detailed Project Reports?", re.I),
     [("dpr", "partial", None)]),
    ("dpr_progress", re.compile(r"DPRs? (?:are|is) in different stages|preparation of DPRs? is still in progress|"
                                r"and the same is under progress", re.I), [("dpr", "partial", None)]),
    ("post_budget", re.compile(r"cost updation,?\s*alignment finali[sz]ation\s*(?:&|and)\s*land survey(?:\s+etc\.?)?[^.]{0,40}?"
                               r"(?:have been|has been)\s+taken up in Detailed Project Report", re.I),
     [("dpr", "partial", None), ("survey", "partial", None)]),
    ("not_final", re.compile(r"can be firmed up only after DPR is finali[sz]ed", re.I),
     [("dpr", "partial", "not_finalised")]),
    ("route_open", re.compile(r"alignment\s*/\s*route for the corridors has yet not been finali[sz]ed", re.I),
     [("survey", "partial", "not_finalised")]),
    ("none_sanctioned", re.compile(r"None of the above[^.]{0,60}?(?:is|has been|have been) sanctioned", re.I),
     [("sanction", "not_yet", "none_sanctioned")]),
    # said right after the list of corridors: the sanction decision is still to come
    ("sanction_pending", re.compile(r"decision to sanction any HSR Corridor\s*/\s*Project depends on[^.]{0,60}?outcome of DPR",
                                    re.I), [("sanction", "not_yet", "decision_pending")]),
]
_HSR_WORDS = re.compile(r"high[- ‑]?speed|\bHSR\b|bullet", re.I)
_NHSRCL = re.compile(r"National High[- ]Speed Rail Corporation|\bNHSRCL\b")
_COMBINED = re.compile(r"(?:span|spanning|covering)\s+(?:nearly|about|around|approximately)\s+([\d,]+)\s*(?:kilometres|km)"
                       r"[^.]{0,140}?(?:₹|Rs\.?|INR)\s*([\d.]+)\s*lakh crore", re.I)
_TENTATIVE_KM = re.compile(r"tentative length of the corridor is (?:about|around|approximately)\s+(\d{3,4})\s*km", re.I)
_LIDAR = re.compile(r"LiDAR[^.]{0,160}?survey[^.]{0,80}?(?:has already started|already started|commenced|has started)", re.I)


def canon(place: str) -> str:
    k = re.sub(r"[^a-z]", "", rc.ascii_fold(place or "").lower())
    return SYNONYMS.get(k, k)


def chain_tokens(chain: str) -> list[str]:
    return [canon(p) for p in re.split(r"\s*[-–—‑]\s*", chain) if p.strip()]


def corridor_flags(cfg: dict) -> list[dict]:
    """The configured corridors this module reads facts for (flagships with progress_sentences = false)."""
    out = []
    for f in cfg.get("flagship", []):
        if not f["key"].startswith("hsr:") or f.get("progress_sentences", True):
            continue
        st = f.get("stations") or f.get("endpoints") or []
        out.append({**f, "_ends": {canon(st[0]), canon(st[-1])} if len(st) >= 2 else set(),
                    "_also": {tuple(chain_tokens(a)): a for a in f.get("also_listed_as", [])}})
    return out


def match_chain(tokens: list[str], flags: list[dict]) -> list[tuple[dict, str | None]]:
    """[(corridor, part_of)] a list item's place chain belongs to."""
    if len(tokens) < 2:
        return []
    out = []
    t = tuple(tokens)
    for f in flags:
        if {tokens[0], tokens[-1]} == f["_ends"]:
            out.append((f, None))
        elif t in f["_also"] or tuple(reversed(t)) in f["_also"]:
            out.append((f, f["_also"].get(t) or f["_also"].get(tuple(reversed(t)))))
    return out


def answer_text(doc: dict) -> str:
    """The government's words: a Lok Sabha document from its ANSWER on; one line, whitespace collapsed."""
    body = doc.get("body") or ""
    if doc.get("source") == "rail_sansad":
        m = re.search(r"(?m)(?:^|\s)ANSWER\b", body)
        if m:
            body = body[m.end():]
    return " ".join(body.split())


def sentence_at(text: str, pos: int, width: int = 300) -> str:
    """The sentence around `pos` (from the previous full stop / list marker), at most `width` characters."""
    a = max(text.rfind(". ", 0, pos), text.rfind(": ", 0, pos), text.rfind("*", 0, pos))
    a = 0 if a < 0 else a + 2
    if pos - a > width:
        a = pos - width // 3
    return text[a:a + width].strip()


def mentions(text: str, flags: list[dict]) -> list[tuple[int, int, dict, str | None]]:
    """(start, end, corridor, part_of) for every place chain / 'from A via B to C' / 'between A and B' in the text."""
    out = []
    for m in CHAIN.finditer(text):
        for f, part in match_chain(chain_tokens(m.group(1)), flags):
            out.append((m.start(), m.end(), f, part))
    for m in VIA.finditer(text):
        toks = [canon(g) for g in m.groups() if g]
        for f, part in match_chain(toks, flags):
            out.append((m.start(), m.end(), f, part))
    return sorted(out, key=lambda x: x[0])


def clusters(ms: list[tuple[int, int, dict, str | None]], gap: int = 260) -> list[dict]:
    """Groups of corridor mentions close together (a list): {start, end, items: {key: (corridor, part_of)}}."""
    out: list[dict] = []
    for s, e, f, part in ms:
        if out and s - out[-1]["end"] <= gap:
            c = out[-1]
            c["end"] = max(c["end"], e)
        else:
            c = {"start": s, "end": e, "items": {}}
            out.append(c)
        c["items"].setdefault(f["key"], (f, part))
    return out


def _nearest(cls: list[dict], pos: int, end: int, reach: int = 1600) -> dict | None:
    best, bd = None, None
    for c in cls:
        d = c["start"] - end if c["start"] >= end else (pos - c["end"] if c["end"] <= pos else 0)
        if d <= reach and (bd is None or d < bd):
            best, bd = c, d
    return best


def observations(conn, cfg: dict) -> list[dict]:
    from .rail_registry import _docs, _fact, _obs
    flags = corridor_flags(cfg)
    if not flags:
        return []
    out: list[dict] = []
    docs = [d for d in _docs(conn, "rail_pib") + _docs(conn, "rail_sansad")
            if re.search(r"high[- ‑]?speed|bullet|HSR", f"{d['title'] or ''} {d['body'] or ''}", re.I)]
    for d in docs:
        text = answer_text(d)
        ms = mentions(text, flags)
        if not ms:
            continue
        cls = clusters(ms)
        lists = [c for c in cls if len(c["items"]) >= 2]
        per: dict[str, dict] = {}

        def obs_for(f: dict) -> dict:
            if f["key"] not in per:
                per[f["key"]] = _obs(d["source"], d, name=f["name"], kind="high_speed", flagship=f["key"])
            return per[f["key"]]

        for cue, rx, steps in CUES:
            for m in rx.finditer(text):
                sent = sentence_at(text, m.start())
                own = [x for x in ms if m.start() - 40 <= x[0] <= m.end() + 120 and len(lists) == 0]
                target = _nearest(lists, m.start(), m.end()) if lists else None
                items = target["items"].values() if target else [(x[2], x[3]) for x in own]
                if cue in ("survey_dpr", "dpr_assigned") and (
                        not _HSR_WORDS.search(text[m.start():m.end() + 250])
                        or re.search(r"\bDFCs?\b|freight corridor", text[m.start():m.end() + 120], re.I)):
                    continue
                if cue == "announced" and not re.search(r"Budget\s*2026|2026[-–]27", text, re.I) \
                        and (d.get("published_at") or "") < "2026-02-01":
                    continue
                for f, part in items:
                    if cue == "announced" and f.get("announced_in") != "budget-2026":
                        continue
                    o = obs_for(f)
                    for step, state, note in steps:
                        val = {"step": step, "state": state}
                        if note:
                            val["note"] = note
                        if part:
                            val["part_of"] = part
                        _fact(o, "ms", val, quote=sent, confidence=0.9, data={"cue": cue})
                    if cue in ("dpr_assigned", "survey_dpr") and f.get("dpr_agency") and _NHSRCL.search(
                            text[m.start():m.end() + 900]):
                        _fact(o, "dpr_agency", "NHSRCL", quote=sent, confidence=0.9)
        # one corridor's own document (the Delhi–Varanasi LiDAR release)
        single = {x[2]["key"]: x[2] for x in ms if x[3] is None}
        title_hits = [f for f in single.values() if any(x[2] is f and x[0] < 400 for x in ms)]
        if len(single) == 1 and title_hits:
            f = title_hits[0]
            m = _LIDAR.search(text)
            if m:
                o = obs_for(f)
                _fact(o, "ms", {"step": "survey", "state": "partial", "note": "lidar"}, quote=sentence_at(text, m.start()))
            m = re.search(r"(?:NHSRCL|National High Speed Rail Corporation Limited) has been entrusted with the work for "
                          r"preparing Detailed Project Report", text)
            if m:
                o = obs_for(f)
                _fact(o, "ms", {"step": "dpr", "state": "partial"}, quote=sentence_at(text, m.start()))
                _fact(o, "dpr_agency", "NHSRCL", quote=sentence_at(text, m.start()))
            m = _TENTATIVE_KM.search(text)
            if m:
                o = obs_for(f)
                _fact(o, "length_km", float(m.group(1)), quote=m.group(0), confidence=0.6, data={"tentative": True})
        # a combined length / investment for the announced corridors together
        m = _COMBINED.search(text)
        if m and lists:
            target = _nearest(lists, m.start(), m.end(), reach=4000)
            if target and len(target["items"]) >= 3:
                sent = sentence_at(text, m.start())
                words = {"five": 5, "six": 6, "seven": 7, "eight": 8}
                w = re.search(r"\b(five|six|seven|eight)\b(?=[^.]{0,30}(?:corridors|high[- ]speed))", sent, re.I)
                n = words[w.group(1).lower()] if w else len([1 for f, part in target["items"].values() if not part])
                for f, part in target["items"].values():
                    if part or f.get("announced_in") != "budget-2026":
                        continue
                    _fact(obs_for(f), "combined_estimate",
                          {"km": float(m.group(1).replace(",", "")), "cost_cr": float(m.group(2)) * 1e5, "n": n},
                          quote=sentence_at(text, m.start()), scope="combined", confidence=0.9)
        for o in per.values():
            if o["facts"]:
                out.append(o)
    return out


def status_of(facts: list[dict]) -> tuple[str, dict] | None:
    """('dpr' | 'announced', the fact behind it) for a corridor with no sanction, from its `ms` facts."""
    ms = [f for f in facts if f["field"] == "ms" and isinstance(f.get("value"), dict)]
    if any(f["value"].get("step") == "sanction" and f["value"].get("state") == "done" for f in ms):
        return None
    dpr = [f for f in ms if f["value"].get("step") in ("dpr", "survey") and f["value"].get("state") == "partial"]
    if dpr:
        return "dpr", max(dpr, key=lambda f: (f.get("as_of") or "", f["value"].get("step") == "dpr"))
    ann = [f for f in ms if f["value"].get("step") == "announced"]
    if ann:
        return "announced", min(ann, key=lambda f: f.get("as_of") or "9999")
    return None
