"""LLM step with a mocked Anthropic client (no network)."""

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from infra_tracker import db, llm


def _resp(payload, stop="end_turn", inp=100, out=20):
    return SimpleNamespace(stop_reason=stop, stop_details=None,
                           content=[SimpleNamespace(type="thinking", thinking=""),
                                    SimpleNamespace(type="text", text=json.dumps(payload))],
                           usage=SimpleNamespace(input_tokens=inp, output_tokens=out))


class FakeMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **kw):
        self.calls.append(kw)
        return self.responses.pop(0)


class FakeClient:
    def __init__(self, responses):
        self.messages = FakeMessages(responses)
        self.beta = SimpleNamespace(messages=self.messages)


def test_call_parses_caches_and_tallies(engine):
    fc = FakeClient([_resp({"relevant": True, "reason": "about the road"})])
    l = llm.LLM(fc, engine=engine, max_calls=5, log=lambda *_: None)
    a = l.call("news_triage", "claude-haiku-5-5", "sys", "user", llm.TRIAGE_SCHEMA, 2048)
    b = l.call("news_triage", "claude-haiku-5-5", "sys", "user", llm.TRIAGE_SCHEMA, 2048)
    assert a == b == {"relevant": True, "reason": "about the road"}
    assert len(fc.messages.calls) == 1 and l.tally.cache_hits == 1
    kw = fc.messages.calls[0]
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert kw["output_config"]["effort"] == "low"
    assert "thinking" not in kw  # adaptive default; disabled is rejected on Sonnet 5.5
    assert "fallbacks" not in kw  # Haiku has no server-side fallback
    assert l.tally.cost() == pytest.approx(100 / 1e6 * 0.10 + 20 / 1e6 * 0.50)


def test_sonnet_uses_fallbacks_and_retries_truncation(engine):
    fc = FakeClient([_resp({}, stop="max_tokens"), _resp({"is_about_project": True, "confidence": 0.9, "reason": "r"})])
    l = llm.LLM(fc, engine=engine, max_calls=5, log=lambda *_: None)
    out = l.call("link_decision", "claude-sonnet-5-5", "s", "u", llm.LINK_SCHEMA, 4096)
    assert out["is_about_project"] is True
    assert fc.messages.calls[0]["fallbacks"] == "default"
    assert fc.messages.calls[1]["max_tokens"] == 8192  # doubled after truncation
    assert l.tally.retries == 1 and l.tally.total_calls == 2


def test_refusal_and_cap(engine):
    fc = FakeClient([_resp({}, stop="refusal")])
    l = llm.LLM(fc, engine=engine, max_calls=1, log=lambda *_: None)
    assert l.call("x", "claude-sonnet-5-5", "s", "u1", llm.LINK_SCHEMA, 100) is None
    assert l.tally.refusals == 1
    assert l.call("x", "claude-sonnet-5-5", "s", "u2", llm.LINK_SCHEMA, 100) is None  # cap reached, no API call
    assert len(fc.messages.calls) == 1


def test_no_key_raises(monkeypatch, tmp_path):
    monkeypatch.setenv("TRACKER_LLM_BACKEND", "api")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(llm, "KEY_FILE", tmp_path / "missing.env")
    with pytest.raises(llm.LLMUnavailable):
        llm.LLM.from_env()


def test_key_file_parsing(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    f = tmp_path / "anthropic.env"
    f.write_text("# comment\nexport ANTHROPIC_API_KEY='sk-test-123'\n")
    monkeypatch.setattr(llm, "KEY_FILE", f)
    assert llm.load_api_key() == "sk-test-123"


def test_review_queue_and_extraction(engine, project):
    with engine.begin() as conn:
        conn.execute(db.documents.insert().values(
            id="d1", source="news", kind="news", url="https://example.org/n1", title="Jagtial road news",
            published_at="2026-03-03", body="Trees were felled between Jagtial and Karimnagar for the NH-563 four-laning.",
            meta="{}", content_hash="h", first_seen_at="x", last_seen_at="x"))
        conn.execute(db.links.insert().values(id="p#document#d1", project_id=project.slug, item_type="document",
                                              item_id="d1", score=0.45, reasons="[]", status="review", linked_by="rule"))
    fc = FakeClient([
        _resp({"relevant": True, "reason": "tree felling for the project"}),
        _resp({"about_project": True, "events": [
            {"stage": "land_clearances", "event_date": "2026-03-03", "date_kind": "reported",
             "title": "Trees felled for four-laning", "evidence_quote": "Trees were felled between Jagtial and Karimnagar",
             "confidence": 0.8},
            {"stage": "construction", "event_date": "", "date_kind": "reported", "title": "Made-up event",
             "evidence_quote": "not in the text", "confidence": 0.8}]}),
    ])
    l = llm.LLM(fc, engine=engine, max_calls=10, log=lambda *_: None)
    assert l.decide_review_queue(engine, [project], log=lambda *_: None) == 1
    with engine.connect() as conn:
        link = conn.execute(select(db.links)).first()
    assert link.status == "accepted" and link.linked_by == "llm"
    assert fc.messages.calls[0]["model"] == "claude-haiku-5-5"
    assert l.extract_accepted(engine, [project], log=lambda *_: None) == 2
    with engine.connect() as conn:
        evs = {e.title: e for e in conn.execute(select(db.events)).fetchall()}
    assert evs["Trees felled for four-laning"].confidence == 0.8
    assert evs["Made-up event"].confidence == 0.4  # unverified quote is down-weighted
    assert json.loads(evs["Made-up event"].data)["quote_verified"] is False


def test_llm_cost_extraction_normalises_units(engine, project):
    with engine.begin() as conn:
        conn.execute(db.documents.insert().values(
            id="d2", source="pib", kind="press_release", url="https://example.org/p", title="Cabinet approves",
            published_at="2026-06-03", body="Total Capital Cost of Jagtial-Karimnagar is Rs. 2394.68 crore.",
            meta="{}", content_hash="h", first_seen_at="x", last_seen_at="x"))
        conn.execute(db.links.insert().values(id="p#document#d2", project_id=project.slug, item_type="document",
                                              item_id="d2", score=0.9, reasons="[]", status="accepted", linked_by="rule"))
    fc = FakeClient([_resp({"about_project": True, "events": [], "costs": [
        {"cost_kind": "sanctioned", "basis": "total_project_cost", "amount": 2394.68, "unit": "crore",
         "as_of": "2026-06-03", "incl_gst": "not_stated", "scope": "this_project", "scope_km": 58.866,
         "quote": "Total Capital Cost of Jagtial-Karimnagar is Rs. 2394.68 crore", "confidence": 0.9},
        {"cost_kind": "sanctioned", "basis": "unknown", "amount": 1, "unit": "crore", "as_of": "", "incl_gst": "no",
         "scope": "other_project", "scope_km": 0, "quote": "x", "confidence": 0.9}]})])
    l = llm.LLM(fc, engine=engine, max_calls=5, log=lambda *_: None)
    l.extract_accepted(engine, [project], log=lambda *_: None)
    with engine.connect() as conn:
        rows = conn.execute(select(db.costs)).fetchall()
    assert len(rows) == 1
    r = rows[0]
    assert r.amount_inr == 23_946_800_000 and r.extractor == "llm" and r.project_id == project.slug
    assert json.loads(r.data)["quote_verified"] is True and r.confidence == 0.9
    sent = fc.messages.calls[0]["output_config"]["format"]["schema"]
    assert "costs" in sent["required"]


def test_cache_keeps_no_titled_person_name(engine):
    """A response naming a person with a title is cached and returned with the name removed; a place stays."""
    payload = {"events": [{"quote": "chaired by the Prime Minister Shri Narendra Modi, today has approved the road"},
                          {"quote": "Shri Mata Vaishno Devi Katra station and Dr. Ambedkar Nagar"}]}
    fc = FakeClient([_resp(payload)])
    l = llm.LLM(fc, engine=engine, max_calls=5, log=lambda *_: None)
    a = l.call("enrich_events", "claude-sonnet-5-5", "sys", "user", {}, 2048)
    assert a["events"][0]["quote"] == "chaired by the Prime Minister [name removed], today has approved the road"
    assert a["events"][1]["quote"] == payload["events"][1]["quote"]
    with engine.connect() as conn:
        stored = conn.execute(select(db.llm_cache.c.response)).scalar()
    assert "Narendra" not in stored and "Modi" not in stored
    # a row written before the rule (a name still in it) comes back without it too
    with engine.begin() as conn:
        conn.execute(db.llm_cache.update().values(response=json.dumps(payload)))
    b = l.call("enrich_events", "claude-sonnet-5-5", "sys", "user", {}, 2048)
    assert b == a and len(fc.messages.calls) == 1
