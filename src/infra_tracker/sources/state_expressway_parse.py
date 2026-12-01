"""Deterministic parsers for state-expressway sources (no LLM): agency pages, UPEIDA progress PDFs, PIB releases.

Agency page (`parse_page`): the main content only (navigation, footer and contact blocks are cut before anything is
stored), as structured text: paragraphs, "| a | b |" table rows, and the page's document rows
[{section, subject, date, href, kind}] where kind is progress_report | land (never fetched) | tender | map |
report | other.

Facts (`page_facts`): one dict per value with the exact words it was read from (`quote`):
  length_km, lanes, cost (with `land`: included | excluded | None and `approx`), districts, mode (EPC | DBFOT ...),
  start_point / end_point, opened (inauguration date), work_start, scheduled_completion, award_date,
  status_hint (completed | under_construction), packages (contracted cost table), concessions (selected-bidder
  grant table). Each value must appear in its quote; the registry checks the quote against the stored page.

UPEIDA progress PDF (`parse_progress_pdf`): one line of item percentages ("Earth Work … DBM in Main Carriageway
Total Structures = 1498 Completed Over all Progress / 100% 100% … 1498 98%"), the report date written in a legacy
Hindi font where every digit group is drawn four times ("fnukad&15 15 15 15----11 11 11 11----20 20 20 2022 2211
11" = 15-11-2021).

PIB (`pib_facts`): only releases whose title names the expressway. Title verbs decide the event (inaugurates /
dedicates / inauguration of -> opened; lays the foundation stone -> foundation_stone; "to inaugurate", "will" ->
none, an announcement is not an event). Length and cost sentences from the body are kept with their wording
("at a cost of around Rs 14,850 crores" -> approx, basis not stated).
"""

from __future__ import annotations

import re

from selectolax.lexbor import LexborHTMLParser

from ..dates import find_dates
from . import state_expressway_common as sc

# ---------------------------------------------------------------------------
# HTML -> main content
# ---------------------------------------------------------------------------

_DROP = "script, style, noscript, nav, header, footer, iframe, svg, select, input, button, textarea"
_STOP_WORDS = re.compile(r"^(?:Connect with Us|View Photo Gallery|Quick Links|Important Links|Download Our Mobile App|"
                         r"ASK to HSIIDC|Copyright ©|Tender$|Archive Tender$)", re.I)


def _norm(s: str) -> str:
    return " ".join((s or "").replace("\xa0", " ").split())


def _inside(node, tags: tuple[str, ...]) -> bool:
    a = node.parent
    while a is not None:
        if a.tag in tags:
            return True
        a = a.parent
    return False


def main_node(tree: LexborHTMLParser):
    for sel in ("div#content", "div.inner", "div#main-content", "main", "article", "div.content-area", "div.container"):
        n = tree.css_first(sel)
        if n is not None and len(_norm(n.text())) > 200:
            return n
    return tree.body


def doc_kind(subject: str, href: str) -> str:
    s, h = subject or "", (href or "").lower()
    if sc.is_land_material(href, subject):
        return "land"
    if re.search(r"progress\s+report", s, re.I) and h.endswith(".pdf"):
        return "progress_report"
    if re.search(r"tender|corrigendum|rfq|rfp|\beoi\b|expression of interest|bid|queries|clarification|empanel", s, re.I):
        return "tender"
    if re.search(r"\b(?:map|alignment|kmz|plan\s*&\s*profile|coordinates|layout)\b", s, re.I) or \
            re.search(r"\.(?:zip|rar|kmz|kml|xlsx?|dwg)$", h):
        return "map"
    if h.endswith(".pdf"):
        return "report"
    return "other"


def parse_page(html: str, url: str = "") -> dict:
    """{title, text, rows}: the page's main content as structured text plus its document rows."""
    html = re.sub(r"<!--.*?-->", "", html or "", flags=re.S)
    tree = LexborHTMLParser(html)
    base = tree.css_first("base")
    if base is not None and (base.attributes.get("href") or "").startswith("http"):
        url = base.attributes["href"].rstrip("/") + "/"
    for bad in tree.css(_DROP):
        bad.decompose()
    head = tree.css_first("div.inner-headding span") or tree.css_first("h1") or tree.css_first("title")
    title = _norm(head.text()) if head else ""
    node = main_node(tree)
    lines: list[str] = []
    rows: list[dict] = []
    section = ""
    if node is not None:
        for n in node.css("h1, h2, h3, h4, h5, p, li, tr, div.inner-headding"):
            if n.tag in ("h1", "h2", "h3", "h4", "h5"):
                t = _norm(n.text(separator=" "))
                if t:
                    section = t
                    if not _inside(n, ("td", "th")):
                        lines.append(f"## {t}")
                continue
            if n.tag == "tr":
                cells = [_norm(c.text(separator=" ")) for c in n.css("td, th")]
                if not any(cells):
                    continue
                lines.append("| " + " | ".join(cells) + " |")
                tds = n.css("td, th")
                # a two-cell "label | value" row also reads as a sentence ("Mode of Implementation: The Project …")
                if len(tds) == 2 and 2 < len(cells[0]) <= 40 and cells[1] and not tds[1].css_first("li") \
                        and not tds[1].css_first("a"):
                    lines.append(f"{cells[0]}: {cells[1]}")
                links = [a.attributes.get("href") for a in n.css("a") if a.attributes.get("href")]
                if links and len(cells) >= 2:
                    subject = next((c for c in cells if len(c) > 3 and not re.fullmatch(r"[\d\s./-]*", c)
                                    and not re.match(r"click here", c, re.I)), "")
                    date = next((c for c in cells if re.fullmatch(r"\d{1,2}[-./]\d{1,2}[-./]\d{4}", c)), None)
                    for h in links:
                        if h.startswith(("javascript", "JavaScript", "#", "mailto:", "tel:")):
                            continue
                        rows.append({"section": section, "subject": re.sub(r"\s*(?:File\s*)?Size\s*:.*$", "", subject, flags=re.I).strip(),
                                     "date": _dmy(date), "href": _abs(url, h), "kind": doc_kind(subject, h)})
                continue
            if n.tag == "p" and _inside(n, ("li",)):
                continue
            t = _norm(n.text(separator=" "))
            if t and (not lines or lines[-1] != t):
                lines.append(("- " if n.tag == "li" else "") + t)
    out_lines = []
    for ln in lines:
        if _STOP_WORDS.search(ln.lstrip("- #")):
            break
        out_lines.append(ln)
    text, _ = sc.redact("\n".join(out_lines))
    return {"title": title, "text": text, "rows": rows}


def _abs(base: str, href: str) -> str:
    from urllib.parse import quote, urljoin, urlsplit, urlunsplit
    u = urljoin(base, href.strip())
    p = urlsplit(u)
    return urlunsplit((p.scheme, p.netloc, quote(p.path, safe="/%+()&=,;:@!$'*-._~"), p.query, ""))


def _dmy(s: str | None) -> str | None:
    if not s:
        return None
    m = re.fullmatch(r"(\d{1,2})[-./](\d{1,2})[-./](\d{4})", s.strip())
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        return None
    return f"{y:04d}-{mo:02d}-{d:02d}"


def clean_html_for_store(html: str) -> tuple[bytes, int]:
    """The page as stored in the raw store: scripts, navigation, header and footer removed (footers carry the web
    manager's name, phone and e-mail), then phone numbers / e-mails / adjacent personal names cut from the rest."""
    html = re.sub(r"<!--.*?-->", "", html or "", flags=re.S)
    tree = LexborHTMLParser(html)
    for bad in tree.css(_DROP):
        bad.decompose()
    node = main_node(tree)
    body = node.html if node is not None else ""
    # anything after the content's end markers is page chrome
    m = re.search(r"Connect with Us|View Photo Gallery|Quick Links|Download Our Mobile App", body or "")
    if m:
        body = body[:m.start()]
    clean, n = sc.redact(body or "")
    base = tree.css_first("base")
    base_tag = f"<base href=\"{base.attributes.get('href')}\">" if base is not None and base.attributes.get("href") else ""
    title = _norm(tree.css_first("title").text()) if tree.css_first("title") else ""
    return f"<!doctype html><meta charset=\"utf-8\">{base_tag}<title>{title}</title>\n{clean}".encode(), n


# ---------------------------------------------------------------------------
# facts from an agency page
# ---------------------------------------------------------------------------

_NUM = r"(\d{1,4}(?:\.\d{1,3})?)"
_CR = r"(?:Rs\.?|INR\.?|₹)\s*([\d,]+(?:\.\d+)?)\s*(?:crores?|cr\b)"
_LENGTH = [
    re.compile(r"total\s+length[^.\n|]{0,70}?\b(?:is\s+|-\s*|–\s*|:\s*)?" + _NUM + r"\s*(?:km|kms)\b", re.I),
    re.compile(r"length\s+of\s+the\s+project\s*:?-?\s*(?:total\s+)?" + _NUM + r"\s*(?:km|kms)\b", re.I),
    re.compile(r"\bis\s+an?\s+" + _NUM + r"\s*(?:km|kms)\s+long", re.I),
    re.compile(r"\b" + _NUM + r"\s*(?:km|kms)\.?\s+(?:long\s+)?access[\s-]+controlled", re.I),
    re.compile(r"with\s+a\s+total\s+length\s+of\s+" + _NUM + r"\s*(?:km|kms)\b", re.I),
]
_COST = re.compile(r"(?P<label>approved\s+project\s+cost|sanctioned\s+(?:project\s+)?cost|total\s+cost\s+of\s+(?:the\s+)?project|"
                   r"project\s+cost|cost\s+of\s+(?:this\s+|the\s+)?(?:prestigious\s+)?project(?:\s+is)?|estimated\s+cost(?:\s+is)?)"
                   r"\s*[:–-]*\s*(?P<approx>approx(?:imately|\.)?\s*(?:of\s+)?|about\s+|around\s+)?" + _CR +
                   r"\s*(?P<paren>\([^)]{0,60}\))?", re.I)
_LAND_IN = re.compile(r"includ\w*\s+(?:the\s+)?(?:cost\s+of\s+)?land|land\s+cost\s+includ|including\s+land", re.I)
_LAND_EX = re.compile(r"exclud\w*\s+(?:the\s+)?(?:cost\s+of\s+)?land|without\s+land", re.I)
_DISTRICTS = re.compile(r"(?:districts?\s+(?:covered|benefited\s+from\s+the\s+project|falling\s+on\s+the\s+expressway|"
                        r"on\s+the\s+route)|other\s+districts\s+falling\s+on\s+the\s+expressway)\s*[:–-]+\s*(?P<list>[^\n]+)", re.I)
_LANES = re.compile(r"\b(\d{1,2}|four|six|eight)[\s-]+lanes?\b", re.I)
_WORD_N = {"four": 4, "six": 6, "eight": 8, "two": 2}
_MODE = [("DBFOT", re.compile(r"\bDBFOT\b|design,?\s+build,?\s+finance,?\s+operate\s+(?:and\s+)?transfer", re.I)),
         ("DBFO", re.compile(r"\bDBFO\b", re.I)),
         ("HAM", re.compile(r"\bHAM\b|hybrid\s+annuity", re.I)),
         ("EPC", re.compile(r"\bEPC\b|engineering,?\s+procurement\s+and\s+construction", re.I)),
         ("BOT", re.compile(r"\bBOT\b|build,?\s+operate\s+(?:and\s+)?transfer", re.I))]
_POINT = re.compile(r"^(?:-\s*)?(?P<k>start(?:ing)?\s+point(?:\s+of\s+the\s+project)?|end(?:ing)?\s+point(?:\s+of\s+the\s+project)?)\s*[:–-]+\s*(?P<v>.+)$", re.I)
_OPENED = re.compile(r"inaugurat|dedicated\s+to\s+the\s+nation|opened\s+(?:to|for)\s+(?:the\s+)?(?:public|traffic)", re.I)
_NOT_EVENT = re.compile(r"\bwill\b|\bto\s+be\b|proposed|scheduled\s+to|likely", re.I)
_FOUNDATION = re.compile(r"foundation\s+stone|bhoomi\s*pujan|bhumi\s*pujan", re.I)
_WORK_START = re.compile(r"work\s+is\s+under\s+progress\s+since|with\s+effect\s+from|starting\s+date\s+of\s+work|"
                         r"work\s+(?:has\s+)?(?:started|commenced)|appointed\s+date", re.I)
_DEADLINE = re.compile(r"deadline\s+is|due\s+date\s+(?:for\s+)?[^.]{0,30}completion\s+is|scheduled\s+(?:date\s+of\s+)?completion|"
                       r"to\s+be\s+completed\s+by|completion\s+date", re.I)
_AWARD = re.compile(r"letter\s+of\s+award|\bLoA\b|letters?\s+of\s+acceptance", re.I)
_DONE = re.compile(r"\bhas\s+(?:been\s+)?completed\b|\bwas\s+completed\b|\bproject\s+was\s+completed\b", re.I)
_UNDER = re.compile(r"work\s+is\s+under\s+progress|under\s+construction", re.I)


def sentences(text: str) -> list[str]:
    out = []
    for ln in (text or "").split("\n"):
        ln = ln.strip().removeprefix("- ")
        if not ln or ln.startswith("|") or ln.startswith("## "):
            continue
        for s in re.split(r"(?<=[a-z0-9)])\.\s+(?=[A-Z])", ln):
            s = s.strip()
            if s:
                out.append(s)
    return out


def _f(field, value, quote, **kw) -> dict:
    return {"field": field, "value": value, "quote": quote, **kw}


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def page_facts(text: str, title: str = "") -> list[dict]:
    """Every fact the rules can read from an agency page's structured text."""
    facts: list[dict] = []
    sents = sentences(text)
    # length
    for s in sents:
        for pat in _LENGTH:
            m = pat.search(s)
            if m:
                km = float(m.group(1))
                if 5 <= km <= 2000:
                    facts.append(_f("length_km", km, s, raw=m.group(0)))
                break
    # cost
    for s in sents:
        for m in _COST.finditer(s):
            cr = _num(m.group(3))
            tail = (m.group("paren") or "") + s[m.end():m.end() + 60]
            land = "included" if _LAND_IN.search(tail) else "excluded" if _LAND_EX.search(tail) else None
            label = m.group("label").lower()
            kind = "sanctioned" if re.search(r"approved|sanctioned", label) else "unspecified"
            facts.append(_f("cost", {"cost_cr": cr, "land": land, "approx": bool(m.group("approx")), "kind": kind,
                                     "label": " ".join(m.group("label").split())}, s, raw=m.group(0)))
    # districts
    for s in (ln for ln in text.split("\n") if not ln.startswith("|")):
        m = _DISTRICTS.search(s)
        if m:
            names = districts_list(m.group("list"))
            if names:
                facts.append(_f("districts", names, s.strip("- ")))
    # lanes (the first carriageway statement)
    for s in sents:
        if re.search(r"carriageway|lane\s+(?:\(|expandable|access)|lanes?\s+(?:\(|expandable)|\blanes?\b.{0,30}expressway|expressway.{0,40}\blanes?\b", s, re.I):
            m = _LANES.search(s)
            if m:
                n = _WORD_N.get(m.group(1).lower()) or int(m.group(1))
                if 2 <= n <= 12:
                    facts.append(_f("lanes", n, s, raw=m.group(0)))
                    break
    # mode
    for s in sents:
        if re.search(r"mode\s+of\s+implementation|implemented\s+on|developed\s+on|basis|\bmode\b", s, re.I):
            for key, pat in _MODE:
                if pat.search(s):
                    facts.append(_f("mode", key, s))
                    break
    # start / end points
    for ln in text.split("\n"):
        m = _POINT.match(ln.strip())
        if m:
            k = "start_point" if m.group("k").lower().startswith("start") else "end_point"
            facts.append(_f(k, m.group("v").strip(" .")[:200], ln.strip("- ")))
    # dates
    for s in sents:
        ds = find_dates(s)
        if not ds:
            continue
        if _OPENED.search(s) and not _NOT_EVENT.search(s):
            facts.append(_f("opened", ds[-1][0], s))
        elif _FOUNDATION.search(s) and not _NOT_EVENT.search(s):
            facts.append(_f("foundation_stone", ds[-1][0], s))
        if _WORK_START.search(s) and not _OPENED.search(s):
            facts.append(_f("work_start", ds[0][0], s))
        if _DEADLINE.search(s):
            m = _DEADLINE.search(s)
            after = [d for d in ds if d[1] >= m.start()]
            if after:
                facts.append(_f("scheduled_completion", after[0][0], s))
        if _AWARD.search(s):
            facts.append(_f("award_date", ds[0][0], s))
    # status words
    for s in sents:
        if _DONE.search(s) and re.search(r"expressway|project", s, re.I) and not _NOT_EVENT.search(s) \
                and not _FOUNDATION.search(s) and not re.search(r"inaugurat\w*\s+(?:of\s+)?[^.]{0,60}(?:has\s+been|was)\s+(?:successfully\s+)?completed", s, re.I):
            facts.append(_f("status_hint", "completed", s))
            break
    for s in sents:
        if _UNDER.search(s):
            facts.append(_f("status_hint", "under_construction", s))
            break
    # packages named in prose: "M/S APCO Infrastructure Pvt Ltd for Package-1 and M/S DilipBuildcon for package-2"
    for s in sents:
        found = [(m.group(2), m.group(1).strip(" ,")) for m in _PKG_PROSE.finditer(s)]
        if found:
            rows, s2 = _party_rows([{"no": no, "name": None, "party": "M/s " + who, "quote": s} for no, who in found], s)
            facts.append(_f("packages", rows, s2))
            break
    for s in sents:
        m = _N_PKG.search(s)
        if m:
            facts.append(_f("n_packages", int(m.group(1)), s))
            break
    facts.extend(package_tables(text))
    return facts


_PKG_PROSE = re.compile(r"M/[Ss]\.?\s+([A-Z][\w .&()-]{2,60}?)\s+for\s+package[\s-]*(\d{1,2})", re.I)
_N_PKG = re.compile(r"divided\s+into\s+0?(\d{1,2})\s+packages", re.I)


def districts_list(s: str) -> list[str]:
    s = re.sub(r"\b\d{1,2}\s*[-.)]\s*", ",", s)
    parts = re.split(r",|\band\b|;", s)
    out = []
    for p in parts:
        p = " ".join(p.split()).strip(" .-–")
        if 2 < len(p) <= 40 and re.match(r"[A-Z]", p) and p not in out:
            out.append(p)
    return out


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def package_tables(text: str) -> list[dict]:
    """Package tables on an agency page:
      contracted-cost table: | Package No. | Name of Package | Length (In KM) | Name of Developer | Contracted Cost |
      selected-bidder table: | S.No. | Group | Name of Selected Bidders quoting Lowest Grant | Amount of Grant |"""
    lines = text.split("\n")
    out = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if not ln.startswith("|"):
            i += 1
            continue
        head = [c.lower() for c in _cells(ln)]
        cols = {}
        for j, h in enumerate(head):
            if re.search(r"package\s*no|^group$", h):
                cols["no"] = j
            elif re.search(r"name\s+of\s+package|chainage", h):
                cols["name"] = j
            elif re.search(r"length", h):
                cols["km"] = j
            elif re.search(r"developer|selected\s+bidder|contractor|concessionaire", h):
                cols["party"] = j
            elif re.search(r"contracted\s+cost|contract\s+(?:cost|value)", h):
                cols["cost"] = j
            elif re.search(r"amount\s+of\s+grant|grant", h):
                cols["grant"] = j
        kind = "packages" if "cost" in cols and "no" in cols else "concessions" if "grant" in cols and "no" in cols else None
        if not kind:
            i += 1
            continue
        rows = []
        j = i + 1
        while j < len(lines) and lines[j].startswith("|"):
            c = _cells(lines[j])
            j += 1
            if len(c) < len(head) - 1:
                continue
            no = c[cols["no"]] if cols["no"] < len(c) else ""
            if re.match(r"total|amount\s+of\s+total", " ".join(c), re.I) or re.match(r"total", no, re.I):
                continue
            # the selected-bidder table has an extra (empty / serial) first column
            if not re.search(r"\d|group|[ivx]+$", no, re.I):
                continue
            def val(k):
                return c[cols[k]] if k in cols and cols[k] < len(c) else None
            r = {"no": no, "name": val("name"), "party": val("party"), "quote": lines[j - 1]}
            if val("km") and re.fullmatch(r"[\d.]+", val("km")):
                r["km"] = float(val("km"))
            amt = val("cost") if kind == "packages" else val("grant")
            if amt and re.fullmatch(r"[\d,]+(?:\.\d+)?", amt):
                r["cost_cr" if kind == "packages" else "grant_cr"] = _num(amt)
            rows.append(r)
        if rows:
            rows, _ = _party_rows(rows, None)
            out.append({"field": kind, "value": rows, "quote": "\n".join([ln] + [r["quote"] for r in rows])})
        i = j
    return out


def package_key(no: str) -> str:
    """'1' -> 'package-1'; 'Group-I' -> 'group-1'; 'Package-2' -> 'package-2'."""
    s = (no or "").strip()
    roman = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}
    m = re.match(r"(?i)(group|package|pkg)?\W*([ivx]+|\d+)$", s)
    if not m:
        return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "package"
    n = m.group(2).lower()
    n = str(roman.get(n, n))
    word = (m.group(1) or "package").lower().replace("pkg", "package")
    return f"{word}-{n}"


# ---------------------------------------------------------------------------
# UPEIDA progress PDF
# ---------------------------------------------------------------------------

_ITEMS = (("earthwork", r"earth\s*work"), ("cg", r"c\s*&\s*g"), ("gsb", r"gsb"), ("wmm", r"wmm"), ("dbm", r"dbm"),
          ("bc", r"\bbc\b"))


def _quad_date(s: str) -> str | None:
    """'15 15 15 15----11 11 11 11----20 20 20 2022 2211 11' -> '2021-11-15' (each digit group drawn 4 times)."""
    parts = re.split(r"-{2,}", s.strip())
    if len(parts) < 3:
        return None
    d = re.findall(r"\d+", parts[0])
    mo = re.findall(r"\d+", parts[1])
    y = "".join(re.findall(r"\d", parts[2]))
    if not d or not mo or len(y) < 16:
        return None
    year = "20" + y[8:16][::4] if y[:8] == "20202020" else None
    if not year or not re.fullmatch(r"20\d\d", year):
        return None
    try:
        dd, mm = int(d[0][:2]), int(mo[0][:2])
    except ValueError:
        return None
    if not (1 <= dd <= 31 and 1 <= mm <= 12):
        return None
    return f"{year}-{mm:02d}-{dd:02d}"


def parse_progress_pdf(text: str) -> dict | None:
    """{overall_pct, items{earthwork, cg, gsb, wmm, dbm}, structures_total, structures_done, as_of, quote} or None."""
    t = text or ""
    m = re.search(r"Over\s*all\s*Progress", t, re.I)
    if not m:
        return None
    head = t[:m.end()]
    tail = t[m.end():m.end() + 300]
    nums = re.findall(r"(\d{1,3}(?:\.\d+)?)\s*%|(?<![\d.])(\d{2,5})(?![\d.%])", tail)
    pcts = [float(a) for a, b in nums if a]
    if not pcts:
        return None
    items = [k for k, pat in _ITEMS if re.search(pat, head, re.I)]
    out = {"overall_pct": pcts[-1], "items": {}, "structures_total": None, "structures_done": None, "as_of": None}
    for k, v in zip(items, pcts[:-1]):
        out["items"][k] = v
    st = re.search(r"Total\s+Structures\s*=\s*(\d+)", head, re.I)
    if st:
        out["structures_total"] = int(st.group(1))
        done = [int(b) for a, b in nums if b]
        if done:
            out["structures_done"] = done[0]
    dm = re.search(r"fnukad&\s*(?:fnukad&\s*)*([\d\s-]{20,})", t)
    if dm:
        out["as_of"] = _quad_date(dm.group(1))
    if out["as_of"] is None:
        ds = find_dates(t[:400])
        out["as_of"] = ds[0][0] if ds and len(ds[0][0]) == 10 else None
    line = tail.strip().split("\n")[0]
    out["quote"] = " ".join((m.group(0) + " " + line).split())
    return out


# ---------------------------------------------------------------------------
# PIB releases (title names the expressway)
# ---------------------------------------------------------------------------

_T_FUTURE = re.compile(r"\bto\s+(?:visit|inaugurate|lay|dedicate|launch)|\bwill\b|\bshall\b|\bto\s+be\b|\bon\s+\d{1,2}(?:st|nd|rd|th)?\s+\w+$", re.I)
_T_OPEN = re.compile(r"\binaugurat(?:es|ed|ion)\b|\bdedicat(?:es|ed)\b.{0,40}\bnation\b|\bdedicat(?:es|ed)\b|\bopens\b", re.I)
_T_FOUND = re.compile(r"foundation\s+stone|bhoomi\s*pujan|bhumi\s*pujan", re.I)
_PHASE = re.compile(r"\bphase\s*[-–]?\s*(I{1,3}|IV|\d)\b|\bsection\b|\bstretch\b|\bpart\b", re.I)
_PIB_LEN = re.compile(r"\b" + _NUM + r"\s*[- ]?\s*(?:km|kms|kilomet(?:re|er)s?)\b", re.I)
# the length of the road itself: "594-km long", "296 Km four-lane Expressway", "The 701 Km expressway",
# "Purvanchal Expressway is 341 Km long" (not "landing operations … about 60 km from Lucknow")
_PIB_LEN_OF = re.compile(r"\b" + _NUM + r"\s*[- ]?\s*(?:km|kms|kilomet(?:re|er)s?)\b\.?\s*[- ]?\s*(?:long\b|(?:four|six|eight|4|6|8)[- ]lane|"
                         r"access[- ]controlled|greenfield|expressway|mahamarg|super communication)", re.I)
_PIB_COST = re.compile(r"(?:at\s+a\s+(?:total\s+)?cost\s+of|cost\s+of|worth|built\s+at|constructed\s+at)\s+"
                       r"(?P<q>around\s+|about\s+|over\s+|more\s+than\s+|nearly\s+|approximately\s+|approx\.?\s+)?" + _CR, re.I)


def pib_title_event(title: str) -> str | None:
    """'opened' | 'foundation_stone' | None from the release title alone."""
    t = " ".join((title or "").split())
    if _T_FUTURE.search(t) or re.search(r"address|speech|rendering|glimpses|shares|text of", t, re.I):
        return None  # an announcement, or the text of a speech given at the event (the release about it counts)
    if _T_FOUND.search(t):
        return "foundation_stone"
    if _T_OPEN.search(t):
        return "opened"
    return None


def pib_facts(title: str, body: str, published: str | None) -> list[dict]:
    """Facts from a PIB release whose title names the expressway (the caller checks the title)."""
    facts = []
    ev = pib_title_event(title)
    first = " ".join(sentences(body)[:3])
    if ev:
        scope = "section" if _PHASE.search(title) or (_PHASE.search(first) and ev == "opened") else "whole"
        section = None
        if scope == "section":
            named = re.search(r"([A-Z][\w]+(?:\s*[–-]\s*[A-Z][\w]+)+)\s+[Ss]ection", title)
            phase = re.search(r"\bPhase\s*[-–]?\s*(I{1,3}|IV|\d)\b", f"{title} {first}")
            m = _PIB_LEN.search(first)
            parts = [named.group(1) if named else (f"Phase {phase.group(1)}" if phase else None),
                     f"{m.group(1)} km" if m else None]
            section = ", ".join(p for p in parts if p) or None
        facts.append(_f(ev, (published or "")[:10] or None, title, scope=scope, section=section,
                        quote_in_title=True))
    for s in sentences(f"{title}\n{body}")[:40]:
        m = _PIB_COST.search(s)
        if m and re.search(r"expressway|mahamarg|ring road|project", s, re.I):
            cr = _num(m.group(2))
            facts.append(_f("cost", {"cost_cr": cr, "land": None, "approx": bool(m.group("q")), "kind": "unspecified",
                                     "label": m.group(0)[:60]}, s, raw=m.group(0)))
            break
    for s in sentences(f"{title}\n{body}")[:15]:
        m = _PIB_LEN_OF.search(s)
        if m and not _PHASE.search(s):
            km = float(m.group(1))
            if 20 <= km <= 2000:
                facts.append(_f("length_km", km, s, raw=m.group(0)))
                break
    return facts


def _party_rows(rows: list[dict], text: str | None) -> tuple[list[dict], str | None]:
    """Package / concession rows with the names rule applied before anything is stored: a developer / contractor
    that may be an individual becomes the constant marker, in the field, the row's quote and `text`."""
    from .. import names
    rows, text, _ = names.clean_list(rows, text, key="party", text_keys=("quote", "name"), protect_key="name")
    return rows, text
