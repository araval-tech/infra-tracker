"""Polite HTTP client: per-host rate limit, retries with backoff, robots.txt, raw store.

One identity everywhere: User-Agent `infra-tracker/0.1`, no Referer. Callers cannot override
either header. A site that refuses us (401/403/451) raises `Blocked`: the source is recorded as
blocked and the request is not retried with other headers.

Every response body is written to data/raw/<source>/<yyyy-mm-dd>/<sha256>.<ext>
(deduplicated by content hash) with a metadata row in `fetches`.
"""

from __future__ import annotations

import hashlib
import mimetypes
import time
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
        self.client = httpx.Client(
            headers={"User-Agent": self.user_agent, "Accept-Language": "en-IN,en;q=0.8"},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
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
                    rp.parse(r.text.splitlines())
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
