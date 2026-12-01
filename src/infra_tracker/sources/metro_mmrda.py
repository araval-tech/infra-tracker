"""MMRDA's own project pages for the Mumbai metro lines it builds (`tracker metro mmrda`).

Where: https://mmrda.maharashtra.gov.in/en/projects/transport/metro-line-N/overview (one page per line; config in
config/metro_mmrda.toml). Each page is one HTML document with tabs: Overview, Project Features, (Details of
Project,) Present Status, and others. Only those four tabs are read and stored. The other tabs (Resettlement &
Rehabilitation, PAP List, Project Document, Key Map, photos) are never stored or parsed, and no link on a page is
followed: nothing about land, resettlement or affected persons is fetched or kept.

Access: robots.txt allows /en/projects/ (checked per run by the polite client). TLS: the server sends its leaf
certificate without the issuing intermediate ("EM DV TLS CA - G2A-1"), so strict clients fail. The intermediate
and the cross-certificate the leaf's chain needs, both from the CA's own repository (the leaf's Authority Information
Access URL), are pinned in config/tls/ and added to certifi's roots with partial chains refused: the chain must still
end at a root in certifi (emSign Root CA - G1). Certificate checks are never disabled
(nhidcl_status.ssl_context, the same approach as NHIDCL). One identity (infra-tracker/0.1), >= 2 s between requests,
each page at most once in REFRESH_DAYS.

Personal data: lines naming a person ("Hon'ble ...", "Shri ...") are dropped before the text is stored; phone numbers
and e-mail addresses are cut by metro_store.store_doc as for every metro document.

Facts (metro_facts, source `corp` = tier official, extractor `mmrda`, replaced per page; every quote is a line of the
stored text and is checked by metro_extract.verify):
  length_km, stations, cost   the Project Features rows ("Length | 32.32 km", "Project base cost | Rs. 14,549 Cr.
                              (Incl. Taxes and Duties)": kind `completion` when the row says completion cost, else
                              `unspecified`, with the row's own basis words)
  opened                      "... 9.8 km with 9 stations (...) was commissioned on 2nd April, 2022", "Operational
                              from 07-April-2026": date and, when the sentence gives it, the section's km
  status                      under_construction when the Present Status tab carries an activity table and the page
                              states no opening of the whole line (as of the table's "as on" date)
  works_progress              one fact per row of the activity table (activity, % completed, the table's date and its
                              section heading). MMRDA publishes progress per civil activity (piers, girders, deck
                              slab), not one figure for the line, so these are NOT `progress_pct`: no overall
                              percentage is derived or shown from them.
A page that covers two lines (Line 9 & 7A) gives only the per-section facts under its "Metro Line 7A" / "Metro Line
9" headings; its combined length, stations and cost belong to neither line and are skipped.
"""

from __future__ import annotations

import re
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from selectolax.lexbor import LexborHTMLParser

from .. import config, db
from ..dates import parse_loose
from ..http import Blocked, FetchError, RobotsDisallowed
from . import metro_catalogue as mc
from . import metro_extract as mx
from . import metro_store as ms

SOURCE = "metro_corp"  # the corporation-pages document source: facts carry source `corp`, tier official
STATUS_SOURCE = "metro_mmrda"
EXTRACTOR = "mmrda"
CONFIG_FILE = config.REPO_ROOT / "config" / "metro_mmrda.toml"
HOST = "mmrda.maharashtra.gov.in"
REFRESH_DAYS = 7
KEEP_TABS = ("overview", "project-features", "details-of-project", "present-status")
_PERSON = re.compile(r"hon['’]?ble|\bshri\b|\bsmt\b|\bsau\b\.?|\bdr\.\s", re.I)
_BLOCK = {"p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "dt", "dd", "caption"}


def load_config(path: Path | None = None) -> list[dict]:
    with open(path or CONFIG_FILE, "rb") as fh:
        return tomllib.load(fh).get("page", [])


# ---------------------------------------------------------------------------
# page -> stored text (kept tabs only)
# ---------------------------------------------------------------------------

def _clean(s: str) -> str:
    return " ".join((s or "").replace("\xa0", " ").split())


def _lines(node, out: list[str]) -> None:
    """Text of one tab pane as lines: a table row is one line (cells joined by " | "), a paragraph / list item /
    heading is one line, loose text in a container is its own line."""
    tag = node.tag
    if tag == "tr":
        cells = [_clean(c.text(separator=" ")) for c in node.css("td, th")]
        cells = [c for c in cells if c]
        if cells:
            out.append(" | ".join(cells))
        return
    if tag in _BLOCK and not node.css("table"):
        t = _clean(node.text(separator=" "))
        if t:
            out.append(t)
        return
    child = node.child
    buf: list[str] = []
    while child is not None:
        if child.tag == "-text":
            t = _clean(child.text())
            if t:
                buf.append(t)
        elif child.tag in ("script", "style", "noscript", "iframe", "svg", "form", "img"):
            pass
        elif child.tag in ("span", "strong", "b", "em", "i", "u", "a", "sup", "sub", "font", "br", "small"):
            t = _clean(child.text(separator=" "))
            if t:
                buf.append(t)
        else:
            if buf:
                out.append(" ".join(buf))
                buf = []
            _lines(child, out)
        child = child.next
    if buf:
        out.append(" ".join(buf))


def page_tabs(html: str) -> dict[str, list[str]]:
    """{tab key: lines} for the kept tabs of one MMRDA project page (other tabs are not read at all)."""
    tree = LexborHTMLParser(html)
    out: dict[str, list[str]] = {}
    for tab in tree.css("[role=tab]"):
        cls = (tab.attributes.get("class") or "").split()
        key = next((k for k in KEEP_TABS if k in cls), None)
        pane_id = tab.attributes.get("aria-controls")
        if not key or not pane_id:
            continue
        pane = tree.css_first(f'[id="{pane_id}"]')
        if pane is None:
            continue
        lines: list[str] = []
        _lines(pane, lines)
        seen, kept = set(), []
        for ln in lines:
            ln = re.sub(r"(?<=\d)\s+(st|nd|rd|th)\b", r"\1", ln)  # "31 st August" (a <sup>) -> "31st August"
            if len(ln) < 2 or re.fullmatch(r"[\d.,|\s]+", ln) or _PERSON.search(ln):
                continue
            if (key, ln) in seen and "|" not in ln:
                continue
            seen.add((key, ln))
            kept.append(ln)
        if kept:
            out.setdefault(key, []).extend(kept)
    return out


TAB_TITLES = {"overview": "Overview", "project-features": "Project Features",
              "details-of-project": "Details of Project", "present-status": "Present Status"}


def body_of(tabs: dict[str, list[str]]) -> str:
    parts = []
    for k in KEEP_TABS:
        if tabs.get(k):
            parts.append(f"## {TAB_TITLES[k]}")
            parts.extend(tabs[k])
    return "\n".join(parts)


def tabs_of_body(body: str) -> dict[str, list[str]]:
    rev = {v: k for k, v in TAB_TITLES.items()}
    out: dict[str, list[str]] = {}
    cur = None
    for ln in (body or "").splitlines():
        if ln.startswith("## ") and ln[3:] in rev:
            cur = rev[ln[3:]]
            out[cur] = []
        elif cur:
            out[cur].append(ln)
    return out


# ---------------------------------------------------------------------------
# stored text -> facts
# ---------------------------------------------------------------------------

_MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|december|"
           "jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec")
_AS_ON = re.compile(r"(?:updates?|updated|status|progress)\s+(?:up\s*to|as\s+on)\s*[:|]?\s*"
                    rf"(\d{{1,2}})(?:st|nd|rd|th)?[\s|.,/-]*({_MONTHS}|\d{{1,2}})[\s|.,/-]*(20\d{{2}})", re.I)
_PCT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%\s*(?:erection\s+)?complet", re.I)
_KM = re.compile(r"(\d+(?:\.\d+)?)\s*km\b", re.I)
_OPEN = re.compile(r"operational\s+from|commissioned\s+on|opened\s+(?:for|to)\s+(?:the\s+)?public(?:\s+use)?\s+(?:on|from)",
                   re.I)
_DATE = re.compile(rf"(\d{{1,2}})(?:st|nd|rd|th)?[\s-]*({_MONTHS})[\s,-]*(20\d{{2}}|19\d{{2}})", re.I)
_MON = {m[:3]: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august",
                                        "september", "october", "november", "december"), 1)}


def _iso(d: str, m: str, y: str) -> str | None:
    mo = int(m) if m.isdigit() else _MON.get(m[:3].lower())
    try:
        return datetime(int(y), mo, int(d)).date().isoformat() if mo else None
    except ValueError:
        return None


def as_on(lines: list[str]) -> str | None:
    m = _AS_ON.search(" | ".join(lines))
    return _iso(m.group(1), m.group(2), m.group(3)) if m else None


def _amount_cr(cell: str) -> float | None:
    m = re.search(r"(?:rs\.?|₹)\s*([\d,]+(?:\.\d+)?)\s*(?:cr\b|cr\.|crore)", cell, re.I)
    return float(m.group(1).replace(",", "")) if m else None


def _fact(subject, field, value, quote, *, as_of=None, confidence=0.9, note=None):
    return {"subject": subject, "field": field, "value": value, "quote": quote[:600], "mapping": "config",
            "confidence": confidence, "as_of": as_of, "note": note, "name_as_written": None, "verified": False}


def feature_facts(subject: str, tabs: dict[str, list[str]]) -> list[dict]:
    out, seen = [], set()
    rows = []
    for k in ("project-features", "details-of-project", "overview"):
        lines = tabs.get(k, [])
        for i, ln in enumerate(lines):
            if "|" in ln:
                rows.append(ln)
            elif ln.endswith(":") and len(ln) <= 40 and i + 1 < len(lines) and "|" not in lines[i + 1]:
                rows.append(f"{ln} | {lines[i + 1]}")  # "Length:" on one line, its value on the next
            elif re.match(r"[A-Za-z][A-Za-z .()]{2,38}:\s+\S", ln):
                rows.append(ln.replace(": ", ": | ", 1))  # "Length: 23.57 Km (Fully Elevated)" as one line
    for ln in rows:
        cells = [c.strip() for c in ln.split("|")]
        if cells and re.fullmatch(r"\d{1,2}", cells[0]):
            cells = cells[1:]  # a serial-number column
        if len(cells) < 2:
            continue
        label, val = cells[0].lower().rstrip(": "), cells[1]
        if cells[0].endswith(":") and len(cells) == 2:
            ln = f"{cells[0]} {cells[1]}"  # the page's own words (one line or two): checked whitespace-free
        if "length" not in seen and re.fullmatch(r"(?:route\s+)?length", label):
            m = _KM.search(val)
            if m:
                seen.add("length")
                out.append(_fact(subject, "length_km", {"number": float(m.group(1))}, ln))
        elif "stations" not in seen and re.fullmatch(r"stations|number\s+of\s+total\s+stations?|no\.?\s+of\s+stations", label):
            m = re.match(r"\s*(\d{1,3})\b", val)
            if m:
                seen.add("stations")
                out.append(_fact(subject, "stations", {"number": float(m.group(1))}, ln))
        elif "cost" not in seen and re.search(r"project\s+(?:base\s+|completion\s+)?cost|completion\s+cost", label):
            amt = _amount_cr(val)
            if amt:
                seen.add("cost")
                kind = "completion" if "completion" in label else "unspecified"
                basis = _clean(f"{cells[0].rstrip(': ')} {re.sub(r'^.*?(?:cr\.?|crore)\s*', '', val, flags=re.I)}")
                out.append(_fact(subject, "cost", {"number": amt, "kind": kind, "basis_text": basis[:160]}, ln))
    return out


def opening_facts(subject: str, tabs: dict[str, list[str]]) -> list[dict]:
    out, seen = [], set()
    for k in ("present-status", "overview"):
        for ln in tabs.get(k, []):
            for sent in re.split(r"(?<=[a-z0-9)])\.\s+(?=[A-Z])", ln):
                mo = _OPEN.search(sent)
                if not mo:
                    continue
                md = _DATE.search(sent, mo.end()) or re.search(r"(\d{1,2})-(\w+)-(20\d{2})", sent[mo.end():])
                iso = _iso(md.group(1), md.group(2), md.group(3)) if md else None
                if not iso or iso in seen:
                    continue
                seen.add(iso)
                km = _KM.search(sent[:mo.start()])
                value = {"date": iso}
                if km and float(km.group(1)) > 0:
                    value["km"] = float(km.group(1))
                out.append(_fact(subject, "opened", value, sent.strip()[:600], as_of=iso))
    return out


def progress_sections(lines: list[str]) -> list[dict]:
    """The Present Status tab -> [{line_heading, group, activity, pct, quote}] in page order. `line_heading` is the
    last "Metro Line N" heading above the row (pages that cover two lines), `group` the table's own heading
    ("Elevated Viaduct")."""
    out = []
    line_heading = group = None
    for ln in lines:
        if "|" not in ln:
            if re.fullmatch(r"(?:mumbai\s+)?metro\s+line\s*-?\s*\d+\s*[A-Za-z]?", ln, re.I):
                line_heading, group = _clean(ln), None
            elif len(ln) <= 60 and not _PCT.search(ln) and not _AS_ON.search(ln):
                group = ln
            continue
        cells = [c.strip() for c in ln.split("|")]
        hit = next((i for i, c in enumerate(cells) if _PCT.search(c)), None)
        if hit is None or hit == 0:
            continue
        names = [c for c in cells[:hit] if not re.fullmatch(r"[\d.]+", c)]
        if not names:
            continue
        pct = float(_PCT.search(cells[hit]).group(1))
        if not 0 <= pct <= 100:
            continue
        out.append({"line_heading": line_heading, "group": group, "activity": " / ".join(names)[:120], "pct": pct,
                    "quote": ln})
    return out


def page_facts(page: dict, body: str) -> list[dict]:
    """Every fact of one stored page (config entry `page`: {url, line? , sections?: {heading: line id}})."""
    tabs = tabs_of_body(body)
    status_lines = tabs.get("present-status", [])
    date_on = as_on(status_lines)
    rows = progress_sections(status_lines)
    sections = {k.lower(): v for k, v in (page.get("sections") or {}).items()}
    facts: list[dict] = []
    by_line: dict[str, list[dict]] = {}
    for r in rows:
        lid = sections.get(_clean(r["line_heading"] or "").lower()) if sections else page.get("line")
        if lid:
            by_line.setdefault(lid, []).append(r)
    if page.get("line"):
        subj = f"line:{page['line']}"
        facts += feature_facts(subj, tabs)
        facts += opening_facts(subj, tabs)
    whole_open = bool(re.search(r"project\s+is\s+completed\s+and\s+opened|entire\s+line[^.]{0,60}opened", body, re.I))
    if page.get("line"):
        # "The work of Metro Line-1 project is completed and opened for public use on ...": the whole line runs
        done = next((ln for ln in status_lines + tabs.get("overview", [])
                     if re.search(r"project\s+is\s+completed\s+and\s+opened\s+for\s+public", ln, re.I)), None)
        if done and not rows:
            facts.append(_fact(f"line:{page['line']}", "status", {"text": "operational"},
                               re.split(r"(?<=[a-z0-9)])\.\s+(?=[A-Z])", done)[0][:600]))
    for lid, rs in by_line.items():
        subj = f"line:{lid}"
        for r in rs:
            val = {"number": r["pct"], "unit": "%", "activity": r["activity"]}
            if r["group"]:
                val["group"] = r["group"]
            facts.append(_fact(subj, "works_progress", val, r["quote"], as_of=date_on,
                               note="progress of one civil activity, not of the line"))
        if not whole_open:
            first = next((r for r in rs if r["pct"] < 100), rs[0])
            done = all(r["pct"] >= 100 for r in rs)
            facts.append(_fact(subj, "status", {"text": "under_construction"}, first["quote"], as_of=date_on,
                               confidence=0.8, note=("every listed civil activity is 100 % complete; no opening of "
                                                     "this line is stated on the page" if done else
                                                     "activity progress table on MMRDA's Present Status tab")))
    return facts


# ---------------------------------------------------------------------------
# crawl
# ---------------------------------------------------------------------------

def client(eng, run_id: str | None):
    import httpx

    from .nhidcl_status import ssl_context

    return ms.client(SOURCE, run_id, eng, timeout=60, transport=httpx.HTTPTransport(verify=ssl_context(), retries=0))


def _fresh(conn, url: str) -> bool:
    from sqlalchemy import select

    r = conn.execute(select(ms.metro_documents.c.last_seen_at).where(
        ms.metro_documents.c.id == ms.doc_id(SOURCE, url))).first()
    if not r or not r.last_seen_at:
        return False
    try:
        t = datetime.fromisoformat(r.last_seen_at)
    except ValueError:
        return False
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).total_seconds() < REFRESH_DAYS * 86400


def crawl(eng, cat: mc.Catalogue, *, force: bool = False, run_id: str | None = None, log=print,
          path: Path | None = None) -> dict:
    """Fetch the configured pages (each at most weekly), store the kept tabs, replace the page's facts."""
    pages = load_config(path)
    st = {"pages": len(pages), "fetched": 0, "fresh": 0, "new_docs": 0, "updated_docs": 0, "blocked": 0, "errors": 0,
          "facts": 0, "verified": 0}
    bad = [p["url"] for p in pages if not p["url"].startswith(f"https://{HOST}/en/projects/transport/")]
    bad += [p["url"] for p in pages for lid in ([p["line"]] if p.get("line") else []) + list((p.get("sections") or {}).values())
            if lid not in cat.lines]
    if bad:
        raise ValueError(f"config/metro_mmrda.toml: not an MMRDA transport project page, or an unknown line: {bad[:3]}")
    with client(eng, run_id) as c:
        for p in pages:
            url = p["url"]
            with eng.connect() as conn:
                if not force and _fresh(conn, url):
                    st["fresh"] += 1
                    continue
            try:
                f = c.get(url)
            except RobotsDisallowed:
                st["blocked"] += 1
                log(f"[mmrda] robots.txt disallows {url}")
                continue
            except (Blocked, FetchError) as exc:
                st["errors"] += 1
                log(f"[mmrda] {url}: {str(exc)[:160]}")
                continue
            st["fetched"] += 1
            tabs = page_tabs(f.text)
            body = body_of(tabs)
            if not body:
                st["errors"] += 1
                log(f"[mmrda] {url}: no Overview / Features / Present Status tab found")
                continue
            title = "MMRDA: " + (p.get("about") or url.rsplit("/", 2)[-2])
            # published_at: the page's own "as on" date when it has one (the date its figures are stated for)
            pub = as_on(tabs.get("present-status", [])) or db.now_iso()[:10]
            _, what = ms.store_doc(eng, source=SOURCE, kind="corp_page", key=url, url=url, title=title,
                                   published_at=pub, body=body, meta={"own_extractor": EXTRACTOR, "about": p.get("about")},
                                   fetch_id=f.id, sha256=f.sha256)
            st["new_docs"] += what == "new"
            st["updated_docs"] += what == "updated"
    st.update(extract(eng, cat, run_id=run_id, path=path))
    ms.set_status(eng, STATUS_SOURCE, "works" if not st["errors"] and not st["blocked"] else
                  ("blocked" if st["blocked"] and not st["fetched"] else "works"), db.dumps(st))
    return st


def extract(eng, cat: mc.Catalogue, *, run_id: str | None = None, path: Path | None = None) -> dict:
    """Re-derive the facts of every stored MMRDA page (no network)."""
    from sqlalchemy import select

    st = {"facts": 0, "verified": 0, "by_line": {}}
    for p in load_config(path):
        with eng.connect() as conn:
            r = conn.execute(select(ms.metro_documents).where(
                ms.metro_documents.c.id == ms.doc_id(SOURCE, p["url"]))).mappings().first()
        if r is None:
            continue
        doc = dict(r)
        facts = mx.finalize(page_facts(p, doc.get("body") or ""), doc)
        with eng.begin() as conn:
            ms.replace_doc_facts(conn, doc, EXTRACTOR, facts, run_id)
            conn.execute(ms.metro_documents.update().where(ms.metro_documents.c.id == doc["id"]).values(
                rule_extracted_at=db.now_iso()))
        st["facts"] += len(facts)
        st["verified"] += sum(1 for f in facts if f["verified"])
        for f in facts:
            d = st["by_line"].setdefault(f["subject"][5:], {})
            d[f["field"]] = d.get(f["field"], 0) + 1
    return st
