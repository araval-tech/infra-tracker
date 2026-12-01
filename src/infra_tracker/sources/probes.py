"""Sources not implemented as scrapers: one reachability probe per run, outcome recorded.

eGazette (egazette.gov.in): the server sends an incomplete TLS chain (Let's Encrypt
  intermediate missing), so strict clients fail; search is an ASP.NET postback flow that
  was not mapped, and whether it is captcha-gated is unknown. Skipped for the MVP.
MoSPI PAIMANA (ipm.mospi.gov.in): TLS certificate expired (seen 2026-11-07). Unreachable
  without disabling certificate checks, which we do not do. www.mospi.gov.in is a React SPA
  whose bundle exposes no public flash-report endpoint (login/feedback APIs only).
BSE corporate announcements (api.bseindia.com, the API bseindia.com uses): redirects our
  client away from the API to the HTML site (or answers 403). Recorded as blocked and not
  retried with any other headers: a site that refuses us is left alone.
CAG (cag.gov.in): reachable, no captcha on the audit-report listing; report discovery +
  PDF parsing not implemented in the MVP.
"""

from __future__ import annotations

import ssl
from urllib.parse import urlsplit

import httpx

from .. import config
from .base import BLOCKED, NOT_BUILT, TLS, UNREACHABLE, CrawlContext, SourceResult


def probe(url: str, timeout: float = 20.0) -> tuple[str, str]:
    """One GET with our own User-Agent. Returns (kind, message); kind is ok | blocked | http | tls | connect |
    timeout | error. A refusal is reported as such, never retried with other headers."""
    try:
        r = httpx.get(url, headers={"User-Agent": config.USER_AGENT}, timeout=timeout, follow_redirects=True)
        if r.status_code in (401, 403, 451):
            return "blocked", f"HTTP {r.status_code}, {len(r.content)} bytes"
        return ("ok" if r.status_code < 400 else "http"), f"HTTP {r.status_code}, {len(r.content)} bytes"
    except httpx.ConnectError as exc:
        cause = exc.__cause__ or exc.__context__
        if isinstance(cause, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(exc):
            return "tls", f"TLS verification failed: {str(exc)[:160]}"
        return "connect", f"connect failed: {str(exc)[:160]}"
    except httpx.TimeoutException:
        return "timeout", f"timed out after {timeout:.0f}s"
    except httpx.HTTPError as exc:
        return "error", str(exc)[:160]


class EGazette:
    name = "egazette"
    label = "eGazette (NH Act 3A/3D land notifications)"

    def crawl(self, ctx: CrawlContext) -> SourceResult:
        kind, msg = probe("https://egazette.gov.in/")
        detail = (f"probe: {msg}. Skipped: incomplete TLS chain (missing Let's Encrypt intermediate) and the "
                  "search is an ASP.NET postback flow not yet mapped; captcha status unknown.")
        return SourceResult("skipped", detail, {"probe_ok": int(kind == "ok")}, reason=TLS if kind == "tls" else NOT_BUILT)


class Mospi:
    name = "mospi"
    label = "MoSPI PAIMANA / flash reports (ipm.mospi.gov.in, www.mospi.gov.in)"

    def crawl(self, ctx: CrawlContext) -> SourceResult:
        kind, msg = probe("https://ipm.mospi.gov.in/")
        kind2, msg2 = probe("https://www.mospi.gov.in/")
        status = "unreachable" if kind != "ok" and kind2 != "ok" else "skipped"
        reason = TLS if kind == "tls" else (UNREACHABLE if status == "unreachable" else NOT_BUILT)
        return SourceResult(status, f"ipm.mospi.gov.in: {msg}; www.mospi.gov.in: {msg2}. Monthly flash reports "
                                    "(original vs anticipated cost, central projects ≥ ₹150 cr) not located via a public "
                                    "endpoint; the seed project is not under implementation yet, so it would not appear.",
                            {"probe_ok": int(kind == "ok") + int(kind2 == "ok")}, reason=reason)


class Bse:
    name = "bse"
    label = "BSE corporate announcements (contractor LoA disclosures)"
    URL = ("https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w?pageno=1&strCat=-1"
           "&strPrevDate=20261101&strScrip=&strSearch=P&strToDate=20261107&strType=C&subcategory=-1")

    def crawl(self, ctx: CrawlContext) -> SourceResult:
        try:
            r = httpx.get(self.URL, headers={"User-Agent": config.USER_AGENT}, timeout=40, follow_redirects=False)
        except httpx.HTTPError as exc:
            return SourceResult("unreachable", f"probe failed: {str(exc)[:160]}", {"probe_ok": 0}, reason=UNREACHABLE)
        ctype = r.headers.get("content-type", "")
        if r.status_code == 200 and "json" in ctype:
            return SourceResult("skipped", "API answered with JSON; LoA parser not implemented.", {"probe_ok": 1},
                                reason=NOT_BUILT)
        where = r.headers.get("location", "")
        detail = (f"probe: HTTP {r.status_code} ({ctype or 'no content-type'})"
                  + (f", redirects to {urlsplit(where).netloc or where[:40]}" if where else "")
                  + ". The announcements API does not serve this client (it redirects to the HTML site or refuses). "
                    "Recorded as blocked; not retried with other headers.")
        return SourceResult("blocked", detail, {"probe_ok": 0}, reason=BLOCKED)


class Cag:
    name = "cag"
    label = "CAG audit reports (cag.gov.in)"

    def crawl(self, ctx: CrawlContext) -> SourceResult:
        kind, msg = probe("https://cag.gov.in/en/audit-report")
        reason = NOT_BUILT if kind == "ok" else (TLS if kind == "tls" else UNREACHABLE)
        return SourceResult("skipped" if kind == "ok" else "unreachable",
                            f"probe: {msg}. Listing reachable without captcha; report discovery and PDF parsing "
                            "(e.g. Bharatmala cost escalation) not implemented in the MVP.", {"probe_ok": int(kind == "ok")},
                            reason=reason)
