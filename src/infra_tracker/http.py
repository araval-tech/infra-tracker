"""Polite HTTP client: per-host rate limit, retries with backoff, robots.txt, raw store.

One identity everywhere: User-Agent `infra-tracker/0.1`, no Referer. Callers cannot override
either header. A site that refuses us (401/403/451) raises `Blocked`: the source is recorded as
blocked and the request is not retried with other headers.

Every response body is written to data/raw/<source>/<yyyy-mm-dd>/<sha256>.<ext>
(deduplicated by content hash) with a metadata row in `fetches`.

TLS is always verified (certificate chain to a certifi root, host name). The hosts in config/tls/hosts.toml, each with
its reason and the day it was checked, are read through a transport mounted for that host alone (`ssl_context_for`):
a server without RFC 5746 secure renegotiation gets OP_LEGACY_SERVER_CONNECT, a site served under its hosting
platform's certificate must present exactly the configured name instead of its own (the chain verified as always), and
a server that offers only RSA key-exchange suites gets OpenSSL's DEFAULT cipher list in place of Python's narrower one
(TLS 1.2 or newer, chain and host name verified as always). A caller's own transport (tests, the sources that pin
intermediates) handles every host itself.
"""

from __future__ import annotations

import codecs
import hashlib
import mimetypes
import os
import ssl
import time
import tomllib
import urllib.robotparser
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select

from . import config, db


class RobotsDisallowed(Exception):
    pass


class FetchError(Exception):
    pass


class Blocked(FetchError):
    """The site refused us (HTTP 401/403/451). Recorded as blocked; never retried with other headers."""


BLOCKED_STATUSES = (401, 403, 451)
# Identity headers this client never lets a caller override (no browser user-agent, no borrowed Referer).
_FIXED_HEADERS = {"user-agent", "referer"}
TLS_DIR = config.REPO_ROOT / "config" / "tls"
TLS_HOSTS_FILE = Path(os.environ.get("TRACKER_TLS_HOSTS_FILE", TLS_DIR / "hosts.toml"))


def _host_key(netloc: str) -> str:
    """The throttle key of a host: lower case, the default https/http port dropped (msrdc.in redirects to
    msrdc.in:443, the same server)."""
    h = netloc.lower()
    return h[:-4] if h.endswith(":443") else h[:-3] if h.endswith(":80") else h


def robots_text(r: httpx.Response) -> str:
    """A robots.txt body as text, its byte-order mark honoured (msrdc.in serves UTF-16); otherwise httpx's decoding."""
    for bom, enc in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
        if r.content.startswith(bom):
            return r.content.decode(enc, errors="replace")
    return r.text


def cert_names(cert: dict) -> list[str]:
    """The DNS names of a verified peer certificate (getpeercert()), lower case."""
    return [v.lower() for k, v in (cert or {}).get("subjectAltName", ()) if k == "DNS"]


def check_cert_name(cert: dict, name: str) -> None:
    """Raise ssl.SSLCertVerificationError unless the certificate carries exactly `name` in its subjectAltName (no
    wildcard matching: the configured name must be printed in the certificate)."""
    if not cert or name.lower() not in cert_names(cert):
        raise ssl.SSLCertVerificationError(
            f"certificate names {cert_names(cert)} do not include the expected {name!r}")


def _named(base: type, name: str) -> type:
    """A subclass of ssl.SSLSocket / ssl.SSLObject that, once the handshake has verified the chain, requires the peer
    certificate to carry `name`."""
    def do_handshake(self, *a, **kw):
        base.do_handshake(self, *a, **kw)
        check_cert_name(self.getpeercert(), name)
    return type(f"Named{base.__name__}", (base,), {"do_handshake": do_handshake, "expected_cert_name": name})


# the only cipher lists a host entry may name: OpenSSL's own default (adds the RSA key-exchange AES-GCM suites some
# government servers still offer alone; nothing anonymous, null or export-grade, and certificates verified as always)
CIPHER_LISTS = ("DEFAULT",)


def tls_context(*, legacy: bool = False, cert_name: str | None = None, tls_dir: Path | None = None,
                cafile: str | None = None, ciphers: str | None = None) -> ssl.SSLContext:
    """certifi's roots (or `cafile`) plus the CA-published intermediates pinned in config/tls; an intermediate is never
    a trust anchor (partial chains refused). The chain is always verified (CERT_REQUIRED).
      legacy: also OP_LEGACY_SERVER_CONNECT (a server without RFC 5746 secure renegotiation is accepted).
      cert_name: the certificate must carry this name instead of the URL's host: OpenSSL's host check is replaced by
        an exact subjectAltName check run right after every handshake (_named); nothing else changes.
      ciphers: one of CIPHER_LISTS in place of Python's default list (ir.indianrailways.gov.in offers only
        AES128-GCM-SHA256 / RSA key exchange); TLS 1.2 stays the minimum.
    Without cert_name the host name is checked as always (check_hostname)."""
    import certifi

    ctx = ssl.create_default_context(cafile=cafile or certifi.where())
    for pem in sorted(Path(tls_dir or TLS_DIR).glob("*.pem")):
        ctx.load_verify_locations(cafile=str(pem))
    ctx.verify_flags &= ~ssl.VERIFY_X509_PARTIAL_CHAIN
    if ciphers:
        if ciphers not in CIPHER_LISTS:
            raise ValueError(f"cipher list {ciphers!r} is not one of {CIPHER_LISTS}")
        ctx.set_ciphers(ciphers)
        ctx.minimum_version = max(ctx.minimum_version, ssl.TLSVersion.TLSv1_2)
    if legacy:
        ctx.options |= ssl.OP_LEGACY_SERVER_CONNECT
    if cert_name:
        ctx.check_hostname = False  # replaced, not dropped: the named socket checks cert_name after the handshake
        ctx.sslsocket_class = _named(ssl.SSLSocket, cert_name)
        ctx.sslobject_class = _named(ssl.SSLObject, cert_name)
    named = getattr(ctx.sslsocket_class, "expected_cert_name", None) == cert_name and cert_name
    if ctx.verify_mode != ssl.CERT_REQUIRED or not (ctx.check_hostname or named):
        raise RuntimeError("TLS verification must stay on")
    return ctx


def tls_hosts(path: Path | None = None) -> dict[str, dict]:
    """{host: {legacy_renegotiation, cert_name, ciphers, reason, checked}} of config/tls/hosts.toml (lower case, no
    port); {} without the file. An entry needs a host, at least one exception, its reason and the day it was checked."""
    try:
        with open(path or TLS_HOSTS_FILE, "rb") as fh:
            raw = tomllib.load(fh)
    except OSError:
        return {}
    out = {}
    for h in raw.get("host", []):
        host = str(h.get("host") or "").strip().lower()
        legacy, name = bool(h.get("legacy_renegotiation")), (str(h.get("cert_name") or "").strip().lower() or None)
        ciphers = str(h.get("ciphers") or "").strip() or None
        if (not host or "/" in host or ":" in host or not (legacy or name or ciphers) or not h.get("reason")
                or not h.get("checked") or (name and ("*" in name or "/" in name))
                or (ciphers and ciphers not in CIPHER_LISTS)):
            raise ValueError(f"config/tls/hosts.toml: an entry needs host, legacy_renegotiation, cert_name and / or "
                             f"ciphers (one of {CIPHER_LISTS}), reason and checked: {h!r}")
        out[host] = {"legacy_renegotiation": legacy, "cert_name": name, "ciphers": ciphers, "reason": h["reason"],
                     "checked": str(h["checked"])}
    return out


def ssl_context_for(host: str, path: Path | None = None) -> ssl.SSLContext | None:
    """The TLS context of one host listed in config/tls/hosts.toml; None (httpx's default: certifi's roots, host name
    checked) for every other host."""
    h = tls_hosts(path).get(host.lower().split(":")[0])
    return tls_context(legacy=h["legacy_renegotiation"], cert_name=h["cert_name"], ciphers=h.get("ciphers")) if h else None


@dataclass
class Fetch:
    id: str
    url: str
    status: int
    content: bytes
    content_type: str
    sha256: str
    path: str | None
    headers: dict | None = None

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")


_EXT_BY_TYPE = {
    "text/html": "html",
    "application/json": "json",
    "application/xml": "xml",
    "text/xml": "xml",
    "application/rss+xml": "xml",
    "application/pdf": "pdf",
    "text/plain": "txt",
}


def _ext_for(content_type: str, url: str) -> str:
    base = (content_type or "").split(";")[0].strip().lower()
    if base in _EXT_BY_TYPE:
        return _EXT_BY_TYPE[base]
    guess = mimetypes.guess_extension(base) if base else None
    if guess:
        return guess.lstrip(".")
    suffix = Path(urlsplit(url).path).suffix.lstrip(".")
    return suffix or "bin"


class PoliteClient:
    """One client (and cookie jar) per source session."""

    def __init__(self, source: str, run_id: str | None = None, *, user_agent: str | None = None,
                 timeout: float = 45.0, max_retries: int = 3, respect_robots: bool = True,
                 store: bool = True, engine=None, sleep=time.sleep, transport=None, compress: bool = False):
        self.source = source
        self.run_id = run_id
        self.user_agent = user_agent or config.USER_AGENT
        self.max_retries = max_retries
        self.respect_robots = respect_robots
        self.store = store
        self.compress = compress  # gzip raw-store copies of every response (hash stays of the plain bytes)
        self.engine = engine or (db.get_engine() if store else None)
        self._sleep = sleep
        self._last: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        # the hosts in config/tls/hosts.toml get their own transport (ssl_context_for: chain always verified); a
        # caller's own transport (tests, the pinned-intermediate sources) serves every host itself
        mounts = None
        if transport is None:
            mounts = {f"https://{h}": httpx.HTTPTransport(verify=ssl_context_for(h), retries=0) for h in tls_hosts()}
            mounts = mounts or None
        self.client = httpx.Client(
            headers={"User-Agent": self.user_agent, "Accept-Language": "en-IN,en;q=0.8"},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
            mounts=mounts,
        )
        self.request_count = 0

    def close(self) -> None:
        self.client.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- politeness -----------------------------------------------------
    def _throttle(self, host: str) -> None:
        host = _host_key(host)
        interval = config.HOST_MIN_INTERVAL.get(host, config.DEFAULT_MIN_INTERVAL)
        last = self._last.get(host)
        if last is not None:
            wait = interval - (time.monotonic() - last)
            if wait > 0:
                self._sleep(wait)
        self._last[host] = time.monotonic()

    def robots_allows(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                self._throttle(parts.netloc)
                r = self.client.get(origin + "/robots.txt")
                if r.status_code == 200:
                    rp.parse(robots_text(r).splitlines())
                elif 400 <= r.status_code < 500:
                    rp.parse([])  # no robots.txt: everything allowed
                else:
                    rp.parse(["User-agent: *", "Disallow: /"])  # RFC 9309: 5xx = disallow
            except httpx.HTTPError:
                rp.parse([])  # unreachable robots: the real fetch will fail anyway
            self._robots[origin] = rp
        rp = self._robots[origin]
        return rp.can_fetch(self.user_agent, url) if rp else True

    # -- fetching -------------------------------------------------------
    def get(self, url: str, **kw) -> Fetch:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw) -> Fetch:
        return self.request("POST", url, **kw)

    def request(self, method: str, url: str, *, params=None, data=None, json=None, files=None,
                headers=None, ext: str | None = None, ok_statuses=(200,)) -> Fetch:
        if headers and _FIXED_HEADERS & {k.lower() for k in headers}:
            raise ValueError("PoliteClient sends its own User-Agent and no Referer; these headers cannot be overridden")
        if not self.robots_allows(url):
            raise RobotsDisallowed(f"robots.txt disallows {url}")
        host = urlsplit(url).netloc
        attempt = 0
        last_exc: Exception | None = None
        while attempt <= self.max_retries:
            self._throttle(host)
            try:
                resp = self.client.request(method, url, params=params, data=data, json=json, files=files,
                                           headers=headers)
                self.request_count += 1
            except httpx.HTTPError as exc:
                last_exc = exc
                self._record_error(method, url, str(exc))
                attempt += 1
                self._sleep(min(2 ** attempt, 30))
                continue
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                retry_after = resp.headers.get("retry-after")
                delay = float(retry_after) if retry_after and retry_after.isdigit() else 2 ** (attempt + 1)
                self._record(method, str(resp.url), resp)  # keep evidence of the failure
                attempt += 1
                self._sleep(min(delay, 60))
                continue
            fetch = self._record(method, str(resp.url), resp, ext=ext)
            if resp.status_code in BLOCKED_STATUSES:
                raise Blocked(f"HTTP {resp.status_code} for {url}")
            if resp.status_code not in ok_statuses:
                raise FetchError(f"HTTP {resp.status_code} for {url}")
            return fetch
        raise FetchError(f"giving up on {url}: {last_exc}")

    # -- raw store --------------------------------------------------------
    def _record(self, method: str, url: str, resp: httpx.Response, ext: str | None = None) -> Fetch:
        content = resp.content
        ctype = resp.headers.get("content-type", "")
        if self.store:
            return self.store_content(url, content, status=resp.status_code, content_type=ctype, method=method,
                                      ext=ext, headers=dict(resp.headers), compress=self.compress)
        return Fetch(uuid.uuid4().hex, url, resp.status_code, content, ctype, hashlib.sha256(content).hexdigest(),
                     None, dict(resp.headers))

    def store_content(self, url: str, content: bytes, *, status: int = 200, content_type: str = "",
                      method: str = "GET", ext: str | None = None, headers: dict | None = None,
                      compress: bool = False, engine=None) -> Fetch:
        """Write `content` to the raw store (deduplicated by its sha256) and record a `fetches` row.

        Used by `_record` for every stored response, and directly by sources that must clean a response before
        anything touches disk (e.g. the NHAI Data Lake, whose layers carry phone numbers that are never stored).
        With compress=True the blob is gzip-compressed on disk; the hash is always of the uncompressed bytes."""
        engine = engine or self.engine
        sha = hashlib.sha256(content).hexdigest()
        fid = uuid.uuid4().hex
        ext = ext or _ext_for(content_type, url)
        if compress:
            import gzip
            blob, ext = gzip.compress(content, mtime=0), ext + ".gz"
        else:
            blob = content
        path = self._store_blob(sha, blob, ext, engine=engine)
        with engine.begin() as conn:
            conn.execute(db.fetches.insert().values(
                id=fid, run_id=self.run_id, source=self.source, url=url, method=method,
                fetched_at=db.now_iso(), status=status, content_type=(content_type or "")[:120],
                bytes=len(content), sha256=sha, path=path, error=None,
            ))
        return Fetch(fid, url, status, content, content_type, sha, path, headers)

    def _record_error(self, method: str, url: str, error: str) -> None:
        if not self.store:
            return
        with self.engine.begin() as conn:
            conn.execute(db.fetches.insert().values(
                id=uuid.uuid4().hex, run_id=self.run_id, source=self.source, url=url, method=method,
                fetched_at=db.now_iso(), status=None, content_type=None, bytes=0, sha256=None,
                path=None, error=error[:2000],
            ))

    def _store_blob(self, sha: str, content: bytes, ext: str, engine=None) -> str:
        with (engine or self.engine).connect() as conn:
            row = conn.execute(
                select(db.fetches.c.path).where(db.fetches.c.sha256 == sha,
                                                db.fetches.c.source == self.source,
                                                db.fetches.c.path.is_not(None)).limit(1)
            ).first()
        if row and (config.REPO_ROOT / row.path).exists():
            return row.path  # identical content already stored: dedupe
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        absolute = config.RAW_DIR / self.source / day / f"{sha}.{ext}"
        absolute.parent.mkdir(parents=True, exist_ok=True)
        if not absolute.exists():
            absolute.write_bytes(content)
        try:
            return str(absolute.relative_to(config.REPO_ROOT))
        except ValueError:
            return str(absolute)
