"""Rail fixes from the reality check of 05-Dec-2026 (reports/…/reality-check-2026-12-05/rail.md): duplicate projects,
statuses the answers give (surveys, land-delayed works, not taken forward, land acquisition), open sections in prose,
and land hectares never read as money."""

from __future__ import annotations

from datetime import date

from infra_tracker.sources import rail_common as rc
from infra_tracker.sources import rail_registry as rr
from infra_tracker.sources import rail_sansad as rs

TODAY = date(2026, 12, 5)
LS = {"id": "d", "url": "https://sansad.in/x", "title": "LS", "published_at": "2026-08-12"}


def test_canon_places_one_spelling_per_place():
    same = [("Baiyyapanahalli toHosur doubling", "Baiyapannahalli to Hosur doubling"),
            ("Yelahanka – Chennasadradoubling", "Yelahanka – Chennasadra doubling"),
            ("Hosapete – Ballari 3rd & 4th line", "Bellary – Hosapete 3rd & 4th line"),
            ("Mughalsarai – Allahabad 3rd line", "Pt. Deen Dayal Upadhyaya – Prayagraj 3rd Line"),
            ("5th & 6th Line CSTM – Kurla", "CSMT – Kurla 5th & 6th line"),
            ("Manmad Jalgaon 3rd line", "Manmad – Jalgaon 3rd Line"),
            ("Agthori – Kamakhya Doubling with New Rail cum Road Bridge at Sarighat",
             "Agthori – Kamakhya including Rail cum Road Bridge at Saraighat"),
            ("Chandanpur Shaktigarh 4th Line", "Saktigarh – Chandanpur 4th line")]
    for a, b in same:
        assert rc.canon_places(a) == rc.canon_places(b), (a, b)
    assert rc.canon_places("Kadur – Sakleshpur new line") != rc.canon_places("Kadur – Chikmagalur – Sakleshpur new line")


def _cluster(rid, name, kind, km, first_seen="2026-11-09"):
    c = rr.Cluster(rid, "rail", name, kind, km)
    c.first_seen = first_seen
    o = rr._obs("rail_sansad", LS, name=name, kind=kind, km=km, quote="q")
    rr._fact(o, "name", name)
    c.obs.append(o)
    return c


def test_merge_duplicates_keeps_one_page_per_work():
    a = _cluster("rail:ir-manmad-jalgaon-3rd-line", "Manmad Jalgaon 3rd line", "third_line", 160.0)
    b = _cluster("rail:ir-manmad-jalgaon-3rd-line-160km", "Manmad – Jalgaon 3rd Line", "third_line", 160.0, "2026-11-20")
    c = _cluster("rail:ir-baiyyapanahalli-tohosur-doubling", "Baiyyapanahalli toHosur doubling", "doubling", 48.0)
    d = _cluster("rail:ir-baiyapannahalli-hosur-doubling", "Baiyapannahalli to Hosur doubling", "doubling", 48.0)
    # the same places, lengths far apart: another scope, kept apart (Ramganjmandi - Bhopal 189 / 277 km)
    e = _cluster("rail:ir-ramganjmandi-bhopal-new-line", "Ramganjmandi – Bhopal New Line", "new_line", 189.0)
    f = _cluster("rail:ir-ramganjmandi-bhopal-new-line-277km", "Ramganjmandi – Bhopal New Line", "new_line", 277.0)
    # the same places, another kind of work
    g = _cluster("rail:ir-palwal-new-prithala-new-line", "Palwal – New Prithala New Line", "new_line", 10.0)
    h = _cluster("rail:nr-palwal-new-prithala-doubling", "Palwal – New Prithala Doubling", "doubling", 10.0)
    i = _cluster("rail:ir-palwal-pirthala-doubling", "Palwal – Pirthala Doubling", "doubling", 9.0)
    out = rr.merge_duplicates([a, b, c, d, e, f, g, h, i])
    assert out == {"rail:ir-manmad-jalgaon-3rd-line-160km": "rail:ir-manmad-jalgaon-3rd-line",
                   "rail:ir-baiyyapanahalli-tohosur-doubling": "rail:ir-baiyapannahalli-hosur-doubling",
                   "rail:ir-palwal-pirthala-doubling": "rail:nr-palwal-new-prithala-doubling"}
    assert len(a.obs) == 2 and not b.obs and b.merged_into == a.rid
    assert e.obs and f.obs and g.obs


def test_merged_status_follows_the_newest_official_list():
    """Manmad - Jalgaon was 'being built' on one page and 'open' on its twin: merged, the newest list (completed,
    LS Q.4110, 12-Aug-2026) gives the status."""
    a = _cluster("rail:ir-manmad-jalgaon-3rd-line", "Manmad Jalgaon 3rd line", "third_line", 160.0)
    rr._fact(a.obs[0], "list_status", "taken_up", as_of="2025-03-12")
    b = _cluster("rail:ir-manmad-jalgaon-3rd-line-160km", "Manmad – Jalgaon 3rd Line", "third_line", 160.0)
    rr._fact(b.obs[0], "list_status", "completed", as_of="2026-08-12")
    rr.merge_duplicates([a, b])
    assert rr.build_row(a, rr.facts_for(a), TODAY)["status_key"] == "commissioned"


def test_survey_and_land_delayed_lists_give_a_status():
    assert rs.list_kind("Details of some major projects which are delayed due to land acquisition are as under:") \
        == "land_delayed"
    assert rs.list_kind("The following major surveys have been taken up:") == "survey"
    c = rr.Cluster(None, "rail", "Tindivanam – Sedarapet New Line", "new_line", 38.0)
    o = rr._obs("rail_sansad", LS, name=c.name, kind="new_line", km=38.0, quote="q")
    rr._survey_fact(o, "Following major surveys have been taken up:")
    c.obs.append(o)
    row = rr.build_row(c, rr.facts_for(c), TODAY)
    assert (row["status_key"], row["target_completion"], row["late"]) == ("survey", None, None)


def test_hectares_are_never_an_outlay():
    text = ("Details of some major projects which are delayed due to land acquisition are as under:\n"
            "| S.No. | Name of Project | Total Land required (in ha) | Land acquired | Balance Land to be acquired (in ha) |\n"
            "| 1 | Shimoga – Harihar new line (79 km) | 488 | 0 | 488 |\n")
    res = rs.parse_answer(text)
    p = next(p for p in res["projects"] if "Harihar" in p["name"])
    assert p.get("outlay_cr") is None and p.get("cost_cr") is None and p["list"] == "land_delayed"
    assert rs._HDR["outlay"].search("BE 2026-27") and not rs._HDR["outlay"].search("Balance Land to be acquired")


def test_not_taken_forward_and_sections_in_prose():
    ara = "ANSWER\nAra-Bhabua Road (122 km) new line not taken forward due to sanctioned work of Ara-Sasaram new line work."
    assert [(x["name"], x["km"]) for x in rs.not_taken_forward(ara)] == [("Ara – Bhabua Road new line", 122.0)]
    vg = ("ANSWER\n(a) to (d): Ongole lies on the main line. To improve connectivity of Ongole, Vijaywada – Gudur 3rd line "
          "(287 Km) has been sanctioned. The section from Gudur to Peddavadlapudi (280 Km) has been commissioned.")
    got = rs.sections_commissioned(vg)
    assert [(x["name"], x["km"], x["done_km"]) for x in got] == [("Vijaywada – Gudur 3rd line", 287.0, 280.0)]


def test_dropped_beats_an_older_taken_up_and_is_never_late():
    c = rr.Cluster("rail:ir-ara-bhabua-new-line", "rail", "Ara – Bhabua Road new line", "new_line", 150.0)
    old = rr._obs("rail_sansad", {**LS, "published_at": "2026-03-25"}, name=c.name, kind="new_line", km=150.0, quote="q")
    rr._fact(old, "list_status", "taken_up")
    pib = rr._obs("rail_pib", {**LS, "published_at": "2018-01-01"}, name=c.name, kind="new_line", km=150.0, quote="q")
    rr._fact(pib, "target_completion", {"date": "2022-03", "basis": "fy_end"})
    c.obs += [old, pib]
    new = rr._obs("rail_sansad", {**LS, "published_at": "2026-08-05"}, name="Ara – Bhabua Road new line",
                  kind="new_line", km=122.0, quote="q")
    new["attach"], new["loose_km"] = True, True
    rr._fact(new, "list_status", "dropped")
    assert rr.attach([c], [new], []) == 1  # 122 km here, 150 km on the page: the same places, so the same work
    row = rr.build_row(c, rr.facts_for(c), TODAY)
    assert (row["status_key"], row["late"], row["target_completion"]) == ("dropped", None, None)


def test_land_stage_is_not_being_built():
    c = rr.Cluster("rail:ir-vadodara-ratlam-3rd-4th-line", "rail", "Vadodara – Ratlam 3rd and 4th line",
                   "third_fourth_line", 259.0)
    o = rr._obs("rail_sansad", {**LS, "published_at": "2025-12-03"}, name=c.name, kind="third_fourth_line", km=259.0,
                quote="q")
    rr._fact(o, "list_status", "taken_up")
    rr._status_cell_facts(o, "Under Land acquisition", 259.0, "taken_up")
    c.obs.append(o)
    row = rr.build_row(c, rr.facts_for(c), TODAY)
    assert row["status_key"] == "sanctioned_not_started"
    # work reported later: being built
    w = rr._obs("rail_sansad", {**LS, "published_at": "2026-08-05"}, name=c.name, kind="third_fourth_line", km=259.0,
                quote="q")
    rr._fact(w, "progress_pct", 12.0)
    c.obs.append(w)
    assert rr.build_row(c, rr.facts_for(c), TODAY)["status_key"] == "under_construction"
