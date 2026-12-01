"""Official agency pages: NHSRCL (bullet train), RVNL, IRCON, K-RIDE; access checks for IREPS and DFCCIL.

  NHSRCL   www.nhsrcl.in/project-overview.aspx (length, estimated cost, stations, land). robots.txt: 404 (allowed).
           Media briefs sit behind ASP.NET postbacks and are not fetched.
  RVNL     the JSON endpoints RVNL's own site calls: RVNL_cms/frontend/getProjectsProgress/en and
           getProjectsCompleted/en (project heading with length, category, description naming zone/division and
           districts). robots.txt: served as the HTML app shell (no rules).
  IRCON    www.ircon.org/project/domestic-projects/railway (project titles). robots.txt: 404.
  K-RIDE   kride.in project pages (Bengaluru Suburban Rail, doubling projects). robots.txt allows all.
  DFCCIL   dfccil.com robots.txt is `Disallow: /`: not crawled (blocked by robots.txt); DFC facts come from PIB and
           Parliament instead.
  IREPS    www.ireps.gov.in robots.txt is `Disallow: /` (and tender search needs login / captcha): recorded as gated,
           no workaround.
Each page is stored (raw store + `documents`, source rail_<agency>) and parsed deterministically.
"""

from __future__ import annotations

import json
import re

from selectolax.lexbor import LexborHTMLParser

from ..http import Blocked, FetchError, RobotsDisallowed
from . import rail_common as rc

PAGES = {
    "rail_nhsrcl": [("https://www.nhsrcl.in/project-overview.aspx", "official_page")],
    "rail_rvnl": [("https://rvnl.org/RVNL_cms/frontend/getProjectsProgress/en", "project_list"),
                  ("https://rvnl.org/RVNL_cms/frontend/getProjectsCompleted/en", "project_list")],
    "rail_ircon": [("https://www.ircon.org/project/domestic-projects/railway", "project_list")],
    "rail_kride": [("https://kride.in/sub-urban-rail-project/", "official_page"),
                   ("https://kride.in/baiyyappanahalli-hosur-doubling-project/", "official_page"),
                   ("https://kride.in/yeshwanthpur-channasandra-doubling-project/", "official_page")],
}
HOSTS = ("www.nhsrcl.in", "rvnl.org", "www.ircon.org", "kride.in", "www.ireps.gov.in", "dfccil.com")
GATED = {"ireps": ("https://www.ireps.gov.in/", "IREPS e-tender listings"),
         "dfccil": ("https://dfccil.com/", "DFCCIL website")}


def html_text(html: str) -> str:
    tree = LexborHTMLParser(html)
    for bad in tree.css("script, style, noscript, header, footer, nav"):
        bad.decompose()
    root = tree.css_first("main") or tree.css_first("article") or tree.body
    if root is None:
        return ""
    lines = []
    for node in root.css("h1, h2, h3, h4, p, li, tr"):
        if node.tag == "tr":
            cells = [" ".join(c.text(separator=" ").split()) for c in node.css("td, th")]
            if any(cells):
                lines.append("| " + " | ".join(cells) + " |")
        else:
            t = " ".join(node.text(separator=" ").split())
            if t and (not lines or lines[-1] != t):
                lines.append(t)
    return "\n".join(lines)


def rvnl_text(payload: list, status: str) -> str:
    """RVNL JSON -> one block per project: '## heading' / 'status: …' / 'category: …' / description text."""
    out = []
    for r in payload or []:
        head = " ".join((r.get("heading") or r.get("sub_heading") or "").split())
        if not head:
            continue
        desc = r.get("description") or ""
        if "<" in desc:
            desc = " ".join(LexborHTMLParser(desc).text(separator=" ").split())
        out.append(f"## {head}\nstatus: {status}\ncategory: {r.get('category') or r.get('projectcat') or ''}\n{desc.strip()}")
    return "\n\n".join(out)


def crawl(ctx, cfg: dict, log=print) -> dict:
    from .docs import store_document
    counts = {"pages": 0, "new_docs": 0, "errors": 0, "blocked": 0}
    notes = {}
    with rc.polite_client("rail_official", ctx.run_id, ctx.engine, hosts=HOSTS) as client:
        for source, pages in PAGES.items():
            for url, kind in pages:
                try:
                    f = client.get(url)
                except RobotsDisallowed:
                    counts["blocked"] += 1
                    notes[source] = "blocked by robots.txt"
                    continue
                except (Blocked, FetchError) as exc:
                    counts["errors"] += 1
                    notes[source] = str(exc)[:120]
                    log(f"[rail_official] {url}: {str(exc)[:120]}")
                    continue
                counts["pages"] += 1
                if source == "rail_rvnl":
                    try:
                        body = rvnl_text(json.loads(f.text), "completed" if "Completed" in url else "in_progress")
                    except ValueError:
                        body = ""
                    title = "RVNL projects " + ("completed" if "Completed" in url else "in progress")
                else:
                    body = html_text(f.text)
                    t = LexborHTMLParser(f.text).css_first("title")
                    title = " ".join(t.text().split()) if t else url
                _, state = store_document(ctx, source=source, kind=kind, key=url, url=url, title=title,
                                          published_at=None, body=body, meta={"fetched_at": f.id}, fetch_id=f.id)
                counts["new_docs"] += state == "new"
        # access checks: robots.txt only (the PoliteClient refuses disallowed URLs before any request to them)
        for key, (url, label) in GATED.items():
            ok = client.robots_allows(url)
            notes[key] = "allowed by robots.txt (not crawled: login / captcha for tender search)" if ok else "blocked by robots.txt"
    counts["notes"] = notes
    return counts


# ---------------------------------------------------------------------------
# observations
# ---------------------------------------------------------------------------

_HEAD_KM = re.compile(r"\(\s*(\d{1,4}(?:\.\d+)?)\s*(?:km|kms|rkm)\s*\)", re.I)
_DIV_ZONE = re.compile(r"(?:falls?|lies|located)\s+(?:in|on)\s+(?:the\s+)?[A-Z][A-Za-z ]+?Division\s+of\s+([A-Z][A-Za-z ]+?Railway)", re.I)


def observations(conn, cfg: dict) -> list[dict]:
    from .rail_pib import districts_in
    from .rail_registry import _docs, _fact, _obs, fine_kind
    from .rail_sansad import states_in
    out = []
    for d in _docs(conn, "rail_nhsrcl"):
        o = _obs("rail_nhsrcl", d, name="Mumbai–Ahmedabad High Speed Rail (bullet train)", kind="high_speed",
                 flagship="hsr:nhsrcl-mumbai-ahmedabad-hsr")
        o["as_of"] = d.get("content_date")
        text = d["body"] or ""
        m = re.search(r"spanning across\s+(\d{3})\s*kilometres", text, re.I)
        if m:
            _fact(o, "length_km", float(m.group(1)), quote=m.group(0))
        m = re.search(r"estimated cost of the project is\s+INR\s*([\d,]+)\s*crore", text, re.I)
        if m:
            _fact(o, "reported_cost_cr", float(m.group(1).replace(",", "")), quote=m.group(0),
                  data={"header": "estimated cost (excluding taxes)"})
        m = re.search(r"National High-Speed Rail Corporation Limited \(NHSRCL\) implementing this project", text)
        if m:
            _fact(o, "executing_agency", "NHSRCL", quote=m.group(0))
        m = re.search(r"between Maharashtra and Gujarat states", text)
        if m:
            _fact(o, "states", ["Maharashtra", "Gujarat"], quote=m.group(0))
        m = re.search(r"100% land has been acquired for the project", text)
        if m:
            _fact(o, "land_note", "land acquisition complete", quote=m.group(0))
        if o["facts"]:
            out.append(o)
    for d in _docs(conn, "rail_rvnl"):
        for block in (d["body"] or "").split("\n\n"):
            lines = block.splitlines()
            if not lines or not lines[0].startswith("## "):
                continue
            head = lines[0][3:].strip()
            status = (lines[1].split(":", 1)[1].strip() if len(lines) > 1 else "")
            cat = (lines[2].split(":", 1)[1].strip() if len(lines) > 2 else "")
            desc = " ".join(lines[3:])
            if re.search(r"electrif|workshop|station|metro|signal|loco|coach|factory|building", f"{cat} {head}", re.I) \
                    and not re.search(r"doubling|new line|3rd line|4th line|gauge", head, re.I):
                continue
            m = _HEAD_KM.search(head)
            km = float(m.group(1)) if m else None
            name = rc.clean_name(_HEAD_KM.sub("", head))
            kind = fine_kind(f"{head} {cat}")
            if kind == "unknown":
                continue
            o = _obs("rail_rvnl", d, name=name, kind=kind, km=km, quote=head)
            o["as_of"] = d.get("content_date")
            _fact(o, "name", name, quote=head)
            _fact(o, "kind", kind, quote=head)
            if km:
                _fact(o, "length_km", km, quote=head)
            _fact(o, "executing_agency", "RVNL", quote=head, confidence=0.85)
            mz = _DIV_ZONE.search(desc)
            if mz and rc.zone_from_text(mz.group(1)):
                _fact(o, "zone", rc.zone_from_text(mz.group(1)), quote=mz.group(0))
            dd = districts_in(desc)
            if dd:
                _fact(o, "districts", [x for x, _ in dd], quote=desc[:400])
                _fact(o, "states", list(dict.fromkeys(s for _, s in dd)), quote=desc[:400])
            if status == "completed":
                _fact(o, "list_status", "completed", quote=head, confidence=0.8)
            out.append(o)
    for d in _docs(conn, "rail_ircon"):
        section = None
        for line in (d["body"] or "").splitlines():
            if re.match(r"^(?:On-?going|Completed) Projects$", line.strip(), re.I):
                section = "ongoing" if "going" in line.lower() else "completed"
                continue
            if section is None or not re.search(r"doubling|new (?:bg )?rail (?:line|link)|rail link|3rd line|new line|gauge conversion", line, re.I):
                continue
            if re.search(r"metro|siding|merry|mgr|coal|dmrc|mrts|plant|depot|power project|consultancy|pmc|nepal|"
                         r"birganj|biratnagar|akhaura|package", line, re.I):
                continue  # contracts for other clients, cross-border links and work packages are not projects here
            if re.match(r"^(?:Construction of (?:Roadbad|Railway siding|Corridor)|Design|Execution|Supply|Civil|Rail infrastructure|"
                        r"Development|Establishment|Stage|DPR)", line.strip(), re.I):
                continue
            mz = re.search(r"\((ECR|ER|NR|NCR|NER|NFR|NWR|SR|SCR|SER|SECR|SWR|WR|WCR|CR|ECoR|SCoR)\)", line)
            name = re.split(r"\s+(?:Project|project)\b|\s*\(|\s+[–-]\s+Rs\.|\s+[–-]\s+INR|\.$", line)[0]
            name = rc.clean_name(re.sub(r"^(?:Construction of\s+)?", "", name, flags=re.I))
            kind = fine_kind(line)
            if kind == "unknown" or len(rc.place_tokens(name)) < 2 or len(name.split()) > 10:
                continue
            o = _obs("rail_ircon", d, name=name, kind=kind, quote=line.strip())
            o["as_of"] = d.get("content_date")
            _fact(o, "name", name, quote=line.strip())
            _fact(o, "executing_agency", "IRCON", quote=line.strip(), confidence=0.85)
            if mz:
                _fact(o, "zone", mz.group(1).lower(), quote=mz.group(0))
            out.append(o)
    for d in _docs(conn, "rail_kride"):
        text = d["body"] or ""
        m = re.search(r"[^\n.]*(?:Bengaluru|Bangalore) Suburban Rail[^\n.]*", text, re.I) or re.search(r"[^\n]*\bBSRP\b[^\n]*", text)
        if "sub-urban" in (d["url"] or "") and m:
            o = _obs("rail_kride", d, name="Bengaluru Suburban Rail Project (BSRP)", kind="new_line")
            o["as_of"] = d.get("content_date")
            _fact(o, "name", o["name"], quote=m.group(0)[:300])
            _fact(o, "executing_agency", "K-RIDE", quote=m.group(0)[:300], confidence=0.8)
            out.append(o)
        # the doubling pages list drawings only: no facts to take
    return out
