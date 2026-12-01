"""The one rule for contractor names (names.py): a company is shown, a possible individual is withheld, in every
ingest, in the store (names_redact.py) and at the citizen export's last gate."""
import json
import sqlite3

import pytest

from infra_tracker import names as N
from infra_tracker import names_redact, registry
from infra_tracker.sources import nhai_datalake


@pytest.mark.parametrize("name", [
    "M/s RKC Infrabuilt Pvt Ltd", "PNC Infratech Ltd", "Dilip Buildcon", "L&T", "Larsen & Toubro (L&T)", "Afcons", "MBL",
    "GR Infra - Gawar JV", "DBL-SRBG (JV)", "Sri Durga Constructions", "State PWD", "Govt. of Kerala",
    "Raji Mathew & Company", "M/s Ramesh Kumar & Co", "N. S. Nayak & Sons", "SP Singla Constructions Pvt Ltd",
    "DMR Builders Pvt. Ltd.", "GMR Infrastructure Ltd", "N Siva Prakash Reddy (NSPR) Constr. (I) Pvt. Ltd.",
    "M/s Valecha & Metere J V", "Monarch Surveyors", "Bloom Companies LLC"])
def test_companies_are_shown(name):
    assert N.classify(name) == "company" and N.public(name) == (name, False) and N.stored(name) == name


@pytest.mark.parametrize("name", [
    "M/s Ramesh Kumar", "Ramesh Kumar", "Shri B. Murugan", "K. Mohan Reddy", "M G Arunkumar", "A.Kamaraj", "CP ARORA",
    "RAJ SHYAMA", "Mr. P Sivaperumal", "Ram Singh, Station Road, Patna", "M/s Ram Kumar Contractor",
    "Sh. Ram Singh, Govt. Contractor",  # a person who is a contractor: "contractor" is not a company word
    "M/s R. K. Mahajan Govt. Contractor.", "Ram Singh Class-I Contractor, Patna",  # nor is "Govt." beside it
    "M/s J. K. Const AllahabadMr. J.K. Tiwari",  # a firm with its owner glued on
    "Shri. Navin R., M/s. V Infra Ltd.",  # a person named beside a company
    "Amrutha Constructions (Venkateswara rao)",  # a person in brackets
    "Ramesh Kumar - RKC Infrabuilt Pvt Ltd (JV)", "Varaha Infra Ltd - Shri Ram Kumar (JV)",  # a JV with a person
    "G R Infraprojects Limited & VINOD KUMAR AGRAWAL", "D. S. Akbal, P. Baskar, P. Ravisankar"])
def test_possible_individuals_are_withheld(name):
    assert N.classify(name) == "individual"
    assert N.public(name) == (None, True) and N.stored(name) == N.MARKER
    assert name not in N.MARKER and name not in N.PUBLIC_TEXT  # nothing of the name survives in what is kept


@pytest.mark.parametrize("name", ["", None, "NA", "N/A", "-", "NIL", "0", "1141057081", "not appointed",
                                  "Yet to be awarded", "Job splitted in 17 stretches", "NOT APPLICABLE"])
def test_no_contractor_is_not_a_withheld_name(name):
    assert N.classify(name) == "none" and N.public(name) == (None, False) and N.stored(name) is None


def test_marker_round_trips_and_is_constant():
    assert N.public(N.MARKER) == (None, True) and N.stored(N.MARKER) == N.MARKER
    assert N.public(f"{N.MARKER} - X Infra Ltd (JV)") == (None, True)  # one partner withheld: the pair is
    assert N.stored("M/s Ramesh Kumar") == N.stored("Shri B. Murugan")  # no hash, no trace: not reversible


def test_sweep_leaves_a_company_that_opens_with_the_same_words():
    rx = N.sweep_regex(["M/s Dinesh Chandra R. Agrawal", "Heera Ram Godara", "Dayaram", "Under progress"])
    s = N.sweep_sub(rx, "89 | Dinesh Chandra R. Agrawal Infracon Pvt. Ltd., S.M. Road | Shri Heera Ram Godara | Dayaram")
    assert "Dinesh Chandra R. Agrawal Infracon Pvt. Ltd." in s  # the company's own name
    assert "Godara" not in s and N.PUBLIC_TEXT in s
    assert "Dayaram" in s  # a short single name is never searched for in running text (withheld as a field only)
    assert N.sweep_key("Under progress") is None and N.sweep_key("Feedback") is None  # everyday words: never
    assert N.sweep_sub(rx, "Heera Ram Godara - Dudi & Company (JV)", N.MARKER).startswith(N.MARKER)  # a JV partner
    assert N.sweep_sub(rx, "Heera Ram Godara & Sons") == "Heera Ram Godara & Sons"  # the firm's own name
    # a road in a contractor cell is not a person: never searched for
    assert N.sweep_keys(["Damoh - Jabalpur", "Bhagya Kalita"], protect="4L of Damoh - Jabalpur section") == ["Bhagya Kalita"]


def test_export_gate_withholds_fields_and_known_names_everywhere():
    files = {
        "projects/a.json": {"facts": {"contractor": "M/s Ramesh Kumar"},
                            "tenders": [{"award": {"contractor": "Shri B. Murugan"},
                                         "outcome": {"contractor": "RKC Infrabuilt Pvt Ltd", "key": "awarded"}}],
                            "events": [{"quote": "awarded to Bhagya Kalita on 01-02-2024", "extra": {"contractor": N.MARKER}}],
                            "plain": {"who": {"text": f"EPC. Builder: {N.MARKER}"}}},
        "tenders/x.json": {"rows": [{"title": "Road from the house of Bhagya Kalita to the main road", "contractor": "K. Mohan Reddy"}]},
        "geo/x.geojson": b"{}",
    }
    st = N.gate_files(files, ["Bhagya Kalita", "M/s Ramesh Kumar"])
    text = json.dumps(files["projects/a.json"])
    for leaked in ("Ramesh Kumar", "Murugan", "Kalita", N.MARKER):
        assert leaked not in text
    a = files["projects/a.json"]
    assert a["facts"] == {"contractor": N.PUBLIC_TEXT, "contractor_withheld": True}
    assert a["tenders"][0]["outcome"]["contractor"] == "RKC Infrabuilt Pvt Ltd"  # a company stays
    assert a["events"][0]["quote"] == f"awarded to {N.PUBLIC_TEXT} on 01-02-2024"
    assert a["plain"]["who"]["text"] == f"EPC. Builder: {N.PUBLIC_TEXT}"
    # tender lists: the field is checked; a private person named in a title's location phrase is withheld by the
    # title rule (title_mask, contract 2.18), with the short marker; nothing else of the title is rewritten
    t = files["tenders/x.json"]["rows"][0]
    assert t["contractor"] == N.PUBLIC_TEXT and t["title"] == f"Road from the house of {N.MARKER} to the main road"
    assert st["fields"] == 4 and st["files"] == 2 and files["geo/x.geojson"] == b"{}"


def test_data_lake_scrub_withholds_pmis_names_only():
    payload = {"features": [
        {"properties": {"projectid": 1, "concession": "M/s Ramesh Kumar", "dpr_consul": "K. Mohan Reddy", "ae_ie_cmpn": "XYZ Consultants Pvt Ltd"}},
        {"properties": {"projectid": 2, "concession": "RKC Infrabuilt Pvt Ltd"}},
        {"properties": {"upc": "N/1", "concession": "Ahmedabad - Dholera EXP"}}]}  # NHAI's layer: a corridor's name
    clean, _dropped, n = nhai_datalake.scrub(payload)
    p = [f["properties"] for f in clean["features"]]
    assert p[0]["concession"] == N.MARKER and p[0]["dpr_consul"] == N.MARKER and p[0]["ae_ie_cmpn"] == "XYZ Consultants Pvt Ltd"
    assert p[1]["concession"] == "RKC Infrabuilt Pvt Ltd" and p[2]["concession"] == "Ahmedabad - Dholera EXP" and n == 2
    again, _d, n2 = nhai_datalake.scrub(clean)  # a re-read stays redacted, and nothing more changes
    assert again == clean and n2 == 0


def _db(path):
    c = sqlite3.connect(path)
    c.executescript("""
      create table registry_projects (id text primary key, agency text, name text, description text, corridor text,
        contractor text, consultants text, status_raw text, attrs text, fingerprint text);
      create table registry_project_versions (id text primary key, snapshot text, fingerprint text, changes text);
      create table award_rows (id text primary key, contractor text, quote text, project text, stage text);
      create table award_documents (id text primary key, text text, listing_text text);
      create table nhidcl_rows (id text primary key, contractor text, contractor_withheld boolean, quote text, note text, name text);
      create table nhai_completed_rows (id text primary key, contractor text, quote text, project text);
      create table enrich_events (id text primary key, source text, title text, quote text, section text, data text);
      create table tenders (tender_id text primary key, title text);
    """)
    row = {"agency": "MoRTH", "name": "Road A", "contractor": "M/s Ramesh Kumar", "consultants": {"dpr": "K. Mohan Reddy", "ae_ie": "XYZ Consultants Pvt Ltd"},
           "status_raw": None, "attrs": {"concession": "M/s Ramesh Kumar,", "dpr_consul": "K. Mohan Reddy"}}
    fp = registry.fingerprint(registry.tracked(row))
    c.execute("insert into registry_projects values (?,?,?,?,?,?,?,?,?,?)", ("morth:1", "MoRTH", "Road A", None, None, row["contractor"],
              json.dumps(row["consultants"]), None, json.dumps(row["attrs"]), fp))
    c.execute("insert into registry_projects values ('morth:2','MoRTH','Road B',null,null,'RKC Infrabuilt Pvt Ltd','{}',null,'{}','x')")
    snap = registry.tracked(row)
    c.execute("insert into registry_project_versions values ('v1', ?, ?, '[]')", (json.dumps(snap, sort_keys=True), registry.fingerprint(snap)))
    c.executemany("insert into award_rows values (?,?,?,?,?)", [
        ("a1", "Shri B. Murugan", "12\nRepair of km 4\nShri B. Murugan 11-11-2024", "Repair of km 4", None),
        ("a2", "RKC Infrabuilt Pvt Ltd", "13\nRKC Infrabuilt Pvt Ltd", "x", None),
        ("a3", "Mehta Construction Co. - B. Murugan (JV)", "14\nMehta Construction Co. - B. Murugan (JV)", "y", None)])
    c.execute("insert into award_documents values ('d1', ?, null)", ("12 Repair of km 4 Shri B.\nMurugan 11-11-2024\n13 RKC Infrabuilt Pvt Ltd",))
    c.execute("insert into nhidcl_rows values ('n1', 'Bhagya Kalita', 0, '1 | Bhagya Kalita | 2023', null, 'Road N')")
    c.execute("insert into nhai_completed_rows values ('c1', 'Vinod Kumar Jain', '5 Vinod Kumar Jain Rajasthan', 'Road C')")
    c.execute("insert into enrich_events values ('e1', 'nhai_awards', 'Contract signed', 'Shri B. Murugan 11-11-2024', null, ?)",
              (json.dumps({"contractor": "Shri B. Murugan"}),))
    c.execute("insert into enrich_events values ('e2', 'pib', 'PM meets B. Murugan', 'B. Murugan said', null, '{}')")  # not a list: untouched
    c.execute("insert into tenders values ('t1', 'Road from the house of B. Murugan')")  # a tender title: untouched
    c.commit()
    c.close()


def test_redact_db_replaces_names_keeps_companies_and_is_idempotent(tmp_path):
    db = tmp_path / "t.db"
    _db(db)
    st = names_redact.redact_db(db, log=lambda *_: None)
    c = sqlite3.connect(db)
    dump = "\n".join(str(r) for t in ("registry_projects", "registry_project_versions", "award_rows", "award_documents",
                                      "nhidcl_rows", "nhai_completed_rows") for r in c.execute(f"select * from {t}"))
    for leaked in ("Ramesh Kumar", "Murugan", "Mohan Reddy", "Kalita", "Vinod Kumar Jain"):
        assert leaked not in dump, leaked
    assert "RKC Infrabuilt Pvt Ltd" in dump and "XYZ Consultants Pvt Ltd" in dump and "Mehta Construction" not in dump
    # each source keeps its own form: a marker, or NULL + the withheld flag
    assert c.execute("select contractor from award_rows order by id").fetchall() == [(N.MARKER,), ("RKC Infrabuilt Pvt Ltd",), (N.MARKER,)]
    assert c.execute("select contractor, contractor_withheld from nhidcl_rows").fetchall() == [(None, 1)]
    assert c.execute("select contractor from nhai_completed_rows").fetchall() == [(None,)]
    # the quote and its document are changed the same way (a name broken over two lines too)
    assert N.MARKER in c.execute("select quote from award_rows where id='a1'").fetchone()[0]
    assert "Shri B." not in c.execute("select text from award_documents").fetchone()[0]
    # the registry row's fingerprint follows, so the next snapshot (which now carries the marker) is not a change
    r = dict(zip(("contractor", "consultants", "attrs", "fingerprint"),
                 c.execute("select contractor, consultants, attrs, fingerprint from registry_projects where id='morth:1'").fetchone()))
    assert r["contractor"] == N.MARKER and json.loads(r["attrs"]) == {"concession": N.MARKER, "dpr_consul": N.MARKER}
    row = {"agency": "MoRTH", "name": "Road A", "contractor": N.MARKER, "consultants": json.loads(r["consultants"]), "status_raw": None}
    assert registry.fingerprint(registry.tracked(row)) == r["fingerprint"]
    assert json.loads(c.execute("select snapshot from registry_project_versions").fetchone()[0])["contractor"] == N.MARKER
    # events made from the lists are cleaned; other documents and tender titles are not this rule's business
    assert "Murugan" not in str(c.execute("select * from enrich_events where id='e1'").fetchone())
    assert "Murugan" in str(c.execute("select * from enrich_events where id='e2'").fetchone())
    assert "Murugan" in c.execute("select title from tenders").fetchone()[0]
    assert st["registry"]["rows"] == 1 and st["columns"]["award_rows"]["rows"] == 2  # the person, and the JV with him
    c.close()
    again = names_redact.redact_db(db, log=lambda *_: None)
    assert again["names"]["structured"] == 0 and again["texts"] == {} and again["registry"]["rows"] == 0


def test_redact_people_titled_names_only():
    from infra_tracker.names import PERSON_REMOVED as R, redact_people as r
    assert r("Union Minister for Road Transport and Highways Shri Nitin Gadkari inaugurated") == \
        f"Union Minister for Road Transport and Highways {R} inaugurated"
    assert r("with Member of Parliament, Shri A B, Member of Legislative Assembly, Shri C D E") == \
        f"with Member of Parliament, {R}, Member of Legislative Assembly, {R}"
    assert r("Dr. B.R. Ambedkar said") == f"{R} said"
    assert r("प्रधानमंत्री श्री नरेन्द्र मोदी ने आज") == f"प्रधानमंत्री {R} ने आज"
    for keep in ("Kolhapur - Vaibhavwadi (now Shri Chhatarpati Shahumaharaj Terminus)", "Shri Mata Vaishno Devi Katra",
                 "Dr. Ambedkar Nagar to Indore", "Dr. Syama Prasad Mookerjee Tunnel", "Shri Ram Janmabhoomi",
                 "Dr. B. R. Ambedkar International Airport", "Dr. Babasaheb Ambedkar Samruddhi Mahamarg",
                 "श्री माता वैष्णो देवी कटरा", "Sri Durga Constructions", "no title here"):
        assert r(keep) == keep
    once = r("Prime Minister Shri Narendra Modi today")
    assert r(once) == once  # idempotent
