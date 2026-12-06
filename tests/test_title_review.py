"""Model review of tender titles (title_review.py): the gate, the memory without names, the daily step (with a stand-in
for `claude -p`), and how the store applies a review. Every name here is invented."""
import json
import sqlite3
import subprocess

import pytest

from infra_tracker import db, names_redact, title_mask as TM, title_review as TR
from infra_tracker.sources.gepnic import scrub_row

M = TR.MARK


@pytest.fixture(autouse=True)
def no_reviews():
    TM.set_reviews({})
    yield
    TM.set_reviews({})


# ---------------------------------------------------------------------------------------------------- the gate
def test_validate_accepts_names_replaced_and_builds_the_text_from_the_input():
    inp = "CC road  from Zorbu Testwal ghar to main road ward no 4"
    out = f"CC road from {M} ghar to main road ward no 4"  # the model also folded the double space
    final, why, n = TR.validate(inp, out)
    assert (why, n) == ("ok", 1)
    assert final == f"CC road  from {M} ghar to main road ward no 4"  # the input's own spacing


def test_validate_keeps_the_rules_markers_and_takes_the_rest_of_a_name_beside_one():
    inp = f"Drain from {M} Dummykar to school, Kelpa Nirmo and Tuktu Bhavsa house"
    out = f"Drain from {M} to school, {M} and {M} house"
    final, why, n = TR.validate(inp, out)
    assert why == "ok" and n == 3
    assert final == f"Drain from {M} to school, {M} and {M} house"


def test_validate_devanagari_and_possessive():
    assert TR.validate("नाली निर्माण झुमरू के घर से सड़क तक", f"नाली निर्माण {M} के घर से सड़क तक")[1] == "ok"
    final, why, _ = TR.validate("Road near Plonku Varis house", f"Road near {M} house")
    assert why == "ok" and final == f"Road near {M} house"
    final, why, _ = TR.validate("Road near Plonku Variss house", f"Road near {M}s house")
    assert why == "ok" and final == f"Road near {M} house"


@pytest.mark.parametrize("out,why", [
    (f"CC road from Zorbu Testwal ghar to main road {M} 4", "word_in_span"),  # "ward no" is not a name
    (f"CC road from Zorbu Testwal ghar to main road ward no {M}", "digit_in_span"),
    ("CC Road from Zorbu Testwal ghar to main road ward no 4", "text_changed"),  # case changed, nothing masked
    (f"CC Road from {M} ghar to main road ward no 4", "text_changed"),
    (f"CC road from {M} ghar to main road ward no 5", "text_changed"),
    (f"CC road from Zorbu Test{M} ghar to main road ward no 4", "inside_a_word"),
    (f"{M} ward no 4", "word_in_span"),
    ("", "empty"),
    (None, "empty"),
])
def test_validate_refuses_anything_but_names(out, why):
    assert TR.validate("CC road from Zorbu Testwal ghar to main road ward no 4", out)[:2] == (None, why)


def test_validate_limits():
    many = ", ".join(f"Nam{chr(97 + i)} Kaltu" for i in range(TR.MAX_SPANS + 1)) + " ke ghar tak nali"
    out = ", ".join(M for _ in range(TR.MAX_SPANS + 1)) + " ke ghar tak nali"
    assert TR.validate(many, out)[1] == "too_many_spans"
    assert TR.validate("Bholtu Pakrimal Zentu Varno", f"{M} road")[1] == "text_changed"
    assert TR.validate("Bholtu Pakrimal Zentu Varno road", f"{M} road")[1] == "too_much"


# ---------------------------------------------------------------------------------------------------- the hook in mask
def test_mask_applies_an_installed_review_after_the_rules_and_stays_idempotent():
    raw = "Nali nirman Chhotku Varmesh gali se Jhumru tak"
    assert TM.rules(raw) == raw  # the rules miss these (no possession phrase)
    reviewed = f"Nali nirman {M} gali se {M} tak"
    TM.set_reviews({TR.text_hash(raw): reviewed})
    assert TM.mask(raw) == reviewed
    assert TM.mask(TM.mask(raw)) == reviewed
    assert TM.rules(raw) == raw
    # the ingest: a re-crawl of the same notice stores the reviewed text
    assert scrub_row({"title": raw})["title"] == reviewed
    # a later correction is a review of the reviewed text: it follows on
    corrected = f"Nali nirman {M} gali se {M} tak"
    TM.set_reviews({TR.text_hash(raw): f"Nali nirman {M} gali se Jhumru tak",
                    TR.text_hash(f"Nali nirman {M} gali se Jhumru tak"): corrected})
    assert TM.mask(raw) == corrected and TM.mask(f"Nali nirman {M} gali se Jhumru tak") == corrected
    TM.set_reviews({})
    assert TM.mask(raw) == raw


# ---------------------------------------------------------------------------------------------------- the daily step
def _seed(engine, titles: dict[str, tuple[str, str]]):
    with engine.begin() as conn:
        for tid, (title, sector) in titles.items():
            conn.execute(db.tenders.insert().values(tender_id=tid, source="gepnic_up", title=title,
                                                    first_seen_at="2026-12-06T01:00:00+00:00"))
            conn.execute(db.tender_meta.insert().values(tender_id=tid, portal="up", sector=sector, kind="works"))


TITLES = {
    "up:1": ("Nali nirman Chhotku Varmesh gali se Jhumru tak", "road"),
    "up:2": ("Interlocking road in ward no 7 Rampur", "road"),
    "up:3": ("Kharanja Pintoo Dummywal se Bholtu Kaltu tak", "road"),
    "up:4": ("Kharanja Pintoo Dummywal se Bholtu Kaltu tak", "road"),  # the same text: sent once
    "up:5": ("Supply of chairs for Golu Fictive office", "non_transport"),  # never sent
}


def test_review_pending_stores_checked_reviews_and_refuses_bad_answers(engine):
    _seed(engine, TITLES)
    sent = []

    def ask(items):
        sent.append(items)
        out = []
        for i, t in items:
            if t.startswith("Nali"):
                out.append({"id": i, "masked": f"Nali nirman {M} gali se {M} tak", "unsure": True})
            if t.startswith("Kharanja"):
                out.append({"id": i, "masked": f"{M} Pintoo Dummywal se Bholtu Kaltu tak", "unsure": False})
        return out, 0

    st = TR.review_pending(engine, ask=ask, per_request=2, parallel=2, log=lambda *_: None)
    assert sorted(t for b in sent for _, t in b) == sorted({TITLES[k][0] for k in ("up:1", "up:2", "up:3")})
    assert (st["pending"], st["sent"], st["changed"], st["unchanged"], st["unsure"]) == (3, 3, 1, 1, 1)
    assert st["rejected"] == {"word_in_span": 1} and st["request_errors"] == 0
    with engine.connect() as conn:
        rv = TR.load(conn)
        assert rv == {TR.text_hash(TITLES["up:1"][0]): f"Nali nirman {M} gali se {M} tak"}
        rows = {r.raw_hash: r for r in conn.execute(db.title_reviews.select())}
        # the reviewed text is marked as reviewed too; the refused one is asked once more, then left
        assert rows[TR.text_hash(f"Nali nirman {M} gali se {M} tak")].kind == "result"
        assert rows[TR.text_hash(TITLES["up:3"][0])].status == "rejected"
        assert [g["tender_ids"] for g in TR.pending(conn)] == [["up:3", "up:4"]]
    sent.clear()
    st2 = TR.review_pending(engine, ask=ask, log=lambda *_: None)
    assert st2["sent"] == 1 and st2["rejected"] == {"word_in_span": 1}
    with engine.connect() as conn:
        assert TR.pending(conn) == []
        # no stored text holds a name
        blob = json.dumps([list(r) for r in conn.execute(db.title_reviews.select())])
    for w in ("Chhotku", "Jhumru", "Pintoo", "Bholtu"):
        assert w not in blob


def test_review_pending_never_raises(engine):
    _seed(engine, TITLES)

    def broken(items):
        raise TR.ReviewError("claude -p exit 1")

    st = TR.review_pending(engine, ask=broken, log=lambda *_: None)
    assert st["request_errors"] == st["requests"] > 0 and st["stored"] == 0
    with engine.connect() as conn:
        assert len(TR.pending(conn)) == 3  # left for a later run
    st = TR.review_pending(engine, ask=lambda items: ([], 0), minutes=0, log=lambda *_: None)
    assert st["sent"] == 0 and "time limit" in st["skipped"]


def test_review_pending_dry_run_stores_nothing(engine):
    _seed(engine, TITLES)
    st = TR.review_pending(engine, ask=lambda items: ([], 0), dry_run=True, log=lambda *_: None)
    assert st["sent"] == 3 and st["stored"] == 0
    with engine.connect() as conn:
        assert len(TR.pending(conn)) == 3


# ---------------------------------------------------------------------------------------------------- headless claude
def test_claude_call_has_no_tools_no_session_and_no_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    cmd = TR.command("claude", "opus")
    assert cmd[:2] == ["claude", "-p"] and cmd[cmd.index("--tools") + 1] == ""
    assert "--no-session-persistence" in cmd and "--safe-mode" in cmd and "--json-schema" in cmd
    env = TR.clean_env()
    assert "ANTHROPIC_API_KEY" not in env and "CLAUDE_CODE_USE_BEDROCK" not in env and "PATH" in env
    seen = {}

    def run(cmd, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"type": "result", "subtype": "success", "is_error": False,
                                                               "structured_output": {"changes": []}}), "")

    assert TR.ask_claude([("1", "Road repair")], binary="claude", run=run) == ([], 0)
    assert "ANTHROPIC_API_KEY" not in seen["env"] and '"t": "Road repair"' in seen["input"]


def test_subscription_login_only():
    def status(d):
        return lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, json.dumps(d), "")

    assert TR.subscription_login("claude", status({"loggedIn": True, "authMethod": "claude.ai",
                                                   "apiProvider": "firstParty"}))[0]
    assert not TR.subscription_login("claude", status({"loggedIn": True, "authMethod": "apiKey"}))[0]
    assert not TR.subscription_login("claude", status({"loggedIn": False}))[0]


def test_parse_answer():
    ok = {"subtype": "success", "is_error": False, "result": json.dumps({"changes": [{"id": "1", "masked": M,
                                                                                     "unsure": False}]})}
    assert TR.parse_answer(json.dumps(ok))[0]["id"] == "1"
    for bad in ("not json", json.dumps({"subtype": "error_max_turns", "is_error": True}), json.dumps({"result": "x"})):
        with pytest.raises(TR.ReviewError):
            TR.parse_answer(bad)


# ---------------------------------------------------------------------------------------------------- the store
def test_redact_names_applies_reviews_everywhere_the_title_is_quoted(engine, tmp_path):
    _seed(engine, {"up:1": TITLES["up:1"], "up:2": TITLES["up:2"]})
    old, new = TITLES["up:1"][0], f"Nali nirman {M} gali se {M} tak"
    h_old = TR.text_hash(old)
    with engine.begin() as conn:
        conn.execute(db.tenders.update().where(db.tenders.c.tender_id == "up:1").values(
            detail=json.dumps({"raw_fields": {"Title": old, "Work Description": old + " | Tender No. 7"}})))
        conn.execute(db.tender_versions.insert().values(id="up:1#1", tender_id="up:1", version=1, observed_at="x",
                                                        fingerprint="f", snapshot=json.dumps({"title": old})))
        conn.execute(db.events.insert().values(id="e1", item_type="tender", item_id="up:1", stage="tender",
                                               event_type="nit_published", date_kind="actual", title="NIT",
                                               source="gepnic_up", evidence=f"Work: {old}; est. 2 lakh",
                                               confidence=1, linked_by="rule", extractor="rule",
                                               data=json.dumps({"title": old})))
        conn.execute(db.corrigenda.insert().values(id="c1", tender_id="up:1", corr_no=1, description=old))
        conn.execute(db.tender_title_rewrites.insert().values(title_hash=h_old, prompt_version="p", model="m",
                                                              en="Drain from Chhotku Varmesh lane to Jhumru"))
        conn.execute(db.name_translations.insert().values(kind="title", source_hash=TR.text_hash(
            "Drain from Chhotku Varmesh lane to Jhumru"), lang="bn", prompt_version="p", text="...", origin="model"))
        conn.execute(db.name_translations.insert().values(kind="title", source_hash="keep", lang="bn",
                                                          prompt_version="p", text="...", origin="model"))
    rows, why, n = TR.rows_for(h_old, old, {"masked": new, "unsure": False}, "test")
    assert (why, n) == ("ok", 2)
    TR.store(engine, rows)
    path = tmp_path / "test.db"
    st = names_redact.mask_tender_titles(path, log=lambda *_: None)
    assert st["titles"] == 1 and st["reviewed"] == 1 and st["version_snapshots"] == 1
    assert st["title_copies"] == {"corrigenda": 1, "events": 1} and st["title_translations_deleted"] == 1
    assert st["title_rewrites_deleted"] == 1
    c = sqlite3.connect(path)
    blob = " ".join(str(x) for t in ("tenders", "tender_versions", "events", "corrigenda", "tender_title_rewrites",
                                     "name_translations") for r in c.execute(f"select * from {t}") for x in r)
    c.close()
    for w in ("Chhotku", "Jhumru"):
        assert w not in blob
    assert new in blob and "Interlocking road in ward no 7 Rampur" in blob and " | Tender No. 7" in blob
    # again: nothing to do; the reviewed title is not sent again
    st = names_redact.mask_tender_titles(path, log=lambda *_: None)
    assert st["titles"] == 0 and "reviewed" not in st
    with engine.connect() as conn:
        assert [g["tender_ids"] for g in TR.pending(conn)] == [["up:2"]]


def test_dump_and_import(engine, tmp_path):
    rows, _, _ = TR.rows_for(TR.text_hash(TITLES["up:1"][0]), TITLES["up:1"][0],
                             {"masked": f"Nali nirman {M} gali se {M} tak", "unsure": True}, "claude-code subagents")
    rows += TR.rows_for(TR.text_hash("Road repair"), "Road repair", None, "claude-code subagents")[0]
    TR.store(engine, rows)
    f = tmp_path / "reviews.jsonl"
    assert TR.dump(engine, f) == 3
    with f.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"raw_hash": "nothex", "masked": "x", "kind": "review", "status": "ok"}) + "\n")
        fh.write(json.dumps({"raw_hash": "a" * 64, "masked": "a title with no marker", "kind": "review",
                             "status": "ok"}) + "\n")
    other = db.get_engine(f"sqlite:///{tmp_path / 'other.db'}")
    assert TR.import_file(other, f) == {"rows": 5, "stored": 3, "skipped": 2}
    with engine.connect() as a, other.connect() as b:
        assert TR.load(a) == TR.load(b) and TR.done_hashes(a) == TR.done_hashes(b)


def test_validate_trims_kept_words_at_the_ends_and_splits_at_joins():
    inp = f"Road from House of {M} Wala to Kelpa Nirmo and Tuktu Bhavsa S/O Bhimu ghar"
    assert TR.validate(inp, f"Road from House of {M} to Kelpa Nirmo and Tuktu Bhavsa S/O Bhimu ghar")[:2] == (None, "unchanged")
    final, why, n = TR.validate(inp, f"Road from House of {M} Wala to {M} ghar")
    assert (why, n) == ("ok_trimmed", 3)
    assert final == f"Road from House of {M} Wala to {M} and {M} S/O {M} ghar"
    # "and" inside a name is not the "and" between two
    final, why, n = TR.validate("houses of Chandrakoo Velt and Bimbu Rao", f"houses of {M} and {M}")
    assert (final, why, n) == (f"houses of {M} and {M}", "ok", 2)
    # run together by the portal
    final, why, _ = TR.validate("ROAD WITH DRAINZORBU TESTWAL TO TEMPLE", f"ROAD WITH DRAIN{M} TO TEMPLE")
    assert why == "ok" and final == f"ROAD WITH DRAIN{M} TO TEMPLE"
