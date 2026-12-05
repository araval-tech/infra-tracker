"""Metro / RRTS catalogue (config/metro.toml): systems, sanctioned projects, lines, matching.

The catalogue is identity only (which lines exist, what they belong to, how documents name them). Facts come from
sources and live in `metro_facts` (see metro_store). Matching works on a normalised name (`norm_name`):
lower case, punctuation as spaces, roman numerals after "phase" as digits, "phase 2 a" -> "phase 2a".
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .. import config

METRO_FILE = Path(os.environ.get("TRACKER_METRO_FILE", config.REPO_ROOT / "config" / "metro.toml"))
KINDS = ("metro", "rrts")


@dataclass
class System:
    key: str
    name: str
    city: str
    state: str
    corp: str
    corp_long: str = ""
    kind: str = "metro"
    names: list[str] = field(default_factory=list)
    osm_networks: list[str] = field(default_factory=list)
    osm_bbox: list[float] = field(default_factory=list)  # [min lon, min lat, max lon, max lat]: see metro_osm
    wikipedia: str = ""
    news: list[str] = field(default_factory=list)


@dataclass
class Project:
    key: str
    system: str
    name: str
    match: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    # the project builds a part of a running line (an extension): its cost, sanction and progress are that part's,
    # shown as the project's, never as the whole line's (metro_registry.resolve_line)
    part: bool = False


@dataclass
class Line:
    id: str
    system: str
    name: str
    termini: list[str] = field(default_factory=list)
    parent: str | None = None
    projects: list[str] = field(default_factory=list)
    osm: list[str] = field(default_factory=list)
    osm_ids: list[int] = field(default_factory=list)
    osm_names: list[str] = field(default_factory=list)  # exact names of OSM ways under construction (inside osm_bbox)
    aliases: list[str] = field(default_factory=list)
    # stations of the line as official tables of commissioned stretches write them ('Baiyappanahalli to M.G. Road'):
    # used only to place a stretch whose BOTH ends are on this line (section_lines), never to match a document
    stations: list[str] = field(default_factory=list)
    only_if_sanctioned: bool = False
    kind: str | None = None
    corp: str | None = None  # when a line is built by another body than its system's usual one
    corp_long: str | None = None

    def kind_of(self, cat: "Catalogue") -> str:
        return self.kind or cat.systems[self.system].kind

    def registry_id(self, cat: "Catalogue") -> str:
        return f"{self.kind_of(cat)}:{self.id}"

    def public_id(self, cat: "Catalogue") -> str:
        return re.sub(r"[^a-z0-9]+", "-", f"{self.kind_of(cat)}-{self.id}".lower()).strip("-")


@dataclass
class Catalogue:
    systems: dict[str, System]
    projects: dict[str, Project]
    lines: dict[str, Line]
    corp_pages: list[dict]
    tender_orgs: list[dict]
    tender_hints: list[dict]
    meta: dict

    # -- lookups ---------------------------------------------------------------
    def lines_of_project(self, key: str) -> list[Line]:
        p = self.projects.get(key)
        return [self.lines[i] for i in (p.lines if p else []) if i in self.lines]

    def projects_of_line(self, line_id: str) -> list[Project]:
        return [p for p in self.projects.values() if line_id in p.lines]

    def system_of(self, line_or_project) -> System:
        return self.systems[line_or_project.system]

    def subject(self, sid: str):
        """A line or a project by id ('line:<id>' / 'project:<key>' or a bare id)."""
        kind, _, key = sid.partition(":") if ":" in sid else ("", "", sid)
        if kind in ("", "line") and key in self.lines:
            return self.lines[key]
        if kind in ("", "project") and key in self.projects:
            return self.projects[key]
        return None

    def systems_in_text(self, text: str) -> list[str]:
        """System keys whose city / system names appear in the text (normalised)."""
        t = f" {norm_name(text)} "
        out = []
        for s in self.systems.values():
            pats = [norm_name(s.name), norm_name(s.city.split(" and ")[0])] + [norm_name(n) for n in s.names]
            if any(p and re.search(rf"(?<![a-z0-9]){re.escape(p.strip())}(?![a-z0-9])", t) for p in pats):
                out.append(s.key)
        return out


def _validate(cat: Catalogue) -> list[str]:
    errs = []
    for l in cat.lines.values():
        if l.system not in cat.systems:
            errs.append(f"line {l.id}: unknown system {l.system}")
        for p in l.projects:
            if p not in cat.projects:
                errs.append(f"line {l.id}: unknown project {p}")
            elif l.id not in cat.projects[p].lines:
                errs.append(f"line {l.id}: project {p} does not list it")
        if l.parent and l.parent not in cat.lines:
            errs.append(f"line {l.id}: unknown parent {l.parent}")
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", l.id):
            errs.append(f"line {l.id}: id is not URL-safe")
        for a in [*l.aliases, *l.stations]:
            try:
                re.compile(a)
            except re.error as exc:
                errs.append(f"line {l.id}: bad alias {a!r}: {exc}")
    for p in cat.projects.values():
        if p.system not in cat.systems:
            errs.append(f"project {p.key}: unknown system {p.system}")
        for lid in p.lines:
            if lid not in cat.lines:
                errs.append(f"project {p.key}: unknown line {lid}")
        for m in p.match:
            try:
                re.compile(m)
            except re.error as exc:
                errs.append(f"project {p.key}: bad pattern {m!r}: {exc}")
    for s in cat.systems.values():
        if s.kind not in KINDS:
            errs.append(f"system {s.key}: kind {s.kind!r} not in {KINDS}")
        if s.osm_bbox and not (len(s.osm_bbox) == 4 and s.osm_bbox[0] < s.osm_bbox[2] and s.osm_bbox[1] < s.osm_bbox[3]):
            errs.append(f"system {s.key}: osm_bbox must be [min lon, min lat, max lon, max lat]")
    for l in cat.lines.values():
        if l.osm_names and l.system in cat.systems and not cat.systems[l.system].osm_bbox:
            errs.append(f"line {l.id}: osm_names needs an osm_bbox on system {l.system}")
    return errs


def load(path: Path | None = None) -> Catalogue:
    path = path or METRO_FILE
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    systems = {s["key"]: System(**s) for s in raw.get("system", [])}
    projects = {p["key"]: Project(**p) for p in raw.get("project", [])}
    lines = {}
    for l in raw.get("line", []):
        l = dict(l)
        l["osm_ids"] = [int(x) for x in l.get("osm_ids", [])]
        lines[l["id"]] = Line(**l)
    # a line lists its projects; a project lists its lines: keep both directions in step
    for p in projects.values():
        for lid in p.lines:
            if lid in lines and p.key not in lines[lid].projects:
                lines[lid].projects.append(p.key)
    cat = Catalogue(systems, projects, lines, raw.get("corp_page", []), raw.get("tender_org", []),
                    raw.get("tender_hint", []), raw.get("meta", {}))
    errs = _validate(cat)
    if errs:
        raise ValueError("config/metro.toml: " + "; ".join(errs[:10]))
    return cat


@lru_cache(maxsize=2)
def cached(path: str | None = None) -> Catalogue:
    return load(Path(path) if path else None)


# ---------------------------------------------------------------------------
# names
# ---------------------------------------------------------------------------

_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6"}


def norm_name(s: str | None) -> str:
    """'Bangalore Metro Rail Project Phase-2A & 2B' -> 'bangalore metro rail project phase 2a 2b'."""
    t = (s or "").lower()
    t = t.replace("’", "'").replace("‘", "'")
    t = re.sub(r"[–—\-_/&,().:;'\"“”\[\]{}+|]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\b(phase|line|corridor) (i{1,3}|iv|v|vi)\b", lambda m: m.group(1) + " " + _ROMAN[m.group(2)], t)
    t = re.sub(r"\bphase (\d) ([a-d])\b", r"phase \1\2", t)
    t = re.sub(r"\bphase (\d)([a-d]) (?:and )?(\d)([a-d])\b", r"phase \1\2 \3\4", t)
    t = re.sub(r"\bphase (\d)\s*\(?\s*([a-d])\s*\)?(?=\s|$)", r"phase \1\2", t)
    return t


def _specificity(pattern: str, m: re.Match) -> float:
    """More literal text in the pattern = more specific; among equals, the tighter match wins."""
    lit = re.sub(r"\(\?[!=<][^)]*\)", "", pattern)          # drop lookarounds
    lit = re.sub(r"\\[a-zA-Z]|[^a-z0-9 ]", "", lit)        # drop escapes and regex syntax
    return len(lit.replace(" ", "")) * 10 - len(m.group(0)) / 100


def _scores(cat: Catalogue, name: str, systems: list[str] | None) -> list[tuple[float, str]]:
    t = norm_name(name)
    out = []
    for p in cat.projects.values():
        if systems and p.system not in systems:
            continue
        best = None
        for pat in p.match:
            m = re.search(pat, t)
            if m:
                sc = _specificity(pat, m)
                best = sc if best is None else max(best, sc)
        if best is not None:
            out.append((best, p.key))
    out.sort(reverse=True)
    return out


def match_projects(cat: Catalogue, name: str, systems: list[str] | None = None) -> list[str]:
    """Project keys whose patterns match a name as written (most specific first). [] = no match."""
    return [k for _, k in _scores(cat, name, systems)]


def best_project(cat: Catalogue, name: str, systems: list[str] | None = None) -> str | None:
    """The single project a name refers to, or None when nothing (or more than one equally well) matches."""
    scored = _scores(cat, name, systems)
    if not scored:
        return None
    if len(scored) > 1 and abs(scored[0][0] - scored[1][0]) < 1e-9:
        return None
    return scored[0][1]


def line_mentioned(cat: Catalogue, line_id: str, text: str) -> bool:
    """Does the text name this line (an alias, its name, or both termini)?"""
    l = cat.lines.get(line_id)
    if l is None:
        return False
    t = norm_name(text)
    if any(re.search(a, t) for a in l.aliases):
        return True
    if norm_name(l.name) and norm_name(l.name) in t:
        return True
    terms = [norm_name(x.split("(")[0]) for x in l.termini if x and x != "several"]
    return len(terms) == 2 and all(x and x in t for x in terms)


def place_on_line(line: Line, place: str) -> bool:
    """Is the place an end, a listed station or an alias of the line?"""
    t = norm_name(place)
    if any(re.search(a, t) for a in [*line.stations, *line.aliases]):
        return True
    return any(x and x in t for x in (norm_name(e.split("(")[0]) for e in line.termini if e and e != "several"))


def section_lines(cat: Catalogue, a: str, b: str, systems: list[str] | None = None) -> list[Line]:
    """The lines a stretch 'A to B' lies on: both of its ends are places of the line."""
    return [l for l in cat.lines.values() if (not systems or l.system in systems)
            and place_on_line(l, a) and place_on_line(l, b)]


def project_mentioned(cat: Catalogue, key: str, text: str) -> bool:
    p = cat.projects.get(key)
    if p is None:
        return False
    t = norm_name(text)
    return any(re.search(pat, t) for pat in p.match) or norm_name(p.name) in t


def subject_mentioned(cat: Catalogue, subject_id: str, text: str) -> bool:
    kind, _, key = subject_id.partition(":")
    if kind == "line":
        return line_mentioned(cat, key, text)
    if kind == "project":
        return project_mentioned(cat, key, text)
    return False


# ---------------------------------------------------------------------------
# tenders: portal organisation -> system / line (used through the TENDERS linking hook)
# ---------------------------------------------------------------------------

def tender_target(cat: Catalogue, portal: str, org: str, title: str) -> dict | None:
    """{system, line (or None)} for a tender from `portal` (cppp | gepnic:<host>) of organisation `org`.
    None when the organisation is not a metro / RRTS body (or its title filter does not match)."""
    for rule in cat.tender_orgs:
        rp = rule.get("portal", "")
        if rp != portal and not (rp.startswith("gepnic:") and portal == "gepnic"):
            continue
        if not re.search(rule["org"], org or ""):
            continue
        if rule.get("title") and not re.search(rule["title"], title or ""):
            continue
        system = rule["system"]
        for word, sk in (rule.get("title_systems") or {}).items():
            if re.search(rf"(?i)\b{re.escape(word)}", title or ""):
                system = sk
                break
        line = None
        for h in cat.tender_hints:
            if h["system"] == system and re.search(h["pattern"], title or ""):
                line = h["line"]
                break
        if line is None:  # a system with one line: the tender is about it
            sys_lines = [l.id for l in cat.lines.values() if l.system == system and not l.only_if_sanctioned]
            if len(sys_lines) == 1:
                line = sys_lines[0]
        return {"system": system, "line": line}
    return None
