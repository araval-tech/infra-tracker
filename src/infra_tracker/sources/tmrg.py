"""The Metro Rail Guy (themetrorailguy.com): dated historical facts, evidence tier `specialist` (config/tmrg.toml).

Fetching: sources/tmrg_fetch.py (archive backfill once, then a weekly check; raw pages in the raw store; tmrg_posts).
This module reads the stored posts / info pages and keeps facts:

  tmrg_facts   one row per fact: post, entity (our public id) + how it was mapped, type, date + basis, "as of"
               (the post's publication date; an info page's last-modified date), contractor (companies only),
               value, package, bidder count, progress %, a quote of at most 15 words (verified against the
               post's text), confidence, whether it may set a current field (always false: see below), and its
               state: published | held (no entity / unverified / planned) | conflict (an official fact disagrees).

Fact types: tender_invited, bids_received, bid_l1, award, foundation_stone, opened_trial, opened, inauguration,
termination, sanction, progress, status. They are history: tender invited, bidders, lowest bidder, award with
contractor and value, groundbreaking, section openings, progress "as of" a post.

Evidence rule (the tier sits below official and above news; app/DESIGN.md "Evidence"): a fact with a verified
quote, an event word and an explicit date (stated in its sentence, or the post itself reports the event, i.e. its
title says the same thing) gets `tier.confidence` (0.8, the story gate) and is shown attributed to "The Metro Rail
Guy" with the post link; otherwise `undated_confidence` (0.7: event log only).
Staleness guard (`can_set_current`): status and progress facts never set a current field; any other fact may only
when it is newer than the project's latest official update. Facts that fail it and whose type can move a current
status chip downstream (opening, award, L1, termination, completion: enrich_export / the app's lead) are published
with confidence capped at `tier.stale_cap`, so a newer official fact always wins. Conflicts with official data are
logged (state `conflict`), never resolved in TMRG's favour.

Published to the shared paths: enrich_events / enrich_costs (extractor and source `tmrg`; data.tier "specialist",
data.as_of, data.current) for every mapped entity (NHAI / MoRTH / NHIDCL packages and corridors, state expressways,
metro lines, RRTS, HSR), so each layer picks them up; the metro, rail and HSR layers read enrich_events by entity id.
Personal data: names after honorifics / titles (Shri, Mr., Dr., Minister, CM, PM ...) are cut from quotes.
"""

from __future__ import annotations

import re
import tomllib
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from sqlalchemy import Boolean, Column, Float, Integer, MetaData, String, Table, Text, inspect, select

from .. import config, db
from ..dates import find_dates
from . import award_store as S
from .tmrg_fetch import tmrg_posts

SOURCE = "tmrg"
CONFIG = config.REPO_ROOT / "config" / "tmrg.toml"

fact_metadata = MetaData()

tmrg_facts = Table(
    "tmrg_facts", fact_metadata,
    Column("id", String(64), primary_key=True),
    Column("post_id", String(20), nullable=False, index=True),
    Column("url", Text),
    Column("post_title", Text),
    Column("post_kind", String(10)),  # post | page
    Column("as_of", String(10)),  # the post's publication date (pages: last modified)
    Column("entity_id", String(160), index=True),
    Column("entity_kind", String(20)),  # metro_line | metro_project | rrts | hsr | project | corridor
    Column("mapped_by", String(40)),  # metro_catalogue | config | corridor_index | none
    Column("event_type", String(30), nullable=False),
    Column("event_date", String(10)),
    Column("date_kind", String(10)),  # actual | reported | planned
    Column("date_basis", String(12)),  # stated | post_date
    Column("contractor", Text),
    Column("value_cr", Float),
    Column("package", String(40)),
    Column("bidders", Integer),
    Column("progress_pct", Float),
    Column("quote", Text),  # <= 15 words
    Column("quote_verified", Boolean),
    Column("date_verified", Boolean),
    Column("confidence", Float),
    Column("current", Boolean),  # may it set a current field (staleness guard)
    Column("state", String(12)),  # published | held | conflict
    Column("note", Text),
    Column("updated_at", String(40)),
)


def ensure_tables(eng) -> None:
    from . import tmrg_fetch as T
    from .. import enrich_store as es

    es.ensure_tables(eng)
    T.ensure_tables(eng)
    have = set(inspect(eng).get_table_names())
    if "tmrg_facts" not in have:
        fact_metadata.create_all(eng)


@lru_cache(maxsize=4)
def load_config(path: str | None = None) -> dict:
    with open(path or CONFIG, "rb") as fh:
        cfg = tomllib.load(fh)
    cfg["_maps"] = [(re.compile(m["pattern"], re.I), m["entity"], m.get("kind", "project")) for m in cfg.get("map", [])]
    return cfg


# ---------------------------------------------------------------------------
# the staleness guard
# ---------------------------------------------------------------------------

HISTORY_ONLY = ("status", "progress")
# types that can move a current status chip downstream (enrich_export lead / reconciliation, app deriveLead)
CURRENT_MOVING = ("opened", "opened_trial", "inauguration", "completion", "award", "bid_l1", "termination", "retender")


def can_set_current(event_type: str, as_of: str | None, latest_official: str | None) -> bool:
    """May a specialist fact change a current field of a project? Status / progress: never. Anything else: only when
    it is dated and newer than the project's latest official update (unknown official date: no)."""
    if event_type in HISTORY_ONLY:
        return False
    if not as_of or not latest_official:
        return False
    return as_of[:10] > latest_official[:10]


def published_confidence(event_type: str, base: float, current: bool, cfg: dict | None = None) -> float:
    cfg = cfg or load_config()
    if not current and event_type in CURRENT_MOVING:
        return min(base, float(cfg["tier"]["stale_cap"]))
    return base


# ---------------------------------------------------------------------------
# rules
# ---------------------------------------------------------------------------

_WORD = r"[A-Z][A-Za-z0-9&.'’\-]*"
_COMPANY = rf"(?P<who>(?:{_WORD})(?:[ ](?:{_WORD}|&|and|of|\([A-Z&\-]{{2,10}}\)|JV|–|-)){{0,8}}?)"
_WHEN = r"(?:\s+(?:on\s+)?(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|today|yesterday|recently))?"
EVENTS: list[tuple[str, re.Pattern]] = [
    ("bid_l1", re.compile(r"\bemerg\w*\s+(?:as\s+)?(?:the\s+)?(?:l-?1|lowest)\b|\blowest\s+bidd?er\b|\bL-?1\b(?:\s+bidd?er)?", re.I)),
    ("award", re.compile(r"\b(?:awarded|letter\s+of\s+(?:award|acceptance)|\bLoA\b|bag(?:s|ged)|won|wins|secur(?:es|ed))\b"
                         r"(?=.{0,120}\b(?:contract|package|tender|order|work|civil|design)\b)", re.I)),
    ("bids_received", re.compile(r"\b(?:bids?|bidders|companies|firms)\b.{0,40}\b(?:submitted|received|placed|participated|"
                                 r"opened|competing|in\s+the\s+fray)\b|\btechnical\s+bids?\b.{0,20}\bopened\b", re.I)),
    ("tender_invited", re.compile(r"\b(?:invit\w+|float\w+|issu\w+|call\w*\s+for)\s+(?:the\s+)?(?:bids?|tenders?|RFPs?|RFQs?|"
                                  r"EOIs?|RFQ-cum-RFP)\b|\btenders?\s+(?:has|have)\s+been\s+(?:invited|floated|issued)", re.I)),
    ("foundation_stone", re.compile(r"\bfoundation\s+stones?\b|\bbhoomi\s*pu[jy]an\b|\bground[- ]?breaking\b", re.I)),
    ("opened_trial", re.compile(r"\btrial\s+runs?\b.{0,40}\b(?:began|begun|started|commenced|conducted|flagged)|"
                                r"\b(?:began|started|commenced)\b.{0,30}\btrial\s+runs?\b", re.I)),
    ("inauguration", re.compile(r"\binaugurat\w*\b|\bflagged\s+off\b", re.I)),
    ("opened", re.compile(r"\b(?:opened|opens|thrown\s+open)\b.{0,30}\b(?:passengers?|commuters?|public|traffic|"
                          r"commercial\s+operations?)\b|\bcommercial\s+operations?\b.{0,30}\b(?:began|begun|started|commenced)\b", re.I)),
    ("termination", re.compile(r"\bterminat(?:ed|ion)\b|\bforeclos\w+|\bcontract\b.{0,20}\bcancell?ed\b", re.I)),
    ("sanction", re.compile(r"\b(?:approved|sanctioned|cleared|nod)\b.{0,40}\b(?:cabinet|union|government|board|ccea|pib)\b|"
                            r"\b(?:cabinet|ccea)\b.{0,40}\b(?:approved|cleared|nod)\b", re.I)),
    ("progress", re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s?%\s+(?:of\s+(?:the\s+)?)?(?:\w+\s+){0,3}"
                            r"(?:work|construction|progress|complete|completed|physical)", re.I)),
]
PLANNED = re.compile(r"\b(?:will|would|shall|to\s+be|expected|likely|plan(?:s|ned)?|soon|scheduled\s+to|set\s+to|"
                     r"aims?\s+to|target(?:s|ed)?|by\s+the\s+end\s+of|upcoming|next)\b", re.I)
NEGATED = re.compile(r"\b(?:not|yet\s+to|no|never|without|fail\w*|delay\w*\s+in)\b", re.I)
_VALUE = re.compile(r"(?:Rs\.?|₹|INR)\s*([\d,]+(?:\.\d+)?)\s*(crores?|cr\b|lakhs?)", re.I)
_PACKAGE = re.compile(r"\b(?:packages?|pkgs?|contracts?|reach(?:es)?)\b\s*(?:no\.?\s*)?[-:#]?\s*"
                      r"((?:[A-Z]{1,5}-?)?\d{1,3}[A-Z]?|[IVX]{1,5})\b", re.I)
_PCT = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s?%")
_COUNT = re.compile(r"\b(\d{1,2}|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(?:bids|bidders|companies|"
                    r"firms|contractors|consortiums?)\b", re.I)
_NUMWORD = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
_PERSON = re.compile(r"\b((?:Shri|Smt|Sh|Mr|Mrs|Ms|Dr|Prof|Hon'?ble|Prime\s+Minister|PM|Chief\s+Minister|CM|Union\s+Minister|"
                     r"Minister|Governor|Mayor|Chairman|MD|Managing\s+Director|Director)\.?)\s+((?:[A-Z][a-z]+|[A-Z]\.)"
                     r"(?:\s+(?:[A-Z][a-z]+|[A-Z]\.)){0,3})")
_TITLE_TYPES = {"bid_l1": re.compile(r"lowest|\bL-?1\b", re.I), "award": re.compile(r"award|bag|win|won|secure|contract", re.I),
                "bids_received": re.compile(r"\bbid", re.I), "tender_invited": re.compile(r"tender|bids|RFP|RFQ", re.I),
                "foundation_stone": re.compile(r"foundation|bhoomi|ground", re.I),
                "opened_trial": re.compile(r"trial", re.I), "inauguration": re.compile(r"inaugurat|flag", re.I),
                "opened": re.compile(r"open|operation", re.I), "termination": re.compile(r"terminat|cancel|foreclos", re.I),
                "sanction": re.compile(r"approv|sanction|nod|clear", re.I), "progress": re.compile(r"progress|update|%", re.I)}
_CONTRACTOR_STOP = re.compile(r"^(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|They|He|She|We|I|"
                              r"The|This|That|It|Its|In|On|At|For|With|After|Before|Earlier|Today|Yesterday|Bids|Tender|"
                              r"Contract|Package|Metro|NHAI|MMRDA|MMRCL|DMRC|NCRTC|NHSRCL|BMRCL|CMRL|GMRC|MAHA|UPMRC|"
                              r"Government|Ministry|Cabinet|Officials?|Sources?|According)\b")


def redact_people(s: str) -> str:
    """'Shri Narendra Modi inaugurated' -> 'Shri [name] inaugurated' (titles kept, personal names cut)."""
    return _PERSON.sub(lambda m: f"{m.group(1)} [name]", S.redact(s) or "")


def sentences(text: str) -> list[str]:
    out = []
    for line in (text or "").splitlines():
        for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“\"(])", line):
            s = s.strip()
            if len(s) >= 12:
                out.append(s)
    return out


def short_quote(sentence: str, start: int, n: int = 15) -> str:
    """At most n words of the sentence around character offset `start` (the event word), verbatim."""
    words = sentence.split()
    if len(words) <= n:
        return " ".join(words)
    pos = len(sentence[:start].split())
    lo = max(0, min(pos - n // 3, len(words) - n))
    return " ".join(words[lo:lo + n])


def _crore(m: re.Match | None) -> float | None:
    """'Rs. 1,121.63 crore' -> 1121.63; under ₹1 crore (a lakh figure, a rate, a misread) -> None."""
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    v = round(v / 100, 4) if m.group(2).lower().startswith("lakh") else v
    return v if 1 <= v <= 500000 else None


def _contractor(sentence: str, etype: str) -> str | None:
    pats = []
    if etype == "bid_l1":
        pats = [rf"{_COMPANY}{_WHEN}\s+(?:has\s+|have\s+)?(?:emerged|emerges|was|is)\s+(?:declared\s+)?(?:as\s+)?(?:the\s+)?(?:l-?1|lowest)",
                rf"lowest\s+bidd?er\s+(?:is|was)?\s*:?\s*{_COMPANY}"]
    elif etype == "award":
        pats = [rf"{_COMPANY}{_WHEN}\s+(?:has\s+been|have\s+been|was|were|has|have)?\s*(?:awarded|bagged|won|secured|bags|wins|secures)",
                rf"awarded\s+(?:the\s+)?(?:\w+\s+){{0,6}}?(?:contract|package|tender|work)\s+to\s+{_COMPANY}",
                rf"awarded\s+to\s+{_COMPANY}"]
    for p in pats:
        m = re.search(p, sentence)
        if m:
            who = m.group("who").strip(" ,–-")
            who = re.sub(r"^(?:The|While|After|As|And|But)\s+", "", who)
            if _CONTRACTOR_STOP.match(who) or len(who) < 2:
                continue
            if _PERSON.search(who):
                return None
            return who[:120]
    return None


# TMRG's headline style: "<who> Wins <project>'s Package C7" (= lowest bidder in its usage; an award only when the
# post says awarded / LoA), "<who> Awarded <project>'s ...", "<who> Lowest Bidder(s) for ...", "5 Bidders for ...",
# "<body> Invites Bids for ...", "... Inaugurated", "... Trial Runs", "Foundation Stone ...", "... Terminated".
TITLE_RULES: list[tuple[str, re.Pattern]] = [
    ("bids_received", re.compile(r"^(?P<n>\d{1,2}|Two|Three|Four|Five|Six|Seven|Eight|Nine|Ten)\s+Bidders?\b", re.I)),
    ("bid_l1", re.compile(r"^(?P<who>.+?)\s+(?:(?:is|are|emerges?|emerged)\s+)?(?:the\s+)?(?:Lowest|L-?1)\s+Bidders?\b", re.I)),
    ("award", re.compile(r"^(?P<who>.+?)\s+(?:Awarded|Gets\s+LoA|Receives\s+LoA|Signs?\s+Contract)\b", re.I)),
    ("wins", re.compile(r"^(?P<who>.+?)\s+(?:Wins?|Bags?|Secures?)\s+(?P<what>.+)$", re.I)),
    ("tender_invited", re.compile(r"\b(?:Invites?|Re-?invites?|Floats?|Issues?)\s+(?:Bids|Tenders?|RFP|RFQ|EOI)\b|\bTenders?\s+(?:Floated|Invited)\b", re.I)),
    ("bids_received", re.compile(r"^(?P<who>.+?)\s+Bids?\s+for\b|\bOnly\s+Bidder\b", re.I)),
    ("foundation_stone", re.compile(r"\bFoundation\s+Stone\b|\bBhoomi\s*Pujan\b|\bGround[- ]?breaking\b", re.I)),
    ("opened_trial", re.compile(r"\bTrial\s+Runs?\b", re.I)),
    ("inauguration", re.compile(r"\bInaugurat\w*\b|\bFlagged\s+Off\b", re.I)),
    ("opened", re.compile(r"\bOpens?\s+(?:for|to)\b|\bOpened\b|\bCommercial\s+Operations?\b", re.I)),
    ("termination", re.compile(r"\bTerminat\w*\b|\bForeclos\w*\b|\bContract\s+Cancell?ed\b", re.I)),
]
_TITLE_NOT_EVENT = re.compile(r"\b(?:to|will|may|could|likely|set\s+to|plans?|proposed?|soon|next|by\s+20\d\d|"
                              r"deadline|delayed?|when|why|how|\?)\b|\?", re.I)
_AWARD_BODY = re.compile(r"\bawarded\b|letter\s+of\s+(?:award|acceptance)|\bLoA\b|contract\s+(?:was\s+|has\s+been\s+)?signed",
                         re.I)
_BACKGROUND = re.compile(r"\b(?:prior\s+to\s+this|previously|in\s+the\s+past|other\s+(?:contracts?|packages?|projects?)|"
                         r"also\s+(?:won|bagged|bid)|has\s+also|had\s+also|elsewhere|besides)\b", re.I)


def _who(raw: str | None) -> str | None:
    w = " ".join((raw or "").replace("’s", "").split()).strip(" ,:–-[]")
    w = re.sub(r"^\[[^\]]*\]\s*", "", w)  # "[Pics] ..."
    if not w or len(w) > 90 or _CONTRACTOR_STOP.match(w) or _PERSON.search(w):
        return None
    if re.search(r"\b(?:Metro|Railway|Rail|NHAI|Corporation|Authority|Government|Ministry|MMRDA|NCRTC|NHSRCL)\b", w) \
            and not re.search(r"\b(?:Ltd|Limited|Infra|Constructions?|Engineering|JV|Projects)\b", w):
        return None  # the client ("DMRC Invites ..."), not a contractor
    from .. import names  # the one rule: a name without a company word may be a person's and is not stored
    return names.stored(w)


def title_facts(post: dict, as_of: str | None, nq: int) -> list[dict]:
    title = post.get("title") or ""
    t = re.sub(r"^\s*[\[(](?:pics?|photos?|video|exclusive|update)[\])]\s*", "", title, flags=re.I)
    if _TITLE_NOT_EVENT.search(re.sub(r"\b(?:to|for)\s+(?:build|construct|supply|design)\b", "", t)) and \
            not re.search(r"\bWins?\b|\bAwarded\b|\bLowest\b|\bBidders?\b|\bInvites?\b", t):
        return []
    out = []
    for etype, rx in TITLE_RULES:
        m = rx.search(t)
        if not m:
            continue
        g = m.groupdict()
        if etype == "wins":
            etype = "award" if _AWARD_BODY.search((post.get("text") or "")[:1500]) else "bid_l1"
        fact = {"event_type": etype, "sentence": title, "start": m.start(), "quote": redact_people(short_quote(title, m.start(), nq)),
                "event_date": as_of, "date_basis": "post_date", "date_kind": "reported", "as_of": as_of,
                "title_says": True, "date_in_sentence": False, "from_title": True, "contractor": None,
                "value_cr": None, "package": None, "bidders": None, "progress_pct": None}
        if etype in ("award", "bid_l1"):
            fact["contractor"] = _who(g.get("who"))
            body = (post.get("text") or "")[:3000]
            vm = _VALUE.search(body)
            fact["value_cr"] = _crore(vm)
        if etype == "bids_received" and g.get("n"):
            n = g["n"].lower()
            fact["bidders"] = int(n) if n.isdigit() else _NUMWORD.get(n)
        if etype in ("award", "bid_l1", "tender_invited", "bids_received"):
            pk = _PACKAGE.search(t)
            fact["package"] = pk.group(1).strip() if pk else None
        out.append(fact)
        break
    return out


def extract_post(post: dict, cfg: dict | None = None) -> list[dict]:
    """Rule facts of one stored post: the headline's event (dated by the post) and dated history sentences in the
    body (an explicit date in the sentence). Unmapped; `run` maps them."""
    cfg = cfg or load_config()
    nq = int(cfg["tier"]["max_quote_words"])
    title = post.get("title") or ""
    as_of = (post.get("published") if post.get("kind") == "post" else post.get("modified") or post.get("published")) or ""
    as_of = as_of[:10] or None
    out = title_facts(post, as_of, nq) if post.get("kind") == "post" else []
    seen = {(f["event_type"], f["event_date"]) for f in out}
    for s in sentences(post.get("text") or ""):
        if _BACKGROUND.search(s):
            continue
        for etype, rx in EVENTS:
            m = rx.search(s)
            if not m:
                continue
            pre = s[max(0, m.start() - 60):m.start()]
            near = s[max(0, m.start() - 60):m.end() + 30]
            if etype != "progress" and NEGATED.search(pre[-25:]):
                break
            if PLANNED.search(near) and etype != "progress":
                break
            ds = [d for d in find_dates(s) if len(d[0]) >= 7]
            if not ds:
                break  # body facts need their own date: the post's date is only for the headline
            date = ds[0][0]
            if (etype, date) in seen:
                break
            seen.add((etype, date))
            fact = {"event_type": etype, "sentence": s, "start": m.start(),
                    "quote": redact_people(short_quote(s, m.start(), nq)), "event_date": date, "date_basis": "stated",
                    "date_kind": "actual", "as_of": as_of, "title_says": False, "date_in_sentence": True,
                    "from_title": False, "value_cr": None, "contractor": None, "package": None, "bidders": None,
                    "progress_pct": None}
            if etype in ("award", "bid_l1"):
                fact["contractor"] = _who(_contractor(s, etype))
                fact["value_cr"] = _crore(_VALUE.search(s))
            if etype in ("award", "bid_l1", "tender_invited", "bids_received"):
                pk = _PACKAGE.search(s)
                fact["package"] = pk.group(1).strip() if pk else None
            if etype == "bids_received":
                cm = _COUNT.search(s)
                if not cm:
                    break
                w = cm.group(1).lower()
                fact["bidders"] = int(w) if w.isdigit() else _NUMWORD.get(w)
            if etype == "progress":
                fact["progress_pct"] = float(m.group(1))
                fact["event_type"] = "progress"
                if fact["progress_pct"] > 100:
                    break
            out.append(fact)
            break  # one fact type per sentence: the first rule that fits (order above = precedence)
    return out


# ---------------------------------------------------------------------------
# mapping: post / sentence -> our ids
# ---------------------------------------------------------------------------

class Mapper:
    """Metro catalogue (systems, lines, projects with their aliases) + config table + the road corridor index."""

    def __init__(self, conn, cfg: dict):
        from . import metro_catalogue as MC
        from .award_link import Index

        self.MC = MC
        self.cat = MC.cached()
        self.cfg = cfg
        present = {r.public_id: (r.agency, r.status_key) for r in conn.execute(select(
            db.registry_projects.c.public_id, db.registry_projects.c.agency, db.registry_projects.c.status_key).where(
            db.registry_projects.c.present.is_(True)))}
        self.present = present
        self.road = Index.build(conn, agencies=("NHAI", "MoRTH", "NHIDCL", "UPEIDA", "MSRDC", "HSIIDC"))

    def metro(self, text: str, cats: list[str]) -> tuple[str | None, str | None, str]:
        systems = self.cat.systems_in_text(f"{text} {' '.join(cats)}")
        if not systems:
            return None, None, "none"
        lines = [l for l in self.cat.lines.values() if l.system in systems and self.MC.line_mentioned(self.cat, l.id, text)]
        # the most specific line: an extension before its parent line
        lines = [l for l in lines if not any(o.parent == l.id for o in lines)]
        if len(lines) == 1:
            pid = lines[0].public_id(self.cat)
            if pid in self.present:
                return pid, "metro_line", "metro_catalogue"
        pk = self.MC.best_project(self.cat, text, systems)
        if pk:
            pls = [l for l in self.cat.lines_of_project(pk) if l.public_id(self.cat) in self.present]
            if len(pls) == 1:  # a sanctioned project of one line
                return pls[0].public_id(self.cat), "metro_line", "metro_catalogue:project"
            return None, None, f"project:{pk}"
        return None, None, "system:" + ",".join(systems)

    def config_map(self, text: str) -> tuple[str | None, str | None]:
        for rx, ent, kind in self.cfg["_maps"]:
            if rx.search(text or ""):
                return ent, kind
        return None, None

    def road_map(self, text: str) -> tuple[str | None, str | None, list[str]]:
        lk = self.road.link(text)
        if lk.status == "accepted" and lk.entity_id:
            return lk.entity_id, lk.entity_kind, lk.reasons
        if lk.entity_kind == "corridor" and lk.entity_id:
            return lk.entity_id, "corridor", lk.reasons
        return None, None, lk.reasons

    def map(self, title: str, cats: list[str], sentence: str) -> tuple[str | None, str | None, str]:
        ent, kind = self.config_map(f"{title} {sentence}")
        if ent:
            return ent, kind, "config"
        why = "none"
        for text in (sentence, title):
            if not text:
                continue
            ent, kind, how = self.metro(text, cats if text is title else [])
            if ent:
                return ent, kind, how
            if how != "none" and (why == "none" or how.startswith("project:")):
                why = how
        if re.search(r"expressway|highway|\bNH-?\d|corridor|bharatmala|ring road", f"{title} {' '.join(cats)}", re.I):
            for text in (f"{title} {sentence}".strip(), title):
                ent, kind, _ = self.road_map(text)
                if ent:
                    return ent, kind, "corridor_index"
            why = "road: no corridor / package matched"
        return None, None, why


# ---------------------------------------------------------------------------
# official dates (staleness), conflicts, publish
# ---------------------------------------------------------------------------

def latest_official(conn) -> dict[str, str]:
    """public id -> the date of the project's latest official update: NHAI / MoRTH / NHIDCL / state-agency records
    are refreshed by their own feeds (registry last_seen); metro / RRTS / HSR / rail lines: the newest official-tier
    fact (metro_facts) or the registry's last change."""
    out = {}
    for r in conn.execute(select(db.registry_projects.c.public_id, db.registry_projects.c.agency,
                                 db.registry_projects.c.last_seen, db.registry_projects.c.source_updated_at)):
        if r.agency in ("NHAI", "MoRTH", "NHIDCL", "UPEIDA", "MSRDC", "HSIIDC"):
            out[r.public_id] = (r.last_seen or r.source_updated_at or "")[:10]
    try:
        from . import metro_store as ms
        if inspect(conn).has_table("metro_facts"):
            for subj, d in conn.execute(select(ms.metro_facts.c.subject, ms.metro_facts.c.as_of).where(
                    ms.metro_facts.c.tier == "official")):
                if subj and subj.startswith("line:") and d:
                    pid = re.sub(r"[^a-z0-9]+", "-", subj[5:].lower())
                    for k in (f"metro-{pid}", f"rrts-{pid}"):
                        if d > out.get(k, ""):
                            out[k] = d[:10]
    except Exception:  # noqa: BLE001 - the metro tables are another layer's; without them no metro date is known
        pass
    for r in conn.execute(select(db.registry_project_versions.c.registry_id, db.registry_project_versions.c.snapshot_date)
                          .where(db.registry_project_versions.c.kind == "change")):
        pid = re.sub(r"[^a-z0-9]+", "-", r.registry_id.replace(":", "-").lower())
        if r.registry_id.split(":")[0] in ("hsr", "rrts", "rail", "dfc") and r.snapshot_date > out.get(pid, ""):
            out[pid] = r.snapshot_date
    return out


def _tokens(s: str | None) -> set[str]:
    stop = {"ltd", "limited", "pvt", "private", "the", "and", "infra", "infrastructure", "projects", "construction",
            "company", "india", "jv", "co", "engineering"}
    return {w for w in re.findall(r"[a-z0-9&]+", (s or "").lower()) if w not in stop and len(w) >= 2}


def conflict_of(f: dict, reg: dict | None, official_events: list[dict]) -> str | None:
    """An official fact that disagrees with this one (logged, never resolved in the specialist's favour)."""
    if f["event_type"] == "award" and f.get("contractor"):
        for e in official_events:
            if e["event_type"] != "award" or not e.get("contractor"):
                continue
            near = e.get("event_date") and f.get("event_date") and abs(int(e["event_date"][:4]) - int(f["event_date"][:4])) <= 1
            if near and not (_tokens(e["contractor"]) & _tokens(f["contractor"])):
                return f"official award to {e['contractor']} ({e['event_date']}, {e['source']})"
    if f["event_type"] in ("opened", "inauguration") and reg and reg.get("status_key") in (
            "approved_not_awarded", "awarded_not_started", "approved_not_started", "awaiting_approval"):
        return f"official status today: {reg['status_key']}"
    return None


def run(eng, *, log=print) -> dict:
    """Extract every stored post, map, apply the evidence rule + staleness guard, stage, publish."""
    ensure_tables(eng)
    cfg = load_config()
    tier = cfg["tier"]
    from .. import enrich_store as es

    with eng.connect() as conn:
        posts = [dict(r) for r in conn.execute(select(tmrg_posts)).mappings()]
        mp = Mapper(conn, cfg)
        lo = latest_official(conn)
        reg = {r.public_id: dict(r._mapping) for r in conn.execute(select(
            db.registry_projects.c.public_id, db.registry_projects.c.status_key, db.registry_projects.c.contractor,
            db.registry_projects.c.agency))}
        off_ev = defaultdict(list)
        for e in conn.execute(select(es.enrich_events.c.entity_id, es.enrich_events.c.event_type,
                                     es.enrich_events.c.event_date, es.enrich_events.c.source, es.enrich_events.c.data)
                              .where(es.enrich_events.c.extractor.in_(["nhai_awards", "exchange_filing", "curated",
                                                                       "nhidcl_status"]))):
            d = db.loads(e.data, {}) or {}
            off_ev[e.entity_id].append({"event_type": e.event_type, "event_date": e.event_date, "source": e.source,
                                        "contractor": d.get("contractor")})
    now = db.now_iso()
    staged, events, costs = [], [], []
    st = Counter()
    for p in posts:
        cats = db.loads(p.get("categories"), []) or []
        facts = extract_post(p, cfg)
        if not facts:
            continue
        t_ent, t_kind, t_how = mp.map(p["title"] or "", cats, "")  # the post's own project, from its headline
        for f in facts:
            ent, kind, how = t_ent, t_kind, t_how
            if not f.get("from_title"):  # a dated body sentence: only about the headline's project
                s_ent, s_kind, s_how = mp.map("", [], f["sentence"])
                if s_ent and s_ent != t_ent:
                    if t_ent:
                        continue  # another project named in passing
                    ent, kind, how = s_ent, s_kind, s_how
            qv = " ".join(f["quote"].replace("[name]", "").split()) != "" and _verbatim(f["quote"], f["sentence"])
            explicit = f["date_in_sentence"] or f["title_says"]
            base = float(tier["confidence"] if (qv and explicit) else tier["undated_confidence"])
            current = can_set_current(f["event_type"], f["as_of"], lo.get(ent or ""))
            conf = published_confidence(f["event_type"], base, current, cfg)
            conflict = conflict_of(f, reg.get(ent or ""), off_ev.get(ent or "", [])) if ent else None
            state = "conflict" if conflict else ("published" if ent and qv and f["date_kind"] != "planned" else "held")
            note = conflict or (None if ent else f"no entity ({how})")
            fid = S.sid(SOURCE, p["id"], f["event_type"], f["event_date"], f["sentence"][:120])
            row = {"id": fid, "post_id": p["id"], "url": p["url"], "post_title": (p["title"] or "")[:300],
                   "post_kind": p["kind"], "as_of": f["as_of"], "entity_id": ent, "entity_kind": kind,
                   "mapped_by": how, "event_type": f["event_type"], "event_date": f["event_date"],
                   "date_kind": f["date_kind"], "date_basis": f["date_basis"], "contractor": f["contractor"],
                   "value_cr": f["value_cr"], "package": f["package"], "bidders": f["bidders"],
                   "progress_pct": f["progress_pct"], "quote": f["quote"], "quote_verified": qv,
                   "date_verified": f["date_in_sentence"] or f["date_basis"] == "post_date", "confidence": conf,
                   "current": current, "state": state, "note": note, "updated_at": now}
            staged.append(row)
            st[f"{state}:{f['event_type']}"] += 1
            if state != "published" or f["event_type"] not in _EVENT_TYPES():
                continue
            data = {"tier": tier["name"], "as_of": f["as_of"], "current": current, "post_kind": p["kind"],
                    "doc_title": p["title"], "doc_date": f["as_of"], "contractor": f["contractor"],
                    "package": f["package"], "value_cr": f["value_cr"], "mapped_by": how}
            events.append({"id": S.sid("tmrg-ev", ent, f["event_type"], f["event_date"], fid), "entity_id": ent,
                           "entity_kind": "corridor" if kind == "corridor" else "project",
                           "event_type": f["event_type"], "stage": S.stage_of(f["event_type"]),
                           "event_date": f["event_date"], "date_kind": f["date_kind"], "date_basis":
                           "stated" if f["date_basis"] == "stated" else "document_date", "scope": "whole",
                           "section": None, "title": _title(f["event_type"], f["date_kind"]), "quote": f["quote"],
                           "quote_verified": qv, "date_verified": row["date_verified"], "source": SOURCE,
                           "source_url": p["url"], "doc_id": p["id"], "publisher": tier["label"], "confidence": conf,
                           "extractor": SOURCE, "curated": False, "data": db.dumps(data), "first_seen_at": now,
                           "updated_at": now})
            if f["event_type"] == "award" and f["value_cr"]:
                amt = int(round(f["value_cr"] * 1e7))
                costs.append({"id": S.sid("tmrg-cost", ent, amt, f["event_date"]), "entity_id": ent,
                              "entity_kind": "corridor" if kind == "corridor" else "project", "item_type": "document",
                              "item_id": p["id"], "cost_kind": "awarded_bid", "amount_inr": amt, "basis": "unknown",
                              "as_of_date": f["event_date"], "incl_gst": None, "scope_km": None,
                              "scope_note": f["package"], "raw_text": f"{f['value_cr']:g} crore", "source": SOURCE,
                              "source_url": p["url"], "evidence": f["quote"], "quote_verified": qv,
                              "confidence": min(conf, base), "extractor": SOURCE,
                              "data": db.dumps({"publisher": tier["label"], "tier": tier["name"],
                                                "contractor": f["contractor"], "as_of": f["as_of"]}),
                              "created_at": now})
    with eng.begin() as conn:
        conn.execute(tmrg_facts.delete())
        for r in {x["id"]: x for x in staged}.values():
            conn.execute(tmrg_facts.insert().values(**r))
        conn.execute(tmrg_posts.update().values(extracted_at=now))
    pub = S.publish(eng, SOURCE, events, costs)
    out = {"posts": len(posts), "facts": len(staged), **{f"published_{k}": v for k, v in pub.items()}}
    log(f"[tmrg] {out}")
    return out


def _verbatim(quote: str, sentence: str) -> bool:
    """The quote (names cut) occurs in the sentence word for word."""
    parts = [p.strip() for p in quote.split("[name]")]
    s = " ".join(sentence.split())
    pos = 0
    for part in parts:
        if not part:
            continue
        i = s.find(" ".join(part.split()), pos)
        if i < 0:
            return False
        pos = i + len(part)
    return True


@lru_cache(maxsize=1)
def _EVENT_TYPES() -> tuple:
    try:
        from ..enrich_extract import EVENT_TYPES
        return tuple(EVENT_TYPES)
    except Exception:  # noqa: BLE001
        return ("award", "bid_l1", "foundation_stone", "opened_trial", "opened", "inauguration", "termination",
                "sanction")


def _title(etype: str, kind: str) -> str:
    try:
        from ..enrich_extract import event_title
        return event_title(etype, "planned" if kind == "planned" else "actual")
    except Exception:  # noqa: BLE001
        return etype.replace("_", " ")


def summary(eng) -> dict:
    ensure_tables(eng)
    with eng.connect() as conn:
        facts = [dict(r) for r in conn.execute(select(tmrg_facts)).mappings()]
        posts = conn.execute(select(tmrg_posts.c.kind, tmrg_posts.c.published)).all()
    pub = [f for f in facts if f["state"] == "published"]
    kind_of = lambda f: f["entity_kind"] or "none"  # noqa: E731
    gained = defaultdict(set)
    for f in pub:
        if f["event_type"] in ("award", "bid_l1") and f["contractor"]:
            gained["contractor"].add(f["entity_id"])
        if f["event_type"] == "award":
            gained["award"].add(f["entity_id"])
        if f["event_type"] in ("opened", "opened_trial", "inauguration"):
            gained["opening"].add(f["entity_id"])
        if f["event_type"] in ("status", "progress"):
            gained["status"].add(f["entity_id"])
    dates = sorted(f["as_of"] for f in facts if f["as_of"])
    pdates = sorted(p.published[:10] for p in posts if p.kind == "post" and p.published)
    return {"posts": sum(1 for p in posts if p.kind == "post"), "pages": sum(1 for p in posts if p.kind == "page"),
            "first_post": pdates[0] if pdates else None, "last_post": pdates[-1] if pdates else None,
            "facts": len(facts), "facts_by_type": dict(Counter(f["event_type"] for f in facts)),
            "by_state": dict(Counter(f["state"] for f in facts)),
            "published_by_kind": dict(Counter(kind_of(f) for f in pub)),
            "published_by_type": dict(Counter(f["event_type"] for f in pub)),
            "entities": len({f["entity_id"] for f in pub}),
            "entities_gained": {k: len(v) for k, v in gained.items()},
            "date_range": [dates[0], dates[-1]] if dates else None,
            "conflicts": sum(f["state"] == "conflict" for f in facts),
            "current_allowed": sum(bool(f["current"]) for f in facts),
            "unmapped_systems": dict(Counter(f["mapped_by"] for f in facts if not f["entity_id"]).most_common(15))}
