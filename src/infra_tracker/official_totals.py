"""Official totals to set beside our own counts (no fetching: read from Parliament answers already stored).

The reality check of 05-Dec-2026 found the home page's state tiles, the state hubs and /highways/<state>/ counting
4-40 % of the national highway works Parliament says are under construction (Assam 2 against 52), with a line that
claimed to "cover every highway agency". Our records hold NHAI's own list in full, but MoRTH's and the state PWDs' works
only where MoSPI's report (Rs 150 crore and above) or NHIDCL's register lists them. So the pages show the official
count beside ours, with its source, and the audit compares the two (`audit.check_official_totals`).

    nh_under_construction(conn)  the newest stored Lok Sabha answer with a table "State-wise under-construction National
                                 Highway Projects" (LS Unstarred Q.752, 23-Jul-2026: 1,191 projects, 25,917 km):
                                 {total: {n, km}, by_state: {state: {n, km}}, source: {title, url, date}}

Read-only; rules only. A table whose rows do not add up to its own grand total (within 1) is not used.
"""

from __future__ import annotations

import re

from sqlalchemy import select

from . import db

_HEAD = re.compile(r"state[- ]wise\s+under[- ]construction\s+national\s+highway\s+projects", re.I)
_ROW = re.compile(r"^\|\s*\d{1,2}\s*\|\s*(?P<state>[A-Za-z&. ]+?)\s*\|\s*(?P<n>[\d,]+)\s*\|\s*(?P<km>[\d,]+(?:\.\d+)?)\s*\|\s*$")
_TOTAL = re.compile(r"^\|\s*(?:\|\s*)?(?:Grand\s+)?Total\s*\|\s*(?P<n>[\d,]+)\s*\|\s*(?P<km>[\d,]+(?:\.\d+)?)\s*\|\s*$", re.I)
# the answer's spellings -> ours
STATE_SAME = {"andaman and nicobar": "Andaman and Nicobar Islands", "andaman & nicobar": "Andaman and Nicobar Islands",
              "andaman and nicobar islands": "Andaman and Nicobar Islands",
              "dadra and nagar haveli and daman and diu": "Dadra and Nagar Haveli and Daman and Diu",
              "jammu & kashmir": "Jammu and Kashmir", "orissa": "Odisha", "pondicherry": "Puducherry"}


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _state(s: str) -> str:
    k = " ".join(s.split()).lower()
    if k in STATE_SAME:
        return STATE_SAME[k]
    return " ".join(w if w in ("and", "of") else w.capitalize() for w in k.split())


def parse_uc_table(body: str) -> dict | None:
    """The state table after the heading: {total: {n, km}, by_state: {...}}; None when absent or not adding up."""
    m = _HEAD.search(body or "")
    if not m:
        return None
    by: dict[str, dict] = {}
    total = None
    for line in body[m.end():].splitlines()[1:80]:
        line = line.strip()
        if not line.startswith("|"):
            if by:
                break
            continue
        t = _TOTAL.match(line)
        if t:
            total = {"n": int(_num(t.group("n"))), "km": _num(t.group("km"))}
            break
        r = _ROW.match(line)
        if r:
            by[_state(r.group("state"))] = {"n": int(_num(r.group("n"))), "km": _num(r.group("km"))}
    if not by or not total or abs(sum(v["n"] for v in by.values()) - total["n"]) > 1:
        return None
    return {"total": total, "by_state": by}


def nh_under_construction(conn) -> dict | None:
    docs = conn.execute(select(db.documents.c.title, db.documents.c.url, db.documents.c.published_at,
                               db.documents.c.body).where(db.documents.c.source == "sansad",
                                                          db.documents.c.body.like("%under-construction National Highway%"))
                        .order_by(db.documents.c.published_at.desc())).fetchall()
    for d in docs:
        t = parse_uc_table(d.body or "")
        if t:
            return {**t, "source": {"title": d.title, "url": d.url, "date": (d.published_at or "")[:10],
                                    "label": "Lok Sabha"}}
    return None
