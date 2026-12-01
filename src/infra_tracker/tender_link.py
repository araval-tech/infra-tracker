"""Tender -> project links (table `tender_project_links`), read by the citizen tender export.

Built-in linkers (`tracker tenders link`, daily):

- `seed`: tenders the main link step accepted for a tracker project (`links`), mapped to that project's registry
  record (config/projects.toml `registry_ids`).
- `nhai_registry`: NHAI tenders (CPPP org NHAI) -> NHAI Data Lake projects (UPC); MoRTH tenders (eprocure.gov.in
  "Ministry of Road Transport and Highways") -> MoRTH PMIS projects; NHIDCL tenders -> NHIDCL projects.
  Score 0..1 from the NH number (0.30), a chainage range overlapping the project's (0.30; ranges on the same NH that
  do not overlap: -0.20; design chainage, "(Design Ch. 351.000 to ch. 372.500)", is another numbering and is not
  read), the project's place names (both endpoints 0.40, one 0.15; when the name brackets its two end places,
  "[Baletiya Village - Junction near Pratap Nagar Village]", both of those are needed for 0.40, and the corridor's
  own name words count as one place at most; spelling-tolerant: "Dodaka" = "Dodka", "Baletia" = "Baletiya"), the
  state (same +0.10, different -0.30) and the length in the title (within 10%: +0.10). Accepted at >= 0.60 when at
  least 0.15 above the runner-up; 0.35-0.60 (or a near tie) is kept as `review`.
  Same stretch (2026-11-25): one road section often has several registry records (the original 4-laning, an overlay
  / repair contract, the annual maintenance contract, a risk-and-cost repair), all naming the same km range. A tender
  for that section belongs on every one of them, so a tie among them must not hide it: every candidate scoring
  >= 0.60 whose km range overlaps the tender's (>= 50 % of the shorter range) on the same NH, or with both of its
  end places named, is accepted ("same stretch"), however close the scores. A tender whose km range covers several
  packages is accepted on each.

Generic hook for other registries (metro, rail, ...): describe each project as a `Target` (its citizen project id,
org patterns, corridor / line / station terms, optional state / sector / portal filters) and call
`link_tenders(engine, linker="metro", targets=[...])`, or list a provider "module:function" (returning a list of
`Target`) under [linking] providers in config/portals.toml so `tracker tenders link` runs it every day. A linker's
rows are replaced on each run, so removing a target unlinks its tenders.
"""

from __future__ import annotations

import importlib
import re
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select

from . import corridors as C
from . import db
from .linking import chainage_ranges

ACCEPT = 0.60
REVIEW = 0.35
MARGIN = 0.15


# ---------------------------------------------------------------------------
# tenders as the linkers see them
# ---------------------------------------------------------------------------

@dataclass
class TenderView:
    tender_id: str
    portal: str
    org: str
    org_chain: str
    title: str
    text: str  # title + work description + location
    state: str | None
    district: str | None
    sector: str | None
    kind: str | None


def load_tenders(conn, where=None) -> list[TenderView]:
    q = select(db.tenders.c.tender_id, db.tenders.c.org, db.tenders.c.org_chain, db.tenders.c.title,
               db.tenders.c.detail, db.tenders.c.source, db.tender_meta.c.portal, db.tender_meta.c.state,
               db.tender_meta.c.district, db.tender_meta.c.sector, db.tender_meta.c.kind).select_from(
        db.tenders.outerjoin(db.tender_meta, db.tender_meta.c.tender_id == db.tenders.c.tender_id))
    if where is not None:
        q = q.where(where)
    out = []
    for r in conn.execute(q):
        d = db.loads(r.detail, {}) or {}
        text = " ".join(filter(None, [r.title, d.get("work_description"), d.get("location")]))
        out.append(TenderView(r.tender_id, r.portal or ("cppp" if r.source == "cppp" else (r.source or "")),
                              r.org or "", r.org_chain or "", r.title or "", " ".join(text.split()), r.state,
                              r.district, r.sector, r.kind))
    return out


# ---------------------------------------------------------------------------
# generic hook
# ---------------------------------------------------------------------------

@dataclass
class Target:
    """One project another registry wants tenders linked to."""
    project_id: str  # the citizen project id the export links to (e.g. "metro-delhi-phase-4")
    terms: list[str]  # regexes: corridor / line / station / place names, matched in title + work description + location
    orgs: list[str] = field(default_factory=list)  # regexes on the tender's org chain; empty = any org
    states: list[str] = field(default_factory=list)  # the tender's state must be one of these (empty = any)
    sectors: list[str] = field(default_factory=list)  # e.g. ["metro"]; empty = any
    portals: list[str] = field(default_factory=list)  # portal keys; empty = any
    registry_id: str | None = None
    min_terms: int = 1
    name: str | None = None
    not_after: str | None = None  # regex: a term hit right after this (e.g. "jn with ") does not count

    def __post_init__(self):
        self._terms = [re.compile(t, re.I) for t in self.terms]
        self._orgs = [re.compile(o, re.I) for o in self.orgs]
        self._not_after = re.compile(self.not_after, re.I) if self.not_after else None

    def term_hit(self, p: re.Pattern, text: str) -> bool:
        for m in p.finditer(text):
            if self._not_after is None or not self._not_after.search(text[max(0, m.start() - 20):m.start()]):
                return True
        return False


def score_target(t: Target, tv: TenderView) -> tuple[float, list[str]]:
    """Hard filters (portal, state, sector, org) then 0.35 for the org (0.15 without org patterns), 0.25 for the first
    term and 0.10 per further term (max 0.20), +0.10 each for a matching state / sector filter."""
    if t.portals and tv.portal not in t.portals:
        return 0.0, []
    if t.states and tv.state not in t.states:
        return 0.0, []
    if t.sectors and tv.sector not in t.sectors:
        return 0.0, []
    reasons = []
    s = 0.15
    if t._orgs:
        hit = next((o for o in t._orgs if o.search(tv.org_chain or tv.org)), None)
        if hit is None:
            return 0.0, []
        s = 0.35
        reasons.append(f"org: {hit.pattern}")
    hits = [p.pattern for p in t._terms if t.term_hit(p, tv.text)]
    if len(hits) < max(1, t.min_terms):
        return 0.0, []
    s += 0.25 + min(0.20, 0.10 * (len(hits) - 1))
    reasons.append("terms: " + ", ".join(hits[:5]))
    if t.states:
        s += 0.10
        reasons.append(f"state: {tv.state}")
    if t.sectors:
        s += 0.10
        reasons.append(f"sector: {tv.sector}")
    return min(1.0, round(s, 3)), reasons


SAME_STRETCH = "same stretch of road (km range or both end places)"


def _decide(cands: list[tuple[float, str, str | None, list[str]]],
            same_stretch: set[str] | None = None) -> list[tuple[str, float, str, str | None, list[str]]]:
    """[(project_id, score, status, registry_id, reasons)] from one tender's scored candidates.

    The best candidate is accepted at >= ACCEPT with a MARGIN over the runner-up. `same_stretch` (project ids whose km
    range overlaps the tender's on the same road, see section_match) are accepted too at >= ACCEPT, whatever the
    margin: several records of one stretch all get the tender, none hides it. The rest (at most 3) go to review."""
    cands = sorted((c for c in cands if c[0] >= REVIEW), key=lambda c: (-c[0], c[1]))
    if not cands:
        return []
    out = []
    best = cands[0]
    runner = cands[1][0] if len(cands) > 1 else 0.0
    accepted: set[str] = set()
    if best[0] >= ACCEPT and best[0] - runner >= MARGIN:
        out.append((best[1], best[0], "accepted", best[2], best[3]))
        accepted.add(best[1])
    for c in cands:
        if c[1] in (same_stretch or ()) and c[0] >= ACCEPT and c[1] not in accepted:
            out.append((c[1], c[0], "accepted", c[2], c[3] + [SAME_STRETCH]))
            accepted.add(c[1])
    rest = [c for c in cands if c[1] not in accepted][:3]
    for c in rest:
        reasons = c[3] + ([f"runner-up within {MARGIN} of the best"] if c is best or best[0] - c[0] < MARGIN else [])
        out.append((c[1], c[0], "review", c[2], reasons))
    return out


def write_links(conn, linker: str, rows: list[dict]) -> dict:
    conn.execute(db.tender_project_links.delete().where(db.tender_project_links.c.linker == linker))
    now = db.now_iso()
    for r in rows:
        conn.execute(db.tender_project_links.insert().values(
            id=f"{linker}#{r['project_id']}#{r['tender_id']}", linker=linker, tender_id=r["tender_id"],
            project_id=r["project_id"], registry_id=r.get("registry_id"), score=r["score"],
            reasons=db.dumps(r.get("reasons") or []), status=r["status"], updated_at=now))
    return {"accepted": sum(1 for r in rows if r["status"] == "accepted"),
            "review": sum(1 for r in rows if r["status"] == "review")}


def link_tenders(engine, linker: str, targets: list[Target], *, tenders: list[TenderView] | None = None) -> dict:
    """Score every tender against `targets`; replace this linker's rows. Returns {accepted, review}."""
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,39}", linker):
        raise ValueError("linker must be a short lower-case name, e.g. 'metro'")
    if tenders is None:
        with engine.connect() as conn:
            tenders = load_tenders(conn)
    rows = []
    for tv in tenders:
        cands = []
        for t in targets:
            s, reasons = score_target(t, tv)
            if s >= REVIEW:
                cands.append((s, t.project_id, t.registry_id, reasons))
        for pid, s, status, rid, reasons in _decide(cands):
            rows.append({"tender_id": tv.tender_id, "project_id": pid, "registry_id": rid, "score": s,
                         "status": status, "reasons": reasons})
    with engine.begin() as conn:
        return write_links(conn, linker, rows)


# ---------------------------------------------------------------------------
# NHAI / MoRTH / NHIDCL registry linker
# ---------------------------------------------------------------------------

AGENCY_ORGS = {
    "NHAI": re.compile(r"^National Highways Authority of India$", re.I),
    "MoRTH": re.compile(r"^Ministry of Road Transport and Highways$", re.I),
    "NHIDCL": re.compile(r"^National Highways and Infrastructure Development Corporation", re.I),
}
_NH = re.compile(r"(?<![A-Za-z])(?:N\.?\s?H\.?|national\s+highway)(?:\s*(?:no\.?|number))?\s*[-–.:]?\s*"
                 r"(\d{1,4}[A-Z]{0,2}|NE-?\s?\d{1,2}|NE-?[IVX]{1,4})(?![\dA-Za-z])", re.I)
_CHAIN_TEXT = re.compile(r"\(?\s*(?:from\s+)?(?:design\s+)?(?:km|ch(?:ainage)?)\.?\s*[\d./]+\s*(?:km)?\s*(?:to|-|–)\s*"
                         r"(?:design\s+)?(?:km|ch(?:ainage)?)?\.?\s*[\d./]+\s*\)?", re.I)
_STOP = {"section", "sections", "road", "roads", "highway", "highways", "bypass", "package", "pkg", "phase", "lane",
         "lanes", "laning", "lanning", "widening", "construction", "development", "upgradation", "improvement", "from",
         "with", "existing", "flyover", "junction", "bridge", "repair", "maintenance", "rehabilitation", "strengthening",
         "stretch", "corridor", "expressway", "greenfield", "brownfield", "access", "controlled", "state", "district",
         "village", "city", "town", "near", "including", "part", "balance", "work", "works", "ring", "outer", "inner",
         "link", "spur", "connectivity", "length", "standard", "paved", "shoulder", "shoulders", "design", "chainage",
         "between", "upto", "under", "mode", "project", "projects", "north", "south", "east", "west", "new", "old",
         "four", "two", "six", "eight", "road-", "over", "major", "minor", "high", "level", "culvert", "culverts",
         "missing", "point", "other", "port", "national", "border", "interchange", "toll", "plaza", "fee", "reconstrn",
         "reconstruction", "start", "end", "portion", "segment", "kms", "intermediate", "single", "double", "intermediate"}


# words that are never a project's end place (state names, contract words NHAI puts in names): "Supaul - Araria -
# Purnea ... in the state of Bihar." or "Routine Maintenance and Incident Management of ..." name no place "Bihar." /
# "Incident Management"
_STATE_WORDS = {"andhra", "pradesh", "arunachal", "assam", "bihar", "chhattisgarh", "goa", "gujarat", "haryana",
                "himachal", "jharkhand", "karnataka", "kerala", "madhya", "maharashtra", "manipur", "meghalaya",
                "mizoram", "nagaland", "odisha", "orissa", "punjab", "rajasthan", "sikkim", "tamil", "nadu", "telangana",
                "tripura", "uttar", "uttarakhand", "west", "bengal", "jammu", "kashmir", "ladakh", "puducherry", "delhi",
                "chandigarh", "up", "mp", "mh", "ap", "hp", "jk"}
_NOT_PLACE = _STOP | _STATE_WORDS | {"routine", "incident", "management", "operation", "operations", "total", "basis",
                                    "item", "rate", "connecting", "nhdp", "boq", "river", "nala", "nadi", "alignment",
                                    "package", "packege", "section", "stretch", "improvement", "periodic", "renewal",
                                    "short", "term", "long", "annual", "contract", "agency", "selected"}


def _is_place(e: str) -> bool:
    ws = [w.lower().strip(".'") for w in re.findall(r"[A-Za-z][A-Za-z.']*", e or "")]
    return bool(ws) and not all(w in _NOT_PLACE for w in ws)


def package_numbers(text: str | None) -> set[int]:
    """Package numbers a text names ("Pkg-31", "Package III", "DVE-Pkg-29 to pkg-31" -> {29, 30, 31})."""
    out: list[int] = []
    t = text or ""
    ms = list(C._TENDER_PKG.finditer(t))
    for m in ms:
        raw = m.group(1).upper()
        n = C.roman_to_int(raw) if re.fullmatch(r"[IVXLC]+", raw) else int(raw)
        if n:
            out.append(n)
    for a, b in zip(ms, ms[1:]):
        if re.fullmatch(r"\s*(?:to|-|–)\s*", t[a.end():b.start()], re.I):
            lo, hi = sorted((out[ms.index(a)], out[ms.index(b)]))
            out.extend(range(lo, hi + 1))
    return set(out)


def nh_numbers(text: str | None) -> set[str]:
    return {re.sub(r"[\s-]", "", m.group(1)).upper() for m in _NH.finditer(text or "")}


def registry_nh(v: str | None) -> set[str]:
    out = set()
    for part in re.split(r"[/,&]| and ", v or ""):
        p = re.sub(r"(?i)^\s*n\.?h\.?\s*[-.]?\s*", "", part).strip().upper().replace(" ", "")
        if p and p not in ("TBD", "NA", "0") and re.search(r"\d|^NE", p):
            out.add(p.replace("NE-", "NE"))
    return out


def endpoints(name: str | None) -> list[str]:
    """Place names in a registry project name: "6L of Handia to Varanasi Section from Km 712.900 to Km 785.544" ->
    ["Handia", "Varanasi"]."""
    t = _CHAIN_TEXT.sub(" ", name or "")
    t = re.sub(r"\((?:new|old)?\s*n\.?h[^)]*\)", " ", t, flags=re.I)
    t = _NH.sub(" ", t)
    t = re.sub(r"\b\d+\s*-?\s*L\b|\b\d+\s*lan\w*", " ", t, flags=re.I)
    out = []
    for part in re.split(r"\s*(?:[-–—/,;&()]|\bto\b|\band\b|\bof\b|\bon\b|\bat\b|\bin\b|\bfor\b)\s*", t, flags=re.I):
        words = [w for w in re.findall(r"[A-Za-z][A-Za-z.']+", part) if len(w) >= 4 and w.lower().strip(".") not in _STOP
                 and not re.fullmatch(r"[IVXLC]+", w.strip("."))]
        if words:
            out.append(" ".join(words))
    seen, uniq = set(), []
    for e in out:
        if e.lower() not in seen:
            seen.add(e.lower())
            uniq.append(e)
    return uniq[:6]


def _length_km(text: str) -> float | None:
    m = re.search(r"(?:length|total)\D{0,20}?(\d{1,3}(?:\.\d{1,3})?)\s*km|(\d{1,3}(?:\.\d{1,3})?)\s*km\b(?!\s*\d)", text, re.I)
    if not m:
        return None
    try:
        return float(m.group(1) or m.group(2))
    except ValueError:
        return None


def _overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
    lo, hi = max(a[0], b[0]), min(a[1], b[1])
    if hi <= lo:
        return 0.0
    return (hi - lo) / max(min(a[1] - a[0], b[1] - b[0]), 1e-9)


@dataclass
class RegistryView:
    id: str
    public_id: str
    agency: str
    name: str
    nh: set[str]
    states: list[str]
    length_km: float | None
    ranges: list[tuple[float, float]]
    ends: list[str]
    end_res: list[re.Pattern] = field(default_factory=list)
    pair: tuple[str, str] | None = None  # the two end places the name brackets (corridors.endpoint_pair)
    package_no: int | None = None
    nh_alias: dict[str, set[str]] = field(default_factory=dict)  # old NH -> today's number (same-stretch rule only)


def _end_re(e: str) -> re.Pattern:
    words = e.split()
    alts = [re.escape(e)] + [re.escape(w) for w in words if len(w) >= 5 and w.lower().strip(".'") not in _NOT_PLACE]
    return re.compile(r"(?<![A-Za-z])(?:" + "|".join(alts) + r")(?![A-Za-z])", re.I)


def load_registry(conn) -> dict[str, list[RegistryView]]:
    out: dict[str, list[RegistryView]] = defaultdict(list)
    for r in conn.execute(select(db.registry_projects.c.id, db.registry_projects.c.public_id, db.registry_projects.c.agency,
                                 db.registry_projects.c.name, db.registry_projects.c.package_name,
                                 db.registry_projects.c.nh, db.registry_projects.c.states,
                                 db.registry_projects.c.length_km).where(db.registry_projects.c.present.is_(True))):
        name = r.name or r.package_name or ""
        ends = [e for e in endpoints(name) if _is_place(e)]
        ranges = list(dict.fromkeys([*chainage_ranges(name), *C.km_ranges(name)]))  # "Ch.780+920 to Ch.803+420" too
        pair = C.endpoint_pair(name)
        if pair and (any(len(C.place_key(p)) < 3 or not _is_place(p) for p in pair) or re.search(r"\d", "".join(pair))):
            pair = None
        out[r.agency].append(RegistryView(r.id, r.public_id, r.agency, name, registry_nh(r.nh) | nh_numbers(name),
                                          db.loads(r.states, []) or [], r.length_km, ranges, ends,
                                          [_end_re(e) for e in ends], pair, C.package_marker(name)["number"]))
    # old -> new NH numbers the registry itself states, per state ("NH-47 (Old NH-59)" in Gujarat): a record still
    # named by its old number ("4L of Ahmedabad-Godhra ... of NH-59") is on today's NH-47 for the same-stretch rule
    renum: dict[tuple[str, str], set[str]] = defaultdict(set)
    for rvs in out.values():
        for rv in rvs:
            for m in _NEW_OLD.finditer(rv.name):
                for st in rv.states:
                    renum[(st, _nhkey(m.group(2)))].add(_nhkey(m.group(1)))
    for rvs in out.values():
        for rv in rvs:
            for n in rv.nh:
                new = {x for st in rv.states for x in renum.get((st, _nhkey(n)), ())} - {_nhkey(x) for x in rv.nh}
                if new:
                    rv.nh_alias[_nhkey(n)] = new
    # a bracketed pair that other projects of the agency also name is the corridor's name, not this package's ends
    # ("Varanasi (Km 12.01) to Birnon (Km 84.160) [Varanasi - Gorakpur] (PKG-II)" beside "Varanasi Gorakhpur Section
    # ... (PKG III)")
    for rvs in out.values():
        words = defaultdict(set)
        for i, rv in enumerate(rvs):
            for e in [*rv.ends, *(rv.pair or ())]:
                for w in re.findall(r"[A-Za-z]{3,}", e):
                    words[_skeleton(w)].add(i)
        for i, rv in enumerate(rvs):
            if rv.pair:
                both = set.intersection(*[set().union(*[words[_skeleton(w)] for w in re.findall(r"[A-Za-z]{3,}", p)]
                                                      or [set()]) for p in rv.pair])
                if len(both - {i}) >= 1:
                    rv.pair = None
    return out


def _skeleton(w: str) -> str:
    """Consonant skeleton for the corridor-name check ('Gorakpur' = 'Gorakhpur')."""
    k = C.place_key(w)
    return k[:1] + re.sub(r"[aeiouyhw]", "", k[1:])


def tender_ranges(text: str) -> list[tuple[float, float]]:
    """Chainage ranges of a tender: corridors.km_ranges (design chainage left out, "km 824.920 to jn with NE1 nr
    Dodaka vill of Vadodara km 844.382" read); the older parser only when that finds none and the text has no
    design chainage."""
    rs = C.km_ranges(text)
    if rs:
        return rs
    if re.search(r"\bdes(?:ign)?\.?\s*(?:ch|km)", text, re.I):
        return []
    return chainage_ranges(text)


# Strict km ranges for the same-stretch rule: "km X to (km) Y" with nothing but km / ch words between the numbers
# ("from Km. 04.200 to Km. 122.420", "Km 60+000 to 105+000", "km 0/00 to km 71/400", "Ch. 0.000 to Ch. 83.453").
# Not read: design chainage, lengths ("TL 7.5 km upto Panchala EC of TL 18.5 Km"), single points ("at Km 26+100"), and
# a number that is an NH ("section of NH-44 ... Km 392.921"), which the looser parsers can mistake for a range.
_OLD_NH = re.compile(r"\(\s*old\s+(?:n\.?\s?h\.?|national\s+highway)[^)]*\)|\bold\s+n\.?\s?h\.?\s*[-–.:]?\s*(?:no\.?\s*)?"
                     r"\d{1,4}[A-Z]{0,2}\b", re.I)
_NE = re.compile(r"(?<![A-Za-z])NE\s?-?\s?(\d{1,2})(?![\dA-Za-z])")  # an expressway number written bare ("NE-08")
_NEW_OLD = re.compile(r"N\.?\s?H\.?\s*[-–.:]?\s*(\d{1,4}[A-Z]{0,2})\s*\(\s*old\s+N\.?\s?H\.?\s*[-–.:]?\s*(?:no\.?\s*)?"
                      r"(\d{1,4}[A-Z]{0,2})\s*\)", re.I)
_KM_NUM = r"(\d{1,4}(?:[.+/]\d{1,3})?)"


def _nhkey(n: str | None) -> str:
    """One spelling per road number: '47', 'NE8' ('NE-08', 'NE08' and 'NE 8' alike)."""
    k = re.sub(r"[\s-]", "", n or "").upper()
    m = re.fullmatch(r"NE0*(\d{1,2})", k)
    return "NE" + m.group(1) if m else k
_STRICT_KM = re.compile(rf"(?<![A-Za-z])(?:km|ch(?:ainage)?)\s*\.?\s*{_KM_NUM}\s*(?:km\.?\s*)?\)?\s*(?:to|-|–|upto|up\s+to)"
                        rf"\s*\(?\s*(?:(?:km|ch(?:ainage)?)\s*\.?\s*)?{_KM_NUM}(?![\d.+/])", re.I)


def _km_value(s: str) -> float:
    m = re.fullmatch(r"(\d+)[+/](\d+)", s)
    if m:
        return int(m.group(1)) + int(m.group(2)) / 10 ** len(m.group(2))
    return float(s)


def stretch_ranges(text: str | None) -> list[tuple[float, float, str | None]]:
    """[(km_from, km_to, nh)] read strictly (above); nh = the NH number written nearest the range (before it in the
    same clause first, then after; "(Old NH-28)" left out), or the only NH the text names, else None."""
    t = _OLD_NH.sub(lambda m: " " * len(m.group(0)), " ".join((text or "").split()))
    nhs = sorted({(m.start(), m.end(), _nhkey(m.group(1))) for m in _NH.finditer(t)} |
                 {(m.start(), m.end(), "NE" + str(int(m.group(1)))) for m in _NE.finditer(t)})
    only = {n for *_, n in nhs}
    out = []
    for m in _STRICT_KM.finditer(t):
        if re.search(r"des(?:ign)?\.?\s*\(?$", t[max(0, m.start() - 12):m.start()], re.I):
            continue
        try:
            a, b = _km_value(m.group(1)), _km_value(m.group(2))
        except ValueError:
            continue
        if a == b or abs(a - b) > 1500:
            continue
        before = [n for s, e, n in nhs if e <= m.start() and m.start() - e <= 150 and ";" not in t[e:m.start()]]
        after = [n for s, e, n in nhs if s >= m.end() and s - m.end() <= 150]
        nh = before[-1] if before else (after[0] if after else (next(iter(only)) if len(only) == 1 else None))
        r = (min(a, b), max(a, b), nh)
        if r not in out:
            out.append(r)
    return out


_NEW_AFTER = re.compile(r"N\.?\s?H\.?\s*[-–.:]?\s*(\d{1,4}[A-Z]{0,2})\s*\(\s*new\s+N\.?\s?H", re.I)


def old_numbers(text: str | None) -> set[str]:
    """The old NH numbers a text gives: "(Old NH-28)", "old NH 11", and the X of "NH-27 (New NH-30)"."""
    out = set()
    for m in _OLD_NH.finditer(text or ""):
        out |= {_nhkey(x) for x in re.findall(r"\d{1,4}[A-Z]{0,2}", m.group(0))}
    out |= {_nhkey(m.group(1)) for m in _NEW_AFTER.finditer(text or "")}
    return out


def section_match(rv: RegistryView, tv: TenderView, reasons: list[str]) -> str | None:
    """Is the tender on this record's stretch (same-stretch rule)? "km" or "places" when it may be, else None.

    Never when something contradicts it: another package number or state, no end place of the record named at all,
    the record is a bypass and the tender is not (a bypass has its own chainage), or both give old NH numbers and
    they differ (today's NH-27 joins old NH-25 and NH-28, each with its own chainage). Then
      "km":     a strict km range of the tender on the record's road (stretch_ranges; today's number of an old NH
                counts) overlaps the record's own range on that road (>= 50 % of the shorter) and both end places
                are named; with only one end place named, the two ranges must be the same (within 2 km at each
                end) and the tender must name no other road; or both end places are named and a km range on no
                particular NH overlaps;
      "places": the tender gives no km range on that road but names the record's NH and both of its end places
                (link_registry accepts these only for records that share their km range with another candidate:
                several records of one stretch).
    "4L of Ahmedabad-Godhra from km 04.200 to km 122.420 of NH-59" (the old number), its overlay, maintenance and
    risk-and-cost repair records (NH-47, same km) are one stretch for "Ahmedabad-Godhra ... Km 60+000 to 105+000 ...
    NH-47"; a Badvel–Nellore (NH-67) tender is not on every NH-16 package whose km range overlaps a number in it."""
    if any(r.startswith(("package differs", "state differs", "chainage ranges on the same NH do not overlap"))
           for r in reasons):
        return None
    one_place = any(r.startswith("place: ") for r in reasons)
    both_places = any(r.startswith("places: ") for r in reasons)
    if not (one_place or both_places):
        return None
    for w in (r"\bby-?\s?pass\b", r"\bgreen\s?-?field\b"):  # a bypass / greenfield road has its own chainage
        if re.search(w, rv.name, re.I) and not re.search(w, tv.text, re.I):
            return None
    t_old, r_old = old_numbers(tv.text), old_numbers(rv.name)
    if t_old and r_old and not t_old & r_old:
        return None
    road = ({_nhkey(n) for n in rv.nh} | {x for v in rv.nh_alias.values() for x in v}) - r_old
    t_nh = ({_nhkey(n) for n in nh_numbers(tv.text)} | {"NE" + str(int(m.group(1))) for m in _NE.finditer(tv.text)}) - t_old
    r_ranges = [(a, b, nh if nh and nh not in r_old else None) for a, b, nh in stretch_ranges(rv.name)]
    t_ranges = stretch_ranges(tv.text)
    on_road = [(a, b, nh) for a, b, nh in t_ranges if nh in road]
    if r_ranges and on_road:
        if one_place and len(t_nh) > 1:
            return None  # one end place, and the tender names several roads: whose km range is it?
        pairs = [((a, b), (c, d)) for a, b, nh in on_road for c, d, rnh in r_ranges
                 if rnh is None or rnh == nh or nh in rv.nh_alias.get(rnh, ())]
        if one_place:  # one end place named: only the same km range (within 2 km at each end) is the same stretch
            hit = any(abs(t[0] - r[0]) <= 2 and abs(t[1] - r[1]) <= 2 for t, r in pairs)
        else:
            hit = any(_overlap(t, r) >= 0.5 for t, r in pairs)
        return "km" if hit else None
    if not both_places:
        return None
    if r_ranges and any(_overlap((a, b), (c, d)) >= 0.5 for a, b, nh in t_ranges if nh is None for c, d, _ in r_ranges):
        return "km"
    if road & t_nh:
        return "places"
    return None


def same_stretch(cands: dict[str, tuple[RegistryView, str | None]]) -> set[str]:
    """Project ids of one tender's candidates on the same-stretch rule: every "km" match, and a "places" match
    whose own km range is shared (>= 50 % overlap) with another candidate's (several records of one stretch)."""
    out = {pid for pid, (_, k) in cands.items() if k == "km"}
    rng = {pid: [(a, b) for a, b, _ in stretch_ranges(rv.name)] for pid, (rv, k) in cands.items() if k}
    for pid, (rv, k) in cands.items():
        if k == "places" and rng[pid] and any(
                q != pid and any(_overlap(a, b) >= 0.5 for a in rng[pid] for b in rng[q]) for q in rng):
            out.add(pid)
    return out


def score_registry(rv: RegistryView, tv: TenderView, t_nh: set[str], t_ranges, t_len,
                   finder: "C.PlaceFinder | None" = None) -> tuple[float, list[str]]:
    s, reasons = 0.0, []
    nh_hit = bool(rv.nh and t_nh and rv.nh & t_nh)
    if nh_hit:
        s += 0.30
        reasons.append("NH-" + "/".join(sorted(rv.nh & t_nh)))
    if rv.ranges and t_ranges:
        best = max(_overlap(a, b) for a in rv.ranges for b in t_ranges)
        if best >= 0.5:
            s += 0.30
            reasons.append(f"chainage overlap {best:.0%}")
        elif nh_hit and best == 0.0:
            s -= 0.20
            reasons.append("chainage ranges on the same NH do not overlap")
    hits = [e for e, rx in zip(rv.ends, rv.end_res) if rx.search(tv.text)]
    if rv.pair:
        finder = finder or C.PlaceFinder(tv.text)  # spelling-tolerant for the package's own end places only
        # the package's own end places decide "both"; the corridor's name words ("Delhi", "Vadodara Alignment")
        # are on every package of the corridor
        pair_hits = [p for p in rv.pair if finder.find(p) is not None or
                     re.search(rf"(?<![A-Za-z]){re.escape(p)}(?![A-Za-z])", tv.text, re.I)]
        if len(pair_hits) == 2:
            s += 0.40
            reasons.append("places: " + ", ".join(pair_hits))
        elif hits:
            s += 0.15
            reasons.append("place: " + (pair_hits or hits)[0])
    elif len(hits) >= 2:
        s += 0.40
        reasons.append("places: " + ", ".join(hits[:3]))
    elif hits:
        s += 0.15
        reasons.append("place: " + hits[0])
    if tv.state and rv.states:
        if tv.state in rv.states:
            s += 0.10
            reasons.append(f"state: {tv.state}")
        else:
            s -= 0.30
            reasons.append(f"state differs ({tv.state} vs {', '.join(rv.states)})")
    if t_len and rv.length_km and rv.length_km > 0 and abs(t_len - rv.length_km) <= 0.1 * rv.length_km:
        s += 0.10
        reasons.append(f"length {t_len} km")
    t_pk = package_numbers(tv.text)
    if t_pk and rv.package_no is not None and rv.package_no not in t_pk:
        # "Four Laning of Varanasi Gorakhpur Section ... Package III" is not "... [Varanasi - Gorakpur] (PKG-II)"
        s -= 0.30
        reasons.append(f"package differs ({'/'.join(str(n) for n in sorted(t_pk))} vs {rv.package_no})")
    return round(max(0.0, min(1.0, s)), 3), reasons


class RegistryMatcher:
    """One agency's registry records, indexed by NH and end-place words, scored against a text (score_registry) and
    decided with the same-stretch rule (_decide). Used for tenders (link_registry) and for the NHAI MIS award rows
    of a stretch (tender_history)."""

    def __init__(self, projects: list[RegistryView]):
        self.by_nh: dict[str, list[RegistryView]] = defaultdict(list)
        self.by_word: dict[str, list[RegistryView]] = defaultdict(list)
        for rv in projects:
            for n in rv.nh:
                self.by_nh[n].append(rv)
            for e in rv.ends:
                for w in e.lower().split():
                    if len(w) >= 5:
                        self.by_word[w].append(rv)

    def decide(self, tv: TenderView) -> list[tuple[str, float, str, str | None, list[str]]]:
        t_nh = nh_numbers(tv.text)
        words = set(re.findall(r"[a-z][a-z.']{4,}", tv.text.lower()))
        cand = {id(rv): rv for n in t_nh for rv in self.by_nh.get(n, [])}
        for w in words:
            for rv in self.by_word.get(w, []):
                cand[id(rv)] = rv
        if not cand:
            return []
        t_ranges, t_len = tender_ranges(tv.text), _length_km(tv.text)
        finder = C.PlaceFinder(tv.text)
        scored, sec = [], {}
        for rv in cand.values():
            s, reasons = score_registry(rv, tv, t_nh, t_ranges, t_len, finder)
            if s >= REVIEW:
                scored.append((s, rv.public_id, rv.id, reasons))
                sec[rv.public_id] = (rv, section_match(rv, tv, reasons) if s >= ACCEPT else None)
        return _decide(scored, same_stretch(sec))


def link_registry(engine, tenders: list[TenderView] | None = None) -> dict:
    with engine.connect() as conn:
        reg = load_registry(conn)
        if tenders is None:
            tenders = load_tenders(conn)
    rows: list[dict] = []
    stats: dict[str, int] = defaultdict(int)
    for agency, org_re in AGENCY_ORGS.items():
        projects = reg.get(agency) or []
        if not projects:
            continue
        matcher = RegistryMatcher(projects)
        for tv in tenders:
            if not org_re.search(tv.org):
                continue
            stats[f"{agency}_tenders"] += 1
            for pid, s, status, rid, reasons in matcher.decide(tv):
                rows.append({"tender_id": tv.tender_id, "project_id": pid, "registry_id": rid, "score": s,
                             "status": status, "reasons": reasons})
                stats[f"{agency}_{status}"] += 1
    with engine.begin() as conn:
        res = write_links(conn, "nhai_registry", rows)
    return {**res, **stats}


def link_seed(engine) -> dict:
    """Tenders accepted for a tracker project by the main link step -> that project's registry record(s)."""
    with engine.connect() as conn:
        reg = {}
        for r in conn.execute(select(db.registry_projects.c.id, db.registry_projects.c.public_id,
                                     db.registry_projects.c.linked_project_id)
                              .where(db.registry_projects.c.linked_project_id.is_not(None))):
            reg.setdefault(r.linked_project_id, []).append(r)
        links = conn.execute(select(db.links).where(db.links.c.item_type == "tender",
                                                    db.links.c.status == "accepted")).fetchall()
    rows = []
    for lk in links:
        for r in reg.get(lk.project_id, []):
            rows.append({"tender_id": lk.item_id, "project_id": r.public_id, "registry_id": r.id,
                         "score": max(lk.score, ACCEPT), "status": "accepted",
                         "reasons": [f"tracker project {lk.project_id} ({lk.linked_by})"]})
    with engine.begin() as conn:
        return write_links(conn, "seed", rows)


def _providers() -> list[str]:
    try:
        from .sources.gepnic import load_portals
        return list(load_portals().linking.get("providers") or [])
    except OSError:
        return []


def link_all(engine) -> dict:
    """Every linker: seed, NHAI / MoRTH / NHIDCL registry, then config providers ("module:function" -> [Target])."""
    with engine.connect() as conn:
        tenders = load_tenders(conn)
    out = {"seed": link_seed(engine), "nhai_registry": link_registry(engine, tenders)}
    for spec in _providers():
        mod, _, fn = spec.partition(":")
        try:
            targets = getattr(importlib.import_module(mod), fn)(engine)
            name = re.sub(r"[^a-z0-9_]", "_", mod.rsplit(".", 1)[-1].lower())[:40]
            out[name] = link_tenders(engine, name, list(targets), tenders=tenders)
        except Exception as exc:  # noqa: BLE001 - one broken provider must not stop the others
            out[spec] = {"error": f"{type(exc).__name__}: {exc}"}
    return out


def accepted_links(conn) -> dict[str, list[dict]]:
    """tender_id -> accepted links, best first (seed links before registry matches at equal score)."""
    order = {"seed": 0, "nhai_registry": 1}
    out: dict[str, list[dict]] = defaultdict(list)
    for r in conn.execute(select(db.tender_project_links).where(db.tender_project_links.c.status == "accepted")):
        out[r.tender_id].append({"project_id": r.project_id, "registry_id": r.registry_id, "linker": r.linker,
                                 "score": r.score})
    for v in out.values():
        v.sort(key=lambda x: (order.get(x["linker"], 2), -x["score"]))
    return dict(out)
