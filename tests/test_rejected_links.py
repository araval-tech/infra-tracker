"""Rejected source links (config/rejected_links.toml, rejected_links.py): validation, matching, and where they apply
(the NHIDCL register overlay, the data audit; the export filter is the same Rejections.event / .cost)."""

import sqlite3
from datetime import date

from infra_tracker import audit as A
from infra_tracker import rejected_links as R

LS = "https://sansad.in/getFile/lsapps/loksabhaquestions/annex/188/AU2058_pQ5Rmf.pdf?source=lsapps"


def _entry(**kw) -> dict:
    base = {"id": "x-wrong-row", "entity": "morth-1", "source": "sansad", "url": LS, "reason": "another, smaller work",
            "reviewed": "2026-12-03"}
    return {**base, **kw}


def test_the_repository_file_is_valid():
    entries = R.load()
    assert entries and R.validate(entries) == []
    assert len({e["id"] for e in entries}) == len(entries)


def test_validation_names_what_is_missing():
    bad = R.validate([
        _entry(id="Bad Id"),
        _entry(id="no-target", url=None, source="pib"),
        _entry(id="no-reason", reason="x"),
        _entry(id="no-date", reviewed="03-12-2026"),
        _entry(id="odd-key", colour="red"),
        _entry(id="dup"), _entry(id="dup"),
        _entry(id="short-match", url=None, match="abc"),
        _entry(id="types", event_types="completion"),
    ])
    errs = {b["id"]: " ".join(b["errors"]) for b in bad}
    assert "lower-case" in errs["Bad Id"]
    assert "needs url" in errs["no-target"]
    assert "reason" in errs["no-reason"] and "reviewed" in errs["no-date"]
    assert "unknown keys" in errs["odd-key"] and "duplicate" in errs["dup"]
    assert "5 characters" in errs["short-match"] and "list" in errs["types"]


def test_an_item_is_rejected_when_every_given_field_matches():
    rj = R.Rejections([_entry(match="PQC of existing  carriageway from Km. 57/00")])
    row = {"id": "e1", "source": "sansad", "source_url": "http://sansad.in/getFile/lsapps/loksabhaquestions/annex/188/"
           "AU2058_pQ5Rmf.pdf?source=lsapps", "event_type": "completion",
           "quote": "| 4 | PQC of existing carriageway from Km. 57/00 to 57/284 L=0.284 km Peth to Hattipada |"}
    assert rj.event("morth-1", row)
    assert not rj.event("morth-2", row)  # another project keeps the document
    assert not rj.event("morth-1", {**row, "source": "pib"})
    assert not rj.event("morth-1", {**row, "quote": "| 5 | Four-laning of Nashik - Peth |"})
    # costs from the same row go too
    assert rj.cost("morth-1", {"source": "sansad", "source_url": LS, "evidence": row["quote"]})


def test_match_ignores_spaces_case_and_dashes_and_event_types_spare_costs():
    rj = R.Rejections([_entry(id="nhidcl-row", entity="nhidcl-1", source="nhidcl_status", url=None,
                              match="DN/05003/01006/AS Dhubri – Phulbari", event_types=["completion"])])
    row = {"source": "nhidcl_status", "event_type": "completion",
           "quote": "116 | Assam | PMU-Dhubri | DN/05003/0 1006/AS dhubri - phulbari Bridge approach"}
    assert rj.event("nhidcl-1", row)
    assert not rj.event("nhidcl-1", {**row, "event_type": "award"})
    assert not rj.cost("nhidcl-1", {"source": "nhidcl_status", "evidence": row["quote"]})
    # a register row (overlay): matched on its UPN / name / quote
    rj2 = R.Rejections([_entry(id="nhidcl-row", entity="nhidcl-1", source="nhidcl_status", url=None,
                               match="One time improvement of Digboi")])
    assert rj2.nhidcl_row("nhidcl-1", {"upn": "DN/12018/01001/AS", "name": "One time improvement of Digboi to Ledo"})
    assert not rj2.nhidcl_row("nhidcl-1", {"upn": "DN/1", "name": "Re-alignment by-passing Digboi"})


def test_invalid_entries_are_not_applied():
    rj = R.Rejections([_entry(reason="")])
    assert not rj and not rj.event("morth-1", {"source": "sansad", "source_url": LS})


def test_audit_reads_the_rejections_and_says_whom_they_touched(tmp_path):
    db = tmp_path / "t.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE registry_projects (id TEXT, agency TEXT, native_id TEXT, public_id TEXT, layer TEXT, "
                  "name TEXT, package_name TEXT, length_km REAL, states TEXT, nh TEXT, status_key TEXT, status_raw TEXT, "
                  "scheduled_completion_date TEXT, appointed_date TEXT, loa_date TEXT, physical_pct REAL, cost_cr REAL, "
                  "contractor TEXT, source_updated_at TEXT, geometry TEXT, geom_points INTEGER, corridor TEXT, "
                  "first_seen TEXT, last_seen TEXT, project_type TEXT, mode_key TEXT, centroid_lon REAL, "
                  "centroid_lat REAL, attrs TEXT, present INTEGER)")
        c.execute("INSERT INTO registry_projects (id, agency, native_id, public_id, layer, name, status_key, present) "
                  "VALUES ('morth:1', 'MoRTH', '1', 'morth-1', 'morth', 'Nashik - Peth', 'not_published', 1)")
        c.execute("CREATE TABLE enrich_events (id TEXT, entity_id TEXT, entity_kind TEXT, event_type TEXT, stage TEXT, "
                  "event_date TEXT, date_kind TEXT, scope TEXT, section TEXT, title TEXT, source TEXT, source_url TEXT, "
                  "publisher TEXT, confidence REAL, curated INTEGER, quote_verified INTEGER, quote TEXT)")
        c.execute("INSERT INTO enrich_events VALUES ('e1', 'morth-1', 'project', 'completion', 'completion', "
                  f"'2022-12-01', 'actual', 'whole', NULL, 'Reported complete', 'sansad', '{LS}', NULL, 0.6, 0, 1, "
                  "'PQC of existing carriageway from Km. 57/00 to 57/284')")
    cfg = tmp_path / "config"
    cfg.mkdir()
    d = A.load(db, date(2026, 12, 3), config_dir=cfg, geo_dir=tmp_path / "geo", log_dir=tmp_path / "logs")
    assert [f.rule for f in A.check_status_freshness(d)] == ["opened_evidence"]
    (cfg / "rejected_links.toml").write_text(
        '[[reject]]\nid = "peth-pqc"\nentity = "morth-1"\nsource = "sansad"\n'
        f'url = "{LS}"\nreason = "a 0.284 km repair, not this work"\nreviewed = "2026-12-03"\n')
    d = A.load(db, date(2026, 12, 3), config_dir=cfg, geo_dir=tmp_path / "geo", log_dir=tmp_path / "logs")
    assert A.check_status_freshness(d) == []
    assert d.skipped["rejected_links"] == ["morth-1"]
