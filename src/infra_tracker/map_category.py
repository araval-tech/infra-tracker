"""Which on-map filter a project belongs to (contract 2.7): one rule, used by every exporter.

The citizen map filters on five categories:

    roads         NHAI / MoRTH / NHIDCL highway projects that are not expressways
    expressways   highway packages that are expressways, i.e. access-controlled (`expressway_via` says which rule):
                    corridor_kind   the package's corridor, or an ancestor through `parent`, has kind "expressway"
                                    (config/corridors.toml, or an NHAI code in the expressway programmes N/01, N/10)
                    official_list   the corridor (or an ancestor) is on MoRTH's list of greenfield expressways /
                                    access-controlled corridors (`[[access_controlled]]` in config/corridors.toml, each
                                    entry with its source; `name_patterns` narrow it when our grouping is broader)
                    access_controlled_name   the package's own name says "access controlled" / "access-controlled" /
                                    "access control" ("partial access control" does not count)
                    expressway_name the package's own name is an expressway ("Dwarka Expressway Pkg-III"), not a
                                    landmark it starts at, ends at, meets or runs along ("… ending before KMP
                                    Expressway", "junction with Yamuna Expressway")
                  "Greenfield" alone never counts: greenfield bypasses are ordinary roads.
    rail          Indian Railways line work and the Dedicated Freight Corridors (agency `rail` / `dfc`)
    metro         city metro lines (agency `metro`)
    fast          fast trains: high-speed rail (agency `hsr`, kind `high_speed`), semi-high-speed (kind
                  `semi_high_speed`) and the Namo Bharat RRTS (agency `rrts`)
    sh            state highways and major state road works (layer `state_highway`, contract 2.15): features in
                  geo/state_highways.geojson carry `cat: "sh"`
    city          major city road projects (layer `city_road`, contract 2.15): flyovers, ROBs, bridges, ring / elevated
                  roads; features in geo/city_roads.geojson carry `cat: "city"`
                  With the state-built expressways (`x: 1`, "expressways") these two form the "state & city roads"
                  grouping (state-city/index.json); each keeps its own rows, ids and category.

Highway features carry `x: 1` when they are expressway packages (absent otherwise); rail and metro features and rows
carry `cat`: "rail" | "fast" and "metro" | "fast".
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Callable, Iterable
from pathlib import Path

EXPRESSWAY_KIND = "expressway"
FAST = "fast"
STATE_HIGHWAY = "sh"
CITY_ROAD = "city"
STATE_CITY_GROUP = ("expressways", STATE_HIGHWAY, CITY_ROAD)  # sx keeps x: 1 / "expressways"
FAST_RAIL_AGENCIES = frozenset({"hsr"})
FAST_RAIL_KINDS = frozenset({"high_speed", "semi_high_speed"})
FAST_METRO_AGENCIES = frozenset({"rrts"})
VIA = ("corridor_kind", "official_list", "access_controlled_name", "expressway_name")

ACCESS_CONTROLLED = re.compile(r"\baccess[\s\-–]*control(?:led|ed)?\b", re.IGNORECASE)
PARTIAL = re.compile(r"\bpartial(?:ly)?\W*$", re.IGNORECASE)
# "Expressway(s)", "Express way", and NHAI's own misspellings ("Exeressway", "Expresway")
EXPRESSWAY_WORD = re.compile(r"\bex[a-z]{0,3}res{1,2}\s?ways?\b", re.IGNORECASE)
# words that introduce a place or road the package starts / ends at, meets, crosses or runs along: the package's own
# name is what comes before the first of them
LANDMARK = re.compile(
    r"\b(?:from|to|towards?|upto|up\s+to|till|near|before|after|beyond|ending|ends?|terminat\w*|starting|starts?|"
    r"junction|jn\.?|intersection|crossing|meeting|joining|connect\w*|link(?:ing)?|spur|via|along|on|at|with|"
    r"between|parallel|adjacent|beside|abutting|approach\w*|leading|bypassing)\b", re.IGNORECASE)


def rail_category(agency: str | None, kind: str | None) -> str:
    """'fast' for high-speed and semi-high-speed rail, else 'rail' (Indian Railways works and the DFCs)."""
    return FAST if agency in FAST_RAIL_AGENCIES or kind in FAST_RAIL_KINDS else "rail"


def metro_category(agency: str | None) -> str:
    """'fast' for the Namo Bharat RRTS, else 'metro'."""
    return FAST if agency in FAST_METRO_AGENCIES else "metro"


def name_access_controlled(name: str | None) -> bool:
    """The name says the road is access-controlled ("Access Controlled", "access-controlled", "access control"),
    and not only partly ("Partial Access Controlled Highway")."""
    for m in ACCESS_CONTROLLED.finditer(name or ""):
        if not PARTIAL.search((name or "")[:m.start()]):
            return True
    return False


def own_name(name: str | None) -> str:
    """The part of a package name before the first landmark word ("from", "to", "junction", "connecting", …)."""
    s = name or ""
    m = LANDMARK.search(s)
    return s[:m.start()] if m else s


def name_is_expressway(name: str | None) -> bool:
    """The package's own name is an expressway (not an expressway it starts at, ends at or meets)."""
    return bool(EXPRESSWAY_WORD.search(own_name(name)))


def expressway_corridors(ids: Iterable[str], kind_of: Callable[[str], str | None],
                         parent_of: Callable[[str], str | None]) -> set[str]:
    """Corridor ids that are expressways: their own kind, or an ancestor's through `parent`, is "expressway"."""
    out: set[str] = set()
    for cid in ids:
        for k in chain_of(cid, parent_of):
            if kind_of(k) == EXPRESSWAY_KIND:
                out.add(cid)
                break
    return out


def chain_of(cid: str | None, parent_of: Callable[[str], str | None]) -> list[str]:
    """The corridor and its ancestors, most specific first (cycle-safe)."""
    out: list[str] = []
    while cid and cid not in out:
        out.append(cid)
        cid = parent_of(cid)
    return out


def load_official(path: Path | None = None) -> list[dict]:
    """`[[access_controlled]]` entries of config/corridors.toml: {corridor (citizen id), name_patterns [regex],
    widening_patterns [regex], part_of_listed, listed_as, source, source_url}. Corridor ids are given without the
    "corridor-" prefix in the file."""
    from .corridors import CONFIG_FILE, ID_PREFIX
    p = path or CONFIG_FILE
    if not p.exists():
        return []
    with open(p, "rb") as fh:
        raw = tomllib.load(fh)
    out = []
    for e in raw.get("access_controlled", []):
        cid = e["corridor"] if e["corridor"].startswith(ID_PREFIX) else ID_PREFIX + e["corridor"]
        out.append({**e, "corridor": cid, "patterns": [re.compile(x, re.IGNORECASE) for x in e.get("name_patterns", [])],
                    "widening": [re.compile(x, re.IGNORECASE) for x in e.get("widening_patterns", [])]})
    return out


def widens_listed_road(name: str | None, chain: list[str], official: list[dict]) -> bool:
    """A package of a listed corridor that widens an existing highway (`widening_patterns` of its entry): on MoRTH's
    list, but its own work is widening, never "New ... expressway" (Indore - Hyderabad's NH-161 packages)."""
    return any(p.search(name or "") for e in official if e["corridor"] in chain for p in e.get("widening", []))


# a new alignment says so in its name: "Construction of new ...", a ring road, a bypass ("Bypass for Dehradun", "Durg -
# Raipur Bypass Section"; not "Saharanpur bypass to Ganeshpur"), an expressway, greenfield. Not "elevated": an elevated
# road over an existing one is an upgrade (Delhi - Dehradun's Akshardham - EPE packages)
NEW_ALIGNMENT = re.compile(r"\bnew\b|ring\s*road|\bbypass\b(?!\s+to\b)|expressway|green\s*-?\s*field", re.I)
# ... but not a road named as a place the work starts or ends at ("Jn. with KMP Expressway", "dividing road on
# Faridabad - Ballabhgarh Bypass": Delhi - Faridabad - Sohna)
_PLACE_REF = re.compile(r"\b(?:jn\.?|junction)\s+with\b|\bdividing\s+road\s+on\b", re.I)


def new_alignment_word(name: str | None) -> str | None:
    """The word in a package's own name that says it is a new road, or None."""
    for m in NEW_ALIGNMENT.finditer(name or ""):
        if not _PLACE_REF.search((name or "")[max(0, m.start() - 45):m.start()]):
            return m.group(0)
    return None


def load_new_alignment(path: Path | None = None) -> list[dict]:
    """`[[new_alignment]]` entries of config/corridors.toml: corridors (or their packages, by name_patterns) that an
    outside source calls a new road on a new alignment: {corridor (citizen id), patterns, source, source_url}."""
    from .corridors import CONFIG_FILE, ID_PREFIX
    p = path or CONFIG_FILE
    if not p.exists():
        return []
    with open(p, "rb") as fh:
        raw = tomllib.load(fh)
    return [{**e, "corridor": e["corridor"] if e["corridor"].startswith(ID_PREFIX) else ID_PREFIX + e["corridor"],
             "patterns": [re.compile(x, re.IGNORECASE) for x in e.get("name_patterns", [])]}
            for e in raw.get("new_alignment", [])]


def keeps_widening(r: dict, chain: list[str], official: list[dict], new_alignment: list[dict] | None = None) -> bool:
    """A "Widening" package of an expressway corridor stays "Widening" unless something says it is a new road: NHAI's
    Green Field type, its own name (new / greenfield / bypass / ring road / expressway), or a `[[new_alignment]]` entry
    of its corridor (an outside source). Never when its name says an existing road is widened, or its corridor's
    MoRTH-list entry lists it as widening (`widening_patterns`). 06-Dec-2026 re-checks: being on MoRTH's
    access-controlled list, a corridor entry's name pattern or a lettered NH number (existing roads carry them too:
    NH-753L, 365BB, 347BG, 709B, 72A) does not make a road new; NHAI's Expressways phase does (plain.is_greenfield)."""
    from . import plain
    name = r.get("name") or ""
    green = (r.get("field_type") or "").lower().startswith("green")
    if plain.says_widening(name, green) or widens_listed_road(name, chain, official):
        return True
    if green or new_alignment_word(name):
        return False
    na = load_new_alignment() if new_alignment is None else new_alignment
    return not any(e["corridor"] in chain and (not e["patterns"] or any(p.search(name) for p in e["patterns"]))
                   for e in na)


def classify(name: str | None, chain: list[str], kind_of: Callable[[str], str | None],
             official: list[dict]) -> tuple[str | None, str | None]:
    """(rule, corridor id that made it an expressway | None) for one highway package; (None, None) = a road.
    `chain` = the package's most specific corridor and its ancestors."""
    for k in chain:
        if kind_of(k) == EXPRESSWAY_KIND:
            return "corridor_kind", k
    for k in chain:
        for e in official:
            if e["corridor"] == k and (not e["patterns"] or any(p.search(name or "") for p in e["patterns"])):
                return "official_list", k
    if name_access_controlled(name):
        return "access_controlled_name", None
    if name_is_expressway(name):
        return "expressway_name", None
    return None, None


def expressway_unit(via_corridor: str | None, chain: list[str], package_id: str) -> str:
    """What one expressway counts as in "N expressways": the corridor that made it one, else the package's top-level
    corridor, else the package itself (a standalone package)."""
    return via_corridor or (chain[-1] if chain else package_id)
