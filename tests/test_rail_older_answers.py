"""Rail: tables of older Parliament answers read from their PDF, what status cells and sentences say about one project,
lists of surveys, and how all of it is added to the registry (never a new project, never announced as today's news)."""

import json
from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from infra_tracker import db
from infra_tracker.http import FetchError
from infra_tracker.sources import rail_common as rc
from infra_tracker.sources import rail_pib, rail_registry, rail_sansad
from infra_tracker.sources.docs import doc_id

CFG = {"flagship": [], "tender_org": []}


def _pdf(pages: list[tuple[list[str], list[list[str]]]]) -> bytes:
    """A small PDF: per page some lines of text, then a ruled table (rows of cells)."""
    objs: list[bytes] = []
    kids = []
    font = 3 + 2 * len(pages)
    for i, (lines, rows) in enumerate(pages):
        out, y = [], 800
        for ln in lines:
            out.append(f"BT /F1 8 Tf 30 {y} Td ({ln.replace('(', chr(92) + '(').replace(')', chr(92) + ')')}) Tj ET")
            y -= 12
        for row in rows:
            for j, cell in enumerate(row):
                x = 30 + j * 100
                out.append(f"{x} {y - 24} 100 24 re S")
                for k, part in enumerate(cell.split("\n")):
                    part = part.replace("(", r"\(").replace(")", r"\)")
                    out.append(f"BT /F1 6 Tf {x + 2} {y - 9 - 8 * k} Td ({part}) Tj ET")
            y -= 24
        stream = "\n".join(out).encode("latin-1")
        page, content = 3 + 2 * i, 4 + 2 * i
        kids.append(f"{page} 0 R")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {content} 0 R "
                    f"/Resources << /Font << /F1 {font} 0 R >> >> >>".encode())
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>".encode(),
            *objs, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    body, offs = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        offs.append(len(body))
        body += b"%d 0 obj\n" % n + o + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return body + b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)


HDR = ["S. No", "Project", "Year of inclusion\nin Budget", "Latest Anticipated\nCost", "Status of Project"]
APPENDIX = _pdf([
    (["Projects falling fully/partly in the State of Gujarat are as under:", "(Rs. in crore)"],
     [HDR, ["", "New line", "", "", ""],
      ["1", "Aaa Town- Bbb Nagar (157 km)", "2007-\n08", "1347.\n27", "Aaa Town- Ccc (48 km) section\nhas been commissioned."]]),
    (["(Rs. in crore)"], [HDR, ["2", "Ddd Road- Eee City (28 km)", "2016-17", "302.00", "Work taken up."]]),
    (["Details of Railway Electrification projects are as under:", "(Rs. in crore)"],
     [HDR, ["1", "Fff- Ggg (67 km)", "2015-16", "318.94", "Work taken up."]]),
])


def test_pdf_tables_keep_columns_over_pages_and_join_broken_numbers():
    text = rail_sansad.pdf_tables(APPENDIX)
    assert text.count("| S. No |") == 2  # printed again on page 2 of the same table: once; a new heading: again
    assert "| 1 | Aaa Town- Bbb Nagar (157 km) | 2007- 08 | 1347.27 |" in text
    obs = rail_sansad.parse_answer(text, subject="Railway Projects in Gujarat", kind_rows=True)["projects"]
    assert [(o["name"], o["kind"], o["km"], o["budget_fy"], o["rev_cost_cr"]) for o in obs] == [
        ("Aaa Town – Bbb Nagar", "new_line", 157.0, "2007-08", 1347.27),
        ("Ddd Road – Eee City", "new_line", 28.0, "2016-17", 302.0)]  # the electrification list is another work
    assert rail_sansad.pdf_tables(_pdf([(["no table"], [])])) == ""


@pytest.mark.parametrize("cell,want", [
    ("2007- 08", "2007-08"), ("1999-2000", "1999-2000"), ("1999-00", "1999-2000"), ("2007-09", None), ("2007", None), ("-", None)])
def test_fy_cell(cell, want):
    assert rail_sansad.fy_cell(cell) == want


@pytest.mark.parametrize("cell,km,want", [
    (" Indore-Tihi (21 km) section has been commissioned.  Work taken up in available land.", 205, 21.0),
    (" A-B (190.02 km) & C-D (90.61 km) sections have been commissioned.  Land acquisition taken up.", 364, 280.63),
    (" M-T (57 km): o M-V (34 km) section: commissioned. o Work taken up in V-W (20 km): Work taken up.", 210, 34.0),
    (" A-B (8 km) has been commissioned.  C-D section has been commissioned.", 100, None),  # one has no length
    ("A-B (8 km) out of 20 km has been commissioned.", 100, None),
    ("A-B (150 km) section has been commissioned.", 100, None),  # more than the project
    ("Bhuj-Deshalpur (30 km) section has been completed.", 126, None),  # completed is not opened
    ("A-B (67 km) section electrification commissioned.", 100, None),
    ("A-B (20 km) section to be commissioned.", 100, None)])
def test_open_km_of_a_status_cell(cell, km, want):
    assert rail_registry.open_km_of_cell(cell, km) == want


@pytest.mark.parametrize("ctx,want", [
    ("Some of the projects which have been taken up are as under:", "taken_up"),
    ("the following surveys have been sanctioned for preparation of Detailed Project Report (DPR):", "survey"),
    ("to improve connectivity following works/surveys have been taken up:", "mixed"),
    ("projects where physical progress of 90 % is completed:", "table")])
def test_list_kind(ctx, want):
    assert rail_sansad.list_kind(ctx) == want


def test_sentences_about_one_project():
    text = "\n".join([
        "(a) whether X-Y (20 km) new line was sanctioned in 2011-12;", "ANSWER",
        "(a) to (c): Deshpran-Nandigram (18.5 Km) Line was sanctioned in 2009-10 at cost of ₹ 121.44 crores.",
        "Domariyaganj-Mehdawal (240 kms) new line project was included in the Budget 2016-17 and sanctioned on 31.10.2018 at a cost of `4939.78 crore.",
        "A survey for new line between Naharkatia-Deomali (20 km) was sanctioned in 2016-17.",
        "Osmanabad-Beed (240 km) has been sanctioned on 14.02.2025 for preparation of the Detailed Project Report (DPR)."])
    got = [{k: v for k, v in o.items() if k not in ("raw", "quote")} for o in rail_sansad.said_about_one(text)]
    assert got == [
        {"name": "Deshpran – Nandigram", "km": 18.5, "sanction_fy": "2009-10", "sanctioned_cost_cr": 121.44},
        {"name": "Domariyaganj – Mehdawal", "km": 240.0, "budget_fy": "2016-17", "sanction_date": "2018-10-31"}]
    assert all(rc.quote_in(o["quote"], text) for o in rail_sansad.said_about_one(text))


def test_cabinet_titles_without_the_word_approves():
    t = "Bhatni-Aurnihar Line Doubling with Electrification"
    assert rail_pib.is_cabinet_rail_works(t, by_cabinet=True) and not rail_pib.is_cabinet_rail_works(t)
    assert rail_pib.is_cabinet_rail_works("Cabinet approves construction of double line with electrification between Guntur-Guntakal in Andhra Pradesh")
    assert not rail_pib.is_cabinet_rail_works("Cabinet approves Establishing India's First National Rail and Transportation University at Vadodara", by_cabinet=True)
    assert not rail_pib.is_cabinet_rail_works("Cabinet approves doubling of Government guarantee for procurement of pulses", by_cabinet=True)


def _facts(cell, km, lst="table"):
    o = {"facts": [], "quote": cell}
    rail_registry._status_cell_facts(o, cell, km, lst)
    return {f["field"]: f["value"] for f in o["facts"]}


def test_status_cells_of_a_project_table():
    cell = ("The project is sanctioned at a cost of ₹3,450 Cr. Expenditure of ₹3,192 Cr has been incurred in this project and ₹140 Cr has "
            "been allocated in FY 2026-27. 127 Km out of this project from Nimpura (Kharagpur) to Salgajhari has been commissioned.")
    assert _facts(cell, 132) == {"status_hint": "sanctioned", "sanctioned_cost_cr": 3450.0, "expenditure_cr": {"cr": 3192.0, "upto": None},
                                 "commissioned_km": {"done": 127.0, "total": 132}}
    cell = "74 Km section of this project from A-B (29 Km) section and C-D (45 Km) section have been commissioned."
    assert _facts(cell, 153) == {"commissioned_km": {"done": 74.0, "total": 153}}  # the 74 km are the two sections
    assert _facts("Commissioned", 37, "taken_up") == {"list_status": "completed"}  # its own word, not the list's heading
    assert _facts("Work taken up. Physical progress - 70%", 44) == {"list_status": "taken_up", "progress_pct": 70.0}
    assert _facts("The project has been sanctioned recently at a cost of ₹9,197.", 314) == {}  # no unit: not a figure
    assert _facts("FLS has been sanctioned for the preparation of DPR.", 422, "mixed") == {"ms": {"step": "dpr", "state": "partial"}}
    assert _facts("FLS sanctioned", 120, "mixed") == {"ms": {"step": "survey", "state": "partial"}}
    assert _facts("The project has been sanctioned at a cost ₹3,296 crore. Land acquisition has been completed.", 84, "mixed") == {
        "status_hint": "sanctioned", "sanctioned_cost_cr": 3296.0}


@pytest.mark.parametrize("quote,survey", [
    ("Final Location Survey for New Rail Line from A to B (155 km) has been sanctioned.", True),
    ("following Surveys have been sanctioned for preparation of DPR", True), ("have been sanctioned and survey work has been taken up", True),
    ("Detailed Estimate for part A-B (28 Km) section has been sanctioned at a cost of ₹566.83 crore", False),
    ("A-B new line (40 km) has been sanctioned. The survey was done in 2012.", False)])
def test_a_sanctioned_survey_is_not_a_sanctioned_work(quote, survey):
    assert bool(rail_registry._SURVEY_SANCTIONED.search(quote)) is survey


@pytest.mark.parametrize("text,want", [
    ("DPR prepared", True), ("FLS sanctioned", True), ("field survey work and preparation of Detailed Estimate has been taken up", True),
    ("survey for A-B 4th line have also been taken up", True), ("The updating of detailed project report of A-B has been taken up", True),
    ("Final Location Survey completed and works taken up", False), ("Work taken up", False), ("Recently sanctioned", False), (None, False)])
def test_words_about_a_survey_only_are_not_a_work_taken_up(text, want):
    assert rail_registry.says_only_survey(text) is want


CAB = "The Cabinet Committee on Economic Affairs, chaired by the Prime Minister Shri Narendra Modi, has "


@pytest.mark.parametrize("title,sentence,want", [
    ("Jeypore-Malkangiri New Line Project", "approved 130 Km long Jeypore-Malkangiri New Line project at a completion cost of Rs. 2676.11 crore and is likely to be completed by 2021-22.",
     [("Jeypore – Malkangiri New Line", 130.0, 2676.11)]),
    ("Muzaffarpur-Sagauli & Sagauli-Valmiki Nagar lines Doubling with Electrification", "approved the 100.6 Km long Muzaffarpur-Sagauli & 109.7 Km Sagauli-Valmiki Nagar lines Doubling projects with electrification at completion costs of Rs. 1347.61 crore, Rs. 1381.49 crore respectively.",
     [("Muzaffarpur – Sagauli lines Doubling", 100.6, 1347.61), ("Sagauli – Valmiki Nagar lines Doubling", 109.7, 1381.49)]),
    ("Cabinet approves Indore (Mangaliyagaon) — Budni New Line (205.5 Km) with Electrification", "approved to construct new line between Budni to Indore (Mangaliyagaon) with approximate length of 205.5 Km. Total estimated cost of this project is Rs. 3261.82 crore.",
     [("Budni – Indore (Mangaliyagaon) new line", 205.5, 3261.82)]),
    ("Boost to Railway Connectivity between Allahabad and Mughalsarai", "given its approval to construct a 3rd railway line between Allahabad - Mughalsarai (now Pt. DeenDayal Upadhyaya Jn.) (Length 150 km) with an estimated cost of Rs. 2649.44 crore.",
     [("Allahabad – Mughalsarai 3rd line", 150.0, 2649.44)]),
    ("Boost to Rail connectivity in Assam", "given its approval to construct the New Bongaigaon and Agthori via Rangiya doubling (142.97 km) of Northeast Frontier Railway in Assam with an estimated cost of Rs. 2042.51 crore.",
     [("New Bongaigaon – Agthori doubling", 142.97, 2042.51)]),
    ("Cabinet approves construction of doubling of line with electrification between Thiruvananthapuram and Kanniyakumari", "approved the construction of double line with electrification between Thiruvananthapuram in Kerala and Kanniyakumari in Tamil Nadu. The estimated cost of project is Rs.1431.90 crore.",
     [("Thiruvananthapuram – Kanniyakumari doubling", None, 1431.9)]),
    ("New BG Electrified Line of 294.53 route Kms from Katghora to Dongargarh", "approved the following:-\n- The New Broad Gauge Electrified Line of 294.53 route Kms from Katghora to Dongargarh will provide rail connectivity.\n- The Korba and Bilaspur districts of Chhattisgarh will be benefitted by this new rail line.\nEstimated cost of project is Rs. 5950.47 crore",
     [("Katghora – Dongargarh new line", 294.53, 5950.47)])])
def test_cabinet_releases_of_2017_to_2019_name_one_line_in_a_sentence(title, sentence, want):
    res = rail_pib.parse_cabinet_release(title, CAB + sentence, "2018-02-20")
    assert [(p["name"], p.get("km"), p.get("cost_cr")) for p in res["projects"]] == want


def _doc(conn, key, published, body, meta=None):
    conn.execute(db.documents.insert().values(
        id=doc_id("rail_sansad", key), source="rail_sansad", kind="x", url=f"https://sansad.in/{key}.docx", title=f"Lok Sabha Q.{key}",
        published_at=published, body=body, meta=db.dumps(meta or {}), content_hash=key, first_seen_at=db.now_iso(), last_seen_at=db.now_iso()))


NEW = "\n".join([
    "ANSWER", "Some of the projects falling fully/partly in the State of Gujarat which have been taken up are as under:",
    "| SN. | Project |", "| 1 | Aaa Town-Bbb Nagar new line (157 Km) |",
    "The following surveys have been sanctioned for preparation of Detailed Project Report (DPR):",
    "| SN. | Project |", "| 1 | Hhh Nagar-Jjj Town new line (90 Km) |"])


def _row(engine, part):
    with engine.connect() as conn:
        return next(r for r in conn.execute(select(db.registry_projects)).fetchall() if part in r.id)


def test_older_tables_add_to_known_projects_only_and_are_not_news(engine):
    rc.ensure_tables(engine)
    with engine.begin() as conn:
        _doc(conn, "new", "2026-03-25", NEW, {"subject": "Railway Projects in Gujarat"})
        _doc(conn, "old", "2020-03-18", "ANSWER\nThe details of these projects are appended.",
             {"subject": "Railway Projects in Gujarat", "pdf_url": "https://sansad.in/old.pdf"})
    rail_registry.snapshot(engine, CFG, today=date(2026, 4, 1), run_id="t1", geometry={})
    assert _row(engine, "hhh-nagar").status_key == "dpr"  # on a list of surveys for a project report: not being built
    assert _row(engine, "aaa-town").status_key == "under_construction" and _row(engine, "aaa-town").cost_inr is None

    class Client:
        def __init__(self, pdf):
            self.pdf, self.asked = pdf, 0

        def get(self, url, ext=None):
            self.asked += 1
            if self.pdf is None:
                raise FetchError("timeout")
            return SimpleNamespace(content=self.pdf)
    ctx = SimpleNamespace(engine=engine)
    assert rail_sansad.reread_tables(ctx, Client(None), 10, log=lambda *a: None) == {"reread": 0, "with_tables": 0, "left": 1}
    assert rail_sansad.reread_tables(ctx, Client(APPENDIX), 10) == {"reread": 1, "with_tables": 1, "left": 0}
    again = Client(APPENDIX)
    assert rail_sansad.reread_tables(ctx, again, 10)["reread"] == 0 and again.asked == 0  # once per answer
    st = rail_registry.snapshot(engine, CFG, today=date(2026, 4, 2), run_id="t2", geometry={})
    assert st["new"] == 0 and st["projects"] == 2 and st["quotes_unverified"] == 0  # Ddd Road – Eee City makes no project
    r = _row(engine, "aaa-town")
    a = json.loads(r.attrs)
    assert r.cost_inr == 13472700000 and a["latest_cost"]["as_of"] == "2020-03-18" and a["latest_cost"]["url"] == "https://sansad.in/old.pdf"
    assert a["budget_fy"] == "2007-08" and r.status_key == "partly_commissioned" and a["commissioned_km"] == 48.0
    assert a["status"]["as_of"] == "2020-03-18"
    with engine.connect() as conn:
        types = [e.event_type for e in conn.execute(select(db.events).where(db.events.c.item_id == r.id)).fetchall()]
    assert not {"registry_cost_changed", "registry_status_changed", "progress_reported"} & set(types)


def test_an_older_open_length_does_not_stay_on_a_completed_line(engine):
    rc.ensure_tables(engine)
    with engine.begin() as conn:
        _doc(conn, "old", "2020-03-18", "ANSWER\n" + rail_sansad.TABLES_MARK + "\n" + rail_sansad.pdf_tables(APPENDIX), {})
        _doc(conn, "new", "2026-03-25", NEW.replace("taken up are", "completed are").replace("which have been", "recently"), {})
    rail_registry.snapshot(engine, CFG, today=date(2026, 4, 1), run_id="t1", geometry={})
    r = _row(engine, "aaa-town")
    assert r.status_key == "commissioned" and json.loads(r.attrs)["commissioned_km"] is None and r.physical_pct is None


# one answer: a list of works, a list of surveys, a list of both, and a works list whose own cells say something else
MIXED = "\n".join([
    "ANSWER", "Some of the projects falling fully/partly in the State of Gujarat which have been taken up are as under:",
    "| SN. | Project |", "| 1 | Aaa Town-Bbb Nagar new line (157 Km) |",
    "The following surveys have been sanctioned for preparation of Detailed Project Report (DPR):",
    "| SN. | Project |", "| 1 | Hhh Nagar-Jjj Town new line (90 Km) |",
    "Moreover, following important surveys have been taken up:",
    "| SN. | Project |", "| 1 | Kkk Nagar-Lll Town doubling (40 Km) |",
    "To improve connectivity following works/surveys have been taken up:",
    "| SN. | Project | Status |", "| 1 | Mmm Nagar-Nnn Town doubling (33 Km) | DPR prepared |",
    "| 2 | Ooo Nagar-Ppp Town doubling (44 Km) | Work taken up. |", "| 3 | Qqq Nagar-Rrr Town doubling (55 Km) | FLS sanctioned |",
    "To improve connectivity following works have been sanctioned:",
    "| SN. | Project | Status |", "| 1 | Sss Nagar-Ttt Town doubling (66 Km) | DPR prepared |",
    "| 2 | Uuu Nagar-Vvv Town doubling (77 Km) | Work taken up |"])


def test_no_record_without_works_says_taken_up(engine):
    """The events, the status, 'where it stands' and every exported file agree with the kind of list a row stands in,
    and an event an earlier reading wrote from a list of surveys is gone after the next snapshot."""
    from infra_tracker.sources import rail_export
    from infra_tracker.sources.base import emit_event
    rc.ensure_tables(engine)
    with engine.begin() as conn:
        # as it was read before: every list of this answer was one of works taken up
        _doc(conn, "mixed", "2026-03-25", MIXED.replace("surveys have been sanctioned for preparation of Detailed Project Report (DPR)",
             "projects have been taken up").replace("important surveys", "important projects").replace("works/surveys", "works"),
             {"subject": "Railway Projects in Gujarat"})
    rail_registry.snapshot(engine, CFG, today=date(2026, 4, 1), run_id="t1", geometry={})

    def events(etype):
        with engine.connect() as conn:
            return {r.item_id: r for r in conn.execute(select(db.events).where(db.events.c.event_type == etype)).fetchall()}

    def statuses():
        with engine.connect() as conn:
            return {r.id: r.status_key for r in conn.execute(select(db.registry_projects)).fetchall()}

    before = events("rail_reported_taken_up")
    assert {r.split("-")[1] for r in before} >= {"aaa", "hhh", "kkk", "ooo", "uuu"}
    with engine.begin() as conn:
        conn.execute(db.documents.update().values(body=MIXED))
        # the two whose own cell says 'DPR prepared' / 'FLS sanctioned', as an earlier run stored them
        for rid in statuses():
            emit_event(conn, None, item_type="registry", item_id=rid, event_type="rail_reported_taken_up", key="list|taken_up",
                       stage="construction", event_date="2026-03-25", date_kind="reported", title="Listed among projects taken up",
                       source="rail_sansad", source_url="https://sansad.in/mixed.docx")
            emit_event(conn, None, item_type="registry", item_id=rid, event_type="registry_listed", key="listed|2026-03-25",
                       stage="construction", event_date="2026-03-25", date_kind="reported", title="First found in an official source",
                       source="rail", source_url=None, extractor="diff")
            emit_event(conn, None, item_type="registry", item_id=rid, event_type="registry_status_changed", key="status_key|x",
                       stage="construction", event_date="2026-03-25", date_kind="reported", title="Status changed", source="rail",
                       source_url=None, extractor="diff", data={"old_status": "sanctioned", "new_status": "under_construction"})
    rail_registry.snapshot(engine, CFG, today=date(2026, 4, 2), run_id="t2", geometry={})
    st, taken, surv = statuses(), events("rail_reported_taken_up"), events("rail_reported_survey")
    assert {r.split("-")[1]: s for r, s in st.items()} == {
        # kkk: a list of surveys taken up; qqq: its own cell says "FLS sanctioned" (a survey): status survey (06-Dec-2026)
        "aaa": "under_construction", "hhh": "dpr", "kkk": "survey", "mmm": "dpr", "ooo": "under_construction",
        "qqq": "survey", "sss": "not_published", "uuu": "under_construction"}
    assert {r.split("-")[1] for r in taken} == {"aaa", "ooo", "uuu"}
    assert not [r for r in taken if st[r] in ("dpr", "not_published", "announced")]
    # the survey event: the project's own row, its source and date, before any approval
    assert {r.split("-")[1] for r in surv} == {"hhh", "kkk"}
    e = next(r for k, r in surv.items() if "kkk" in k)
    assert (e.stage, e.event_date, e.source_url, e.evidence) == (
        "concept_dpr", "2026-03-25", "https://sansad.in/mixed.docx", "| 1 | Kkk Nagar-Lll Town doubling (40 Km) |")
    assert e.title == "Listed among surveys (not a work taken up) (Lok Sabha answer)"
    assert db.loads(e.data)["quote_verified"] and db.loads(e.data)["list_heading"] == "Moreover, following important surveys have been taken up:"
    # a corrected reading is no news: no change event for any of them, and one an earlier reading raised is gone too
    assert {r.split("-")[1] for r in events("registry_status_changed")} == {"aaa", "ooo", "uuu"}
    assert {r.split("-")[1]: e.stage for r, e in events("registry_listed").items() if r.split("-")[1] in ("hhh", "kkk", "aaa")} == {
        "hhh": "concept_dpr", "kkk": "concept_dpr", "aaa": "construction"}
    # nothing exported says taken up, or puts an event or a step in construction, for a project that has no works
    files = rail_export.build_files(engine, date(2026, 4, 2), "2.27")
    cards = [c for k, c in files.items() if k.startswith("rail/projects/")]
    assert len(cards) == len(st)
    for c in cards:
        key = c["status"]["key"]
        if key in ("dpr", "not_published", "announced"):
            assert not [x for x in c["events"] if x["stage"] == "construction" or x["event_type"] == "rail_reported_taken_up"], c["id"]
            assert not [x for x in c["milestones"]["steps"] if (x.get("key") or x.get("step")) == "works" and x.get("state") in ("partial", "done")], c["id"]
            assert c["status"]["late"] is None and not c["facts"].get("progress_pct"), c["id"]
            assert "being built" not in json.dumps([c["status"], c["plain"]]).lower(), c["id"]
    # a third run changes nothing
    assert rail_registry.snapshot(engine, CFG, today=date(2026, 4, 3), run_id="t3", geometry={})["events"] == 0
