"""Deterministic facts from Parliament answers (annexure tables and narrative), corporation pages and news.

Annexure tables (pypdf text of MoHUA / Railways answers): rows are found by their serial numbers (1, 2, 3, ... in
order), the column order is read from the header line just above row 1 ("Name of Metro Rail Project | Cost (in Rs
crore) | Total Length (in km) | Physical Progress (in % as on June, 2026)"), and each row is read from its end: the
trailing block of numbers, dashes, dates, status phrases ("Preliminary works under progress", "Sanctioned by Govt
of India on 24.07.2025") and construction-mode words; what comes before is the row's name, matched to a catalogue
project (or a city / system for city-wise tables). Tables of funds released / allocated are skipped: those are
budget releases, not project costs. The quote of every table fact is the whole row as printed.

Narrative sentences: target dates ("likely to be completed by December, 2026"), physical progress ("physical
progress of 54.62%"), open length ("33 km ... has been made operational"); the subject is the project or line the
sentence names, else the one the document's title names.
"""

from __future__ import annotations

import re

from ..dates import parse_loose
from . import metro_catalogue as mc
from . import metro_extract as mx

_MONTH = (r"(?:january|february|march|april|may|june|july|august|september|october|november|december|"
          r"jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)")
_MONTH_NUM = {m: i for i, ms_ in enumerate((("january", "jan"), ("february", "feb"), ("march", "mar"),
                                             ("april", "apr"), ("may",), ("june", "jun"), ("july", "jul"),
                                             ("august", "aug"), ("september", "sep", "sept"), ("october", "oct"),
                                             ("november", "nov"), ("december", "dec")), 1) for m in ms_}

# header column kinds, most specific first; (kind, pattern, type)
COLUMNS = [
    ("funds", r"funds?\b|releas|allocat|budget|utili[sz]|grant", "skip"),
    ("cost_sharing", r"cost\s*sharing|sharing\s*pattern|funding\s*pattern|equity", "text"),
    ("operational_km", r"operational\s*(?:length|network|\(?\s*in\s*km)|length\s*(?:of\s*)?operational|commissioned\s*length", "num"),
    ("uc_km", r"under\s*construction\s*(?:length|\(?\s*in\s*km)|length\s*under\s*construction", "num"),
    ("financial_pct", r"financial\s*progress", "num"),
    ("progress_pct", r"physical\s*progress|progress\s*\(?\s*in\s*%|%\s*progress|progress\s*\(?\s*%", "num"),
    ("cost_sanctioned", r"(?:sanctioned|approved|original)\s*(?:project\s*|completion\s*)?(?:cost|estimate)", "num"),
    ("cost_anticipated", r"(?:anticipated|estimated|expected)\s*(?:completion\s*)?cost", "num"),
    ("cost_revised", r"revised\s*(?:project\s*|completion\s*)?(?:cost|estimate)|completion\s*cost", "num"),
    ("cost", r"\bcost\b|outlay|project\s*value", "num"),
    ("stations", r"no\.?\s*of\s*stations|\bstations\b", "num"),
    ("length_km", r"length|route\s*km|stretch\s*\(?\s*in\s*km", "num"),
    ("sanction_date", r"date\s*of\s*(?:sanction|approval)|sanctioned\s*on|approved\s*on|year\s*of\s*(?:sanction|approval)|date\s*of\s*gol", "date"),
    ("orig_target_date", r"sanctioned\s*date\s*of\s*completion|scheduled\s*date\s*of\s*completion|(?:date\s*of\s*)?"
                         r"completion\s*(?:date\s*)?\(?\s*as\s*per\s*sanction|original\s*(?:target|date\s*of\s*completion|"
                         r"completion\s*date)", "date"),
    ("target_date", r"(?:expected|anticipated|likely|target(?:ed)?|scheduled|probable)\s*(?:date\s*of\s*)?(?:completion|commissioning)|(?:completion|commissioning)\s*(?:date|target|schedule)|date\s*of\s*completion", "date"),
    ("mode", r"\bmode\b|elevated\s*/|underground\s*/", "text"),
    ("state", r"\bstate\b|\bcity\b|\bcities\b", "text"),
]
_NUMTOK = re.compile(r"^-?(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?%?$")
_DASH = re.compile(r"^(?:[-–—]+|nil|n\.?a\.?|--)$", re.I)
_DATE_TOKEN = re.compile(r"^\d{1,2}[./-]\d{1,2}[./-]\d{2,4}$")
_MODE_WORDS = re.compile(r"^(?:elevated|underground|under|ground|at-?grade|grade|ug|elev\.?|/|&|and|,|elevated/|"
                         r"underground/|ground/|at|surface)[,/]*$", re.I)
_PHRASES = [
    (re.compile(r"preliminary\s+works?\s+(?:are\s+)?(?:under\s+progress|in\s+progress|started|commenced)", re.I), "PRELIM"),
    (re.compile(r"sanctioned\s+by\s+(?:the\s+)?(?:govt\.?|government)\s+of\s+india\s+on\s+(\d{1,2}[./-]\d{1,2}[./-]\d{4})", re.I), "SANC"),
    (re.compile(r"(?:work\s+)?(?:yet\s+to\s+(?:start|commence)|not\s+(?:yet\s+)?started)", re.I), "NOTSTARTED"),
    (re.compile(r"\b(?:fully\s+)?(?:operational|commissioned|completed)\b(?!\s+(?:length|by|in))", re.I), "OPERATIONAL"),
    (re.compile(r"\bunder\s+(?:construction|implementation|progress)\b", re.I), "UC"),
    (re.compile(rf"\b{_MONTH}[a-z]*[\s,.'-]*(20\d\d)\b", re.I), "MONTHYEAR"),
]


def _norm_ws(s: str) -> str:
    return " ".join((s or "").split())


def month_year(text: str) -> str | None:
    """'June, 2026' -> '2026-06'; 'Dec-2027' -> '2027-12'; '2026-27' (fiscal year) -> '2027-03'; '2027' -> '2027'."""
    t = (text or "").lower()
    m = re.search(rf"\b({_MONTH})[a-z]*[\s,.'-]*(20\d\d)\b", t)
    if m:
        return f"{m.group(2)}-{_MONTH_NUM[m.group(1)]:02d}"
    m = re.search(r"\b(20\d\d)\s*[-–]\s*(\d\d)\b", t)
    if m and int(m.group(2)) == (int(m.group(1)) + 1) % 100:
        return f"{int(m.group(1)) + 1}-03"
    m = re.search(r"\b(\d{1,2})[./-](\d{1,2})[./-](20\d\d)\b", t)
    if m:
        iso = parse_loose(f"{m.group(1)}-{m.group(2)}-{m.group(3)}")
        return iso
    m = re.search(r"\b(20\d\d)\b", t)
    return m.group(1) if m else None


# ---------------------------------------------------------------------------
# tables
# ---------------------------------------------------------------------------

_HEAL_WORDS = ("operational", "operationalised", "construction", "physical", "progress", "completion", "sanctioned",
               "expected", "anticipated", "length", "stations", "commissioning", "estimated", "approved", "released",
               "allocated", "utilised", "utilized")


def _heal(h: str) -> str:
    """PDF text breaks words across lines ("Operati onal Length"): join the header words the columns depend on."""
    for w in _HEAL_WORDS:
        h = re.sub(r"\s?".join(re.escape(c) for c in w), w, h)
    return h


def header_columns(header: str) -> list[tuple[str, str]]:
    """[(kind, type)] in the order the header names them (a more specific kind claims its span first)."""
    h = _heal(header.lower())
    claimed: list[tuple[int, int]] = []
    found = []
    for kind, pat, typ in COLUMNS:
        for m in re.finditer(pat, h):
            if any(a <= m.start() < b or a < m.end() <= b for a, b in claimed):
                continue
            claimed.append((m.start(), m.end()))
            found.append((m.start(), kind, typ))
            break
    found.sort()
    return [(k, t) for _, k, t in found]


def split_tables(text: str) -> list[dict]:
    """Annexure tables: [{header, columns, as_of, rows: [{serial, text}]}]."""
    lines = [l.strip() for l in (text or "").split("\n")]
    out = []
    i = 0
    n = len(lines)
    while i < n:
        m = re.match(r"^(1)\s*\.?(?:\s+(.*))?$", lines[i])
        if not m:
            i += 1
            continue
        # header: back to the serial-number column heading (or a few lines)
        j = i - 1
        while j >= 0 and i - j <= 30 and not re.match(r"^(?:s\.?\s*l\.?|s\.?\s*no\.?|sr\.?|s\.\s*n\.?)\b", lines[j], re.I):
            j -= 1
        hstart = j if j >= 0 and i - j <= 30 else max(0, i - 8)
        header = _norm_ws(" ".join(lines[hstart:i]))
        title = _norm_ws(" ".join(lines[max(0, hstart - 6):hstart]))
        cols = header_columns(header)
        rows = []
        expected = 1
        k = i
        cur = None
        while k < n:
            line = lines[k]
            if re.match(r"^(?:total|grand total)\b", line, re.I) or re.match(r"^(?:\*{3,}|annexure|annex\b)", line, re.I):
                break
            mm = re.match(r"^(\d{1,2})\s*\.?(?:\s+(.*))?$", line)
            if mm and int(mm.group(1)) == expected:
                if cur:
                    rows.append(cur)
                cur = {"serial": expected, "parts": [mm.group(2) or ""], "raw": [line]}
                expected += 1
            elif cur is not None:
                cur["parts"].append(line)
                cur["raw"].append(line)
            k += 1
        if cur:
            rows.append(cur)
        for r in rows:
            r["text"] = _norm_ws(" ".join(r.pop("parts")))
            r["raw"] = _norm_ws(" ".join(r["raw"]))  # with its serial number, as printed
        if len(rows) >= 1 and cols:
            as_of = None
            ma = re.search(rf"(?:as\s+(?:on|of)|till|upto|up\s+to)\s+(?:\d{{1,2}}[./-]\d{{1,2}}[./-]20\d\d|{_MONTH}[a-z]*[\s,.'-]*20\d\d)",
                           header, re.I)
            if ma:
                as_of = month_year(ma.group(0))
            out.append({"header": header, "title": title, "columns": cols, "as_of": as_of, "rows": rows})
        i = max(k, i + 1)
    return out


def _tokens(tail: str) -> list[tuple[str, str]]:
    """Typed tokens of a row: phrases first (as one token each), then words."""
    marks = []
    t = tail
    for pat, kind in _PHRASES:
        for m in pat.finditer(t):
            marks.append((m.start(), m.end(), kind, m.group(0)))
    marks.sort()
    keep = []
    last = -1
    for s, e, k, g in marks:
        if s >= last:
            keep.append((s, e, k, g))
            last = e
    out = []
    pos = 0
    for s, e, k, g in keep:
        out += [("w", w) for w in t[pos:s].split()]
        out.append((k, g))
        pos = e
    out += [("w", w) for w in t[pos:].split()]
    typed = []
    for k, w in out:
        if k != "w":
            typed.append((k, w))
        elif _NUMTOK.match(w):
            typed.append(("num", w))
        elif _DASH.match(w):
            typed.append(("dash", w))
        elif _DATE_TOKEN.match(w):
            typed.append(("date", w))
        elif _MODE_WORDS.match(w):
            typed.append(("mode", w))
        else:
            typed.append(("w", w))
    return typed


def parse_row(text: str, columns: list[tuple[str, str]]) -> dict:
    """{name, values {kind: (type, raw)}, status, sanction_date}: the trailing value block mapped to the columns."""
    toks = _tokens(text)
    k = len(toks)
    while k > 0 and toks[k - 1][0] != "w":
        k -= 1
    # mode words that belong to the name ("... and ...") are fine to drop; a 'w' ends the value block
    name = " ".join(w for _, w in toks[:k])
    block = [t for t in toks[k:] if t[0] != "mode"]
    status, sanction = None, None
    vals = []
    for typ, w in block:
        if typ == "PRELIM":
            status = "preliminary"
            vals.append(("status", w))
        elif typ == "SANC":
            sanction = month_year(w)
            status = status or "sanctioned"
            vals.append(("status", w))
        elif typ == "NOTSTARTED":
            status = "not_started"
            vals.append(("status", w))
        elif typ == "OPERATIONAL":
            status = "operational"
            vals.append(("status", w))
        elif typ == "UC":
            status = "under_construction"
            vals.append(("status", w))
        elif typ in ("num", "dash", "date", "MONTHYEAR"):
            vals.append((typ, w))
    slots = [(kind, t) for kind, t in columns if t in ("num", "date")]
    values = {}
    if len(vals) > len(slots):
        # leading whole numbers beyond the table's columns belong to the name ("... Project Phase 2 63,246.00 ...");
        # a leading decimal means a column the header did not reveal: the row cannot be aligned, so it is skipped
        extra = len(vals) - len(slots)
        lead = [w for _, w in vals[:extra]]
        if any(not re.fullmatch(r"\d{1,2}", w) for w in lead):
            return {"name": name, "values": {}, "status": None, "sanction_date": None, "misaligned": True}
        name = " ".join([name] + lead).strip()
        vals = vals[extra:]
    for (kind, t), (vt, w) in zip(slots, vals):
        if vt == "status":
            continue
        if t == "num" and vt in ("num", "dash"):
            values[kind] = (vt, w)
        elif t == "date" and vt in ("date", "MONTHYEAR", "num"):
            values[kind] = ("date", w)
    return {"name": name, "values": values, "status": status, "sanction_date": sanction}


def _num(w: str) -> float | None:
    try:
        return float(w.replace(",", "").rstrip("%"))
    except ValueError:
        return None


def subject_for(cat: mc.Catalogue, name: str, doc_systems: list[str]) -> tuple[str | None, str]:
    systems = cat.systems_in_text(name) or doc_systems
    pk = mc.best_project(cat, name, systems)
    if pk:
        return f"project:{pk}", "pattern"
    lines = [l for l in cat.lines.values() if l.system in systems and mc.line_mentioned(cat, l.id, name)]
    if len(lines) == 1:
        return f"line:{lines[0].id}", "pattern"
    own = cat.systems_in_text(name)
    if len(own) == 1:
        return f"system:{own[0]}", "pattern"
    return None, ""


def plausible(kind: str, n: float, subj: str) -> bool:
    """Bounds that catch a misaligned column (a cost read as a length, a ridership as a station count)."""
    if kind == "progress_pct":
        return 0 <= n <= 100
    if kind == "stations":
        return 1 <= n <= 150
    if kind in ("length_km", "operational_km"):
        cap = 400 if subj.startswith("system:") else 200
        return 0 <= n <= cap
    return True


def line_label(line: mc.Line) -> str:
    """'Line 4 (Green): Wadala – Kasarvadavali' -> 'line 4'; 'Red Line' -> 'red line'."""
    return mc.norm_name(re.split(r"[:(]", line.name)[0])


def whole_line(cat: mc.Catalogue, line_id: str, name: str) -> bool:
    """A row about the whole line names the line itself ("Mumbai Metro Line 4 - Wadala to Kasarwadavali"), not a
    section named by stations ("Mundka to Brigadier Hoshiyar Singh") or a phase ("Phase II & extensions")."""
    line = cat.lines[line_id]
    t = mc.norm_name(name)
    if re.search(r"\bphase\b", t) and not re.search(r"\bphase\b", mc.norm_name(line.name)):
        return False
    if re.search(r"\bextn\b|extension", t) and not line.parent:
        return False  # "Extension of Noida Metro Aqua line ...": an extension's figures, not the whole line's
    lab = line_label(line)
    if lab and len(lab) >= 5 and re.search(rf"(?<![a-z0-9]){re.escape(lab)}(?![a-z0-9])", t):
        return True
    return not re.search(r"\bto\b|\bextn\b|extension|section|stretch|\breach\b", t)


_FY = re.compile(r"\b(20\d\d)\s*[-–]\s*(\d\d)\b")
_PROJECT_WORDS = {"metro", "monorail", "rail", "railway", "railways", "project", "projects", "corporation", "mrts",
                  "rrts", "ltd", "limited"}


def opening_facts(tb: dict, cat: mc.Catalogue, doc_systems: list[str], pub: str | None) -> list[dict]:
    """'Projects operationalised in the last 5 years': Year | Project | Stretch | Length. The year carries down to the
    rows below it; each stretch is matched to the one catalogue line it names (else skipped)."""
    out = []
    fy = None
    fy_rows: list[str] = []  # rows since the one that printed the year: the quote runs from there
    proj_systems = doc_systems
    for r in tb["rows"]:
        text = r["text"]
        m = _FY.match(text)
        if m and int(m.group(2)) == (int(m.group(1)) + 1) % 100:
            fy = m.group(0).replace(" ", "")
            text = text[m.end():].strip()
            fy_rows = []
        fy_rows.append(r["raw"])
        nums = [w for w in text.split() if _NUMTOK.match(w)]
        if not nums:
            continue
        km = _num(nums[-1])
        stretch = text[: text.rfind(nums[-1])].strip(" ,")  # 'Kengeri to Challaghatta, 2.05'
        sys_here = cat.systems_in_text(stretch)
        if sys_here:
            proj_systems = sys_here
        sec = re.search(r"([A-Z][\w .()'/-]{2,60}?)\s+to\s+([A-Z][\w .()'/-]{2,60})$", stretch)
        if not sec or km is None or not 0 < km <= 60:
            continue
        cands = [l for l in cat.lines.values() if l.system in proj_systems and mc.line_mentioned(cat, l.id, sec.group(0))]
        if len(cands) != 1:
            # no line named: the one line both ends are stations of ('Mysore Road Station to Kengeri Station')
            cands = mc.section_lines(cat, sec.group(1), sec.group(2), proj_systems)
        if len(cands) != 1:
            continue
        # the project's name may lead the first cell ('Metro Railway Kolkata Noapara', 'Kolkata Metro Rail Project
        # Salt Lake Sector V'): a leading run of project words and city / system names comes off when it has a
        # project word in it ('Noida City Centre' keeps its 'Noida')
        words = sec.group(1).split()
        k = 0
        while k < len(words) - 1 and (words[k].lower() in _PROJECT_WORDS or cat.systems_in_text(words[k])):
            k += 1
        if k and any(w.lower() in _PROJECT_WORDS for w in words[:k]):
            words = words[k:]
        a_end = " ".join(words)
        out.append({"subject": f"line:{cands[0].id}", "field": "opened",
                    "value": {"date": None, "fy": fy, "from": a_end, "to": sec.group(2).strip(), "km": km,
                              "text": f"opened in FY {fy}" if fy else "opened"},
                    "quote": " ".join(fy_rows)[:1400] if fy else r["text"][:600], "mapping": "pattern",
                    "confidence": 0.75, "as_of": pub, "name_as_written": stretch[:200],
                    "note": f"table of sections opened ({tb['title'][-80:]})"})
    return out


def table_facts(doc: dict, cat: mc.Catalogue) -> list[dict]:
    text = doc.get("body") or ""
    pub = (doc.get("published_at") or "")[:10] or None
    doc_systems = cat.systems_in_text(f"{doc.get('title') or ''}\n{text[:4000]}")
    out = []
    for tb in split_tables(text):
        kinds = [k for k, _ in tb["columns"]]
        if "funds" in kinds or re.search(r"funds?\s+(?:released|allocated|sanctioned|utili)|ridership|revenue|"
                                         r"passenger|budget", tb["title"] + " " + tb["header"], re.I):
            continue
        if not any(k in kinds for k in ("length_km", "operational_km", "progress_pct", "cost", "cost_sanctioned",
                                        "cost_revised", "stations", "sanction_date", "target_date")):
            continue
        opening = bool(re.search(r"operationali[sz]ed|opened|commissioned|made operational", tb["title"], re.I)
                       or re.search(r"\bstretch|\bsection", tb["header"], re.I))
        if opening:
            out += opening_facts(tb, cat, doc_systems, pub)
            continue
        for r in tb["rows"]:
            pr = parse_row(r["text"], tb["columns"])
            if not pr["name"] or len(pr["name"]) > 160 or pr.get("misaligned"):
                continue  # an empty or narrative cell, or a row whose values cannot be aligned to the header
            if re.search(r"(?<![\w-])\d+(?:,\d{2,3})*\.\d+(?![\w-])|\d{1,3}(?:,\d{2,3})+", pr["name"]):
                continue  # figures inside the name: two rows run together in the PDF text
            if len(set(mc.match_projects(cat, pr["name"], cat.systems_in_text(pr["name"]) or doc_systems))) > 1:
                continue  # the row names more than one project
            subj, mapping = subject_for(cat, pr["name"], doc_systems)
            if subj is None:
                continue
            if subj.startswith("line:") and not whole_line(cat, subj[5:], pr["name"]):
                continue  # a section or a phase of a line named by a station: not the line's own figures
            quote = r["text"][:600]
            base = {"subject": subj, "quote": quote, "mapping": mapping, "name_as_written": pr["name"][:200],
                    "confidence": 0.8, "note": f"annexure table row ({tb['header'][:120]})"}
            for kind, (vt, w) in pr["values"].items():
                if vt == "dash":
                    if kind == "operational_km":
                        out.append({**base, "field": "operational_km", "value": {"number": 0.0, "text": "nil"},
                                    "as_of": pub, "quote": quote})
                    continue
                if kind in ("length_km", "operational_km", "stations", "progress_pct"):
                    n = _num(w)
                    if n is None or not plausible(kind, n, subj):
                        continue
                    out.append({**base, "field": kind, "value": {"number": n},
                                "as_of": (tb["as_of"] if kind == "progress_pct" else None) or pub})
                elif kind in ("cost", "cost_sanctioned", "cost_revised", "cost_anticipated"):
                    n = _num(w)
                    if n is None or n < 50:  # crore; smaller numbers are serials or lengths that slipped
                        continue
                    ck = {"cost": "unspecified", "cost_sanctioned": "sanctioned", "cost_revised": "revised",
                          "cost_anticipated": "anticipated"}[kind]
                    out.append({**base, "field": "cost", "value": {"number": n, "kind": ck,
                                                                  "basis_text": "cost (in Rs crore) as tabled"},
                                "as_of": pub})
                elif kind in ("sanction_date", "target_date", "orig_target_date"):
                    d = month_year(w)
                    if d and len(d) == 4 and kind != "sanction_date":
                        d += "-12"
                    if d:
                        if kind == "sanction_date":
                            out.append({**base, "field": "sanctioned", "value": {"date": d, "body": None}, "as_of": pub})
                        else:
                            v = {"date": d, "text": w}
                            if kind == "orig_target_date":
                                v["basis"] = "sanction"
                            out.append({**base, "field": "target_date", "value": v, "as_of": pub})
            if pr["status"] == "preliminary":
                out.append({**base, "field": "status", "value": {"text": "approved_not_started",
                                                                 "note": "preliminary works under progress"}, "as_of": pub})
            elif pr["status"] == "not_started":
                out.append({**base, "field": "status", "value": {"text": "approved_not_started"}, "as_of": pub})
            if pr["sanction_date"]:
                out.append({**base, "field": "sanctioned", "value": {"date": pr["sanction_date"],
                                                                     "body": "Government of India"}, "as_of": pub})
    return out


# ---------------------------------------------------------------------------
# narrative sentences
# ---------------------------------------------------------------------------

_DATE_EXPR = rf"(?:the\s+end\s+of\s+)?(?:(?:{_MONTH})[a-z]*[\s,.'-]*)?20\d\d(?:\s*[-–]\s*\d\d)?"
_TARGET = re.compile(rf"(?:likely|expected|scheduled|targeted|anticipated|planned|proposed|slated)\s+(?:to\s+be\s+)?"
                     rf"(?:fully\s+)?(?:completed|commissioned|operational(?:ised|ized)?|opened|ready|complete)"
                     rf"(?:\s+and\s+(?:commissioned|operational))?\s+(?:by|in|within|before|during)\s+(?P<d>{_DATE_EXPR})"
                     rf"|target(?:ed)?\s+(?:date\s+)?(?:of|for)\s+(?:its\s+)?(?:completion|commissioning)\s+(?:is|was|of)?\s*"
                     rf"(?P<d2>{_DATE_EXPR})"
                     rf"|(?:completion|commissioning)\s+(?:target|deadline|date)\s+(?:is|of|has been (?:revised|extended) to)\s+(?P<d3>{_DATE_EXPR})"
                     rf"|target\s+date\s+(?:for|of)\s+(?:the\s+)?(?:completion|commissioning)[^.;]{{0,50}}?\s(?:is|was)\s+(?P<d4>{_DATE_EXPR})"
                     # 'informed this Ministry that the complete project commissioning is in September, 2030',
                     # 'the revised date of completion is December, 2027'
                     rf"|(?:complete\s+|full\s+|entire\s+|overall\s+)?project(?:'s)?\s+(?:completion|commissioning)\s+"
                     rf"(?:is|will\s+be)\s+(?:now\s+)?(?:expected\s+|targeted\s+|scheduled\s+)?(?:in|by)\s+(?P<d5>{_DATE_EXPR})"
                     rf"|revised\s+(?:target\s+)?(?:date\s+(?:of|for)\s+)?(?:completion|commissioning)(?:\s+date)?"
                     rf"(?:\s+of\s+(?:the\s+)?project)?\s+(?:is|of)\s+(?P<d6>{_DATE_EXPR})",
                     re.I)
_PROGRESS = re.compile(r"(?:physical|overall|cumulative)\s+progress\s+(?:of\s+(?:the\s+)?[^.;]{0,90}?\s+)?"
                       r"(?:is|was|stands\s+at|has\s+reached|achieved|of|at|reached)\s+(?:about\s+|approximately\s+|around\s+|"
                       r"nearly\s+)?(\d{1,3}(?:\.\d+)?)\s*(?:%|per\s*cent|percent)", re.I)
_OPERATIONAL = re.compile(r"(?<![\d.,])(\d{1,3}(?:\.\d+)?)\s*(?:km|kms|kilomet(?:er|re)s?)\b(?:(?!\d\s*km)[^.;]){0,60}?\b(?:is|are|has\s+been|have\s+been|"
                          r"has\s+already\s+been|have\s+already\s+been|been)"
                          r"\s+(?:made\s+|put\s+)?(?:operational|commissioned|opened|in\s+operation|operationali[sz]ed|"
                          r"open\s+to\s+(?:the\s+)?public)", re.I)


_PART_ONLY = re.compile(r"\b(?:first|1st|second|2nd|initial|priority|balance|remaining)\s+(?:stage|section|stretch|phase|part|portion)\b|"
                        r"\b(?:section|stretch)\b|\bexcept\b|\b\d+(?:\.\d+)?\s*(?:km|kms|kilomet(?:er|re)s?)\s+from\b", re.I)


def sentence_facts(doc: dict, cat: mc.Catalogue) -> list[dict]:
    text = doc.get("body") or ""
    title = doc.get("title") or ""
    pub = (doc.get("published_at") or "")[:10] or None
    doc_systems = cat.systems_in_text(f"{title}\n{text[:4000]}")
    if not doc_systems:
        return []
    title_subj, _ = subject_for(cat, re.sub(r"^.*?Q\.\d+:\s*", "", title), doc_systems)
    out = []
    sents = mx.sentences(text)
    flowed = False
    if doc.get("source") == "metro_sansad":
        # a Parliament answer is a PDF: its sentences run over several lines, and the question's own words are never
        # a fact. Read the answer (from its 'ANSWER' line) with the wrapped lines joined, as the opening rules do.
        from . import metro_openings as mop
        ans = mop.answer_part(text)
        if ans:
            sents, flowed = mx.sentences(mop.flow(ans)), True
    for s in sents:
        if len(s) > 900 or re.search(r"across the country|in the country|\bin \d+ cities|nationwide", s, re.I):
            continue
        hits = []
        for m in _TARGET.finditer(s):
            raw_d = next((g for g in m.groups() if g), "")
            d = month_year(raw_d)
            if d and len(d) == 4:
                d += "-12"  # "by 2028" / "by the end of 2028": counted to December (the words are kept in text)
            if d:
                hits.append(("target_date", {"date": d, "text": raw_d.strip()}, m))
        for m in _PROGRESS.finditer(s):
            n = float(m.group(1))
            if 0 <= n <= 100:
                hits.append(("progress_pct", {"number": n}, m))
        for m in _OPERATIONAL.finditer(s):
            hits.append(("operational_km", {"number": float(m.group(1))}, m))
        for field, value, m in hits:
            before = s[: m.start()]
            if flowed and field == "target_date" and _PART_ONLY.search(re.split(r"[;:]|\.\s", before)[-1]):
                continue  # 'the first stage of 8.35 km is expected to be commissioned by ...': a part's date, not the line's
            subj, mapping = subject_for(cat, before[-260:] + " " + m.group(0), doc_systems)
            if subj is None or subj.startswith("system:"):
                # (joined lines: what follows the statement may be the next row of a table, never its subject)
                subj2, mapping2 = subject_for(cat, s[: m.end()] if flowed else s, doc_systems)
                if subj2 and not subj2.startswith("system:"):
                    subj, mapping = subj2, mapping2
            if (subj is None or subj.startswith("system:")) and title_subj and not title_subj.startswith("system:"):
                # the title names the subject only when the sentence names no line itself ('(iii) New Garia - Belaghata -
                # Dum Dum Airport (32 km): ...' in an answer titled 'Yellow Line' is about another line)
                if any(l.system in doc_systems and mc.line_mentioned(cat, l.id, s) for l in cat.lines.values()):
                    continue
                subj, mapping = title_subj, "title"
            if subj is None:
                continue
            if field == "operational_km" and subj.startswith("line:") and subj[5:] in cat.lines:
                from . import metro_openings as mop
                st = re.search(r"([A-Z][\w.'’/]*(?:\s+[A-Z][\w.'’/]*){0,4})\s*[-–]\s*([A-Z][\w.'’/]*(?:\s+[A-Z][\w.'’/]*){0,4})"
                               r"\s*\(\s*$", before)
                if st and mop.stretch_of_another_line(cat, cat.lines[subj[5:]], st.group(1), st.group(2)):
                    continue  # another line's stretch named in this line's row (RC7)
            as_of = pub
            if field == "progress_pct":
                ma = re.search(rf"(?:as\s+(?:on|of)|till|upto|up\s+to)\s+({_DATE_EXPR}|\d{{1,2}}[./-]\d{{1,2}}[./-]20\d\d)", s, re.I)
                as_of = (month_year(ma.group(1)) if ma else None) or pub
            out.append({"subject": subj, "field": field, "value": value, "quote": s[:600], "mapping": mapping,
                        "confidence": 0.65 if mapping == "title" else 0.7, "as_of": as_of, "name_as_written": None,
                        "note": "sentence"})
    return out


def doc_facts(doc: dict, cat: mc.Catalogue) -> list[dict]:
    """All deterministic facts for a Parliament answer, corporation page or news article (verified at the end)."""
    facts = []
    if doc.get("source") == "metro_sansad":
        facts += table_facts(doc, cat)
    facts += sentence_facts(doc, cat)
    if doc.get("source") in ("metro_sansad", "metro_corp"):
        from . import metro_openings
        facts += metro_openings.doc_facts(doc, cat)  # official text only: what is open, as a whole or by section
    if doc.get("source") == "metro_news":
        facts += mx.rule_pib({**doc, "title": doc.get("title") or ""}, cat) if False else []
    return mx.finalize(facts, doc)
