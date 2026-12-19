"""Change feed for the citizen site ("Follow"): changes/recent.json and RSS 2.0 feeds, from the exported cards.

    uv run python -m infra_tracker.changes_export --out app/public/data      # standalone, reads the exported cards
    inside `tracker citizen-export`: build_files(result["files"], today) before the write (see citizen_export.main)

What counts as a change (the last WINDOW_DAYS days, newest first). Every entry has a source URL; nothing without one:
  status    a status change in a registry: NHAI / MoRTH / NHIDCL and state agencies (NHAI Data Lake / agency pages),
            metro (the metro pipeline's sourced status), rail (Lok Sabha answers, PIB). Plain words ("being built").
  schedule  a scheduled / target completion date moved (an old and a new date both published)
  cost      a cost figure changed: the same field and basis is comparable (with the %); a metro figure whose scope
            changed in the same snapshot says "not comparable" and gives no %
  progress  work done jumped by PROGRESS_JUMP points or more
  event     a verified opening, trial opening, inauguration, completion, contract award, lowest bid, termination or
            re-tender of a highway / corridor / state expressway (the site's evidence gate, app/DESIGN.md "Evidence",
            ported from app/scripts/prepare-extra.mjs `firmEvent`); a metro section opened; a metro contract signed
            (the corporation's awarded-tenders page, line-level rows); a rail section reported commissioned
  tender    a new live tender linked to the project (once listed, it stays while it is in the window)

`seen` (the day this tracker first recorded an entry; the site's "N updates since your last visit" compares it with
the reader's marker) comes from a small ledger, LEDGER (data/changes_seen.json, never published): the backend's own
event rows are re-created on every run, so their timestamps cannot say when a fact first appeared. Registry changes
use their snapshot date. On the first run, without a ledger, an entry is "seen" on its own date, but never before the
tracker's first snapshot.

Files (contract: app/public/data/DATA_CONTRACT.md, "Changes and feeds"):
  changes/recent.json      every entry, newest first (split into changes/<YYYY-MM>.json when over SIZE_BUDGET)
  feeds/all.xml            the whole site (the newest FEED_MAX items)
  feeds/state/<slug>.xml   one per state / UT with projects
  feeds/c/<slug>.xml       one per corridor with 2+ works packages or of kind expressway, and per state expressway
No LLM, no network: it only reads the export.
"""

from __future__ import annotations

import argparse
import email.utils
import hashlib
import json
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Mapping
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr
from zoneinfo import ZoneInfo

from . import config, plain
from . import names as NM
from .registry import REGISTER_LAYERS

WINDOW_DAYS = 120
PROGRESS_JUMP = 10.0
SIZE_BUDGET = 300_000  # bytes of changes/recent.json before older months move to their own files
FEED_MAX = 250  # items per feed
TENDER_TITLE_MAX = 110
AWARD_WHAT_MAX = 90
LEDGER = config.DATA_DIR / "changes_seen.json"
LEDGER_KEEP_DAYS = 150  # a ledger key outlives its entry, so a fact that drops out for a day is not "new" again
SITE_URL = os.environ.get("SITE_URL", "https://kaam-chalu-hai.pages.dev").rstrip("/")  # the Pages project (daily.sh)
IST = ZoneInfo("Asia/Kolkata")
CONTRACT_NOTE = "changes 1.0"
KINDS = ("highway", "corridor", "state_expressway", "metro", "rail")
TYPES = ("status", "schedule", "cost", "progress", "event", "tender")
EVENT_TYPES = ("opened", "opened_trial", "inauguration", "completion", "award", "bid_l1", "termination", "retender")
HW_AGENCIES = ("NHAI", "MoRTH", "NHIDCL")
INDEX = "changes/recent.json"


# ---------------------------------------------------------------------------
# the evidence gate (a port of firmEvent / nameStems in app/scripts/prepare-extra.mjs; tests compare the two)
# ---------------------------------------------------------------------------

FIRM_CONFIDENCE = 0.8
_GENERIC = set((
    "expressway expressways exp economic national corridor corridors inter route routes highway highways greenfield "
    "brownfield access controlled section sections package packages pkg phase nh ne km kms from to of the and a an in "
    "on at by for with lane lanes laning road roads new project projects development four six eight two 2l 4l 6l 8l ps "
    "paved shoulder shoulders spur balance work works construction upgradation gradation rehabilitation widening "
    "strengthening improvement state bharatmala pariyojana link via mode epc ham bot dbfot side i ii iii iv v vi vii "
    "viii ix x xi xii xiii xiv xv xvi xvii xviii xix xx part ch design vill village start end bypass").split())
_ON_WORDS = {"on", "along", "near", "across", "over", "under", "at", "beside", "alongside"}
_NUMERIC = re.compile(r"\d+[a-z]?")
_TITLE_VERBS = (
    (re.compile(r"inaugurat|dedicat|\bopens?\b|opened|throws open|open to traffic|complet", re.I),
     ("inauguration", "opened", "opened_trial", "completion")),
    (re.compile(r"trial|testing", re.I), ("opened_trial", "opened")),
    (re.compile(r"foundation", re.I), ("foundation_stone",)),
    (re.compile(r"approves?|approval|sanction", re.I), ("sanction", "cost_revision")),
    (re.compile(r"\bawards?\b|awarded|letter of award", re.I), ("award", "appointed_date")),
    (re.compile(r"\bbids?\b|tender|terminat", re.I), ("termination", "retender", "bid_l1")),
    (re.compile(r"\bL-?1\b|lowest bidder|emerged lowest", re.I), ("bid_l1",)),
)


def _tokens(s) -> list[str]:
    s = unicodedata.normalize("NFKD", str(s if s is not None else ""))
    s = re.sub("[̀-ͯ]", "", s).lower().replace("&", " and ")
    return [t for t in re.split(r"[^a-z0-9]+", s) if t]


def _keep(t: str) -> bool:
    return len(t) > 1 and t not in _GENERIC and not _NUMERIC.fullmatch(t)


def name_stems(names: Iterable) -> dict:
    """Name stems (two or more place words) and acronyms (VME, DME) that identify an entity in a release title."""
    phrases, acr = [], []
    for raw in names:
        if not raw:
            continue
        name = str(raw).strip()
        if re.fullmatch(r"[A-Z]{3,5}", name):
            if name not in acr:
                acr.append(name)
            continue
        cut = re.split(r"\(|\[| from | km\b|,", name, flags=re.I)[0]
        st = [t for t in _tokens(cut) if _keep(t)]
        if len(st) >= 2 and " ".join(st) not in phrases:
            phrases.append(" ".join(st))
    return {"phrases": phrases, "acr": acr}


def _names_in(text: str | None, stems: dict) -> bool:
    if not text:
        return False
    all_ = _tokens(text)
    keep = [(t, i) for i, t in enumerate(all_) if _keep(t)]
    flat = [k[0] for k in keep]
    for p in stems["phrases"]:
        pt = p.split(" ")
        for i in range(len(flat) - len(pt) + 1):
            if any(flat[i + j] != w for j, w in enumerate(pt)):
                continue
            at = keep[i][1]
            before = all_[max(0, at - 3):at]
            if any(w in _ON_WORDS for w in before) or re.search(r"\bpart of\b", " ".join(before)):
                continue
            return True
    return any(re.search(r"\b" + re.escape(a) + r"\b", text) for a in stems["acr"])


def _title_fits(title: str, etype: str) -> bool:
    said = [types for rx, types in _TITLE_VERBS if rx.search(title)]
    if not said or etype == "status_under_construction":
        return True
    return any(etype in types for types in said)


def firm_event(e: dict, stems: dict, chain_stems: dict | None = None) -> str | None:
    """Why a sourced event may feed the story: 'curated' | 'tender' | 'confidence' | 'pib_title' | None."""
    if e.get("curated") or e.get("extractor") == "curated":
        return "curated"
    if (e.get("confidence") or 0) >= FIRM_CONFIDENCE:
        return "tender" if e.get("extractor") == "tender" else "confidence"
    use = stems
    if e.get("inherited_from") and chain_stems:
        use = {"phrases": stems["phrases"] + chain_stems["phrases"], "acr": stems["acr"] + chain_stems["acr"]}
    srcs = e.get("sources") or [{"source": e.get("source"), "title": None, "quote": e.get("quote"),
                                 "quote_verified": e.get("quote_verified")}]
    etype = e.get("type") or re.sub(r"^enrich_", "", str(e.get("event_type") or ""))
    for s in srcs:
        if s.get("source") != "pib" or s.get("quote_verified") is False:
            continue
        if s.get("title") and _names_in(s["title"], use) and _title_fits(s["title"], etype):
            return "pib_title"
    return None


# ---------------------------------------------------------------------------
# titles (a short form of humanTitle in app/scripts/prepare-views.mjs)
# ---------------------------------------------------------------------------

def _norm_key(s) -> str:
    s = re.sub("[̀-ͯ]", "", unicodedata.normalize("NFKD", str(s or ""))).lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def corridor_short(name: str | None) -> str:
    s = re.sub(r"\s*\((?:NH|NE|SH)[-\s]?[^)]*\)\s*$", "", str(name or ""), flags=re.I).strip()
    if s.count("(") > s.count(")"):
        s = s[:s.rfind("(")].strip()
    return s


def package_word(label: str | None) -> str | None:
    if not label:
        return None
    m = re.fullmatch(r"(?:pkg|package)\s*[-–]?\s*0*([0-9]+[A-Z]?|[IVX]+[AB]?|[AB])", str(label).strip(), re.I)
    if m:
        return plain.t("changes.name.package", n=m.group(1).upper())  # "Package {n}" (2.19: keyed)
    s = re.fullmatch(r"section\s*0*(\d+)", str(label).strip(), re.I)
    return plain.t("changes.name.section", n=s.group(1)) if s else None


def short_name(name: str | None, limit: int = 70) -> str:
    s = re.split(r"\s+from\s+(?:km|ch)|\s+\[|\(\s*(?:pkg|package|phase)|\s+km\.?\s*\d", str(name or ""), flags=re.I)[0]
    s = " ".join(s.split())
    return s if len(s) <= limit else re.sub(r"\s+\S*$", "", s[:limit - 3]) + "…"


def human_title(official: str | None, corridor: dict | None) -> str:
    word = package_word((corridor or {}).get("package_label"))
    cname = corridor_short((corridor or {}).get("name"))
    return plain.t("changes.name.package_of", corridor=cname, package=word) if word and cname else short_name(official)


def _clip(s: str | None, n: int) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else re.sub(r"\s+\S*$", "", s[:n - 1]) + "…"


def _slug(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def href(kind: str, pid: str) -> str:
    """The page an entry belongs to (as app/src/lib/paths.ts builds it)."""
    if kind == "corridor":
        return f"/c/{pid.removeprefix('corridor-')}/"
    if kind == "metro":
        return f"/m/{pid}/"
    if kind == "rail":
        return f"/r/{pid}/"
    return f"/p/{pid}/"


# ---------------------------------------------------------------------------
# reading the export: the in-memory result (rel path -> obj | bytes) or a directory
# ---------------------------------------------------------------------------

class Files:
    def __init__(self, files: Mapping[str, object] | None = None, root: Path | None = None):
        self.files, self.root = files, Path(root) if root else None

    def get(self, rel: str):
        if self.files is not None and rel in self.files:
            v = self.files[rel]
            return json.loads(v) if isinstance(v, (bytes, bytearray, str)) else v
        if self.root is not None and (self.root / rel).is_file():
            try:
                return json.loads((self.root / rel).read_text(encoding="utf-8"))
            except ValueError:
                return None
        return None

    def names(self, prefix: str, suffix: str = ".json") -> list[str]:
        out = set()
        if self.files is not None:
            out |= {k for k in self.files if k.startswith(prefix) and k.endswith(suffix)}
        if self.root is not None and (self.files is None or not out):
            base = self.root / prefix
            if base.is_dir():
                out |= {str(p.relative_to(self.root)) for p in base.rglob("*" + suffix)}
        return sorted(out)


# ---------------------------------------------------------------------------
# dates
# ---------------------------------------------------------------------------

def _d10(v) -> str | None:
    s = str(v or "")[:10]
    return s if re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", s) else None


def _in_window(d: str | None, start: str, today: str) -> bool:
    """`d` is YYYY-MM-DD or YYYY-MM; a month counts when any of its days is in the window."""
    if not d:
        return False
    if len(d) == 7:
        return start[:7] <= d <= today[:7]
    return start <= d <= today


def _rfc822(d: str) -> str:
    y, m, *rest = (int(x) for x in d.split("-"))
    return email.utils.format_datetime(datetime(y, m, rest[0] if rest else 1, 6, 30, tzinfo=IST))


# ---------------------------------------------------------------------------
# sentences
# ---------------------------------------------------------------------------

NO_STATUS = ("not_confirmed", "not_published", None, "")
# who stands behind an entry (contract 2.18):
#   "official"  a government / agency / PIB / Parliament / tender-portal / stock-exchange page; and, for a contract
#               award only, the winning company's own investor-relations page (its exchange filing, hosts from
#               config/contractors.toml)
#   "reported"  anything else: a news site, a trade blog, a curated entry that cites one. Kept, with `reported_by`
#               (the outlet) and the words "reported by <outlet>, not yet confirmed officially", in a separate tier:
#               never a headline, so the home strip, /changes/ headlines and the RSS feeds do not carry it
_OFFICIAL_HOST = re.compile(r"(?:^|\.)(?:gov\.in|nic\.in|sansad\.in|nhidcl\.com|bseindia\.com|nseindia\.com|"
                            r"gujaratmetrorail\.com|chennaimetrorail\.org|delhimetrorail\.com|bmrc\.co\.in|"
                            r"kochimetro\.org|punemetrorail\.org|mahametro\.org|ncrtc\.in|nhsrcl\.in|rvnl\.org|"
                            r"ircon\.org|kride\.in|upeida\.up\.gov\.in|indianrailways\.gov\.in|"
                            # agencies whose own sites we read (tender lists, 17-Dec-2026): stories cite them
                            r"hridc\.co\.in|msrdc\.in|rites\.com|mpmetrorail\.com|konkanrailway\.com|mmrcl\.com|"
                            r"metrorailnagpur\.com|bhubaneswarmetro\.in|nprocure\.com|"
                            # state governments' own press-release portals (Maharashtra DGIPR, Mahasamvad: Cabinet
                            # committee decisions, 19-Dec-2026)
                            r"mahasamvad\.in|"
                            # the lenders' own project and procurement documents (AIIB for the Haryana Orbital Rail, ...)
                            r"aiib\.org|adb\.org|worldbank\.org|jica\.go\.jp|eib\.org|ndb\.int)$", re.I)
RAIL_OFFICIAL = ("rail_sansad", "rail_pib", "rail_official", "rail_budget", "rail_pinkbook")
TIER_RANK = {"official": 0, "reported": 1}
HEADLINE_TIERS = ("official",)
COMPANY_FILING_EVENTS = ("award",)  # what a company's own filing is official for
_COMPANY_HOSTS: frozenset | None = None


def _host(url: str | None) -> str:
    m = re.match(r"https?://([^/:?#]+)", str(url or ""))
    return re.sub(r"^www\.", "", m.group(1).lower()) if m else ""


def company_hosts() -> frozenset:
    """Hosts of the listed builders' own investor-relations pages (config/contractors.toml: site + listing_urls)."""
    global _COMPANY_HOSTS
    if _COMPANY_HOSTS is None:
        import tomllib
        hosts = set()
        try:
            data = tomllib.loads((config.REPO_ROOT / "config" / "contractors.toml").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        for c in data.get("company") or []:
            for u in [c.get("site"), *(c.get("listing_urls") or [])]:
                if _host(u):
                    hosts.add(_host(u))
        _COMPANY_HOSTS = frozenset(hosts)
    return _COMPANY_HOSTS


def event_tier(url: str | None, event: str | None) -> str:
    """The tier of a sourced event: official by its host, or (a contract award) on the winning company's own page."""
    if host_tier(url) == "official":
        return "official"
    h = _host(url)
    if event in COMPANY_FILING_EVENTS and h and any(h == c or h.endswith("." + c) for c in company_hosts()):
        return "official"
    return "reported"


def outlet(url: str | None) -> str:
    """How a reported entry names its source: the site's host without "www." (deshgujarat.com)."""
    return _host(url)


def reported_note(by: str) -> str:
    return plain.t("changes.reported", outlet=by)


def host_tier(url: str | None) -> str:
    try:
        host = (re.match(r"https?://([^/:?#]+)", str(url or "")) or [None, ""])[1]
    except (TypeError, IndexError):
        host = ""
    return "official" if host and _OFFICIAL_HOST.search(host) else "reported"


def mark_headlines(entries: list[dict]) -> int:
    """Sets `headline` on the entries the home strip, the /changes/ page and the RSS feeds show: an official
    source only (a "reported" entry is never a headline), the entry's own project (not one inherited from its corridor), and one entry per event: the
    same event of a project reported by two sources, or the same tender linked to two projects, counts once (the
    better tier wins, then the order given). Returns how many."""
    seen: dict[tuple, dict] = {}
    for e in sorted(entries, key=lambda e: TIER_RANK.get(e.get("tier"), 9)):
        e.pop("headline", None)
        if e.get("tier") not in HEADLINE_TIERS or e.get("via"):
            continue
        k = ("tender", e["tender"]) if e.get("tender") else (e["id"], e["type"], e.get("event") or e.get("tkey"),
                                                              e["date"])
        if k in seen:
            continue
        seen[k] = e
        e["headline"] = True
    return len(seen)


STATUS_FAMILY = {"highway": "hw", "corridor": "hw", "state_expressway": "hw", "metro": "metro", "rail": "rail"}


def _status_word(kind: str, key: str | None) -> str | None:
    k = f"changes.status.{STATUS_FAMILY[kind]}.{key}"
    return plain.t(k) if k in plain.strings() else None


def _msg(key: str, **params) -> dict:
    return {"tkey": key, "params": params, "text": plain.t(key, **params)}


def _cr(inr) -> str | None:
    return plain.fmt_cr(inr / 1e7) if isinstance(inr, (int, float)) else None


def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def registry_change(kind: str, e: dict, scope_changed_on: set[str]) -> tuple[str, dict] | None:
    """(type, message) for a registry event of a card, or None when it is not a change a reader follows."""
    et, x = e.get("event_type"), e.get("extra") or {}
    observed = _d10(x.get("observed_on")) or _d10(e.get("date"))
    if et == "registry_status_changed":
        o, n = x.get("old_status"), x.get("new_status")
        if kind in ("highway", "corridor", "state_expressway") and (o is None or n is None):
            o, n = plain.status_key(x.get("old")), plain.status_key(x.get("new"))
        o = o or (x.get("old") if kind in ("metro", "rail") else None)
        n = n or (x.get("new") if kind in ("metro", "rail") else None)
        wo, wn = _status_word(kind, o), _status_word(kind, n)
        if not wo or not wn or o == n:
            return None
        if o in NO_STATUS:
            return None  # the first status we read is not a change ("no status given -> partly open")
        if kind == "metro" and n in ("partly_open", "fully_open"):
            return None  # the opening itself is the entry (metro_section_opened, dated by the day it opened)
        return "status", _msg("changes.status", old=wo, new=wn)
    if et == "scheduled_completion_changed":
        o, n = _d10(x.get("old")), _d10(x.get("new"))
        if not o or not n or o == n:
            return None  # "set" or "removed" is not a move
        if x.get("correction"):
            return None  # another kind of source now leads (an official date over a news one): nobody re-dated the work
        return "schedule", _msg("changes.schedule.later" if n > o else "changes.schedule.earlier",
                                old=plain.fmt_date(o), new=plain.fmt_date(n))
    if et == "registry_cost_changed":
        o, n = _num(x.get("old")), _num(x.get("new"))
        if not o or not n or o == n:
            return None
        if kind == "metro" and observed in scope_changed_on:
            return "cost", _msg("changes.cost.not_comparable", old=_cr(o), new=_cr(n))
        pct = (n - o) / o * 100
        return "cost", _msg("changes.cost.up" if pct > 0 else "changes.cost.down", old=_cr(o), new=_cr(n),
                            pct=f"{pct:.1f}")
    if et == "progress_reported":
        o, n = _num(x.get("old")), _num(x.get("new"))
        if o is None or n is None or n - o < PROGRESS_JUMP:
            return None
        return "progress", _msg("changes.progress", old=plain.fmt_pct(o), new=plain.fmt_pct(n))
    if et == "metro_section_opened" and x.get("opening"):
        # a section a source says opened on a day (metro_registry.opening_events): its own words and km
        d = _d10(e.get("date")) or e.get("date")
        if x.get("km") is not None:
            return "event", _msg("metro.when.opened_km", section=x.get("section") or "", km=plain.fmt_km(x["km"]),
                                 date=plain.fmt_date(d))
        return "event", _msg("metro.when.opened", section=x.get("section") or "", date=plain.fmt_date(d))
    if et == "metro_section_opened":
        o, n = _num(x.get("old")), _num(x.get("new"))
        if n is None or (o is not None and n <= o):
            return None
        if not o:
            return "event", _msg("changes.metro.section_opened.first", new=plain.fmt_km(n))
        return "event", _msg("changes.metro.section_opened", old=plain.fmt_km(o), new=plain.fmt_km(n))
    if et == "rail_section_commissioned":
        m = re.match(r"Section (.+?) reported commissioned", e.get("title") or "")
        return "event", _msg("changes.rail.section_commissioned", date=plain.fmt_date(_d10(e.get("date"))),
                             section=m.group(1) if m else _clip(e.get("title"), 80))
    return None


def sourced_event(e: dict) -> dict | None:
    etype = e.get("type") or re.sub(r"^enrich_", "", str(e.get("event_type") or ""))
    if etype not in EVENT_TYPES or e.get("date_kind") == "planned":
        return None
    if etype == "completion" and e.get("date_kind") != "actual":
        return None
    d = _d10(e.get("date"))
    if not d:
        return None
    contractor = NM.public((e.get("extra") or {}).get("contractor"))[0]  # a company's name, or nothing
    key = f"changes.event.{etype}"
    m = _msg(key + ".with", date=plain.fmt_date(d), contractor=contractor) \
        if contractor and key + ".with" in plain.strings() else _msg(key, date=plain.fmt_date(d))
    if e.get("scope") == "section" and e.get("section"):
        # params keep `inner` (the inner key) and its params; `text` (2.19) is the inner sentence, so key + params
        # (+ args) re-render the whole line
        m = {"tkey": "changes.event.scoped", "params": {"inner": m["tkey"], **m["params"], "section": e["section"],
                                                       "text": m["text"]},
             "text": plain.t("changes.event.scoped", text=m["text"], section=e["section"])}
    return m


# ---------------------------------------------------------------------------
# build
# ---------------------------------------------------------------------------

def _key(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:12]


def load_ledger(path: Path | None) -> dict[str, str] | None:
    """{entry key: first-seen date}, or None when there is no ledger yet (the first run)."""
    if path is None or not Path(path).is_file():
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except ValueError:
        return None
    return {k: v for k, v in (data.get("seen") or {}).items() if isinstance(v, str)}


def save_ledger(path: Path, ledger: dict[str, str]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps({"note": "first-seen dates of change-feed entries (changes_export.py); not published",
                               "seen": dict(sorted(ledger.items()))}, ensure_ascii=False, indent=0), encoding="utf-8")
    os.replace(tmp, path)


def build_files(files: Mapping[str, object] | Files, today: date, *, ledger: dict[str, str] | None = None,
                site_url: str | None = None, window_days: int = WINDOW_DAYS) -> dict:
    """-> {"files": {rel: bytes}, "index_entry": {...}, "ledger": {...}, "stats": {...}}. Reads only the export."""
    src = files if isinstance(files, Files) else Files(files)
    site = (site_url or SITE_URL).rstrip("/")
    today_s = today.isoformat()
    start = (today - timedelta(days=window_days)).isoformat()
    index = src.get("index.json") or {}
    floor = (((index.get("freshness") or {}).get("nhai_datalake") or {}).get("first_snapshot_date")) or start
    first_run = ledger is None
    ledger = dict(ledger or {})

    def seen_of(key: str, d: str | None, exact: str | None = None) -> str:
        if exact:
            return exact
        if key in ledger:
            return ledger[key]
        if first_run:
            base = (d if d and len(d) == 10 else (d + "-01" if d else today_s))
            return min(max(base, floor), today_s)
        return today_s

    corridors_min = {r["id"]: r for r in (src.get("corridors.min.json") or {}).get("rows") or []}

    def ancestors(cid: str | None) -> list[str]:
        out = []
        while cid and cid in corridors_min and corridors_min[cid].get("parent") and len(out) < 8:
            cid = corridors_min[cid]["parent"]
            out.append(cid)
        return out

    entities: dict[str, dict] = {}
    entries: list[dict] = []
    stats = Counter()

    def add(ent: dict, typ: str, msg: dict, d: str, url: str | None, key: str, *, exact_seen: str | None = None,
            via: str | None = None, curated: bool = False, extra: dict | None = None, tier: str | None = None) -> None:
        if not url or not re.match(r"https?://", str(url)):
            stats["skipped_no_source"] += 1
            return
        seen = seen_of(key, d, exact_seen)
        if not (_in_window(d, start, today_s) or (curated and _in_window(seen, start, today_s))):
            return
        e = {"key": key, "id": ent["id"], "kind": ent["kind"], "type": typ, "date": d, "seen": seen,
             "text": msg["text"], "tkey": msg["tkey"], "params": msg["params"], "url": url, "name": ent["name"],
             "states": ent["states"], "tier": "official" if (tier or host_tier(url)) == "official" else "reported"}
        if e["tier"] == "reported":  # a separate tier: says who reported it, and that it is not yet official
            e["reported_by"] = outlet(url)
            e["reported_note"] = reported_note(e["reported_by"])  # strings: changes.reported {outlet}
            stats["reported"] += 1
        if ent.get("in"):
            e["in"] = ent["in"]
        if via:
            e["via"] = via
        if extra:
            e.update(extra)
        entries.append(e)
        stats[f"{ent['kind']}.{typ}"] += 1

    # highway, corridor and state-expressway cards
    for rel in src.names("projects/"):
        c = src.get(rel)
        if not isinstance(c, dict) or not c.get("id"):
            continue
        cid = c["id"]
        if (c.get("source") or {}).get("layer") in REGISTER_LAYERS:
            continue  # a project only another register lists: on the site without a page, so no entry links to it
        is_corr = c.get("type") == "corridor" or cid.startswith("corridor-")
        kind = "corridor" if is_corr else ("state_expressway" if c.get("sx") or c.get("agency") not in HW_AGENCIES
                                           else "highway")
        if is_corr:
            parent = corridors_min.get((c.get("parent") or {}).get("id")) if c.get("parent") else None
            pkeys = {_norm_key(x) for x in ([parent["name"], *(parent.get("aliases") or [])] if parent else [])}
            names = [c.get("name"), *[a for a in c.get("aliases") or [] if _norm_key(a) not in pkeys]]
            chain_names = [parent["name"], *(parent.get("aliases") or [])] if parent else []
            ent = {"id": cid, "kind": kind, "name": corridor_short(c.get("name")) or c.get("name") or cid,
                   "states": [_slug(s) for s in c.get("states") or []], "in": ancestors(cid),
                   "state_names": c.get("states") or []}
        else:
            chain = (c.get("corridor") or {}).get("chain") or []
            names = [c.get("name"), c.get("package_name")]
            chain_names = [n for x in chain for n in [x.get("name"), *((corridors_min.get(x.get("id")) or {})
                                                                        .get("aliases") or [])]]
            sx_parent = ((c.get("sx") or {}).get("parent") or {}).get("id")
            where = (c.get("plain") or {}).get("where") or {}
            states = where.get("states") or ([where["state"]] if where.get("state") else [])
            ent = {"id": cid, "kind": kind,
                   "name": human_title(c.get("name"), c.get("corridor")) if kind == "highway" else short_name(c.get("name")),
                   "states": [_slug(s) for s in states], "in": [x["id"] for x in chain if x.get("id")] +
                   ([sx_parent] if sx_parent else []), "state_names": states}
        entities[cid] = ent
        stems, chain_stems = name_stems(names), (name_stems(chain_names) if chain_names else None)
        for e in c.get("events") or []:
            et = str(e.get("event_type") or "")
            if et.startswith("enrich_"):
                msg = sourced_event(e)
                if msg is None:
                    continue
                if not firm_event(e, stems, chain_stems):
                    stats["held_back_unverified"] += 1
                    continue
                url = e.get("source_url") or next((s.get("url") for s in e.get("sources") or [] if s.get("url")), None)
                add(ent, "event", msg, _d10(e.get("date")), url, _key(cid, e.get("id")),
                    via=e.get("inherited_from"), curated=bool(e.get("curated")),
                    extra={"event": e.get("type") or et.removeprefix("enrich_")},
                    tier=event_tier(url, e.get("type") or et.removeprefix("enrich_")))
            else:
                r = registry_change(kind, e, set())
                if r is None:
                    continue
                observed = _d10((e.get("extra") or {}).get("observed_on")) or _d10(e.get("date"))
                add(ent, r[0], r[1], observed, e.get("source_url"), _key(cid, e.get("id")), exact_seen=observed,
                    tier="official")  # the agency's own register changed between two of our snapshots

    # metro lines
    for rel in src.names("metro/lines/"):
        c = src.get(rel)
        if not isinstance(c, dict) or not c.get("id"):
            continue
        where = (c.get("plain") or {}).get("where") or {}
        st = where.get("state") or (c.get("metro") or {}).get("state")
        ent = {"id": c["id"], "kind": "metro", "name": short_name(c.get("name"), 80),
               "states": [_slug(st)] if st else [], "state_names": [st] if st else []}
        entities[c["id"]] = ent
        src_of = {x.get("url"): (_d10(x.get("date")), x.get("tier")) for x in (c.get("source") or {}).get("sources") or []
                  if x.get("url")}
        scope_days = {h.get("snapshot_date") for h in c.get("history") or []
                      if any(ch.get("field") == "cost_scope" for ch in h.get("changes") or [])}
        # the page measures against an official (or MoSPI's) date: a move to a date only news gave, from before the
        # official date led (metro_registry RC4), is no longer the line's target and is not a change to report
        tier_now = (c.get("raw") or {}).get("target_tier")
        for e in c.get("events") or []:
            if e.get("event_type") == "scheduled_completion_changed" and tier_now in ("official", "report") \
                    and (e.get("extra") or {}).get("source") == "news":
                continue
            r = registry_change("metro", e, scope_days)
            if r is None:
                continue
            observed = _d10((e.get("extra") or {}).get("observed_on")) or _d10(e.get("date"))
            src_date, src_tier = src_of.get(e.get("source_url") or "", (None, None))
            # the date a reader sees is the fact's own: the day a section opened, else the day its source was
            # published (a Lok Sabha answer of March read in November is March's news), else the day we read it
            if e.get("event_type") in ("metro_section_opened", "registry_status_changed") and \
                    e.get("date_kind") == "actual" and _d10(e.get("date")):
                d = _d10(e.get("date"))  # the day it opened, or the day the source says the new state began
            else:
                d = min(src_date, observed) if src_date and observed else (src_date or observed)
            add(ent, r[0], r[1], d, e.get("source_url"), _key(c["id"], e.get("id")), exact_seen=observed,
                extra={"event": "section_opened"} if e.get("event_type") == "metro_section_opened" else None,
                tier=("official" if src_tier in ("official", "corp") else "reported") if src_tier else None)

    # rail projects
    for rel in src.names("rail/projects/"):
        c = src.get(rel)
        if not isinstance(c, dict) or not c.get("id"):
            continue
        where = (c.get("plain") or {}).get("where") or {}
        states = where.get("states") or []
        ent = {"id": c["id"], "kind": "rail", "name": short_name(c.get("name"), 80),
               "states": [_slug(s) for s in states], "state_names": states}
        entities[c["id"]] = ent
        for e in c.get("events") or []:
            r = registry_change("rail", e, set())
            if r is None:
                continue
            d = _d10(e.get("date")) if e.get("event_type") == "rail_section_commissioned" else \
                (_d10((e.get("extra") or {}).get("observed_on")) or _d10(e.get("date")))
            exact = None if e.get("event_type") == "rail_section_commissioned" else d
            add(ent, r[0], r[1], d, e.get("source_url"), _key(c["id"], e.get("id")), exact_seen=exact,
                extra={"event": "section_opened"} if e.get("event_type") == "rail_section_commissioned" else None,
                tier="official" if e.get("source") in RAIL_OFFICIAL else None)

    # metro contracts signed (line-level rows of the corporations' awarded-tenders pages)
    for a in (src.get("metro/awards.json") or {}).get("rows") or []:
        ent = entities.get(a.get("line") or "")
        d = _d10(a.get("date"))
        if a.get("scope") != "line" or ent is None or not d:
            continue
        msg = _msg("changes.metro.award", date=plain.fmt_date(d), what=_clip(a.get("what"), AWARD_WHAT_MAX))
        msg["params"]["contractor"] = NM.public(a.get("contractor"))[0]
        add(ent, "event", msg, d, (a.get("source") or {}).get("url"), _key(ent["id"], "award", a.get("id")),
            extra={"event": "award"}, tier="official")  # the corporation's own awarded-tenders page

    # new live tenders linked to a project
    seen_tenders = set()
    for rel in src.names("tenders/"):
        if rel.endswith("index.json"):
            continue
        for t in (src.get(rel) or {}).get("rows") or []:
            pid, tid = t.get("project"), t.get("id")
            ent = entities.get(pid or "")
            if ent is None or not tid or tid in seen_tenders:
                continue
            seen_tenders.add(tid)
            key = _key(pid, "tender", tid)
            if t.get("status") != "live" and key not in ledger:
                continue
            d = _d10(t.get("published"))
            due = _d10(t.get("closing_current"))
            title = _clip(t.get("title"), TENDER_TITLE_MAX)
            msg = _msg("changes.tender.due", due=plain.fmt_date(due), title=title) if due and due >= today_s \
                else _msg("changes.tender", title=title)
            add(ent, "tender", msg, d, t.get("url"), key, extra={"tender": tid})

    entries.sort(key=lambda e: (e["date"] if len(e["date"]) == 10 else e["date"] + "-00", e["seen"], e["key"]),
                 reverse=True)
    # de-duplicate (the same key twice: e.g. a card listed under two paths)
    uniq, keys = [], set()
    for e in entries:
        if e["key"] not in keys:
            keys.add(e["key"])
            uniq.append(e)
    entries = uniq
    stats["headline"] = mark_headlines(entries)

    # ledger: every current key, plus recent keys that dropped out today
    cutoff = (today - timedelta(days=LEDGER_KEEP_DAYS)).isoformat()
    new_ledger = {k: v for k, v in ledger.items() if v >= cutoff}
    for e in entries:
        new_ledger[e["key"]] = e["seen"]

    out: dict[str, bytes] = {}
    # feeds
    state_names: dict[str, str] = {}
    for ent in entities.values():
        for n in ent.get("state_names") or []:
            if n:
                state_names.setdefault(_slug(n), n)
    feed_c: dict[str, dict] = {}
    for cid, r in corridors_min.items():
        if (r.get("works_packages") or 0) >= 2 or r.get("kind") == "expressway":
            ent = entities.get(cid)
            if ent:
                feed_c[cid.removeprefix("corridor-")] = ent
    for ent in entities.values():
        if ent["kind"] == "state_expressway" and not ent.get("in"):
            feed_c[ent["id"]] = ent

    def feed_items(pred) -> list[dict]:
        return [e for e in entries if e.get("headline") and pred(e)][:FEED_MAX]  # the home strip's rule

    out["feeds/all.xml"] = rss(plain.t("changes.feed.all.title"), site + "/", plain.t("changes.feed.all.description"),
                               f"{site}/data/feeds/all.xml", feed_items(lambda e: not e.get("via")), site, start)
    for slug, name in sorted(state_names.items()):
        out[f"feeds/state/{slug}.xml"] = rss(
            plain.t("changes.feed.state.title", state=name), f"{site}/?place={quote('state:' + name)}",
            plain.t("changes.feed.state.description", state=name), f"{site}/data/feeds/state/{slug}.xml",
            feed_items(lambda e, s=slug: s in e["states"] and not e.get("via")), site, start)
    for slug, ent in sorted(feed_c.items()):
        cid = ent["id"]

        def in_feed(e, cid=cid):
            if e["id"] != cid and cid not in (e.get("in") or []):
                return False
            via = e.get("via")
            return not (via and (via == cid or cid in ancestors(via)))  # the original entry is in this feed
        out[f"feeds/c/{slug}.xml"] = rss(
            plain.t("changes.feed.c.title", name=ent["name"]), site + href(ent["kind"], cid),
            plain.t("changes.feed.c.description", name=ent["name"]), f"{site}/data/feeds/c/{slug}.xml",
            feed_items(in_feed), site, start)

    feeds = {"all": "feeds/all.xml", "state": sorted(state_names), "c": sorted(feed_c),
             "path": {"state": "feeds/state/{slug}.xml", "c": "feeds/c/{slug}.xml"}}
    head = {"note": CONTRACT_NOTE, "contract_version": index.get("contract_version"), "generated_at":
            datetime.now(timezone.utc).replace(microsecond=0).isoformat(), "today": today_s, "window_days": window_days,
            "since": start, "feeds": feeds}
    months: list[dict] = []
    body = _dump({**head, "count": len(entries), "by_type": dict(Counter(e["type"] for e in entries)),
                  "months": [], "entries": entries})
    if len(body) > SIZE_BUDGET:  # keep the newest months in recent.json, move the rest to changes/<YYYY-MM>.json
        by_month: dict[str, list] = defaultdict(list)
        for e in entries:
            by_month[e["date"][:7]].append(e)
        keep: list[dict] = []
        for m in sorted(by_month, reverse=True):
            if not keep or len(_dump({"entries": keep + by_month[m]})) <= SIZE_BUDGET * 0.8:
                keep += by_month[m]
                continue
            out[f"changes/{m}.json"] = _dump({**head, "month": m, "count": len(by_month[m]), "entries": by_month[m]})
            months.append({"month": m, "path": f"changes/{m}.json", "count": len(by_month[m])})
        body = _dump({**head, "count": len(keep), "total": len(entries),
                      "by_type": dict(Counter(e["type"] for e in entries)), "months": months, "entries": keep})
    out[INDEX] = body
    stats.update({"entries": len(entries), "bytes": len(body), "files": len(out), "feeds_state": len(state_names),
                  "feeds_c": len(feed_c), "first_run": int(first_run)})
    head_n = sum(1 for e in entries if e.get("headline"))
    return {"files": out, "ledger": new_ledger, "stats": dict(stats),
            "index_entry": {"path": INDEX, "entries": len(entries), "headline": head_n, "feeds": "feeds/all.xml",
                            "window_days": window_days}}


def _dump(obj) -> bytes:
    # plain.annotate (2.19): args / count on every entry, <name>_i18n beside other strings with a spec
    return json.dumps(plain.annotate(obj), ensure_ascii=False, separators=(",", ":")).encode("utf-8")


# ---------------------------------------------------------------------------
# RSS 2.0
# ---------------------------------------------------------------------------

_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def _x(s) -> str:
    return escape(_BAD_XML.sub("", str(s if s is not None else "")))


def rss(title: str, link: str, description: str, self_url: str, items: list[dict], site: str, start: str) -> bytes:
    now = email.utils.format_datetime(datetime.now(timezone.utc).replace(microsecond=0))
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">', "<channel>",
           f"<title>{_x(title)}</title>", f"<link>{_x(link)}</link>", f"<description>{_x(description)}</description>",
           "<language>en-IN</language>", f"<lastBuildDate>{now}</lastBuildDate>", "<ttl>720</ttl>",
           f'<atom:link href={quoteattr(_BAD_XML.sub("", self_url))} rel="self" type="application/rss+xml"/>']
    for e in items:
        pub = e["date"] if e["date"] >= start[:len(e["date"])] else e["seen"]
        out += ["<item>", f"<title>{_x(plain.t('changes.item', name=e['name'], text=e['text']))}</title>",
                f"<link>{_x(site + href(e['kind'], e['id']))}</link>",
                f'<guid isPermaLink="false">kch-{_x(e["key"])}</guid>', f"<pubDate>{_rfc822(pub)}</pubDate>",
                f"<description>{_x(e['text'] + (' ' if e['text'][-1:] in '.…!?' else '. ') + plain.t('changes.feed.source', url=e['url']))}</description>",
                f"<category>{_x(e['kind'])}</category>", "</item>"]
    out += ["</channel>", "</rss>", ""]
    return "\n".join(out).encode("utf-8")


# ---------------------------------------------------------------------------
# write, stale files, check
# ---------------------------------------------------------------------------

def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def remove_stale(out_dir: Path, built: dict) -> int:
    """Feed and month files from an earlier run that this run did not write."""
    keep = set(built["files"])
    n = 0
    for sub, pat in (("feeds", "*.xml"), ("changes", "*.json")):
        base = Path(out_dir) / sub
        if not base.is_dir():
            continue
        for p in base.rglob(pat):
            rel = str(p.relative_to(out_dir))
            if rel not in keep:
                p.unlink()
                n += 1
    return n


def check(out_dir: Path) -> list[str]:
    import xml.etree.ElementTree as ET
    out_dir = Path(out_dir)
    p = out_dir / INDEX
    if not p.exists():
        return []  # not built (older runs): nothing to check
    errs = []
    try:
        r = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [f"{INDEX}: unreadable ({exc})"]
    ents = r.get("entries") or []
    if r.get("count") != len(ents):
        errs.append(f"{INDEX}: count {r.get('count')} != {len(ents)} entries")
    need = ("key", "id", "kind", "type", "date", "seen", "text", "url", "name", "states")
    for e in ents:
        miss = [k for k in need if k not in e]
        if miss:
            errs.append(f"{INDEX}: entry {e.get('key')} missing {miss}")
            break
        if e["kind"] not in KINDS or e["type"] not in TYPES:
            errs.append(f"{INDEX}: entry {e['key']} bad kind/type {e['kind']}/{e['type']}")
        if not re.match(r"https?://", e["url"] or ""):
            errs.append(f"{INDEX}: entry {e['key']} has no source URL")
    dates = [e["date"] for e in ents]
    if dates != sorted(dates, key=lambda d: d if len(d) == 10 else d + "-00", reverse=True):
        errs.append(f"{INDEX}: entries are not newest first")
    for m in r.get("months") or []:
        if not (out_dir / m["path"]).exists():
            errs.append(f"{m['path']}: named in {INDEX} but missing")
    feeds = r.get("feeds") or {}
    paths = [feeds.get("all")] + [feeds["path"]["state"].format(slug=s) for s in feeds.get("state") or []] + \
            [feeds["path"]["c"].format(slug=s) for s in feeds.get("c") or []]
    for rel in filter(None, paths):
        f = out_dir / rel
        if not f.exists():
            errs.append(f"{rel}: missing")
            continue
        try:
            root = ET.fromstring(f.read_bytes())
        except ET.ParseError as exc:
            errs.append(f"{rel}: not well-formed XML ({exc})")
            continue
        ch = root.find("channel")
        if root.tag != "rss" or root.get("version") != "2.0" or ch is None or \
                any(ch.find(k) is None for k in ("title", "link", "description")):
            errs.append(f"{rel}: not an RSS 2.0 channel")
    return errs


def write(built: dict, out_dir: Path, ledger_path: Path | None = LEDGER) -> dict:
    out_dir = Path(out_dir)
    for rel, data in built["files"].items():
        if rel != INDEX:
            _write_atomic(out_dir / rel, data)
    _write_atomic(out_dir / INDEX, built["files"][INDEX])  # last: every file it names exists
    removed = remove_stale(out_dir, built)
    if ledger_path is not None:
        save_ledger(ledger_path, built["ledger"])
    return {"files": len(built["files"]), "removed": removed}


def main(out_dir: str | Path = config.CITIZEN_OUT, *, today: date | None = None, ledger_path: Path | None = LEDGER,
         site_url: str | None = None, dry_run: bool = False) -> dict:
    out_dir = Path(out_dir)
    today = today or datetime.now(IST).date()
    built = build_files(Files(root=out_dir), today, ledger=load_ledger(ledger_path), site_url=site_url)
    res = {"stats": built["stats"]}
    if not dry_run:
        res.update(write(built, out_dir, ledger_path))
        errs = check(out_dir)
        if errs:
            raise SystemExit("change feed check failed:\n  " + "\n  ".join(errs[:20]))
    return res


def _cli(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m infra_tracker.changes_export", description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=str(config.CITIZEN_OUT))
    ap.add_argument("--today", default=None, help="YYYY-MM-DD (default: today in IST)")
    ap.add_argument("--ledger", default=str(LEDGER), help="first-seen ledger (JSON); 'none' = no ledger")
    ap.add_argument("--site-url", default=None, help=f"absolute origin for feed links (default $SITE_URL or {SITE_URL})")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--check", action="store_true", help="only check the files in --out")
    a = ap.parse_args(argv)
    if a.check:
        errs = check(Path(a.out))
        print("change feed check " + ("OK" if not errs else "FAILED:\n  " + "\n  ".join(errs)))
        return 1 if errs else 0
    res = main(a.out, today=date.fromisoformat(a.today) if a.today else None,
               ledger_path=None if a.ledger == "none" else Path(a.ledger), site_url=a.site_url, dry_run=a.dry_run)
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
