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
    ("Construction of R.C.C drain from behind Vijay Gupta hous to culvert near the bus stand", ["Vijay"], ["behind", "hous"]),
    ("W-05 C.C ROAD MUNNA DHAKRE TO SHIV DEVI HOUSE AND HARI SHANKAR HOUSE TO NAALE TAK", ["HARI"], ["NAALE TAK"]),
    ("Repair of Lane Drain from PWD Road NHO of Mohd Iqbal Rather to the main road", ["Iqbal"], ["PWD Road NHO of"]),
    ("up to the area beyond Satyadev Gupta's orchard", ["Satyadev"], ["the area beyond"]),
    ("from Mohalla Wajidpur South Jagdish Srivastava's house to Police Line lane", ["Jagdish"], ["Mohalla Wajidpur South"]),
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


@pytest.mark.parametrize("title", [
    # offices, states, institutions, squares and villages: the readable titles read these better than the official
    # ones, and nothing of them may be withheld (verify-pr45b)
    "Internal road in the campus of Central Training Institute, Jharkhand Home Guard, Dhurwa, Ranchi",
    "Road through the club house up to the District Development Officer's residence, length 511 m.",
    "Special repair of the connecting road from the GM's bungalow to the Officers Club",
    "Repair of the approach road extending up to the Pradhan's village head's house",
    "Retaining wall at km 1 from Chauradev Marg, Pradhan's house to Ludhani border",
    "CC road and drain work from Station Road to M.S. Chauhan degree college, Mainpuri",
    "CC road and drain work from Station Road to MS Chauhan Degree College, Mainpuri",
    "Construction of link road, Mohalla Late Haji Shafi, Halqa Ward No. 2, Panchayat Ujhan",
    "Construction Of CC Road From Katiya Bakhal To Jhula Chok Yadav Dharmshala Under Ward-31",
    "Special repair of the road from Pan Baba passing through Ahirauli Tiwari to Baragaon",
    "Providing PVC pipe in Moh. Bhardwaj wali Gali in ward No. 14",
    "Interlocking tiles on the road from Rajesh Rawat Memorial to Mulla Chowk",
    "Special repair at km 1-350 of the connecting road to Machhariya Daljit Kunwar Khas Tola",
    "आउटलेट RD 6800-TR दरियावाला सब Mr पर जलमार्ग का विस्तार",
    "Road signage from Mithaiwala Crossing to Manoj Pandey Crossing near the old bridge",
    "CC nala at Beti Bachao Chouraha Pradeep Jain to the main road",
])
def test_offices_places_and_hindi_words_are_not_withheld(title):
    m = title_mask.mask(title)
    for w in ("Jharkhand", "District Development Officer", "GM's", "Pradhan's village head's", "Pradhan's house",
              "Degree College", "degree college", "Mohalla Late Haji Shafi", "Jhula Chok", "Ahirauli Tiwari", "Moh.",
              "Rajesh Rawat Memorial", "Daljit Kunwar Khas Tola", "जलमार्ग", "Manoj Pandey Crossing", "Beti Bachao Chouraha"):
        if w in title:
            assert w in m, (w, m)
    assert "Moh. " + MARK in title_mask.mask("Providing PVC pipe in Moh. Bhardwaj wali Gali in ward No. 14")


# ------------------------------------------------------------------------- son / wife / daughter of, J&K short forms
# (all names invented)
@pytest.mark.parametrize("title, gone, kept", [
    # S/O, W/O, D/O between two names, any case, with or without dots and spaces
    ("C/o road with metaling and lining wall from main to Ravi Kumar S/O Mohan Lal at Abadpora",
     ["Ravi", "Mohan", "S/O"], ["C/o road", "from main to", "at Abadpora"]),
    ("Road from the house of Sita Devi w/o Ram Prasad to the main road", ["Sita", "Prasad", "w/o"],
     ["to the main road"]),
    ("Lane near Ravi Kumar s / o Mohan Lal in ward 4", ["Ravi", "Mohan"], ["in ward 4"]),
    ("LANE NEAR RAVI KUMAR S/O. MOHAN LAL IN WARD 4", ["RAVI", "MOHAN"], ["IN WARD 4"]),
    # the first name withheld already, the parent's not; and the names listed after "and others,"
    ("C/o road from main to [name withheld] S/O Gh. Mohan Bhat at Abadpora", ["Mohan", "Bhat", "S/O"], ["at Abadpora"]),
    ("CC path near house of [name withheld] to Ravi Kumar Khan D/O Mohan Khan and others,Suresh Khan Ramesh khan and "
     "others at Kashpot", ["Ravi", "Mohan", "Suresh", "Ramesh"], ["near house of", "and others at Kashpot"]),
    ("Foot bridge on the land of [name withheld]/B, W/O sunita D/B. under the village of Hezamara",
     ["sunita", "W/O", "/B"], ["on the land of", "under the village of Hezamara"]),
    ("Path near house of [name withheld] and [name withheld] S/o Ravi Kumar R/o Neeru Tulail", ["Ravi"],
     ["R/o Neeru Tulail"]),
    # NHO (near house of) without "of"; "to House <name>"; H/O, H/o., L/O, NLO and a bare HO with a name
    ("Construction of steps lane NHO Ravi Kumar Sofi ward no 5 Hollin", ["Ravi", "Sofi"],
     ["lane NHO", "ward no 5 Hollin"]),
    ("Repair of drain from PWD Road NHO of [name withheld] to House Abdul Rahim Bhat, ward no. 4", ["Rahim", "Bhat"],
     ["to House", "ward no. 4"]),
    ("Construction of R-Wall near L/O Ab. Rafiq Check Chandergair opposite culvert.", ["Rafiq"],
     ["L/O", "Check Chandergair opposite culvert"]),
    ("CC ROAD WORK IN Bajaar chouk from HO Ravi kaka HO Pawar AT WARD 3", ["Ravi", "Pawar"], ["AT WARD 3"]),
    ("Lane from Main road to H/o. Ab. Rafiq Sofi to Tariq Ahmad Qazi at Pati", ["Rafiq", "Tariq"],
     ["Main road", "at Pati"]),
    # the other end of the stretch, beside a withheld name ("near house of [X] to <name>"), or the rest of that name
    ("C/O tile path from H/O [name withheld] to Ali Rahman at Dargund", ["Ali", "Rahman"], ["at Dargund"]),
    ("Path from the house of [name withheld] to Rafiq Ah Dar Awantipora.", ["Rafiq", "Dar "], ["Awantipora"]),
    ("C/O link road from Mukesh to [name withheld] house Bhalot km 0/00 to 0/200", ["Mukesh"], ["house Bhalot"]),
    ("Tile path near house of [name withheld] Tariq Bhat at Bangran", ["Tariq", "Bhat"], ["at Bangran"]),
    ("Mandir ke Nikat se Ravi Gupta avam Shyam [name withheld] ke awas tak", ["Gupta", "avam Shyam"], ["ke awas tak"]),
    ("Tiled lane from Gh Rafiq Ud Din Shah to Tariq Ud Din Sofi.", ["Rafiq", "Tariq"], ["Tiled lane from"]),
    ("Road from Ramgarh to Upper Dhar upto Ex Havaldar Mohd Tariq at village Dhar", ["Tariq"],
     ["Ex Havaldar", "at village Dhar"]),
    ("Lane and drain from the house of Retired Master to Sh. Ravi Chand Ji Ward no 21 Udhampur", ["Ravi"],
     ["Retired Master", "Ward no 21 Udhampur"]),
])
def test_kin_and_short_forms_are_withheld(title, gone, kept):
    m = title_mask.mask(title)
    assert MARK in m and title_mask.mask(m) == m, m
    assert not any(g in m for g in gone), m
    assert all(k in m for k in kept), m


# the verifier's re-scan of the stored titles (names invented)
@pytest.mark.parametrize("title, gone, kept", [
    # a resident's house, plot, field or farm in the ward lists, after a drain / road / school word, Mandal a surname
    ("W-24 CONSTRUCTION OF C.C. ROAD WITH DRAIN RAVI YADAV HOUSE TO TALIYA TAK", ["RAVI"],
     ["WITH DRAIN", "TALIYA TAK"]),
    ("CONSTRUCTION OF PAVER BLOCK ROAD FROM MAIN ROAD TO SURESH MANDAL HOUSE IN WARD NO-09", ["SURESH", "MANDAL"],
     ["HOUSE IN WARD NO-09"]),
    ("Construction of Pcc Road in Ward No 01 From H/O Ravi Mandal To Dhanhar Basti", ["Ravi"], ["To Dhanhar Basti"]),
    ("Road from Konch Road Sita Devi plot towards Mohan Narayan plot", ["Sita", "Mohan"], ["Konch Road"]),
    ("Road passing by Mohan Singhs field up to the village", ["Mohan"], [MARK + "'s field", "up to the village"]),
    ("Road from Mukeshs field on the PWD Road towards the canal", ["Mukesh"], ["field on the PWD Road"]),
    ("Repair of the road to the house of Sh. Mela Singh and others in Tehsil Una", ["Mela"], ["and others"]),
    # names at the ends of a stretch in a title that lists residents; via / towards / near with a given name
    ("Construction of CC Road from [name withheld] to Sumit Rathi in ward 25", ["Sumit"], ["in ward 25"]),
    ("Paver block at ward 05 Vinod Rathod to Tower Chok", ["Vinod"], ["Tower Chok"]),
    ("PCC road from [name withheld] house via Ravi Kumar Sinha toward Bagaan Road", ["Ravi"], ["Bagaan Road"]),
    ("Pakki sadak Ravi Singh ke [name withheld] ke ghar tak", ["Ravi"], ["ke ghar tak"]),
    ("Road at Govardhan Colony Mohan Tailor Wali Gali, Ward No. 20", ["Mohan"], ["Govardhan Colony", "Wali Gali"]),
    ("CC road ward-24 Mintu ke Bagiche se Main Road", ["Mintu"], ["ke Bagiche se Main Road"]),
    # professional and service titles, Shri with one given name, son of, properties of
    ("CC road from Dr. Ravi Gupta house to the main road", ["Ravi", "Gupta"], ["house to the main road"]),
    ("CC road near Captain Mohan Singh Rawat house", ["Mohan"], ["Captain"]),
    ("Cover for the drain in the presence of Advocate Ravi Ji.", ["Ravi"], ["Advocate"]),
    ("Kharanja road from field of [name withheld] of Shri Harminderpal towards the field", ["Harminderpal"],
     ["towards the field"]),
    ("Road at Lohar Gali Ravi Singh son of Mohan Singh and others", ["Ravi", "Mohan"], ["Lohar Gali", "and others"]),
    ("Road near the properties of Ravi Dutt Joshi, Mohan Lal Pant and others in Haripur", ["Ravi", "Mohan"],
     ["and others in Haripur"]),
    ("Interlocking via Shri Ravi, Shiv Mandir, [name withheld] to the canal", ["Ravi"], ["Shiv Mandir", "the canal"]),
])
def test_resident_lists_are_withheld(title, gone, kept):
    m = title_mask.mask(title)
    assert MARK in m and title_mask.mask(m) == m, m
    assert not any(g in m for g in gone), m
    assert all(k in m for k in kept), m


@pytest.mark.parametrize("title", [
    # C/o construction of, S/o supply of, R/o repair of, D/o development of, M/o maintenance of, P/L, S/F
    "Up-grade (Widening and raising of footpath, C/o New Gazebos, S/o benches, c/o entry gate) of park, sector 4",
    "D/o Village (C/o C.C. Road and Repair of Drain in Sadarpur Colony in Village Sadarpur) Noida",
    "M/o Road (D/o Shramik Kunj Sector-66) Noida",
    "D/O GREEN BELT (C/O OF KACCHA FOOTPATH) IN GREEN BELT SECTOR-137.NOIDA",
    "D/o and M/o Village (Maintenance of C C Roads and Drain Work in Village Momnanthal) Noida",
    "R/o Ambulance road from Baloti bridge to Village Rakkar in GP Sihotu",
    "R/O (Repair of) Restoration of rain damages on Tikken road Km 0/0 to 16/100",
    "M/o Village (P/L CC Pavement Road and MS Jaal in Jatav Mohalla Village Hazipur) Noida",
    "D/o Green Belt (S/F of MS Grill parallel to Elevated Road in Sector-53) Noida.",
    "Bolero vehicle for use of govt. work to S.D.O. P.W.D. Sub Division Mandsaur for 12 month",
    # NHO / HO in NHAI and office use, with no name after it
    "IE for 4L pkg2 of Indore L9.00 Km in MP NHO TL35.630km",
    "Widening of highway to 4 lane with paved shoulder under NHO on BOT (Toll) in the State of Bihar",
    "C/O lane near HO building at Srinagar",
    # places, temples, shops and blocks named after people, next to a withheld name or a route word
    "Construction of Elevated Road starting from Sarai Kale Khan to Mayur Vihar, New Delhi",
    "Construction of Bridge from Kundal Shah to Aloosa",
    "Road safety works on the M.B Road to Ginaura Sheikh",
    "Cement Concrete Work from [name withheld] House to Shreyanshnath Apartment in Ward No. 47",
    "CONSTRUCTION OF P.C.C ROAD FROM [name withheld] HOUSE TO MAUNI BABA AASHRAM IN WARD NO-02",
    "Construction Of Parking From Maa Chandi Devi Ropeway To Bus Stop",
    "W-14 CONSTRUCTION OF C.C. ROAD WITH DRAIN [name withheld] TO TARUN VATIKA BYA SADAK CORNER",
    "Construction of an RCC drain from Meal Road to Ravi Agro in Ward No. 10",
    "pmgsy se hastantarit simdi se kanda malla motor margh ke km 1 se 4.80 tak",
    "Annual maintenance on Jatkari road (portion Devi Dehra to Bakatpur) Km. 1/0 to 2/0",
    "Hotmixing of internal roads from Tito Junction via Thorlem Bhat to [name withheld] of Azossim",
    "C/O Tile lane from Shaban Shah Masjid to H/O [name withheld] and others at Beigh Mohalla",
    "Construction of road from Mobile School to Yograj Mohalla pyt Malurian",
    # hamlets, gardens, temples, halls, shops and words named after or looking like people
    "Special repair of the road to Mohan Lal ka Dera Link Road",
    "Special repair of the road to Bhagwan Das Chak in Govindpur",
    "Boundary wall at Mahadev Jharkhandi Plot Nos. 2 and 3",
    "Repair of Ramlila stage in Shri Ramlila Mela Ground at the bus stand",
    "Construction of CC road from Chandrashekhar Mandir to Radha Govind Garden",
    "Panchayat Bhavan to Pandit Dindayal Sabhagrah and Gothan",
    "Road from Ravi Gupta Aara Machine to the main road in Ward No. 05",
    "PMGSY road Charan Kalal Kass to Kalas Mohalla ward no 3",
    "Rural road to the Major Bridge in ward 4",
    "Hockey ground in the name of Major Dhyan Chand",
    "Gram Nalheda me Panchyat Ghar se road tak",
    "Construction of road to Kapoor Farm and residences in Kaladhungi",
    "Street lights: Prakash Vyavastha hetu near the temple, ward 2",
    "Lane via Shaheed Mohan Singh son of [name withheld] to the canal",
    "Vikas Khand Rampur me [name withheld] ke ghar se road",
    "CC road at Bhithiya Dr Mohan Pandey Clinic to the main road",
])
def test_short_forms_offices_and_places_stay(title):
    assert title_mask.mask(title) == title and not title_mask.masked(title)


# ---------------------------------------------------------------------------------------------- one set of names
@pytest.mark.parametrize("official, plain, gone", [
    ("Construction of CC Road from NH-55 to Prabhakar Biswalhouse Aandamunda under DMF",
     {"en": "Construction of CC road from NH-55 to Prabhakar Biswal house, Aandamunda, under DMF",
      "hi": "DMF के तहत NH-55 से आंदामुंडा में प्रभाकर बिस्वाल के मकान तक सीसी सड़क का निर्माण"},
     ["Prabhakar", "प्रभाकर", "बिस्वाल"]),
    ("Construction of Paver Road Gautam Kirana Store to K.K. Shukla house in Ward No. 01",
     {"en": "Construction of paver road from Gautam Kirana Store to K.K. Shukla house in Ward No. 01",
      "hi": "वार्ड सं. 01 में गौतम किराना स्टोर से के.के. शुक्ला के मकान तक पेवर सड़क का निर्माण"},
     ["Shukla", "शुक्ला", "के.के."]),
    ("Road from the Pradhan Mantri Road at Sumerpur passing by Fatte Singhs field up to Mansuriya village",
     {"en": "Road from the Pradhan Mantri road at Sumerpur passing by Fatte Singh's field up to Mansuriya village"},
     ["Fatte"]),
    ("Repair from PWD Road to House Abdul Rasheed Bhat, ward no. 4",
     {"en": "Repair from PWD road to the house of Abdul Rasheed Bhat, ward no. 4",
      "hi": "पीडब्ल्यूडी सड़क से अब्दुल रशीद भट के मकान तक मरम्मत, वार्ड सं. 4"},
     ["Rasheed", "रशीद", "भट"]),
])
def test_names_are_withheld_alike_in_every_form(official, plain, gone):
    title, tp = tt.withhold(official, plain)
    forms = [title, *tp.values()]
    assert len(tp) == len(plain), tp
    assert len({f.count(MARK) for f in forms}) == 1 and title.count(MARK) >= 1, forms
    assert not any(g in f for g in gone for f in forms), forms
    assert tt.withhold(title, tp) == (title, tp)  # idempotent: the export gate runs it again
    assert "Gautam Kirana Store" in title or "Gautam" not in official
    if "Singhs" in official:
        assert f"{MARK}'s field" in title


def test_a_readable_title_whose_name_cannot_be_found_is_dropped():
    official = "CC road 150 meters from Shoka Nagla Road to Ajay house"
    title, tp = tt.withhold(official, {"en": "CC road, 150 meters from Shoka Nagla road to Ajay house",
                                       "hi": "शोका नगला सड़क से अजय के मकान तक 150 मीटर सीसी सड़क"})
    assert MARK in title and tp["en"].count(MARK) == 1 and "hi" not in tp  # "Ajay" is too short to find in Devanagari
    assert tt.withhold("Road to Patel Nagar", {"en": "Road to Patel Nagar via the canal"}) == \
        ("Road to Patel Nagar", {"en": "Road to Patel Nagar via the canal"})
    assert tt._locate("Road from Ramnagar to Ramsingh Pura", "Ram") == []  # never a piece of another word
    assert tt._locate("Road from Lalji panikatirahakeghar se X", "Lalji Panikatiraha") == [(10, 28)]


def test_export_gate_and_check_hold_the_counts_together():
    from infra_tracker import tender_export
    row = {"tender_id": "x", "id": "up-1", "title": "Drain from behind Vijay Gupta hous to culvert",
           "title_plain": {"en": "Drain from behind Vijay Gupta house to the culvert", "hi": "विजय गुप्ता के मकान के पीछे से कलवर्ट तक नाला"}}
    out = title_mask.mask_export({"rows": [row]}, every_title=True)["rows"][0]
    assert "Vijay" not in json.dumps(out, ensure_ascii=False) and "विजय" not in json.dumps(out, ensure_ascii=False)
    assert tender_export._marker_check("f", out) == []
    bad = {**out, "title": "Drain from behind Vijay Gupta hous to culvert"}
    assert tender_export._marker_check("f", bad)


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
    ("SR ON SHIKOHABAD BHOGAON ROAD KM 57 TO NAGLA MANGALI ROAD",
     "शिकोहाबाद–भोगांव मार्ग की विशेष मरम्मत, किमी 57 से नगला मंगली मार्ग", "hi", "km link changed"),
    ("SR ON SHIKOHABAD BHOGAON ROAD KM 57 TO NAGLA MANGALI ROAD",
     "Special repair of the Shikohabad–Bhogaon road, km 57 to Nagla Mangali road", "en", "km link changed"),
    ("RRD on Gird nallah to Sadyana road KM. 0/00 to 3/00. (SH C/O R/wall at RD 2/910 to 2/921)",
     "गिर्द नाला से सद्याना सड़क तक आरआरडी, किमी 0/00 से 3/00 (एसएच का निर्माण, आरडी 2/910 से 2/921 पर रिटेनिंग वॉल)", "hi",
     "sub-head read as a road"),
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
    ("SR ON SHIKOHABAD BHOGAON ROAD KM 57 TO NAGLA MANGALI ROAD",
     "शिकोहाबाद भोगांव मार्ग के किमी 57 से नगला मंगली मार्ग की विशेष मरम्मत", "hi"),
    ("SR ON SHIKOHABAD BHOGAON ROAD KM 57 TO NAGLA MANGALI ROAD",
     "Special repair on Shikohabad Bhogaon road km 57 to Nagla Mangali road", "en"),
    ("Upgradation of Ding Makhosarani road Km 0.00 to 7.80 Road ID 5817",
     "Upgradation of Ding Makhosarani road, km 0.00 to 7.80, Road ID 5817", "en"),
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
