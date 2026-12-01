"""National Highway numbers, normalised in one place (registry rows, the citizen export, corridors, search aliases).

The source fields are kept as published (`nh` / `nh_old` on registry rows); this module only reads them:

    norm(token)      one token -> the number as a key: "NH-16" / "N.H. 16" / "016" -> "16", "753 L" / "753-l" -> "753L",
                     "150-C" -> "150C", "NE-4" / "NE 04" / "NE-II" -> "NE4" (the expressway numbers), and None for
                     what is not a National Highway number: "TBD", "NA", "NH No to be declared", "0", "SH-10",
                     "MDR", "RING ROAD", "" ("27 E.W." -> "27": the East-West corridor tag is dropped).
    numbers(field)   a field with one or more numbers ("347BG & 753L", "16,216A", "53/161") -> ["347BG", "753L"].
    unparsed(field)  the parts of a field that are not an NH number (shown in data-quality counts, never guessed).
    from_name(name)  numbers the project's own name gives for the road it is on: "... section of NH-161", "2L NH-1 from
                     km ...", "NH-44 (Old NH-1)", "... of NH-1 (New NH-03)"; each {"nh", "old"}: old when the name
                     says so ("old NH-1", or "NH-1 (New NH-03)"). Roads the name only meets or links to ("linking with
                     NH-1", "junction with NH-11", "(NH-1 near Bakoli ...") are not the road it is on.
    info(field, name)  {"numbers", "from_name"}: the field's numbers, and the name's numbers the field lacks (each
                     marked "old" when the name says old, or when the field gives another number: NH numbers were
                     redrawn in 2010, and names often keep the old one, e.g. Jalandhar-Amritsar "of NH-1", now NH-3).
"""

from __future__ import annotations

import re

_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12}
_UNKNOWN = re.compile(r"^(?:TBD|TBA|NA|N/A|NIL|NONE|-+|0+|NOTDECLARED|TOBEDECLARED|NHNOTOBEDECLARED|NONHNO)$")
_PREFIX = re.compile(r"(?i)^\s*(?:new\s+|old\s+)?(?:n\.?\s?h\.?|national\s+highway)(?:\s*(?:no\.?|number))?\s*[-–.:]?\s*")


def norm(token) -> str | None:
    """One token -> the normalised NH number, or None when it is not an NH number."""
    if token is None:
        return None
    if isinstance(token, float) and token.is_integer():
        token = int(token)
    s = str(token).strip()
    if not s:
        return None
    if re.search(r"(?i)\bto\s+be\s+declared\b|\bnot\s+declared\b", s):
        return None
    if re.match(r"(?i)^\s*(?:s\.?\s?h|m\.?d\.?r|o\.?d\.?r|v\.?r)\b", s):  # state highway / district / village roads
        return None
    s = re.sub(r"(?i)\s*\(?\bE\.?\s?W\.?\)?\s*$|\s*\(?\bN\.?\s?S\.?\)?\s*$", "", s)  # "27 E.W." (East-West corridor)
    m = re.fullmatch(r"(?i)\s*N\.?E\.?\s*[-–.]?\s*0*(\d{1,2}|[IVX]{1,4})\s*-?\s*([A-Z]?)\s*", s)
    if m:
        v = m.group(1).upper()
        n = _ROMAN.get(v) if not v.isdigit() else int(v)
        return f"NE{n}{m.group(2).upper()}" if n else None
    s = re.sub(r"(?i)\s*\((?:extn|extension|spur)\.?\)\s*$", "", s)
    p = _PREFIX.sub("", s)
    p = re.sub(r"[\s\-–.]", "", p).upper()
    if _UNKNOWN.match(p):
        return None
    m = re.fullmatch(r"0*(\d{1,4})([A-Z]{0,3})", p)
    if m and m.group(1) != "0" and int(m.group(1)) <= 1000:
        return m.group(1) + m.group(2)
    return None


_SPLIT = re.compile(r"\s*(?:[,/&;+]|\band\b)\s*", re.I)
_BRACKET = re.compile(r"\(\s*(old|new)\b([^()]*)\)?", re.I)
_TOKEN = re.compile(rf"(?:{_PREFIX.pattern[4:]})?(?<![\dA-Za-z])(\d{{1,4}}\s?[A-Za-z]{{0,3}})(?![\dA-Za-z])", re.I)


def parse(field) -> dict:
    """{"numbers": current numbers, "old": old numbers the field also gives, "unparsed": parts that are no NH number}.
    "NH-18 (Old NH-33)" -> 18, old 33; "Old NH-24(New NH-30)" -> 30, old 24; "28A (Old)" -> old 28A."""
    if field is None:
        return {"numbers": [], "old": [], "unparsed": []}
    if isinstance(field, float) and field.is_integer():
        field = int(field)
    cur: list[str] = []
    old: list[str] = []
    bad: list[str] = []
    add = lambda lst, n: n and n not in lst and lst.append(n)  # noqa: E731
    for chunk in re.split(r"(?<=\))\s*[,/&;]\s*|\s*[,/&;]\s*(?![^()]*\))", str(field)):
        if not chunk.strip():
            continue
        groups = list(_BRACKET.finditer(chunk))
        if not groups:
            for part in _SPLIT.split(chunk):
                if part.strip():
                    n = norm(part)
                    add(cur, n) if n else bad.append(part.strip())
            continue
        head = chunk[:groups[0].start()]
        head_old = bool(re.match(r"(?i)\s*old\b", head))
        inside = {"old": [], "new": []}
        for g in groups:
            for t in _TOKEN.finditer(g.group(2)):
                if (n := norm(t.group(1))):
                    inside[g.group(1).lower()].append(n)
        hn = [n for p in _SPLIT.split(re.sub(r"(?i)^\s*old\b", "", head)) if (n := norm(p))]
        head_is_old = head_old or bool(inside["new"]) or any(g.group(1).lower() == "old" and not _TOKEN.search(g.group(2))
                                                              for g in groups)
        for n in hn:
            add(old if head_is_old else cur, n)
        for n in inside["new"]:
            add(cur, n)
        for n in inside["old"]:
            add(old, n)
        if not hn and not inside["new"] and not inside["old"]:
            bad.append(chunk.strip())
    return {"numbers": cur, "old": [n for n in old if n not in cur], "unparsed": bad}


def numbers(field) -> list[str]:
    return parse(field)["numbers"]


def unparsed(field) -> list[str]:
    return parse(field)["unparsed"]


_NUM = r"(\d{1,4}(?-i:[A-Z]{1,3}|\s[A-Z](?![A-Za-z]))?|NE\s?-?\s?\d{1,2})"
_NHW = r"(?:N\.?\s?H\.?|national\s+highway)(?:\s*(?:no\.?|number))?\s*[-–.:]?\s*"
# "of / on / along NH-x", a name that starts with "NH-x" ("2L NH-1 from km ..."), ", NH-x", and a name that ends in "NH-x"
_ON = re.compile(rf"(?:\b(?:of|on|along)\s+(?:the\s+)?(?:existing\s+)?|^\W*(?:\d\s*/?\s*\d?\s*-?\s*L\w*\s+(?:of\s+)?)?|,\s*|"
                 rf"\s(?=N\.?\s?H\W*\d+\w*\s*$))(?:(old|new)\s+)?{_NHW}{_NUM}(?![\dA-Za-z])", re.I)
# "(Old NH-1)", "(New NH-03)", "(NH-352)": a bracket with only the number in it
_IN_BR = re.compile(rf"\(\s*(?:(old|new)\s+)?{_NHW}{_NUM}\s*\)", re.I)
_NEW_AFTER = re.compile(rf"^\s*\(\s*new\s+{_NHW}{_NUM}\s*\)", re.I)
_LANDMARK = re.compile(r"\b(?:with|junction|jn|intersection|linking|connecting|connect|near|meeting|meets|crossing|"
                       r"joining|joins|till|upto|towards|bypassing)\W*(?:\w+\W+){0,3}$|"
                       r"\b(?:start\w*|end(?:s|ing)?|beginning|terminat\w*)\W+(?:(?:from|at|near)\W+)?"
                       r"(?:km\W*[\d.+/]+\W*)?$", re.I)


def from_name(name: str | None) -> list[dict]:
    """[{"nh", "old"}] the project's name gives for the road it is on (see the module docstring)."""
    t = " ".join((name or "").split())
    out: list[dict] = []
    for m in sorted([*_ON.finditer(t), *_IN_BR.finditer(t)], key=lambda m: m.start()):
        if _LANDMARK.search(t[max(0, m.start() - 40):m.start()]):
            continue
        n = norm(m.group(2))
        if not n:
            continue
        old = bool(m.group(1) and m.group(1).lower() == "old")
        nxt = _NEW_AFTER.match(t[m.end():])
        if nxt:
            old = True
            nn = norm(nxt.group(1))
            if nn and all(x["nh"] != nn for x in out):
                out.append({"nh": nn, "old": False})
        if all(x["nh"] != n for x in out):
            out.append({"nh": n, "old": old})
    return out


def info(field, name: str | None, field_old=None) -> dict:
    """{"numbers": the field's numbers, "from_name": the old numbers the field gives ("NH-18 (Old NH-33)") and the
    name's numbers the field lacks, each {"nh", "old"}. `field_old` (MoRTH / NHIDCL `nhno_old`) counts as the field's
    old numbers."""
    pf = parse(field)
    nums = pf["numbers"]
    olds = [*pf["old"], *numbers(field_old)]
    extra = [{"nh": n, "old": True} for n in dict.fromkeys(olds) if n not in nums]
    for x in from_name(name):
        if x["nh"] in nums or any(e["nh"] == x["nh"] for e in extra):
            continue
        old = x["old"] or x["nh"] in olds or bool(nums)
        extra.append({"nh": x["nh"], "old": old})
    return {"numbers": nums, "from_name": extra}
