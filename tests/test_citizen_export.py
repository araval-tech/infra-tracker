"""Citizen export (contract v2): file set, shapes, ids, privacy, the seed's linked timeline."""

import json

from infra_tracker import citizen_export as cx
from infra_tracker.config import get_project
from infra_tracker.sources import nhai_datalake as dl

from test_registry import ATTRS, GEOM, ctx_for, fetched_from, nhai_props, payload, FAKE_PHONE


def _seed_db(engine):
    seed = get_project("jagtial-karimnagar-nh563")
    line = {"type": "MultiLineString", "coordinates": [[[79.0 + i / 100, 18.4 + i / 200, 0] for i in range(50)]]}
    attrs = payload([
        nhai_props("N/05032/01001/TS"),
        nhai_props("N/1/B/TS", project_na="Late one", adv_project_name="Late one",
                   current_st="Under Construction (AD issued)", adv_scheduled_completion_date="30-01-2026",
                   adv_cumphysical_progress_tilllastmonth="99.50", parliaments_name="ADILABAD(ST)",
                   district_name="Adilabad", state="Telangana"),
        nhai_props("N/1/C/TS", project_na="Multi", adv_project_name="Multi", state="Telangana,Andhra Pradesh",
                   current_st=None, parliaments_name="KHAMMAM", district_name="Khammam | Krishna"),
    ])
    gl = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": line, "properties": {"upc": "N/1/B/TS"}}]}
    f = fetched_from(ATTRS, attrs, "2026-11-07", "s1")
    f.update(fetched_from(GEOM, gl, "2026-11-07", "g1"))
    dl.ingest(ctx_for(engine, [seed]), f, layers=(ATTRS, GEOM))


def test_export_shape(engine, tmp_path):
    from datetime import date
    _seed_db(engine)
    db_file = str(engine.url).replace("sqlite:///", "")
    out = tmp_path / "data"
    summary = cx.main(str(out), pmtiles="no", db_path=db_file, today=date(2026, 11, 7))
    assert summary["projects"] == 3 and cx.check_dir(out) == []

    for name in ("index.json", "projects.min.json", "strings.en.json", "geo/nhai.geojson"):
        assert (out / name).exists(), name
    index = json.loads((out / "index.json").read_text())
    for k in cx.INDEX_KEYS:
        assert k in index
    assert index["contract_version"] == cx.CONTRACT_VERSION and cx.CONTRACT_VERSION.startswith("2.")
    assert index["files"]["tenders"] == "tenders/index.json" and (out / "tenders" / "index.json").exists()
    assert index["totals"]["by_status"]["under_construction"] == 1 and index["late"]["count"] == 1
    assert index["late"]["median_days"] == 281 and index["data_quality"]["by_flag"] == {"uc_progress_99": 1}
    assert index["freshness"]["nhai_datalake"]["last_snapshot_date"] == "2026-11-07"
    assert {c["name"]: c["state"] for c in index["constituencies"]}["Adilabad (ST)"] == "Telangana"
    assert index["featured"] == ["nhai-n-05032-01001-ts"]

    mn = json.loads((out / "projects.min.json").read_text())
    row = {r["id"]: r for r in mn["rows"]}["nhai-n-1-b-ts"]
    assert set(cx.MIN_KEYS) <= set(row)
    assert row["status"] == "under_construction" and row["late_by_days"] == 281 and row["dq"] is True
    assert row["route"] is True and row["lon"] is not None and len(row["bbox"]) == 4

    card = json.loads((out / "projects" / "nhai-n-1-b-ts.json").read_text())
    assert card["status"]["late"] is True and card["plain"]["what"]["text"] == "Widening 59 km to 4 lanes"
    assert card["geometry"]["type"] in ("LineString", "MultiLineString")
    assert card["history"][0]["kind"] == "baseline"
    seed = json.loads((out / "projects" / "nhai-n-05032-01001-ts.json").read_text())
    lp = seed["linked_project"]
    for k in ("tenders", "events", "costs", "cost_summary", "extension_summaries", "cost_comparisons", "stages"):
        assert k in lp
    assert "aliases" not in lp["project"] and "primary_patterns" not in lp["project"]  # matching internals stay out
    assert seed["plain"]["who"]["mode_key"] == "ham"
    # privacy: no contact field or number anywhere in the export
    blob = "".join(p.read_text() for p in out.rglob("*.json"))
    assert FAKE_PHONE not in blob and "adv_ro_contact_no" not in blob

    # stale cards are pruned on the next export
    (out / "projects" / "gone-1.json").write_text("{}")
    cx.main(str(out), pmtiles="no", db_path=db_file, today=date(2026, 11, 7))
    assert not (out / "projects" / "gone-1.json").exists()
