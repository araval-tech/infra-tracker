"""NH numbers normalised in one place (nh.py): fields as NHAI / MoRTH / NHIDCL write them, and names."""

import pytest

from infra_tracker import nh


@pytest.mark.parametrize("raw,want", [
    ("NH-16", ["16"]), ("016", ["16"]), (16.0, ["16"]), ("N H-32", ["32"]), ("NH44", ["44"]), ("753 L", ["753L"]),
    ("150-C", ["150C"]), ("347b", ["347B"]), ("347BG & 753L", ["347BG", "753L"]), ("5,5,5", ["5"]),
    ("44 , NE-5", ["44", "NE5"]), ("NE-4", ["NE4"]), ("NE 04", ["NE4"]), ("NE-II", ["NE2"]), ("NE4C", ["NE4C"]),
    ("27 E.W.,27 E.W.,27 E.W.", ["27"]), ("8A (Extn.)", ["8A"]), ("NH 1D", ["1D"]),
    ("TBD", []), ("NA", []), ("0", []), ("NH No to be declared", []), ("yet to be declared", []), ("SH-10", []),
    ("RING ROAD", []), ("17717", []), (None, []),
])
def test_field_numbers(raw, want):
    assert nh.numbers(raw) == want


def test_old_and_new_numbers_in_one_field():
    assert nh.parse("NH-18 (Old NH-33)") == {"numbers": ["18"], "old": ["33"], "unparsed": []}
    assert nh.parse("Old NH-24(New NH-30)") == {"numbers": ["30"], "old": ["24"], "unparsed": []}
    assert nh.parse("28A (Old)") == {"numbers": [], "old": ["28A"], "unparsed": []}
    assert nh.unparsed("7 ,SH-10") == ["SH-10"] and nh.unparsed("TBD") == ["TBD"]


def test_numbers_the_name_gives():
    # the road it is on, old or new as the name says
    assert nh.from_name("Panipat Elevated Flyover from km. 86.00 to km. 96.00 on NH-44 (old NH-1)") == [
        {"nh": "44", "old": False}, {"nh": "1", "old": True}]
    assert nh.from_name("O&M of Bidhipur To dhilwan section of NH-1 (New NH-03) from Km. 387.100") == [
        {"nh": "3", "old": False}, {"nh": "1", "old": True}]
    assert nh.from_name("2L NH-1 from km 8.660 to km 33.775 (Sumbal to Wayul)") == [{"nh": "1", "old": False}]
    assert nh.from_name("Ambala Railway Station-Shahbad NH-1") == [{"nh": "1", "old": False}]
    # roads it only meets, links to or starts near are not the road it is on; words after a number are no suffix
    assert nh.from_name("Laddowal Bypass Linking with NH-95 with NH-1 Via Laddowal Seed Farm of NH-95 in Punjab") == [
        {"nh": "95", "old": False}]
    assert nh.from_name("Development of 6L UER II [Package - I] (NH-1 Near Bakoli till Karala Kanjhawala Road)") == []
    assert nh.from_name("Jind - Karnal from junction with Narwana road (NH-352) at Subhash Chowk") == []
    assert nh.from_name("Flyover at junction of NH-48 and NH-44 near X") == []
    assert nh.from_name("Dharuhera- Bhiwadi link road (NH-919) to 4L with Service Road, starting from km 67.820 of NH-48") == [
        {"nh": "919", "old": False}]
    assert nh.from_name("Birmitrapur - Brahmani Bypass end of NH-23") == []


def test_info_keeps_the_field_and_marks_what_the_name_adds():
    # Jalandhar–Amritsar: filed as NH-3, the name keeps the pre-2010 number
    assert nh.info("3", "Four Laning of Jalandhar-Amritsar of NH 1 from 407.1 to km 456.1") == {
        "numbers": ["3"], "from_name": [{"nh": "1", "old": True}]}
    # no field: the name's number is the only one, not called old
    assert nh.info(None, "Ambala Railway Station-Shahbad NH-1") == {"numbers": [], "from_name": [{"nh": "1", "old": False}]}
    # NHIDCL's nhno_old ("1D") is an old number of the same record
    assert nh.info("1", "Zojila Tunnel Construction", "NH 1D") == {"numbers": ["1"], "from_name": [{"nh": "1D", "old": True}]}
    assert nh.info("NH-1", "4L of existing Wayul – Ganderbal – Pandach (Soura) section of old NH-1")["from_name"] == []
