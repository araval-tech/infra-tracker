"""Plain-language project facts for citizens, from deterministic templates (no LLM).

Every sentence comes from the string dictionary (`strings/en.json`), looked up by key and filled with named
parameters, so the site can be translated later without touching this logic. Each plain field is returned as
{"key", "params", "text"}: the key and params let a client re-render it in another language; `text` is English.

Structured params (contract 2.19): the language-dependent helpers (t, plural, fmt_date, human_days, human_delta,
join_list) return a `Msg`, a str that also carries a `spec` saying how it was made ({"t": "date" | "days" | "delta" |
"list" | "msg", ...}). A plain field gains `args` {param: spec} for the params that carry one (and `count` when its
key was chosen by plural), so a reader can rebuild every word in its own language: `render(field, locale)`. English
`render` reproduces `text` exactly (tests check every exported field). `annotate` is the export's last pass: it adds
`args` / `count` to fields built by hand and a sibling `<name>_i18n` beside every other exported string that carries
a spec.

Status: NHAI's `current_st` is mapped to one of STATUS_KEYS (the raw value is always kept alongside). Under
construction projects get an on-time/late flag against the scheduled completion date in NHAI's data, with the
caveat that extensions may have been granted. Data-quality flags (e.g. "under construction" at 99% work done)
are shown as "<agency>'s data may be out of date", never hidden.
"""

from __future__ import annotations

import json
import re
from calendar import monthrange
from datetime import date
from functools import lru_cache
from pathlib import Path

from .dates import to_date

STRINGS_DIR = Path(__file__).parent / "strings"
STRINGS_FILE = STRINGS_DIR / "en.json"
# earlier English wordings of changed keys ({key: [old, ...]}); outside STRINGS_DIR, so it is never a locale
LEGACY_FILE = Path(__file__).parent / "strings_legacy.en.json"
DEFAULT_LOCALE = "en"

STATUS_KEYS = ("approved_not_awarded", "awarded_not_started", "under_construction", "open_to_traffic", "completed",
               "terminated", "not_published")

# NHAI current_st -> plain status key (compared case-insensitively, whitespace-normalised)
NHAI_STATUS = {
    "balance for award": "approved_not_awarded",
    "awarded, not appointed": "awarded_not_started",
    "under construction (ad issued)": "under_construction",
    "pcc issued, cc pending": "open_to_traffic",
    "cc issued & o&m by construction agency": "completed",
    "completed & agency demobilised (civil/o&m)": "completed",
    "under o&m through omt/tot/o&m agency at site": "completed",
    "o&m on project no more required": "completed",
    "terminated": "terminated",
}

MODE_KEYS = ("epc", "ham", "bot_toll", "bot_annuity", "bot", "dbfot", "omt", "tot", "item_rate", "tbd", "unknown")
_MODE_RAW = {"epc": "epc", "ham": "ham", "bot toll": "bot_toll", "bot (toll)": "bot_toll", "bot annuity": "bot_annuity",
             "bot (annuity)": "bot_annuity", "omt": "omt", "tot": "tot", "item rate": "item_rate", "tbd": "tbd",
             "bot": "bot", "dbfot": "dbfot"}

# a record not updated for this long gets the "stale record" flag (MoRTH / NHIDCL carry an update date)
STALE_AFTER_DAYS = 730
# cost per km below this (₹ crore) for a construction length >= MIN_KM_FOR_UNIT_CHECK suggests a unit problem
MIN_PLAUSIBLE_CR_PER_KM = 0.2
MIN_KM_FOR_UNIT_CHECK = 5.0


# ---------------------------------------------------------------------------
# strings
# ---------------------------------------------------------------------------

def locales() -> list[str]:
    """Every locale that has a strings file (strings/<locale>.json), English first."""
    return [DEFAULT_LOCALE] + sorted(p.stem for p in STRINGS_DIR.glob("*.json") if p.stem != DEFAULT_LOCALE)


@lru_cache(maxsize=16)
def strings(locale: str = "en") -> dict[str, str]:
    path = STRINGS_FILE if locale == "en" else STRINGS_FILE.with_name(f"{locale}.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


class Msg(str):
    """A finished string that remembers how it was made. `spec` (JSON-able) is one of
        {"t": "date", "v": "2026-01-30", "p": "day" | "month" | "year"}        fmt_date
        {"t": "days", "n": 465}                                               human_days
        {"t": "delta", "n": -45}                                              human_delta (signed)
        {"t": "list", "items": [str | spec, ...]}                             join_list
        {"t": "msg", "key", "params", "args"?, "count"?}                      t() / plural() (base key + count)
    It behaves exactly like the str it is (json writes it as a string); any str operation on it (concatenation,
    .lower(), f-strings, str.format) returns a plain str, which carries no spec."""

    def __new__(cls, text: str = "", spec: dict | None = None):
        obj = super().__new__(cls, text)
        obj.spec = spec
        return obj


def spec_of(v) -> dict | None:
    return v.spec if isinstance(v, Msg) else None


def _args(params: dict) -> dict:
    """{param: spec} for the params that carry one."""
    return {k: v.spec for k, v in params.items() if isinstance(v, Msg) and v.spec is not None}


def _template(key: str, locale: str) -> str:
    """The locale's string for `key`; English when the locale file lacks it. A key missing in English raises."""
    if locale != DEFAULT_LOCALE:
        s = strings(locale).get(key)
        if s is not None:
            return s
    return strings()[key]


def _fill(key: str, locale: str, params: dict) -> str:
    s = _template(key, locale)
    if not params:
        return s
    try:
        return s.format(**params)
    except (KeyError, IndexError, ValueError, AttributeError):
        if locale == DEFAULT_LOCALE:
            raise
        return strings()[key].format(**params)  # a translation that does not fit its params: English for this one


def _msg_spec(key: str, params: dict, count=None) -> dict:
    spec = {"t": "msg", "key": key, "params": dict(params)}
    a = _args(params)
    if a:
        spec["args"] = a
    if count is not None:
        spec["count"] = count
    return spec


def plural_form(count, locale: str = DEFAULT_LOCALE) -> str:
    """'one' iff count == 1, else 'other': the rule for every locale this site ships (en, hi, bn, mr, te, ta, gu;
    the site uses the same rule, not Intl.PluralRules, which gives 'one' for 0 in hi / bn / gu)."""
    return "one" if count == 1 else "other"


def t(key: str, /, *, locale: str = DEFAULT_LOCALE, **params) -> Msg:
    """The string for `key` (English by default), filled with `params`. A key missing in English raises KeyError
    (tests check coverage); another locale falls back to English for a key it lacks."""
    return Msg(_fill(key, locale, params), _msg_spec(key, params))


def plural(key: str, count: int | float, /, *, locale: str = DEFAULT_LOCALE, **params) -> Msg:
    """`key.one` / `key.other` by `count`. The spec names the BASE key and the count, so a reader re-selects."""
    return Msg(_fill(f"{key}.{plural_form(count, locale)}", locale, params), _msg_spec(key, params, count))


def _field(key: str, params: dict, text: str, count=None) -> dict:
    out = {"key": key, "params": params, "text": text}
    a = _args(params)
    if a:
        out["args"] = a
    if count is not None:
        out["count"] = count
    return out


def item(key: str, /, **params) -> dict:
    """A translatable plain field: {key, params, text}, plus `args` {param: spec} for params that carry a spec."""
    return _field(key, params, t(key, **params))


def plural_item(key: str, count: int | float, /, **params) -> dict:
    """A plain field whose key is chosen by plural(): {key: "<key>.one" | "<key>.other", params, text, count}."""
    return _field(f"{key}.{plural_form(count)}", params, plural(key, count, **params), count)


def as_field(v) -> dict | None:
    """The `<name>_i18n` sibling for a string that carries a spec: a field {key, params, args?, count?, text} for a
    message, else the spec itself with `text` ({"t": "date", "v", "p", "text"} ...). None for a plain string."""
    sp = spec_of(v)
    if not sp:
        return None
    if sp.get("t") != "msg":
        return {**sp, "text": str(v)}
    count = sp.get("count")
    out = {"key": sp["key"] if count is None else f"{sp['key']}.{plural_form(count)}", "params": sp["params"]}
    if sp.get("args"):
        out["args"] = sp["args"]
    if count is not None:
        out["count"] = count
    out["text"] = str(v)
    return out


def join_list(items: list[str], locale: str = DEFAULT_LOCALE) -> Msg:
    items = [i for i in items if i]
    if len(items) <= 1:
        text = items[0] if items else ""
    else:
        text = t("list.sep", locale=locale).join(items[:-1]) + f" {t('list.and', locale=locale)} " + items[-1]
    return Msg(str(text), {"t": "list", "items": [spec_of(i) or str(i) for i in items]})


# ---------------------------------------------------------------------------
# formatting
# ---------------------------------------------------------------------------

def indian_group(n: float, decimals: int = 2) -> str:
    """1234567.891 -> '12,34,567.89' (Indian digit grouping)."""
    neg = n < 0
    s = f"{abs(n):.{decimals}f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return ("-" if neg else "") + whole + (f".{frac}" if frac else "")


def fmt_cr(cr: float | None) -> str | None:
    return None if cr is None else indian_group(cr, 2)


def fmt_km(km: float | None) -> str | None:
    if km is None:
        return None
    if km >= 10:
        return f"{km:.0f}"
    return f"{km:.1f}".rstrip("0").rstrip(".") or "0"


def fmt_pct(p: float | None) -> str | None:
    if p is None:
        return None
    return f"{p:.2f}".rstrip("0").rstrip(".")


def _date_text(y: int, m: int, d: int, p: str, locale: str) -> str:
    if p == "year":
        return _fill("date.year", locale, {"y": y})
    mon = _fill(f"month.{m}", locale, {})
    if p == "month":
        return _fill("date.month", locale, {"mon": mon, "y": y})
    return _fill("date.day", locale, {"d": f"{d:02d}", "mon": mon, "y": y})


def fmt_date(iso: str | None, locale: str = DEFAULT_LOCALE) -> Msg | None:
    """'2026-01-30' -> '30-Jan-2026' (DD-MMM-YYYY, as Indian readers expect); month-only '2027-03' -> 'Mar-2027'.
    Month names and the order come from the strings file (month.1 .. month.12, date.day, date.month)."""
    d = to_date(iso)
    if d is None:
        return None
    p = "month" if d.precision == "month" else "day"
    return Msg(_date_text(d.year, d.month, d.day, p, locale), {"t": "date", "v": d.iso() if p == "month" else d.isoformat(),
                                                             "p": p})


def human_days(days: int, locale: str = DEFAULT_LOCALE) -> Msg:
    """465 -> '1 year and 3 months'; 40 -> '1 month'; 12 -> '12 days'."""
    years, rem = divmod(days, 365)
    months = rem // 30
    parts = []
    if years:
        parts.append(plural("unit.year", years, locale=locale, n=years))
    if months:
        parts.append(plural("unit.month", months, locale=locale, n=months))
    if not parts:
        text = plural("unit.day", days, locale=locale, n=days)
    else:
        text = t("human.join", locale=locale, a=parts[0], b=parts[1]) if len(parts) == 2 else parts[0]
    return Msg(str(text), {"t": "days", "n": days})


def human_delta(days: int, locale: str = DEFAULT_LOCALE) -> Msg:
    """How far a date moved, in plain words: 640 -> '1 year and 9 months later'; -45 -> '1 month earlier'."""
    if not days:
        text = t("delta.same", locale=locale)
    else:
        text = t("delta.later" if days > 0 else "delta.earlier", locale=locale, human=human_days(abs(days), locale))
    return Msg(str(text), {"t": "delta", "n": days})


# ---------------------------------------------------------------------------
# rendering from structure (contract 2.19)
# ---------------------------------------------------------------------------

def render(obj, locale: str = DEFAULT_LOCALE) -> str:
    """Rebuild a sentence from its structure, in `locale`: an exported field ({key | tkey, params, args?, count?,
    text}), a `<name>_i18n` sibling, one spec (a value of `args`), or a Msg. In English it reproduces the field's
    `text` exactly (the export's invariant); another locale uses strings/<locale>.json and falls back to English for
    each string that file lacks. A plain string renders as itself (data: names, titles)."""
    if isinstance(obj, Msg) and obj.spec is not None:
        return render(obj.spec, locale)
    if isinstance(obj, str):
        return str(obj)
    if not isinstance(obj, dict):
        return "" if obj is None else str(obj)
    kind = obj.get("t")
    if kind is None and isinstance(obj.get("text_i18n"), dict):
        return render(obj["text_i18n"], locale)  # a field whose text is not its own key's sentence (annotate)
    if kind == "date":
        y, m, d = ([int(x) for x in str(obj["v"])[:10].split("-")] + [1, 1])[:3]
        return _date_text(y, m, d, obj.get("p") or "day", locale)
    if kind == "days":
        return str(human_days(obj["n"], locale))
    if kind == "delta":
        return str(human_delta(obj["n"], locale))
    if kind == "list":
        return str(join_list([render(i, locale) for i in obj.get("items") or []], locale))
    key = obj["key"] if kind == "msg" else (obj.get("tkey") or obj["key"])
    params = dict(obj.get("params") or {})
    for k, a in (obj.get("args") or {}).items():
        params[k] = render(a, locale)
    count = obj.get("count")
    if count is not None and (kind == "msg" or key.endswith((".one", ".other"))):
        base = key if kind == "msg" else key.rsplit(".", 1)[0]
        return _fill(f"{base}.{plural_form(count, locale)}", locale, params)
    return _fill(key, locale, params)


# ---------------------------------------------------------------------------
# stored sentences: key + params recovered from today's strings (event titles written at ingest)
# ---------------------------------------------------------------------------

# event titles the backend writes into the store from these string families (registry snapshots, rail / metro /
# state-road ingest); a title from a document (PIB, news, Parliament) is never matched against them
STORED_TITLE_FAMILIES = ("hist.", "rail.ev.", "rail.hist.", "sh.ev.", "sh.hist.", "metro.ev.", "metro.hist.",
                         "sx.ev.", "sx.hist.")
STORED_TITLE_EVENTS = re.compile(r"^(?:registry_|rail_|sh_|metro_|sx_|scheduled_|progress_|financial_|cost_)")
_MON_NUM = {}


@lru_cache(maxsize=1)
def legacy_strings() -> dict[str, list[str]]:
    """Earlier English wordings of keys whose text changed: {key: [old template, ...]} (LEGACY_FILE). A sentence
    stored at ingest keeps the wording of its day; recover() / recover_note() read it with these templates and
    return today's sentence for the same key and params."""
    try:
        data = json.loads(LEGACY_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return {k: [v] if isinstance(v, str) else list(v) for k, v in data.items() if not k.startswith("_")}


def _legacy_items() -> list[tuple[str, str]]:
    return [(k, v) for k, olds in legacy_strings().items() if k in strings() for v in olds]


@lru_cache(maxsize=64)
def _patterns(prefixes: tuple[str, ...], legacy: bool = False) -> tuple:
    """(literal length, key, regex) for today's templates in `prefixes`; with legacy=True, for their earlier
    wordings instead (LEGACY_FILE)."""
    out = []
    for k, v in (_legacy_items() if legacy else strings().items()):
        if not k.startswith(prefixes):
            continue
        names = re.findall(r"\{(\w+)\}", v)
        if len(set(names)) != len(names) or re.search(r"\{[^}]*[^\w}][^}]*\}", v):
            continue
        lit = re.sub(r"\{\w+\}", "", v)
        if not re.search(r"[A-Za-z]{3}", lit):
            continue  # "{event}: {section}" would match any "PIB: <title>"
        rx = "".join(f"(?P<{p[1:-1]}>.+?)" if re.fullmatch(r"\{\w+\}", p) else re.escape(p)
                     for p in re.split(r"(\{\w+\})", v) if p)
        out.append((len(lit), k, re.compile(rx + r"\Z", re.S)))
    out.sort(key=lambda x: (-x[0], x[1]))
    return tuple(out)


@lru_cache(maxsize=2)
def _label_keys(legacy: bool = False) -> dict[str, str]:
    """English label -> its key, for strings without placeholders (the first key in file order wins); with
    legacy=True, earlier wordings of labels (LEGACY_FILE) that are no key's label today."""
    out = {}
    today = {} if not legacy else _label_keys()
    for k, v in (_legacy_items() if legacy else strings().items()):
        if "{" not in v and v not in out and v not in today and not k.startswith(("month.", "list.")):
            out[v] = k
    return out


def _lift(v: str, legacy: bool = False):
    """A recovered param as the Msg that made it: a date (DD-MMM-YYYY / MMM-YYYY) or a label from the strings file
    (with legacy=True also a label in an earlier wording, which comes back in today's words)."""
    if not _MON_NUM:
        _MON_NUM.update({strings()[f"month.{i}"]: i for i in range(1, 13)})
    m = re.fullmatch(r"(?:(\d{2})-)?([A-Z][a-z]{2})-(\d{4})", v)
    if m and m.group(2) in _MON_NUM:
        iso = f"{m.group(3)}-{_MON_NUM[m.group(2)]:02d}" + (f"-{m.group(1)}" if m.group(1) else "")
        d = fmt_date(iso)
        if d == v:
            return d
    k = _label_keys().get(v) or (_label_keys(True).get(v) if legacy else None)
    if k:
        return t(k)
    # a source label inside a title: "Completed ({agency} website)"
    return _recover(v, _SOURCE_FAMILIES, legacy) or v


_SOURCE_FAMILIES = ("sh.source.", "rail.source.", "enrich.source.", "ms.src.", "src.")


@lru_cache(maxsize=20000)
def _recover(text: str, prefixes: tuple[str, ...], legacy: bool = False):
    """Today's template that reproduces `text` exactly; with legacy=True, failing that, an earlier wording of a
    key (LEGACY_FILE) that reproduces it, returned as today's sentence for that key and the same params."""
    for _, k, rx in _patterns(prefixes):
        m = rx.match(text)
        if not m:
            continue
        out = t(k, **{n: _lift(v) for n, v in m.groupdict().items()})
        if out == text:
            return out
    if not legacy:
        return None
    for _, k, rx in _patterns(prefixes, True):
        m = rx.match(text)
        if m:
            return t(k, **{n: _lift(v, True) for n, v in m.groupdict().items()})
    return None


# notes, labels and credits the backend stores at ingest (geometry notes, cost scope notes, source labels, cost
# labels): recovered on these fields only, from the whole file for an exact label, else from these template families
STORED_NOTE_FIELDS = frozenset(("note", "attribution", "scope_note", "source_label", "label", "basis", "value_note",
                                "publisher", "reasons"))
STORED_NOTE_PARAMS = frozenset(("label", "source", "a_label", "b_label", "lender", "body"))  # the same, in params
STORED_NOTE_FAMILIES = ("src.", "costnote.", "costlabel.", "geo.note.", "attr.", "route.approx.")


def recover_note(text, legacy: bool = True) -> Msg | None:
    """A stored note / label / credit as the Msg that reproduces it: an exact label of the strings file, else a
    template of STORED_NOTE_FAMILIES. With legacy (the default), a note stored in an earlier wording of a key
    (LEGACY_FILE) comes back as that key's sentence today, so its text differs from the stored one; legacy=False
    only reproduces exactly (a param inside a field whose text was built from it)."""
    if not isinstance(text, str) or (isinstance(text, Msg) and text.spec is not None) or not text or len(text) > 400:
        return None
    k = _label_keys().get(text)
    if k:
        return t(k)
    out = _recover(str(text), STORED_NOTE_FAMILIES)
    if out is not None or not legacy:
        return out
    k = _label_keys(True).get(text)
    return t(k) if k else _recover(str(text), STORED_NOTE_FAMILIES, True)


def recover(text, prefixes=STORED_TITLE_FAMILIES, legacy: bool = True) -> Msg | None:
    """The Msg (key + params) that reproduces a stored sentence exactly, from today's strings in `prefixes`; else
    (legacy) the same key and params in today's words when an earlier wording of the key (LEGACY_FILE) matches;
    None when nothing does (not ours). Dates and labels inside become specs too."""
    if not isinstance(text, str) or (isinstance(text, Msg) and text.spec is not None) or not text:
        return None
    return _recover(str(text), tuple(prefixes), legacy)


def is_field(d) -> bool:
    """An exported plain field: {key | tkey, params, text} (change-feed entries name the string `tkey`)."""
    if not isinstance(d, dict):
        return False
    k = d.get("tkey") if "tkey" in d else d.get("key")
    return isinstance(k, str) and isinstance(d.get("params"), dict) and isinstance(d.get("text"), str)


def annotate(o):
    """The export's last pass (contract 2.19), returning a copy: every plain field gains `args` for its params that
    carry a spec and `count` when its key was chosen by plural(); every other string that carries a spec gains a
    sibling `<name>_i18n` (as_field), and a list of such strings a sibling list [field | null, ...]. Params and
    args are left as they are."""
    if isinstance(o, list):
        return [annotate(x) if isinstance(x, (dict, list)) else x for x in o]
    if not isinstance(o, dict):
        return o
    field = is_field(o)
    stored_title = isinstance(o.get("event_type"), str) and STORED_TITLE_EVENTS.match(o["event_type"])
    out = {}
    for k, v in o.items():
        if field and k == "params":
            # a stored cost / source label passed as a param: its key, when the strings file has it (exact)
            # (exact only: the field's text was built from the stored value)
            lifted = {pk: recover_note(pv, legacy=False) for pk, pv in v.items()
                      if pk in STORED_NOTE_PARAMS and spec_of(pv) is None}
            lifted = {pk: m for pk, m in lifted.items() if m is not None}
            out[k] = {**v, **lifted} if lifted else v
            continue
        if field and k == "args":
            out[k] = v
            continue
        if stored_title and k == "title" and spec_of(v) is None:
            v = recover(v) or v  # a title the backend stored at ingest: its key and params, when today's strings fit
        elif k in STORED_NOTE_FIELDS and not (field and k == "text"):
            if isinstance(v, str) and spec_of(v) is None:
                v = recover_note(v) or v  # a note / label / credit stored at ingest (geometry, cost scope, source)
            elif isinstance(v, list) and any(isinstance(x, str) and spec_of(x) is None for x in v):
                v = [(recover_note(x) or x) if isinstance(x, str) else x for x in v]
        out[k] = annotate(v) if isinstance(v, (dict, list)) else v
        sib = f"{k}_i18n"
        if sib in o or (field and k == "text"):
            continue
        if isinstance(v, Msg) and v.spec is not None:
            out[sib] = as_field(v)
        elif isinstance(v, list) and any(isinstance(x, Msg) and x.spec is not None for x in v):
            out[sib] = [as_field(x) for x in v]
    if field:
        a = {**_args(out["params"]), **(o.get("args") or {})}
        if a:
            out["args"] = a
        sp = spec_of(o["text"])
        key = o.get("tkey") if "tkey" in o else o.get("key")
        if sp and sp.get("t") == "msg" and sp.get("count") is not None:
            own = key == f"{sp['key']}.{plural_form(sp['count'])}"
            if own and "count" not in o:
                out["count"] = sp["count"]
        else:
            own = bool(sp) and sp.get("t") == "msg" and sp["key"] == key
        if sp and not own and "text_i18n" not in o:
            # the text is another sentence than the field's key makes (a story line keyed "late" whose text is the
            # status block's late_text; a phrase wrapped in a keyed prefix): render() uses this sibling
            out["text_i18n"] = as_field(o["text"])
    return out


_RESERVED = re.compile(r"\s*\((SC|ST)\)\s*$", re.I)


def title_name(name: str | None) -> str | None:
    """'AMALAPURAM (SC)' -> 'Amalapuram (SC)'; 'BARDHAMAN-DURGAPUR' -> 'Bardhaman-Durgapur'."""
    if not name:
        return name
    n = " ".join(name.split())
    m = _RESERVED.search(n)
    suffix = f" ({m.group(1).upper()})" if m else ""
    base = _RESERVED.sub("", n) if m else n
    if base.isupper() or base.islower():
        base = re.sub(r"[A-Za-z]+", lambda w: w.group(0).capitalize(), base.lower())
    return base + suffix


def name_key(name: str | None) -> str:
    """Matching key for place names: letters and digits only, upper case ('ADILABAD(ST)' == 'Adilabad (ST)')."""
    return re.sub(r"[^A-Z0-9]", "", (name or "").upper())


# ---------------------------------------------------------------------------
# status, lateness, data quality
# ---------------------------------------------------------------------------

def status_key(raw: str | None) -> str:
    if not raw:
        return "not_published"
    return NHAI_STATUS.get(" ".join(str(raw).split()).casefold(), "not_published")


def mode_key(raw: str | None, text: str | None = None) -> str:
    """NHAI mode ('EPC', 'HAM', 'BOT Toll', ...) -> key; else mode words in a description ('... on EPC mode')."""
    if raw:
        k = _MODE_RAW.get(" ".join(str(raw).split()).casefold())
        if k:
            return k
    if text:
        from .tender_class import contract_mode
        m = contract_mode(text)
        if m != "other":
            return {"EPC": "epc", "HAM": "ham", "BOT": "bot", "DBFOT": "dbfot", "TOT": "tot"}[m]
        if re.search(r"\bitem rate\b", text, re.I):
            return "item_rate"
    return "unknown"


def mode_family(text: str | None) -> str | None:
    """Coarse contract family for 'did the mode change?': EPC | HAM | BOT | TOT | OMT | item_rate."""
    if not text:
        return None
    t_ = text.upper()
    if "HAM" in t_ or "HYBRID ANNUITY" in t_:
        return "HAM"
    if "BOT" in t_ or "DBFOT" in t_ or "BUILD OPERATE" in t_ or "BUILD-OPERATE" in t_:
        return "BOT"
    if "TOT" in t_:
        return "TOT"
    if "OMT" in t_:
        return "OMT"
    if "EPC" in t_:
        return "EPC"
    if "ITEM RATE" in t_:
        return "item_rate"
    return None


def late_info(status: str, scheduled_iso: str | None, today: date) -> tuple[bool | None, int | None]:
    """(late, late_by_days) for an under-construction project; (None, None) otherwise or with no date."""
    if status != "under_construction":
        return None, None
    d = to_date(scheduled_iso)
    if d is None:
        return None, None
    deadline = d
    if d.precision == "month":
        deadline = date(d.year, d.month, monthrange(d.year, d.month)[1])
    days = (today - deadline).days
    return (True, days) if days > 0 else (False, 0)


def dq_flags(r: dict, today: date) -> list[dict]:
    """Data-quality flags for one normalised registry row: [{key, params}]. Never used to hide a project."""
    out = []
    st, pct = r.get("status_key"), r.get("physical_pct")
    if st == "under_construction" and pct is not None and pct >= 99:
        out.append({"key": "uc_progress_99", "params": {"pct": fmt_pct(pct)}})
    if st in ("completed", "open_to_traffic") and pct is not None and pct == 0:
        out.append({"key": "completed_zero_progress", "params": {}})
    if st in ("approved_not_awarded", "awarded_not_started") and pct is not None and pct > 0:
        out.append({"key": "not_started_with_progress", "params": {"pct": fmt_pct(pct)}})
    if st == "under_construction" and not r.get("scheduled_completion_date"):
        out.append({"key": "uc_no_schedule", "params": {}})
    start, sched = to_date(r.get("appointed_date")), to_date(r.get("scheduled_completion_date"))
    if start and sched and sched < start:
        out.append({"key": "schedule_before_start",
                    "params": {"scheduled": fmt_date(r["scheduled_completion_date"]), "start": fmt_date(r["appointed_date"])}})
    if pct is not None and pct > 100:
        out.append({"key": "progress_over_100", "params": {"pct": fmt_pct(pct)}})
    upd = to_date(r.get("source_updated_at"))
    if upd and (today - upd).days > STALE_AFTER_DAYS:
        out.append({"key": "stale_record", "params": {"date": fmt_date(r["source_updated_at"][:10])}})
    km, cr = r.get("length_km"), r.get("cost_cr")
    if cost_implausible(r):
        out.append({"key": "cost_unit_unclear", "params": {"cost": fmt_cr(cr), "km": fmt_km(km)}})
    return out


def dq_items(r: dict, today: date) -> list[dict]:
    return [{**item(f"dq.{f['key']}", **f["params"]), "flag": f["key"]} for f in dq_flags(r, today)]


# ---------------------------------------------------------------------------
# plain fields
# ---------------------------------------------------------------------------

_STUDY = re.compile(r"consultancy|\bdpr\b|detailed project report|feasibility", re.I)


def agency_key(agency: str | None) -> str:
    return (agency or "").lower()


# a new road by its own name: NHAI's field_type says "Brown Field" on many greenfield works (05-Dec-2026: Kanpur - Kabrai
# "(Green Field Alignment)", Kereya - Rourkela "Greenfield Highway", VRK "6 lane Greenfield ...": all "Widening")
GREEN_NAME = re.compile(r"green\s*-?\s*field", re.I)
# words that say an existing road is widened: these keep "Widening" whatever else is said
WIDEN_NAME = re.compile(r"\bwiden|upgrad|strengthen|augment|\bfrom\s+\d+\s*[- ]?lanes?\s+to\b|"
                        r"\b(?:2|3|4|6|8|10|12|14|two|four|six|eight)\s*[- ]?lan(?:e|ing)\s+of\s+(?:the\s+)?(?:nh|national\s+highway)", re.I)
# "6L of Maduravoyal to Sriperumbudur Section ... of NH-4", "4L of Akola - Medshi ... of NH-161": laning of a section of a
# numbered national highway; a new alignment's number carries letters (NH-130CD, NH-163G, NH-754K, NH 365BB), so those
# stay new roads (06-Dec-2026 re-check: 10 such packages had become "New 4-lane expressway")
LANE_OF_NH = re.compile(r"(?i:\b\d{1,2}\s*-?\s*L(?:ane|aning)?\s+of\b(?:.*?\bof)?\s+NH)\W{0,3}\d+(?![A-Z0-9]|\W?[A-Z]{1,2}\b)")
# "existing" says the same ("6/8 L from existing Km. 8.36 to existing Km. 27.5"), except beside the word greenfield or
# against the record's own Green Field type ("Greenfield Udaipur Bypass [... at Existing Km. 118.500 ...]", "realignment
# (Greenfield alignment) of existing stretch": new roads)
EXISTING = re.compile(r"\bexisting\b", re.I)


def says_widening(text: str | None, green_type: bool = False) -> bool:
    """The name or description says an existing road is widened. Against a record's own "Green Field" type only the
    plain widening words count ("Widening/Improvement ... on existing"): not "4L of ... of NH-21" nor "existing"."""
    text = text or ""
    if WIDEN_NAME.search(text):
        return True
    if green_type:
        return False
    return not GREEN_NAME.search(text) and bool(LANE_OF_NH.search(text) or EXISTING.search(text))


def is_greenfield(r: dict) -> bool:
    """A new road: NHAI's field type says so, or its own name does, or NHAI files it under the Expressways phase; never
    when the name says an existing road is widened."""
    text = " ".join(filter(None, [r.get("name"), r.get("description")]))
    green_type = (r.get("field_type") or "").lower().startswith("green")
    if says_widening(text, green_type):
        return False
    return green_type or bool(GREEN_NAME.search(text)) or (r.get("phase") or "").strip().lower() == "expressways"


def cost_implausible(r: dict) -> bool:
    """A cost far too low for the length of a construction work: a unit problem, or (NHAI) a placeholder in the Data
    Lake ("1.00" for 52 km of the six-lane VRK Package 14; 05-Dec-2026: 10 works of Rs 1-10 crore for 4-155 km).
    Never added into a corridor's total (corridors.rollup). A maintenance contract may cost this little: not judged."""
    km, cr = r.get("length_km"), r.get("cost_cr")
    if not (km and cr and km >= MIN_KM_FOR_UNIT_CHECK and cr / km < MIN_PLAUSIBLE_CR_PER_KM):
        return False
    maint = re.search(r"maintenance", r.get("project_type") or "", re.I) or r.get("mode_key") in ("omt", "tot")
    return r.get("agency") != "NHAI" or not maint


# "Four Laning of Ahmedabad-Vadodara Expressway from km 0.000 to km 93.302": the 2013 improvement of an expressway open
# since 2004 (four lanes to four lanes), neither a new road nor a widening (06-Dec-2026 re-check)
IMPROVE_EXPRESSWAY = re.compile(r"^\s*(?:\d+|two|four|six|eight)\s*[- ]?lan(?:e|ing)\s+of\s+(?:the\s+)?[^,()]{0,40}?"
                                r"\bexpressway\b", re.I)


def what(r: dict) -> dict:
    km = fmt_km(r.get("length_km"))
    lanes = r.get("lanes")
    text = " ".join(filter(None, [r.get("name"), r.get("description")]))
    if not km:
        return item("what.works_no_length")
    if _STUDY.search(text):
        return item("what.study", km=km)
    if re.search(r"maintenance", r.get("project_type") or "", re.I) or r.get("mode_key") in ("omt", "tot"):
        return item("what.maintenance", km=km)
    if lanes and IMPROVE_EXPRESSWAY.search(r.get("name") or "") and not says_widening(text):
        return item("what.upgrade", km=km, lanes=lanes)
    if lanes and is_greenfield(r):
        if re.search(r"expressway", f"{r.get('phase') or ''} {text}", re.I):
            return item("what.new_expressway", km=km, lanes=lanes)
        return item("what.new_road", km=km, lanes=lanes)
    if lanes and lanes >= 4:
        return item("what.widen", km=km, lanes=lanes)
    if lanes:
        ps = bool(re.search(r"\bps\b|paved shoulder", f"{r.get('lanes_raw') or ''} {text}", re.I))
        return item("what.upgrade_ps" if ps else "what.upgrade", km=km, lanes=lanes)
    return item("what.works", km=km)


def where(r: dict) -> dict:
    states = r.get("states") or []
    districts = r.get("districts") or []
    pcs = [title_name(c) for c in r.get("constituencies") or []]
    if districts and len(states) == 1:
        main = item("where.one_district" if len(districts) == 1 else "where.many_districts",
                    districts=join_list(districts), state=states[0])
    elif districts and states:
        main = item("where.districts_multi_state", districts=join_list(districts), states=join_list(states))
    elif len(states) == 1:
        main = item("where.state_only", state=states[0])
    elif states:
        main = item("where.states_only", states=join_list(states))
    else:
        main = item("where.unknown")
    out = {**main, "state": states[0] if states else None, "states": states, "districts": districts,
           "constituencies": pcs, "constituencies_text": plural("where.constituencies", len(pcs), names=join_list(pcs))
           if pcs else None}
    if r.get("state_source") == "map":
        out["note"] = t("where.state_from_map")
    if r.get("nh_report") and r.get("nh_source"):  # sources/mospi_flash.apply_nh_overlay
        out["nh_note"] = t("where.nh_from_report", nh=", ".join(f"NH-{n}" for n in r["nh_report"]),
                           report=r["nh_source"].get("label") or "")
    return out


def who(r: dict) -> dict:
    mk = r.get("mode_key") or "unknown"
    mode = t(f"mode.{mk}")
    if r.get("contractor"):
        main = item("who.mode_contractor", mode=mode, contractor=r["contractor"])
    elif r.get("contractor_withheld"):
        main = item("who.mode_withheld", mode=mode)
    elif r.get("corridor") and r.get("corridor") != r.get("name"):
        main = item("who.mode_corridor", mode=mode, corridor=r["corridor"])
    else:
        main = item("who.mode", mode=mode)
    unit = None
    if r.get("piu") and r.get("ro"):
        unit = item("who.unit", piu=r["piu"], ro=r["ro"])
    elif r.get("piu"):
        unit = item("who.unit_piu", piu=r["piu"])
    consultants = r.get("consultants") or {}
    extra = []
    if consultants.get("dpr"):
        extra.append(item("who.consultant_dpr", name=consultants["dpr"]))
    if consultants.get("ae_ie"):
        extra.append(item("who.consultant_ae", name=consultants["ae_ie"]))
    return {**main, "mode_key": mk, "mode_label": mode, "mode_explainer": t(f"mode.{mk}.explain"),
            "mode_raw": r.get("mode_raw"), "contractor": r.get("contractor"),
            "contractor_withheld": bool(r.get("contractor_withheld")), "corridor": r.get("corridor"),
            "unit": unit, "consultants": extra}


def cost(r: dict) -> dict:
    cr = r.get("cost_cr")
    if cr is None:
        return {**item("cost.none"), "cost_cr": None, "amount_inr": None, "basis": None}
    return {**item(f"cost.{agency_key(r.get('agency')) or 'nhai'}", cost=fmt_cr(cr)), "cost_cr": round(cr, 2),
            "amount_inr": r.get("cost_inr"), "basis": r.get("cost_basis")}


def when(r: dict) -> dict:
    lines = []
    if r.get("loa_date"):
        lines.append(item("when.awarded", date=fmt_date(r["loa_date"])))
    if r.get("appointed_date"):
        lines.append(item("when.started", date=fmt_date(r["appointed_date"])))
    if r.get("scheduled_completion_date"):
        lines.append(item("when.scheduled", date=fmt_date(r["scheduled_completion_date"])))
    elif r.get("agency") == "NHAI":
        lines.append(item("when.scheduled_none"))
    if r.get("physical_pct") is not None:
        lines.append(item("when.progress", pct=fmt_pct(r["physical_pct"])))
    if r.get("financial_pct") is not None:
        lines.append(item("when.financial", pct=fmt_pct(r["financial_pct"])))
    if r.get("source_updated_at"):
        lines.append(item("when.updated", date=fmt_date(r["source_updated_at"][:10])))
    return {"award": r.get("loa_date"), "start": r.get("appointed_date"),
            "scheduled_completion": r.get("scheduled_completion_date"), "progress_pct": r.get("physical_pct"),
            "financial_progress_pct": r.get("financial_pct"), "updated": r.get("source_updated_at"), "lines": lines}


def status_block(r: dict, today: date) -> dict:
    key = r.get("status_key") or "not_published"
    label_key = "status.not_published.coded" if key == "not_published" and r.get("status_codes") else f"status.{key}"
    late, days = late_info(key, r.get("scheduled_completion_date"), today)
    out = {"key": key, "label": t(f"status.{key}"), "label_long": t(label_key), "raw": r.get("status_raw"),
           "late": late, "late_by_days": days, "late_text": None, "late_caveat": None}
    if key == "under_construction":
        if late is None:
            out["late_text"] = t("late.no_date")
        elif late:
            by = t("late.by_human", human=human_days(days), days=days) if days >= 30 else plural("late.by_days", days, days=days)
            ss = r.get("status_source")  # NHIDCL's report overlay, or MoSPI's Flash Report for a record only it lists
            cav = (t("late.caveat.mospi_flash") if ss.get("source") == "mospi_flash" else t("late.caveat.nhidcl")) \
                if ss else t("late.caveat")
            out["late_text"] = t("late.full", late_by=by, caveat=cav)
            out["late_caveat"] = cav
        else:
            out["late_text"] = t("late.on_time")
    return out


def card(r: dict, today: date) -> dict:
    """Every plain field for one normalised registry row (lists already decoded)."""
    flags = dq_items(r, today)
    agency = t(f"agency.{agency_key(r.get('agency'))}") if r.get("agency") else ""
    return {
        "status": status_block(r, today),
        "data_quality": {"flagged": bool(flags), "headline": t("dq.headline", agency=agency) if flags else None,
                         "flags": flags},
        "what": what(r), "where": where(r), "who": who(r), "cost": cost(r), "when": when(r),
    }
