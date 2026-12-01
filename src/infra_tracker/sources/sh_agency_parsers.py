"""Agency page readers for the state & city roads layers, one per `crawler` name in config [[page]].

Each reader fetches its page (and, for HSRDC, the PDF the page links), parses it with sh_parse and returns
{rows, text, title, url, report_date, kind, skipped_land}: `rows` are the parsed records (each with the table row it was
read from as `quote`), `text` is the only thing stored (those rows, land columns / land tables removed). Raw pages are
never written to disk.
"""

from __future__ import annotations

import re
from datetime import date

from ..http import FetchError
from . import sh_common as hc
from . import sh_parse as sp


def _get(client, url: str):
    if hc.is_land_material(url):
        raise FetchError(f"land material, not fetched: {url}")
    f = client.get(url)
    if hc.is_challenge(f.text):
        from ..http import Blocked
        raise Blocked(f"bot challenge at {url}")
    return f


def _title(html: str, default: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", html or "", re.S | re.I)
    return " ".join((m.group(1) if m else default).split())[:200]


def kship_present(client, url, pg, log=print) -> dict:
    f = _get(client, url)
    rows = sp.kship_tables(f.text)
    text = "\n".join(q for r in rows for q in [r["quote"], *r.get("quotes", [])])
    return {"rows": rows, "text": text, "title": _title(f.text, "KSHIP works"), "url": str(f.url), "kind": "agency_table",
            "report_date": _exp_date(rows)}


def kship_past(client, url, pg, log=print) -> dict:
    res = kship_present(client, url, pg, log)
    for r in res["rows"]:
        r["past"] = True
    return res


def kship_future(client, url, pg, log=print) -> dict:
    f = _get(client, url)
    rows = sp.kship_corridors(f.text)
    return {"rows": rows, "text": "\n".join(r["quote"] for r in rows), "title": _title(f.text, "KSHIP-III corridors"),
            "url": str(f.url), "kind": "agency_list"}


def _exp_date(rows: list[dict]) -> str | None:
    ds = sorted({r.get("expenditure_as_of") for r in rows if r.get("expenditure_as_of")})
    return ds[-1] if ds else None


def hsrdc_works(client, url, pg, log=print) -> dict | None:
    """HSRDC's Projects page links the current 'All Works' PDF (HSRDC-All-Works-<dd-mm-yyyy>.pdf)."""
    from .sh_crawl import PDF_MAX_BYTES, find_link, pdf_tables
    f = _get(client, url)
    link = find_link(f.text, str(f.url), r"All-?Works.*\.pdf$")
    if not link:
        log(f"[sh/agency] {url}: no 'All Works' PDF link")
        return None
    pf = _get(client, link)
    if len(pf.content) > PDF_MAX_BYTES or not pf.content.startswith(b"%PDF"):
        raise FetchError(f"{link}: not a PDF / too large")
    tables = pdf_tables(pf.content)
    rows = sp.hsrdc_rows(tables)
    head = "| Annex | Sr. No. | Division | Constituency | Name of Work | Type | Length (km) | AA (crore) | Agreement (crore) | AA date | Start | Completion | Remarks |"
    return {"rows": rows, "text": "\n".join([head] + [r["quote"] for r in rows]), "title": "HSRDC All Works details",
            "url": link, "kind": "agency_pdf_rows", "report_date": sp.hsrdc_report_date(link)}


def jhrcd_major(client, url, pg, log=print) -> dict:
    f = _get(client, url)
    rows = sp.jhrcd_major(f.text)
    return {"rows": rows, "text": "\n".join(r["quote"] for r in rows), "title": _title(f.text, "Major Road Projects"),
            "url": str(f.url), "kind": "agency_table", "report_date": None,
            "meta": {"read_on": date.today().isoformat()}}


def jhrcd_sh_list(client, url, pg, log=print) -> dict:
    f = _get(client, url)
    rows = sp.jhrcd_sh_list(f.text)
    return {"rows": rows, "text": "\n".join(r["quote"] for r in rows), "title": _title(f.text, "State Highways"),
            "url": str(f.url), "kind": "agency_list"}


PARSERS = {"kship_present": kship_present, "kship_past": kship_past, "kship_future": kship_future,
           "hsrdc_works": hsrdc_works, "jhrcd_major": jhrcd_major, "jhrcd_sh_list": jhrcd_sh_list}


# ---------------------------------------------------------------------------
# city agencies
# ---------------------------------------------------------------------------

RBDCK_LISTING = "https://web.rbdck.com/index.php/projectslisting?category={cat}&stage={stage}"
RBDCK_DETAIL = "https://web.rbdck.com/index.php/project-description?project_id={id}"


def rbdck(client, url, pg, log=print) -> dict:
    """RBDCK: the category listings (1 ROB, 2 river bridge, 3 flyover, 4 roads; 5 = buildings, never read; the
    land-acquisition stage listing is never read) and each listed project's detail page (sanctions, district, LAC,
    completion date, category, length, lanes)."""
    projects: dict[int, dict] = {}
    for cat in (1, 2, 3, 4):
        for stage in ("ongoing", "completed"):
            f = _get(client, RBDCK_LISTING.format(cat=cat, stage=stage))
            for r in sp.rbdck_listing(f.text):
                rec = projects.setdefault(r["id"], {**r, "category": sp.RBDCK_CATEGORY[cat], "stage": stage})
                rec.setdefault("quotes", []).append(r["quote"])
    lines = []
    for pid, r in sorted(projects.items()):
        try:
            f = _get(client, RBDCK_DETAIL.format(id=pid))
        except FetchError as exc:
            log(f"[sh/agency] rbdck {pid}: {str(exc)[:100]}")
            continue
        det = sp.rbdck_detail(f.text)
        r["detail"] = {k: v for k, v in det.items() if k != "text"}
        r["detail_url"] = RBDCK_DETAIL.format(id=pid)
        r["detail_text"] = det["text"]
        lines += [f"## {r['name']} (project {pid})", *r["quotes"], det["text"]]
    rows = list(projects.values())
    return {"rows": rows, "text": "\n".join(lines), "title": "RBDCK projects", "url": url, "kind": "agency_table",
            "meta": {"read_on": date.today().isoformat()}}


def hmda(client, url, pg, log=print) -> dict:
    rows = []
    for path, kind in (("flyovers/", "flyover"), ("bridges/", "bridge")):
        u = url.rstrip("/") + "/" + path
        f = _get(client, u)
        for r in sp.hmda_table(f.text, kind):
            r["url"] = u
            rows.append(r)
    return {"rows": rows, "text": "\n".join(r["quote"] for r in rows), "title": "HMDA flyovers and bridges", "url": url,
            "kind": "agency_table"}


def smc_bridges(client, url, pg, log=print) -> dict:
    """Surat Bridge Cell: the work-in-progress page and the one-PDF-per-bridge files it links (technical drawings,
    <n>T.pdf, skipped)."""
    from .sh_crawl import PDF_MAX_BYTES
    import io
    import re as _re
    from urllib.parse import urljoin
    from pypdf import PdfReader
    f = _get(client, url)
    links = []
    for m in _re.finditer(r"""href\s*=\s*["']([^"']*BridgeCell/[^"']*?/(\d+)\.pdf)["']""", f.text, _re.I):
        u = urljoin(str(f.url), m.group(1))
        if u not in links:
            links.append(u)
    rows, lines = [], []
    for u in links[:60]:
        try:
            pf = _get(client, u)
        except FetchError as exc:
            log(f"[sh/agency] smc {u}: {str(exc)[:100]}")
            continue
        if len(pf.content) > PDF_MAX_BYTES or not pf.content.startswith(b"%PDF"):
            continue
        text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(pf.content)).pages[:3])
        text, _ = hc.redact(text)
        b = sp.smc_bridge(text)
        if not b:
            continue
        b["url"] = u
        b["wip"] = True
        rows.append(b)
        lines += [f"## {u}", b["text"]]
    return {"rows": rows, "text": "\n".join(lines), "title": "SMC Bridge Cell: work in progress", "url": url,
            "kind": "agency_pdf_rows"}


def pmrda(client, url, pg, log=print) -> dict:
    rows, lines = [], []
    for path in pg.get("paths") or []:
        u = url.rstrip("/") + "/" + path.lstrip("/")
        if hc.is_land_material(u):
            continue
        try:
            f = _get(client, u)
        except FetchError as exc:
            log(f"[sh/agency] pmrda {u}: {str(exc)[:100]}")
            continue
        for r in sp.pmrda_projects(f.text):
            r["url"] = u
            rows.append(r)
            lines.append(r["quote"])
    return {"rows": rows, "text": "\n".join(lines), "title": "PMRDA projects", "url": url, "kind": "agency_table"}


PARSERS.update({"rbdck": rbdck, "hmda": hmda, "smc_bridges": smc_bridges, "pmrda": pmrda})
