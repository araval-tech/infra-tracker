"""NHIDCL monthly project status register (sources/nhidcl_status.py).

Rows are copied from the 30-09-2026 edition (https://nhidcl.com/sites/default/files/2026-10/nhidcl-completed_and_
ongoing_projects_status_per_pmp_data_lake_portal_30-09-2026.pdf), e-mail column already absent; the registry rows are
shortened copies of the NHAI GeoServer `nhidcl_link_projects` records they match (Zojila, Z-Morh, Hunli-Anini)."""

import ssl

from sqlalchemy import select

from infra_tracker import db, enrich_store as es, registry
from infra_tracker.sources import nhidcl_status as N

HEADER = ["Sl. No.", "State/UT", "PMU Name", "PMP (UPN- ID)", "Project Stage", "Name of Project", "NH No. (Old/ New)",
          "Project Length (Km)", "Total Length Construc ted (KM)", "TPC (in Crore)", "Awarded Cost (in Cr.)",
          "Date of Award", "Appointed Date", "Physical Progress (%)", "Financial Progress (%)",
          "Scheduled Completion Date", "Likely Completion date as per PMP", "Actual Date of Completion",
          "Name of the Contractor", "Contractor Email id"]
ZMORH = ["158", "Jammu & Kashmir (RO- Srinagar)", "PMU- Sonamarg", "DN/09023/0 1005/SR", "Completed",
         "Construction Operation and Maintenance of 2L bi-directional single tube Z-Morh Tunnel (Sonamarg Tunnel)of "
         "6.412 km long with parallel 6.426 km long escape tunnel and 0.6 km long Ventilation Tunnel with approaches of "
         "length 5.568 Km from approximately km 69.000 to km 81.300 on new alignment between Kullan and Sonmarg in the "
         "UT of Jammu and Kashmir under Srinagar-Leh section on NH-1 (Srinagar- Sonamarg- Gumri road) on DBFOT "
         "(semi-Annuity basis)", "1", "11.98", "11.98", "2716.9", "2378.76", "12/19/2019", "6/24/2020", "100", "0",
         "12/21/2023", "-", "7/27/2024", "APCO Infratech Pvt. Ltd", "someone@example.com"]
ZOJILA = ["159", "Jammu & Kashmir (RO- Srinagar)", "PMU- Sonamarg", "DN/09023/0 2001/SR", "Ongoing",
          "Construction of (I) Connecting road from Z-Morh Tunnel to Zojila Tunnel (Road Length= 18.475km) in F.Y.- "
          "2020-21 and (II) 14.150 Km long 2-L Bi- directional single tube Zoji-la Tunnel accross Zojila Pass on "
          "Sonamarg - Kargil section from Km 82 to Km 118 of NH-01 under PMDP", "1", "30.893", "16.96", "6808.69",
          "4509.5", "8/25/2020", "10/1/2020", "68.8", "63.15", "9/30/2026", "2/28/2028", "-",
          "Megha Engineering & Infrastructures Ltd (MEIL)", "x@meil.example"]
HUNLI = ["44", "Arunachal Pradesh", "PMU- Roing", "DN/19011/0 1003/AR", "Completed",
         "Construction of 2-lane of Hunli-Anini road from Existing km. 120.000 to km. 131.920 on NH-313 in Arunachal "
         "Pradesh on EPC mode", "313", "10.3", "10.3", "145.17", "120.5", "3/31/2015", "6/1/2015", "100", "99",
         "5/31/2018", "Physically Completed C.C Under Issue", "-", "TTC Infra India", "ttc@example.com"]
BRIDGE = ["37", "Arunachal Pradesh", "PMU- Roing", "DN/19011/0 1009/AR", "Completed",
          "Construction of 1 Major bridges at Existing Ch. 23+650 (Design Ch. 23+550) of bridge span 60m on Hunli-"
          "Anini road from km 21.5 to km 37.5 on NH-313", "313", "0.12", "0.12", "18.2", "15.1", "1/10/2019",
          "3/1/2019", "100", "100", "3/1/2020", "-", "2/2/2021", "Mohan Lal Jain", "mlj@example.com"]

REG = [
    {"id": "nhidcl:60059", "native_id": "60059", "public_id": "nhidcl-60059", "name": "Zojila Tunnel Construction",
     "nh": "1", "states": ["Jammu and Kashmir"], "length_km": 14.3, "cost_cr": 6658.42, "contractor": "ITNL",
     "attrs": {"name": "Kargil-Srinagar", "chainage": None}},
    {"id": "nhidcl:60060", "native_id": "60060", "public_id": "nhidcl-60060", "name": "Gagangir-Sonamarg", "nh": "1",
     "states": ["Jammu and Kashmir"], "length_km": 7.0, "cost_cr": 2680.0,
     "contractor": "M/s Srinagar Sonamarg Tunnelway Limited", "attrs": {"name": "Kargil-Srinagar"}},
    {"id": "nhidcl:60030", "native_id": "60030", "public_id": "nhidcl-60030", "name": "Hunli-Anini (km 120 to 131.9)",
     "nh": "313", "states": ["Arunachal Pradesh"], "length_km": 10.3, "cost_cr": 145.0, "contractor": "M/s TTC Infra India",
     "attrs": {"name": "Construction of 2 lane", "chainage": "Km 120.00 to Km 131.920"}},
    {"id": "nhidcl:60014", "native_id": "60014", "public_id": "nhidcl-60014", "name": "Hunli-Anini (km 21.5-km 37.5)",
     "nh": "313", "states": ["Arunachal Pradesh"], "length_km": 16.0, "cost_cr": 245.0,
     "contractor": "M/s Madhucon Projects Ltd.", "attrs": {"name": "Construction of 2 lane", "chainage": "21.5 to 37.5"}},
]


def _load(engine):
    es.ensure_tables(engine)
    N.ensure_tables(engine)
    with engine.begin() as conn:
        for r in REG:
            conn.execute(db.registry_projects.insert().values(
                id=r["id"], agency="NHIDCL", native_id=r["native_id"], public_id=r["public_id"],
                layer="nhidcl_link_projects", name=r["name"], nh=r["nh"], states=db.dumps(r["states"]),
                length_km=r["length_km"], cost_cr=r["cost_cr"], cost_inr=int(r["cost_cr"] * 1e7),
                contractor=r["contractor"], attrs=db.dumps(r["attrs"]), status_key="not_published",
                source_updated_at="2018-06-01T13:40", dq_flags=db.dumps(["stale_record"]), version=1, present=True))


class _FakePage:
    def __init__(self, tables, text=""):
        self._t, self._x = tables, text

    def extract_tables(self):
        return self._t

    def extract_text(self):
        return self._x


class _FakePdf:
    def __init__(self, pages):
        self.pages = pages

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _fake_pdf(monkeypatch, rows):
    import pdfplumber

    pages = [_FakePage([[["State/UT", "Nos."], ["Assam", "36"]]], "Overall Summary of NHIDCL Road Works as on 30-09-2026"),
             _FakePage([[HEADER, *rows]])]
    monkeypatch.setattr(pdfplumber, "open", lambda *_a, **_k: _FakePdf(pages))


def test_extract_drops_email_column_and_reads_as_on(monkeypatch):
    _fake_pdf(monkeypatch, [ZMORH, ZOJILA, HUNLI, BRIDGE])
    cells, meta = N.extract_tables(b"%PDF-fake")
    assert meta["as_on"] == "2026-09-30" and len(cells) == 4
    assert all(len(r) == len(N.KEYS) for r in cells)
    flat = " ".join(" ".join(r) for r in cells)
    assert "@" not in flat and "example.com" not in flat  # the e-mail column never leaves extract_tables
    assert cells[0][N.KEYS.index("upn")] == "DN/09023/0 1005/SR"


def test_dates_status_contractor(monkeypatch):
    _fake_pdf(monkeypatch, [ZMORH, ZOJILA, HUNLI, BRIDGE])
    cells, _ = N.extract_tables(b"%PDF-fake")
    assert N.date_order(cells) == "MDY"
    assert N.parse_date("16-03-2024", "MDY") == "2024-03-16"  # a dash date is always D-M-Y
    assert N.parse_date("3/4/2024", "?") is None  # ambiguous order: no date rather than a guess
    rows = {r["sl"]: r for r in N.normalise(cells, "MDY")}
    z = rows[159]
    assert (z["upn"], z["status_key"], z["award_date"], z["appointed_date"]) == (
        "DN/09023/02001/SR", "under_construction", "2020-08-25", "2020-10-01")
    assert (z["scheduled_completion"], z["likely_completion"], z["tpc_cr"], z["physical_pct"]) == (
        "2026-09-30", "2028-02-28", 6808.69, 68.8)
    assert rows[158]["status_key"] == "completed" and rows[158]["actual_completion"] == "2024-07-27"
    h = rows[44]
    assert h["status_key"] == "open_to_traffic" and h["note"] == "Physically Completed C.C Under Issue"
    assert rows[37]["contractor"] is None and rows[37]["contractor_withheld"] is True  # a person's name: withheld
    assert N.contractor_of("Satish Aggarwal & Co.") == ("Satish Aggarwal & Co.", False)
    assert N.contractor_of("To be Re-awarded") == (None, False)
    assert N.status_of("Terminated- To be Reawarded", "-", None, None) == "terminated"
    assert N.status_of("Sanctioned not Awarded", "-", None, None) == "approved_not_awarded"
    assert N.status_of("Awarded, Not Appointed", "-", None, None) == "awarded_not_started"
    # Hisaab's 31-08-2026 edition printed D/M/Y
    row = ["" for _ in N.KEYS]
    row[N.KEYS.index("award_date")] = "25/08/2020"
    assert N.date_order([row]) == "DMY"
    assert N.status_of("Physically Completed & CC Under Issue", "-", None, None) == "open_to_traffic"  # Feb-2026 labels
    assert N.status_of("Under Construction (AD issued)", "-", None, "2020-01-01") == "under_construction"


def test_feb_layout_pmis_id(monkeypatch, engine):
    """Editions up to Feb-2026 print 22 columns, with NHIDCL's PMIS id (= the GeoServer record's bpid) and the date
    of sanction; the id matches the record exactly and is carried to later editions by UPN."""
    import pdfplumber
    head = HEADER[:3] + ["PMIS ID"] + HEADER[3:4] + ["Project Status"] + HEADER[5:9] + [
        "Final Sanctioned Cost/ TPC (in Crore)", "Awarded Cost (in Cr.)", "Date of Sanction"] + HEADER[11:]
    row = ["44", "Arunachal Pradesh", "PMU- Roing", "60030", "DN/19011/ 01003/AR",
           "Physically Completed & CC Under Issue", "2-lane road (no place names in this copy)", "313", "10.3", "10.3",
           "145.17", "120.5", "01-03-2015", "31-03-2015", "01-06-2015", "100", "99", "31-05-2018", "-", "-",
           "TTC Infra India", "ttc@example.com"]
    pages = [_FakePage([], "Overall Summary of NHIDCL Road Works as on 28.02.2026"), _FakePage([[head, row]])]
    monkeypatch.setattr(pdfplumber, "open", lambda *_a, **_k: _FakePdf(pages))
    cells, meta = N.extract_tables(b"%PDF-feb")
    assert N.date_order(cells) == "?"  # all dashes: D-M-Y by format
    r = N.normalise(cells, "?")[0]
    assert (r["pmis_id"], r["sanction_date"], r["award_date"], r["status_key"]) == (
        "60030", "2015-03-01", "2015-03-31", "open_to_traffic")
    _load(engine)
    with engine.connect() as conn:
        recs = N.build_records(conn)
    m = N.match_row(r, recs, {x.registry_id.split(":")[1]: x for x in recs})
    assert (m.status, m.registry_id, m.score) == ("accepted", "nhidcl:60030", 1.0)


def test_report_links_and_tls_context():
    html = ('<a href="/sites/default/files/2024-05/sh.-nitin-gadkari-ji-message.pdf">m</a>'
            '<a href="https://nhidcl.com/sites/default/files/2026-10/nhidcl-completed_and_ongoing_projects_status_per_'
            'pmp_data_lake_portal_30-09-2026.pdf">status</a>')
    links = N.report_links(html)
    assert len(links) == 1 and links[0]["as_on"] == "2026-09-30"
    ctx = N.ssl_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    assert not ctx.verify_flags & ssl.VERIFY_X509_PARTIAL_CHAIN  # the pinned intermediate is not a trust anchor
    assert any("R36" in str(c.get("subject")) for c in ctx.get_ca_certs())


def _ingest(engine, monkeypatch, rows):
    _fake_pdf(monkeypatch, rows)

    class _Cl:
        def store_content(self, url, blob, **kw):
            from infra_tracker.http import Fetch
            return Fetch("f1", url, 200, blob, "application/json", "x", "data/raw/nhidcl_status/x.json")

    return N.ingest_pdf(engine, _Cl(), "https://nhidcl.com/sites/default/files/2026-10/r_30-09-2026.pdf",
                        b"%PDF-fake", log=lambda *_: None)


def test_match_publish_and_overlay(engine, monkeypatch):
    _load(engine)
    res = _ingest(engine, monkeypatch, [ZMORH, ZOJILA, HUNLI, BRIDGE])
    assert res["rows"] == 4 and res["date_order"] == "MDY"
    out = N.link_and_publish(engine, log=lambda *_: None)
    with engine.connect() as conn:
        m = {r.sl: r for r in conn.execute(select(N.nhidcl_rows))}
        stored = conn.execute(select(N.nhidcl_reports.c.text)).scalar()
    assert "@" not in stored
    assert (m[159].match, m[159].registry_id) == ("accepted", "nhidcl:60059")  # Zojila: name + NH-1 + TPC
    assert (m[158].match, m[158].registry_id) == ("accepted", "nhidcl:60060")  # Z-Morh: Sonamarg + NH-1 + TPC
    assert (m[44].match, m[44].registry_id) == ("accepted", "nhidcl:60030")
    assert m[37].match == "part" and m[37].registry_id == "nhidcl:60014"  # a bridge on a 16 km stretch
    assert out["records_with_status"] == 3
    with engine.connect() as conn:
        ev = [dict(r) for r in conn.execute(select(es.enrich_events).where(es.enrich_events.c.extractor == N.SOURCE)).mappings()]
        cs = [dict(r) for r in conn.execute(select(es.enrich_costs).where(es.enrich_costs.c.extractor == N.SOURCE)).mappings()]
    zoj = {(e["event_type"], e["date_kind"]): e for e in ev if e["entity_id"] == "nhidcl-60059"}
    assert zoj[("award", "actual")]["event_date"] == "2020-08-25" and zoj[("award", "actual")]["confidence"] == 0.9
    assert zoj[("completion", "planned")]["event_date"] == "2028-02-28"  # likely completion = the revised target
    assert all(e["quote_verified"] and e["date_verified"] for e in ev)
    assert not [e for e in ev if e["entity_id"] == "nhidcl-60014"]  # parts are never published
    assert {(c["entity_id"], c["cost_kind"], c["basis"]) for c in cs if c["entity_id"] == "nhidcl-60060"} == {
        ("nhidcl-60060", "sanctioned", "total_project_cost"), ("nhidcl-60060", "awarded_bid", "bid_project_cost")}
    with engine.connect() as conn:
        rows = {r["id"]: r for r in registry.load_rows(conn)}
        raw = conn.execute(select(db.registry_projects.c.status_key).where(
            db.registry_projects.c.id == "nhidcl:60059")).scalar()
    z = rows["nhidcl:60059"]
    assert raw == "not_published"  # the stored row is never changed
    assert (z["status_key"], z["physical_pct"], z["scheduled_completion_date"], z["cost_cr"]) == (
        "under_construction", 68.8, "2026-09-30", 6808.69)
    assert z["contractor"].startswith("Megha Engineering") and z["source_updated_at"] == "2026-09-30"
    assert z["status_source"]["upn"] == "DN/09023/02001/SR" and z["status_source"]["replaced"]["contractor"] == "ITNL"
    assert rows["nhidcl:60030"]["status_key"] == "open_to_traffic"
    assert rows["nhidcl:60014"]["status_key"] == "not_published" and "status_source" not in rows["nhidcl:60014"]
    s = N.summary(engine)
    assert s["records_moved_to_status"] == 3 and s["moved_by_status"] == {
        "under_construction": 1, "completed": 1, "open_to_traffic": 1}


def test_history_between_editions(engine, monkeypatch):
    _load(engine)
    earlier = [*ZOJILA]
    earlier[9], earlier[16] = "6500.00", "12/31/2027"  # TPC and likely completion in an earlier edition
    _fake_pdf(monkeypatch, [earlier])
    import pdfplumber
    pages = [_FakePage([], "Overall Summary of NHIDCL Road Works as on 31-08-2026"), _FakePage([[HEADER, earlier]])]
    monkeypatch.setattr(pdfplumber, "open", lambda *_a, **_k: _FakePdf(pages))

    class _Cl:
        def store_content(self, url, blob, **kw):
            from infra_tracker.http import Fetch
            return Fetch("f0", url, 200, blob, "application/json", "y", "data/raw/nhidcl_status/y.json")

    N.ingest_pdf(engine, _Cl(), "https://nhidcl.com/a_31-08-2026.pdf", b"%PDF-older", log=lambda *_: None)
    _ingest(engine, monkeypatch, [ZOJILA])
    N.link_and_publish(engine, log=lambda *_: None)
    with engine.connect() as conn:
        ev = [dict(r) for r in conn.execute(select(es.enrich_events).where(es.enrich_events.c.entity_id == "nhidcl-60059")).mappings()]
    rev = [e for e in ev if e["event_type"] == "cost_revision"]
    assert len(rev) == 1 and '"previous_tpc_cr": 6500.0' in rev[0]["data"]
    slip = [e for e in ev if e["event_type"] == "completion" and "delta_days" in (e["data"] or "")]
    assert slip and '"previous": "2027-12-31"' in slip[0]["data"]


# ---------------------------------------------------------------------------
# register-only records (sources/nhidcl_records.py)
# ---------------------------------------------------------------------------

FRONTIER = ["24", "Arunachal Pradesh", "PMU- Roing", "DN/09013/0 1010/AR", "Ongoing",
            "Construction of Intermediate Lane with Hard Shoulder of Hunli to Hayuliang (Package-I) from Design Km "
            "0.000 to Km 53.000 (Design Length 53.000 km, Greenfield) Section of Frontier Highway (NH-913) in the State "
            "of Arunachal Pradesh on EPC Mode", "913", "53", "4.1", "1262.43", "518.16", "12/13/2024", "3/20/2025",
            "12.5", "9", "3/19/2028", "3/19/2028", "-", "Example Infra Projects Pvt. Ltd.", "a@example.com"]
LANDSLIDE = ["376", "Uttarakhand", "PMU- Chamoli", "DN/08058/0 1001/UK", "Completed",
             "Rehabilitation/ treatment of landslide location with slope protection work and drainage improvement at "
             "Nandprayag (Km 420.400), Maithana (km 423.500), Birahi (km 437.400) & Gulabkoti (Km 464.400) on NH-58",
             "58/07", "0.775", "0.775", "57.66", "44.92", "3/1/2017", "5/1/2017", "100", "98", "4/30/2019", "-",
             "6/30/2021", "R.G. Buildwell Engineers LTD.", "b@example.com"]


def test_register_only_records(engine, monkeypatch):
    from infra_tracker.sources import nhidcl_records as NR

    _load(engine)
    with engine.begin() as conn:  # a MoRTH record of the same landslide work: the row is merged, never double-listed
        conn.execute(db.registry_projects.insert().values(
            id="morth:50299", agency="MoRTH", native_id="50299", public_id="morth-50299", layer="morth_link_projects",
            name="Nandaprayag - Maithana- Birahi-Gulabkothi", nh="7", nh_old="58", states=db.dumps(["Uttarakhand"]),
            length_km=1.0, cost_cr=58.0, cost_inr=580000000, contractor="M/s RG Buildwell Engineers Limited",
            attrs=db.dumps({"chainage": "420 TO 465"}), status_key="not_published", version=1, present=True))
    _ingest(engine, monkeypatch, [ZOJILA, FRONTIER, LANDSLIDE])
    out = N.link_and_publish(engine, log=lambda *_: None)
    assert out["register_only_records"]["created"] == 1
    with engine.connect() as conn:
        rows = {r["id"]: r for r in registry.load_rows(conn)}
        m = {r.sl: r for r in conn.execute(select(N.nhidcl_rows))}
        vers = [dict(v) for v in conn.execute(select(db.registry_project_versions).where(
            db.registry_project_versions.c.registry_id == "nhidcl:DN/09013/01010/AR")).mappings()]
    new = rows["nhidcl:DN/09013/01010/AR"]  # no PMIS id printed: the UPN is the key
    assert new["public_id"] == "nhidcl-dn-09013-01010-ar" and new["layer"] == NR.LAYER and new["agency"] == "NHIDCL"
    assert (new["status_key"], new["status_raw"], new["nh"], new["length_km"], new["mode_raw"]) == (
        "under_construction", "Ongoing", "913", 53.0, "EPC")
    assert (new["loa_date"], new["appointed_date"], new["scheduled_completion_date"], new["physical_pct"]) == (
        "2024-12-13", "2025-03-20", "2028-03-19", 12.5)
    assert new["cost_cr"] == 1262.43 and new["attrs"]["awarded_cost_cr"] == 518.16  # project cost / awarded cost apart
    assert new["contractor"] == "Example Infra Projects Pvt. Ltd." and "@" not in db.dumps(new)
    assert new["geometry"] is None and new["states"] == ["Arunachal Pradesh"] and len(new["name"]) <= 150
    assert new["status_source"]["upn"] == "DN/09013/01010/AR"
    assert [v["kind"] for v in vers] == ["baseline"]
    assert (m[24].match, m[24].registry_id) == ("accepted", "nhidcl:DN/09013/01010/AR")
    assert (m[376].match, m[376].registry_id) == ("accepted", "morth:50299")  # merged into the MoRTH record
    assert rows["morth:50299"]["status_key"] == "completed" and rows["morth:50299"]["status_source"]
    with engine.connect() as conn:
        ev = {(e.entity_id, e.event_type, e.date_kind) for e in conn.execute(select(es.enrich_events))}
    assert ("nhidcl-dn-09013-01010-ar", "award", "actual") in ev and ("morth-50299", "completion", "actual") in ev
    # the same edition again: nothing new
    again = N.link_and_publish(engine, log=lambda *_: None)["register_only_records"]
    assert again["created"] == 0 and again["unchanged"] == 1 and again["versions"] == 0
    # the next edition: progress and the scheduled date move -> one version, events from the report
    later = [*FRONTIER]
    later[13], later[15] = "20.5", "9/30/2028"
    import pdfplumber
    pages = [_FakePage([], "Overall Summary of NHIDCL Road Works as on 31-10-2026"), _FakePage([[HEADER, later]])]
    monkeypatch.setattr(pdfplumber, "open", lambda *_a, **_k: _FakePdf(pages))

    class _Cl:
        def store_content(self, url, blob, **kw):
            from infra_tracker.http import Fetch
            return Fetch("f2", url, 200, blob, "application/json", "z", "data/raw/nhidcl_status/z.json")

    N.ingest_pdf(engine, _Cl(), "https://nhidcl.com/b_31-10-2026.pdf", b"%PDF-later", log=lambda *_: None)
    nxt = N.link_and_publish(engine, log=lambda *_: None)["register_only_records"]
    assert nxt["updated"] == 1 and nxt["versions"] == 1 and nxt["events"] == 2
    with engine.connect() as conn:
        evs = [dict(e) for e in conn.execute(select(db.events).where(
            db.events.c.item_id == "nhidcl:DN/09013/01010/AR")).mappings()]
        row = conn.execute(select(db.registry_projects).where(
            db.registry_projects.c.id == "nhidcl:DN/09013/01010/AR")).mappings().first()
    assert {e["event_type"] for e in evs} == {"progress_reported", "scheduled_completion_changed"}
    assert all(e["source"] == "nhidcl_status" and e["source_url"].endswith("b_31-10-2026.pdf") for e in evs)
    assert row["version"] == 2 and row["physical_pct"] == 20.5


def test_data_lake_snapshot_leaves_register_records(engine):
    """A Data Lake snapshot of the NHIDCL layer never delists (or diffs) a register-only record."""
    _load(engine)
    with engine.begin() as conn:
        conn.execute(db.registry_projects.insert().values(
            id="nhidcl:DN/1", agency="NHIDCL", native_id="DN/1", public_id="nhidcl-dn-1", name="x",
            layer="nhidcl_status_register", status_key="under_construction", version=1, present=True))
        st = registry.apply_snapshot(conn, None, "NHIDCL", {}, snapshot_date="2026-11-26", snapshot_id=None,
                                     layer="nhidcl_link_projects", has_baseline=True)
        present = conn.execute(select(db.registry_projects.c.present).where(
            db.registry_projects.c.id == "nhidcl:DN/1")).scalar()
    assert st["delisted"] == len(REG) and present


def test_short_name_and_nh_cell():
    from infra_tracker.sources import nhidcl_records as NR

    assert NR.nh_fields("223/ 4") == ("4", "223") and NR.nh_fields("913") == ("913", None)
    assert NR.nh_fields("37 & 306") == ("37 & 306", None) and NR.nh_fields("-") == (None, None)
    long = FRONTIER[5] + " under SARDP-NE"
    s = NR.short_name(long)
    assert len(s) <= 150 and long.startswith(s.rstrip("…")) and NR.short_name("Short name") == "Short name"


def test_a_rejected_register_row_no_longer_sets_the_status(engine, monkeypatch, tmp_path):
    """config/rejected_links.toml: a register row a person found to be another work leaves the record's status as the
    Data Lake has it; the audit reads the same overlay (the status the page shows)."""
    from infra_tracker import audit as A
    from infra_tracker import rejected_links as R
    _load(engine)
    _ingest(engine, monkeypatch, [ZMORH, ZOJILA, HUNLI, BRIDGE])
    N.link_and_publish(engine, log=lambda *_: None)
    rows = [{"id": "nhidcl:60030", "agency": "NHIDCL", "public_id": "nhidcl-60030", "layer": "nhidcl_link_projects",
             "status_key": "not_published", "source_updated_at": "2018-06-01T13:40"}]
    assert A.page_status(str(tmp_path / "test.db"), rows) == 1 and rows[0]["status_key"] == "open_to_traffic"
    rj = R.Rejections([{"id": "hunli-row", "entity": "nhidcl-60030", "source": "nhidcl_status",
                        "match": "Hunli-Anini road from Existing km. 120.000", "reason": "test: another work",
                        "reviewed": "2026-12-03"}])
    monkeypatch.setattr(R, "current", lambda: rj)
    with engine.connect() as conn:
        got = {r["id"]: r for r in registry.load_rows(conn)}
    assert got["nhidcl:60030"]["status_key"] == "not_published" and "status_source" not in got["nhidcl:60030"]
    assert got["nhidcl:60059"]["status_key"] == "under_construction"  # other rows still apply
