"""Withheld contractor names in the metro export: a name withheld in one row appears in no field of any row.

names.py withholds a contractor that may be a person, field by field. The same firm can be spelled so that the rule
shows it in another place (a longer joint venture name, a specialist site's `also` statement, a quote). Here the names
that are withheld anywhere are collected (in memory only) and every contractor value and every string of the metro
files that carries one of them is withheld too.

The names come from the rows of the award facts (the stored quote is the page's row; its contractor cell is the name
the ingest replaced by a sentinel), from the award facts' own values, and from the cells of the specialist pages and
the configured awards (metro_package_sources.py).
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

from sqlalchemy import inspect, select

from .. import names
from . import metro_corp_tenders as mct
from . import metro_store as ms

SENTINEL = "individual (name not stored)"  # metro_corp_tenders.clean_contractor
MIN_LETTERS = 6  # a shorter run of words is too plain to search for
_SKIP = frozenset("ms m s mr mrs shri sri smt and of the for with sons son bros brothers jv lead member partner".split())
_URL_KEYS = frozenset({"url", "pdf_url"})


def is_withheld(value) -> bool:
    return isinstance(value, str) and (SENTINEL in value or names.MARKER in value or names.PUBLIC_TEXT in value
                                       or names.classify(value) == "individual")


def words(s) -> list[str]:
    """The words that tell a firm's name from another's: without legal forms, trade words and titles."""
    out = []
    for w in re.findall(r"[^\W_]+", str(s or "").lower()):
        if w in _SKIP or names._COMPANY.fullmatch(w) or w in names._PLAIN_WORDS:
            continue
        out.append(w)
    return out


def parties(name: str) -> list[str]:
    body = names._norm(names._MS.sub("", names._norm(name)))
    parts = [p for p in (names._norm(x) for x in names._PARTY_SPLIT.split(names._JV.sub(" ", body))) if p]
    return parts or [body]


def _long_enough(w: list[str]) -> bool:
    return len(w) >= 2 and sum(map(len, w)) >= MIN_LETTERS and any(len(x) >= 4 for x in w)


def keys_of(name: str) -> list[tuple[str, ...]]:
    """The word runs that stand for a withheld name: its parties that are not companies of their own (the whole name
    when it has one party). A known firm's trade name is never a key."""
    ps = parties(name)
    if len(ps) > 1:
        ps = [p for p in ps if names.classify(p) != "company"] or [name]
    out = []
    for p in ps:
        for form in {p, names._norm(names._PAREN.sub(" ", p))}:  # "X Y (Z)" is also written "X Y"
            w = words(form)
            if _long_enough(w) and not names._known(form) and tuple(w) not in out:
                out.append(tuple(w))
    return out


def _person_pair(a: list[str], b: list[str]) -> bool:
    """Two names share two words in a row that read as a person's ("... Ram Kumar", "... Ram Kumar & Sons"), whatever
    their first words are: spellings of one firm by different sources."""
    pairs = {(x, y) for x, y in zip(a, a[1:]) if len(x) >= 4 and len(y) >= 4 and {x, y} & names._NAMEISH}
    return any((x, y) in pairs for x, y in zip(b, b[1:]))


def lead_pair(w) -> tuple[str, str] | None:
    """The first two words of a name when they are distinctive enough to stand for it: one firm is written with other
    endings ("X Y Associates", "X Y Consulting")."""
    return tuple(w[:2]) if len(w) >= 2 and len(w[0]) >= 3 and max(map(len, w[:2])) >= 4 and sum(map(len, w[:2])) >= 8 else None


def opening(party: str) -> tuple[str, str] | None:
    """The first two words of a withheld party as printed (trade words kept): "X Consulting ..." is written with other
    words after it. None when the first word is an everyday or a trade word, or the party is a company of its own."""
    w = [x for x in re.findall(r"[^\W_]+", party.lower()) if x not in ("m", "s", "ms")]
    if len(w) < 2 or len(w[0]) < 4 or w[0] in names._PLAIN_WORDS or names._COMPANY.fullmatch(w[0]):
        return None
    return None if names._known(party) else (w[0], w[1])


def _run_in(a: tuple[str, ...], b: list[str]) -> bool:
    n = len(a)
    return any(tuple(b[i:i + n]) == a for i in range(len(b) - n + 1))


class Held:
    """The withheld names of one export. Kept in memory, never written."""

    def __init__(self, raw=(), protect: str = ""):
        self.keys: set[tuple[str, ...]] = set()
        self.exact: set[str] = set()
        self.openings: set[tuple[str, str]] = set()
        self._protect = " ".join(words(protect)) if protect else ""
        self.add(*raw)

    def add(self, *raw) -> None:
        for n in raw:
            if not n or names.MARKER in n or SENTINEL in n or names.PUBLIC_TEXT in n:
                continue
            for k in keys_of(n):
                if f" {' '.join(k)} " not in f" {self._protect} ":
                    self.keys.add(k)
            self.openings |= {opening(p) for p in parties(n) if names.classify(p) != "company"} - {None}
            if not names._known(n):
                self.exact.add(re.sub(r"[^a-z0-9]", "", n.lower()))
        self._rx = self._build()

    def _build(self):
        pairs = {lead_pair(k) for k in self.keys} - {None}  # place and line names are never a key
        pairs = {k for k in pairs if f" {' '.join(k)} " not in f" {self._protect} "}
        ks = sorted(self.keys | pairs, key=lambda k: (-len(k), k))
        if not ks:
            return None
        alts = [r"[\W_]+".join(map(re.escape, k)) for k in ks]
        return re.compile(r"(?<![^\W_])(?:m\s*/\s*s\.?\s*)?(?:" + "|".join(alts) + r")(?![^\W_])", re.I)

    def matches(self, name) -> bool:
        """Does a contractor value name a withheld firm, or a joint venture with one?"""
        if not isinstance(name, str) or not name:
            return False
        if re.sub(r"[^a-z0-9]", "", name.lower()) in self.exact:
            return True
        whole = words(name)
        if any(_run_in(k, whole) for k in self.keys):
            return True
        for p in parties(name):  # a shorter form of a withheld name ("X Y & Sons" of "X Y Z ...")
            w = words(p)
            if _long_enough(w) and not names._known(p) and any(_run_in(tuple(w), list(k)) for k in self.keys):
                return True
            if any(_person_pair(list(k), w) for k in self.keys):
                return True
            if opening(p) in self.openings:
                return True
            if lead_pair(w) and not names._known(p) and any(lead_pair(k) == lead_pair(w) for k in self.keys):
                return True
        return False

    def link(self, name) -> None:
        """A statement of the same package as a withheld name: its party that shares a long word with a key is that firm."""
        if not isinstance(name, str):
            return
        for p in parties(name):
            w = words(p)
            if _long_enough(w) and not names._known(p) and any(
                    len({x for x in w if len(x) >= 4} & set(k)) >= 1 for k in self.keys):
                self.keys.add(tuple(w))
        self._rx = self._build()

    def learn(self, name) -> None:
        """A shown value that matches: the matching party's own shorter spelling is a key too, so it is found in text."""
        if not isinstance(name, str):
            return
        for p in parties(name):
            w = words(p)
            if _long_enough(w) and not names._known(p) and any(
                    _run_in(tuple(w), list(k)) or _person_pair(list(k), w) for k in self.keys):
                self.keys.add(tuple(w))
        self._rx = self._build()

    def scrub(self, s: str) -> str:
        return self._rx.sub(names.MARKER, s) if self._rx else s


def raw_names(conn) -> set[str]:
    """The names the award facts withhold: the contractor cell of each such row, and every stored value the name rule
    reads as a possible person."""
    if "metro_facts" not in set(inspect(conn).get_table_names()):
        return set()
    facts = []
    for f in conn.execute(select(ms.metro_facts.c.value, ms.metro_facts.c.quote, ms.metro_facts.c.doc_id)
                          .where(ms.metro_facts.c.field == "award")).fetchall():
        facts.append((json.loads(f.value) if f.value else {}, [c.strip() for c in (f.quote or "").split(" | ")], f.doc_id))
    column: dict = defaultdict(Counter)  # the contractor's place in a page's rows, counted from the end
    for v, cells, doc in facts:
        if v.get("contractor") and v["contractor"] != SENTINEL:
            for i, c in enumerate(cells):
                if mct.clean_contractor(c) == v["contractor"]:
                    column[doc][i - len(cells)] += 1
    out: set[str] = set()
    for v, cells, doc in facts:
        who = v.get("contractor")
        if not who:
            continue
        if who != SENTINEL:
            if names.classify(who) == "individual":
                out.add(who)
            continue
        place = [i for i, _ in column[doc].most_common()]
        hit = next((cells[i] for i in place if -i <= len(cells) and mct.clean_contractor(cells[i]) == SENTINEL), None)
        if hit is None:  # no other row of the page shows the column: any withheld-looking cell but the title
            hit = min((c for c in cells if c != v.get("text") and mct.clean_contractor(c) == SENTINEL), key=len, default=None)
        if hit:
            out.add(hit)
    return out


def _statement(x: dict, held: Held, force: bool = False) -> None:
    """One package row or `also` statement: a withheld contractor, and a specialist quote without its contractor cell."""
    who = x.get("contractor")
    if not who or not (force or is_withheld(who) or held.matches(who)):
        return
    x["contractor"] = names.MARKER
    src = x.get("source") or {}
    if src.get("source") == "tmrg" and " | " in (src.get("quote") or ""):
        x["source"] = {**src, "quote": src["quote"].rsplit(" | ", 1)[0]}


def collect(packages: list[dict], awards: list[dict], held: Held) -> None:
    """Add the names that are withheld somewhere, and the other spellings of them in other rows. Only the party that
    matches is taken: a partner company of a withheld joint venture stays shown elsewhere."""
    values = {s["contractor"] for p in packages for s in (p, *(p.get("also") or [])) if s.get("contractor")}
    values |= {a["contractor"] for a in awards if a.get("contractor")}
    held.add(*(v for v in values if is_withheld(v)))
    for p in packages:  # another source's statement of a withheld package that shares words with the withheld name
        if is_withheld(p.get("contractor")) or held.matches(p.get("contractor")):
            for s in p.get("also") or []:
                held.link(s.get("contractor"))
    for v in values:
        if not is_withheld(v) and held.matches(v):
            held.learn(v)


def withhold(packages: list[dict], awards: list[dict], held: Held) -> None:
    """Withhold every contractor value that names a withheld firm, in place: package rows, their `also` statements
    (all of them when the package's own contractor is withheld) and the awards."""
    for _ in range(3):  # a learned spelling can match another one: until nothing is added
        before = len(held.keys)
        collect(packages, awards, held)
        if len(held.keys) == before:
            break
    for p in packages:
        sts = [p, *(p.get("also") or [])]
        force = is_withheld(p.get("contractor")) or held.matches(p.get("contractor"))
        for s in sts:
            _statement(s, held, force and s is not p)
    for a in awards:
        if a.get("contractor") and (is_withheld(a["contractor"]) or held.matches(a["contractor"])):
            a["contractor"] = names.MARKER


def scrub_tree(o, held: Held, key: str | None = None):
    """A copy of an export object with every withheld name removed from every string (links are left as they are)."""
    if isinstance(o, dict):
        return {k: scrub_tree(v, held, k) for k, v in o.items()}
    if isinstance(o, list):
        return [scrub_tree(x, held, key) for x in o]
    if isinstance(o, str) and key not in _URL_KEYS and key != "id":
        if key in names.CONTRACTOR_KEYS:
            return names.MARKER if held.matches(o) else o
        return held.scrub(o)
    return o
