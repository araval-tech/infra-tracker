"""Work records made from tenders (layers `state_highway`, `city_road`): a road we know only from its tender notice.

Most states publish no list of their state-highway or city works, but their tenders are in our tenders table. Two
decisions (docs/research/state-highways.md, city-roads.md "Needs a decision", taken 2026-11-26):

  state_highway   a tender whose title names a state highway as the road worked on (sh_tenders.tender_sh: "SH-158",
                  "State Highway No. 21"; landmark mentions dropped), in the states of settings.tender_work_states
                  (Uttar Pradesh: the state PWD's tenders; Karnataka: MoRTH RO Bengaluru's CRIF works)
  city_road       a works tender of a municipal body (municipal corporation / council, nagar nigam / palika,
                  development authority, smart-city company, urban planning authority) for a road, bridge, flyover,
                  elevated road, underpass or ROB, with a published tender value of settings.major_min_cost_cr
                  (₹25 crore) or more

What such a record says, and no more:
  it comes from a tender   attrs.from_tender = true, kind "work", stage "tender"; status_key stays "not_published"
                           (no agency has published a status) and attrs.tender_status says what the tender shows:
                           tender_out (live, bids not yet due) | bids_closed (bid date passed or no longer listed;
                           the result is not published on the portal's open pages) | awarded (only when an award is
                           held for the tender: none today)
  name                     the tender's own title (private people's names withheld, title_mask), never rewritten
  cost                     the tender value the notice publishes (₹, basis "tender_value": an estimate put to
                           tender, not a contract amount); none when the notice gives none
  length                   only from a chainage the title prints ("Chainage 69.050 to 85.000", "km 12 to 18")
  no contractor            tender results are not read (captcha-gated)

One work per road stretch: tenders of one state with the same SH number(s) and the same chainage, or the same title
(a re-tender), are one work with several tenders. A stretch that an agency's own record already covers is not
created again (same state, a shared SH number and an overlapping chainage or two shared place words; for city roads
the same city and two shared place words): the tender stays a linked tender of that record (sh_tenders.link).
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import date

from sqlalchemy import select

from .. import db
from ..title_mask import mask
from . import sh_common as hc
from . import sh_tenders as st

DEFAULT_STATES = ("Uttar Pradesh", "Karnataka")
_MUNICIPAL = re.compile(r"(?i)municipal|nagar\s+(?:nigam|palika|parishad|panchayat)|mahanagar\s*palika|"
                        r"\bdevelopment\s+authority|smart\s+city|improvement\s+trust|urban\s+planning|"
                        r"urban\s+development\s+authority|cantonment\s+board")
_NOT_MUNICIPAL = re.compile(r"(?i)rural\s+road|rural\s+development|tourism|power|water\s+(?:supply|resources)|"
                            r"irrigation|jal\s+nigam|electric|housing\s+board")
_ROAD_WORK = re.compile(r"(?i)\b(?:roads?|flyovers?|fly\s+overs?|elevated|underpass|under\s+pass|bridges?|r\.?o\.?b|"
                        r"r\.?u\.?b|grade\s+separator|[2468]\s*-?\s*lan(?:e|ing)|six\s*-?\s*lan|four\s*-?\s*lan|"
                        r"chaudikaran|chaudaikaran|sadak|marg)\b")
_NOT_ROAD = re.compile(r"(?i)flood|pumping\s+station|embankment|drainage\s+work\s+for|commercial\s+project|parking|"
                       r"traffic\s+manage|system\s+integrator|street\s*light|request\s+for\s+proposal|consultan|"
                       r"sewer(?:age)?\s+(?:network|treatment)|water\s+supply\s+(?:scheme|project)|building\b")
_STATE_CODE = {"Uttar Pradesh": "up", "Karnataka": "ka", "Rajasthan": "rj", "Uttarakhand": "uk", "Odisha": "od",
               "Madhya Pradesh": "mp", "Kerala": "kl", "Tamil Nadu": "tn", "Punjab": "pb", "Haryana": "hr",
               "Jharkhand": "jh", "Andhra Pradesh": "ap", "Delhi": "dl", "Goa": "ga", "Tripura": "tr",
               "Jammu and Kashmir": "jk", "Gujarat": "gj", "Maharashtra": "mh", "Bihar": "br", "Telangana": "ts",
               "West Bengal": "wb", "Assam": "as", "Himachal Pradesh": "hp", "Chhattisgarh": "cg"}
_CITY = re.compile(r"(?i)^(?:new\s+)?([A-Za-z][A-Za-z .]+?)\s+(?:industrial\s+)?(?:municipal|nagar|development|smart|"
                   r"urban|improvement|cantonment)")


def agency_key(org: str) -> str:
    """A short stable key for a tendering body ("Lucknow Development Authority" -> "LDA-LUCKNOW" is not needed: the
    key is only an id prefix): the initials of its name, upper case, at most 12 letters."""
    words = [w for w in re.findall(r"[A-Za-z]+", org or "") if w.lower() not in ("of", "and", "the", "for", "in")]
    return ("".join(w[0] for w in words)[:12] or "ORG").upper()


def is_municipal(org: str | None, chain: str | None) -> bool:
    first = (chain or "").split("||")[0]
    text = f"{org or ''} {first}"
    return bool(_MUNICIPAL.search(text)) and not _NOT_MUNICIPAL.search(text)


def city_of(org: str | None, district: str | None) -> str | None:
    """The city a municipal body belongs to, from its own name ("Lucknow Development Authority" -> Lucknow)."""
    o = (org or "").strip()
    if re.search(r"(?i)new\s+ok(?:h)?la|noida", o):
        return "Greater Noida" if re.search(r"(?i)greater", o) else "Noida"
    m = _CITY.match(o)
    if m and not re.search(r"(?i)state|directorate|tripura|madhya|uttar|imagine", m.group(1)):
        return m.group(1).strip().title()
    m = re.search(r"(?i)\b(panaji|jammu|srinagar)\b", o)
    return m.group(1).title() if m else (district.title() if district else None)


MAX_STRETCH_KM = 120


def clean_km(title: str) -> tuple[float, float] | None:
    """The chainage a title prints, only when it reads without doubt: "Chainage 69.050 to 85.000", "km 12 to 18".
    Not when the number runs on ("Ch 38 to 46350"), when the pair is itself one chainage written with a hyphen
    ("Ch 41-330 to 48-000"), or when the stretch would be longer than MAX_STRETCH_KM: no length is better than a
    wrong one."""
    m = st._KM.search(title or "")
    km = st.km_range(title)
    if not m or not km:
        return None
    rest = (title or "")[m.end():]
    if re.match(r"\d|[-+/.]\d|\s*(?:to|-|–)\s*\d", rest, re.I) or km[1] - km[0] > MAX_STRETCH_KM:
        return None
    return km


# "from Km. 37.50 to Km. 48.50", "Ch-0.00 to 5.00", "KM 166.130 se 184.417": only chainages written with a decimal point
_SPAN = re.compile(r"(?i)\b(?:from|km|ch(?:ainage)?)[\s.:-]*(?:(?:km|ch(?:ainage)?)[\s.:-]*)?(\d{1,3}\.\d{1,3})(?![\d.+/])\s*"
                   r"(?:km\s*)?(?:\([^)]{1,30}\)\s*)?(?:to|se)\s*(?:(?:km|ch(?:ainage)?)[\s.:-]*){0,2}(\d{1,3}\.\d{1,3})(?![\d+/]|\.\d)")
_PRINTED_KM = re.compile(r"(?i)\blength\s*[-:=]?\s*(\d{1,3}(?:\.\d{1,3})?)\s*km\b")
_SELECTED = re.compile(r"(?i)\bselected\s+(?:reach|stretch)")


# every place a title could be printing a stretch, however it is written: when there are more of these than stretches
# read, part of the work would be left out of the length
_ANY_PAIR = re.compile(r"(?i)\d\s*(?:km\.?\s*)?(?:\([^)]{1,30}\)\s*)?(?:to|se)\s*(?:(?:km|ch(?:ainage)?)[\s.:-]*){0,2}\d"
                       r"|\d\.\d+\s*[-–]\s*\d+\.\d")


def title_length(title: str) -> tuple[float | None, list[tuple[float, float]], str | None]:
    """(km, stretches, basis) for a tender title: the length it prints, else the sum of every chainage pair in it.
    The stretches of a title that prints several are added up (the first alone is not the work's length); no length
    when one of them cannot be read or two overlap ("km 32 to 42 ... working chainage km 32 to 38"). A pair only the
    wider pattern reads counts when it is not "in selected reaches"."""
    title = title or ""
    km = clean_km(title)
    spans = [(float(m.group(1)), float(m.group(2))) for m in _SPAN.finditer(title)]
    if km and len(spans) < 2:
        spans = [km]
    elif not km and _SELECTED.search(title):
        spans = []
    pairs = len(_ANY_PAIR.findall(title))
    # a pair without a decimal point or with a hyphen ("km 12-18") is read by clean_km alone
    readable = all(0 < b - a <= MAX_STRETCH_KM for a, b in spans) and pairs <= max(len(spans), 1) and \
        not any(x[0] < y[1] and y[0] < x[1] for i, x in enumerate(spans) for y in spans[i + 1:])
    printed = _PRINTED_KM.findall(title)
    if len(printed) == 1 and float(printed[0]) > 0:
        return float(printed[0]), spans if readable else [], "length in the tender title"
    if not spans or not readable:
        return None, [], None
    return round(sum(b - a for a, b in spans), 3), spans, "chainage in the tender title"


def tender_value_cr(detail: dict | None) -> float | None:
    v = (detail or {}).get("tender_value")
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return round(v / 1e7, 2) if v > 0 else None


def tender_status(t: dict, today: date) -> str:
    """tender_out while the tender is open on the run date (tender_status.is_open: closing date not passed; none:
    published in the last 90 days), else bids_closed."""
    from ..tender_status import is_open
    return "tender_out" if is_open(t.get("status"), t.get("closing_at"), t.get("published_at"), today) else "bids_closed"


def _norm_title(title: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).split())


def _tenders(conn) -> list[dict]:
    tm = db.metadata.tables.get("tender_meta")
    cols = [db.tenders.c.tender_id, db.tenders.c.source, db.tenders.c.org, db.tenders.c.org_chain, db.tenders.c.title,
            db.tenders.c.published_at, db.tenders.c.closing_at, db.tenders.c.status, db.tenders.c.detail]
    meta = {}
    if tm is not None:
        meta = {r.tender_id: dict(r._mapping) for r in conn.execute(select(tm))}
    out = []
    for r in conn.execute(select(*cols)).mappings():
        d = dict(r)
        d["detail"] = db.loads(d["detail"], None) if isinstance(d["detail"], str) else d["detail"]
        d["meta"] = meta.get(d["tender_id"], {})
        out.append(d)
    return out


def _state(t: dict, portal_state: dict) -> str:
    m = t.get("meta") or {}
    return m.get("state") or portal_state.get(m.get("portal") or "", "") or st.central_state(t.get("title") or "",
                                                                                              t.get("org_chain") or "")


def candidates(tenders: list[dict], layer: str, settings: dict, today: date) -> list[dict]:
    """The works the tenders of a layer describe, one per stretch, each with its tenders (newest first)."""
    portal_state = st.portal_states()
    min_cr = float(settings.get("major_min_cost_cr", 25))
    states = set(settings.get("tender_work_states", DEFAULT_STATES))
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for t in tenders:
        title = mask(t.get("title") or "")
        m = t.get("meta") or {}
        if not title or m.get("kind") == "consultancy":
            continue
        state = _state(t, portal_state)
        value = tender_value_cr(t.get("detail"))
        rec = {**t, "title": title, "state": state, "value_cr": value}
        if layer == hc.SH:
            nums = st.tender_sh(title)
            if not nums or state not in states:
                continue
            km = clean_km(title)
            rec["sh_numbers"], rec["km"] = nums, km
            key = (state, tuple(nums), ("km", km) if km else ("title", _norm_title(title)))
        else:
            if not is_municipal(t.get("org"), t.get("org_chain")) or m.get("kind") != "works":
                continue
            if value is None or value < min_cr or st.tender_sh(title):
                continue
            if not _ROAD_WORK.search(title) or _NOT_ROAD.search(title):
                continue
            rec["city"] = city_of(t.get("org"), m.get("district"))
            key = (state, rec["city"], _norm_title(re.sub(r"(?i)\bconstructio\b", "construction", title))[:60])
        groups[key].append(rec)
    out = []
    for key, ts in groups.items():
        # the tender still open comes first (a road is "tender out" while any of its tenders is), then the newest
        ts.sort(key=lambda t: (tender_status(t, today) == "tender_out", t.get("published_at") or "", t["tender_id"]),
                reverse=True)
        head = ts[0]
        state = key[0]
        org = head.get("org") or (head.get("org_chain") or "").split("||")[0] or "tendering body not stated"
        code = _STATE_CODE.get(state, hc.slug(state, 2).replace("-", "")[:4] or "xx")
        if layer == hc.SH:
            km = head.get("km")
            tail = f"km-{km[0]:g}-{km[1]:g}".replace(".", "p") if km else hc.slug(head["title"], 7)
            native = f"{code}-sh-{'-'.join(n.lower() for n in head['sh_numbers'])}-{tail}"
        else:
            native = f"{code}-{hc.slug(head.get('city') or 'city', 2)}-{hc.slug(head['title'], 7)}"
        values = [t["value_cr"] for t in ts if t["value_cr"]]
        districts = [d for d in dict.fromkeys((t.get("meta") or {}).get("district") for t in ts) if d]
        status = tender_status(head, today)
        length, spans, basis = title_length(head["title"]) if layer == hc.SH else (None, [], None)
        out.append({
            "rid": hc.registry_id("tw", native[:110]), "layer": layer, "name": head["title"][:240], "state": state,
            "districts": [d.title() if d.isupper() else d for d in districts][:3], "org": org, "city": head.get("city"),
            "sh_numbers": head.get("sh_numbers") or [], "km": spans[0] if len(spans) == 1 else None,
            "spans": spans or ([head["km"]] if head.get("km") else []),
            "length_km": length, "length_basis": basis,
            "value_cr": values[0] if values else None, "tender_status": status,
            "published": min((t.get("published_at") or "9999")[:10] for t in ts) if any(t.get("published_at") for t in ts) else None,
            "closing": (head.get("closing_at") or "")[:10] or None,
            "tenders": [{"tender_id": t["tender_id"], "title": t["title"], "org": t.get("org"),
                         "portal": (t.get("meta") or {}).get("portal") or t.get("source"),
                         "published_at": (t.get("published_at") or "")[:10] or None,
                         "closing_at": (t.get("closing_at") or "")[:10] or None,
                         "tender_status": tender_status(t, today), "value_cr": t["value_cr"]} for t in ts],
        })
    out.sort(key=lambda w: w["rid"])
    seen: dict[str, int] = {}
    for w in out:  # two stretches whose ids collide after slugging: numbered, in a stable order
        seen[w["rid"]] = seen.get(w["rid"], 0) + 1
        if seen[w["rid"]] > 1:
            w["rid"] = f"{w['rid']}-{seen[w['rid']]}"
    return out


def _places(name: str | None) -> set[str]:
    return {w for w in st.words(name or "") if len(w) >= 5}


def duplicate_of(w: dict, rows: dict[str, dict]) -> str | None:
    """The agency record that already covers this stretch, or None (see the module doc)."""
    wp = _places(w["name"])
    for rid, r in rows.items():
        if r.get("from_tender") or r.get("kind") == "programme" or w["state"] not in (r.get("states") or []):
            continue
        shared = len(wp & _places(f"{r.get('name') or ''} {r.get('package_name') or ''}"))
        if w["layer"] == hc.SH:
            if not set(w["sh_numbers"]) & set(r.get("sh_numbers") or []):
                continue
            rk = st.km_range(f"{r.get('name') or ''} {r.get('package_name') or ''}")
            if (rk and any(a < rk[1] and rk[0] < b for a, b in w["spans"])) or shared >= 2:
                return rid
        elif (r.get("city") or "").lower() == (w.get("city") or "").lower() and shared >= 2:
            return rid
    return None


def build(conn, layer: str, cfg: dict, rows: dict[str, dict], today: date) -> tuple[dict[str, dict], dict]:
    """rid -> registry row for every tender-derived work of the layer that no agency record covers.
    `rows`: the layer's rows built from agency / lender sources (for the duplicate check)."""
    from . import sh_registry as R
    stats = {"candidates": 0, "duplicates_of_agency_records": 0, "works": 0, "tenders": 0}
    out: dict[str, dict] = {}
    for w in candidates(_tenders(conn), layer, hc.settings(cfg), today):
        stats["candidates"] += 1
        if duplicate_of(w, rows):
            stats["duplicates_of_agency_records"] += 1
            continue
        ag = {"key": agency_key(w["org"]), "name": w["org"], "state": w["state"], "city": w.get("city")}
        row = R.build_row(layer, w["rid"], "work", [], ag, {"name": w["name"], "states": [w["state"]]}, today)
        row.update({
            "status_key": "not_published", "stage": "tender", "from_tender": True, "tender_status": w["tender_status"],
            "tenders_own": w["tenders"], "districts": w["districts"], "sh_numbers": w["sh_numbers"],
            "length_km": w["length_km"], "length_basis": w["length_basis"],
            "km_from": w["km"][0] if w.get("km") else None, "km_to": w["km"][1] if w.get("km") else None,
            "cost_inr": R._inr(w["value_cr"]) if w["value_cr"] else None,
            "cost_basis_key": "tender_value" if w["value_cr"] else None, "city": w.get("city"),
            "structure": structure_of(w["name"]) if layer == hc.CR else None,
            "tender_published": w["published"], "tender_closing": w["closing"], "_comparisons": [],
        })
        out[w["rid"]] = row
        stats["works"] += 1
        stats["tenders"] += len(w["tenders"])
    return out, stats


def portal_urls() -> dict[str, str]:
    """portal key -> the portal's public tender page (the link a tender-derived record cites; a tender's own page
    is a session link that cannot be reused)."""
    from .gepnic import load_portals
    cfg = load_portals()
    ps = cfg.portals if hasattr(cfg, "portals") else cfg
    ps = ps.values() if isinstance(ps, dict) else ps
    return {p.key: p.org_page for p in ps}


_STRUCT = (("flyover", r"(?i)fly\s?-?over|elevated|double[\s-]+decker"), ("rob", r"(?i)\bROB\b|over\s?bridge"),
           ("rub", r"(?i)\bRUB\b|under\s?bridge|under\s?pass|subway"), ("bridge", r"(?i)bridge"),
           ("ring_road", r"(?i)ring\s+road|peripheral"), ("grade_separator", r"(?i)grade\s+separat|interchange"),
           ("tunnel", r"(?i)tunnel"), ("road", r"(?i)\broads?\b|\bmarg\b|\bsadak\b|lan(?:e|ing)\b"))


def structure_of(title: str) -> str:
    """What a city tender builds: the first structure word of its title (a flyover or ROB named later in the title
    is a landmark: "Underpass from Triveni ROB side ..." is an underpass, "... Road (to Old Patto Bridge)" a road)."""
    hits = [(m.start(), key) for key, pat in _STRUCT for m in [re.search(pat, title or "")] if m]
    return min(hits)[1] if hits else "road"


def dumps(o) -> str:
    return json.dumps(o, ensure_ascii=False, sort_keys=True, default=str)
