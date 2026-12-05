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
    o = rr._obs("rail_sansad", {**LS, "id": rid}, name=name, kind=kind, km=km, quote="q")  # each from its own answer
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
                   "rail:ir-palwal-pirthala-doubling": "rail:nr-palwal-new-prithala-doubling"}  # nothing tells them apart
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


def test_open_section_and_dpr_prepared_in_prose():
    kadur = ("ANSWER\n(b) and (c): Work on Chikmagalur-Sakleshpur is a part of Kadur-Chikmagalur-Sakleshpur new line project. "
             "On this project, Kadur-Chikmagalur (46 Km) section has been commissioned.")
    assert [(x["name"], x["km"]) for x in rs.named_sections_commissioned(kadur)] == [("Kadur – Chikmagalur", 46.0)]
    vk = ("ANSWER\nDetailed Project Report (DPR) for Kolhapur - Vaibhavwadi (now Shri Chhatarpati Shahumaharaj Terminus) "
          "(108 km) new line project has been prepared. After preparation of DPR, project requires approvals.")
    assert [(x["name"], x["km"]) for x in rs.dpr_prepared(vk)] == [("Kolhapur – Vaibhavwadi new line", 108.0)]


def test_open_section_stays_open_and_dpr_after_approval_is_not_approved():
    c = rr.Cluster("rail:ir-kadur-chikmagalur-new-line", "rail", "Kadur – Chikmagalur New line", "new_line", 46.0)
    later = rr._obs("rail_sansad", {**LS, "published_at": "2025-08-06"}, name=c.name, kind="new_line", km=46.0, quote="q")
    rr._fact(later, "list_status", "taken_up")
    sec = rr._obs("rail_sansad", {**LS, "published_at": "2019-07-17"}, name="Kadur – Chikmagalur", kind="unknown", km=46.0,
                  quote="q")
    rr._fact(sec, "list_status", "completed", data={"section_open": True})
    c.obs += [later, sec]
    assert rr.build_row(c, rr.facts_for(c), TODAY)["status_key"] == "commissioned"
    v = rr.Cluster("rail:cr-vaibhavwadi-kolhapur-new-line", "rail", "Vaibhavwadi – Kolhapur New Line", "new_line", 108.0)
    pib = rr._obs("rail_pib", {**LS, "published_at": "2019-08-05"}, name=v.name, kind="new_line", km=108.0, quote="q")
    rr._fact(pib, "status_hint", "sanctioned")
    rr._fact(pib, "sanction_date", "2019-08-05")
    rr._fact(pib, "target_completion", {"date": "2024-03", "basis": "fy_end", "fy": "2023-24"})
    v.obs.append(pib)
    assert rr.build_row(v, rr.facts_for(v), TODAY)["late"] is True
    dpr = rr._obs("rail_sansad", {**LS, "published_at": "2026-03-25"}, name=v.name, kind="new_line", km=108.0, quote="q")
    rr._fact(dpr, "ms", {"step": "dpr", "state": "done"}, data={"cue": "dpr_prepared"})
    v.obs.append(dpr)
    row = rr.build_row(v, rr.facts_for(v), TODAY)
    assert (row["status_key"], row["late"], row["target_completion"]) == ("dpr", None, None)


def test_trivandrum_is_thiruvananthapuram():
    assert rc.canon_places("Trivandrum – Kanyakumari doubling") == rc.canon_places("Thiruvananthapuram – Kanyakumari doubling")


def test_report_row_via_a_new_alignment_is_not_the_doubling():
    from infra_tracker.sources import mospi_transit as T
    recs = [{"id": "rail:ir-madurai-tuticorin-doubling", "public_id": "rail-ir-madurai-tuticorin-doubling",
             "name": "Madurai – Tuticorin Doubling", "kind": "doubling", "km": 160.0, "states": {"Tamil Nadu"},
             "zone": None, "body": None, "costs": [], "tokens": [rc.place_tokens("Madurai – Tuticorin Doubling")]}]
    row = {"name": "Madurai-Tuticorin via Aruppukkottai 143.5 km", "agency": "Southern Railway", "states": '["Tamil Nadu"]',
           "state": "Tamil Nadu", "cost_original_cr": None, "cost_revised_cr": None}
    assert T.match_rail(row, recs)["status"] == "held"


def test_built_line_and_doubling_survey_are_two_works():
    """LS Q.264 (11-Mar-2026): Palwal - New Prithala New Line (10 km) completed, Palwal - Pirthala Doubling (9 km) among
    surveys taken up. The same places, but two works: not merged."""
    a = _cluster("rail:nr-palwal-new-prithala-doubling", "Palwal – New Prithala Doubling", "doubling", 10.0)
    rr._fact(a.obs[0], "list_status", "completed")
    b = rr.Cluster("rail:ir-palwal-pirthala-doubling", "rail", "Palwal – Pirthala Doubling", "doubling", 9.0)
    b.first_seen = "2026-11-09"
    o = rr._obs("rail_sansad", {**LS, "id": "other"}, name=b.name, kind="doubling", km=9.0, quote="q")
    rr._survey_fact(o, "following important surveys have been taken up:")
    b.obs.append(o)
    assert rr.merge_duplicates([a, b]) == {}
    # one answer listing both as rows: two works, whatever else
    c = _cluster("rail:ir-x-y-doubling", "Xxx – Yyy Doubling", "doubling", 20.0)
    d = _cluster("rail:ir-x-y-doubling-20km", "Xxx – Yyy doubling", "doubling", 20.0)
    d.obs[0]["doc_id"] = c.obs[0]["doc_id"]
    assert rr.merge_duplicates([c, d]) == {}  # both are rows of the same answer


def test_survey_or_dpr_overtaken_by_an_approval_elsewhere_is_not_shown():
    rows = {"rail:ir-koderma-hazaribagh-arigada-doubling": {
                "name": "Koderma – Hazaribagh – Arigada doubling", "kind": "doubling", "length_km": 133.0,
                "status_key": "dpr", "status_as_of": "2025-03-19", "status_fact": {"x": 1}},
            "rail:ir-koderma-barkakana-doubling": {
                "name": "Koderma – Barkakana Doubling", "kind": "doubling", "length_km": 133.0,
                "status_key": "under_construction", "status_as_of": "2025-07-30", "sanction_date": "2025-06-11"},
            "rail:ir-tindivanam-sedarapet-new-line": {
                "name": "Tindivanam – Sedarapet New Line", "kind": "new_line", "length_km": 38.0,
                "status_key": "survey", "status_as_of": "2026-08-05", "status_fact": {"x": 1}}}
    assert rr.drop_superseded_plans(rows) == 1
    assert rows["rail:ir-koderma-hazaribagh-arigada-doubling"]["status_key"] == "not_published"
    assert rows["rail:ir-tindivanam-sedarapet-new-line"]["status_key"] == "survey"


def test_no_progress_no_earlier_date_and_not_being_built():
    from infra_tracker.sources import mospi_transit as T
    parasnath = {"approval": "2019-03", "start": "2019-10", "doc_original": "2027-12", "doc_revised": "2026-03",
                 "progress_pct": 0.0}
    assert T.current_doc(parasnath) == ("2027-12", {"revised": "2026-03", "why": "earlier_no_progress"})
    assert T.current_doc({**parasnath, "progress_pct": 93.0}) == ("2026-03", None)


def test_dpr_sentence_naming_two_projects():
    t = ("ANSWER\nDPR for Agthori (Guwahati) - Dekargaon (Tezpur) New Line Project (130 Km) and Dekargaon (Tezpur) - "
         "Silghat New Line Project (28 Km) have been prepared. After preparation of DPR ...")
    got = [(x["name"], x["km"]) for x in rs.dpr_prepared(t)]
    assert got == [("Agthori – Dekargaon New Line", 130.0), ("Dekargaon – Silghat New Line", 28.0)]
