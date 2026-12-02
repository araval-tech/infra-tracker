"""Package lists of the corridors without a roster read by hand, from the status lists the store holds whole: NHAI's
monthly lists (under implementation, awarded but not started, balance for award, completed) and NHIDCL's project list.
docs/architecture.md, "Contract package rosters".

`attach` (citizen_export, contract 2.25) gives such a corridor the `package_roster` block of package_roster.py:
    linked   rows the list readers had already linked for certain to one of its works records (awards, completed, nhidcl).
             The row must also agree with the record (stretch or length, package number); a record has one row, from
             the newest list that carries it.
    loose    rows of the newest lists with no such link that carry a package number, are construction, lie in the
             corridor's states and name it: its name, or a stretch ("A-B") that one of its works records names. They are
             matched by package_roster.match; a row that is a record already listed is dropped.
Nothing is made up: label, quote, km, length, builder and award date are the row's own words (a fact that is not in
the quote is left out; a package with a record quotes only the name of the work); NHAI's "balance for award" names the DPR consultant, never a builder. The lists state no total:
a government document's total for the corridor comes from config/package_rosters.toml, [[corridor]].
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from datetime import date

from . import corridors as C
from . import names
from . import package_roster as R
from .tender_class import is_maintenance, tender_kind

# list -> (title, what a package with no record is said to be: package_roster `listed`)
LISTS = {"under_implementation": ("Under implementation", "under_implementation"),
         "awarded_not_started": ("Awarded, not started", "awarded_not_started"),
         "completed": ("Completed & PCC / PCOD Issue", "completed_list"),
         "balance_for_award": ("Balance for award", "balance_for_award"),
         "nhidcl": ("Project status list", None)}
# jobs on a road, not a package of it
_JOB = re.compile(r"\b(?:minor bridges?|foot ?over ?bridges?|fobs?|vups?|lvups?|flyovers?|junctions?|strengthen\w*|overlay|repairs?|"
                  r"white ?topp\w*|protection|restoration|lightings?|service roads?|landslide|road safety|reconstruction|descoped|"
                  r"rehabilitation of|development of routes|robs?)\b", re.I)
_CHAIN = re.compile(r"[A-Z][A-Za-z]{3,}(?:\s*[-–—]\s*[A-Z][A-Za-z]{3,})+")
_STOP = {"to", "section", "of", "the", "ew", "ns", "gq"}
# what a row says after these words is where it ends or what it meets, not the road it is on
_MEETS = re.compile(r"\b(?:junction|jn|intersection|interchange|connect\w*)\b", re.I)
_GENERIC = C.GENERIC | {"bihar", "jharkhand", "haryana", "punjab", "border", "package", "pkg", "laning", "phase", "new", "nh"}
MAX_LABEL = 140


def _words(s: str | None) -> str:
    s = unicodedata.normalize("NFKC", s or "").lower()
    return " ".join(w for w in re.sub(r"[^a-z0-9]+", " ", s).split() if w not in _STOP)


def _works(project: str | None) -> bool:
    return (C.package_role(project) == "works" and not is_maintenance(project)
            and tender_kind(project) in ("civil_works", "other"))


def _flat(s: str | None) -> str:
    return " ".join((s or "").split())


def load_rows(conn: sqlite3.Connection) -> list[dict]:
    """Every row of every edition in one shape, newest edition first; `newest`: of its list's newest edition."""
    have = {r[0] for r in conn.execute("select name from sqlite_master where type = 'table'")}
    cur = conn.cursor()
    cur.row_factory = sqlite3.Row
    out = []
    if "award_rows" in have:
        for r in cur.execute("select * from award_rows where list_kind in ('under_implementation', 'awarded_not_started', "
                             "'balance_for_award') and coalesce(status_as_on, '') != ''"):
            out.append({**dict(r), "list": r["list_kind"], "ok": r["link_status"] == "accepted" and r["entity_kind"] == "project"})
    if "nhai_completed_rows" in have:
        for r in cur.execute("select c.*, d.url from nhai_completed_rows c join nhai_completed_docs d on d.id = c.doc_id "
                             "where coalesce(c.not_works, '') = '' and coalesce(c.status_as_on, '') != ''"):
            out.append({**dict(r), "list": "completed", "ok": r["link_status"] == "accepted"})
    if "nhidcl_rows" in have:
        for r in cur.execute("select n.*, p.url from nhidcl_rows n join nhidcl_reports p on p.id = n.report_id "
                             "where coalesce(n.as_on, '') != ''"):
            km = C.km_ranges(r["name"])
            out.append({**dict(r), "list": "nhidcl", "project": r["name"], "status_as_on": r["as_on"], "loa_date": r["award_date"],
                        "states": json.dumps([r["state"]]), "km_from": km[0][0] if km else None,
                        "km_to": km[0][1] if km else None, "ok": r["match"] == "accepted",
                        "by_id": "PMIS id" in (r["reasons"] or "")})
    last: dict[str, str] = {}
    for r in out:
        last[r["list"]] = max(last.get(r["list"], ""), r["status_as_on"])
    for r in out:
        r["newest"] = r["status_as_on"] == last[r["list"]]
        r["project"] = _flat(r["project"])
    order = list(LISTS)
    return sorted(out, key=lambda r: (r["status_as_on"], -order.index(r["list"])), reverse=True)


def source_of(r: dict) -> dict:
    title, listed = LISTS[r["list"]]
    nhidcl = r["list"] == "nhidcl"
    return {"id": r["url"], "kind": "agency" if nhidcl else "nhai_list", "publisher": "NHIDCL" if nhidcl else "NHAI",
            "title": f"{title}, status as on {date.fromisoformat(r['status_as_on']):%d-%b-%Y}", "url": r["url"],
            "date": r["status_as_on"], **({"list": listed} if listed else {})}


def package_of(r: dict, *, whole: bool) -> dict | None:
    """A list row as a roster package: only facts in its own words. The quote is the row's name of the work, or the whole
    row (`whole`, for a package without a record: its builder and dates are nowhere else). None when it cannot be quoted."""
    quote, who = _flat(r["quote"]) if whole else r["project"], r.get("contractor")
    if not r["project"] or R._norm(r["project"]) not in R._norm(r["quote"]) or names.redact_people(quote) != quote:
        return None
    if whole and who and names.possible_individual(who):
        return None
    nums, p = R._numbers(quote), {"label": r["project"], "source": r["url"], "quote": quote}
    km = [r.get("km_from"), r.get("km_to")]
    if None not in km and km[0] < km[1] and all(round(float(v), 4) in nums for v in km):
        p["km"] = [float(v) for v in km]
    if r.get("length_km") and round(float(r["length_km"]), 4) in nums:
        p["length_km"] = r["length_km"]
    ends = C.endpoint_pair(r["project"])
    if ends:
        p["from"], p["to"] = ends
    if whole and r["list"] != "balance_for_award":
        if who and not r.get("contractor_withheld") and R._norm(who) in R._norm(quote):
            p["contractor"] = who
        if r.get("loa_date") and r["loa_date"] in R._dates(quote):
            p["awarded"] = r["loa_date"]
    return p


def agrees(p: dict, r: dict, rec: dict) -> bool:
    """A linked row is this record's package: nothing contradicts it and the number, if both give one, is the same."""
    stretch, _, against = R._agree({**p, "length_km": r.get("length_km")}, rec)
    a, b = R._number(p["label"]), rec["number"]
    same = R._norm(p["label"]) == R._norm(rec["name"])
    return (same or stretch) and not against and (not a or not b or a == b)


def _phrases(card: dict, recs: list[dict]) -> tuple[list[str], list[str]]:
    """The corridor's names (two words or more) and, as running words, the names of its works records."""
    als = {_words(re.sub(r"\((?:EW|NS|GQ)\)", "", a)) for a in [card.get("name"), *(card.get("aliases") or [])]}
    return sorted(a for a in als if len(a.split()) >= 2), [f" {_words(r['name'])} " for r in recs]


def _pairs(project: str) -> set[str]:
    """The stretches a row names: each "A-B" of a chain of places, and its own two end places."""
    out = set()
    for m in _CHAIN.finditer(project):
        places = [_words(x) for x in re.split(r"[-–—]", m.group(0))]
        out |= {f"{a} {b}" for a, b in zip(places, places[1:]) if a and b and a != b}
    ends, stem = C.endpoint_pair(project), _words(C.name_stem(project))
    out |= {x for x in (_words(" ".join(ends or ())), stem) if 2 <= len(x.split()) <= 4}
    return {x for x in out if not set(x.split()) & _GENERIC and not re.search(r"\d", x)}


def names_it(r: dict, card: dict, recs: list[dict]) -> bool:
    if r.get("entity_id") in {card.get("id"), *(c["id"] if isinstance(c, dict) else c for c in card.get("children") or [])}:
        return True  # the list's own linker: it names this corridor, or a section of it, and no one package
    if not set(json.loads(r["states"] or "[]")) & set(card.get("states") or []):
        return False
    als, members = _phrases(card, recs)
    head = _MEETS.split(r["project"])[0]
    text = f" {_words(head)} "
    return any(f" {a} " in text for a in als) or any(f" {x} " in m for x in _pairs(head) for m in members)


def _unsure(r: dict) -> bool:
    """The list's own linker found two records that fit equally well (awards.py: "ambiguous: id (score), …")."""
    s = [float(x) for x in re.findall(r"\((\d\.\d+)\)", r.get("unlinked_reason") or "")]
    return (r.get("unlinked_reason") or "").startswith("ambiguous") and sum(x >= 0.8 for x in s) >= 2


def _short(label: str) -> str:
    return label if len(label) <= MAX_LABEL else label[:MAX_LABEL].rsplit(" ", 1)[0].rstrip(" ,;-–(") + " …"


def _stretch(km: list[float] | None, text: str) -> list[float] | None:
    """The km range, or the first and last chainage of a name that gives them as "Ch. 132.320 … Ch. 179.780"."""
    ch = [float(x.replace("+", ".")) for x in re.findall(r"\bch\.?\s*(\d+[.+]\d+)", text, re.I)]
    return km or ([ch[0], ch[-1]] if len(ch) >= 2 and ch[0] < ch[-1] else None)


def _covers(p: dict, recs: list[dict]) -> bool:
    a = _stretch(p.get("km"), p["label"])
    bs = [_stretch(r["km"], r["name"]) for r in recs]
    return bool(a) and any(min(a[1], b[1]) - max(a[0], b[0]) > 0.5 for b in bs if b)


def build(card: dict, linked: dict[str, list[dict]], loose: list[dict], known: set[str]) -> tuple[list[tuple], list[str]]:
    """((package, record id, why, source) of every listed package of one corridor, rows set aside). Set aside: rows the
    list readers linked to one of its records whose stretch or number they contradict, in no row of the roster."""
    recs, out, taken, aside = R.records_of(card), [], set(), []
    for rec in recs:
        for r in linked.get(rec["id"], []):
            p = package_of(r, whole=False)
            if p and (r.get("by_id") or agrees(p, r, rec)):
                if rec["id"] not in taken:
                    out.append((p, rec["id"], None, source_of(r)))
                taken.add(rec["id"])
            elif p and r["newest"] and R._number(p["label"]) and not _JOB.search(p["label"]):
                aside.append(p["label"])
    more = [(p, r) for r in loose if (p := package_of(r, whole=True))]
    seen = {R._norm(p["label"]) for p, *_ in out}
    for (p, r), (rid, why) in zip(more, R.match({"packages": [p for p, _ in more]}, card, known, {})):
        if rid in taken or (key := R._norm(p["label"])) in seen:
            continue
        seen.add(key)
        if not rid and why == "none_found":
            why = "ambiguous" if _unsure(r) else "overlaps" if _covers(p, recs) else why
        out.append((p, rid, why, source_of(r)))
    return out, [x for x in aside if R._norm(x) not in seen]


def attach(files: dict, conn: sqlite3.Connection, cfg: dict | None = None) -> dict:
    """Put `package_roster` on every corridor card that has none (package_roster.attach runs first)."""
    cfg = cfg or R.load()
    rows = load_rows(conn)
    linked = defaultdict(list)
    for r in rows:
        if r["ok"] and r["entity_id"] and _works(r["project"]):
            linked[r["entity_id"]].append(r)
    numbered = [r for r in rows if r["newest"] and r["list"] != "nhidcl" and R._number(r["project"]) and _works(r["project"])]
    free = [r for r in numbered if not r["ok"] and not _JOB.search(r["project"])]
    cards = {rel[len("projects/"):-len(".json")]: c for rel, c in files.items()
             if rel.startswith("projects/corridor-") and isinstance(c, dict)}
    known = {rel[len("projects/"):-len(".json")] for rel in files if rel.startswith("projects/")}
    hand, extra = {x["page"] for x in cfg["road"]}, {x["page"]: x for x in cfg.get("corridor", [])}
    stats = {"corridors": len(cards), "by_hand": sum(1 for c in cards.values() if c.get("package_roster")), "from_lists": 0,
             "listed": 0, "with_record": 0, "without_record": [], "set_aside": [], "no_list": []}
    for cid, card in sorted(cards.items()):
        if card.get("package_roster"):
            continue
        x, own = extra.get(cid, {}), []
        if (card.get("parent") or {}).get("id") not in hand:  # a section of a road read by hand has that roster's part or none
            recs = R.records_of(card)
            reviewed = [R._norm(t) for t in x.get("rows") or []]
            loose = [r for r in numbered if any(t in R._norm(r["project"]) for t in reviewed)]
            loose += [r for r in free if r not in loose and names_it(r, card, recs)]
            own, aside = build(card, linked, loose, known)
            stats["set_aside"] += [f"{cid}: {t}" for t in aside]
        if not own:
            stats["no_list"].append(cid)
            continue
        sources = {s["id"]: s for s in [*cfg["source"], *(s for *_, s in own)]}
        entries = []
        for p, rid, why, _ in own:
            e = R._entry(p, cfg, sources, {}, set())
            entries.append({"section": None, **e, "label": _short(e["label"]), "place": None,
                            "state": "record" if rid else "listed" if e["listed"] else "none", "record": rid, "why": why})
        card["package_roster"] = b = R._block(x, entries, sources, None)
        stats["from_lists"] += 1
        stats["listed"] += b["listed"]
        stats["with_record"] += b["with_record"]
        stats["without_record"] += [f"{cid}: {e['label']}" for e in entries if e["state"] != "record"]
    return stats
