"""Corridors: parent projects that roll up NHAI / MoRTH / NHIDCL packages (`tracker enrich corridors`).

Grouping, most specific last:

1. NHAI corridor code. An NHAI UPC is N/<programme 2 digits><corridor 3 digits>/<package>/<state>; every package of
   one corridor code carries the same NHAI corridor name (`concession`, e.g. "Ahmedabad - Dholera EXP" for N/01008).
   A code with two or more packages is a corridor; the programme digits give its kind (01 expressway, 02 national
   corridor, 04 economic corridor, ...; NHAI's `phase` field names it).
2. Overrides in config/corridors.toml: rename a code corridor (id, name, aliases), merge codes, add / drop packages,
   or define a section of a corridor (a child: `parent` + regexes on package names), e.g. the Vadodara–Mumbai
   Expressway inside the Delhi–Mumbai Expressway code.
3. Name stems inside a corridor: packages whose names share a stem once package markers (Pkg / Package / Section /
   Phase + Roman or Arabic numbers, any hyphen / spacing), km ranges, bracketed text and work words are removed
   ("Sangariya (near Chautala)-Rasisar (near Bikaner) (Phase-I) (AJ/SR-Package-3)" -> "sangariya rasisar") form a
   section (child corridor) when there are 3+ of them, or 2+ with distinct package numbers. A package whose name says
   which sub-project it is numbered in ("(Pkg I of Boregaon Buzurg to Muktainagar)", "[Indore - Edlabad Pkg IV]") is
   grouped by that sub-project when another package of the corridor names it too.
4. MoRTH / NHIDCL (no corridor code): packages of one agency, state and NH sharing a stem, where the names carry
   package markers or km ranges.

Each corridor carries per-package rows (label, number, km range, role), a status rollup, length and cost summed only
over works packages with the same basis (NHAI total capital cost), the earliest / latest scheduled completion, and
the union of the packages' geometry. Packages without NHAI geometry can get an approximate route (corridor_routes):
interpolated along the corridor by km chainage between neighbouring packages that have geometry, else a straight
line between the two end places named in the package (GeoNames). Approximate routes are always flagged.

Tender linking: `tender_targets(engine)` is a provider for tender_link (config/portals.toml [linking] providers ->
linker `corridors`); `link_packages(engine)` refines corridor-level links to the package whose km range or end places
the tender names (linker `corridor_packages`), and links balance-work / re-tender tenders of terminated packages.
"""

from __future__ import annotations

import json
import math
import re
import tomllib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from sqlalchemy import select

from . import config, db, plain
from . import nh as NH
from .dates import to_date

CONFIG_FILE = config.REPO_ROOT / "config" / "corridors.toml"
ID_PREFIX = "corridor-"

KIND_BY_PROGRAMME = {"01": "expressway", "02": "national_corridor", "03": "national_corridor_efficiency",
                     "04": "economic_corridor", "05": "inter_corridor", "06": "feeder_route", "07": "connectivity",
                     "08": "other_economic_corridor", "09": "standalone", "10": "expressway", "11": "economic_corridor"}
KIND_SUFFIX = {"national_corridor": "National Corridor", "national_corridor_efficiency": "National Corridor",
               "economic_corridor": "Economic Corridor", "inter_corridor": "Inter-Corridor Route",
               "feeder_route": "Feeder Route", "connectivity": "connectivity roads"}
ABBREV = {r"\bEXP\b": "Expressway", r"\bKkumari\b": "Kanyakumari", r"\bAmd\b": "Ahmedabad", r"\bInd\b": "Indore",
          r"\bHyd\b": "Hyderabad", r"\bVijaywada\b": "Vijayawada", r"\bMuzzafarpur\b": "Muzaffarpur",
          r"\bMuzzafarnagar\b": "Muzaffarnagar", r"\bRourkee\b": "Roorkee", r"\bRaebareilly\b": "Raebareli",
          r"\bKadappa\b": "Kadapa", r"\bVishakhapatnam\b": "Visakhapatnam"}

_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


def roman_to_int(s: str) -> int | None:
    s = (s or "").upper()
    if not s or not re.fullmatch(r"[IVXLC]+", s):
        return None
    total, prev = 0, 0
    for ch in reversed(s):
        v = _ROMAN[ch]
        total = total - v if v < prev else total + v
        prev = max(prev, v)
    return total if 0 < total < 200 else None


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


# ---------------------------------------------------------------------------
# package names
# ---------------------------------------------------------------------------

_PKG = re.compile(r"(?<![A-Za-z])(?:pkg|package|pack|contract\s+package|pkg\.)\s*(?:no\.?)?\s*[-–:#.]?\s*"
                  r"([IVXLC]{1,6}[AB]?|\d{1,3}[A-Z]?)(?![A-Za-z0-9])", re.I)
_SEC = re.compile(r"(?<![A-Za-z])(?:section|sec)\s*[-–:#.]?\s*([IVX]{1,5}|\d{1,2})(?![A-Za-z0-9])\)?", re.I)
_PHASE = re.compile(r"(?<![A-Za-z])phase\s*[-–:]?\s*([IVX]{1,4}[AB]?|\d[AB]?)(?![A-Za-z0-9])", re.I)
_NUM = r"(-?\s*\d{1,4}(?:[.+/]\d{1,3})?)"
_KM_RANGE = re.compile(r"(?:(?:design|existing)\s+)?(?:km|ch(?:ainage)?)\.?\s*[:.]?\s*(?:\(\s*-\s*\)\s*)?" + _NUM +
                       r"\s*(?:km)?\s*(?:\([^)]{0,40}\)\s*)?(?:to|-|–|upto)\s*(?:(?:design|existing)\s+)?(?:km|ch(?:ainage)?)?\.?"
                       r"\s*[:.]?\s*" + _NUM, re.I)
_KM_RANGE_PLACES = re.compile(r"(?:km|ch(?:ainage)?)\.?\s*" + _NUM + r"\s+(?:to|-|–)\s+(?:[A-Za-z]+\s+){1,3}(?:km|ch)\.?\s*" +
                              _NUM, re.I)  # "from Borivali KM 38.200 to Kirawali KM 45.200"
_SPUR = re.compile(r"\bspur\b", re.I)


def _km(s: str) -> float | None:
    s = s.replace(" ", "")
    neg = s.startswith("-")
    s = s.lstrip("-")
    if "+" in s:
        a, b = s.split("+", 1)
        v = float(a) + float(b) / 1000 if b.isdigit() and len(b) == 3 else float(a) + float("0." + b)
    else:
        v = float(s.replace("/", "."))
    return -v if neg else v


def km_range(name: str | None) -> tuple[float, float] | None:
    """First km / chainage range in a package name: 'from km. 0.00 to km. 22.00' -> (0.0, 22.0);
    'Ch. 18+500 to Ch. 47+000' -> (18.5, 47.0); '[Km 355.00 to Km 378.740]' -> (355.0, 378.74)."""
    for m in [*_KM_RANGE.finditer(name or ""), *_KM_RANGE_PLACES.finditer(name or "")]:
        try:
            a, b = _km(m.group(1)), _km(m.group(2))
        except ValueError:
            continue
        if a == b or abs(a - b) > 1500:
            continue
        return (min(a, b), max(a, b))
    return None


def package_marker(name: str | None) -> dict:
    """{'label', 'number', 'phase', 'chain'} from a package name; number is an int (Roman numerals converted)."""
    n = name or ""
    out = {"label": None, "number": None, "phase": None, "chain": "spur" if _SPUR.search(n) else "main"}
    # a package named by reference to another ("Km 50.000 of Pkg IV ... (Pkg-5)", Delhi - Meerut's connector) is the
    # one in its own label: a mention after "of" is skipped, a bracketed "(Pkg-5)" preferred
    pk = [x for x in _PKG.finditer(n) if not re.search(r"\bof\s*$", n[:x.start()], re.I)]
    m = next((x for x in pk if x.start() > 0 and n[x.start() - 1] == "("), None) or (pk[0] if pk else None) \
        or _SEC.search(n)
    if m:
        raw = m.group(1).upper()
        num = roman_to_int(raw.rstrip("AB")) if re.fullmatch(r"[IVXLC]+[AB]?", raw) else int(re.match(r"\d+", raw).group(0))
        kind = "Pkg" if m.re is _PKG else "Section"
        out.update({"label": f"{kind} {raw}", "number": num})
    p = _PHASE.search(n)
    if p:
        out["phase"] = f"Phase {p.group(1).upper()}"
    return out


_WORK_WORDS = (r"\b(?:\d\s*/\s*\d|\d)\s*-?\s*l(?:ane|aning|anning)?s?\b|\b(?:two|four|six|eight)\s*-?\s*lan\w*|"
               r"\blan(?:e|ing|ning)\b|\bwidening\b|\bupgradation\b|\bimprovement\b|\bdevelopment\b|\bconstruction\b|"
               r"\brehabilitation\b|\bstrengthening\b|\bdivided carriageway\b|\bwith paved shoulders?\b|\bps\b|"
               r"\bsection\b|\bstretch\b|\bportion\b|\bexisting\b|\broad\b|\bof\b|\bthe\b|\bfor\b|\bin\b|\bon\b|\band\b|"
               r"\bnew\b|\bold\b|\bnh\b|\bproject\b|\bworks?\b|\balignment\b|\bincluding\b|\bbal\b|\bbalance\b|"
               r"\bremaining\b|\bshort term\b|\broutine\b|\bperiodic renewal\b|\bo\s*&\s*m\b|\boperation\b|"
               r"\bmaintenance\b|\bincident management\b|\bpbmc\b|\bomt\b|\btot\b|\bbundle\b|\bcontracts?\b")
# words that never make a section on their own (a stem made only of these is not a place)
GENERIC = set("""expressway highway highways access controlled greenfield green field brownfield pavement repair repairs
rehabilitation up gradation upgradation improvement improvements elevated flyover flyovers provisions metro bypass bypasses
ring service roads corridor capital region regional lane lanes four six two eight divided carriageway paved shoulder
shoulders spur link missing hybrid annuity mode epc ham bot toll plaza plazas bridge bridges rob rub structures
additional junction junctions interchange interchanges safety black spots spot improvement short term km ch""".split())
_SPELL = {"bhatinda": "bathinda", "bangalore": "bengaluru", "gurgaon": "gurugram", "vishakhapatnam": "visakhapatnam",
          "allahabad": "prayagraj", "baroda": "vadodara", "calcutta": "kolkata", "bombay": "mumbai",
          "madras": "chennai", "orissa": "odisha", "trivandrum": "thiruvananthapuram"}


def name_stem(name: str | None) -> str:
    """Name without package markers, km ranges, brackets, state / mode clauses and work words."""
    s = (name or "").lower()
    s = re.sub(r"\([^()]*\)|\[[^\[\]]*\]", " ", s)
    s = re.sub(r"\([^()]*\)|\[[^\[\]]*\]", " ", s)  # nested once more
    s = re.split(r"\s(?:from|starting|start|between|upto|km\.?|ch\.?|chainage|design)\s|\s(?:km|ch)[.\s]*\d", f" {s} ",
                 maxsplit=1)[0]
    s = re.sub(r"\bin the state of .*|\bon (?:epc|ham|bot|hybrid)\b.*|\bunder\b.*", " ", s)
    s = _PKG.sub(" ", s)
    s = _SEC.sub(" ", s)
    s = _PHASE.sub(" ", s)
    s = re.sub(r"\bn\.?h\.?\s*[-–.]?\s*\d+\w*", " ", s)
    s = re.sub(_WORK_WORDS, " ", s)
    s = re.sub(r"[^a-z]+", " ", s)
    words = [_SPELL.get(w, w) for w in s.split() if len(w) > 1]
    return " ".join(words)


# A package numbered inside a named sub-project, in NHAI's own words: "(Pkg I of Boregaon Buzurg to Muktainagar)",
# "Pkg II of Mohol Alangi", "(Package-II of Kadapa-Renigunta section)", "[Indore - Edlabad Pkg IV]",
# "[Hosur to Dhamrapuri Pkg-2]". The named sub-project is the section the package belongs to, whatever the package's
# own end places are ("Dhangaon - Borgaon section ... [Indore - Edlabad Pkg IV]" is a package of Indore - Edlabad).
_MARK = r"(?:pkg|package)\.?\s*(?:no\.?)?\s*[-–:]?\s*(?:[IVXLC]{1,6}|\d{1,3})[AB]?"
_PKG_OF = re.compile(rf"(?<![A-Za-z]){_MARK}\s+of\s+([^()\[\]]+)", re.I)
_PKG_IN_BRACKET = re.compile(rf"[\[(]\s*([^()\[\]]*?[A-Za-z][^()\[\]]*?)[\s,;]+{_MARK}\s*[\])]", re.I)


def subproject(name: str | None) -> tuple[str, str] | None:
    """(stem, text) of the sub-project a package name says it is numbered in, or None."""
    for rx in (_PKG_OF, _PKG_IN_BRACKET):
        for m in rx.finditer(name or ""):
            text = " ".join(m.group(1).split()).strip(" -–,;")
            st = name_stem(text)
            if len(st) >= 5 and not set(st.split()) <= GENERIC:
                return st, text
    return None


def section_stems(names: dict[str, str | None]) -> dict[str, str]:
    """id -> the stem each package is grouped by inside one corridor: the sub-project its name says it is numbered in,
    when another package of the corridor names the same sub-project (or is named after it), else its name stem.
    A lone bracket such as "(Badarka to Harbanch-Uchti Pkg-III)" names the package's own end places, not a
    sub-project, so it never pulls a package out of the section its name stem puts it in."""
    stems = {k: name_stem(n) for k, n in names.items()}
    subs = {k: sp[0] for k, n in names.items() if (sp := subproject(n))}
    shared = Counter(subs.values())
    out = {}
    for k, st in stems.items():
        sp = subs.get(k)
        out[k] = sp if sp and (shared[sp] >= 2 or any(o == sp for j, o in stems.items() if j != k)) else st
    return out


_OM = re.compile(r"\bo\s*&\s*m\b|operation\s*(?:and|&)\s*maintenance|\bmaintenance\b|incident management|\bomt\b|"
                 r"\btot\b|\bpbmc\b|toll (?:plaza|collection|operation)|periodic renewal|routine", re.I)
_STUDY = re.compile(r"\bdpr\b|detailed project report|feasibility|consultan|\bsurvey\b", re.I)


def package_role(name: str | None, project_type: str | None = None, mode_key: str | None = None) -> str:
    text = f"{name or ''} {project_type or ''}"
    if _STUDY.search(text):
        return "study"
    if _OM.search(text) or mode_key in ("omt", "tot") or re.search(r"maintenance|o&m", project_type or "", re.I):
        return "om"
    return "works"


def clean_corridor_name(raw: str | None, kind: str) -> str:
    s = " ".join((raw or "").split())
    for pat, rep in ABBREV.items():
        s = re.sub(pat, rep, s)
    s = re.sub(r"\s*\((EW|NS)\)\s*$", "", s)
    s = re.sub(r"\s*-\s*", "–", s)
    suffix = KIND_SUFFIX.get(kind)
    if suffix and not re.search(r"expressway|corridor|road|route|highway", s, re.I):
        s = f"{s} {suffix}"
    return s


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

@dataclass
class Override:
    id: str
    name: str
    upc_codes: list[str] = field(default_factory=list)
    parent: str | None = None
    name_patterns: list[str] = field(default_factory=list)  # regexes on package names (within the parent / codes)
    include: list[str] = field(default_factory=list)  # registry ids
    exclude: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    kind: str | None = None
    nh: list[str] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    tender_terms: list[str] = field(default_factory=list)
    news_queries: list[str] = field(default_factory=list)
    places: list[str] = field(default_factory=list)  # place names for document matching (besides the name's)
    auto_sections: bool = True  # false: no name-stem sections inside this one (it is already the sub-project)
    note: str | None = None

    @property
    def cid(self) -> str:
        return self.id if self.id.startswith(ID_PREFIX) else ID_PREFIX + self.id


def load_overrides(path: Path | None = None) -> list[Override]:
    p = path or CONFIG_FILE
    if not p.exists():
        return []
    with open(p, "rb") as fh:
        raw = tomllib.load(fh)
    known = set(Override.__dataclass_fields__)
    return [Override(**{k: v for k, v in c.items() if k in known}) for c in raw.get("corridor", [])]


# ---------------------------------------------------------------------------
# grouping
# ---------------------------------------------------------------------------

def upc_code(row: dict) -> str | None:
    if row.get("agency") != "NHAI":
        return None
    m = re.match(r"(N/\d{5})/", row.get("native_id") or "")
    return m.group(1) if m else None


@dataclass
class Group:
    id: str
    name: str
    kind: str
    source: str
    members: list[str]  # registry ids
    upc_code: str | None = None
    parent: str | None = None
    rule: str = ""
    override: Override | None = None
    programme: str | None = None
    aliases: list[str] = field(default_factory=list)


def _merge_similar(by_stem: dict[str, list[str]]) -> dict[str, list[str]]:
    """Stems that differ only by a spelling variant ('jhansi lakhanadon' / 'jhansi lakhnadon') are one stem."""
    import difflib
    keys = sorted(by_stem, key=lambda k: -len(by_stem[k]))
    out: dict[str, list[str]] = {}
    for k in keys:
        tgt = next((o for o in out if len(o.split()) == len(k.split())
                    and difflib.SequenceMatcher(None, o, k).ratio() >= 0.9), None)
        out.setdefault(tgt or k, []).extend(by_stem[k])
    return out


def _is_generic(stem: str, corridor_name: str = "") -> bool:
    words = set(stem.split())
    own = set(name_stem(corridor_name).split()) | set(re.sub(r"[^a-z]+", " ", corridor_name.lower()).split())
    return not words or words <= GENERIC or words <= (GENERIC | own)


def _section_groups(parent: Group, rows: dict[str, dict], taken: set[str]) -> list[Group]:
    """Sections (child corridors) of one corridor from shared name stems."""
    by_stem: dict[str, list[str]] = defaultdict(list)
    stems = section_stems({rid: rows[rid].get("name") for rid in parent.members if rid not in taken})
    for rid in parent.members:
        if rid in taken:
            continue
        st = stems[rid]
        if len(st) >= 5 and not _is_generic(st, parent.name):
            by_stem[st].append(rid)
    by_stem = _merge_similar(by_stem)
    out = []
    free = [r for r in parent.members if r not in taken]
    for st, rids in sorted(by_stem.items()):
        if len(rids) > 0.75 * len(free) or len(rids) >= len(free):
            continue  # the stem is (nearly) the whole corridor: no section
        nums = {package_marker(rows[r].get("name"))["number"] for r in rids} - {None}
        if not (len(rids) >= 3 or (len(rids) >= 2 and len(nums) >= 2)):
            continue
        named = [sp[1] for r in rids if (sp := subproject(rows[r].get("name"))) and sp[0] == st]
        title = _stem_title(st, [*named, *(rows[r].get("name") or "" for r in rids)])
        why = (f"sub-project '{named[0]}' named by {len(named)} and stem '{st}' shared by {len(rids)} packages of {parent.id}"
               if named else f"name stem '{st}' shared by {len(rids)} packages of {parent.id}")
        out.append(Group(id=f"{parent.id}--{slug(st)[:60]}", name=title, kind="section", source="name_stem",
                         members=sorted(rids), parent=parent.id, upc_code=parent.upc_code, rule=why,
                         programme=parent.programme))
    return out


_LEAD = re.compile(r"^(?:(?:balance|bal\.?|remaining)\s+works?\s+(?:of\s+)?|construction\s+of\s+|development\s+of\s+|"
                   r"widening\s+(?:of\s+)?|(?:\d\s*/\s*)?\d\s*-?\s*l(?:ane|aning|anning)?s?\s+(?:of\s+)?|"
                   r"(?:two|four|six|eight)\s*-?\s*lan\w*\s+(?:of\s+)?|o\s*&\s*m\s+of\s+|the\s+)+", re.I)


def _stem_title(stem: str, names: list[str]) -> str:
    """A readable section name from the members' names: brackets removed, cut before the km range / package marker,
    work words at the start removed. Falls back to the stem when no name keeps every stem word."""
    want = set(stem.split())
    for n in names:
        t = re.sub(r"\([^()]*\)|\[[^\[\]]*\]", " ", n)
        t = re.split(r"\s+(?:from|starting|km|ch)[\s.]|\s*(?:pkg|package)\b|\s+of\s+(?:old\s+|new\s+)?nh\b|\s+on\s+nh\b",
                     t, maxsplit=1, flags=re.I)[0]
        t = _LEAD.sub("", " ".join(t.split())).strip(" -–,")
        t = re.sub(r"\s+section$", "", t, flags=re.I)
        if len(t) >= 5 and want <= set(name_stem(t).split()):
            return re.sub(r"\s*-\s*", "–", t)
    return stem.title()


def build_groups(rows: list[dict], overrides: list[Override] | None = None) -> list[Group]:
    """Corridors (with parents) from normalised registry rows (registry.load_rows output). Pure."""
    overrides = overrides or []
    by_rid = {r["id"]: r for r in rows}
    groups: dict[str, Group] = {}
    # 1. NHAI corridor codes
    codes: dict[str, list[str]] = defaultdict(list)
    for r in rows:
        c = upc_code(r)
        if c:
            codes[c].append(r["id"])
    code_group: dict[str, str] = {}
    for c, rids in sorted(codes.items()):
        if len(rids) < 2:
            continue
        sample = by_rid[rids[0]]
        kind = KIND_BY_PROGRAMME.get(c[2:4], "corridor")
        nhai_name = Counter(by_rid[r].get("corridor") for r in rids if by_rid[r].get("corridor")).most_common(1)
        name = clean_corridor_name(nhai_name[0][0] if nhai_name else sample.get("name"), kind)
        gid = ID_PREFIX + slug(name)
        if gid in groups:
            gid = f"{gid}-{slug(c)}"
        programme = Counter(by_rid[r].get("phase") for r in rids if by_rid[r].get("phase")).most_common(1)
        groups[gid] = Group(id=gid, name=name, kind=kind, source="upc_code", members=sorted(rids), upc_code=c,
                            rule=f"NHAI corridor code {c} ({len(rids)} packages, NHAI corridor name "
                                 f"'{nhai_name[0][0] if nhai_name else '-'}')",
                            programme=programme[0][0] if programme else None)
        code_group[c] = gid
    # 2. overrides (parents before children)
    ov_sorted = sorted(overrides, key=lambda o: o.parent is not None)
    for o in ov_sorted:
        parent = None
        if o.parent:
            pid = o.parent if o.parent.startswith(ID_PREFIX) else ID_PREFIX + o.parent
            parent = groups.get(pid)
            pool = list(parent.members) if parent else []
        else:
            pid = None
            pool = [rid for c in o.upc_codes for rid in codes.get(c, [])]
        pats = [re.compile(p, re.I) for p in o.name_patterns]
        if pats:
            members = [rid for rid in pool if any(p.search(by_rid[rid].get("name") or "") for p in pats)]
        else:
            members = list(pool)
        members += [rid for rid in o.include if rid in by_rid and rid not in members]
        members = sorted(rid for rid in members if rid not in set(o.exclude))
        if not members:
            continue
        replaced = None
        if not o.parent:
            for c in o.upc_codes:  # a code corridor this override renames / merges
                gid = code_group.pop(c, None)
                if gid and gid in groups:
                    replaced = groups.pop(gid)
            for g in groups.values():  # children of a replaced code corridor now hang under the override
                if replaced and g.parent == replaced.id:
                    g.parent = o.cid
        kind = o.kind or (replaced.kind if replaced else ("section" if o.parent else "corridor"))
        groups[o.cid] = Group(id=o.cid, name=o.name, kind=kind, source="config", members=members,
                              upc_code=",".join(o.upc_codes) or (groups[pid].upc_code if pid and pid in groups else None),
                              parent=pid, rule=f"config/corridors.toml '{o.id}'" + (f" (replaces {replaced.id})" if replaced else ""),
                              override=o, programme=replaced.programme if replaced else
                              (groups[pid].programme if pid and pid in groups else None), aliases=list(o.aliases))
        if o.parent and parent is None:
            groups[o.cid].parent = None
    # 3. name-stem sections inside each corridor (not inside config sections' own sections)
    for g in list(groups.values()):
        if (g.kind == "section" and g.source == "name_stem") or (g.override and not g.override.auto_sections):
            continue
        taken = {rid for h in groups.values() if h.parent == g.id for rid in h.members}
        for s in _section_groups(g, by_rid, taken):
            if s.id not in groups:
                groups[s.id] = s
    from .registry import REGISTER_LAYERS

    # 4. MoRTH / NHIDCL stems
    stems: dict[tuple, list[str]] = defaultdict(list)
    for r in rows:
        if r.get("agency") not in ("MoRTH", "NHIDCL"):
            continue
        if r.get("layer") in REGISTER_LAYERS:
            continue  # the registers' long work descriptions give no usable stem ("with hard shoulders of ...")
        st = name_stem(r.get("name") or r.get("description"))
        if len(st) < 5:
            continue
        stems[(r["agency"], tuple(r.get("states") or []), r.get("nh") or "", st)].append(r["id"])
    for (agency, states, nh, st), rids in sorted(stems.items()):
        if len(rids) < 2:
            continue
        names = [by_rid[r].get("name") or "" for r in rids]
        marked = sum(1 for n in names if package_marker(n)["number"] is not None or km_range(n))
        if marked < len(rids):
            continue
        title = _stem_title(st, names)
        gid = f"{ID_PREFIX}{agency.lower()}-{slug(st)[:50]}-{slug(nh)}-{slug(states[0]) if states else 'x'}"
        groups[gid] = Group(id=gid, name=title, kind="stem", source="name_stem", members=sorted(rids),
                            rule=f"{agency} packages in {', '.join(states) or '?'} on NH-{nh or '?'} sharing the stem '{st}'")
    return [g for g in groups.values() if len(g.members) >= 2 or g.source == "config"]


def direct_corridor(groups: list[Group]) -> dict[str, str]:
    """registry id -> its most specific corridor id (a section beats its parent)."""
    depth = {}
    by_id = {g.id: g for g in groups}

    def d(g):
        if g.id not in depth:
            depth[g.id] = 0 if not g.parent or g.parent not in by_id else d(by_id[g.parent]) + 1
        return depth[g.id]
    out: dict[str, str] = {}
    for g in sorted(groups, key=d):
        for rid in g.members:
            out[rid] = g.id
    return out


def ancestors(gid: str, by_id: dict[str, Group]) -> list[str]:
    out, seen = [], set()
    g = by_id.get(gid)
    while g is not None and g.parent and g.parent not in seen:
        out.append(g.parent)
        seen.add(g.parent)
        g = by_id.get(g.parent)
    return out


# ---------------------------------------------------------------------------
# database
# ---------------------------------------------------------------------------

def rebuild(eng, overrides: list[Override] | None = None, log=print) -> dict:
    """Recompute corridors from the present registry rows and replace corridor_corridors / corridor_members."""
    from . import enrich_store as es, registry

    es.ensure_tables(eng)
    overrides = load_overrides() if overrides is None else overrides
    with eng.connect() as conn:
        rows = [r for r in registry.load_rows(conn, present_only=True) if r["agency"] in ("NHAI", "MoRTH", "NHIDCL")]
    groups = build_groups(rows, overrides)
    by_rid = {r["id"]: r for r in rows}
    by_id = {g.id: g for g in groups}
    direct = direct_corridor(groups)
    now = db.now_iso()
    crow, mrow = [], []
    for g in groups:
        ms = [by_rid[r] for r in g.members]
        states = sorted({s for m in ms for s in (m.get("states") or [])})
        nh = sorted({n for m in ms for n in NH.numbers(m.get("nh"))})  # normalised: "150-C" / "150C" are one number
        o = g.override
        aliases = list(dict.fromkeys([*(o.aliases if o else []), *_auto_aliases(g, ms)]))
        crow.append({"id": g.id, "name": g.name, "short_name": None, "kind": g.kind, "programme": g.programme,
                     "source": g.source, "upc_code": g.upc_code, "parent_id": g.parent, "aliases": db.dumps(aliases),
                     "states": db.dumps(states if not (o and o.states) else o.states), "nh": db.dumps(o.nh if o and o.nh else nh),
                     "members": len(ms), "rule": g.rule, "config": db.dumps(o.__dict__) if o else None, "updated_at": now})
        for m in ms:
            pm = package_marker(m.get("name"))
            kr = km_range(m.get("name"))
            mrow.append({"id": f"{g.id}#{m['id']}", "corridor_id": g.id, "registry_id": m["id"], "public_id": m["public_id"],
                         "direct": direct.get(m["id"]) == g.id,
                         "role": package_role(m.get("name"), m.get("project_type"), m.get("mode_key")),
                         "package_label": pm["label"], "package_no": pm["number"],
                         "km_from": kr[0] if kr else None, "km_to": kr[1] if kr else None, "chain": pm["chain"],
                         "rule": g.rule[:300], "updated_at": now})
    with eng.begin() as conn:
        conn.execute(es.corridor_members.delete())
        conn.execute(es.corridor_corridors.delete())
        for r in crow:
            conn.execute(es.corridor_corridors.insert().values(**r))
        for i in range(0, len(mrow), 500):
            conn.execute(es.corridor_members.insert(), mrow[i:i + 500])
    stats = {"corridors": len(groups), "by_source": dict(Counter(g.source for g in groups)),
             "by_kind": dict(Counter(g.kind for g in groups)), "packages_in_a_corridor": len(direct),
             "top_level": sum(1 for g in groups if not g.parent),
             "sections": sum(1 for g in groups if g.parent)}
    log(f"[corridors] {stats}")
    _ = by_id
    return stats


def _auto_aliases(g: Group, members: list[dict]) -> list[str]:
    out = [g.name]
    base = re.sub(r"\s+(?:Expressway|National Corridor|Economic Corridor|Inter-Corridor Route|Feeder Route|"
                  r"connectivity roads)$", "", g.name)
    if base != g.name:
        out.append(base)
    out.append(base.replace("–", "-"))
    out.append(base.replace("–", " "))
    if g.kind == "expressway" or "Expressway" in g.name:
        out.append(base.replace("–", " ") + " Expressway")
    nhai = Counter(m.get("corridor") for m in members if m.get("corridor")).most_common(1)
    if nhai and g.kind != "section":  # NHAI's corridor name belongs to the whole code corridor, not its sections
        out.append(nhai[0][0])
    return [a for a in dict.fromkeys(a.strip() for a in out) if a]


@dataclass
class CorridorView:
    id: str
    name: str
    kind: str
    source: str
    parent_id: str | None
    upc_code: str | None
    programme: str | None
    aliases: list[str]
    states: list[str]
    nh: list[str]
    rule: str
    config: dict | None
    members: list[dict]  # corridor_members rows (+ registry fields joined by the caller)
    children: list[str] = field(default_factory=list)


def load(conn) -> dict[str, CorridorView]:
    from . import enrich_store as es
    out: dict[str, CorridorView] = {}
    for r in conn.execute(select(es.corridor_corridors)).mappings():
        out[r["id"]] = CorridorView(r["id"], r["name"], r["kind"], r["source"], r["parent_id"], r["upc_code"],
                                    r["programme"], db.loads(r["aliases"], []), db.loads(r["states"], []),
                                    db.loads(r["nh"], []), r["rule"], db.loads(r["config"], None), [])
    for m in conn.execute(select(es.corridor_members)).mappings():
        if m["corridor_id"] in out:
            out[m["corridor_id"]].members.append(dict(m))
    for c in out.values():
        if c.parent_id in out:
            out[c.parent_id].children.append(c.id)
    for c in out.values():
        c.members.sort(key=lambda m: (m["chain"] != "main", m["package_no"] if m["package_no"] is not None else 999,
                                      m["km_from"] if m["km_from"] is not None else 1e9, m["registry_id"]))
    return out


# ---------------------------------------------------------------------------
# rollup (pure)
# ---------------------------------------------------------------------------

DONE = ("completed",)
OPEN = ("open_to_traffic",)


def rollup(members: list[dict], rows: dict[str, dict], cards: dict[str, dict] | None = None,
           today: date | None = None) -> dict:
    """Status rollup, sums and dates over a corridor's packages. members: corridor_members rows; rows: registry rows
    by registry id (normalised); cards: plain.card() output by registry id (for late info)."""
    today = today or date.today()
    # the works packages build the road; a maintenance (O&M) contract never stands in for them: a corridor holding only
    # maintenance contracts is neither being built nor done, and has no works length or cost (06-Dec-2026:
    # Mydukur - Kadapa - Nellore, its 3 NH-146B works moved to their own corridor, read "All 3 packages done, 239 km")
    works = [m for m in members if m.get("role") in ("works", None)]
    other = [m for m in members if m not in works]
    st = Counter()
    late = 0
    for m in works:
        r = rows.get(m["registry_id"]) or {}
        k = r.get("status_key") or "not_published"
        st[k] += 1
        card = (cards or {}).get(m["registry_id"])
        is_late = card["status"]["late"] if card else plain.late_info(k, r.get("scheduled_completion_date"), today)[0]
        late += bool(is_late)
    n = len(works)
    lengths = [rows[m["registry_id"]].get("length_km") for m in works if rows.get(m["registry_id"], {}).get("length_km")]
    cost_rows = [rows[m["registry_id"]] for m in works if rows.get(m["registry_id"], {}).get("cost_inr")
                 and "cost_unit_unclear" not in (rows[m["registry_id"]].get("dq_flags") or [])
                 and not plain.cost_implausible(rows[m["registry_id"]])]
    bases = Counter(r.get("cost_basis") or "unknown" for r in cost_rows)
    basis = bases.most_common(1)[0][0] if bases else None
    same = [r for r in cost_rows if (r.get("cost_basis") or "unknown") == basis]
    cost_inr = sum(int(r["cost_inr"]) for r in same) if same else None
    sched = sorted(r.get("scheduled_completion_date") for r in (rows.get(m["registry_id"], {}) for m in works)
                   if r.get("scheduled_completion_date"))
    ranges = defaultdict(list)
    for m in works:
        if m.get("km_from") is not None:
            ranges[(m.get("chain"), rows.get(m["registry_id"], {}).get("nh"))].append((m["km_from"], m["km_to"]))
    overlaps = any(_overlapping(v) for v in ranges.values())
    parts = _status_parts(st, n, late, len(other))
    return {
        "packages": len(members), "works_packages": n, "other_packages": len(other),
        "by_status": dict(st), "late": late, "text": parts["text"], "parts": parts["parts"],
        "all_complete": n > 0 and st.get("completed", 0) == n,
        "length_km": round(sum(lengths), 3) if lengths else None, "length_packages": len(lengths),
        "length_overlap": overlaps,
        "cost_inr": cost_inr, "cost_cr": round(cost_inr / 1e7, 2) if cost_inr else None, "cost_basis": basis,
        "cost_packages": len(same), "cost_packages_missing": n - len(same),
        "cost_bases_mixed": len(bases) > 1,
        "scheduled_first": sched[0] if sched else None, "scheduled_last": sched[-1] if sched else None,
    }


def _overlapping(rs: list[tuple[float, float]]) -> bool:
    rs = sorted(rs)
    for (a0, a1), (b0, b1) in zip(rs, rs[1:]):
        if b0 < a1 - 0.5 and (min(a1, b1) - b0) > 0.3 * min(a1 - a0, b1 - b0):
            return True
    return False


def _status_parts(st: Counter, n: int, late: int, other: int = 0) -> dict:
    if n == 0 and other:
        item = plain.plural_item("corridor.rollup.om_only", other, n=other)
        return {"text": item["text"], "parts": [item]}
    if n == 0:
        return {"text": plain.t("corridor.rollup.none"), "parts": [], "key": "corridor.rollup.none"}
    if st.get("completed", 0) == n:
        item = plain.plural_item("corridor.rollup.all_complete", n, n=n)
        return {"text": item["text"], "parts": [item]}
    parts = []
    order = ("under_construction", "open_to_traffic", "completed", "awarded_not_started", "approved_not_awarded",
             "terminated", "not_published")
    for k in order:
        c = st.get(k, 0)
        if not c:
            continue
        pre = "corridor.rollup.first." if not parts else "corridor.rollup."
        if k == "under_construction" and late:
            parts.append(plain.item(pre + "under_construction_late", count=c, n=n, late=late))
        else:
            parts.append(plain.item(pre + k, count=c, n=n))
    # "{a}; {b}" chained (corridor.rollup.then, 2.19), so the joined text keeps its structure; same English as
    # joining with corridor.rollup.sep
    text = parts[0]["text"]
    for p in parts[1:]:
        text = plain.t("corridor.rollup.then", a=text, b=p["text"])
    cap = text[:1].upper() + text[1:]
    return {"text": text if cap == text else cap, "parts": parts}


# ---------------------------------------------------------------------------
# geometry
# ---------------------------------------------------------------------------

def union_geometry(geoms: list[dict]) -> dict | None:
    lines = []
    for g in geoms:
        if not g:
            continue
        if g.get("type") == "LineString":
            lines.append(g["coordinates"])
        elif g.get("type") == "MultiLineString":
            lines.extend(g["coordinates"])
    if not lines:
        return None
    return {"type": "MultiLineString", "coordinates": lines}


def _ends(g: dict) -> list[tuple[float, float]]:
    parts = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]
    out = []
    for p in parts:
        if len(p) >= 2:
            out += [tuple(p[0]), tuple(p[-1])]
    return out


def haversine_km(a, b) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def interpolate_gaps(pkgs: list[dict]) -> dict[str, dict]:
    """Approximate routes along one corridor chain. pkgs: [{rid, km_from, km_to, geometry (dict|None)}] on the same
    chainage. For a package without geometry, between the nearest package below it and the nearest above it that
    have geometry: the gap's two ends are the closest pair of their end points, and the package is the straight
    segment between the points at its km values (linear in km). Returns {rid: {geometry, anchors, ...}}."""
    have = sorted([p for p in pkgs if p.get("geometry") and p.get("km_from") is not None], key=lambda p: p["km_from"])
    out = {}
    for p in pkgs:
        if p.get("geometry") or p.get("km_from") is None:
            continue
        a, b = p["km_from"], p["km_to"]
        lows = [h for h in have if h["km_to"] <= a + 0.6]
        highs = [h for h in have if h["km_from"] >= b - 0.6]
        if not lows or not highs:
            continue
        lo, hi = max(lows, key=lambda h: h["km_to"]), min(highs, key=lambda h: h["km_from"])
        g0, g1 = lo["km_to"], hi["km_from"]
        if g1 - g0 <= 0.1 or g1 - g0 > 400:
            continue
        pa, pb = min(((x, y) for x in _ends(lo["geometry"]) for y in _ends(hi["geometry"])),
                     key=lambda xy: haversine_km(*xy))
        d = haversine_km(pa, pb)
        span = g1 - g0
        if not (0.35 * span <= d <= 1.25 * span + 1.0):
            continue  # the chainage does not fit the map distance: different chainage systems or a bend we can't see

        def at(km):
            f = min(1.0, max(0.0, (km - g0) / span))
            return [round(pa[0] + f * (pb[0] - pa[0]), 5), round(pa[1] + f * (pb[1] - pa[1]), 5)]
        out[p["rid"]] = {"geometry": {"type": "LineString", "coordinates": [at(a), at(b)]},
                         "anchors": [lo["rid"], hi["rid"]], "gap_km": [g0, g1], "straight_km": round(d, 1)}
    return out


def interpolate_sequence(pkgs: list[dict]) -> dict[str, dict]:
    """Approximate routes by package order when names carry no km: pkgs [{rid, number, length_km, geometry}] on one
    chain. A route-less package between the nearest lower- and higher-numbered packages that have geometry is placed
    by the cumulative length of the packages in that gap (all of them must publish a length)."""
    seq = sorted([p for p in pkgs if p.get("number") is not None], key=lambda p: p["number"])
    nums = [p["number"] for p in seq]
    if len(set(nums)) != len(nums):
        return {}  # duplicate numbers (two numbering systems): no order to rely on
    out = {}
    for i, p in enumerate(seq):
        if p.get("geometry") or not p.get("length_km"):
            continue
        lo = next((j for j in range(i - 1, -1, -1) if seq[j].get("geometry")), None)
        hi = next((j for j in range(i + 1, len(seq)) if seq[j].get("geometry")), None)
        if lo is None or hi is None:
            continue
        gap = seq[lo + 1:hi]
        if any(not g.get("length_km") for g in gap) or seq[hi]["number"] - seq[lo]["number"] != len(gap) + 1:
            continue  # a missing number or length in the gap
        total = sum(g["length_km"] for g in gap)
        pa, pb = min(((x, y) for x in _ends(seq[lo]["geometry"]) for y in _ends(seq[hi]["geometry"])),
                     key=lambda xy: haversine_km(*xy))
        d = haversine_km(pa, pb)
        if not (0.35 * total <= d <= 1.25 * total + 1.0):
            continue
        before = sum(g["length_km"] for g in gap if g["number"] < p["number"])

        def at(km):
            f = min(1.0, max(0.0, km / total))
            return [round(pa[0] + f * (pb[0] - pa[0]), 5), round(pa[1] + f * (pb[1] - pa[1]), 5)]
        out[p["rid"]] = {"geometry": {"type": "LineString", "coordinates": [at(before), at(before + p["length_km"])]},
                         "anchors": [seq[lo]["rid"], seq[hi]["rid"]], "gap_km": [0, total], "straight_km": round(d, 1)}
    return out


_END_SPLIT = re.compile(r"\s*(?:–|—|-|\bto\b)\s*", re.I)
_END_DROP = re.compile(r"\b(?:village|near|jn\.?|junction|with|section|maintenance|strengthening|delinked|stretch|start(?:ing)?(?: point)?|end(?:ing)?(?: point)?|of|the|"
                       r"town|city|bypass|border|interchange|chowk|chauraha|more|crossing|toll plaza|dsir zone|zone|"
                       r"km\.?|ch\.?)\b", re.I)


def endpoint_pair(name: str | None) -> tuple[str, str] | None:
    """Two end-place names in a package name: '(Bhoj - Morbe)' -> ('Bhoj', 'Morbe'); 'Kim to Ankleshwar' ...
    Bracketed pairs are preferred (NHAI puts the section's end villages there)."""
    n = name or ""
    cands = re.findall(r"[(\[]([^()\[\]]{3,80})[)\]]", n)
    head = re.split(r"\s*[(\[]|\s+(?:from|km|ch)[\s.]", n, maxsplit=1, flags=re.I)[0]
    cands.append(head)
    m = re.search(r"\bfrom\s+([A-Z][A-Za-z .]{2,30}?)\s+to\s+([A-Z][A-Za-z .]{2,30}?)(?:\s+(?:section|on|of|in|at)\b|[,(\[]|$)", n)
    if m:
        cands.append(f"{m.group(1)} - {m.group(2)}")
    head = re.sub(r"^(?:.*?\bof\s+)?", "", head) if re.search(r"\bof\b", head) else head
    cands.append(re.sub(r"\s+section\b.*$", "", head, flags=re.I))
    for c in cands:
        if re.search(r"\d|phase|pkg|package|km|nh", c, re.I):
            continue
        parts = [p for p in _END_SPLIT.split(c) if p.strip()]
        if len(parts) != 2:
            continue
        a, b = (" ".join(_END_DROP.sub(" ", p).split()) for p in parts)
        a = re.sub(r"^(?:\d\s*l\s+(?:of\s+)?|(?:four|six|two)\s+lan\w*\s+(?:of\s+)?)", "", a, flags=re.I).strip()
        if 3 <= len(a) <= 30 and 3 <= len(b) <= 30 and a.lower() != b.lower():
            return a, b
    return None


# ---------------------------------------------------------------------------
# package order on a corridor page (export): sections in sequence, then the main line, then each branch / spur
# ---------------------------------------------------------------------------

_BRANCH_TO = re.compile(r"\bconnect(?:ing|ivity)?\s+(?:to\s+|with\s+)?(?:the\s+)?([A-Z][^()\[\],]{2,40}?)"
                        r"(?:\s+of\s+[A-Z]{3,}\b|\s+in\s+|\s*[()\[\],]|\s*-\s*(?:pkg|package)|$)", re.I)
_BRANCH_END = re.compile(r"\bspur\b.*?\bto\s+([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)?)\s*$")
_PLACE_KM = r"([A-Z][A-Za-z]+(?:\s(?-i:[A-Z])[A-Za-z]+)?)\s+(?:village\s+)?(?:at\s+)?(?:km|ch)\.?\s*[\d.+]+"
_FROM_TO_KM = re.compile(rf"\bfrom\s+{_PLACE_KM}\s+to\s+{_PLACE_KM}", re.I)
_NOT_PLACE = re.compile(r"\b(?:spur|connectivity|bypass|expressway|highway|corridor|greenfield|alignment|road|district|"
                        r"bridge|river|border|junction|interchange|start|end|rob|rub)\b|/", re.I)


def branch_of(name: str | None, chain: str | None) -> str | None:
    """The branch a spur package is on: "Spur to Samruddhi Mahamarg" ("... for connecting Samruddhi Mahamarg of
    MSRDC"), "Spur to Jaipur" ("... spur ... near Bandikui to Jaipur"), else "Spur" (the corridor's own numbered spur,
    "[Km. 3.000 to Km. 20.200 of Spur]"). None on the main line. Each branch has its own chainage."""
    n = " ".join((name or "").split())
    if chain != "spur" or re.search(r"\bincluding\s+(?:a\s+|the\s+)?spur\b", n, re.I):
        return None  # "... from km 9.00 to km 33.00 including Spur upto Badarpur": the line itself, with a spur in it
    m = _BRANCH_TO.search(n) or _BRANCH_END.search(n)
    return plain.t("corridor.branch.spur_to", place=m.group(1).strip()) if m else plain.t("corridor.branch.spur")


def short_name(name: str | None) -> str | None:
    """End places of a package, "Ena – Kim", from its name (endpoint_pair, or "from Borivali KM 38.200 to Kirawali KM
    45.200"); None when the name gives none."""
    ep = endpoint_pair(name)
    if not ep or any(_NOT_PLACE.search(x) for x in ep):
        m = _FROM_TO_KM.search(" ".join((name or "").split()))
        ep = (m.group(1), m.group(2)) if m else None
    if not ep or any(_NOT_PLACE.search(x) for x in ep):
        return None  # a landmark, district or road, not two end places: the page keeps its own label
    return f"{ep[0]} – {ep[1]}"


def _first_last(name: str) -> tuple[str, str]:
    words = [w for w in re.split(r"\s*[–—-]\s*|\s+to\s+", re.sub(r"\([^)]*\)", "", name or ""), flags=re.I) if w.strip()]
    first = (words[0].split() or [""])[0].lower() if words else ""
    last = (words[-1].split() or [""])[0].lower() if words else ""
    return first, last


def section_rank(parent_name: str, child_names: dict[str, str]) -> dict[str, int]:
    """Sections in the order the corridor is named: Delhi–Mumbai -> Delhi–Vadodara first, Vadodara–Mumbai next;
    sections that continue one another follow it (Sangariya–Rasisar, Rasisar–Deogarh, Deogarh–…); spur / link
    sections after the line."""
    pf, pl = _first_last(parent_name)
    ends = {cid: _first_last(n) for cid, n in child_names.items()}

    def tier(cid):
        f, l = ends[cid]
        if re.search(r"\bspur\b|\blink\b|\bconnector\b", child_names[cid], re.I):
            return 3  # branches after the line
        return 0 if f == pf else 2 if l == pl else 1
    order: list[str] = []
    for t in range(4):
        pool = sorted((c for c in child_names if tier(c) == t), key=lambda c: child_names[c])
        nxt = {c: [d for d in pool if d != c and ends[d][0] and ends[d][0] == ends[c][1]] for c in pool}
        heads = [c for c in pool if not any(c in v for v in nxt.values())] or pool

        def chain(c, seen):
            out = [c]
            while nxt.get(out[-1]) and nxt[out[-1]][0] not in seen | set(out):
                out.append(nxt[out[-1]][0])
            return out
        chains = sorted((chain(h, set(order)) for h in heads), key=lambda ch: (-len(ch), child_names[ch[0]]))
        for ch in chains:
            order.extend(c for c in ch if c not in order)
        order.extend(c for c in pool if c not in order)
    return {cid: i for i, cid in enumerate(order)}


def order_packages(rows: list[dict], parent_name: str, child_names: dict[str, str],
                   parents: dict[str, str | None] | None = None) -> list[dict]:
    """A corridor's package rows (enrich_export) in reading order, each with `branch`, `order`, `short_name` and, where
    the record's own numbers allow, `km_derived`:
      sections in the order the corridor is named (section_rank), packages filed directly under the corridor last;
      inside each, the main line, then each branch / spur (branch_of) in package-number order;
      inside each run, by package number (Roman, Arabic, "Pkg-31"); km only breaks ties or orders unnumbered
      packages, and only within one run (one chainage: a spur's km and the main line's km never meet in one sort).
    km_derived: a run of packages with no km in their names between two neighbours (by package number) that have
    km, when the lengths NHAI gives fill the gap between the neighbours to within 0.5 km; marked as derived."""
    rank = section_rank(parent_name, child_names)
    parents = parents or {}

    def top(sec):  # the section of this corridor a package's own (perhaps nested) section sits in
        seen = set()
        while sec and sec not in rank and sec not in seen:
            seen.add(sec)
            sec = parents.get(sec)
        return sec
    for r in rows:
        r["branch"] = branch_of(r.get("name"), r.get("chain"))
        r["short_name"] = short_name(r.get("name"))
    runs: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        runs[(rank.get(top(r.get("section")), len(rank)), r["branch"] or "")].append(r)
    def first_no(rs):
        return min([x["package_no"] for x in rs if x.get("package_no") is not None] or [10 ** 6])
    out = []
    for (sec, br), rs in sorted(runs.items(), key=lambda kv: (kv[0][0], kv[0][1] != "", first_no(kv[1]), kv[0][1])):
        rs.sort(key=lambda x: (x.get("package_no") if x.get("package_no") is not None else 10 ** 6,
                               x["km_from"] if x.get("km_from") is not None else 1e9, x["id"]))
        _derive_km(rs)
        out.extend(rs)
    for i, r in enumerate(out):
        r["order"] = i
    return out


def _derive_km(rs: list[dict]) -> None:
    known = [i for i, r in enumerate(rs) if r.get("km_from") is not None and r.get("km_to") is not None]
    for a, b in zip(known, known[1:]):
        gap = rs[a + 1:b]
        if not gap or any(r.get("km_from") is not None or not r.get("length_km") for r in gap):
            continue
        ra, rb = rs[a], rs[b]
        down = rb["km_from"] < ra["km_from"]  # chainage falls as package numbers rise (VME: Pkg I at km 355-379)
        start, end = (ra["km_from"], rb["km_to"]) if down else (ra["km_to"], rb["km_from"])
        if abs(abs(start - end) - sum(r["length_km"] for r in gap)) > 0.5:
            continue
        pos = start
        for r in gap:
            nxt = pos - r["length_km"] if down else pos + r["length_km"]
            lo, hi = sorted((pos, nxt))
            r["km_derived"] = [round(lo, 3), round(hi, 3)]
            r["km_derived_note"] = plain.t("corridor.km_derived", a=ra.get("package_label") or ra["id"],
                                           b=rb.get("package_label") or rb["id"])
            pos = nxt


# ---------------------------------------------------------------------------
# package spans: which package(s) a text names by chainage / km range or by its end places
# ---------------------------------------------------------------------------

# a chainage / km figure: "Ch.780+920", "Km. 154.600", "kilometre 128.0", "154.6km", "Km 190"
_KMW = r"(?:km|kms|kilomet(?:re|er)s?|ch(?:ainage)?)"
_KMNUM = r"(\d{1,4}(?:\s*[+.]\s*\d{1,3})?)"
_KM_FIG = re.compile(rf"(?<![A-Za-z0-9.])(?:{_KMW}\.?\s*[:.]?\s*{_KMNUM}(?!\d)|{_KMNUM}\s*{_KMW}\b\.?)", re.I)
_BARE_DEC = re.compile(r"(?<![A-Za-z0-9.+])(\d{1,4}(?:\.\d{3}|\+\d{3}))(?![\d.+])")  # "824.920": a chainage written bare
_DESIGN = re.compile(r"(?:\bdes(?:ign)?\.?|\bdesign(?:ed)?)\s*(?:ch(?:ainage)?|km)?\.?\s*$", re.I)


def _km_value(s: str) -> float:
    s = re.sub(r"\s+", "", s)
    if "+" in s:  # "780+920" = km 780.920
        a, b = s.split("+", 1)
        return float(a) + float(b) / 10 ** len(b)
    return float(s)


def km_ranges(text: str | None) -> list[tuple[float, float]]:
    """Every chainage / km range in free text (news, tender titles, package names): 'from Km 128.0 to Km 154.6',
    'kilometre 154.6 to kilometre 190', '154.6km to 190km', 'Ch.780+920 to Ch.803+420', 'km 824.920 to jn with NE1
    nr Dodaka vill of Vadodara km 844.382', 'ch. 803.420 to village Pratap Nagar of Vadodara 824.920'. The second
    figure may follow up to ~80 characters of place words. A design chainage ('(Des. ch 372.500 to ch 391.962)',
    another numbering) is returned only when the text gives no other range."""
    rs = _km_ranges(text)
    plain_ = [(a, b) for a, b, design in rs if not design]
    return plain_ or [(a, b) for a, b, _ in rs]


def _km_ranges(text: str | None) -> list[tuple[float, float, bool]]:
    t = " ".join((text or "").split())
    out = []
    figs = list(_KM_FIG.finditer(t))
    for i, m in enumerate(figs):
        design = bool(_DESIGN.search(t[max(0, m.start() - 14):m.start() + 3]))
        a_s = m.group(1) or m.group(2)
        rest = t[m.end():m.end() + 100]
        to = re.match(r"\s*(?:\([^)]{0,40}\)\s*)?(?:to|till|upto|up\s+to|-|–|—)\s*", rest, re.I)
        if not to:
            continue
        tail = rest[to.end():]
        b_s = None
        # 1. the next km / ch figure within 80 characters with no other number before it
        nxt = figs[i + 1] if i + 1 < len(figs) else None
        if nxt is not None and nxt.start() - (m.end() + to.end()) <= 80 and \
                not re.search(r"(?<![A-Za-z])\d{2,}(?:[.+]\d+)?(?![A-Za-z\d])", t[m.end() + to.end():nxt.start()]):
            if bool(_DESIGN.search(t[max(0, nxt.start() - 14):nxt.start() + 3])) != design:
                continue  # one end design chainage, the other not: not one range
            b_s = nxt.group(1) or nxt.group(2)
        else:
            # 2. a bare chainage figure ("824.920") after a few place words
            bm = _BARE_DEC.search(tail[:80])
            if bm and not re.search(r"(?<![A-Za-z])\d", tail[:bm.start()]):
                b_s = bm.group(1)
            else:
                bm = re.match(r"(\d{1,4}(?:\.\d{1,3})?)(?![\d.])", tail)  # "Km 128.0 to 154.6"
                if bm:
                    b_s = bm.group(1)
        if b_s is None:
            continue
        try:
            a, b = _km_value(a_s), _km_value(b_s)
        except ValueError:
            continue
        if a == b or abs(a - b) > 500:
            continue
        r = (min(a, b), max(a, b), design)
        if r not in out:
            out.append(r)
    return out


_SOFT = set("aeiouyhw")


def place_key(s: str | None) -> str:
    """Spelling-insensitive key of a place name: lower case letters only, 'w' = 'v', doubled letters once
    ('Pratap nagar' = 'Pratap Nagar' = 'Pratapnagar', 'Karwad' = 'Karvad')."""
    k = re.sub(r"[^a-z]", "", (s or "").lower()).replace("w", "v")
    return re.sub(r"(.)\1+", r"\1", k)


def _soft_deletes(k: str) -> set[str]:
    return {k[:i] + k[i + 1:] for i in range(1, len(k)) if k[i] in _SOFT}


def same_place(a: str | None, b: str | None) -> bool:
    """Two spellings of one place: equal keys, or (names of 5+ letters) one vowel / y / h added, dropped or changed
    ('Dodka' / 'Dodaka', 'Baletiya' / 'Baletia'). Consonants must agree, so 'Dodka' is not 'Dodla'."""
    ka, kb = place_key(a), place_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    if min(len(ka), len(kb)) < 5 or abs(len(ka) - len(kb)) > 1 or ka[0] != kb[0]:
        return False
    da, db_ = _soft_deletes(ka), _soft_deletes(kb)
    return kb in da or ka in db_ or bool(da & db_)


class PlaceFinder:
    """The 1-3 word windows of a text, for spelling-tolerant place lookups (one pass per text)."""

    def __init__(self, text: str | None):
        words = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"[A-Za-z][A-Za-z.']*", text or "")]
        self.keys: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self.dels: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i in range(len(words)):
            for n in (1, 2, 3):
                if i + n > len(words):
                    break
                k = place_key("".join(w for w, _, _ in words[i:i + n]))
                if len(k) < 3:
                    continue
                span = (words[i][1], words[i + n - 1][2])
                self.keys[k].append(span)
                if len(k) >= 5:
                    for d in _soft_deletes(k):
                        self.dels[d].append(span)

    def find_all(self, name: str | None) -> list[tuple[int, int]]:
        """Every (start, end) where `name` (or a spelling variant) occurs."""
        k = place_key(name)
        if len(k) < 3:
            return []
        out = list(self.keys.get(k, []))
        if len(k) >= 5:
            out += self.dels.get(k, [])
            for d in _soft_deletes(k):
                out += self.keys.get(d, []) + self.dels.get(d, [])
        return sorted(set(out))

    def find(self, name: str | None) -> int | None:
        """Where `name` (or a spelling variant) first occurs, else None."""
        hits = self.find_all(name)
        return hits[0][0] if hits else None


# two end places name one stretch only when the text joins them: "from Bhamaiya village near Godhra ... to Dodka",
# "Karvad–Jujuwa", "Bhamaiya (Godhra) to Dodka (Vadodara)", "between Jujuwa and Gandeva" (not "Hiwarkhedi-Roshni and
# Ashapur-Rudhi sections", not places that merely occur in one sentence)
_JOIN = re.compile(r"\s*(?:\([^)]{0,30}\)\s*)?(?:village\s+|vill\.?\s+)?[-–—/]\s*(?:village\s+|vill\.?\s+)?|"
                   r"[^.;|,\d]{0,60}?\b(?:to|till|upto|up\s+to)\b[^.;|,\d]{0,25}", re.I)
_BETWEEN = re.compile(r"\bbetween\s+(?:the\s+)?$", re.I)
_AND = re.compile(r"[^.;|\d]{0,40}?\band\b[^.;|\d]{0,20}", re.I)


# how a span match ties a text to a package (also the confidence cap of an event attached that way; see
# enrich_extract.attach_packages and enrich_extract.tender_events):
#   km      the text's km / chainage range covers the package (overlap >= 50% of the package, or the range lies
#           inside it), tolerant to 0.3 km of rounding: an identifier, so the event keeps its own confidence
#           (a tender-portal record stays at 0.8)
#   places  two of the corridor's package end places named in the text (spelling-tolerant), spanning the packages
#           between them: capped at 0.7, below the story threshold of 0.8 (place names alone are never enough)
ATTACH_CAP = {"km": None, "places": 0.7}
KM_TOLERANCE = 0.3
_END_JUNK = re.compile(r"\b(?:start|end|of|the|near|village|vill|jn|junction|with|ch|km)\b", re.I)


@dataclass
class SpanPackage:
    registry_id: str
    public_id: str
    km_from: float | None
    km_to: float | None
    ends: tuple[str, str] | None
    label: str | None


class SpanIndex:
    """The main-line works packages of one corridor (its direct members) by chainage and end places."""

    def __init__(self, corridor_id: str, members: list[dict], rows: dict[str, dict], names: list[str] | None = None):
        self.corridor_id = corridor_id
        self.pkgs: list[SpanPackage] = []
        # the corridor's own name words ("Ahmedabad - Dholera (Pkg III) ... [Vejallka Village - Start of DSIR zone]"
        # falls back to "Ahmedabad", "Dholera"): a name, not where a package ends
        own = {place_key(w) for n in (names or []) for w in re.findall(r"[A-Za-z]{3,}", n or "")}
        for m in members:
            if m.get("role") != "works" or m.get("chain") != "main":
                continue
            r = rows.get(m["registry_id"]) or {}
            ends = endpoint_pair(r.get("name"))
            if ends:
                ends = tuple(" ".join(_END_JUNK.sub(" ", e).split()) for e in ends)
                if any(len(place_key(e)) < 3 or e.lower() in GENERIC or place_key(e) in own for e in ends):
                    ends = None
            self.pkgs.append(SpanPackage(m["registry_id"], m.get("public_id") or r.get("public_id"), m.get("km_from"),
                                         m.get("km_to"), ends, m.get("package_label")))
        self.pkgs.sort(key=lambda p: (p.km_from if p.km_from is not None else 1e9))
        # an "end" named by 3+ packages is the corridor's own name ("Delhi-Vadodara Greenfield Alignment (Pkg-01)
        # ... [Sohna-Gurugram Road ...]" -> "Delhi", "Vadodara Greenfield Alignment"), not where a package ends
        n_end = Counter(place_key(e) for p in self.pkgs if p.ends for e in set(p.ends))
        for p in self.pkgs:
            if p.ends and any(n_end[place_key(e)] > 2 for e in p.ends):
                p.ends = None
        # each end place at a chainage: the package's km_from / km_to, oriented by the neighbouring package that
        # shares the place (NHAI lists end places in chainage order, but not always)
        self.places: dict[str, list[float]] = defaultdict(list)  # display name -> chainages (one name per key)
        names_by_key: dict[str, str] = {}
        ranged = [p for p in self.pkgs if p.km_from is not None and p.km_to is not None and p.ends]
        for p in ranged:
            a, b = p.ends
            fwd = (a, p.km_from), (b, p.km_to)
            rev = (a, p.km_to), (b, p.km_from)

            def agree(pairs):
                n = 0
                for name, km in pairs:
                    for q in ranged:
                        if q is p:
                            continue
                        if any(same_place(name, e) for e in q.ends) and \
                                min(abs(km - q.km_from), abs(km - q.km_to)) <= 1.0:
                            n += 1
                return n
            for name, km in (rev if agree(rev) > agree(fwd) else fwd):
                name = names_by_key.setdefault(place_key(name), name)
                if all(abs(km - k) > 0.05 for k in self.places[name]):
                    self.places[name].append(km)

        # one chainage for the whole corridor? Packages whose km ranges overlap use several numberings (design
        # chainage per package, an old NH section beside the expressway): there only an exact km range, or a
        # package's own two end places, name a package
        w = self.works
        self.consistent = not any(min(a.km_to, b.km_to) - max(a.km_from, b.km_from) > 1.0
                                  for i, a in enumerate(w) for b in w[i + 1:])

    @property
    def works(self) -> list[SpanPackage]:
        return [p for p in self.pkgs if p.km_from is not None and p.km_to is not None]

    def _cover(self, lo: float, hi: float) -> list[tuple[SpanPackage, float]]:
        if not self.consistent:
            return [(p, 1.0) for p in self.works
                    if abs(p.km_from - lo) <= KM_TOLERANCE and abs(p.km_to - hi) <= KM_TOLERANCE]
        out = []
        for p in self.works:
            plen = max(p.km_to - p.km_from, 1e-6)
            ov = min(hi, p.km_to) - max(lo, p.km_from)
            if ov <= KM_TOLERANCE:
                continue
            if ov / plen >= 0.5 or ov >= (hi - lo) - 2 * KM_TOLERANCE:
                out.append((p, min(1.0, ov / plen)))
        return out

    def match(self, text: str, finder: PlaceFinder | None = None) -> list[dict]:
        """[{public_id, registry_id, how (km | places), cover (share of the package covered), range, places,
        placed (the end places agree), label, reasons}] for the package(s) the text names; km first, end places
        when no km range fits. Empty when nothing matches or the span covers every package (then the text is about
        the whole corridor)."""
        works = self.works
        if not works:
            return []
        hits: dict[str, dict] = {}
        for lo, hi in km_ranges(text):
            for p, cov in self._cover(lo, hi):
                hits.setdefault(p.registry_id, {"public_id": p.public_id, "registry_id": p.registry_id, "how": "km",
                                                "cover": round(cov, 2), "range": (lo, hi), "places": [],
                                                "label": p.label, "placed": False,
                                                "reasons": [f"km {lo:g}–{hi:g} covers {p.label or p.public_id} "
                                                            f"(km {p.km_from:g}–{p.km_to:g})"]})
        placed: dict[str, dict] = {}
        if self.places:
            finder = finder or PlaceFinder(text)
            t = text or ""
            ment = sorted((a, b, name) for name in self.places for a, b in finder.find_all(name))
            ment = [m for i, m in enumerate(ment) if not any(o[0] <= m[0] and m[1] <= o[1] and o != m for o in ment)]
            i = 0
            while i < len(ment) - 1:
                a, b = ment[i], ment[i + 1]
                gap = t[a[1]:b[0]]
                joined = a[2] != b[2] and (_JOIN.fullmatch(gap) or
                                           (_BETWEEN.search(t[max(0, a[0] - 20):a[0]]) and _AND.fullmatch(gap)))
                if not joined:
                    i += 1
                    continue
                kms = sorted({round(k, 3) for n in (a[2], b[2]) for k in self.places[n]})
                lo, hi = kms[0], kms[-1]
                if not self.consistent:  # only the package whose own ends these are
                    own = [q for q in self.works if q.ends and
                           {place_key(e) for e in q.ends} == {place_key(a[2]), place_key(b[2])}]
                    cands = [(q, 1.0) for q in own]
                else:
                    cands = self._cover(lo, hi) if hi > lo else []
                if cands:
                    for p, cov in cands:
                        h = placed.setdefault(p.registry_id, {
                            "public_id": p.public_id, "registry_id": p.registry_id, "how": "places",
                            "cover": round(cov, 2), "range": (lo, hi), "places": [a[2], b[2]], "label": p.label,
                            "placed": True, "reasons": [f"places {a[2]} – {b[2]} span km {lo:g}–{hi:g}"]})
                        h["cover"] = max(h["cover"], round(cov, 2))
                i += 2
        if hits:
            for rid, h in hits.items():
                if rid in placed:
                    h["placed"], h["places"] = True, placed[rid]["places"]
        else:
            hits = placed
        if len(hits) >= len(works) and len(works) > 1:
            return []  # the whole corridor
        return sorted(hits.values(), key=lambda h: next(p.km_from for p in works if p.registry_id == h["registry_id"]))


def span_indexes(cors: dict, rows: dict[str, dict]) -> dict[str, SpanIndex]:
    """corridor id -> SpanIndex over its direct members (a corridor with sections: only packages outside them)."""
    out = {}
    for c in cors.values():
        direct = [m for m in c.members if m.get("direct")]
        if direct:
            names, cid = [], c.id
            while cid in cors and cors[cid].name not in names:  # its own and its parents' names
                names += [cors[cid].name, *cors[cid].aliases]
                cid = cors[cid].parent_id
            out[c.id] = SpanIndex(c.id, direct, rows, names)
    return out


def span_match(cid: str, text: str, cors: dict, idx: dict[str, SpanIndex]) -> list[dict]:
    """The package(s) of corridor `cid` (or of one of its sections) a text names. A corridor with sections (the
    Delhi–Mumbai Expressway: Delhi–Vadodara Ch. 0–844, Vadodara–Mumbai km 0–380) has several chainages: a km range
    alone that fits packages in two of them is ambiguous and matches nothing; end places pick the section."""
    todo, seen, leaves = [cid], set(), []
    while todo:
        c = todo.pop()
        if c in seen or c not in cors:
            continue
        seen.add(c)
        if c in idx:
            leaves.append(c)
        todo.extend(cors[c].children)
    finder = PlaceFinder(text)
    res = {c: idx[c].match(text, finder) for c in leaves}
    res = {c: v for c, v in res.items() if v}
    if len(res) > 1:
        placed = {c: v for c, v in res.items() if any(h["placed"] for h in v)}
        if len(placed) == 1:
            res = placed
        else:
            return []
    return [h | {"corridor": c} for c, v in res.items() for h in v]


def _gn_key(s: str) -> str:
    return re.sub(r"[^a-z]", "", (s or "").lower())


def geonames_lookup(names: set[str], zip_path: Path | None = None) -> dict[str, list[tuple[float, float, str]]]:
    """{name key: [(lon, lat, state)]} for populated places (GeoNames class P) whose name / ASCII name / an
    alternate spelling in the dump matches one of `names` (letters only, case-insensitive). Streams IN.zip once."""
    import io
    import zipfile
    from . import places

    zp = zip_path or (places.ORIGINALS / "IN.zip")
    keys = {_gn_key(n) for n in names if _gn_key(n)}
    out: dict[str, list] = defaultdict(list)
    if not zp.exists() or not keys:
        return {}
    admin1 = {}
    a1 = zp.parent / "admin1CodesASCII.txt"
    if a1.exists():
        for line in a1.read_text(encoding="utf-8").splitlines():
            f = line.split("\t")
            if len(f) >= 2 and f[0].startswith("IN."):
                admin1[f[0][3:]] = f[1]
    with zipfile.ZipFile(zp) as z, z.open("IN.txt") as fh:
        for raw in io.TextIOWrapper(fh, encoding="utf-8"):
            f = raw.rstrip("\n").split("\t")
            if len(f) < 11 or f[6] not in ("P", "T", "S", "L"):
                continue
            names = [f[1], f[2], *[a for a in f[3].split(",") if a and len(a) < 40]] if f[3] else [f[1], f[2]]
            hit = {k for k in (_gn_key(n) for n in names) if k in keys}
            if not hit:
                continue
            st = _canon_state(admin1.get(f[10]))
            for k in hit:
                out[k].append((float(f[5]), float(f[4]), st, f[6]))
    # populated places first: a village beats a hill or a building of the same name
    return {k: sorted(v, key=lambda p: p[3] != "P") for k, v in out.items()}


_STATE_FIX = {"Orissa": "Odisha", "Uttaranchal": "Uttarakhand", "Pondicherry": "Puducherry", "Delhi": "Delhi",
              "NCT": "Delhi", "National Capital Territory of Delhi": "Delhi"}


def _canon_state(s: str | None) -> str | None:
    if not s:
        return None
    return _STATE_FIX.get(s, s)


def geocode_pair(a: str, b: str, states: list[str], length_km: float | None, gaz: dict) -> dict | None:
    """Straight line between the two end places when both are found in the project's state(s) and their distance
    fits the published length (0.35-1.1 x)."""
    if not length_km or length_km < 2:
        return None
    def cands(n):
        ps = [p for p in gaz.get(_gn_key(n), []) if not states or p[2] in states]
        pp = [p for p in ps if len(p) < 4 or p[3] == "P"]
        return pp or ps
    ca, cb = cands(a), cands(b)
    if not ca or not cb or len(ca) * len(cb) > 400:
        return None
    best = None
    for x in ca:
        for y in cb:
            d = haversine_km(x, y)
            if 0.35 * length_km <= d <= 1.1 * length_km + 1.0:
                score = abs(d - 0.8 * length_km)
                if best is None or score < best[0]:
                    best = (score, x, y, d)
    if best is None:
        return None
    _, x, y, d = best
    ambiguous = len(ca) > 1 or len(cb) > 1
    return {"geometry": {"type": "LineString", "coordinates": [[round(x[0], 5), round(x[1], 5)],
                                                               [round(y[0], 5), round(y[1], 5)]]},
            "places": [a, b], "straight_km": round(d, 1), "ambiguous": ambiguous}


_PLACE = r"[A-Z][a-z][A-Za-z.']+(?:\s+[A-Z][a-z][A-Za-z.']+){0,2}"
_PAIR_RES = (
    # "... of Kuakhia - Mangalpur section", "Hanumangarh to Kenchiyan section", "Goras to Shyampur Road section"
    re.compile(rf"(?<![A-Za-z])({_PLACE})\s*(?:-|–|—|\bto\b)\s*({_PLACE})\s+(?:section|road|stretch|corridor)\b"),
    # "from Km. 73.300 Bikapur to Km. 140.960 Patranga"
    re.compile(rf"\bkm\.?\s*[\d./+]+\s*\(?({_PLACE})\)?\s+to\s+km\.?\s*[\d./+]+\s*\(?({_PLACE})\)?", re.I),
    # "Kondamodu to Perecherla", "Siddipet-Elkathurthy" anywhere
    re.compile(rf"(?<![A-Za-z])({_PLACE})\s*(?:-|–|—|\bto\b)\s*({_PLACE})(?![A-Za-z])"),
)
_NOT_PLACE = re.compile(r"^(?:km|design|chainage|existing|lane|paved|shoulders?|section|construction|widening|"
                        r"strengthening|rehabilitation|upgradation|up|gradation|improvement|four|two|six|new|old|nh|"
                        r"national|highway|the|and|with|of|from|to|bypass|road|bridge|major|minor|state|district|"
                        r"package|pkg|phase|epc|ham|mode|configuration|carriageway|service|roads?|reconstruction|"
                        r"provision|providing|development|balance|work|works|part|left|right|side|hand)$", re.I)


def place_pairs(name: str | None) -> list[tuple[str, str]]:
    """End-place pairs a work's name may give, best first: endpoint_pair, then "A - B section" / "Km x A to Km y B" /
    "A to B" anywhere in the name (words that are not places, such as "Design" or "Paved", are dropped)."""
    out = []
    ep = endpoint_pair(name)
    if ep:
        out.append(ep)
    for rx in _PAIR_RES:
        for m in rx.finditer(name or ""):
            pair = []
            for g in m.groups():
                words = [w for w in g.split() if not _NOT_PLACE.match(w.strip(".'"))]
                pair.append(" ".join(words))
            a, b = pair
            if 3 <= len(a) <= 30 and 3 <= len(b) <= 30 and a.lower() != b.lower() and (a, b) not in out:
                out.append((a, b))
    return out[:4]


def record_nhs(r: dict) -> list[str]:
    """A record's NH numbers: its NH field, else the NH its name gives as the road worked on, else the one MoSPI's
    Flash Report gives its work (nh_report, registry.load_rows)."""
    from .audit import nh_from_name, parse_nh

    nhs = parse_nh(r.get("nh"))[0]
    return list(nhs) or nh_from_name(r.get("name")) or list(r.get("nh_report") or [])


def network_route(net, r: dict, a: str, b: str, gaz: dict) -> dict | None:
    """The record's NH on NHAI's NH network map between its two end places (GeoNames, in the record's states). The
    line must fit the published length (0.5-1.6 x; works shorter than 2 km are never drawn this way) or, without a
    length, be no longer than 2.5 x the straight distance; of several place candidates the one closest to the length
    wins (`ambiguous` when there was a choice)."""
    states = r.get("states") or []
    length = r.get("length_km")
    if length is not None and length < 2:
        return None  # a bridge, flyover or other structure: its place on a long stretch is not known

    def cands(n):
        ps = [p for p in gaz.get(_gn_key(n), []) if not states or p[2] in states]
        pp = [p for p in ps if len(p) < 4 or p[3] == "P"]
        return (pp or ps)[:8]
    ca, cb = cands(a), cands(b)
    if not ca or not cb:
        return None
    best = None
    for nh in record_nhs(r):
        if nh not in net.by_nh:
            continue
        for x in ca:
            for y in cb:
                straight = haversine_km(x, y)
                if straight < 1.0 or straight > 600:
                    continue
                rt = net.route(nh, x, y)
                if rt is None:
                    continue
                km = rt["km"]
                if length:
                    if not (0.5 * length <= km <= 1.6 * length + 1.0):
                        continue
                    key = abs(km - length)
                elif km > 2.5 * straight + 5:
                    continue
                else:
                    key = sum(rt["snap_km"])
                if best is None or key < best[0]:
                    best = (key, nh, rt, x, y)
    if best is None:
        return None
    _, nh, rt, x, y = best
    coords = [[round(c[0], 5), round(c[1], 5)] for c in rt["coordinates"]]
    return {"geometry": {"type": "LineString", "coordinates": coords}, "nh": nh,
            "ambiguous": len(ca) > 1 or len(cb) > 1,
            "inputs": {"places": [a, b], "nh": nh, "route_km": round(rt["km"], 1), "snap_km": list(rt["snap_km"]),
                       "segments": rt["segments"][:50], "network": NN_LAYER, "network_snapshot": net.snapshot}}


NN_LAYER = "NHAI Data Lake nh_network_of_india_new"


def approximate_routes(eng, log=print) -> dict:
    """Approximate routes for route-less packages: corridor chainage interpolation, else along the work's NH on NHAI's
    NH network map between two places of its name (nh_network.py), else a straight line between GeoNames end places.
    Replaces corridor_routes."""
    from . import enrich_store as es, registry

    with eng.connect() as conn:
        rows = {r["id"]: r for r in registry.load_rows(conn, present_only=True) if r["agency"] in ("NHAI", "MoRTH", "NHIDCL")}
        cors = load(conn)
    out: dict[str, dict] = {}
    # 1. along corridors (each chain separately; every corridor level, most specific first)
    for c in sorted(cors.values(), key=lambda c: c.parent_id is None):
        chains = defaultdict(list)
        for m in c.members:
            r = rows.get(m["registry_id"])
            if r is None or m.get("km_from") is None or m.get("role") != "works":
                continue
            chains[m.get("chain") or "main"].append({"rid": m["registry_id"], "km_from": m["km_from"], "km_to": m["km_to"],
                                                     "geometry": json.loads(r["geometry"]) if r.get("geometry") else None})
        for chain, pk in chains.items():
            for rid, res in interpolate_gaps(pk).items():
                if rid in out:
                    continue
                a0, a1 = res["anchors"]
                out[rid] = {"method": "corridor_chainage", "geometry": res["geometry"], "confidence": 0.5,
                            "note": plain.t("route.approx.chainage", a=_pkg_name(rows.get(a0)), b=_pkg_name(rows.get(a1))),
                            "inputs": {**res, "corridor": c.id, "chain": chain}}
        seqs = defaultdict(list)
        for m in c.members:
            r = rows.get(m["registry_id"])
            if r is None or m.get("role") != "works" or m.get("package_no") is None:
                continue
            seqs[m.get("chain") or "main"].append({"rid": m["registry_id"], "number": m["package_no"],
                                                   "length_km": r.get("length_km"),
                                                   "geometry": json.loads(r["geometry"]) if r.get("geometry") else None})
        for chain, pk in seqs.items():
            for rid, res in interpolate_sequence(pk).items():
                if rid in out:
                    continue
                a0, a1 = res["anchors"]
                out[rid] = {"method": "corridor_sequence", "geometry": res["geometry"], "confidence": 0.4,
                            "note": plain.t("route.approx.sequence", a=_pkg_name(rows.get(a0)), b=_pkg_name(rows.get(a1))),
                            "inputs": {**res, "corridor": c.id, "chain": chain}}
    # 2. end places (GeoNames): along the record's own NH on NHAI's NH network map when the network has that NH and
    #    both places lie on it (nh_network.py), else a straight line between them
    from . import nh_network as NN

    with eng.connect() as conn:
        net = NN.load(conn)
    want = {}
    for rid, r in rows.items():
        if r.get("geometry") or rid in out:
            continue
        pairs = place_pairs(r.get("name")) if net.by_nh else []
        ep = endpoint_pair(r.get("name"))
        if pairs or ep:
            want[rid] = (pairs, ep)
    gaz = geonames_lookup({n for ps, ep in want.values() for p in [*ps, *([ep] if ep else [])] for n in p})
    for rid, (pairs, ep) in want.items():
        r = rows[rid]
        for a, b in pairs:
            res = network_route(net, r, a, b, gaz)
            if res is not None:
                out[rid] = {"method": "nh_network", "geometry": res["geometry"],
                            "confidence": 0.35 if res["ambiguous"] else 0.45,
                            "note": plain.t("route.approx.nh_network", nh=res["nh"], a=a, b=b), "inputs": res["inputs"]}
                break
        if rid in out or not ep:
            continue
        a, b = ep
        res = geocode_pair(a, b, r.get("states") or [], r.get("length_km"), gaz)
        if res is None:
            continue
        out[rid] = {"method": "endpoints_geonames", "geometry": res["geometry"],
                    "confidence": 0.25 if res["ambiguous"] else 0.35,
                    "note": plain.t("route.approx.endpoints", a=a, b=b), "inputs": res}
    now = db.now_iso()
    with eng.begin() as conn:
        conn.execute(es.corridor_routes.delete())
        for rid, v in out.items():
            conn.execute(es.corridor_routes.insert().values(
                registry_id=rid, public_id=rows[rid]["public_id"], method=v["method"], geometry=db.dumps(v["geometry"]),
                confidence=v["confidence"], note=v["note"], inputs=db.dumps(v["inputs"]), updated_at=now))
    routeless = {a: sum(1 for r in rows.values() if r["agency"] == a and not r.get("geometry")) for a in ("NHAI", "MoRTH", "NHIDCL")}
    stats = {"approx_routes": len(out), "by_method": dict(Counter(v["method"] for v in out.values())),
             "routeless": routeless,
             "nhai_routeless_with_approx": sum(1 for rid in out if rows[rid]["agency"] == "NHAI")}
    log(f"[corridors] approximate routes: {stats}")
    return stats


def _pkg_name(r: dict | None) -> str:
    if not r:
        return "?"
    pm = package_marker(r.get("name"))
    return pm["label"] or (r.get("name") or "")[:60]


# ---------------------------------------------------------------------------
# tender linking (tender_link hook)
# ---------------------------------------------------------------------------

def _phrase(name: str) -> str | None:
    """'Ahmedabad–Dholera Expressway' -> regex 'ahmedabad\\W{1,5}dholera' (the end places, any separator)."""
    base = re.sub(r"\s+(?:Expressway|National Corridor|Economic Corridor|Inter-Corridor Route|Feeder Route|"
                  r"connectivity roads|Greenfield Alignment.*|section.*)$", "", name, flags=re.I)
    places = [p.strip() for p in re.split(r"[–—\-/]| to ", base) if p.strip()]
    places = [re.sub(r"\(.*?\)", "", p).strip() for p in places]
    places = [p for p in places if len(p) >= 3]
    if len(places) < 2:
        return None
    return r"\W{1,6}(?:to\W+)?".join(re.escape(p) for p in places[:2])


# "from jn. with SH-63 ... to jn with NE1 nr Dodaka": a road the work ends at is not the road worked on
NOT_AT_JUNCTION = r"\b(?:jn|junction)\.?\s*(?:with|of)?\s*$"


def tender_targets(engine) -> list:
    """Provider for tender_link (`[linking] providers` in config/portals.toml): one Target per corridor."""
    from . import enrich_store as es
    from .tender_link import Target

    es.ensure_tables(engine)
    with engine.connect() as conn:
        cors = load(conn)
    out = []
    for c in cors.values():
        terms = []
        cfg = c.config or {}
        terms += cfg.get("tender_terms") or []
        ph = _phrase(c.name)
        if ph:
            terms.append(ph)
        for a in c.aliases:
            if re.fullmatch(r"[A-Z]{2,5}", a):  # an acronym (VME, DME): whole word, upper case in the title
                terms.append(rf"(?-i:\b{a}\b)")
        if not terms:
            continue
        nhai = any(m["registry_id"].startswith("nhai:") for m in c.members)
        out.append(Target(project_id=c.id, terms=list(dict.fromkeys(terms)), not_after=NOT_AT_JUNCTION,
                          orgs=[r"National Highways Authority of India"] if nhai else [],
                          states=c.states if 0 < len(c.states) <= 3 else [], sectors=[], name=c.name))
    return out


_TENDER_PKG = re.compile(r"(?:pkg|package)\s*[-–:#.]?\s*(?:no\.?\s*)?([IVXLC]{1,6}|\d{1,3})(?![A-Za-z0-9])", re.I)
BALANCE = re.compile(r"balance works?|risk (?:and|&) cost|re-?tender|\b2nd call\b|\bsecond call\b|terminated", re.I)


def match_package(text: str, members: list[dict], rows: dict[str, dict]) -> tuple[str | None, list[str]]:
    """The corridor package a tender names: package number, km range overlap, or both end places (spelling-
    tolerant: 'Dodaka' = 'Dodka'). Reasons start with 'package ', 'km ' or 'places ' (tender_events reads them)."""
    reasons = []
    t = " ".join((text or "").split())
    m = _TENDER_PKG.search(t)
    num = None
    if m:
        raw = m.group(1).upper()
        num = roman_to_int(raw) if re.fullmatch(r"[IVXLC]+", raw) else int(raw)
    krs = km_ranges(t)
    finder = PlaceFinder(t)
    scored = []
    for mem in members:
        r = rows.get(mem["registry_id"]) or {}
        s, why = 0.0, []
        if num is not None and mem.get("package_no") == num:
            s += 0.5
            why.append(f"package {mem.get('package_label')}")
        if krs and mem.get("km_from") is not None:
            for kr in krs:
                lo, hi = max(kr[0], mem["km_from"]), min(kr[1], mem["km_to"])
                span = min(kr[1] - kr[0], mem["km_to"] - mem["km_from"]) or 1
                if hi > lo and (hi - lo) / span >= 0.6:
                    s += 0.4
                    why.append(f"km {kr[0]:g}–{kr[1]:g} within {mem['km_from']:g}–{mem['km_to']:g}")
                    break
        pair = endpoint_pair(r.get("name"))
        if pair and all(finder.find(p) is not None for p in pair):
            s += 0.4
            why.append(f"places {pair[0]}, {pair[1]}")
        if s:
            scored.append((s, mem["registry_id"], why))
    ends = re.search(r"\b(start(?:ing)?|end(?:ing)?)\s+point\b", t, re.I)
    ranged = [m for m in members if m.get("km_from") is not None and m.get("chain") == "main" and m.get("role") == "works"]
    if ends and ranged:  # "Interchange at Starting Point of ... Expressway": the first / last package
        first = ends.group(1).lower().startswith("start")
        m = min(ranged, key=lambda m: m["km_from"]) if first else max(ranged, key=lambda m: m["km_to"])
        scored.append((0.65, m["registry_id"], [f"{'start' if first else 'end'} point of the corridor "
                                               f"(km {m['km_from']}–{m['km_to']})"]))
    if not scored:
        return None, reasons
    scored.sort(key=lambda x: -x[0])
    if scored[0][0] >= 0.4 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.2):
        return scored[0][1], scored[0][2]
    return None, reasons


def link_packages(engine, log=print) -> dict:
    """Corridor-level tender links -> the package the tender names (linker `corridor_packages`): accepted
    `corridors` links whose text names a package number / km range / both end places of one package. Writes
    tender_project_links rows through tender_link.write_links."""
    from . import enrich_store as es, registry
    from .tender_link import load_tenders, write_links

    es.ensure_tables(engine)
    with engine.connect() as conn:
        cors = load(conn)
        rows = {r["id"]: r for r in registry.load_rows(conn, present_only=True)}
        links = conn.execute(select(db.tender_project_links).where(
            db.tender_project_links.c.linker == "corridors")).mappings().all()
        tv = {t.tender_id: t for t in load_tenders(conn, db.tenders.c.tender_id.in_([l["tender_id"] for l in links]))} \
            if links else {}
    idx = span_indexes(cors, rows)
    out = []
    for l in links:
        if l["status"] != "accepted" or l["project_id"] not in cors or l["tender_id"] not in tv:
            continue
        c = cors[l["project_id"]]
        text = tv[l["tender_id"]].text
        rid, why = match_package(text, c.members, rows)
        hits = [(rid, why)] if rid else []
        if not hits:
            # a stretch over several packages ("Bhamaiya to Dodka", "km 780.920 to km 844.382"): each package in
            # the tender's state (a corridor's state sections can share km figures)
            st = tv[l["tender_id"]].state
            hits = [(h["registry_id"], h["reasons"]) for h in span_match(c.id, text, cors, idx)
                    if h["registry_id"] in rows and (not st or not rows[h["registry_id"]].get("states")
                                                     or st in rows[h["registry_id"]]["states"])]
        bal = ["balance work / re-tender"] if BALANCE.search(tv[l["tender_id"]].title) else []
        for rid, why in hits:
            out.append({"tender_id": l["tender_id"], "project_id": rows[rid]["public_id"], "registry_id": rid,
                        "score": min(1.0, round(l["score"] + 0.1, 3)), "status": "accepted",
                        "reasons": [f"corridor {c.id}", *why, *bal]})
    with engine.begin() as conn:
        res = write_links(conn, "corridor_packages", out)
    log(f"[corridors] package-level tender links: {res}")
    return res
