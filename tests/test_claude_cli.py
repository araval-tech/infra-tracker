"""Headless Claude Code as the model of the daily steps (claude_cli.py), with `claude -p` faked: the command, the
answer, errors and limits, the backend setting, and the three daily steps (filings, enrichment, readable titles)
through it: call caps, a few at a time, the time limit, the cache shared with the API path."""

import json
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from infra_tracker import claude_cli as CC
from infra_tracker import db, llm as L


def _answer(out, model="sonnet", inp=100, outp=20):
    return {"type": "result", "subtype": "success", "is_error": False, "num_turns": 2, "result": json.dumps(out),
            "structured_output": out,
            "modelUsage": {f"claude-{model}-5-5": {"inputTokens": inp, "outputTokens": outp,
                                                   "cacheReadInputTokens": 0, "cacheCreationInputTokens": 0}}}


class FakeClaude:
    """A stand-in for subprocess.run of `claude`: `answer(system, user, model)` -> a dict (the structured answer), or
    ("error", returncode, result text), or an exception to raise."""

    def __init__(self, answer, delay: float = 0.0):
        self.answer = answer
        self.delay = delay
        self.calls: list[dict] = []
        self.lock = threading.Lock()
        self.running = 0
        self.most_at_once = 0

    def __call__(self, cmd, input=None, capture_output=True, text=True, timeout=None, cwd=None, env=None):
        if cmd[1:3] == ["auth", "status"]:
            return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(
                {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"}))
        model = cmd[cmd.index("--model") + 1] if "--model" in cmd else "default"
        with self.lock:
            self.calls.append({"cmd": cmd, "input": input, "env": env, "cwd": cwd, "timeout": timeout, "model": model})
            self.running += 1
            self.most_at_once = max(self.most_at_once, self.running)
        try:
            if self.delay:
                time.sleep(self.delay)
            out = self.answer(cmd[cmd.index("--system-prompt") + 1], input, model)
        finally:
            with self.lock:
                self.running -= 1
        if isinstance(out, BaseException):
            raise out
        if isinstance(out, tuple):
            _, rc, msg = out
            return SimpleNamespace(returncode=rc, stderr="", stdout=json.dumps(
                {"type": "result", "subtype": "success", "is_error": True, "result": msg}))
        return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(_answer(out, model)))


def _cli(answer, **kw) -> tuple[CC.ClaudeCLI, FakeClaude]:
    fake = FakeClaude(answer, delay=kw.pop("delay", 0.0))
    return CC.ClaudeCLI("claude", run=fake, **kw), fake


# ---------------------------------------------------------------------------------------------- the adapter
def test_command_no_tools_json_schema_model_alias_and_clean_env(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-pass")
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    cli, fake = _cli(lambda s, u, m: {"answer": "ok"})
    res = cli.ask("SYSTEM", "the user text", {"type": "object"}, model="claude-sonnet-5-5")
    assert res.ok and res.data == {"answer": "ok"} and res.exit_code == 0 and res.model == "claude-sonnet-5-5"
    assert (res.input_tokens, res.output_tokens) == (100, 20)
    c = fake.calls[0]
    cmd = c["cmd"]
    assert cmd[:2] == ["claude", "-p"] and "--safe-mode" in cmd and "--no-session-persistence" in cmd
    assert cmd[cmd.index("--tools") + 1] == "" and cmd[cmd.index("--output-format") + 1] == "json"
    assert cmd[cmd.index("--model") + 1] == "sonnet" and cmd[cmd.index("--effort") + 1] == "low"
    assert cmd[cmd.index("--max-turns") + 1] == "3" and cmd[cmd.index("--system-prompt") + 1] == "SYSTEM"
    assert json.loads(cmd[cmd.index("--json-schema") + 1]) == {"type": "object"}
    assert c["input"] == "the user text" and c["timeout"] == CC.CALL_TIMEOUT_S
    assert not {"ANTHROPIC_API_KEY", "CLAUDECODE", "CLAUDE_CODE_USE_BEDROCK"} & set(c["env"])
    assert c["cwd"] and "tracker-claude-" in c["cwd"]  # an empty temporary directory, not the checkout


def test_model_aliases():
    assert [CC.cli_model(m) for m in ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "sonnet", None)] == \
        ["haiku", "sonnet", "opus", "sonnet", None]


@pytest.mark.parametrize("out,limit", [
    (("error", 1, "Claude AI usage limit reached|1765000000"), True),
    (("error", 1, "Invalid API key · Please run /login"), True),
    (("error", 1, "Overloaded"), False),
])
def test_errors_and_limits(out, limit):
    cli, _ = _cli(lambda s, u, m: out)
    res = cli.ask("s", "u", {"type": "object"}, model="haiku")
    assert not res.ok and res.error.startswith("claude -p exit 1") and res.limit is limit


def test_timeout_missing_binary_and_no_json_never_raise():
    cli, _ = _cli(lambda s, u, m: subprocess.TimeoutExpired("claude", 1))
    res = cli.ask("s", "u", {"type": "object"})
    assert not res.ok and "timed out" in res.error and not res.limit
    cli, _ = _cli(lambda s, u, m: FileNotFoundError("claude"))
    assert "could not start" in cli.ask("s", "u").error

    def garbage(cmd, **kw):
        return SimpleNamespace(returncode=0, stderr="", stdout="not json")
    res = CC.ClaudeCLI("claude", run=garbage).ask("s", "u", {"type": "object"})
    assert not res.ok and res.error


def test_backend_setting_and_the_paid_api_gate(monkeypatch):
    assert CC.backend() == "claude-cli" and not CC.api_enabled()
    with pytest.raises(CC.Unavailable):
        CC.require_api()
    from infra_tracker import tender_titles as tt
    with pytest.raises(L.LLMUnavailable):  # the API client is never built while the API is off
        tt.client_from_env()
    monkeypatch.setenv("TRACKER_LLM_BACKEND", "something")
    assert CC.backend() == "claude-cli"
    monkeypatch.setenv("TRACKER_LLM_BACKEND", "api")
    assert CC.backend() == "api"
    CC.require_api()


def test_from_env_needs_claude_logged_in_with_a_subscription(monkeypatch, engine):
    with pytest.raises(L.LLMUnavailable):  # conftest: CLAUDE_BIN points at a missing file
        L.LLM.from_env(engine=engine)
    fake = FakeClaude(lambda s, u, m: {})
    monkeypatch.setattr(CC.subprocess, "run", fake)
    monkeypatch.setattr(CC, "claude_bin", lambda: "claude")
    l = L.LLM.from_env(max_calls=7, engine=engine)
    assert l.uses_cli and l.max_calls == 7

    def api_key_login(cmd, **kw):
        return SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({"loggedIn": True, "authMethod": "apiKey"}))
    monkeypatch.setattr(CC.subprocess, "run", api_key_login)
    with pytest.raises(L.LLMUnavailable, match="not a Claude subscription"):
        L.LLM.from_env(engine=engine)


# ---------------------------------------------------------------------------------------------- llm.LLM via Claude Code
def test_call_caches_under_the_api_key_and_reuses_api_answers(engine):
    cli, fake = _cli(lambda s, u, m: {"relevant": True, "reason": "about the road"})
    l = L.LLM(cli, engine=engine, max_calls=5, log=lambda *_: None)
    a = l.call("news_triage", "claude-haiku-5-5", "sys", "user", L.TRIAGE_SCHEMA, 2048)
    b = l.call("news_triage", "claude-haiku-5-5", "sys", "user", L.TRIAGE_SCHEMA, 2048)
    assert a == b == {"relevant": True, "reason": "about the road"}
    assert len(fake.calls) == 1 and fake.calls[0]["model"] == "haiku" and l.tally.cache_hits == 1
    assert l.tally.cost() == 0 and "Claude Code runs" in l.tally_line()
    with engine.connect() as conn:
        row = conn.execute(select(db.llm_cache)).first()
    assert row.key == L.LLM.key("news_triage", "claude-haiku-5-5", "sys", "user") and row.model == "claude-code/haiku"
    with engine.begin() as conn:  # an answer the API path cached earlier is used as is
        db.upsert(conn, db.llm_cache, {"key": L.LLM.key("x", "claude-sonnet-5-5", "s", "u"), "purpose": "x",
                                       "model": "claude-sonnet-5-5", "response": json.dumps({"ok": 1})}, ["key"])
    assert l.call("x", "claude-sonnet-5-5", "s", "u", {}, 100) == {"ok": 1} and len(fake.calls) == 1


def test_prefetch_runs_a_few_at_a_time_within_the_cap(engine):
    cli, fake = _cli(lambda s, u, m: {"n": int(u)}, delay=0.05)
    l = L.LLM(cli, engine=engine, max_calls=6, log=lambda *_: None)
    reqs = [("p", "claude-sonnet-5-5", "s", str(i), {}, 100) for i in range(10)]
    st = l.prefetch(reqs, parallel=3, minutes=5)
    assert (st["asked"], st["answered"], st["not_asked"], st["stopped"]) == (6, 6, 4, "call cap")
    assert fake.most_at_once == 3 and l.cache_only
    got = [l.call(*r) for r in reqs]
    assert got[:6] == [{"n": i} for i in range(6)] and got[6:] == [None] * 4
    assert l.tally.total_calls == 6 and l.tally.cache_hits == 0 and l.tally.skipped == 4 and len(fake.calls) == 6


def test_prefetch_stops_at_a_usage_limit_and_at_the_time_limit(engine):
    cli, fake = _cli(lambda s, u, m: ("error", 1, "Claude AI usage limit reached"))
    l = L.LLM(cli, engine=engine, max_calls=50, log=lambda *_: None)
    st = l.prefetch([("p", "claude-sonnet-5-5", "s", str(i), {}, 100) for i in range(10)], parallel=1)
    assert st["asked"] == 1 and st["not_asked"] == 9 and "usage limit" in l.halt_reason
    cli, fake = _cli(lambda s, u, m: {"n": 1})
    l = L.LLM(cli, engine=engine, max_calls=50, log=lambda *_: None)
    st = l.prefetch([("q", "claude-sonnet-5-5", "s", str(i), {}, 100) for i in range(5)], minutes=0)
    assert st["asked"] == 0 and st["not_asked"] == 5 and st["stopped"].startswith("time limit") and not fake.calls


# ---------------------------------------------------------------------------------------------- the three daily steps
def test_enrich_llm_through_claude_code(engine):
    from infra_tracker import enrich_extract as X, enrich_store as es
    from test_enrich import _setup, _store
    _setup(engine)
    dids = [_store(engine, "pib", f"k{i}", f"Expressway news {i}", "The Ahmedabad-Dholera Expressway was opened for "
                   f"public use on a testing basis on 2{i} February 2026.", f"2026-02-2{i}") for i in range(3)]
    with engine.begin() as conn:  # the documents are LLM candidates (linked, no dated rule event)
        for did in dids:
            conn.execute(es.enrich_doc_links.insert().values(
                id=f"corridor-ahmedabad-dholera#{did}", entity_id="corridor-ahmedabad-dholera", entity_kind="corridor",
                doc_id=did, score=0.85, status="accepted", matched_by="rule"))
        conn.execute(es.enrich_events.delete())

    def answer(system, user, model):
        day = user.split("testing basis on ")[1][:2]
        return {"about": ["corridor-ahmedabad-dholera"], "costs": [], "events": [
            {"entity": "corridor-ahmedabad-dholera", "event_type": "opened_trial", "date": f"2026-02-{day}",
             "date_kind": "actual", "section": "", "quote": f"opened for public use on a testing basis on {day} February 2026"}]}
    cli, fake = _cli(answer)
    l = L.LLM(cli, engine=engine, max_calls=2, log=lambda *_: None)
    out = X.enrich_llm(engine, llm=l, log=lambda *_: None)
    assert out["calls"] == 2 and out["llm_pending_docs"] == 1 and out["stopped_at_budget"] == 1
    assert out["backend"] == "claude-cli" and out["cost_usd"] == 0 and out["prefetch"]["answered"] == 2
    assert {c["model"] for c in fake.calls} == {"sonnet"}
    with engine.connect() as conn:
        evs = conn.execute(select(es.enrich_events).where(es.enrich_events.c.extractor == "llm")).mappings().all()
    assert len(evs) == 2 and all(e["quote_verified"] and e["date_basis"] == "stated" for e in evs)
    l2 = L.LLM(cli, engine=engine, max_calls=2, log=lambda *_: None)  # next day: the document left over
    out = X.enrich_llm(engine, llm=l2, log=lambda *_: None)
    assert out["calls"] == 1 and out["llm_pending_docs"] == 0 and len(fake.calls) == 3


def test_filings_extract_through_claude_code_with_a_call_cap(engine):
    from infra_tracker.sources import award_store as S, exchange_filings as F
    text = ("The Company has received Letter of Award from NHAI on February 26, 2026 for the project. "
            "HGINFRA Bid Project Cost 1582.11 (INR in Crore).")
    S.ensure_tables(engine)
    for i in range(2):
        did = S.doc_key(F.SOURCE, f"https://example.org/{i}.pdf")
        with engine.begin() as conn:
            conn.execute(S.award_documents.insert().values(id=did, source=F.SOURCE, url=f"https://example.org/{i}.pdf",
                                                           kind="filing", title="LoA", company="hgie",
                                                           doc_date="2026-02-27", listing_text="LoA",
                                                           text=text + " " * i, status="ok"))
    item = {"event_type": "award", "event_date": "2026-02-26", "date_quote": "on February 26, 2026", "agency": "NHAI",
            "project": "the project", "mode": "HAM", "value": 1582.11, "unit": "crore",
            "value_quote": "HGINFRA Bid Project Cost 1582.11", "value_basis": "bid_project_cost",
            "incl_gst": "not_stated", "balance_work": False, "duration_months": 0,
            "quote": "The Company has received Letter of Award from NHAI on February 26, 2026 for the project."}
    cli, fake = _cli(lambda s, u, m: {"items": [item]})
    ex = F.extract_all(engine, llm=L.LLM(cli, engine=engine, max_calls=1, log=lambda *_: None), log=lambda *_: None)
    assert ex["llm_read"] == 1 and ex["llm_deferred"] == 1 and ex["llm"]["calls"] == 1 and len(fake.calls) == 1
    assert ex["llm"]["backend"] == "claude-cli" and ex["llm"]["usd"] == 0
    ex = F.extract_all(engine, llm_calls=0, log=lambda *_: None)  # no runs: the cached answer is reused
    assert ex["llm_read"] == 1 and ex["llm"]["calls"] == 0 and ex["llm"]["cache_hits"] == 1


def test_titles_through_claude_code(engine):
    from infra_tracker import tender_titles as tt
    from test_tender_titles import CG, _seed
    titles = ["SR OF DAYALPUR TO MIRZAPUR ROAD", "Gram Kheri me Badi mata se Kalka mata tak CC road nirman karya", CG]
    _seed(engine, titles)

    def answer(system, user, model):
        ts = [line.split(". ", 1)[1] for line in user.splitlines()[1:]]
        return {"items": [{"id": i, "en": tt.clean_en(t), "hi": ""} for i, t in enumerate(ts, 1)]}
    cli, fake = _cli(answer)
    st = tt.rewrite_pending(engine, client=cli, max_calls=1, log=lambda *_: None)
    assert st["requests"] == 1 and "call cap 1" in st["stopped"] and st["backend"] == "claude-cli"
    st = tt.rewrite_pending(engine, client=cli, max_calls=5, log=lambda *_: None)
    assert st["pending"] == len(titles) - (1 if fake.calls[0]["model"] == "haiku" else 2) and st["failed_requests"] == 0
    assert sorted(c["model"] for c in fake.calls) == ["haiku", "sonnet"] and tt.pending(engine) == []
    assert st["cost_usd"] == 0 and fake.calls[0]["cmd"][fake.calls[0]["cmd"].index("--system-prompt") + 1] == tt.system_prompt()
    with engine.connect() as conn:
        models = {r[0] for r in conn.execute(select(db.tender_title_rewrites.c.model))}
        res = tt.readable_all(conn, titles)
    assert models == {"claude-code/haiku", "claude-code/sonnet"}
    assert res[titles[0]]["en"] == "Special repair of Dayalpur to Mirzapur road"


def test_titles_time_limit_and_usage_limit_send_nothing_more(engine):
    from infra_tracker import tender_titles as tt
    _seed_titles = [f"SR OF VILLAGE{i} ROAD" for i in range(60)]
    from test_tender_titles import _seed
    _seed(engine, _seed_titles)
    cli, fake = _cli(lambda s, u, m: ("error", 1, "Claude AI usage limit reached"))
    st = tt.rewrite_pending(engine, client=cli, parallel=1, log=lambda *_: None)
    assert len(fake.calls) == 1 and st["failed_requests"] == 1 and st["not_sent"] == 40 and "limit" in st["stopped"]
    cli, fake = _cli(lambda s, u, m: {"items": []})
    st = tt.rewrite_pending(engine, client=cli, minutes=0, log=lambda *_: None)
    assert not fake.calls and st["not_sent"] == 60 and "time limit" in st["stopped"]
