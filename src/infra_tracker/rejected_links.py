"""Rejected source links (config/rejected_links.toml): a document, table row or event the rules linked to the wrong
project, taken off that project by a person after reading it.

The rules link PIB releases, Parliament answers, news, NHIDCL's register rows and The Metro Rail Guy's posts to
projects by place names, NH numbers and lengths; now and then a passage about another work on the same road (a 0.3 km
repair, a retaining wall, a rail line named after the same towns) lands on a project. The link is rebuilt on every run,
so a correction in the DB would not last: an entry here is applied where the linked items are read, so the item
leaves that project's card (events, costs, milestones, reconciliation, story) and the data audit, and an NHIDCL
register row named here no longer sets the record's status. Nothing is deleted: the document stays stored and linked
to any other project it is about.

    [[reject]]
    id = "morth-50023-pqc-repair"        stable id (letters, digits, hyphens)
    entity = "morth-50023"               the project (or corridor) the item was wrongly linked to
    source = "sansad"                    optional: enrich_events.source (pib | sansad | news | datagov | nhidcl_status
                                         | tmrg | ...); an NHIDCL register row: "nhidcl_status"
    url = "https://..."                  optional: the source URL (or urls = [...])
    event = "<enrich_events.id>"         optional: one stored event
    match = "PQC of existing carriageway"  optional: words the item's quote / evidence contains (spaces, case and
                                         dash style ignored; an NHIDCL row: its UPN or its name)
    event_types = ["completion"]         optional: only these event types (then costs are left alone)
    reason = "..."                       required: why the item is about another work
    reviewed = "2026-12-03"              required: when it was read

At least one of url / urls / event / match. An item is rejected when every field given matches it.
"""

from __future__ import annotations

import re
import tomllib
from functools import lru_cache
from pathlib import Path

from . import config

PATH = config.REPO_ROOT / "config" / "rejected_links.toml"
_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_DASH = re.compile(r"[‐-―−]")
KEYS = {"id", "entity", "source", "url", "urls", "event", "match", "event_types", "reason", "reviewed"}


def load(path: Path | str | None = None) -> list[dict]:
    p = Path(path) if path else PATH
    if not p.exists():
        return []
    with open(p, "rb") as fh:
        return tomllib.load(fh).get("reject", [])


def validate(entries: list[dict]) -> list[dict]:
    """[{id, errors}] for entries that cannot be applied."""
    bad, seen = [], set()
    for e in entries:
        errs = []
        rid = e.get("id")
        if not isinstance(rid, str) or not _ID.match(rid):
            errs.append("id must be lower-case letters, digits and hyphens")
        elif rid in seen:
            errs.append("duplicate id")
        seen.add(rid)
        unknown = set(e) - KEYS
        if unknown:
            errs.append(f"unknown keys {sorted(unknown)}")
        if not isinstance(e.get("entity"), str) or not e.get("entity"):
            errs.append("missing entity")
        if not isinstance(e.get("reason"), str) or len(e.get("reason", "").strip()) < 10:
            errs.append("reason must say why (10 characters or more)")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(e.get("reviewed") or "")):
            errs.append("reviewed must be YYYY-MM-DD")
        urls = _urls(e)
        if not (urls or e.get("event") or e.get("match")):
            errs.append("needs url, urls, event or match")
        if any(not u.startswith("http") for u in urls):
            errs.append("urls must be http(s)")
        if "match" in e and (not isinstance(e["match"], str) or len(_norm(e["match"])) < 5):
            errs.append("match must be at least 5 characters")
        et = e.get("event_types")
        if et is not None and (not isinstance(et, list) or not all(isinstance(x, str) and x for x in et)):
            errs.append("event_types must be a list of event types")
        if errs:
            bad.append({"id": rid, "errors": errs})
    return bad


def _urls(e: dict) -> list[str]:
    u = e.get("urls") or []
    if isinstance(u, str):
        u = [u]
    return [x for x in ([e["url"]] if e.get("url") else []) + list(u) if isinstance(x, str)]


def _norm(s: str | None) -> str:
    """Case, spaces and dash style ignored: "DN/05003/0 1006/AS" matches "DN/05003/01006/AS"."""
    return re.sub(r"\s+", "", _DASH.sub("-", s or "")).lower()


def _url(u: str | None) -> str:
    return re.sub(r"^https?://(www\.)?", "", (u or "").strip()).rstrip("/").lower()


class Rejections:
    """The valid entries, indexed by entity. `event(entity, row)` / `cost(...)` / `nhidcl_row(...)` say whether an
    item is rejected."""

    def __init__(self, entries: list[dict] | None = None):
        entries = load() if entries is None else entries
        bad = {b["id"] for b in validate(entries)}
        self.by_entity: dict[str, list[dict]] = {}
        for e in entries:
            if e.get("id") in bad:
                continue
            self.by_entity.setdefault(e["entity"], []).append(
                {**e, "_urls": {_url(u) for u in _urls(e)}, "_match": _norm(e.get("match"))})

    def __bool__(self) -> bool:
        return bool(self.by_entity)

    def _hit(self, e: dict, *, source, url, item_id, text, event_type) -> bool:
        if e.get("source") and e["source"] != source:
            return False
        if e["_urls"] and _url(url) not in e["_urls"]:
            return False
        if e.get("event") and e["event"] != item_id:
            return False
        if e["_match"] and e["_match"] not in _norm(text):
            return False
        if e.get("event_types") and event_type not in e["event_types"]:
            return False
        return True

    def event(self, entity: str | None, r: dict) -> bool:
        """An enrich_events row (or one of the same keys) of `entity`."""
        es = self.by_entity.get(entity or "")
        if not es:
            return False
        text = " ".join(str(r.get(k) or "") for k in ("quote", "title"))
        return any(self._hit(e, source=r.get("source"), url=r.get("source_url"), item_id=r.get("id"), text=text,
                             event_type=r.get("event_type")) for e in es)

    def cost(self, entity: str | None, r: dict) -> bool:
        """An enrich_costs row: rejected by an entry with no event_types (a rejected source takes its figures too)."""
        es = [e for e in self.by_entity.get(entity or "", []) if not e.get("event_types")]
        if not es:
            return False
        return any(self._hit(e, source=r.get("source"), url=r.get("source_url"), item_id=r.get("id"),
                             text=r.get("evidence") or "", event_type=None) for e in es)

    def nhidcl_row(self, entity: str | None, x: dict, url: str | None = None) -> bool:
        """A row of NHIDCL's register (nhidcl_rows) linked to `entity`: matched on its UPN, name or quote."""
        es = [e for e in self.by_entity.get(entity or "", []) if e.get("source") == "nhidcl_status"]
        if not es:
            return False
        text = " ".join(str(x.get(k) or "") for k in ("upn", "name", "quote"))
        return any(self._hit(e, source="nhidcl_status", url=url, item_id=None, text=text, event_type=None)
                   for e in es)

    def keep_events(self, rows: list[dict], entity_key: str = "entity_id") -> list[dict]:
        return [r for r in rows if not self.event(r.get(entity_key), r)] if self else rows


@lru_cache(maxsize=1)
def current() -> Rejections:
    """The entries of config/rejected_links.toml (read once per process)."""
    return Rejections()
