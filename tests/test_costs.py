from conftest import fixture_text
from sqlalchemy import select

from infra_tracker import db
from infra_tracker.costs import (
    calibrate_emd,
    classify_basis,
    classify_kind,
    cost_summary,
    derive_tender_costs,
    extract_costs,
    tender_mode,
)
from infra_tracker.money import parse_amounts, to_rupees
from infra_tracker.sources.pib import parse_release


def test_amount_formats():
    def first(t):
        a = parse_amounts(t)
        return a[0]["amount_inr"] if a else None
    assert first("total capital cost of Rs.7597.16 crore.") == 75_971_600_000
    assert first("at an estimated cost of ₹2,151.35 crore") == 21_513_500_000
    assert first("Rs 23.4 cr") == 234_000_000
    assert first("₹1.2 lakh crore") == 1_200_000_000_000
    assert first("500 lakh") == 50_000_000
    assert first("₹ 2,146 करोड़") == 21_460_000_000
    assert first("INR 1979.11 Cr") == 19_791_100_000
    assert first("Tender Fee ₹5,000") is None  # below the 1-lakh floor
    assert to_rupees("1,979.11", "crore") == 19_791_100_000


def test_kind_and_basis_rules():
    assert classify_kind("Cabinet approved ... at a total capital cost of") == "sanctioned"
    assert classify_kind("NHAI has cleared a project ... at a cost of") == "sanctioned"
    assert classify_kind("L&T bagged the order worth") == "awarded_bid"
    assert classify_kind("revised cost of the project") == "revised"
    assert classify_basis("Total Capital Cost (Rs Cr.)") == "total_project_cost"
    assert classify_basis("Total Civil Cost (Rs Cr.)") == "civil_cost"
    assert classify_basis("Land and other Pre-construction Cost (Rs Cr.)") == "land"
    assert classify_basis("at a cost of") == "unknown"


def test_pib_per_section_table(project):
    rel = parse_release(fixture_text("pib_release_2268358.html"))
    costs = extract_costs(project, {"source": "pib", "kind": "press_release", "title": rel["title"],
                                    "published_at": rel["published_at"], "body": rel["body"]})
    per_section = {(c["basis"], round(c["amount_inr"] / 1e7, 2)) for c in costs
                   if (c["scope_note"] or "").startswith("per-section")}
    assert per_section == {("total_project_cost", 2394.68), ("civil_cost", 1455.01), ("land", 394.53)}
    combined = [c for c in costs if (c["scope_note"] or "").startswith("combined")]
    assert len(combined) == 1 and round(combined[0]["amount_inr"] / 1e7, 2) == 7597.16
    assert combined[0]["scope_km"] == 190.76
    assert all(c["cost_kind"] == "sanctioned" for c in costs)


def test_tender_mode():
    assert tender_mode("4L of Jagtial Karimnagar ... on DBFOT mode") == "BOT/TOT"
    assert tender_mode("4-laning ... on Hybrid Annuity Mode") == "HAM"
    assert tender_mode("IE Services for 4Laning ...") == "consultancy"


def _tender(conn, tid, title, value, emd, org="National Highways Authority of India"):
    conn.execute(db.tenders.insert().values(tender_id=tid, source="cppp", org=org, title=title, published_at="2026-07-01T10:00",
                                            status="live", detail=db.dumps({"tender_value": value, "emd": emd})))


def test_emd_calibration_and_derived_estimate(engine):
    with engine.begin() as conn:
        for i in range(4):
            _tender(conn, f"2026_NHAI_{i}_1", "4-laning on HAM", 1_000_000_000 * (i + 1), 10_000_000 * (i + 1))
        _tender(conn, "2026_NHAI_9_1", "4-laning on HAM", None, 25_000_000)  # EMD only
        _tender(conn, "2026_NHAI_8_1", "Balance work at risk and cost of contractor on EPC", 500_000_000, 5_000_000)
        _tender(conn, "2026_X_7_1", "something", None, 1_000_000, org="Other Org")  # no calibration data
    cal = calibrate_emd(engine)
    assert round(cal[("National Highways Authority of India", "HAM")]["ratio"], 4) == 0.01
    stats = derive_tender_costs(engine)
    assert stats["unknown_no_calibration"] == 1
    with engine.connect() as conn:
        rows = {r.item_id: r for r in conn.execute(select(db.costs)).fetchall()}
    est = rows["2026_NHAI_9_1"]
    assert est.cost_kind == "emd_derived_estimate" and est.amount_inr == 2_500_000_000 and est.confidence <= 0.3
    assert db.loads(est.data)["ratio_used"] == 0.01
    assert rows["2026_NHAI_8_1"].cost_kind == "balance_work"
    assert "2026_X_7_1" not in rows


def _c(cid, kind, basis, cr, as_of, scope_note=None, data=None):
    return {"id": cid, "cost_kind": kind, "basis": basis, "amount_inr": cr * 1e7, "as_of_date": as_of,
            "scope_note": scope_note, "confidence": 0.9, "source": "x", "data": data or {}}


def test_summary_only_flags_overrun_on_same_basis(project):
    rows = [
        _c("a", "sanctioned", "total_project_cost", 2000, "2024-01-01"),
        _c("b", "revised", "total_project_cost", 2400, "2026-01-01"),
        _c("c", "tender_estimate", "unknown", 1900, "2026-07-01", data={"mode": "BOT/TOT"}),
        _c("d", "sanctioned", "total_project_cost", 7000, "2026-06-03", scope_note="combined figure: also covers X"),
    ]
    s = cost_summary(rows, project)
    rev = [l for l in s["lineage"] if l.get("a") and l["a"]["cost_kind"] == "revised"][0]
    assert rev["comparable"] and rev["pct"] == 20.0
    lv = s["latest_vs_sanctioned"]
    assert s["latest"]["cost_kind"] == "tender_estimate" and lv["comparable"] is False and "NOT an overrun" in lv["note"]
    assert all(p["amount_inr"] != 7000 * 1e7 or p["scope"] == "combined" for p in s["per_km"])
    assert s["award_vs_tender"]["comparable"] is False


# --- whole rupees, duplicate copies of a release, consultancy values (fixes 5, 8, 9) ---------------------------

from infra_tracker.costs import dedupe_costs, emit_cost, is_related_contract  # noqa: E402
from infra_tracker.tender_class import classify  # noqa: E402

_PIB = dict(cost_kind="sanctioned", basis="land", as_of_date="2026-06-03", source="pib", evidence="Land 394.53",
            confidence=0.9, extractor="rule", scope_note="per-section figure (column 'Jagtial- Karimnagar')",
            data={"project_hint": "jagtial-karimnagar-nh563"})


def _costs(engine):
    with engine.connect() as conn:
        return conn.execute(select(db.costs)).mappings().all()


def test_amounts_are_whole_rupees(engine):
    with engine.begin() as conn:
        emit_cost(conn, None, item_type="document", item_id="d1", key="k", amount_inr=394.53 * 1e7,
                  source_url="https://pib/1", **_PIB)
    (row,) = _costs(engine)
    assert row["amount_inr"] == 3_945_300_000 and isinstance(row["amount_inr"], int)


def test_second_copy_of_a_release_is_not_stored_twice(engine):
    with engine.begin() as conn:
        assert emit_cost(conn, None, item_type="document", item_id="prid-52", key="k", amount_inr=3_945_300_000,
                         source_url="https://pib/52", **_PIB) == "new"
        assert emit_cost(conn, None, item_type="document", item_id="prid-58", key="k", amount_inr=3_945_300_000,
                         source_url="https://pib/58", **_PIB) == "duplicate"
        # a different figure from the same copy is kept
        assert emit_cost(conn, None, item_type="document", item_id="prid-58", key="k2", amount_inr=14_550_100_000,
                         source_url="https://pib/58", **{**_PIB, "basis": "civil_cost"}) == "new"
    rows = _costs(engine)
    land = [r for r in rows if r["basis"] == "land"]
    assert len(land) == 1 and [c["item_id"] for c in db.loads(land[0]["data"])["copies"]] == ["prid-58"]
    assert len(rows) == 2


def test_better_copy_replaces_a_news_reprint(engine):
    news = {**_PIB, "source": "news", "confidence": 0.45}
    with engine.begin() as conn:
        emit_cost(conn, None, item_type="document", item_id="news-1", key="k", amount_inr=3_945_300_000,
                  source_url="https://news/1", **news)
        assert emit_cost(conn, None, item_type="document", item_id="prid-52", key="k", amount_inr=3_945_300_000,
                         source_url="https://pib/52", **_PIB) == "new"
    (row,) = _costs(engine)
    assert row["item_id"] == "prid-52" and db.loads(row["data"])["copies"][0]["item_id"] == "news-1"


def test_dedupe_migration_cleans_existing_rows(engine):
    with engine.begin() as conn:  # rows written before the dedupe existed: three copies, float noise
        for i, (item, conf) in enumerate((("prid-52", 0.9), ("prid-58", 0.9), ("news-9", 0.42))):
            conn.execute(db.costs.insert().values(
                id=f"c{i}", project_id="jagtial-karimnagar-nh563", item_type="document", item_id=item,
                cost_kind="sanctioned", amount_inr=75971599999.99998, basis="total_project_cost", as_of_date="2026-06-03",
                scope_note="combined figure: also covers Mancherial", source="pib" if item.startswith("prid") else "news",
                source_url=None, confidence=conf, extractor="rule", linked_by="rule", data="{}"))
    stats = dedupe_costs(engine)
    assert stats["duplicate_rows_removed"] == 2 and stats["rounded"] == 3
    (row,) = _costs(engine)
    assert row["amount_inr"] == 75_971_600_000 and len(db.loads(row["data"])["copies"]) == 2
    assert dedupe_costs(engine) == {"rounded": 0, "duplicate_rows_removed": 0, "figures_with_copies": 0}


def test_consultancy_mode_and_kind():
    ie = ("IE Services for 4Laning of Jagtial-Karimnagar Section of NH-563 from Design Ch.0.000 to Design Ch.58.866 "
          "km at Karimnagar Bypass End (58.866 km) to be executed on BOT mode NH O")
    c = classify(ie)
    assert (c["kind"], c["mode"], c["project_mode"], c["mode_label"]) == ("consultancy", "consultancy", "BOT",
                                                                          "Consultancy · project BOT")
    assert tender_mode(ie) == "consultancy"  # not calibrated with BOT works
    assert classify("Consultancy Services for Authority Engineer for One Time improvement of NH-9 on EPC Mod")["mode_label"] \
        == "Consultancy · project EPC"
    assert classify("CS for DPR for Rehab and upgrade of Chamba road", project_mode_hint=None)["mode_label"] == "Consultancy"
    works = classify("4L of Jagtial Karimnagar Section of NH 563 ... on DBFOT mode")
    assert (works["kind"], works["mode"], works["project_mode"]) == ("civil_works", "DBFOT", None)
    assert classify("Engagement of user fee agency for Sondo FP ... Safety consultancy")["kind"] == "fee_plaza"


def test_summary_never_uses_a_consultancy_value_as_project_cost(project):
    rows = [
        _c("s", "sanctioned", "total_project_cost", 2394.68, "2026-06-03"),
        _c("w", "tender_estimate", "unknown", 1979.11, "2026-07-09", data={"mode": "BOT/TOT", "contract_kind": "civil_works"}),
        _c("ie", "tender_estimate", "unknown", 25.0, "2026-10-01", data={"contract_kind": "consultancy", "related_contract": True}),
    ]
    s = cost_summary(rows, project)
    assert s["latest"]["id"] == "w" and [r["id"] for r in s["related_contracts"]] == ["ie"]
    assert all(p["id"] != "ie" for p in s["per_km"])
    assert is_related_contract(rows[2]) and not is_related_contract(rows[1])
    # even when only the IE value is on record, it is not "latest known"
    only = cost_summary([rows[0], rows[2]], project)
    assert only["latest"]["id"] == "s"


def test_derived_tender_costs_mark_consultancy(engine):
    with engine.begin() as conn:
        for i in range(3):
            _tender(conn, f"2026_NHAI_{i}_1", "4-laning on HAM", 1_000_000_000, 10_000_000)
        _tender(conn, "2026_NHAI_9_1", "Independent Engineer Services for 4-laning on HAM", 50_000_000, 500_000)
    derive_tender_costs(engine)
    with engine.connect() as conn:
        rows = {r.item_id: db.loads(r.data) for r in conn.execute(select(db.costs)).fetchall()}
    assert rows["2026_NHAI_9_1"]["related_contract"] is True and rows["2026_NHAI_9_1"]["project_mode"] == "HAM"
    assert "related_contract" not in rows["2026_NHAI_0_1"]
