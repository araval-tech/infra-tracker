"""Highway, tender and home fixes from the reality check of 05-Dec-2026 (reports/…/reality-check-2026-12-05/): the
words for a new road, Bharatmala on old contracts, placeholder costs, a package's own label, Parliament's state-wise
count, portals that refused us, the live pushed-back count, states whose own portal is not read, MoRTH's corridor
lengths."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from infra_tracker import corridors as C
from infra_tracker import enrich_export as EE
from infra_tracker import official_totals as O
from infra_tracker import plain
from infra_tracker import road_milestones as RM
from infra_tracker import tender_export as TE


def test_new_road_by_its_name_not_widening():
    kabrai = {"name": "Four laning of Kanpur-Kabrai Section (Green Field Alignment)", "length_km": 112.8, "lanes": 4,
              "field_type": "Brown Field"}
    assert plain.what(kabrai)["key"] == "what.new_road"
    vrk = {"name": "6 lane Greenfield Varanasi-Ranchi-Kolkata Highway Package 14", "length_km": 52, "lanes": 6,
           "field_type": "Brown Field"}
    assert plain.what(vrk)["key"] == "what.new_road"
    widen = {"name": "Widening of NH-24 from 4 lane to 14 lane (Pkg-1)", "length_km": 8.7, "lanes": 14,
             "field_type": "Green Field"}
    assert plain.what(widen)["key"] == "what.widen"  # the name says an existing road is widened
    assert plain.what({"name": "Four laning of A - B section", "length_km": 40, "lanes": 4,
                       "field_type": "Brown Field"})["key"] == "what.widen"


def test_bharatmala_only_on_works_after_its_approval():
    old = {"scheme": "Bharatmala Pariyojna Phase - I", "loa_date": "2000-04-01"}
    new = {"scheme": "Bharatmala Pariyojna Phase - I", "loa_date": "2019-02-11"}
    assert RM.scheme_too_late(old) and not RM.scheme_too_late(new)
    assert not RM.scheme_too_late({"scheme": "NHDP Phase IV", "loa_date": "2010-01-01"})
    assert not RM.scheme_too_late({"scheme": "Bharatmala Pariyojna Phase - I"})  # no date: as NHAI says


def test_placeholder_cost_is_flagged_and_left_out_of_totals():
    vrk14 = {"agency": "NHAI", "length_km": 52.0, "cost_cr": 1.0, "project_type": "Construction"}
    assert plain.cost_implausible(vrk14)
    assert not plain.cost_implausible({**vrk14, "project_type": "Maintenance"})  # O&M can cost this little
    assert not plain.cost_implausible({**vrk14, "cost_cr": 1500.0})
    rows = {"a": {**vrk14, "cost_inr": int(1e7), "status_key": "under_construction"},
            "b": {"agency": "NHAI", "length_km": 40.0, "cost_cr": 1200.0, "cost_inr": int(1200e7),
                  "status_key": "under_construction"}}
    members = [{"registry_id": "a", "role": "works"}, {"registry_id": "b", "role": "works"}]
    roll = C.rollup(members, rows, None, datetime(2026, 12, 5).date())
    assert roll["cost_cr"] == 1200.0 and roll["cost_packages"] == 1


def test_package_label_is_its_own():
    assert C.package_marker("Connector from Km 50.000 of Pkg IV to Meerut (Pkg-5)")["label"] == "Pkg 5"
    assert C.package_marker("Delhi Meerut Expressway Package-IV")["label"] == "Pkg IV"


LS752 = """ANNEXURE-III
State-wise under-construction National Highway Projects
| S.No | State/UT | No. | Length (In Km) |
| 1 | Andaman and Nicobar | 3 | 57.3 |
| 2 | Assam | 52 | 1125.6 |
| 3 | Dadra and Nagar Haveli And Daman and Diu | 2 | 25.2 |
| Grand Total | 57 | 1208.1 |
ANNEXURE-IV
"""


def test_parliament_state_count_is_read_and_checked():
    t = O.parse_uc_table(LS752)
    assert t["total"] == {"n": 57, "km": 1208.1}
    assert t["by_state"]["Assam"]["n"] == 52 and t["by_state"]["Andaman and Nicobar Islands"]["n"] == 3
    assert "Dadra and Nagar Haveli and Daman and Diu" in t["by_state"]
    assert O.parse_uc_table(LS752.replace("| 57 |", "| 99 |")) is None  # rows that do not add up: not used


def _st(status, ok_days_ago, checked_days_ago=0):
    now = datetime(2026, 12, 5, 1, 0, tzinfo=timezone.utc)
    return SimpleNamespace(status=status, last_ok_at=(now - timedelta(days=ok_days_ago)).isoformat(),
                           checked_at=(now - timedelta(days=checked_days_ago)).isoformat())


def test_a_portal_that_refused_us_for_days_is_down():
    cfg = TE._portals()
    status = {"rj": _st("blocked", 7), "uk": _st("blocked", 7), "ar": _st("blocked", 15), "jh": _st("ok", 0),
              "hp": _st("blocked", 1)}
    out = TE.portals_out(cfg, status)
    assert out.get("rj") == "unread" and out.get("uk") == "unread" and out.get("ar") == "unread"
    assert "jh" not in out and "hp" not in out  # refused once (a day): not down


def test_pushed_back_count_of_live_tenders():
    rows = [{"sector": "road", "kind": "civil_works", "status": s, "extensions_basis": "history", "extensions": 1,
             "days_slipped": 10, "est_cost_inr": None, "est_cost_is_estimate": False, "project": None}
            for s in ("live", "closed", "closed")]
    agg = TE._agg(rows)
    assert (agg["extended"], agg["extended_live"], agg["live"]) == (3, 1, 1)


def test_states_whose_own_portal_is_not_read():
    cov = TE.state_coverage(TE._portals())
    assert cov["Gujarat"]["portal"].startswith("nProcure") and cov["Gujarat"]["why"] == "custom"
    assert "Karnataka" not in cov  # KPPP is read since 10-Dec-2026 (config/state_tender_pages.toml, site kppp)
    assert cov["Maharashtra"]["why"] == "robots" and cov["Manipur"]["why"] == "unsupported"
    assert cov["Telangana"]["why"] == "login"
    assert "Rajasthan" not in cov  # its own portal is read (when it is up)


def test_corridor_length_as_morth_lists_it():
    official = [{"corridor": "corridor-varanasi-ranchi-kolkata-expressway", "patterns": [],
                 "listed_as": "31 | Varanasi - Ranchi - Kolkata | 639 km | Partially under implementation",
                 "source": "Lok Sabha Q.3258", "source_url": "https://sansad.in/x"}]
    got = EE.official_length("corridor-varanasi-ranchi-kolkata-expressway", official)
    assert (got["km"], got["status"]) == (639.0, "Partially under implementation")
    assert EE.official_length("corridor-other", official) is None
    # a listed length of a part of the corridor (name patterns: Bangalore Ring Road in Bengaluru - Chennai) is not its length
    part = [{**official[0], "corridor": "corridor-bengaluru-chennai-national-corridor", "patterns": ["Bangalore Ring Road"]}]
    assert EE.official_length("corridor-bengaluru-chennai-national-corridor", part) is None


def test_recheck_widening_words_and_green_field_type():
    """06-Dec-2026 re-check of #42: laning of a numbered NH is widening; 'existing' does not undo a Green Field record."""
    def w(name, ft="Brown Field", phase=None, lanes=6):
        return plain.what({"name": name, "length_km": 23.2, "lanes": lanes, "field_type": ft, "phase": phase})["key"]
    # filed under NHAI's Expressways phase, but it six-lanes NH-4
    assert w("6L of Maduravoyal to Sriperumbudur Section from Km. 13.800 to Km. 37.000 of NH-4 through State Highways "
             "Department", phase="Expressways") == "what.widen"
    assert w("Bangalore Chennai Expressway (Phase-II Pkg-I) from km.71.000 to Km 96.000", phase="Expressways") \
        == "what.new_expressway"
    # a new alignment's NH number carries letters: still a new road
    assert w("6L of Badakumari - Karki Section from Km 179.000 to km 226.500 of NH-130-CD (Package - OD-6)",
             phase="Expressways") == "what.new_expressway"
    assert not plain.says_widening("4L of Suryapet to Khamam from Km. 0.420 to Km.59.046 of NH 365BB")
    assert plain.says_widening("4L of NH-363 from Repallewada from Km.288.510 to TL/MH Border Km.342.00")
    assert not plain.says_widening("4L of Patna-Arrah-sasaram corridor Package 2 Section 2 :- Greenfield from Sadisopur "
                                   "(NH-131G) to Asani (at NH-319), of NH-119A")
    # the record's own Green Field type (and the word greenfield) beat "existing" and "Existing Km."
    assert w("Six Lane Greenfield Udaipur Bypass [Connection between NH- 76 at Existing Km. 118.500 at Debari to NH-8]",
             ft="Green Field") == "what.new_road"
    assert w("Construction of 2-lane road with paved shoulder (Greenfield alignment) of existing stretch between Legship "
             "- Gyalshing", ft="Green Field", lanes=2) == "what.new_road"
    # ... but plain widening words still win, and "existing" counts on a Brown Field record
    assert w("Widening/Improvement to 2-Lane with paved shoulder from km 27+150 (Golai Gaon) to km 47+682 (Ledo) on "
             "existing alignment", ft="Green Field", lanes=2) != "what.new_road"
    assert plain.says_widening("Package-II of Delhi-Meerut Expressway - 6L from Km 0.000 to Km 27.740 and 6/8 L from "
                               "existing Km. 8.36 to existing Km. 27.5 of NH-24")


def test_recheck_listed_corridor_parts():
    """Doraha - Ludhiana - Rupnagar is a part of the listed 229 km road; Indore - Hyderabad's NH-161 packages widen a road."""
    from infra_tracker import map_category as MC
    official = MC.load_official()
    by = {e["corridor"]: e for e in official}
    assert EE.official_length("corridor-doraha-ludhiana-rupnagar-hp-feeder-route", official) is None
    assert EE.official_length("corridor-nagpur-vijayawada", official) is None  # the listed 401 km is NH-163G only
    assert EE.official_length("corridor-indore-hyderabad-economic-corridor", official)["km"] == 527.0
    nv = ["corridor-nagpur-vijayawada"]
    kind_of = lambda k: None
    assert MC.classify("4L of NH-363 from Repallewada from Km.288.510 to TL/MH Border Km.342.00", nv, kind_of,
                       official) == (None, None)
    assert MC.classify("Mangalwarpet to Mallampalli Section", nv, kind_of, official) == (None, None)
    assert MC.classify("4L Access Controlled Greenfield Highway section on NH-163G (Warangal-Khammam)", nv, kind_of,
                       official)[0] == "official_list"
    ih = ["corridor-indore-hyderabad-economic-corridor"]
    assert MC.widens_listed_road("Washim(km 92.200) to Pangare(134.500) of NH-161 in Maharashtra", ih, official)
    assert MC.widens_listed_road("Sangareddy - Nanded (Pkg. II) Ramsanpalle to Mangloor", ih, official)
    assert not MC.widens_listed_road("Indore - Edlabad (Pkg-II) [Tejajinagar to Balwara]", ih, official)
    assert by["corridor-indore-hyderabad-economic-corridor"]["widening"]


def test_national_outage_reason_by_portal():
    """The national headline says what most down portals met, one vote each; a state's page goes by its tenders."""
    rows = ([{"sector": "highway", "status": "live", "portal": "rj"}] * 30
            + [{"sector": "highway", "status": "live", "portal": k} for k in ("cppp", "dl", "hr")])
    out = {"rj": "unread", "cppp": "maintenance", "dl": "maintenance", "hr": "maintenance"}
    read_on = {k: "2026-11-28" for k in out}
    gep = set(out)
    assert TE.reading(rows, out, read_on, gep, whole=True)["outage"]["reason"] == "maintenance"
    assert TE.reading(rows, out, read_on, gep)["outage"]["reason"] == "unread"


def test_morth_older_years_are_the_layers_own():
    import sqlite3
    from infra_tracker import agencies_export as AE
    conn = sqlite3.connect(":memory:")
    conn.execute("create table registry_projects (agency, layer, source_updated_at)")
    conn.executemany("insert into registry_projects values (?, ?, ?)",
                     [("MoRTH", "morth_link_projects", f"{y}-05-01") for y in (2016, 2016, 2016, 2018, 2018, 2018)]
                     + [("MoRTH", "mospi_flash_register", "2026-10-31")] * 5)
    assert AE.morth_older(conn) == {"records": 6, "from": "2016", "to": "2018"}


def test_contract_document_matches_the_code(tmp_path):
    """docs/data-contract.md is the contract the export writes: its heading names CONTRACT_VERSION, every version is in
    its list, and write() copies it into the export as DATA_CONTRACT.md."""
    from infra_tracker import citizen_export as CE
    doc = CE.CONTRACT_DOC.read_text(encoding="utf-8")
    assert doc.splitlines()[0] == f"# Citizen data contract v{CE.CONTRACT_VERSION}"
    for v in ("2.30", "2.31", "2.32", "2.33", "2.34", CE.CONTRACT_VERSION):
        assert f"\n{v} (2026-" in doc
    CE.write({"files": {"index.json": {"files": {"pmtiles": None}}}, "pmtiles": None}, tmp_path)
    assert (tmp_path / "DATA_CONTRACT.md").read_text(encoding="utf-8") == doc


def test_recheck2_brownfield_on_an_existing_nh_stays_widening():
    """06-Dec-2026 second re-check: in an expressway corridor, NHAI's Brown Field on a letterless NH stays "Widening";
    a lettered (new-alignment) number, a name that says new / bypass / ring road, or the corridor entry's own name
    pattern still make it a new road."""
    from infra_tracker import map_category as MC
    official = MC.load_official()
    bf = lambda name, nh, **k: {"name": name, "nh": nh, "field_type": "Brown Field", **k}
    dk = ["corridor-delhi-mumbai-national-corridor"]
    assert MC.keeps_widening(bf("Access Controlled Highway of Delhi-Gurgaon section of NH-48 from km 14.30 to km 42.00",
                                "48"), dk, official)
    ak = ["corridor-ambala-kotputli-national-corridor"]
    assert MC.keeps_widening(bf("4L Ismailabad to Ambala Section of NH-152 (Lot-4/Package-1)", "152"), ak, official)
    assert not MC.keeps_widening(bf("Ismailabad - Narnaul (Pkg- 01) (Ch. 0+000 to Ch. 23+000)", "152D"), ak, official)
    ct = ["corridor-chennai-tiruthani-tirupati"]
    assert MC.keeps_widening(bf("Access Controlled Highway of 4 Lane with Paved Shoulders from Tiruvallur (Design "
                                "Chainage Km 17+56) to TN/AP Broder (Design Chainage Km 61+51) of NH-716", "716"), ct, official)
    ds = ["corridor-delhi-saharanpur-dehradun-economic-corridor"]
    assert MC.keeps_widening(bf("6L with access control provision Saharanpur bypass to Ganeshpur section from 13.89 Km "
                                "to 41.820 Km of Delhi- Dehradun Economic Corridor (package-2)", "344, 307"), ds, official)
    assert MC.keeps_widening(bf("Akshardham - DL/UP Border (Pkg-01)", "709B"), ds, official)  # elevated over the road
    # a new alignment by its name, on a letterless number
    assert not MC.keeps_widening(bf("Construction of new Six-lane Access Controlled Capital Region Ring Road from "
                                    "Rameshwar (NH-16) to Bilipada", "16"), [], official)
    assert not MC.keeps_widening(bf("Construction of 4 Lane Access Controlled Bypass for Dehradun on NH307", "7, 307"),
                                 [], official)
    # a corridor entry's name pattern alone does not make it new (Durg - Raipur - Arang Pkg 2: nothing says so)
    mk = ["corridor-mumbai-kolkata-economic-corridor"]
    assert MC.keeps_widening(bf("Durg-Raipur-Arang Package - 2 from km. 44.50 to km. 92.23", "53"), mk, official)
    # no type and nothing in its name: Baihata Chariali - Mission Chariali mostly widens NH-15
    assert MC.keeps_widening({"name": "Construction of 4-Lane access-controlled Highway from Baihata Chariali",
                              "nh": "15"}, [], official)


def test_recheck2_maintenance_contracts_never_make_a_corridor_done():
    mem = [{"registry_id": str(i), "role": "om"} for i in range(3)]
    rows = {str(i): {"status_key": "completed", "length_km": 80.0, "cost_inr": 10**9} for i in range(3)}
    r = C.rollup(mem, rows)
    assert (r["works_packages"], r["other_packages"], r["all_complete"]) == (0, 3, False)
    assert r["length_km"] is None and r["cost_cr"] is None
    assert r["text"] == "Only 3 maintenance contracts on record, no works package"
    # works packages with no role given still count as works
    r = C.rollup([{"registry_id": "0"}], rows)
    assert (r["works_packages"], r["all_complete"]) == (1, True)


def test_recheck2_rail_dropped_is_no_cancelled_contract():
    from infra_tracker import agencies_export as AE
    assert AE.bucket("dropped") == "unknown" and AE.bucket("terminated") == "cancelled"
    assert AE.bucket("survey") == "planned"


def test_recheck3_a_lettered_nh_alone_is_no_new_road():
    """06-Dec-2026 third re-check: existing roads carry lettered numbers too (NH-753L, 365BB); a new road needs NHAI's
    Green Field type or Expressways phase, its own name, or a [[new_alignment]] entry (an outside source)."""
    from infra_tracker import map_category as MC
    official = MC.load_official()
    bf = lambda name, nh: {"name": name, "nh": nh, "field_type": "Brown Field"}
    ih = ["corridor-indore-hyderabad-economic-corridor"]
    assert MC.keeps_widening(bf("4L Shahpur to Muktainagar from Km. 186.000 to km 216.278 of NH 753L (Pkg II of Boregaon "
                                "Buzurg to Muktainagar)", "753L"), ih, official)
    assert MC.keeps_widening(bf("Indore - Edlabad (Pkg-II) [Tejajinagar to Balwara]", "347BG"), ih, official)
    hv = ["corridor-hyderabad-visakhapatnam-corridor"]
    assert MC.keeps_widening(bf("4L of Suryapet to Khamam from Km. 0.420 to Km.59.046 of NH 365BB", "365BB"), hv, official)
    # an outside source in config/corridors.toml [[new_alignment]]
    rv = ["corridor-raipur-visakhapatnam-economic-corridor"]
    assert not MC.keeps_widening(bf("6L Aluru - Jakkuva Section of NH-130CD Road from km 365.033 to km 396.800 (Pkg. 1)",
                                    "130CD"), rv, official)
    aj = ["corridor-amritsar-jamnagar-expressway--rasisar-deogarh", "corridor-amritsar-jamnagar-expressway"]
    assert not MC.keeps_widening(bf("Rasisar (near Bikaner)-Deogarh (near Dhandhaniya) (Phase-I) (AJ/RD-Package-1)",
                                    "754K"), aj, official)
    # its own name; a road named only as a junction does not count
    assert not MC.keeps_widening(bf("6L Elevated Kona Expressway from Km. 0.145 to Km. 7.337 of NH-117", "117"), [], official)
    assert MC.keeps_widening(bf("6L Access Controlled Highway from Jn. with Sector 62/65 dividing road on Faridabad - "
                                "Ballabhgarh Bypass to Jn. with KMP Expressway with NH-148NA", "148NA"), [], official)
    # an expressway open since 2004, improved in 2013: neither new nor widened
    av = {"name": "Four Laning of Ahmedabad-Vadodara Expressway from km.0.000 to km 93.302", "length_km": 93.3,
          "lanes": 4, "field_type": "Brown Field", "phase": "Expressways"}
    assert plain.what(av)["key"] == "what.upgrade"
