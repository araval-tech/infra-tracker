"""The Metro Rail Guy (sources/tmrg.py): headline + dated-sentence facts, quotes <= 15 words, names cut from
quotes, the specialist tier's confidence and the staleness guard. Post texts are short paraphrases in the site's
headline style, not copies of its posts."""

from infra_tracker.sources import tmrg as T


def _post(title, text, published="2021-03-08T10:00:00", kind="post"):
    return {"id": "post:1", "kind": kind, "title": title, "text": text, "published": published,
            "modified": published, "url": "https://themetrorailguy.com/2021/03/08/x/"}


def test_staleness_guard():
    # status / progress never set a current field, however new
    assert not T.can_set_current("status", "2026-11-01", "2020-01-01")
    assert not T.can_set_current("progress", "2026-11-01", None)
    # anything else: only when newer than the project's latest official update
    assert T.can_set_current("opened", "2024-02-10", "2023-12-31")
    assert not T.can_set_current("opened", "2023-06-01", "2026-11-25")  # an old post vs today's official record
    assert not T.can_set_current("award", "2023-06-01", None)  # no official date known: no
    cfg = T.load_config()
    assert cfg["tier"]["name"] == "specialist" and cfg["tier"]["confidence"] == 0.8
    # a stale fact of a type that moves the status chip is capped below the story gate; history types are not
    assert T.published_confidence("opened", 0.8, False, cfg) == cfg["tier"]["stale_cap"] < 0.8
    assert T.published_confidence("award", 0.8, False, cfg) < 0.8
    assert T.published_confidence("tender_invited", 0.8, False, cfg) == 0.8
    assert T.published_confidence("opened", 0.8, True, cfg) == 0.8


def test_headline_wins_is_lowest_bidder_unless_awarded():
    p = _post("GHV Wins Delhi – Mumbai Expressway’s Packages 27 & 28",
              "GHV India on Friday emerged as the lowest bidder for Packages 27 and 28 with a bid of Rs. 1,200 crore.")
    f = T.extract_post(p)[0]
    assert (f["event_type"], f["contractor"], f["event_date"], f["date_basis"]) == ("bid_l1", "GHV", "2021-03-08", "post_date")
    assert f["title_says"] and f["value_cr"] == 1200.0 and f["package"] == "27"
    p2 = _post("L&T Awarded Chennai Metro Line-4’s Underground Contract", "CMRL issued the Letter of Acceptance to L&T.")
    assert T.extract_post(p2)[0]["event_type"] == "award" and T.extract_post(p2)[0]["contractor"] == "L&T"
    p3 = _post("5 Bidders for Kanpur Metro Line-2’s Depot Contract", "Technical bids were opened today.")
    f3 = T.extract_post(p3)[0]
    assert f3["event_type"] == "bids_received" and f3["bidders"] == 5


def test_body_facts_need_their_own_date_and_skip_background():
    text = ("NHAI had invited tenders for its construction in July 2022 with an estimate of Rs. 900 crore.\n"
            "The contractor will complete the work by 2027.\n"
            "Prior to this, GHV had won Package 20 in January 2021.\n"
            "Trial runs began on the section last week.")
    fs = T.extract_post(_post("J Kumar Wins Chennai Port – Maduravoyal Expressway’s Package 3", text))
    body = [f for f in fs if not f["from_title"]]
    assert [(f["event_type"], f["event_date"], f["date_basis"]) for f in body] == [("tender_invited", "2022-07", "stated")]


def test_quotes_short_verbatim_and_without_names():
    s = ("Shri Narendra Modi inaugurated the 12 km elevated section between the two depots of the line on "
         "28 December 2023 in the presence of officials.")
    fs = T.extract_post(_post("Section Opening Update", s))
    f = [x for x in fs if x["event_type"] == "inauguration"][0]
    assert len(f["quote"].split()) <= 15 and "Narendra" not in f["quote"] and "[name]" in f["quote"]
    assert T._verbatim(f["quote"], f["sentence"])
    assert f["event_date"] == "2023-12-28" and f["date_basis"] == "stated"
    assert T.redact_people("Chief Minister Eknath Shinde flagged off") == "Chief Minister [name] flagged off"
