"""PIB press releases via the public Advanced Search (ASP.NET postback, no captcha).

Flow: GET AdvanceSearch.aspx -> POST back the form with the keyword -> parse
ul#presslist -> fetch each new PressReleasePage.aspx?PRID=N. Search appears to match
titles only, so queries are short place names.
"""

from __future__ import annotations

import re

from selectolax.lexbor import LexborHTMLParser

from ..dates import parse_loose
from ..http import Blocked, FetchError, PoliteClient, RobotsDisallowed
from .base import BLOCKED, ROBOTS, UNREACHABLE, CrawlContext, SourceResult
from .docs import already_have, store_document

BASE = "https://www.pib.gov.in"
SEARCH = BASE + "/AdvanceSearch.aspx?reg=3&lang=1"
RELEASE = BASE + "/PressReleasePage.aspx?PRID={prid}"
SOURCE = "pib"


def form_fields(html: str) -> dict[str, str]:
    """Serialise an ASP.NET form the way a browser would (hidden/text inputs + selected options)."""
    tree = LexborHTMLParser(html)
    fields: dict[str, str] = {}
    for i in tree.css("form input"):
        a = i.attributes
        name, typ = a.get("name"), (a.get("type") or "text").lower()
        if not name or typ in ("submit", "image", "button", "checkbox", "radio"):
            continue
        fields[name] = a.get("value") or ""
    for s in tree.css("form select"):
        name = s.attributes.get("name")
        if not name:
            continue
        opts = s.css("option")
        sel = next((o for o in opts if "selected" in o.attributes), opts[0] if opts else None)
        fields[name] = (sel.attributes.get("value") if sel else "") or ""
    return fields


def parse_search_results(html: str) -> list[dict]:
    tree = LexborHTMLParser(html)
    out = []
    for li in tree.css("ul#presslist li"):
        a = li.css_first("a")
        if a is None:
            continue
        href = a.attributes.get("href") or ""
        m = re.search(r"PRID=(\d+)", href)
        if not m:
            continue
        span = li.css_first("span.publishdatesmall")
        date_txt = re.sub(r"(?i)posted on:\s*", "", span.text(strip=True)) if span else ""
        out.append({"prid": m.group(1), "title": " ".join(a.text().split()),
                    "published_at": parse_loose(date_txt)})
    return out


def parse_release(html: str) -> dict:
    tree = LexborHTMLParser(html)
    ministry = tree.css_first("div.MinistryNameSubhead")
    dt = tree.css_first("div.ReleaseDateSubHeaddateTime")
    date_txt = " ".join(dt.text().split()) if dt else ""
    m = re.search(r"(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})", date_txt)
    container = tree.css_first("div.innner-page-main-about-us-content-right-part")
    title = ""
    body = ""
    if container is not None:
        for bad in container.css("script, style"):
            bad.decompose()
        h = container.css_first("h2") or container.css_first("h1")
        paras = [" ".join(p.text().split()) for p in container.css("p")]
        paras = [p for p in paras if p]
        body = "\n".join(paras) if paras else " ".join(container.text().split())
        if h is not None:
            title = " ".join(h.text().split())
    if not title:
        t = tree.css_first("title")
        title = " ".join(t.text().split()) if t else ""
    return {"ministry": " ".join(ministry.text().split()) if ministry else None,
            "published_at": parse_loose(m.group(1)) if m else None,
            "posted": date_txt, "title": title, "body": body}


class Pib:
    name = SOURCE
    label = "PIB press releases (Advanced Search)"

    def crawl(self, ctx: CrawlContext) -> SourceResult:
        counts = {"searches": 0, "results": 0, "releases_fetched": 0, "new_docs": 0}
        queries = sorted({q for p in ctx.projects for q in p.queries.get("pib", [])})
        hits: dict[str, dict] = {}
        try:
            with PoliteClient(SOURCE, ctx.run_id, engine=ctx.engine) as client:
                for q in queries:
                    form = client.get(SEARCH)
                    fields = form_fields(form.text)
                    fields["ctl00$ContentPlaceHolder1$txtSearchtext"] = q
                    fields["ctl00$ContentPlaceHolder1$ddlModulesearch"] = "0"
                    fields["ctl00$ContentPlaceHolder1$ddlMinistrySearch"] = "0"
                    fields["ctl00$ContentPlaceHolder1$ddlStartDate1"] = "1"
                    fields["ctl00$ContentPlaceHolder1$ddlStartMonth1"] = "1"
                    fields["ctl00$ContentPlaceHolder1$ddlStartYear1"] = "2017"
                    fields["ctl00$ContentPlaceHolder1$btnSearchAdvance"] = "Search"
                    res = client.post(SEARCH, data=fields)
                    counts["searches"] += 1
                    found = parse_search_results(res.text)
                    ctx.log(f"[pib] '{q}': {len(found)} results")
                    for r in found:
                        hits.setdefault(r["prid"], {**r, "queries": []})["queries"].append(q)
                counts["results"] = len(hits)
                for prid, r in sorted(hits.items()):
                    if already_have(ctx, SOURCE, prid) and not ctx.options.get("refetch"):
                        continue
                    f = client.get(RELEASE.format(prid=prid))
                    counts["releases_fetched"] += 1
                    rel = parse_release(f.text)
                    _, state = store_document(
                        ctx, source=SOURCE, kind="press_release", key=prid, url=RELEASE.format(prid=prid),
                        title=rel["title"] or r["title"], published_at=rel["published_at"] or r["published_at"],
                        body=rel["body"], meta={"prid": prid, "ministry": rel["ministry"], "posted": rel["posted"],
                                                "queries": r["queries"]}, fetch_id=f.id)
                    counts["new_docs"] += state == "new"
        except RobotsDisallowed as exc:
            return SourceResult("blocked", str(exc), counts, reason=ROBOTS)
        except Blocked as exc:
            return SourceResult("blocked", str(exc), counts, reason=BLOCKED)
        except FetchError as exc:
            return SourceResult("partial" if counts["searches"] else "unreachable", str(exc), counts,
                                reason=None if counts["searches"] else UNREACHABLE)
        return SourceResult("works", f"{len(queries)} keyword searches (titles only, 2017→today); "
                                     f"{counts['results']} releases matched, {counts['releases_fetched']} fetched", counts)
