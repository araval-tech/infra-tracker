"""MoSPI's Flash Report (sources/mospi_flash.py): the railway ministry's rows and MoHUA's urban public transport rows
(metro / RRTS), linked 1:1 to our rail projects and metro lines, and handed to the rail and metro registries.

Linking (link). A row is linked only when exactly one record fits; nothing is guessed.

  railway rows   -> our rail projects (registry_projects agency rail | hsr | dfc, sources/rail_registry.py). The
                    places of the record's name (or an alias) are all in the row's name and at least half of the
                    row's places are in the record's (rail_common.place_tokens, spelling-tolerant), the same state
                    (when both give one), a compatible kind of work and length (rail_registry.kinds_compatible /
                    km_compatible), the same zonal railway when both name one, and the cost agreeing within COST_TOL
                    where the record holds a cost. A record without a cost needs all of the row's places or a length
                    within LEN_TOL. A candidate is ruled out only by a stated disagreement (cost, zone); if more than
                    one is left, the row is held. Rows of a metro railway (Kolkata) go to the metro catalogue.
  metro rows     -> the metro catalogue (config/metro.toml): the project (phase) the name names
                    (metro_catalogue.match_projects, among the systems of the row's state), else the one line the
                    name names (its aliases, or both ends). The corporation must not be another city's, and the cost
                    must agree within COST_TOL with the project's (or line's) where we hold one. A phase of several
                    lines stays a phase: its figures go to the project, never to one line of it or to a package.
  held           rows that fit no record, or more than one, or whose cost or zone disagree: the reason is kept
                    (unlinked_reason); `tracker mospi status --held` lists them. Two rows on one record: both held.
  skipped        rows that are not a line or a metro project (signalling, workshops, factories, station
                    redevelopment, electrification-only works).

No rail project or metro line is created from a row: the rail registry's projects come from Parliament's and PIB's
own lists, the metro lines from the catalogue. Held rows are counted and listed instead.

Use. Nothing is written into the rail or metro tables here. The rail registry's snapshot reads rail_observations()
(one observation per linked row, routed to its record by id), the metro registry reads metro_facts() (facts on the
project or line). There the report is one more official source, resolved by their own rules, with the road pages'
rules for a second-hand register (app/scripts/lead-rules.mjs):
  status       a newer "ongoing" listing (with a start month) leads over an older "sanctioned" / unpublished status;
               it never undoes a completion another official source states;
  dates        the report's original date of completion (the promise) and its revised date fill a gap only: a target
               another official source gives stays the target, and the report's dates are listed beside it; where
               there is none, the revised (else original) date is the target, and late once it has passed;
  costs        the original cost fills a missing sanctioned cost; a revised cost is the latest cost when it is newer
               and not below the newest figure another official source gives (the report can raise the cost a page
               shows, never lower it);
  approval     the approval month fills a missing sanction date (an exact date from PIB or Parliament is kept);
  progress     physical progress and (rail) expenditure as of the report's month, newest wins;
  metro        figures for a phase of several lines stay the phase's (scope "project"); a line the catalogue shows only
               once sanctioned is not revealed by the report alone.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from sqlalchemy import inspect, select

from .. import db
from . import mospi_flash as M

SOURCE = M.SOURCE  # rail facts: source "mospi_flash"
METRO_SOURCE = "mospi"  # metro facts: source "mospi" (metro sources are short keys: pib, sansad, corp ...)
CONFIDENCE = 0.85
COST_TOL = 0.25  # report cost vs ours: the nearest of (original, revised) x (sanctioned, latest), relative
LEN_TOL = 0.10
REVISED_FLOOR = 0.8  # a "revised" cost below 80 % of the original is not a revision we can explain: not used
MIN_BACK = 0.5  # share of the row's places that must be in the record's name

_ZONES = {"CR", "ER", "ECR", "ECOR", "NR", "NCR", "NER", "NFR", "NWR", "SR", "SCR", "SER", "SECR", "SWR", "WR", "WCR",
          "SCOR", "MR", "KR"}
_BODIES = ("RVNL", "IRCON", "RLDA", "KRIDE", "NHSRCL", "DFCCIL", "MRVC", "CORE")
# zones carved from others (South Coast Railway, 2025: from SCR and ECoR): the same family for the zone check
_ZONE_FAMILY = {"SCOR": "SCR", "ECOR": "SCR"}

# not a line: signalling, rolling-stock works, stations, electrification-only works
_NOT_A_LINE = re.compile(
    r"collision avoidance|\btcas\b|kavach|train protection|signall?ing|workshop|factory|manufactur|maintenance|"
    r"\bcoach|locomotive|wagon|rolling stock|redevelop|development of [\w .]*station|upgradation of [\w .]*stations?|"
    r"crossing station at|test track|raising of speed|electrification of|\bdepot\b", re.I)
_METRO_WORD = re.compile(r"\bmetro\b|\brrts\b|regional rapid|rapid transit|\bmrts\b|\bdmrts\b", re.I)
_KM = re.compile(r"(\d+(?:\.\d+)?)\s*(?:r?km|rkm|kms)\b", re.I)
_REF = re.compile(r"\(?\s*(?:umbrella work\s*)?(?:pb\s*#?|item)\s*[\w.]*\s*/[\w/ .-]*\)?", re.I)
_ZONE_PREFIX = re.compile(
    r"^(?:South Central|Western|Central|East Central|Northern|Southern|South Western|Northeast Frontier|"
    r"North East Frontier|West Central|East Coast|South Coast|North Western|Eastern|South Eastern|South East Central|"
    r"North Eastern|North Central)\s+Railways?\s*[-–]?\s*", re.I)


# ---------------------------------------------------------------------------
# rows
# ---------------------------------------------------------------------------

def kind_of_row(r: dict) -> str:
    """rail | metro | road."""
    if M.is_road(r):
        return "road"
    if M.RAIL_MINISTRY.search(r.get("ministry") or "") and not _METRO_WORD.search(r.get("name") or ""):
        return "rail"
    return "metro"


def rail_agency(agency: str | None) -> tuple[str | None, str | None]:
    """'(CAO/C/SCoR SCoR mor)' -> (None, 'SCOR'); 'CMD / RVNL RVNL mor' -> ('RVNL', None);
    'CGM Electrical IRCON WCR mor' -> ('IRCON', 'WCR'): the executing body, and the zonal railway it reports under."""
    toks = [t for t in re.split(r"[\s/,]+", (agency or "").upper()) if t]
    body = next((b for b in _BODIES if b in toks), None)
    zone = None
    if toks and toks[-1] == "MOR" and len(toks) > 1 and toks[-2] in _ZONES:
        zone = toks[-2]
    return body, zone


def clean_rail_name(name: str) -> str:
    """The places and the kind of work: references ('Umbrella work PB57/2019-20/NR'), the zone's name, lengths and
    excluded sections ('excl. Purna - Mudkhed') taken out."""
    from .rail_common import clean_name
    n = _REF.sub(" ", name or "")
    n = re.sub(r"umbrella work", " ", n, flags=re.I)
    n = _ZONE_PREFIX.sub("", n.strip())
    n = re.sub(r"\((?:[A-Za-z ]+Railway)\)", " ", n)
    n = re.sub(r"\b(?:excl?\.?|excluding)\s+[^,;]*?(?=\s+incl\b|$)", " ", n, flags=re.I)
    n = re.sub(r"[\[(]?\s*\d+(?:\.\d+)?\s*(?:r?km|rkm|kms)\b\.?[\])]?", " ", n, flags=re.I)
    return clean_name(n)


def km_of(name: str) -> float | None:
    """The row's length when its name gives exactly one ('Kotipalli-Narsapur 57.21 km'); several: None."""
    kms = {float(x) for x in _KM.findall(name or "")}
    return kms.pop() if len(kms) == 1 else None


def _states(r: dict) -> list[str]:
    return db.loads(r.get("states"), None) or ([r["state"]] if r.get("state") else [])


def _rel(a: float, b: float) -> float:
    return abs(a - b) / max(a, b)


def cost_gap(row: dict, ours: list[float]) -> float | None:
    """How far our cost is from the report's: 0 when one of our figures lies between the report's original and
    revised cost (a revision in between: projects are re-costed over the years), else the nearest relative
    difference. None when either side has none."""
    mine = [v for v in (row.get("cost_original_cr"), row.get("cost_revised_cr")) if v and v > 0]
    ours = [v for v in ours if v and v > 0]
    if not mine or not ours:
        return None
    if any(min(mine) <= v <= max(mine) for v in ours):
        return 0.0
    return min(_rel(a, b) for a in mine for b in ours)


# ---------------------------------------------------------------------------
# railway rows -> rail projects
# ---------------------------------------------------------------------------

def rail_records(conn) -> list[dict]:
    from .rail_common import AGENCIES, place_tokens
    out = []
    for r in conn.execute(select(db.registry_projects).where(db.registry_projects.c.agency.in_(AGENCIES),
                                                             db.registry_projects.c.present.is_(True))).mappings():
        a = db.loads(r["attrs"], {}) or {}
        names = list(dict.fromkeys([r["name"] or "", *(a.get("aliases") or [])]))
        out.append({"id": r["id"], "public_id": r["public_id"], "name": r["name"], "kind": a.get("kind"),
                    "km": r["length_km"], "states": set(db.loads(r["states"], []) or []),
                    "zone": (a.get("zone") or "").upper() or None, "body": (r["piu"] or "").upper() or None,
                    "costs": [v / 1e7 for v in (a.get("sanctioned_cost_inr"), a.get("latest_cost_inr"),
                                                r["cost_inr"]) if v],
                    "tokens": [place_tokens(n) for n in names if n]})
    return out


def _back(toks: list[str], rec_tokens: list[list[str]]) -> float:
    from .rail_registry import _tok_eq
    if not toks:
        return 0.0
    return max((sum(1 for x in toks if any(_tok_eq(x, u) for u in t)) / len(toks) for t in rec_tokens), default=0.0)


def match_rail(r: dict, recs: list[dict]) -> dict:
    """{status: accepted | held | skipped, registry_id, entity_id, score, reasons, why}."""
    from .rail_common import place_tokens
    from .rail_registry import fine_kind, kinds_compatible, km_compatible, name_match

    body, zone = rail_agency(r.get("agency"))
    if body == "CORE" or _NOT_A_LINE.search(r.get("name") or ""):
        return {"status": "skipped", "why": "not a line project (signalling, works, stations or electrification)"}
    name = clean_rail_name(r["name"])
    kind, km, states = fine_kind(name), km_of(r["name"]), set(_states(r))
    toks = place_tokens(name)
    if len(toks) == 1 and len(toks[0].split()) == 2:
        toks = toks[0].split()  # 'Yeshvanthpur Channasandra 21.7 km': two places with no dash between them
    if len(toks) < 2:
        return {"status": "held", "why": "the name gives fewer than two places"}
    m_via = re.search(r"(?i)\bvia\s+([A-Za-z][A-Za-z .]+?)(?:\s+\d|,|$)", name)
    via = [w for w in place_tokens(m_via.group(1))] if m_via else []
    near, fits = [], []
    for c in recs:
        fwd = max((name_match(toks, t) for t in c["tokens"]), default=0.0)
        if fwd < 0.99:
            continue
        back = _back(toks, c["tokens"])
        if back < MIN_BACK:
            near.append((c, f"only {back:.0%} of the row's places are in {c['name']!r}"))
            continue
        if c["states"] and states and not (c["states"] & states):
            near.append((c, f"{c['name']!r} is in {', '.join(sorted(c['states']))}"))
            continue
        if not kinds_compatible(c["kind"], kind):
            near.append((c, f"{c['name']!r} is another kind of work ({c['kind']})"))
            continue
        if via and c["kind"] not in ("new_line", "unknown", None) and not any(
                name_match([v], t) or any(v in x or x in v for x in t) for v in via for t in c["tokens"]):
            # "Madurai-Tuticorin via Aruppukkottai" is the new line through Aruppukkottai, not the doubling of the line
            near.append((c, f"the row runs via {', '.join(via)}, {c['name']!r} ({c['kind']}) does not"))
            continue
        if not km_compatible(c["km"], km):
            near.append((c, f"{c['name']!r} is {c['km']:g} km, the row {km:g} km"))
            continue
        fits.append((c, back))
    if not fits:
        if near:
            return {"status": "held", "why": "; ".join(w for _, w in near[:2])}
        return {"status": "held", "why": "no rail project of ours has these places"}
    ok, out = [], []
    for c, back in fits:
        why = [f"places: {back:.0%} of the row's in {c['name']!r}"]
        gap = cost_gap(r, c["costs"])
        if gap is not None and gap > COST_TOL:
            out.append((c, f"cost differs from {c['name']!r} ({gap:.0%})"))
            continue
        rz = _ZONE_FAMILY.get(c["zone"] or "", c["zone"])
        mz = _ZONE_FAMILY.get(zone or "", zone)
        if rz and mz and rz != mz and not body:
            out.append((c, f"zone differs ({c['zone']} vs {zone})"))
            continue
        if c["body"] and body and c["body"] != body:
            out.append((c, f"executing agency differs ({c['body']} vs {body})"))
            continue
        if gap is None:
            lk = c["km"] and km and _rel(c["km"], km) <= LEN_TOL
            if back < 1.0 and not lk:
                out.append((c, f"no cost to compare and not all places agree with {c['name']!r}"))
                continue
            why.append("no cost of ours to compare")
        else:
            why.append(f"cost within {gap:.0%}")
        if c["km"] and km:
            why.append(f"length {km:g} km ~ {c['km']:g} km")
        ok.append((c, back, why))
    if len(ok) == 1:
        c, back, why = ok[0]
        if out:
            why.append("ruled out: " + "; ".join(w for _, w in out[:2]))
        return {"status": "accepted", "registry_id": c["id"], "entity_id": c["public_id"], "score": round(back, 2),
                "reasons": why}
    if len(ok) > 1:
        return {"status": "held", "why": "more than one rail project fits: "
                + ", ".join(repr(c["name"]) for c, _, _ in ok[:3])}
    return {"status": "held", "why": "; ".join(w for _, w in out[:2])}


# ---------------------------------------------------------------------------
# metro rows -> metro catalogue (project or line)
# ---------------------------------------------------------------------------

_GENERIC = {"metro", "rail", "railway", "railways", "corporation", "corp", "limited", "ltd", "co", "company", "project",
            "the", "of", "and", "mass", "rapid", "transit", "transport", "system", "mor", "ed", "kmrl"}
_SAME = {"bangalore": "bengaluru", "bombay": "mumbai", "madras": "chennai", "calcutta": "kolkata", "gurgaon": "gurugram"}


def _words(s: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z]+", (s or "").lower()):
        w = _SAME.get(w, w)
        if w not in _GENERIC and len(w) > 2:
            out.add(w)
    return out


def corp_fits(agency: str | None, sysm) -> bool:
    """The row's agency is the system's corporation (or names its city / state), or the railway ministry's own
    (Kolkata), or the ministry itself: never another city's corporation."""
    a = agency or ""
    if re.search(r"\bmor\b|ministry of housing", a, re.I):
        return True
    acr = {x.lower().replace("-", "") for x in re.findall(r"\[([A-Za-z-]+)\]", a)}
    if acr and (sysm.corp or "").lower().replace("-", "") in acr:
        return True
    mine = _words(a)
    theirs = _words(" ".join([sysm.corp_long or "", sysm.city or "", sysm.state or "", sysm.name or ""]))
    return bool(mine & theirs)


def _ends(name: str) -> tuple[str, str] | None:
    n = re.split(r"\s+-\s+construction\b|\s+–\s+construction\b", name, flags=re.I)[0]
    n = re.sub(r"\s+via\s+.*$", "", n, flags=re.I)
    n = re.sub(r"\d+(?:\.\d+)?\s*km\b.*$", "", n, flags=re.I)
    parts = [p.strip() for p in re.split(r"\s*[-–]\s*|\s+to\s+", n) if p.strip()]
    if len(parts) < 2:
        return None
    return parts[0], re.split(r"\s*&\s*", parts[-1])[0]


def metro_costs(by_subject: dict[str, list[dict]], subject: str) -> list[float]:
    from .metro_registry import shown
    return [(f["value"] or {}).get("number") for f in by_subject.get(subject, [])
            if f["field"] == "cost" and shown(f) and f.get("source") != METRO_SOURCE
            and (f["value"] or {}).get("number")]


def match_metro(r: dict, cat, by_subject: dict[str, list[dict]]) -> dict:
    from . import metro_catalogue as mc
    name = r.get("name") or ""
    if not _METRO_WORD.search(name) and not re.search(r"\bcorridor\b|\bline\b", name, re.I):
        return {"status": "skipped", "why": "not a metro or RRTS line (station or precinct works)"}
    states = set(_states(r))
    systems = [k for k, s in cat.systems.items() if s.state in states]
    if not systems:
        return {"status": "held", "why": f"no metro system of ours in {', '.join(sorted(states)) or 'its state'}"}
    subject, how = None, None
    projs = mc.match_projects(cat, name, systems)
    if len(projs) == 1:
        subject, how = f"project:{projs[0]}", f"names the catalogue's project {cat.projects[projs[0]].name!r}"
    elif len(projs) > 1:
        best = mc.best_project(cat, name, systems)
        if best is None:
            return {"status": "held", "why": "names more than one project: " + ", ".join(projs[:3])}
        subject, how = f"project:{best}", f"names the catalogue's project {cat.projects[best].name!r} (most specific)"
    else:
        lines = [l for l in cat.lines.values() if l.system in systems and mc.line_mentioned(cat, l.id, name)]
        if not lines:
            ends = _ends(name)
            if ends:
                lines = mc.section_lines(cat, ends[0], ends[1], systems)
        if len(lines) != 1:
            return {"status": "held", "why": ("names no project or line of ours" if not lines else
                                              "fits more than one line: " + ", ".join(l.id for l in lines[:3]))}
        subject, how = f"line:{lines[0].id}", f"names the line {lines[0].name!r}"
    kind, _, key = subject.partition(":")
    sysm = cat.systems[cat.projects[key].system if kind == "project" else cat.lines[key].system]
    if not corp_fits(r.get("agency"), sysm):
        return {"status": "held", "why": f"agency {r.get('agency')!r} is not {sysm.corp}'s"}
    why = [how]
    gap = cost_gap(r, metro_costs(by_subject, subject))
    if gap is not None and gap > COST_TOL:
        return {"status": "held", "why": f"cost differs from ours ({gap:.0%}) for {subject}"}
    why.append("no cost of ours to compare" if gap is None else f"cost within {gap:.0%}")
    return {"status": "accepted", "registry_id": None, "entity_id": subject, "score": 1.0, "reasons": why}


# ---------------------------------------------------------------------------
# link
# ---------------------------------------------------------------------------

def link(eng, log=print) -> dict:
    """Link every stored railway and metro row (all editions; the newest is the one used)."""
    from . import metro_catalogue as mc
    from . import metro_registry as mr
    with eng.connect() as conn:
        rows = [dict(r) for r in conn.execute(select(M.mospi_rows)).mappings() if not M.is_road(r)]
        if not rows:
            return {}
        recs = rail_records(conn)
        has_metro = inspect(conn).has_table("metro_facts")
        by_subject = mr.load_inputs(conn, with_mospi=False)[0] if has_metro else {}
    cat = mc.cached()
    decided = []
    for r in rows:
        k = kind_of_row(r)
        m = match_rail(r, recs) if k == "rail" else match_metro(r, cat, by_subject)
        decided.append((r, k, m))
    # one record, one row (of one edition)
    taken = Counter((r["report_id"], m.get("entity_id")) for r, _, m in decided if m["status"] == "accepted")
    st: Counter = Counter()
    with eng.begin() as conn:
        for r, k, m in decided:
            if m["status"] == "accepted" and taken[(r["report_id"], m["entity_id"])] > 1:
                m = {"status": "held", "why": f"two rows of the report fit {m['entity_id']}"}
            st[f"{k}_{m['status']}"] += 1
            conn.execute(M.mospi_rows.update().where(M.mospi_rows.c.id == r["id"]).values(
                registry_id=m.get("registry_id"), entity_id=m.get("entity_id"), match=m["status"],
                score=m.get("score"), reasons=db.dumps(m.get("reasons") or []), unlinked_reason=m.get("why"),
                plausible=None, nh_fill=None, nh_note=None, updated_at=db.now_iso()))
    log(f"[mospi] linked railway / metro rows: {dict(st)}")
    return {f"rows_{k}": v for k, v in st.items()}


def summary_of(rows: list[dict]) -> dict:
    by = Counter(f"{kind_of_row(r)}/{r.get('match')}" for r in rows)
    return {"transit_rows": len(rows), "transit_by_kind_match": dict(sorted(by.items()))}


def _ready(conn) -> bool:
    """The report tables exist with this version's columns (the rail and metro snapshots run before the daily `mospi`
    step, whose ensure_tables adds them: until then there is nothing for them to read)."""
    ins = inspect(conn)
    if not ins.has_table(M.mospi_rows.name) or not ins.has_table(M.mospi_reports.name):
        return False
    return {"ministry", "sector"} <= {c["name"] for c in ins.get_columns(M.mospi_rows.name)} and \
        "parser" in {c["name"] for c in ins.get_columns(M.mospi_reports.name)}


def _latest_rows(conn, kind: str) -> tuple[dict | None, list[dict]]:
    if not _ready(conn):
        return None, []
    rep = M.latest_report(conn)
    if not rep:
        return None, []
    rows = [dict(r) for r in conn.execute(select(M.mospi_rows).where(M.mospi_rows.c.report_id == rep["id"],
                                                                     M.mospi_rows.c.match == "accepted")).mappings()
            if not M.is_road(r) and kind_of_row(r) == kind]
    return rep, rows


def _verified(rep: dict) -> callable:
    text = M._qnorm(rep.get("text") or "")
    return lambda q: bool(q) and M._qnorm(q) in text


def revised_cost(r: dict) -> float | None:
    """The report's revised cost when it is a revision: different from the original, and not far below it."""
    o, v = r.get("cost_original_cr"), r.get("cost_revised_cr")
    if not v or v <= 0 or (o and abs(v - o) < 0.5) or (o and v < o * REVISED_FLOOR):
        return None
    return v


# ---------------------------------------------------------------------------
# what the rail registry reads
# ---------------------------------------------------------------------------

def doc_problem(d: str | None, r: dict) -> str | None:
    """Why a date of completion printed in the report cannot be one: it falls at or before the month work started,
    or before the approval (the report's own data-entry errors, e.g. Hathua - Bhatni: start 01/2022, revised date of
    completion 03/2015). None when the date is possible (or absent)."""
    if not d:
        return None
    if r.get("start") and d < r["start"]:
        return "before_start"
    if r.get("start") and d == r["start"]:
        return "at_start"
    if r.get("approval") and d < r["approval"]:
        return "before_approval"
    return None


def current_doc(r: dict) -> tuple[str | None, dict | None]:
    """The report's current date of completion of a row: the revised date when it is a possible one, else the original
    date when that is possible. A date at or before the month work started, or before the approval, is the report's own
    error (October 2026: Hathua - Bhatni, Munirabad - Mahabubnagar, Rowghat - Jagdalpur): it is never a target, and the
    second value says what was set aside and why ({"revised": "2015-03", "why": "before_start"}). A revised date earlier
    than the original one is possible (a work brought forward; Rajkot - Kanalus 10/2026 -> 06/2026): it is used."""
    orig, rev = r.get("doc_original"), r.get("doc_revised")
    orig_ok = orig if orig and not doc_problem(orig, r) else None
    if rev:
        why = doc_problem(rev, r)
        if not why and orig and rev < orig and not (r.get("progress_pct") or 0) > 0:
            # brought forward for a work with no progress at all (Parasnath - Giridih: 12/2027 -> 03/2026 at 0 %, "could
            # not be taken up", LS Q.4507): not a date anyone works to; the original stands
            why = "earlier_no_progress"
        if not why:
            return rev, None
        return orig_ok, {"revised": rev, "why": why}
    if orig and not orig_ok:
        return None, {"original": orig, "why": doc_problem(orig, r)}
    return orig_ok, None


def rail_observations(conn) -> list[dict]:
    """One observation per linked railway row of the newest edition, routed to its rail project by id (`rid`): the
    approval month, the original cost (sanctioned), a revised cost (reported), the original and the current date of
    completion (current_doc: an impossible date is set aside, never a target), expenditure, physical progress, and the
    listing (ongoing = taken up; completed)."""
    from .rail_registry import _fact, _obs, fine_kind
    rep, rows = _latest_rows(conn, "rail")
    if not rows:
        return []
    month = rep.get("month")
    doc = {"id": rep["id"], "url": rep["url"], "title": f"{M.TITLE}, {M.month_label(month)}" if month else M.TITLE,
           "published_at": rep.get("published") or month}
    ok = _verified(rep)
    out = []
    for r in rows:
        if not r.get("registry_id"):
            continue
        o = _obs(SOURCE, doc, name=clean_rail_name(r["name"]), kind=fine_kind(clean_rail_name(r["name"])),
                 km=km_of(r["name"]), states=_states(r), quote=r.get("quote") or "")
        o["rid"] = r["registry_id"]
        o["as_of"] = month
        hdr = {"paimana_code": r.get("code"), "status_as_on": month}
        if r.get("approval"):
            _fact(o, "sanction_date", r["approval"], as_of=r["approval"], confidence=CONFIDENCE, data=hdr)
        if r.get("cost_original_cr"):
            _fact(o, "sanctioned_cost_cr", r["cost_original_cr"], confidence=CONFIDENCE,
                  data={**hdr, "header": "Original Cost (Rs crore)"})
        rev = revised_cost(r)
        if rev:
            _fact(o, "reported_cost_cr", rev, confidence=CONFIDENCE, data={**hdr, "header": "Revised Cost (Rs crore)"})
        cur, set_aside = current_doc(r)
        if r.get("doc_original") and not doc_problem(r["doc_original"], r):
            _fact(o, "target_completion", {"date": r["doc_original"], "basis": "original"}, confidence=CONFIDENCE,
                  as_of=r.get("approval") or month, data=hdr)
        if r["tbl"] == "ongoing" and cur:
            # the current date; when the revised one was set aside it is the original date, and says so
            _fact(o, "target_completion", {"date": cur, "basis": "report",
                                           **({"of": "original"} if set_aside and cur == r.get("doc_original") else {})},
                  confidence=CONFIDENCE, data={**hdr, **({"set_aside": set_aside} if set_aside else {})})
        if set_aside:
            # kept on the card as a data-quality note (rail_export.dq_flags), never as a date
            _fact(o, "report_date_set_aside", {**set_aside, "start": r.get("start"), "approval": r.get("approval"),
                                               "original": r.get("doc_original")}, confidence=CONFIDENCE, data=hdr)
        if r.get("expenditure_cr") is not None:
            _fact(o, "expenditure_cr", {"cr": r["expenditure_cr"], "upto": month}, confidence=CONFIDENCE,
                  data={**hdr, "header": "Cumulative Expenditure (Rs crore)"})
        if r["tbl"] == "ongoing" and r.get("progress_pct") is not None:
            _fact(o, "progress_pct", r["progress_pct"], confidence=CONFIDENCE, data=hdr)
        if r["tbl"] == "completed" and r.get("completed"):
            _fact(o, "list_status", "completed", as_of=r["completed"], confidence=CONFIDENCE, data=hdr)
        elif r["tbl"] == "ongoing" and r.get("start") and (r.get("progress_pct") or 0) > 0:
            # on the list of ongoing works at 0 % progress is not "being built" (Parasnath - Giridih, Hosur - Omalur)
            _fact(o, "list_status", "taken_up", confidence=CONFIDENCE, data=hdr)
        qv = ok(o["quote"])
        for f in o["facts"]:
            f["quote_verified"] = qv
        if o["facts"]:
            out.append(o)
    return out


# ---------------------------------------------------------------------------
# what the metro registry reads
# ---------------------------------------------------------------------------

def metro_facts(conn, by_subject: dict[str, list[dict]]) -> list[dict]:
    """Facts (the metro_facts shape, source "mospi", tier official) for the project or line each linked metro row of
    the newest edition names. The approval month and the original cost only fill a gap (no other source gives a
    sanction / a sanctioned cost); a revised cost only when not below the newest cost another source gives; the
    original date of completion is a promise (basis sanction), the revised or else the original date the report's
    current one (basis stated), both used only where no other source gives a target (metro_registry); physical
    progress as of the report's month."""
    from .metro_registry import shown
    rep, rows = _latest_rows(conn, "metro")
    if not rows:
        return []
    month = rep.get("month")
    ok = _verified(rep)
    title = f"{M.TITLE}, {M.month_label(month)}" if month else M.TITLE
    pub = month or rep.get("published")  # "MoSPI Flash Report, Oct-2026": the month its rows are as of, as for roads
    out = []
    for r in rows:
        subj = r.get("entity_id")
        if not subj:
            continue
        have = [f for f in by_subject.get(subj, []) if shown(f) and f.get("source") != METRO_SOURCE]
        qv = ok(r.get("quote") or "")
        n = 0

        def fact(field, value, as_of=None):
            nonlocal n
            n += 1
            out.append({"id": f"mospi-{r['id'][:20]}-{n}", "subject": subj, "field": field, "value": value,
                        "as_of": as_of or month, "doc_id": rep["id"], "source": METRO_SOURCE, "tier": "official",
                        "source_url": rep["url"], "source_title": title, "published_at": pub,
                        "quote": r.get("quote"), "verified": qv, "mapping": "catalogue", "extractor": "rule",
                        "model": None, "confidence": CONFIDENCE, "name_as_written": r.get("name"),
                        "note": f"PAIMANA code {r.get('code')}" if r.get("code") else None})

        if r.get("approval") and not any(f["field"] == "sanctioned" for f in have):
            fact("sanctioned", {"date": r["approval"], "body": None, "text": "Date of approval"}, as_of=r["approval"])
        if r.get("cost_original_cr") and not any(f["field"] == "cost" and (f["value"] or {}).get("kind")
                                                  in ("sanctioned", "completion") for f in have):
            fact("cost", {"number": r["cost_original_cr"], "unit": "crore", "kind": "sanctioned",
                          "basis_text": "original cost"}, as_of=r.get("approval") or month)
        rev = revised_cost(r)
        ours = sorted((f for f in have if f["field"] == "cost" and (f["value"] or {}).get("number")),
                      key=lambda f: f.get("as_of") or (f.get("published_at") or "")[:10])
        if rev and not (ours and rev < ours[-1]["value"]["number"] * 0.99):  # raise the cost shown, never lower it
            fact("cost", {"number": rev, "unit": "crore", "kind": "revised", "basis_text": "revised cost"})
        if r.get("doc_original"):
            fact("target_date", {"date": r["doc_original"], "basis": "sanction",
                                 "text": "original date of completion"})
        if r["tbl"] == "ongoing" and (r.get("doc_revised") or r.get("doc_original")):
            fact("target_date", {"date": r.get("doc_revised") or r["doc_original"], "basis": "stated",
                                 "text": "revised date of completion" if r.get("doc_revised")
                                 else "date of completion (not revised)"})
        if r["tbl"] == "ongoing" and r.get("progress_pct") is not None:
            fact("progress_pct", {"number": r["progress_pct"], "unit": "%"})
    return out


def held_rows(conn) -> list[dict]:
    """The newest edition's railway and metro rows that are not linked (held), with the reason."""
    rep = M.latest_report(conn)
    if not rep:
        return []
    return [dict(r) for r in conn.execute(select(M.mospi_rows).where(M.mospi_rows.c.report_id == rep["id"],
                                                                     M.mospi_rows.c.match == "held")
                                          .order_by(M.mospi_rows.c.ministry, M.mospi_rows.c.sl)).mappings()]
