"""Exporter: verified extension counts, per-km rules, source state, public mode (fixes 2, 4, 7, 10)."""

import json

from infra_tracker import db, export, pipeline

# --- fix 10: ₹ cr/km only from a clear length --------------------------------------------------------------

AMARAVATI_PKG1 = ("Cons of 6 Lane Access Controlled Amaravati Outer Ring Road from Kanchikacherla to Nandigama on Hybrid "
                  "Annuity Mode in the state of Andhra Pradesh. Package 1 (Km. 189.000 to 189.930 and from Km.0.000 to Km.27.000)")
VARANASI_PKG1 = ("Development of a Link/Connector Corridor connecting the NH 31 and Varanasi Ring Road along the River Varuna "
                 "for Decongestion of Varanasi City PKG 1 from Km 0.000 to Km 11.744 (TL 28.498 Km including "
                 "MCW/Flyover/Loop/Ramp/Link Road) in UP on HAM.")


def test_known_bad_rows():
    km, basis, v, note = export.per_km(AMARAVATI_PKG1, 29_754_700_000)  # was 3199 cr/km from a 0.93 km piece
    assert v is None and km is None and "several sections" in note
    km, basis, v, note = export.per_km(VARANASI_PKG1, 30_268_800_000)  # was 257.74 from the 11.744 km chainage
    assert (km, basis, v, note) == (28.498, "stated length", 106.21, None)


def test_stated_lengths_win():
    for title, km in [("4L of Kolhapur Sangli sec from km 0.00 to km 7.738 n km 145.300 to km171.171 Length33.609 km", 33.609),
                      ("OTI works in Damoh from Design Ch. Km 0.000 to Km 4.050 Lgth4.050km comprising white topping", 4.05),
                      ("Six-laning of NH-65 Section Ch.39.85 to Ch.221.15 (181.30 Km) (Pkg-1) under BOT Mode", 181.3),
                      ("Const. of 4L from Kadur Km 256.530 to Hasnapur Km 267.360 of NH167 L 10.830km under NH O", 10.83),
                      ("4L of Jagtial Karimnagar from Design Ch.0.000 Existing chainage 90.500 to Design Ch.58.866 km "
                       "near SH-1 Ch. 170.400 km DL 58.866 km on DBFOT mode", 58.866)]:
        assert export.title_length_km(title)[:2] == (km, "stated length"), title


def test_chainage_only_for_one_clear_range():
    assert export.title_length_km("Six laning of Atkadih to Gorhar Section of NH 19 from Km 320.800 to km 326.160")[:2] == \
        (5.36, "chainage range")
    assert export.title_length_km("from MDR Junction at ch.40.900 Dhunda Village-Junction NH3 ch.70.950 "
                                  "(Km 40.900-Km 70.950 Pkg-2)")[:2] == (30.05, "chainage range")  # same range twice
    for title in ["Flyover at Dedwa village at Km 276.110 and Kurja Phanta Junction at Km 162.332 on NH 68",
                  "Overlay from Km.18.056 to Km.87.000 (excluding Km 27.450 to 29.200) and from Km 133.720 to Km 140.960",
                  "Package 3 (from Design Ch. Km. 83.000 to 133.500) (Narakoduru Spur from Design Km.0.000 to Km.5.300)",
                  "Construction of 03 nos. of 3 lane ROBs and 07 no of VUPs from Km. 20.500 to Km. 200.000",
                  "Major Bridge across river Teesta starting around km 591.310 of NH-10"]:
        km, basis, note = export.title_length_km(title)
        assert km is None and note, title


def test_sanity_bound_needs_a_structure():
    road = "Construction of 4-lane road from Km 0.000 to Km 1.000 on EPC"
    km, _, v, note = export.per_km(road, 5_000_000_000)  # ₹500 cr for 1 km of road
    assert km == 1.0 and v is None and "implausible" in note
    assert export.per_km(road.replace("4-lane road", "twin-tube tunnel"), 5_000_000_000)[2] == 500.0
    assert export.per_km(road.replace("4-lane road", "6L elevated corridor"), 5_000_000_000)[2] == 500.0


# --- fix 4: extension counts are exact wherever the history is held ------------------------------------------

def _tender(conn, tid, title, detail, closing="2026-12-03T11:00"):
    conn.execute(db.tenders.insert().values(tender_id=tid, source="cppp", org="National Highways Authority of India",
                                            org_chain="National Highways Authority of India||Telangana Division",
                                            title=title, published_at="2025-11-14T16:20", closing_at=closing,
                                            status="live", detail=db.dumps(detail)))


def _corr(conn, tid, no, due, pub=None, ctype="Date"):
    conn.execute(db.corrigenda.insert().values(id=f"{tid}#{ctype}#{no}", tender_id=tid, corr_type=ctype, corr_no=no,
                                               title=f"Corrigendum {no}", published_at=pub,
                                               critical_dates=db.dumps({"bid_submission_end_at": due})))


def test_extension_basis(engine):
    with engine.begin() as conn:
        _tender(conn, "A_1", "4-laning of X on HAM", {"bid_submission_end_at": "2026-02-12T11:00",
                                                    "corrigenda": [{"type": "Date", "title": "Corrigendum 3"}]},
                closing="2026-02-12T11:00")
        _corr(conn, "A_1", 0, "2025-12-18T11:00")
        _corr(conn, "A_1", 1, "2026-01-15T11:00", "2025-12-16T15:49")
        _corr(conn, "A_1", 2, "2026-01-15T16:00", "2026-01-10T10:00")  # time only: not an extension
        _corr(conn, "A_1", 3, "2026-02-12T11:00", "2026-01-14T12:03")
        _tender(conn, "B_1", "4-laning of Y on EPC", {"bid_submission_end_at": "2026-12-03T11:00",
                                                    "corrigenda": [{"type": "Other", "title": "Revised RFP"}]})
        _tender(conn, "C_1", "6-laning of Z on BOT", {"bid_submission_end_at": "2026-12-03T11:00",
                                                    "corrigenda": [{"type": "Date", "title": "Corrigendum IV"}]})
        _tender(conn, "D_1", "IE Services for 4-laning of X on HAM mode", {"corrigenda": []})
    with engine.connect() as conn:
        rows = {r["id"]: r for r in export.build_tender_rows(conn, {})}
    a, b, c, d = rows["A_1"], rows["B_1"], rows["C_1"], rows["D_1"]
    assert (a["extensions"], a["extensions_basis"], a["days_slipped"], a["original_close"]) == (2, "history", 56, "2025-12-18T11:00")
    assert (b["extensions"], b["extensions_basis"], b["days_slipped"], b["original_close"]) == (0, "none_listed", 0, b["current_close"])
    assert (c["extensions"], c["extensions_basis"], c["corrigenda_seen"]) == (None, "detail_titles", 4)  # history missing
    assert (d["kind"], d["mode"], d["mode_label"]) == ("consultancy", "consultancy", "Consultancy · project HAM")
    totals = export.tender_totals(list(rows.values()))
    assert totals["extended"] == 1 and totals["extended_unverified"] == 1 and totals["days_slipped_median"] == 56
    assert totals["extension_step_median"] == 28  # +28 d and +28 d
    sw = export.slip_watch(list(rows.values()))
    assert [s["id"] for s in sw] == ["C_1", "A_1"]  # longest bid window first; B (never extended) is out


# --- fix 7: cumulative source state ------------------------------------------------------------------------------

def test_source_overview_shows_what_is_held(engine):
    with engine.begin() as conn:
        db.set_source_status(conn, "pib", "works", "3 keyword searches; 8 releases matched, 0 fetched")
        for i in range(2):
            conn.execute(db.documents.insert().values(id=f"d{i}", source="pib", url=f"https://pib/{i}", kind="press_release"))
        conn.execute(db.fetches.insert().values(id="f1", source="pib", url="https://pib/0", fetched_at="2026-11-07T16:25:10+00:00",
                                                status=200))
        conn.execute(db.runs.insert().values(id="r1", command="crawl", started_at="x", finished_at="2026-11-07T16:28:22+00:00",
                                             stats=db.dumps({"sources": {"pib": {"status": "works", "counts": {"new_docs": 0},
                                                                                 "reason": None}}})))
    with engine.connect() as conn:
        (pib,) = pipeline.source_overview(conn)
    assert pib["held"] == {"documents": 2} and pib["last_success_at"] == "2026-11-07T16:25:10+00:00"
    assert pib["last_run"]["counts"] == {"new_docs": 0} and pib["reason"] is None


# --- fix 2: the page embeds only what it renders ------------------------------------------------------------------

def _bundle():
    src = {"source": "bse", "label": "BSE", "status": "blocked", "raw_status": "blocked", "reason": "blocked by the site",
           "detail": "probe: HTTP 301 ...", "checked_at": "2026-11-07T16:28:18+00:00", "held": {}, "last_success_at": None,
           "last_run": {"counts": {"probe_ok": 0}}, "last_run_new": None}
    project = {"slug": "p", "name": "P", "state": "S", "agency": "NHAI", "mode": "BOT", "length_km": 1.0, "nh_numbers": ["1"],
               "aliases": ["X"], "primary_patterns": ["\\bx\\b"], "conflict_terms": ["Y"], "queries": {"news": ["x"]},
               "notes": "internal", "unique_tokens": ["1.0"], "ref_prefixes": ["TG/"]}
    pj = {"project": project, "events": [{"id": "e", "saved_copy": "data/raw/cppp/x.html", "title": "t"}],
          "costs": [{"id": "c", "saved_copy": "data/raw/pib/y.html"}], "tenders": [{"tender_id": "t", "saved_copy": "a",
                                                                                     "history_saved_copy": "b"}],
          "llm_usage": {"items": [{"model": "claude-sonnet-5-5"}]}, "sources": [src]}
    index = {"sources": [src], "warnings": ["w"], "db_counts": {}, "tender_totals": {"emd_calibration": []}, "projects": []}
    return {"index": index, "projects": {"p": pj}, "tenders": {"rows": [{"id": "t", "org": "NHAI", "url": "u"}]}}


def test_public_bundle_drops_internals(tmp_path):
    full = _bundle()
    pub = export.public_bundle(full)
    text = json.dumps(pub)
    for word in ("aliases", "conflict_terms", "primary_patterns", "queries", "notes", "claude-", "saved_copy", "data/raw",
                 "probe: HTTP", "warnings", "emd_calibration"):
        assert word not in text, word
    assert pub["projects"]["p"]["project"]["name"] == "P" and pub["index"]["sources"][0]["reason"] == "blocked by the site"
    assert "aliases" in full["projects"]["p"]["project"]  # the JSON files keep full detail
    tpl = tmp_path / "t.html"
    tpl.write_text('<script type="application/json" id="data">{{TRACKER_DATA}}</script>')
    html = export.render_html(full, tmp_path / "out.html", template=tpl).read_text()
    assert "aliases" not in html and "saved_copy" not in html and "claude-" not in html
