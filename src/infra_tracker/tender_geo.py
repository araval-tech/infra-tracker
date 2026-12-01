"""Where a tender is: state (from the portal, else pincode / location / title) and district (when the location field,
the title or the org chain names one).

State portals give the state directly. Central portals (CPPP etenders / eprocure) do not, so the detail page's
Pincode is mapped to a state by its first three digits (India Post's PIN zones; prefixes shared by two states are
left to the text), then the Location field, the title and the org chain are searched for a state or district name.

Districts come from a small gazetteer: GeoNames' India dump (ADM2 = districts; populated places mapped to their
district through GeoNames' admin2 code, CC BY 4.0, read from the originals `tracker places-fetch` stored) plus every
district name in the NHAI Data Lake registry (NHAI's spellings, which the citizen index uses). Only whole-word
matches count; a town name (not a district name) is used only from the Location field and only when it is unique
within the state.
"""

from __future__ import annotations

import csv
import functools
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select

from . import db
from .sources.nhai_datalake import canon_state

STATES = (
    "Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chandigarh",
    "Chhattisgarh", "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Goa", "Gujarat", "Haryana",
    "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand", "Karnataka", "Kerala", "Ladakh", "Lakshadweep",
    "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Puducherry", "Punjab",
    "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal",
)


def slug(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


# ---------------------------------------------------------------------------
# pincode -> state (first three digits)
# ---------------------------------------------------------------------------

def _ranges() -> dict[str, str | None]:
    out: dict[str, str | None] = {}

    def put(lo: int, hi: int, state: str | None) -> None:
        for p in range(lo, hi + 1):
            out[f"{p:03d}"] = state

    put(110, 110, "Delhi")
    put(121, 136, "Haryana")
    put(140, 159, "Punjab")
    put(160, 160, "Chandigarh")
    put(171, 177, "Himachal Pradesh")
    put(180, 193, "Jammu and Kashmir")
    put(194, 194, "Ladakh")
    put(201, 285, "Uttar Pradesh")
    put(246, 246, "Uttarakhand")
    put(248, 249, "Uttarakhand")
    put(263, 263, "Uttarakhand")
    for p in (244, 247, 262):  # shared by UP and Uttarakhand
        out[f"{p:03d}"] = None
    put(301, 345, "Rajasthan")
    put(360, 396, "Gujarat")
    out["396"] = None  # Gujarat (Valsad) and DNH / Daman
    out["362"] = None  # Gujarat and Diu
    put(400, 445, "Maharashtra")
    put(403, 403, "Goa")
    put(450, 488, "Madhya Pradesh")
    put(490, 497, "Chhattisgarh")
    put(500, 509, "Telangana")
    put(515, 535, "Andhra Pradesh")
    put(560, 591, "Karnataka")
    put(600, 643, "Tamil Nadu")
    for p in (605, 609):  # Tamil Nadu and Puducherry / Karaikal
        out[f"{p:03d}"] = None
    put(670, 695, "Kerala")
    put(700, 743, "West Bengal")
    put(737, 737, "Sikkim")
    put(744, 744, "Andaman and Nicobar Islands")
    put(751, 770, "Odisha")
    put(781, 788, "Assam")
    put(790, 792, "Arunachal Pradesh")
    put(793, 794, "Meghalaya")
    put(795, 795, "Manipur")
    put(796, 796, "Mizoram")
    put(797, 798, "Nagaland")
    put(799, 799, "Tripura")
    put(800, 855, "Bihar")
    for p in (814, 815, 816, 822, *range(825, 836)):
        out[f"{p:03d}"] = "Jharkhand"
    out["813"] = None  # Bihar (Banka) and Jharkhand (Jamtara)
    return out


_PIN3 = _ranges()


def pincode_state(pincode: str | None) -> str | None:
    """'626117' -> 'Tamil Nadu'. Lakshadweep (6825xx) and prefixes shared by two states are handled; else None."""
    m = re.search(r"\b([1-8]\d{5})\b", pincode or "")
    if not m:
        return None
    pin = m.group(1)
    if pin.startswith("6825"):
        return "Lakshadweep"
    return _PIN3.get(pin[:3])


# ---------------------------------------------------------------------------
# gazetteer
# ---------------------------------------------------------------------------

_STRIP = re.compile(r"\s+(?:district|division|dist\.?)$", re.I)


def _clean_name(name: str) -> str:
    return _STRIP.sub("", " ".join((name or "").split())).strip()


def _name_pattern(name: str) -> str:
    words = [re.escape(w) for w in re.split(r"[\s\-]+", name) if w]
    return r"[\s\-]?".join(words)


@dataclass
class Gazetteer:
    """district names and unique town -> district per state."""
    districts: dict[str, dict[str, str]] = field(default_factory=dict)  # state -> {match key: display name}
    towns: dict[str, dict[str, str]] = field(default_factory=dict)  # state -> {town key: district display name}
    _res: dict = field(default_factory=dict, repr=False)

    def add_district(self, state: str | None, name: str | None, display: str | None = None) -> None:
        state = canon_state(state) if state else None
        name = _clean_name(name or "")
        if not state or len(name) < 3:
            return
        self.districts.setdefault(state, {}).setdefault(_key(name), _clean_name(display or name))
        self._res.clear()

    def _district_re(self, state: str) -> re.Pattern | None:
        if state not in self._res:
            names = self.districts.get(state) or {}
            if not names:
                self._res[state] = None
            else:
                alts = sorted({_name_pattern(n) for n in _display_variants(names)}, key=len, reverse=True)
                self._res[state] = re.compile(r"(?<![A-Za-z])(" + "|".join(alts) + r")(?![A-Za-z])", re.I)
        return self._res[state]

    def find_district(self, state: str, text: str | None) -> str | None:
        """The district named in `text` (whole words), as its display name; the first one named wins."""
        if not text or state not in self.districts:
            return None
        rx = self._district_re(state)
        if rx is None:
            return None
        m = rx.search(text)
        return self.districts[state].get(_key(m.group(1))) if m else None

    def find_town(self, state: str, text: str | None) -> str | None:
        """District of a town named as the whole of `text`'s first part ("Bansur", "Rajapalayam, Virudhunagar")."""
        if not text:
            return None
        towns = self.towns.get(state) or {}
        for part in re.split(r"[,/;()]|\bto\b|\s-\s", text):
            k = _key(part)
            if k and k in towns:
                return towns[k]
        return None

    def find_state(self, text: str | None, *, names_only: bool = False) -> str | None:
        """The state named first in `text`; else (unless names_only) the state of a district named in it, when
        that district name belongs to one state only."""
        if not text:
            return None
        best = None
        for st in STATES:
            m = re.search(r"(?<![A-Za-z])" + _name_pattern(st) + r"(?![A-Za-z])", text, re.I)
            if m and (best is None or m.start() < best[0] or (m.start() == best[0] and len(st) > len(best[1]))):
                best = (m.start(), st)
        if best:
            return best[1]
        if names_only:
            return None
        hits = {s for s in self.districts if self.find_district(s, text)}
        return hits.pop() if len(hits) == 1 else None


def _key(s: str) -> str:
    return re.sub(r"[^a-z]", "", (s or "").lower())


def _display_variants(names: dict[str, str]) -> set[str]:
    return set(names.values())


def load_geonames(path: Path) -> Gazetteer:
    """Districts (ADM2) and towns with their district from GeoNames' IN.zip + admin1CodesASCII.txt."""
    g = Gazetteer()
    admin1: dict[str, str] = {}
    a1 = path / "admin1CodesASCII.txt"
    if a1.exists():
        for line in a1.read_text(encoding="utf-8").splitlines():
            parts = line.split("\t")
            if parts and parts[0].startswith("IN."):
                admin1[parts[0][3:]] = canon_state(parts[1])
    zp = path / "IN.zip"
    if not zp.exists() or not admin1:
        return g
    adm2: dict[tuple[str, str], str] = {}
    places: list[tuple[str, str, str, int]] = []
    with zipfile.ZipFile(zp) as z, z.open("IN.txt") as fh:
        for row in csv.reader(io.TextIOWrapper(fh, encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE):
            if len(row) < 15:
                continue
            state = admin1.get(row[10])
            if not state:
                continue
            if row[7] == "ADM2":
                name = _clean_name(row[2] or row[1])
                adm2[(row[10], row[11])] = name
                g.add_district(state, name)
            elif row[6] == "P" and row[11] and (row[7].startswith("PPLA") or int(row[14] or 0) > 0):
                places.append((state, row[2] or row[1], f"{row[10]}|{row[11]}", int(row[14] or 0)))
    counts: dict[tuple[str, str], int] = {}
    for state, name, _code, _pop in places:
        counts[(state, _key(name))] = counts.get((state, _key(name)), 0) + 1
    for state, name, code, _pop in places:
        a1c, a2c = code.split("|")
        dist = adm2.get((a1c, a2c))
        if dist and counts[(state, _key(name))] == 1 and len(_key(name)) >= 4:
            g.towns.setdefault(state, {})[_key(name)] = dist
    return g


def add_registry_districts(g: Gazetteer, conn) -> None:
    """NHAI's own district spellings (the citizen index uses them), with the state when the record has one."""
    for r in conn.execute(select(db.registry_projects.c.states, db.registry_projects.c.districts)).fetchall():
        states = db.loads(r.states, []) or []
        if len(states) != 1:
            continue
        for d in db.loads(r.districts, []) or []:
            g.add_district(states[0], d)


@functools.lru_cache(maxsize=2)
def _cached_geonames(path: str) -> Gazetteer:
    return load_geonames(Path(path))


def gazetteer(engine=None, geonames_dir: Path | None = None) -> Gazetteer:
    """GeoNames (if the originals are present) + NHAI registry districts (if an engine is given)."""
    from . import places

    base = _cached_geonames(str(geonames_dir or places.ORIGINALS))
    g = Gazetteer({k: dict(v) for k, v in base.districts.items()}, {k: dict(v) for k, v in base.towns.items()})
    if engine is not None:
        try:
            with engine.connect() as conn:
                add_registry_districts(g, conn)
        except Exception:  # noqa: BLE001 - a registry-less test DB is fine
            pass
    return g


# ---------------------------------------------------------------------------
# locate one tender
# ---------------------------------------------------------------------------

def locate(g: Gazetteer, *, portal_state: str | None, title: str | None, detail: dict | None,
           org_chain: str | None) -> dict:
    """{state, state_basis, district, district_basis} for one tender."""
    detail = detail or {}
    location = detail.get("location")
    chain = [c.strip() for c in (org_chain or "").split("||") if c.strip()]
    state, sbasis = (portal_state, "portal") if portal_state else (None, None)
    # central portals: a state named in the title / location, then the pincode (not a head office's: NHAI HQ's
    # 110075 is on fee-plaza tenders all over India), then a district named in location / title / org chain
    for basis, text in (("title", title), ("location", location)):
        if state:
            break
        state = g.find_state(text, names_only=True)
        sbasis = basis if state else None
    if not state and not _HEAD_OFFICE.search(location or ""):
        state = pincode_state(detail.get("pincode"))
        sbasis = "pincode" if state else None
    if not state:
        for basis, text in (("location", location), ("title", title), ("org_chain", " ".join(reversed(chain[1:])))):
            state = g.find_state(text)
            if state:
                sbasis = basis
                break
    district, dbasis = None, None
    if state:
        for basis, text in (("location", location), ("title", title)):
            district = g.find_district(state, text)
            if district:
                dbasis = basis
                break
        if not district:
            district = g.find_town(state, location)
            dbasis = "location_town" if district else None
        if not district and len(chain) > 1:
            # the most local unit only (the division); circles and zones span several districts
            unit = _UNIT.sub(" ", chain[-1])
            district = g.find_district(state, unit) or g.find_town(state, unit.strip(" -.,"))
            dbasis = "org_chain" if district else None
    return {"state": state, "state_basis": sbasis, "district": district, "district_basis": dbasis}


_HEAD_OFFICE = re.compile(r"\bHQ\b|head ?quarters?|head office|corporate office|\bH\.?O\.?\b", re.I)
_UNIT = re.compile(r"\b(?:ee|se|ce|ace|ae|aee|xen|executive engineer|superintending engineer|chief engineer|"
                   r"division|dvn|dn|sub[- ]?division|circle|pwd|nh|cd|bd|rd|office of the|o/o)\b\.?|[-_/]", re.I)


# ---------------------------------------------------------------------------
# one spelling per district (the citizen tender files)
# ---------------------------------------------------------------------------
# The gazetteer holds GeoNames' and NHAI's spellings side by side, so the same district reached the tender pages
# under two or three names ("Bulandshahar" / "Bulandshahr", "District Banda" / "Banda", "Noida" for Gautam Buddha
# Nagar). state -> {spelling as stored: the one name shown}. Add a line when a new variant shows up.
DISTRICT_ALIASES: dict[str, dict[str, str]] = {
    "Assam": {"Kamrup Metro": "Kamrup Metropolitan"},
    "Bihar": {"Pashchim Champaran": "West Champaran", "Purba Champaran": "East Champaran"},
    "Delhi": {"East": "East Delhi", "West": "West Delhi", "North": "North Delhi", "South": "South Delhi",
              "North East": "North East Delhi", "North West": "North West Delhi", "South East": "South East Delhi",
              "South West": "South West Delhi", "Central": "Central Delhi"},
    "Gujarat": {"Ahmadabad": "Ahmedabad", "Banas Kantha": "Banaskantha", "Sabar Kantha": "Sabarkantha"},
    "Himachal Pradesh": {"Kulu": "Kullu"},
    "Jammu and Kashmir": {"Badgam": "Budgam", "Bandipore": "Bandipora", "Baramula": "Baramulla", "Shupiyan": "Shopian"},
    "Jharkhand": {"Hazaribag": "Hazaribagh", "East Singhbum": "East Singhbhum", "Purbi Singhbhum": "East Singhbhum",
                  "Pashchim Singhbhum": "West Singhbhum"},
    "Karnataka": {"Bangalore Urban": "Bengaluru Urban", "Bangalore Rural": "Bengaluru Rural", "Bangalore": "Bengaluru",
                  "Bijapur": "Vijayapura", "Davangere": "Davanagere", "Gulbarga": "Kalaburagi", "Mysore": "Mysuru",
                  "Shimoga": "Shivamogga", "Belgaum": "Belagavi", "Bellary": "Ballari", "Tumkur": "Tumakuru"},
    "Kerala": {"Kochi": "Ernakulam", "Pattanamtitta": "Pathanamthitta"},
    "Maharashtra": {"Bid": "Beed", "Raigarh": "Raigad", "Gondiya": "Gondia", "Ahmadnagar": "Ahmednagar"},
    "Odisha": {"Baragarh": "Bargarh", "Kendujhar": "Keonjhar", "Debagarh": "Deogarh", "Bhubaneswar": "Khordha"},
    "Punjab": {"Firozpur": "Ferozepur", "Muktsar": "Sri Muktsar Sahib"},
    "Tamil Nadu": {"Tirunelveli Kattabo": "Tirunelveli"},
    "Telangana": {"Mahbubnagar": "Mahabubnagar"},
    "Uttar Pradesh": {"Badaun": "Budaun", "Bulandshahar": "Bulandshahr", "Mahrajganj": "Maharajganj",
                      "Rai Bareli": "Rae Bareli", "Bara Banki": "Barabanki", "Ferrukhabad": "Farrukhabad",
                      "Noida": "Gautam Buddha Nagar", "Kheri": "Lakhimpur Kheri", "Kanpur": "Kanpur Nagar"},
    "Uttarakhand": {"Garhwal": "Pauri Garhwal"},
    "West Bengal": {"Haora": "Howrah", "Puruliya": "Purulia", "Maldah": "Malda"},
}
_ALIAS_KEYS = {st: {_key(k): v for k, v in m.items()} for st, m in DISTRICT_ALIASES.items()}
# district names that two states really share: never treated as "the other state's district"
SHARED_DISTRICTS = {_key(n): set(sts) for n, sts in {
    "Aurangabad": ("Bihar", "Maharashtra"), "Bilaspur": ("Chhattisgarh", "Himachal Pradesh"),
    "Balrampur": ("Uttar Pradesh", "Chhattisgarh"), "Hamirpur": ("Uttar Pradesh", "Himachal Pradesh"),
    "Pratapgarh": ("Uttar Pradesh", "Rajasthan"), "Bijapur": ("Chhattisgarh", "Karnataka"),
    "Deogarh": ("Odisha",), "Raigarh": ("Chhattisgarh",),
}.items()}
_DISTRICT_PREFIX = re.compile(r"^(?:district|dist\.?)\s+", re.I)


def canon_district(state: str | None, name: str | None, official: dict[str, dict[str, str]] | None = None) -> str | None:
    """The one name a tender's district is shown under, or None when the name is another state's district.

    "District Banda" -> "Banda"; a known variant -> its alias (DISTRICT_ALIASES); a name that GeoNames lists as a
    district of other states only (`official`: state -> {key: name}, the GeoNames districts) -> None: a Uttar
    Pradesh tender for the "Prayagraj-Rewa road" is not in Rewa, which is in Madhya Pradesh."""
    name = _DISTRICT_PREFIX.sub("", " ".join((name or "").split())).strip()
    if not name:
        return None
    k = _key(name)
    alias = _ALIAS_KEYS.get(state or "", {}).get(k)
    if alias:
        return alias
    if official and state and k not in (official.get(state) or {}) and state not in SHARED_DISTRICTS.get(k, ()):
        if any(k in d for st, d in official.items() if st != state):
            return None
    return name


def official_districts(geonames_dir: Path | None = None) -> dict[str, dict[str, str]]:
    """GeoNames' districts per state ({} when the originals are not on this machine)."""
    from . import places

    return _cached_geonames(str(geonames_dir or places.ORIGINALS)).districts
