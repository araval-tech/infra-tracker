"""Contract 2.19: structured params. Every exported plain field re-renders from key + params + args to exactly its
English `text`; rendering in another locale never raises and leaves no {placeholder}; specs of dates, durations,
lists and nested messages; strings.<lang>.json for every locale file."""

import copy
import json
import pickle
import re
from datetime import date, timedelta

from infra_tracker import plain

PH = re.compile(r"\{[a-z_]+\}")


# ---------------------------------------------------------------------------
# the invariant, over any exported object
# ---------------------------------------------------------------------------

def check_tree(obj, where="$") -> dict:
    """Walk one exported object: every field ({key | tkey, params, text}) and every `<name>_i18n` sibling must
    render to its English text; rendering in Hindi must not raise nor leave a placeholder. Returns counts."""
    n = {"fields": 0, "with_args": 0, "siblings": 0}

    def hi_ok(x, path):
        out = plain.render(x, "hi")  # must not raise
        assert not PH.search(out) or PH.search(x.get("text") or ""), f"{path}: placeholder left in hi: {out!r}"

    def walk(o, path):
        if isinstance(o, dict):
            if plain.is_field(o):
                n["fields"] += 1
                n["with_args"] += bool(o.get("args"))
                assert plain.render(o) == o["text"], f"{path}: {plain.render(o)!r} != {o['text']!r}"
                hi_ok(o, path)
            for k, v in o.items():
                if k.endswith("_i18n"):
                    base = o.get(k[:-5])
                    for s, b in zip(v if isinstance(v, list) else [v], base if isinstance(base, list) else [base]):
                        if s is None:
                            continue
                        n["siblings"] += 1
                        assert s["text"] == b, f"{path}.{k}: sibling text {s['text']!r} != {b!r}"
                        assert plain.render(s) == s["text"], f"{path}.{k}: {plain.render(s)!r} != {s['text']!r}"
                        hi_ok(s, f"{path}.{k}")
                elif isinstance(v, (dict, list)):
                    walk(v, f"{path}.{k}")
        elif isinstance(o, list):
            for i, x in enumerate(o):
                walk(x, f"{path}[{i}]")

    walk(obj, where)
    return n


def check_dir(out) -> dict:
    total = {"fields": 0, "with_args": 0, "siblings": 0, "files": 0}
    for p in sorted(out.rglob("*.json")) + sorted(out.rglob("*.geojson")):
        if p.name.startswith("strings."):
            continue
        c = check_tree(json.loads(p.read_text(encoding="utf-8")), str(p.relative_to(out)))
        for k, v in c.items():
            total[k] += v
        total["files"] += 1
    return total


# ---------------------------------------------------------------------------
# helpers and specs
# ---------------------------------------------------------------------------

def test_fmt_date_matches_strftime_and_carries_a_spec():
    d0 = date(2019, 1, 1)
    for i in range(0, 4000, 11):
        d = d0 + timedelta(days=i)
        assert plain.fmt_date(d.isoformat()) == d.strftime("%d-%b-%Y")
        assert plain.fmt_date(d.isoformat()[:7]) == d.strftime("%b-%Y")
    m = plain.fmt_date("2026-01-30T10:15")
    assert m == "30-Jan-2026" and m.spec == {"t": "date", "v": "2026-01-30", "p": "day"}
    assert plain.fmt_date("2027-03").spec == {"t": "date", "v": "2027-03", "p": "month"}
    assert plain.render({"t": "date", "v": "2028", "p": "year"}) == "2028"
    assert plain.fmt_date(None) is None and plain.fmt_date("soon") is None


def test_durations_lists_and_messages():
    h = plain.human_days(465)
    assert h == "1 year and 3 months" and h.spec == {"t": "days", "n": 465}
    d = plain.human_delta(-45)
    assert d == "1 month earlier" and d.spec == {"t": "delta", "n": -45}
    assert plain.human_delta(0) == "same day" and plain.human_delta(0).spec == {"t": "delta", "n": 0}
    j = plain.join_list(["Bihar", plain.t("status.completed"), ""])
    assert j == "Bihar and Done" and j.spec == {"t": "list", "items": ["Bihar", {"t": "msg", "key": "status.completed",
                                                                               "params": {}}]}
    by = plain.t("late.by_human", human=h, days=465)
    assert by.spec == {"t": "msg", "key": "late.by_human", "params": {"human": h, "days": 465},
                       "args": {"human": {"t": "days", "n": 465}}}
    p = plain.plural("unit.month", 3, n=3)
    assert p == "3 months" and p.spec == {"t": "msg", "key": "unit.month", "params": {"n": 3}, "count": 3}
    for spec in (h.spec, d.spec, j.spec, by.spec, p.spec):
        assert plain.render(spec) == plain.render(json.loads(json.dumps(spec)))  # JSON round trip


def test_item_args_and_plural_count():
    f = plain.item("late.full", late_by=plain.t("late.by_human", human=plain.human_days(40), days=40),
                   caveat=plain.t("late.caveat"))
    assert set(f) == {"key", "params", "text", "args"} and set(f["args"]) == {"late_by", "caveat"}
    assert plain.render(json.loads(json.dumps(f))) == f["text"]
    c = plain.plural_item("where.constituencies", 1, names=plain.join_list(["Adilabad (ST)"]))
    assert c["key"] == "where.constituencies.one" and c["count"] == 1
    assert plain.render({**c, "count": 2}) == "Lok Sabha constituencies: Adilabad (ST)"  # the reader re-selects
    assert plain.item("what.works", km="59") == {"key": "what.works", "params": {"km": "59"},
                                                  "text": plain.t("what.works", km="59")}  # no args without specs


def test_msg_is_a_str_and_survives_copies():
    m = plain.t("late.full", late_by=plain.plural("late.by_days", 5, days=5), caveat=plain.t("late.caveat"))
    assert isinstance(m, str) and json.dumps({"a": m}) == json.dumps({"a": str(m)})
    for c in (copy.deepcopy(m), pickle.loads(pickle.dumps(m))):
        assert c == m and c.spec == m.spec
    assert type(m + "!") is str and type(m.lower()) is str  # any str operation drops the spec


def test_render_in_other_locales_falls_back_per_string():
    f = plain.item("when.scheduled", date=plain.fmt_date("2026-01-30"))
    hi = plain.render(f, "hi")
    assert hi != f["text"] and not PH.search(hi) and "2026" in hi  # translated, month name from hi.json
    # a key the locale file lacks renders in English for that string only; its parts stay in the locale
    roll = plain.t("corridor.rollup.then", a=plain.t("corridor.rollup.first.completed", count=1, n=2),
                   b=plain.t("corridor.rollup.terminated", count=1))
    full = plain.strings("hi")
    lacking = {k: v for k, v in full.items() if k != "corridor.rollup.then"}
    plain.strings.cache_clear()
    real = plain.strings.__wrapped__
    try:
        plain.strings = lambda locale="en": lacking if locale == "hi" else real(locale)  # type: ignore[assignment]
        hi = plain.render(roll.spec, "hi")
        en_glue = plain.strings("en")["corridor.rollup.then"].replace("{a}", "").replace("{b}", "")
        assert en_glue.strip() and en_glue.strip() in hi and hi != roll and not PH.search(hi)
    finally:
        plain.strings = real if not hasattr(real, "cache_clear") else real  # restore below
        import importlib
        importlib.reload(plain)
    for loc in plain.locales():
        assert plain.render(plain.human_delta(640).spec, loc) and plain.plural_form(1, loc) == "one"
        assert plain.plural_form(0, loc) == "other" and plain.plural_form(2, loc) == "other"


def test_annotate_adds_args_count_siblings_and_text_i18n():
    late = plain.t("late.full", late_by=plain.plural("late.by_days", 3, days=3), caveat=plain.t("late.caveat"))
    obj = {"status": {"key": "under_construction", "label": plain.t("status.under_construction"), "late_text": late,
                      "notes": [plain.t("late.caveat"), "plain"]},
           "line": {"key": "late", "params": {}, "text": late},  # a field whose text is another key's sentence
           "hand": {"key": "unit.day.other", "params": {"n": 3}, "text": plain.plural("unit.day", 3, n=3)},
           "event": {"event_type": "progress_reported", "title": "Work done now 45%, was 30%"},
           # a title stored in an earlier wording (strings_legacy.en.json) comes back in today's words
           "old_event": {"event_type": "progress_reported", "title": "Work done went from 30% to 45%"}}
    out = plain.annotate(obj)
    assert out["status"]["label_i18n"] == {"key": "status.under_construction", "params": {}, "text": "Being built"}
    assert out["status"]["late_text_i18n"]["key"] == "late.full" and out["status"]["notes_i18n"][1] is None
    assert out["line"]["text_i18n"]["key"] == "late.full" and plain.render(out["line"]) == late
    assert out["hand"]["count"] == 3
    assert out["event"]["title_i18n"] == {"key": "hist.progress", "params": {"old": "30", "new": "45"},
                                          "text": "Work done now 45%, was 30%"}
    assert out["old_event"]["title_i18n"] == out["event"]["title_i18n"]
    assert out["old_event"]["title"] == "Work done now 45%, was 30%"
    assert plain.annotate(out) == out  # idempotent
    check_tree(json.loads(json.dumps(out)))


def test_stored_notes_and_titles_are_recovered_only_from_our_strings():
    m = plain.recover_note("NHIDCL monthly project status report (as on 2026-09-30)")
    assert m.spec == {"t": "msg", "key": "src.nhidcl_report_as_on", "params": {"date": "2026-09-30"}}
    t = plain.recover("Scheduled completion moved from 30-Jan-2026 to 31-Mar-2027 (1 year and 2 months later)")
    assert t.spec["key"] == "hist.scheduled_moved" and t.spec["args"]["old"] == {"t": "date", "v": "2026-01-30",
                                                                              "p": "day"}
    assert plain.recover("PIB: Bharatmala Pariyojana") is None  # a document's title is never matched
    assert plain.recover_note("Some agency's own words") is None


# ---------------------------------------------------------------------------
# the export: every field, every file
# ---------------------------------------------------------------------------

def test_citizen_export_every_field_renders_back(engine, tmp_path):
    from infra_tracker import citizen_export as cx
    from test_citizen_export import _seed_db
    _seed_db(engine)
    out = tmp_path / "data"
    cx.main(str(out), pmtiles="no", db_path=str(engine.url).replace("sqlite:///", ""), today=date(2026, 11, 7))
    n = check_dir(out)
    assert n["fields"] > 30 and n["with_args"] > 10 and n["siblings"] > 100, n
    card = json.loads((out / "projects" / "nhai-n-1-b-ts.json").read_text())
    st = card["status"]
    assert st["late_text_i18n"]["key"] == "late.full" and "late_by" in st["late_text_i18n"]["args"]
    stale = [l for l in card["plain"]["when"]["lines"] if l["key"] == "when.scheduled"][0]
    assert stale["args"]["date"] == {"t": "date", "v": "2026-01-30", "p": "day"}
    # every locale's strings file, in the same format as strings.en.json
    index = json.loads((out / "index.json").read_text())
    assert tuple(map(int, index["contract_version"].split("."))) >= (2, 19)  # 2.19 or later (2.20: nh/)
    assert set(index["files"]["strings_by_locale"]) == set(plain.locales()) >= {"en", "hi", "bn", "mr", "te", "ta", "gu"}
    for loc, rel in index["files"]["strings_by_locale"].items():
        assert json.loads((out / rel).read_text()) == json.loads(plain.STRINGS_FILE.with_name(f"{loc}.json").read_text())


def test_rail_export_every_field_renders_back(rail_engine):
    from infra_tracker.sources import rail_export, rail_registry
    from test_rail import CFG
    # geometry={}: no Overpass query from a test (the fields checked here do not depend on the line geometry)
    rail_registry.snapshot(rail_engine, CFG, today=date(2026, 4, 1), run_id="t1", geometry={})
    files = rail_export.build_files(rail_engine, date(2029, 1, 1), "2.19")
    files.pop("_index_entry")
    n = {"fields": 0}
    for rel, obj in files.items():
        if isinstance(obj, (dict, list)):
            n["fields"] += check_tree(json.loads(json.dumps(plain.annotate(obj))), rel)["fields"]
    assert n["fields"] >= 20


def test_change_feed_every_entry_renders_back():
    from infra_tracker import changes_export as C
    from test_changes_export import TODAY, export
    b = C.build_files(export(), TODAY, ledger=None, site_url="https://site.example")
    entries = json.loads(b["files"]["changes/recent.json"])["entries"]
    assert entries and check_tree(entries)["fields"] == len(entries)
    assert any(e.get("args") for e in entries)


def test_state_highway_cards_render_back(sh_engine):
    from infra_tracker.sources import sh_common as hc, sh_export as se, sh_registry as sr
    from test_state_highways import CFG, _seed
    _seed(sh_engine)
    sr.snapshot(sh_engine, hc.SH, CFG, today=date(2026, 11, 26), run_id="s1", geometry={}, log=lambda *_: None)
    lf = se.build_layer(sh_engine, hc.SH, date(2026, 11, 27), "2.19")
    n = 0
    for rel, obj in lf.items():
        if not rel.startswith("_") and isinstance(obj, (dict, list)):
            n += check_tree(json.loads(json.dumps(plain.annotate(obj))), rel)["fields"]
    assert n > 10


from test_rail import rail_engine  # noqa: E402,F401 - fixtures shared with those modules
from test_state_highways import sh_engine  # noqa: E402,F401
