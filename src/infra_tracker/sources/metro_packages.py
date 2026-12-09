"""Contract packages of metro / RRTS lines, derived from what the tracker already holds (no table of its own):

  * award facts from the corporations' awarded-tenders pages (`metro_facts` field `award`, verified, official), and
  * tenders of metro corporations: their own tender pages (`tenders.detail.metro_system`), the CPPP / GePNIC tenders
    the metro linker accepted for a line (`tender_project_links`, linker `metro_tenders`), and those a
    config/metro_packages.toml [[tender]] rule names (DMRC tenders for Patna's metro too).

A PACKAGE is a contract that builds or equips a line: civil works (viaduct, stations, tunnels), a depot, track,
systems (signalling, telecom, fare collection, traction and power, E&M, lifts and escalators, platform doors) or
rolling stock. Routine work stays at corporation level and is never a package: supplies, rate contracts, AMC,
housekeeping, operation and maintenance, security, licensing, advertising, consultancy, surveys, soil investigation,
utility shifting, insurance and the like (`classify` returns None for them).

Lines of a package (`attach`): the lines its text names through the catalogue's tender hints and line aliases
(as the tender linker reads them), plus the lines whose stations it names (OpenStreetMap station names of the line
and its termini; a station shared by two lines counts for neither unless nothing else is named). A package that
names no line but a catalogued project (GMRC's "Ahmedabad Metro Rail Project Phase – 2") belongs to every line of
that project (`scope` = "project": typical for systems and rolling stock). One that names neither stays at system
level and is shown on no line.

Nothing here is a new fact: every package row carries the award row or tender it was read from. Packages that only a
stock-exchange filing or The Metro Rail Guy's contract tables state are added by metro_package_sources (`load`), each
with its source's tier; a source that states a package already there is kept in that package's `also`.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import date

from sqlalchemy import inspect, select

from .. import db
from ..tender_status import is_open, run_day
from . import metro_catalogue as mc
from . import metro_store as ms

KINDS = ("civil", "depot", "track", "systems", "rolling_stock")
STATUSES = ("awarded", "tendered", "tender_closed")

# Routine / non-construction work: never a package.
_ROUTINE = re.compile(
    r"\bmaintenance\b|\bo\s*&\s*m\b|\bc?amc\b|house\s*-?keeping|facilit(?:y|ies) management|customer facilitation|"
    r"\brate contract\b|\barc\b|\bgem bid\b|^\W*(?:e-?tender\s+(?:document\s+)?for\s+)?(?:the\s+)?(?:supply(?:ing)? of|"
    r"procurement of|purchase of|providing)\b(?!.{0,80}(?:rolling stock|metro (?:cars|coaches|trains)))|"
    r"\bhiring\b|\brental\b|\bmanpower\b|\bsecurity (?:services|guards?)\b|\blicens|\badvertis|co-?branding|"
    r"\binsurance\b|\baudit\b|consultan|\bconsulting\b|general engineering consultants?|\bsurvey\b|geo-?technical|"
    r"\binvestigation\b|utilit(?:y|ies)\b.{0,40}(?:shifting|diversion|identification)|\bsundry\b|anti-?carbonation|"
    r"\bpainting\b|\bprinting\b|\bstationery\b|\bsale\b|\bdisposal\b|\bscrap\b|\brepair|\bstudy\b|\bstudies\b|"
    r"empanel|\bvaluers?\b|\bngo\b|tours? (?:&|and) travels|\bvehicles?\b|\bfurniture\b|transportation and stacking|"
    r"\bshifting of\b|multi[\s-]*modal integration|affordable housing|commercial development|\bbhawan\b.{0,40}\bhq\b|"
    r"headquarter|wind ties|\bentry[\s/]*exit\b|expression of interest|\beoi\b|\bcanteen\b|\buniform|pest control|"
    r"\btraining\b(?!.{0,20}simulator)|facial recognition|\bcctv\b|solar|rooftop|waste management|\bmock-?up\b|"
    r"power factor|\brefilling\b|storage (?:rack|compactor)|\bsubscription\b|feasibility|"
    r"detailed project report|\bdpr\b|\bstaff quarters?\b|signage(?:s)? (?:and|&) graphics|\bbatter(?:y|ies)\b|"
    r"\blathe\b|washing plant|installation of signages?|signages?,? stickers|name boards?|proof[\s-]*check|"
    r"transmission line|bare shell|height raising|\bproperty development\b|modern farming|asset capitali[sz]ation|"
    # what the work begins with, after its own reference number: small jobs around a finished line (NCRTC)
    r"^\W*(?:(?:bid no\.?\s*)?[a-z]{2}(?:/[\w-]+){2,}\W*)?(?:execution of\s+)?(?:miscellaneous|road (?:restoration|and other)|"
    r"shifting|entry-exit|ground development|construction of storm water)",
    re.I)

# What a package builds, by the first of these the title names (the subject of the work comes first).
_KIND_PATTERNS = (
    ("rolling_stock", r"rolling\s+stock|metro\s+(?:cars|coaches)|standard\s+gauge\s+cars|\bcoaches\b|train\s*sets?|\bemus?\b"),
    ("depot", r"\bdepot\b|stabling\s+yard|\bworkshop\b"),
    ("track", r"\btrack\s*works?\b|ballast(?:less|ed)\s+track|track\s+fastening|\bp[\s-]?way\b|head\s+hardened\s+rails?"),
    ("systems", r"signall?ing|train\s+control|\bcbtc\b|telecom|fare\s+collection|\bafc\b|\btraction\b|"
                r"power\s+supply|receiving\s+sub\s*-?stations?|\brss\b|third\s+rail|overhead\s+(?:equipment|catenary)|"
                r"\bohe\b|e\s*&\s*m\s+works|electrical\s+(?:and|&)\s+mechanical|\blifts?\b|\bescalators?\b|"
                r"\btravell?ators?\b|moving\s+walk(?:way)?s?\b|"
                r"platform\s+screen|\bpsds?\b|tunnel\s+ventilation|environmental?\s+control|\bscada\b|"
                r"auxiliary\s+sub\s*-?stations?"),
    ("civil", r"\bviaducts?\b|\btunnels?\b|\bstations?\b|\bramp\b|\bbridges?\b|\bunderground\b|\belevated\b|"
              r"architectural\s+finish"),
)
_KIND_RX = tuple((k, re.compile(p, re.I)) for k, p in _KIND_PATTERNS)
_WORKS = re.compile(r"construct|\bdesign\b|\bsupply\b|manufactur|install|execution|development|commissioning|"
                    r"finishing|\bworks?\b|procurement|^\W*dc of\b", re.I)

_CODE_PATTERNS = (
    r"\bpkg[\s.\-–]*([a-z]{0,3}[\s\-]?\d{1,2}[a-z]?(?:\s*&\s*\d{1,2}[a-z]?)?)\b",
    r"\bpackage[\s.\-–:]*(?:no\.?\s*)?([a-z]{0,3}[\s\-]?\d{1,2}[a-z]?)\b",
    r"\b(stns\s*\+\s*vdct|vdct\s*\+\s*stns)\s*[\s\-–]\s*(\d{1,2})\b",
    r"\b(depot)[\s\-–]*(\d{1,2})\b",
    r"\b(dc)[\s\-–]*(\d{1,2})\b",
    r"\b(ug)[\s\-–]*(\d{1,2})\b",
    r"\b(r)[\s\-–]*(\d)\b",
    r"\b(ca)[\s\-–]*(\d{1,2})\b",
    r"\b(em)[\s\-–]*(\d{1,2})\b",
)
_CODE_RX = tuple(re.compile(p, re.I) for p in _CODE_PATTERNS)
_STATION_STOP = {"stadium", "depot", "station", "sector", "airport", "circle", "university", "railway station",
                 "bus stand", "hospital", "college", "temple", "garden", "market", "city", "central"}


# ---------------------------------------------------------------------------
# classification
# ---------------------------------------------------------------------------

def classify(title: str | None) -> str | None:
    """The package kind a work title describes (civil | depot | track | systems | rolling_stock), or None for
    routine work, consultancy and anything that does not build or equip a line."""
    t = " ".join((title or "").split())
    if not t or _ROUTINE.search(t) or not _WORKS.search(t):
        return None
    best: tuple[int, str] | None = None
    for kind, rx in _KIND_RX:
        m = rx.search(t)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), kind)
    return best[1] if best else None


def package_code(ref_no: str | None, title: str | None) -> str | None:
    """A short package code as the corporation writes it ('CS1', 'C3', 'PKG-4A', 'STNS+VDCT-5', 'DC-1'), from the
    reference number first, then the title. None when neither carries one (the reference number then names it)."""
    for text in (ref_no, title):
        t = " ".join((text or "").split())
        for i, rx in enumerate(_CODE_RX):
            m = rx.search(t)
            if not m:
                continue
            if i < 2:
                code = re.sub(r"[\s\-]+", "", m.group(1)).upper().replace("&", " & ")
                return f"PKG-{code}" if code[0].isdigit() else code
            head = re.sub(r"\s+", "", m.group(1)).upper()
            return f"{head}-{m.group(2).upper()}"
    return None


# ---------------------------------------------------------------------------
# lines of a package
# ---------------------------------------------------------------------------

def _norm(s: str | None) -> str:
    t = (s or "").lower().replace("’", "'")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", t)).strip()


def station_index(cat: mc.Catalogue, stations: list[dict]) -> dict[str, dict[str, set[str]]]:
    """system -> normalised station name -> line ids. Names: OpenStreetMap stations assigned to the line, and the
    line's termini; too-short and generic names ('Stadium', 'Sector 1') are left out."""
    out: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))

    def add(system: str, name: str | None, lines) -> None:
        n = _norm(re.sub(r"\(.*?\)", " ", name or ""))
        n = re.sub(r"\b(?:metro )?station$", "", n).strip()
        if len(n) < 5 or n in _STATION_STOP or re.fullmatch(r"sector \d+[a-z]?", n):
            return
        out[system][n].update(lines)

    for s in stations:
        lines = s["lines"] if isinstance(s["lines"], list) else db.loads(s["lines"], [])
        lines = [l for l in lines if l in cat.lines]
        if lines:
            add(cat.lines[lines[0]].system, s.get("name"), lines)
    for l in cat.lines.values():
        for term in l.termini:
            if term and term != "several":
                add(l.system, term, [l.id])
    return out


def attach(cat: mc.Catalogue, system: str, text: str, stations: dict[str, dict[str, set[str]]] | None = None,
           project: str | None = None) -> dict:
    """{lines, scope, by}: the catalogue lines of `system` a package text is about.
    by = "corridor" (tender hint / line alias), "stations" (station names), "project" (every line of the project
    it names) or None (system level)."""
    from .metro_tenders import _GENERIC, raw_pattern

    named: set[str] = set()
    for h in cat.tender_hints:
        if h["system"] == system and re.search(h["pattern"], text):
            named.add(h["line"])
    for line in cat.lines.values():
        if line.system != system:
            continue
        if any(not _GENERIC.match(a) and re.search(raw_pattern(a), text, re.I) for a in line.aliases):
            named.add(line.id)
    named = {l for l in named if l in cat.lines}
    # an extension's text names the line it extends ("extension of Corridor II ... to the HSR station"): keep the
    # extension, not its parent
    named -= {cat.lines[l].parent for l in named if cat.lines[l].parent}
    t = f" {_norm(text)} "
    own: dict[str, int] = defaultdict(int)  # line -> stations of its own named in the text
    shared: set[str] = set()                # lines of interchange stations in the text
    for name, lines in (stations or {}).get(system, {}).items():
        if f" {name} " in t:
            if len(lines) == 1:
                own[next(iter(lines))] += 1
            else:
                shared.update(lines)
    by_station = set(own) or shared
    if named and by_station:
        # corridor words and station names both speak. One station of another line does not add that line (a new
        # corridor's package names the interchange it starts from); two or more do (an E&M package listing the
        # stations of two corridors while its heading names one).
        lines = named | {l for l, n in own.items() if n >= 2}
        return {"lines": sorted(lines), "scope": "line", "by": "corridor" if lines == named else "stations"}
    if named:
        return {"lines": sorted(named), "scope": "line", "by": "corridor"}
    if by_station:
        return {"lines": sorted(by_station), "scope": "line", "by": "stations"}
    if project and project in cat.projects:
        lines = [l for l in cat.projects[project].lines if l in cat.lines]
        if lines:
            return {"lines": lines, "scope": "line" if len(lines) == 1 else "project", "by": "project"}
    return {"lines": [], "scope": "system", "by": None}


# ---------------------------------------------------------------------------
# rows
# ---------------------------------------------------------------------------

def _norm_ref(ref: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", (ref or "").lower())


_TITLE_LEAD = re.compile(r"^\W*(?:tender notification for inviting bids for|inviting tenders? for|tender (?:document )?"
                         r"(?:of|for)|nit\b|e-?tender (?:document )?for)\W*", re.I)


def _trim(s: str | None, n: int = 240) -> str:
    t = _TITLE_LEAD.sub("", " ".join((s or "").split())).strip("“”\"' ")
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def from_awards(cat: mc.Catalogue, facts: list[dict], stations: dict) -> list[dict]:
    """Package rows from award facts (dicts with id, subject, value, source_url)."""
    out = []
    for f in facts:
        v = f["value"] or {}
        kind = classify(v.get("text"))
        if kind is None or not v.get("contractor"):
            continue
        skind, _, key = f["subject"].partition(":")
        line = cat.lines.get(key) if skind == "line" else None
        proj = cat.projects.get(key) if skind == "project" else None
        system = line.system if line else proj.system if proj else key
        if system not in cat.systems:
            continue
        full = " ".join(filter(None, [v.get("text"), v.get("ref_no"), v.get("project")]))
        att = attach(cat, system, full, stations, proj.key if proj else None)
        if not att["lines"] and line is not None:
            att = {"lines": [line.id], "scope": "line", "by": "corridor"}
        amount = v.get("amount_inr")
        out.append({
            "id": f"award:{f['id']}", "code": package_code(v.get("ref_no"), v.get("text")), "kind": kind,
            "status": "awarded", "title": _trim(v.get("text")), "ref_no": v.get("ref_no"),
            "contractor": v["contractor"], "award_date": v.get("date"), "award_date_kind": v.get("date_kind"),
            "value_inr": amount, "value_cr": round(amount / 1e7, 2) if amount else None,
            "value_kind": "awarded" if amount else None, "incl_gst": v.get("incl_gst"),
            "value_note": None if amount else v.get("value_note"),
            "system": system, "project": proj.key if proj else None, "lines": att["lines"], "scope": att["scope"],
            "attached_by": att["by"], "award_id": f["id"], "tender_id": None, "published_at": None,
            "closing_at": None,
            "source": {"source": "corp_tenders", "tier": "official", "url": f.get("source_url"),
                       "fact_id": f["id"], "date": (f.get("published_at") or "")[:10] or None},
        })
    return out


def _tender_rule(t: dict, rules: list[dict]) -> dict | None:
    return next((r for r in rules if re.search(r["org"], t.get("org") or "")
                 and re.search(r["match"], t.get("title") or "")), None)


def from_tenders(cat: mc.Catalogue, tenders: list[dict], links: dict[str, list[str]], stations: dict,
                 rules: list[dict] = (), today: date | None = None) -> list[dict]:
    """Package rows from tenders (dicts of the `tenders` table; detail parsed). `links`: tender_id -> line ids the
    metro tender linker accepted; `rules`: config/metro_packages.toml [[tender]] (a body that tenders for another
    city's metro, and corridors its titles name in words the catalogue does not know), with or without a link."""
    out = []
    for t in tenders:
        d = t.get("detail") or {}
        kind = classify(t.get("title"))
        if kind is None:
            continue
        system = d.get("metro_system")
        linked = [l for l in links.get(t["tender_id"], []) if l in cat.lines]
        rule = _tender_rule(t, rules)
        if rule:
            system = rule["system"]
        if system not in cat.systems:
            system = cat.lines[linked[0]].system if linked else None
        if system not in cat.systems:
            continue
        full = " ".join(filter(None, [t.get("title"), t.get("ref_no"), d.get("location")]))
        att = attach(cat, system, full, stations, d.get("metro_project"))
        if rule and rule.get("lines"):
            att = {"lines": sorted(rule["lines"]), "scope": "line" if len(rule["lines"]) == 1 else "project",
                   "by": "corridor"}
        elif not att["lines"] and linked:
            att = {"lines": sorted(linked), "scope": "line", "by": "corridor"}
        est = d.get("approx_cost_inr") or (d.get("nit") or {}).get("approx_cost_inr") or d.get("value_inr")
        docs = d.get("documents") or []
        url = d.get("url") or d.get("detail_url") or (docs[0].get("url") if docs else None) or d.get("page")
        out.append({
            "id": f"tender:{t['tender_id']}", "code": package_code(t.get("ref_no"), t.get("title")), "kind": kind,
            # tendered while open on the run date (tender_status: closing date not passed), else tender_closed
            "status": "tendered" if is_open(t.get("status"), t.get("closing_at"), t.get("published_at"),
                                            today or run_day()) else "tender_closed",
            "title": _trim(t.get("title")),
            "ref_no": t.get("ref_no"), "contractor": None, "award_date": None, "award_date_kind": None,
            "value_inr": est, "value_cr": round(est / 1e7, 2) if est else None,
            "value_kind": "estimate" if est else None, "incl_gst": None,
            "value_note": (d.get("nit") or {}).get("approx_cost_text"),
            "system": system, "project": d.get("metro_project"), "lines": att["lines"], "scope": att["scope"],
            "attached_by": att["by"], "award_id": None, "tender_id": t["tender_id"],
            "published_at": (t.get("published_at") or "")[:10] or None,
            "closing_at": (t.get("closing_at") or "")[:10] or None,
            "source": {"source": t.get("source"), "tier": "official", "url": url, "fact_id": None,
                       "date": (t.get("last_seen_at") or "")[:10] or None},
        })
    return out


def merge(awards: list[dict], tenders: list[dict]) -> list[dict]:
    """One row per package: an award and the tender with the same reference number are one package (awarded; the
    tender's id, dates and estimate are kept beside the award). Newest first."""
    by_ref: dict[str, dict] = {}
    out = []
    for a in awards:
        k = _norm_ref(a["ref_no"])
        if k and len(k) >= 6:
            by_ref.setdefault(k, a)
        out.append(a)
    for t in tenders:
        a = by_ref.get(_norm_ref(t["ref_no"]))
        if a is not None:
            a["tender_id"] = a["tender_id"] or t["tender_id"]
            a["published_at"] = a["published_at"] or t["published_at"]
            a["closing_at"] = a["closing_at"] or t["closing_at"]
            if not a["value_inr"] and t["value_inr"]:
                a.update({"value_inr": t["value_inr"], "value_cr": t["value_cr"], "value_kind": "estimate",
                          "value_note": t["value_note"]})
            if not a["lines"] and t["lines"]:
                a.update({"lines": t["lines"], "scope": t["scope"], "attached_by": t["attached_by"]})
            continue
        out.append(t)
    out.sort(key=lambda p: (p["award_date"] or p["published_at"] or "", p["id"]), reverse=True)
    return out


def load(conn, cat: mc.Catalogue, held: set | None = None, today: date | None = None) -> list[dict]:
    """Every package the stored awards, tenders, filings and specialist pages describe (see the module text)."""
    from . import metro_package_sources as more  # 2.28: filings and The Metro Rail Guy's contract tables

    cfg = more.load_config(cat=cat)
    have = set(inspect(conn).get_table_names())
    stations = station_index(cat, [dict(s) for s in conn.execute(select(ms.metro_stations)).mappings().all()])
    facts = []
    for f in conn.execute(select(ms.metro_facts).where(ms.metro_facts.c.field == "award",
                                                       ms.metro_facts.c.verified.is_(True),
                                                       ms.metro_facts.c.tier == "official")).mappings().all():
        d = dict(f)
        d["value"] = json.loads(d["value"]) if d["value"] else {}
        facts.append(d)
    tenders: list[dict] = []
    links: dict[str, list[str]] = defaultdict(list)
    if "tenders" in have:
        if "tender_project_links" in have:
            for l in conn.execute(select(db.tender_project_links.c.tender_id, db.tender_project_links.c.registry_id)
                                  .where(db.tender_project_links.c.linker == "metro_tenders",
                                         db.tender_project_links.c.status == "accepted")).fetchall():
                lid = (l.registry_id or "").partition(":")[2]
                if lid:
                    links[l.tender_id].append(lid)
        for t in conn.execute(select(db.tenders)).mappings().all():
            det = db.loads(t["detail"], {}) or {}
            if det.get("metro_system") or t["tender_id"] in links or _tender_rule(dict(t), cfg["tender"]):
                tenders.append({**dict(t), "detail": det})
    return more.combine(merge(from_awards(cat, facts, stations),
                              from_tenders(cat, tenders, links, stations, cfg["tender"], today)),
                        more.load(conn, cat, stations, cfg, held=held))


def public(p: dict, cat: mc.Catalogue) -> dict:
    """The exported shape: catalogue line ids -> public ids, names for system and project."""
    sysm = cat.systems[p["system"]]
    proj = cat.projects.get(p["project"]) if p.get("project") else None
    return {**{k: v for k, v in p.items() if k not in ("lines",)},
            "lines": [cat.lines[l].public_id(cat) for l in p["lines"]], "system_name": sysm.name, "city": sysm.city,
            "corp": sysm.corp, "project_name": proj.name if proj else None}


def for_line(packages: list[dict], public_id: str) -> list[dict]:
    return [p for p in packages if public_id in p["lines"]]
