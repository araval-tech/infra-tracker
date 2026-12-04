"""State-highway tenders: link the tenders already in our tenders table (CPPP and the state GePNIC portals) to state
highway rows. Own module and own table (sh_tender_links); tender_link.py / tender_class.py are not used or changed.

A tender is a candidate when its title names a state highway ("SH-52", "State Highway No. 4", "राज्य मार्ग 12") as the
road the work is on. A state highway the title names only as a landmark ("… near SH-14", "junction with SH-1",
"… to Junc with Jind Safidon road SH-14") does not count, and "SH1) …" sub-headings are not SH numbers.
The tender's state is its portal's (config/portals.toml); CPPP tenders have no state and are linked only when their
organisation names the row's agency.

Score per (tender, row) in the same state:
  0.5  the tender and the row name the same SH number
  0.3  a place: the row's division / constituency / district or a place in its name is in the tender's title or
       location (word match, >= 4 letters)
  0.2  chainage: the tender's km range overlaps the row's (both must state one)
  0.85 the tender's organisation is the row's agency and the titles share >= 60 % of their significant words
accepted >= 0.8, review 0.5–0.8 (an SH number alone is never enough to accept). A tender links only inside the row's own
period: from 3 years before its approval / award / start to 1 year after it was completed or terminated (a 2026
resurfacing tender on a road a 2015 package rebuilt is later work on the road, not that package's tender).
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from collections import Counter, defaultdict

from sqlalchemy import select

from .. import config, db
from . import sh_common as hc

ACCEPT = 0.8
REVIEW = 0.5
_LANDMARK = re.compile(r"(?i)(?:near|junc\w*|jn\.?|with|crossing|connect\w*|joining|meet\w*|upto|up\s+to|till|ending|from)"
                       r"\s+(?:the\s+)?(?:[\w-]+\s+){0,5}?(?:S\.?\s?H\.?|state\s+highway)\s*[-–.:]?\s*(?:no\.?\s*)?\d")
_NH = re.compile(r"\bN\.?\s?H\.?\s*[-–]?\s*\d", re.I)
# "from <place> SH 81 to <place> SH 84", "between X NH 209 and Y SH 84": end points of another road
_BETWEEN = re.compile(r"(?i)\b(?:from|between)\s+[\w .-]{2,40}?\s(?:S\.?\s?H|N\.?\s?H)\s*-?\s*\d{1,3}[A-Z]?\s+(?:to|and)\s+[\w .-]{2,40}?"
                      r"\s(?:S\.?\s?H|N\.?\s?H)\s*-?\s*\d{1,3}[A-Z]?")
WINDOW_BEFORE_DAYS = 3 * 365  # a project's tenders: from 3 years before its approval / start …
WINDOW_AFTER_DAYS = 365  # … to 1 year after it finished or was terminated (later work on the road is not its tender)
_KM = re.compile(r"(?i)\b(?:km|ch(?:ainage)?|rd)\.?\s*(\d{1,3}(?:[.+/]\d{1,3})?)\s*(?:km\s*)?(?:to|-|–)\s*(?:km|ch\.?)?\s*(\d{1,3}(?:[.+/]\d{1,3})?)")
_STOP = set("the of and for in at on to from road work works construction improvement widening strengthening "
            "upgradation repair maintenance providing laying with under km district division state highway sh".split())


def portal_states() -> dict[str, str]:
    """{portal key: state} of config/portals.toml and of the state departments' own tender pages
    (config/state_tender_pages.toml)."""
    from .state_tender_pages import site_states
    with open(config.REPO_ROOT / "config" / "portals.toml", "rb") as fh:
        out = {p["key"]: p.get("state") or "" for p in tomllib.load(fh).get("portal", [])}
    return {**site_states(), **out}


# central tenders (CPPP / eprocure: MoRTH's CRIF works on state highways, NHAI) carry no portal state: read it from the
# MoRTH / NHAI regional office in the organisation chain, the CRIF job code, or a state name in the title
_RO_STATE = {"bangalor": "Karnataka", "bengalur": "Karnataka", "thiruvanantha": "Kerala", "trivandrum": "Kerala",
             "chennai": "Tamil Nadu", "hyderabad": "Telangana", "vijayawada": "Andhra Pradesh", "mumbai": "Maharashtra",
             "pune": "Maharashtra", "nagpur": "Maharashtra", "gandhinagar": "Gujarat", "ahmedabad": "Gujarat", "jaipur": "Rajasthan",
             "bhopal": "Madhya Pradesh", "lucknow": "Uttar Pradesh", "patna": "Bihar", "ranchi": "Jharkhand", "kolkata": "West Bengal",
             "bhubaneswar": "Odisha", "raipur": "Chhattisgarh", "chandigarh": "Punjab", "shimla": "Himachal Pradesh",
             "dehradun": "Uttarakhand", "guwahati": "Assam", "jammu": "Jammu and Kashmir", "srinagar": "Jammu and Kashmir"}
_CRIF = {"KNT": "Karnataka", "KAR": "Karnataka", "KL": "Kerala", "KER": "Kerala", "TN": "Tamil Nadu", "AP": "Andhra Pradesh",
         "TS": "Telangana", "MH": "Maharashtra", "GJ": "Gujarat", "RJ": "Rajasthan", "MP": "Madhya Pradesh", "UP": "Uttar Pradesh",
         "BR": "Bihar", "JH": "Jharkhand", "WB": "West Bengal", "OD": "Odisha", "OR": "Odisha", "CG": "Chhattisgarh",
         "PB": "Punjab", "HR": "Haryana", "HP": "Himachal Pradesh", "UK": "Uttarakhand", "AS": "Assam"}
_STATES = ("Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana",
           "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya",
           "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura",
           "Uttar Pradesh", "Uttarakhand", "West Bengal")


def central_state(title: str, org_chain: str) -> str:
    m = re.search(r"\bRO[\s-]+([A-Za-z]+)", org_chain or "")
    if m:
        for k, v in _RO_STATE.items():
            if m.group(1).lower().startswith(k[:6]):
                return v
    m = re.search(r"CRIF[\s-]*([A-Z]{2,3})\b", title or "")
    if m and m.group(1) in _CRIF:
        return _CRIF[m.group(1)]
    hits = [s for s in _STATES if re.search(rf"\b{s}\b", title or "", re.I)]
    return hits[0] if len(hits) == 1 else ""


def tender_sh(title: str) -> list[str]:
    """SH numbers a tender title names as the road it works on (landmark mentions dropped when an NH is the subject)."""
    nums = hc.sh_numbers(title)
    if not nums:
        return []
    t = title or ""
    # an SH the title names only as a landmark ("road connecting SH-84 to …", "from Udigala SH 81 to Aldooru Gate SH 84",
    # "… near SH-14"): dropped unless the same SH is also named as the road worked on
    lm_spans = [(m.start(), m.end() + 8) for m in _LANDMARK.finditer(t)] + \
               [(m.start(), m.end()) for m in _BETWEEN.finditer(t)]
    worked = set()
    for m in hc._SH.finditer(t):
        n = (m.group(1) or m.group(2) or m.group(3) or "").upper().lstrip("0")
        if not any(a <= m.start() < b for a, b in lm_spans):
            worked.add(n)
    return [n for n in nums if n in worked]


def km_range(text: str) -> tuple[float, float] | None:
    m = _KM.search(text or "")
    if not m:
        return None
    def f(x):
        x = x.replace("/", ".").replace("+", ".")
        try:
            return float(x)
        except ValueError:
            return None
    a, b = f(m.group(1)), f(m.group(2))
    if a is None or b is None or b <= a or b - a > 500:
        return None
    return a, b


def in_window(pub: str | None, start: str | None, end: str | None) -> bool:
    """A tender belongs to a project only inside the project's own period (see WINDOW_*); no dates: no limit."""
    from datetime import date, timedelta
    from .sh_registry import _end_of
    from ..dates import to_date
    p = to_date(pub)
    if p is None:
        return True
    p = date(p.year, p.month, p.day)
    s, e = to_date(start), _end_of(end)
    if s is not None and p < date(s.year, s.month, s.day) - timedelta(days=WINDOW_BEFORE_DAYS):
        return False
    if e is not None and p > e + timedelta(days=WINDOW_AFTER_DAYS):
        return False
    return True


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", (text or "").lower()) if w not in _STOP}


def _rows(engine, layer: str) -> list[dict]:
    from ..registry import _row_out
    with engine.connect() as conn:
        rs = conn.execute(select(db.registry_projects).where(db.registry_projects.c.layer == layer,
                                                             db.registry_projects.c.present.is_(True))).fetchall()
    out = []
    for r in rs:
        d = _row_out(r._mapping)
        a = d.get("attrs") or {}
        if a.get("kind") == "programme" or a.get("from_tender"):
            continue  # a record made from a tender carries its own tender(s); nothing else is linked to it
        name = " ".join(filter(None, [d.get("package_name"), d.get("name")]))
        places = {w for w in words(" ".join(filter(None, [a.get("division"), a.get("constituency"), *(d.get("districts") or [])]))) | (
            words(" ".join(_place_words(name))))}
        tr = a.get("tracked") or {}
        start = min(filter(None, [tr.get("approved_date"), tr.get("award_date"), tr.get("work_start")]), default=None)
        end = a.get("actual_completion") or a.get("terminated_date")
        out.append({"id": d["id"], "public_id": d["public_id"], "agency": d["agency"], "states": d.get("states") or [],
                    "sh": [s.upper() for s in a.get("sh_numbers") or []], "places": places, "words": words(name),
                    "km": km_range(name), "name": name, "start": start, "end": end})
    return out


def _place_words(name: str) -> list[str]:
    from .sh_geo import route_places
    return route_places(name)


def link(engine, layer: str = hc.SH, cfg: dict | None = None, log=print) -> dict:
    cfg = cfg or hc.load_config(layer)
    ags = hc.agencies(cfg)
    rows = _rows(engine, layer)
    by_state: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        for s in r["states"]:
            by_state[s].append(r)
    pstate = portal_states()
    org_pat = {k: re.compile(re.escape(a["name"].split("(")[0].strip()[:40]) + r"|\b" + re.escape(k) + r"\b", re.I)
               for k, a in ags.items()}
    stats = Counter()
    links = []
    with engine.connect() as conn:
        ts = conn.execute(select(db.tenders.c.tender_id, db.tenders.c.title, db.tenders.c.org, db.tenders.c.org_chain,
                                 db.tenders.c.detail, db.tenders.c.published_at, db.tenders.c.first_seen_at)).fetchall()
    for t in ts:
        title = t.title or ""
        nums = tender_sh(title)
        key = t.tender_id.split(":", 1)[0] if ":" in t.tender_id else "cppp"
        state = pstate.get(key, "") or central_state(title, t.org_chain or "")
        det = db.loads(t.detail, {}) or {}
        org = " ".join(filter(None, [t.org, t.org_chain]))
        if nums:
            stats["sh_tenders"] += 1
            stats[f"sh_state:{state or 'central'}"] += 1
        cands = by_state.get(state, []) if state else [r for r in rows if org_pat.get(r["agency"]) and org_pat[r["agency"]].search(org)]
        if not cands:
            continue
        tw = words(title + " " + (det.get("location") or ""))
        tkm = km_range(title)
        pub = (t.published_at or t.first_seen_at or "")[:10]
        for r in cands:
            if not in_window(pub, r["start"], r["end"]):
                stats["pairs_outside_period"] += 1
                continue
            score, reasons = 0.0, []
            shared = sorted(set(nums) & set(r["sh"]))
            if shared:
                score += 0.5
                reasons.append(f"SH-{', SH-'.join(shared)}")
                hit = sorted(r["places"] & tw)
                if hit:
                    score += 0.3
                    reasons.append("place: " + ", ".join(hit[:3]))
                if tkm and r["km"] and tkm[0] < r["km"][1] and r["km"][0] < tkm[1]:
                    score += 0.2
                    reasons.append(f"km {tkm[0]}–{tkm[1]} overlaps")
            same_org = bool(org_pat.get(r["agency"]) and org_pat[r["agency"]].search(org))
            if same_org and r["words"]:
                jac = len(r["words"] & tw) / max(1, len(r["words"] | words(title)))
                if jac >= 0.6:
                    score = max(score, 0.85)
                    reasons.append(f"same agency, titles share {round(jac * 100)}% of words")
            if score < REVIEW:
                continue
            status = "accepted" if score >= ACCEPT else "review"
            links.append({"id": hashlib.sha256(f"{layer}|{r['id']}|{t.tender_id}".encode()).hexdigest()[:32],
                          "layer": layer, "registry_id": r["id"], "tender_id": t.tender_id, "score": round(score, 2),
                          "status": status, "reasons": json.dumps(reasons), "sh_numbers": json.dumps(shared),
                          "updated_at": db.now_iso()})
            stats[status] += 1
    with engine.begin() as conn:
        conn.execute(hc.sh_tender_links.delete().where(hc.sh_tender_links.c.layer == layer))
        for ln in links:
            conn.execute(hc.sh_tender_links.insert().values(**ln))
    stats["rows"] = len(rows)
    out = {k: v for k, v in stats.items() if not k.startswith("sh_state:")}
    out["sh_tenders_by_state"] = {k.split(":", 1)[1]: v for k, v in stats.most_common() if k.startswith("sh_state:")}
    out["linked_rows"] = len({ln["registry_id"] for ln in links if ln["status"] == "accepted"})
    log(f"[{layer}/tenders] {out}")
    return out


def links_for(conn, layer: str) -> dict[str, list[dict]]:
    """registry id -> accepted / review links with the tender's title, dates and portal."""
    out: dict[str, list[dict]] = defaultdict(list)
    q = select(hc.sh_tender_links, db.tenders.c.title, db.tenders.c.published_at, db.tenders.c.closing_at,
               db.tenders.c.status.label("tender_status"), db.tenders.c.org).select_from(
        hc.sh_tender_links.join(db.tenders, db.tenders.c.tender_id == hc.sh_tender_links.c.tender_id)).where(
        hc.sh_tender_links.c.layer == layer)
    for r in conn.execute(q).mappings().all():
        out[r["registry_id"]].append({"tender_id": r["tender_id"], "title": r["title"], "org": r["org"],
                                      "published_at": r["published_at"], "closing_at": r["closing_at"],
                                      "tender_status": r["tender_status"], "score": r["score"], "status": r["status"],
                                      "reasons": json.loads(r["reasons"] or "[]")})
    return out
