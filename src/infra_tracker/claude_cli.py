"""Headless Claude Code (`claude -p`) as the language model of the daily steps, in place of the paid Anthropic API.

The owner's rule (06-Dec-2026): language-model work is done by Claude Code under the machine's Claude subscription
login, never by paid model API calls, until the owner asks for the API. One setting chooses the backend of every
model call made through `llm.LLM` (the awards' filings, `tracker enrich`, `tracker link --llm`, the rail and metro
passes) and of the readable tender titles (`tender_titles.rewrite_pending`):

  TRACKER_LLM_BACKEND   unset or "claude-cli" (the default): `claude -p` through `ClaudeCLI` below.
                        "api": the paid Anthropic API with the key file (llm.py). Set it only when the owner has
                        asked for the API; any other value is the default.

One call (`ClaudeCLI.ask`) is one fresh `claude -p` run: no tools, the user's customisations off (`--safe-mode`), no
session kept, the step's own system prompt, structured JSON out (`--json-schema`), low effort, a few turns at most
(a structured answer takes two) and a time limit, in an empty temporary directory (no project files, no CLAUDE.md).
The API-key and cloud-provider variables are taken out of its environment, and `from_env` refuses to run unless
Claude Code is logged in with a Claude subscription, so a key left in the environment can never turn it into a paid
call. `ask` never raises: an error comes back in `Result.error`, and `Result.limit` says it was a usage limit, a rate
limit or a login problem (the caller stops asking for the rest of the run).

Models: the steps name API models (Haiku for English tender titles, Sonnet for Hindi ones and for the extraction of
events, costs and awards); `cli_model` passes the matching Claude Code alias (haiku / sonnet / opus), so each step
keeps its model. Callers bound their calls (a call cap per run, `PARALLEL` at a time, `STEP_MINUTES` per step).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

BACKEND_ENV = "TRACKER_LLM_BACKEND"
CALL_TIMEOUT_S = 300  # one `claude -p` run
MAX_TURNS = 3  # a structured answer takes two (the answer, then its JSON); one more for a retry
EFFORT = "low"  # as the API path (output_config.effort)
PARALLEL = 3  # runs at a time in one step
STEP_MINUTES = 20.0  # no new run starts after this in one step

# variables that would make Claude Code use an API key or a cloud provider (billed per call), or tie the child to a
# Claude Code session that started it
_DROP_ENV = re.compile(r"^(?:ANTHROPIC_|CLAUDE_CODE_USE_|AWS_BEARER_TOKEN_BEDROCK$|CLAUDE_CODE_OAUTH_TOKEN$|CLAUDECODE$"
                       r"|CLAUDE_CODE_(?:ENTRYPOINT|SESSION_|CHILD_|MESSAGING_|EXECPATH)|CLAUDE_PID$|CLAUDE_EFFORT$)")
_LIMIT = re.compile(r"usage limit|rate limit|limit reached|limit will reset|hit your (?:\w+ )?limit|weekly limit|"
                    r"out of (?:extra )?usage|not logged in|"
                    r"/login|invalid api key|authentication|oauth token", re.I)
_ALIAS = re.compile(r"^claude-(opus|sonnet|haiku|fable)-")


class Unavailable(Exception):
    """No model to ask: claude not found or not logged in with a subscription, or the paid API not enabled."""


def backend() -> str:
    """"api" only when TRACKER_LLM_BACKEND says so; otherwise "claude-cli"."""
    return "api" if (os.environ.get(BACKEND_ENV) or "").strip().lower() == "api" else "claude-cli"


def api_enabled() -> bool:
    return backend() == "api"


def require_api() -> None:
    """Raise Unavailable unless the paid API was explicitly enabled (TRACKER_LLM_BACKEND=api)."""
    if not api_enabled():
        raise Unavailable(f"the paid Anthropic API is off ({BACKEND_ENV} is not \"api\"; the owner must ask for it)")


def cli_model(model: str | None) -> str | None:
    """The Claude Code alias of an API model name (claude-sonnet-5-5 -> sonnet); other names as given."""
    if not model:
        return None
    m = _ALIAS.match(model)
    return m.group(1) if m else model


def claude_bin() -> str | None:
    home = Path.home() / ".local/bin/claude"
    return os.environ.get("CLAUDE_BIN") or shutil.which("claude") or (str(home) if home.exists() else None)


def clean_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not _DROP_ENV.match(k)}


def subscription_login(binary: str, run=subprocess.run) -> tuple[bool, str]:
    """Is Claude Code logged in with a Claude subscription (not an API key or a cloud provider)? -> (ok, why)."""
    try:
        p = run([binary, "auth", "status"], capture_output=True, text=True, timeout=60, env=clean_env())
        st = json.loads(p.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return False, f"claude auth status failed ({type(exc).__name__})"
    if not st.get("loggedIn"):
        return False, "Claude Code is not logged in"
    if st.get("authMethod") != "claude.ai" or st.get("apiProvider") not in (None, "firstParty"):
        return False, f"Claude Code is logged in by {st.get('authMethod')} / {st.get('apiProvider')}, not a Claude subscription"
    return True, "ok"


@dataclass
class Result:
    data: dict | None = None  # the structured answer
    text: str | None = None  # its JSON text
    exit_code: int | None = None
    seconds: float = 0.0
    model: str | None = None  # the model that answered (Claude Code's modelUsage)
    input_tokens: int = 0
    output_tokens: int = 0
    error: str | None = None
    limit: bool = False  # a usage / rate limit or a login problem: ask nothing more this run

    @property
    def ok(self) -> bool:
        return self.error is None and isinstance(self.data, dict)


class ClaudeCLI:
    """`claude -p` runs: `ask(system, user, schema, model=...)` -> Result. `run` replaces subprocess.run (tests)."""

    def __init__(self, binary: str = "claude", *, timeout: float = CALL_TIMEOUT_S, max_turns: int = MAX_TURNS,
                 effort: str = EFFORT, run=subprocess.run):
        self.binary = binary
        self.timeout = timeout
        self.max_turns = max_turns
        self.effort = effort
        self.run = run

    @classmethod
    def from_env(cls, **kw) -> "ClaudeCLI":
        """The machine's Claude Code, checked to be logged in with a subscription; raises Unavailable."""
        binary = claude_bin()
        if not binary:
            raise Unavailable("claude (Claude Code) not found")
        ok, why = subscription_login(binary, run=kw.get("run", subprocess.run))
        if not ok:
            raise Unavailable(why)
        return cls(binary, **kw)

    def command(self, system: str, schema: dict | None, model: str | None) -> list[str]:
        cmd = [self.binary, "-p", "--safe-mode", "--tools", "", "--no-session-persistence", "--output-format", "json",
               "--effort", self.effort, "--max-turns", str(self.max_turns), "--system-prompt", system]
        if model:
            cmd += ["--model", cli_model(model)]
        if schema is not None:
            cmd += ["--json-schema", json.dumps(schema, ensure_ascii=False)]
        return cmd

    def ask(self, system: str, user: str, schema: dict | None = None, *, model: str | None = None,
            timeout: float | None = None) -> Result:
        """One run: `user` on stdin. Never raises."""
        t0 = time.monotonic()
        res = Result()
        limit = timeout or self.timeout
        with tempfile.TemporaryDirectory(prefix="tracker-claude-") as cwd:
            try:
                p = self.run(self.command(system, schema, model), input=user, capture_output=True, text=True,
                             timeout=limit, cwd=cwd, env=clean_env())
            except subprocess.TimeoutExpired:
                res.error = f"claude -p timed out after {limit:.0f} s"
            except OSError as exc:
                res.error = f"claude -p could not start ({type(exc).__name__})"
        res.seconds = round(time.monotonic() - t0, 1)
        if res.error:
            return res
        res.exit_code = p.returncode
        try:
            d = json.loads(p.stdout or "")
        except ValueError:
            d = None
        if not isinstance(d, dict):
            d = {}
        usage = d.get("modelUsage") or {}
        if usage:
            res.model = next(iter(usage))
            res.input_tokens = sum(int(v.get("inputTokens") or 0) + int(v.get("cacheReadInputTokens") or 0)
                                   + int(v.get("cacheCreationInputTokens") or 0) for v in usage.values())
            res.output_tokens = sum(int(v.get("outputTokens") or 0) for v in usage.values())
        if p.returncode != 0 or d.get("is_error") or d.get("subtype") not in (None, "success"):
            what = str(d.get("result") or d.get("subtype") or (p.stderr or "").strip()[-300:] or f"exit {p.returncode}")
            res.error = f"claude -p exit {p.returncode}: {what[:300]}"
            res.limit = d.get("api_error_status") == 429 or bool(_LIMIT.search(f"{what} {p.stderr or ''}"))
            return res
        out = d.get("structured_output")
        if out is None and schema is None:
            res.text = str(d.get("result") or "")
            res.data = {"text": res.text}
            return res
        if out is None:
            try:
                out = json.loads(d.get("result") or "")
            except ValueError:
                res.error = "claude -p gave no JSON answer"
                return res
        if not isinstance(out, dict):
            res.error = "claude -p answer is not a JSON object"
            return res
        res.data = out
        res.text = json.dumps(out, ensure_ascii=False)
        return res
