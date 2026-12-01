"""Corridor grouping, rollups, approximate routes and corridor tender linking (Dholera + Vadodara–Mumbai fixtures)."""

import json
from datetime import date

import pytest
from sqlalchemy import select

from infra_tracker import corridors as C
from infra_tracker import db, plain, registry, tender_link
from infra_tracker import enrich_store as es

FIX = json.load(open(__file__.rsplit("/", 1)[0] + "/fixtures/enrich_dholera_vme.json", encoding="utf-8"))
TODAY = date(2026, 11, 9)


def load_fixture(engine, extra_rows=()):
    es.ensure_tables(engine)
    with engine.begin() as conn:
        for r in [*FIX["registry"], *extra_rows]:
            row = registry.derive({**r, "states": r["states"], "cost_basis": "total_project_cost" if r.get("cost_inr") else None,
                                   "physical_pct": None, "dq_flags": []}, TODAY)
            vals = {k: v for k, v in row.items() if k in db.registry_projects.c}
            for k in ("states", "dq_flags"):
                vals[k] = db.dumps(vals.get(k) or [])
            conn.execute(db.registry_projects.insert().values(**vals, layer="t", version=1, present=True,
                                                              last_seen="2026-11-09"))
        for t in FIX["tenders"]:
            conn.execute(db.tenders.insert().values(**t))
            conn.execute(db.tender_meta.insert().values(tender_id=t["tender_id"], portal="cppp", native_id=t["tender_id"],
                                                        org_unit=t["org"], org_decision="include", sector="road",
                                                        kind="works", mode="EPC", state="Gujarat", rules_version="t"))


def _rows(engine):
    with engine.connect() as conn:
        return registry.load_rows(conn)


# ---------------------------------------------------------------------------
# package names
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name,label,number,phase,chain", [
    ("Vadodara Mumbai Expressway (Ankleshwar to Manubar) (Phase IA- Pkg IV)", "Pkg IV", 4, "Phase IA", "main"),
    ("Vadodara Mumbai Expressway (Jujuwa - Gandeva) from Km. 154.600 to Km. 190.000 (Phase-I Package-VIII)",
     "Pkg VIII", 8, "Phase I", "main"),
    ("Vadodara Mumbai Expressway (Phase II - Pkg XIV) [Km. 3.000 to Km. 20.200 of Spur] (Shirsad - Akloli)",
     "Pkg XIV", 14, "Phase II", "spur"),
    ("Delhi-Vadodara Greenfield Alignment (NH-148N) (Pkg-01) (Ch. 0+000 to Ch. 18+461)", "Pkg 01", 1, None, "main"),
    ("Sangariya (near Chautala)-Rasisar (near Bikaner) (Phase-I) (AJ/SR-Package-3)", "Pkg 3", 3, "Phase I", "main"),
    ("Lucknow Ring Road Pkg 3A (Sitapur Road to Kursi Road)", "Pkg 3A", 3, None, "main"),
    ("4L from Km 95.400 (Udaipura) to Km 147.450 (Bhogu) on NH-75 (Sec-II)", "Section II", 2, None, "main"),
])
def test_package_markers(name, label, number, phase, chain):
    pm = C.package_marker(name)
    assert (pm["label"], pm["number"], pm["phase"], pm["chain"]) == (label, number, phase, chain)


@pytest.mark.parametrize("name,rng", [
    ("Vadodara Mumbai Expressway (Padra to Vadodara) (Phase IA - Pkg I) [Km 355.00 to Km 378.740]", (355.0, 378.74)),
    ("Delhi-Vadodara Greenfield Alignment (NH-148N) (Pkg-02) (Ch. 18+500 to Ch. 47+000)", (18.5, 47.0)),
    ("Ahmedabad - Dholera (Pkg IV) from km. 71.06 to km. 109.019) [Start of DSIR zone - Adhelai Village]", (71.06, 109.019)),
    ("Construction of VME Spur of 7.00 KM length (from Borivali KM 38.200 to Kirawali KM 45.200)", (38.2, 45.2)),
    ("Junagadh Bypass", None),
])
def test_km_range(name, rng):
    assert C.km_range(name) == rng


def test_name_stem_ignores_package_markers_and_variants():
    a = C.name_stem("Vadodara Mumbai Expressway (Kim to Ankleshwar) (Phase IA - Pkg V)")
    b = C.name_stem("Vadodara Mumbai Expressway (Karvad - Jujuwa) from Km. 128.000 to Km. 154.600 (Phase-I Package-IX)")
    c = C.name_stem("Vadodara Mumbai Expressway (Phase II - Pkg XII) [Km. 50.700 to Km. 77.000] (Masvan - Ganjad)")
    assert a == b == c == "vadodara mumbai expressway"
    assert C.name_stem("6L Amritsar-Bathinda Greenfield section from village Tiba (Pkg-1)") == \
        C.name_stem("6L Amritsar-Bhatinda Greenfield section from Jn. with Moga Jalandhar road (Pkg-2)")
    assert C.roman_to_int("XVII") == 17 and C.roman_to_int("IV") == 4 and C.roman_to_int("ABC") is None


def test_package_role():
    assert C.package_role("O&M of 4L PS of Harike-Zira-Faridkot section") == "om"
    assert C.package_role("Consultancy services for DPR of X - Y") == "study"
    assert C.package_role("Ahmedabad - Dholera (Pkg I)") == "works"


def test_endpoint_pair():
    assert C.endpoint_pair("Vadodara Mumbai Expressway (Phase II - Pkg XVII) [Km. 69.800 to Km. 79.783 of Spur] "
                           "(Bhoj - Morbe)") == ("Bhoj", "Morbe")
    assert C.endpoint_pair("Vadodara Mumbai Expressway (Kim to Ankleshwar) (Phase IA - Pkg V)") == ("Kim", "Ankleshwar")


# ---------------------------------------------------------------------------
# grouping
# ---------------------------------------------------------------------------

def test_groups_from_code_and_overrides(engine):
    load_fixture(engine)
    groups = {g.id: g for g in C.build_groups(_rows(engine), C.load_overrides())}
    dh = groups["corridor-ahmedabad-dholera"]
    assert dh.members == ["nhai:N/01008/01002/GJ", "nhai:N/01008/01003/GJ", "nhai:N/01008/01004/GJ",
                          "nhai:N/01008/01005/GJ"]
    assert dh.source == "config" and dh.parent is None and dh.kind == "expressway"
    vme = groups["corridor-vadodara-mumbai-expressway"]
    assert vme.parent == "corridor-delhi-mumbai-expressway"
    assert len(vme.members) == 18  # Pkg I-XVII + the Borivali-Kirawali spur (config include)
    assert "nhai:N/01001/12010/MH" in vme.members and "nhai:N/01001/11007/GJ" in vme.members
    dme = groups["corridor-delhi-mumbai-expressway"]
    assert set(vme.members) <= set(dme.members)
    direct = C.direct_corridor(list(groups.values()))
    assert direct["nhai:N/01001/11007/GJ"] == "corridor-vadodara-mumbai-expressway"  # the section beats its parent
    assert direct["nhai:N/01001/01001/HR"] == "corridor-delhi-vadodara-expressway"
    # no stem section duplicating a config section
    assert not [g for g in groups.values() if g.parent == vme.id and len(g.members) > 0.75 * len(vme.members)]


def test_name_stem_sections_inside_a_code_corridor():
    rows = []
    for i, (name, st) in enumerate([
            ("Sangariya (near Chautala)-Rasisar (near Bikaner) (Phase-I) (AJ/SR-Package-1)", "completed"),
            ("Sangariya (near Chautala)-Rasisar (near Bikaner) (Phase-I) (AJ/SR-Package-2)", "completed"),
            ("Sangariya (near Chautala)-Rasisar (near Bikaner) (AJ/SR-Package-4)", "completed"),
            ("Rasisar (near Bikaner)-Deogarh (near Dhandhaniya) (Phase-I) (AJ/RD-Package-1)", "completed"),
            ("Rasisar (near Bikaner)-Deogarh (near Dhandhaniya) (Phase-I) (AJ/RD-Package-2)", "completed"),
            ("O&M of 4L PS of Harike-Zira-Faridkot section", "completed"),
            ("Improvement of Amritsar Bypass", "completed"),
            ("Faridkot-Kotkapura-Bathinda section of NH-15", "completed")], 1):
        rows.append({"id": f"nhai:N/04003/1{i:04d}/RJ", "agency": "NHAI", "native_id": f"N/04003/1{i:04d}/RJ",
                     "public_id": f"p{i}", "name": name, "corridor": "Amritsar - Bhatinda - Jamnagar",
                     "phase": "Economic Corridors (EC)", "states": ["Rajasthan"]})
    groups = {g.id: g for g in C.build_groups(rows, [])}
    ec = groups["corridor-amritsar-bhatinda-jamnagar-economic-corridor"]
    assert ec.kind == "economic_corridor" and len(ec.members) == 8
    secs = {g.name: len(g.members) for g in groups.values() if g.parent == ec.id}
    assert secs == {"Sangariya–Rasisar": 3, "Rasisar–Deogarh": 2}


def test_packages_numbered_inside_a_named_sub_project_form_its_section():
    """NHAI's Indore–Hyderabad names: three different packages are "Pkg II", each of its own sub-project. The words
    "Pkg I of X" / "[X Pkg IV]" put a package in sub-project X whatever its own end places are; a lone bracket that
    only names the package's own end places ("(Badarka to Harbanch-Uchti Pkg-III)") never moves it."""
    names = [
        "Indore - Edlabad (Pkg-II) [Tejajinagar to Balwara]",
        "Dhangaon - Borgaon section (km 81.000 to km 139.000) [Indore - Edlabad Pkg IV]",
        "4L Boregaon Buzurg to Shahpur (Pkg I of Boregaon Buzurg to Muktainagar) of NH 753L",
        "4L Shahpur to Muktainagar from Km. 186.000 to km 216.278 of NH 753L (Pkg II of Boregaon Buzurg to Muktainagar)",
        "Sangareddy - Nanded (Pkg. II) Ramsanpalle to Mangloor",
        "Mangloor to Telangana Maharashtra Border",
        "4L of Akola - Medshi from km. 0.00 to km. 47.70 of NH-161 including bypasses at Patur and Medshi",
        "Washim(km 92.200) to Pangare(134.500) of NH-161 in Maharashtra",
        "Construction of Ring Road around Kanpur from Ch.51.200 to Ch. 68.650 (Badarka to Harbanch-Uchti Pkg-III)"]
    rows = [{"id": f"nhai:N/04005/{i:05d}/MP", "agency": "NHAI", "native_id": f"N/04005/{i:05d}/MP", "public_id": f"p{i}",
             "name": n, "corridor": "Indore - Hyderabad", "phase": "Economic Corridors (EC)", "states": ["Madhya Pradesh"]}
            for i, n in enumerate(names, 1)]
    assert C.subproject(names[1]) == ("indore edlabad", "Indore - Edlabad")
    assert C.subproject(names[2])[0] == "boregaon buzurg to muktainagar"
    assert C.subproject(names[0]) is None and C.subproject(names[5]) is None
    stems = C.section_stems({r["id"]: r["name"] for r in rows})
    assert stems["nhai:N/04005/00009/MP"] == C.name_stem(names[8])  # the lone Kanpur bracket is not a sub-project
    groups = {g.id: g for g in C.build_groups(rows, [])}
    ec = groups["corridor-indore-hyderabad-economic-corridor"]
    assert len(ec.members) == 9  # sections never take a package out of its corridor
    secs = {g.name: sorted(g.members) for g in groups.values() if g.parent == ec.id}
    assert secs == {"Indore–Edlabad": ["nhai:N/04005/00001/MP", "nhai:N/04005/00002/MP"],
                    "Boregaon Buzurg to Muktainagar": ["nhai:N/04005/00003/MP", "nhai:N/04005/00004/MP"]}


def test_config_section_without_automatic_sub_sections():
    rows = [{"id": f"nhai:N/04008/0{i}/KA", "agency": "NHAI", "native_id": f"N/04008/0{i}/KA", "public_id": f"k{i}",
             "name": n, "corridor": "Solapur - Kurnool - Chennai", "phase": "Economic Corridors (EC)", "states": ["Karnataka"]}
            for i, n in enumerate([
                "6L of MH/KN Border (Nimbal Village) to KN/TS Border (Singnodi Village) from Km. 26.000 to Km. 97.000 (Pkg-II)",
                "6L of MH/KN Border (Nimbal Village) to KN/TS Border (Singnodi Village) from Km. 97.000 to Km. 162.500 (Pkg-III)",
                "6L of MH/KN Border (Nimbal Village) to KN/TS Border (Singnodi Village) from Km. 162.5 to Km. 203.100 (Pkg-IV)",
                "Akkalkot – MH/KN border New Greenfield corridor from Km 512.000 to Km 548.400 of NH-150C (part of Akkalkot – "
                "KN/TS Border section) (Package – XIV)",
                "Four Laning of Kadapa (167.750) to Kurnool (356.502) of NH-40 (Old NH-18)"], 1)]
    ov = C.Override(id="skc--akkalkot", parent="solapur-kurnool-chennai-economic-corridor", name="Akkalkot–KN/TS Border",
                    kind="section", name_patterns=[r"MH/KN Border \(Nimbal", r"part of Akkalkot\W{1,6}KN/TS Border"],
                    auto_sections=False)
    groups = {g.id: g for g in C.build_groups(rows, [ov])}
    assert len(groups["corridor-skc--akkalkot"].members) == 4
    assert not [g for g in groups.values() if g.parent == "corridor-skc--akkalkot"]
    with_auto = {g.id: g for g in C.build_groups(rows, [C.Override(**{**ov.__dict__, "auto_sections": True})])}
    assert [len(g.members) for g in with_auto.values() if g.parent == "corridor-skc--akkalkot"] == [3]


def test_morth_stem_groups_need_package_markers():
    rows = [{"id": f"morth:{i}", "agency": "MoRTH", "native_id": str(i), "public_id": f"morth-{i}", "states": ["Assam"],
             "nh": "37", "name": n} for i, n in enumerate([
                 "Jorabat - Shillong section (Package I) km 0 to km 30", "Jorabat - Shillong section (Package II) km 30 to km 61",
                 "Nagaon bypass", "Nagaon bypass"])]
    groups = C.build_groups(rows, [])
    assert [sorted(g.members) for g in groups] == [["morth:0", "morth:1"]]


# ---------------------------------------------------------------------------
# rollup + geometry
# ---------------------------------------------------------------------------

def test_rollup_dholera_and_mixed(engine):
    load_fixture(engine)
    C.rebuild(engine, log=lambda *_: None)
    rows = {r["id"]: r for r in _rows(engine)}
    with engine.connect() as conn:
        cors = C.load(conn)
    r = C.rollup(cors["corridor-ahmedabad-dholera"].members, rows, today=TODAY)
    assert r["text"] == "All 4 packages done" and r["all_complete"]
    assert r["cost_cr"] == pytest.approx(4929.14) and r["cost_basis"] == "total_project_cost"
    assert (r["scheduled_first"], r["scheduled_last"]) == ("2023-07-19", "2024-01-21")
    assert r["length_km"] == pytest.approx(109.019)
    v = C.rollup(cors["corridor-vadodara-mumbai-expressway"].members, rows, today=TODAY)
    assert v["packages"] == 18 and v["by_status"].get("terminated") == 1
    assert v["text"].startswith(f"{v['by_status']['under_construction']} of 18 packages being built")
    assert "1 cancelled" in v["text"]


def test_rollup_text_counts():
    mem = [{"registry_id": str(i), "role": "works"} for i in range(7)]
    st = ["under_construction"] * 3 + ["completed"] * 2 + ["approved_not_awarded", "terminated"]
    rows = {str(i): {"status_key": s, "scheduled_completion_date": "2025-01-01" if i < 2 else "2027-01-01"}
            for i, s in enumerate(st)}
    r = C.rollup(mem, rows, today=TODAY)
    assert r["text"] == "3 of 7 packages being built, 2 late; 2 done; 1 approved, no builder yet; 1 cancelled"


def test_interpolate_gaps_places_vme_viii_and_ix():
    line = lambda a, b: {"type": "LineString", "coordinates": [a, b]}
    pk = [{"rid": "X", "km_from": 103.4, "km_to": 128.0, "geometry": line([72.9, 20.0], [72.95, 20.2])},
          {"rid": "IX", "km_from": 128.0, "km_to": 154.6, "geometry": None},
          {"rid": "VIII", "km_from": 154.6, "km_to": 190.0, "geometry": None},
          {"rid": "VII", "km_from": 190.0, "km_to": 217.5, "geometry": line([73.05, 20.75], [73.1, 21.0])}]
    out = C.interpolate_gaps(pk)
    assert set(out) == {"IX", "VIII"}
    ix, viii = out["IX"]["geometry"]["coordinates"], out["VIII"]["geometry"]["coordinates"]
    assert ix[0] == [72.95, 20.2] and viii[1] == [73.05, 20.75] and ix[1] == viii[0]  # contiguous, anchored


def test_approximate_routes_written_and_flagged(engine):
    load_fixture(engine)
    C.rebuild(engine, log=lambda *_: None)
    st = C.approximate_routes(engine, log=lambda *_: None)
    with engine.connect() as conn:
        rows = {r.registry_id: r for r in conn.execute(select(es.corridor_routes))}
    assert "nhai:N/01001/11007/GJ" in rows and rows["nhai:N/01001/11007/GJ"].method == "corridor_chainage"
    assert "Approximate straight line" in rows["nhai:N/01001/11007/GJ"].note
    assert st["nhai_routeless_with_approx"] >= 2


# ---------------------------------------------------------------------------
# tenders (tender_link hook)
# ---------------------------------------------------------------------------

def test_dholera_and_vme_tenders_link_to_corridors_and_packages(engine):
    load_fixture(engine)
    C.rebuild(engine, log=lambda *_: None)
    res = tender_link.link_tenders(engine, "corridors", C.tender_targets(engine))
    assert res["accepted"] >= 4
    C.link_packages(engine, log=lambda *_: None)
    with engine.connect() as conn:
        links = {(l.linker, l.tender_id): l for l in conn.execute(select(db.tender_project_links))
                 if l.status == "accepted"}
    assert links[("corridors", "2026_NHAI_290099_1")].project_id == "corridor-ahmedabad-dholera"  # SPRR interchange
    assert links[("corridors", "2026_NHAI_290192_1")].project_id == "corridor-ahmedabad-dholera"  # street lighting O&M
    assert links[("corridor_packages", "2026_NHAI_290099_1")].project_id == "nhai-n-01008-01002-gj"  # start point -> Pkg I
    assert ("corridor_packages", "2026_NHAI_290192_1") not in links  # km 0-109: the whole expressway
    viii = links[("corridor_packages", "2026_NHAI_294070_1")]  # AE for balance work, Pkg VIII 2nd call
    assert viii.project_id == "nhai-n-01001-11007-gj" and "balance work / re-tender" in viii.reasons
    assert links[("corridor_packages", "2026_NHAI_295036_1")].project_id == "nhai-n-01001-09001-gj"  # Ankleshwar-Manubar


def test_match_package_rules():
    members = [{"registry_id": "a", "package_no": 1, "package_label": "Pkg I", "km_from": 0.0, "km_to": 22.0,
                "chain": "main", "role": "works"},
               {"registry_id": "b", "package_no": 2, "package_label": "Pkg II", "km_from": 22.0, "km_to": 48.5,
                "chain": "main", "role": "works"}]
    rows = {"a": {"name": "X - Y (Pkg I)"}, "b": {"name": "Y - Z (Pkg II)"}}
    assert C.match_package("Repairs on Pkg-II of the expressway", members, rows)[0] == "b"
    assert C.match_package("Repairs from km 25.000 to km 40.000", members, rows)[0] == "b"
    assert C.match_package("Lighting on the whole expressway km 0 to km 48.5", members, rows)[0] is None
    _ = plain


def test_package_order_by_number_with_branches_and_derived_km():
    """Vadodara–Mumbai: Pkg I is at km 355–379 (chainage falls as numbers rise); the order is still Pkg I first, the
    numbered spur (its own km) and the Samruddhi connector after the main line, and III–V get km derived from their
    neighbours and lengths only because the lengths fill the gap."""
    def row(i, label, no, km, chain="main", length=None, name=None, section=None):
        return {"id": i, "package_label": label, "package_no": no, "km_from": km[0], "km_to": km[1], "chain": chain,
                "length_km": length, "section": section, "name": name or f"Vadodara Mumbai Expressway ({i}) ({label})"}
    rows = [
        row("spur-samruddhi", None, None, (38.2, 45.2), "spur", 7.0, "Construction of VME Spur of 7.00 KM length (from "
            "Borivali KM 38.200 to Kirawali KM 45.200) for connecting Samruddhi Mahamarg of MSRDC"),
        row("xvi", "Pkg XVI", 16, (43.0, 69.8), "spur", name="Vadodara Mumbai Expressway (Phase II - Pkg XVI) [Km. 43.000 "
            "to Km. 69.800 of Spur] (Amne - Bhoj)"),
        row("xiv", "Pkg XIV", 14, (3.0, 20.2), "spur", name="Vadodara Mumbai Expressway (Phase II - Pkg XIV) [Km. 3.000 "
            "to Km. 20.200 of Spur] (Shirsad - Akloli)"),
        row("vi", "Pkg VI", 6, (217.5, 254.43), length=36.93, name="Vadodara Mumbai Expressway (Ena -Kim) (Phase IB - Pkg VI)"),
        row("iv", "Pkg IV", 4, (None, None), length=13.0), row("iii", "Pkg III", 3, (None, None), length=31.0),
        row("v", "Pkg V", 5, (None, None), length=24.58),
        row("ii", "Pkg II", 2, (323.0, 355.0), length=32.0), row("i", "Pkg I", 1, (355.0, 378.74)),
        row("xiii", "Pkg XIII", 13, (26.582, 50.7)),
    ]
    out = C.order_packages(rows, "Vadodara–Mumbai Expressway", {})
    assert [r["id"] for r in out] == ["i", "ii", "iii", "iv", "v", "vi", "xiii", "xiv", "xvi", "spur-samruddhi"]
    assert [r["order"] for r in out] == list(range(10))
    by = {r["id"]: r for r in out}
    assert by["xiv"]["branch"] == "Spur" and by["spur-samruddhi"]["branch"] == "Spur to Samruddhi Mahamarg"
    assert by["i"]["branch"] is None and by["vi"]["short_name"] == "Ena – Kim"
    assert by["spur-samruddhi"]["short_name"] == "Borivali – Kirawali"
    assert C.branch_of("6L Access Controlled Highway from Jn. with Jaitpur - Pushta Road to Jn. with Sector 62/65 of "
                       "NH-148NA from km. 9.00 to km. 33.00 including Spur upto Badarpur", "spur") is None
    assert by["iii"]["km_derived"] == [292.0, 323.0] and by["v"]["km_derived"] == [254.42, 279.0]
    assert "km_derived" not in by["xiii"] and by["iv"]["km_from"] is None  # derived km never replaces the record's
    # lengths that do not fill the gap: nothing derived
    rows2 = [{**r, "length_km": 5.0} if r["id"] == "iv" else dict(r) for r in rows]
    for r in rows2:
        r.pop("km_derived", None)
    assert not any("km_derived" in r for r in C.order_packages(rows2, "Vadodara–Mumbai Expressway", {}))


def test_sections_follow_the_corridor_name():
    rank = C.section_rank("Delhi–Mumbai Expressway", {"c-vme": "Vadodara–Mumbai Expressway",
                                                      "c-dnd": "DND–Faridabad–Sohna Spur (NH-148NA)",
                                                      "c-dve": "Delhi–Vadodara Expressway (NH-148N)"})
    assert sorted(rank, key=rank.get) == ["c-dve", "c-vme", "c-dnd"]
    aj = C.section_rank("Amritsar–Jamnagar Expressway", {"a": "Amritsar–Bathinda Greenfield", "b": "Deogarh–Rajasthan/Gujarat Border",
                                                         "c": "Rasisar–Deogarh", "d": "Sanchore–Santalpur", "e": "Sangariya–Rasisar"})
    assert sorted(aj, key=aj.get) == ["a", "e", "c", "b", "d"]  # sections that continue one another stay together
    rows = [{"id": "vme1", "package_no": 1, "km_from": 355.0, "km_to": 378.7, "chain": "main", "section": "c-vme", "name": ""},
            {"id": "dve1", "package_no": 1, "km_from": 0.0, "km_to": 18.5, "chain": "main", "section": "c-dve-sub", "name": ""},
            {"id": "dve2", "package_no": 2, "km_from": 18.5, "km_to": 47.0, "chain": "main", "section": "c-dve", "name": ""}]
    out = C.order_packages(rows, "Delhi–Mumbai Expressway", {"c-vme": "Vadodara–Mumbai Expressway",
                                                             "c-dve": "Delhi–Vadodara Expressway (NH-148N)"},
                           {"c-dve-sub": "c-dve"})
    assert [r["id"] for r in out] == ["dve1", "dve2", "vme1"]  # two Pkg 1s never interleave: one section at a time
