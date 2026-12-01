"""Rule-based event extraction from unstructured documents (PIB, Parliament, news, NHAI).

Works on its own; the optional LLM step (llm.py) can add/replace these events.
"""

from __future__ import annotations

import re

from .config import ProjectConfig, primary_re, secondary_re
from .dates import day, find_dates

STAGES = [
    ("concept_dpr", "Concept / DPR"),
    ("sanction", "Sanction / approval"),
    ("land_clearances", "Land acquisition & clearances"),
    ("tender", "Tender (NIT, corrigenda, extensions)"),
    ("award", "Award / LoA"),
    ("concession", "Concession / appointed date"),
    ("construction", "Construction progress"),
    ("completion", "Completion / COD"),
]
STAGE_INDEX = {k: i for i, (k, _) in enumerate(STAGES)}
STAGE_LABEL = dict(STAGES)

# Ordered by specificity: the first rule that matches a sentence wins.
STAGE_RULES: list[tuple[str, re.Pattern]] = [
    # "not yet awarded" phrasing is pre-award status, not an award
    ("tender", re.compile(r"balance for award|to be awarded|yet to be awarded|not (?:yet )?(?:been )?awarded", re.I)),
    ("completion", re.compile(r"inaugurat|dedicated to the nation|opened (?:to|for) traffic|commercial operation date|"
                              r"\bcod\b|project (?:has been|was|is) completed|completion certificate", re.I)),
    ("award", re.compile(r"letter of award|\bloa\b|\bawarded\b|bagged|wins? (?:the )?(?:contract|order|project)|"
                         r"lowest bidder|\bl-?1\b|selected (?:as )?(?:the )?(?:concessionaire|preferred bidder)|"
                         r"award(?:ing)? of (?:the )?(?:work|contract)", re.I)),
    ("concession", re.compile(r"concession agreement|appointed date|financial closure|signed (?:the )?agreement", re.I)),
    ("construction", re.compile(r"foundation stone|construction (?:work )?(?:has )?(?:started|begun|commenced|underway|in progress)|"
                                r"physical progress|\d+(?:\.\d+)?\s*%\s*(?:complete|progress|work)|works? (?:is|are) in progress|"
                                r"under construction|under implementation|work (?:started|commenced)", re.I)),
    ("land_clearances", re.compile(r"trees? (?:axed|felled|cut|felling|chopped)|tree felling|land acquisition|acqui(?:re|ring|red|sition of) (?:the )?lands?|\b3\s?a\b|\b3\s?d\b|\b3\s?g\b|"
                                   r"compensation|land ?(?:losers|owners)|farmers? (?:refuse|protest|oppose|demand)|"
                                   r"give up (?:their )?lands?|forest clearance|environment(?:al)? clearance|utility shifting|bhoomi", re.I)),
    ("sanction", re.compile(r"cabinet (?:committee .{0,40})?approv|\bccea\b|sanction(?:ed|s)?\b|in-?principle approval|"
                            r"accorded (?:approval|sanction)|annual plan", re.I)),
    ("tender", re.compile(r"invit(?:es|ed|ing) (?:bids|tenders)|\btenders?\b|\bbids?\b|\brfp\b|\bnit\b|pre-?bid|bid (?:due|submission)|"
                          r"re-?tender|bidding stage|under bidding|bid stage", re.I)),
    ("sanction", re.compile(r"\bapprov(?:ed|al|es)\b|cleared by", re.I)),
    ("concept_dpr", re.compile(r"\bdpr\b|detailed project report|feasibility|alignment|proposal stage|at (?:the )?proposal|"
                               r"declar(?:ed|ation) .{0,40}national highway|new national highway|in-?principle declar|"
                               r"bharatmala|upgradation of", re.I)),
]

_PLANNED_CUE = re.compile(r"\b(?:by|target(?:ed)?|scheduled|likely|expected|to be (?:completed|awarded)|deadline|completion date|"
                          r"due (?:by|in)|within)\b", re.I)
_AMOUNT = re.compile(r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)\s*(crore|cr\b|lakh)", re.I)
_SENT_SPLIT = re.compile(r"(?<=[.!?;])\s+(?=[A-Z0-9(₹\"'])|\n+")


def classify_stage(text: str) -> str | None:
    for stage, pat in STAGE_RULES:
        if pat.search(text):
            return stage
    return None


def project_patterns(project: ProjectConfig) -> re.Pattern:
    nh = "|".join(re.escape(n) for n in project.nh_numbers)
    uniq = "|".join(re.escape(t) for t in project.unique_tokens) or "(?!x)x"
    prim = "|".join(project.primary_patterns) or "(?!x)x"
    return re.compile(rf"{prim}|(?:nh|national highway)[\s\-–()]*(?:no\.?\s*)?(?:{nh})\b|{uniq}", re.I)


def mentions_project(project: ProjectConfig, text: str) -> bool:
    """Sentence-level test: this project specifically, not just one of its towns.

    True for the unique length token, or the distinctive alias together with the other
    endpoint or the NH number (so 'Jagtial to Rayapatnam' or 'Karimnagar-Warangal' fail)."""
    if any(tok in text for tok in project.unique_tokens):
        return True
    if not primary_re(project).search(text):
        return False
    secondary = secondary_re(project).search(text)
    nh = "|".join(re.escape(n) for n in project.nh_numbers)
    nh_hit = re.search(rf"(?:nh|national highway)[\s\-–()]*(?:no\.?\s*)?(?:{nh})\b", text, re.I)
    return bool(secondary or nh_hit)


def line_windows(text: str, pat: re.Pattern, width: int = 4) -> list[str]:
    """For table-like text (PDF annexures): the matching line plus the next few lines."""
    lines = [" ".join(l.split()) for l in (text or "").splitlines()]
    lines = [l for l in lines if l]
    out = []
    for i, l in enumerate(lines):
        if pat.search(l):
            out.append(" ".join(lines[i:i + width]))
    return out


def sentences(text: str) -> list[str]:
    out = []
    for s in _SENT_SPLIT.split(text or ""):
        s = " ".join(s.split())
        if 12 <= len(s) <= 1200:
            out.append(s)
    return out


def amounts(text: str) -> list[str]:
    return [f"₹{m.group(1)} {m.group(2).lower().replace('cr', 'crore') if m.group(2).lower() == 'cr' else m.group(2).lower()}"
            for m in _AMOUNT.finditer(text or "")]


def extract_events(project: ProjectConfig, doc: dict) -> list[dict]:
    """doc: {id, source, kind, url, title, published_at, body}. Returns event dicts for emit_event."""
    pat = project_patterns(project)
    title = doc.get("title") or ""
    body = doc.get("body") or ""
    pub = day(doc.get("published_at"))
    kind = doc.get("kind") or "document"
    official = doc.get("source") in ("pib", "sansad", "nhai")
    date_kind = "actual" if doc.get("source") == "pib" else "reported"
    cands: list[tuple[str, str, float]] = []  # (stage, sentence, confidence)

    # body sentences first (they carry the evidence), then the title as a fallback per stage
    units = line_windows(body, pat) if kind == "parliament_question" else sentences(body)
    for s in units:
        if not mentions_project(project, s):
            continue
        st = classify_stage(s)
        if st:
            cands.append((st, s, 0.7 if official else 0.55))
    if mentions_project(project, title) or (cands and pat.search(title)):
        st = classify_stage(title)
        if st:
            cands.append((st, title, 0.7 if official else 0.6))

    if kind == "nhai_project_list":
        return _nhai_list_event(project, doc, pat)

    events: list[dict] = []
    seen_stage: set[str] = set()
    for stage, sent, conf in cands:
        if stage in seen_stage:
            continue
        seen_stage.add(stage)
        amt = amounts(sent)
        label = {
            "press_release": "PIB", "parliament_question": "Parliament answer", "news": "News",
            "nhai_project_list": "NHAI project list", "nhai_press_release": "NHAI press release",
        }.get(kind, kind)
        short = title if len(title) <= 160 else title[:157] + "…"
        events.append(dict(
            event_type=f"{kind}_{stage}", key=f"{project.slug}:{stage}", stage=stage, event_date=pub, date_kind=date_kind,
            title=f"{label}: {short}" + (f" [{', '.join(dict.fromkeys(amt))}]" if amt else ""),
            evidence=sent, confidence=conf, extractor="rule", data={"amounts": amt, "project_hint": project.slug},
        ))
        # explicit target dates in the same sentence -> planned events
        if _PLANNED_CUE.search(sent):
            for iso, s0, e0 in find_dates(sent):
                window = sent[max(0, s0 - 60):s0]
                if not _PLANNED_CUE.search(window):
                    continue
                if pub and iso[:7] < pub[:7]:
                    continue  # a past date is not a plan
                tgt_stage = "completion" if re.search(r"complet|commission|open", sent, re.I) else stage
                events.append(dict(
                    event_type=f"{kind}_planned_{tgt_stage}", key=f"{project.slug}:{tgt_stage}:{iso}", stage=tgt_stage,
                    event_date=iso, date_kind="planned",
                    title=f"Target date stated in {label.lower()}: {iso}", evidence=sent,
                    confidence=round(conf - 0.1, 2), extractor="rule", data={"stated_on": pub, "project_hint": project.slug},
                ))
    return events


_NHAI_FILE_STAGE = {"dpr_in_progress": "concept_dpr", "to_be_awarded": "tender", "ui": "construction",
                    "om": "completion", "target_in_cfy": "award"}


def _nhai_list_event(project: ProjectConfig, doc: dict, pat: re.Pattern) -> list[dict]:
    """One status event per NHAI project-list row (the list file says which stage)."""
    meta = doc.get("meta") or {}
    row = meta.get("row") or {}
    fname = meta.get("file") or ""
    name = f"{row.get('project_name') or doc.get('title') or ''} NH-{row.get('nh') or ''}"
    if not mentions_project(project, name):
        return []
    stage = _NHAI_FILE_STAGE.get(fname, "concept_dpr")
    pub = day(doc.get("published_at"))
    return [dict(
        event_type="nhai_project_list_status", key=f"{project.slug}:{fname}:{row.get('upc')}", stage=stage,
        event_date=pub, date_kind="reported",
        title=(f"NHAI project list '{fname.replace('_', ' ')}' (file last modified {pub or 'unknown'}): "
               f"{row.get('project_name')} — stage '{row.get('current_project_stage')}', {row.get('length')} km, "
               f"mode {row.get('mode')}, {row.get('program')}"),
        evidence=(doc.get("body") or "")[:600], confidence=0.6, extractor="rule",
        data={"project_hint": project.slug, "upc": row.get("upc"), "file": fname},
    )]
