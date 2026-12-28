"""tracker reports pull: copy new "Tell us" reports from Cloudflare D1 to data/reports/<date>.json.

The citizen site's POST /api/tellus (app/functions/api/tellus.js) stores reports in the D1 database
kaam-chalu-hai-reports (Araval Cloudflare account). This reads the rows after the last one pulled (by the internal
`seq` column; report ids are random) through `wrangler d1 execute --remote --json`, and appends them to
data/reports/<today>.json as an array of the contract objects plus id and received_at (the format
`tracker reports import` reads; a same-day re-pull merges into that file, deduplicated by id). The last seq is kept
in data/reports-pull-state.json, outside data/reports/ so a *.json glob there sees only report files.
It also deletes the rate-limit counter rows of past minutes (rate_hits), so none outlives a daily run.

wrangler runs against the Araval account only: with the D1 token in ~/.config/araval-cf/d1-reports.token when that
file exists (an API token limited to D1 on that account, mode 600; the daily run on the server uses it, because an
OAuth login shared between two machines breaks when either refreshes it), else with the Araval OAuth login
(XDG_CONFIG_HOME=~/.config/araval-cf). Never the default wrangler login, and never a CLOUDFLARE_API_TOKEN, API key or
e-mail from the environment.
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import time
from datetime import date, datetime, timezone
from pathlib import Path

import typer

from .config import DATA_DIR, REPO_ROOT

DB_NAME = "kaam-chalu-hai-reports"
ACCOUNT_ID = "f9fcd80ec9fe59254877a684452eb5ee"
WRANGLER = os.environ.get("TRACKER_WRANGLER", "wrangler@4.168.0")
APP_DIR = REPO_ROOT / "app"  # holds wrangler.toml (the REPORTS binding)
OUT_DIR = DATA_DIR / "reports"
STATE_FILE = DATA_DIR / "reports-pull-state.json"
# an API token limited to D1 on the Araval account (Cloudflare dashboard, 20-Dec-2026), mode 600; absent: OAuth login
TOKEN_FILE = Path(os.environ.get("TRACKER_D1_TOKEN_FILE") or Path.home() / ".config" / "araval-cf" / "d1-reports.token")
FIELDS = ("id", "received_at", "page_id", "page_url", "kind", "since", "link", "text", "data_date")


def _npx() -> str:
    found = shutil.which("npx")
    if found:
        return found
    # systemd's PATH has no nvm node
    cands = sorted(glob.glob(str(Path.home() / ".nvm/versions/node/*/bin/npx")),
                   key=lambda p: [int(x) for x in Path(p).parent.parent.name.lstrip("v").split(".") if x.isdigit()])
    if not cands:
        raise RuntimeError("npx not found (no node on PATH or in ~/.nvm)")
    return cands[-1]


def _token(path: Path | None = None) -> str | None:
    """The D1 token from TOKEN_FILE, or None when there is no such file (then wrangler uses the OAuth login)."""
    path = path or TOKEN_FILE
    try:
        if path.stat().st_mode & 0o077:
            raise RuntimeError(f"{path} is readable by others: chmod 600 it")
        token = path.read_text().strip()
    except FileNotFoundError:
        return None
    if not token:
        raise RuntimeError(f"{path} is empty")
    return token


def _d1_env(token: str | None) -> dict[str, str]:
    """wrangler's environment: the Araval account, with the D1 token when there is one, else the Araval login."""
    env = {k: v for k, v in os.environ.items() if k not in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_API_KEY", "CLOUDFLARE_EMAIL")}
    env["XDG_CONFIG_HOME"] = str(Path.home() / ".config" / "araval-cf")
    env["CLOUDFLARE_ACCOUNT_ID"] = ACCOUNT_ID
    if token:
        env["CLOUDFLARE_API_TOKEN"] = token
    return env


def _d1(sql: str) -> list[dict]:
    """Run one statement on the remote D1 database; return its result rows."""
    env = _d1_env(_token())
    npx = _npx()
    env["PATH"] = str(Path(npx).parent) + os.pathsep + env.get("PATH", "")
    proc = subprocess.run(
        [npx, "--yes", WRANGLER, "d1", "execute", DB_NAME, "--remote", "--json", "--command", sql],
        cwd=APP_DIR, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300,
    )
    out = proc.stdout
    start = out.find("[")
    if proc.returncode != 0 or start < 0:
        tail = (proc.stderr or out).strip().splitlines()[-5:]
        raise RuntimeError(f"wrangler d1 execute failed (exit {proc.returncode}): " + " | ".join(tail))
    data = json.loads(out[start:])
    if not data or not data[0].get("success", False):
        raise RuntimeError(f"D1 query failed: {str(data)[:300]}")
    return data[0].get("results") or []


def _load_state(path: Path) -> int:
    try:
        return int(json.loads(path.read_text())["last_seq"])
    except (FileNotFoundError, KeyError, ValueError, TypeError):
        return 0


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def pull(
    out: Path = typer.Option(OUT_DIR, "--out", help="Directory for <date>.json (default data/reports)."),
    state: Path = typer.Option(STATE_FILE, "--state", help="File that remembers the last pulled row."),
    batch: int = typer.Option(500, help="Rows per D1 query."),
    purge: bool = typer.Option(True, help="Also delete expired rate-limit counter rows in D1."),
) -> None:
    """Pull new "Tell us" reports from Cloudflare D1 into data/reports/<date>.json."""
    last = _load_state(state)
    rows: list[dict] = []
    try:
        while True:
            got = _d1(f"SELECT seq, {', '.join(FIELDS)} FROM reports WHERE seq > {int(last)} "
                      f"ORDER BY seq LIMIT {int(batch)}")
            rows.extend(got)
            if got:
                last = max(int(r["seq"]) for r in got)
            if len(got) < batch:
                break
        if purge:
            _d1(f"DELETE FROM rate_hits WHERE t < {int(time.time()) - 120}")
    except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError) as e:
        typer.echo(f"reports pull: {e}", err=True)
        raise typer.Exit(1)

    target = out / f"{date.today().isoformat()}.json"
    if rows:
        existing = json.loads(target.read_text(encoding="utf-8")) if target.exists() else []
        seen = {r.get("id") for r in existing}
        new = [{k: r.get(k) for k in FIELDS} for r in rows if r.get("id") not in seen]
        _write_json(target, existing + new)
        typer.echo(f"reports pull: {len(new)} new report(s) -> {target}")
    else:
        typer.echo("reports pull: no new reports")
    _write_json(state, {"last_seq": last, "pulled_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
