"""Contract packages of metro / RRTS lines from sources other than the corporations' own award pages and tenders
(metro_packages). Nothing is fetched here: both readers read what the tracker already stores.

  specialist   the contract tables ("Contract | Contractor") on the information pages of The Metro Rail Guy
               (`tmrg_posts`, kind page). Tier "specialist": below official pages and filings, always attributed,
               dated with the page's last change, and history (a page says who holds a contract, never how far it
               is). A row is a package only when the page plainly names a contractor: a lowest or preferred bidder,
               bids invited / received, a cancelled tender and a terminated contract are not awards and are left out.
               Which pages are read, and which lines a page's rows may belong to: config/metro_packages.toml [[page]].
  curated      the few awards a stock-exchange filing, or a news post of The Metro Rail Guy on a line without a contract
               table, states (config/metro_packages.toml [[package]]), each kept only while its exact words are in the
               stored copy of the document.

`combine` puts them beside the official packages: the same package (the same code, or the same reference, of the same
system on a shared line) from several sources is one row, the best source first and the others in `also`, also when
they name another contractor. Evidence rules: only facts, at most MAX_QUOTE words quoted, each part word for word in the
stored text, and the page's URL.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from pathlib import Path

from sqlalchemy import inspect, select

from .. import config, names
from . import metro_catalogue as mc
from . import metro_extract as mx
from . import metro_packages as mp

CONFIG_FILE = config.REPO_ROOT / "config" / "metro_packages.toml"
TIERS = ("official", "filing", "specialist")  # best first
MAX_QUOTE = 15  # words: The Metro Rail Guy's text is only ever quoted briefly (config/tmrg.toml)

_HEADER = re.compile(r"^(?:i )?(?:contract|work / package)\s*\|.*(?:contractor|status)\s*$", re.I)
_END = re.compile(r"^(?:•|click on|menu:|.{0,40}\bhistory\b)", re.I)
# the contractor cell says something other than a plain award
_NOT_AWARDED = re.compile(
    r"bidder|\bbids?\b|bidding|cancel|terminat|scrapped|unknown|\btbd\b|\beoi\b|notice inviting|applications? invited|"
    r"pending|\bmou\b|^contract awarded$|scope absorbed|to be decided", re.I)
_NOTE = re.compile(r"\s*\([^()]*\)?\s*$")  # a trailing remark in the contractor cell: "( 6 firms had bid )"
_SHORT = re.compile(r"^\((?:[A-Z&.\- ]{2,12}|jv|consortium)\)$", re.I)  # "(L&T)", "(RVNL)": part of the name
_PREFIX = re.compile(r"^(?:(?:civil|part of)\s+)*(?:package\b[\s\-–]*)?", re.I)
_HEAD = re.compile(r"^(?P<c>[A-Z0-9][^:]{0,40}?)\s*:\s*(?=\S)|^(?P<d>[A-Z0-9][\w./&()+-]{0,14})\s+–\s+(?=\S)")
_TAIL = re.compile(r"(?:,|\b(?:including|incl\.?|with|and)\b)[^,:;]{0,60}\bmaintenance\b.*$|\bincluding\b.*$", re.I)
# contracts that do not build or equip the line, in the words these tables use (beside metro_packages._ROUTINE)
_OTHER_WORK = re.compile(
    r"\bMT\b|turn-?outs?\b|fastening|scissors?\b|head[\s-]hardened|\bUIC\b|\brails\b(?!\s+vikas)|shunter|rescue|"
    r"\bjacks?\b|turn\s+table|wash(?:ing)? plant|tractor|grinding|maintenance vehicle|derailment|design engineer|"
    r"independent|safety assess|pile load|topograph|\bsoil\b|demoli|dismantl|bhavan|\bbhawan\b|buildings?\b|hockey|"
    r"road works?\b|restoration|boundary wall|water supply|street lights?|widening|\boffice|parking|property|interior|"
    r"pylon|construction workers|drone|\bgis\b based|refurbish|\bnoise\b|vibration|signage|police|sub-?way|"
    r"lease (?:basis|and)|enabling|\bmodel\b.{0,20}passengers|geological|shifting|transportation|monitoring|\bM&P\b|"
    r"machinery and plant|operations? (?:and|&) maintenance|\bdpr\b|preparer|mobile app|financial|design competition", re.I)
_KINDS = (
    ("rolling_stock", r"rolling\s+stock|\bcoach(?:es)?\b|metro\s+cars|standard gauge cars|\btrain\s*sets?"),
    # "Khapri Depot – New Airport" and "Sangam Vihar to Sarita Vihar Depot" are stretches, not depots
    ("depot", r"\bdepots?\b(?!\s*[–-]\s)|stabling\s+yard|\bworkshops?\b"),
    ("track", r"\btrack[\s-]*works?\b|ballast(?:less|ed)\s+tracks?\b|\btracks?\b(?!\s+(?:level|defect))"),
    ("systems", r"signal(?:l?ing)?\b|train\s+control|\bcbtc\b|telecom|fare\s+collection|\bafc\b|\btraction\b|"
                r"power\s+supply|sub\s*-?stations?\b|\brss\b|third\s+rail|overhead\s+(?:equipment|catenary|contact)|"
                r"\bohe\b|e\s*&\s*m\b|electrical|electrification|\blifts?\b|\belevators?\b|\bescalators?\b|"
                r"platform\s+screen|\bpsds?\b|tunnel\s+ventilation|environment(?:al)?\s+control|\bscada\b|"
                r"air[\s-]condition|communications?\s+system|optic|telephone|radio\s+system"),
    ("civil", r"\bviaducts?\b|\btunnels?\b|\bstations?\b|\bramps?\b|\bbridge\b|\bunderground\b|\belevated\b|"
              r"architectural\s+finish|steel spans?\b|\bpeb\b|at-grade"),
)
_KIND_RX = tuple((k, re.compile(p, re.I)) for k, p in _KINDS)
# a stretch is on the lines it names; trains, systems and track that name no line are the whole project's
_PROJECT_KINDS = ("rolling_stock", "systems", "track")


def load_config(path: Path | None = None, cat: mc.Catalogue | None = None) -> dict:
    """{page, package, tender}: the config's entries (with `cat`, those about catalogued systems and lines: a test's
    small catalogue has few)."""
    with open(path or CONFIG_FILE, "rb") as fh:
        raw = tomllib.load(fh)
    return {k: [x for x in raw.get(k, []) if cat is None or (x["system"] in cat.systems
                                                           and set(x.get("lines", [])) <= set(cat.lines))]
            for k in ("page", "package", "tender")}


def validate(cfg: dict, cat: mc.Catalogue) -> list[str]:
    errs = []
    for p in cfg.get("page", []):
        where = p.get("url") or "page without url"
        if p.get("system") not in cat.systems:
            errs.append(f"{where}: unknown system {p.get('system')!r}")
        rules = p.get("rules", [])
        for l in [*p.get("lines", []), *(x for r in rules for x in r.get("lines", []))]:
            if l not in cat.lines:
                errs.append(f"{where}: unknown line {l!r}")
        if not p.get("lines"):
            errs.append(f"{where}: lines missing")
        for r in rules:
            try:
                re.compile(r["match"])
            except (KeyError, re.error) as exc:
                errs.append(f"{where}: rule {r}: {exc}")
    for t in cfg.get("tender", []):
        where = f"tender {t.get('match')!r}"
        if t.get("system") not in cat.systems:
            errs.append(f"{where}: unknown system")
        errs += [f"{where}: unknown line {l!r}" for l in t.get("lines", []) if l not in cat.lines]
        try:
            re.compile(t["org"]), re.compile(t["match"])
        except (KeyError, re.error) as exc:
            errs.append(f"{where}: {exc}")
    for p in cfg.get("package", []):
        where = f"{p.get('code')} {p.get('url')}"
        for k in ("url", "tier", "source", "system", "lines", "kind", "title", "contractor", "quotes"):
            if not p.get(k):
                errs.append(f"{where}: missing {k}")
        if p.get("tier") == "specialist" and len(" ".join(p.get("quotes", [])).split()) > MAX_QUOTE:
            errs.append(f"{where}: more than {MAX_QUOTE} quoted words")
        if p.get("tier") not in TIERS[1:]:
            errs.append(f"{where}: tier must be one of {TIERS[1:]}")
        if p.get("kind") not in mp.KINDS:
            errs.append(f"{where}: unknown kind")
        if p.get("system") not in cat.systems:
            errs.append(f"{where}: unknown system")
        errs += [f"{where}: unknown line {l!r}" for l in p.get("lines", []) if l not in cat.lines]
        errs += [f"{where}: {e}" for e in _fact_errors(p)]
    return errs


def _fact_errors(p: dict) -> list[str]:
    """Every value typed into a [[package]] stands in one of its quotes."""
    words = " ".join(p.get("quotes", []))
    q = mx.squash(words)
    errs = []
    if p.get("value_inr") and not any(abs(n * m - p["value_inr"]) < 1 for n in mx.numbers_in(words) for m in (1, 1e7)):
        errs.append(f"value {p['value_inr']} is in no quote")
    if p.get("award_date"):
        y, m, d = str(p["award_date"]).split("-")
        if y not in words or not re.search(rf"\b0?{int(d)}(?:\b|\s?(?:st|nd|rd|th)\b)", words):
            errs.append(f"award date {p['award_date']} is in no quote")
    if p.get("code") and p.get("code_from") != "specialist" and mx.squash(p["code"]) not in q:
        errs.append(f"code {p['code']} is in no quote")
    return errs


# ---------------------------------------------------------------------------
# the contract tables of an information page (pure)
# ---------------------------------------------------------------------------

def contract_rows(text: str) -> list[dict]:
    """The rows of every "Contract | Contractor" table in a page's stored text (one line per block, cells joined by
    " | "; a table whose cells are blocks of their own has one cell per line): {parts (the label's blocks),
    contractor}."""
    lines = [l.strip() for l in (text or "").split("\n")]
    out: list[dict] = []
    inside, paired, pending = False, False, []
    for i, line in enumerate(lines):
        if _HEADER.match(line):
            inside, paired, pending = True, False, []
            continue
        if line.lower() == "contract" and i + 1 < len(lines) and lines[i + 1].lower() == "contractor":
            inside, paired, pending = True, True, []
            continue
        if not inside or (paired and line.lower() == "contractor"):
            continue
        cells = [c.strip() for c in line.split("|") if c.strip()]
        if _END.match(line) or not cells or len(cells) > 3:
            inside = False
        elif paired:
            pending.append(line)
            if len(pending) == 2:
                out.append({"parts": pending[:1], "contractor": pending[1], "coded": False})
                pending = []
        elif len(cells) == 1:
            pending.append(cells[0])
            inside = len(pending) < 4  # that many lines without a row: the table has ended
        else:
            out.append({"parts": [*pending, *cells[:-1]], "contractor": cells[-1], "coded": len(cells) == 3})
            pending = []
    return out


def split_code(parts: list[str], coded: bool = False) -> tuple[str | None, str]:
    """(package code as the page writes it, the work) of a row's label: "DC-04 : Sangam Vihar to ..." ->
    ("DC-04", "Sangam Vihar to ..."); in a table of three columns the first cell is the code. A bare number gets
    "PKG-" before it, as on the corporations' pages."""
    label = " ".join(parts)
    if coded:
        return (parts[0] if re.search(r"\d", parts[0]) else None), " ".join(parts[1:])
    rest = label[_PREFIX.match(label).end():]
    m = _HEAD.match(rest)
    if not m:
        return None, label
    c = re.sub(r"\s\([^)]*\)$", "", " ".join((m.group("c") or m.group("d")).split())).strip()
    c = re.sub(r"(?<=\d) (?=\d)", "", c)  # "BH-0 7": one cell broken by the page's markup
    if not re.search(r"\d", c) or re.search(r"[a-z]{3,}|\b[Ll]ine\b", re.sub(r"\b(?:Phase|Lot)\b", "", c)):
        return None, label
    return (f"PKG-{c}" if c[0].isdigit() else c), rest[m.end():].strip()


def contract_kind(work: str) -> str | None:
    """The kind of package a contract-table label describes; None for supplies, consultancy, upkeep, buildings and
    anything else that does not build or equip a line."""
    t = " ".join((work or "").split())
    core = re.sub(r"(?i)\bto [A-Z][\w ]{2,24} depot\b", "to", _TAIL.sub("", t))
    if mp._ROUTINE.search(core) or _OTHER_WORK.search(core):
        return None
    best: tuple[int, str] | None = None
    for kind, rx in _KIND_RX:
        m = rx.search(core)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), kind)
    return best[1] if best else None


def awarded_to(cell: str) -> str | None:
    """The contractor a cell plainly names; None when it says anything else (a bidder, a cancelled tender ...). A remark
    in brackets after the name is left out, and only one that says nothing about this contractor's award is allowed:
    "( 6 firms had bid )", "(contract to X terminated ...)"."""
    m = _NOTE.search(cell)
    note = m.group(0).strip() if m and not _SHORT.match(m.group(0).strip()) else ""
    bare = cell[: m.start()] if note else cell
    if _NOT_AWARDED.search(bare):
        return None
    if _NOT_AWARDED.search(note) and not re.search(r"(?i)^\(\s*(?:\d+ (?:firms|bidders) had bid|contract to )", note):
        return None
    return (bare if re.search(r"(?i)\bbid|terminat|^\(\s*\d|contract to|see\b", note) else cell).strip(" –-,;") or None


def _words(s: str, n: int) -> str:
    w = s.split()
    return s if len(w) <= n else " ".join(w[:n]) + " …"


def short_quote(parts: list[str], contractor: str) -> str:
    """The row in at most MAX_QUOTE words: the start of its label and the contractor, " | " between the cells."""
    who = contractor.split()[: MAX_QUOTE - 4]
    label = " ".join(parts[0].split()[: MAX_QUOTE - len(who)])
    return f"{label} | {' '.join(who)}"


def quoted(quote: str, text: str) -> bool:
    """Each part of a short quote stands word for word in the text."""
    t = mx.squash(text)
    return all(mx.squash(p) in t for p in quote.split(" | ") if p)


def row_lines(cat: mc.Catalogue, page: dict, kind: str, label: str, stations: dict) -> dict:
    """{lines, scope, by} of a row: the page's rules, then the lines its text names (metro_packages.attach, only lines
    of the page), then the page's only line; trains, systems and track that name none are on every line of the page
    ("shared" in the config narrows that)."""
    for r in page.get("rules", []):
        if re.search(r["match"], label):
            return {"lines": sorted(r["lines"]), "scope": "line" if len(r["lines"]) == 1 else "project", "by": "corridor"}
    lines = page["lines"]
    att = mp.attach(cat, page["system"], label, stations)
    named = [l for l in att["lines"] if l in lines]
    if named:
        return {"lines": named, "scope": "line", "by": att["by"]}
    if len(lines) == 1:
        return {"lines": list(lines), "scope": "line", "by": "project"}
    if kind in _PROJECT_KINDS and not att["lines"]:
        return {"lines": sorted(page.get("shared") or lines), "scope": "project", "by": "project"}
    return {"lines": [], "scope": "system", "by": None}


def from_specialist(cat: mc.Catalogue, page: dict, post: dict, stations: dict, left: dict | None = None,
                    held: set | None = None) -> list[dict]:
    """Package rows of one information page (`post`: id, url, text, modified). `held` gathers the names withheld (in
    memory only, metro_names.py)."""
    out: dict[str, dict] = {}
    left = left if left is not None else {}
    as_of = (post.get("modified") or "")[:10] or None
    for r in contract_rows(post.get("text") or ""):
        label = " ".join(r["parts"])
        code, work = split_code(r["parts"], r["coded"])
        kind = contract_kind(work)
        who = awarded_to(r["contractor"])
        if kind is None or who is None:
            left["not_awarded" if kind else "routine"] = left.get("not_awarded" if kind else "routine", 0) + 1
            continue
        shown = names.stored(who)  # a name that may be a person's is withheld, in the quote too
        if held is not None and shown == names.MARKER:
            held.add(who)
        quote = short_quote(r["parts"], who) if shown != names.MARKER else " ".join(r["parts"][0].split()[:MAX_QUOTE])
        if not quoted(quote, post["text"]):
            left["unverified"] = left.get("unverified", 0) + 1
            continue
        att = row_lines(cat, page, kind, label, stations)
        if not att["lines"]:
            left["no_line"] = left.get("no_line", 0) + 1
            continue
        key = hashlib.sha1(f"{post['id']}|{code or ''}|{work}".encode()).hexdigest()[:10]
        out.setdefault(key, {
            "id": f"tmrg:{key}", "code": code, "kind": kind, "status": "awarded", "title": _words(work, MAX_QUOTE),
            "ref_no": None, "contractor": shown, "award_date": None, "award_date_kind": None, "value_inr": None,
            "value_cr": None, "value_kind": None, "incl_gst": None, "value_note": None, "system": page["system"],
            "project": page.get("project"), "lines": att["lines"], "scope": att["scope"], "attached_by": att["by"],
            "award_id": None, "tender_id": None, "published_at": None, "closing_at": None,
            "source": {"source": "tmrg", "tier": "specialist", "url": post["url"], "fact_id": None, "date": as_of,
                       "quote": quote}})
    return list(out.values())


# ---------------------------------------------------------------------------
# curated awards
# ---------------------------------------------------------------------------

def from_curated(entries: list[dict], text_of, left: dict | None = None) -> list[dict]:
    """Package rows of the configured awards whose quotes stand in the stored document (`text_of(url)`)."""
    out = []
    left = left if left is not None else {}
    for p in entries:
        text = text_of(p["url"])
        if not text or not all(mx.quote_in(q, text) for q in p["quotes"]):
            left["unverified"] = left.get("unverified", 0) + 1
            continue
        inr = p.get("value_inr")
        key = hashlib.sha1(f"{p['url']}|{p.get('code') or p['title']}".encode()).hexdigest()[:10]
        out.append({
            "id": f"curated:{key}", "code": p.get("code"), "kind": p["kind"], "status": "awarded",
            "title": mp._trim(p["title"]), "ref_no": p.get("ref_no"), "contractor": p["contractor"],
            "award_date": p.get("award_date"), "award_date_kind": p.get("award_date_kind"), "value_inr": inr,
            "value_cr": round(inr / 1e7, 2) if inr else None, "value_kind": "awarded" if inr else None,
            "incl_gst": p.get("incl_gst"), "value_note": p.get("value_note"), "system": p["system"], "project": None,
            "lines": sorted(p["lines"]), "scope": "line" if len(p["lines"]) == 1 else "project", "attached_by": "corridor",
            "award_id": None, "tender_id": None, "published_at": None, "closing_at": None,
            "source": {"source": p["source"], "tier": p["tier"], "url": p["url"], "fact_id": None,
                       "date": p.get("date"), "quote": " … ".join(p["quotes"])}})
    return out


# ---------------------------------------------------------------------------
# one row per package
# ---------------------------------------------------------------------------

def code_key(code: str | None) -> str | None:
    """A package code without its spelling: "PKG-5B", "Package 5B" -> "5B"; "DC-04" = "DC 4"."""
    c = re.sub(r"\(.*?\)", "", (code or "").upper())
    c = re.sub(r"^(?:PACKAGE|PKG)\b", "", c)
    c = re.sub(r"[^A-Z0-9]+", " ", c)
    c = re.sub(r"(?<!\d)0+(?=\d)", "", c).replace(" ", "")
    return c or None


def _also(x: dict) -> dict:
    return {k: x[k] for k in ("contractor", "title", "award_date", "value_cr", "value_kind", "incl_gst", "source")}


def _firm(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def combine(packages: list[dict], extra: list[dict]) -> list[dict]:
    """The official packages with the rows of other sources beside them, best source first. A row that is the same
    package as one already there (same system, same code, a shared line; not another lot of the same page) goes into its `also`; one contract a source
    lists under several lines (same code and contractor) is one row with all those lines."""
    by_code: dict[tuple, list[dict]] = {}
    out = [{**p, "also": []} for p in packages]
    for p in out:
        if code_key(p["code"]):
            by_code.setdefault((p["system"], code_key(p["code"])), []).append(p)
    for x in sorted(extra, key=lambda x: TIERS.index(x["source"]["tier"])):
        k = (x["system"], code_key(x["code"]))
        coded = by_code.get(k, []) if k[1] else []
        # two rows of one page under one code are two contracts (lots), unless they describe the same work
        same = [p for p in coded if set(p["lines"]) & set(x["lines"])
                and (p["source"]["url"] != x["source"]["url"] or p["title"] == x["title"])]
        if same:
            same[0]["also"].append(_also(x))
            continue
        twin = [p for p in coded if p["source"]["source"] == x["source"]["source"] and p["source"]["url"] != x["source"]["url"]
                and _firm(p["contractor"]) == _firm(x["contractor"]) and x["contractor"] != names.MARKER]
        if twin:
            twin[0].update({"lines": sorted({*twin[0]["lines"], *x["lines"]}), "scope": "project"})
            continue
        row = {**x, "also": []}
        out.append(row)
        if k[1]:
            by_code.setdefault(k, []).append(row)
    out.sort(key=lambda p: (p["award_date"] or p["published_at"] or "", p["id"]), reverse=True)
    return out


def load(conn, cat: mc.Catalogue, stations: dict, cfg: dict | None = None, left: dict | None = None,
         held: set | None = None) -> list[dict]:
    """Every package row the stored pages and filings give (see the module text)."""
    cfg = cfg if cfg is not None else load_config(cat=cat)
    left = left if left is not None else {}
    have = set(inspect(conn).get_table_names())
    out: list[dict] = []
    from .award_store import award_documents as docs
    from .tmrg_fetch import tmrg_posts as posts

    def text_of(url: str) -> str | None:
        for t in (docs, posts):
            r = conn.execute(select(t.c.text).where(t.c.url == url)).first() if t.name in have else None
            if r and r.text:
                return r.text
        return None
    out += from_curated(cfg.get("package", []), text_of, left)
    if held is not None:
        held |= {p["contractor"] for p in out if names.classify(p["contractor"]) == "individual"}
    if "tmrg_posts" in have:
        for page in cfg.get("page", []):
            post = conn.execute(select(posts).where(posts.c.url == page["url"])).mappings().first()
            if post:
                out += from_specialist(cat, page, dict(post), stations, left, held)
    return out
