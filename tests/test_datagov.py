"""data.gov.in (OGD) project tables (sources/datagov.py).

The catalogue records and dataset rows follow the real API's shape (GET /lists and /resource/<index_name>, read
2026-11-26): `field` = [{id, name, type}], records keyed by field id, `updated` as the change stamp, the Parliament
question in the title. The highway rows are written against the Delhi–Vadodara / Vadodara–Mumbai registry fixture
(Pkg-10 = nhai-n-01001-03008-rj). The HTTP layer is a stub: no test touches the network or a real key."""

import json

import pytest
from sqlalchemy import select

from infra_tracker import corridors as C
from infra_tracker import db
from infra_tracker import enrich_store as es
from infra_tracker.http import FetchError
from infra_tracker.sources import datagov as D

from test_corridors import load_fixture

KEY = "k" * 56  # a stand-in of the real key's shape; never a real key
PKG10 = "nhai-n-01001-03008-rj"
TITLE = ("Project-wise Details of Ongoing Projects being implemented by National Highways Authority of India (NHAI) "
         "in Rajasthan (in reply to Unstarred Question as on 04 February 2026)")
FIELDS = [
    {"id": "document_id", "name": "document_id", "type": "double"},
    {"id": "sl__no_", "name": "Sl. No.", "type": "double"},
    {"id": "name_of_project", "name": "Name of Project", "type": "keyword"},
    {"id": "length", "name": "Length (in km)", "type": "double"},
    {"id": "cost", "name": "Sanctioned Cost (Rs. in crore)", "type": "double"},
    {"id": "appointed", "name": "Appointed Date", "type": "keyword"},
    {"id": "sched", "name": "Scheduled Date of Completion", "type": "keyword"},
    {"id": "revised", "name": "Revised Date of Completion", "type": "keyword"},
    {"id": "progress", "name": "Physical Progress (%)", "type": "double"},
    {"id": "contractor", "name": "Name of Contractor", "type": "keyword"},
    {"id": "officer", "name": "Name of the Officer", "type": "keyword"},
    {"id": "resource_uuid", "name": "resource_uuid", "type": "keyword"},
]
RECORDS = [
    {"document_id": 1, "sl__no_": 1,
     "name_of_project": "Delhi-Vadodara Greenfield Alignment (NH-148N) (Pkg-10) (Ch. 292.950 to Ch. 319.400)",
     "length": 26.45, "cost": 1012.5, "appointed": "01-01-2021", "sched": "31-12-2022", "revised": "30.06.2026",
     "progress": 88.4, "contractor": "Example Infra Projects Pvt. Ltd., contact 9876543210, pm@example.in",
     "officer": "Shri Example Person"},
    {"document_id": 2, "sl__no_": 2, "name_of_project": "Four laning of Nowhere - Elsewhere section of NH-999",
     "length": 40.0, "cost": 500, "appointed": "NA", "sched": "", "revised": "March, 2027", "progress": 10,
     "contractor": "Ramesh Kumar", "officer": "Shri Another Person"},
    {"document_id": 3, "sl__no_": "", "name_of_project": "Total", "length": 66.45, "cost": 1512.5},
]
KEEP = {"index_name": "b94e3f29-0000-4000-8000-000000000001", "title": TITLE, "org": ["Rajya Sabha"],
        "sector": ["All"], "source": "data.gov.in", "catalog_uuid": "c-1", "updated": 1792237488,
        "updated_date": "2026-10-17T13:44:48Z", "created_date": "2026-10-17T13:44:48Z", "field": FIELDS}
LAND = {"index_name": "eda93f20-0000-4000-8000-000000000002", "org": ["Rajya Sabha"], "updated": 1792237000,
        "title": "State/UT-wise Details of Land Acquisition Expenditure by National Highways Authority of India "
                 "(NHAI) from 2021-22 to 2025-26",
        "field": [{"id": "s", "name": "State/UT"}, {"id": "a", "name": "Acquired Land (Hectare)"}]}
AGG = {"index_name": "62abe174-0000-4000-8000-000000000003", "org": ["Rajya Sabha"], "updated": 1792236000,
       "title": "Year-wise Details of Total Funds Released to National Highways Authority of India (NHAI)",
       "field": [{"id": "y", "name": "Year"}, {"id": "f", "name": "Funds Released (Rs. in crore)"}]}
OTHER = {"index_name": "30ad902e-0000-4000-8000-000000000004", "org": ["Ministry of AYUSH"], "updated": 1,
         "title": "State-wise distribution of AYUSH hospitals on the ring road",
         "field": [{"id": "s", "name": "State or UT"}, {"id": "n", "name": "Number of Hospitals"}]}


class _Resp:
    def __init__(self, payload):
        self.text = json.dumps(payload)


class StubHttp:
    """Answers /lists and /resource like the API; records every call (URL + params)."""

    def __init__(self, catalogue, datasets):
        self.catalogue, self.datasets, self.calls = catalogue, datasets, []

    def get(self, url, params=None):
        self.calls.append((url, dict(params or {})))
        assert params["api-key"] == KEY and params["format"] == "json"
        off, lim = int(params["offset"]), int(params["limit"])
        if url.endswith("/lists"):
            word = params["filters[title]"].lower()
            hits = [r for r in self.catalogue if word in r["title"].lower().replace("(", " ").replace(")", " ").split()]
            return _Resp({"status": "ok", "total": len(hits), "records": hits[off:off + lim]})
        ds = self.datasets[url.rsplit("/", 1)[1]]
        return _Resp({**{k: v for k, v in ds.items() if k != "records"}, "total": len(ds["records"]),
                      "records": ds["records"][off:off + lim], "status": "ok"})


def _api(engine, catalogue=(KEEP, LAND, AGG, OTHER), datasets=None):
    http = StubHttp(list(catalogue), datasets or {KEEP["index_name"]: {**KEEP, "records": RECORDS}})
    return D.Api(engine, D.load_config(), "t", http=http, key=KEY), http


def test_classify_keep_and_skip():
    cfg = D.load_config()
    k = D.classify(KEEP, cfg)
    assert (k["domain"], k["decision"], k["unit"], k["as_on"]) == ("highway", "keep", "project", "2026-02-04")
    assert k["question"] == {"type": "unstarred", "date": "2026-02-04"}
    land = D.classify(LAND, cfg)
    assert land["decision"] == "skip" and "never fetched" in land["reason"]
    assert D.never_fetch("Village-wise khasra numbers notified for NH-44", ["Khasra No."], cfg)
    assert D.never_fetch("Name of the Member-wise details of NH works recommended", ["Work"], cfg)
    assert D.classify(AGG, cfg)["reason"].startswith("aggregate (year-wise)")
    assert D.classify(OTHER, cfg)["decision"] == "skip"
    metro = D.classify({"title": "Project-wise Details of Sanctioned Delhi Metro Projects", "field": [
        {"id": "a", "name": "Name of Corridor"}, {"id": "b", "name": "Sanctioned Cost (Rs. in crore)"}]}, cfg)
    assert (metro["domain"], metro["decision"]) == ("metro", "keep")
    done = D.classify({"title": "Project-wise Some of Projects Recently Completed in Indian Railways (in reply to "
                                "Starred Question as on 13 March 2026)",
                       "field": [{"id": "a", "name": "Name of project"}, {"id": "b", "name": "Length (in Kms)"}]}, cfg)
    assert (done["domain"], done["decision"]) == ("rail", "keep") and "all completed" in done["reason"]
    assert D.title_status("Project-wise Details of Completed and Ongoing NH Projects", "highway", cfg) is None


def test_keywords_must_be_single_words(tmp_path):
    bad = tmp_path / "datagov.toml"
    bad.write_text(D.CONFIG.read_text().replace('"highway",', '"new line",', 1))
    with pytest.raises(ValueError):  # the API does not filter phrases: it would list its whole catalogue
        D.load_config(bad)


def test_columns_and_row_mapping():
    names = [f["name"] for f in FIELDS if f["id"] not in ("document_id", "resource_uuid")]
    kinds = D.field_kinds(names)
    assert kinds == ["sno", "name", "length", "cost_sanctioned", "start", "sched", "revised", "progress", "contractor",
                     "personal"]
    assert D.field_kinds(["Awarded Cost (Rs. Cr)", "Revised Cost (Rs. Cr)", "Cost per km", "Expenditure (Rs. Cr)"]) == [
        "cost_awarded", "cost_revised", None, "expenditure"]
    f = D.map_row(names, ["1", "Delhi-Vadodara (Pkg-10)", "26.45", "1012.5", "2021-01-01", "31-12-2022", "30.06.2026",
                          "88.4", "Example Infra Projects Pvt. Ltd.", ""], TITLE, "2026-02-04")
    assert (f["length_km"], f["cost_sanctioned_cr"], f["start"], f["scheduled"], f["revised"], f["progress_pct"]) == (
        26.45, 1012.5, "2021-01-01", "2022-12-31", "2026-06-30", 88.4)
    lakh = D.map_row(["Name of Work", "Estimated Cost (Rs. in lakh)"], ["A - B road", "2500"], "t", None)
    assert lakh["cost_sanctioned_cr"] == 25.0
    assert "cost_sanctioned_cr" not in D.map_row(["Name of Work", "Project Cost"], ["A - B road", "2500"], "t", None)


def test_redaction_of_values():
    cleaned = D.clean_value("Site office, phone 9876543210, pm@example.in", None)
    assert cleaned.startswith("Site office") and "98765" not in cleaned and "@" not in cleaned
    assert "Narendra" not in D.clean_value("Inaugurated by Shri Narendra Modi", None)
    assert D.clean_value("Ramesh Kumar", "contractor") == ""  # no company word: may be a person, withheld
    assert D.clean_value("Example Infra Projects Pvt. Ltd.", "contractor") == "Example Infra Projects Pvt. Ltd."
    headers, kinds, rows = D.clean_records(FIELDS, RECORDS)
    assert "Name of the Officer" not in headers and "personal" not in kinds and len(rows) == 3
    flat = json.dumps(rows)
    assert "9876543210" not in flat and "example.in" not in flat and "Example Person" not in flat
    assert "Ramesh" not in flat


def test_key_never_stored_or_shown(engine):
    D.ensure_tables(engine)
    api, http = _api(engine)
    assert KEY not in repr(api) and KEY not in str(vars(api).get("cfg"))
    cfg = D.load_config()
    D.discover(engine, api, cfg, log=lambda *_: None)
    D.fetch_kept(engine, api, cfg, log=lambda *_: None)
    with engine.connect() as conn:
        fetches = [dict(r) for r in conn.execute(select(db.fetches)).mappings()]
        dump = json.dumps([[dict(r) for r in conn.execute(select(t)).mappings()] for t in (
            D.datagov_catalogue, D.datagov_rows, D.datagov_meta)], default=str)
    assert fetches and all(f["url"] == D.reference_url(KEEP["index_name"]) for f in fetches)
    from infra_tracker import config
    blob = (config.REPO_ROOT / fetches[0]["path"]).read_text() if not fetches[0]["path"].startswith("/") else open(
        fetches[0]["path"]).read()
    assert KEY not in dump and KEY not in blob and "api-key" not in dump and "9876543210" not in blob

    class Boom:
        def get(self, url, params=None):
            raise FetchError(f"giving up on {url}?api-key={params['api-key']}&format=json: timeout")

    bad = D.Api(engine, cfg, "t", http=Boom(), key=KEY)
    with pytest.raises(FetchError) as ei:
        bad.lists("NHAI", 100, 0)
    assert KEY not in str(ei.value) and "[redacted]" in str(ei.value) and ei.value.__cause__ is None
    assert D.scrub(f"https://api.data.gov.in/lists?api-key={KEY}&limit=1") == \
        "https://api.data.gov.in/lists?api-key=[redacted]&limit=1"
    with pytest.raises(D.KeyMissing) as ek:
        D.read_key("/nonexistent/datagovin.key")
    assert "nonexistent" in str(ek.value)


def test_only_the_api_host_and_never_land(engine):
    D.guard_url("https://api.data.gov.in/lists")
    for url in ("https://www.data.gov.in/resource/x", "https://data.gov.in/catalog/x", "http://api.data.gov.in/lists"):
        with pytest.raises(ValueError):
            D.guard_url(url)
    D.ensure_tables(engine)
    api, http = _api(engine)
    cfg = D.load_config()
    out = D.discover(engine, api, cfg, log=lambda *_: None)
    assert out["keep"] == 1 and out["skip"] == 3
    D.fetch_kept(engine, api, cfg, log=lambda *_: None)
    fetched = {u.rsplit("/", 1)[1] for u, _ in http.calls if "/resource/" in u}
    assert fetched == {KEEP["index_name"]}  # the land table and the aggregates are catalogued, never requested
    assert all(u.startswith("https://api.data.gov.in/") for u, _ in http.calls)
    with engine.connect() as conn:
        land = conn.execute(select(D.datagov_catalogue).where(
            D.datagov_catalogue.c.index_name == LAND["index_name"])).mappings().one()
    assert land["decision"] == "skip" and land["fetch_status"] is None
    assert D.fetch_dataset(engine, api, dict(land) | {"decision": "keep"}, cfg) == "refused"


def test_weekly_catalogue_and_refetch_only_when_updated(engine):
    D.ensure_tables(engine)
    api, http = _api(engine)
    cfg = D.load_config()
    D.discover(engine, api, cfg, log=lambda *_: None)
    D.fetch_kept(engine, api, cfg, log=lambda *_: None)
    n = len(http.calls)
    assert D.discover(engine, api, cfg, log=lambda *_: None)["catalogue"] == "fresh"
    assert D.fetch_kept(engine, api, cfg, log=lambda *_: None)["to_fetch"] == 0 and len(http.calls) == n
    with engine.begin() as conn:  # the catalogue reports a newer copy
        conn.execute(D.datagov_catalogue.update().where(
            D.datagov_catalogue.c.index_name == KEEP["index_name"]).values(updated=KEEP["updated"] + 5))
    assert D.fetch_kept(engine, api, cfg, log=lambda *_: None)["fetch_ok"] == 1


ANSWER_URL = "https://bucketapi.rajyasabha.digital/public-bucket/rsdebate/assetstore/1/2/3/123?x=1"


def _answer(engine, i, date, house, records, body=None):
    """A Parliament answer we hold (documents, source sansad) whose annexure lists the records' projects."""
    text = body or "ANNEXURE\n" + "\n".join(f"| {n} | {r.get('name_of_project', '')} | {r.get('length', '')} |"
                                            for n, r in enumerate(records, 1))
    d = dict(id=f"d{i}", source="sansad", kind="parliament_question", url=ANSWER_URL.replace("123", str(i)), title="t",
             published_at=date, body=text, meta=db.dumps({"house": house, "number": 500 + i, "type": "UNSTARRED"}),
             content_hash=f"h{i}", first_seen_at="x", last_seen_at="x")
    with engine.begin() as conn:
        conn.execute(db.documents.insert().values(**{k: v for k, v in d.items() if k in db.documents.c}))


def _run(engine, records=RECORDS, answer=True):
    load_fixture(engine)
    C.rebuild(engine, log=lambda *_: None)
    D.ensure_tables(engine)
    api, _ = _api(engine, datasets={KEEP["index_name"]: {**KEEP, "records": records}})
    cfg = D.load_config()
    D.discover(engine, api, cfg, log=lambda *_: None)
    D.fetch_kept(engine, api, cfg, log=lambda *_: None)
    if answer:  # the Rajya Sabha answer of the title's date: the dataset's facts have a real source link
        _answer(engine, 1, "2026-02-04", "Rajya Sabha", records)


def _published(engine):
    with engine.connect() as conn:
        ev = [dict(r) for r in conn.execute(select(es.enrich_events).where(
            es.enrich_events.c.extractor == D.SOURCE)).mappings()]
        cs = [dict(r) for r in conn.execute(select(es.enrich_costs).where(
            es.enrich_costs.c.extractor == D.SOURCE)).mappings()]
        held = [dict(r) for r in conn.execute(select(D.datagov_held)).mappings()]
        rows = {r["row_no"]: dict(r) for r in conn.execute(select(D.datagov_rows)).mappings()}
    return ev, cs, held, rows


def test_link_publish_and_hold(engine):
    _run(engine)
    out = D.link_and_publish(engine, log=lambda *_: None)
    ev, cs, held, rows = _published(engine)
    assert rows[1]["entity_id"] == PKG10 and rows[1]["state"] == "published"
    assert {e["entity_id"] for e in ev} == {PKG10}  # no record is created for the unmatched row
    by = {(e["event_type"], e["date_kind"]): e for e in ev}
    assert by[("completion", "planned")]["event_date"] == "2026-06-30"
    assert by[("appointed_date", "actual")]["event_date"] == "2021-01-01"
    assert by[("status_under_construction", "reported")]["event_date"] == "2026-02-04"  # the question's date
    e = by[("completion", "planned")]
    data = json.loads(e["data"])
    assert e["confidence"] in (0.85, 0.7) and e["source"] == "datagov" and e["quote_verified"]
    url = ANSWER_URL.replace("123", "1")
    assert e["source_url"] == url and "api-key" not in url and all(x["source_url"] == url for x in [*ev, *cs])
    assert e["publisher"].startswith("Rajya Sabha Unstarred Q.501 of 2026-02-04 (table published on data.gov.in: ")
    assert data["link_kind"] == "parliament" and "search_url" not in data
    assert data["reference"] == "https://api.data.gov.in/swagger/" + KEEP["index_name"]
    assert data["dataset_title"] == TITLE and data["index_name"] == KEEP["index_name"]
    assert data["as_on"] == "2026-02-04" and data["question"]["house"] == "Rajya Sabha"
    assert data["delta_days"] > 1000 and data["progress_pct"] == 88.4
    assert "Rajya Sabha" in data["citation"] and "9876543210" not in e["quote"] and "Example Person" not in e["quote"]
    assert len(cs) == 1 and cs[0]["amount_inr"] == 10_125_000_000 and cs[0]["cost_kind"] == "sanctioned"
    assert cs[0]["confidence"] == round(e["confidence"] - 0.1, 2)
    assert {h["row_no"] for h in held} == {2, 3} and out["held"] == 2
    assert "total" in next(h["reason"] for h in held if h["row_no"] == 3)
    s = D.summary(engine)
    assert (s["catalogued"], s["kept"], s["rows_fetched"], s["held"]) == (4, 1, 3, 2)
    assert s["events_by_domain"] == {"highway": 3} and s["costs_by_domain"] == {"highway": 1}
    again = D.link_and_publish(engine, log=lambda *_: None)  # idempotent: the same set is re-published
    assert again["published_events"] == out["published_events"] == 3


def test_no_double_counting_with_parliament_answers(engine):
    _run(engine)
    now = db.now_iso()
    with engine.begin() as conn:  # the same answer already ingested as a Parliament annexure row
        conn.execute(es.enrich_events.insert().values(
            id="sansad-1", entity_id=PKG10, entity_kind="project", event_type="completion", stage="completion",
            event_date="2026-06-30", date_kind="planned", date_basis="stated", title="t", source="sansad",
            confidence=0.85, extractor="sansad_annexure", curated=False, first_seen_at=now, updated_at=now))
        conn.execute(es.enrich_costs.insert().values(
            id="sansad-c", entity_id=PKG10, entity_kind="project", item_type="document", item_id="d",
            cost_kind="sanctioned", amount_inr=10_125_000_000, basis="unknown", source="sansad", confidence=0.75,
            extractor="sansad_annexure"))
    D.link_and_publish(engine, log=lambda *_: None)
    ev, cs, _held, rows = _published(engine)
    assert ("completion", "2026-06-30") not in {(e["event_type"], e["event_date"]) for e in ev} and not cs
    assert {e["event_type"] for e in ev} == {"appointed_date", "status_under_construction"}
    with engine.begin() as conn:  # ... and when the answer gave every fact of the row, the row is a duplicate
        for i, (t, d) in enumerate([("appointed_date", "2021-01-01"), ("status_under_construction", "2026-02-04")]):
            conn.execute(es.enrich_events.insert().values(
                id=f"sansad-x{i}", entity_id=PKG10, entity_kind="project", event_type=t, stage="construction",
                event_date=d, date_kind="actual", title="t", source="sansad", confidence=0.85,
                extractor="sansad_annexure", curated=False))
    D.link_and_publish(engine, log=lambda *_: None)
    ev, cs, _held, rows = _published(engine)
    assert not ev and not cs and rows[1]["state"] == "duplicate"


def test_only_one_to_one_matches(engine):
    twice = [RECORDS[0], {**RECORDS[0], "document_id": 9, "sl__no_": 4, "revised": "31.12.2026"}]
    _run(engine, records=twice)
    D.link_and_publish(engine, log=lambda *_: None)
    ev, cs, held, rows = _published(engine)
    assert not ev and not cs and len(held) == 2
    assert all("not 1:1" in h["reason"] and h["candidate"] == PKG10 for h in held)


def test_dates_as_exported_and_status_from_text():
    assert D.excel_serial("45626") == "30-11-2024" and D.excel_serial("2031") is None and D.excel_serial("972000") is None
    h = ["Expressway", "Original Target Date of Commissioning", "Actual/Likely Date of Commissioning",
         "Physical Progress (in Percentage)", "Length (in Km)"]
    assert D.field_kinds(h) == ["name", "sched", "actual", "progress", "length"]
    f = D.map_row(h, ["Kanpur - Lucknow Expressway Package-1", "2025-07-30T02:52:05Z", "2026-03-31T02:52:05Z", "93.55",
                      "17.52"], "t", "2026-02-11")
    # a "likely" date after the table's own date is the revised target, not a completion
    assert (f["scheduled"], f["revised"], f["actual"]) == ("2025-07-30", "2026-03-31", None)
    k = D.map_row(["Project Name", "Date of completion", "Projected Ridership (Year)"], ["A - B bypass", "45626", "2031"],
                  "t", "2026-03-25")
    assert k["scheduled"] == "2024-11-30"
    assert "45626 [= 30-11-2024]" in D.row_quote([["Project Name", "A - B bypass"], ["Date of completion", "45626"]])
    cfg = D.load_config()
    done = D.title_status("Project-Wise Details of Completed National Highways (NHs) Projects in Kushinagar District "
                          "(in Reply to Starred Question as on 25 March 2026)", "highway", cfg)
    k = D.apply_title_status(k, ["Project Name", "Date of completion", "x"], done, "2026-03-25")
    assert (k["actual"], k["scheduled"], k["status"]) == ("2024-11-30", None, "completed")
    assert D.title_status("Metro Rail Project-wise Details of Metro Rail Projects Completed during 2025", "metro",
                          cfg) is None  # an inaugurated metro length is a section, not the line
    s = ["Project", "Status"]
    survey = D.map_row(s, ["Bhadrachalam-Kovvur (151 Km)", "Final location survey completed and alignment approval "
                                                           "taken up."], "t", "2016-07-29")
    assert survey["status"] is None and survey["length_km"] == 151.0  # a completed survey is not a completed line
    assert D.map_row(s, ["A - B section of NH-1", "Completed"], "t", "2026-01-01")["status"] == "completed"
    assert D.map_row(s, ["A - B section of NH-1", "PCC issued on 24/01/2020"], "t", "2026-01-01")["actual"] == "2020-01-24"
    assert D.field_kinds(["State/UT", "Ongoing Works - No.", "Ongoing Works - Cost (Rs. in Cr.)"])[1] is None
    term = D.map_row(["Project", "Revised Date of Completion", "Status"], ["DAK Expressway (Phase-I Pkg-VIII)",
                     "13-03-2025", "Project is under Foreclosure/Termination"], "t", "2026-02-04")
    assert [(e[0], e[1]) for e in D._events_for(term, "2026-02-04")] == [("termination", "2026-02-04")]


def test_nhai_code_in_the_row_is_the_record(engine):
    code = [{**RECORDS[0], "name_of_project": "N/01001/03008/RJ Delhi-Vadodara (Pkg-10) Under Construction",
             "length": ""}]
    _run(engine, records=code)
    D.link_and_publish(engine, log=lambda *_: None)
    _ev, _cs, _held, rows = _published(engine)
    assert rows[1]["entity_id"] == PKG10 and "NHAI project code" in rows[1]["link_reasons"]


def test_same_amount_on_two_projects_is_not_published(engine):
    other = {**RECORDS[1], "cost": 1012.5}  # the table repeats Pkg-10's cost on another project: a slip in the source
    _run(engine, records=[RECORDS[0], other])
    D.link_and_publish(engine, log=lambda *_: None)
    ev, cs, _held, rows = _published(engine)
    assert ev and not cs and "same amount" in rows[1]["why"]


def test_no_source_link_means_withheld(engine):
    _run(engine, answer=False)
    out = D.link_and_publish(engine, log=lambda *_: None)
    ev, cs, held, rows = _published(engine)
    # linked 1:1, facts mapped, but no clickable source: kept in the DB, nothing published, no search link invented
    assert not ev and not cs and out["links_by_kind"] == {"none": 1}
    assert rows[1]["entity_id"] == PKG10 and rows[1]["state"] == "withheld" and rows[1]["why"].startswith("no_source_link")
    assert out["withheld_rows_no_source_link"] == 1 and out["withheld_facts_by_domain"] == {"highway": 4}
    assert {h["row_no"] for h in held} == {2, 3}  # unmatched rows are held as before
    s = D.summary(engine)
    assert s["withheld_no_source_link"] == {"datasets": 1, "rows": 1, "rows_by_domain": {"highway": 1}}
    with engine.connect() as conn:
        cat = conn.execute(select(D.datagov_catalogue).where(
            D.datagov_catalogue.c.index_name == KEEP["index_name"])).mappings().one()
        assert (cat["link_kind"], cat["link_url"]) == ("none", None)
        assert D.card_events(conn, {PKG10: "nhai:N/01001/03008/RJ"}, with_costs=True) == {}
        assert D.answer_dates_needed(conn).keys() == {("2026-02-04", "highway")}
    assert not hasattr(D, "search_url")
    # the answer arrives (e.g. `tracker datagov answers`): the same rows are released with its link
    _answer(engine, 1, "2026-02-04", "Rajya Sabha", RECORDS)
    out = D.link_and_publish(engine, log=lambda *_: None)
    ev, cs, _held, rows = _published(engine)
    assert out["links_by_kind"] == {"parliament": 1} and len(ev) == 3 and len(cs) == 1 and rows[1]["state"] == "published"


def test_which_answer_is_the_source(engine):
    _run(engine, answer=False)
    _answer(engine, 2, "2025-12-10", "Rajya Sabha", RECORDS)            # the same table annexed on another day
    _answer(engine, 3, "2026-02-04", "Lok Sabha", RECORDS)              # the other house
    _answer(engine, 4, "2026-02-04", "Rajya Sabha", [], body="| 1 | Some other road |")
    assert D.link_and_publish(engine, log=lambda *_: None)["links_by_kind"] == {"none": 1}
    _answer(engine, 1, "2026-02-04", "Rajya Sabha", RECORDS)            # same house, date and table
    out = D.link_and_publish(engine, log=lambda *_: None)
    ev, cs, _held, _rows = _published(engine)
    assert out["links_by_kind"] == {"parliament": 1}
    assert {e["source_url"] for e in ev} == {ANSWER_URL.replace("123", "1")} == {c["source_url"] for c in cs}
    with engine.connect() as conn:
        cat = conn.execute(select(D.datagov_catalogue).where(
            D.datagov_catalogue.c.index_name == KEEP["index_name"])).mappings().one()
    assert (cat["link_kind"], cat["link_doc_id"]) == ("parliament", "d1")
    with engine.begin() as conn:  # twin answers of that day both carry the table: the lower question number
        conn.execute(db.documents.update().where(db.documents.c.id == "d4").values(
            body=conn.execute(select(db.documents.c.body).where(db.documents.c.id == "d1")).scalar()))
    D.link_and_publish(engine, log=lambda *_: None)
    with engine.connect() as conn:
        assert conn.execute(select(D.datagov_catalogue.c.link_doc_id)).scalar() == "d1"
    assert D.dataset_link({"title": "T", "public_url": "https://www.data.gov.in/resource/t"}, [], [])["kind"] == "page"


def test_card_shapes_for_rail_and_metro_exports(engine):
    _run(engine)
    D.link_and_publish(engine, log=lambda *_: None)
    with engine.connect() as conn:
        evs = D.card_events(conn, {PKG10: "nhai:N/01001/03008/RJ"}, with_costs=True)["nhai:N/01001/03008/RJ"]
        costs = D.card_costs(conn, {PKG10})[PKG10]
        assert D.card_events(conn, {"other": "x"}) == {}
    assert {e["event_type"] for e in evs} == {"datagov_completion", "datagov_appointed_date",
                                              "datagov_status_under_construction", "datagov_cost"}
    for e in evs:
        assert e["source"] == "datagov" and e["source_url"] == ANSWER_URL.replace("123", "1")
        assert json.loads(e["data"])["source_title"].startswith("Rajya Sabha Unstarred Q.501 of 2026-02-04")
    assert "1,012.50 crore (sanctioned cost)" in next(e["title"] for e in evs if e["event_type"] == "datagov_cost")
    assert costs[0]["cost_cr"] == 1012.5 and costs[0]["source_url"] and costs[0]["source_label"].startswith("Rajya Sabha Unstarred Q.501")


def test_estimated_cost_is_not_called_sanctioned(engine):
    fields = [dict(f, name="Approx. Estimated cost (Rs. in Cr)") if f["id"] == "cost" else f for f in FIELDS]
    load_fixture(engine)
    C.rebuild(engine, log=lambda *_: None)
    D.ensure_tables(engine)
    api, _ = _api(engine, catalogue=[{**KEEP, "field": fields}],
                  datasets={KEEP["index_name"]: {**KEEP, "field": fields, "records": RECORDS}})
    cfg = D.load_config()
    D.discover(engine, api, cfg, log=lambda *_: None)
    D.fetch_kept(engine, api, cfg, log=lambda *_: None)
    _answer(engine, 1, "2026-02-04", "Rajya Sabha", RECORDS)
    D.link_and_publish(engine, log=lambda *_: None)
    _ev, cs, _held, _rows = _published(engine)
    assert [c["cost_kind"] for c in cs] == ["dpr_estimate"]


def test_fetch_answers_only_the_dates_in_dataset_titles(engine, monkeypatch):
    from infra_tracker import enrich_sources as E

    _run(engine, answer=False)
    D.link_and_publish(engine, log=lambda *_: None)
    recs = {267: [  # newest first, like the API
        {"ses_no": "267", "qno": "9", "qtype": "UNSTARRED ", "ans_date": "06.02.2026", "adate": "2026-02-06",
         "min_name": "ROAD TRANSPORT AND HIGHWAYS", "qtitle": "A LATER DAY", "files": "https://x/later.pdf"},
        {"ses_no": "267", "qno": "501", "qtype": "UNSTARRED ", "ans_date": "04.02.2026", "adate": "2026-02-04",
         "min_name": None, "qtitle": "NH PROJECTS IN RAJASTHAN", "files": "https://x/table.pdf", "name": "A MEMBER"},
        {"ses_no": "267", "qno": "502", "qtype": "UNSTARRED ", "ans_date": "04.02.2026", "adate": "2026-02-04",
         "min_name": "ROAD TRANSPORT AND HIGHWAYS", "qtitle": "TOLL", "files": "https://x/other.pdf"},
        {"ses_no": "267", "qno": "503", "qtype": "UNSTARRED ", "ans_date": "04.02.2026", "adate": "2026-02-04",
         "min_name": "TEXTILES", "qtitle": "HANDLOOMS", "files": "https://x/textiles.pdf"},
        {"ses_no": "267", "qno": "1", "qtype": "STARRED ", "ans_date": "02.02.2026", "adate": "2026-02-02",
         "min_name": "ROAD TRANSPORT AND HIGHWAYS", "qtitle": "AN EARLIER DAY", "files": "https://x/earlier.pdf"}]}
    table = "ANNEXURE\n" + "\n".join(f"| {r['name_of_project']} |" for r in RECORDS)

    class Client:
        calls: list = []

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, params=None, ext=None):
            Client.calls.append(url)
            if params is not None:
                rows = recs.get(int(params["sessionFrom"]), [])
                page, size = int(params["page"]), int(params["size"])
                return type("F", (), {"text": json.dumps({"_metadata": {"totalElements": len(rows)},
                                                          "records": rows[(page - 1) * size:page * size]})})()
            body = (table if url.endswith("table.pdf") else "nothing of ours").encode()
            return type("F", (), {"content": b"%PDF" + body, "sha256": "s" + url[-9:], "id": "f1"})()

    monkeypatch.setattr(E, "polite", lambda *a, **k: Client())
    monkeypatch.setattr(E, "pdf_text_with_tables", lambda content: content[4:].decode())
    out = D.fetch_answers(engine, log=lambda *_: None)
    pdfs = [u for u in Client.calls if u.endswith(".pdf")]
    # only that day's road answers (by ministry or by title); not the textiles answer, not other days
    assert sorted(pdfs) == ["https://x/other.pdf", "https://x/table.pdf"] and out["answers_kept"] == 1
    with engine.connect() as conn:
        docs = [dict(r) for r in conn.execute(select(db.documents).where(
            db.documents.c.source == D.ANSWER_SOURCE)).mappings()]
    assert len(docs) == 1 and docs[0]["url"] == "https://x/table.pdf" and docs[0]["published_at"] == "2026-02-04"
    assert "MEMBER" not in docs[0]["meta"] and json.loads(docs[0]["meta"])["number"] == "501"
    res = D.link_and_publish(engine, log=lambda *_: None)
    ev, _cs, _held, _rows = _published(engine)
    assert res["links_by_kind"] == {"parliament": 1} and {e["source_url"] for e in ev} == {"https://x/table.pdf"}
    n = len(Client.calls)
    assert D.fetch_answers(engine, log=lambda *_: None) == {"dates_needed": 0, "dates_to_try": 0} and len(Client.calls) == n
