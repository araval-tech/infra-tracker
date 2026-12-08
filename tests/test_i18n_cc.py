"""Translations and their second reading by headless Claude Code (i18n_cc.py, contract 2.37): the choice between a
Claude Code row and the API's, the work list, one `claude -p` run (a fake binary here: no model is called), the run's
store of translations and verdicts, and the export never failing."""

import json
import os
import stat
import sys

import pytest

from infra_tracker import db, i18n_cc as cc, name_i18n as ni

from test_name_i18n import GOOD, SONAULI, _files, _store_rows

WANTED = {"name": {SONAULI: {"kind": "highway project", "state": "Uttar Pradesh"}}, "place": {}, "title": {}}


@pytest.fixture(autouse=True)
def _no_language_holds(monkeypatch):
    """The tests choose their own second-pass and held languages (the production defaults change as checks come in)."""
    monkeypatch.setattr(ni, "CC_SECOND_PASS", frozenset())
    monkeypatch.setattr(ni, "TITLES_HELD", frozenset())

FAKE = r'''#!{py}
"""A stand-in for `claude -p`: answers a translate or a judge prompt from stdin as JSON (no model)."""
import json, os, re, sys
args = sys.argv[1:]
if args[:2] == ["auth", "status"]:
    print(json.dumps({{"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty"}}))
    sys.exit(0)
prompt = sys.stdin.read()
log = os.environ.get("FAKE_CLAUDE_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps({{"args": args, "api_key": "ANTHROPIC_API_KEY" in os.environ, "prompt": prompt}}) + "\n")
if os.environ.get("FAKE_CLAUDE_LIMIT"):
    print(json.dumps({{"type": "result", "is_error": True, "result": "Claude AI usage limit reached|1765000000"}}))
    sys.exit(1)
good = json.loads(os.environ["FAKE_CLAUDE_GOOD"])
wrong = os.environ.get("FAKE_CLAUDE_WRONG", "")
ids = [int(m.group(1)) for m in re.finditer(r"(?m)^(\d+)\. ", prompt)]
lang = re.search(r"\((hi|bn|mr|te|ta|gu)\)", prompt.splitlines()[0]) or re.search(r"(?m)^   (hi|bn|mr|te|ta|gu): ", prompt)
lang = lang.group(1)
if prompt.startswith("Judge"):
    out = {{"items": [{{"id": i, "ok": lang != wrong, "why": "" if lang != wrong else "a place added"}} for i in ids]}}
else:
    out = {{"items": [{{"id": i, "text": good[lang]}} for i in ids]}}
model = "claude-opus-5-5" if "opus" in args else "claude-sonnet-5-5"
print(json.dumps({{"type": "result", "subtype": "success", "is_error": False, "result": json.dumps(out),
                  "structured_output": out, "modelUsage": {{model: {{"inputTokens": 10, "outputTokens": 5,
                  "cacheReadInputTokens": 0, "cacheCreationInputTokens": 0}}}}}}))
'''


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    p = tmp_path / "claude"
    p.write_text(FAKE.format(py=sys.executable))
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("CLAUDE_BIN", str(p))
    monkeypatch.setattr(cc, "_CLI", [])
    monkeypatch.setenv("FAKE_CLAUDE_GOOD", json.dumps(GOOD, ensure_ascii=False))
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(tmp_path / "calls.jsonl"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-never-used")
    return tmp_path / "calls.jsonl"


def _calls(log):
    return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []


def _cc_row(text, lang, out):
    return {"kind": "name", "source_hash": ni.text_hash(text), "lang": lang, "prompt_version": ni.CC_VERSION,
            "source": text, "text": out, "origin": "model", "ref": None, "model": "claude-code/x", "input_tokens": 0,
            "output_tokens": 0, "batch_id": "cc-test", "created_at": db.now_iso()}


def test_claude_code_row_comes_first_and_the_api_one_stays_as_a_fallback(engine):
    _store_rows(engine, "name", SONAULI, {"hi": GOOD["hi"]})  # the API's, judged OK
    ni._store(engine, [_cc_row(SONAULI, "hi", "Sonauli गोरखपुर")])  # Claude Code's, fails its check
    with engine.connect() as conn:
        store = ni.load(conn)
        judged = ni.load_judgements(conn)
    r = store[("name", ni.text_hash(SONAULI), "hi")]
    assert r["prompt_version"] == ni.CC_VERSION and r["_alts"][0]["text"] == GOOD["hi"]
    ch = ni.choose(store, {"name": {SONAULI: {}}}, judged)
    assert ch["name"]["hi"][SONAULI] == GOOD["hi"]


def test_work_lists_what_is_not_shown_and_not_tried(engine):
    _store_rows(engine, "name", SONAULI, {"hi": GOOD["hi"]})                      # shown: nothing to do
    _store_rows(engine, "name", SONAULI, {"bn": GOOD["bn"]}, judged_ok=False)     # refused by the API's judge
    ni._store(engine, [_cc_row(SONAULI, "ta", GOOD["ta"])])                       # Claude Code's, not judged yet
    ni._store(engine, [_cc_row(SONAULI, "mr", "Sonauli गोरखपूर")])                 # Claude Code's, refused by a gate
    with engine.connect() as conn:
        w = cc.work(ni.load(conn), WANTED, ni.load_judgements(conn))
    tr = {it["lang"]: it for it in w["translate"]}
    assert set(tr) == {"bn", "te", "gu"}
    assert tr["bn"]["refused"][0] == GOOD["bn"] and "te" in tr and "refused" not in tr["te"]
    # Tamil's Claude Code translations go to the strict reading (CC_RECHECK_LANGS), the others to the judge
    assert [it["lang"] for it in w["judge2" if "ta" in ni.CC_RECHECK_LANGS else "judge"]] == ["ta"]


def test_a_title_written_in_hindi_is_not_translated_into_hindi():
    files = {"tenders/uttar-pradesh.json": {"rows": [
        {"title": "ग्राम रामपुर में सीसी रोड का निर्माण", "title_plain": {"en": "CC road in village Rampur"}},
        {"title": "SR OF RAMPUR LINK ROAD", "title_plain": {"en": "Special repair of Rampur link road",
                                                           "hi": "रामपुर संपर्क मार्ग की विशेष मरम्मत"}},
    ]}}
    t = ni.collect(files)["title"]
    assert "hi" not in t["ग्राम रामपुर में सीसी रोड का निर्माण"]["langs"]
    assert t["Special repair of Rampur link road"]["hi_ref"] == "रामपुर संपर्क मार्ग की विशेष मरम्मत"
    assert "hi" not in t["Special repair of Rampur link road"]["langs"]


def test_one_call_runs_claude_code_without_an_api_key(fake_claude):
    items = [{"kind": "name", "lang": "ta", "text": SONAULI, "ctx": WANTED["name"][SONAULI]}]
    out, meta = cc.call(cc.translate_system("name", "ta"), cc.translate_prompt("name", "ta", items),
                        cc.TRANSLATE_SCHEMA, "sonnet")
    assert out["items"][0]["text"] == GOOD["ta"] and meta["model"] == "claude-sonnet-5-5"
    c = _calls(fake_claude)[0]
    assert c["api_key"] is False and "--safe-mode" in c["args"] and c["args"][c["args"].index("--tools") + 1] == ""
    assert "--no-session-persistence" in c["args"]


def test_a_usage_limit_stops_the_run_cleanly(engine, fake_claude, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_LIMIT", "1")
    st = cc.run(engine, WANTED, kinds=("name",), workers=1, minutes=5, log=lambda *_: None)
    assert st["stopped"].startswith("limit") and len(_calls(fake_claude)) == 1  # no retry loop


def test_a_usage_limit_is_raised_as_such(fake_claude, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_LIMIT", "1")
    with pytest.raises(cc.Limit):
        cc.call("s", "1. x", cc.TRANSLATE_SCHEMA, "sonnet")


def test_run_translates_checks_and_judges_in_fresh_sessions(engine, fake_claude, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_WRONG", "gu")
    done = {}
    st = cc.run(engine, WANTED, kinds=("name",), workers=2, minutes=5, retries=0, log=lambda *_: None,
                on_lang_done=lambda l, s: done.setdefault(l, s))
    assert st["translate"] == 6 and set(done) == set(ni.LANGS)
    calls = _calls(fake_claude)
    judges = [c for c in calls if c["prompt"].startswith("Judge")]
    assert all("opus" in c["args"] for c in judges)  # another model than the translator
    effort = [c["args"][c["args"].index("--effort") + 1] for c in judges]
    # one judge pass each: the strict reading (high effort) where a sample check found too many wrong (CC_RECHECK_LANGS)
    strict = set(ni.LANGS) & ni.CC_RECHECK_LANGS
    assert effort.count("high") == len(strict) and effort.count("low") == 6 - len(strict)
    assert all(c["args"][c["args"].index("--model") + 1] == "sonnet" for c in calls if c not in judges)
    with engine.connect() as conn:
        store, judged = ni.load(conn), ni.load_judgements(conn)
    ch = ni.choose(store, WANTED, judged)
    assert {l for l in ni.LANGS if SONAULI in ch["name"][l]} == set(ni.LANGS) - {"gu"}
    v = {k[2]: v for k, v in judged.items()}
    want = {l: ni.CC_JUDGE2_VERSION if l in ni.CC_RECHECK_LANGS else ni.CC_JUDGE_VERSION for l in ni.LANGS}
    assert v["gu"]["version"] == want["gu"] and v["gu"]["ok"] is False
    assert all(v[l]["ok"] and v[l]["version"] == want[l] for l in ni.LANGS if l != "gu")
    # tried once: the next run sends nothing
    n = len(calls)
    assert cc.run(engine, WANTED, kinds=("name",), workers=2, minutes=5, retries=0, log=lambda *_: None)["translate"] == 0
    assert len(_calls(fake_claude)) == n


def test_a_refusal_is_translated_once_more_with_its_reason(engine, fake_claude, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_WRONG", "gu")
    cc.run(engine, WANTED, kinds=("name",), langs=("gu",), workers=1, minutes=5, retries=1, log=lambda *_: None)
    tr = [c for c in _calls(fake_claude) if not c["prompt"].startswith("Judge")]
    assert len(tr) == 2 and "why: a place added" in tr[1]["prompt"]


def test_the_export_never_fails_without_claude(engine, monkeypatch):
    monkeypatch.setenv("CLAUDE_BIN", "/nonexistent/claude")
    monkeypatch.setattr(cc, "_CLI", [])
    files = _files()
    st = ni.stage(files, engine, cc_max=10, cc_minutes=1)
    assert st["cc"]["stopped"].startswith("no claude") and "i18n/names.hi.json" in files


def test_the_export_translates_new_texts_with_claude_code(engine, fake_claude):
    files = _files()
    st = ni.stage(files, engine, cc_max=10, cc_minutes=2, cc_workers=2)
    assert st["cc"]["translate"] >= 6
    assert files["i18n/names.ta.json"]["names"][SONAULI] == GOOD["ta"]


def test_dump_of_one_version(engine, tmp_path):
    _store_rows(engine, "name", SONAULI, {"hi": GOOD["hi"]})
    ni._store(engine, [_cc_row(SONAULI, "ta", GOOD["ta"])])
    p = tmp_path / "cc.jsonl"
    assert ni.dump(engine, p, versions=[ni.CC_VERSION]) == 1
    assert json.loads(p.read_text())["prompt_version"] == ni.CC_VERSION


def test_a_stopped_run_retries_its_refusals_once(engine):
    since = db.now_iso()
    first = _cc_row(SONAULI, "ta", GOOD["ta"])
    retried = {**_cc_row(SONAULI, "te", GOOD["te"]), "batch_id": "cc-test" + cc.RETRY_MARK}
    ni._store(engine, [first, retried, _cc_row(SONAULI, "mr", "Sonauli गोरखपूर")])  # mr: refused by a gate
    ni._store_judgements(engine, [{"kind": "name", "source_hash": ni.text_hash(SONAULI), "lang": l,
                                   "text_hash": ni._jhash(ni.ascii_digits(GOOD[l])), "judge_version": ni.CC_JUDGE_VERSION,
                                   "ok": 0, "why": "a syllable added", "model": "j", "input_tokens": 0,
                                   "output_tokens": 0, "batch_id": None, "created_at": since} for l in ("ta", "te")])
    with engine.connect() as conn:
        store, judged = ni.load(conn), ni.load_judgements(conn)
    w = cc.work(store, WANTED, judged, langs=("ta", "te", "mr"), retry_since=since)
    tr = {it["lang"]: it for it in w["translate"]}
    assert set(tr) == {"ta", "mr"} and tr["ta"]["refused"][1] == "a syllable added" and tr["ta"]["retry"] == 1
    assert not cc.work(store, WANTED, judged, langs=("ta", "te", "mr"))["translate"]  # without it: tried, left


def test_a_latin_ordinal_is_refused():
    assert "latin ordinal" in ni.check_name("Construction of lane (2nd call)", "தெரு கட்டுமானம் (2nd அழைப்பு)", "ta")
    assert "latin ordinal" not in ni.check_name("Construction of lane (2nd call)", "தெரு கட்டுமானம் (2-வது அழைப்பு)", "ta")


def test_what_the_second_reading_passed_is_read_a_third_time(engine):
    ni._store(engine, [_cc_row(SONAULI, "ta", GOOD["ta"])])
    ni._store_judgements(engine, [{"kind": "name", "source_hash": ni.text_hash(SONAULI), "lang": "ta",
                                   "text_hash": ni._jhash(ni.ascii_digits(GOOD["ta"])), "judge_version": ni.CC_JUDGE_VERSION,
                                   "ok": 1, "why": None, "model": "j", "input_tokens": 0, "output_tokens": 0,
                                   "batch_id": None, "created_at": db.now_iso()}])
    with engine.connect() as conn:
        w = cc.work(ni.load(conn), WANTED, ni.load_judgements(conn), langs=("ta",))
    assert [it["lang"] for it in w["judge2"]] == ["ta"] and not w["judge"] and not w["translate"]


def test_a_hindi_title_with_an_english_word_left_is_refused():
    src = "Construction of retaining wall at Rampur"
    assert any(p.startswith("latin") for p in ni.check_title(src, src, "रामपुर में retaining wall का निर्माण", "hi"))
    assert not any(p.startswith("latin") for p in ni.check_title(src, src, "रामपुर में रिटेनिंग वॉल का निर्माण", "hi"))


def test_held_title_languages_show_no_title(engine, monkeypatch):
    monkeypatch.setattr(ni, "TITLES_HELD", frozenset({"bn"}))
    monkeypatch.setattr(ni, "TITLES_EXPORT", True)
    files = _files()
    src = files["tenders/uttar-pradesh.json"]["rows"][0]["title_plain"]["en"]
    _store_rows(engine, "title", src, {"bn": "জাহাঙ্গীরপুর লিংক রোডের বিশেষ মেরামত, কিমি 2 থেকে 4.500"})
    st = ni.stage(files, engine)
    assert set(files["tenders/uttar-pradesh.json"]["rows"][0]["title_plain"]) == {"en"}
    assert st["refused"].get("title bn: held back") == 1


def test_a_name_joined_to_a_code_is_written_in_the_script():
    src = "Construction of gate (MLA-Ramnagar)"
    assert ni.check_title(src, src, "प्रवेशद्वाराचे बांधकाम (MLA-Ramnagar)", "mr")
    assert ni.check_title(src, src, "प्रवेशद्वाराचे बांधकाम (MLA-रामनगर)", "mr") == []


def test_marathi_titles_need_a_second_strict_reading(engine, monkeypatch):
    monkeypatch.setattr(ni, "CC_SECOND_PASS", frozenset({("name", "mr")}))
    monkeypatch.setattr(ni, "CC_RECHECK_LANGS", frozenset({"mr"}))
    ni._store(engine, [_cc_row(SONAULI, "mr", GOOD["mr"])])
    row = {"kind": "name", "source_hash": ni.text_hash(SONAULI), "lang": "mr", "text_hash": ni._jhash(ni.ascii_digits(GOOD["mr"])),
           "why": None, "model": "j", "input_tokens": 0, "output_tokens": 0, "batch_id": None, "created_at": db.now_iso()}
    ni._store_judgements(engine, [{**row, "judge_version": ni.CC_JUDGE2_VERSION, "ok": 1}])
    with engine.connect() as conn:
        store, judged = ni.load(conn), ni.load_judgements(conn)
    assert SONAULI not in ni.choose(store, WANTED, judged)["name"]["mr"]
    w = cc.work(store, WANTED, judged, langs=("mr",))
    assert [it["lang"] for it in w["judge3"]] == ["mr"]
    ni._store_judgements(engine, [{**row, "judge_version": ni.CC_JUDGE3_VERSION, "ok": 1}])
    with engine.connect() as conn:
        assert SONAULI in ni.choose(ni.load(conn), WANTED, ni.load_judgements(conn))["name"]["mr"]


def test_marathi_titles_are_read_again_with_the_fixed_strict_reading(engine, monkeypatch):
    monkeypatch.setattr(ni, "CC_SECOND_PASS", frozenset({("name", "mr")}))
    monkeypatch.setattr(ni, "SECOND_PASS_VERSION", {("name", "mr"): ni.CC_JUDGE4_VERSION})
    monkeypatch.setattr(ni, "CC_RECHECK_LANGS", frozenset({"mr"}))
    ni._store(engine, [_cc_row(SONAULI, "mr", GOOD["mr"])])
    row = {"kind": "name", "source_hash": ni.text_hash(SONAULI), "lang": "mr", "text_hash": ni._jhash(ni.ascii_digits(GOOD["mr"])),
           "why": None, "model": "j", "input_tokens": 0, "output_tokens": 0, "batch_id": None, "created_at": db.now_iso()}
    ni._store_judgements(engine, [{**row, "judge_version": ni.CC_JUDGE3_VERSION, "ok": 0}])  # the earlier reading refused it
    with engine.connect() as conn:
        store, judged = ni.load(conn), ni.load_judgements(conn)
    assert [it["lang"] for it in cc.work(store, WANTED, judged, langs=("mr",))["judge3"]] == ["mr"]
    ni._store_judgements(engine, [{**row, "judge_version": ni.CC_JUDGE4_VERSION, "ok": 1}])
    with engine.connect() as conn:
        assert SONAULI in ni.choose(ni.load(conn), WANTED, ni.load_judgements(conn))["name"]["mr"]
