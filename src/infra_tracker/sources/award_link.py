"""Award rows / filings -> registry projects (or a corridor), with a score and the reasons, or why not.

Signals (score 0..1, like the tender linker):
  NH number equal                                   +0.30
  km / chainage range overlapping the package's     +0.30 (>= 50 % of the shorter range); same NH, no overlap -0.20
  corridor named in the text (a corridor alias)     +0.15
  package number equal ("Pkg-IX", "Package 9", "Phase-I Package-VIII") on a named corridor or the same NH  +0.25;
  another package of a named corridor: never that package (score 0), nor pinned by corridors.span_match
  place names of the project (both ends +0.40, one +0.15)
  state equal +0.10 / different -0.30
  length within 10 %                                +0.10
accepted: best >= 0.60 and >= 0.15 above the runner-up (publish confidence 0.9); weak: best >= 0.35 with that
margin (confidence 0.6); otherwise unlinked, with the reason (no candidate on that NH / state, a tie, too weak).
A text that names a corridor but no package it can pin is linked to the corridor (weak).
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select

from .. import corridors as C
from .. import db
from .. import enrich_store as es

ACCEPT = 0.60
REVIEW = 0.35
MARGIN = 0.15

STATES = ["Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana",
          "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya",
          "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura",
          "Uttar Pradesh", "Uttarakhand", "West Bengal", "Delhi", "Jammu and Kashmir", "Ladakh", "Puducherry",
          "Chandigarh", "Andaman and Nicobar Islands", "Dadra and Nagar Haveli and Daman and Diu", "Lakshadweep"]
_STATE_ALIAS = {"orissa": "Odisha", "uttaranchal": "Uttarakhand", "jammu & kashmir": "Jammu and Kashmir", "j&k":
                "Jammu and Kashmir", "nct of delhi": "Delhi", "pondicherry": "Puducherry", "dadar & nagar haveli":
                "Dadra and Nagar Haveli and Daman and Diu", "dadra & nagar haveli": "Dadra and Nagar Haveli and Daman and Diu",
                "dadra and nagar haveli": "Dadra and Nagar Haveli and Daman and Diu", "daman and diu":
                "Dadra and Nagar Haveli and Daman and Diu", "andaman & nicobar": "Andaman and Nicobar Islands"}
STATE_RE = re.compile(r"(?<![A-Za-z])(" + "|".join(
    re.escape(s) for s in sorted([*STATES, *(k.title() for k in _STATE_ALIAS), "J&K", "NCT of Delhi"], key=len, reverse=True))
    + r")(?![A-Za-z])", re.I)


def canon_state(s: str) -> str | None:
    k = re.sub(r"^the\s+", "", " ".join((s or "").split()).lower())
    k = re.sub(r"\s*&\s*", " & ", k)
    if k in _STATE_ALIAS:
        return _STATE_ALIAS[k]
    for st in STATES:
        if st.lower() == k:
            return st
    return None


def states_in(text: str | None) -> list[str]:
    out = []
    for m in STATE_RE.finditer(text or ""):
        st = canon_state(m.group(1))
        if st and st not in out:
            out.append(st)
    return out


# --- NH numbers ------------------------------------------------------------------------------------------------

_NH_TEXT = re.compile(r"(?<![A-Za-z])(?:N\.?\s?H\.?|national\s+highway)(?:\s*(?:no\.?|number))?\s*[-–.:]?\s*"
                      r"(\d{1,4}\s?[A-Z]{0,2}|NE\s?-?\s?\d{1,2}[A-Z]?)(?![\dA-Za-z])", re.I)


def norm_nh(v: str | None) -> str | None:
    """'NH-16' -> '16'; 'NE-04' / 'NE 4' -> 'NE4'; '753 BE' -> '753BE'; '148 -N' -> '148N'."""
    p = re.sub(r"(?i)^\s*n\.?\s?h\.?\s*[-.]?\s*", "", v or "").strip().upper()
    p = re.sub(r"[\s-]", "", p)
    m = re.fullmatch(r"NE0*(\d{1,2}[A-Z]?)", p)
    if m:
        return "NE" + m.group(1)
    m = re.fullmatch(r"0*(\d{1,4})([A-Z]{0,2})", p)
    if m:
        return m.group(1) + m.group(2)
    return None


def nh_set(v: str | None) -> set[str]:
    """An NH cell or a registry `nh` value -> normalised numbers ('16,216A' -> {'16', '216A'})."""
    out = set()
    for part in re.split(r"[/,&;]| and ", v or ""):
        n = norm_nh(part)
        if n and n not in ("0", "TBD", "NA"):
            out.add(n)
    return out


def nh_in_text(text: str | None) -> set[str]:
    return {n for m in _NH_TEXT.finditer(text or "") if (n := norm_nh(m.group(1)))}


# --- package numbers ------------------------------------------------------------------------------------------

_PKG = re.compile(r"(?<![A-Za-z])(?:pkg|package|pack)\s*[.\-–:#]?\s*(?:no\.?\s*)?[-–]?\s*([IVXLC]{1,6}|\d{1,3})(?:[AB])?"
                  r"(?![A-Za-z0-9])", re.I)


def package_numbers(text: str | None) -> list[int]:
    out = []
    for m in _PKG.finditer(" ".join((text or "").replace("-\n", "-").split())):
        raw = m.group(1).upper()
        n = C.roman_to_int(raw) if re.fullmatch(r"[IVXLC]+", raw) else int(raw)
        if n and n not in out:
            out.append(n)
    return out


# --- km ranges ------------------------------------------------------------------------------------------------

def km_ranges(text: str | None) -> list[tuple[float, float]]:
    """Every km / chainage range in the text (corridors.km_range rules, applied repeatedly)."""
    t = " ".join((text or "").split())
    out = []
    for rx in (C._KM_RANGE, C._KM_RANGE_PLACES):
        for m in rx.finditer(t):
            try:
                a, b = C._km(m.group(1)), C._km(m.group(2))
            except ValueError:
                continue
            if a == b or abs(a - b) > 1500:
                continue
            r = (min(a, b), max(a, b))
            if r not in out:
                out.append(r)
    return out


def _overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
    lo, hi = max(a[0], b[0]), min(a[1], b[1])
    if hi <= lo:
        return 0.0
    return (hi - lo) / max(min(a[1] - a[0], b[1] - b[0]), 1e-9)


# --- place names ------------------------------------------------------------------------------------------------

_STOP = set("""section sections road roads highway highways bypass package pkg phase lane lanes laning lanning widening
construction development upgradation improvement from with existing flyover junction bridge repair maintenance
rehabilitation strengthening stretch corridor expressway greenfield brownfield access controlled state district village
city town near including part balance work works ring outer inner link spur connectivity length standard paved shoulder
shoulders design chainage between upto under mode project projects north south east west four two six eight over major
minor high level culvert culverts missing point other port national border interchange toll plaza reconstruction start
end portion segment intermediate single double hybrid annuity basis item rate engineering procurement contract
contracts total proposal request letter acceptance award lowest bidder gujarat maharashtra pradesh nadu bengal
metro rail railway railways line lines station stations elevated viaduct underground extension depot namma yellow blue
green pink purple orange aqua magenta violet grey gray doubling tripling quadrupling third fourth electrification
new""".split())


def endpoints(name: str | None) -> list[str]:
    """Place-name phrases of a project name ('Karvad - Jujuwa', 'Handia to Varanasi Section') -> ['Karvad', 'Jujuwa']."""
    t = re.sub(r"\((?:new|old)?\s*n\.?h[^)]*\)", " ", name or "", flags=re.I)
    t = C._KM_RANGE.sub(" ", t)
    t = _NH_TEXT.sub(" ", t)
    t = re.sub(r"\b\d+\s*-?\s*L\b|\b\d+\s*lan\w*", " ", t, flags=re.I)
    out = []
    for part in re.split(r"\s*(?:[-–—/,;&()\[\]]|\bto\b|\band\b|\bof\b|\bon\b|\bat\b|\bin\b|\bfor\b)\s*", t, flags=re.I):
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


def _end_re(e: str) -> re.Pattern:
    words = e.split()
    alts = [re.escape(e)] + [re.escape(w) for w in words if len(w) >= 5]
    return re.compile(r"(?<![A-Za-z])(?:" + "|".join(alts) + r")(?![A-Za-z])", re.I)


# ---------------------------------------------------------------------------------------------------------------
# the index
# ---------------------------------------------------------------------------------------------------------------

@dataclass
class Cand:
    entity_id: str  # citizen public id
    registry_id: str
    agency: str
    name: str
    nh: set[str]
    states: list[str]
    length_km: float | None
    ranges: list[tuple[float, float]]
    package_no: int | None
    corridors: list[str]
    ends: list[str]
    end_res: list[re.Pattern]
    status_key: str | None = None
    loa_date: str | None = None
    appointed_date: str | None = None
    contractor: str | None = None
    cost_cr: float | None = None
    mode_key: str | None = None


@dataclass
class Cor:
    id: str
    name: str
    alias_res: list[re.Pattern]
    states: list[str]
    members: list[str]  # registry ids


@dataclass
class Link:
    entity_id: str | None
    entity_kind: str | None
    score: float
    status: str  # accepted | weak | unlinked
    reasons: list[str] = field(default_factory=list)
    unlinked_reason: str | None = None
    registry_id: str | None = None

    @property
    def confidence(self) -> float:
        from .award_store import CONFIDENT, WEAK
        return CONFIDENT if self.status == "accepted" else WEAK


def _alias_re(a: str) -> re.Pattern | None:
    a = (a or "").strip()
    if len(a) < 3:
        return None
    if re.fullmatch(r"[A-Z]{2,5}", a):  # an acronym (VME, DME): whole word, upper case
        return re.compile(rf"(?<![A-Za-z]){a}(?![A-Za-z])")
    parts = [re.escape(p) for p in re.split(r"[\s–—\-]+", a) if p]
    if len(parts) < 2:
        return None  # a single place name is not a corridor alias
    return re.compile(r"(?<![A-Za-z])" + r"[\s–—\-]{0,5}".join(parts) + r"(?![A-Za-z])", re.I)


class Index:
    """Registry projects of the road agencies (NHAI / MoRTH / NHIDCL / state bodies) and the corridors."""

    def __init__(self, cands: list[Cand], cors: list[Cor], span=None):
        self.cands = cands
        self.cors = cors
        self.span = span  # (corridors.load(), corridors.span_indexes()) for corridors.span_match, when built
        self.by_id = {c.registry_id: c for c in cands}
        self.by_nh: dict[str, list[Cand]] = defaultdict(list)
        self.by_word: dict[str, list[Cand]] = defaultdict(list)
        for c in cands:
            for n in c.nh:
                self.by_nh[n].append(c)
            for e in c.ends:
                for w in e.lower().split():
                    if len(w) >= 5:
                        self.by_word[w].append(c)

    @classmethod
    def build(cls, conn, agencies: tuple[str, ...] | None = None) -> "Index":
        mem: dict[str, list[dict]] = defaultdict(list)
        for r in conn.execute(select(es.corridor_members)).mappings():
            mem[r["registry_id"]].append(dict(r))
        cor_rows = {r["id"]: dict(r) for r in conn.execute(select(es.corridor_corridors)).mappings()}
        cor_alias_res = {cid: [x for x in (_alias_re(a) for a in dict.fromkeys(
            a for a in [c["name"], c["short_name"], *(db.loads(c["aliases"], []) or [])] if a)) if x]
            for cid, c in cor_rows.items()}
        cor_res = {rid: [rx for m in ms for rx in cor_alias_res.get(m["corridor_id"], [])] for rid, ms in mem.items()}
        cands = []
        q = select(db.registry_projects).where(db.registry_projects.c.present.is_(True))
        if agencies:
            q = q.where(db.registry_projects.c.agency.in_(list(agencies)))
        for r in conn.execute(q).mappings():
            name = r["name"] or r["package_name"] or ""
            ms = mem.get(r["id"], [])
            direct = [m for m in ms if m["direct"]] or ms
            ranges = [(m["km_from"], m["km_to"]) for m in direct if m["km_from"] is not None]
            if not ranges:
                ranges = km_ranges(name)[:1]
            pno = next((m["package_no"] for m in direct if m["package_no"] is not None), None)
            if pno is None:
                pm = C.package_marker(name)
                pno = pm["number"] if pm["label"] and pm["label"].startswith("Pkg") else None
            ends = [e for e in endpoints(name)
                    if not any(rx.fullmatch(e) or rx.search(e + " Expressway") for rx in cor_res.get(r["id"], []))]
            cands.append(Cand(r["public_id"], r["id"], r["agency"], name, nh_set(r["nh"]) | nh_in_text(name),
                              db.loads(r["states"], []) or [], r["length_km"], ranges, pno,
                              [m["corridor_id"] for m in ms], ends, [_end_re(e) for e in ends], r["status_key"],
                              r["loa_date"], r["appointed_date"], r["contractor"], r["cost_cr"], r["mode_key"]))
        cors = []
        for r in conn.execute(select(es.corridor_corridors)).mappings():
            aliases = [r["name"], r["short_name"], *(db.loads(r["aliases"], []) or [])]
            res = [x for x in (_alias_re(a) for a in dict.fromkeys(a for a in aliases if a)) if x]
            members = [m["registry_id"] for m in conn.execute(select(es.corridor_members.c.registry_id).where(
                es.corridor_members.c.corridor_id == r["id"])).mappings()]
            cors.append(Cor(r["id"], r["name"], res, db.loads(r["states"], []) or [], members))
        span = None
        try:  # the shared corridor -> package matcher (km / chainage, end places), as enrich_extract.attach_packages
            from .. import registry
            ccors = C.load(conn)
            span = (ccors, C.span_indexes(ccors, {x["id"]: x for x in registry.load_rows(conn, present_only=True)}))
        except Exception:  # noqa: BLE001 - without it a corridor-only text stays on the corridor
            span = None
        return cls(cands, cors, span)

    def _corridor_link(self, cor: Cor, text: str, why: list[str], reason: str, score: float = 0.4) -> Link:
        """A text that names a corridor but no single package by this scorer: corridors.span_match pins the package
        when the text's km range covers it (accepted) or two of its end places name it (weak, as attach_packages
        caps place matches at 0.7); else the corridor itself (weak)."""
        if self.span:
            ccors, idx = self.span
            hits = C.span_match(cor.id, text, ccors, idx)
            pkgs = {h["registry_id"] for h in hits}
            named_pkgs = package_numbers(text)
            if len(pkgs) == 1:
                h = hits[0]
                c = self.by_id.get(h["registry_id"])
                if c is not None and named_pkgs and c.package_no is not None and c.package_no not in named_pkgs:
                    why = [*why, f"package {c.package_no} by span, but the text names {', '.join(map(str, named_pkgs))}"]
                elif c is not None:
                    st = "accepted" if h.get("how") == "km" else "weak"
                    return Link(c.entity_id, "project", 0.7 if st == "accepted" else 0.5, st,
                                [f"corridor named: {cor.name}", f"package by {h.get('how')} (corridors.span_match)"],
                                registry_id=c.registry_id)
        return Link(cor.id, "corridor", score, "weak", [f"corridor named: {cor.name}", *why], reason)

    # -- scoring ---------------------------------------------------------------------------------------------
    def corridors_named(self, text: str) -> list[Cor]:
        hit = [c for c in self.cors if any(rx.search(text) for rx in c.alias_res)]
        # the most specific first: fewest members (a section corridor before its parent)
        return sorted(hit, key=lambda c: (len(c.members), c.id))

    def link(self, text: str, *, nh: set[str] | None = None, states: list[str] | None = None,
             length_km: float | None = None, agencies: tuple[str, ...] | None = None,
             hints: dict | None = None) -> Link:
        """hints (tie-breakers when several registry records describe one stretch): loa_date, cost_cr, mode."""
        t = " ".join((text or "").split())
        nh = set(nh or set()) | nh_in_text(t)
        states = [s for s in (states or []) if s] or states_in(t)
        ranges = km_ranges(t)
        pkgs = package_numbers(t)
        cors = self.corridors_named(t)
        cor_members = {rid for c in cors for rid in c.members}
        t_places = t  # corridor names blanked: "Vadodara-Mumbai Expressway" is not the place Vadodara
        for c in cors:
            for rx in c.alias_res:
                t_places = rx.sub(lambda m: " " * len(m.group(0)), t_places)
        pool: dict[str, Cand] = {}
        for n in nh:
            for c in self.by_nh.get(n, []):
                pool[c.registry_id] = c
        for w in set(re.findall(r"[a-z][a-z.']{4,}", t.lower())):
            for c in self.by_word.get(w, []):
                pool[c.registry_id] = c
        for rid in cor_members:
            if rid in self.by_id:
                pool[rid] = self.by_id[rid]
        if agencies:
            pool = {k: v for k, v in pool.items() if v.agency in agencies}
        if not pool:
            if cors:
                return self._corridor_link(cors[0], t, [], "names the corridor but no package / km range / place of "
                                                            "one package")
            return Link(None, None, 0.0, "unlinked", [], _why_none(nh, states, agencies))
        scored = []
        for c in pool.values():
            s, why = self._score(c, t_places, nh, states, ranges, pkgs, cors, length_km)
            if s > 0 and hints:
                s, why = _tie_break(c, s, why, hints)
            scored.append((s, c, why))
        scored.sort(key=lambda x: (-x[0], x[1].registry_id))
        best_s, best, why = scored[0]
        runner = scored[1][0] if len(scored) > 1 else 0.0
        if best_s >= ACCEPT and best_s - runner >= MARGIN:
            return Link(best.entity_id, "project", min(1.0, best_s), "accepted", why, registry_id=best.registry_id)
        if best_s >= REVIEW and best_s - runner >= MARGIN:
            return Link(best.entity_id, "project", min(1.0, best_s), "weak", why, registry_id=best.registry_id)
        if best_s >= REVIEW:
            tie = [f"{c.entity_id} ({s:.2f})" for s, c, _ in scored[:3]]
            if cors and all(c.registry_id in cor_members for _, c, _ in scored[:2]):
                return self._corridor_link(cors[0], t, [f"packages tie: {', '.join(tie)}"],
                                           "names the corridor; two of its packages score alike",
                                           min(1.0, round(best_s, 3)))
            return Link(None, None, min(1.0, round(best_s, 3)), "unlinked", why, "ambiguous: " + ", ".join(tie))
        if cors:
            return self._corridor_link(cors[0], t, [], "names the corridor but no package / km range / place of one "
                                                       "package")
        return Link(None, None, round(best_s, 3), "unlinked", why,
                    f"best candidate {best.entity_id} scored only {best_s:.2f}")

    @staticmethod
    def _score(c: Cand, t: str, nh: set[str], states: list[str], ranges, pkgs, cors: list[Cor],
               length_km: float | None) -> tuple[float, list[str]]:
        s, why = 0.0, []
        nh_hit = bool(c.nh and nh and c.nh & nh)
        if nh_hit:
            s += 0.30
            why.append("NH-" + "/".join(sorted(c.nh & nh)))
        named = [k.id for k in cors if k.id in c.corridors]
        hits = [e for e, rx in zip(c.ends, c.end_res) if rx.search(t)]
        # a km range only means something on the same road: same NH, a named corridor of the package, or its places
        if c.ranges and ranges and (nh_hit or named or hits):
            best = max(_overlap(a, b) for a in c.ranges for b in ranges)
            if best >= 0.5:
                s += 0.30
                why.append(f"km overlap {best:.0%} ({ranges[0][0]:g}–{ranges[0][1]:g} vs {c.ranges[0][0]:g}–{c.ranges[0][1]:g})")
            elif (nh_hit or any(k in c.corridors for k in (x.id for x in cors))) and best == 0.0:
                s -= 0.20
                why.append("km ranges do not overlap")
        if named:
            s += 0.15
            why.append(f"corridor {named[0]}")
        if pkgs and c.package_no is not None and (named or nh_hit):
            if c.package_no in pkgs:
                s += 0.25
                why.append(f"package {c.package_no}")
            elif named:
                # the text names another package of this corridor: never this one, whatever the km or places say
                # (a spur's own km 79-91 is not the main line's km 77-103; Package-16 starts where Package-15 ends)
                why.append(f"package {c.package_no} not named (text: {', '.join(map(str, pkgs))})")
                return 0.0, why
        if len(hits) >= 2:
            s += 0.40
            why.append("places: " + ", ".join(hits[:3]))
        elif hits:
            s += 0.15
            why.append("place: " + hits[0])
        if states and c.states:
            if set(states) & set(c.states):
                s += 0.10
                why.append("state: " + "/".join(sorted(set(states) & set(c.states))))
            else:
                s -= 0.30
                why.append(f"state differs ({', '.join(states)} vs {', '.join(c.states)})")
        if length_km and c.length_km and c.length_km > 0 and abs(length_km - c.length_km) <= 0.1 * c.length_km:
            s += 0.10
            why.append(f"length {length_km:g} km")
        return round(max(0.0, s), 3), why


_MODE_KEY = {"EPC": "epc", "HAM": "ham", "BOT": "bot", "BOT TOLL": "bot_toll", "BOT (TOLL)": "bot_toll",
             "BOT ANNUITY": "bot_annuity", "TOT": "tot", "ITEM RATE": "item_rate"}


def _tie_break(c: Cand, s: float, why: list[str], hints: dict) -> tuple[float, list[str]]:
    why = list(why)
    loa = hints.get("loa_date")
    if loa and c.loa_date and loa == c.loa_date:
        s += 0.20
        why.append(f"LoA date {loa} equal")
    cost = hints.get("cost_cr")
    if cost and c.cost_cr and abs(cost - c.cost_cr) <= 0.03 * c.cost_cr:
        s += 0.10
        why.append(f"cost {cost:g} cr ~ {c.cost_cr:g} cr")
    mode = _MODE_KEY.get(re.sub(r"\s+", " ", (hints.get("mode") or "").upper()).strip())
    if mode and c.mode_key and (mode == c.mode_key or mode == "bot" and c.mode_key.startswith("bot")):
        s += 0.05
        why.append(f"mode {c.mode_key}")
    return round(s, 3), why


def _why_none(nh: set[str], states: list[str], agencies) -> str:
    bits = []
    if nh:
        bits.append("NH " + "/".join(sorted(nh)))
    if states:
        bits.append(", ".join(states))
    where = f" ({'; '.join(bits)})" if bits else ""
    reg = "/".join(agencies) if agencies else "any"
    return f"no {reg} registry project shares its NH, place names or corridor{where}"
