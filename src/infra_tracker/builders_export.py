"""Builder pages: who holds the contracts (contract 2.21, documented in app/public/data/DATA_CONTRACT.md "Agencies and
builders (2.21)"):

    builders/index.json   one row per builder that gets a page: its contracts from official lists, each with its
                          source and as-of date; and, in aggregate only, every contract whose builder gets no page

Official lists only (never a news or blog report):
  nhai_mis         NHAI's monthly MIS contract lists (under implementation, awarded not started, awarded in the year):
                   award_rows, the latest row of each package
  nhai_completed   NHAI's monthly list of completed projects (PCC / PCOD issued): nhai_completed_rows, the latest row
  nhidcl_register  NHIDCL's monthly status register: nhidcl_rows, the latest report's row of each project (UPN)
  state            the contractor a state body publishes for its works (KSHIP, Jharkhand RCD, UPEIDA, MSRDC):
                   registry_projects.contractor
  metro            metro corporations' award pages: the contract packages (metro/packages.json); their other awards
                   (maintenance, supply, licences) are counted apart, never as projects
MoRTH's 2016-18 records are left out (their contractor names are of that time and carry no status).

The rules (one place each, config/builders.toml for what is curated):
  * one contract per package and builder: the latest list row; an NHAI package in both the MIS lists and the
    completed list counts once; a list row with no project record is matched on (builder, award date, length)
  * a joint venture credits each partner; the joint venture itself gets no page
  * a builder gets a page only when it is a registered entity (its name says Ltd / Limited / Pvt / Private / LLP, a
    public company, or it is on the known-firms list / curated here), its name does not read as a person's
    (names.reads_as_person, every partner checked; config switch `person_named_registered`), its name is not too
    common to tell firms apart (`common_words`), and it holds at least `min_contracts` works contracts
  * names: case, punctuation, "M/s", legal words and a trailing town are ignored; spelling variants, abbreviations
    and project companies (SPVs, "Montecarlo Munger Mirzachauki 1 Highway Pvt Ltd") join their firm through
    config/builders.toml ([[firm]] match / spv_prefix), never by guessing
  * works are counted as contracts; the km of a contract counts only for main works (EPC, HAM, BOT, TOT and the
    state / NHIDCL / metro packages): item-rate small works (lighting, black spots) are contracts without km;
    maintenance contracts (OMT, PBMC) are counted apart like the metro orders
  * a contract's status is its project page's status, except where the list itself is newer (a package on NHAI's
    latest "under implementation" list is being built, whatever older data says)
  * lateness per builder only with the config switch `builder_lateness` (default off)

    uv run tracker builders-export          # standalone: the DB + the files already in app/public/data
    uv run python -m infra_tracker.builders_export --check app/public/data
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import tomllib
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

from . import config, names

FILE = "builders/index.json"
CONFIG = config.REPO_ROOT / "config" / "builders.toml"
ROW_KEYS = ("slug", "name", "also_written", "contracts", "by_status", "km", "value", "agencies", "states", "jv",
            "orders", "items", "terminated")
ITEM_KEYS = ("agency", "project", "id", "page", "status", "km", "cr", "mode", "work", "date", "states", "jv",
             "partners", "src", "url", "as_of", "share", "cr_own")
STATUSES = ("building", "not_started", "open", "done", "cancelled", "awarded", "unknown")

SOURCES = {
    "nhai_mis": {"label": "NHAI MIS contract lists", "publisher": "NHAI", "url": "https://nhai.gov.in/#/mis"},
    "nhai_completed": {"label": "NHAI list of completed projects (PCC / PCOD issued)", "publisher": "NHAI",
                       "url": "https://nhai.gov.in/#/mis"},
    "nhidcl_register": {"label": "NHIDCL monthly status register", "publisher": "NHIDCL",
                        "url": "https://www.nhidcl.com/en/current-status"},
    "state": {"label": "The state body's own project pages", "publisher": None, "url": None},
    "metro": {"label": "Metro corporations' award pages", "publisher": None, "url": None},
}


# ---------------------------------------------------------------------------------------------------------- config
def load_config(path: Path | None = None) -> dict:
    p = Path(path or CONFIG)
    cfg = tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    s = cfg.get("settings") or {}
    out = {
        "min_contracts": int(s.get("min_contracts", 3)),
        "person_named_registered": bool(s.get("person_named_registered", False)),
        "builder_lateness": bool(s.get("builder_lateness", False)),
        "common_words": set(w.lower() for w in (cfg.get("guard") or {}).get("common_words", [])),
        "firms": [],
    }
    # [[jv_share]]: a partner's published share of a joint venture's contract (the firm's own statement)
    out["jv_shares"] = [{"firm": j["firm"], "project": j["project"].lower(), "share": float(j["share"]),
                         "source": j.get("source")} for j in cfg.get("jv_share") or []]
    for f in cfg.get("firm") or []:
        out["firms"].append({"name": f["name"], "slug": f.get("slug") or slugify(strip_legal(f["name"])),
                             "match": {firm_key(m) for m in f.get("match", [])} | {firm_key(f["name"])},
                             "spv_prefix": [firm_key(x) for x in f.get("spv_prefix", [])],
                             "public": bool(f.get("public", False))})
    return out


# ---------------------------------------------------------------------------------------------------------- names
_MS = re.compile(r"(?<![A-Za-z])(?:m\s*\.?\s*/\s*s|messrs)(?![A-Za-z])[\s.,:-]*", re.I)
_OF = re.compile(r"^\s*(?:(?:a\s+)?(?:consortium|jv|joint\s+venture)\s+of\s+)", re.I)
REGISTERED = re.compile(r"(?<![A-Za-z])(?:ltd|limited|pvt|private|llp|plc|gmbh|inc|incorporated|nigam|s\.a\.|a\.s\.)"
                        r"(?![A-Za-z])|\(\s*p\s*\)", re.I)
PUBLIC_BODY = re.compile(r"(?<![A-Za-z])(?:pwd|p\.w\.d|govt|government|department|deptt?|division|board|authority|"
                         r"municipal\w*|nagar\s+nigam|in[\s-]?house|departmental\w*|circle|zone|panchayat)(?![A-Za-z])",
                         re.I)
_SYN = [
    (r"\binfrastructures?\b|\binfrastucture\b|\binfrastrucutre\b|\binfrastructre\b|\binfra\b", "infra"),
    (r"\bconstructions?\b|\bconstn\b|\bconst\b|\bconstrucions?\b|\bconstuctions?\b|\bconstructio\b", "construction"),
    (r"\bengineers?\b|\bengineering\b|\bengg\b|\bengrs\b", "engineering"),
    (r"\bprojects?\b", "projects"),
    (r"\bbuilders?\b", "builders"),
    (r"\bdevelopers?\b", "developers"),
    (r"\benterprises?\b|\benterprize\b", "enterprises"),
    (r"\bassociates?\b", "associates"),
    (r"\bcorporation\b|\bcorpn\b|\bcorp\b", "corporation"),
    (r"\bbrothers\b|\bbros\b", "brothers"),
    (r"\binternational\b|\bintl\b", "international"),
]
_LEGAL_TAIL = re.compile(r"^(?:private|pvt|limited|ltd|llp|inc|incorporated|plc|gmbh|the|co|company|india|i|p|and|"
                         r"s\s*a|a\s*s)$")
_TOWN_AFTER_LEGAL = re.compile(r"^(.*(?:ltd|limited|llp)\b\.?)\s*[,.\-]?\s*[A-Za-z .\-]{0,40}$", re.I)
_TOWN_AFTER_COMMA = re.compile(r"^(.*?),\s*[A-Za-z .\-]{2,40}$")


def _tidy(s) -> str:
    s = str(s or "").replace("\xa0", " ").replace("Â", " ").replace("â€œ", '"').replace("â€", '"')
    s = re.sub(r"(?<![A-Za-z])l(nfra)", r"I\1", s)  # "lnfra", "lnfrastructure": a lower-case L typed for a capital I
    return re.sub(r"\s+", " ", s).strip(" ,;.-")


def strip_legal(s: str) -> str:
    """'Dilip Buildcon Ltd.' -> 'Dilip Buildcon' (for slugs)."""
    toks = _tidy(s).split()
    while toks and _LEGAL_TAIL.match(re.sub(r"[^a-z ]", "", toks[-1].lower()).strip() or "x"):
        toks.pop()
    return " ".join(toks) or _tidy(s)


_LEGAL_WORD = re.compile(r"(?<![A-Za-z])(?:ltd|limited|llp|berhad|bhd|gmbh|plc|inc)(?![A-Za-z])\.?", re.I)


def strip_address(s: str) -> str:
    """A firm's name without the address a list printed after it: everything after the name's last legal word
    ('M S Infraengineers Pvt Ltd Nuapada Chhaka, Madhupatana, Khapuria,Cuttaka -753010', 'X Ltd., Nashik'), when
    what follows is a place: a PIN code, or a few plain words with no company word, no abbreviation and no known firm
    (so 'X Ltd - Gawar' keeps its partner)."""
    s = _tidy(s)
    last = None
    for m in _LEGAL_WORD.finditer(s):
        last = m
    if not last:
        return s
    rest = s[last.end():].strip(" ,.;:-")
    if not rest:
        return s
    if names._COMPANY.search(rest) or re.search(r"\b[A-Z]{2,}\b", rest) or names._known(rest) or _JV_WORDS.search(rest):
        if not re.search(r"\d{3}", rest):
            return s
    if re.search(r"\d{3}", rest) or (len(re.findall(r"[A-Za-z]+", rest)) <= 4 and re.fullmatch(r"[A-Za-z .,()\-]+", rest)):
        if not any(names._known(w) for w in re.split(r"[\s,]+", rest) if w):
            return _tidy(s[:last.end()])
    return s


def strip_town(s: str) -> str:
    """'Ashoka Buildcon Ltd. Nashik' / 'X Pvt Ltd, New Delhi' / 'Babuji constructions,Villupuram' -> without the town.
    After the last legal word: strip_address; otherwise a short run of plain words after a comma."""
    s = strip_address(_tidy(s))
    m = _TOWN_AFTER_COMMA.match(s)
    if m and not _LEGAL_WORD.search(s[len(m.group(1)):]) and not names._COMPANY.search(s[len(m.group(1)):]) \
            and len(s[len(m.group(1)):].split()) <= 3:
        return m.group(1)
    return s


_BRACKETS = re.compile(r"\s*[(\[]([^()\[\]]*)[)\]]")
_KEEP_BRACKET = re.compile(r"^\s*(?:india|i|p|pvt)\s*$", re.I)


def drop_brackets(s: str) -> str:
    """A name without what it says in brackets ('SRM (Shri Ram Mehta) Contractors', 'X Pvt Ltd (SCCPL)', 'Sadbhav
    Engineering Ltd (Shreenathji Udaipur Tollway Pvt Ltd)'): an abbreviation, a person, a project company. '(India)'
    stays: it is part of the registered name."""
    s = _BRACKETS.sub(lambda m: m.group(0) if _KEEP_BRACKET.match(m.group(1)) else " ", s)
    return _tidy(re.sub(r"\s*[(\[][^()\[\]]*$", " ", s))  # a bracket the list never closed


def firm_key(s: str) -> str:
    """The comparison key of one firm's name: case, punctuation, 'M/s', legal words, '(India)', anything in brackets
    and a trailing address ignored; common spellings joined ('Constn' = 'Construction', 'Infrastructure' = 'Infra',
    'Infraengineers' = 'Infra Engineers', 'G R' = 'GR')."""
    s = _tidy(_MS.sub(" ", _OF.sub("", str(s or ""))))
    s = strip_town(drop_brackets(s))
    s = re.sub(r"\(\s*(?:india|i|p|pvt|indian)\s*\)", " ", s, flags=re.I)
    t = s.lower().replace("&", " and ")
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    t = re.sub(r"\binfra(?=(?:engineers?|engineering|engg|projects?|developers?|build\w*|con\w*|tech\w*|ventures?)\b)",
               "infra ", t)
    for a, b in _SYN:
        t = re.sub(a, b, t)
    toks = [x for x in t.split() if x not in ("pvt", "private", "limited", "ltd", "llp")]
    joined: list[str] = []
    run = False
    for x in toks:  # a run of initials is one word: "g r infraprojects" = "gr infraprojects", "a k" = "ak"
        if len(x) == 1 and x.isalpha() and run:
            joined[-1] += x
        else:
            joined.append(x)
            run = len(x) == 1 and x.isalpha()
    toks = joined
    while toks and _LEGAL_TAIL.match(toks[-1]):
        toks.pop()
    while toks and toks[0] in ("the", "and"):
        toks.pop(0)
    return " ".join(toks)


_GENERIC = re.compile(r"^(?:construction|builders|developers|enterprises|associates|engineering|projects|infra|brothers|"
                      r"sons|works|india|co|company|corporation|contractors?|contracting|group|and|of|the|international|"
                      r"services|technical|structures?|technologies|tech|consultants?|consultancy|private|limited|ltd|pvt|"
                      r"toll|highways?|tollways?|roads?|roadways|expressways?|corridors?|asia|global)$")


# separators between partners: strong ones never occur inside a firm's name; "&" and "and" often do ("Megha
# Engineering & Infrastructures Ltd", "Prakash Asphaltings and Toll Highways (India) Ltd", "L&T")
_STRONG_SEP = re.compile(r"(\s+[-–—]\s*|\s*[–—]\s*|(?<=[.)\]])\s*-\s*|\s*/\s*|\s*;\s*|\s*\+\s*|\s*,\s*|"
                         r"\s+in\s+(?:jv|joint\s+venture|consortium)\s+with\s+|\s+with\s+)", re.I)
_WEAK_SEP = re.compile(r"((?:\s+&\s*|\s*&\s+|\s+and\s+)(?!(?:co|company|sons?|bros|brothers|associates?|partners?|toubro|"
                       r"tourbo|wilson)\b))", re.I)
_JV_WORDS = re.compile(r"\(?\s*(?<![A-Za-z])(?:jv|j\s?\.\s?v\.?|joint\s*v[ae]nture|consortium)(?![A-Za-z])\s*\)?", re.I)
_SUFFIX_END = re.compile(r"(?<![A-Za-z])(?:ltd|limited|llp|pvt|private|inc|incorporated|plc|gmbh|llc|corporation|corpn|"
                         r"company|co|nigam|berhad|bhd|s\.?\s?a|a\.?\s?s|ag|spa)\.?\s*$", re.I)


def _distinctive(p: str) -> bool:
    return any(not _GENERIC.match(t) for t in firm_key(p).split())


def _whole(p: str, curated=frozenset(), strict_known: bool = False) -> bool:
    """A whole firm name: ends with its legal word (Ltd, Pvt, LLP, & Co ...) and has a word of its own beside the
    business words ('Infrastructures Ltd' alone is not a firm), or is a known firm / abbreviation (L&T, GRIL, KEC),
    or a name the curated list knows (config/builders.toml) unless `strict_known`."""
    q = drop_brackets(p)
    if not q:
        return False
    if names._known(q) or names._acronym(q):
        return True
    if not strict_known and firm_key(q) in curated:
        return True
    return bool(_SUFFIX_END.search(q)) and _distinctive(q)


def _place_like(p: str) -> bool:
    """A piece that is a town or an address, not a firm ('Nashik', 'Bangalore-560064')."""
    q = drop_brackets(p)
    return not names._COMPANY.search(q) and not names._known(q) and not names._acronym(q) and \
        (bool(re.search(r"\d{3}", q)) or (len(re.findall(r"[A-Za-z]+", q)) <= 3 and bool(re.fullmatch(r"[A-Za-z .\-]+", q))))


def _weak_split(piece: str, curated) -> list[str]:
    """Split one strong piece at "&" / "and" only where the left side is a whole firm by its own name (legal word,
    known firm, abbreviation) and the right side is a whole firm with a word of its own: "Adani Enterprises Ltd and
    Prakash Asphaltings & Toll Highways (India) Ltd" -> two firms, "Megha Engineering & Infrastructures Ltd" -> one."""
    if firm_key(piece) in curated or names._known(strip_legal(drop_brackets(piece))):
        return [piece]  # "Larsen & Toubro Ltd": one firm the curated list or the known-firms list names whole
    bits = _WEAK_SEP.split(piece)
    segs, seps = bits[0::2], bits[1::2]
    out, cur = [], segs[0]
    for i, sep in enumerate(seps):
        right_one = segs[i + 1]
        right_all = "".join(x for pair in zip(segs[i + 1:], seps[i + 1:] + [""]) for x in pair)
        if _whole(cur, curated, strict_known=True) and _distinctive(cur) | names._known(cur) | names._acronym(cur) and \
                (_whole(right_one, curated) or _whole(right_all, curated)):
            out.append(cur)
            cur = right_one
        else:
            cur = cur + sep + right_one
    out.append(cur)
    return [_tidy(x) for x in out if _tidy(x)]


def parties(raw: str, curated=frozenset()) -> tuple[bool, list[str | None]]:
    """(joint venture?, the parties' names). Split only where every side is a whole firm name (a legal word, a known
    firm or abbreviation, or a curated name): "Afcons & GRIL", "HCC - KEC (JV)", "X Ltd - Y Pvt Ltd". A name that is
    not a joint venture and does not split cleanly is one firm ("Patil Constructions & Infrastructure", "Galfar
    Engineering & Contracting (India) Pvt. Ltd", "Ashoka Buildcon Ltd., Nashik"). In a declared joint venture a piece
    that is no whole firm is left out (never a partner of its own)."""
    s = _tidy(_MS.sub(" ", _OF.sub("", raw)))
    said = bool(_JV_WORDS.search(s))
    body = strip_address(_tidy(_JV_WORDS.sub(" ", s)))
    bits = _STRONG_SEP.split(body)
    pieces = [_tidy(x) for x in bits[0::2]]
    pieces = [x for x in pieces if x and re.search(r"[A-Za-z]{2}", x) and not _place_like(x)]
    parts = [w for x in pieces for w in _weak_split(x, curated)]
    parts = [strip_address(x) for x in parts]
    whole = [x for x in parts if _whole(x, curated)]
    if len(parts) > 1 and len(whole) == len(parts):
        return True, parts
    if said and len(parts) > 1:
        # a piece that is no whole firm is a partner not named: None, counted, never credited
        return True, whole + [None] * (len(parts) - len(whole))
    if said and parts:
        return True, [strip_address(_tidy(", ".join(pieces)))] if len(pieces) == 1 else [parts[0]]
    return said, [strip_address(body)]


def slugify(s: str) -> str:
    s = re.sub(r"&", " and ", str(s).lower())
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:60].strip("-")


# ---------------------------------------------------------------------------------------------------------- resolve
class Resolver:
    """Party name -> firm id. Curated firms first (config/builders.toml match, spv_prefix), else the name's key."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.by_key = {}
        for f in cfg["firms"]:
            for k in f["match"]:
                self.by_key[k] = f
        self.spv = sorted(((p, f) for f in cfg["firms"] for p in f["spv_prefix"]), key=lambda x: -len(x[0]))
        self.curated = frozenset(self.by_key)

    _SPV_TAIL = re.compile(r"\b(?:highways?|expressways?|tollways?|toll\s*roads?|roadways|corridors?|annuity|ham|bot)\b")

    def resolve(self, party: str) -> tuple[str, dict | None]:
        return self.resolve_via(party)[:2]

    def resolve_via(self, party: str) -> tuple[str, dict | None, str]:
        """(firm id, the curated firm or None, how: 'match' | 'spv' | 'key')."""
        k = firm_key(party)
        if k in self.by_key:
            f = self.by_key[k]
            return "f:" + f["slug"], f, "match"
        for p, f in self.spv:
            # "montecarlo munger mirzachauki 1 highway", "gr varanasi kolkata highway": the parent's name, places,
            # and a project-company word
            if (k == p or k.startswith(p + " ")) and self._SPV_TAIL.search(k[len(p):]) and REGISTERED.search(party):
                return "f:" + f["slug"], f, "spv"
        return "k:" + k, None, "key"

    def common(self, key: str) -> bool:
        """A name too common to tell firms apart ("Krishna Constructions", "Bharat Construction"): its own words,
        business words aside, are one word or none, and that word is on the common-words list."""
        if not key.startswith("k:"):
            return False
        toks = [t for t in key[2:].split() if not names._COMPANY.fullmatch(t) and t not in ("and", "of", "the")]
        toks = [t for t in toks if not re.fullmatch(r"construction|builders|developers|enterprises|associates|"
                                                    r"engineering|projects|infra|brothers|sons|works|india", t)]
        return len(toks) == 0 or (len(toks) == 1 and toks[0] in self.cfg["common_words"])


# ---------------------------------------------------------------------------------------------------------- collect
def _bucket(status: str | None) -> str:
    s = (status or "").lower()
    if s in ("under_construction", "under_implementation", "building"):
        return "building"
    if s in ("awarded_not_started", "approved_not_started", "not_started"):
        return "not_started"
    if s in ("open_to_traffic", "partly_open", "partly_commissioned", "open"):
        return "open"
    if s in ("completed", "commissioned", "fully_open", "completed_list", "done"):
        return "done"
    if s in ("terminated", "cancelled"):
        return "cancelled"
    if s in ("awarded", "awarded_in_fy"):
        return "awarded"
    return "unknown"


MAIN_MODES = re.compile(r"epc|ham|hybrid|bot|annuity|tot|dbfot|invit|toll", re.I)
MAINTENANCE_MODES = re.compile(r"^(?:omt|pbmc|o\s*&\s*m|o&m|maintenance)$", re.I)


def _work(mode: str | None, not_works=None) -> str:
    """'works' (main works: km counts), 'small' (item-rate small works: a contract without km), 'maintenance'."""
    m = (mode or "").strip()
    if not_works:
        return "small"
    if MAINTENANCE_MODES.match(m):
        return "maintenance"
    if re.match(r"item", m, re.I) or m.lower() in ("not applicable", "tbd"):
        return "small"
    return "works"


def site_rows(files: dict[str, dict]) -> dict[str, dict]:
    """Every record the site lists, by id: {kind ('p' highway / 's' state or city road), status, late, name, ...}."""
    out = {}
    for r in (files.get("projects.min.json") or {}).get("rows") or []:
        out[r["id"]] = {"page": "p", "status": r.get("status"), "late": r.get("late_by_days"), "name": r.get("name"),
                        "agency": r.get("agency"), "states": r.get("states") or ([r["state"]] if r.get("state") else [])}
    for f in ("sh/projects.min.json", "cr/projects.min.json"):
        for r in (files.get(f) or {}).get("rows") or []:
            out[r["id"]] = {"page": "s", "status": r.get("status"), "late": r.get("late_by_days"), "name": r.get("name"),
                            "agency": r.get("agency"), "states": r.get("states") or ([r["state"]] if r.get("state") else [])}
    return out


def _states(v) -> list[str]:
    if not v:
        return []
    if isinstance(v, list):
        return [x for x in v if x]
    try:
        x = json.loads(v)
        return [s for s in x if s] if isinstance(x, list) else [str(x)]
    except (TypeError, ValueError):
        return [s.strip() for s in str(v).split(",") if s.strip()]


def collect(conn: sqlite3.Connection, files: dict[str, dict]) -> tuple[list[dict], dict]:
    """Every official contract with a named builder, one per package and builder (see the module text), and what was
    left out before any name was looked at (withheld at source, MoRTH's older records)."""
    conn.row_factory = sqlite3.Row
    site = site_rows(files)
    left = Counter()
    out: list[dict] = []
    have = {r[0] for r in conn.execute("select name from sqlite_master where type = 'table'")}
    need = {"award_rows", "nhai_completed_rows", "nhai_completed_docs", "nhidcl_rows", "nhidcl_reports",
            "registry_projects"}
    if not need <= have:  # an older or partial store (tests): metro packages only
        return _metro(files, out, left), dict(left)

    # ---- NHAI MIS lists: the latest row per package (linked) or per (builder, LoA date, km) / text (unlinked)
    latest_month = {r[0]: r[1] for r in conn.execute(
        "select list_kind, max(report_month) from award_rows group by list_kind")}
    rank = {"under_implementation": 3, "awarded_not_started": 2, "awarded_in_fy": 1}
    best: dict[tuple, dict] = {}
    for r in conn.execute("select * from award_rows where list_kind != 'balance_for_award' and contractor is not null "
                          "and trim(contractor) != ''"):
        r = dict(r)
        linked = r["link_status"] in ("accepted", "weak") and r["entity_id"] and r["entity_kind"] == "project"
        k = ("e", r["entity_id"], firm_key(r["contractor"])) if linked else \
            ("u", firm_key(r["contractor"]), r["loa_date"] or re.sub(r"\W+", " ", (r["project"] or "").lower())[:100],
             round(r["length_km"] or 0))
        rk = (r["report_month"] or "", rank.get(r["list_kind"], 0))
        if k not in best or rk > best[k]["_rk"]:
            best[k] = {**r, "_rk": rk, "_linked": bool(linked)}
    for k, r in best.items():
        current = r["report_month"] == latest_month.get(r["list_kind"])
        g = site.get(r["entity_id"]) if r["_linked"] else None
        list_status = {"under_implementation": "building", "awarded_not_started": "not_started"}.get(r["list_kind"], "awarded")
        if not current and r["list_kind"] != "awarded_in_fy":
            list_status = "awarded"  # dropped off a monthly list: its stage now is not given there
        status = list_status if (current and r["list_kind"] != "awarded_in_fy") or not g else _bucket(g["status"])
        if g and status == "unknown":
            status = list_status
        out.append(_item("nhai_mis", "NHAI", r, g, status, r["length_km"], r["cost_cr"], r["mode"], r["loa_date"],
                         r["url"], r["status_as_on"], _states(r["states"]), r["contractor"]))
    seen = {(x["id"], firm_key(x["contractor"])) for x in out if x["id"]}
    seen_u = {(firm_key(x["contractor"]), x["date"], round(x["km"] or 0)) for x in out}
    # ---- NHAI completed list: the latest row per package, unless the MIS lists already hold it
    bestc: dict[tuple, dict] = {}
    for r in conn.execute("select c.*, d.url from nhai_completed_rows c left join nhai_completed_docs d on d.id = c.doc_id "
                          "where c.contractor is not null and trim(c.contractor) != ''"):
        r = dict(r)
        linked = r["link_status"] in ("accepted", "weak") and r["entity_id"] and r["entity_id"] in site
        k = ("e", r["entity_id"], firm_key(r["contractor"])) if linked else \
            ("u", firm_key(r["contractor"]), r["loa_date"] or re.sub(r"\W+", " ", (r["project"] or "").lower())[:100],
             round(r["length_km"] or 0))
        if k not in bestc or (r["report_month"] or "") > (bestc[k]["report_month"] or ""):
            bestc[k] = {**r, "_linked": bool(linked)}
    for k, r in bestc.items():
        fk = firm_key(r["contractor"])
        if (r["_linked"] and (r["entity_id"], fk) in seen) or (fk, r["loa_date"], round(r["length_km"] or 0)) in seen_u:
            left["completed_also_in_mis"] += 1
            continue
        g = site.get(r["entity_id"]) if r["_linked"] else None
        status = _bucket(g["status"]) if g and _bucket(g["status"]) in ("done", "open", "cancelled") else "done"
        it = _item("nhai_completed", "NHAI", r, g, status, r["length_km"], None, None, r["loa_date"], r["url"],
                   r["status_as_on"], _states(r["states"]), r["contractor"])
        if r.get("not_works"):
            it["work"] = "small"
            it["km"] = None
        out.append(it)

    # ---- NHIDCL register: the newest report's row per project
    reports = {r["id"]: dict(r) for r in conn.execute("select id, url, as_on from nhidcl_reports")}
    bestn: dict[str, dict] = {}
    for r in conn.execute("select * from nhidcl_rows"):
        r = dict(r)
        k = r["upn"] or r["id"]
        if k not in bestn or (r["as_on"] or "") > (bestn[k]["as_on"] or ""):
            bestn[k] = r
    nhidcl_ids = set()
    for r in bestn.values():
        if r["contractor_withheld"]:
            left["withheld_at_source"] += 1
            continue
        if not (r["contractor"] or "").strip():
            continue
        g = site.get(r["entity_id"]) if r["entity_id"] else None
        if r["entity_id"]:
            nhidcl_ids.add(r["entity_id"])
        rep = reports.get(r["report_id"]) or {}
        it = _item("nhidcl_register", "NHIDCL", {"project": r["name"], "entity_id": r["entity_id"]}, g,
                   _bucket(r["status_key"]), r["length_km"], r["awarded_cr"], None, r["award_date"], rep.get("url"),
                   r["as_on"], [r["state"]] if r["state"] else [], r["contractor"])
        out.append(it)

    # ---- state bodies (and NHIDCL GeoServer records the register does not hold): the body's own contractor field
    agencies_state = ("KSHIP", "JHRCD", "MSRDC", "UPEIDA", "NHIDCL")
    for r in conn.execute("select public_id, agency, name, status_key, length_km, cost_cr, states, contractor, "
                          "last_seen, attrs from registry_projects where present and contractor is not null and "
                          "trim(contractor) != '' and agency in (%s)" % ",".join("?" * len(agencies_state)), agencies_state):
        r = dict(r)
        if r["agency"] == "NHIDCL" and r["public_id"] in nhidcl_ids:
            continue
        if names.MARKER in r["contractor"]:
            left["withheld_at_source"] += 1
            continue
        g = site.get(r["public_id"])
        status = _bucket(g["status"] if g else r["status_key"])
        src = "nhidcl_register" if r["agency"] == "NHIDCL" else "state"
        out.append(_item(src, r["agency"], {"project": r["name"], "entity_id": r["public_id"]}, g, status,
                         r["length_km"], r["cost_cr"], None, None, None, r["last_seen"], _states(r["states"]),
                         r["contractor"]))
    left["morth_older_records"] = conn.execute(
        "select count(*) from registry_projects where agency = 'MoRTH' and contractor is not null and trim(contractor) != ''"
    ).fetchone()[0]

    return _metro(files, out, left), dict(left)


def _metro(files: dict[str, dict], out: list[dict], left: Counter) -> list[dict]:
    """Metro: contract packages (construction); the corporations' other awards counted apart."""
    pk = (files.get("metro/packages.json") or {}).get("rows") or []
    award_ids = set()
    seen: set[tuple] = set()
    for r in pk:
        if not r.get("contractor") and not r.get("contractor_withheld"):
            continue
        if (r.get("source") or {}).get("tier") not in (None, "official"):
            continue  # 2.28: a filing's or a specialist site's package is not on the corporations' award pages
        award_ids.add(r.get("award_id"))
        # one contract listed twice by its corporation with its reference punctuated two ways (CMRL's CP08, Rs
        # 1,143.52 crore, "CP08/EV-01/RT-01/2021" and "CP08-EV01/RT01/2021"): the same work, value, date and builder
        key = (r.get("corp"), re.sub(r"\W+", " ", (r.get("title") or "").lower()).strip()[:160], r.get("value_cr"),
               r.get("award_date"), firm_key(r.get("contractor") or ""))
        if key[1] and key[2] and key in seen:
            left["duplicate_listing"] += 1
            continue
        seen.add(key)
        if r.get("contractor_withheld") or not r.get("contractor"):
            left["withheld_at_source"] += 1
            continue
        src = r.get("source") or {}
        out.append({"src": "metro", "agency": r.get("corp"), "project": r.get("title"), "id": (r.get("lines") or [None])[0],
                    "page": "m" if r.get("lines") else None, "status": "awarded", "km": None, "cr": r.get("value_cr"),
                    "mode": r.get("kind"), "work": "works", "date": r.get("award_date"), "states": [],
                    "url": src.get("url"), "as_of": r.get("award_date"), "contractor": r["contractor"], "late": None})
    for r in (files.get("metro/awards.json") or {}).get("rows") or []:
        if r.get("id") in award_ids:
            continue
        if not r.get("contractor"):
            left["withheld_at_source"] += 1
            continue
        src = r.get("source") or {}
        out.append({"src": "metro", "agency": r.get("corp"), "project": r.get("what"), "id": None, "page": None,
                    "status": "awarded", "km": None, "cr": r.get("value_cr"), "mode": None, "work": "order",
                    "date": r.get("date"), "states": [], "url": src.get("url"), "as_of": r.get("date"),
                    "contractor": r["contractor"], "late": None})
    for x in out:
        if names.MARKER in (x["contractor"] or "") or names.PUBLIC_TEXT in (x["contractor"] or ""):
            x["_withheld"] = True
    return out


def _item(src, agency, r, g, status, km, cr, mode, date_, url, as_of, states, contractor) -> dict:
    work = _work(mode) if src == "nhai_mis" else "works"
    return {"src": src, "agency": agency, "project": r.get("project"), "id": r.get("entity_id") if g else None,
            "page": g["page"] if g else None, "status": status, "km": km if work == "works" else None,
            "cr": cr, "mode": mode, "work": work, "date": date_, "states": states or (g or {}).get("states") or [],
            "url": url, "as_of": as_of, "contractor": contractor,
            "late": (g or {}).get("late") if status == "building" else None}


# ---------------------------------------------------------------------------------------------------------- build
def build(contracts: list[dict], cfg: dict, today: date, agency_slug=lambda a: None, left: dict | None = None,
          debug: dict | None = None) -> dict:
    R = Resolver(cfg)
    firms: dict[str, dict] = {}
    held = Counter()
    per_agency: dict[str, Counter] = defaultdict(Counter)

    def firm(fid, cur):
        return firms.setdefault(fid, {"id": fid, "cur": cur, "solo": Counter(), "as_partner": Counter(), "spv": Counter(),
                                      "items": [],
                                      "person": False, "registered": bool(cur), "public": bool(cur and cur["public"])})

    per_year: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))

    def tally(c, what):
        ag = agency_slug(c["agency"]) or c["agency"]
        per_agency[ag]["orders" if c["work"] in ("maintenance", "order") else what] += 1
        # works contracts by year of award, every one (named or not): the agency's awards per year
        if c["work"] not in ("maintenance", "order") and (c.get("date") or "")[:4].isdigit():
            y = per_year[ag][c["date"][:4]]
            y["n"] += 1
            if c.get("cr"):
                y["cr"] += c["cr"]
                y["n_cr"] += 1

    for c in contracts:
        if c.get("_withheld"):
            if c["work"] not in ("maintenance", "order"):
                held["withheld_at_source"] += 1
            tally(c, "held")
            continue
        raw = c["contractor"]
        cls = names.classify(raw)
        if cls != "company":
            held["withheld_at_source" if cls == "individual" else "no_builder"] += 1
            tally(c, "held")
            continue
        jv, ps = parties(raw, R.curated)
        unnamed = sum(1 for p in ps if p is None)
        resolved = []
        for p in ps:
            if p is None:
                continue
            fid, cur, via = R.resolve_via(p)
            if not cur and PUBLIC_BODY.search(p) and not REGISTERED.search(p):
                continue  # a public body doing the work itself ("State PWD", "Govt. of Kerala"): not a builder
            resolved.append((fid, cur, p, via))
        if not resolved:
            held["public_body" if not unnamed else "jv_unclear"] += 1
            tally(c, "held")
            continue
        ids = list(dict.fromkeys(f for f, _, _, _ in resolved))
        for fid, cur, p, via in resolved:
            F = firm(fid, cur)
            (F["spv"] if via == "spv" else F["as_partner"] if jv and len(ids) > 1 else F["solo"])[_tidy(strip_town(p))] += 1
            if names.reads_as_person(p):
                F["person"] = True
            if REGISTERED.search(p) or names._known(p) or names._known(strip_legal(p)):
                F["registered"] = True
        item = {k: c.get(k) for k in ("agency", "project", "id", "page", "status", "km", "cr", "mode", "work", "date",
                                      "states", "src", "url", "as_of", "late")}
        item["agency"] = agency_slug(c["agency"]) or c["agency"]
        for fid in ids:
            others = [o for o in ids if o != fid]
            firms[fid]["items"].append({**item, "jv": len(ids) > 1 or jv or unnamed > 0, "_partners": others,
                                        "_unnamed": unnamed})
        c["_firms"] = ids

    # which firms get a page
    pages: dict[str, dict] = {}
    for fid, F in firms.items():
        works = [i for i in F["items"] if i["work"] in ("works", "small")]
        if fid.startswith("k:") and not _distinctive(fid[2:]):
            F["why"] = "not_a_name"  # only business words ("Infrastructures Ltd"): never a page
        elif R.common(fid):
            F["why"] = "common_name"
        elif F["person"] and not (cfg["person_named_registered"] and F["registered"]):
            F["why"] = "person_named"
        elif not F["registered"]:
            F["why"] = "not_registered"
        elif len(works) < cfg["min_contracts"]:
            F["why"] = "below_threshold"
        else:
            F["why"] = None
        if F["why"] is None:
            pages[fid] = F
    # aggregate counts of what is held back: firms and the contracts that credit no page at all
    held_firms = Counter(F["why"] for F in firms.values() if F["why"])
    held_contracts = Counter()
    for c in contracts:
        ids = c.get("_firms")
        if not ids:
            continue
        if any(i in pages for i in ids):
            tally(c, "with_page")
        else:
            tally(c, "held")
            if c["work"] in ("maintenance", "order"):
                continue
            reasons = {firms[i]["why"] for i in ids}
            for why in ("person_named", "common_name", "not_registered", "below_threshold"):
                if why in reasons:
                    held_contracts[why] += 1
                    break

    if debug is not None:
        debug["firms"] = firms
    # slugs and names
    used: set[str] = set()
    rows = []
    for fid, F in pages.items():
        name = F["cur"]["name"] if F["cur"] else _display(F)
        slug = F["cur"]["slug"] if F["cur"] else slugify(strip_legal(re.sub(r"\((?:p|i|india)\)", " ", name, flags=re.I)))
        base, i = slug, 2
        while slug in used:
            slug, i = f"{base}-{i}", i + 1
        used.add(slug)
        F["slug"], F["name"] = slug, name
    for fid, F in pages.items():
        rows.append(_row(F, pages, cfg))
    rows.sort(key=lambda r: (-r["contracts"], r["name"].lower()))
    works = [c for c in contracts if c["work"] not in ("maintenance", "order")]
    totals = {"contracts": sum(1 for c in works if c.get("_firms") and any(i in pages for i in c["_firms"])),
              "builders": len(rows), "all_contracts": len(works),
              "orders": len(contracts) - len(works)}
    return {
        "settings": {"min_contracts": cfg["min_contracts"], "builder_lateness": cfg["builder_lateness"],
                     "person_named_registered": cfg["person_named_registered"]},
        "totals": totals,
        "held_back": {
            "firms": dict(held_firms),
            "contracts": {**dict(held_contracts), **dict(held)},
            "left_out": dict(left or {}),
        },
        "by_agency": {k: {**dict(v), "years": {y: {"n": int(x["n"]), "cr": round(x["cr"], 2) or None, "n_cr": int(x["n_cr"])}
                                              for y, x in sorted(per_year[k].items())}}
                      for k, v in sorted(per_agency.items())},
        "rows": rows,
    }


_ABBR_TAIL = re.compile(r"\s*\((?:[A-Z][A-Za-z&.\-]{1,9}|p|i|P|I)\)\s*$")


def clean_name(s: str) -> str:
    """A name as written, for showing: 'M/s', anything in brackets but '(India)' (an abbreviation, a person, a project
    company) and a trailing address dropped, spaces tidied."""
    return _tidy(strip_town(drop_brackets(_tidy(_MS.sub(" ", _OF.sub("", s))))))


def _display(F) -> str:
    """The name as the lists write it: a variant written alone first, one with its legal word (Ltd, Pvt, LLP) before
    one without, then the commonest, not all in capitals if one is."""
    cands = Counter()
    for v, n in (F["solo"] or F["as_partner"]).items():
        cands[clean_name(v)] += n
    # a spelling with its legal word first (the name shows what makes it a registered company), then the commonest
    ranked = sorted(cands.items(), key=lambda kv: (not REGISTERED.search(kv[0]), -kv[1], kv[0].isupper(), len(kv[0]), kv[0]))
    for v, _ in ranked:
        if not v.isupper():
            return v
    return ranked[0][0]


def _variants(F) -> list[str]:
    """Other spellings the lists use, one per key ('Dilip Buildcon Limited' is the same key as the name: not repeated)."""
    squash = lambda x: firm_key(x).replace(" ", "")  # noqa: E731
    seen, out = {squash(F["name"])}, []
    for v, _ in (F["solo"] + F["as_partner"]).most_common():
        c = clean_name(v)
        if squash(c) not in seen and names.classify(c) == "company" and not names.reads_as_person(c):
            seen.add(squash(c))
            out.append(c)
    return out[:5]


def _row(F, pages, cfg) -> dict:
    items = sorted(F["items"], key=lambda i: (i["date"] or "", i["project"] or ""), reverse=True)
    works = [i for i in items if i["work"] in ("works", "small")]
    orders = [i for i in items if i["work"] in ("maintenance", "order")]
    by_status = Counter(i["status"] for i in works)
    km = [i["km"] for i in works if i["km"]]
    out_items = []
    for i in works:
        partners = [pages[o]["slug"] for o in i["_partners"] if o in pages]
        x = {k: i[k] for k in ITEM_KEYS if k in i and k not in ("partners", "share", "cr_own")}
        x["partners"] = partners
        x["partners_other"] = len(i["_partners"]) - len(partners) + i.get("_unnamed", 0)
        # 2.32: what of the contract's value is this builder's own. A joint venture's contract is credited in full to
        # every partner as a contract (it holds it), but its value counts for a partner only at a published share
        # (config [[jv_share]]); with none published it is not added to the builder's value (05-Dec-2026: 24 JV
        # contracts, Rs 11,928 crore, were counted twice)
        sh = next((j for j in cfg.get("jv_shares", []) if j["firm"] == F["slug"] and j["project"] in (i["project"] or "").lower()),
                  None) if i["jv"] else None
        x["share"] = sh["share"] if sh else (None if i["jv"] else 1.0)
        x["cr_own"] = round(i["cr"] * x["share"], 2) if i["cr"] and x["share"] is not None else None
        if sh:
            x["share_source"] = sh["source"]
        if not cfg["builder_lateness"]:
            x.pop("late", None)
        else:
            x["late"] = i.get("late")
        out_items.append(x)
    row = {
        "slug": F["slug"], "name": F["name"],
        "also_written": _variants(F),
        "project_companies": [clean_name(v) for v, _ in F["spv"].most_common(8)
                              if names.classify(v) == "company" and not names.reads_as_person(v)],
        "contracts": len(works),
        "by_status": {s: by_status[s] for s in STATUSES if by_status[s]},
        "km": {"km": round(sum(km), 1) if km else None, "n": len(km)},
        # the builder's own value: contracts on its own in full, joint ventures at a published share; the full value
        # of its joint ventures with no published share apart (jv_cr), never added to it
        "value": {"cr": round(sum(x["cr_own"] for x in out_items if x["cr_own"]), 2) or None,
                  "n": sum(1 for x in out_items if x["cr_own"]),
                  "jv_n": sum(1 for x in out_items if x["jv"] and x["cr"] and x["cr_own"] is None),
                  "jv_cr": round(sum(x["cr"] for x in out_items if x["jv"] and x["cr"] and x["cr_own"] is None), 2) or None},
        "agencies": [{"key": k, "n": n} for k, n in Counter(i["agency"] for i in works).most_common()],
        "states": [{"name": k, "n": n} for k, n in Counter(s for i in works for s in i["states"]).most_common()],
        "jv": sum(1 for i in works if i["jv"]),
        "small": sum(1 for i in works if i["work"] == "small"),
        "orders": {"n": len(orders), "cr": round(sum(i["cr"] for i in orders if i["cr"]), 2) or None,
                   "agencies": [{"key": k, "n": n} for k, n in Counter(i["agency"] for i in orders).most_common()]},
        "items": out_items,
        "terminated": [i for i, x in enumerate(out_items) if x["status"] == "cancelled"],
        "sources": sorted({i["src"] for i in works}),
    }
    if cfg["builder_lateness"]:
        uc = [i for i in works if i["status"] == "building" and i.get("late") is not None and i.get("page")]
        row["late"] = {"late": sum(1 for i in uc if (i.get("late") or 0) > 0), "of": len(uc)}
    return row


def build_files(conn: sqlite3.Connection, files: dict[str, dict], today: date, cfg: dict | None = None,
                agency_slug=None) -> dict[str, dict]:
    cfg = cfg or load_config()
    contracts, left = collect(conn, files)
    sites = {a["key"]: a.get("site") for f in ("sh/index.json", "cr/index.json", "sx/index.json")
             for a in (files.get(f) or {}).get("agencies") or [] if a.get("site")}
    for c in contracts:
        if c["src"] == "state" and not c.get("url"):
            c["url"] = sites.get(c["agency"])
    if agency_slug is None:
        from . import agencies_export
        agency_slug = agencies_export.slug_lookup()
    body = build(contracts, cfg, today, agency_slug, left)
    as_of = {}
    for c in contracts:
        if c.get("as_of"):
            as_of[c["src"]] = max(as_of.get(c["src"], ""), c["as_of"][:10])
    sources = {k: {**v, "as_of": as_of.get(k)} for k, v in SOURCES.items()}
    return {FILE: {"contract_version": contract_version(), "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "today": today.isoformat(), "sources": sources, **body}}


def contract_version() -> str:
    from .citizen_export import CONTRACT_VERSION
    return CONTRACT_VERSION


# ---------------------------------------------------------------------------------------------------------- check
def check(out_dir: Path) -> list[str]:
    p = Path(out_dir) / FILE
    if not p.exists():
        return []
    try:
        ix = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [f"{FILE}: unreadable ({exc})"]
    errs: list[str] = []
    if ix.get("contract_version") != contract_version():
        errs.append(f"{FILE}: contract_version {ix.get('contract_version')!r}")
    for k in ("generated_at", "today", "sources", "settings", "totals", "held_back", "by_agency", "rows"):
        if k not in ix:
            errs.append(f"{FILE}: missing {k}")
    slugs = set()
    lateness = (ix.get("settings") or {}).get("builder_lateness")
    for r in ix.get("rows") or []:
        miss = [k for k in ROW_KEYS if k not in r]
        if miss:
            errs.append(f"{FILE}[{r.get('slug')}]: missing {miss}")
            continue
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", r["slug"]) or r["slug"] in slugs:
            errs.append(f"{FILE}: bad or duplicate slug {r['slug']!r}")
        slugs.add(r["slug"])
        if names.classify(r["name"]) != "company" or names.reads_as_person(r["name"]):
            errs.append(f"{FILE}[{r['slug']}]: the name does not read as a company")
        if any(names.reads_as_person(v) or names.classify(v) != "company" for v in r["also_written"]):
            errs.append(f"{FILE}[{r['slug']}]: a variant does not read as a company")
        if r["contracts"] != len(r["items"]):
            errs.append(f"{FILE}[{r['slug']}]: contracts != items")
        if r["contracts"] < (ix.get("settings") or {}).get("min_contracts", 1):
            errs.append(f"{FILE}[{r['slug']}]: fewer contracts than the threshold")
        if ("late" in r) != bool(lateness) or any(("late" in i) != bool(lateness) for i in r["items"]):
            errs.append(f"{FILE}[{r['slug']}]: lateness present though the switch is {'on' if lateness else 'off'}")
        for i in r["items"]:
            if not i.get("src") or i["src"] not in ix.get("sources", {}):
                errs.append(f"{FILE}[{r['slug']}]: an item without a known source")
                break
    for r in ix.get("rows") or []:
        for i in r.get("items") or []:
            bad = [s for s in i.get("partners") or [] if s not in slugs]
            if bad:
                errs.append(f"{FILE}[{r['slug']}]: partner without a page {bad[:2]}")
                break
    return errs


# ---------------------------------------------------------------------------------------------------------- standalone
def read_files(root: Path) -> dict[str, dict]:
    files = {}
    for rel in ("index.json", "projects.min.json", "sh/projects.min.json", "cr/projects.min.json", "metro/packages.json",
                "metro/awards.json", "metro/lines.min.json", "metro/index.json", "rail/projects.min.json",
                "rail/index.json", "sx/projects.min.json", "sh/index.json", "cr/index.json", "sx/index.json"):
        p = root / rel
        if p.exists():
            files[rel] = json.loads(p.read_text(encoding="utf-8"))
    for p in sorted((root / "tenders").rglob("*.json")) if (root / "tenders").exists() else []:
        files[p.relative_to(root).as_posix()] = json.loads(p.read_text(encoding="utf-8"))
    return files


def write(files: dict[str, dict], out_dir: Path) -> dict[str, int]:
    sizes = {}
    for rel, obj in files.items():
        path = Path(out_dir) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        data = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        sizes[rel] = len(data)
    return sizes


def db_file(db_path: str | Path | None = None) -> Path:
    from . import export
    return Path(db_path) if db_path else export._sqlite_path(config.DB_URL)


def main(out_dir: str | Path | None = None, db_path: str | Path | None = None) -> dict:
    """Standalone: builders/index.json and agencies/index.json from the DB and the files already in out_dir."""
    from . import agencies_export
    out = Path(out_dir or config.CITIZEN_OUT)
    files = read_files(out)
    ix = json.loads((out / "index.json").read_text(encoding="utf-8")) if (out / "index.json").exists() else {}
    today = date.fromisoformat(ix["today"]) if ix.get("today") else date.today()
    with sqlite3.connect(f"file:{db_file(db_path)}?mode=ro", uri=True) as conn:
        made = build_files(conn, files, today)
        made.update(agencies_export.build_files(conn, {**files, **made}, today))
        held = names.stored_names(conn)
        protect = "\n".join(r[0] or "" for r in conn.execute(
            "select coalesce(name,'')||' '||coalesce(description,'')||' '||coalesce(corridor,'') from registry_projects"))
    gate = names.gate_files(made, held["structured"], protect)
    sizes = write(made, out)
    errs = check(out) + agencies_export.check(out)
    b = made[FILE]
    return {"out": [str(out / k) for k in made], "bytes": sizes, "builders": b["totals"]["builders"],
            "contracts_with_page": b["totals"]["contracts"], "held_back": b["held_back"],
            "agencies": len(made[agencies_export.FILE]["rows"]), "names_gate": gate, "errors": errs}


def _cli(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m infra_tracker.builders_export", description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=str(config.CITIZEN_OUT))
    ap.add_argument("--db", default=None)
    ap.add_argument("--check", nargs="?", const="", default=None, metavar="DIR")
    a = ap.parse_args(argv)
    if a.check is not None:
        from . import agencies_export
        errs = check(Path(a.check or a.out)) + agencies_export.check(Path(a.check or a.out))
        print("builders/ agencies/ check " + ("OK" if not errs else "FAILED:\n  " + "\n  ".join(errs)))
        return 1 if errs else 0
    res = main(a.out, a.db)
    print(json.dumps(res, indent=1, default=str))
    return 1 if res.get("errors") else 0


if __name__ == "__main__":
    raise SystemExit(_cli())
