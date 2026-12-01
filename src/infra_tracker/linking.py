"""Rule-based project linking.

score_text() turns alias hits, NH number, chainage overlap, state, agency and
infrastructure context into a 0..1 score with human-readable reasons.

  score >= ACCEPT   -> accepted (linked_by=rule)
  REVIEW <= score   -> review queue (needs a human or the optional LLM step)
  score < REVIEW    -> rejected, but still stored with reasons (never silently dropped)
Items with no alias/NH hit at all are not candidates and are not stored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .config import ProjectConfig, primary_re, secondary_re

ACCEPT = 0.60
REVIEW = 0.30

_INFRA = re.compile(
    r"four[\s-]?lan|4[\s-]?lan|two[\s-]?lan|2[\s-]?lan|widen|national highway|\bnh[\s\-–.]*\d|"
    r"\bnhai\b|\bmorth\b|highway|bypass|corridor|land acquisition|\bbids?\b|tender|\bdpr\b|gadkari|"
    r"road project|road works?|greenfield|brownfield|flyover|carriageway|\bbot\b|\bham\b|dbfot|epc|"
    r"chainage|toll|concession|foundation stone|bharatmala|road connectivity|road development",
    re.I,
)


_INCIDENT = re.compile(r"\b(?:accident|collision|collides?|crash|killed|dies|died|dead|injured|hurt|murder|"
                       r"robbery|theft|arrested|suicide|drown)", re.I)
_PROJECT_WORDS = re.compile(r"four[\s-]?lan|4[\s-]?lan|widen|expansion|tender|bids?\b|nhai|land acquisition|"
                            r"\bnh[\s\-–]*563|national highway 563|bypass road|highway project|upgrad", re.I)


@dataclass
class Score:
    score: float
    reasons: list[str] = field(default_factory=list)
    hits: dict[str, bool] = field(default_factory=dict)

    @property
    def status(self) -> str:
        if self.score >= ACCEPT:
            return "accepted"
        if self.score >= REVIEW:
            return "review"
        return "rejected"

    @property
    def is_candidate(self) -> bool:
        return any(self.hits.get(k) for k in ("primary", "secondary", "nh", "unique"))


def _alias_patterns(project: ProjectConfig) -> tuple[re.Pattern, re.Pattern]:
    return primary_re(project), secondary_re(project)


def _nh_pattern(numbers: list[str]) -> re.Pattern:
    alt = "|".join(re.escape(n) for n in numbers)
    return re.compile(rf"(?:\bnh|national\s+highway)(?:[\s\-–.]*(?:no\.?|number))?[\s\-–.]*(?:{alt})\b", re.I)


_RANGE_RES = [
    # "Ch.0.000 ... to ... Ch.58.866", "km 90.500 to km 170.400", "km 90/500 to 170/400"
    re.compile(r"(?:ch(?:ainage)?\.?|km)\s*[:.]?\s*(\d{1,3}(?:[./]\d{1,3})?)\s*(?:km)?[^0-9]{1,80}?(?:to|-|–)\s*"
               r"(?:design\s*)?(?:ch(?:ainage)?\.?|km)?\s*[:.]?\s*(\d{1,3}(?:[./]\d{1,3})?)", re.I),
]


def _num(s: str) -> float:
    return float(s.replace("/", "."))


def chainage_ranges(text: str) -> list[tuple[float, float]]:
    out = []
    for pat in _RANGE_RES:
        for m in pat.finditer(text):
            try:
                a, b = _num(m.group(1)), _num(m.group(2))
            except ValueError:
                continue
            if a != b:
                out.append((min(a, b), max(a, b)))
    return out


def _overlap(r: tuple[float, float], target: tuple[float, float]) -> float:
    lo, hi = max(r[0], target[0]), min(r[1], target[1])
    if hi <= lo:
        return 0.0
    return (hi - lo) / max(target[1] - target[0], 1e-9)


def score_text(project: ProjectConfig, text: str, *, agency_hint: str = "", ref_no: str = "") -> Score:
    t = " ".join((text or "").split())
    prim_pat, sec_pat = _alias_patterns(project)
    reasons: list[str] = []
    hits: dict[str, bool] = {}
    s = 0.0

    hits["primary"] = bool(prim_pat.search(t))
    hits["secondary"] = bool(sec_pat.search(t))
    hits["nh"] = bool(_nh_pattern(project.nh_numbers).search(t))
    hits["old_nh"] = bool(project.old_nh_numbers and _nh_pattern(project.old_nh_numbers).search(t))
    hits["unique"] = any(tok in t for tok in project.unique_tokens)
    hits["state"] = project.state.lower() in t.lower()
    hits["infra"] = bool(_INFRA.search(t))
    hits["agency"] = bool(re.search(rf"\b{re.escape(project.agency)}\b", t + " " + agency_hint, re.I)) or bool(
        re.search(r"\bmorth\b|ministry of road transport", t, re.I))
    hits["ref"] = any(ref_no.upper().startswith(p.upper()) or p.upper() in t.upper() for p in project.ref_prefixes) if (ref_no or t) else False

    if hits["primary"]:
        s += 0.35; reasons.append("distinctive alias: " + prim_pat.search(t).group(0))
    if hits["secondary"]:
        s += 0.15; reasons.append("other endpoint: " + sec_pat.search(t).group(0))
    if hits["primary"] and hits["secondary"]:
        s += 0.15; reasons.append("both section endpoints named")
    if hits["nh"]:
        s += 0.20; reasons.append(f"NH-{'/'.join(project.nh_numbers)} named")
    elif hits["old_nh"] and (hits["primary"] or hits["secondary"]):
        s += 0.05; reasons.append(f"old NH-{'/'.join(project.old_nh_numbers)} named")

    chain_hit = False
    if hits["unique"]:
        chain_hit = True; reasons.append("unique token quoted: " + next(tok for tok in project.unique_tokens if tok in t))
    elif hits["primary"] or hits["secondary"] or hits["nh"]:
        # only look at chainages near a mention of this project (long PDFs list many projects)
        near = []
        for m in prim_pat.finditer(t):
            near.append(t[max(0, m.start() - 250): m.end() + 350])
        if not near and len(t) < 1500:
            near = [t]
        for r in (rng for chunk in near for rng in chainage_ranges(chunk)):
            for target in (project.chainage_design, project.chainage_existing):
                if target and _overlap(r, target) >= 0.5:
                    chain_hit = True
            if chain_hit:
                reasons.append(f"chainage {r[0]}–{r[1]} overlaps project"); break
    hits["chainage"] = chain_hit
    if chain_hit:
        s += 0.20
    if hits["state"]:
        s += 0.05; reasons.append(f"state: {project.state}")
    if hits["agency"]:
        s += 0.05; reasons.append(f"agency: {project.agency}/MoRTH")
    if hits["ref"]:
        s += 0.05; reasons.append("ref prefix " + "/".join(project.ref_prefixes))
    if hits["infra"]:
        s += 0.05

    conflicts = [c for c in project.conflict_terms if re.search(rf"\b{re.escape(c)}\b", t, re.I)]
    if conflicts and not hits["primary"]:
        s -= 0.25; reasons.append("names sibling-section endpoint(s) without the distinctive alias: " + ", ".join(conflicts))
    elif conflicts:
        reasons.append("also names " + ", ".join(conflicts))

    if not hits["infra"] and s > 0.25:
        s = 0.25; reasons.append("no road/infrastructure context: capped")

    # Accident/crime reports name places and roads but are not about the project.
    head = t[:200]
    if _INCIDENT.search(head) and not _PROJECT_WORDS.search(head) and s > 0.45:
        s = 0.45; reasons.append("incident report (accident/crime) without project words in headline: capped to review")

    return Score(max(0.0, min(1.0, round(s, 3))), reasons, hits)
