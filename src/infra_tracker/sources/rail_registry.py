"""Rail registry: stored documents -> observations -> projects (entity resolution) -> facts -> registry rows.

    observations   one per (document, project mention): PIB Cabinet releases (rail_pib.parse_cabinet_release),
                   Lok Sabha answers (rail_sansad.parse_answer), flagship pages and releases (DFC / HSR / USBRL
                   sentences), all deterministic, each with the words it was read from
    resolution     observations are matched to projects by place names (fuzzy, spelling-tolerant), kind of work and
                   length; existing projects (registry_projects, agency rail | hsr | dfc) are matched first, so ids
                   stay stable from one day to the next
    facts          rail_facts: one row per (project, field, value, source), quote-checked against the stored text
    rows           registry_projects / registry_project_versions: each project's current value of every field,
                   resolved from its facts with official sources first and the newest dated figure winning;
                   a change between two daily snapshots is a version (and for status, target date, cost and progress
                   also an event), exactly like the NHAI Data Lake registry
    costs          every cost figure also goes to `costs` (item_type registry): the sanctioned figure (Cabinet), the
                   figures reported in Parliament over time, combined figures (several projects) flagged as such

Nothing here is inferred from Wikipedia; nothing is shown without a source. Lengths, costs and dates are only those
written in an official document (or a news report, marked as such).
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .. import db, geo
from ..dates import days_between, to_date
from . import rail_common as rc

IST = ZoneInfo("Asia/Kolkata")

SOURCE_LABEL = {"rail_pib": "PIB", "rail_sansad": "Lok Sabha answer", "rail_nhsrcl": "NHSRCL", "rail_kride": "K-RIDE",
                "rail_rvnl": "RVNL", "rail_ircon": "IRCON", "rail_news": "News", "rail_osm": "OpenStreetMap",
                "mospi_flash": "MoSPI Flash Report", "config": "Tracker configuration"}
# mospi_flash: the railway ministry's rows of MoSPI's monthly Flash Report, linked 1:1 to a project
# (sources/mospi_transit.py); they only add to projects we hold, never make one
OFFICIAL_SOURCES = {"rail_pib", "rail_sansad", "rail_nhsrcl", "rail_kride", "rail_rvnl", "rail_ircon", "mospi_flash"}
STATUS_KEYS = ("announced", "survey", "dpr", "sanctioned", "sanctioned_not_started", "under_construction",
               "partly_commissioned", "commissioned", "dropped", "not_published")
# dropped: the newest official answer says the project is not taken forward (Ara - Bhabua Road, LS Q.2908, 05-Aug-2026)
NO_TARGET = ("announced", "survey", "dpr", "dropped")
# announced / dpr: a corridor the government has announced, or whose project report is being prepared, and that is
# not sanctioned (rail_hsr.status_of). Never late, never given a target date: there is none to be late against.
# survey: Parliament lists it among the surveys taken up (not a work, not a project report yet; 06-Dec-2026: 82 such
# pages said "No status given")
NOT_APPROVED = ("announced", "survey", "dpr")
STATUS_STAGE = {"announced": "concept_dpr", "survey": "concept_dpr", "dpr": "concept_dpr", "dropped": "concept_dpr", "sanctioned": "sanction", "sanctioned_not_started": "sanction", "under_construction": "construction",
                "partly_commissioned": "construction", "commissioned": "completion", "not_published": "concept_dpr"}
KINDS = ("new_line", "doubling", "third_line", "fourth_line", "third_fourth_line", "fifth_sixth_line", "multitracking",
         "gauge_conversion", "semi_high_speed", "high_speed", "freight_corridor", "bridge", "bypass", "unknown")
KIND_SLUG = {"new_line": "new-line", "doubling": "doubling", "third_line": "3rd-line", "fourth_line": "4th-line",
             "third_fourth_line": "3rd-4th-line", "fifth_sixth_line": "5th-6th-line", "multitracking": "multitracking",
             "gauge_conversion": "gauge-conversion", "semi_high_speed": "semi-hsr", "high_speed": "hsr",
             "freight_corridor": "dfc", "bridge": "bridge", "bypass": "bypass", "unknown": "works"}
MULTI = {"doubling", "third_line", "fourth_line", "third_fourth_line", "fifth_sixth_line", "multitracking", "bypass"}

# tracked fields of a rail project (history); EVENT_FIELDS also become events when they change between snapshots
# (the dates of the sources behind a value are kept on the card, not tracked: a re-dated source is not a change)
TRACKED = ("name", "kind", "length_km", "states", "districts", "zone", "executing_agency", "status_key",
           "sanction_date", "approving_body", "sanctioned_cost_inr", "latest_cost_inr", "target_completion",
           "commissioned_km", "physical_pct", "expenditure_inr")
EVENT_FIELDS = ("status_key", "target_completion", "latest_cost_inr", "sanctioned_cost_inr", "commissioned_km")


# ---------------------------------------------------------------------------
# kinds and names
# ---------------------------------------------------------------------------

def fine_kind(text: str) -> str:
    from .rail_sansad import kind_of
    t = text or ""
    if re.search(r"new double line|new (?:bg )?line", t, re.I) and not re.search(r"\b(?:3rd|4th|third|fourth) line", t, re.I):
        return "new_line" if not re.search(r"semi[- ]high", t, re.I) else "semi_high_speed"
    if re.search(r"5th (?:and|&) 6th|fifth and sixth", t, re.I):
        return "fifth_sixth_line"
    if re.search(r"3rd\s*(?:and|&)\s*4th|third and fourth|quadrupl", t, re.I):
        return "third_fourth_line"
    if re.search(r"\b4th line|fourth line", t, re.I):
        return "fourth_line"
    if re.search(r"\b3rd line|third line|tripling", t, re.I):
        return "third_line"
    k = kind_of(t)
    return {"quadrupling": "third_fourth_line"}.get(k, k)


def kinds_compatible(a: str | None, b: str | None) -> bool:
    if not a or not b or a == b or "unknown" in (a, b):
        return True
    if "multitracking" in (a, b):
        return a in MULTI and b in MULTI
    return False


def _tok_eq(a: str, b: str) -> bool:
    a2, b2 = a.replace(" ", ""), b.replace(" ", "")
    if a2 == b2:
        return True
    short, long_ = sorted((a, b), key=len)
    if len(short) >= 5 and " " in long_ and long_.startswith(short + " "):  # 'madhopur punjab' ~ 'madhopur punjab bridge on ravi'
        return True
    if min(len(a2), len(b2)) >= 5 and (a2.startswith(b2) or b2.startswith(a2)) and abs(len(a2) - len(b2)) <= 4:
        return True
    return min(len(a2), len(b2)) >= 5 and difflib.SequenceMatcher(None, a2, b2).ratio() >= 0.82


def name_match(a_tokens: list[str], b_tokens: list[str]) -> float:
    """Share of the shorter token list found (fuzzily) in the other; 0 when fewer than two places agree."""
    if not a_tokens or not b_tokens:
        return 0.0
    short, long_ = (a_tokens, b_tokens) if len(a_tokens) <= len(b_tokens) else (b_tokens, a_tokens)
    hit = sum(1 for t in short if any(_tok_eq(t, u) for u in long_))
    if hit < 2 and not (len(short) == 1 and hit == 1 and len(long_) == 1):
        return 0.0
    return hit / len(short)


def km_compatible(a: float | None, b: float | None) -> bool:
    if not a or not b:
        return True
    return abs(a - b) <= 12 or min(a, b) / max(a, b) >= 0.75


# ---------------------------------------------------------------------------
# observations
# ---------------------------------------------------------------------------

def _obs(source: str, doc, *, name: str, kind: str | None = None, km=None, states=None, districts=None, zone=None,
         flagship: str | None = None, quote: str = "") -> dict:
    return {"source": source, "doc_id": doc["id"] if doc else None, "url": doc["url"] if doc else None,
            "doc_title": doc["title"] if doc else None, "as_of": (doc["published_at"] or "")[:10] if doc else None,
            "name": rc.clean_name(name), "kind": kind or fine_kind(name), "km": km, "states": list(states or []),
            "districts": list(districts or []), "zone": zone, "flagship": flagship, "quote": quote, "facts": []}


def _fact(o: dict, field: str, value, *, quote: str | None = None, scope: str = "project", confidence: float = 0.9,
          as_of: str | None = None, data: dict | None = None) -> None:
    o["facts"].append({"field": field, "value": value, "quote": quote if quote is not None else o.get("quote"),
                       "scope": scope, "confidence": confidence, "as_of": as_of or o.get("as_of"), "data": data or {}})


def _docs(conn, source: str, where=None) -> list[dict]:
    from .rail_sansad import split_tables
    q = select(db.documents, db.fetches.c.fetched_at.label("content_fetched_at")).select_from(
        db.documents.outerjoin(db.fetches, db.fetches.c.id == db.documents.c.fetch_id)).where(db.documents.c.source == source)
    rows = [dict(r._mapping) for r in conn.execute(q.order_by(db.documents.c.published_at)).fetchall()]
    for r in rows:
        r["meta"] = db.loads(r.get("meta"), {}) or {}
        r["body"], r["tables"] = split_tables(r.get("body"))  # rows read from a Parliament answer's PDF, kept apart
        # undated pages (agency websites) are dated by when their current content was fetched, not when last seen
        r["content_date"] = (r.get("content_fetched_at") or r.get("first_seen_at") or "")[:10] or None
    return [r for r in rows if where is None or where(r)]


def pib_observations(conn) -> list[dict]:
    from . import rail_pib
    docs = _docs(conn, rail_pib.SOURCE, lambda d: d["meta"].get("rail_kind") == "cabinet")
    parsed = []
    for d in docs:
        if not rail_pib.is_cabinet_rail_works(d["title"] or "", by_cabinet="cabinet" in (d["meta"].get("ministry") or "").lower()):
            continue
        parsed.append((d, rail_pib.parse_cabinet_release(d["title"] or "", d["body"] or "", d["published_at"])))
    # a release without a project list borrows the list of a PIB explainer about the same approval
    # (same total cost, published within 3 days)
    for i, (d, r) in enumerate(parsed):
        if r["projects"] or not r["release"].get("total_cost_cr"):
            continue
        for d2, r2 in parsed:
            if d2 is d or not r2["projects"] or r2["release"].get("total_cost_cr") != r["release"]["total_cost_cr"]:
                continue
            if abs(days_between(d2["published_at"], d["published_at"]) or 99) <= 3:
                r["projects"] = [{**p, "borrowed_from": d2} for p in r2["projects"]]
                r["complete"] = True
                break
    out = []
    seen_approvals: dict[tuple, dict] = {}
    for d, r in parsed:
        rel = r["release"]
        n = len(r["projects"])
        # an explainer that restates an approval already covered by the release itself adds nothing new
        akey = (rel.get("total_cost_cr"), (rel.get("approved_on") or "")[:7])
        if d["kind"] == "backgrounder" and akey in seen_approvals and rel.get("total_cost_cr"):
            continue
        seen_approvals.setdefault(akey, d)
        for p in r["projects"]:
            src_doc = p.get("borrowed_from") or d
            o = _obs("rail_pib", d, name=p["name"], kind=fine_kind(f"{p['name']} {p.get('nature', '')}"), km=p.get("km"),
                     states=p.get("states") or (rel.get("states") if n == 1 else []),
                     districts=p.get("districts") or [], zone=rel.get("zone"), quote=p.get("quote") or "")
            if src_doc is not d:
                o["name_doc"] = {"id": src_doc["id"], "url": src_doc["url"], "title": src_doc["title"]}
            _fact(o, "name", o["name"])
            _fact(o, "kind", o["kind"])
            if p.get("km"):
                _fact(o, "length_km", p["km"])
            if o["states"]:
                _fact(o, "states", o["states"], quote=None if n == 1 else p.get("quote"))
            if o["districts"]:
                _fact(o, "districts", o["districts"])
            if rel.get("zone"):
                _fact(o, "zone", rel["zone"])
            _fact(o, "approving_body", rel["approving_body"], quote=_first_sentence(d["body"], r"approv"))
            if rel.get("approved_on"):
                _fact(o, "sanction_date", rel["approved_on"][:10], quote=_first_sentence(d["body"], r"approv"))
            if p.get("cost_cr") is not None:
                _fact(o, "sanctioned_cost_cr", p["cost_cr"], quote=p.get("cost_quote") or p.get("quote"))
            elif rel.get("total_cost_cr") is not None and n > 1:
                _fact(o, "combined_sanctioned_cost_cr", {"cost_cr": rel["total_cost_cr"], "n_projects": rel.get("n_projects") or n,
                                                         "km": rel.get("total_km")},
                      quote=rel.get("total_cost_quote"), scope="combined")
            if rel.get("completion_cost_cr") is not None and n == 1:
                _fact(o, "completion_cost_cr", rel["completion_cost_cr"], quote=rel.get("completion_cost_quote"))
            if rel.get("target"):
                t = rel["target"]
                _fact(o, "target_completion", {"date": t["date"], "basis": t["basis"], "fy": t.get("fy"), "years": t.get("years")},
                      quote=t.get("quote"), scope="project" if n == 1 else "release")
            _fact(o, "status_hint", "sanctioned", quote=_first_sentence(d["body"], r"approv"))
            out.append(o)
    return out


def _first_sentence(text: str, pat: str) -> str | None:
    for line in (text or "").splitlines():
        m = re.search(pat, line, re.I)
        if m:
            sents = re.split(r"(?<=[.])\s+(?=[A-Z])", line)
            for s in sents:
                if re.search(pat, s, re.I):
                    return s.strip()[:400]
    return None


# what a 'Status' cell of a Parliament project table says outright about opening (explicit wording only):
#   'So far, 357 Km length has been commissioned and work on balance section has been taken up', '57 KM commissioned.
#   Works have been taken up in balance sections'                       -> commissioned_km
#   'A-B (48 km) section has been commissioned. B-C (48 km)- Work taken up.' (every open section with its length)
#                                                                       -> commissioned_km, the sections added up
#   'Project has been commissioned.', 'The project has been commissioned recently.', 'Commissioned',
#   'Entire project has been completed in 2019-20'                      -> completed
#   'Work taken up', 'Works have been taken up'                         -> taken_up (a row of a list that says nothing)
#   'FLS has been sanctioned for preparation of DPR', 'DPR prepared'    -> the project report, not yet approved
_CELL_KM_OPEN = re.compile(r"^\W*(?:so\s+far,?\s*|total\s+)?(\d{1,4}(?:\.\d+)?)\s*kms?\.?\s+(?:length\s+|section\s+)?"
                           r"(?:(?:has|have)\s+(?:already\s+)?been\s+)?commissioned\b", re.I)
_CELL_ALL_OPEN = re.compile(r"^\W*(?:(?:the\s+|entire\s+)?project\s+has\s+been\s+(?:recently\s+)?commissioned(?:\s+recently)?|"
                            r"(?:recently\s+)?commissioned|(?:the\s+)?entire\s+project\s+has\s+been\s+completed(?:\s+(?:and\s+commissioned|in\s+[\d-]+))?|"
                            r"(?:project\s+)?completed\s+and\s+commissioned)\s*\.?$", re.I)
_CELL_TAKEN_UP = re.compile(r"\bworks?\s+(?:(?:has|have)\s+(?:already\s+)?been\s+)?(?:also\s+)?taken\s+up\b|\bwork\s+(?:is\s+)?in\s+progress\b", re.I)
_CELL_NOT_WORK = re.compile(r"\b(?:survey|fls|dpr|tender\w*|not|yet|frozen|shelved|subject\s+to|earlier|balance\s+work\s+to\s+be)\b", re.I)
_DPR = re.compile(r"\bDPR\b|detailed\s+project\s+report", re.I)
_CELL_DROPPED = re.compile(r"\bnot\s+(?:been\s+)?taken\s+forward\b|\bhas\s+been\s+(?:dropped|shelved)\b", re.I)
_CELL_LAND_ONLY = re.compile(r"^\W*(?:(?:under|awaiting)\s+land\s+acquisition|land\s+acquisition\s+(?:is\s+)?(?:in\s+progress|"
                             r"under\s+progress|taken\s+up|started))(?:\W+recently\s+sanctioned)?\W*$|^\W*recently\s+sanctioned\W*$",
                             re.I)
_SURVEY_OR_DPR = re.compile(r"\bsurveys?\b|\bFLS\b|\bDPR\b|detailed\s+project\s+report", re.I)
_SURVEY_WORK = re.compile(r"\bsurvey\s+works?\b", re.I)
_OF_WORK = re.compile(r"\bworks?\b|\bconstruction\b|\bcommissioned\b|\bprogress\b|\bearth\s*work\b|\bsanctioned\s+(?:recently\s+)?at\b", re.I)
# the survey was sanctioned, not the work: 'Final Location Survey for … has been sanctioned', 'have been sanctioned for
# preparation of Detailed Project Report', 'have been sanctioned and survey work has been taken up'
_SURVEY_SANCTIONED = re.compile(r"\b(?:surveys?|FLS)\b[^.]{0,260}\bsanctioned\b|\bsanctioned\s+for\s+(?:the\s+)?preparation\s+of\b|"
                                r"\bsanctioned\s+and\s+survey\b", re.I)
#   'The project is sanctioned at a cost of ₹3,450 Cr. Expenditure of ₹3,192 Cr has been incurred in this project …
#   127 Km out of this project from Nimpura to Salgajhari has been commissioned.'
_CELL_SANCTIONED = re.compile(r"^\W*(?:the\s+)?(?:project|work)\s+(?:has\s+been|is)\s+sanctioned\s+(?:recently\s+)?at\s+a\s+cost\s+(?:of\s*)?"
                              r"(?:₹|Rs\.?)\s*([\d,]+(?:\.\d+)?)\s*(?:crores?|cr)\b", re.I)
_CELL_SPENT = re.compile(r"\bexpenditure\s+of\s*(?:₹|Rs\.?)\s*([\d,]+(?:\.\d+)?)\s*(?:crores?|cr)\.?\s+has\s+been\s+incurred\s+(?:in|on)\s+this\s+project", re.I)
_CELL_KM_OF_IT = re.compile(r"(?:^|\.\s+)(\d{1,4}(?:\.\d+)?)\s*kms?\.?\s+(?:section\s+)?(?:out\s+)?of\s+this\s+project\b[^.]{0,200}?"
                            r"\b(?:has|have)\s+been\s+commissioned\b", re.I)
_CELL_PROGRESS = re.compile(r"\bphysical\s+progress\s*[-–:]?\s*(\d{1,3}(?:\.\d+)?)\s*%", re.I)
_BULLETS = re.compile(r"[\uf0b7\uf0a7\uf0d8•▪●➢]|(?<=[.:;])\s+o\s+(?=[A-Z])|;|(?<=[a-z)])\.\s+(?=[A-Z(])")
_KM_PAREN = re.compile(r"\(\s*(\d{1,4}(?:\.\d+)?)\s*(?:km|kms)\.?\s*\)", re.I)


def open_km_of_cell(cell: str, km: float | None) -> float | None:
    """The open length a status cell gives section by section: the lengths in brackets of the sections it says are
    commissioned, added up. None when one of those sections has no length, or a length is not clearly that section's
    ('out of 157 km …'), or the sum is more than the project: a part of the sum is never shown as the sum."""
    total = 0.0
    for clause in _BULLETS.split(cell or ""):
        if not rc.says_opened(clause):
            continue
        if re.search(r"electrif|\bout of\b|\btotal\b|\bonly\b|\bexcept\b|\bexcluding\b", clause, re.I):
            return None
        kms = [float(x) for x in _KM_PAREN.findall(clause)]
        n_all = len(re.findall(r"\d\s*(?:km|kms)\b", clause, re.I))
        if not kms or len(kms) != n_all or (len(kms) > 1 and not re.search(r"\bsections\b", clause, re.I)):
            return None
        total += sum(kms)
    total = round(total, 2)
    return total if total and km and total <= km + 0.5 else None


def _status_cell_facts(o: dict, cell: str, km: float | None, lst: str = "table") -> None:
    """`lst`: what the list the row stands in already says (rail_sansad.list_kind)."""
    cell = " ".join((cell or "").split())
    m = _CELL_KM_OPEN.match(cell) or _CELL_KM_OF_IT.search(cell)
    sanc, spent, prog = _CELL_SANCTIONED.match(cell), _CELL_SPENT.search(cell), _CELL_PROGRESS.search(cell)
    if sanc:
        _fact(o, "status_hint", "sanctioned", quote=sanc.group(0).strip())
        _fact(o, "sanctioned_cost_cr", float(sanc.group(1).replace(",", "")), quote=sanc.group(0).strip())
    if spent:
        _fact(o, "expenditure_cr", {"cr": float(spent.group(1).replace(",", "")), "upto": None}, quote=spent.group(0))
    if prog and float(prog.group(1)) <= 100:
        _fact(o, "progress_pct", float(prog.group(1)))
    sections = None if m else open_km_of_cell(cell, km)
    if m and km and 0 < float(m.group(1)) <= km + 0.5:
        _fact(o, "commissioned_km", {"done": float(m.group(1)), "total": km})
    elif sections:
        _fact(o, "commissioned_km", {"done": sections, "total": km}, data={"basis": "sections"})
    elif _CELL_ALL_OPEN.match(cell):
        _fact(o, "list_status", "completed")
    elif _CELL_DROPPED.search(cell):
        _fact(o, "list_status", "dropped", quote=cell[:280])
    elif _CELL_LAND_ONLY.match(cell) and lst in ("taken_up", "table", "mixed"):
        # 'Under Land acquisition' (Vadodara - Ratlam, LS Q.55, 03-Dec-2025): taken up, no construction reported
        _fact(o, "land_stage", "land" if re.search(r"(?i)land", cell) else "recent", quote=cell[:280])
    elif lst in ("table", "mixed", "survey"):
        taken = _CELL_TAKEN_UP.search(cell)
        if taken and not _CELL_NOT_WORK.search(cell):
            _fact(o, "list_status", "taken_up")
        elif _DPR.search(cell) and lst != "table" and not taken:
            _fact(o, "ms", {"step": "dpr", "state": "partial"}, data={"cue": "cell"})
        elif _SURVEY_SANCTIONED.search(cell) and lst != "table" and not taken:  # 'FLS sanctioned'
            _fact(o, "ms", {"step": "survey", "state": "partial"}, data={"cue": "cell"})


def says_only_survey(text: str | None) -> bool:
    """'DPR prepared', 'FLS sanctioned', 'survey for A-B 4th line has been taken up': words about a survey or a project
    report and about no work. Not a work taken up, whatever the list's heading says."""
    text = " ".join((text or "").split())
    return bool(_SURVEY_OR_DPR.search(text)) and not _OF_WORK.search(_SURVEY_WORK.sub("", text))


def _survey_fact(o: dict, ctx: str) -> None:
    """A row of a list of surveys: a survey is under way; the project report too when the list says it is for one."""
    quote = re.split(r"(?<=[.;])\s+", ctx.strip())[-1][:280] if ctx else ""
    data = {"cue": "list", "row": o["quote"]}
    _fact(o, "ms", {"step": "survey", "state": "partial"}, quote=quote, data=data)
    if _DPR.search(quote):
        _fact(o, "ms", {"step": "dpr", "state": "partial"}, quote=quote, data=data)


def sansad_observations(conn) -> list[dict]:
    from . import rail_sansad
    out = []
    for d in _docs(conn, rail_sansad.SOURCE):
        subject = d["meta"].get("subject") or d["title"] or ""
        if d["tables"]:
            out += appendix_observations(d, subject)
        res = rail_sansad.parse_answer(d["body"] or "", subject=subject, answered_on=d["published_at"])
        for p in res["projects"]:
            states = p.get("states") or ([p["state"]] if p.get("state") else [])
            o = _obs("rail_sansad", d, name=p["name"], kind=fine_kind(p.get("raw") or p["name"]), km=p.get("km"),
                     states=states, zone=p.get("zone"), quote=p.get("quote") or "")
            o["state_scope"] = "fully_or_partly" if states else None
            if p["list"] in ("completed", "taken_up", "survey", "mixed", "table", "land_delayed"):
                _fact(o, "name", o["name"])
                _fact(o, "kind", o["kind"])
                if p.get("km"):
                    _fact(o, "length_km", p["km"])
                if states:
                    _fact(o, "states", states, data={"scope": "falls fully or partly in"})
                if p.get("zone"):
                    _fact(o, "zone", p["zone"])
                if p["list"] == "completed" or p["list"] == "taken_up" and not says_only_survey(p.get("status_cell")):
                    _fact(o, "list_status", p["list"])
                elif p["list"] == "survey":
                    _survey_fact(o, p.get("ctx") or "")
                elif p["list"] == "land_delayed":
                    # 'major projects which are delayed due to land acquisition': sanctioned works, land still owed
                    _fact(o, "status_hint", "sanctioned", quote=(p.get("ctx") or "").strip()[-280:] or None,
                          data={"list": "land_delayed"})
                hdr = p.get("cost_header") or {}
                if p.get("cost_cr"):
                    _fact(o, "reported_cost_cr", p["cost_cr"], data={"header": hdr.get("cost"), "list": p["list"]})
                if p.get("orig_cost_cr"):
                    _fact(o, "original_cost_cr", p["orig_cost_cr"], data={"header": hdr.get("orig_cost")})
                if p.get("rev_cost_cr"):
                    _fact(o, "revised_cost_cr", p["rev_cost_cr"], data={"header": hdr.get("rev_cost")})
                if p.get("expenditure_cr") is not None:
                    _fact(o, "expenditure_cr", {"cr": p["expenditure_cr"], "upto": p.get("expenditure_upto")}, data={"header": hdr.get("exp")})
                if p.get("outlay_cr") is not None:
                    _fact(o, "outlay_cr", {"cr": p["outlay_cr"], "year": None}, data={"header": hdr.get("outlay")})
                if p.get("budget_fy"):
                    _fact(o, "budget_fy", p["budget_fy"])
                if p.get("status_cell"):
                    _fact(o, "status_text", p["status_cell"])
                    _status_cell_facts(o, p["status_cell"], p.get("km"), p["list"])
            elif p["list"] == "section":
                _fact(o, "section", p["section"])
            elif p["list"] == "block":
                if p.get("sanction_fy"):
                    _fact(o, "sanction_fy", p["sanction_fy"], quote=p.get("quote"))
                if p.get("sanction_cost_cr") is not None:
                    _fact(o, "sanctioned_cost_cr", p["sanction_cost_cr"], quote=p.get("quote"))
                if p.get("expenditure_cr") is not None:
                    _fact(o, "expenditure_cr", {"cr": p["expenditure_cr"], "upto": p.get("expenditure_upto")}, quote=p.get("quote"))
                if p.get("outlay_cr") is not None:
                    _fact(o, "outlay_cr", {"cr": p["outlay_cr"], "year": p.get("outlay_year")}, quote=p.get("quote"))
            if o["facts"]:
                out.append(o)
        for p in rail_sansad.said_about_one(d["body"] or ""):
            o = _obs("rail_sansad", d, name=p["name"], kind=fine_kind(p["raw"]), km=p["km"], quote=p["quote"])
            o["attach"] = True
            for key, field in (("sanction_fy", "sanction_fy"), ("budget_fy", "budget_fy"), ("sanction_date", "sanction_date"),
                               ("sanctioned_cost_cr", "sanctioned_cost_cr")):
                if p.get(key):
                    _fact(o, field, p[key])
            out.append(o)
        # an answer that says a named project is not taken forward (newest wins over an older "taken up" listing); a
        # section of a named project commissioned (its open km): both only on a project we hold (attach)
        for p in rail_sansad.not_taken_forward(d["body"] or ""):
            o = _obs("rail_sansad", d, name=p["name"], kind=p["kind"], km=p["km"], quote=p["quote"])
            o["attach"], o["loose_km"] = True, True  # Ara - Bhabua Road: 122 km here, 125 / 150 km elsewhere
            _fact(o, "list_status", "dropped")
            out.append(o)
        for p in rail_sansad.named_sections_commissioned(d["body"] or ""):
            # a page for exactly that section is open; works going on in the rest of the parent project (and later
            # lists that name the parent the same way) do not reopen it (Kadur - Chikmagalur, open since 2013)
            o = _obs("rail_sansad", d, name=p["name"], kind="unknown", km=p["km"], quote=p["quote"])
            o["attach"] = True
            _fact(o, "list_status", "completed", data={"section_open": True})
            out.append(o)
        for p in rail_sansad.dpr_prepared(d["body"] or ""):
            # "the DPR has been prepared; the project requires ... approvals": waiting for its sanction now
            o = _obs("rail_sansad", d, name=p["name"], kind=p["kind"], km=p["km"], quote=p["quote"])
            o["attach"] = True
            _fact(o, "ms", {"step": "dpr", "state": "done"}, data={"cue": "dpr_prepared"})
            out.append(o)
        for p in rail_sansad.sections_commissioned(d["body"] or ""):
            o = _obs("rail_sansad", d, name=p["name"], kind=p["kind"], km=p["km"], quote=p["name_quote"])
            o["attach"] = True
            _fact(o, "commissioned_km", {"done": p["done_km"], "total": p["km"]}, quote=p["quote"])
            out.append(o)
        # an answer about one project, in prose: how much of it has been commissioned (never the whole line by itself)
        sp = rail_sansad.single_project_progress(d["body"] or "", answered_on=d["published_at"])
        if sp:
            o = _obs("rail_sansad", d, name=sp["name"], kind=fine_kind(sp["name"]), km=sp["km"], quote=sp["name_quote"])
            _fact(o, "name", o["name"])
            _fact(o, "kind", o["kind"])
            _fact(o, "length_km", sp["km"])
            _fact(o, "commissioned_km", {"done": sp["done_km"], "total": sp["km"]}, quote=sp["quote"])
            out.append(o)
    return out


def appendix_observations(d: dict, subject: str) -> list[dict]:
    """The appendix tables of an older answer (2019 to mid-2024), read from its PDF: cost, expenditure, the year the
    project entered the Railway Budget, its status. Marked `attach`: they add to projects the registry already has and
    never make a new one, a new name, a kind or a zone (resolve). The list's heading gives no status ('under different
    stages of planning / sanction / execution'); only a row's own status words do. Money only when the table says
    crore."""
    from . import rail_sansad
    out = []
    res = rail_sansad.parse_answer(d["tables"], subject=subject, answered_on=d["published_at"], kind_rows=True)
    for p in res["projects"]:
        kind = fine_kind(p.get("raw") or p["name"])
        if p["list"] in ("section", "block") or not p.get("km") or kind == "unknown":
            continue
        o = _obs("rail_sansad", d, name=p["name"], kind=kind, km=p["km"], quote=p.get("quote") or "")
        o["url"] = d["meta"].get("tables_url") or d["url"]
        o["attach"] = True
        _fact(o, "length_km", p["km"])
        unit = f"{p.get('ctx') or ''} {' '.join(p.get('header') or [])}"
        if re.search(r"crore|\bcrs?\b", unit, re.I) and not re.search(r"lakh", unit, re.I):
            hdr = p.get("cost_header") or {}
            if p.get("rev_cost_cr"):
                _fact(o, "revised_cost_cr", p["rev_cost_cr"], data={"header": hdr.get("rev_cost")})
            elif p.get("cost_cr"):
                _fact(o, "reported_cost_cr", p["cost_cr"], data={"header": hdr.get("cost"), "list": p["list"]})
            if p.get("orig_cost_cr"):
                _fact(o, "original_cost_cr", p["orig_cost_cr"], data={"header": hdr.get("orig_cost")})
            if p.get("expenditure_cr"):
                _fact(o, "expenditure_cr", {"cr": p["expenditure_cr"], "upto": p.get("expenditure_upto")}, data={"header": hdr.get("exp")})
        if p.get("budget_fy"):
            _fact(o, "budget_fy", p["budget_fy"])
        if p.get("status_cell"):
            _fact(o, "status_text", p["status_cell"])
            _status_cell_facts(o, p["status_cell"], p["km"])
        out.append(o)
    return out


# --- flagships: DFC / HSR / USBRL sentences in PIB releases, Parliament answers and official pages ------------------

_OUT_OF = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(?:km|kms|route kilometers|route km|rkm)\.?\s+(?:out of|of)\s+(?:the\s+)?(?:total\s+)?"
                     r"(?:sanctioned length of\s+)?(\d[\d,]*(?:\.\d+)?)\s*(?:km|kms)", re.I)
_DONE_WORDS = re.compile(r"complet|commission|operational|opened", re.I)


def _sentences(text: str):
    for line in (text or "").splitlines():
        for s in re.split(r"(?<=[.!?])\s+(?=[A-Z(])", line):
            s = s.strip()
            if s:
                yield s


def _answer_part(body: str) -> str:
    """A Parliament answer without its question ('(a) whether WDFC has been commissioned ...'): the text from the
    'ANSWER' line on; the whole text when that line is missing."""
    lines = (body or "").splitlines()
    start = next((i for i, l in enumerate(lines) if re.match(r"^\s*ANSWER\b", l)), None)
    return "\n".join(lines[start:]) if start is not None else (body or "")


def flagship_observations(conn, cfg: dict) -> list[dict]:
    flags = cfg.get("flagship", [])
    out = []
    docs = _docs(conn, "rail_pib") + _docs(conn, "rail_sansad") + _docs(conn, "rail_nhsrcl")
    for f in flags:
        alias_re = re.compile("|".join(re.escape(a) for a in [f["name"].split(" (")[0], *f.get("aliases", [])]), re.I)
        base = _obs("config", None, name=f["name"], kind=f.get("kind"), states=f.get("states"), zone=f.get("zone"),
                    flagship=f["key"])
        base["url"] = f.get("official_url")
        base["doc_title"] = "Tracker configuration (identity only; official page linked)"
        _fact(base, "name", f["name"], quote="", confidence=1.0)
        _fact(base, "kind", f.get("kind"), quote="", confidence=1.0)
        if f.get("executing_agency"):
            _fact(base, "executing_agency", f["executing_agency"], quote="", confidence=1.0)
        if f.get("states") and not f.get("progress_sentences", True):
            # announced corridors: the states of the places the official lists name (identity; see rail.toml)
            _fact(base, "states", f["states"], quote="", confidence=1.0)
        if f.get("zone"):
            _fact(base, "zone", f["zone"], quote="", confidence=1.0)
        out.append(base)
        if not f.get("progress_sentences", True):
            continue  # announced corridors: their facts come from rail_hsr (lists, not MAHSR-style sentences)
        for d in docs:
            text = f"{d['title']}\n{d['body'] or ''}"
            if not alias_re.search(text):
                continue
            if f["key"].startswith("dfc:") and d["source"] == "rail_sansad":
                text = f"{d['title']}\n{_answer_part(d['body'] or '')}"  # a question's own words are never a fact
            o = _obs(d["source"], d, name=f["name"], kind=f.get("kind"), flagship=f["key"])
            doc_level = bool(alias_re.search(d["title"] or ""))  # an answer / release about this project
            for s in _sentences(text):
                if not doc_level and not alias_re.search(s) and not (f["key"].startswith("dfc:") and re.search(r"\bDFC", s)):
                    continue
                _flagship_sentence(o, f, s)
            if f["key"].startswith("hsr:"):
                _hsr_doc_facts(o, text)
            if d["source"] == "rail_pib" and d["meta"].get("rail_kind") in ("hsr", "dfc", "usbrl") and alias_re.search(d["title"] or ""):
                _fact(o, "milestone", {"title": d["title"]}, quote=d["title"], confidence=0.8)
            if o["facts"]:
                out.append(o)
    return out


# --- the two Dedicated Freight Corridors ---------------------------------------------------------------------------
# How official text writes about them (PIB, Lok Sabha answers 2019-2026):
#   length      "Western Dedicated Freight Corridor (WDFC) from Jawaharlal Nehru Port Terminal (JNPT) to Dadri (1506 Km)"
#               (the route itself carries brackets), "Western DFC (1506 Km)"
#   part open   "1220 KM out of 1506 KM of WDFC has been completed", "In WDFC, 1404 RKm out of total 1506 RKm has been
#               completed and commissioned", "1404 Km of Western DFC (double line) has been commissioned"
#   fully open  "Construction of EDFC has been fully completed", "The work on EDFC has been completed and commissioned",
#               "The work on EDFC & WDFC has been completed and commissioned", "Both the DFCs i.e. Eastern DFC (1337 Km)
#               and Western DFC (1506 Km) have been completed and commissioned"
#   cost        "... (1337 Km) and the Western Dedicated Freight Corridor (WDFC) from ... (1506 Km) at a total cost of
#               ₹ 1,24,005 Cr." -> one figure for both corridors: combined_reported_cost_cr, never a corridor's own cost
_DFC = {"E": ("EDFC", "Eastern"), "W": ("WDFC", "Western")}
_KMU = r"(?:R\.?\s?Kms?|route\s*k(?:ilo)?m(?:eter|etre)?s?|Kms?|kilomet(?:er|re)s?)\b\.?"
_KM_BRACKET = r"(?:\s*\(\s*\d[\d,]*(?:\.\d+)?\s*Kms?\.?\s*\))?"


def _dfc_mention(side: str | None) -> str:
    """Regex source for a mention of one corridor ('E' / 'W') or of either (None)."""
    sides = [side] if side else ["E", "W"]
    return "(?:" + "|".join(rf"{_DFC[x][1]}\s+Dedicated\s+Freight\s+Corridor(?:\s*\(\s*{_DFC[x][0]}\s*\))?|{_DFC[x][1]}\s+DFC\b|"
                            rf"\b{_DFC[x][0]}\b" for x in sides) + ")"


_DFC_ANY = re.compile(_dfc_mention(None), re.I)
# 'has been (fully) (completed and) commissioned', 'is fully commissioned', 'has been fully completed'. Plain 'has
# been completed' is not enough here: it also ends 'N km out of M km of WDFC has been completed'.
_DFC_OPEN = (r"(?:(?:has|have)\s+been\s+(?:fully\s+)?(?:completed\s+and\s+)?commissioned|(?:is|are)\s+(?:now\s+)?fully\s+commissioned|"
             r"(?:has|have)\s+been\s+fully\s+completed)\b(?!\s+(?:except|partly|partially|in\s+part)\b)")
_DFC_FULL = {side: re.compile(
    rf"(?P<lead>{_dfc_mention(None)}{_KM_BRACKET}\s*(?:&|and)\s*(?:the\s+)?)?(?P<own>{_dfc_mention(side)})"
    rf"(?:\s*\(\s*(?P<km>\d[\d,]*(?:\.\d+)?)\s*Kms?\.?\s*\))?"
    rf"(?:\s*(?:&|and)\s*(?:the\s+)?{_dfc_mention(None)}{_KM_BRACKET})?\s+{_DFC_OPEN}", re.I) for side in _DFC}
# a quantity right before the corridor's name ('1150 Km of EDFC has been commissioned') is a part, never the whole
_DFC_PART_BEFORE = re.compile(rf"\d\s*{_KMU}\s+(?:out\s+of\s+(?:total\s+)?\d[\d,]*\s*{_KMU}\s+)?of\s+(?:the\s+)?$", re.I)
_DFC_OUT_OF = re.compile(rf"(\d[\d,]*(?:\.\d+)?)\s*{_KMU}\s+out\s+of\s+(?:the\s+)?(?:total\s+)?(\d[\d,]*(?:\.\d+)?)\s*{_KMU}"
                         rf"(?P<of>\s+of\s+(?:the\s+)?(?P<after>{_dfc_mention(None)}))?", re.I)
_DFC_DONE_AFTER = re.compile(r"^[^.;]{0,40}?\b(?:completed|commissioned|operational|opened)\b", re.I)
_DFC_KM_OF = {side: re.compile(
    rf"(\d[\d,]*(?:\.\d+)?)\s*{_KMU}\s+of\s+(?:the\s+)?{_dfc_mention(side)}(?P<gap>[^.;]{{0,60}}?)\s+"
    rf"(?:has|have)\s+(?:already\s+)?been\s+(?:completed\s+and\s+)?commissioned\b", re.I) for side in _DFC}
_DFC_LOCAL = re.compile(r"\b(?:in|within|through|falling|state|district)\b", re.I)  # '565 Km of WDFC in Gujarat ...'
_DFC_TOTAL_COST = re.compile(r"\bat\s+(?:a|the)\s+(?:total\s+)?(?:estimated\s+|revised\s+)?cost\s+of\s*(?:₹|Rs\.?|INR)\s*"
                             r"([\d,]+(?:\.\d+)?)\s*(?:crores?|Cr)\b", re.I)


def _side_of(mention: str) -> str:
    return "E" if re.search(r"eastern|EDFC", mention, re.I) else "W"


def _dfc_sentence(o: dict, side: str, s: str) -> None:
    """Facts about one freight corridor ('E' / 'W') in one sentence of an official text (wordings: see above)."""
    tag, word = _DFC[side]
    doc_level = {"doc_level": True} if _DFC_ANY.search(o.get("doc_title") or "") or re.search(
        r"dedicated freight corridor|\bDFCs?\b", o.get("doc_title") or "", re.I) else {}
    # length: the route may itself carry brackets ('Jawaharlal Nehru Port Terminal (JNPT) to Dadri (1506 Km)')
    m = re.search(rf"{word}\s+Dedicated\s+Freight\s+Corridor\s*(?:\(\s*{tag}\s*\)\s*)?from\s+((?:(?!Dedicated\s+Freight).){{3,90}}?)\s*"
                  rf"\(\s*(\d[\d,]*)\s*Kms?\.?\s*\)", s, re.I) or re.search(rf"{word}\s+DFC\s*\(\s*(\d[\d,]*)\s*Kms?\.?\s*\)", s, re.I)
    # 'Sonnagar-Dankuni section of Eastern DFC (538 kms.)' is the length of a section
    if m and not re.search(r"\b(?:section|portion|stretch|part)\s+of\s+(?:the\s+)?$", s[:m.start()], re.I):
        _fact(o, "length_km", float(m.group(m.lastindex).replace(",", "")), quote=m.group(0))
    # fully open
    full = None
    for m in _DFC_FULL[side].finditer(s):
        if _DFC_PART_BEFORE.search(s[:m.start("own")]) or (m.group("lead") and _DFC_PART_BEFORE.search(s[:m.start()])):
            continue
        if re.search(r"\b(?:whether|if|when|once|after|until|unless)\b", s[:m.start()], re.I):
            continue  # a question or a condition, not a report

        full = m
        break
    legacy = re.search(rf"(?:construction of\s+)?{tag}\s+has been fully completed|{tag}[^.]{{0,40}}fully (?:completed|commissioned)", s, re.I)
    if full or legacy:
        _fact(o, "status_text", "fully completed", quote=s[:400], data=doc_level)
        _fact(o, "list_status", "completed", quote=s[:400], data=doc_level)
    if full and full.group("km"):  # '... Western DFC (1506 Km) have been completed and commissioned': all of it is open
        km = float(full.group("km").replace(",", ""))
        _fact(o, "commissioned_km", {"done": km, "total": km}, quote=s[:400], data=doc_level)
    # part open: 'N km out of M km' said of this corridor ('... of WDFC', or 'In WDFC, ...' before the figures)
    for m in _DFC_OUT_OF.finditer(s):
        done, total = float(m.group(1).replace(",", "")), float(m.group(2).replace(",", ""))
        if m.group("after"):
            named = _side_of(m.group("after"))
        else:
            before = list(_DFC_ANY.finditer(s[:m.start()]))
            named = _side_of(before[-1].group(0)) if before else None
        if named != side or done > total or total > 2000 or not _DFC_DONE_AFTER.search(s[m.end():]) or rc.progress_only(s):
            continue
        _fact(o, "commissioned_km", {"done": done, "total": total}, quote=m.group(0) + _DFC_DONE_AFTER.search(s[m.end():]).group(0),
              data=doc_level)
    # '1404 Km of Western DFC (double line) has been commissioned' (no total given)
    for m in _DFC_KM_OF[side].finditer(s):
        if _DFC_LOCAL.search(m.group("gap")) or re.search(r"out\s+of\s+(?:the\s+)?(?:total\s+)?$", s[:m.start()], re.I):
            continue
        _fact(o, "commissioned_km", {"done": float(m.group(1).replace(",", "")), "total": None}, quote=m.group(0), data=doc_level)
    # both corridors together
    m = _OUT_OF.search(s)
    if m and _DONE_WORDS.search(s) and not rc.progress_only(s) and re.search(r"2843|both|DFCs?\b", s) \
            and float(m.group(2).replace(",", "")) > 2000:
        _fact(o, "combined_commissioned_km", {"done": float(m.group(1).replace(",", "")),
                                              "total": float(m.group(2).replace(",", "")), "corridors": "EDFC + WDFC"},
              quote=s[:400], scope="combined")
    m = _DFC_TOTAL_COST.search(s)
    if m and {_side_of(x.group(0)) for x in _DFC_ANY.finditer(s[:m.start()])} == {"E", "W"}:
        _fact(o, "combined_reported_cost_cr", {"cost_cr": float(m.group(1).replace(",", "")), "n_projects": 2,
                                               "corridors": "EDFC + WDFC"}, quote=s[:400], scope="combined")



def _flagship_sentence(o: dict, f: dict, s: str) -> None:
    key = f["key"]
    is_e, is_w = "eastern" in key, "western" in key
    if key.startswith("dfc:"):
        _dfc_sentence(o, "E" if is_e else "W", s)
        return
    if key.startswith("hsr:"):
        m = re.search(r"(\d{3})[- ](?:kilometre|km)s?\b[^.]{0,40}corridor|corridor[^.]{0,30}?(?:spanning|of|over)\s+(\d{3})\s*(?:kilometres|km)", s, re.I)
        if m:
            _fact(o, "length_km", float(m.group(1) or m.group(2)), quote=m.group(0))
        m = re.search(r"(?:estimated|total|sanctioned)\s+cost of the project is\s+(?:INR|Rs\.?|₹)\s*([\d,]+)\s*crore", s, re.I)
        if m:
            _fact(o, "reported_cost_cr", float(m.group(1).replace(",", "")), quote=m.group(0), data={"header": "estimated cost"})
        for m in re.finditer(r"(\d{2,3}(?:\.\d+)?)\s*km\s+(?:of\s+)?(viaduct|pier|foundation|girder casting|girder launching|track[- ]bed)"
                             r"[^.]{0,40}?(?:completed|done|cast|launched|constructed)", s, re.I):
            _fact(o, "progress_item", {"item": m.group(2).lower(), "km": float(m.group(1))}, quote=m.group(0))
        for m in re.finditer(r"(viaduct|pier work|piers|foundation|girder casting|girder launching|track bed)[^.]{0,30}?(?:of|for)?\s*"
                             r"(\d{2,3}(?:\.\d+)?)\s*km", s, re.I):
            if _DONE_WORDS.search(s) or re.search(r"cast|launch", s, re.I):
                _fact(o, "progress_item", {"item": m.group(1).lower(), "km": float(m.group(2))}, quote=m.group(0))
        if re.search(r"100\s*%\s*(?:of\s+)?(?:the\s+)?land|land[^.]{0,40}100\s*%|1389\.5\s*ha", s, re.I):
            _fact(o, "land_note", "land acquisition reported complete", quote=s[:300])
        m = re.match(r"^\|\s*(Piers?|Girders?|Viaduct|Track Bed|Foundation|OHE Masts|Pier Foundation)\s*\|\s*(\d{1,3}(?:\.\d+)?)\s*kms?\.?\s*\|", s, re.I)
        if m and o["source"] in ("rail_sansad", "rail_pib"):
            _fact(o, "progress_item", {"item": m.group(1).lower().rstrip("s"), "km": float(m.group(2))}, quote=s)
        if re.search(r"(?:MAHSR|High Speed Rail|Bullet Train)[^.]{0,80}\bis under execution", s, re.I):
            _fact(o, "list_status", "taken_up", quote=s[:300])
        _hsr_milestone_sentence(o, s)
        return
    if key.startswith("rail:") and "usbrl" in key:
        m = re.search(r"Stretching\s+(\d{3})\s*kilometres[^.]*?built at a cost of\s*₹\s*([\d,]+)\s*crore", s, re.I)
        if m:
            _fact(o, "length_km", float(m.group(1)), quote=m.group(0))
            _fact(o, "reported_cost_cr", float(m.group(2).replace(",", "")), quote=m.group(0),
                  data={"header": "built at a cost of", "list": "completed"})
            _fact(o, "list_status", "completed", quote=m.group(0))
        if re.search(r"inaugurat|dedicat", s, re.I) and re.search(r"Chenab|USBRL|Katra", s):
            _fact(o, "milestone", {"title": s[:200]}, quote=s[:300], confidence=0.7)


_MONTHS = {m: i + 1 for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august",
                                            "september", "october", "november", "december"))}


def _month(name: str, year: str) -> str | None:
    n = _MONTHS.get((name or "").lower()) or next((v for k, v in _MONTHS.items() if k[:3] == (name or "").lower()[:3]), None)
    return f"{year}-{n:02d}" if n else None


def _num(x: str) -> float:
    return float(x.replace(",", ""))


def _hsr_milestone_sentence(o: dict, s: str) -> None:
    """Where the Mumbai–Ahmedabad HSR stands, from official status sentences (milestones: field `ms`). Land comes
    only from the aggregate figures ("Out of total land requirement of approx. 1396 ha., about 1193 ha. Land has been
    acquired", "Entire land (1389.5 Ha.) ... has been acquired")."""
    m = re.search(r"sanctioned the first High Speed Rail Corridor between Mumbai and Ahmedabad in ([A-Z][a-z]+),?\s+(\d{4})", s)
    if m and _month(m.group(1), m.group(2)):
        _fact(o, "ms", {"step": "sanction", "state": "done", "date": _month(m.group(1), m.group(2))}, quote=m.group(0))
    m = re.search(r"Final Location Survey and Geotechnical investigation (?:have been |has been )?completed", s, re.I)
    if m:
        _fact(o, "ms", {"step": "survey", "state": "done"}, quote=m.group(0))
    m = re.search(r"All Statutory Clearances[^.]{0,120}?(?:have been |has been |been )?obtained", s, re.I)
    if m:
        _fact(o, "ms", {"step": "clearances", "state": "done"}, quote=m.group(0)[:300])
    m = re.search(r"Out of total land requirement of approx\.?\s*([\d.,]+)\s*(?:ha|hectares)\.?,?\s*(?:about\s+)?([\d.,]+)\s*"
                  r"(?:ha|hectares)\.?\s*(?:Land|land)\s+has been acquired", s, re.I)
    if m and 0 < _num(m.group(2)) < _num(m.group(1)):
        _fact(o, "ms", {"step": "land", "state": "partial", "done": _num(m.group(2)), "total": _num(m.group(1)),
                        "unit": "ha"}, quote=m.group(0))
    m = re.search(r"Entire land \(([\d.,]+)\s*Ha\.?\)[^.]{0,60}?has been acquired", s, re.I)
    if m:
        _fact(o, "ms", {"step": "land", "state": "done", "total": _num(m.group(1)), "unit": "ha"}, quote=m.group(0))
    m = re.search(r"Out of total (\d+) tender packages,\s*(\d+) (?:tender )?packages have been awarded", s, re.I)
    if m and int(m.group(2)) <= int(m.group(1)):
        _fact(o, "ms", {"step": "awarded", "state": "partial" if m.group(1) != m.group(2) else "done",
                        "done": int(m.group(2)), "total": int(m.group(1))}, quote=m.group(0))
    m = re.search(r"first high-speed rail service[^.]{0,40}?expected to commence in ([A-Z][a-z]+),?\s+(\d{4})", s, re.I)
    if m and _month(m.group(1), m.group(2)):
        _fact(o, "ms", {"step": "sections_open", "state": "not_yet", "expected": _month(m.group(1), m.group(2))},
              quote=m.group(0))


def _hsr_doc_facts(o: dict, text: str) -> None:
    """Statements that span two sentences ("divided into 27 Contract packages. At present, 12 packages have been
    awarded"), read over the whole release / answer about the MAHSR."""
    t = " ".join((text or "").split())
    for m in re.finditer(r"divided into (\d+) Contract Packages[^.]{0,60}\.\s*At present,?\s*(\d+) packages have been "
                         r"awarded", t, re.I):
        if int(m.group(2)) <= int(m.group(1)):
            _fact(o, "ms", {"step": "awarded", "state": "partial", "done": int(m.group(2)), "total": int(m.group(1))},
                  quote=m.group(0)[:300])


# ---------------------------------------------------------------------------
# entity resolution
# ---------------------------------------------------------------------------

class Cluster:
    def __init__(self, rid: str | None, agency: str, name: str, kind: str, km: float | None, flagship: str | None = None,
                 aliases: list[str] | None = None):
        self.rid, self.agency, self.name, self.kind, self.km, self.flagship = rid, agency, name, kind, km, flagship
        self.aliases = list(dict.fromkeys([name, *(aliases or [])]))
        self.tokens = [rc.place_tokens(a) for a in self.aliases]
        self.obs: list[dict] = []
        self.first_seen: str | None = None
        self.merged_into: str | None = None  # merge_duplicates: this project is the same work as that one

    def add_alias(self, name: str) -> None:
        if name not in self.aliases:
            self.aliases.append(name)
            self.tokens.append(rc.place_tokens(name))

    def score(self, o: dict) -> float:
        if o.get("flagship"):
            return 2.0 if o["flagship"] == self.flagship else 0.0
        if self.flagship:  # flagships only take flagship observations (matched by alias above)
            return 0.0
        if not kinds_compatible(self.kind, o["kind"]):
            return 0.0
        if not km_compatible(self.km, o.get("km")):
            return 0.0
        toks = rc.place_tokens(o["name"])
        best = max((name_match(toks, t) for t in self.tokens), default=0.0)
        if best <= 0:
            return 0.0
        bonus = 0.0
        if self.km and o.get("km"):
            bonus += 0.2 * (1 - abs(self.km - o["km"]) / max(self.km, o["km"]))
        if self.kind == o["kind"]:
            bonus += 0.1
        return best + bonus


def _flagship_alias_hit(o: dict, flags: list[dict]) -> str | None:
    for f in flags:
        if f["key"].startswith("rail:") and "usbrl" in f["key"]:
            if re.search(r"udhampur|srinagar|baramul|usbrl|katra.?banihal|banihal.?katra|chenab", o["name"], re.I) and o["kind"] in ("new_line", "unknown"):
                return f["key"]
        if f["key"].startswith("hsr:") and re.search(r"high[- ]speed rail|bullet|mahsr", o["name"], re.I) and not re.search(r"semi", o["name"], re.I):
            return _hsr_flagship_for(o["name"], flags) or f["key"]
        if f["key"].startswith("dfc:"):
            word = "eastern" if "eastern" in f["key"] else "western"
            if re.search(rf"{word} dedicated freight|\b{word[0]}dfc\b", o["name"], re.I):
                return f["key"]
    return None


def _hsr_flagship_for(name: str, flags: list[dict]) -> str | None:
    """An announced HSR corridor whose two end places a project name carries ('Delhi-Varanasi High Speed Rail')."""
    from .rail_hsr import canon
    toks = {canon(t) for t in re.split(r"[^A-Za-z]+", rc.ascii_fold(name or "")) if t}
    for f in flags:
        st = f.get("stations") or f.get("endpoints") or []
        if f["key"].startswith("hsr:") and not f.get("progress_sentences", True) and len(st) >= 2 \
                and {canon(st[0]), canon(st[-1])} <= toks:
            return f["key"]
    return None


def resolve(existing: list[dict], observations: list[dict], cfg: dict) -> list[Cluster]:
    """Group observations into projects. Existing registry rows (with their aliases) are matched first."""
    flags = cfg.get("flagship", [])
    clusters: list[Cluster] = []
    by_flag: dict[str, Cluster] = {}
    for r in existing:
        attrs = r.get("attrs") or {}
        c = Cluster(r["id"], r["agency"], r.get("name") or "", attrs.get("kind") or r.get("project_type") or "unknown",
                    r.get("length_km"), attrs.get("flagship"), attrs.get("aliases") or [])
        c.first_seen = r.get("first_seen")
        clusters.append(c)
        if c.flagship:
            by_flag[c.flagship] = c
    for f in flags:
        if f["key"] not in by_flag:
            c = Cluster(f["key"], f["agency"], f["name"], f.get("kind") or "unknown", None, f["key"], f.get("aliases"))
            clusters.append(c)
            by_flag[f["key"]] = c
    # official, dated observations first; Parliament before PIB so the zone-wise names (with lengths) seed clusters
    order = {"config": 0, "rail_sansad": 1, "rail_pib": 2}
    by_rid = {c.rid: c for c in clusters if c.rid}
    for o in observations:  # linked to a project by id (MoSPI's rows, sources/mospi_transit.py): no name, no alias
        if o.get("rid") and o["rid"] in by_rid:
            by_rid[o["rid"]].obs.append(o)
    for o in sorted((o for o in observations if not o.get("attach") and not o.get("rid")),
                    key=lambda o: (order.get(o["source"], 3), o.get("as_of") or "")):
        if not o.get("flagship"):
            hit = _flagship_alias_hit(o, flags)
            if hit:
                o["flagship"] = hit
        best, best_s = None, 0.0
        for c in clusters:
            s = c.score(o)
            if s > best_s:
                best, best_s = c, s
        if best is None or best_s < 0.99:
            if o.get("flagship"):
                best = by_flag[o["flagship"]]
            elif o["kind"] == "unknown" and len([t for t in rc.place_tokens(o["name"]) if t != "connectivity"]) < 2:
                continue  # names neither a kind of work nor two places ('Ajanta Caves Rail Connectivity'): no new project
            else:
                best = Cluster(None, "rail", o["name"], o["kind"], o.get("km"))
                clusters.append(best)
        best.obs.append(o)
        if not o.get("flagship"):
            best.add_alias(o["name"])
            if best.km is None and o.get("km"):
                best.km = o["km"]
            if best.kind in ("unknown", "multitracking") and o["kind"] not in ("unknown", "multitracking"):
                best.kind = o["kind"]
    merge_bridged(clusters)
    merge_duplicates(clusters)
    attach([c for c in clusters if c.obs], [o for o in observations if o.get("attach") and not o.get("rid")], flags)
    return [c for c in clusters if c.obs or c.rid]


_KM_SUFFIX = re.compile(r"-\d+(?:km)?$")
_LOOSE_KINDS = ({"bridge", "doubling"},)  # 'Agthori - Kamakhya doubling with a rail-cum-road bridge' is filed as both


def _same_work(a: Cluster, b: Cluster, pair_only: bool) -> bool:
    """Two projects are one work: the same places (canon_places), the same kind (or one not known, or a bridge filed as
    the doubling it is part of), the same length within 10 % or 3 km. A length missing on one side is accepted only
    when they are the only two candidates."""
    if a.kind != b.kind and "unknown" not in (a.kind, b.kind) and {a.kind, b.kind} not in _LOOSE_KINDS:
        return False
    if _two_rows_of_one_answer(a, b) or {_stage(a), _stage(b)} == {"built", "survey"}:
        # Palwal - New Prithala new line (built) and Palwal - Pirthala doubling (a survey): LS Q.264 (11-Mar-2026)
        # lists both in one answer, so they are two works whatever their names
        return False
    if a.km and b.km:
        tol = 0.02 * max(a.km, b.km) if {a.kind, b.kind} in _LOOSE_KINDS else max(1.5, 0.05 * max(a.km, b.km))
        return abs(a.km - b.km) <= tol
    return pair_only and not {a.kind, b.kind} in _LOOSE_KINDS


def _stage(c: Cluster) -> str | None:
    """'built' when an official list calls it completed, 'survey' when it is only on lists of surveys."""
    facts = [f for o in c.obs for f in o["facts"]]
    if any(f["field"] == "list_status" and f["value"] == "completed" for f in facts):
        return "built"
    if any(f["field"] == "ms" and f["value"].get("step") == "survey" for f in facts) and not any(
            f["field"] in ("list_status", "status_hint", "sanction_date") for f in facts):
        return "survey"
    return None


def _two_rows_of_one_answer(a: Cluster, b: Cluster) -> bool:
    """One Parliament answer lists both as rows of its tables: two works."""
    da = {o.get("doc_id") for o in a.obs if o["source"] == "rail_sansad" and not o.get("attach")}
    db_ = {o.get("doc_id") for o in b.obs if o["source"] == "rail_sansad" and not o.get("attach")}
    return bool(da & db_ - {None})


_APPROVED = ("sanctioned", "sanctioned_not_started", "under_construction", "partly_commissioned", "commissioned")


def drop_superseded_plans(rows: dict[str, dict]) -> int:
    """A survey or project-report status that a newer approval of the same work, filed under another page, has
    overtaken is not shown (re-check of 06-Dec-2026: Koderma - Hazaribagh - Arigada "DPR" (LS 19-Mar-2025) while Koderma
    - Barkakana, the same 133 km, was approved on 11-Jun-2025; Karur - Salem and Pendra - Shahdol "survey" while Salem
    - Karur - Dindigul and Katni - Pendra Road were approved on 09-Sep-2026). Covered: the same kind of work, and two
    places in common and the other at least as long, or the first place and a length within 3 km; the other page is
    approved or being built (not finished) and its status or approval is newer. The page falls back to no status.
    Returns how many."""
    n = 0
    for rid, row in rows.items():
        if row.get("flagship") or row["status_key"] not in ("survey", "dpr") or not row.get("status_fact"):
            continue
        said = (row.get("status_as_of") or "")[:10]
        mine = rc.canon_places(row["name"])
        first = (rc.place_tokens(rc.unfuse(row["name"])) or [""])[0].replace(" ", "")
        for oid, o in rows.items():
            # an approved or running work, not a finished one (a built line and a survey to double it are two works)
            if oid == rid or o["status_key"] not in _APPROVED[:-1] or o.get("kind") != row.get("kind"):
                continue
            theirs = rc.canon_places(o["name"])
            when = max((o.get("sanction_date") or "")[:10], (o.get("status_as_of") or "")[:10])
            km, okm = row.get("length_km"), o.get("length_km")
            # two places in common and at least as long (it covers this one), or the same first place and length
            covers = (len(mine & theirs) >= 2 and km and okm and okm >= km - 3) or (
                first in theirs and km and okm and abs(km - okm) <= 3)
            if covers and when > said:
                row.update(status_key="not_published", status_as_of=None, status_fact=None,
                           superseded_by=oid)
                n += 1
                break
    return n


def merge_duplicates(clusters: list[Cluster]) -> dict[str, str]:
    """Merge projects that are one work under two ids (the reality check of 05-Dec-2026 found 23 such groups, 12 of
    them with contradicting statuses: 'Manmad - Jalgaon 3rd line' being built beside '... -160km' open). Unlike
    merge_bridged this merges existing projects too: the one kept is the id without a length suffix or a spelling
    artefact, a zonal railway's id before the generic 'ir', else the older one; the other is delisted with `merged_into` (rail_export writes the redirects).
    Returns {merged-away id: kept id}."""
    groups: dict[frozenset, list[Cluster]] = defaultdict(list)
    for c in clusters:
        if c.flagship or not (c.obs or c.rid):
            continue
        key = rc.canon_places(c.name)
        if len(key) >= 2:
            groups[key].append(c)
    out: dict[str, str] = {}
    for key, cs in groups.items():
        if len(cs) < 2:
            continue
        pair_only = len(cs) == 2
        # kept: an id without a length suffix or a spelling artefact, a zone's own id before the generic 'ir', the older
        cs.sort(key=lambda c: (c.rid is None, bool(_KM_SUFFIX.search(c.rid or "")), rc.unfuse(c.name) != c.name,
                               (c.rid or "").startswith("rail:ir-"), c.first_seen or "9999", c.rid or c.name))
        kept: list[Cluster] = []
        for c in cs:
            fits = [k for k in kept if _same_work(k, c, pair_only)]
            if len(fits) > 1 and c.kind == "unknown" and len({k.kind for k in fits}) > 1:
                fits = []  # a work of no stated kind that fits two kinds of work: neither
            if not fits:
                kept.append(c)
                continue
            k = fits[0]
            k.obs += c.obs
            for al in c.aliases:
                k.add_alias(al)
            k.km = k.km or c.km
            if k.kind == "unknown":
                k.kind = c.kind
            c.obs = []
            if c.rid and k.rid:
                c.merged_into = k.rid
                out[c.rid] = k.rid
    return out


def attach(clusters: list[Cluster], observations: list[dict], flags: list[dict]) -> int:
    """Add observations that may not make a project of their own (rows of older lists, sentences) to the project they
    name: every place of the shorter name is in the other, the same kind of work, the length within 10 % or 5 km, and
    no second project fits as well. Words that give no kind of work must name exactly the project's places. An
    observation that fits none, or two equally, is left out. Returns how many were added."""
    n = 0
    for o in observations:
        if _flagship_alias_hit(o, flags):
            continue
        toks = rc.place_tokens(o["name"])
        fits = []
        for c in clusters:
            tol = 0.25 * c.km if o.get("loose_km") and c.km else max(5.0, 0.1 * (c.km or 0))
            if c.flagship or not c.km or abs(c.km - o["km"]) > tol or (
                    o["kind"] != "unknown" and c.kind != o["kind"]):
                continue
            if o.get("loose_km") and rc.canon_places(o["name"]) != rc.canon_places(c.name):
                continue  # a length that differs this much: only the very same places
            m = max((min(len(toks), len(t)) / max(len(toks), len(t)) for t in c.tokens if name_match(toks, t) >= 0.99), default=0.0)
            if m >= (1.0 if o["kind"] == "unknown" else 0.01):
                fits.append((m, -abs(c.km - o["km"]), c))
        fits.sort(key=lambda x: x[:2], reverse=True)
        if fits and (len(fits) == 1 or fits[0][:2] > fits[1][:2]):
            fits[0][2].obs.append(o)
            n += 1
    return n


def merge_bridged(clusters: list[Cluster]) -> int:
    """Merge new clusters whose names match through any alias ('Ahmednagar – Beed – Parle Vaijnath' and 'Ahilyanagar –
    Parli Vaijnath' are bridged by 'Ahilyanagar (Ahmednagar) – Beed – Parli Vaijnath'), when kind and length agree.
    Existing projects (with ids) are never merged into each other here."""
    merged = 0
    by_tok: dict[str, list[Cluster]] = defaultdict(list)
    for c in clusters:
        if c.flagship:
            continue
        for toks in c.tokens:
            for t in toks:
                by_tok[t.replace(" ", "")].append(c)
    alive = {id(c) for c in clusters}
    for c in clusters:
        if c.flagship or id(c) not in alive or not c.obs:
            continue
        cands = {id(o): o for t in {t.replace(" ", "") for toks in c.tokens for t in toks} for o in by_tok.get(t, [])}
        for o in cands.values():
            if o is c or id(o) not in alive or (o.rid and c.rid) or not kinds_compatible(c.kind, o.kind) \
                    or not km_compatible(c.km, o.km):
                continue
            if max((name_match(a, b) for a in c.tokens for b in o.tokens), default=0) >= 0.99:
                keep, gone = (o, c) if (o.rid and not c.rid) else (c, o)
                keep.obs += gone.obs
                for al in gone.aliases:
                    keep.add_alias(al)
                keep.km = keep.km or gone.km
                gone.obs = []
                alive.discard(id(gone))
                merged += 1
                if gone is c:
                    break
    return merged


# ---------------------------------------------------------------------------
# facts -> project row
# ---------------------------------------------------------------------------

def _latest(facts: list[dict], field: str, official_only: bool = True) -> dict | None:
    cands = [f for f in facts if f["field"] == field and (not official_only or f["source"] in OFFICIAL_SOURCES | {"config"})]
    if not cands:
        return None
    return max(cands, key=lambda f: (f.get("scope") == "project", f.get("as_of") or "", f["confidence"]))


def _values(facts: list[dict], field: str) -> list[dict]:
    return sorted((f for f in facts if f["field"] == field), key=lambda f: f.get("as_of") or "")


def _mode(vals):
    c = Counter(v for v in vals if v)
    return c.most_common(1)[0][0] if c else None


def display_name(c: Cluster, facts: list[dict]) -> str:
    """The newest official name that carries a kind of work (Parliament lists name the work: '... Doubling')."""
    names = [f for f in facts if f["field"] == "name" and f["source"] in OFFICIAL_SOURCES | {"config"}]
    if c.flagship:
        cfgn = next((f for f in names if f["source"] == "config"), None)
        if cfgn:
            return cfgn["value"]
    with_kind = [f for f in names if fine_kind(f["value"]) != "unknown"]
    pool = with_kind or names
    if not pool:
        return c.name
    best = max(pool, key=lambda f: (rc.unfuse(f["value"]) == f["value"], f["source"] == "rail_sansad",
                                    f.get("as_of") or "", -len(f["value"])))
    return best["value"]


def facts_for(c: Cluster) -> list[dict]:
    out = []
    for o in c.obs:
        for f in o["facts"]:
            out.append({**f, "source": o["source"], "doc_id": o.get("doc_id"), "url": o.get("url"),
                        "doc_title": o.get("doc_title"), "obs_name": o["name"], "name_doc": o.get("name_doc")})
    return out


def report_costs_kept(facts: list[dict]) -> list[dict]:
    """The facts without a MoSPI revised cost below the newest cost another official source reports: the report can
    raise the cost a page shows (a revision), never lower it (a lower figure is another basis, or an entry not kept up
    to date)."""
    other = [f for f in facts if f["field"] in ("reported_cost_cr", "revised_cost_cr") and f["source"] in OFFICIAL_SOURCES
             and f["source"] != "mospi_flash" and f.get("value")]
    if not other:
        return facts
    ref = max(other, key=lambda f: (f.get("as_of") or "", f["field"] == "revised_cost_cr"))["value"]
    return [f for f in facts if not (f["source"] == "mospi_flash" and f["field"] == "reported_cost_cr"
                                     and (f["value"] or 0) < ref * 0.99)]


def current_target(facts: list[dict]) -> dict | None:
    """The one target every rail project is measured against (late or not): the newest official statement of when it
    will be complete. MoSPI's Flash Report gives the government's current date of completion each month (the revised
    date where it is a possible one, sources/mospi_transit.current_doc), dated by the report's month, so for a project
    the report lists it is newer than a Cabinet release's "to be completed in N years" (2017-2021) and is the target;
    the older promise stays beside it as an event ("by <date> (PIB)"). The report's original date (the date set at
    approval, dated by the approval) is the target only when no other official source gives one. Before 06-Dec-2026
    the report's dates only filled a gap, so 12 pages were late against a 2017-2021 promise and 40 against the 2026
    report: two bases in one count."""
    tf = [f for f in facts if f["field"] == "target_completion" and f["source"] in OFFICIAL_SOURCES | {"config"}]
    current = [f for f in tf if not (f["source"] == "mospi_flash" and (f.get("value") or {}).get("basis") == "original")]
    return _latest(current, "target_completion") or _latest(tf, "target_completion")


def build_row(c: Cluster, facts: list[dict], today: date) -> dict:
    """Resolve one project's fields from its facts (official sources first, newest dated figure wins)."""
    facts = report_costs_kept(facts)
    name = display_name(c, facts)
    kinds = [f["value"] for f in facts if f["field"] == "kind" and f["value"] not in (None, "unknown")]
    kind = c.kind if c.flagship else (_mode([k for k in kinds if k != "multitracking"]) or _mode(kinds) or c.kind or "unknown")
    km_f = _latest(facts, "length_km")
    states = []
    for f in _values(facts, "states"):
        for s in f["value"] or []:
            if s not in states:
                states.append(s)
    districts = []
    for f in _values(facts, "districts"):
        for d in f["value"] or []:
            if d not in districts:
                districts.append(d)
    zone = _mode([f["value"] for f in facts if f["field"] == "zone"])
    agency_f = _latest(facts, "executing_agency")
    approval = _latest(facts, "sanction_date")
    sanction_fy = _latest(facts, "sanction_fy")
    budget_fy = _latest(facts, "budget_fy")
    body = _latest(facts, "approving_body")
    sanc = [f for f in facts if f["field"] == "sanctioned_cost_cr"]
    sanc_f = min(sanc, key=lambda f: f.get("as_of") or "9999") if sanc else None
    # one figure for several projects: approved together (Cabinet), or reported together (both freight corridors)
    combined = _latest(facts, "combined_sanctioned_cost_cr") or _latest(facts, "combined_reported_cost_cr")
    reported = [f for f in facts if f["field"] in ("reported_cost_cr", "revised_cost_cr") and f["source"] in OFFICIAL_SOURCES]
    latest_cost = max(reported, key=lambda f: (f.get("as_of") or "", f["field"] == "revised_cost_cr")) if reported else None
    target = current_target(facts)
    # status
    lst = [f for f in facts if f["field"] == "list_status" and f["source"] in OFFICIAL_SOURCES]
    if any(f["value"] == "completed" for f in lst):
        # MoSPI's monthly list of ongoing projects keeps a work until its accounts close: its "ongoing" never undoes a
        # completion an official source has stated
        lst = [f for f in lst if not (f["source"] == "mospi_flash" and f["value"] == "taken_up")]
    sections = {}
    for f in _values(facts, "section"):
        sections[rc.name_key(f["value"]["name"])] = {**f["value"], "as_of": f.get("as_of"), "source": f["source"], "url": f.get("url")}
    commissioned_f = _latest(facts, "commissioned_km")
    km = km_f["value"] if km_f else c.km
    done_km = None
    if sections:
        done_km = round(sum(s["km"] or 0 for s in sections.values() if s["status"] == "commissioned"), 2)
    if commissioned_f and (done_km is None or (commissioned_f.get("as_of") or "") >= max((s.get("as_of") or "") for s in sections.values())):
        done_km = commissioned_f["value"]["done"]
        km = km or commissioned_f["value"]["total"]
    status, status_as_of, status_fact = "not_published", None, None
    latest_list = max(lst, key=lambda f: (f.get("as_of") or "", f["value"] == "completed")) if lst else None
    open_section = [f for f in lst if f["value"] == "completed" and (f.get("data") or {}).get("section_open")]
    if open_section and not c.flagship:
        latest_list = max(open_section, key=lambda f: f.get("as_of") or "")
    if latest_list and latest_list["value"] == "completed":
        if c.flagship:
            # many later answers repeat one line about a flagship in passing; the status shown cites the newest
            # document that is about the project itself (a fact marked doc_level), when there is one
            about = [f for f in lst if f["value"] == "completed" and (f.get("data") or {}).get("doc_level")]
            latest_list = max(about, key=lambda f: f.get("as_of") or "") if about else latest_list
        status, status_as_of, status_fact = "commissioned", latest_list.get("as_of"), latest_list
        if c.flagship and km and commissioned_f and (commissioned_f.get("as_of") or "") <= (status_as_of or ""):
            done_km = km  # reported fully open after the last 'N of M km' figure: all of it is open
        elif commissioned_f and not sections and (commissioned_f.get("as_of") or "") <= (status_as_of or ""):
            done_km = None  # an older 'N of M km' figure is not what is open now
    elif done_km and km and done_km >= km - 0.5:
        status, status_as_of, status_fact = "commissioned", (commissioned_f or {}).get("as_of"), commissioned_f
    elif done_km:
        status, status_as_of = "partly_commissioned", max([*(s.get("as_of") or "" for s in sections.values()),
                                                           (commissioned_f or {}).get("as_of") or ""]) or None
        status_fact = commissioned_f
        open_secs = [f for f in _values(facts, "section") if f["value"].get("status") == "commissioned"]
        if open_secs and (commissioned_f is None or (commissioned_f.get("as_of") or "") < (open_secs[-1].get("as_of") or "")):
            status_fact = open_secs[-1]  # the open length was added up from section rows: cite the newest of them
    elif latest_list and latest_list["value"] == "dropped":
        status, status_as_of, status_fact = "dropped", latest_list.get("as_of"), latest_list
    elif latest_list and latest_list["value"] == "taken_up":
        status, status_as_of, status_fact = "under_construction", latest_list.get("as_of"), latest_list
        land = _latest(facts, "land_stage")
        cells = [f for f in facts if f["field"] == "status_text" and f["source"] in OFFICIAL_SOURCES]
        if land and any((f.get("as_of") or "") > (land.get("as_of") or "") for f in cells):
            land = None  # a newer status cell says something else ('Design & drawings have been taken up')
        work = [f for f in facts if f["source"] in OFFICIAL_SOURCES and (
            (f["field"] == "progress_pct" and (f["value"] or 0) > 0)
            or (f["field"] == "section" and f["value"].get("status") in ("in_progress", "commissioned")))]
        if land and not work and not done_km:
            # the newest word on the ground is 'under land acquisition': approved, construction not reported
            status, status_as_of, status_fact = "sanctioned_not_started", land.get("as_of"), land
    elif any(f["field"] == "status_hint" for f in facts):
        f = _latest(facts, "status_hint")
        status, status_as_of, status_fact = "sanctioned", f.get("as_of"), f
    if status == "under_construction" and done_km:
        status = "partly_commissioned"
    if c.flagship and status in ("not_published", "sanctioned") and not approval:
        from .rail_hsr import status_of
        st = status_of(facts)
        if st:
            status, status_fact = st
            status_as_of = status_fact.get("as_of")
    if not c.flagship and status == "sanctioned":
        # an answer newer than every word of its approval says the DPR has been prepared and the project needs its
        # approvals (Vaibhavwadi - Kolhapur: approved 2019, LS Q.5311 of 25-Mar-2026): not approved now, never late
        dprs = [f for f in facts if f["field"] == "ms" and (f.get("data") or {}).get("cue") == "dpr_prepared"
                and f["source"] in OFFICIAL_SOURCES]
        said = max([f.get("as_of") or "" for f in facts if f["field"] in ("status_hint", "sanction_date")
                    and f["source"] in OFFICIAL_SOURCES] or [""])
        newest = max(dprs, key=lambda f: f.get("as_of") or "") if dprs else None
        if newest and (newest.get("as_of") or "") > said:
            status, status_fact, status_as_of = "dpr", newest, newest.get("as_of")
    if not c.flagship and status == "not_published" and not (approval or sanction_fy or budget_fy or sanc_f):
        # on a list of surveys taken up for a project report, and nothing says it was approved
        dpr = [f for f in facts if f["field"] == "ms" and f["value"].get("step") == "dpr" and f["source"] in OFFICIAL_SOURCES]
        survey = [f for f in facts if f["field"] == "ms" and f["value"].get("step") == "survey"
                  and f["source"] in OFFICIAL_SOURCES and (f.get("data") or {}).get("cue") in ("list", "cell")]
        if dpr:
            status, status_fact = "dpr", max(dpr, key=lambda f: f.get("as_of") or "")
            status_as_of = status_fact.get("as_of")
        elif survey:
            status, status_fact = "survey", max(survey, key=lambda f: f.get("as_of") or "")
            status_as_of = status_fact.get("as_of")
    target_date = (target or {}).get("value", {}).get("date") if target else None
    if status in NO_TARGET:
        target_date, target = None, None  # no completion date exists before a sanction, nor for a dropped project
    late, late_days = None, None
    if target_date and status not in ("commissioned", "not_published", *NO_TARGET):
        d = to_date(target_date)
        # a month-precision target counts as the end of that month
        if d is not None:
            end = date(d.year + (d.month == 12), (d.month % 12) + 1, 1) if d.precision == "month" else d
            late_days = (today - end).days
            late = late_days > 0
            if not late:
                late_days = 0
    progress_items = {}
    for f in _values(facts, "progress_item"):
        if f["source"] in OFFICIAL_SOURCES:
            progress_items[f["value"]["item"]] = {"km": f["value"]["km"], "as_of": f.get("as_of"), "source": f["source"],
                                                  "url": f.get("url"), "quote": f.get("quote")}
    states_partly = any(f["field"] == "states" and f["source"] == "rail_sansad" for f in facts)
    exp = _latest(facts, "expenditure_cr")
    phys = round(min(100.0, done_km / km * 100), 1) if done_km is not None and km else None
    said = _latest(facts, "progress_pct")  # 'Physical progress - 70%' in a Parliament table, with its date
    if phys is None and said and status not in ("commissioned", *NOT_APPROVED):
        phys = said["value"]
    agency = c.agency
    if not c.flagship:
        agency = "rail"
    zone = zone or ("nr" if c.flagship and "usbrl" in c.flagship else None)
    return {
        "agency": agency, "name": name, "kind": kind, "length_km": km, "states": states, "districts": districts,
        "zone": zone, "executing_agency": agency_f["value"] if agency_f else None,
        "status_key": status, "status_as_of": status_as_of, "status_fact": status_fact,
        "sanction_date": approval["value"] if approval else None, "approving_body": body["value"] if body else None,
        "sanction_fy": sanction_fy["value"] if sanction_fy else None, "budget_fy": budget_fy["value"] if budget_fy else None,
        "sanctioned_cost_inr": _inr(sanc_f["value"]) if sanc_f else None, "sanctioned_fact": sanc_f,
        "combined_fact": combined,
        "latest_cost_inr": _inr(latest_cost["value"]) if latest_cost else None,
        "latest_cost_as_of": latest_cost.get("as_of") if latest_cost else None, "latest_cost_fact": latest_cost,
        "target_completion": target_date, "target_fact": target,
        "commissioned_km": done_km, "physical_pct": phys,
        "commissioned_as_of": (max([*(s.get("as_of") or "" for s in sections.values()), (commissioned_f or {}).get("as_of") or ""])
                               or None) if done_km is not None else None, "sections": list(sections.values()),
        "expenditure_inr": _inr(exp["value"]["cr"]) if exp else None, "expenditure_fact": exp,
        "late": late, "late_by_days": late_days if late else (0 if late is False else None),
        "flagship": c.flagship, "aliases": c.aliases, "progress_items": progress_items, "states_partly": states_partly,
        "dpr_agency": (_latest(facts, "dpr_agency") or {}).get("value"),
        # the announcement's own figure (the earliest official statement), not a later restatement
        "combined_estimate": min((f for f in facts if f["field"] == "combined_estimate" and f["source"] in OFFICIAL_SOURCES),
                                 key=lambda f: f.get("as_of") or "9999", default=None),
        "length_tentative": bool(km_f and (km_f.get("data") or {}).get("tentative")),
        "length_fact": km_f if km_f and (km_f.get("data") or {}).get("tentative") else None,
    }


def _inr(cr) -> int | None:
    if cr is None:
        return None
    from decimal import Decimal
    return int((Decimal(str(cr)) * Decimal(10) ** 7).to_integral_value())


def new_rid(c: Cluster, row: dict, used: set[str]) -> str:
    if c.flagship:
        return c.flagship
    zone = row.get("zone") or "ir"
    places = rc.place_tokens(row["name"])
    base = rc.slugify("-".join(places) + "-" + KIND_SLUG.get(row["kind"], "works"), 70) or "project"
    rid = rc.registry_id("rail", zone, base)
    if rid in used:
        km = row.get("length_km")
        rid = rc.registry_id("rail", zone, f"{base}-{int(round(km))}km" if km else f"{base}-2")
        n = 2
        while rid in used:
            n += 1
            rid = rc.registry_id("rail", zone, f"{base}-{n}")
    used.add(rid)
    return rid


# ---------------------------------------------------------------------------
# snapshot: write facts, rows, versions, events, costs
# ---------------------------------------------------------------------------

def tracked(row: dict) -> dict:
    return {k: row.get(k) for k in TRACKED}


def fingerprint(snap: dict) -> str:
    return hashlib.sha256(json.dumps(snap, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _load_existing(conn) -> list[dict]:
    from ..registry import _row_out
    rows = conn.execute(select(db.registry_projects).where(db.registry_projects.c.agency.in_(rc.AGENCIES))).fetchall()
    return [_row_out(r._mapping) for r in rows]


def _doc_text(conn, doc_id: str | None, cache: dict) -> str:
    if not doc_id:
        return ""
    if doc_id not in cache:
        r = conn.execute(select(db.documents.c.title, db.documents.c.body).where(db.documents.c.id == doc_id)).first()
        cache[doc_id] = f"{r.title or ''}\n{r.body or ''}" if r else ""
    return cache[doc_id]


def collect(conn, cfg: dict) -> list[dict]:
    from . import mospi_transit, rail_llm, rail_official
    from . import rail_hsr
    return (pib_observations(conn) + sansad_observations(conn) + flagship_observations(conn, cfg) + rail_hsr.observations(conn, cfg)
            + rail_official.observations(conn, cfg) + rail_llm.observations(conn) + mospi_transit.rail_observations(conn))


def snapshot(engine, cfg: dict | None = None, *, today: date | None = None, run_id: str | None = None,
             geometry: dict | None = None, log=print) -> dict:
    """Rebuild every rail project from stored documents and record what changed since the last snapshot."""
    from ..costs import emit_cost
    from .base import emit_event
    from . import rail_geo

    cfg = cfg or rc.load_config()
    today = today or datetime.now(IST).date()
    snap_date = today.isoformat()
    stats = {"observations": 0, "projects": 0, "new": 0, "changed": 0, "unchanged": 0, "delisted": 0, "versions": 0,
             "events": 0, "facts": 0, "costs": 0, "quotes_verified": 0, "quotes_unverified": 0}
    with engine.connect() as conn:
        existing = _load_existing(conn)
        obs = collect(conn, cfg)
    stats["observations"] = len(obs)
    clusters = resolve(existing, obs, cfg)
    existing_by_id = {r["id"]: r for r in existing}
    has_baseline = bool(existing)
    used = {r["id"] for r in existing} | {c.rid for c in clusters if c.rid}
    text_cache: dict[str, str] = {}
    rows: dict[str, dict] = {}
    all_facts: list[dict] = []
    with engine.connect() as conn:
        for c in clusters:
            facts = facts_for(c)
            if not facts:
                continue
            row = build_row(c, facts, today)
            rid = c.rid or new_rid(c, row, used)
            c.rid = rid
            for f in facts:
                q = f.get("quote") or ""
                if f.get("quote_verified") is None:  # MoSPI's rows come checked against the report's own rows
                    hay = _doc_text(conn, f.get("doc_id"), text_cache)
                    f["quote_verified"] = rc.quote_in(q[:300], hay) if q and hay else (None if f["source"] == "config" else False)
                stats["quotes_verified" if f["quote_verified"] else "quotes_unverified"] += f["source"] != "config"
                all_facts.append({**f, "project_key": rid})
            rows[rid] = row
    stats["superseded_plans"] = drop_superseded_plans(rows)
    stats["projects"] = len(rows)
    geoms = (geometry if geometry is not None else rail_geo.geometries(engine, rows, cfg, log=log))
    # ---- write
    with engine.begin() as conn:
        _write_facts(conn, all_facts)
    stats["facts"] = len(all_facts)
    from ..registry import _db_row, _write_version
    for rid, row in rows.items():
        with engine.begin() as conn:
            g = geoms.get(rid) or {}
            snap = tracked(row)
            fp = fingerprint(snap)
            prev = existing_by_id.get(rid)
            attrs = _attrs(row, g)
            common = {
                "id": rid, "agency": row["agency"], "native_id": rid.split(":", 1)[1], "layer": rc.LAYER,
                "name": row["name"], "description": None, "length_km": row["length_km"], "lanes": None,
                "lanes_raw": None, "mode_raw": None, "mode_key": None, "scheme": None, "phase": None,
                "piu": row["executing_agency"], "ro": rc.ZONES.get(row["zone"]) if row.get("zone") else None,
                "states": row["states"], "state_source": "source", "nh": None, "nh_old": None,
                "status_raw": row["status_key"], "status_key": row["status_key"], "late_by_days": row["late_by_days"],
                "scheduled_completion_date": row["target_completion"], "appointed_date": None, "loa_date": row["sanction_date"],
                "physical_pct": row["physical_pct"], "financial_pct": None, "cost_inr": row["latest_cost_inr"] or row["sanctioned_cost_inr"],
                "cost_cr": round((row["latest_cost_inr"] or row["sanctioned_cost_inr"]) / 1e7, 2) if (row["latest_cost_inr"] or row["sanctioned_cost_inr"]) else None,
                "cost_basis": "total_project_cost" if (row["latest_cost_inr"] or row["sanctioned_cost_inr"]) else None,
                "districts": row["districts"], "constituencies": [], "field_type": None, "project_type": row["kind"],
                "corridor": None, "contractor": None, "consultants": {}, "status_codes": {},
                "source_updated_at": max([f.get("as_of") or "" for f in all_facts if f["project_key"] == rid] or [""]) or None,
                "dq_flags": [], "attrs": attrs, "fingerprint": fp, "present": True, "last_seen": snap_date,
                "last_snapshot_id": run_id, "updated_at": db.now_iso(),
                "geometry": geo.dumps(g.get("geometry")), "geom_points": g.get("points"), "geom_points_raw": g.get("points_raw"),
                "geom_sha": g.get("sha"), "centroid_lon": (g.get("centroid") or [None, None])[0],
                "centroid_lat": (g.get("centroid") or [None, None])[1], "bbox": g.get("bbox"),
            }
            if prev is None:
                kind = "listed" if has_baseline else "baseline"
                conn.execute(db.registry_projects.insert().values(**_db_row({
                    **common, "public_id": rc.public_id(rid), "version": 1, "first_seen": snap_date})))
                _write_version(conn, rid, 1, kind, snap_date, run_id, snap, [])
                stats["new"] += 1
                stats["versions"] += 1
                if kind == "listed":
                    emit_event(conn, None, **_presence_event(rid, row, "listed", snap_date))
                    stats["events"] += 1
            else:
                old = {k: (prev.get("attrs") or {}).get("tracked", {}).get(k) for k in TRACKED}
                changes = [{"field": k, "old": old.get(k), "new": snap.get(k)} for k in TRACKED
                           if old.get(k) != snap.get(k)] if prev.get("fingerprint") != fp else []
                version = prev.get("version") or 1
                relisted = not prev.get("present", True)
                if changes or relisted:
                    version += 1
                    _write_version(conn, rid, version, "relisted" if relisted else "change", snap_date, run_id, snap, changes)
                    stats["versions"] += 1
                    stats["changed"] += 1
                    for ch in changes:
                        ev = _change_event(rid, row, ch, snap_date) if is_news(ch, row, prev.get("source_updated_at")) else None
                        if ev:
                            emit_event(conn, None, **ev)
                            stats["events"] += 1
                else:
                    stats["unchanged"] += 1
                upd = _db_row({**common, "version": version})
                upd.pop("id", None)
                conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == rid).values(**upd))
            stats["events"] += _source_events(conn, rid, row, [f for f in all_facts if f["project_key"] == rid])
            stats["costs"] += _write_costs(conn, rid, row, [f for f in all_facts if f["project_key"] == rid], emit_cost)
    # projects that no longer resolve (their documents are gone or were re-matched) are delisted, never deleted; one
    # merged into the same work under another id (merge_duplicates) keeps where it went, for the redirect
    merged = {c.rid: c.merged_into for c in clusters if c.rid and c.merged_into and c.merged_into in rows}
    stats["merged"] = 0
    with engine.begin() as conn:
        for rid, prev in existing_by_id.items():
            attrs = prev.get("attrs") or {}
            if rid in rows or (not prev.get("present", True) and attrs.get("merged_into") == merged.get(rid)):
                continue
            if not prev.get("present", True):  # delisted before; now (or no longer) known as a duplicate
                conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == rid).values(
                    attrs=db.dumps({**attrs, "merged_into": merged.get(rid)})))
                continue
            version = (prev.get("version") or 1) + 1
            _write_version(conn, rid, version, "delisted", snap_date, run_id, attrs.get("tracked") or {}, [])
            conn.execute(db.registry_projects.update().where(db.registry_projects.c.id == rid).values(
                present=False, version=version, updated_at=db.now_iso(),
                attrs=db.dumps({**attrs, "merged_into": merged.get(rid)})))
            stats["delisted"] += 1
            stats["merged"] += rid in merged
    with engine.begin() as conn:
        fp_all = fingerprint({rid: tracked(r) for rid, r in sorted(rows.items())})
        last = conn.execute(select(rc.rail_snapshots).order_by(rc.rail_snapshots.c.taken_at.desc()).limit(1)).first()
        conn.execute(rc.rail_snapshots.insert().values(
            id=run_id or ("rail-" + datetime.now().strftime("%Y%m%dT%H%M%S")), snapshot_date=snap_date, taken_at=db.now_iso(),
            fingerprint=fp_all, projects=len(rows), facts=len(all_facts),
            status="unchanged" if last is not None and last.fingerprint == fp_all else "ok", stats=db.dumps(stats)))
    return stats


def _attrs(row: dict, g: dict) -> dict:
    def fref(f):
        if not f:
            return None
        return {"source": f["source"], "url": f.get("url"), "title": f.get("doc_title"), "as_of": f.get("as_of"),
                "quote": f.get("quote"), "quote_verified": f.get("quote_verified"), "value": f.get("value"),
                "scope": f.get("scope")}
    return {"kind": row["kind"], "flagship": row.get("flagship"), "aliases": row.get("aliases") or [],
            "zone": row.get("zone"), "sections": row.get("sections") or [],
            "progress_items": row.get("progress_items") or {}, "states_partly": row.get("states_partly"),
            "commissioned_km": row.get("commissioned_km"), "sanction_date": row.get("sanction_date"),
            "sanction_fy": row.get("sanction_fy"), "budget_fy": row.get("budget_fy"),
            "approving_body": row.get("approving_body"), "sanctioned_cost_inr": row.get("sanctioned_cost_inr"),
            "latest_cost_inr": row.get("latest_cost_inr"), "latest_cost_as_of": row.get("latest_cost_as_of"),
            "expenditure_inr": row.get("expenditure_inr"), "late": row.get("late"),
            "status": fref(row.get("status_fact")), "sanctioned": fref(row.get("sanctioned_fact")),
            "combined": fref(row.get("combined_fact")), "latest_cost": fref(row.get("latest_cost_fact")),
            "target": fref(row.get("target_fact")), "expenditure": fref(row.get("expenditure_fact")),
            "geometry": {k: g.get(k) for k in ("approximate", "method", "source", "licence", "stations", "osm", "note")} if g else None,
            "dpr_agency": row.get("dpr_agency"), "combined_estimate": fref(row.get("combined_estimate")),
            "length_tentative": row.get("length_tentative"), "length": fref(row.get("length_fact")),
            "tracked": tracked(row)}


def _write_facts(conn, facts: list[dict]) -> None:
    now = db.now_iso()
    old = {r.id: r.first_seen_at for r in conn.execute(select(rc.rail_facts.c.id, rc.rail_facts.c.first_seen_at)).fetchall()}
    conn.execute(rc.rail_facts.delete())  # every fact (rule, config, llm) is re-derived from stored documents
    seen = set()
    for f in facts:
        skey = f.get("doc_id") or f.get("url") or f["source"]
        fid = rc.fact_id(f["project_key"], f["field"], f["value"], f"{f['source']}|{skey}|{(f.get('quote') or '')[:80]}")
        if fid in seen:
            continue
        seen.add(fid)
        conn.execute(rc.rail_facts.insert().values(
            id=fid, project_key=f["project_key"], field=f["field"], value=db.dumps(f["value"]), as_of=f.get("as_of"),
            source=f["source"], source_kind="official" if f["source"] in OFFICIAL_SOURCES else (
                "config" if f["source"] == "config" else "news" if f["source"] == "rail_news" else "community"),
            source_url=f.get("url"), source_title=f.get("doc_title"), doc_id=f.get("doc_id"),
            evidence=(f.get("quote") or "")[:1500] or None, quote_verified=f.get("quote_verified"),
            extractor="config" if f["source"] == "config" else f.get("extractor", "rule"), confidence=f["confidence"],
            scope=f.get("scope"), data=db.dumps({**(f.get("data") or {}), "obs_name": f.get("obs_name")}),
            first_seen_at=old.get(fid, now), last_seen_at=now))


def _presence_event(rid: str, row: dict, kind: str, snap_date: str) -> dict:
    from .. import plain
    return {"item_type": "registry", "item_id": rid, "source": rc.SOURCE, "source_url": None, "confidence": 0.9,
            "extractor": "diff", "event_type": f"registry_{kind}", "key": f"{kind}|{snap_date}",
            "stage": STATUS_STAGE.get(row["status_key"], "concept_dpr"), "event_date": snap_date, "date_kind": "reported",
            "title": plain.t(f"rail.hist.{kind}"), "evidence": f"{rid} {kind} on {snap_date}",
            "data": {"observed_on": snap_date, "agency": row["agency"]}}


def is_news(ch: dict, row: dict, known_until: str | None) -> bool:
    """Is a changed value something that happened, or only something read late? Only a value from a source newer than
    every source the project had before (`known_until`) is news: an older answer read today, or a rule that reads a
    stored answer better, changes the record (a version) but is not announced as a change of today."""
    key = {"status_key": "status_as_of", "target_completion": "target_fact", "latest_cost_inr": "latest_cost_fact",
           "sanctioned_cost_inr": "sanctioned_fact", "commissioned_km": "commissioned_as_of"}.get(ch["field"])
    src = row.get(key) if key else None
    as_of = src.get("as_of") if isinstance(src, dict) else src
    return not known_until or bool(as_of and as_of > known_until)


def _change_event(rid: str, row: dict, ch: dict, snap_date: str) -> dict | None:
    from . import rail_plain
    f = ch["field"]
    if f not in EVENT_FIELDS:
        return None
    title = rail_plain.change_text(f, ch["old"], ch["new"])
    base = {"item_type": "registry", "item_id": rid, "source": rc.SOURCE, "source_url": None, "confidence": 0.9,
            "extractor": "diff", "key": f"{f}|{ch['old']}|{ch['new']}|{snap_date}", "title": title,
            "evidence": f"{f}: {ch['old']!r} -> {ch['new']!r}", "data": {**ch, "observed_on": snap_date}}
    if f == "status_key":
        return {**base, "event_type": "registry_status_changed", "stage": STATUS_STAGE.get(ch["new"], "construction"),
                "event_date": snap_date, "date_kind": "reported",
                "data": {**base["data"], "old_status": ch["old"], "new_status": ch["new"]}}
    if f == "target_completion":
        d = {**base["data"]}
        if ch["old"] and ch["new"]:
            d["delta_days"] = days_between(ch["new"], ch["old"])
        return {**base, "event_type": "scheduled_completion_changed", "stage": "completion",
                "event_date": ch["new"] or snap_date, "date_kind": "planned" if ch["new"] else "reported", "data": d}
    if f in ("latest_cost_inr", "sanctioned_cost_inr"):
        d = {**base["data"]}
        if ch["old"] and ch["new"]:
            d.update({"delta_inr": ch["new"] - ch["old"], "pct": round((ch["new"] - ch["old"]) / ch["old"] * 100, 1)})
        return {**base, "event_type": "registry_cost_changed", "stage": "sanction", "event_date": snap_date,
                "date_kind": "reported", "data": d}
    if f == "commissioned_km":
        return {**base, "event_type": "progress_reported", "stage": "construction", "event_date": snap_date,
                "date_kind": "reported"}
    return None


# a status change to one of these stands only while some fact says it: 'sanctioned' / 'being built' read from words about
# a survey is removed with the reading
_SAID_BY = {"under_construction": ("list_status", "commissioned_km", "section"),
            "sanctioned": ("status_hint", "sanction_date", "sanction_fy", "sanctioned_cost_cr", "list_status")}


def _unsaid_status_changes(conn, rid: str, status: str, facts: list[dict]) -> list[str]:
    have = {f["field"] for f in facts}
    out = []
    for r in conn.execute(select(db.events.c.id, db.events.c.data).where(
            db.events.c.item_type == "registry", db.events.c.item_id == rid,
            db.events.c.event_type == "registry_status_changed")).fetchall():
        new = (db.loads(r.data, {}) or {}).get("new_status")
        if new != status and new in _SAID_BY and not have & set(_SAID_BY[new]):
            out.append(r.id)
    return out


# rail_target too (06-Dec-2026): a target read from a report row that is no longer linked to the project (Madurai -
# Tuticorin doubling had the new line's "by May-2024") goes with the row
CORRECTABLE = ("rail_section_commissioned", "rail_reported_taken_up", "rail_reported_completed", "rail_reported_survey",
               "rail_target")


def _source_events(conn, rid: str, row: dict, facts: list[dict]) -> int:
    """Dated events read from the sources themselves (approval, Parliament-reported status and cost over time,
    sections commissioned, flagship milestones). Deterministic ids, so re-runs add nothing new."""
    from . import rail_plain
    from .base import emit_event, event_id
    n = 0
    current: set[str] = set()  # ids of the events of CORRECTABLE types that a current fact gives

    def ev(event_type, key, stage, d, kind, title, f, data=None):
        nonlocal n
        if event_type in CORRECTABLE:
            current.add(event_id("registry", rid, event_type, key))
        state = emit_event(conn, None, item_type="registry", item_id=rid, event_type=event_type, key=key, stage=stage,
                   event_date=d, date_kind=kind, title=title, source=f["source"], source_url=f.get("url"),
                   evidence=f.get("quote"), confidence=f["confidence"] * (1.0 if f.get("quote_verified") else 0.7),
                   extractor="rule", data={**(data or {}), "quote_verified": f.get("quote_verified"),
                                           "source_title": f.get("doc_title")},
                   # one per list: it follows the first list now read; a target's wording follows the code (06-Dec-2026:
                   # 173 pages kept "(the date set at approval)" written by an earlier run)
                   replace=event_type.startswith("rail_reported_") or event_type == "rail_target")
        n += state != "same"

    # MoSPI's approval month only fills a gap: beside an approval another official source dates, it adds no event
    own_sanction = any(x["field"] == "sanction_date" and x["source"] != "mospi_flash" for x in facts)
    for f in facts:
        if f["field"] == "sanction_date" and not (f["source"] == "mospi_flash" and own_sanction):
            body = next((x["value"] for x in facts if x["field"] == "approving_body" and x.get("doc_id") == f.get("doc_id")), None)
            ev("rail_sanctioned", f"sanction|{f['value']}|{f.get('doc_id')}", "sanction", f["value"], "actual",
               rail_plain.t("rail.ev.sanctioned", body=rail_plain.body_label(body)), f)
        elif f["field"] == "target_completion" and isinstance(f["value"], dict):
            ev("rail_target", f"target|{f['value'].get('date')}|{f.get('doc_id')}", "completion", f["value"].get("date"),
               "planned", rail_plain.target_text(f["value"]), f, {"basis": f["value"].get("basis")})
        elif f["field"] == "section" and f["value"].get("status") == "commissioned":
            ev("rail_section_commissioned", f"section|{rc.name_key(f['value']['name'])}|{f.get('as_of')}", "completion",
               f.get("as_of"), "reported", rail_plain.t("rail.ev.section_commissioned", section=f["value"]["name"],
                                                        km=rail_plain.fmt_km(f["value"].get("km")) or "?"), f)
        elif f["field"] == "milestone":
            ev("rail_milestone", f"milestone|{hashlib.sha256(f['value']['title'].encode()).hexdigest()[:12]}", "construction",
               f.get("as_of"), "reported", f["value"]["title"][:240], f)
    # Parliament-reported cost over time: first figure, then every change (MoSPI's revised cost too, when kept)
    rep = sorted((f for f in report_costs_kept(facts) if f["field"] == "reported_cost_cr" and f["source"] in OFFICIAL_SOURCES and f.get("as_of")
                  and (f["value"] or 0) > 0),
                 key=lambda f: f["as_of"])
    prev = None
    for f in rep:
        if prev is None or abs(f["value"] - prev["value"]) > 0.5:
            title = (rail_plain.t("rail.ev.cost_reported", cost=rail_plain.fmt_cr(f["value"]), source=rail_plain.source_label(f["source"]))
                     if prev is None else rail_plain.t("rail.ev.cost_changed", old=rail_plain.fmt_cr(prev["value"]),
                                                       new=rail_plain.fmt_cr(f["value"]),
                                                       pct=f"{(f['value'] - prev['value']) / prev['value'] * 100:+.1f}"))
            ev("rail_cost_reported", f"cost|{f['value']}|{f['as_of']}", "sanction", f["as_of"], "reported", title, f,
               {"cost_cr": f["value"], "previous_cr": prev["value"] if prev else None})
            prev = f
    # length reported open over time: the first figure, then every change
    opened = sorted((f for f in facts if f["field"] == "commissioned_km" and f["source"] in OFFICIAL_SOURCES and f.get("as_of")
                     and (f["value"] or {}).get("done")), key=lambda f: (f["as_of"], f["value"]["done"]))
    prev_km = None
    for f in opened:
        done, total = f["value"]["done"], f["value"].get("total") or row.get("length_km")
        if prev_km is not None and abs(done - prev_km) <= 0.5:
            continue
        title = (rail_plain.t("rail.ev.open_km", done=rail_plain.fmt_km(done), total=rail_plain.fmt_km(total),
                              source=rail_plain.source_label(f["source"])) if total and done <= total else
                 rail_plain.t("rail.ev.open_km_no_total", done=rail_plain.fmt_km(done), source=rail_plain.source_label(f["source"])))
        ev("rail_open_km_reported", f"openkm|{done}|{f['as_of']}", "completion" if total and done >= total - 0.5 else "construction",
           f["as_of"], "reported", title, f, {"field": "commissioned_km", "old": prev_km, "new": done})
        prev_km = done
    # Parliament list status: the first time each list is seen
    for status in ("taken_up", "completed"):
        fs = sorted((f for f in facts if f["field"] == "list_status" and f["value"] == status and f.get("as_of")),
                    key=lambda f: f["as_of"])
        if fs:
            f = fs[0]
            ev(f"rail_reported_{status}", f"list|{status}", "completion" if status == "completed" else "construction",
               f["as_of"], "reported", rail_plain.t(f"rail.ev.list_{status}", source=rail_plain.source_label(f["source"])), f)
    # a list of surveys says that a survey was sanctioned or taken up, not the work. The quote is the project's own row;
    # the heading that makes it a list of surveys is the survey fact's quote
    fs = sorted((f for f in facts if f["field"] == "ms" and f["value"].get("step") == "survey" and f.get("as_of")
                 and (f.get("data") or {}).get("cue") == "list"), key=lambda f: f["as_of"])
    if fs:
        f = fs[0]
        row_f = next((x for x in facts if x["field"] == "name" and x.get("doc_id") == f.get("doc_id")
                      and x.get("quote") == f["data"].get("row")), f)
        ev("rail_reported_survey", "list|survey", "concept_dpr", f["as_of"], "reported",
           rail_plain.t("rail.ev.list_survey", source=rail_plain.source_label(f["source"])),
           {**f, "quote": row_f.get("quote"), "quote_verified": row_f.get("quote_verified")}, {"list_heading": f.get("quote")})
    # such an event stands only while a fact still gives it: a 'section commissioned' read from progress wording ('94 %
    # excavation completed'), or 'taken up' read from a list of surveys, is removed once the reading is corrected
    stale = [r.id for r in conn.execute(select(db.events.c.id).where(
        db.events.c.item_type == "registry", db.events.c.item_id == rid,
        db.events.c.event_type.in_(CORRECTABLE))).fetchall() if r.id not in current]
    if not row.get("flagship"):  # a high-speed or freight corridor's status is read from milestone facts (rail_hsr)
        stale += _unsaid_status_changes(conn, rid, row["status_key"], facts)
    if row["status_key"] in ("announced", "survey", "dpr", "not_published"):
        # 'first found' carries the stage of the status it was found with: corrected with it
        conn.execute(db.events.update().where(
            db.events.c.item_type == "registry", db.events.c.item_id == rid, db.events.c.event_type == "registry_listed",
            db.events.c.stage != STATUS_STAGE[row["status_key"]]).values(stage=STATUS_STAGE[row["status_key"]]))
    if stale:
        conn.execute(db.events.delete().where(db.events.c.id.in_(stale)))
        n += len(stale)
    return n


def _write_costs(conn, rid: str, row: dict, facts: list[dict], emit_cost) -> int:
    n = 0
    for f in facts:
        fld = f["field"]
        if fld not in ("sanctioned_cost_cr", "reported_cost_cr", "revised_cost_cr", "original_cost_cr",
                       "completion_cost_cr", "combined_sanctioned_cost_cr", "combined_reported_cost_cr"):
            continue
        combined = fld in ("combined_sanctioned_cost_cr", "combined_reported_cost_cr")
        cr = f["value"]["cost_cr"] if combined else f["value"]
        if cr is None:
            continue
        kind = {"sanctioned_cost_cr": "sanctioned", "combined_sanctioned_cost_cr": "sanctioned",
                "revised_cost_cr": "revised", "original_cost_cr": "sanctioned", "completion_cost_cr": "anticipated",
                "reported_cost_cr": "unspecified", "combined_reported_cost_cr": "unspecified"}[fld]
        if f["source"] == "mospi_flash" and fld == "reported_cost_cr":
            kind = "revised"  # the report's "Revised Cost" column (a reported figure, so its changes are events too)
        emit_cost(conn, None, item_type="registry", item_id=rid,
                  key=f"rail|{fld}|{cr}|{f.get('as_of')}|{f.get('doc_id') or f.get('url')}", cost_kind=kind,
                  amount_inr=_inr(cr), basis="total_project_cost", as_of_date=f.get("as_of"), source=f["source"],
                  source_url=f.get("url"), evidence=f.get("quote"), confidence=f["confidence"] * (1.0 if f.get("quote_verified") else 0.7),
                  extractor="rule", raw_text=f"{cr} crore",
                  scope_km=(f["value"].get("km") if combined else row.get("length_km")),
                  scope_note=(None if not combined else
                              f"combined figure for {f['value']['corridors']}; the cost of one corridor alone is not published"
                              if f["value"].get("corridors") else
                              f"combined figure for {f['value'].get('n_projects')} projects approved together"),
                  data={"field": fld, "header": (f.get("data") or {}).get("header"), "list": (f.get("data") or {}).get("list"),
                        "quote_verified": f.get("quote_verified"), "source_title": f.get("doc_title"),
                        "combined": combined, "registry_id": rid})
        n += 1
    return n
