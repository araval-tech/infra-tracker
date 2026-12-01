"""Stretch groups: highway records that cover the same stretch of road, the kind of work each record is, and which
record of a group stands for the stretch (its lead). Pure functions over plain dicts (registry rows as
`registry.load_rows` returns them, plus the card status key as "status"); citizen_export puts the result on the min
rows (wc, grp, lead) and the project cards (work_class, stretch). Contract: app/public/data/DATA_CONTRACT.md (2.22).

Why: NHAI lists every contract on a stretch as its own record. Ahmedabad-Godhra (NH-47, formerly NH-59, km 4.2-122.42)
has four: the 4-laning (BOT, 2010), a repair-with-overlay contract (2021), annual maintenance with incident management
(2023) and a repair at the risk and cost of a defaulting contractor (2024). Drawn one by one they are four lines on the
same road; grouped, the 4-laning stands for the stretch and the others are listed on its card.

Kind of work (work_class), the first rule that applies:
  1. the name says safety or other: the earliest of the name's work words is a safety word (road safety, safety
     measures, crash barrier, signage, delineators, sharp curves ...) or an "other" word (consultancy, supervision,
     DPR, feasibility, survey, land acquisition, toll / fee plaza, ATMS, ITS, weigh-in-motion, wayside amenities, truck
     lay-bye, plantation, lighting ...); a black spot / accident-prone spot anywhere in the name makes it safety
     ("Widening of 6m culvert ... to remove black spot" is a safety work, not a widening)
  2. maintenance mode: OMT / PBMC / O&M (builders_export.MAINTENANCE_MODES, the MIS lists' split) or TOT
     (toll-operate-transfer: the concessionaire operates and maintains a built road). "4L Tambaram to Tindivanam ...
     (mode OMT)" is the O&M contract of that 4-lane road, not a 4-laning. Not "(Under TOT)" in a name: a flyover built
     on a stretch under TOT is construction
  3. cost per km (5 km or more, the cost unit not in doubt): NHAI "Routine/Regular Maintenance Works" under 1 crore
     per km is maintenance (no construction contract costs that little: "Rehabilitation and Up-Gradation of 4L Zirakpur
     to Patiala", 16.2 crore for 50 km); a main works mode (EPC, HAM, BOT, annuity, DBFOT) at 8 crore per km or more is
     construction even when the name reads as maintenance ("Km 367.000 (Adloor Yellareddy) to Km 447.000 and
     Improvement, Operation & Maintenance of ...", BOT annuity, 19 crore per km)
  4. the name's earliest work word: maintenance (O&M, operation and maintenance, maintenance, repair, routine,
     periodic, incident management (IM), one-time / short-term improvement, PBMC, flood damage, landslide / slope
     protection ...) or construction (2L / 4L / 6L, n-laning, widening, W&S, upgradation, greenfield, new road,
     realignment, balance works, reconstruction, bridge, ROB / RUB, flyover, underpass, tunnel, interchange, culvert;
     a concession's "Development, Maintenance and Operation" / "Construction and maintenance of"). Pavement words
     (strengthening, overlay, resurfacing, renewal, white topping, IRQP, rehabilitation) are maintenance unless a lane
     / widening word is joined to them as another work ("Strengthening and widening", "Rehabilitation and
     up-gradation", "Rehabilitation to 2L/4L-PS" are construction; "Strengthening of 2/4L of Kerala Border - Kollegal",
     "Strengthening and Major Maintenance of 4L PS ..." and "Design & Construction using Thin White Topping" are
     maintenance). A lane word after "existing" names the road, not the work. Text from "including" / "excluding" /
     "along with" on is left out ("Four laning ... including routine maintenance" is construction). "Risk and cost"
     alone decides nothing: a repair at risk and cost is maintenance (repair), balance work at risk and cost is
     construction (balance works)
  5. NHAI "Routine/Regular Maintenance Works" without a work word in the name: construction when it cost 3 crore per
     km or more, or 1 crore per km in a main works mode: NHAI files the original construction contract of a stretch
     now under O&M under this type ("Jhansi - Lalitpur section 1/2", BOT annuity, 2006; "Guwahati Bypass (Jalukbari -
     Khanapara)", item rate, 2000); else maintenance ("NH Connectivity to ICTT Vallarpadam", item rate, 2024, no cost)
  6. NHAI "Regular Civil Works" -> construction
  7. a weak word in the name: improvement, construction, development, a road's name (bypass, expressway, ring road,
     link road, connectivity) -> construction
  8. a lane configuration given (MoRTH / NHIDCL "2L PS"), a main works mode or an award date -> construction
  9. otherwise "other" (not clearly any of the above: MoRTH records named by an NH's gazette route, "NH 134")
The name is read first, then the package name, then the description (MoRTH / NHIDCL: the full work description), the
first text with a decisive work word winning; a gazette route text ("The highway starting from its junction ...") is
not read.

Same stretch, for a pair of records (a, b): the share of a's stretch that b covers (fa) and the share of b's that a
covers (fb), by the first of:
  geometry   both have a usable route geometry: the share of each line within ~100-250 m of the other (100 m grid
             cells; a cell counts when the other line passes through it or a neighbouring cell). Any agencies (MoRTH's
             PMIS and NHAI often list one stretch twice). Not when the two give different NH numbers (a few records
             carry another stretch's line: NHAI's "6L of Handia to Varanasi" has the line of "4L PS of Prayagraj to
             UP/MP Border"), not for two spot works (both lines under ~1 km), not for one line copied onto another
             record (same geometry hash, no shared place). A line far longer than its record (over 3x its length + 10
             km) is the whole road, not the work, and is not used.
  km         otherwise: the same agency, a shared state, km ranges, a shared NH number (or, an NH field being
             sometimes wrong, two shared places and the same range within 2 km at both ends: "Diwancheruvu -
             Siddhantham from km 901.500 to km 950.542" on NH-216A and the same "under TOT Bundle - 1" on NH-16), and
             nothing that says they are two roads. NH numbers are today's: the numbers the field and name give as
             current, and for one that is no current NH in the record's state (config/nh_list.toml, MoRTH's 2019 list
             + 2024 state lists), today's number there as another record of the registry gives it ("NH-47 (Old
             NH-59)", or the old-number field).
             In Gujarat NH-59 is no current NH (it runs in Odisha), so "of NH-59" there is NH-47. A number current in
             the state is never re-read, and numbers written as old ("NH-52 (Old NH-11)") are not matched (in Rajasthan
             old NH-11 is NH-52 while today's NH-11 was old NH-15). Two roads, not one, when: both give old numbers and
             they differ (today's NH-16 joins old NH-6 and NH-60, each with its own km); one name is about a bypass /
             ring road / greenfield road or a bypassed town portion and the other is not; both name places and share
             none (renamed cities count as one: Prayagraj = Allahabad); for two construction contracts, the package
             numbers differ, one is a spur, or each names two or more places and they share fewer than two ("Indore -
             Harda (Pkg-I)" and "Harda - Betul (Pkg-I)", both from km 0). km ranges: the name / package name /
             description, the part before "including" when it gives one ("from km 4.200 to km 122.420", "(km 48.580)
             to Sargaon (km 91.026)"), and MoRTH's chainage field ("248.400 - 310.000"); a range over 3x the record's
             length + 10 km is a misread (two numberings) and dropped, unless the name says the works are spread
             ("several locations", "balance work", "intermittent"). Works spread over a section cover of another
             record only their length over their range ("Balance work of Panikoili Rimoli Section from Km 0 to 163",
             21 km of work, covers 13 % of a 60 km package).
  upc        otherwise: one NHAI / NHIDCL project section (the id's project and section codes: nhai-n-04011-04002-pb
             and nhai-n-04011-04005-pb) and the same length within 5 %, with nothing that says they are two roads (as
             above) and no km ranges that disagree: a contract re-awarded after a termination ("6L of Southern Ludhiana
             bypass", 25.24 km, terminated in 2022, and "Development of 6-lane Greenfield Southern Ludhiana Bypass",
             25.24 km, being built), or one stretch named once with km and once without ("Balance work of Gwalior -
             Jhansi section"). Shares: the shorter length over the longer, both ways.
  name       otherwise: the same agency, a shared state, no NH numbers that differ, and the same name (letters and
             digits only, case ignored, 8 characters or more): two records named "NH Connectivity to ICTT Vallarpadam".
Place words come from the name (tender_link.endpoints); two spellings of one place match (corridors.same_place, or the
same consonant skeleton: "Ichchapuram" = "Ichapuram").

Groups:
  - construction records group when they are the same stretch both ways: the shorter is covered >= 80 % and the
    longer >= 50 % ("80 % of the shorter" alone would put a 1 km ROB into the 120 km 4-laning around it, and an active
    ROB would then lead the stretch and hide its line). Groups are complete-linkage: every two construction records of
    a group are the same stretch (pairs joined strongest first). Consecutive packages of a corridor overlap at their
    ends only, and a long O&M contract over five packages is covered by none of them, so a corridor never chains into
    one blob.
  - a maintenance / safety / other record joins the construction group that covers >= 80 % of it (the one covering
    most; the lowest lead id on a tie): a blackspot fix, a repair, an O&M contract on a stretch whose construction
    record is listed.
  - the rest group among themselves on the both-ways rule (several maintenance contracts of one stretch).
Lead of a group, the first of:
  1. a construction record (then other, then maintenance, then safety): maintenance / safety leads only when the group
     has no construction record
  2. active: being built > awarded, not started > open to traffic with work left (PCC issued, CC pending); then the
     rest, a terminated contract last
  3. the main construction or widening contract: a lane / widening / upgradation word, or a main works mode (EPC,
     HAM, BOT, annuity, DBFOT)
  4. the latest: award date (LoA), else appointed date, else scheduled completion, else the sanction year in MoRTH's
     project id ("730-UP-2015-16-526"); a record approved but not yet awarded has none and sorts after the dated ones
     (the road that is there leads; "balance for award" after a termination still leads the terminated contract, 2.)
  5. the longer, then the id
The group id is the lead's id. State expressway records (UPEIDA, MSRDC ...) are classified but not grouped: their
parent / package records are parts of one expressway, and none shares a stretch with an NHAI / MoRTH / NHIDCL record.
"""

from __future__ import annotations

import json
import math
import re
import tomllib
from collections import Counter, defaultdict
from pathlib import Path

from . import config
from . import corridors as C
from . import nh as NH
from .builders_export import MAINTENANCE_MODES
from . import tender_link as TL
from .tender_link import stretch_ranges

WORK_CLASSES = ("construction", "maintenance", "safety", "other")
CLASS_RANK = {"construction": 0, "other": 1, "maintenance": 2, "safety": 3}
SAME_SHORT = 0.8  # the shorter record's share inside the longer (both ways rule)
SAME_LONG = 0.5   # the longer record's share inside the shorter (both ways rule)
COVER = 0.8       # a maintenance / safety / other record's share inside a construction record
HIGH_CR_PER_KM = 8.0  # no maintenance contract costs this much per km (a main works mode at this cost builds)
CELL_M = 100.0    # geometry grid cell (m); a cell counts as covered when the other line is in it or a neighbour
MAIN_MODES = ("epc", "ham", "bot_toll", "bot_annuity", "bot", "dbfot")
MAINT_TYPE = re.compile(r"maintenance", re.I)  # NHAI project_ty "Routine/Regular Maintenance Works"
CIVIL_TYPE = re.compile(r"regular\s+civil", re.I)
NH_LIST = config.REPO_ROOT / "config" / "nh_list.toml"

# ---------------------------------------------------------------------------------------------------- work class
_CUT = re.compile(r"\(?\s*\b(?:including|includes|inclusive\s+of|incl\.?|along\s*with|alongwith|excluding|except)\b",
                  re.I)
_ROUTE_TEXT = re.compile(r"^\s*the\s+highway\s+start", re.I)
_BLACKSPOT = re.compile(r"bla?c?k\s*-?\s*spots?|block\s+spots?|accident[- ]prone", re.I)
_PAVEMENT = re.compile(r"strengthen\w*|overlay|re-?\s?surfac\w*|renewal|white\s*-?\s*topping|\bTWT\b|\bIRQP\b|"
                       r"riding\s+quality|rehabilitat\w*|paver\s+blocks?|micro\s*-?\s*surfacing|re-?\s?carpet\w*", re.I)
# (kind, regex); kinds: other, safety, contract (maintenance by position), pavement (maintenance unless a capacity
# word comes first), capacity / structure (construction), weak (construction when nothing else decides)
_WORDS: list[tuple[str, re.Pattern]] = [
    ("other", re.compile(r"consultan\w*|cosultan\w*|supervision|\bD\.?P\.?R\b|"
                         r"detailed\s+(?:project|engineering)\s+report|"
                         r"feasibility|\bsurvey\b|investigation|safety\s+audit|authority\s+engineer|"
                         r"independent\s+engineer|"
                         r"project\s+management|land\s+acquisition|acquisition\s+of\s+land|land\s+plan|"
                         r"utility\s+shifting|toll\s+plaza|fee\s+plaza|"
                         r"toll\s+collection|user\s+fee|\bATMS\b|traffic\s+management\s+system|weigh[- ]?in[- ]?motion|"
                         r"way\s*-?\s*side\s+amenit\w*|truck\s+lay\s*-?\s*b[iy]e|rest\s+area|plantation|horticultur\w*|"
                         r"street\s*-?\s*light\w*|lighting|electrifi\w*|\bCCTV\b|equipment|estimate\s+cum\s+bid", re.I)),
    ("other", re.compile(r"\b(?:ITS|WIM|LA)\b")),  # abbreviations, upper case only ("its approaches" is no ITS)
    ("safety", re.compile(r"road\s+safety|safety\s+(?:measures?|works?|improvements?|devices?)|traffic\s+safety|"
                          r"crash\s+barriers?|metal\s+beam|w-?\s?beam|signages?|sign\s*-?\s*boards?|road\s+markings?|"
                          r"pavement\s+markings?|delineators?|road\s+studs?|rumble|speed\s+breakers?|traffic\s+calming|"
                          r"guard\s*-?\s*rails?|sharp\s+curves?", re.I)),
    ("contract", re.compile(r"\bO\s*&\s*M\b|\bO\s+and\s+M\b|operations?\s*(?:and|&)\s*maint\w*|maint[ae]n[ae]nce|"
                            r"\bOMT\b|\bTOT\b|\bPBMC\b|performance[- ]based|incident\s+management|repairs?\b|repairing|"
                            r"\bFDR\b|flood\s+damage\w*|restoration|periodic(?:al)?\b|routine\b|"
                            r"(?:short|one)\s*-?\s*time\s+improvement|short\s*-?\s*term\s+improvement|\bOTI\b|"
                            r"pot\s*-?\s*holes?|patch\s*-?\s*work|rectification|land\s*-?\s*slides?|slope\s+protection|"
                            r"protection\s+works?|erosion", re.I)),
    ("contract", re.compile(r"\b(?:RM|IM)\b")),  # routine maintenance / incident management, upper case only
    ("pavement", _PAVEMENT),
    ("capacity", re.compile(r"(?<![\w.])\d(?:\s*/\s*\d)?\s*-?\s*L\b(?!\s*/\s*C|\.\s*C\b)|"
                            r"\b(?:single|intermediate|two|four|six|eight|ten|\d{1,2})\s*(?:/\s*\w+\s*)?-?\s*"
                            r"lan(?:e|es|ing|ning|ned)\b|"
                            r"\blan(?:ing|ning)\b|widen\w*|\bW\s*&\s*S\b|up\s*-?\s*grad\w*|green\s*-?\s*field|"
                            r"new\s+(?:\w+\s+){0,2}(?:road|highway|alignment)|re-?\s?align\w*|missing\s+link|"
                            r"balance\s+works?|re-?\s?construct\w*|access[- ]controlled|"
                            r"construction\s+of\s+(?:a\s+)?new|"
                            # a concession's own words: "Development, Maintenance and Operation of ...", "Construction
                            # and maintenance of (i) Steel Superstructure Bridge"
                            r"\b(?:construct\w*|develop\w*|design|build\w*|const\.)\s*(?:,\s*|&\s*|and\s+)"
                            r"(?:\w+\s*(?:,\s*|&\s*|and\s+)){0,3}(?:operat\w*|maint\w*)", re.I)),
    ("structure", re.compile(r"\bbridges?\b|\bR\.?O\.?B\b|\bR\.?U\.?B\b|\bROR\b|\bFOB\b|fly\s*-?\s*overs?|"
                             r"over\s*bridge|"
                             r"under\s*-?\s*pass\w*|via\s*-?\s*duct|elevated|tunnels?|interchanges?|culverts?|causeway|"
                             r"grade\s+separat\w*|\b[LP]?VUP\b|\bPUP\b|cable[- ]stayed", re.I)),
    ("weak", re.compile(r"improvement|\bconstruction\b|\bconst\.|development|by\s*-?\s*pass|expressway|ring\s+road|"
                        r"link\s+road|connectivity|four\s+lane|two\s+lane", re.I)),
]
_EXISTING = re.compile(r"existing\s*(?:\S+\s*){0,2}$", re.I)


def _head(text: str) -> str:
    m = _CUT.search(text)
    return text[:m.start()] if m else text


def name_words(text: str | None) -> list[tuple[int, str]]:
    """[(position, kind)] of the work words in the head of a text (see the module text), earliest first. A lane word
    right after "existing" ("of existing 02 lane National Highway") names the road: weak."""
    t = " ".join((text or "").split())
    if not t or _ROUTE_TEXT.match(t):
        return []
    h = _head(t)
    out = []
    for kind, rx in _WORDS:
        for m in rx.finditer(h):
            k = kind
            if kind == "capacity" and _EXISTING.search(h[max(0, m.start() - 30):m.start()]):
                k = "weak"
            out.append((m.start(), k))
    if _BLACKSPOT.search(h):
        out.append((-1, "blackspot"))
    return sorted(out)


def name_class(text: str | None) -> tuple[str | None, bool]:
    """(class the name's work words give, decisive?). Decisive: a black spot, or the earliest other / safety /
    maintenance / construction word (pavement words: see the module text). Not decisive: only weak words."""
    ws = name_words(text)
    if not ws:
        return None, False
    if ws[0][1] == "blackspot":
        return "safety", True
    pos = [(p, k) for p, k in ws if k != "weak"]
    if not pos:
        return "construction", False
    p0, k0 = pos[0]
    if k0 in ("other", "safety"):
        return k0, True
    if k0 == "contract":
        return "maintenance", True
    if k0 in ("capacity", "structure"):
        return "construction", True
    # a pavement word first: construction only when a capacity word is joined to it as another work ("Strengthening
    # and widening", "Rehabilitation and up-gradation", "Rehabilitation to 2L/4L-PS"), not when it names the road the
    # work is on ("Strengthening of 2/4L of Kerala Border - Kollegal", "Strengthening & Maintenance of 2L PS")
    t = _head(" ".join((text or "").split()))
    m0 = _PAVEMENT.match(t, p0)
    end = m0.end() if m0 else p0
    for p, k in pos[1:]:
        if k == "contract":
            break
        if k == "capacity":
            between = t[end:p]
            if len(between) <= 30 and re.search(r"\band\b|&|,|/|\bcum\b|\bto\b", between, re.I) and \
                    not re.search(r"\b(?:of|for|on|in|at)\b", between, re.I):
                return "construction", True
            break
    return "maintenance", True


def _texts(r: dict) -> list[str]:
    out = []
    for t in (r.get("name"), r.get("package_name"), r.get("description"), (r.get("attrs") or {}).get("fullname")):
        if isinstance(t, str) and t.strip() and t not in out:
            out.append(t)
    return out


def _cost_per_km(r: dict) -> float | None:
    cost, km = r.get("cost_cr"), r.get("length_km")
    if not cost or not km or km < 5 or any("cost_unit" in str(f) for f in r.get("dq_flags") or []):
        return None
    return cost / km


def classify(r: dict) -> tuple[str, str]:
    """(work_class, rule) for one record; rule names the step of the module text that decided ("name", "mode",
    "cost_per_km", "nhai_type", "weak_word", "lanes", "default")."""
    found = [(t, *name_class(t)) for t in _texts(r)]
    decisive = next(((c, t) for t, c, d in found if d), (None, None))
    weak = next((c for _t, c, d in found if c and not d), None)
    if decisive[0] in ("safety", "other"):
        return decisive[0], "name"
    mode_raw = (r.get("mode_raw") or "").strip()
    mode = r.get("mode_key") or ""
    if (mode_raw and MAINTENANCE_MODES.match(mode_raw)) or mode in ("omt", "tot"):
        return "maintenance", "mode"
    ptype = r.get("project_type") or ""
    cpk = _cost_per_km(r)
    if MAINT_TYPE.search(ptype) and cpk is not None and cpk < 1.0:
        return "maintenance", "cost_per_km"
    if decisive[0] == "maintenance" and mode in MAIN_MODES and cpk is not None and cpk >= HIGH_CR_PER_KM:
        return "construction", "cost_per_km"
    if decisive[0]:
        return decisive[0], "name"
    if MAINT_TYPE.search(ptype):
        if cpk is not None and (cpk >= 3.0 or (mode in MAIN_MODES and cpk >= 1.0)):
            return "construction", "nhai_type"
        return "maintenance", "nhai_type"
    if CIVIL_TYPE.search(ptype):
        return "construction", "nhai_type"
    if weak:
        return weak, "weak_word"
    if r.get("lanes") or (r.get("lanes_raw") or "").strip() or mode in MAIN_MODES or r.get("loa_date"):
        return "construction", "lanes"
    return "other", "default"


def work_class(r: dict) -> str:
    return classify(r)[0]


def is_main(r: dict, cls: str | None = None) -> bool:
    """The main construction or widening contract: a construction record whose name has a lane / widening /
    upgradation word, or whose mode is a main works mode."""
    if (cls or work_class(r)) != "construction":
        return False
    if (r.get("mode_key") or "") in MAIN_MODES:
        return True
    return any(k == "capacity" for t in _texts(r) for _p, k in name_words(t))


# ---------------------------------------------------------------------------------------------------- NH numbers
def load_current_numbers(path: Path | None = None) -> dict[str, set[str]]:
    """{state: NH numbers on MoRTH's list for it} from config/nh_list.toml ([[nh]] states, 2019, and the 2024
    [[supplement_state]] lists). Empty when the file is missing (then no number is re-read as an old one)."""
    p = path or NH_LIST
    try:
        d = tomllib.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, set[str]] = defaultdict(set)
    for e in d.get("nh") or []:
        n = NH.norm(e.get("number"))
        for s in e.get("states") or []:
            if n and s.get("state"):
                out[s["state"]].add(n)
    for s in d.get("supplement_state") or []:
        for x in s.get("nh") or []:
            if (n := NH.norm(x)):
                out[s.get("state")].add(n)
    return dict(out)


def _numbers(r: dict) -> tuple[set[str], set[str]]:
    """(numbers the record is on, old numbers it gives) from the field, the name and the old-number field."""
    texts = _texts(r)
    info = NH.info(r.get("nh"), texts[0] if texts else None, r.get("nh_old"))
    cur = set(info["numbers"])
    old = set()
    for x in info["from_name"]:
        (old if x["old"] else cur).add(x["nh"])
    for t in texts[1:]:
        for x in NH.from_name(t):
            (old if x["old"] else cur).add(x["nh"])
    return cur, old - cur


def renumbering(rows: list[dict]) -> dict[tuple[str, str], set[str]]:
    """{(state, old number): today's numbers} the registry itself states: a record giving today's number and an old
    one ("NH-47 (Old NH-59)", MoRTH's nhno_old)."""
    out: dict[tuple[str, str], set[str]] = defaultdict(set)
    for r in rows:
        cur, old = _numbers(r)
        if not cur or not old:
            continue
        for s in r.get("states") or []:
            for o in old:
                out[(s, o)] |= cur
    return dict(out)


def roads(r: dict, renum: dict | None = None, current: dict | None = None) -> set[str]:
    """The NH numbers the record is on today: the numbers its field and name give as current, and for one that is no
    current NH in the record's state, today's number there (the renumbering map). Old numbers the record gives as
    old ("NH-52 (Old NH-11)") are left out: in Rajasthan old NH-11 is today's NH-52 while today's NH-11 is old NH-15,
    and old NH-45 in Tamil Nadu went to three new numbers."""
    cur, _old = _numbers(r)
    out = set(cur)
    for n in cur:
        for s in r.get("states") or []:
            if current and s in current and n in current[s]:
                continue
            out |= (renum or {}).get((s, n), set())
    return out


_PLACE_STOP = {"risk", "cost", "item", "urgent", "bundle", "annual", "regular", "short", "term", "works", "various",
               "locations", "location", "special", "major", "minor", "intermittent", "scattered", "remaining", "left",
               "configuration", "divided", "carriageway", "rigid", "pavement", "flexible", "bituminous", "overlay",
               "strengthening", "total", "length", "repair", "repairs", "maintenance", "operation", "operations",
               "improvement", "management", "incident", "service", "services", "package", "packages", "contract",
               "mode", "rate", "basis", "nhai", "morth", "nhidcl", "india", "state", "district", "border", "phase"}


# renamed cities: both names stand for one place
_RENAMED = {"prayagraj": "alahabad", "ayodhya": "faizabad", "gurugram": "gurgaon", "bengaluru": "bangalore",
            "mysuru": "mysore", "belagavi": "belgaum", "kalaburagi": "gulbarga", "vijayapura": "bijapur",
            "hubbali": "hubli", "mangaluru": "mangalore", "shivamoga": "shimoga", "tumakuru": "tumkur",
            "puducherry": "pondicherry", "kochi": "cochin", "kozhikode": "calicut", "thiruvananthapuram": "trivandrum",
            "vadodara": "baroda", "mumbai": "bombay", "chennai": "madras", "kolkata": "calcutta",
            "sambhajinagar": "aurangabad", "dharashiv": "osmanabad", "ahilyanagar": "ahmednagar"}


def places(r: dict) -> set[str]:
    """Place words of the record's name (tender_link.endpoints, 4+ letters, contract and state words left out; a
    renamed city under its older name: Prayagraj = Allahabad)."""
    texts = _texts(r)
    out = set()
    for e in TL.endpoints(texts[0] if texts else None):
        for w in re.findall(r"[A-Za-z]{4,}", e):
            lw = w.lower()
            if lw not in TL._NOT_PLACE and lw not in _PLACE_STOP:
                k = C.place_key(w)
                out.add(_RENAMED.get(k, k))
    return out


def _skeleton(k: str) -> str:
    return k[:1] + re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiouyhw]", "", k[1:]))


def same_place(x: str, y: str) -> bool:
    """Two place keys for one place: equal, corridors.same_place (one vowel / h / y apart), or the same consonant
    skeleton ("Ichchapuram" = "Ichapuram")."""
    return x == y or C.same_place(x, y) or (len(x) >= 5 and len(y) >= 5 and _skeleton(x) == _skeleton(y))


def shared_places(a: set[str], b: set[str]) -> int:
    """How many places of a are also in b."""
    return sum(1 for x in a if any(same_place(x, y) for y in b))


def share_place(a: set[str], b: set[str]) -> bool:
    """Both name a place and one is the same, or either names none."""
    if not a or not b:
        return True
    return shared_places(a, b) > 0


# ---------------------------------------------------------------------------------------------------- km ranges
_BRACKET_KM = re.compile(r"\(\s*(?:km|ch)\.?\s*(\d{1,4}(?:[.+/]\d{1,3})?)\s*\)\s*(?:to|-|–)\s*[^()\d]{1,60}?"
                         r"\(\s*(?:km|ch)\.?\s*(\d{1,4}(?:[.+/]\d{1,3})?)\s*\)", re.I)
_FIELD_KM = re.compile(r"^\s*(\d{1,4}(?:[.+/]\d{1,3})?)\s*(?:-|–|to)\s*(\d{1,4}(?:[.+/]\d{1,3})?)\s*$", re.I)


def _km(s: str) -> float:
    m = re.fullmatch(r"(\d+)[+/](\d+)", s)
    return int(m.group(1)) + int(m.group(2)) / 10 ** len(m.group(2)) if m else float(s)


def km_ranges(r: dict) -> list[tuple[float, float]]:
    """km ranges the record gives: its name / package name / description (tender_link.stretch_ranges, the strict
    reader, and corridors.km_ranges; "Simga (km 48.580) to Sargaon (km 91.026)"; the part before "including" when it
    gives one) and MoRTH's chainage field."""
    out: list[tuple[float, float]] = []
    # a range far longer than the record ("Km 0.000 (Km 188.100 of NH-58) to Km 15.100", 15 km long) is two
    # numberings read as one; works spread over a section ("overlay work at several locations", "balance work")
    # may give the section's range with the length of the works
    km = r.get("length_km") or 0
    spread = bool(re.search(r"balance|locations?|stretches|intermittent|scattered|spots?|reaches",
                            " ".join(_texts(r)[:2]), re.I))
    longest = 1500 if spread or not km else 3 * km + 10

    def add(a, b):
        a, b = min(a, b), max(a, b)
        if b - a >= 0.01 and b - a <= longest and (round(a, 3), round(b, 3)) not in out:
            out.append((round(a, 3), round(b, 3)))
    def read(t):
        found = [(a, b) for a, b, _nh in stretch_ranges(t)] + list(C.km_ranges(t))
        for m in _BRACKET_KM.finditer(t):
            try:
                found.append((_km(m.group(1)), _km(m.group(2))))
            except ValueError:
                pass
        return found
    for t in _texts(r):
        if _ROUTE_TEXT.match(t):
            continue
        t = " ".join(t.split())
        # the ranges before "including" when there are any ("... from km 87 to km 170 including connecting link from
        # km 87 (NH-10) to km 348 (NH-71)"), else the whole text ("O&M including Incident Management of Rohtak-
        # Panipat section from km 0 to km 80.858")
        for a, b in read(_head(t)) or read(t):
            add(a, b)
    ch = (r.get("attrs") or {}).get("chainage")
    m = _FIELD_KM.match(str(ch)) if ch is not None else None
    if m:
        try:
            add(_km(m.group(1)), _km(m.group(2)))
        except ValueError:
            pass
    return out


def _merge(rs):
    out = []
    for a, b in sorted(rs):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def range_shares(ra, rb) -> tuple[float, float]:
    """(share of ra's km inside rb, share of rb's km inside ra), over the union of each record's ranges."""
    ma, mb = _merge(ra), _merge(rb)
    la, lb = sum(b - a for a, b in ma), sum(b - a for a, b in mb)
    if la <= 0 or lb <= 0:
        return 0.0, 0.0
    ov = sum(max(0.0, min(b1, b2) - max(a1, a2)) for a1, b1 in ma for a2, b2 in mb)
    return ov / la, ov / lb


# ---------------------------------------------------------------------------------------------------- geometry
_KX, _KY = 111320.0, 110574.0
_ROW = 1_000_000  # cell key = column * _ROW + row (rows < 1e6 for lat < 90)
_NEIGH = [di * _ROW + dj for di in (-1, 0, 1) for dj in (-1, 0, 1)]


def _parts(g: dict | None) -> list[list]:
    if not g:
        return []
    if g.get("type") == "LineString":
        return [g.get("coordinates") or []]
    if g.get("type") == "MultiLineString":
        return g.get("coordinates") or []
    if g.get("type") == "GeometryCollection":
        return [p for x in g.get("geometries") or [] for p in _parts(x)]
    return []


def line_cells(geom, cell_m: float = CELL_M) -> tuple[set[int], float]:
    """(grid cells the line passes through, length in km). The grid: x = lon * 111.32 km * cos(lat), y = lat * 110.57
    km, cells of cell_m metres; each segment sampled every half cell."""
    g = json.loads(geom) if isinstance(geom, str) else geom
    cells: set[int] = set()
    length = 0.0
    for part in _parts(g):
        prev = None
        for pt in part:
            if not pt or len(pt) < 2:
                continue
            x = pt[0] * _KX * math.cos(math.radians(pt[1]))
            y = pt[1] * _KY
            if prev is None:
                cells.add(int(x // cell_m) * _ROW + int(y // cell_m))
            else:
                px, py = prev
                d = math.hypot(x - px, y - py)
                length += d
                n = max(1, int(d / (cell_m / 2)))
                for k in range(1, n + 1):
                    t = k / n
                    cells.add(int((px + (x - px) * t) // cell_m) * _ROW + int((py + (y - py) * t) // cell_m))
            prev = (x, y)
    return cells, length / 1000.0


def geometry_cells(rows: list[dict], cell_m: float = CELL_M) -> dict[str, set[int]]:
    """{id: grid cells} of the records whose route geometry can be compared: a line far longer than the record
    (more than 3x its length + 10 km; the length field, else the km its name gives: "A'bad-Dandi Route of NH-64
    (Package-1)", 16 km, carries 590 km of line) is the whole road, not the work, and is left out (the record then
    counts as one without a line)."""
    out = {}
    for r in rows:
        if not r.get("geometry"):
            continue
        cells, length = line_cells(r["geometry"], cell_m)
        km = r.get("length_km") or sum(b - a for a, b in _merge(km_ranges(r)))
        if cells and not (km and length > 3 * km + 10):
            out[_pid(r)] = cells
    return out


def geometry_shares(cells: dict[str, set[int]], min_share: float = 0.3) -> dict[tuple[str, str], float]:
    """{(a, b): share of a's cells with b in the cell or a neighbouring cell}, for pairs where that share is at least
    min_share."""
    index: dict[int, list[str]] = defaultdict(list)
    for k, cs in cells.items():
        for c in cs:
            index[c].append(k)
    out = {}
    for a, cs in cells.items():
        if not cs:
            continue
        cnt: Counter = Counter()
        for c in cs:
            near = set()
            for o in _NEIGH:
                near.update(index.get(c + o, ()))
            cnt.update(near)
        n = len(cs)
        for b, k in cnt.items():
            if b != a and k / n >= min_share:
                out[(a, b)] = k / n
    return out


# ---------------------------------------------------------------------------------------------------- pairs
def _pid(r: dict) -> str:
    return r.get("public_id") or r["id"]


def _name_key(r: dict) -> str | None:
    k = re.sub(r"[^a-z0-9]+", "", (r.get("name") or "").lower())
    return k if len(k) >= 8 else None


# a road with its own km: a bypass, ring road or greenfield road; the old road a bypass left ("bypassed section",
# "left over urban portion", "old alignment")
_BYPASS = re.compile(r"by\s*-?\s*pass(?:es)?\b|ring\s+road|green\s*-?\s*field", re.I)
_OLD_ROAD = re.compile(r"by\s*-?\s*passed|left\s*-?\s*(?:over|out)|urban\s+portion|old\s+alignment|de-?\s?scoped|"
                       r"city\s+portion|town\s+portion", re.I)
TINY_CELLS = 10  # a line through fewer grid cells (~1 km) is a spot work
_UPC = re.compile(r"(nhai-n-\d{5}-\d{2}|nhidcl-dn-\d{5}-\d{2})\d{3}-")


def old_numbers(r: dict, current: dict | None = None) -> set[str]:
    """The old NH numbers a record gives: written as old in its name ("(Old NH-45)", "old NH 11", the X of "NH-X (New
    NH-Y)", tender_link.old_numbers), its old-number field, or a number of its field / name that is no current NH in
    its state ("of NH-59" in Gujarat). Another road the name only mentions ("Link road ... (NH-2)") is not one."""
    texts = _texts(r)
    out = {NH.norm(x) for x in TL.old_numbers(_head(texts[0]) if texts else "")} | set(NH.numbers(r.get("nh_old")))
    cur, _old = _numbers(r)
    for n in cur:
        sts = [s for s in r.get("states") or [] if current and s in current]
        if sts and all(n not in current[s] for s in sts):
            out.add(n)
    return {x for x in out if x}


def pair_shares(rows: list[dict], *, renum: dict | None = None, current: dict | None = None,
                cells: dict[str, set[int]] | None = None,
                classes: dict[str, str] | None = None) -> dict[tuple[str, str], tuple[float, float, str]]:
    """{(a, b) with a < b: (share of a inside b, share of b inside a, "geometry" | "km" | "upc" | "name")} for every
    pair of records that overlap (see the module text)."""
    by = {_pid(r): r for r in rows}
    rd = {k: roads(r, renum, current) for k, r in by.items()}
    if cells is None:
        cells = geometry_cells(rows)
    geo_ids = {k for k, cs in cells.items() if cs and k in by}
    out: dict[tuple[str, str], tuple[float, float, str]] = {}
    # geometry: both have a line
    gs = geometry_shares({k: cells[k] for k in geo_ids})
    for (a, b), fa in gs.items():
        if a > b:
            continue
        fb = gs.get((b, a), 0.0)
        if rd[a] and rd[b] and not rd[a] & rd[b]:
            continue  # two records on different NH numbers: one carries the other's line
        if max(len(cells[a]), len(cells[b])) < TINY_CELLS:
            continue  # two spot works near each other are two works
        if by[a].get("geom_sha") and by[a].get("geom_sha") == by[b].get("geom_sha") and \
                not share_place(places(by[a]), places(by[b])):
            continue  # one line copied onto another stretch ("Silchar-Agartala" and "Karimganj to Sutarkhandi ...")
        out[(a, b)] = (fa, fb, "geometry")
    # km / name: same agency, a shared state; never when the two disagree on what road it is
    rng = {k: km_ranges(r) for k, r in by.items()}
    pl = {k: places(r) for k, r in by.items()}
    old = {k: old_numbers(r, current) for k, r in by.items()}
    heads = {k: _head(" ".join(((_texts(r) or [""])[0]).split())) for k, r in by.items()}
    # the road the name is about: up to its first km figure ("Four Laning of Jetpur - Gondal - Rajkot from km 117 to
    # km 175 and Widening of Rajkot Bypass" is not a bypass)
    subj = {k: re.split(r"(?i)\b(?:km|ch)\b\.?\s*\d", h, maxsplit=1)[0] for k, h in heads.items()}
    byp = {k: (bool(_BYPASS.search(h)), bool(_OLD_ROAD.search(h))) for k, h in subj.items()}
    pkg = {k: C.package_marker(h) for k, h in heads.items()}
    cons = {k: (classes[k] if classes and k in classes else work_class(r)) == "construction" for k, r in by.items()}
    # works spread over a section ("balance work ... from km 0 to km 163", 21 km of work): what they cover of
    # another record is scaled by their own length over the length of their range
    spread = {}
    for k, r in by.items():
        tot = sum(b - a for a, b in _merge(rng[k]))
        km = r.get("length_km") or 0
        spread[k] = min(1.0, km / tot) if tot and km else 1.0

    def same_road(a, b) -> bool:
        if old[a] and old[b] and not old[a] & old[b]:
            return False  # today's NH-16 joins old NH-6 and NH-60, each with its own km
        if byp[a] != byp[b]:
            return False  # a bypass / ring road / greenfield road, or a bypassed town road, has its own km
        if not share_place(pl[a], pl[b]):
            return False
        if cons[a] and cons[b]:
            # two construction contracts: another package or a spur is another stretch, and with two named places
            # each, both must be the same ("Indore - Harda (Pkg-I)" and "Harda - Betul (Pkg-I)" share Harda only)
            pa, pb = pkg[a], pkg[b]
            if (pa["number"] and pb["number"] and pa["number"] != pb["number"]) or pa["chain"] != pb["chain"]:
                return False
            if len(pl[a]) >= 2 and len(pl[b]) >= 2 and shared_places(pl[a], pl[b]) < 2:
                return False
        return True

    def same_range(a, b) -> bool:  # one km range each, the same within 2 km at both ends
        ma, mb = _merge(rng[a]), _merge(rng[b])
        return abs(ma[0][0] - mb[0][0]) <= 2 and abs(ma[-1][1] - mb[-1][1]) <= 2

    # a shared NH number, or (an NH field is sometimes wrong: "Diwancheruvu - Siddhantham from km 901.500 to km
    # 950.542" on NH-216A beside the same name "under TOT Bundle - 1" on NH-16) two shared places and the same range
    bucket: dict[tuple, set[str]] = defaultdict(set)
    for k, r in by.items():
        if rng[k]:
            for st in r.get("states") or []:
                bucket[(r["agency"], st)].add(k)
    done: set[tuple[str, str]] = set()
    for ks in bucket.values():
        ks = sorted(ks)
        for i, a in enumerate(ks):
            for b in ks[i + 1:]:
                if (a, b) in out or (a, b) in done or (a in geo_ids and b in geo_ids):
                    continue
                done.add((a, b))
                if not (rd[a] & rd[b] or (shared_places(pl[a], pl[b]) >= 2 and same_range(a, b))):
                    continue
                fa, fb = range_shares(rng[a], rng[b])
                fa, fb = fa * spread[b], fb * spread[a]
                if (fa > 0 or fb > 0) and same_road(a, b):
                    out[(a, b)] = (fa, fb, "km")
    # upc: one NHAI / NHIDCL project section (the id's project and section codes: nhai-n-04011-04002-pb and
    # nhai-n-04011-04005-pb) and the same length within 5 %: a contract re-awarded after a termination ("6L of
    # Southern Ludhiana bypass", 25.24 km, terminated, and "Development of 6-lane Greenfield Southern Ludhiana Bypass",
    # 25.24 km), or the same stretch named without km ("Balance work of Gwalior - Jhansi section"); never two
    # packages, a spur or two places apart (same_road), nor km ranges that disagree
    upc: dict[str, list[str]] = defaultdict(list)
    for k in by:
        m = _UPC.match(k)
        if m:
            upc[m.group(1)].append(k)
    for ks in upc.values():
        ks = sorted(ks)
        for i, a in enumerate(ks):
            for b in ks[i + 1:]:
                if (a, b) in out or (a in geo_ids and b in geo_ids):
                    continue
                la, lb = by[a].get("length_km") or 0, by[b].get("length_km") or 0
                if not la or not lb or abs(la - lb) > 0.05 * max(la, lb):
                    continue
                if rng[a] and rng[b] and min(range_shares(rng[a], rng[b])) < SAME_LONG:
                    continue
                if same_road(a, b):
                    f = min(la, lb) / max(la, lb)
                    out[(a, b)] = (f, f, "upc")
    # name: no NH numbers that differ, the same name
    names: dict[tuple, list[str]] = defaultdict(list)
    for k, r in by.items():
        nk = _name_key(r)
        if nk:
            names[(r["agency"], nk)].append(k)
    for ks in names.values():
        ks = sorted(ks)
        for i, a in enumerate(ks):
            for b in ks[i + 1:]:
                if (a, b) in out or (a in geo_ids and b in geo_ids):
                    continue
                if not set(by[a].get("states") or []) & set(by[b].get("states") or []):
                    continue
                if rd[a] and rd[b] and not rd[a] & rd[b]:
                    continue
                if rng[a] and rng[b] and min(range_shares(rng[a], rng[b])) < SAME_LONG:
                    continue
                out[(a, b)] = (1.0, 1.0, "name")
    return out


def same_stretch(fa: float, fb: float) -> bool:
    """Both ways: the shorter's share >= 80 % and the longer's >= 50 % (the shorter has the larger share)."""
    return max(fa, fb) >= SAME_SHORT and min(fa, fb) >= SAME_LONG


# ---------------------------------------------------------------------------------------------------- lead
STATUS_TIER = {"under_construction": 0, "awarded_not_started": 1, "open_to_traffic": 2,
               "approved_not_awarded": 3, "completed": 3, "not_published": 3, "terminated": 4}


def status_of(r: dict) -> str:
    return r.get("status") or r.get("status_key") or "not_published"


def order_date(r: dict) -> str:
    """Award date (LoA), else appointed date, else scheduled completion, else the sanction year in MoRTH's project
    id; "" when nothing is known (a record approved but not yet awarded has no award date)."""
    for k in ("loa_date", "appointed_date", "scheduled_completion_date"):
        if r.get(k):
            return str(r[k])[:10]
    m = re.search(r"-((?:19|20)\d\d)-\d\d-", str((r.get("attrs") or {}).get("pid") or ""))
    return m.group(1) if m else ""


def year_of(r: dict) -> int | None:
    """Award year, else scheduled-completion year (the "year" listed beside the other records of a group)."""
    for k in ("loa_date", "scheduled_completion_date"):
        v = str(r.get(k) or "")
        if re.match(r"(?:19|20)\d\d", v):
            return int(v[:4])
    return None


def lead_key(r: dict, cls: str | None = None) -> tuple:
    """Sort key: the lead of a group sorts first (see the module text)."""
    cls = cls or work_class(r)
    d = order_date(r)
    return (CLASS_RANK[cls], STATUS_TIER.get(status_of(r), 3), 0 if is_main(r, cls) else 1,
            tuple(-ord(ch) for ch in d) + (1,), -(r.get("length_km") or 0.0), _pid(r))


# ---------------------------------------------------------------------------------------------------- groups
def _complete_link(ids: list[str], edges: list[tuple[str, str, float, float]], ok) -> list[set[str]]:
    """Clusters joined strongest edge first, two clusters only when every cross pair passes `ok`."""
    cl = {k: {k} for k in ids}
    for a, b, *_ in sorted(edges, key=lambda e: (-min(e[2], e[3]), -max(e[2], e[3]), e[0], e[1])):
        ca, cb = cl[a], cl[b]
        if ca is cb:
            continue
        if all(ok(x, y) for x in ca for y in cb):
            ca |= cb
            for k in cb:
                cl[k] = ca
    seen, out = set(), []
    for k in ids:
        if id(cl[k]) not in seen:
            seen.add(id(cl[k]))
            out.append(cl[k])
    return out


def build_groups(rows: list[dict], *, renum: dict | None = None, current: dict | None = None,
                 cells: dict[str, set[int]] | None = None, shares: dict | None = None,
                 classes: dict[str, str] | None = None) -> list[dict]:
    """Groups of two or more records on the same stretch: [{"id": the lead's id, "lead", "members": ids lead first,
    "classes": {id: work_class}, "how": {id: "geometry" | "km" | "upc" | "name"} (how each member met the group)}].
    `current`: load_current_numbers() (None: no number is re-read as an old one); `renum`, `cells`, `shares`,
    `classes`: computed here when not given."""
    by = {_pid(r): r for r in rows}
    if renum is None:
        renum = renumbering(rows)
    cls = classes if classes is not None else {k: work_class(r) for k, r in by.items()}
    sh = shares if shares is not None else pair_shares(rows, renum=renum, current=current, cells=cells, classes=cls)

    def share(a, b):  # (share of a inside b, share of b inside a)
        if a < b:
            x = sh.get((a, b))
            return (x[0], x[1]) if x else (0.0, 0.0)
        x = sh.get((b, a))
        return (x[1], x[0]) if x else (0.0, 0.0)

    def how(a, b):
        x = sh.get((min(a, b), max(a, b)))
        return x[2] if x else None

    def ok(a, b):
        return same_stretch(*share(a, b))

    cons = sorted(k for k in by if cls[k] == "construction")
    cset = set(cons)
    edges = [(a, b, fa, fb) for (a, b), (fa, fb, _h) in sh.items() if a in cset and b in cset and same_stretch(fa, fb)]
    clusters = [c for c in _complete_link(cons, edges, ok)]
    cl_of = {k: i for i, c in enumerate(clusters) for k in c}
    lead_of_cl = {i: min(c, key=lambda k: lead_key(by[k], cls[k])) for i, c in enumerate(clusters)}
    # maintenance / safety / other: into the construction group that covers most of it
    rest = sorted(k for k in by if cls[k] != "construction")
    joined: dict[str, int] = {}
    pairs_of: dict[str, list] = defaultdict(list)
    for p, v in sh.items():
        pairs_of[p[0]].append((p, v))
        pairs_of[p[1]].append((p, v))
    for m in rest:
        best = None
        for (a, b), (fa, fb, _h) in pairs_of.get(m, ()):
            c = b if a == m else a
            if c not in cset:
                continue
            f = fa if a == m else fb
            if f >= COVER:
                i = cl_of[c]
                cand = (-f, lead_of_cl[i])
                if best is None or cand < best[0]:
                    best = (cand, i)
        if best:
            joined[m] = best[1]
    for m, i in joined.items():
        clusters[i].add(m)
    left = [k for k in rest if k not in joined]
    lset = set(left)
    edges = [(a, b, fa, fb) for (a, b), (fa, fb, _h) in sh.items() if a in lset and b in lset and same_stretch(fa, fb)]
    clusters += _complete_link(left, edges, ok)
    out = []
    for c in clusters:
        if len(c) < 2:
            continue
        members = sorted(c, key=lambda k: lead_key(by[k], cls[k]))
        lead = members[0]
        hw = {}
        for k in members[1:]:
            h = [how(k, x) for x in members if x != k and how(k, x)]
            hw[k] = "geometry" if "geometry" in h else ("km" if "km" in h else (h[0] if h else None))
        out.append({"id": lead, "lead": lead, "members": members, "classes": {k: cls[k] for k in members}, "how": hw})
    out.sort(key=lambda g: g["id"])
    return out


def by_record(groups: list[dict]) -> dict[str, dict]:
    """{record id: its group} for every record in a group."""
    return {k: g for g in groups for k in g["members"]}


def stretch_block(pid: str, group: dict | None, info: dict[str, dict]) -> dict | None:
    """The card's `stretch` object (DATA_CONTRACT.md 2.22): on the lead {"lead": true, "others": [{id, name,
    work_class, status, year, agency}]}, on another member {"lead": false, "lead_id", "lead_name",
    "lead_work_class"}; None for a record alone. `info` = {id: {"name", "work_class", "status", "year", "agency"}}."""
    if not group or len(group["members"]) < 2:
        return None
    lead = group["lead"]
    if pid == lead:
        fields = ("name", "work_class", "status", "year", "agency")
        return {"lead": True, "others": [{"id": k, **{f: info[k].get(f) for f in fields}}
                                         for k in group["members"] if k != lead]}
    li = info[lead]
    return {"lead": False, "lead_id": lead, "lead_name": li.get("name"), "lead_work_class": li.get("work_class")}
