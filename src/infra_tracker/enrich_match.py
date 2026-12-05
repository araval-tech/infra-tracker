"""Which projects / corridors a passage of a document is about (rule-based; the LLM only breaks ties).

Entities:
  corridor  name + aliases from corridor_corridors (config aliases, NHAI's corridor name), matched as phrases whose
            words may be joined by any separator ("Ahmedabad–Dholera Expressway", "Ahmedabad-Dholera expressway"),
            plus expressway numbers given as aliases (NE-8) and acronyms (VME) as upper-case whole words.
  project   every NHAI / MoRTH / NHIDCL registry row: its two end places (from the name: "(Bhoj - Morbe)",
            "Karvad - Jujuwa", "Kim to Ankleshwar") next to each other in the text, in either order, with an
            optional "to" / "and"; strengthened by its NH number, package number and km range.

A passage (sentence, list item or table row) is matched with a token index first (an entity is only tried when the
passage contains its key words), then regexes. `resolve` turns raw mentions into the entity a passage is about:
  - a package named by number together with its corridor ("Package VIII of the Vadodara–Mumbai Expressway") -> it;
  - several packages of one corridor matched by the same end places (the four "Ahmedabad - Dholera" packages) ->
    the corridor;
  - a section corridor beats its parent when its own phrase matched; an alias shared with the parent -> the parent;
  - states named in the document filter packages in other states.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from . import corridors as C
from . import nh

STATE_WORDS = {"andhra", "pradesh", "arunachal", "assam", "bihar", "chhattisgarh", "goa", "gujarat", "haryana",
               "himachal", "jharkhand", "karnataka", "kerala", "madhya", "maharashtra", "manipur", "meghalaya",
               "mizoram", "nagaland", "odisha", "orissa", "punjab", "rajasthan", "sikkim", "tamil", "nadu", "telangana",
               "tripura", "uttar", "uttarakhand", "west", "bengal", "jammu", "kashmir", "ladakh", "puducherry"}
GENERIC_PLACE = set("""junction bypass border section road highway expressway village town city district state
national corridor package phase start end point new old existing greenfield brownfield interchange bridge flyover
ring outer inner link spur near the and with from to of on at in for km nh lane lanes four six two maintenance
toll plaza connectivity port airport project projects works balance remaining development construction""".split())
SEP = r"\W{1,6}(?:to\W{1,4}|and\W{1,4}|till\W{1,4})?"

STATES = ["Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana",
          "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur",
          "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana",
          "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Delhi", "Jammu and Kashmir", "Ladakh",
          "Puducherry", "Chandigarh"]
_STATE_RE = re.compile(r"\b(" + "|".join(re.escape(s) for s in sorted(STATES, key=len, reverse=True)) +
                       r"|Orissa|J&K|Jammu & Kashmir)\b", re.I)
_ROW_STATE_RE = re.compile(r"\bstate of\s+" + _STATE_RE.pattern, re.I)


def states_in(text: str) -> set[str]:
    out = set()
    for m in _STATE_RE.finditer(text or ""):
        s = m.group(1)
        s = {"orissa": "Odisha", "j&k": "Jammu and Kashmir", "jammu & kashmir": "Jammu and Kashmir"}.get(s.lower(), s)
        out.add(next((x for x in STATES if x.lower() == s.lower()), s))
    return out


def tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z][a-z]+", (text or "").lower()))


def _words(s: str) -> list[str]:
    return [w for w in re.findall(r"[A-Za-z][A-Za-z.']*", s or "") if w]


def phrase_re(s: str) -> re.Pattern | None:
    """'Ahmedabad–Dholera Expressway' -> /ahmedabad\\W{1,6}dholera\\W{1,6}expressway/i (any separator)."""
    ws = [re.escape(w.strip(".")) for w in _words(s) if w.strip(".")]
    if not ws:
        return None
    return re.compile(r"(?<![A-Za-z])" + r"\W{1,6}".join(ws) + r"(?![A-Za-z])", re.I)


_NE = re.compile(r"^NE[\s-]*0?(\d{1,2})$", re.I)


@dataclass
class Entity:
    id: str
    kind: str  # project | corridor
    name: str
    states: set[str]
    patterns: list[tuple[re.Pattern, float, str]] = field(default_factory=list)
    need: list[set[str]] = field(default_factory=list)  # token sets: one must be a subset of the passage's tokens
    nh: set[str] = field(default_factory=set)
    corridor: str | None = None  # project: its most specific corridor
    corridors: list[str] = field(default_factory=list)  # project: that corridor and its ancestors
    parent: str | None = None  # corridor: parent corridor
    members: set[str] = field(default_factory=set)  # corridor: package public ids (all levels)
    package_no: int | None = None
    km: tuple[float, float] | None = None
    registry_id: str | None = None
    agency: str | None = None
    status_key: str | None = None
    ends: tuple[str, str] | None = None
    old_nh: set[str] = field(default_factory=set)


def project_row_conflict(entity: Entity, text: str, road_field: str = "", state_field: str = "") -> str | None:
    """Check explicit identifiers in a project row, independent of the document title."""
    states = states_in(state_field) or states_in(" | ".join(_ROW_STATE_RE.findall(text)))
    if states and entity.states and states.isdisjoint(entity.states):
        return f"row state conflicts with {entity.id}"
    row_nhs = set(nh.numbers(road_field)) | {ref["nh"] for ref in nh.from_name(text)}
    project_nhs = {nh.norm(n) for n in entity.nh if nh.norm(n)} | entity.old_nh | {
        ref["nh"] for ref in nh.from_name(entity.name)
    }
    if row_nhs and project_nhs and row_nhs.isdisjoint(project_nhs):
        return f"row highway conflicts with {entity.id}"
    return None


@dataclass
class Mention:
    entity: str
    score: float
    reasons: list[str]
    start: int


class Gazetteer:
    def __init__(self, entities: list[Entity]):
        self.entities = {e.id: e for e in entities}
        self.index: dict[str, set[str]] = defaultdict(set)
        for e in entities:
            for need in e.need:
                for t in need:
                    self.index[t].add(e.id)

    def candidates(self, toks: set[str]) -> set[str]:
        out = set()
        for t in toks:
            out |= self.index.get(t, set())
        return {eid for eid in out if any(n <= toks for n in self.entities[eid].need)}

    def find(self, text: str) -> list[Mention]:
        toks = tokens(text)
        out = []
        for eid in self.candidates(toks):
            e = self.entities[eid]
            best = None
            for pat, w, why in e.patterns:
                m = pat.search(text)
                if m and (best is None or w > best[0]):
                    best = (w, why, m.start())
            if best is None:
                continue
            score, reasons = best[0], [best[1]]
            if e.kind == "project":
                if e.nh and any(re.search(rf"\bN\.?H\.?[\s-]*(?:no\.?\s*)?{re.escape(n)}\b", text, re.I) for n in e.nh):
                    score += 0.15
                    reasons.append("NH " + "/".join(sorted(e.nh)))
                if e.km:
                    kr = C.km_range(text)
                    if kr and min(kr[1], e.km[1]) - max(kr[0], e.km[0]) > 0.5 * min(kr[1] - kr[0], e.km[1] - e.km[0]):
                        score += 0.2
                        reasons.append(f"km {kr[0]}–{kr[1]}")
            out.append(Mention(eid, round(min(score, 1.0), 3), reasons, best[2]))
        return out


def build(conn) -> Gazetteer:
    """Entities from the registry and corridor tables."""
    from . import registry
    rows = [r for r in registry.load_rows(conn, present_only=True) if r["agency"] in ("NHAI", "MoRTH", "NHIDCL")]
    cors = C.load(conn)
    direct = {}
    for c in cors.values():
        for m in c.members:
            if m["direct"]:
                direct[m["registry_id"]] = c.id

    def chain(cid):
        out = []
        while cid and cid in cors and cid not in out:
            out.append(cid)
            cid = cors[cid].parent_id
        return out

    def akey(a):
        return re.sub(r"[^a-z0-9]", "", (a or "").lower())

    ents: list[Entity] = []
    for c in cors.values():
        e = Entity(id=c.id, kind="corridor", name=c.name, states=set(c.states), parent=c.parent_id,
                   members={m["public_id"] for m in c.members})
        names = [c.name, *c.aliases]
        inherited = {akey(a) for anc in chain(c.parent_id) for a in [cors[anc].name, *cors[anc].aliases]}
        for a in dict.fromkeys(names):
            a = (a or "").strip()
            if not a or akey(a) in inherited:
                continue  # an alias shared with a parent (search only): the passage is about the parent
            m = _NE.match(a)
            if m:
                n = m.group(1)
                e.patterns.append((re.compile(rf"\bNE[\s-]*0?{n}\b(?!\d)"), 0.6, f"expressway number NE-{n}"))
                e.need.append({"ne"})
                continue
            if re.fullmatch(r"[A-Z]{2,5}", a):  # acronym: upper case, whole word
                e.patterns.append((re.compile(rf"(?<![A-Za-z]){a}(?![A-Za-z])"), 0.6, f"acronym {a}"))
                e.need.append({a.lower()})
                continue
            ws = [w.lower().strip(".") for w in _words(a)]
            places = [w for w in ws if w not in GENERIC_PLACE and len(w) > 2]
            if len(places) < 2 and not re.search(r"expressway|corridor|ring road|bypass", a, re.I):
                continue  # one place name alone is not this corridor
            if not re.search(r"corridor|expressway|\bexp\b|route|ring road|bypass", a, re.I):
                continue  # "Delhi–Meerut" alone is also the RRTS, a rail line, a bus route: the road needs its word
            pat = phrase_re(a)
            if pat is None:
                continue
            e.patterns.append((pat, 0.85 if re.search(r"expressway|corridor", a, re.I) else 0.7, f"name '{a}'"))
            e.need.append(set(ws) - {"the"})
        if e.patterns:
            ents.append(e)
    for r in rows:
        ends = C.endpoint_pair(r.get("name"))
        if not ends:
            from .tender_link import endpoints
            eps = [p for p in endpoints(r.get("name")) if p.lower() not in GENERIC_PLACE]
            ends = (eps[0], eps[1]) if len(eps) >= 2 else None
        if not ends:
            continue
        a, b = ends
        wa, wb = [w.lower() for w in _words(a)], [w.lower() for w in _words(b)]
        if not wa or not wb or all(w in GENERIC_PLACE | STATE_WORDS for w in wa) or \
                all(w in GENERIC_PLACE | STATE_WORDS for w in wb):
            continue  # "Guwahati Ring Road in the State of Assam": a state is not an end place
        pa, pb = phrase_re(a), phrase_re(b)
        if pa is None or pb is None:
            continue
        both = [re.compile(pa.pattern + SEP + pb.pattern, re.I), re.compile(pb.pattern + SEP + pa.pattern, re.I)]
        cid = direct.get(r["id"])
        if cid:  # "4L Bangalore-Chennai Expressway from Km 230 ...": its places are the corridor's own name
            cwords = {w.lower() for c2 in chain(cid) for nm in [cors[c2].name, *cors[c2].aliases] for w in _words(nm)}
            if {w for w in wa + wb if w not in GENERIC_PLACE} <= cwords:
                continue
        pm = C.package_marker(r.get("name"))
        e = Entity(id=r["public_id"], kind="project", name=r.get("name") or "", states=set(r.get("states") or []),
                   nh={n for n in re.split(r"[/,& ]+", (r.get("nh") or "").upper().replace("NH", "")) if n},
                   old_nh=set(nh.numbers(r.get("nh_old"))),
                   corridor=cid, corridors=chain(cid), package_no=pm["number"], km=C.km_range(r.get("name")),
                   registry_id=r["id"], agency=r["agency"], status_key=r.get("status_key"), ends=(a, b))
        e.patterns = [(both[0], 0.6, f"places {a} – {b}"), (both[1], 0.6, f"places {b} – {a}")]
        e.need = [set(wa) | set(wb)]
        ents.append(e)
    return Gazetteer(ents)


# ---------------------------------------------------------------------------
# resolution
# ---------------------------------------------------------------------------

_PKG_IN_TEXT = re.compile(r"(?:pkg|package)\s*[-–:#.]?\s*(?:no\.?\s*)?([IVXLC]{1,6}|\d{1,3})(?![A-Za-z0-9])", re.I)
_SECTION = re.compile(r"(?:the\s+)?([A-Z][\w.'’()/–-]*(?:[\s–-]+[A-Z][\w.'’()/–-]*){0,5})\s+(?:section|stretch|portion|leg|"
                      r"phase|part)\s+of\s+(?:the\s+)?", re.U)


_PART_OF = re.compile(r"\b(?:sections?|stretch(?:es)?|portions?|legs?|parts?|phases?|packages?|segments?)\s+of\s+(?:the\s+)?"
                      r"(?:[\w-]+\s+){0,2}$", re.I)
_NAMED_STRETCH = re.compile(r"(?:the\s+)?(?:\d+(?:\.\d+)?[\s-]*km\s+(?:long\s+)?)?([A-Z][\w’'.]*(?:[\s–-]+[A-Z][\w’'.]*){1,4})"
                            r"\s+(?:stretch|section|portion|leg)\b")


@dataclass
class Resolved:
    entity: str
    kind: str
    score: float
    reasons: list[str]
    scope: str = "whole"  # whole | section (a corridor event about one of its sections)
    section: str | None = None
    start: int = 0  # where the entity is named in the passage


def resolve(gaz: Gazetteer, mentions: list[Mention], text: str, doc_states: set[str] | None = None) -> list[Resolved]:
    if not mentions:
        return []
    ents = gaz.entities
    ms = {m.entity: m for m in mentions}
    cors = {eid: m for eid, m in ms.items() if ents[eid].kind == "corridor"}
    pkgs = {eid: m for eid, m in ms.items() if ents[eid].kind == "project"}
    # state filter for packages
    if doc_states:
        kept = {eid: m for eid, m in pkgs.items() if not ents[eid].states or ents[eid].states & doc_states}
        if kept:
            pkgs = kept
    out: list[Resolved] = []
    # a package number in the passage picks one package of a matched corridor
    pm = _PKG_IN_TEXT.search(text)
    num = None
    if pm:
        raw = pm.group(1).upper()
        num = C.roman_to_int(raw) if re.fullmatch(r"[IVXLC]+", raw) else int(raw)
    if num is not None and cors:
        for cid, cm in cors.items():
            cands = [e for e in ents.values() if e.kind == "project" and cid in e.corridors and e.package_no == num]
            ph = re.search(r"phase\s*[-–:]?\s*([IVX]{1,4}[AB]?\b|\d(?!\d))", text, re.I)
            want = None
            if ph:
                v = ph.group(1).upper()
                want = f"Phase {C.roman_to_int(v.rstrip('AB')) or v}"

            def phase_of(e):
                p = C.package_marker(e.name)["phase"]
                if not p:
                    return None
                v = p.split()[-1]
                return f"Phase {C.roman_to_int(v.rstrip('AB')) or v}"
            if want:  # numbering restarts per phase: "Phase-I (Pkg-III)"; a package of another phase is not it
                cands = [e for e in cands if phase_of(e) in (want, None)]
                if len(cands) > 1:
                    cands = [e for e in cands if phase_of(e) == want]
            if len(cands) == 1:
                return [Resolved(cands[0].id, "project", min(1.0, cm.score + 0.1),
                                 cm.reasons + [f"package {num} of {cid}"], start=cm.start)]
    # packages matched by the same end places that share a corridor -> that corridor
    grouped: dict[str, list[str]] = {}
    grouped_names: dict[str, str] = {}
    named_direct = set(cors)  # corridors named directly (not only through their packages' places)
    if len(pkgs) > 1:
        groups = defaultdict(list)
        for eid in pkgs:
            for cid in ents[eid].corridors[:1]:
                groups[cid].append(eid)
        for cid, eids in groups.items():
            if len(eids) > 1 and cid in ents:
                best = max(pkgs[e].score for e in eids)
                cors.setdefault(cid, Mention(cid, best, [f"{len(eids)} packages of {cid} named by the same places"],
                                             min(pkgs[e].start for e in eids)))
                grouped[cid] = eids
                a, b = ents[eids[0]].ends or ("", "")
                grouped_names[cid] = f"{a}–{b}" if a and b else None
                for e in eids:
                    pkgs.pop(e, None)
    # corridors: drop a parent when a child matched more specifically; a child matched only by a shared alias ->
    # keep the parent
    for cid in list(cors):
        e = ents[cid]
        if e.parent and e.parent in cors:
            if cors[cid].score >= cors[e.parent].score and not _same_reason(cors[cid], cors[e.parent]):
                cors.pop(e.parent, None)
            else:
                cors.pop(cid, None)
    # one package named by its places inside a matched corridor: the passage is about that package
    for eid in list(pkgs):
        inside = [c for c in ents[eid].corridors if c in cors]
        if inside:
            for c in inside:
                cors.pop(c, None)
    sec = _SECTION.search(text)
    spans = []
    resolved_cors = []
    for cid, m in cors.items():
        r = Resolved(cid, "corridor", m.score, m.reasons, start=m.start)
        before = text[max(0, m.start - 60):m.start]
        if sec and (sec.end() <= m.start + 3 or abs(sec.end() - m.start) < 8):
            r.scope, r.section = "section", re.sub(r"^the\s+", "", sec.group(1).strip(), flags=re.I)
            spans.append((sec.start(), sec.end(), cid))
        elif _PART_OF.search(before):
            # "the first completed section of the Delhi–Mumbai Expressway ... the 246-km Delhi–Dausa–Lalsot stretch"
            named = _NAMED_STRETCH.search(text[m.start:m.start + 220])
            r.scope, r.section = "section", (named.group(1) if named else None)
            if named:
                spans.append((m.start + named.start(), m.start + named.end(), cid))
        elif cid not in named_direct and grouped.get(cid) and len(grouped[cid]) < len(ents[cid].members):
            r.scope, r.section = "section", grouped_names.get(cid)
        resolved_cors.append(r)
    # places inside "<X> section of <corridor>" are that section, not another project
    for eid in list(pkgs):
        for a, b, cid in spans:
            if a <= pkgs[eid].start < b and cid not in ents[eid].corridors:
                pkgs.pop(eid)
                break
    out.extend(resolved_cors)
    for eid, m in pkgs.items():
        out.append(Resolved(eid, "project", m.score, m.reasons, start=m.start))
    return out


def _same_reason(a: Mention, b: Mention) -> bool:
    return bool(set(a.reasons) & set(b.reasons))


# ---------------------------------------------------------------------------
# documents -> passages
# ---------------------------------------------------------------------------

_SENT = re.compile(r"(?<=[.!?;])\s+(?=[A-Z0-9(₹\"'])|\n+")


def passages(title: str, body: str, kind: str | None = None) -> list[str]:
    """Sentences / list items / table rows. Parliament answers (PDF text) also get 3-line windows, because a table
    row is often split across lines."""
    out = [title] if title else []
    lines = [" ".join(l.split()) for l in (body or "").splitlines() if l.strip()]
    for l in lines:
        if l.startswith("|"):
            out.append(l)
            continue
        out.extend(s for s in (" ".join(x.split()) for x in _SENT.split(l)) if 12 <= len(s) <= 1500)
    if kind == "parliament_question":  # PDF tables: a row starting with its serial number, wrapped over lines
        for i in range(len(lines)):
            if re.match(r"^\d{1,3}[.)]?\s+\S", lines[i]) and not lines[i].startswith("|"):
                row = [lines[i]]
                for nxt in lines[i + 1:i + 4]:
                    if re.match(r"^\d{1,3}[.)]?\s+\S", nxt):
                        break
                    row.append(nxt)
                out.append(" ".join(row))
    return list(dict.fromkeys(out))

