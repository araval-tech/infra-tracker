"""Names in the site's other languages (contract 2.36): places, project / line / corridor names and tender titles in
Hindi, Bengali, Marathi, Telugu, Tamil and Gujarati.

The site's own words and the backend's sentences are translated by hand-kept strings files. What still read in English on
a translated page was the data: "4L of Sonauli – Gorakhpur", "Gorakhpur", "Kushinagar", a tender's title. This module
gives each of them a form in every other language, beside the official English one, which the pages keep visible.

What is made, and from what:

  place   a state, district, city or town, Lok Sabha constituency or metro city, written in the language's script.
          Official first: a district's name in the local language from the Local Government Directory (LGD, the
          Ministry of Panchayati Raj's register, lgdirectory.gov.in web service `districtList`), used for the language
          the state itself uses (a Marathi name for a Maharashtra district on Marathi pages, never on Hindi ones); a
          state's name from the site's reviewed strings (`state_name` in app/src/i18n/<lang>.json). Every other place
          is transliterated by the model and flagged so (origin "model").
  name    a highway, state road, rail or metro project's name, a metro line's or a corridor's: a readable translation of
          the official name that keeps every number, km / chainage, NH number, package id and contract code exactly.
  title   a tender title in bn, mr, te, ta, gu (and in hi where the Hindi rewrite of tender_titles.py was refused): a
          translation of the readable English title (title_plain.en, else the official English title), or for a title
          written in Hindi of its Hindi form (title_plain.hi, else the official Devanagari title). The same names stay
          withheld: "[name withheld]" is copied as often as the official title has it, and tender_titles.withhold drops
          a form whose count differs.

Every translation goes through a check (`check_place`, `check_name`, `check_title`) before it is exported; one that
fails is not shown (the page shows the English). The check never trusts the model: the numbers of the source and the
output are the same (native digits read as digits); the NH / SH / NE numbers are the same; every code and short form of
the source that may not be spelled out is in the output in Latin letters; every name of the source (a word in no
English, Hindi or road-works word list) is found again in the output by its consonants, read across scripts (Bengali,
Gujarati, Telugu and Tamil letters are read as their Devanagari counterparts; Tamil writes k / g, c / j / s, t / d and
p / b alike, Bengali b / v); no Latin word is left but those codes; the letters are the language's own script; a sane
length. Hindi tender titles go through tender_titles.problems, the check of the Hindi rewrites, against the official
title.

The store: `name_translations`, one row per (kind, source hash, language, prompt version), so each text is sent once
per prompt version; a daily run sends only new or changed texts (`translate_pending`, budget-capped; the Message
Batches API for large runs, half price). The export (`stage`, called by citizen_export) reads the store, never the API
unless it is given a budget, and writes i18n/names.<lang>.json and i18n/places.<lang>.json and the new languages of
title_plain on the tender rows.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterable

from . import config, db, names
from . import tender_titles as tt

PROMPT_VERSION = {"place": "2026-12-06.1", "name": "2026-12-06.2", "title": "2026-12-06.2"}
# translations made by Claude Code (headless `claude -p`, i18n_cc.py), not the API: preferred over the API's rows of the
# same text (load); a text with no Claude Code row keeps the API's translation when that one is shown
CC_VERSION = "cc-2026-12-06.1"
LANGS = ("hi", "bn", "mr", "te", "ta", "gu")
TITLE_LANGS = ("hi", "bn", "mr", "te", "ta", "gu")  # hi only where tender_titles made no checked Hindi title
LANG_NAMES = {"hi": "Hindi", "bn": "Bengali", "mr": "Marathi", "te": "Telugu", "ta": "Tamil", "gu": "Gujarati"}
SCRIPT = {"hi": "deva", "mr": "deva", "bn": "beng", "te": "telu", "ta": "taml", "gu": "gujr"}
BLOCK = {"deva": (0x0900, 0x097F), "beng": (0x0980, 0x09FF), "gujr": (0x0A80, 0x0AFF), "taml": (0x0B80, 0x0BFF),
         "telu": (0x0C00, 0x0C7F)}
# Sonnet for names and places (headings: quality first, a few thousand texts); Haiku for tender titles (twenty thousand
# of them; plain sentences checked hard). I18N_MODEL_<KIND> overrides one.
MODEL = {"place": os.environ.get("I18N_MODEL_PLACE", "claude-sonnet-5-5"),
         "name": os.environ.get("I18N_MODEL_NAME", "claude-sonnet-5-5"),
         "title": os.environ.get("I18N_MODEL_TITLE", "claude-haiku-5-5")}
PER_REQUEST = {"place": 40, "name": 12, "title": 12}
MARK = names.MARKER
OUT_DIR = "i18n"
STRINGS_DIR = config.REPO_ROOT / "app" / "src" / "i18n"

# the language a state writes its own names in (LGD's "local language" names are used for that language only)
STATE_LANG = {
    "Uttar Pradesh": "hi", "Madhya Pradesh": "hi", "Bihar": "hi", "Jharkhand": "hi", "Chhattisgarh": "hi",
    "Rajasthan": "hi", "Haryana": "hi", "Himachal Pradesh": "hi", "Uttarakhand": "hi", "Delhi": "hi",
    "Chandigarh": "hi", "Maharashtra": "mr", "Telangana": "te", "Andhra Pradesh": "te", "Tamil Nadu": "ta",
    "Puducherry": "ta", "West Bengal": "bn", "Tripura": "bn", "Gujarat": "gu",
}


def text_hash(s: str) -> str:
    return hashlib.sha256((s or "").encode("utf-8")).hexdigest()


# ------------------------------------------------------------------------------------------------ scripts
_INDIC = re.compile(r"[ঀ-୿ఀ-౿]")  # Bengali .. Telugu (Gurmukhi and Oriya included: never a target script)


def script_of(ch: str) -> str | None:
    o = ord(ch)
    for k, (a, b) in BLOCK.items():
        if a <= o <= b:
            return k
    if 0x0A00 <= o <= 0x0A7F:
        return "guru"
    if 0x0B00 <= o <= 0x0B7F:
        return "orya"
    if 0x0C80 <= o <= 0x0D7F:
        return "knda/mlym"
    return None


def to_deva(s: str) -> str:
    """Bengali, Gujarati, Tamil and Telugu letters as their Devanagari counterparts (the Unicode blocks share one
    layout), so that skeleton() and numbers() read them: "গোরখপুর" -> "गोरखपुर"; native digits too. Tamil's zha
    (ழ, "Kozhikode", "Thozur") reads as z."""
    out = []
    for ch in unicodedata.normalize("NFC", s or ""):
        o = ord(ch)
        if ch == "ৎ":  # Bengali khanda ta
            out.append("त्")
        elif ch == "ழ":
            out.append("ज़")
        elif 0x0980 <= o <= 0x0C7F and unicodedata.category(ch)[0] in "LMN":
            base = next((a for a, b in BLOCK.values() if a <= o <= b), None)
            out.append(chr(o - base + 0x0900) if base else ch)
        else:
            out.append(ch)
    return unicodedata.normalize("NFC", "".join(out))


def ascii_digits(s: str) -> str:
    """Native digits of any of the six scripts as 0-9."""
    out = []
    for ch in s or "":
        if ch.isdigit() and not ch.isascii():
            try:
                out.append(str(unicodedata.digit(ch)))
                continue
            except (TypeError, ValueError):
                pass
        out.append(ch)
    return "".join(out)


def fold(sk: str, lang: str) -> str:
    """A skeleton as the language can write it: Tamil has one letter each for k / g, c / j / s, t / d and p / b;
    Bengali one for b / v; the nasals m and n are one (an anusvara writes either)."""
    sk = sk.replace("m", "n")  # an anusvara is m or n by the next letter (कुंभी Kumbhi, అరక్కోణం Arakkonam, ఆజంగఢ్)
    sk = re.sub(r"n[gk]", "n", sk)  # ... and often the whole "ng" (ঝাংহা, झंगहा)
    if lang == "ta":
        sk = sk.translate(str.maketrans("gjsdb", "kcctp"))
    elif lang == "bn":
        sk = sk.replace("v", "b")
    return re.sub(r"(.)\1+", r"\1", sk)


def _deva_tokens(s: str) -> list[str]:
    return tt._TOKEN.findall(s.replace(MARK, " "))


def _pool(text: str, lang: str) -> tuple[set[str], set[str]]:
    """(skeletons of each word and run of two or three neighbours of a target-script text, folded; the words'
    skeletons alone, for a name with a case ending glued on: "கடமதிஹாவில்", "গোরখপুরের")."""
    toks = [t for t in _deva_tokens(to_deva(text)) if tt._DEVA.search(t)]
    sks = [fold(tt.skeleton(t), lang) for t in toks]
    words = {s for s in sks if s}
    for t in toks:
        words |= {fold(x, lang) for x in tt.skeletons(t) if x}
    out = set(words)
    for n in (2, 3):
        for i in range(len(sks) - n + 1):
            j = fold("".join(sks[i:i + n]), lang)
            if j:
                out.add(j)
    return out, words


def _variants(word: str, lang: str = "") -> set[str]:
    """Skeletons of a Latin or Devanagari name as the other scripts may write it: "-gaon" / "-ao" as "-gav" / "-av"
    (Naigaon नायगाव, Unnao उन्नाव)."""
    out = set(tt.skeletons(word))
    w = word.lower()
    if re.search(r"aon$|ao$", w):
        out.add(tt.skeleton(re.sub(r"aon$|ao$", "av", w)))
    if re.search(r"[ou]a", w) and not tt._DEVA.search(w):
        out.add(tt.skeleton(re.sub(r"([ou])a", r"\1va", w)))  # Goa गोवा, Kuakhia: a v between the vowels
    if "rh" in w and lang != "hi":
        out.add(tt.skeleton(w.replace("rh", "dh")))  # Hindi ढ़ (Azamgarh आजमगढ़) is ఢ / ઢ / ঢ elsewhere
    if "w" in w and not tt._DEVA.search(w):
        out.add(tt.skeleton(w.replace("w", "")))  # "wa" written as a vowel sign (দুধারওয়া, Dudharwa)
    if lang == "bn" and tt._DEVA.search(w) and "व" in w:
        out.add(tt.skeleton(w.replace("व", "")))  # Bengali writes va as ওয়া (খিরিহওয়া, खिरिहवा)
    return {x for x in out if x}


def _found(word: str, pool: tuple[set[str], set[str]], lang: str) -> bool:
    full, words = pool
    for s in _variants(word, lang):
        f = fold(s, lang)
        if tt._found(f, full):
            return True
        # the name with a case ending or another name glued on ("কুসুমখোরের", "মধ্যপ্রদেশের"): a word that starts with
        # it, or holds it whole (three letters or more)
        if len(f) >= 2 and any((w.startswith(f) or w.endswith(f)) and len(w) > len(f) for w in words):
            return True
        if len(f) >= 3 and any(f in w for w in words if len(w) > len(f)):
            return True
        if len(f) >= 4 and any(w.startswith(f[:-1]) and tt._close(f, w[:len(f)]) for w in words):
            return True
    return False


# ------------------------------------------------------------------------------------------------ the checks
# short forms the model may spell out (in the language's words, which the check cannot read): everything else in
# capitals stays as written, in Latin letters. Kept as written, they are fine too.
EXPANDABLE = re.compile(r"(?i)^(?:km|kms|pkg|sec|ch|no|nos|ps|lps|[2468]l|l|rd|rly|jn|stn|la|ut|up|mp|hp|ap|tn|wb|hr|"
                        r"raj|rj|mh|gj|ka|kl|od|j|k)$")  # (state short forms: Uttar Pradesh, J&K ...)
_NH = re.compile(r"(?i)(?<![A-Za-z])(NH|SH|NE|MDR|ODR)\s*[-.:–‐]?\s*(\d+[A-Z]{0,2})(?![A-Za-z0-9])")
_ROMAN = re.compile(r"(?i)^(?:i{1,3}|iv|vi{0,3}|ix|xi{0,3}|xiv|xv|xx)$")
_LATIN_WORD = re.compile(r"[A-Za-z]+")
_ALLOWED_LATIN = {"km"}  # an accepted abbreviation in every language


@lru_cache(maxsize=1)
def name_words() -> frozenset[str]:
    """Ordinary English words of project names beyond the tender-title lists (name_words.txt, reviewed)."""
    p = Path(__file__).with_name("name_words.txt")
    return frozenset(w.strip() for w in p.read_text(encoding="utf-8").splitlines() if w.strip() and not w.startswith("#"))


# short forms of ordinary words in project names (Rly = railway, Jn = junction ...): translated, never names
NAME_ABBR = frozenset("rly jn stn br rd dist distt vill govt hwy sec pkg ch km kms nos no ps approx incl excl rehab "
                      "constn const imp impt dn divn rob rub fob ug ag tl proj".split())
# words of Hindi or Indian English that project names use as ordinary words (they are translated)
NAME_WORDS_HI = frozenset("vidhan sabha marg path setu pul nagar chowk chauraha tiraha mode moda nala nalla sadak "
                          "pariyojana yojana greenfield brownfield accesscontrolled purab paschim pashchim dakshin "
                          "uttari north south east west central upper lower".split())


def nh_codes(s: str) -> Counter:
    return Counter(f"{m.group(1).upper()}{m.group(2).upper()}" for m in _NH.finditer(tt._undot(s or "")))


def _codes(source: str) -> tuple[set[str], set[str]]:
    """(the Latin letter groups the output may keep, the ones it must keep) of a source text: its short forms in
    capitals, Roman numerals, and the letters of codes with digits ("530B", "OMT-27A") or joined to capitals ("II-B",
    "J&K", "HR/Raj")."""
    s = tt._undot((source or "").replace(MARK, " "))
    caps = tt._caps_title(s)
    may, must = set(), set()

    def add(part: str, keep: bool = True):
        may.add(part.upper())
        if keep and not EXPANDABLE.match(part):
            must.add(part.upper())

    for a in tt.acronyms(s):
        for part in re.findall(r"[A-Za-z]+", a):
            add(part)
    for m in re.finditer(r"[A-Za-z0-9]*\d[A-Za-z0-9]*", s):
        for part in re.findall(r"[A-Za-z]+", m.group(0)):
            if part.isupper():  # "530B", "OMT27A"; not "73New", "4th"
                add(part, len(part) <= 3)
    for m in re.finditer(r"[A-Za-z0-9]+(?:\s?[-/&]\s?[A-Za-z0-9]+)+", s):
        parts = re.findall(r"[A-Za-z]+|\d+", m.group(0))
        if not any(p.isdigit() or (p.isupper() and len(p) >= 2) or (_ROMAN.match(p) and p.isupper()) for p in parts) or caps:
            continue
        for part in parts:
            # a capitalised word joined to a code ("MLA-Ramnagar") is a name: it is written in the language's script
            if part.isalpha() and len(part) <= 8 and (part.isupper() or len(part) <= 3 or bool(_ROMAN.match(part))):
                add(part, part.isupper() or bool(_ROMAN.match(part)))
    for m in re.finditer(r"(?<![A-Za-z])(?:[A-Z][ .]){1,5}[A-Z](?![A-Za-z])", s):  # "K R K", "P S" (kept, or spelled out)
        if not caps:
            for part in re.findall(r"[A-Z]", m.group(0)):
                may.add(part)
    for m in re.finditer(r"\d\s*([A-Za-z]{1,4})(?![A-Za-z])", s):  # units after a number: 250 m, 33 kV, 2 MW
        if m.group(1).lower() not in _SMALL_EN:  # not "17 of 74", "km 4 to 9"
            may.add(m.group(1).upper())
    if not caps:
        for m in re.finditer(r"(?<![A-Za-z.])[A-Z](?![A-Za-z])", s):  # "block D", "Sector-46 C"
            add(m.group(0))
    if tt._DEVA.search(s) and len(tt._DEVA.findall(s)) > len(re.findall(r"[A-Za-z]", s)):
        # a source written in Hindi: its Latin fragments ("LOT 25 of 53") may stay as they are, and a short form it
        # writes in Devanagari letters (सीसी) may come back in Latin (CC)
        for w in _LATIN_WORD.findall(s):
            may.add(w.upper())
        for w in tt._tokens(s):
            if tt._DEVA.search(w):
                may.add(("DEVA", _cons(w, "")))
    for w in _LATIN_WORD.findall(s):
        if _ROMAN.match(w):
            add(w, w.isupper() or len(w) == 1)  # "Phase II" stays; "(ii)" may
        if re.fullmatch(r"[A-Z]{2,6}s", w):
            add(w[:-1])  # "VUPs": the short form is VUP
        if not caps and 2 <= len(w) <= 8 and sum(c.isupper() for c in w) >= 2:
            add(w)  # NHAI, RoB, JnNURM, SIIDCUL
        if EXPANDABLE.match(w):
            may.add(w.upper())
    for m in _NH.finditer(s):
        add(m.group(1))
    return may, must


# English words a translation must not keep in Latin letters even after a number ("Lot No. 17 of 74"), and ordinary
# short forms (Pkg, Sec, Rly ...) a translation writes in its own words when they are not capitals (an independent check
# of 07-Dec-2026 read "Pkg II" and "17 of 74" in Bengali as English left over)
_SMALL_EN = frozenset("of to and or in at on by for the from with into upto via".split())
_WORD_ABBR = frozenset("pkg sec rly jn stn rd ch no nos dist distt vill".split())


def _script_problems(out: str, lang: str, may: set[str]) -> list[str]:
    o = tt._undot(out.replace(MARK, " "))
    probs = []
    want = SCRIPT[lang]
    letters = [ch for ch in o if unicodedata.category(ch)[0] == "L"]
    own = sum(1 for ch in letters if script_of(ch) == want)
    other = {script_of(ch) for ch in letters if script_of(ch) not in (want, None)}
    other |= {script_of(ch) for ch in o if ch.isdigit() and not ch.isascii() and script_of(ch) not in (want, None)}
    if other:
        probs.append(f"script {sorted(other)}")
    if not own:
        probs.append("script none")
    stray = [w for w in _LATIN_WORD.findall(o) if w.upper() not in may and w.lower() not in _ALLOWED_LATIN
             and not (len(w) >= 2 and w.isupper() and ("DEVA", _cons(tt.deva_letters(w), "")) in may)]
    stray += [w for w in _LATIN_WORD.findall(o) if w.lower() in _WORD_ABBR and not w.isupper() and w not in stray]
    if stray:
        probs.append(f"latin {stray[:4]}")
    return probs


def _number_problems(source: str, out: str) -> list[str]:
    a, b = tt.numbers(source), tt.numbers(to_deva(ascii_digits(out)))
    if a != b:
        miss, extra = a - b, b - a
        return ["numbers" + (f" missing {sorted(miss)}" if miss else "") + (f" added {sorted(extra)}" if extra else "")]
    return []


def _ordinary(w: str, fuzzy: bool = True) -> bool:
    """A Latin word that is an ordinary word of a name rather than a name: in the project-name lists, a short form
    (Rly, Jn), or an English word misspelt ("Coonstruction"): its consonants are an English word's, or one letter
    off one of five letters or more. Such a word is translated, not kept."""
    if tt._DEVA.search(w):
        return False
    lw = w.lower()
    if lw in name_words() or lw in NAME_ABBR or lw in NAME_WORDS_HI:
        return True
    if len(w) < 6 or not fuzzy:
        return False
    sk = tt.skeleton(w)
    return len(sk) >= 5 and (sk in tt._en_skeletons() or any(v in tt._en_skeleton_deletes() for v in tt._deletes(sk)))


def _states_in(source: str, out: str, lang: str) -> set[str]:
    """The words of the state names of `source` that `out` writes as the site's reviewed strings do ("West Bengal" as
    পশ্চিমবঙ্গ, Paschimbanga): those are found, though their letters differ."""
    words: set[str] = set()
    st = state_strings().get(lang, {})
    o = unicodedata.normalize("NFC", out)
    for en, loc in st.items():
        if en in source and loc and (loc in o or loc.replace(" ", "") in o.replace(" ", "")):
            words |= set(re.findall(r"[A-Za-z]+", en))
    return words


def _name_problems(source: str, out: str, lang: str, may: set[str]) -> list[str]:
    pool = _pool(out, lang)
    kept = {w.upper() for w in _LATIN_WORD.findall(tt._undot(out))}
    states = _states_in(source, out, lang)

    def found(w: str) -> bool:
        if w.upper() in may and w.upper() in kept:
            return True  # a code kept in Latin letters
        if w in states:
            return True
        return _found(w, pool, lang)

    toks = tt.name_tokens(source)
    cut = len(source) >= 240 or source.rstrip().endswith(("…", "..."))
    lost = [w for i, w in enumerate(toks) if tt.skeleton(w) and not found(w) and not _ordinary(w)
            and not (cut and i == len(toks) - 1 and source.rstrip(" .…").endswith(w))
            and not (len(tt._unglue(w).split()) > 1 and all(tt._common(x) or found(x) for x in tt._unglue(w).split()))]
    return [f"names lost {lost[:4]}"] if lost else []


def _letters_found(acronym: str, out: str, lang: str) -> bool:
    """A short form written with the language's letter names ("CC" as সিসি / સીસી / சிசி, "DPR" as ডিপিআর): its
    letters as Hindi names them (tender_titles.deva_letters), compared by consonants with a word of the output."""
    if not acronym.isalpha():
        return False
    want = _cons(tt.deva_letters(acronym), lang)
    toks = [_cons(t, lang) for t in _deva_tokens(to_deva(out)) if tt._DEVA.search(t)]
    if len(want) < 2:
        return bool(want) and want in toks  # one letter: a word of its own ("R." as आर.)
    joined = "".join(toks)
    return any(t.startswith(want) for t in toks) or want in joined


def _cons(s: str, lang: str) -> str:
    """The consonants of a Devanagari text, every one (no doubles merged), as `fold` reads them."""
    c = "".join(tt._DEVA_CONS.get(ch, "") for ch in unicodedata.normalize("NFD", s) if ch != "़")
    if lang == "ta":
        c = c.translate(str.maketrans("gjsdb", "kcctp"))
    elif lang == "bn":
        c = c.replace("v", "b")
    return c


def check_name(source: str, out: str | None, lang: str) -> list[str]:
    """Why `out` may not stand for the name `source` in `lang`; [] when it may."""
    if not out or not out.strip():
        return ["empty"]
    probs = []
    may, must = _codes(source)
    probs += _script_problems(out, lang, may)
    probs += _number_problems(source, out)
    if nh_codes(source) != nh_codes(out):
        probs.append(f"road numbers {sorted(nh_codes(source).elements())} -> {sorted(nh_codes(out).elements())}")
    have = {w.upper() for w in _LATIN_WORD.findall(tt._undot(out))}
    lost = sorted(a for a in must - have if not _letters_found(a, out, lang))
    if lost:
        probs.append(f"codes lost {lost[:4]}")
    probs += _name_problems(source, out, lang, may)
    if names.PERSON_REMOVED in out:
        probs.append("name removed")
    lo, ld = len(source), len(out)
    if ld > 3 * lo + 30 or ld < 0.3 * lo:
        probs.append("length")
    if ("…" in source) != ("…" in out):
        probs.append("cut")
    if re.search(r"\d\s*(?:st|nd|rd|th)(?![A-Za-z])", tt._undot(out), re.I):
        probs.append("latin ordinal")  # "2nd call": the language writes the ordinal with its own ending
    return probs


_PLACE_TAIL = re.compile(r"\s*\((SC|ST)\)\s*$")


def check_place(source: str, out: str | None, lang: str) -> list[str]:
    """Why `out` may not stand for the place `source` in `lang`: the language's letters only (a constituency keeps its
    "(SC)" / "(ST)"), every name word found again by its consonants, nothing much added."""
    if not out or not out.strip():
        return ["empty"]
    base, tail = _PLACE_TAIL.sub("", source), _PLACE_TAIL.search(source)
    o = out
    if tail:
        if not o.rstrip().endswith(f"({tail.group(1)})"):
            return ["reserved seat mark"]
        o = _PLACE_TAIL.sub("", o)
    probs = _script_problems(o, lang, set())
    probs += _number_problems(base, o)
    # (a place's words are compared without the misspelling guess of `_ordinary`: "Parganas" is a name here)
    toks = [w for w in tt._tokens(base) if not tt._common(w) and not _ordinary(w, fuzzy=False)] or tt._tokens(base)
    pool = _pool(o, lang)
    lost = [w for w in toks if tt.skeleton(w) and not _found(w, pool, lang)]
    if lost:
        probs.append(f"names lost {lost[:3]}")
    so = fold(tt.skeleton(re.sub(r"\W", "", base)), lang)
    sd = fold("".join(tt.skeleton(t) for t in _deva_tokens(to_deva(o))), lang)
    if len(sd) > 2 * len(so) + 4:
        probs.append("added")
    return probs


def check_title(official: str, source: str, out: str | None, lang: str) -> list[str]:
    """Why `out` may not stand for a tender title in `lang`. `source` is what was translated (the readable English or
    Hindi title, withheld names marked). Hindi goes through tender_titles.problems against the official title (the
    check of the Hindi rewrites); the other languages through the name check against the source, plus the marker."""
    if not out or not out.strip():
        return ["empty"]
    if out.count(MARK) != (official or "").count(MARK) or out.count(MARK) != (source or "").count(MARK):
        return ["marker"]
    if lang == "hi":
        # the check of the Hindi rewrites (tender_titles.problems), against what was translated: the readable English
        # title (itself checked against the official one), or the official title; and, as for the other languages, no
        # English word left in Latin letters ("R. wall", found by the check of 07-Dec-2026) and no Latin ordinal
        probs = tt.problems(source, out, "hi")
        probs += [p for p in _script_problems(out, "hi", _codes(source)[0]) if p.startswith("latin")]
        if re.search(r"\d\s*(?:st|nd|rd|th)(?![A-Za-z])", tt._undot(out), re.I):
            probs.append("latin ordinal")
        return probs
    probs = check_name(source, out, lang)
    return [p for p in probs if p != "cut"]


# ------------------------------------------------------------------------------------------------ what is wanted
_NAME_FILES = {  # export file -> the kind of thing its rows name
    "projects.min.json": "highway project", "rail/projects.min.json": "rail project",
    "metro/lines.min.json": "metro line", "corridors.min.json": "road corridor",
    "sh/projects.min.json": "state highway project", "cr/projects.min.json": "city road project",
    "sx/projects.min.json": "state expressway project",
}


def is_cut(text: str) -> bool:
    """A text the source cut short ("… Pune Metro Rail Proj…"): its translation would have to guess the rest or move
    the cut, so it stays in English (the independent check of 06-Dec-2026 found four such translations wrong)."""
    return (text or "").rstrip().endswith(("…", "..."))


def corridor_short(name: str) -> str:
    """The corridor's short name as the site's package titles use it (app/scripts/prepare-views.mjs corridorShort):
    without a trailing "(NH-…)" and an unclosed bracket."""
    s = re.sub(r"\s*\((?:NH|NE|SH)[-\s]?[^)]*\)\s*$", "", str(name or ""), flags=re.I).strip()
    if s.count("(") > s.count(")"):
        s = s[: s.rfind("(")].strip()
    return s


def _place(out: dict, name, kind: str, state=None, weight: int = 1) -> None:
    """Note a place; its state is voted on (`_settle`): a border project lists its neighbours' districts and seats too."""
    if isinstance(name, str) and name.strip() and not re.fullmatch(r"[\W\d_]+", name):
        n = name.strip()
        cur = out.setdefault(n, {"kind": kind, "state": None, "_votes": Counter()})
        if isinstance(state, str) and state:
            cur["_votes"][state] += weight


def _settle(out: dict) -> dict:
    """Each place's state: the one most of its rows give (the tender lists and the map's towns, which name a place's
    own state, count ten times); a tie goes to a state whose name is in the place's ("North East Delhi")."""
    for n, cur in out.items():
        votes = cur.pop("_votes", None) or Counter()
        if votes:
            cur["state"] = max(votes, key=lambda st: (votes[st], st.split()[0].lower() in n.lower()))
    return out


def collect(files: dict) -> dict:
    """{"place": {text: {kind, state}}, "name": {text: {kind, state}}, "title": {source: {official, lang, ids}}} from
    the export's files (rel path -> object), as they will be written: every place and name the pages print, every
    tender title they show."""
    places: dict[str, dict] = {}
    nms: dict[str, dict] = {}

    def rows(rel):
        o = files.get(rel)
        return o.get("rows", []) if isinstance(o, dict) else []

    for rel, kind in _NAME_FILES.items():
        for r in rows(rel):
            st = r.get("state") if isinstance(r.get("state"), str) else ((r.get("states") or [None])[0])
            if isinstance(r.get("name"), str) and r["name"].strip() and not is_cut(r["name"]):
                nms.setdefault(r["name"].strip(), {"kind": kind, "state": st})
            if rel == "corridors.min.json" and isinstance(r.get("name"), str):
                short = corridor_short(r["name"])
                if short and short != r["name"]:
                    nms.setdefault(short, {"kind": kind, "state": st})
            if isinstance(r.get("corridor_name"), str) and r["corridor_name"].strip():
                nms.setdefault(r["corridor_name"].strip(), {"kind": "road corridor", "state": st})
                short = corridor_short(r["corridor_name"])
                if short and short != r["corridor_name"]:
                    nms.setdefault(short, {"kind": "road corridor", "state": st})
            for s in r.get("states") or []:
                _place(places, s, "state")
            _place(places, r.get("state"), "state")
            # a district or seat of a row over several states is not known to be in the first one: no vote
            one = st if len({x for x in (r.get("states") or []) if isinstance(x, str)} | ({r["state"]} if isinstance(
                r.get("state"), str) else set())) <= 1 else None
            for d in r.get("districts") or []:
                _place(places, d, "district", one)
            for c in r.get("constituencies") or []:
                _place(places, c, "Lok Sabha constituency", one)
            if rel == "metro/lines.min.json":
                _place(places, r.get("city"), "metro city", st)
    # tenders: the states' and districts' names of the tender lists
    idx = files.get("tenders/index.json")
    if isinstance(idx, dict):
        for s in idx.get("states") or []:
            _place(places, s.get("name") or s.get("state"), "state")
            for d in s.get("districts") or []:
                _place(places, d.get("name") if isinstance(d, dict) else d, "district", s.get("name") or s.get("state"),
                       10)
    for rel, o in files.items():
        if rel.startswith("tenders/") and rel.count("/") == 1 and rel != "tenders/index.json" and isinstance(o, dict):
            for r in o.get("rows") or []:
                _place(places, r.get("district"), "district", r.get("state"), 10)
    # metro contract awards: the work each one is for (as the corporation's awarded-tenders page writes it)
    aw = files.get("metro/awards.json")
    if isinstance(aw, dict):
        for r in aw.get("rows") or []:
            if isinstance(r.get("what"), str) and r["what"].strip() and not is_cut(r["what"]):
                nms.setdefault(r["what"].strip(), {"kind": "metro contract awarded", "state": None})
    m = files.get("metro/index.json")
    if isinstance(m, dict):
        for c in m.get("cities") or []:
            _place(places, c.get("city") or c.get("name"), "metro city", c.get("state"))
    geo = _geo(files.get("geo/places.geojson"))
    if isinstance(geo, dict):
        for f in geo.get("features") or []:
            p = f.get("properties") or {}
            _place(places, p.get("name"), "city or town", p.get("state"), 10)
    return {"place": _settle(places), "name": nms, "title": tender_sources(files)}


def _geo(o):
    """A GeoJSON file of the export: as written (bytes, citizen_export) or read back (a dict)."""
    if isinstance(o, (bytes, bytearray)):
        try:
            return json.loads(o)
        except ValueError:
            return None
    return o


def _tender_objects(files: dict) -> Iterable[dict]:
    """Every tender-like object of the export with a title (rows of the tender lists, most-extended lists, project
    cards' tender histories, the detail files)."""
    def walk(o):
        if isinstance(o, dict):
            if isinstance(o.get("title"), str) and "title_plain" in o:
                yield o
            for v in o.values():
                if isinstance(v, (dict, list)):
                    yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)

    for rel, o in files.items():
        if isinstance(o, (dict, list)) and (rel.startswith("tenders/") or rel.startswith("projects/")
                                            or rel.startswith("nh/") or rel.startswith("metro/")
                                            or rel.startswith("rail/") or rel.startswith("sh/") or rel.startswith("cr/")):
            yield from walk(o)


def title_source(official: str, plain: dict | None) -> tuple[str, str] | None:
    """(text to translate, its language) for a tender title as exported: the readable English title, else the official
    one when it is English; for a title written in Hindi its Hindi form (readable, else the official Devanagari)."""
    plain = plain if isinstance(plain, dict) else {}
    if not official:
        return None
    if tt.hindi_origin(official):
        if plain.get("hi"):
            return plain["hi"], "hi"
        if tt._DEVA.search(official):
            return official, "hi"
        return None  # Hindi in Latin letters with no checked Hindi form: left in English
    return (plain.get("en") or official), "en"


def tender_sources(files: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for o in _tender_objects(files):
        src = title_source(o["title"], o.get("title_plain"))
        if not src or is_cut(src[0]):
            continue
        text, lang = src
        tp = o.get("title_plain") if isinstance(o.get("title_plain"), dict) else {}
        # Hindi: only where tender_titles made no checked Hindi title, and not for a title written in Hindi (shown as
        # published on the Hindi pages)
        need = [l for l in TITLE_LANGS if l != "hi" or not (tp.get("hi") or lang == "hi")]
        cur = out.setdefault(text, {"official": o["title"], "lang": lang, "langs": set()})
        cur["langs"] |= set(need)
        if tp.get("hi") and tp["hi"] != text:
            cur.setdefault("hi_ref", tp["hi"])  # the checked Hindi title: how its names sound (translator, judge)
    return out


# ------------------------------------------------------------------------------------------------ the store
def load(conn, kind: str | None = None) -> dict[tuple[str, str, str], dict]:
    """{(kind, source hash, lang): row}: an official name first, else the Claude Code row (CC_VERSION), else the
    newest row of this prompt version, else the newest of any. The other rows of the key follow in that order under
    "_alts": `choose` shows the first that passes its check and its judge."""
    from sqlalchemy import select
    t = db.name_translations
    q = select(t)
    if kind:
        q = q.where(t.c.kind == kind)
    rows: dict[tuple, list] = {}
    for r in conn.execute(q):
        k = (r.kind, r.source_hash, r.lang)
        rank = (r.origin != "model", r.prompt_version == CC_VERSION, r.prompt_version == PROMPT_VERSION.get(r.kind),
                r.created_at or "")
        rows.setdefault(k, []).append((rank, dict(r._mapping)))
    out = {}
    for k, lst in rows.items():
        lst.sort(key=lambda x: x[0], reverse=True)
        best = lst[0][1]
        if len(lst) > 1:
            best["_alts"] = [x[1] for x in lst[1:]]
        out[k] = best
    return out


def _store(engine, rows: list[dict]) -> None:
    if not rows:
        return
    with engine.begin() as conn:
        db.upsert(conn, db.name_translations, rows, ["kind", "source_hash", "lang", "prompt_version"],
                  ["source", "text", "origin", "ref", "model", "input_tokens", "output_tokens", "batch_id",
                   "created_at"])


# ------------------------------------------------------------------------------------------------ official names
LGD_URL = "https://lgdirectory.gov.in/webservices/lgdws/"


def _lgd_norm(s: str) -> str:
    return re.sub(r"[^a-z]", "", (s or "").lower())


LGD_EVERY_DAYS = 7  # the directory changes rarely (a new or renamed district): read at most weekly


def lgd_due(engine, every_days: float = LGD_EVERY_DAYS) -> bool:
    """Whether the Local Government Directory is due to be read again (never read, or last read `every_days` ago)."""
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import func, select
    t = db.name_translations
    with engine.connect() as conn:
        last = conn.execute(select(func.max(t.c.created_at)).where(t.c.origin == "lgd")).scalar()
    if not last:
        return True
    try:
        when = datetime.fromisoformat(last)
    except ValueError:
        return True
    when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - when >= timedelta(days=every_days)


def fetch_lgd(engine, *, store: bool = True, client=None, log: Callable[[str], None] = print) -> dict:
    """Districts' names in their state's language from the Local Government Directory (web service districtList, one
    POST per state through the polite client: robots.txt, the project's user agent, >= 2.5 s apart; no login, no
    captcha). Kept: a name in the script of the language the state writes in (STATE_LANG), stored as an official place
    name (origin "lgd") for that language only."""
    from .http import PoliteClient
    own = client is None
    client = client or PoliteClient("lgd", store=store, engine=engine if store else None)
    try:
        states = json.loads(client.post(LGD_URL + "stateList", data={"outputFormat": "json"}).text)
        rows, seen = [], 0
        now = db.now_iso()
        for s in states:
            name = _canon_state(s.get("stateNameEnglish") or "")
            lang = STATE_LANG.get(name)
            if not lang:
                continue
            try:
                ds = json.loads(client.post(LGD_URL + "districtList",
                                            data={"stateCode": s["stateCode"], "outputFormat": "json"}).text)
            except Exception as exc:  # noqa: BLE001 - one state's list missing: the others still count
                log(f"[i18n] LGD districts of {name}: {type(exc).__name__}: {str(exc)[:120]}")
                continue
            for d in ds:
                seen += 1
                en = (d.get("districtNameEnglish") or "").strip()
                loc = unicodedata.normalize("NFC", re.sub(r"\s+", " ", d.get("districtNameLocal") or "").strip())
                if not en or not loc or not all(script_of(ch) in (SCRIPT[lang], None) for ch in loc) \
                        or not any(script_of(ch) == SCRIPT[lang] for ch in loc) or re.search(r"[A-Za-z]", loc):
                    continue
                rows.append({"kind": "place", "source_hash": text_hash(_lgd_norm(en)), "lang": lang,
                             "prompt_version": "lgd", "source": en, "text": loc, "origin": "lgd",
                             "ref": f"LGD district code {d.get('districtCode')}, {name}", "model": None,
                             "input_tokens": 0, "output_tokens": 0, "batch_id": None, "created_at": now})
    finally:
        if own:
            client.close()
    _store(engine, rows)
    return {"states": len(states), "districts_read": seen, "kept": len(rows)}


def _canon_state(s: str) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    fix = {"Jammu And Kashmir": "Jammu and Kashmir", "Andaman And Nicobar Islands": "Andaman and Nicobar Islands",
           "The Dadra And Nagar Haveli And Daman And Diu": "Dadra and Nagar Haveli and Daman and Diu"}
    return fix.get(s, s)


@lru_cache(maxsize=1)
def state_strings() -> dict[str, dict[str, str]]:
    """{lang: {English state name: the language's}} from the site's reviewed strings (state_name)."""
    try:
        en = json.loads((STRINGS_DIR / "en.json").read_text(encoding="utf-8")).get("state_name") or {}
    except (OSError, ValueError):
        return {}
    out = {}
    for lang in LANGS:
        try:
            loc = json.loads((STRINGS_DIR / f"{lang}.json").read_text(encoding="utf-8")).get("state_name") or {}
        except (OSError, ValueError):
            continue
        out[lang] = {en[k]: loc[k] for k in en if loc.get(k)}
    return out


# ------------------------------------------------------------------------------------------------ prompts
_EXAMPLE_NAME = ("4L of Moradabad – Bareilly section of NH-24 from km 149.25 to km 271.05", {
    "hi": "NH-24 के मुरादाबाद – बरेली खंड का 4-लेन, किमी 149.25 से किमी 271.05 तक",
    "bn": "NH-24-এর মোরাদাবাদ – বেরেলি অংশের 4-লেন, কিমি 149.25 থেকে কিমি 271.05",
    "mr": "NH-24 वरील मुरादाबाद – बरेली टप्प्याचे 4-पदरीकरण, किमी 149.25 ते किमी 271.05",
    "te": "NH-24 లోని మొరాదాబాద్ – బరేలీ సెక్షన్ 4-లేన్, కి.మీ 149.25 నుండి కి.మీ 271.05 వరకు",
    "ta": "NH-24 இல் மொராதாபாத் – பரேலி பகுதி 4-வழிச்சாலை, கி.மீ 149.25 முதல் கி.மீ 271.05 வரை",
    "gu": "NH-24 પર મુરાદાબાદ – બરેલી વિભાગનું 4-લેન, કિમી 149.25 થી કિમી 271.05",
})

SYSTEM_NAME = """You translate the names of Indian road, rail and metro projects into Hindi (hi), Bengali (bn), Marathi \
(mr), Telugu (te), Tamil (ta) and Gujarati (gu). The names are official titles from government lists (NHAI, the road \
ministry, the railways, metro corporations, state road agencies). Readers see your translation as the project's name \
on a page in their language, with the official English name beside it. A program checks every translation against \
the English name and throws away any that breaks a rule, so follow them exactly.

1. Numbers: keep every number exactly as written, in the digits 0-9: km and chainage (Km 13.700, 12+300, 0.000), \
package and contract numbers, lane counts (4L is a 4-lane road: write the digit 4), phase numbers, years. Do not \
round, convert, drop, add or spell out a number, and do not use the language's own digits. A number the English \
writes in words is written in digits too: four lane / four laning = 4-lane, second = 2nd, fourth = 4th. An ordinal \
is a digit with the language's ending (3rd line: 3री लाइन, 3য় লাইন, 3వ లైన్, 3-வது பாதை, 3જી લાઇન).
2. Road numbers stay in Latin letters exactly as written: NH-24, NH 530B, SH-17, NE-4, old NH-2.
3. Codes stay exactly as written, in Latin letters: package and contract ids (Pkg-II-B is package II-B: keep II-B; \
ABP-I, LMNHP-EW-II (WB)-4, GTRIP/4, OMT-27A, AS-06), Roman numerals (Phase II, Package IV), and every abbreviation in \
capitals (EPC, HAM, BOT, TOT, ROB, RUB, RRTS, DFC, HSR, NHAI, MMRDA, UP). Never translate, expand or drop them. Only \
these may be written in the language's words instead: 2L / 4L / 6L / 8L (2-, 4-, 6-, 8-lane: keep the digit), PS \
(paved shoulder), Km / Kms (km: write it in the language's script), Pkg (package), Sec (section), Ch. (chainage), No. \
(number).
4. Places (cities, towns, villages, rivers, districts, states, stations, junctions): write each in the language's \
script as it is said, in the spelling that language's newspapers use (Gorakhpur: गोरखपुर, গোরখপুর, గోరఖ్‌పూర్, \
கோரக்பூர், ગોરખપુર). Never translate what a place name means, never replace it with another or a newer name \
(Allahabad stays Allahabad: इलाहाबाद), never drop or add a place. A person's name that is part of a road's or \
place's name is written the same way.
5. Translate the ordinary words (section, bypass, widening, construction, rehabilitation, upgradation, bridge, \
expressway, corridor, new line, doubling, gauge conversion, metro, line, phase, from … to …, connecting, including) \
into plain words of the language; a borrowed word the language commonly uses may stay as that language writes it \
(बाईपास, एक्सप्रेसवे, মেট্রো). Fix obvious misspellings of ordinary words (Coonstruction, Packege), never of names.
6. Keep the meaning and the order of the places; add nothing (no state, district, purpose, length or explanation) \
and leave nothing out. A name cut off with "…" is translated as far as it goes and ends with "…". Write it as a \
name, not as a sentence. No English word may stay in Latin letters except the road numbers and codes of rules 2 and 3.

Example: "{EX_SRC}" ->
{EX_OUT}

Return JSON {"items": [{"id": <the name's number>, "hi": "...", "bn": "...", "mr": "...", "te": "...", "ta": "...", \
"gu": "..."}]}, one item per name, in order."""

SYSTEM_PLACE = """You write Indian place names in Hindi (hi), Bengali (bn), Marathi (mr), Telugu (te), Tamil (ta) and \
Gujarati (gu) script, for the pages of a public website in those languages. Each place comes with what it is (a \
district, a city or town, a Lok Sabha constituency, a state) and its state.

- Write the name as it is said, in the spelling commonly used in that language (newspapers, government signboards). \
For a place in a state that speaks the language, use the state's own spelling (Pune in Marathi: पुणे; Madurai in Tamil: \
மதுரை; Warangal in Telugu: వరంగల్).
- Transliterate. Never translate what the name means, never replace it with another, older or newer name (Gurgaon \
stays Gurgaon: गुड़गांव; Allahabad stays इलाहाबाद), never add a word such as "district" or "city".
- A direction or word that is part of the name is written as the language says it (North Goa: उत्तर गोवा; Paschim \
Champaran: पश्चिम चंपारण; Kanpur Nagar: कानपुर नगर). Digits stay 0-9 (24 Parganas: 24 পরগনা).
- A constituency's "(SC)" or "(ST)" is copied as it is, in Latin letters, at the end.
- Only the language's own letters, no Latin letters.

Return JSON {"items": [{"id": <the place's number>, "hi": "...", "bn": "...", "mr": "...", "te": "...", "ta": "...", \
"gu": "..."}]}, one item per place, in order."""

SYSTEM_TITLE = """You translate the titles of Indian government tenders (road, bridge, building, metro and rail works) \
from English or Hindi into the languages asked for: Hindi (hi), Bengali (bn), Marathi (mr), Telugu (te), Tamil (ta), \
Gujarati (gu). Ordinary readers see your translation as the tender's title, with the official title beside it. A \
program checks every translation against the source and throws away any that breaks a rule, so follow them exactly.

1. Numbers: keep every number exactly as written, in the digits 0-9 (lengths, km and chainage such as 7.175, 12+300, \
2/2, ward, road, house, lot and package numbers, counts such as 02, years such as 2026-27, amounts, ids). Do not round, \
convert, reformat, drop, repeat or add a number, never use the language's own digits, never spell a number in words. \
A number the source writes in words is written in digits too (four-lane: 4-lane; second: 2nd; third call: 3rd call, \
each in the language's words).
2. Names of places, villages, roads, rivers, schemes, offices, institutions, temples and the people's names that are \
part of a place's name: write each in the language's script as it is said. Never translate what a name means, never \
replace, shorten, explain, drop or add a name.
3. "[name withheld]" stands for a private person's name: copy it exactly, in Latin letters, as often as it appears.
4. Abbreviations and codes stay exactly as written, in Latin letters: NH, SH, MDR, ODR, PWD, CC, RCC, PCC, BT, ROB, \
RUB, FOB, DGPS, BOQ, EPC, HAM, PMGSY, SITC, KNT, R/R, W-25, Sl.No. and every other one. Only "km" may be written in the \
language's script.
5. Say exactly the kind of work the source says (a survey is not construction, a repair is not construction, \
maintenance is not repair), keep "from A to B", "via", "near", "in front of", "up to X's house" and the order of the \
places as the source has them. Add nothing: no district, state, purpose, length or kind of work. A title cut off with \
"..." stays cut off.
6. Plain, natural words of the language, as a title (not a sentence starting with "This tender"). A borrowed word the \
language commonly uses (रोड, কালভার্ট) may stay as that language writes it. No English word may stay in Latin \
letters except the codes and abbreviations of rule 4 and "[name withheld]": translate or transliterate every other \
word (call, lot, road, block, enterprises).

Return JSON {"items": [{"id": <the title's number>, "<lang>": "...", ...}]} with exactly the languages asked for, one \
item per title, in order."""


def system_prompt(kind: str) -> str:
    if kind == "name":
        src, out = _EXAMPLE_NAME
        return (SYSTEM_NAME.replace("{EX_SRC}", src)
                .replace("{EX_OUT}", "\n".join(f'  {k}: "{v}"' for k, v in out.items())))
    return SYSTEM_PLACE if kind == "place" else SYSTEM_TITLE


def user_prompt(kind: str, items: list[tuple[str, dict]], langs: tuple[str, ...]) -> str:
    if kind == "place":
        lines = [f"{i}. {t} ({c.get('kind')}{', ' + c['state'] if c.get('state') else ''})" for i, (t, c) in enumerate(items, 1)]
        return "Write these places:\n" + "\n".join(lines)
    if kind == "name":
        lines = [f"{i}. {t}  [{c.get('kind')}{', ' + c['state'] if c.get('state') else ''}]" for i, (t, c) in enumerate(items, 1)]
        return "Translate these names (the kind of project and its state in brackets are context, not part of the name):\n" + "\n".join(lines)
    head = f"Translate these tender titles into: {', '.join(f'{LANG_NAMES[l]} ({l})' for l in langs)}.\n"
    return head + "\n".join(f"{i}. {t}" for i, (t, c) in enumerate(items, 1))


def schema(langs: tuple[str, ...]) -> dict:
    props = {"id": {"type": "integer"}, **{l: {"type": "string"} for l in langs}}
    return {"type": "object", "properties": {"items": {"type": "array", "items": {
        "type": "object", "properties": props, "required": ["id", *langs], "additionalProperties": False}}},
        "required": ["items"], "additionalProperties": False}


def request_params(kind: str, items: list[tuple[str, dict]], langs: tuple[str, ...], model: str) -> dict:
    p = dict(model=model, max_tokens=16000,
             system=[{"type": "text", "text": system_prompt(kind), "cache_control": {"type": "ephemeral"}}],
             messages=[{"role": "user", "content": user_prompt(kind, items, langs)}],
             output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema(langs)}})
    if model.startswith("claude-haiku"):
        p["thinking"] = {"type": "disabled"}
    elif model.startswith("claude-sonnet-5-5"):
        p["thinking"] = {"type": "between_tools"}  # no thinking (there are no tools): Sonnet 5.5 refuses "disabled"
    return p


def parse_items(text: str, n: int, langs: tuple[str, ...], redact: bool = True) -> dict[int, dict]:
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    out = {}
    for it in data.get("items") or []:
        try:
            i = int(it.get("id")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < n and i not in out:
            # a titled person's name is taken out of a tender title's translation (names.redact_people, as for the
            # Hindi rewrites); names of projects and places are public names the check compares with the source
            red = names.redact_people if redact else (lambda x: x)
            out[i] = {l: unicodedata.normalize("NFC", red(str(it.get(l) or "")).strip()) for l in langs}
    return out


# ------------------------------------------------------------------------------------------------ pending + run
def pending(engine, wanted: dict, kinds: Iterable[str] = ("place", "name", "title"),
            limit: int | None = None) -> list[tuple[str, str, dict, tuple[str, ...]]]:
    """[(kind, text, context, languages still wanted)]: texts with no row of this prompt version in some language
    (and no official name in it)."""
    with engine.connect() as conn:
        have = load(conn)
    st = state_strings()
    out = []
    for kind in kinds:
        n = 0
        for text, ctx in (wanted.get(kind) or {}).items():
            langs = tuple(ctx.get("langs") or LANGS) if kind == "title" else LANGS
            h = _key_hash(kind, text)
            miss = []
            for l in langs:
                r = have.get((kind, h, l))
                if kind == "place" and (st.get(l, {}).get(text) or (have.get(("place", text_hash(_lgd_norm(text)), l)) or {}).get("origin") == "lgd"):
                    continue
                if r is None or (r["origin"] == "model" and r["prompt_version"] != PROMPT_VERSION[kind]):
                    miss.append(l)
            if miss:
                out.append((kind, text, ctx, tuple(l for l in LANGS if l in miss)))
                n += 1
                if limit and n >= limit:
                    break
    return out


def _key_hash(kind: str, text: str) -> str:
    return text_hash(text)


# rough tokens per item, measured on the sample run of 06-Dec-2026 (input incl. the request's share of the prompt;
# output for every language asked)
EST_TOKENS = {"place": (50, 90), "name": (240, 420), "title": (170, 590)}


def _price(model: str) -> tuple[float, float]:
    from .llm import PRICES
    return PRICES.get(model, (0.0, 0.0))


def plan_requests(todo: list[tuple[str, str, dict, tuple[str, ...]]]) -> list[dict]:
    """Requests: items of one kind asking the same languages, PER_REQUEST[kind] to a request."""
    by: dict[tuple, list] = {}
    for kind, text, ctx, langs in todo:
        by.setdefault((kind, langs if kind == "title" else LANGS), []).append((text, ctx))
    out = []
    for (kind, langs), items in by.items():
        n = PER_REQUEST[kind]
        for i in range(0, len(items), n):
            out.append({"kind": kind, "langs": langs, "model": MODEL[kind], "items": items[i:i + n]})
    return out


def estimate_usd(plan: list[dict], batch: bool) -> float:
    total = 0.0
    for r in plan:
        pin, pout = _price(r["model"])
        ein, eout = EST_TOKENS[r["kind"]]
        share = len(r["langs"]) / len(LANGS)
        total += len(r["items"]) * (ein * pin + eout * share * pout) / 1e6
    return total * (0.5 if batch else 1.0)


def _new_stats(n: int) -> dict:
    return {"pending": n, "sent": 0, "stored": 0, "requests": 0, "failed_requests": 0, "by_model": {},
            "cost_usd": 0.0, "batch": None, "stopped": None}


def _tally(stats: dict, model: str, usage, batch: bool) -> None:
    m = stats["by_model"].setdefault(model, {"requests": 0, "input_tokens": 0, "output_tokens": 0,
                                             "cache_read_tokens": 0, "cache_write_tokens": 0})
    inp = int(getattr(usage, "input_tokens", 0) or 0)
    out = int(getattr(usage, "output_tokens", 0) or 0)
    cr = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
    cw = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
    m["requests"] += 1
    m["input_tokens"] += inp
    m["output_tokens"] += out
    m["cache_read_tokens"] += cr
    m["cache_write_tokens"] += cw
    pin, pout = _price(model)
    usd = (inp * pin + out * pout + cr * pin * 0.1 + cw * pin * 1.25) / 1e6
    stats["cost_usd"] = round(stats["cost_usd"] + usd * (0.5 if batch else 1.0), 6)


def _rows_for(req: dict, items: dict[int, dict], usage, batch_id: str | None) -> list[dict]:
    n = max(1, len(items))
    inp = int(getattr(usage, "input_tokens", 0) or 0) + int(getattr(usage, "cache_read_input_tokens", 0) or 0)
    out = int(getattr(usage, "output_tokens", 0) or 0)
    now = db.now_iso()
    rows = []
    for i, it in items.items():
        text, _ = req["items"][i]
        for l in req["langs"]:
            if it.get(l):
                rows.append({"kind": req["kind"], "source_hash": _key_hash(req["kind"], text), "lang": l,
                             "prompt_version": PROMPT_VERSION[req["kind"]], "source": text, "text": it[l],
                             "origin": "model", "ref": None, "model": req["model"],
                             "input_tokens": inp // n // len(req["langs"]), "output_tokens": out // n // len(req["langs"]),
                             "batch_id": batch_id, "created_at": now})
    return rows


def client_from_env():
    return tt.client_from_env()


def translate_pending(engine, wanted: dict, *, client=None, budget_usd: float = 0.5, use_batch: bool | None = None,
                      kinds: Iterable[str] = ("place", "name", "title"), limit: int | None = None, workers: int = 4,
                      poll_s: float = 30.0, max_wait_s: float = 3 * 3600, state_dir: Path | None = None,
                      log: Callable[[str], None] = print) -> dict:
    """Send the texts that have no translation yet (this prompt version) to the model and store the answers; no more
    than `budget_usd` buys at the estimated rate. More than 40 requests (or `use_batch`) go through the Message Batches
    API; a small daily run is sent directly. Never raises for an API failure: the stats say what happened."""
    todo = pending(engine, wanted, kinds, limit)
    stats = _new_stats(len(todo))
    if not todo:
        return stats
    plan = plan_requests(todo)
    batch = use_batch if use_batch is not None else len(plan) > 40
    full = estimate_usd(plan, batch)
    if full > budget_usd:
        kept, spent = [], 0.0
        for req in sorted(plan, key=lambda r: {"name": 0, "place": 1, "title": 2}[r["kind"]]):
            c = estimate_usd([req], batch)
            if spent + c > budget_usd:
                continue
            kept.append(req)
            spent += c
        stats["stopped"] = (f"budget ${budget_usd:.2f} covers {sum(len(r['items']) for r in kept)} of {len(todo)} texts "
                            f"(estimate ${full:.2f} for all)")
        plan = kept
    if not plan:
        return stats
    try:
        client = client or client_from_env()
    except Exception as exc:  # noqa: BLE001 - no key: nothing sent, the pages show English
        stats["stopped"] = f"no client: {exc}"
        return stats
    try:
        if batch:
            _run_batch(engine, client, plan, stats, poll_s, max_wait_s, state_dir, log)
        else:
            _run_direct(engine, client, plan, stats, workers, log)
    except Exception as exc:  # noqa: BLE001 - never stop the export for the API
        stats["stopped"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        log(f"[i18n] stopped: {stats['stopped']}")
    return stats


def _one(client, req: dict):
    try:
        resp = client.messages.create(**request_params(req["kind"], req["items"], req["langs"], req["model"]))
    except Exception as exc:  # noqa: BLE001
        return None, None, f"{type(exc).__name__}: {str(exc)[:160]}"
    if resp.stop_reason != "end_turn":
        return None, resp.usage, f"stop_reason {resp.stop_reason}"
    text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
    items = parse_items(text, len(req["items"]), req["langs"], redact=req["kind"] == "title")
    return (items or None), resp.usage, (None if items else "no items")


def _run_direct(engine, client, plan, stats, workers, log):
    from concurrent.futures import ThreadPoolExecutor

    def run(req, split=True):
        items, usage, err = _one(client, req)
        out = [(req, items, usage, err)]
        if err and split and len(req["items"]) > 1:
            h = len(req["items"]) // 2
            out += run({**req, "items": req["items"][:h]}, False) + run({**req, "items": req["items"][h:]}, False)
        return out

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for results in ex.map(run, plan):
            for req, items, usage, err in results:
                stats["requests"] += 1
                if usage is not None:
                    _tally(stats, req["model"], usage, False)
                if err:
                    stats["failed_requests"] += 1
                    log(f"[i18n] {req['kind']} {req['model']}: {len(req['items'])} items: {err}")
                    continue
                stats["sent"] += len(req["items"])
                rows = _rows_for(req, items, usage, None)
                _store(engine, rows)
                stats["stored"] += len(rows)


def _state_file(state_dir: Path | None, batch_id: str) -> Path:
    d = Path(state_dir or config.DATA_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d / f"i18n-{batch_id}.json"


def _plain(o):
    """A request plan as JSON can hold it (the items' context carries a set of languages)."""
    if isinstance(o, dict):
        return {k: _plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_plain(v) for v in o]
    if isinstance(o, set):
        return sorted(o)
    return o


def save_plan(state_dir: Path | None, batch_id: str, by_id: dict) -> Path:
    p = _state_file(state_dir, batch_id)
    p.write_text(json.dumps({"batch": batch_id, "prompt_version": PROMPT_VERSION, "requests": _plain(by_id)},
                            ensure_ascii=False), encoding="utf-8")
    return p


def _run_batch(engine, client, plan, stats, poll_s, max_wait_s, state_dir, log):
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request

    by_id = {f"n{i:05d}": r for i, r in enumerate(plan)}
    reqs = [Request(custom_id=cid, params=MessageCreateParamsNonStreaming(
        **request_params(r["kind"], r["items"], r["langs"], r["model"]))) for cid, r in by_id.items()]
    b = client.messages.batches.create(requests=reqs)
    stats["batch"] = b.id
    save_plan(state_dir, b.id, by_id)
    log(f"[i18n] batch {b.id}: {len(reqs)} requests, {sum(len(r['items']) for r in plan)} texts")
    t0 = time.monotonic()
    while True:
        b = client.messages.batches.retrieve(b.id)
        if b.processing_status == "ended":
            break
        if time.monotonic() - t0 > max_wait_s:
            stats["stopped"] = f"batch {b.id} still running after {max_wait_s:.0f}s: `tracker i18n collect {b.id}`"
            return
        time.sleep(poll_s)
    collect_batch(engine, client, b.id, stats, state_dir, log)


def collect_batch(engine, client, batch_id: str, stats: dict | None = None, state_dir: Path | None = None,
                  log: Callable[[str], None] = print) -> dict:
    stats = stats if stats is not None else _new_stats(0)
    plan = json.loads(_state_file(state_dir, batch_id).read_text(encoding="utf-8"))["requests"]
    for res in client.messages.batches.results(batch_id):
        req = plan.get(res.custom_id)
        if req is None:
            continue
        req = {**req, "langs": tuple(req["langs"]), "items": [tuple(x) for x in req["items"]]}
        stats["requests"] += 1
        if res.result.type != "succeeded":
            stats["failed_requests"] += 1
            continue
        msg = res.result.message
        _tally(stats, req["model"], msg.usage, True)
        if msg.stop_reason != "end_turn":
            stats["failed_requests"] += 1
            log(f"[i18n] {res.custom_id}: stop_reason {msg.stop_reason}")
            continue
        text = next((b.text for b in msg.content if getattr(b, "type", "") == "text"), "")
        items = parse_items(text, len(req["items"]), req["langs"], redact=req["kind"] == "title")
        stats["sent"] += len(req["items"])
        if items:
            rows = _rows_for(req, items, msg.usage, batch_id)
            _store(engine, rows)
            stats["stored"] += len(rows)
        else:
            stats["failed_requests"] += 1
    return stats


# ------------------------------------------------------------------------------------------------ second attempts
REPAIR_MODEL = os.environ.get("I18N_MODEL_REPAIR", "claude-sonnet-5-5")


def refused(store: dict, wanted: dict, kinds: Iterable[str] = ("place", "name", "title"),
            keys: set[tuple[str, str, str]] | None = None) -> list[tuple[str, str, dict, str, str, list[str]]]:
    """[(kind, text, context, lang, stored translation, problems)]: the stored model translations the check refuses
    (or, with `keys`, those (kind, text, lang) whatever the check says: a translation a reviewer found wrong)."""
    out = []
    for kind in kinds:
        for text, ctx in (wanted.get(kind) or {}).items():
            langs = sorted(ctx.get("langs") or ()) if kind == "title" else LANGS
            for l in langs:
                r = store.get((kind, text_hash(text), l))
                if not r or r.get("origin") != "model" or not r.get("text"):
                    continue
                if keys is not None:
                    if (kind, text, l) in keys:
                        out.append((kind, text, ctx, l, r["text"], ["a reviewer found this translation wrong"]))
                    continue
                p = (check_place(text, r["text"], l) if kind == "place" else check_name(text, r["text"], l)
                     if kind == "name" else check_title(ctx["official"], text, r["text"], l))
                if p:
                    out.append((kind, text, ctx, l, r["text"], p))
    return out


def repair_prompt(kind: str, lang: str, items: list[tuple[str, str, list[str]]]) -> str:
    what = {"place": "place names", "name": "names", "title": "tender titles"}[kind]
    lines = [f"These {what} were translated into {LANG_NAMES[lang]} ({lang}), and a checker refused each translation "
             "for the reason given. Write a corrected translation of each source into "
             f"{LANG_NAMES[lang]}, following every rule above (copy every number, road number and code; write every "
             "name in the language's script; translate every other English word; add and drop nothing). Answer with "
             f'"{lang}" for each id.']
    for i, (src, prev, probs) in enumerate(items, 1):
        lines.append(f"{i}. source: {src}\n   refused: {prev}\n   reason: {'; '.join(probs)[:300]}")
    return "\n".join(lines)


def repair(engine, wanted: dict, *, client=None, budget_usd: float = 1.0, kinds: Iterable[str] = ("place", "name", "title"),
           keys: set[tuple[str, str, str]] | None = None, per_request: int = 10, workers: int = 4,
           log: Callable[[str], None] = print) -> dict:
    """Ask once more, with the checker's reasons, for each refused translation (or each in `keys`), with Sonnet; the
    answer replaces the stored one (same prompt version) and is checked like any other at export."""
    with engine.connect() as conn:
        store = load(conn)
    todo = refused(store, wanted, kinds, keys)
    stats = _new_stats(len(todo))
    if not todo:
        return stats
    by: dict[tuple[str, str], list] = {}
    for kind, text, ctx, l, prev, probs in todo:
        by.setdefault((kind, l), []).append((text, ctx, prev, probs))
    plan = []
    for (kind, l), items in by.items():
        for i in range(0, len(items), per_request):
            plan.append({"kind": kind, "lang": l, "items": items[i:i + per_request]})
    pin, pout = _price(REPAIR_MODEL)
    est = lambda r: len(r["items"]) * (300 * pin + 200 * pout) / 1e6  # noqa: E731
    kept, spent = [], 0.0
    for r in plan:
        if spent + est(r) > budget_usd:
            continue
        kept.append(r)
        spent += est(r)
    if len(kept) < len(plan):
        stats["stopped"] = f"budget ${budget_usd:.2f} covers {sum(len(r['items']) for r in kept)} of {len(todo)}"
    try:
        client = client or client_from_env()
    except Exception as exc:  # noqa: BLE001
        stats["stopped"] = f"no client: {exc}"
        return stats
    from concurrent.futures import ThreadPoolExecutor

    def run(r):
        langs = (r["lang"],)
        p = request_params(r["kind"], [(t, c) for t, c, _, _ in r["items"]], langs, REPAIR_MODEL)
        p["messages"] = [{"role": "user", "content": repair_prompt(r["kind"], r["lang"], [(t, prev, pr) for t, _, prev, pr in r["items"]])}]
        try:
            resp = client.messages.create(**p)
        except Exception as exc:  # noqa: BLE001
            return r, None, None, f"{type(exc).__name__}: {str(exc)[:160]}"
        if resp.stop_reason != "end_turn":
            return r, None, resp.usage, f"stop_reason {resp.stop_reason}"
        text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
        return r, parse_items(text, len(r["items"]), langs, redact=r["kind"] == "title"), resp.usage, None

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for r, items, usage, err in ex.map(run, kept):
            stats["requests"] += 1
            if usage is not None:
                _tally(stats, REPAIR_MODEL, usage, False)
            if err or not items:
                stats["failed_requests"] += 1
                log(f"[i18n] repair {r['kind']} {r['lang']}: {err or 'no items'}")
                continue
            req = {"kind": r["kind"], "langs": (r["lang"],), "model": REPAIR_MODEL,
                   "items": [(t, c) for t, c, _, _ in r["items"]]}
            rows = _rows_for(req, items, usage, None)
            _store(engine, rows)
            stats["sent"] += len(r["items"])
            stats["stored"] += len(rows)
    return stats


# ------------------------------------------------------------------------------------------------ the second reading
# Every checked model translation is read once more, by another request that only judges (name_judgements): the check
# cannot see a changed meaning that keeps every number and name ("2 Nos. of 600 mm" read as two culverts in all, a
# link road read as an end point, a newer name for a place, a cut-off word moved). A translation is exported only when
# the judge passed it. Names and places are judged by Sonnet, tender titles by JUDGE_MODEL["title"].
JUDGE_PREV = "2026-12-06.1"  # what it refused is not read again by the daily run (new translations are)
JUDGE_VERSION = "2026-12-06.3"  # .2: names spelt from the source letter by letter, typos and old spellings kept, words
                                # with another everyday meaning, relations of road numbers and rivers (second check);
                                # .3: what the script cannot write and established spellings are not errors, a refusal
                                # names a concrete error (.2 refused 40 % of Tamil for its script)
# verdicts that count, older first: the newest one a translation has decides (.3 read what .2 refused)
CC_JUDGE_VERSION = "cc-2026-12-06.1"  # the second reading by Claude Code (i18n_cc.py): a verdict for every item
CC_JUDGE2_VERSION = "cc-2026-12-06.2"  # the third reading by Claude Code: what .1 passed, read again, thinking longer
# languages whose Claude Code translations are shown only after the strict reading (CC_JUDGE2_VERSION, i18n_cc.recheck):
# the independent sample checks of 06/07-Dec-2026 found more than one wrong translation in 80 after one low-effort
# judge pass in Tamil (6), Bengali (5) and Marathi (7), and one in Telugu; Hindi and Gujarati, translated after those
# checks, go straight to the strict reading. Telugu, 1 wrong in its first check, had 7 in 80 in a fresh check of
# 08-Dec-2026 after one low-effort judge pass, so it gets the strict reading too.
CC_RECHECK_LANGS = frozenset({"ta", "bn", "mr", "hi", "gu", "te"})
# languages whose tender titles stay in English although translated and judged: their independent sample checks after
# the strict reading still found more than one wrong title in 40 (08-Dec-2026: Marathi 3, then 4 in a fresh sample, then
# 2 after a second strict reading; mostly village names misspelt); their names and places are shown. Gujarati's 3 were
# followed by 1 in a fresh sample: shown. I18N_TITLES_HELD (space-separated) overrides.
TITLES_HELD = frozenset((os.environ.get("I18N_TITLES_HELD") if os.environ.get("I18N_TITLES_HELD") is not None
                         else "mr").split())
CC_JUDGE3_VERSION = "cc-2026-12-06.3"  # a second strict reading, for the kinds and languages of CC_SECOND_PASS
# (kind, language) whose Claude Code translations are shown only after a second strict reading by another fresh session:
# Marathi tender titles, whose checks after the first found 3 and 4 wrong in 40 (08-Dec-2026)
# and the titles and names of Tamil and Bengali, whose fresh checks after the retries found 6 and 5 wrong in 80 (pooled
# since the strict reading: 4.4 % and 3.8 %, over the 2.5 % bar)
CC_SECOND_PASS = frozenset(tuple(x.split(":", 1)) for x in (os.environ.get("I18N_CC_SECOND_PASS")
                                                            or "title:mr title:ta name:ta title:bn name:bn").split()
                           if ":" in x)  # I18N_CC_SECOND_PASS="title:mr title:gu" overrides
CC_JUDGE4_VERSION = "cc-2026-12-06.4"  # the second strict reading again, with the prompt fixed for village names
# that keep "Ka" / "Majra" ("Naresh Ka Dera"): Marathi titles were re-read with it on 08-Dec-2026
SECOND_PASS_VERSION = {("title", "mr"): CC_JUDGE4_VERSION, ("title", "ta"): CC_JUDGE4_VERSION,
                       ("name", "ta"): CC_JUDGE4_VERSION, ("title", "bn"): CC_JUDGE4_VERSION,
                       ("name", "bn"): CC_JUDGE4_VERSION}


def second_pass_version(kind: str, lang: str) -> str:
    """The judge version whose OK shows a translation of CC_SECOND_PASS."""
    return SECOND_PASS_VERSION.get((kind, lang), CC_JUDGE3_VERSION)


JUDGE_ACCEPTED = ("2026-12-06.2", "2026-12-06.3", CC_JUDGE_VERSION, CC_JUDGE2_VERSION, CC_JUDGE3_VERSION,
                  CC_JUDGE4_VERSION)
JUDGE_MODEL = {"place": os.environ.get("I18N_JUDGE_PLACE", "claude-sonnet-5-5"),
               "name": os.environ.get("I18N_JUDGE_NAME", "claude-sonnet-5-5"),
               "title": os.environ.get("I18N_JUDGE_TITLE", "claude-sonnet-5-5")}
JUDGE_PER_REQUEST = {"place": 40, "name": 15, "title": 12}

SYSTEM_JUDGE = """You are a strict reviewer of translations shown on a public website about Indian road, rail and \
metro projects and government tenders. Each item gives a source text (English, or for some tender titles Hindi; for a \
tender title also the official title the portal published) and its translations into some of Hindi (hi), Bengali (bn), \
Marathi (mr), Telugu (te), Tamil (ta) and Gujarati (gu). Readers trust the translation; a wrong one misleads them.

For each translation decide whether it is WRONG. It is WRONG when any of these holds:
- the meaning differs from the source in any way, even slightly;
- a number is changed, dropped, added, or now counts something else ("1000 mm and 2 Nos. 600 mm" is three pipes, not two);
- a name of a place, village, road, river, station, scheme or office is dropped, added, swapped, or replaced by another, \
older or newer name (Tumkur must not become Tumakuru; Mohindergarh must not become Mahendragarh; Allahabad must not \
become Prayagraj), or translated as if it were an ordinary word ("Nail" in "Katal Ki Nail" is a name, not a drain);
- a name is not spelt from the source's letters: read the name syllable by syllable in the target script exactly as the \
language's readers would pronounce it, and compare with the source. WRONG if a syllable is added or dropped (Telugu \
మీనసురుట్టి reads "Meenasurutti" for "Meensurutti": WRONG; a final consonant needs its virama), if a consonant or an \
aspirate is added or dropped (Hnahthial, Ramgarhdeeha), or if a misspelling in the source is "corrected" (Ratnaigiri \
must stay Ratnaigiri, not Ratnagiri). Names from Mizoram, the North-East, Kerala and Tamil Nadu need particular care;
- a word is rendered by a word whose everyday meaning in the language is different (an emergency evacuation system as \
a "drainage" system; "across the river", a bridge over it, as "on the far side of the river");
- the kind of work is changed, dropped or added (construction, repair, special repair, maintenance, survey, widening, \
4-laning, supply, consultancy ...);
- a relation is changed: from / to / up to / via / near / in front of / including / across / which road is worked on, \
or which road a section belongs to ("Khamgaon-Sangola connecting NH-166 section Majalgaon to Kaij" does not say the \
section is part of NH-166). In UP and \
MP road titles "X road to Y link road" (or "X to Y via Z link road") names one link road that is worked on, running \
from X to Y (via Z): the translation must not make Y or "Y link road" an end point or a separate road;
- something is added that the source does not say (a word, a place, a package, a state, a purpose), or the source is \
"corrected" or completed (a typo fixed, a cut-off name finished, a "…" closed off or moved away from the end);
- English words are left that should be translated, or the text is garbled or ungrammatical enough to be misread.
Codes, road numbers (NH-24), short forms in Latin capitals (EPC, ROB, PWD), "[name withheld]", digits for lane counts \
and ordinals, and "km" in the script are expected and are not errors. Spelling variants that a native reader would \
accept are not errors.

What the target script cannot write is not an error. Tamil writes k / g / kh / gh with one letter (க), t / d / th / dh \
with த or ட, p / b / ph / bh with ப, and doubles a consonant (க்க, ட்ட) where Tamil pronunciation needs it; it may \
write j, s, sh with ஜ, ஸ, ஷ or ச. Bengali writes v and b alike (ব) and w with ও / য়. The established spelling of \
the same name in that language (Kharagpur as காரக்பூர், Gudur as గూడూరు, Bagalkot as बागलकोट, Cherthala as \
சேர்த்தலை, Kushinagar as कुशीनगर) is right even where it differs from the English letters; a different name (a renamed \
place, Tumkur as Tumakuru) is not. Judge the spelling by what a native reader of that language would read aloud.

Call a translation WRONG only for a concrete error you can name: what the reader would read, against what the source \
says. When there is a concrete doubt about the meaning, a relation, a number or which place is meant, call it WRONG. \
Never list a translation whose reason says it is fine, acceptable, ok or only unsure.
Return JSON {"items": [{"id": <item number>, "wrong": [{"lang": "<code>", "why": "<short reason>"}]}]}: one entry per \
item, with an empty list when every translation of it is right."""


def _jhash(text: str) -> str:
    return text_hash(text)


def load_judgements(conn, version: str | None = None) -> dict[tuple[str, str, str, str], dict]:
    """The verdicts of one judge version; without one, those that count (JUDGE_ACCEPTED), the newest a translation
    has deciding."""
    from sqlalchemy import select
    t = db.name_judgements
    out = {}
    versions = (version,) if version else JUDGE_ACCEPTED
    for v in versions:
        for r in conn.execute(select(t).where(t.c.judge_version == v)):
            out[(r.kind, r.source_hash, r.lang, r.text_hash)] = {"ok": bool(r.ok), "why": r.why, "version": v}
    return out


def judge_units(store: dict, wanted: dict, judged: dict, kinds: Iterable[str],
                passed: dict | None = None, only_passed: bool = True,
                refused: dict | None = None) -> list[tuple[str, str, dict, dict]]:
    """[(kind, source, context, {lang: translation})]: the checked model translations without a verdict in `judged`.
    With `passed` (an earlier judge version's verdicts), not those it refused (a stricter reading need not read them
    again), and with `only_passed` only those it passed. With `refused`, only those that version refused (a reading
    with fewer false refusals)."""
    st = state_strings()
    out = []
    for kind in kinds:
        for text, ctx in (wanted.get(kind) or {}).items():
            langs = sorted(ctx.get("langs") or ()) if kind == "title" else LANGS
            todo = {}
            h = text_hash(text)
            for l in langs:
                if kind == "place" and st.get(l, {}).get(text):
                    continue
                r = store.get((kind, h, l))
                if not r or r.get("origin") != "model" or not r.get("text"):
                    continue
                p = (check_place(text, r["text"], l) if kind == "place" else check_name(text, r["text"], l)
                     if kind == "name" else check_title(ctx["official"], text, r["text"], l))
                key = (kind, h, l, _jhash(ascii_digits(r["text"])))
                prev = (passed or {}).get(key)
                if p or key in judged or (passed is not None and not (prev or {}).get("ok")
                                          and (only_passed or prev is not None)):
                    continue
                if refused is not None and (key not in refused or refused[key]["ok"]):
                    continue
                todo[l] = ascii_digits(r["text"])
            if todo:
                out.append((kind, text, ctx, todo))
    return out


def judge_prompt(kind: str, units: list[tuple[str, str, dict, dict]]) -> str:
    lines = []
    for i, (_, text, ctx, tr) in enumerate(units, 1):
        head = {"place": f"place ({ctx.get('kind')}{', ' + ctx['state'] if ctx.get('state') else ''})",
                "name": f"name of a {ctx.get('kind')}", "title": "tender title"}[kind]
        lines.append(f"{i}. [{head}] source: {text}")
        if kind == "title" and ctx.get("official") and ctx["official"] != text:
            lines.append(f"   official title: {ctx['official']}")
        if kind == "title" and ctx.get("hi_ref") and ctx["hi_ref"] != text:
            lines.append(f"   checked Hindi version (a reference for how the names sound and how the title reads): {ctx['hi_ref']}")
        for l, v in tr.items():
            lines.append(f"   {l}: {v}")
    return "Judge these translations:\n" + "\n".join(lines)


JUDGE_SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {
    "type": "object", "properties": {"id": {"type": "integer"}, "wrong": {"type": "array", "items": {
        "type": "object", "properties": {"lang": {"type": "string"}, "why": {"type": "string"}},
        "required": ["lang", "why"], "additionalProperties": False}}},
    "required": ["id", "wrong"], "additionalProperties": False}}}, "required": ["items"], "additionalProperties": False}


JUDGE_THINKING = os.environ.get("I18N_JUDGE_THINKING", "adaptive")  # adaptive (at low effort) | off


def judge_params(kind: str, units: list, model: str, thinking: str | None = None) -> dict:
    p = dict(model=model, max_tokens=16000,
             system=[{"type": "text", "text": SYSTEM_JUDGE, "cache_control": {"type": "ephemeral"}}],
             messages=[{"role": "user", "content": judge_prompt(kind, units)}],
             output_config={"effort": "low", "format": {"type": "json_schema", "schema": JUDGE_SCHEMA}})
    if (thinking or JUDGE_THINKING) == "adaptive":
        return p  # thinking on (adaptive, at the low effort above)
    if model.startswith("claude-haiku"):
        p["thinking"] = {"type": "disabled"}
    elif model.startswith("claude-sonnet-5-5"):
        p["thinking"] = {"type": "between_tools"}
    return p


def _judge_rows(units: list, text: str, model: str, usage, batch_id: str | None) -> list[dict] | None:
    try:
        data = json.loads(text)
    except ValueError:
        return None
    by = {}
    for it in data.get("items") or []:
        try:
            by[int(it.get("id"))] = {str(w.get("lang")): str(w.get("why") or "")[:300] for w in it.get("wrong") or []}
        except (TypeError, ValueError):
            continue
    if len(by) < len(units):
        return None  # an answer for every item, or none is stored
    n = max(1, sum(len(u[3]) for u in units))
    inp = int(getattr(usage, "input_tokens", 0) or 0) + int(getattr(usage, "cache_read_input_tokens", 0) or 0)
    out = int(getattr(usage, "output_tokens", 0) or 0)
    now = db.now_iso()
    rows = []
    for i, (kind, src, _, tr) in enumerate(units, 1):
        wrong = by.get(i, {})
        for l, v in tr.items():
            rows.append({"kind": kind, "source_hash": text_hash(src), "lang": l, "text_hash": _jhash(v),
                         "judge_version": JUDGE_VERSION, "ok": 0 if l in wrong else 1, "why": wrong.get(l),
                         "model": model, "input_tokens": inp // n, "output_tokens": out // n, "batch_id": batch_id,
                         "created_at": now})
    return rows


def _store_judgements(engine, rows: list[dict]) -> None:
    if rows:
        with engine.begin() as conn:
            db.upsert(conn, db.name_judgements, rows, ["kind", "source_hash", "lang", "text_hash", "judge_version"],
                      ["ok", "why", "model", "input_tokens", "output_tokens", "batch_id", "created_at"])


JUDGE_EST = {"place": (180, 20), "name": (550, 30), "title": (750, 40)}


def judge(engine, wanted: dict, *, client=None, budget_usd: float = 0.5, use_batch: bool | None = None,
          kinds: Iterable[str] = ("place", "name", "title"), workers: int = 4, poll_s: float = 30.0,
          max_wait_s: float = 3 * 3600, state_dir: Path | None = None, prev_version: str | None = None,
          only_passed: bool = True, refused_by: str | None = None, log: Callable[[str], None] = print) -> dict:
    """Judge, with this judge version, the checked translations that have no verdict that counts, within
    `budget_usd`; store the verdicts. With `prev_version`, not the ones that version refused (and with `only_passed`,
    only the ones it passed); with `refused_by`, only the ones that version refused and this one has not read. Never
    raises for an API failure: unjudged translations are simply not exported yet."""
    with engine.connect() as conn:
        store = load(conn)
        judged = load_judgements(conn, JUDGE_VERSION) if refused_by else load_judgements(conn)
        passed = load_judgements(conn, prev_version) if prev_version else None
        refused = load_judgements(conn, refused_by) if refused_by else None
    units = judge_units(store, wanted, judged, kinds, passed, only_passed, refused)
    stats = _new_stats(len(units))
    if not units:
        return stats
    plan = []
    by: dict[str, list] = {}
    for u in units:
        by.setdefault(u[0], []).append(u)
    for kind, us in by.items():
        n = JUDGE_PER_REQUEST[kind]
        for i in range(0, len(us), n):
            plan.append({"kind": kind, "model": JUDGE_MODEL[kind], "units": us[i:i + n]})
    batch = use_batch if use_batch is not None else len(plan) > 40

    def est(r):
        pin, pout = _price(r["model"])
        ein, eout = JUDGE_EST[r["kind"]]
        return len(r["units"]) * (ein * pin + eout * pout) / 1e6 * (0.5 if batch else 1.0)

    kept, spent = [], 0.0
    for r in plan:
        if spent + est(r) > budget_usd:
            continue
        kept.append(r)
        spent += est(r)
    if len(kept) < len(plan):
        stats["stopped"] = f"budget ${budget_usd:.2f} covers {sum(len(r['units']) for r in kept)} of {len(units)} texts"
    if not kept:
        return stats
    try:
        client = client or client_from_env()
    except Exception as exc:  # noqa: BLE001
        stats["stopped"] = f"no client: {exc}"
        return stats
    try:
        if batch:
            _judge_batch(engine, client, kept, stats, poll_s, max_wait_s, state_dir, log)
        else:
            _judge_direct(engine, client, kept, stats, workers, log)
    except Exception as exc:  # noqa: BLE001
        stats["stopped"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        log(f"[i18n] judge stopped: {stats['stopped']}")
    return stats


def _judge_direct(engine, client, plan, stats, workers, log):
    from concurrent.futures import ThreadPoolExecutor

    def run(r):
        try:
            resp = client.messages.create(**judge_params(r["kind"], r["units"], r["model"]))
        except Exception as exc:  # noqa: BLE001
            return r, None, None, f"{type(exc).__name__}: {str(exc)[:160]}"
        if resp.stop_reason != "end_turn":
            return r, None, resp.usage, f"stop_reason {resp.stop_reason}"
        text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
        return r, _judge_rows(r["units"], text, r["model"], resp.usage, None), resp.usage, None

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for r, rows, usage, err in ex.map(run, plan):
            stats["requests"] += 1
            if usage is not None:
                _tally(stats, r["model"], usage, False)
            if err or not rows:
                stats["failed_requests"] += 1
                log(f"[i18n] judge {r['kind']}: {err or 'incomplete answer'}")
                continue
            _store_judgements(engine, rows)
            stats["sent"] += len(r["units"])
            stats["stored"] += len(rows)


def _judge_batch(engine, client, plan, stats, poll_s, max_wait_s, state_dir, log):
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request

    by_id = {f"j{i:05d}": r for i, r in enumerate(plan)}
    reqs = [Request(custom_id=cid, params=MessageCreateParamsNonStreaming(**judge_params(r["kind"], r["units"], r["model"])))
            for cid, r in by_id.items()]
    b = client.messages.batches.create(requests=reqs)
    stats["batch"] = b.id
    save_plan(state_dir, b.id, {k: {**v, "judge": True} for k, v in by_id.items()})
    log(f"[i18n] judge batch {b.id}: {len(reqs)} requests, {sum(len(r['units']) for r in plan)} texts")
    t0 = time.monotonic()
    while True:
        b = client.messages.batches.retrieve(b.id)
        if b.processing_status == "ended":
            break
        if time.monotonic() - t0 > max_wait_s:
            stats["stopped"] = f"judge batch {b.id} still running after {max_wait_s:.0f}s: `tracker i18n collect {b.id}`"
            return
        time.sleep(poll_s)
    collect_judge_batch(engine, client, b.id, stats, state_dir, log)


def collect_judge_batch(engine, client, batch_id: str, stats: dict | None = None, state_dir: Path | None = None,
                        log: Callable[[str], None] = print) -> dict:
    stats = stats if stats is not None else _new_stats(0)
    plan = json.loads(_state_file(state_dir, batch_id).read_text(encoding="utf-8"))["requests"]
    for res in client.messages.batches.results(batch_id):
        r = plan.get(res.custom_id)
        if r is None:
            continue
        units = [(u[0], u[1], u[2], u[3]) for u in r["units"]]
        stats["requests"] += 1
        if res.result.type != "succeeded":
            stats["failed_requests"] += 1
            continue
        msg = res.result.message
        _tally(stats, r["model"], msg.usage, True)
        if msg.stop_reason != "end_turn":
            stats["failed_requests"] += 1
            continue
        text = next((b.text for b in msg.content if getattr(b, "type", "") == "text"), "")
        rows = _judge_rows(units, text, r["model"], msg.usage, batch_id)
        if not rows:
            stats["failed_requests"] += 1
            continue
        _store_judgements(engine, rows)
        stats["sent"] += len(units)
        stats["stored"] += len(rows)
    return stats


# ------------------------------------------------------------------------------------------------ choosing
# Tender titles in the other languages are exported since contract 2.37, like names: only a translation that passes its
# check and a judge's verdict that counts. The API's Haiku titles of 06-Dec-2026 (10 of 120 sampled wrong) have no such
# verdict and are never shown; the shown ones are Claude Code's (i18n_cc.py), judged by a fresh Claude Code session.
# I18N_TITLES=0 turns tender titles in those languages off.
TITLES_EXPORT = os.environ.get("I18N_TITLES", "1") == "1"
# A model translation is exported only when the judge passed it (`judge`); I18N_JUDGE=0 exports checked ones unjudged.
JUDGE_REQUIRED = os.environ.get("I18N_JUDGE", "1") != "0"


def _short(p: str) -> str:
    return p.split(' [')[0].split(' missing')[0].split(' added')[0]


def _pick(kind: str, text: str, lang: str, row: dict, check: Callable[[str], list[str]], judged: dict | None,
          why: Counter) -> str | None:
    """The first of a key's stored translations (`load`: the Claude Code one first, then the API's) that passes its
    check, the reviewers' reject list and its judge; why the first one failed is counted when none passes."""
    first = None
    for cand in (row, *row.get("_alts", ())):
        if cand.get("origin") != "model" or not cand.get("text"):
            continue
        p = check(cand["text"])
        if p:
            first = first or f"{kind} {lang}: {_short(p[0]) if kind != 'place' else p[0].split(' [')[0]}"
            continue
        ok, reason = _judged(judged, kind, text, lang, cand["text"])
        if ok:
            return cand["text"]
        first = first or reason
        if reason.endswith("rejected by a reviewer"):
            break
    why[first or f"{kind}: none"] += 1
    return None


def choose(store: dict, wanted: dict, judged: dict | None = None) -> dict:
    """{"place": {lang: {text: (local, origin, ref)}}, "name": {lang: {text: local}}, "title": {lang: {source: local}},
    "why": Counter}: the checked translation of every wanted text, by language."""
    st = state_strings()
    why: Counter = Counter()
    out = {"place": {l: {} for l in LANGS}, "name": {l: {} for l in LANGS}, "title": {l: {} for l in LANGS}}
    for text in (wanted.get("place") or {}):
        for l in LANGS:
            if st.get(l, {}).get(text):
                out["place"][l][text] = (st[l][text], "strings", None)
                continue
            off = store.get(("place", text_hash(_lgd_norm(text)), l))
            if off and off.get("origin") == "lgd" and off.get("text"):
                out["place"][l][text] = (off["text"], "lgd", off.get("ref"))
                continue
            r = store.get(("place", text_hash(text), l))
            if not r:
                why["place: none"] += 1
                continue
            v = _pick("place", text, l, r, lambda o: check_place(text, o, l), judged, why)
            if v is not None:
                out["place"][l][text] = (ascii_digits(v), "model", None)
    for text in (wanted.get("name") or {}):
        for l in LANGS:
            r = store.get(("name", text_hash(text), l))
            if not r:
                why["name: none"] += 1
                continue
            v = _pick("name", text, l, r, lambda o: check_name(text, o, l), judged, why)
            if v is not None:
                out["name"][l][text] = ascii_digits(v)  # the site writes 0-9 in every language
    for text, ctx in (wanted.get("title") or {}).items():
        for l in sorted(ctx.get("langs") or ()):
            r = store.get(("title", text_hash(text), l))
            if not r:
                why["title: none"] += 1
                continue
            if not TITLES_EXPORT:
                why["title: not exported"] += 1
                continue
            if l in TITLES_HELD:
                why[f"title {l}: held back"] += 1
                continue
            v = _pick("title", text, l, r, lambda o: check_title(ctx["official"], text, o, l), judged, why)
            if v is not None:
                out["title"][l][text] = ascii_digits(v)
    out["why"] = why
    return out


REJECTED_FILE = config.REPO_ROOT / "config" / "i18n_rejected.toml"


@lru_cache(maxsize=1)
def rejected() -> frozenset[tuple[str, str]]:
    """(lang, English text) of the translations an independent check found wrong (config/i18n_rejected.toml)."""
    import tomllib
    try:
        data = tomllib.loads(REJECTED_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset()
    return frozenset((r["lang"], r["english"]) for r in data.get("rejected", []) if r.get("lang") and r.get("english"))


def _judged(judged: dict | None, kind: str, text: str, lang: str, translation: str) -> tuple[bool, str]:
    """(may it be shown, why not): not on the reviewers' reject list, and a passing verdict that counts."""
    if (lang, text) in rejected():
        return False, f"{kind}: rejected by a reviewer"
    if not JUDGE_REQUIRED or judged is None:
        return True, ""
    j = judged.get((kind, text_hash(text), lang, _jhash(ascii_digits(translation))))
    if j is None:
        return False, f"{kind}: not judged yet"
    if not j["ok"]:
        return False, f"{kind} {lang}: judged wrong"
    if j["version"] == CC_JUDGE_VERSION and lang in CC_RECHECK_LANGS:
        return False, f"{kind}: not read a third time yet"  # there Claude Code's second reading is a filter; the third decides
    if ((kind, lang) in CC_SECOND_PASS and str(j["version"]).startswith("cc-")
            and j["version"] != second_pass_version(kind, lang)):
        # (a Claude Code translation; the API run's, checked by its own judges and checks in #49, are not read again)
        return False, f"{kind}: not read a second strict time yet"
    return True, ""


def _judged_ok(judged: dict | None, kind: str, text: str, lang: str, translation: str, why: Counter) -> bool:
    ok, reason = _judged(judged, kind, text, lang, translation)
    if not ok:
        why[reason] += 1
    return ok


# ------------------------------------------------------------------------------------------------ the export stage
def attach_titles(files: dict, titles: dict[str, dict[str, str]]) -> int:
    """Put each checked tender title translation into the title_plain of every tender object of the export whose
    source it is (tenders/ rows and detail files, most-extended lists, cards' tender histories). Returns how many
    objects gained one or more."""
    n = 0
    for o in _tender_objects(files):
        src = title_source(o["title"], o.get("title_plain"))
        if not src:
            continue
        text, _ = src
        tp = dict(o.get("title_plain") or {})
        add = {l: titles[l][text] for l in TITLE_LANGS if text in titles.get(l, {}) and not (l == "hi" and tp.get("hi"))}
        if add:
            tp.update(add)
            o["title_plain"] = {k: tp[k] for k in ("en", *LANGS) if tp.get(k)}
            n += 1
    return n


def stage(files: dict, engine, *, budget_usd: float = 0.0, use_batch: bool | None = None, client=None,
          cc_max: int = 0, cc_minutes: float = 0.0, cc_workers: int = 1, cc_log_dir: Path | None = None,
          log: Callable[[str], None] = print) -> dict:
    """The export's i18n step (contracts 2.36, 2.37), on the files built in memory, before they are written: with
    `cc_max` and `cc_minutes`, translate and judge the new texts with headless Claude Code first (i18n_cc.py: at most
    `cc_max` texts of each kind, for at most `cc_minutes`; no API call; never fails the export); with a budget, through
    the API instead (not run by the daily job); then add i18n/names.<lang>.json, i18n/places.<lang>.json and the new
    languages of title_plain."""
    wanted = collect(files)
    stats: dict = {"wanted": {k: len(v) for k, v in wanted.items()}}
    kinds = ("place", "name", "title") if TITLES_EXPORT else ("place", "name")
    if cc_max > 0 and cc_minutes > 0:
        from . import i18n_cc
        try:
            stats["pruned_titles"] = prune(engine, wanted) if "title" in kinds else 0
        except Exception as exc:  # noqa: BLE001
            log(f"[i18n] prune: {type(exc).__name__}: {exc}")
        stats["cc"] = i18n_cc.run(engine, wanted, kinds=kinds, max_items=cc_max, minutes=cc_minutes,
                                  workers=cc_workers, retries=1, log_dir=cc_log_dir, log=log)
    if budget_usd > 0:
        # three quarters to translating, the rest to the second reading of what was translated (judge)
        stats["llm"] = translate_pending(engine, wanted, client=client, budget_usd=budget_usd * 0.75,
                                         use_batch=use_batch, kinds=kinds, log=log)
        stats["judge"] = judge(engine, wanted, client=client, budget_usd=budget_usd * 0.25, use_batch=use_batch,
                               kinds=kinds, prev_version=JUDGE_PREV, only_passed=False, log=log)
    with engine.connect() as conn:
        try:
            store = load(conn)
            judged = load_judgements(conn)
        except Exception:  # noqa: BLE001 - a database without the tables (an old copy): English everywhere
            store, judged = {}, {}
    ch = choose(store, wanted, judged)
    from .citizen_export import CONTRACT_VERSION
    cov = {}
    for l in LANGS:
        pl = ch["place"][l]
        files[f"{OUT_DIR}/names.{l}.json"] = {
            "contract_version": CONTRACT_VERSION, "lang": l,
            "places": {k: v[0] for k, v in sorted(pl.items())},
            "names": dict(sorted(ch["name"][l].items())),
        }
        files[f"{OUT_DIR}/places.{l}.json"] = {
            "contract_version": CONTRACT_VERSION, "lang": l,
            "rows": [{"name": k, "local": v[0], "origin": v[1], **({"ref": v[2]} if v[2] else {}),
                      "kind": wanted["place"][k]["kind"], "state": wanted["place"][k].get("state")}
                     for k, v in sorted(pl.items())],
        }
        cov[l] = {"place": [len(pl), len(wanted["place"])], "name": [len(ch["name"][l]), len(wanted["name"])],
                  "title": [len(ch["title"][l]), sum(1 for c in wanted["title"].values() if l in c["langs"])]}
    stats["titles_attached"] = attach_titles(files, ch["title"])
    # map labels: every city and town in every language (the site reads geo/places.geojson names)
    raw = files.get("geo/places.geojson")
    geo = _geo(raw)
    if isinstance(geo, dict):
        for f in geo.get("features") or []:
            p = f.get("properties") or {}
            nm = {l: ch["place"][l][p["name"]][0] for l in LANGS if p.get("name") in ch["place"][l]}
            p["names"] = nm
        if isinstance(raw, (bytes, bytearray)):
            from .citizen_export import _dump_geo
            files["geo/places.geojson"] = _dump_geo(geo)
    stats["coverage"] = cov
    stats["refused"] = dict(ch["why"].most_common(40))
    idx = files.get("index.json")
    if isinstance(idx, dict) and isinstance(idx.get("files"), dict):
        idx["files"]["i18n"] = {"names": f"{OUT_DIR}/names.{{lang}}.json", "places": f"{OUT_DIR}/places.{{lang}}.json",
                                "langs": list(LANGS), "coverage": cov}
    return stats


def check_dir(out_dir: Path, sample: int = 300) -> list[str]:
    """The i18n files of a written export: one names and one places file per language, and every 1 in N of their
    entries (about `sample` of each kind) checked again (the stage checked all of them)."""
    errs = []
    d = Path(out_dir) / OUT_DIR
    if not d.exists():
        return errs
    for l in LANGS:
        p = d / f"names.{l}.json"
        if not p.exists() or not (d / f"places.{l}.json").exists():
            errs.append(f"{OUT_DIR}/names.{l}.json or places.{l}.json missing")
            continue
        o = json.loads(p.read_text(encoding="utf-8"))
        if o.get("lang") != l or not isinstance(o.get("names"), dict) or not isinstance(o.get("places"), dict):
            errs.append(f"{OUT_DIR}/names.{l}.json: bad shape")
            continue
        for kind, fn in (("names", check_name), ("places", None)):
            items = sorted(o[kind].items())
            step = max(1, len(items) // sample)
            for k, v in items[::step]:
                if not isinstance(v, str) or not v or (fn and fn(k, v, l)):
                    errs.append(f"{OUT_DIR}/names.{l}.json {kind}: {k!r} fails its check")
                    break
    return errs


# ------------------------------------------------------------------------------------------------ dump / import
def dump(engine, path: Path, kinds: Iterable[str] | None = None, versions: Iterable[str] | None = None) -> int:
    """Write the stored translations and their judgements to a JSON-lines file (gzip when the name ends in .gz); each
    line names its table (`_table`). With `versions`, only the translations of those prompt versions and the verdicts
    of those judge versions (e.g. CC_VERSION: what Claude Code made since the last dump)."""
    from sqlalchemy import select
    import gzip
    n = 0
    opener = gzip.open if str(path).endswith(".gz") else open
    with engine.connect() as conn, opener(path, "wt", encoding="utf-8") as f:
        for t in (db.name_translations, db.name_judgements):
            q = select(t)
            if kinds:
                q = q.where(t.c.kind.in_(list(kinds)))
            if versions:
                col = t.c.prompt_version if t is db.name_translations else t.c.judge_version
                q = q.where(col.in_(list(versions)))
            for r in conn.execute(q):
                f.write(json.dumps({"_table": t.name, **dict(r._mapping)}, ensure_ascii=False) + "\n")
                n += 1
    return n


def import_file(engine, path: Path) -> int:
    """Store the rows of a `dump` file (upserts; a line without `_table` is a translation)."""
    import gzip
    tcols = {c.name for c in db.name_translations.columns}
    jcols = {c.name for c in db.name_judgements.columns}
    rows, judg = [], []
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            o = json.loads(line)
            if o.get("_table") == "name_judgements":
                r = {k: v for k, v in o.items() if k in jcols}
                if r.get("kind") and r.get("text_hash") and r.get("judge_version"):
                    judg.append(r)
            else:
                r = {k: v for k, v in o.items() if k in tcols}
                if r.get("kind") and r.get("source_hash") and r.get("lang") and r.get("prompt_version"):
                    rows.append(r)
    for i in range(0, len(rows), 2000):
        _store(engine, rows[i:i + 2000])
    for i in range(0, len(judg), 2000):
        _store_judgements(engine, judg[i:i + 2000])
    return len(rows) + len(judg)


def prune(engine, wanted: dict) -> int:
    """Delete stored tender title translations whose source no tender has any more (a title masked again with newer
    rules, a tender gone): a translation made from a title that named a private person must not stay. Names and places
    are kept (public names)."""
    from sqlalchemy import delete, select
    keep = {text_hash(t) for t in (wanted.get("title") or {})}
    if not keep:
        return 0
    t = db.name_translations
    with engine.connect() as conn:
        have = {r[0] for r in conn.execute(select(t.c.source_hash).where(t.c.kind == "title"))}
    gone = sorted(have - keep)
    with engine.begin() as conn:
        for i in range(0, len(gone), 500):
            conn.execute(delete(t).where(t.c.kind == "title", t.c.source_hash.in_(gone[i:i + 500])))
    return len(gone)


def load_export(out_dir: Path) -> dict:
    """The files of a written export that `collect` reads (to translate from an export on disk)."""
    out_dir = Path(out_dir)
    files: dict = {}
    for rel in [*_NAME_FILES, "tenders/index.json", "metro/index.json", "metro/awards.json", "geo/places.geojson"]:
        p = out_dir / rel
        if p.exists():
            files[rel] = json.loads(p.read_text(encoding="utf-8"))
    tdir = out_dir / "tenders"
    if tdir.exists():
        for p in sorted(tdir.rglob("*.json")):
            files.setdefault(p.relative_to(out_dir).as_posix(), json.loads(p.read_text(encoding="utf-8")))
    pdir = out_dir / "projects"
    if pdir.exists():
        for p in pdir.glob("*.json"):
            o = json.loads(p.read_text(encoding="utf-8"))
            if o.get("tenders"):
                files[f"projects/{p.name}"] = {"tenders": o["tenders"]}
    return files
