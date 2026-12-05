"""Readable tender titles (tender_titles.py): the rule-based cleanup, the check, the choice, the LLM step (mocked)."""

import json
from types import SimpleNamespace

import pytest

from infra_tracker import db, names, title_mask, tender_titles as tt

CG = "जोबा मुख्य मार्ग रुद्रसेन से dongriguda karanjipani marg lenght 7.175 me DGPS सर्वे कार्य"
CG_EN = "DGPS survey of the Joba main road, Rudrasen to Dongriguda–Karanjipani road, length 7.175"
CG_HI = "जोबा मुख्य मार्ग, रुद्रसेन से डोंगरीगुडा–करंजीपानी मार्ग, लंबाई 7.175 में DGPS सर्वे कार्य"
MARK = names.MARKER


# ---------------------------------------------------------------------------------------------- the rules
@pytest.mark.parametrize("official, expected", [
    ("SR OF JAHANGEERPUR SAMPARK MARG", "Special repair of Jahangeerpur sampark marg"),
    ("CONSTRUCTION OF C.C. ROAD FROM ANANDPUR ROAD TO KRISHNA CONVENT SCHOOL AT WARD NUMBER 01 LATERI",
     "Construction of CC road from Anandpur road to Krishna convent school at ward number 01 Lateri"),  # rules: common words in lower case
    ("Imp. By Pdg. Wdg. and Stg. of Jagsi to Gangana road (Road ID-6184) in Sonepat Distt.",
     "Improvement by providing widening and strengthening of Jagsi to Gangana road (Road ID-6184) in Sonepat district"),
    ("Name of work: 4L of Rishikesh Bypass Pkg-2 from Km. 12.300 to Km 15.000",
     "Four-lane of Rishikesh Bypass package-2 from km 12.300 to km 15.000"),
    ("Specail Repair Work on Amrawati Mohlai Road km 6/4 PART 01", "Special Repair Work on Amrawati Mohlai Road km 6/4 PART 01"),
    ("Repairing of link road bijahipul to kanchausi bazar", "Repairing of link road Bijahipul to Kanchausi bazar"),
    (f"CONST. OF CC ROAD {MARK} HOUSE TO NAGAR NIGAM COLONY", f"Construction of CC road {MARK} house to nagar nigam colony"),
    ("Annual Maintenance of sector- 80, 81 ,83, 84", "Annual Maintenance of sector- 80, 81, 83, 84"),
])
def test_clean_en(official, expected):
    assert tt.clean_en(official) == expected
    assert tt.problems(official, expected, "en") == []


def test_clean_en_keeps_devanagari_and_numbers():
    s = "चारामा-किशनपुरी मार्ग (चारामा-कोरर ) के किमी 2/2 मे जंकसन इमपरोवमेंट कार्य ।"
    assert tt.clean_en(s) == "चारामा-किशनपुरी मार्ग (चारामा-कोरर) के किमी 2/2 मे जंकसन इमपरोवमेंट कार्य"
    assert tt.numbers("from Ch.31.50 to 33.10, Rs 4,77,00,000") == tt.numbers("chainage 31.50 to 33.10, Rs 47700000")


def test_numbers_read_lanes_ordinals_and_devanagari_digits():
    assert tt.numbers("4L road, 3rd call") == tt.numbers("four-lane road, third call")
    assert tt.numbers("(3rd Call)") == tt.numbers("(तीसरी कॉल)")
    assert tt.numbers("किमी ७.१७५") == tt.numbers("km 7.175")


def test_skeletons_match_across_scripts():
    for lat, dev in (("Rudrasen", "रुद्रसेन"), ("Charama", "चारामा"), ("Dongriguda", "डोंगरीगुडा"), ("Sadak", "सड़क")):
        assert tt._close(tt.skeleton(lat), tt.skeleton(dev)), (lat, dev)


# ---------------------------------------------------------------------------------------------- the check
def test_good_rewrites_pass():
    assert tt.problems(CG, CG_EN, "en") == []
    assert tt.problems(CG, CG_HI, "hi") == []


@pytest.mark.parametrize("bad, why", [
    (CG_EN.replace("7.175", "7.18"), "numbers"),                                   # rounded
    (CG_EN.replace(", length 7.175", ""), "numbers"),                              # dropped
    (CG_EN + " (2 km)", "numbers"),                                                # added
    (CG_EN.replace("Rudrasen", "Raipur"), "names lost"),                            # a name replaced
    (CG_EN.replace("Joba main road", "main road"), "names lost"),                   # a name dropped
    (CG_EN + " in Kondagaon district", "names added"),                              # a place added
    (CG_EN.replace("DGPS survey", "Construction"), "work"),                         # survey became construction
    (CG_EN.replace("DGPS", "GPS"), "abbreviation"),                                 # a short form changed
    (CG_HI, "script"),                                                              # Hindi as the English title
])
def test_bad_rewrites_fail(bad, why):
    assert any(p.startswith(why) for p in tt.problems(CG, bad, "en")), tt.problems(CG, bad, "en")


def test_marker_and_unlisted_abbreviations_stay():
    o = f"C/O Tile lane from Main road to H/O {MARK} and R/R of drain"
    assert tt.problems(o, f"Construction of tile lane from main road to the house of {MARK} and R/R of drain", "en") == []
    assert any(p == "marker" for p in tt.problems(o, "Construction of tile lane from main road to a house and R/R of drain", "en"))
    assert any(p.startswith("abbreviation R/R") for p in
               tt.problems(o, f"Construction of tile lane from main road to the house of {MARK} and repair of drain", "en"))


def test_hindi_words_in_latin_letters_are_not_names():
    o = "Sr of Nakahara Khandev marg se Ghagharpara Nahar tak link road"
    assert tt.problems(o, "Special repair of the link road from Nakahara Khandev road to Ghagharpara Nahar", "en") == []
    assert tt.name_tokens(o) == ["Nakahara", "Khandev", "Ghagharpara"]  # nahar (canal) is a word


# ---------------------------------------------------------------------------------------------- the choice
def test_readable_prefers_a_checked_rewrite_then_rules():
    r = tt.readable(CG, {"en": CG_EN, "hi": CG_HI})
    assert (r["en"], r["hi"], r["by"]) == (CG_EN, CG_HI, {"en": "llm", "hi": "llm"})
    r = tt.readable(CG, {"en": CG_EN.replace("7.175", "7.18"), "hi": CG_HI.replace("रुद्रसेन", "रायपुर")})
    assert r["en"] is None and r["by"]["en"] is None  # Devanagari official: no rule-based English
    assert r["hi"] is None and "numbers" in r["why"]["en"][0] and "names lost" in r["why"]["hi"][0]
    o = "चारामा-किशनपुरी मार्ग (चारामा-कोरर ) के किमी 2/2 मे जंकसन इमपरोवमेंट कार्य ।"
    r = tt.readable(o, None)  # the Devanagari title itself, spacing tidied
    assert r["by"]["hi"] == "rules" and r["hi"].endswith("इमपरोवमेंट कार्य")
    o = "SR OF JAHANGEERPUR SAMPARK MARG KM 2 TO 4.500"
    r = tt.readable(o, {"en": "Special repair of the Jahangeerpur link road, km 2 to 4.5", "hi": ""})
    assert r["by"] == {"en": "rules", "hi": None}
    assert r["en"] == "Special repair of Jahangeerpur sampark marg km 2 TO 4.500".replace("TO", "to")
    assert tt.plain_field(r) == {"en": r["en"]}
    assert tt.plain_field(tt.readable("Special repair work of Partapur to Lohlara link road", None)) is None


def test_gates_keep_the_marker_in_title_plain():
    row = {"tender_id": "x", "title": f"Road to {MARK} house", "title_plain": {"en": f"Road to the house of {MARK}"}}
    out = names.sanitize_tree({"rows": [row]}, tender_titles=True)
    assert out["rows"][0]["title_plain"]["en"] == f"Road to the house of {MARK}"
    masked = title_mask.mask_export({"rows": [{**row, "title_plain": {"en": "Road from the house of Shri Ram Lal to X"}}]},
                                    every_title=True)
    assert "Ram Lal" not in json.dumps(masked)


# ---------------------------------------------------------------------------------------------- the LLM step (mocked)
def _resp(items, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=json.dumps({"items": items}))],
                           usage=SimpleNamespace(input_tokens=3000, output_tokens=200))


class FakeClient:
    def __init__(self, fail_first=False):
        self.calls = []
        self.fail_first = fail_first
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        if self.fail_first and len(self.calls) == 1:
            return _resp([], stop="max_tokens")
        titles = [line.split(". ", 1)[1] for line in kw["messages"][0]["content"].splitlines()[1:]]
        return _resp([{"id": i, "en": tt.clean_en(t), "hi": ""} for i, t in enumerate(titles, 1)])


def _seed(engine, titles):
    with engine.begin() as conn:
        for i, t in enumerate(titles):
            db.upsert(conn, db.tenders, {"tender_id": f"t{i}", "source": "gepnic_up", "title": t}, ["tender_id"])
            db.upsert(conn, db.tender_meta, {"tender_id": f"t{i}", "portal": "up", "sector": "road", "kind": "works"},
                      ["tender_id"])
        db.upsert(conn, db.tenders, {"tender_id": "n", "source": "gepnic_up", "title": "Painting of a school"}, ["tender_id"])
        db.upsert(conn, db.tender_meta, {"tender_id": "n", "portal": "up", "sector": "non_transport", "kind": "works"},
                  ["tender_id"])


def test_rewrite_pending_sends_each_title_once_and_routes_hindi_to_sonnet(engine):
    titles = ["SR OF DAYALPUR TO MIRZAPUR ROAD", "Gram Kheri me Badi mata se Kalka mata tak CC road nirman karya", CG]
    _seed(engine, titles)
    fc = FakeClient()
    st = tt.rewrite_pending(engine, client=fc, budget_usd=1.0, use_batch=False, workers=1, log=lambda *_: None)
    assert st["stored"] == 3 and st["failed_requests"] == 0
    models = sorted(c["model"] for c in fc.calls)
    assert models == [tt.MODEL_EN, tt.MODEL_HI]  # the English title alone; the two Hindi ones together
    assert all(c["output_config"]["format"]["type"] == "json_schema" for c in fc.calls)
    assert tt.pending(engine) == []  # the non-transport title is never sent
    again = tt.rewrite_pending(engine, client=fc, budget_usd=1.0, use_batch=False, log=lambda *_: None)
    assert again["pending"] == 0 and len(fc.calls) == 2
    with engine.connect() as conn:
        res = tt.readable_all(conn, titles)
    assert res[titles[0]]["en"] == "Special repair of Dayalpur to Mirzapur road"


def test_rewrite_pending_splits_a_cut_answer_and_keeps_to_the_budget(engine):
    titles = [f"SR OF VILLAGE{i} ROAD" for i in range(4)]
    _seed(engine, titles)
    fc = FakeClient(fail_first=True)
    st = tt.rewrite_pending(engine, client=fc, budget_usd=1.0, use_batch=False, workers=1, log=lambda *_: None)
    assert st["failed_requests"] == 1 and st["stored"] == 4 and len(fc.calls) == 3
    _seed(engine, titles + [f"SR OF TOWN{i} ROAD" for i in range(100)])
    st = tt.rewrite_pending(engine, client=FakeClient(), budget_usd=0.0005, use_batch=False, log=lambda *_: None)
    assert st["stored"] < 100 and "budget" in st["stopped"]


def test_dump_and_import_carry_rewrites_to_another_database(engine, tmp_path):
    titles = ["SR OF DAYALPUR TO MIRZAPUR ROAD"]
    _seed(engine, titles)
    tt.rewrite_pending(engine, client=FakeClient(), budget_usd=1.0, use_batch=False, log=lambda *_: None)
    path = tmp_path / "rewrites.jsonl"
    assert tt.dump(engine, path) == 1
    other = db.get_engine(f"sqlite:///{tmp_path / 'other.db'}")
    _seed(other, titles)
    assert tt.pending(other) == titles
    assert tt.import_file(other, path) == 1 and tt.pending(other) == []
