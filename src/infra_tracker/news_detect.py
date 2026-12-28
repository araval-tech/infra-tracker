"""News story detection: the day's newsworthy events, by rules, from facts the tracker already holds (no model).

    uv run tracker news detect [--today YYYY-MM-DD] [--days 14] [--dry-run]

Inputs: the citizen export the same run wrote (app/public/data: the change feed, tender rows and details, project
cards, geometry) and the tracker's database (contract awards: `award_items` / `award_documents`; metro corporations'
press releases: `news_press`). Nothing is fetched, and nothing comes from a news site: every story's facts and its
source links are official (a government or agency page, a tender portal, Parliament, PIB, MoSPI, a company's own
stock-exchange filing for its own contract or bid; `official_source`). A fact the export marks "reported" (a news
outlet) is never used.

What counts as a story (thresholds in config/news.toml [detect]); one story per event:
  tender           a new transport tender published in the window: works of >= tender_min_cr (the tender value the
                   portal states, a road agency and a road word in the title), or any metro / rail works,
                   consultancy or supply tender of a metro / rail body (>= metro_rail_min_cr when a value is stated)
  tender_extended  a tender whose bid deadline was moved for the extension_min-th time or more within the window
                   (>= extension_min_cr or a metro / rail tender); one story per tender (a later extension supersedes
                   the draft)
  bids_closed      the bid deadline of big works passed in the window: one story per project phase (a metro phase's
                   packages together), total estimate >= bids_closed_min_cr; only from a portal read after the deadline
  lowest_bidder    a company's filing: it is the lowest bidder (L1), with the quoted price (>= award_min_cr)
  award            a letter of award: a company's filing or NHAI's award list, with the value (>= award_min_cr)
  cost_revised     a project's cost changed by >= cost_min_pct in a comparable figure (the change feed)
  work_started     a registry status moved to "being built"
  opened           a registry status moved to open / partly open, a section opened, an inauguration
  trial_run        opened on trial
  completed        a registry status moved to done, or a reported completion
  cancelled        a contract cancelled (status or event)
  delayed          a due date pushed back by >= delay_min_days
  newly_late       a highway being built whose scheduled date passed in the window (cost >= late_min_cost_cr)
  milestone        a company's or agency's own release (config/news.toml [[newsroom]], sources/newsrooms.py) about a
                   construction milestone of an Indian project: TBM factory acceptance, launch, breakthrough, girder,
                   first trainset, trial run
  press_release    a public body's other release from its newsroom

"In the window": the change feed's `seen` (the day the tracker first recorded the fact) or the tender's / filing's own
date is within the last `window_days`, and the event itself is recent (`max_age_days`; a month-dated figure from a
monthly report: `max_age_months`), so a 2023 completion found today is not news.

A story carries its facts twice: `items` ({k, t, v}, the site's "Key facts" and the image's panel) and `lines` (the
same facts in words, the only thing the writer reads; news_check.py checks every number, date and name in the text
against them). Sources, project links (the site's own pages) and geometry for the image travel with it.
"""
from __future__ import annotations

import hashlib
import json
import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable

from . import config, names as NM
from .changes_export import Files, company_hosts, event_tier, host_tier, human_title, short_name

DETECTOR_VERSION = "news-1.0"
CONFIG_FILE = config.REPO_ROOT / "config" / "news.toml"
LANGS = ("hi", "bn", "mr", "te", "ta", "gu")

TYPES = ("milestone", "tender", "tender_extended", "bids_closed", "lowest_bidder", "award", "cost_revised", "work_started", "trial_run", "opened",
         "completed", "cancelled", "delayed", "newly_late", "press_release", "status")
FACT_LABEL = {
    "tender_value": "Tender value", "contract_value": "Contract value", "bid_value": "Lowest bid",
    "cost_before": "Earlier cost", "cost_now": "Revised cost", "cost_change": "Change", "agency": "Agency",
    "builder": "Builder", "bidder": "Lowest bidder", "published": "Published", "bids_due": "Bids due",
    "bids_due_first": "First due date", "extensions": "Times extended", "date": "Date", "due_before": "Earlier deadline",
    "due_now": "New deadline", "due": "Deadline", "late_by": "Late by", "status_before": "Was", "status_now": "Now",
    "section": "Section", "length_km": "Length", "progress": "Work done", "duration_months": "Months to build",
    "release": "Press release",
}
LABEL = {
    "tender": "Tender floated", "tender_extended": "Tender deadline extended", "bids_closed": "Bids closed",
    "lowest_bidder": "Lowest bidder",
    "award": "Contract awarded", "cost_revised": "Cost revised", "work_started": "Work started",
    "trial_run": "Trial run", "opened": "Opened", "completed": "Completed", "cancelled": "Contract cancelled",
    "delayed": "Deadline pushed back", "newly_late": "Past its deadline", "press_release": "Press release",
    "milestone": "Construction milestone",
    "status": "Where it stands",    # an owner-requested look at a project with no new event (stored by hand, not detected)
}
# stories of one family about the same project are one story (a status change and a reported completion of one road)
FAMILY = {"work_started": "progress", "opened": "open", "trial_run": "open", "completed": "done", "cancelled": "cancel",
          "delayed": "schedule", "newly_late": "late", "cost_revised": "cost"}
# importance, for the order of the digest and the per-run cap
WEIGHT = {"milestone": 7, "award": 9, "lowest_bidder": 8, "opened": 8, "cancelled": 8, "completed": 7, "work_started": 7,
          "trial_run": 7, "bids_closed": 7, "cost_revised": 6, "delayed": 6, "tender": 5, "newly_late": 5, "tender_extended": 4,
          "press_release": 3, "status": 3}

DEFAULTS = {
    "window_days": 14, "max_age_days": 30, "max_age_months": 2,
    "tender_min_cr": 50.0, "tender_kinds": ["works"], "metro_rail_tender_kinds": ["works", "consultancy", "supply"],
    "metro_rail_min_cr": 5.0, "extension_min": 3, "extension_min_cr": 50.0, "award_min_cr": 50.0,
    "cost_min_pct": 5.0, "delay_min_days": 90, "late_min_cost_cr": 100.0, "max_stories": 60, "bids_closed_min_cr": 500.0,
    "family_days": 120,
}

MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
               "November", "December")

ROAD_ORG = re.compile(r"(?i)national highways|\bnhai\b|nhidcl|road transport|morth|public works|\bp\.?w\.?d\b|"
                      r"\broads?\b|highway|expressway|\br\s*&\s*b\b|roads? and buildings|border roads|\bbro\b|"
                      r"road development|infrastructure development corporation|setu|bridge corporation")
ROAD_TITLE = re.compile(r"(?i)\broads?\b|highway|\bn\.?h\.?[-\s]?\d|\bs\.?h\.?[-\s]?\d|\blan(?:e|ing)\b|-lane|"
                        r"bridge|flyover|by-?pass|expressway|tunnel|\b[ls]?vup\b|\bpup\b|\br\.?o\.?b\b|\br\.?u\.?b\b|"
                        r"interchange|carriageway|elevated|grade[- ]separat|service road|underpass|overpass|"
                        r"\bmarg\b|chainage|\bkm\b")
TRANSIT_ORG = re.compile(r"(?i)metro|\brail|railway|\brrts\b|ncrtc|national capital region transport|\brvnl\b|"
                         r"\bircon\b|\bmrvc\b|dfccil|dedicated freight|k-ride|nhsrcl|high speed rail|konkan")
# a metro / rail tender with no stated value is a story only for a major work
MAJOR_TRANSIT = re.compile(r"(?i)viaduct|elevated|underground|tunnel|station|depot|track|signall?ing|electrification|"
                           r"rolling stock|coaches|train ?sets?|detailed project report|\bdpr\b|doubling|new line|"
                           r"\bcivil\b|bridge|corridor|traction|overhead equipment|\bohe\b|platform")
SKIP_TITLE = re.compile(r"(?i)licen[cs]|bare space|built-?up (?:commercial )?space|advertis|property development|"
                        r"canteen|housekeeping|house-keeping|security (?:services|guards?|agency)|manpower|"
                        r"hiring of (?:vehicles?|cars?|taxis?|buses)|catering|kiosk|parking|commercial (?:space|utili)|"
                        r"retail|vending|hoarding|branding|insurance|\baudit\b|legal (?:services|advisor)|"
                        r"(?:staff|residential) quarters|horticultur|cleaning|pest control|stationery|printing|"
                        r"\bcctv\b|uniforms?|furniture|air[- ]condition|\bamc\b|annual maintenance|fire (?:pump|extinguish)|"
                        r"medical|ambulance|eoi .*jv partner|jv partner")
STATUS_TYPE = {
    "under_construction": "work_started", "open_to_traffic": "opened", "partly_open": "opened",
    "fully_open": "opened", "partly_commissioned": "opened", "commissioned": "opened", "completed": "completed",
    "terminated": "cancelled",
}
EVENT_TYPE = {"opened": "opened", "section_opened": "opened", "inauguration": "opened", "opened_trial": "trial_run",
              "completion": "completed", "termination": "cancelled"}
KIND_SECTOR = {"highway": "road", "corridor": "road", "state_expressway": "road", "road": "road", "bridge": "road",
               "metro": "metro", "metro_city": "metro", "rrts": "metro", "rail": "rail", "tender": None}


# ------------------------------------------------------------------------------------------------ small helpers
def load_config(path: Path | None = None) -> dict:
    try:
        data = tomllib.loads((path or CONFIG_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    out = {"detect": dict(DEFAULTS), "write": {}, "research": {}, "budget": {}, "geocode": {}, "press": {},
           "digest": {}, "official_hosts": []}
    out["detect"].update(data.get("detect") or {})
    for k in ("write", "research", "budget", "geocode", "press", "digest"):
        out[k].update(data.get(k) or {})
    out["official_hosts"] = list(data.get("official_hosts") or [])
    return out


def slug(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = re.sub(r"[̀-ͯ]", "", s).lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def story_id(key: str) -> str:
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def group_indian(n: float, decimals: int = 0) -> str:
    """12,34,567.89 (app/src/lib/format.ts groupIndian)."""
    neg = n < 0
    fixed = f"{abs(n):.{decimals}f}"
    whole, _, frac = fixed.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], "," + whole[-3:]
        head = re.sub(r"\B(?=(\d{2})+(?!\d))", ",", head)
        whole = head + tail
    return ("-" if neg else "") + whole + ("." + frac if frac else "")


def crore_text(inr: float | None) -> str | None:
    """'₹1,465 crore', '₹30,695.12 crore', '₹6.77 crore'; '₹45 lakh' below a crore. None for no amount."""
    if inr is None or inr <= 0:
        return None
    cr = inr / 1e7
    if cr < 1:
        lakh = round(inr / 1e5, 2)
        return f"₹{_trim(lakh)} lakh"
    return f"₹{_trim(round(cr, 2))} crore"


def _trim(v: float) -> str:
    if abs(v - round(v)) < 1e-9:
        return group_indian(round(v))
    s = group_indian(v, 2)
    return s.rstrip("0").rstrip(".") if "." in s else s


def date_text(iso: str | None) -> str | None:
    """'20 November 2026' / 'November 2026' (YYYY-MM)."""
    s = str(iso or "")[:10]
    m = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", s)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), m.group(3)
    if not 1 <= mo <= 12:
        return None
    return f"{int(d)} {MONTH_NAMES[mo - 1]} {y}" if d else f"{MONTH_NAMES[mo - 1]} {y}"


def iso10(v) -> str | None:
    s = str(v or "")[:10]
    return s if re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", s) else None


def months_text(n: float | None) -> str | None:
    if not n:
        return None
    n = round(float(n), 1)
    return f"{_trim(n)} months"


def pct_text(p: float) -> str:
    return f"{_trim(round(abs(p), 1))}%"


def _date_of(iso: str) -> date:
    y, m, *rest = (int(x) for x in iso[:10].split("-"))
    return date(y, m, rest[0] if rest else 1)


def clean(s: str | None, n: int = 400) -> str:
    s = re.sub(r"\s+", " ", str(s or "").replace("­", "")).strip(" ’'\"‘“”")
    s = re.sub(r"\b([A-Za-z]{2,}) ([a-z]{1,3}) ([a-z]{2,})\b", lambda m: m.group(0), s)
    return s if len(s) <= n else re.sub(r"\s+\S*$", "", s[: n - 1]) + "…"


def tidy_name(s: str | None) -> str:
    """A display name without a cut-off bracket ("4L of Haridwar – Nagina section (Design Ch. LME" -> "4L of
    Haridwar – Nagina section") or a trailing ellipsis fragment."""
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    if s.count("(") > s.count(")"):
        s = s[: s.rfind("(")].strip(" ,;:-–")
    s2 = re.sub(r"(?i)\s+(?:of|to|and|from|the|on|in|at)$", "", s.rstrip("…").strip(" ,;:-–"))
    return s2 or s


def host(url: str | None) -> str:
    m = re.match(r"https?://([^/:?#]+)", str(url or ""))
    return re.sub(r"^www\.", "", m.group(1).lower()) if m else ""


# the bodies that award and run the events a project may be built for (their own announcements are primary sources)
EVENT_HOSTS = ("commonwealthsport.com", "thecgf.com", "olympics.com", "ocasia.org")


def official_source(url: str | None, event: str | None = None, extra_hosts: Iterable[str] = ()) -> bool:
    """A government / agency / portal / Parliament page (changes_export.host_tier), a company's own filing (for its
    own contract or bid), or a host config/news.toml lists (metro corporations' sites)."""
    if not url:
        return False
    if host_tier(url) == "official":
        return True
    h = host(url)
    if event in ("award", "bid_l1", "lowest_bidder") and any(h == c or h.endswith("." + c) for c in company_hosts()):
        return True
    return any(h == x or h.endswith("." + x) for x in (*extra_hosts, *EVENT_HOSTS))


# ------------------------------------------------------------------------------------------------ the story
@dataclass
class Story:
    key: str
    subject: str
    type: str
    sector: str
    states: list[str]
    event_date: str
    items: list[dict]
    lines: list[str]
    sources: list[dict]
    panel: list[str] = field(default_factory=list)
    projects: list[dict] = field(default_factory=list)
    tender: dict | None = None
    map: dict | None = None
    weight: float = 0.0
    chart: dict | None = None
    material: list = field(default_factory=list)  # pages already read for the research (a release's own text)

    @property
    def id(self) -> str:
        return story_id(self.key)

    @property
    def family(self) -> str | None:
        return FAMILY.get(self.type)

    def facts(self) -> dict:
        d = {"items": self.items, "lines": self.lines}
        if self.chart:
            d["chart"] = self.chart
        return d


def fact(k: str, t: str, v, note: str | None = None) -> dict:
    d = {"k": k, "t": t, "v": v}
    if note:
        d["note"] = note
    return d


# ------------------------------------------------------------------------------------------------ context
class Ctx:
    def __init__(self, export_dir: Path, engine, today: date, cfg: dict | None = None, days: int | None = None):
        self.files = Files(root=Path(export_dir))
        self.root = Path(export_dir)
        self.engine = engine
        self.today = today
        self.cfg = cfg or load_config()
        self.d = self.cfg["detect"]
        self.days = int(days or self.d["window_days"])
        self.since = today - timedelta(days=self.days - 1)
        self.extra_hosts = tuple(self.cfg.get("official_hosts") or ())
        self._cards: dict[str, dict | None] = {}
        self._state_names: dict[str, str] | None = None
        self._metro_cities: list[dict] | None = None
        self.skipped: dict[str, int] = {}

    # --- windows
    def in_window(self, iso: str | None) -> bool:
        s = iso10(iso)
        if not s:
            return False
        if len(s) == 7:
            return self.since.isoformat()[:7] <= s <= self.today.isoformat()[:7]
        return self.since.isoformat() <= s <= self.today.isoformat()

    def recent(self, iso: str | None) -> bool:
        """The event itself is recent enough to be news (not a 2023 completion first recorded today)."""
        s = iso10(iso)
        if not s:
            return False
        if len(s) == 7:
            y, m = int(s[:4]), int(s[5:7])
            ty, tm = self.today.year, self.today.month
            return 0 <= (ty * 12 + tm) - (y * 12 + m) <= int(self.d["max_age_months"])
        try:
            age = (self.today - _date_of(s)).days
        except ValueError:
            return False
        return 0 <= age <= int(self.d["max_age_days"])

    def skip(self, why: str) -> None:
        self.skipped[why] = self.skipped.get(why, 0) + 1

    # --- the export
    def card(self, kind: str, pid: str) -> dict | None:
        rel = {"metro": f"metro/lines/{pid}.json", "rail": f"rail/projects/{pid}.json",
               "road": f"state-city/{pid}.json"}.get(kind, f"projects/{pid}.json")
        if rel not in self._cards:
            self._cards[rel] = self.files.get(rel)
        return self._cards[rel]

    def state_name(self, sl: str) -> str:
        if self._state_names is None:
            names = {}
            idx = self.files.get("tenders/index.json") or {}
            for s in idx.get("states") or []:
                if s.get("slug") and s.get("name"):
                    names[s["slug"]] = s["name"]
            geo = self.files.get("geo/states.geojson") or {}
            for f in geo.get("features") or []:
                n = (f.get("properties") or {}).get("name")
                if n:
                    names.setdefault(slug(n), n)
            self._state_names = names
        return self._state_names.get(sl) or " ".join(w if w == "and" else w.capitalize() for w in sl.split("-"))

    def metro_cities(self) -> list[dict]:
        if self._metro_cities is None:
            ix = self.files.get("metro/index.json") or {}
            # cities[] carry `city` and `state`; their pages are /metro/<slug of the city>/ (app/src/lib/paths.ts)
            self._metro_cities = [{"slug": c.get("slug") or slug(c.get("city") or c.get("name")),
                                   "name": c.get("name") or c.get("city"), "state": c.get("state")}
                                  for c in ix.get("cities") or [] if c.get("city") or c.get("name")]
        return self._metro_cities

    def project(self, kind: str, pid: str, name: str | None = None) -> dict:
        """{kind, id, href, name} for a page of the site (href None when the export has no card for it)."""
        kind = {"state_expressway": "highway"}.get(kind, kind)
        card = self.card("corridor" if kind == "corridor" else kind, pid)
        if kind == "corridor":
            href = f"/c/{pid.removeprefix('corridor-')}/" if card else None
            nm = name or (card or {}).get("name") or pid
        elif kind == "metro":
            href = f"/m/{pid}/" if card else None
            nm = name or (card or {}).get("name") or pid
        elif kind == "rail":
            href = f"/r/{pid}/" if card else None
            nm = name or (card or {}).get("name") or pid
        elif kind == "metro_city":
            href = f"/metro/{pid}/"
            nm = name or pid
        else:
            href = f"/p/{pid}/" if card else None
            nm = name or (human_title(card.get("name"), card.get("corridor")) if card else pid)
        return {"kind": kind, "id": pid, "href": href, "name": tidy_name(nm)}

    def geometry(self, kind: str, pid: str) -> dict | None:
        card = self.card("corridor" if kind == "corridor" else kind, pid)
        return (card or {}).get("geometry")


# ------------------------------------------------------------------------------------------------ map for the image
def _parts(geom: dict | None) -> list[list]:
    if not geom:
        return []
    t, c = geom.get("type"), geom.get("coordinates")
    if t == "LineString":
        return [c]
    if t == "MultiLineString":
        return list(c)
    if t == "GeometryCollection":
        return [p for g in geom.get("geometries") or [] for p in _parts(g)]
    return []


def map_for(geoms: list[dict | None], *, kind: str, states: list[str], points: list | None = None,
            approx: bool = False, max_points: int = 400) -> dict:
    """Simplified lines (lon/lat, <= max_points in all), points, bbox and the states to highlight."""
    from .geo import rdp
    lines = [p for g in geoms for p in _parts(g) if p and len(p) >= 2]
    total = sum(len(p) for p in lines)
    tol = 0.0
    while total > max_points and tol < 0.2:
        tol = tol * 2 if tol else 0.0005
        simp = [rdp([list(map(float, xy[:2])) for xy in p], tol) for p in lines]
        total = sum(len(p) for p in simp)
        if total <= max_points:
            lines = simp
            break
    lines = [[[round(x, 4), round(y, 4)] for x, y, *_ in p] for p in lines]
    pts = [[round(float(x), 4), round(float(y), 4)] for x, y in (points or [])]
    xs = [p[0] for l in lines for p in l] + [p[0] for p in pts]
    ys = [p[1] for l in lines for p in l] + [p[1] for p in pts]
    bbox = [min(xs), min(ys), max(xs), max(ys)] if xs else None
    return {"kind": kind, "lines": lines, "points": pts, "bbox": bbox, "states": states, "approx": bool(approx)}


# ------------------------------------------------------------------------------------------------ tenders
def _tender_rows(ctx: Ctx) -> list[dict]:
    """The tender rows stories may be built from. Rows read from FreeTender's open data (contract 2.45, `aggregator`)
    are not among them: a copy we could not check against its portal makes no story."""
    rows = []
    for rel in ctx.files.names("tenders/"):
        if rel.startswith("tenders/d/") or rel.endswith("index.json"):
            continue
        d = ctx.files.get(rel) or {}
        rows.extend(d.get("rows") or [])
    seen, out = set(), []
    for r in rows:
        if r.get("aggregator"):
            ctx.skip("tenders: read via an aggregator (FreeTender), not checked against the portal")
            continue
        if r.get("id") and r["id"] not in seen:
            seen.add(r["id"])
            out.append(r)
    return out


def _title(r: dict) -> str:
    return clean(((r.get("title_plain") or {}).get("en")) or r.get("title"), 300)


def _tender_kind(r: dict, d: dict) -> str | None:
    """'road' | 'transit' for a tender that may be a story, None otherwise."""
    title = " ".join(filter(None, [r.get("title"), ((r.get("title_plain") or {}).get("en"))]))
    org = " ".join(filter(None, [r.get("org"), *(d.get("org_chain") or [])]))
    if SKIP_TITLE.search(title):
        return None
    if r.get("sector") in ("metro", "rail") and TRANSIT_ORG.search(org) and \
            r.get("kind") in d_cfg_list(d, "metro_rail_tender_kinds"):
        return "transit"
    if r.get("sector") in ("road", "bridge") and ROAD_ORG.search(org) and ROAD_TITLE.search(title):
        return "road"
    return None


def d_cfg_list(d: dict, key: str) -> list:
    return d.get("_cfg", {}).get(key) or DEFAULTS[key]


def _stated_value(r: dict, d: dict | None) -> float | None:
    """The tender value the portal states (rupees); None for a value derived from the bid security."""
    money = (d or {}).get("money") or {}
    if money.get("value") and money.get("value_basis") == "tender_value":
        return float(money["value"])
    if r.get("est_cost_inr") and r.get("est_cost_basis") == "tender_value" and not r.get("est_cost_is_estimate"):
        return float(r["est_cost_inr"])
    return None


def _portal_source(r: dict, d: dict, when: str | None) -> dict:
    url = r.get("url") or d.get("url")
    portal = {"cppp": "Central Public Procurement Portal", "eprocure": "Central Public Procurement Portal"}.get(
        r.get("portal") or "", None)
    label = f"Tender notice, reference {r['ref']}" if r.get("ref") else "Tender notice"
    return {"url": url, "label": label, "publisher": portal or f"{r.get('org')} ({host(url)})", "date": when}


def _tender_project(ctx: Ctx, r: dict) -> list[dict]:
    p = r.get("project")
    if isinstance(p, dict) and p.get("id"):
        kind = p.get("kind") or ("metro" if str(p["id"]).startswith(("metro-", "rrts-")) else
                                 "rail" if str(p["id"]).startswith(("rail-", "dfc-", "hsr-")) else
                                 "corridor" if str(p["id"]).startswith("corridor-") else "highway")
        return [ctx.project(kind, p["id"], p.get("name"))]
    if isinstance(p, str) and p:
        kind = "metro" if p.startswith(("metro-", "rrts-")) else "rail" if p.startswith(("rail-", "dfc-", "hsr-")) else "highway"
        return [ctx.project(kind, p)]
    return []


def _place(r: dict, d: dict) -> str:
    where = (d or {}).get("where") or {}
    district = where.get("district") or r.get("district")
    state = where.get("state") or r.get("state")
    return ", ".join(x for x in (district if district and district != state else None, state) if x)


def _tender_point(ctx: Ctx, r: dict) -> list:
    """The district town's point (places.geojson), for a tender with no project line."""
    district = (r.get("district") or "").strip().lower()
    if not district:
        return []
    geo = ctx.files.get("geo/places.geojson") or {}
    best = None
    for f in geo.get("features") or []:
        pr = f.get("properties") or {}
        if (pr.get("name") or "").strip().lower() == district and (not r.get("state") or pr.get("state") == r.get("state")):
            if best is None or (pr.get("pop") or 0) > (best[1] or 0):
                best = (f["geometry"]["coordinates"], pr.get("pop"))
    return [best[0]] if best else []


def _tender_common(ctx: Ctx, r: dict, d: dict) -> tuple[list[str], list[dict]]:
    lines, items = [], []
    title = _title(r)
    lines.append(f"Tender: {title}")
    official = clean(r.get("title"), 300)
    if official and official.lower() != title.lower():
        lines.append(f"Official title (as published, private names withheld): {official}")
    if NM.MARKER in title or NM.MARKER in official:
        lines.append("Note: the title names a private person, whose name is withheld; never mention it.")
    org = clean(r.get("org"), 160)
    if org:
        lines.append(f"Agency: {org}")
        items.append(fact("agency", "text", org))
    unit = (d.get("org_chain") or [None, None])[-1] if len(d.get("org_chain") or []) > 1 else None
    if unit and unit != org:
        lines.append(f"Office: {clean(unit, 160)}")
    place = _place(r, d)
    if place:
        lines.append(f"Place: {place}")
    if r.get("ref"):
        lines.append(f"Tender reference: {r['ref']}")
    return lines, items


def _tender_map(ctx: Ctx, r: dict, geoms: list, st: list[str]) -> dict:
    """The map of a one-tender story: its project's line; with no line, the district town's point and, when the title
    names its stretch ("from Dhulawat (HORC station) to New Tauru"), the two ends for an estimated map, looked up
    when the pictures are drawn (as d_bids_closed does for its packages; news_preview.pictures)."""
    mp = map_for(geoms, kind="tender", states=st, points=[] if any(geoms) else _tender_point(ctx, r))
    if not any(geoms):
        ends = stretch_ends(_title(r)) or stretch_ends(clean(r.get("title"), 300))
        if ends and not any(NM.MARKER in e for e in ends):
            mp["segments"] = [{"label": "", "a": ends[0], "b": ends[1]}]
            mp["estimated"] = True
    return mp


def d_tenders(ctx: Ctx) -> list[Story]:
    out = []
    d_ = ctx.d
    d_["_cfg"] = d_
    for r in _tender_rows(ctx):
        pub = iso10(r.get("published"))
        if not pub or len(pub) != 10 or not ctx.in_window(pub) or r.get("status") not in ("live", None):
            continue
        detail = ctx.files.get(f"tenders/d/{r['id']}.json") or {}
        kind = _tender_kind(r, detail)
        if kind is None:
            ctx.skip("tender: not a transport works tender of a transport body")
            continue
        value = _stated_value(r, detail)
        if kind == "road":
            if r.get("kind") not in (d_.get("tender_kinds") or DEFAULTS["tender_kinds"]):
                ctx.skip("tender: road tender not works")
                continue
            if value is None or value < float(d_["tender_min_cr"]) * 1e7:
                ctx.skip("tender: road tender below the value threshold or no stated value")
                continue
        elif value is not None and value < float(d_["metro_rail_min_cr"]) * 1e7:
            ctx.skip("tender: metro / rail tender below its value threshold")
            continue
        elif value is None and not MAJOR_TRANSIT.search(_title(r)):
            ctx.skip("tender: metro / rail tender with no value and no major work in its title")
            continue
        if len(re.findall(r"[A-Za-z]{3,}", _title(r))) < 4:
            ctx.skip("tender: title too short to say what it is (a reference only)")
            continue
        lines, items = _tender_common(ctx, r, detail)
        lines.insert(0, f"Story type: {LABEL['tender']} (a new tender)")
        if value:
            lines.append(f"Tender value stated on the portal: {crore_text(value)}")
            items.insert(0, fact("tender_value", "inr", round(value)))
        lines.append(f"Published on: {date_text(pub)}")
        items.append(fact("published", "date", pub))
        due = iso10(r.get("closing_current") or r.get("closing_original"))
        if due:
            lines.append(f"Bids due by: {date_text(due)}")
            items.append(fact("bids_due", "date", due))
        period = ((detail.get("terms") or {}).get("period_days"))
        if period and period >= 30:
            lines.append(f"Period of work stated in the tender: {period} days")
        projects = _tender_project(ctx, r)
        if projects:
            lines.append(f"Project on Kaam Chalu Hai: {projects[0]['name']}")
        src = _portal_source(r, detail, pub)
        lines.append(f"Source: {src['publisher']}, {src['label']}")
        sector = "road" if kind == "road" else ("rail" if r.get("sector") == "rail" else "metro")
        geoms = [ctx.geometry(p["kind"], p["id"]) for p in projects]
        st = [slug(r.get("state"))] if r.get("state") else []
        out.append(Story(
            key=f"tender:{r['id']}", subject=f"tender:{r['id']}", type="tender", sector=sector, states=st,
            event_date=pub, items=items, lines=lines, sources=[src],
            panel=[k for k in ("tender_value", "bids_due", "agency") if any(i["k"] == k for i in items)][:3],
            projects=projects, tender={"id": r["id"], "href": f"/tenders/t/?id={r['id']}", "title": _title(r)},
            map=_tender_map(ctx, r, geoms, st), weight=WEIGHT["tender"] + min(3.0, (value or 0) / 1e10)))
    return out


def d_extensions(ctx: Ctx) -> list[Story]:
    out = []
    d_ = ctx.d
    for r in _tender_rows(ctx):
        n = int(r.get("extensions") or 0)
        if n < int(d_["extension_min"]) or r.get("status") not in ("live", None):
            continue
        detail = ctx.files.get(f"tenders/d/{r['id']}.json") or {}
        moves = [m for m in detail.get("moves") or [] if m.get("bids_to") and len(m["bids_to"]) == 2]
        later = [m for m in moves if str(m["bids_to"][1]) > str(m["bids_to"][0])]
        if not later:
            continue
        last = later[-1]
        on = iso10(last.get("on"))
        if not on or not ctx.in_window(on):
            continue
        kind = _tender_kind(r, detail)
        if kind is None:
            ctx.skip("tender_extended: not a transport tender of a transport body")
            continue
        value = _stated_value(r, detail)
        if kind == "road" and (value is None or value < float(d_["extension_min_cr"]) * 1e7):
            ctx.skip("tender_extended: road tender below the value threshold")
            continue
        n = len(later)  # the times the bid deadline moved later, as the portal's history shows
        lines, items = _tender_common(ctx, r, detail)
        lines.insert(0, f"Story type: {LABEL['tender_extended']}")
        lines.append(f"Times the bid deadline has been extended: {n}")
        items.insert(0, fact("extensions", "n", n))
        first = iso10(r.get("closing_original"))
        now_due = iso10(last["bids_to"][1])
        if first:
            lines.append(f"Original bid deadline: {date_text(first)}")
            items.append(fact("bids_due_first", "date", first))
        if now_due:
            lines.append(f"Bid deadline now: {date_text(now_due)}")
            items.append(fact("bids_due", "date", now_due))
        lines.append(f"Latest extension published on: {date_text(on)}")
        pub = iso10(r.get("published"))
        if pub:
            lines.append(f"Tender first published on: {date_text(pub)}")
        if value:
            lines.append(f"Tender value stated on the portal: {crore_text(value)}")
            items.append(fact("tender_value", "inr", round(value)))
        projects = _tender_project(ctx, r)
        if projects:
            lines.append(f"Project on Kaam Chalu Hai: {projects[0]['name']}")
        src = _portal_source(r, detail, on)
        src["label"] = (src["label"] + ": corrigendum history").strip()
        lines.append(f"Source: {src['publisher']}, {src['label']}")
        sector = "road" if kind == "road" else ("rail" if r.get("sector") == "rail" else "metro")
        geoms = [ctx.geometry(p["kind"], p["id"]) for p in projects]
        st = [slug(r.get("state"))] if r.get("state") else []
        out.append(Story(
            key=f"tender-ext:{r['id']}:{n}", subject=f"tender-ext:{r['id']}", type="tender_extended", sector=sector,
            states=st, event_date=on, items=items, lines=lines, sources=[src],
            panel=["extensions", "bids_due", "tender_value" if value else "bids_due_first"],
            projects=projects, tender={"id": r["id"], "href": f"/tenders/t/?id={r['id']}", "title": _title(r)},
            map=_tender_map(ctx, r, geoms, st), weight=WEIGHT["tender_extended"] + min(2.0, n / 5)))
    return out


_STRETCH = re.compile(r"(?i)\bfrom\s+(.+?)\s+to\s+(.+?)(?=,|\s+includ|\s+of\s+(?:the\s+)?[A-Z]|\s+section|\s+for\s|\s+under\s|\s*\(|[”\"]|$)")
_KM = re.compile(r"(?i)\bof\s+(\d+(?:\.\d+)?)\s*km\b")
_STATIONS = re.compile(r"(?i)(\d+)\s*nos?\.?\s*(?:of\s+)?(?:elevated\s+|underground\s+)?stations?")


def stretch_ends(title: str) -> tuple[str, str] | None:
    """('Dudheshwar', 'Vadaj') from "... Viaduct from Dudheshwar to Vadaj, including ..."."""
    m = _STRETCH.search(title or "")
    if not m:
        return None
    a, b = (re.sub(r"\s+", " ", x).strip(" .,;:“”\"'") for x in m.groups())
    return (a, b) if a and b and len(a) < 60 and len(b) < 60 else None


def _phase_of(ctx: Ctx, pid: str | None) -> tuple[str, str] | None:
    """(group key, name) of the project phase a tender belongs to: a metro line card's name before ":"
    ("Ahmedabad Metro Phase 3"), a highway package's corridor."""
    if not pid:
        return None
    if pid.startswith(("metro-", "rrts-")):
        nm = (ctx.card("metro", pid) or {}).get("name") or ""
        head = nm.split(":")[0].strip()
        return (f"metro:{head}", head) if head else None
    c = (ctx.card("highway", pid) or {}).get("corridor") or {}
    return (f"corridor:{c['id']}", c.get("name") or c["id"]) if c.get("id") else None


def _portals_read(ctx: Ctx) -> dict[str, str]:
    """The day each tender portal's list was last read (tenders/index.json portals[].last_read)."""
    idx = ctx.files.get("tenders/index.json") or {}
    return {p["key"]: p["last_read"] for p in idx.get("portals") or [] if p.get("key") and p.get("last_read")}


def d_bids_closed(ctx: Ctx) -> list[Story]:
    groups: dict[str, list[dict]] = {}
    names: dict[str, str] = {}
    read = _portals_read(ctx)
    for r in _tender_rows(ctx):
        due = iso10(r.get("closing_current") or r.get("closing_original"))
        if not due or len(due) != 10 or not ctx.in_window(due) or r.get("kind") != "works":
            continue
        # the deadline we hold is only the last one we read: a portal not read after it (CPPP behind a captcha since
        # 28-Nov-2026) may have extended it again, as NHAI did 6 to 8 times on the Nashik-Solapur packages
        if (read.get(r.get("portal")) or "") <= due:
            ctx.skip("bids_closed: the portal was not read after the deadline")
            continue
        detail = ctx.files.get(f"tenders/d/{r['id']}.json") or {}
        kind = _tender_kind(r, detail)
        value = _stated_value(r, detail)
        if kind is None or value is None:
            continue
        pid = r["project"].get("id") if isinstance(r.get("project"), dict) else r.get("project")
        ph = _phase_of(ctx, pid)
        key = ph[0] if ph else f"tender:{r['id']}"
        names[key] = ph[1] if ph else _title(r)
        groups.setdefault(key, []).append({"row": r, "detail": detail, "value": value, "due": due, "pid": pid})
    out = []
    for key, items in groups.items():
        total = sum(i["value"] for i in items)
        if total < float(ctx.d["bids_closed_min_cr"]) * 1e7:
            ctx.skip("bids_closed: total below the threshold")
            continue
        items.sort(key=lambda i: (i["row"].get("published") or "", i["row"]["id"]))
        r0 = items[0]["row"]
        sector = "road" if r0.get("sector") in ("road", "bridge") else ("rail" if r0.get("sector") == "rail" else "metro")
        org = clean(r0.get("org"), 160)
        lines = [f"Story type: {LABEL['bids_closed']} (the deadline for bids passed)",
                 f"Project: {names[key]}" if not key.startswith("tender:") else f"Tender: {names[key]}",
                 f"Agency: {org}", f"Number of works packages whose bids closed: {len(items)}",
                 f"Combined estimated cost stated in the tenders: {crore_text(total)}"]
        facts_items = [fact("tender_value", "inr", round(total), "all packages"), fact("agency", "text", org)]
        bars, segs = [], []
        km_total = 0.0
        st_total = 0
        for n, i in enumerate(items, 1):
            r = i["row"]
            t = _title(r)
            km = _KM.search(t)
            stn = _STATIONS.search(t)
            ends = stretch_ends(r.get("title") or t)
            first = iso10(r.get("closing_original"))
            moved = first and first[:10] != i["due"]
            lines.append(f"Package {n}: {t}")
            lines.append(f"Package {n} estimated cost stated in the tender: {crore_text(i['value'])}")
            lines.append(f"Package {n} published on: {date_text(iso10(r.get('published')))}")
            lines.append(f"Package {n} bids were due by: {date_text(i['due'])}" +
                         (f" (first due {date_text(first)}; the deadline was extended)" if moved else ""))
            if r.get("ref"):
                lines.append(f"Package {n} tender reference: {r['ref']}")
            if km:
                km_total += float(km.group(1))
            if stn:
                st_total += int(stn.group(1))
            label = f"{ends[0]} to {ends[1]}" if ends else f"Package {n}"
            bars.append({"label": label, "sub": " · ".join(x for x in (f"{km.group(1)} km" if km else None,
                         f"{stn.group(1)} stations" if stn else None) if x), "value": i["value"] / 1e7,
                         "text": crore_text(i["value"]).replace(" crore", " cr")})
            if ends:
                segs.append({"label": str(n), "a": ends[0], "b": ends[1], "pid": i["pid"]})
        if km_total:
            lines.append(f"Total length of the packages, adding up the tender titles: {_trim(round(km_total, 3))} km")
        if st_total:
            lines.append(f"Total stations, adding up the tender titles: {st_total}")
        last = max(i["due"] for i in items)
        first_due = min(i["due"] for i in items)
        facts_items.append(fact("bids_due", "date", last))
        projects = []
        for i in items:
            if i["pid"] and i["pid"] not in {p["id"] for p in projects}:
                k = "metro" if i["pid"].startswith(("metro-", "rrts-")) else "highway"
                projects.append(ctx.project(k, i["pid"]))
        for p in projects:
            lines.append(f"Project page on Kaam Chalu Hai: {p['name']}")
        src = _portal_source(r0, items[0]["detail"], first_due)
        src["label"] = "Tenders" + (f" of {org}" if org else "")
        lines.append(f"Source: {src['publisher']}, tender notices")
        st = [slug(r0.get("state"))] if r0.get("state") else []
        geoms = [ctx.geometry(p["kind"], p["id"]) for p in projects]
        mp = map_for(geoms, kind=sector, states=st)
        mp["segments"] = segs
        mp["estimated"] = bool(segs) and not any(geoms)
        sid_key = f"bids_closed:{key}:{last}"
        story = Story(key=sid_key, subject=f"bids_closed:{key}", type="bids_closed", sector=sector, states=st,
                      event_date=last, items=facts_items, lines=lines, sources=[src],
                      panel=["tender_value", "bids_due", "agency"], projects=projects, map=mp,
                      weight=WEIGHT["bids_closed"] + min(3.0, total / 1e11))
        story.chart = {"title": f"{names[key]}: estimated cost of each package", "unit": "₹ crore, as stated in the tenders",
                       "bars": sorted(bars, key=lambda b: -b["value"]), "total": f"Total {crore_text(total)}"}
        out.append(story)
    return out


# ------------------------------------------------------------------------------------------------ awards
def _companies() -> dict[str, str]:
    try:
        data = tomllib.loads((config.REPO_ROOT / "config" / "contractors.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {c["key"]: c.get("name") or c["key"] for c in data.get("company") or [] if c.get("key")}


def _q(conn, sql: str, params: dict | None = None) -> list[dict]:
    from sqlalchemy import text
    res = conn.execute(text(sql), params or {})
    keys = list(res.keys())
    return [dict(zip(keys, row)) for row in res.fetchall()]


def _has_table(conn, name: str) -> bool:
    return bool(_q(conn, "select name from sqlite_master where type='table' and name=:n", {"n": name})) \
        if conn.engine.dialect.name == "sqlite" else True


def _entity_kind(eid: str, ekind: str | None) -> str:
    if eid.startswith("corridor-"):
        return "corridor"
    if eid.startswith(("metro-", "rrts-")):
        return "metro"
    if eid.startswith(("rail-", "dfc-", "hsr-")):
        return "rail"
    return "highway"


def _value_words(basis: str | None, incl_gst) -> str:
    gst = " including GST" if incl_gst in (1, True) else (" excluding GST" if incl_gst in (0, False) else "")
    if basis == "bid":
        return f"quoted price{gst}"
    if basis == "loa":
        return f"contract value in the letter of award{gst}"
    return f"value{gst}"


def _metro_city_for(ctx: Ctx, text: str) -> dict | None:
    low = text.lower()
    for c in sorted(ctx.metro_cities(), key=lambda c: -len(c["name"])):
        for nm in {c["name"], *(c.get("aliases") or [])}:
            if nm and re.search(r"\b" + re.escape(nm.lower()) + r"\b", low):
                return c
        first = c["name"].split(" ")[0].split("–")[0].lower()
        if len(first) > 3 and re.search(r"\b" + re.escape(first) + r"\s+metro\b", low):
            return c
    return None


def d_awards(ctx: Ctx) -> list[Story]:
    if ctx.engine is None:
        return []
    names = _companies()
    with ctx.engine.connect() as conn:
        if not _has_table(conn, "award_items"):
            return []
        rows = _q(conn, """
            select i.*, d.url as doc_url, d.title as doc_title, d.doc_date, d.listing_url, d.kind as doc_kind,
                   d.report_month
            from award_items i join award_documents d on d.id = i.doc_id
            where i.source in ('exchange_filing', 'nhai_awards') and i.event_type in ('award', 'bid_l1')
              and i.event_date is not null""")
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        if not ctx.in_window(r["event_date"]) or not ctx.recent(r["event_date"]):
            continue
        if not r.get("value_cr") or float(r["value_cr"]) < float(ctx.d["award_min_cr"]):
            ctx.skip("award: no value or below the threshold")
            continue
        data = json.loads(r.get("data") or "{}")
        st = json.loads(r.get("states") or "[]") if r.get("states") else []
        if not r.get("agency") or not (st or r.get("entity_id")):
            ctx.skip("award: no Indian agency or state (e.g. a project abroad)")
            continue
        if re.match(r"(?i)\s*orders? received", r.get("project") or ""):
            ctx.skip("award: a monthly order-inflow total, not one contract")
            continue
        event = "bid_l1" if r["event_type"] == "bid_l1" else "award"
        if not official_source(r["doc_url"], event, ctx.extra_hosts):
            ctx.skip("award: source not official")
            continue
        r["_data"], r["_states"] = data, st
        gk = (r["doc_id"], r["event_type"]) if r["source"] == "exchange_filing" else (r["doc_id"], r.get("entity_id") or r["id"])
        groups.setdefault(gk, []).append(r)
    out = []
    for (doc_id, _), items_ in groups.items():
        items_.sort(key=lambda x: (x.get("package") or "", x["id"]))
        first = items_[0]
        typ = "lowest_bidder" if first["event_type"] == "bid_l1" else "award"
        filing = first["source"] == "exchange_filing"
        company = names.get(first.get("company") or "", first.get("company")) if filing else None
        builder = company or (NM.public(first.get("contractor"))[0] if first.get("contractor") else None)
        agency = clean(first["_data"].get("agency_text") or first.get("agency"), 120)
        st_names = sorted({s for it in items_ for s in it["_states"]})
        lines = [f"Story type: {LABEL[typ]}"]
        if filing:
            lines.append(f"Company: {builder}" + (" (listed on BSE and NSE)" if company else ""))
        elif builder:
            lines.append(f"Contractor: {builder}")
        if agency:
            lines.append(f"Agency that awards the work: {agency}")
        facts_items: list[dict] = []
        projects: list[dict] = []
        geoms = []
        total = 0.0
        for n, it in enumerate(items_, 1):
            what = clean(it.get("project"), 360)
            pre = f"Work {n}: " if len(items_) > 1 else "Work: "
            lines.append(pre + what)
            val = float(it["value_cr"]) * 1e7
            total += val
            vw = _value_words(it.get("value_basis"), it.get("incl_gst"))
            lines.append(f"{'Work ' + str(n) + ' ' if len(items_) > 1 else ''}{vw}: {crore_text(val)}".capitalize()
                         if len(items_) == 1 else f"Work {n} {vw}: {crore_text(val)}")
            note = f"Package {it['package']}" if it.get("package") and len(items_) > 1 else None
            facts_items.append(fact("bid_value" if typ == "lowest_bidder" else "contract_value", "inr", round(val), note))
            if it.get("duration_months"):
                lines.append(f"{'Work ' + str(n) + ': t' if len(items_) > 1 else 'T'}ime to build: "
                             f"{months_text(it['duration_months'])}")
            if it.get("km_from") is not None and it.get("km_to") is not None:
                lines.append(f"{'Work ' + str(n) + ': s' if len(items_) > 1 else 'S'}tretch: km "
                             f"{_trim(float(it['km_from']))} to km {_trim(float(it['km_to']))}")
            if it.get("mode"):
                lines.append(f"{'Work ' + str(n) + ': c' if len(items_) > 1 else 'C'}ontract mode: {it['mode']}")
            if it.get("balance_work"):
                lines.append(f"{'Work ' + str(n) + ': t' if len(items_) > 1 else 'T'}his is the balance (remaining) "
                             f"work of an earlier contract")
            if it.get("entity_id") and it.get("link_status") == "accepted":
                k = _entity_kind(it["entity_id"], it.get("entity_kind"))
                p = ctx.project(k, it["entity_id"])
                if p["id"] not in {x["id"] for x in projects}:
                    projects.append(p)
                    geoms.append(ctx.geometry(k, it["entity_id"]))
                    c = (ctx.card(k, it["entity_id"]) or {}).get("corridor")
                    if c and c.get("id"):
                        cp = ctx.project("corridor", c["id"], c.get("name"))
                        if cp["href"] and cp["id"] not in {x["id"] for x in projects}:
                            projects.append(cp)
            if it.get("quote") and it.get("quote_verified"):
                q = clean(re.sub(r"\s*…\s*", " … ", it["quote"]), 280)
                lines.append(f"In the {'filing' if filing else 'list'}'s own words: «{q}»")
        if not projects and first.get("agency") == "metro":
            c = _metro_city_for(ctx, " ".join(it.get("project") or "" for it in items_) + " " + agency)
            if c:
                projects.append(ctx.project("metro_city", c["slug"], c["name"]))
        for p in projects:
            lines.append(f"Project page on Kaam Chalu Hai: {p['name']}")
        if len(items_) > 1:
            lines.append(f"Number of works in this {'filing' if filing else 'list'}: {len(items_)}")
            lines.append(f"Combined value of the {len(items_)} works: {crore_text(total)}")
        if st_names:
            lines.append(f"State: {', '.join(st_names)}")
        d = iso10(first["event_date"])
        basis = first.get("date_basis")
        if filing:
            lines.append(f"Date of the company's filing to the stock exchanges: {date_text(d)}" if basis == "document_date"
                         else f"Date: {date_text(d)}")
            src = {"url": first["doc_url"], "label": clean(first.get("doc_title") or "Filing to BSE and NSE", 160),
                   "publisher": builder, "date": iso10(first.get("doc_date")) or d}
        else:
            lines.append(f"Letter of award date in NHAI's list: {date_text(d)}")
            src = {"url": first["doc_url"], "label": clean(first.get("doc_title") or "NHAI list of awarded projects", 160),
                   "publisher": "National Highways Authority of India (NHAI)", "date": iso10(first.get("doc_date")) or d}
        lines.append(f"Source: {src['publisher']}, {src['label']}")
        facts_items += [x for x in (fact("bidder" if typ == "lowest_bidder" else "builder", "text", builder) if builder else None,
                                    fact("agency", "text", agency) if agency else None, fact("date", "date", d)) if x]
        value_key = "bid_value" if typ == "lowest_bidder" else "contract_value"
        st = [slug(s) for s in st_names]
        if not st:
            for p in projects:
                c = ctx.card(p["kind"], p["id"]) or {}
                st += [slug(s) for s in ((c.get("plain") or {}).get("where") or {}).get("states") or []]
        sector = "metro" if first.get("agency") == "metro" or any(p["kind"] in ("metro", "metro_city") for p in projects) \
            else "rail" if any(p["kind"] == "rail" for p in projects) or re.search(r"(?i)rail", agency or "") else "road"
        out.append(Story(
            key=f"{typ}:{doc_id}:{first.get('entity_id') or ''}" if not filing else f"{typ}:{doc_id}",
            subject=f"{typ}:{','.join(sorted(p['id'] for p in projects)) or doc_id}", type=typ, sector=sector,
            states=sorted(set(st)), event_date=d, items=facts_items, lines=lines, sources=[src],
            panel=[value_key, "bidder" if typ == "lowest_bidder" else "builder", "date"],
            projects=projects, map=map_for(geoms, kind=sector, states=sorted(set(st))),
            weight=WEIGHT[typ] + min(3.0, total / 1e10)))
    return out


# ------------------------------------------------------------------------------------------------ the change feed
def _entries(ctx: Ctx) -> list[dict]:
    d = ctx.files.get("changes/recent.json") or {}
    return list(d.get("entries") or [])


def _status_key(e: dict) -> str | None:
    k = ((e.get("args") or {}).get("new") or {}).get("key") or ""
    return k.rsplit(".", 1)[-1] if k else None


def _entry_kind(e: dict) -> str:
    return {"state_expressway": "highway"}.get(e.get("kind") or "highway", e.get("kind") or "highway")


def _feed_source(e: dict, ctx: Ctx) -> dict:
    url = e.get("url")
    h = host(url)
    publisher = {
        "datalakeg.nhai.gov.in": "NHAI Data Lake (National Highways Authority of India)",
        "mospi.gov.in": "Ministry of Statistics and Programme Implementation (MoSPI)",
        "pib.gov.in": "Press Information Bureau (PIB)", "sansad.in": "Parliament of India (Lok Sabha)",
        "bucketapi.rajyasabha.digital": "Parliament of India (Rajya Sabha)",
        "nhai.gov.in": "National Highways Authority of India (NHAI)",
    }.get(h, h)
    label = {
        "datalakeg.nhai.gov.in": "Project record in the NHAI Data Lake",
        "mospi.gov.in": "Flash Report on central sector infrastructure projects",
        "pib.gov.in": "Press release", "sansad.in": "Answer in Parliament",
        "bucketapi.rajyasabha.digital": "Answer in Parliament",
    }.get(h, "Official record")
    d = iso10(e.get("date"))
    if h == "mospi.gov.in" and d and len(d) == 7:
        label = f"Flash Report on central sector infrastructure projects, {date_text(d)}"
    return {"url": url, "label": label, "publisher": publisher, "date": d}


def d_changes(ctx: Ctx) -> list[Story]:
    """status / schedule / cost / event entries of the change feed (official tier, first recorded in the window)."""
    groups: dict[tuple, list[dict]] = {}
    for e in _entries(ctx):
        if e.get("tier") != "official" or not e.get("url"):
            continue
        if not ctx.in_window(e.get("seen")) or not ctx.recent(e.get("date")):
            continue
        typ = None
        t = e.get("type")
        params = e.get("params") or {}
        if t == "status":
            typ = STATUS_TYPE.get(_status_key(e) or "")
        elif t == "event":
            typ = EVENT_TYPE.get(e.get("event") or "")
        elif t == "cost":
            try:
                pct = float(str(params.get("pct", "")).replace("+", ""))
            except ValueError:
                pct = None
            if pct is not None and abs(pct) >= float(ctx.d["cost_min_pct"]):
                typ = "cost_revised"
        elif t == "schedule":
            a = (e.get("args") or {})
            old, new = (a.get("old") or {}).get("v"), (a.get("new") or {}).get("v")
            if old and new:
                try:
                    delta = (_date_of(new) - _date_of(old)).days
                except ValueError:
                    delta = 0
                if delta >= int(ctx.d["delay_min_days"]):
                    typ = "delayed"
        if not typ:
            continue
        if not official_source(e["url"], e.get("event"), ctx.extra_hosts):
            ctx.skip("change: source host not official")
            continue
        # a figure is grouped across projects only to find the ones a source gives for a whole phase: those are
        # never a story fact (MoSPI's one cost for Namma Metro Phase 2's four lines, Surat's two lines)
        figure = t in ("cost", "schedule")
        gk = (typ, e["url"], e.get("date"), json.dumps(params, sort_keys=True, ensure_ascii=False),
              "" if figure else e["id"])
        groups.setdefault(gk, []).append(e)
    out = []
    for (typ, url, d, _, _pid), es in groups.items():
        if len({e["id"] for e in es}) > 1:
            ctx.skip(f"{typ}: one phase-level figure shared by {len(es)} projects (not a story fact)")
            continue
        es.sort(key=lambda x: x.get("id") or "")
        e0 = es[0]
        a = e0.get("args") or {}
        params = e0.get("params") or {}
        projects, geoms = [], []
        for e in es:
            k = _entry_kind(e)
            p = ctx.project(k, e["id"], e.get("name"))
            projects.append(p)
            geoms.append(ctx.geometry(k, e["id"]))
        if len(projects) == 1:
            for cid in (e0.get("in") or [])[:1]:
                cp = ctx.project("corridor", cid)
                if cp["href"]:
                    projects.append(cp)
        sector = KIND_SECTOR.get(_entry_kind(e0)) or "road"
        st = sorted({s for e in es for s in e.get("states") or []})
        src = _feed_source(e0, ctx)
        lines = [f"Story type: {LABEL[typ]}"]
        if len(es) == 1:
            lines.append(f"Project: {projects[0]['name']}")
        else:
            lines.append("Projects (the source gives one figure for all of them): " + "; ".join(p["name"] for p in projects[:len(es)]))
        card = ctx.card(_entry_kind(e0), e0["id"]) or {}
        plain = card.get("plain") or {}
        what = (plain.get("what") or {}).get("text")
        if what and len(es) == 1:
            lines.append(f"What it is: {what}")
        where = (plain.get("where") or {}).get("text")
        if where and len(es) == 1:
            lines.append(f"Where: {where}")
        elif st:
            lines.append(f"State: {', '.join(ctx.state_name(s) for s in st)}")
        agency = card.get("agency_long") or card.get("agency_label")
        if isinstance(agency, str) and agency and agency not in ("metro", "rail"):
            lines.append(f"Agency: {agency}")
        items: list[dict] = []
        if isinstance(agency, str) and agency and agency not in ("metro", "rail"):
            items.append(fact("agency", "text", agency))
        if typ in ("work_started", "opened", "completed", "cancelled") and e0.get("type") == "status":
            lines.append(f"Status before: {params.get('old')}")
            lines.append(f"Status now: {params.get('new')}")
            lines.append(f"Recorded in the source on: {date_text(d)}" if d and len(d) == 10 else
                         f"Reported in the source for: {date_text(d)}")
            items += [fact("status_before", "msg", {**(a.get("old") or {}), "text": params.get("old")}),
                      fact("status_now", "msg", {**(a.get("new") or {}), "text": params.get("new")}),
                      fact("date", "date", d)]
            panel = ["status_now", "status_before", "date"]
        elif e0.get("type") == "event":
            words = {"opened": "Opened to traffic", "section_opened": "Section opened", "inauguration": "Inaugurated",
                     "opened_trial": "Opened on trial", "completion": "Completed", "termination": "Contract cancelled"}
            ev = e0.get("event")
            sec = (e0.get("params") or {}).get("section") or ((e0.get("text") or "").split(" opened on ")[0]
                                                               if ev == "section_opened" else None)
            lines.append(f"Event: {words.get(ev, ev)} on {date_text(d)}")
            if sec and ev == "section_opened":
                lines.append(f"Section: {sec}")
                items.append(fact("section", "text", sec))
            items.append(fact("date", "date", d))
            panel = [k for k in ("section", "date", "agency") if any(i["k"] == k for i in items)][:3]
        elif typ == "cost_revised":
            old = float(str(params["old"]).replace(",", "")) * 1e7
            new = float(str(params["new"]).replace(",", "")) * 1e7
            pct = float(str(params["pct"]).replace("+", ""))
            lines.append(f"Earlier cost: {crore_text(old)}")
            lines.append(f"Cost now: {crore_text(new)}")
            lines.append(f"Change: {'up' if pct > 0 else 'down'} {pct_text(pct)}")
            lines.append(f"Figure as of: {date_text(d)}")
            items += [fact("cost_before", "inr", round(old)), fact("cost_now", "inr", round(new)),
                      fact("cost_change", "pct", round(pct, 1)), fact("date", "date", d)]
            panel = ["cost_now", "cost_change", "cost_before"]
        else:  # delayed
            old, new = (a.get("old") or {}).get("v"), (a.get("new") or {}).get("v")
            lines.append(f"Earlier due date: {date_text(old)}")
            lines.append(f"New due date: {date_text(new)}")
            lines.append(f"Figure as of: {date_text(d)}")
            items += [fact("due_before", "date", old), fact("due_now", "date", new), fact("date", "date", d)]
            panel = ["due_now", "due_before", "date"]
        for p in projects:
            lines.append(f"Project page on Kaam Chalu Hai: {p['name']}")
        lines.append(f"Source: {src['publisher']}, {src['label']}" + (f", {date_text(src['date'])}" if src.get("date") and
                                                                       len(src["date"]) == 10 else ""))
        approx = bool(card.get("route_approx"))
        key_ids = ",".join(sorted(e["id"] for e in es))
        out.append(Story(
            key=f"{typ}:{key_ids}:{d}:{hashlib.sha1(json.dumps(params, sort_keys=True).encode()).hexdigest()[:8]}",
            subject=f"{FAMILY.get(typ, typ)}:{key_ids}", type=typ, sector=sector, states=st, event_date=d,
            items=items, lines=lines, sources=[src], panel=panel, projects=projects,
            map=map_for(geoms, kind=sector, states=st, approx=approx), weight=WEIGHT[typ] + 0.2 * len(es)))
    return out


# ------------------------------------------------------------------------------------------------ newly late
def d_late(ctx: Ctx) -> list[Story]:
    d = ctx.files.get("projects.min.json") or {}
    out = []
    for r in d.get("rows") or []:
        late = r.get("late_by_days")
        if not late or not (0 < late <= ctx.days) or r.get("status") != "under_construction" or r.get("wc") != "construction":
            continue
        if (r.get("cost_cr") or 0) < float(ctx.d["late_min_cost_cr"]):
            ctx.skip("newly_late: cost below the threshold")
            continue
        due = iso10(r.get("scheduled_completion"))
        if not due:
            continue
        card = ctx.card("highway", r["id"]) or {}
        status = card.get("status") or {}
        src0 = card.get("source") or {}
        url = src0.get("url")
        if not official_source(url, None, ctx.extra_hosts):
            ctx.skip("newly_late: source not official")
            continue
        p = ctx.project("highway", r["id"])
        projects = [p]
        c = card.get("corridor") or {}
        if c.get("id"):
            cp = ctx.project("corridor", c["id"], c.get("name"))
            if cp["href"]:
                projects.append(cp)
        plain = card.get("plain") or {}
        agency = card.get("agency_long") or r.get("agency")
        lines = [f"Story type: {LABEL['newly_late']} (the scheduled completion date passed while the work is still being built)",
                 f"Project: {p['name']}"]
        if (plain.get("what") or {}).get("text"):
            lines.append(f"What it is: {plain['what']['text']}")
        if (plain.get("where") or {}).get("text"):
            lines.append(f"Where: {plain['where']['text']}")
        lines.append(f"Agency: {agency}")
        lines.append(f"Scheduled completion date: {date_text(due)}")
        lines.append("Status: being built")
        if r.get("progress_pct") is not None:
            lines.append(f"Work done as last reported: {_trim(round(float(r['progress_pct']), 1))}%")
        if r.get("cost_cr"):
            lines.append(f"Project cost: {crore_text(float(r['cost_cr']) * 1e7)}")
        if status.get("late_caveat"):
            lines.append(f"Caveat: the date is {status['late_caveat']}")
        for pp in projects:
            lines.append(f"Project page on Kaam Chalu Hai: {pp['name']}")
        src = {"url": url, "label": src0.get("label") or "Project record",
               "publisher": "National Highways Authority of India (NHAI)" if "nhai" in host(url) else host(url),
               "date": iso10(src0.get("snapshot_date"))}
        lines.append(f"Source: {src['publisher']}, {src['label']}" + (f", record read on {date_text(src['date'])}" if src["date"] else ""))
        items = [fact("due", "date", due), fact("agency", "text", agency)]
        if r.get("progress_pct") is not None:
            items.append(fact("progress", "pct", round(float(r["progress_pct"]), 1)))
        if r.get("cost_cr"):
            items.append(fact("contract_value", "inr", round(float(r["cost_cr"]) * 1e7)))
        st = [slug(s) for s in r.get("states") or ([r["state"]] if r.get("state") else [])]
        out.append(Story(
            key=f"late:{r['id']}:{due}", subject=f"late:{r['id']}", type="newly_late", sector="road", states=st,
            event_date=due, items=items, lines=lines, sources=[src],
            panel=[k for k in ("due", "progress", "agency") if any(i["k"] == k for i in items)],
            projects=projects, map=map_for([card.get("geometry")], kind="highway", states=st,
                                           approx=bool(card.get("route_approx"))),
            weight=WEIGHT["newly_late"] + min(2.0, (r.get("cost_cr") or 0) / 2000)))
    return out


# ------------------------------------------------------------------------------------------------ newsrooms
def _city_of(ctx: Ctx, text: str) -> dict | None:
    return _metro_city_for(ctx, text)


def match_metro_line(ctx: Ctx, city: dict | None, text: str) -> list[dict]:
    """Our metro line pages a post is about: lines of its city whose two ends (or colour and phase) the text names."""
    if not city:
        return []
    rows = (ctx.files.get("metro/lines.min.json") or {}).get("rows") or []
    low = text.lower()
    hits = []
    for r in rows:
        rc = slug(r.get("city") or "")
        if not rc or not (rc == city.get("slug") or city.get("slug", "").startswith(rc) or rc.startswith(city.get("slug", "@"))
                          or (r.get("state") and r.get("state") == city.get("state"))):
            continue
        card = ctx.card("metro", r["id"]) or {}
        ends = [e for e in ((card.get("facts") or {}).get("termini") or []) if e and e != "several"]
        if len(ends) >= 2 and all(re.search(r"\b" + re.escape(e.lower().split(" (")[0]) + r"\b", low) for e in ends[:2]):
            hits.append(r)
    return hits


def d_newsroom(ctx: Ctx, *, sample_ids: Iterable[str] = (), fetch=None) -> list[Story]:
    """Posts of the newsrooms in config/news.toml [[newsroom]] (news_press, corp = the newsroom's key): a construction
    milestone (TBM factory acceptance / launch / breakthrough, girder, trainset, trial run) is a `milestone` story; a
    public body's other release a `press_release`. `sample_ids`: posts to use whatever their date (a sample)."""
    if ctx.engine is None:
        return []
    from .sources import newsrooms as NR
    rooms = {r["key"]: r for r in NR.load()}
    if not rooms:
        return []
    with ctx.engine.connect() as conn:
        if not _has_table(conn, "news_press"):
            return []
        rows = _q(conn, "select * from news_press")
    out = []
    sample = set(sample_ids)
    for r in rows:
        room = rooms.get(r["corp"])
        if not room:
            continue
        when = iso10(r.get("published")) or iso10(r.get("first_seen_at"))
        if r["id"] not in sample and not (ctx.in_window(when) and ctx.recent(when)):
            continue
        kind = NR.milestone_kind(r["title"])
        typ = "milestone" if kind else ("press_release" if room.get("kind") == "public_body" else None)
        if not typ:
            continue
        text = ""
        if fetch is not None:
            try:
                text = fetch(r["url"])
            except Exception:  # noqa: BLE001 - the title alone still makes the story
                text = ""
        city = _city_of(ctx, r["title"] + " " + text[:3000])
        lines_ = match_metro_line(ctx, city, r["title"] + " " + text)
        projects = [ctx.project("metro", x["id"], x.get("name")) for x in lines_[:3]]
        if not projects and city:
            projects = [ctx.project("metro_city", city["slug"], city["name"])]
        st = sorted({slug(x.get("state")) for x in lines_ if x.get("state")}) or (
            [slug(city["state"])] if city and city.get("state") else [])
        title = clean(r["title"], 300)
        lines = [f"Story type: {LABEL[typ]}" + (f" ({kind.replace('_', ' ')})" if kind else ""),
                 f"Published by: {room['name']}, on its own newsroom ({room.get('kind', '').replace('_', ' ')})",
                 f"Title of the release: {title}",
                 f"Date of the release: {date_text(when)}"]
        for p in projects:
            lines.append(f"Project page on Kaam Chalu Hai: {p['name']}")
        src = {"url": r["url"], "label": title, "publisher": room["name"], "date": when}
        lines.append(f"Source: {room['name']}, its own release")
        geoms = [ctx.geometry(p["kind"], p["id"]) for p in projects if p["kind"] == "metro"]
        story = Story(key=f"newsroom:{r['id']}", subject=f"newsroom:{r['id']}", type=typ, sector="metro" if city else "rail",
                      states=st, event_date=when, items=[fact("release", "text", title),
                                                         fact("agency", "text", room["name"]), fact("date", "date", when)],
                      lines=lines, sources=[src], panel=["agency", "date"], projects=projects,
                      map=map_for(geoms, kind="metro", states=st), weight=WEIGHT.get(typ, 5))
        story.material = [{"url": r["url"], "title": title, "date": when, "tier": "filing", "publisher": room["name"],
                           "text": text[:6000]}] if text else []
        out.append(story)
    return out


# ------------------------------------------------------------------------------------------------ all
DETECTORS = (("tender", d_tenders), ("tender_extended", d_extensions), ("bids_closed", d_bids_closed), ("awards", d_awards),
             ("changes", d_changes), ("newly_late", d_late), ("newsrooms", d_newsroom))


def no_private_names(s: Story) -> bool:
    """No story leads with a withheld private name: a "[name withheld]" title never reaches a headline (the writer
    is told; the check refuses it), and an award to a possible individual is not a story."""
    for it in s.items:
        if it["k"] in ("builder", "bidder") and NM.public(it["v"])[0] is None:
            return False
    return True


def detect(ctx: Ctx, only: Iterable[str] | None = None) -> list[Story]:
    stories: list[Story] = []
    for name, fn in DETECTORS:
        if only and name not in only:
            continue
        stories.extend(fn(ctx))
    out, seen_keys, seen_family = [], set(), {}
    for s in sorted(stories, key=lambda s: (-s.weight, s.key)):
        if s.key in seen_keys or not no_private_names(s):
            continue
        fam = s.family
        ids = tuple(sorted(p["id"] for p in s.projects if p["kind"] != "corridor"))
        if fam and ids:
            k = (fam, ids)
            if k in seen_family:
                ctx.skip(f"{s.type}: same {fam} event of the same project as another story")
                continue
            seen_family[k] = s.key
        seen_keys.add(s.key)
        out.append(s)
    cap = int(ctx.d["max_stories"])
    if len(out) > cap:
        ctx.skip_count = len(out) - cap
        out = out[:cap]
    return out


def counts(stories: list[Story]) -> dict[str, int]:
    c: dict[str, int] = {}
    for s in stories:
        c[s.type] = c.get(s.type, 0) + 1
    return dict(sorted(c.items(), key=lambda kv: -kv[1]))


# ------------------------------------------------------------------------------------------------ our facts in full
# a "re-tender" read from a consultancy tender (the Authority Engineer's, a supervision consultant's) is not a re-tender
# of the works (found 09-Dec-2026 on Vadodara–Mumbai Expressway Package VIII: "CS for AE ... 2nd Call")
CONSULTANCY_TITLE = re.compile(r"(?i)\bcs\s+for\s+(?:ae|ie)\b|authority'?s? engineer|independent engineer|"
                               r"\bconsultan|supervision|proof consultan|\bdpr\b|detailed project report")


def _fact(claim: str, date_: str | None, url: str | None, name: str | None, tier: str = "official") -> dict:
    return {"claim": claim, "date": date_, "source_url": url, "source_name": name, "tier": tier}


def _tier_of(url: str | None, ctx: Ctx) -> str:
    if not url:
        return "official"
    if official_source(url, None, ctx.extra_hosts):
        return "official"
    if any(host(url) == c or host(url).endswith("." + c) for c in company_hosts()):
        return "filing"
    return "news"


def project_facts(ctx: Ctx, story: Story, limit: int = 60) -> list[dict]:
    """Everything the tracker holds about the story's projects, as dated, sourced claims for the researcher and the
    writer: the record (status, length, cost, progress, dates), the sourced events (consultancy re-tenders left out),
    the tender history and, for a corridor package, its neighbours."""
    out: list[dict] = []
    for p in story.projects:
        if p["kind"] in ("metro_city",):
            continue
        card = ctx.card(p["kind"], p["id"]) or {}
        if not card:
            continue
        src = card.get("source") or {}
        rec_url = src.get("url")
        rec_name = src.get("label") or "Project record"
        f = card.get("facts") or {}
        st = card.get("status") or {}
        name = p["name"]
        if p["kind"] == "corridor":
            pk = [x for x in card.get("packages") or [] if x.get("package_label")]
            for x in pk[:24]:
                bits = [f"{name} {x['package_label']}"]
                if x.get("km_from") is not None and x.get("km_to") is not None:
                    bits.append(f"km {_trim(float(x['km_from']))} to km {_trim(float(x['km_to']))}")
                if x.get("length_km"):
                    bits.append(f"{_trim(round(float(x['length_km']), 3))} km")
                if x.get("status_label"):
                    bits.append(f"status in the record: {x['status_label'].lower()}")
                if x.get("cost_cr"):
                    bits.append(f"cost {crore_text(float(x['cost_cr']) * 1e7)}")
                out.append(_fact("; ".join(bits), None, rec_url, rec_name))
            continue
        bits = []
        if f.get("length_km"):
            bits.append(f"length {_trim(round(float(f['length_km']), 3))} km")
        if f.get("lanes"):
            bits.append(f"{f['lanes']} lanes")
        if f.get("stations"):
            bits.append(f"{int(f['stations'])} stations")
        if f.get("termini") and f["termini"] != ["several"]:
            bits.append("from " + " to ".join(f["termini"]))
        if f.get("mode_raw"):
            bits.append(f"contract mode {f['mode_raw']}")
        if f.get("scheme"):
            bits.append(f"scheme {f['scheme']}")
        if f.get("field_type"):
            bits.append(f"{f['field_type'].lower()} project")
        if f.get("corp"):
            bits.append(f"built by {f['corp']}")
        if bits:
            out.append(_fact(f"{name}: " + ", ".join(bits), src.get("snapshot_date"), rec_url, rec_name))
        if st.get("label"):
            line = f"{name}: status in the record: {st['label'].lower()}" + (f" (as written: {st['raw']})" if st.get("raw") else "")
            out.append(_fact(line, src.get("snapshot_date"), rec_url, rec_name))
        if st.get("late_text"):
            out.append(_fact(f"{name}: {st['late_text']}", src.get("snapshot_date"), rec_url, rec_name))
        ss = st.get("source")  # metro: {quote, url, ...}; rail keeps a source key ("rail_sansad") and source_url
        ss = ss if isinstance(ss, dict) else {}
        if ss.get("quote") and ss.get("url"):
            out.append(_fact(f"{name}: the source's row reads: {clean(ss['quote'], 300)}", iso10(ss.get("date")),
                             ss["url"], ss.get("title") or host(ss["url"]), _tier_of(ss["url"], ctx)))
        for proj in (card.get("metro") or {}).get("projects") or []:
            cps = proj.get("completion_period_source") or {}
            if cps.get("quote") and cps.get("url"):
                out.append(_fact(f"{name}: {clean(cps['quote'], 240)}", iso10(cps.get("date")), cps["url"],
                                 cps.get("title") or host(cps["url"]), _tier_of(cps["url"], ctx)))
            for cl in proj.get("cost_lineage") or []:
                if cl.get("cost_cr"):
                    out.append(_fact(f"{name}: {cl.get('kind') or 'cost'} cost {crore_text(float(cl['cost_cr']) * 1e7)}"
                                     + (f" ({cl['basis_text']})" if cl.get("basis_text") else ""), iso10(cl.get("as_of")),
                                     None, None))
        mrow = None
        for r in (ctx.files.get("projects.min.json") or {}).get("rows") or []:
            if r.get("id") == p["id"]:
                mrow = r
                break
        if mrow:
            if mrow.get("cost_cr"):
                out.append(_fact(f"{name}: project cost in the record {crore_text(float(mrow['cost_cr']) * 1e7)}",
                                 src.get("snapshot_date"), rec_url, rec_name))
            if mrow.get("progress_pct") is not None:
                out.append(_fact(f"{name}: work done in the record {_trim(round(float(mrow['progress_pct']), 2))}%",
                                 src.get("snapshot_date"), rec_url, rec_name))
            if mrow.get("scheduled_completion"):
                out.append(_fact(f"{name}: scheduled completion date in the record {date_text(mrow['scheduled_completion'])}",
                                 src.get("snapshot_date"), rec_url, rec_name))
        for e in card.get("events") or []:
            d = iso10(e.get("date"))
            srcs = e.get("sources") or []
            url = e.get("source_url") or (srcs[0].get("url") if srcs else None)
            if not d or not url:
                continue
            quote = e.get("quote") or (srcs[0].get("quote") if srcs else None)
            if e.get("type") == "retender" and quote and CONSULTANCY_TITLE.search(quote):
                continue  # a consultancy tender, not a re-tender of the works
            if (e.get("date_kind") == "planned") or str(e.get("title") or "").startswith("Completion (planned)"):
                what = f"planned completion {date_text(d)}"
            else:
                what = f"{e.get('title')} ({date_text(d)})"
            claim = f"{name}: {what}"
            ex = e.get("extra") or {}
            if ex.get("claim"):
                claim += f": {clean(ex['claim'], 240)}"
            elif quote:
                claim += f"; the source says: «{clean(quote, 220)}»"
            out.append(_fact(claim, d, url, (srcs[0].get("title") if srcs else None) or host(url), _tier_of(url, ctx)))
        for t in card.get("tenders") or []:
            title = clean(((t.get("title_plain") or {}).get("en")) or t.get("title"), 220)
            if not title:
                continue
            kind = t.get("kind") or t.get("work") or ""
            d = iso10(t.get("date") or t.get("published"))
            aw = t.get("award") or {}
            bits = [f"{name}: tender or contract record ({t.get('entry') or 'tender'}): {title}"]
            if t.get("status"):
                bits.append(f"status {t['status']}")
            if kind == "consultancy" or CONSULTANCY_TITLE.search(title):
                bits.append("this is a consultancy tender, not the works contract")
            if t.get("closing_current"):
                bits.append(f"bids due {date_text(iso10(t['closing_current']))}")
            if aw.get("contractor") and NM.public(aw["contractor"])[0]:
                bits.append(f"contractor {aw['contractor']}")
            if aw.get("amount_cr"):
                bits.append(f"amount {crore_text(float(aw['amount_cr']) * 1e7)}")
            url = t.get("url") or aw.get("source_url")
            out.append(_fact("; ".join(bits), d, url, aw.get("source_label") or host(url), _tier_of(url, ctx)))
    seen, res = set(), []
    for x in out:
        k = x["claim"]
        if k not in seen:
            seen.add(k)
            res.append(x)
    return res[:limit]
