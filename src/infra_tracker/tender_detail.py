"""One detail file per listed tender (contract 2.22, app/public/data/DATA_CONTRACT.md "Tender details"):

    tenders/d/<id>.json   the portal's detail page, curated: key dates (and the dates corrigenda moved), money
                          (published value, EMD with its exemption, tender and processing fees), terms (contract form,
                          period of work, bid validity, covers, category, tenderer class), where (location, district,
                          the inviting office's address and pincode), the corrigenda by title, the documents by name and
                          size (direct links only where the publisher's own page has public URLs: the metro
                          corporations, and since 2.45 the agencies' own lists), and the linked project. `source`:
                          gepnic | cppp | metro (a metro corporation's own page) | site (an agency's own list or page,
                          sources/state_tender_pages.py: its documents as linked there, its division / department in
                          `org_chain`; the value, EMD and period of its NIT when the list prints none, 2.45)

Read lazily by the Details toggle of a tender row and by the share page /tenders/t/?id=<id>; served from R2 like the
per-project files (docs/r2.md). Every listed tender gets one: the live ones and those closed in the last CLOSED_DAYS
days (tender_export.build_rows), transport only.

Stable on purpose: no "today", no "days left", no generated_at, no snapshot date and no calibrated estimate (the
EMD-derived value moves with every crawl; the row has it). A file changes only when the tender does (a corrigendum,
a new date, a new document), so a daily push uploads new and changed tenders only.

Privacy: curated fields only, never raw_fields. The inviting officer's name ("Name"), "EMD / Fee Payable To / At",
bank and instrument lists are never read; any kept string with an e-mail address or a phone number is dropped; free
text goes through title_mask.mask and names.redact_people, and a value that reads as a person's name
(names.reads_as_person) is dropped. The citizen export's last gate (names.gate_files) runs over these files too.
"""
from __future__ import annotations

import re

from . import db, names
from .title_mask import mask

DIR = "tenders/d"
VERSION = 1  # the shape of a detail file (bumped only when the shape changes: every file is uploaded again)

# an e-mail address, an Indian mobile number, a landline with its STD code, or a phone / fax label with digits
_CONTACT = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)|(?<![\d/])0\d{2,4}[\s-]\d{6,8}(?!\d)"
                      r"|\b(?:mobile|mob|phone|tel|telephone|fax|contact)\b\.?\s*(?:no\.?)?\s*[:.-]?\s*\+?\d", re.I)
_EMPTY = {"", "na", "n/a", "nil", "none", "not applicable", "-", "--", "0", "null", "as per tender document",
          "as per tender documents", "please refer tender documents.", "please refer tender documents", "others"}


# free text is checked piece by piece: an address or a work's description names offices and places, many of them
# after people ("Rajiv Nagar", "Lok Nayak Setu"), so a piece is withheld only when it reads as a person's name
# (names.reads_as_person, the builder pages' rule) and holds no place or office word
_PIECE = re.compile(r"(\s*(?:[,;|()\[\]]|\s[-–]\s|\s(?:to|from|near|at|of|and|via|upto|till|in|ke|ki|se|tak)\s)\s*)", re.I)
_PLACE = re.compile(r"(?i)\b(?:o/o|office|engineer|ee|se|ce|division|divn|circle|zone|pwd|p\.w\.d|nhai|ro|piu|hq|block|"
                    r"sector|sec|phase|unit|part|package|pkg|lot|ward|gali|lane|colony|nagar|nagri|puram|pur|abad|ganj|"
                    r"marg|road|rd|path|chowk|chauraha|setu|bridge|bhawan|bhavan|sadan|khand|vihar|enclave|market|bazar|"
                    r"mandir|temple|masjid|church|hospital|school|vidyalaya|college|university|club|stadium|park|scheme|"
                    r"yojana|building|complex|tower|station|line|corridor|metro|project|bypass|village|gram|district|"
                    r"distt|tehsil|block|panchayat|samiti|nigam|parishad|palika|board|authority|corporation|department|"
                    r"dept|government|govt|state|national|highway|nh|sh|mdr|odr|km|ch|bank|canal|river|nadi|nala|dam|"
                    r"airport|port|terminal|depot|yard|camp|cantt|cantonment|fort|ghat|lake|talab|pond|kund|house|"
                    r"dukan|shop|khet|field|land)\b")


def _person_piece(p: str) -> bool:
    """A piece of text that is a person's name: two to four words, one of them a name word ("Singh", "Kumar",
    "Patel": names._NAMEISH), no place or office word, and names.reads_as_person agrees."""
    toks = re.findall(r"[^\W\d_]+", p)
    return (2 <= len(toks) <= 4 and all(len(x) >= 2 for x in toks) and any(x.lower() in names._NAMEISH for x in toks)
            and not _PLACE.search(p) and names.reads_as_person(p))


def _scrub(s: str, pieces: bool) -> str:
    """A private person's name withheld: title_mask (possession phrases, honorifics) and names.redact_people (titled
    names in prose) always; with `pieces` (a work's description, a location: where a private person can be named
    without either), also any piece that is a person's name (`_person_piece`). Office addresses and meeting places
    name offices, not people, and keep their place names ("Lok Nayak Setu", "C and M Pollachi")."""
    s = names.redact_people(mask(s))
    if not pieces:
        return s
    parts = _PIECE.split(s)
    for i in range(0, len(parts), 2):
        p = parts[i].strip()
        if p and names.MARKER not in p and _person_piece(p):
            parts[i] = parts[i].replace(p, names.MARKER)
    return "".join(parts)


def _text(v, limit: int = 400, pieces: bool = False) -> str | None:
    """A free-text value as published, or None when it is empty / NA or holds contact details; a person's name in it
    is withheld (`_scrub`)."""
    if not isinstance(v, str):
        return None
    s = re.sub(r"\s+", " ", v).strip(" ,;:-")
    if s.lower() in _EMPTY or _CONTACT.search(s):
        return None
    s = _scrub(s, pieces)
    if not re.sub(re.escape(names.MARKER), "", s).strip(" ,;:-."):
        return None  # nothing but a withheld name
    return s[:limit].rstrip() + ("…" if len(s) > limit else "")


def _num(v) -> float | None:
    if isinstance(v, (int, float)) and v > 0:
        return v
    if isinstance(v, str):
        m = re.fullmatch(r"\s*([\d,]+(?:\.\d+)?)\s*", v)
        if m:
            x = float(m.group(1).replace(",", ""))
            return x if x > 0 else None
    return None


def _yes(v) -> bool | None:
    s = (v or "").strip().lower() if isinstance(v, str) else ""
    return True if s == "yes" else False if s == "no" else None


def _when(v) -> str | None:
    """An ISO date or date-time as stored ("2026-12-30T11:00"), else None."""
    return v if isinstance(v, str) and re.match(r"\d{4}-\d{2}-\d{2}", v) else None


# "S.No Document Name Description Document Size (in KB) 1 Tendernotice_1.pdf NIT 193.81 2 ..."
# "S.No Document Type Document Name Description Document Size (in KB) 1 BOQ BOQ_23496.xls BOQ 276.50"
_DOC_FILE = r"[^\s]+\.(?:pdf|docx?|xlsx?|xls|rar|zip|7z|dwg|jpe?g|png|csv|txt|odt|ods|pptx?)"
_DOC = re.compile(rf"(?:^|\s)(\d{{1,3}})\s+(?:(?P<type>.*?)\s+)??(?P<file>{_DOC_FILE})\s+(?P<desc>.*?)\s*(?P<kb>\d+(?:\.\d+)?)(?=\s+\d{{1,3}}\s|\s*$)", re.I)


def parse_docs(text, typed: bool = False) -> list[dict]:
    """The document table a GePNIC / CPPP detail page prints as one line: [{name, desc, kb}] (names and sizes only)."""
    if not isinstance(text, str) or not text.strip():
        return []
    body = re.sub(r"^.*?Document Size \(in KB\)\s*", "", text.strip(), flags=re.S)
    out = []
    for m in _DOC.finditer(body):
        desc = _text(m.group("desc"), 120, pieces=True) or (_text(m.group("type"), 60, pieces=True) if typed else None)
        out.append({"name": m.group("file")[:120], "desc": desc, "kb": round(float(m.group("kb")), 1)})
    return out


def _public_docs(docs) -> list[dict]:
    """A metro corporation's own documents: direct https links on its website, with name and size when given."""
    out = []
    for x in docs or []:
        url = x.get("url") if isinstance(x, dict) else None
        if not (isinstance(url, str) and url.startswith("https://")) or _CONTACT.search(url):
            continue
        out.append({"name": _text(x.get("name"), 160) or url.rsplit("/", 1)[-1][:120], "url": url,
                    "kb": round(x["bytes"] / 1024, 1) if isinstance(x.get("bytes"), int) and x["bytes"] > 0 else None})
    return out


DATE_KEYS = (("published", "published_at"), ("docs_from", "doc_download_start_at"), ("docs_to", "doc_download_end_at"),
             ("prebid", "prebid_at"), ("clar_from", "clarification_start_at"), ("clar_to", "clarification_end_at"),
             ("bids_from", "bid_submission_start_at"), ("bids_to", "bid_submission_end_at"), ("open", "bid_opening_at"))


MOVES_MAX = 30


def _moves(corrs: list) -> list[dict]:
    """The dates each 'Date' corrigendum moved, in order: {no, on (its publication), <date key>: [from, to], ...} for
    the dates it changed (the document window's end only when it differs from the bid deadline's move); the last
    MOVES_MAX."""
    rows = sorted([c for c in corrs if c.corr_type == "Date"], key=lambda c: c.corr_no)
    prev: dict | None = None
    out = []
    for c in rows:
        cd = db.loads(c.critical_dates, {}) or {}
        if prev is not None:
            ch = {}
            for key, src in DATE_KEYS:
                a, b = _when(prev.get(src)), _when(cd.get(src))
                if a and b and a != b and key != "published":
                    ch[key] = [a, b]
            if ch.get("docs_to") and ch.get("docs_to") == ch.get("bids_to"):
                del ch["docs_to"]
            if ch.get("bids_from") and ch.get("bids_from") == ch.get("docs_from"):
                del ch["bids_from"]
            if ch:
                out.append({"no": c.corr_no, "on": _when(c.published_at), **ch})
        prev = cd
    return out[-MOVES_MAX:]


def build_one(t, m, d: dict, row: dict, corrs: list) -> dict:
    """The detail file of one tender: `t` its tenders row, `m` its tender_meta row, `d` its stored detail, `row` its
    exported list row (tender_export.build_rows), `corrs` its corrigenda rows."""
    raw = d.get("raw_fields") or {}
    site = d.get("source_kind") == "site" and not raw  # a state department's own list (sources/state_tender_pages.py)
    agg = d.get("source_kind") == "aggregator"  # FreeTender's open data (sources/freetender.py, 2.45)
    metro = not site and not agg and "documents" in d and not raw  # a metro corporation's own tender page
    dates = {k: _when(d.get(src)) for k, src in DATE_KEYS}
    if metro or site:
        dates.update(docs_from=_when(d.get("sale_from")), docs_to=_when(d.get("sale_to")))
    dates = {k: v for k, v in dates.items() if v}
    places = {"prebid_place": _text(d.get("prebid_place") or d.get("prebid_address"), 200),
              "open_place": _text(d.get("bid_opening_place"), 200)}
    pct = d.get("emd_percentage")
    pct = pct if isinstance(pct, str) and re.fullmatch(r"\d+(?:\.\d+)?%", pct) else None
    value = _num(d.get("tender_value")) or _num(d.get("approx_cost_inr"))
    from_nit = site and d.get("tender_value_from") == "NIT"  # a site list without an estimate: its NIT's (2.45)
    money = {
        "value": value,
        "value_basis": ("approx_cost" if from_nit and value else "tender_value" if _num(d.get("tender_value"))
                        else "approx_cost" if value else None),
        "emd": _num(d.get("emd")),
        "emd_pct": pct,
        "emd_exempt": _yes(raw.get("EMD Exemption Allowed")),
        "fee": _num(d.get("tender_fee")) if not metro else None,
        "fee_exempt": _yes(raw.get("Tender Fee Exemption Allowed")),
        "processing_fee": _num(raw.get("Processing Fee in ₹ (18.00% GST Incl.)") or raw.get("Processing Fee in ₹")),
    }
    terms = {
        "tender_type": _text(d.get("tender_type"), 60),
        "contract": _text(d.get("contract_type"), 60),
        "form": _text(d.get("form_of_contract"), 60),
        "category": _text(d.get("tender_category"), 60),
        "product": _text(d.get("product_category"), 80),
        "sub_category": _text(raw.get("Sub category"), 80),
        "period_days": int(d["period_days"]) if isinstance(d.get("period_days"), (int, float)) and d["period_days"] > 0 else None,
        "validity_days": int(d["bid_validity_days"]) if isinstance(d.get("bid_validity_days"), (int, float)) and d["bid_validity_days"] > 0 else None,
        "covers": int(d["covers"]) if isinstance(d.get("covers"), (int, float)) and d["covers"] > 0 else None,
        "tenderer_class": _text(raw.get("Tenderer Class") if not site else d.get("tenderer_class"), 80),
    }
    chain = [p for p in (_text(x, 120) for x in (d.get("org_chain") or t.org_chain or "").split("||")) if p]
    raw_work = d.get("work_description") if isinstance(d.get("work_description"), str) else ""
    if metro:
        raw_work = raw_work.split(" | ")[0]
    if site:
        raw_work = ""  # the list prints the work once: it is the title
    title = row["title"]
    same = re.sub(r"\W+", "", raw_work).lower() == re.sub(r"\W+", "", t.title or "").lower()
    work = None if same else _text(raw_work, 600, pieces=True)
    office = _text(d.get("inviting_authority_address"), 240)  # (a site's division is in org_chain)
    location = _text(d.get("location"), 200, pieces=True)
    where = {
        "location": None if location and office and location.lower() == office.lower() else location,
        "district": row.get("district"),
        "state": row.get("state"),
        "office": office,
        # the inviting office's pincode (not the work's)
        "office_pin": d.get("pincode") if office and isinstance(d.get("pincode"), str) and re.fullmatch(r"[1-9]\d{5}", d["pincode"]) else None,
    }
    corr_list = []
    for c in d.get("corrigenda") or []:
        tt = _text(c.get("title"), 120, pieces=True) if isinstance(c, dict) else None
        if tt or (isinstance(c, dict) and c.get("type")):
            corr_list.append({"no": c.get("sno"), "title": tt, "type": _text(c.get("type"), 30)})
    if agg:  # FreeTender's copy names no document: its notice page links the portal's
        docs, public = [], False
    elif metro or site:  # the publisher's own links (2.45: an agency's list too, sources/state_tender_pages.py)
        docs = _public_docs(d.get("documents"))
        public = bool(docs) or metro
    else:
        docs = parse_docs(raw.get("NIT Document")) + parse_docs(raw.get("Work Item Documents"), typed=True)
        public = False
    out = {
        "v": VERSION,
        "id": row["id"],
        "tender_id": row["tender_id"],
        "ref": _text(row.get("ref"), 160),
        "portal": row["portal"],
        "url": row.get("url"),
        "page": d.get("source_page") if (metro or site or agg) and isinstance(d.get("source_page"), str) and d["source_page"].startswith("https://") else None,
        "source": "aggregator" if agg else "site" if site else "metro" if metro else ("cppp" if t.source == "cppp" else "gepnic"),
        # 2.45: read from FreeTender's open data: who gave it (licence, link), the portal it was read from, the day we
        # last read it, and that it is not checked against the portal (absent on every other tender)
        **({"aggregator": {k: v for k, v in (row.get("aggregator") or {}).items() if k != "read"}} if agg else {}),
        "title": title,
        "title_plain": row.get("title_plain"),  # contract 2.34: the readable title per language (tender_titles.py)
        "work": work,
        "org": row.get("org"),
        "org_chain": chain if len(chain) > 1 else [],
        "sector": row.get("sector"),
        "kind": row.get("kind"),
        "dates": dates,
        "places": {k: v for k, v in places.items() if v},
        "closing_original": _when(row.get("closing_original")),
        "moves": _moves(corrs),
        "corrigenda": corr_list,
        "money": {k: v for k, v in money.items() if v is not None},
        "terms": {k: v for k, v in terms.items() if v is not None},
        "where": {k: v for k, v in where.items() if v},
        "docs": docs[:40],
        "docs_more": max(0, len(docs) - 40),
        "docs_public": public,
        "project": {"id": row["project"]} if row.get("project") else None,
    }
    return out


def build_files(conn, rows: list[dict]) -> dict[str, dict]:
    """{tenders/d/<id>.json: detail} for every listed row (transport, live or closed in the window)."""
    from sqlalchemy import select

    listed = {r["_tid"]: r for r in rows if r["sector"] != "non_transport"}
    if not listed:
        return {}
    meta = {m.tender_id: m for m in conn.execute(select(db.tender_meta))}
    corr: dict[str, list] = {}
    for c in conn.execute(select(db.corrigenda)):
        if c.tender_id in listed:
            corr.setdefault(c.tender_id, []).append(c)
    out = {}
    for t in conn.execute(select(db.tenders).where(db.tenders.c.tender_id.in_(list(listed)))):
        row = listed[t.tender_id]
        out[f"{DIR}/{row['id']}.json"] = build_one(t, meta.get(t.tender_id), db.loads(t.detail, {}) or {}, row,
                                                   corr.get(t.tender_id, []))
    return out


def name_projects(files: dict[str, dict], names_by_id: dict[str, str]) -> int:
    """Fill each detail's linked project name from the export's own lists (citizen_export.main); returns how many."""
    n = 0
    for rel, obj in files.items():
        p = obj.get("project") if rel.startswith(DIR + "/") and isinstance(obj, dict) else None
        if p and names_by_id.get(p["id"]):
            p["name"] = names_by_id[p["id"]]
            n += 1
    return n


def check(files: dict[str, dict]) -> list[str]:
    """No volatile or private field in a detail file (run on the built objects)."""
    errs = []
    banned = ("today", "generated_at", "snapshot_date", "days_left", "raw_fields", "status", "est_cost_inr")
    for rel, obj in files.items():
        if not rel.startswith(DIR + "/"):
            continue
        bad = [k for k in banned if k in obj]
        if bad:
            errs.append(f"{rel}: volatile or raw fields {bad}")
        text = export_json(obj)
        if re.search(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", text, re.I):
            errs.append(f"{rel}: an e-mail address")
        if len(errs) > 20:
            break
    return errs


def export_json(obj) -> str:
    import json
    return json.dumps(obj, ensure_ascii=False, default=str)
