from conftest import fixture_text

from infra_tracker import linking
from infra_tracker.extract import classify_stage, extract_events, mentions_project
from infra_tracker.sources.pib import parse_release


def test_seed_tenders_are_accepted(project):
    civil = ("4L of Jagtial Karimnagar Section of NH 563 from Jagtial Bypass Start at Design Ch.0.000 Existing chainage "
             "90.500 on NH63 to Design Ch.58.866 km near SH-1 Ch. 170.400 km at Karimnagar Bypass End DL 58.866 km in the "
             "state of Telangana on DBFOT mode TGDIV/4/ 2026-Telangana Division/ 306103")
    sc = linking.score_text(project, civil, agency_hint="NHAI", ref_no="TGDIV/4/ 2026")
    assert sc.status == "accepted" and sc.score >= 0.9
    ie = "IE Services for 4Laning of Jagtial-Karimnagar Section of NH-563 ... (58.866 km) to be executed on BOT mode NH O"
    assert linking.score_text(project, ie, agency_hint="NHAI").status == "accepted"


def test_sibling_section_is_not_accepted(project):
    sc = linking.score_text(project, "4L of Karimnagar-Warangal section from km 49.500 to km 117.820 of NH-563 in Telangana")
    assert sc.status == "rejected"
    assert any("sibling" in r for r in sc.reasons)


def test_noise_is_capped(project):
    assert linking.score_text(project, "JAGTIAL Axis Bank IFSC Code, KARIMNAGAR ROAD").status == "rejected"
    assert linking.score_text(project, "Diwali spirit pervades Karimnagar").status == "rejected"
    accident = "Karimnagar: Father, Young Son Hurt in Collision with Jagtial RTC Bus on the highway near Karimnagar"
    assert linking.score_text(project, accident).status == "review"


def test_relevant_news_is_accepted(project):
    sc = linking.score_text(project, "Bandi Wants Karimnagar-Jagtial Expansion Works On Fast Track. four-lane expansion")
    assert sc.status == "accepted"


def test_chainage_overlap(project):
    ranges = linking.chainage_ranges("from km 90.500 to km 170.400 of old NH-63")
    assert (90.5, 170.4) in ranges


def test_stage_rules():
    assert classify_stage("Cabinet approves the widening of the Jagtial-Karimnagar section") == "sanction"
    assert classify_stage("NHAI invites bids for four laning") == "tender"
    assert classify_stage("Current project stage: Balance for Award") == "tender"
    assert classify_stage("Letter of Award issued to the concessionaire") == "award"
    assert classify_stage("Farmers refuse to give up lands for bypass") == "land_clearances"
    assert classify_stage("The project for 4-lanning is at proposal stage") == "concept_dpr"


def test_sentence_level_mentions(project):
    assert not mentions_project(project, "Jagtial to Rayapatnam is at DPR stage")
    assert mentions_project(project, "Jagitial to Karimnagar 563. 58.866 The project is at proposal stage.")


def test_pib_release_extracts_sanction(project):
    rel = parse_release(fixture_text("pib_release_2268358.html"))
    assert rel["published_at"] == "2026-06-03"
    assert "Road Transport" in rel["ministry"]
    evs = extract_events(project, {"source": "pib", "kind": "press_release", "title": rel["title"],
                                   "published_at": rel["published_at"], "body": rel["body"]})
    sanction = [e for e in evs if e["stage"] == "sanction"]
    assert sanction and sanction[0]["date_kind"] == "actual" and sanction[0]["event_date"] == "2026-06-03"


def test_parliament_answer_extracts_proposal_stage(project):
    body = fixture_text("sansad_au4377_answer.txt")
    evs = extract_events(project, {"source": "sansad", "kind": "parliament_question", "published_at": "2025-03-27",
                                   "title": "Lok Sabha 18 Unstarred Q.4377: Upgradation of NH 563", "body": body})
    assert [e["stage"] for e in evs] == ["concept_dpr"]
    assert "proposal stage" in evs[0]["evidence"]
