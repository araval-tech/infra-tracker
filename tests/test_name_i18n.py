"""Names in the site's other languages (name_i18n.py, contract 2.36): the checks, the choice, the export stage and the
LLM step (mocked)."""

import json
from types import SimpleNamespace

import pytest

from infra_tracker import db, names, name_i18n as ni, tender_titles as tt

MARK = names.MARKER


@pytest.fixture(autouse=True)
def _no_language_holds(monkeypatch):
    """The tests choose their own second-pass and held languages (the production defaults change as checks come in)."""
    monkeypatch.setattr(ni, "CC_SECOND_PASS", frozenset())
    monkeypatch.setattr(ni, "TITLES_HELD", frozenset())
SONAULI = "4L of Sonauli – Gorakhpur"
GOOD = {"hi": "सोनौली – गोरखपुर 4-लेन", "bn": "সোনৌলি – গোরখপুর 4-লেন", "mr": "सोनौली – गोरखपूर 4-पदरीकरण",
        "te": "సోనౌలి – గోరఖ్‌పూర్ 4-లేన్", "ta": "சோனௌலி – கோரக்பூர் 4-வழிச்சாலை", "gu": "સોનૌલી – ગોરખપુર 4-લેન"}


# ---------------------------------------------------------------------------------------------- scripts
def test_other_scripts_read_as_devanagari_and_digits():
    assert ni.to_deva("গোরখপুর") == "गोरखपुर"
    assert ni.to_deva("ગોરખપુર") == "गोरखपुर"
    assert ni.ascii_digits("৪টি ১৮.৩৫৪") == "4টি 18.354"
    # Tamil writes k / g and t / d alike: the skeletons are compared folded
    assert ni.fold(tt.skeleton("Gorakhpur"), "ta") == ni.fold(tt.skeleton(ni.to_deva("கோரக்பூர்")), "ta")


# ---------------------------------------------------------------------------------------------- names
@pytest.mark.parametrize("lang", sorted(GOOD))
def test_good_name_translations_pass(lang):
    assert ni.check_name(SONAULI, GOOD[lang], lang) == []


def test_the_prompt_example_passes_its_own_check():
    src, out = ni._EXAMPLE_NAME
    for lang, text in out.items():
        assert ni.check_name(src, text, lang) == [], lang


@pytest.mark.parametrize("out, why", [
    ("Sonauli – கோரக்பூர் 4-வழி", "latin"),                 # a name left in English
    ("கோரக்பூர் 4-வழிச்சாலை", "names lost"),                 # a place dropped
    ("சோனௌலி – கோரக்பூர் 6-வழிச்சாலை", "numbers"),           # a number changed
    ("சோனௌலி – கோரக்பூர் ४-வழிச்சாலை", "script"),             # another script
])
def test_bad_name_translations_fail(out, why):
    assert any(p.startswith(why) for p in ni.check_name(SONAULI, out, "ta")), ni.check_name(SONAULI, out, "ta")


def test_codes_and_road_numbers_stay():
    src = "4L of Allahabad Bypass – Construction of Bridge across river Ganga from km. 163.28 to km. 164.30 (Construction Package ABP-I)"
    good = "इलाहाबाद बाईपास का 4-लेन – गंगा नदी पर पुल का निर्माण, किमी 163.28 से किमी 164.30 तक (निर्माण पैकेज ABP-I)"
    assert ni.check_name(src, good, "hi") == []
    assert any(p.startswith("codes lost") for p in ni.check_name(src, good.replace("ABP-I", "एबीपी-1"), "hi"))
    nh = "Agra Bypass connecting km 176.8 of NH-2 to km 13.03 of NH-3"
    assert ni.nh_codes(nh) == ni.nh_codes("NH-2 के किमी 176.8 को NH 3 के किमी 13.03 से जोड़ने वाला आगरा बाईपास")
    assert any(p.startswith("road numbers") for p in
               ni.check_name(nh, "NH-2 के किमी 176.8 को NH-30 के किमी 13.03 से जोड़ने वाला आगरा बाईपास", "hi"))


def test_a_case_ending_glued_to_a_name_is_still_the_name():
    src = "ROB between Chandrakona Road & Garbeta Stations in Kadamadiha"
    out = "கடமதிஹாவில் சந்திரகோனா ரோடு மற்றும் கர்பேட்டா நிலையங்களுக்கு இடையே ROB"
    assert ni.check_name(src, out, "ta") == []


# ---------------------------------------------------------------------------------------------- places
def test_places():
    assert ni.check_place("Gorakhpur", "गोरखपुर", "hi") == []
    assert ni.check_place("Dhar (ST)", "धार (ST)", "hi") == []
    assert ni.check_place("Dhar (ST)", "धार", "hi") == ["reserved seat mark"]
    assert ni.check_place("Paschim Champaran", "पश्चिम चंपारण", "hi") == []
    assert ni.check_place("Allahabad", "प्रयागराज", "hi")  # another (newer) name is not this one's


# ---------------------------------------------------------------------------------------------- titles
def test_titles_keep_the_withheld_marker():
    official = f"CONST. OF CC ROAD {MARK} HOUSE TO NAGAR NIGAM COLONY"
    src = f"Construction of CC road from {MARK}'s house to Nagar Nigam colony"
    out = f"{MARK}-এর বাড়ি থেকে নগর নিগম কলোনি পর্যন্ত CC রাস্তা নির্মাণ"
    assert ni.check_title(official, src, out, "bn") == []
    assert ni.check_title(official, src, out.replace(MARK, "রাম লাল"), "bn") == ["marker"]


def test_withhold_keeps_the_new_languages_only_with_the_same_names():
    official = f"CC road from {MARK} house to temple"
    plain = {"en": f"CC road from {MARK}'s house to the temple", "bn": f"{MARK}-এর বাড়ি থেকে মন্দির পর্যন্ত CC রাস্তা",
             "ta": "ராம் லாலின் வீட்டிலிருந்து கோயில் வரை CC சாலை"}
    title, tp = tt.withhold(official, plain)
    assert tp["bn"] == plain["bn"] and "ta" not in tp  # the Tamil one names a person the others withhold


# ---------------------------------------------------------------------------------------------- the stage
def _files():
    return {
        "index.json": {"files": {}},
        "projects.min.json": {"rows": [{"id": "p1", "name": SONAULI, "state": "Uttar Pradesh", "states": ["Uttar Pradesh"],
                                        "districts": ["Gorakhpur"], "constituencies": ["Maharajganj"],
                                        "corridor_name": None}]},
        "tenders/uttar-pradesh.json": {"rows": [{"id": "t1", "title": "SR OF JAHANGEERPUR SAMPARK MARG KM 2 TO 4.500",
                                                 "title_plain": {"en": "Special repair of the Jahangeerpur link road, km 2 to 4.500"},
                                                 "district": "Gorakhpur", "state": "Uttar Pradesh"}]},
    }


def _store_rows(engine, kind, text, langs, judged_ok=True):
    rows = [{"kind": kind, "source_hash": ni.text_hash(text), "lang": l, "prompt_version": ni.PROMPT_VERSION[kind],
             "source": text, "text": v, "origin": "model", "ref": None, "model": "m", "input_tokens": 0,
             "output_tokens": 0, "batch_id": None, "created_at": db.now_iso()} for l, v in langs.items()]
    ni._store(engine, rows)
    if judged_ok is not None:
        ni._store_judgements(engine, [{"kind": kind, "source_hash": ni.text_hash(text), "lang": l,
                                       "text_hash": ni._jhash(ni.ascii_digits(v)), "judge_version": ni.JUDGE_VERSION,
                                       "ok": int(judged_ok), "why": None, "model": "j", "input_tokens": 0,
                                       "output_tokens": 0, "batch_id": None, "created_at": db.now_iso()}
                                      for l, v in langs.items()])


def test_stage_writes_checked_names_and_titles(engine, monkeypatch):
    monkeypatch.setattr(ni, "TITLES_EXPORT", True)
    files = _files()
    _store_rows(engine, "name", SONAULI, {**GOOD, "gu": "Sonauli – ગોરખપુર"})  # the Gujarati one fails its check
    _store_rows(engine, "place", "Gorakhpur", {"hi": "गोरखपुर", "ta": "கோரக்பூர்"})
    src = files["tenders/uttar-pradesh.json"]["rows"][0]["title_plain"]["en"]
    _store_rows(engine, "title", src, {"bn": "জাহাঙ্গীরপুর লিংক রোডের বিশেষ মেরামত, কিমি 2 থেকে 4.500",
                                        "ta": "ஜஹாங்கீர்பூர் சாலை"})  # the Tamil one lost its numbers
    st = ni.stage(files, engine)
    hi = files["i18n/names.hi.json"]
    assert hi["names"][SONAULI] == GOOD["hi"] and hi["places"]["Gorakhpur"] == "गोरखपुर"
    assert hi["places"]["Uttar Pradesh"] == "उत्तर प्रदेश"  # a state's name from the reviewed strings
    assert SONAULI not in files["i18n/names.gu.json"]["names"]
    row = files["tenders/uttar-pradesh.json"]["rows"][0]
    assert set(row["title_plain"]) == {"en", "bn"}
    assert st["coverage"]["hi"]["name"] == [1, 1]
    rows = {r["name"]: r for r in files["i18n/places.ta.json"]["rows"]}
    assert rows["Gorakhpur"]["origin"] == "model" and rows["Uttar Pradesh"]["origin"] == "strings"


def test_an_official_name_wins_over_the_model(engine):
    ni._store(engine, [{"kind": "place", "source_hash": ni.text_hash(ni._lgd_norm("Gorakhpur")), "lang": "hi",
                        "prompt_version": "lgd", "source": "Gorakhpur", "text": "गोरखपुर", "origin": "lgd",
                        "ref": "LGD district code 1", "model": None, "input_tokens": 0, "output_tokens": 0,
                        "batch_id": None, "created_at": db.now_iso()}])
    _store_rows(engine, "place", "Gorakhpur", {"hi": "गोरखपूर"})
    files = _files()
    ni.stage(files, engine)
    rows = {r["name"]: r for r in files["i18n/places.hi.json"]["rows"]}
    assert rows["Gorakhpur"] == {**rows["Gorakhpur"], "local": "गोरखपुर", "origin": "lgd", "ref": "LGD district code 1"}


# ---------------------------------------------------------------------------------------------- the LLM step (mocked)
def _resp(items, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=json.dumps({"items": items}))],
                           usage=SimpleNamespace(input_tokens=1000, output_tokens=400, cache_read_input_tokens=0,
                                                 cache_creation_input_tokens=0))


class FakeClient:
    def __init__(self):
        self.calls = []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        langs = [k for k in kw["output_config"]["format"]["schema"]["properties"]["items"]["items"]["properties"] if k != "id"]
        n = len(kw["messages"][0]["content"].splitlines()) - 1
        return _resp([{"id": i, **{l: GOOD.get(l, "x") for l in langs}} for i in range(1, n + 1)])


def test_translate_pending_sends_each_text_once(engine):
    wanted = {"name": {SONAULI: {"kind": "highway project", "state": "Uttar Pradesh"}}, "place": {}, "title": {}}
    fc = FakeClient()
    st = ni.translate_pending(engine, wanted, client=fc, budget_usd=1.0, use_batch=False, workers=1, log=lambda *_: None)
    assert st["stored"] == 6 and st["failed_requests"] == 0
    assert fc.calls[0]["model"] == ni.MODEL["name"]
    assert fc.calls[0]["thinking"] == {"type": "between_tools"}  # Sonnet 5.5: no thinking without a 400
    st2 = ni.translate_pending(engine, wanted, client=fc, budget_usd=1.0, use_batch=False, workers=1, log=lambda *_: None)
    assert st2["pending"] == 0 and len(fc.calls) == 1


def test_translate_pending_never_raises_without_a_key(engine, monkeypatch):
    def no_key():
        raise RuntimeError("no key")
    monkeypatch.setattr(ni, "client_from_env", no_key)
    wanted = {"name": {SONAULI: {"kind": "highway project", "state": None}}, "place": {}, "title": {}}
    st = ni.translate_pending(engine, wanted, budget_usd=1.0, use_batch=False, log=lambda *_: None)
    assert st["stored"] == 0 and st["stopped"].startswith("no client")


def test_a_titled_name_in_a_title_translation_is_taken_out():
    items = ni.parse_items(json.dumps({"items": [{"id": 1, "hi": "डॉ. सुरेश वर्मा के घर तक सड़क"}]}), 1, ("hi",))
    assert names.PERSON_REMOVED in items[0]["hi"]
    keep = ni.parse_items(json.dumps({"items": [{"id": 1, "hi": "मदुरै - कन्याकुमारी"}]}), 1, ("hi",))
    assert keep[0]["hi"] == "मदुरै - कन्याकुमारी"  # an honorific starts a word: कन्याकुमारी holds none


def test_repair_asks_again_with_the_reasons_and_replaces_the_refused_one(engine):
    wanted = {"name": {SONAULI: {"kind": "highway project", "state": "Uttar Pradesh"}}, "place": {}, "title": {}}
    _store_rows(engine, "name", SONAULI, {"ta": "Sonauli – கோரக்பூர் 4-வழி"})  # refused: a name left in English
    fc = FakeClient()
    st = ni.repair(engine, wanted, client=fc, budget_usd=1.0, kinds=("name",), workers=1, log=lambda *_: None)
    assert st["stored"] == 1 and len(fc.calls) == 1
    assert "refused: Sonauli – கோரக்பூர் 4-வழி" in fc.calls[0]["messages"][0]["content"]
    with engine.connect() as conn:
        store = ni.load(conn, "name")
    assert store[("name", ni.text_hash(SONAULI), "ta")]["text"] == GOOD["ta"]
    assert ni.refused(store, wanted, ("name",)) == []


def test_only_judged_translations_are_exported(engine):
    _store_rows(engine, "name", SONAULI, {"hi": GOOD["hi"]}, judged_ok=None)   # not read a second time yet
    _store_rows(engine, "name", SONAULI, {"bn": GOOD["bn"]}, judged_ok=False)  # the judge found it wrong
    _store_rows(engine, "name", SONAULI, {"ta": GOOD["ta"]})
    src = _files()["tenders/uttar-pradesh.json"]["rows"][0]["title_plain"]["en"]
    _store_rows(engine, "title", src, {"bn": "জাহাঙ্গীরপুর লিংক রোডের বিশেষ মেরামত, কিমি 2 থেকে 4.500"})
    files = _files()
    ni.stage(files, engine)
    assert SONAULI not in files["i18n/names.hi.json"]["names"]
    assert SONAULI not in files["i18n/names.bn.json"]["names"]
    assert files["i18n/names.ta.json"]["names"][SONAULI] == GOOD["ta"]
    # titles: on by default since contract 2.37, only checked and judged OK (this one is)
    assert set(files["tenders/uttar-pradesh.json"]["rows"][0]["title_plain"]) == {"en", "bn"}


class FakeJudge:
    def __init__(self, wrong_lang):
        self.calls, self.messages, self.wrong = [], self, wrong_lang

    def create(self, **kw):
        self.calls.append(kw)
        n = sum(1 for line in kw["messages"][0]["content"].splitlines() if line[:1].isdigit())
        return _resp([{"id": i, "wrong": [{"lang": self.wrong, "why": "a place added"}]} for i in range(1, n + 1)])


def test_judge_stores_a_verdict_per_language(engine):
    _store_rows(engine, "name", SONAULI, GOOD, judged_ok=None)
    wanted = {"name": {SONAULI: {"kind": "highway project", "state": None}}, "place": {}, "title": {}}
    fj = FakeJudge("gu")
    st = ni.judge(engine, wanted, client=fj, budget_usd=1.0, use_batch=False, kinds=("name",), workers=1,
                  log=lambda *_: None)
    assert st["stored"] == 6 and len(fj.calls) == 1
    assert "gu: " + GOOD["gu"] in fj.calls[0]["messages"][0]["content"]
    with engine.connect() as conn:
        j = ni.load_judgements(conn)
    oks = {k[2]: v["ok"] for k, v in j.items()}
    assert oks["gu"] is False and all(v for l, v in oks.items() if l != "gu")
    # judged once: nothing to send again
    st2 = ni.judge(engine, wanted, client=fj, budget_usd=1.0, use_batch=False, kinds=("name",), workers=1,
                   log=lambda *_: None)
    assert st2["pending"] == 0 and len(fj.calls) == 1


def test_dump_and_import_carry_translations_and_judgements(engine, tmp_path):
    _store_rows(engine, "name", SONAULI, {"hi": GOOD["hi"]})
    p = tmp_path / "d.jsonl.gz"
    assert ni.dump(engine, p) == 2
    other = db.get_engine(f"sqlite:///{tmp_path / 'other.db'}")
    assert ni.import_file(other, p) == 2
    with other.connect() as conn:
        assert len(ni.load(conn)) == 1 and len(ni.load_judgements(conn)) == 1


def test_cut_texts_stay_english_and_rejected_ones_are_not_exported(monkeypatch):
    files = {"projects.min.json": {"rows": [
        {"name": "Works at Elevated Stations of Pune Metro Rail Proj…", "state": "Maharashtra"},
        {"name": "Bihar - UP road", "states": ["Bihar", "Uttar Pradesh"], "districts": ["Ballia"]},
    ]}}
    got = ni.collect(files)
    assert "Works at Elevated Stations of Pune Metro Rail Proj…" not in got["name"]
    assert got["place"]["Ballia"]["state"] is None
    monkeypatch.setattr(ni, "rejected", lambda: frozenset({("hi", "Bihar - UP road")}))
    why = ni.Counter()
    assert not ni._judged_ok(None, "name", "Bihar - UP road", "hi", "x", why)
    assert ni._judged_ok(None, "name", "Bihar - UP road", "mr", "x", why)


def test_rejected_file_parses():
    assert len(ni.rejected()) >= 12


def test_place_state_is_voted():
    files = {"projects.min.json": {"rows": [
        {"name": "a", "state": "Haryana", "constituencies": ["North East Delhi"], "districts": ["Ballia"]},
        {"name": "b", "state": "Delhi", "constituencies": ["North East Delhi"]},
        {"name": "c", "state": "Bihar", "districts": ["Ballia"]},
    ]}, "tenders/index.json": {"states": [{"name": "Uttar Pradesh", "districts": ["Ballia"]}]}}
    got = ni.collect(files)["place"]
    assert got["North East Delhi"]["state"] == "Delhi" and got["Ballia"]["state"] == "Uttar Pradesh"


def test_newest_counting_verdict_decides(engine):
    _store_rows(engine, "name", SONAULI, {"hi": GOOD["hi"]}, judged_ok=None)
    key = ("name", ni.text_hash(SONAULI), "hi", ni._jhash(ni.ascii_digits(GOOD["hi"])))
    row = {"kind": "name", "source_hash": key[1], "lang": "hi", "text_hash": key[3], "model": "m", "input_tokens": 0,
           "output_tokens": 0, "batch_id": None, "created_at": db.now_iso()}
    ni._store_judgements(engine, [{**row, "judge_version": ni.JUDGE_ACCEPTED[0], "ok": 0, "why": "strict"}])
    with engine.connect() as conn:
        assert ni.load_judgements(conn)[key]["ok"] is False
        older = ni.load_judgements(conn, ni.JUDGE_ACCEPTED[0])
    ni._store_judgements(engine, [{**row, "judge_version": ni.JUDGE_ACCEPTED[-1], "ok": 1, "why": None}])
    with engine.connect() as conn:
        assert ni.load_judgements(conn)[key]["ok"] is True
        store = ni.load(conn)
    wanted = {"name": {SONAULI: {"kind": "highway project", "state": "Uttar Pradesh"}}}
    # the refused-by reading only takes what the older version refused and the current one has not read
    assert ni.judge_units(store, wanted, {}, ("name",), refused=older)
    assert not ni.judge_units(store, wanted, {key: {"ok": True}}, ("name",), refused=older)
