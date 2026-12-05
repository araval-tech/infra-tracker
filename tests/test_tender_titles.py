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
    ("Repairing of link road bijahipul to kanchausi bazar", "Repairing of link road bijahipul to kanchausi bazar"),
    ("IMPROVEMENT OF LAKHANA ROAD OR2407 AND POINR ROAD OR24ADB07", "Improvement of Lakhana road OR2407 and Poinr road OR24ADB07"),
    ("3. AUCTION FOR A2 BLOCK PLOT 32", "3. Auction for A2 block plot 32"),
    ("SR OF BNK KM-5 TO NEWSA LINK ROAD", "Special repair of BNK km 5 to Newsa link road"),
    ("M A I N T E N A N C E W O R K S O F THAZHATHANGADI ROAD", "M A I N T E N A N C E W O R K S O F Thazhathangadi road"),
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
    # a title written in Hindi: its English rewrite is not shown (EN_FROM_HINDI), its Hindi one is
    r = tt.readable(CG, {"en": CG_EN, "hi": CG_HI})
    assert (r["en"], r["hi"], r["by"]) == (None, CG_HI, {"en": None, "hi": "llm"})
    r = tt.readable(CG, {"en": CG_EN, "hi": CG_HI}, en_from_hindi=True)
    assert (r["en"], r["hi"], r["by"]) == (CG_EN, CG_HI, {"en": "llm", "hi": "llm"})
    r = tt.readable(CG, {"en": CG_EN.replace("7.175", "7.18"), "hi": CG_HI.replace("रुद्रसेन", "रायपुर")}, en_from_hindi=True)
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


# ---------------------------------------------------------------------------------------------- private names
@pytest.mark.parametrize("title, gone, kept", [
    ("Repair work on the approach road from Salkhan railway crossing passing by Gulab Patels house up to the main canal",
     ["Gulab"], ["Salkhan", "main canal"]),
    ("Construction work of C.C. Road at ward no 33 acharya colony Road dalchand ahirwar house vidisha", ["dalchand"],
     ["acharya colony", "vidisha"]),
    ("Gram Sabha Kolhua ke Tola Mathiya me Ramdhani ke Ghota se Pitch Road tak C.C. Road Nirman Karya", ["Ramdhani"],
     ["Kolhua", "Pitch Road"]),
    ("Niwati Khera me Hori lal ke Gonda se Om Prakash Kuril ke Goadha tak Interlocking", ["Hori", "Kuril"], ["Niwati Khera"]),
    ("W-32 CC ROAD WITH CC DRAIN WORK DEVENDRA JAIN TO RAMLAKHAN BHADORIA VIRENDRA SHIVHARE GALI",
     ["DEVENDRA", "RAMLAKHAN"], ["W-32", "GALI"]),
    ("CONSTRUCTION OF W.M.M ROAD RAMSUMER HOUSE TO [name withheld] HOUSE AT WARD NO.12", ["RAMSUMER"], ["WARD NO.12"]),
    ("Construction of CC Road From Vikky jain to Narmada Bansal in ward no 01", ["Vikky", "Bansal"], ["ward no 01"]),
    ("Construction of a road from Nipaniya, passing by Siyaram tubewell and Balaray Yadav tubewell up to Bahadura",
     ["Siyaram", "Balaray"], ["Nipaniya", "Bahadura"]),
    ("(Molik Nidhi) Construction of CC Road at Pappu Parihar Wali Gali. Zone No.03", ["Pappu"], ["Wali Gali", "Zone No.03"]),
    ("Gram Panditpur me Pulia se Shiv Prasad Pandey, Nand Kumar, Ram Lal ke ghar tak Interlocking", ["Pandey", "Nand"],
     ["Gram Panditpur", "Pulia"]),
])
def test_more_private_names_are_withheld(title, gone, kept):
    m = title_mask.mask(title)
    assert MARK in m and title_mask.mask(m) == m, m
    assert not any(g in m for g in gone), m
    assert all(k in m for k in kept), m


@pytest.mark.parametrize("title", [
    "Construction of road from Patel Nagar to Gandhi Marg via Rajiv Gandhi Setu",
    "Widening of road from Jain Mandir to Agrawal Dharamshala",
    "(i) Barahet Road to Prem Singh Ka Pura Road L. 2.53 k.m.",
    "Special repair work of Bhirwa to Nizam Chaudhary Deeh Link Road",
    "Special Repair work from Bas Risal, Malipur Basdanti Marg to Garhi Rathore link road.",
    "Construction of Parking Shed and paver block road at AEE Machhrouli Residence,Jhajjar",
    "Cement Concrete Work on Road from Ganesh Nagar Lane to Ghanshyam Verma Ji Lane in Ward No. 77",
    "Cement Concrete Work on Backlines at Mishra Wala Road and Loha Gate Road in Ward No. 02",
    "Nigam Nidhi Construction C.C. Road At Pacchipada Hanuman Dairy wali Gali. Zone No. 04.",
    "Construction of CC Road from Harisingh Patel to Jaiswal Dairy",  # the dairy stays (the person does not)
])
def test_places_named_after_people_stay(title):
    m = title_mask.mask(title)
    for w in ("Patel Nagar", "Gandhi Marg", "Rajiv Gandhi Setu", "Jain Mandir", "Agrawal Dharamshala", "Prem Singh Ka Pura",
              "Nizam Chaudhary Deeh", "Garhi Rathore", "AEE Machhrouli", "Ghanshyam Verma Ji Lane", "Mishra Wala Road",
              "Hanuman Dairy", "Jaiswal Dairy"):
        if w in title:
            assert w in m, (w, m)


# ---------------------------------------------------------------------------------------------- relations
@pytest.mark.parametrize("official, display, lang, why", [
    ("Repairing of Link Road Lauhvan khaki baba to keshav dham hote huye naglakaji.",
     "Repair of link road Lauhvan Khaki Baba to Keshav Dham via Naglakaji", "en", "via changed"),
    ("New Construction of [name withheld] house to [name withheld] house hote hue Dariba-Dalmau Link Road",
     "New construction of link road from [name withheld] house to [name withheld] house via Dariba-Dalmau", "en", "via changed"),
    ("Special Repair HHAAJ Marg Ke Km-38 SE Sultanpur Ghosh Sampark Marg",
     "Special repair of HHAAJ road from km 38 to Sultanpur Ghosh link road", "en", "km relation changed"),
    ("Special repair Rampur kharahanta prathmik vidyalay jokahi to bay pass link road",
     "रामपुर खरहंता प्राथमिक विद्यालय से जोकाही बाईपास संपर्क मार्ग की विशेष मरम्मत", "hi", "side changed"),
    ("Construction work of C.C. Road at ward no 33 acharya colony Road dalchand ahirwar house vidisha",
     "Construction of C.C. road at ward no. 33, Acharya Colony road to Dalchand Ahirwar house, Vidisha", "en", "relation added"),
    ("Janpad Basti Me Basti Mahason Road to Mahason Tiraha Par Sadak Suraksha Ka Karya",
     "Road safety work at Mahason Tiraha on Basti Mahason Road in Janpad Basti", "en", "relation lost"),
    ("Kachhwaha purva sampark marg ki marammat", "Repair of Kachhwaha east link road", "en", "names lost"),
])
def test_relations_are_checked(official, display, lang, why):
    assert any(p.startswith(why) for p in tt.problems(official, display, lang)), tt.problems(official, display, lang)


@pytest.mark.parametrize("official, display, lang", [
    ("Repairing of Link Road Lauhvan khaki baba to keshav dham hote huye naglakaji.",
     "Repair of link road from Lauhvan Khaki Baba via Keshav Dham to Naglakaji", "en"),
    ("Repairing of Link Road Lauhvan khaki baba to keshav dham hote huye naglakaji.",
     "लौहवन खाकी बाबा से केशव धाम होते हुए नगलाकाजी तक संपर्क मार्ग की मरम्मत", "hi"),
    ("Special Repair HHAAJ Marg Ke Km-38 SE Sultanpur Ghosh Sampark Marg",
     "HHAAJ मार्ग के किमी 38 से सुल्तानपुर घोष संपर्क मार्ग की विशेष मरम्मत", "hi"),
])
def test_faithful_relations_pass(official, display, lang):
    assert tt.problems(official, display, lang) == []


def test_prune_deletes_rewrites_of_titles_no_tender_has(engine):
    titles = ["SR OF DAYALPUR TO MIRZAPUR ROAD", "Repair of road from the house of Shri Ram Lal Verma to the canal"]
    _seed(engine, titles)
    tt.rewrite_pending(engine, client=FakeClient(), budget_usd=1.0, use_batch=False, log=lambda *_: None)
    with engine.begin() as conn:  # a rewrite stored under a title as it read before it was masked
        db.upsert(conn, db.tender_title_rewrites, {"title_hash": tt.title_hash(titles[1]), "prompt_version": tt.PROMPT_VERSION,
                                                    "model": "m", "en": "Repair from Ram Lal Verma's house", "hi": None},
                  ["title_hash", "prompt_version"])
    assert tt.prune(engine) == 1
    with engine.connect() as conn:
        assert {r.en for r in conn.execute(db.tender_title_rewrites.select())} == {
            "Special repair of Dayalpur to Mirzapur road", tt.clean_en(title_mask.mask(titles[1]))}
