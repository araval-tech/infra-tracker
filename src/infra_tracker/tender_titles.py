"""Readable tender titles (contract 2.34): a display title per language beside the official one, which stays as published.

Portals publish titles as their clerks type them: ALL CAPS, short forms ("SR of Rehi link road", "Imp. By Pdg. Wdg. and
Stg."), Hindi in Latin letters ("Gram Rathgoun me ... CC road ka Nirman Karya"), Devanagari mixed with English and
typos ("जोबा मुख्य मार्ग रुद्रसेन से dongriguda karanjipani marg lenght 7.175 me DGPS सर्वे कार्य"). A reader gets:

  en   a clean English title: names in normal Latin spelling, Hindi words translated, typos in ordinary words fixed,
       ALL CAPS in sentence case (names capitalised, NH / SH / DGPS / BOQ kept), listed short forms spelled out
       (4L -> four-lane, Pkg -> package, Km. -> km), labels such as "Name of work:" dropped
  hi   the same in Hindi, in Devanagari (names in Devanagari, NH / SH / other short forms in Latin letters)

The official title (`title`) is never changed and stays on the page and in search; other languages show the English
title for now.

How a title is made (`readable`):
  1. the LLM rewrite (`rewrite_pending`, `tracker tenders titles`): Claude Haiku for titles written in English,
     Claude Sonnet for titles written in Hindi (`model_for`), 20 titles per request, cached in `tender_title_rewrites`
     by a hash of the official title and the prompt version, so each title is sent once and a daily run sends only
     new ones. Each request is a headless Claude Code run (`claude -p`, the Claude subscription login; claude_cli.py)
     with the model's alias (haiku / sonnet), capped in runs, 3 at a time, none started after 20 minutes; the paid
     API (budget-capped in US$, with its key) only when TRACKER_LLM_BACKEND=api, set when the owner asks for it.
  2. the check (`problems`): every number of the official title is in the rewrite, unchanged (no number added); every
     name (a word in none of the word lists of tender_title_words.py) is found again, written in Latin or Devanagari
     (a match of consonant skeletons; a short name, or one read as an ordinary word, exactly); no name is added; the
     kinds of work (construction, repair, survey, ...), place words (near, in front of, ...) and schemes are the
     official title's; abbreviations other than the listed ones stay as written; "[name withheld]" stays; a sane
     length; the right script.
  3. a rewrite that fails the check is not used: English falls back to the rule-based cleanup (`clean_en`, itself
     checked) or the official title; Hindi to the English title (or, for a Devanagari official title, to that title
     with its spacing tidied).
  4. one set of names (`withhold`): a private name the rules of title_mask find in the official or the English title
     is withheld in the official, English and Hindi titles alike; a readable title in which it cannot be found is not
     shown. The export check fails when the three carry different counts of "[name withheld]".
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
from typing import Callable

from . import db, names
from .tender_title_words import (ABBREVIATIONS, ACRONYMS, EN_INFRA, HI_DEVA, HI_LANE_WORDS, HI_LATIN, LANE_WORDS,
                                 TYPOS, WORK_CONCEPTS)

PROMPT_VERSION = "2026-12-05.3"
# Haiku for titles written in English; Sonnet for titles written in Hindi (Devanagari, or Hindi in Latin letters),
# where Haiku was seen to misread the grammar ("ke makan ki aur" = towards the house, not "and the house").
# TENDER_TITLES_MODEL sends every title to one model.
MODEL_EN = "claude-haiku-5-5"
MODEL_HI = "claude-sonnet-5-5"
MODEL = os.environ.get("TENDER_TITLES_MODEL") or None
PER_REQUEST = 20  # titles in one request
LANGS = ("en", "hi")
MARK = names.MARKER  # "[name withheld]": a private person's name, withheld at ingest (title_mask)
_PH = ""  # the marker while a title is processed (no rule may touch it)

_DEVA = re.compile(r"[ऀ-ॿ]")
_LATIN = re.compile(r"[A-Za-z]")


def title_hash(official: str) -> str:
    return hashlib.sha256((official or "").encode("utf-8")).hexdigest()


# ------------------------------------------------------------------------------------------------ word lists
@lru_cache(maxsize=1)
def en_words() -> frozenset[str]:
    """Ordinary English words (lower case): the road-works list, the dictionary words the titles use, the right
    spellings of the listed typos."""
    path = Path(__file__).with_name("tender_words.txt")
    file_words = {w.strip() for w in path.read_text(encoding="utf-8").splitlines() if w.strip() and not w.startswith("#")}
    return frozenset(EN_INFRA | file_words | set(TYPOS.values()))


@lru_cache(maxsize=1)
def _abbr_words() -> tuple[frozenset[str], frozenset[str]]:
    """The words the listed abbreviations spell out (Latin, Devanagari): ordinary words, never names."""
    lat, dev = set(), set()
    for _, en, his in ABBREVIATIONS:
        lat.update(w.lower() for w in re.findall(r"[A-Za-z]+", en))
        for h in his:
            dev.update(re.findall(r"[ऀ-ॿ]+", h))
    return frozenset(lat), frozenset(dev)


def _common_latin(w: str) -> bool:
    lw = w.lower()
    return lw in en_words() or lw in HI_LATIN or lw in TYPOS or lw in _abbr_words()[0] or lw in LANE_WORDS


_HI_ENDINGS = ("ियों", "ाओं", "ुओं", "ों", "ें", "ीं", "ाएं", "ाएँ", "े", "ी", "ा")


def _common_deva(w: str) -> bool:
    """An ordinary Hindi word (inflected forms too: सड़कों, लाइटें), or an English word written in Devanagari
    ("इमपरोवमेंट" = improvement, "जंकसन" = junction)."""
    w = _deva_norm(w)
    if w in _HI_DEVA_N or w in _ABBR_DEVA_N or w in HI_LANE_WORDS:
        return True
    for e in _HI_ENDINGS:
        if w.endswith(e) and len(w) > len(e) + 1:
            base = w[: -len(e)]
            if base in _HI_DEVA_N or base + "ा" in _HI_DEVA_N or base + "ी" in _HI_DEVA_N or base + "ं" in _HI_DEVA_N:
                return True
    sk = skeleton(w)
    if len(sk) < 4:
        return False
    if sk in _en_skeletons():
        return True
    # misspelt in Devanagari ("जंकसन" j-n-k-s-n for junction j-n-k-t-n): one letter off, for five letters or more
    return len(sk) >= 5 and any(v in _en_skeleton_deletes() for v in _deletes(sk))


def _deletes(sk: str) -> set[tuple[int, str]]:
    """(place, the skeleton without the letter at that place): two skeletons one substitution apart share one."""
    return {(i, sk[:i] + sk[i + 1:]) for i in range(len(sk))}


@lru_cache(maxsize=1)
def _en_skeletons() -> frozenset[str]:
    """Skeletons of the ordinary English words of five letters or more (an English word written in Devanagari)."""
    return frozenset(skeleton(w) for w in en_words() if len(w) >= 5 and len(skeleton(w)) >= 4)


@lru_cache(maxsize=1)
def _en_skeleton_deletes() -> frozenset[tuple[int, str]]:
    """Each English skeleton of five letters or more with one letter left out (two skeletons one substitution apart
    share one of these)."""
    return frozenset(v for sk in _en_skeletons() if len(sk) >= 5 for v in _deletes(sk))


def _deva_norm(w: str) -> str:
    """Devanagari compared without nukta / chandrabindu differences (सड़क = सडक, गाँव = गांव)."""
    w = unicodedata.normalize("NFC", w).replace("़", "").replace("ँ", "ं")
    return unicodedata.normalize("NFC", w)


def _hi_file_words() -> set[str]:
    path = Path(__file__).with_name("tender_words_hi.txt")
    return {w.strip() for w in path.read_text(encoding="utf-8").splitlines() if w.strip() and not w.startswith("#")}


_HI_DEVA_N = frozenset(_deva_norm(w) for w in HI_DEVA | _hi_file_words())
_ABBR_DEVA_N = frozenset(_deva_norm(w) for w in _abbr_words()[1])
_ROMAN = re.compile(r"^(?:I{1,3}|IV|VI{0,3}|IX|XI{0,3}|XIV|XV|XX)$")
_SMALL = frozenset("of and to the in at for on with from by under upto via or near into as per an a".split())
_HI_SMALL = frozenset("se tak ka ke ki ko me mein main par aur evam avam awam hetu".split())


# ------------------------------------------------------------------------------------------------ skeletons
# A name is compared by its consonants: "Rudrasen" and "रुद्रसेन" are both r-d-r-s-n; aspiration, vowels, nukta and
# v / w, ph / f, sh / s differences drop out.
_DEVA_CONS = {
    "क": "k", "ख": "k", "ग": "g", "घ": "g", "ङ": "n", "च": "c", "छ": "c", "ज": "j", "झ": "j", "ञ": "n",
    "ट": "t", "ठ": "t", "ड": "d", "ढ": "d", "ण": "n", "त": "t", "थ": "t", "द": "d", "ध": "d", "न": "n",
    "प": "p", "फ": "p", "ब": "b", "भ": "b", "म": "m", "य": "", "र": "r", "ल": "l", "ळ": "l", "व": "v",
    "श": "s", "ष": "s", "स": "s", "ह": "", "ं": "n", "ँ": "n", "ः": "", "क़": "k", "ख़": "k", "ग़": "g",
    "ज़": "j", "ड़": "r", "ढ़": "r", "फ़": "p", "य़": "",
}
_LAT_SUBS = [("chh", "C"), ("ch", "C"), ("sh", "s"), ("kh", "k"), ("gh", "g"), ("jh", "j"), ("th", "t"),
             ("dh", "d"), ("ph", "p"), ("bh", "b"), ("ck", "k"), ("q", "k"), ("x", "ks"), ("z", "j"), ("w", "v"),
             ("f", "p"), ("c", "k"), ("C", "c")]


def skeletons(word: str) -> set[str]:
    """The skeleton of a word, and for Devanagari with ड़ / ढ़ also the one reading them as r (सड़क: Sadak or Sarak)."""
    a = skeleton(word)
    if "़" in unicodedata.normalize("NFD", word) and _DEVA.search(word):
        return {a, skeleton(word, nukta_r=True)}
    return {a}


def skeleton(word: str, nukta_r: bool = False) -> str:
    """The consonant skeleton of a word, Latin or Devanagari (lower case Latin letters)."""
    w = unicodedata.normalize("NFC", word)
    if _DEVA.search(w):
        out = []
        for ch in unicodedata.normalize("NFD", w):
            if ch == "़" and out:  # nukta: ड़ / ढ़ read as d (Sadak, Kheda), or with nukta_r as r (Sarak)
                if out[-1] == "d" and nukta_r:
                    out[-1] = "r"
                continue
            out.append(_DEVA_CONS.get(ch, "") if not ch.isascii() else (ch.lower() if ch.isalpha() else ""))
        s = "".join(out)
    else:
        s = w.lower()
        for a, b in _LAT_SUBS:
            s = s.replace(a, b)
        s = re.sub(r"[^a-zC]", "", s).replace("C", "c")
        s = re.sub(r"[aeiouyh]", "", s)
    return re.sub(r"(.)\1+", r"\1", s)


def _lev(a: str, b: str) -> int:
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _close(a: str, b: str, loose: bool = False) -> bool:
    """Two skeletons that are the same name: equal, or one edit apart (two for long ones). A short skeleton must match
    exactly ("Rapta" r-p-t is not "repair" r-p-r), unless `loose` (a word of the rewrite looked up in the official
    title: "सिंह" s-n is "Singh" s-n-g)."""
    if a == b:
        return True
    n = max(len(a), len(b))
    if (n <= 3 and not (loose and n == 3 and min(len(a), len(b)) >= 2)) or abs(len(a) - len(b)) > (2 if n >= 8 else 1):
        return False
    return _lev(a, b) <= (2 if n >= 8 else 1)


_TOKEN = re.compile(r"[A-Za-z]+|[ऀ-ॣ०-ॿ]+")  # the danda (।) ends a word


def _tokens(s: str) -> list[str]:
    return _TOKEN.findall(s.replace(MARK, " "))


def _common(w: str) -> bool:
    return _common_deva(w) if _DEVA.search(w) else _common_latin(w)


def _windows(toks: list[str], names_only: bool = False) -> set[str]:
    """Skeletons of each token and of each run of two or three neighbours (a name written as one word or two). With
    `names_only`, an ordinary word alone is left out and a run needs one word that is not ordinary (`_plain_pool` has
    the ordinary words alone: they match a name only exactly)."""
    sk = [skeleton(t) for t in toks]
    plain = [names_only and _common(t) for t in toks]
    out = {s for t, c in zip(toks, plain) if not c for s in skeletons(t) if s}
    for n in (2, 3):
        for i in range(len(sk) - n + 1):
            j = "".join(sk[i:i + n])
            if j and not all(plain[i:i + n]):
                out.add(re.sub(r"(.)\1+", r"\1", j))
    return out


def _found(sk: str, pool: set[str], part: bool = False) -> bool:
    """A skeleton in a pool (equal or close); with `part`, also a piece of three letters or more of a longer one (a
    name the other title writes as one word: "Gautam" in "Gautambudhnagar")."""
    if sk in pool:
        return True
    if any(_close(sk, p, loose=part) for p in pool if abs(len(p) - len(sk)) <= 2):
        return True
    return part and len(sk) >= 3 and any(sk in p for p in pool if len(p) > len(sk))


def _found_any(word: str, pool: set[str], part: bool = False) -> bool:
    return any(_found(s, pool, part) for s in skeletons(word) if s)


# capital letters as Hindi writes their names: an abbreviation in Devanagari letters ("GT" = जीटी) is the same one
_LETTERS = {"A": "ए", "B": "बी", "C": "सी", "D": "डी", "E": "ई", "F": "एफ", "G": "जी", "H": "एच", "I": "आई", "J": "जे",
            "K": "के", "L": "एल", "M": "एम", "N": "एन", "O": "ओ", "P": "पी", "Q": "क्यू", "R": "आर", "S": "एस",
            "T": "टी", "U": "यू", "V": "वी", "W": "डब्ल्यू", "X": "एक्स", "Y": "वाई", "Z": "जेड"}


def deva_letters(acronym: str) -> str:
    """An all-capitals abbreviation spelled in Devanagari letter names ("PWD" -> "पीडब्ल्यूडी"); "" when not letters."""
    a = re.sub(r"[^A-Z]", "", acronym.upper())
    return "".join(_LETTERS[c] for c in a) if a else ""


# ------------------------------------------------------------------------------------------------ the check
_NUM = re.compile(r"(?<!\d)(?<!\d\.)\d+(?:,\d{2,3})*(?:\.\d+)?")
_DEVA_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


_ORD_EN = {"first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5", "sixth": "6", "seventh": "7",
           "eighth": "8", "ninth": "9", "tenth": "10"}
_ORD_HI = {"पहला": "1", "पहली": "1", "पहले": "1", "दूसरा": "2", "दूसरी": "2", "दूसरे": "2", "तीसरा": "3", "तीसरी": "3",
           "तीसरे": "3", "चौथा": "4", "चौथी": "4", "चौथे": "4", "पांचवां": "5", "पांचवीं": "5", "पाँचवीं": "5",
           "पांचवीं": "5", "पाँचवां": "5", "छठा": "6", "छठी": "6", "सातवां": "7", "सातवीं": "7", "आठवां": "8",
           "आठवीं": "8"}


def numbers(s: str) -> Counter:
    """Every number in a text as written (grouping commas dropped, Devanagari digits read): {"7.175": 1, ...}. A lane
    count written as a word ("four-lane", "चार लेन") and an ordinal ("3rd", "third", "तीसरी") count as their digit."""
    s = (s or "").translate(_DEVA_DIGITS).replace(MARK, " ")
    s = re.sub(r"(?i)\b(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\b",
               lambda m: _ORD_EN[m.group(1).lower()], s)
    s = re.sub(r"(?<![\u0900-\u097F])(" + "|".join(sorted(_ORD_HI, key=len, reverse=True)) + r")(?![\u0900-\u097F])",
               lambda m: _ORD_HI[m.group(1)], s)
    s = re.sub(r"(?i)\b(two|four|six|eight)(?=[\s-]*lan(?:e|es|ing)\b)", lambda m: LANE_WORDS[m.group(1).lower()], s)
    s = re.sub(r"(दो|चार|छह|छः|आठ)(?=[\s-]*लेन)", lambda m: HI_LANE_WORDS[m.group(1)], s)
    return Counter(m.group(0).replace(",", "") for m in _NUM.finditer(s))


def _abbr_regex(pat: str) -> re.Pattern:
    return re.compile(rf"(?<![A-Za-z0-9])(?:{pat})(?![A-Za-z])", re.I)


_ABBR = [(_abbr_regex(p), en, his) for p, en, his in ABBREVIATIONS]


def _strip_abbr(s: str) -> str:
    """The official title without its listed abbreviations (their letters are not names)."""
    for rx, _, _ in _ABBR:
        s = rx.sub(" ", s)
    return s


def _caps_title(s: str) -> bool:
    letters = [c for c in s.replace(MARK, " ") if c.isascii() and c.isalpha()]
    return len(letters) >= 8 and sum(c.isupper() for c in letters) / len(letters) >= 0.85


_DOTTED = re.compile(r"(?<![A-Za-z])((?:[A-Z]\.){2,}[A-Z]?)\.?(?=[\s,;:)\-]|$)")


def _undot(s: str) -> str:
    """Dotted capitals as one word: "P.W.D." -> "PWD", "S.D.N.P.D.P." -> "SDNPDP" (how a rewrite writes them)."""
    return _DOTTED.sub(lambda m: m.group(1).replace(".", ""), s)


def _acronym_spans(official: str) -> list[tuple[str, tuple[str, ...]]]:
    """The capitals-only short forms of an official title that a rewrite must keep as written, each with the words it
    may be spelled out as (empty unless it is a listed abbreviation at that place): the known ones (ACRONYMS)
    anywhere, and in a mixed-case title every 2-6 letter all-capitals word; Roman numerals ("Phase II") too."""
    s = _undot(official.replace(MARK, " " * len(MARK)))
    caps = _caps_title(s)
    spans = [(m.span(), en, his) for rx, en, his in _ABBR for m in rx.finditer(s)]
    out = []
    for m in re.finditer(r"(?<![A-Za-z/])[A-Z]{1,3}/[A-Z][A-Za-z]?(?![A-Za-z/])|(?<![A-Za-z/])[A-Z]{2,6}(?![A-Za-z/])", s):
        w = m.group(0)
        if "/" not in w and not (w in ACRONYMS or _ROMAN.match(w) or (not caps and not _common_latin(w))):
            continue
        forms: list[str] = []
        for (a, b), en, his in spans:
            if a <= m.start() and m.end() <= b:
                forms += [en, *his]
        out.append((w, tuple(forms)))
    return out


def acronyms(official: str) -> list[str]:
    return [w for w, _ in _acronym_spans(official)]


def _unglue(w: str) -> str:
    """Two words the portal ran together, apart: "workAt" -> "work At", "GENERALUrgent" -> "GENERAL Urgent",
    "NHstretches" -> "NH stretches" (when the rest is a word); anything else as it is."""
    w = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", w)
    m = re.fullmatch(r"([A-Z]{2,})([a-z]{3,})", w)
    if m and _common_latin(m.group(2)):
        return f"{m.group(1)} {m.group(2)}"
    return re.sub(r"(?<=[A-Z])(?=[A-Z][a-z]{2,})", " ", w)


def name_tokens(official: str) -> list[str]:
    """Words of the official title that are names (a place, road, village, scheme, office) or words we do not know:
    neither an ordinary English, Hindi or road-works word, nor a listed abbreviation or typo, nor a short form."""
    s = _strip_abbr(_undot(official.replace(MARK, " ")))
    acr = set(acronyms(official))
    out = []
    for w in _tokens(s):
        if w in acr:
            continue
        if _DEVA.search(w):
            if len(w) >= 2 and not _common_deva(w):
                out.append(w)
        elif len(w) >= 3 and not _common_latin(w):
            out.append(w)
    return out


@lru_cache(maxsize=1)
def _concept_rx() -> dict[str, re.Pattern]:
    return {c: re.compile("|".join(f"(?:{p})" for p in pats), re.I) for c, pats in WORK_CONCEPTS.items()}


def concepts(text: str) -> set[str]:
    """The kinds of work a text names (WORK_CONCEPTS)."""
    t = (text or "").replace(MARK, " ")
    return {c for c, rx in _concept_rx().items() if rx.search(t)}


def problems(official: str, display: str | None, lang: str) -> list[str]:
    """Why `display` may not stand for `official` in `lang` ("en" | "hi"); [] when it may."""
    if not display or not display.strip():
        return ["empty"]
    out = []
    d = display
    # the withheld name stays, as often as the official title has it
    if d.count(MARK) != official.count(MARK):
        out.append("marker")
    if names.PERSON_REMOVED in d:  # a titled person's name the rewrite wrote out was taken out again (names.redact_people)
        out.append("name removed")
    # script
    dd = d.replace(MARK, " ")
    deva, lat = len(_DEVA.findall(dd)), len(_LATIN.findall(dd))
    if lang == "en" and deva:
        out.append("script")
    if lang == "hi" and deva < 0.5 * (deva + lat):
        out.append("script")
    # numbers: the same ones, as written
    no, nd = numbers(official), numbers(d)
    if no != nd:
        miss, extra = no - nd, nd - no
        out.append("numbers" + (f" missing {sorted(miss)}" if miss else "") + (f" added {sorted(extra)}" if extra else ""))
    # abbreviations other than the listed ones stay as written (in Hindi also spelled in Devanagari letters)
    d_nospace = re.sub(r"[\s.\-/]", "", d)
    d_upper = {w.upper() for w in re.findall(r"(?<![A-Za-z/])[A-Za-z]{1,3}/[A-Za-z]{1,2}(?![A-Za-z/])|"
                                             r"(?<![A-Za-z])[A-Za-z]{2,6}(?![A-Za-z])", _undot(dd))}
    low = d.lower()
    for a, forms in _acronym_spans(official):
        if a.upper() in d_upper:
            continue
        if lang == "hi" and len(re.sub(r"[^A-Z]", "", a)) >= 2 and deva_letters(a) in d_nospace:
            continue
        if not any(f.replace("{n}", "").lower() in low for f in forms if f):
            out.append(f"abbreviation {a}")
    # every name found again; no name added
    off_names = name_tokens(official)
    d_toks = _tokens(d)
    d_pool = _windows(d_toks, names_only=True)
    # ordinary words (alone, or two run together: "blackspot" = "black spot") match a name only exactly
    d_plain = {s for t in d_toks if _common(t) for s in skeletons(t)} | _windows(d_toks) - _windows(d_toks, names_only=True)

    def found(w: str) -> bool:
        return (not skeleton(w) or _found_any(w, d_pool) or bool(skeletons(w) & d_plain)
                or (lang == "hi" and w.isupper() and len(w) <= 6 and deva_letters(w) in d_nospace))

    # a word the portal ran together ("GENERALUrgent", "NHstretches") is found when each of its parts is
    lost = [w for w in off_names if not found(w)
            and not (len(_unglue(w).split()) > 1 and all(_common(x) or found(x) for x in _unglue(w).split()))]
    if lost:
        out.append(f"names lost {lost[:4]}")
    o_pool = _windows(_tokens(_undot(official))) | {skeleton(a) for a in acronyms(official)}
    o_letters = {deva_letters(a) for a in acronyms(official)}
    added = []
    for w in d_toks:
        if _DEVA.search(w):
            if _common_deva(w) or len(w) < 2 or w in o_letters:
                continue
        elif _common_latin(w) or len(w) < 3 or w.upper() in ACRONYMS:
            continue
        if skeleton(w) and not _found_any(w, o_pool, part=True):
            added.append(w)
    if added:
        out.append(f"names added {added[:4]}")
    # kinds of work: the same ones
    co = concepts(official) | concepts(clean_en(official))
    cd = concepts(d) | concepts(_expand(d))
    allowed = co | ({"construction"} if "widening" in co else set())  # four-laning is building a road
    if cd - allowed:
        out.append(f"work added {sorted(cd - allowed)}")
    if co - cd:
        out.append(f"work lost {sorted(co - cd)}")
    # relations: "A se B hote hue C tak", "X marg ke km N se Y", and no "to" the official title does not have
    out += _relations(official, d, lang)
    # length
    lo, ld = len(official), len(d)
    if ld > 2.2 * lo + 40 or ld < 0.35 * lo:
        out.append("length")
    return out


# ------------------------------------------------------------------------------------------------ relations
# A Hindi title says "A se B hote hue C tak" (from A, via B, to C); a rewrite that keeps the word order writes "A to B
# via C" and swaps the via and the end. "X marg ke km N se Y sampark marg" is the link road Y that starts at km N of X;
# "repair of X road from km N to Y" moves the work onto X. These checks read where the names stand around such words.
_ROUTE_OFFICIAL = re.compile(r"(?i)(?<![a-z])(?:to|from|upto|till|se|tak|tk|towards?|via|hote|hokar|or|aur)(?![a-z])|"
                             r"(?<![\u0900-\u097F])(?:से|तक|होते|होकर|ओर)(?![\u0900-\u097F])")
# (the rule-based cleanup keeps Hindi in Latin letters: "se ... tak", "hote hue" count in an English title too)
_ROUTE_EN = re.compile(r"(?i)(?<![a-z])(?:to|from|via|towards|upto|till|se|tak|hote|hokar)(?![a-z])")
_ROUTE_HI = re.compile(r"(?<![\u0900-\u097F])(?:तक|होते|होकर)(?![\u0900-\u097F])")
_VIA_OFFICIAL = re.compile(r"(?i)(?<![a-z])(?:hote?\s+h[uw]+[ae]?y?e?|hokar|via|passing\s+(?:by|through))(?![a-z])")
_VIA_EN = re.compile(r"(?i)(?<![a-z])(?:via|through|passing\s+by|hote?\s+h[uw]+[ae]?y?e?|hokar)(?![a-z])")
_VIA_HI = re.compile(r"(?<![\u0900-\u097F])(?:होते\s+हुए|होते\s+हुये|होकर)(?![\u0900-\u097F])")
_CONNECT = re.compile(r"(?i)^(?:to|from|se|tak|tk|upto|till|via|and|aur|evam|avam|va|ke|ka|ki|me|mein|in|of|on|at|hote|"
                      r"hokar|marg|road|link|sampark)$|^(?:से|तक|और|एवं|के|का|की|में|होते|हुए|होकर|मार्ग|सड़क|संपर्क)$")
_KM_SE = re.compile(r"(?i)(?<![a-z])ke\s+km\.?\s*-?\s*(\d[\d./+]*)\s+se(?![a-z])")
_KM_LINK = re.compile(r"(?i)(?<![a-z])(?:road|rd|marg)\.?\s+km\.?\s*[-:]?\s*(\d+(?:\.\d+)?)\s+(?:to|se)\s+(?!km\b)[a-z]")
_HI_WORK = re.compile(r"मरम्मत|निर्माण|चौड़ीकरण|सुदृढ़ीकरण|नवीनीकरण|उन्नयन|कार्य")
_SUBHEAD = re.compile(r"(?<![A-Za-z])S\.?H\.?\s*[:.\-]*\s*(?=C\s?/\s?O|P\s?/\s?L|P\s+L\b|R\s?/\s?R|M\s?/\s?T|"
                      r"(?i:providing|construction|const|repair|laying|widening|improvement|metalling|tarring|"
                      r"wearing|re-?surfacing|painting))")


def _names_near(text: str, start: int, end: int, forward: bool) -> list[str]:
    """The names (words that are no ordinary word) next to a span of `text`: after it (`forward`) or before it, up to
    the next connecting word or punctuation."""
    if forward:
        toks = [(m.group(0), m.start()) for m in _TOKEN.finditer(text, end)]
        seq = toks
    else:
        toks = [(m.group(0), m.start()) for m in _TOKEN.finditer(text[:start])]
        seq = list(reversed(toks))
    out = []
    pos = end if forward else start
    for w, a in seq:
        between = text[pos:a] if forward else text[a + len(w):pos]
        if re.search(r"[,;()|\[\]]", between) or _CONNECT.match(w):
            break
        if not _common(w) and len(skeleton(w)) >= 2:
            out.append(w)
        if len(out) >= 3:
            break
        pos = a + len(w) if forward else a
    return out


def _in(words: list[str], pool_words: list[str]) -> bool:
    pool = _windows(pool_words)
    return any(_found_any(w, pool) for w in words)


def _relations(official: str, d: str, lang: str) -> list[str]:
    out = []
    o = official.replace(MARK, " ")
    dd = d.replace(MARK, " ")
    # no route word the official title does not have ("acharya colony road X house" is not "road to X house")
    if not _ROUTE_OFFICIAL.search(o) and (_ROUTE_EN if lang == "en" else _ROUTE_HI).search(dd):
        out.append("relation added")
    # via: the place before "hote hue" (or after "via") is the one after "via" / before "होते हुए" in the rewrite
    vo = list(_VIA_OFFICIAL.finditer(o))
    via: list[str] = []
    if len(vo) == 1:
        m = vo[0]
        hindi = not m.group(0).lower().startswith(("via", "passing"))
        via = _names_near(o, m.start(), m.end(), forward=not hindi)
        end = _names_near(o, m.start(), m.end(), forward=hindi) if hindi else []
        vd = list((_VIA_EN if lang == "en" else _VIA_HI).finditer(dd))
        if (via or end) and len(vd) == 1:
            n = vd[0]
            english_via = lang == "en" and n.group(0).lower().startswith(("via", "through", "passing"))
            got = _names_near(dd, n.start(), n.end(), forward=english_via)
            if got and via and not _in(got, via):
                out.append("via changed")
            elif got and end and _in(got, end) and not (via and _in(got, via)):
                out.append("via changed")  # the end of the route written as the via ("A house to B house hote hue C")
        elif via and not vd:
            out.append("via lost")
    # "X marg ke km N se Y": in English never "X road from km N to Y" (Hindi keeps "किमी N से")
    km = _KM_SE.search(o)
    if km:
        n = re.escape(km.group(1))
        if lang == "en" and re.search(rf"(?i)km\s*-?\s*{n}\s+(?:to|till|upto)\b", dd):
            out.append("km relation changed")
        if lang == "hi" and not re.search(rf"(?:किमी|km)\.?\s*-?\s*{n}\s*(?:से|पर)", dd, re.I):
            out.append("km relation changed")
    # "SR on X road km 57 to Y road": the link road from km 57 of X; never "repair of X road, km 57 to Y" (the work
    # moved onto X) and in Hindi "X मार्ग के किमी 57 से", not "X मार्ग की विशेष मरम्मत, किमी 57 से"
    lk = _KM_LINK.search(o)
    if lk and not km:
        n = re.escape(lk.group(1))
        if lang == "en" and re.search(rf"(?i)(?:road|rd|marg)\s*[,;:–—-]\s*km\.?\s*-?\s*{n}\b", dd):
            out.append("km link changed")
        if lang == "hi":
            for k in re.finditer(rf"(?:किमी|km)\.?\s*-?\s*{n}(?!\d)", dd, re.I):
                road = list(re.finditer(r"मार्ग|सड़क|रोड", dd[:k.start()]))
                if road and _HI_WORK.search(dd[road[-1].end():k.start()]):
                    out.append("km link changed")  # "X मार्ग की विशेष मरम्मत, किमी 57 से Y"
                    break
    # "SH C/O R/wall": SH is the sub-head of the estimate, not a state highway that is built
    if _SUBHEAD.search(o) and (re.search(r"(?:एसएच|SH)\s*(?:का|की|के)\s+(?:निर्माण|मरम्मत|चौड़ीकरण)|राज्य\s+राजमार्ग", dd)
                               or re.search(r"(?i)(?:construction|repair|widening|improvement)\s+of\s+(?:the\s+)?SH\b|"
                                            r"state\s+highway", dd)):
        out.append("sub-head read as a road")
    # the two ends of "A to B" / "A se B" stay on their side, and a stretch stays a stretch ("Basti Mahason Road to
    # Mahason Tiraha par" is not "at Mahason Tiraha on Basti Mahason Road")
    so = [m for m in re.finditer(r"(?i)(?<![a-z])(?:to|se|upto|till)(?![a-z])", o)]
    if so and not (_ROUTE_EN.search(dd) if lang == "en" else re.search(r"(?<![\u0900-\u097F])(?:से|तक)(?![\u0900-\u097F])", dd)):
        out.append("relation lost")
    sd = [m for m in re.finditer(r"(?i)(?<![a-z])(?:to|se|upto|till)(?![a-z])" if lang == "en"
                                 else r"(?<![\u0900-\u097F])से(?![\u0900-\u097F])", dd)]
    if len(so) == 1 and len(sd) == 1:
        # (a via place moves across "to" in a good rewrite: "A to B hote hue C" = "from A via B to C")
        before = [w for w in _names_near(o, so[0].start(), so[0].end(), forward=False) if w not in via]
        after = [w for w in _names_near(o, so[0].start(), so[0].end(), forward=True) if w not in via]
        d_before = _tokens(dd[:sd[0].start()])
        d_after = _tokens(dd[sd[0].end():])
        wrong = [w for w in before if _in([w], d_after) and not _in([w], d_before)] + \
                [w for w in after if _in([w], d_before) and not _in([w], d_after)]
        if wrong:
            out.append(f"side changed {wrong[:3]}")
    return out


# ------------------------------------------------------------------------------------------------ rule-based cleanup
_LABEL = re.compile(r"^\s*(?:name\s+of\s+(?:the\s+)?work|work\s+name|nature\s+of\s+work|subject|sub|title|work)\s*"
                    r"(?:[:\-–—]+|\s:-)\s*(?=\S)", re.I)
_LANE_DIGIT = {"2": "two", "4": "four", "6": "six", "8": "eight"}
# the abbreviations the rules spell out (the others stay as written; the LLM may spell out every listed one)
_RULES = [
    (r"S/R", "special repair"), (r"SR(?=\s+(?:of|on|to|work|works|in|and)\b)", "special repair"),
    (r"A/R", "annual repair"), (r"(?-i:AR)(?=\s*/\s*S/?R|\s+(?:of|on|to|work|works)\b)", "annual repair"),
    (r"M/O", "maintenance of"), (r"C/O(?=\s)", "construction of"), (r"R/M", "repair and maintenance"),
    (r"M\s*&\s*R", "maintenance and repair"), (r"R\s*&\s*M", "repair and maintenance"),
    (r"O\s*&\s*M", "operation and maintenance"), (r"P/L", "providing and laying"),
    (r"Pdg\.?", "providing"), (r"Wdg\.?", "widening"), (r"Stg\.?", "strengthening"), (r"Imp\.", "improvement"),
    (r"Constt?n?\.", "construction"), (r"Maint\.|Mtc\.", "maintenance"), (r"Distt?\.?(?=\s|$)", "district"),
    (r"Vill\.(?=\s)", "village"), (r"Govt\.?(?=\s|$)", "government"), (r"Pkg\.?(?=\s|-|\d|$)", "package"),
    (r"Qtrs?\.(?=\s|$)", "quarters"), (r"Resi\.", "residential"),
    (r"Kms?\.?\s*-\s*(?=\d)", "km "), (r"Km\.?|Kms\.?", "km "), (r"Mtrs?\.?", "m "), (r"Ch\.(?=\s*\d)", "chainage "),
]
_RULES_RX = [(re.compile(rf"(?<![A-Za-z0-9/&])(?:{p})(?![A-Za-z/&])", re.I), r) for p, r in _RULES]


def _expand(s: str) -> str:
    """The rules' abbreviations spelled out (to read the kinds of work a text names)."""
    for rx, rep in _RULES_RX:
        s = rx.sub(rep, s)
    return s


def _fix_typo(w: str) -> str:
    r = TYPOS.get(w.lower())
    if not r:
        return w
    return r.upper() if w.isupper() and len(w) > 1 else r.capitalize() if w[0].isupper() else r


def clean_en(official: str) -> str:
    """The rule-based readable English title (no LLM): spacing, labels, typos, listed short forms, case. Names,
    numbers and anything not listed stay as written. A Devanagari title is returned with its spacing tidied only."""
    s = (official or "").replace(MARK, _PH)
    s = re.sub(r"\s+", " ", s).strip()
    s = _LABEL.sub("", s)
    if _DEVA.search(s):
        return _tidy(s).replace(_PH, MARK)
    mode = _case_mode(s)
    # dotted capitals: "P.W.D." -> "PWD", "C.C." -> "CC", "B.T.I." -> "BTI" (kept in capitals)
    dotted = {m.group(1).replace(".", "") for m in _DOTTED.finditer(s)}
    s = _undot(s)
    # lane counts: "4L", "4-Laning"
    s = re.sub(r"(?<![A-Za-z0-9])([2468])\s?-?\s?(L)(?![A-Za-z])", lambda m: _LANE_DIGIT[m.group(1)] + "-lane", s)
    s = re.sub(r"(?<![A-Za-z0-9])([2468])\s?-?\s?(lan(?:e|ing))\b", lambda m: _LANE_DIGIT[m.group(1)] + "-" + m.group(2).lower(), s,
               flags=re.I)
    for rx, rep in _RULES_RX:
        s = rx.sub(rep, s)
    s = re.sub(r"[A-Za-z]+", lambda m: _fix_typo(m.group(0)), s)
    s = _recase(s, mode, dotted)
    return _tidy(s).replace(_PH, MARK)


def _tidy(s: str) -> str:
    s = re.sub(r"(?<=\d)\s+,(?=\d)", ", ", s)  # "81 ,83" stays two numbers
    s = re.sub(r"\s+([,;:)]|\.(?!\d))", r"\1", s)
    s = re.sub(r"([,;])(?=[^\s\d])", r"\1 ", s)
    s = re.sub(r"(?<=[A-Za-zऀ-ॿ])\(", " (", s)
    s = re.sub(r"\(\s+", "(", s)
    s = re.sub(r"\s+", " ", s).strip(" ,;:-–")
    s = re.sub(r"\s*[।|]+$", "", s)
    s = re.sub(r"(?<![.\d])\.$", "", s) if not s.endswith("...") and not re.search(r"\b(?:etc|no|nos)\.$", s, re.I) else s
    return s.strip()


def _case_mode(s: str) -> str:
    if _caps_title(s):
        return "caps"
    words = re.findall(r"[A-Za-z][A-Za-z']*", s.replace(_PH, " "))
    if not words:
        return "mixed"
    if all(w.islower() for w in words) and len(words) >= 3:
        return "lower"
    long = [w for w in words if len(w) > 3]
    if len(long) >= 4 and sum(w[0].isupper() for w in long) / len(long) >= 0.9:
        return "title"
    return "mixed"


def _recase(s: str, mode: str, keep: set[str] | None = None) -> str:
    first = True
    out = []
    last = 0
    for m in re.finditer(r"[A-Za-z][A-Za-z']*", s):
        gap = s[last:m.start()]
        out.append(gap)
        if re.search(r"[:(\[]\s*$", gap):
            first = True
        last = m.end()
        w = m.group(0)
        lw = w.lower()
        code = (m.start() > 0 and s[m.start() - 1].isdigit()) or (m.end() < len(s) and s[m.end()].isdigit())
        if code or len(w) == 1 or w in (keep or ()):
            pass  # a code ("OR2407", "A2 Block", "NH44") or a letter ("M A I N T E N A N C E") stays as written
        elif mode == "caps":
            if w in ACRONYMS or _ROMAN.match(w):
                pass
            elif lw in _SMALL or lw in _HI_SMALL or _common_latin(w):
                w = lw
            elif not re.search(r"[AEIOU]", w) and len(w) <= 6:
                pass  # no vowel: a short form ("SLD", "NMCH")
            else:
                w = w.capitalize()
        elif mode == "title":
            if (lw in _SMALL or lw in _HI_SMALL) and not first:
                w = lw
        elif mode == "lower":
            if not _common_latin(w) and lw not in _SMALL and lw not in _HI_SMALL:
                w = w.capitalize()
        else:
            if (lw in _SMALL) and w[0].isupper() and not w.isupper() and not first:
                w = lw
        if first:
            w = w[0].upper() + w[1:]
            first = False
        out.append(w)
    out.append(s[last:])
    return "".join(out)


# ------------------------------------------------------------------------------------------------ choosing
# English rewrites of titles written in Hindi are not shown (an independent check on 06-Dec-2026 found 7 of 50 wrong,
# mostly "A se B hote hue C" read as "A to B via C"; see docs/architecture.md): those titles show the rule-based
# cleanup on English pages and their checked Hindi rewrite on Hindi pages.
EN_FROM_HINDI = False


def hindi_origin(official: str) -> bool:
    """A title written in Hindi: Devanagari, or two Hindi words or more in Latin letters (the titles Sonnet rewrites)."""
    return bool(_DEVA.search(official or "")) or len(_HINDI_GRAMMAR.findall(official or "")) >= 2


def readable(official: str, rec: dict | None, en_from_hindi: bool | None = None) -> dict:
    """{"en": text | None, "hi": text | None, "by": {lang: "llm" | "rules" | None}, "why": {lang: [problems]}} for an
    official title and its stored rewrite (`rec`: {"en", "hi"} or None). "en" is None when the readable English title
    would be the official title itself; "hi" None when there is no Hindi one (the page shows the English title)."""
    official = official or ""
    out: dict = {"en": None, "hi": None, "by": {"en": None, "hi": None}, "why": {}}
    deva = bool(_DEVA.search(official))
    # English
    en = None
    use_en = EN_FROM_HINDI if en_from_hindi is None else en_from_hindi
    if rec and rec.get("en") and (use_en or not hindi_origin(official)):
        cand = _finish(rec["en"])
        p = problems(official, cand, "en")
        if not p:
            en, out["by"]["en"] = cand, "llm"
        else:
            out["why"]["en"] = p
    if en is None and not deva:
        cand = clean_en(official)
        p = problems(official, cand, "en")
        if not p and cand != official:
            en, out["by"]["en"] = cand, "rules"
        elif p:
            out["why"]["en_rules"] = p
    out["en"] = en if en and en != official else None
    # Hindi
    hi = None
    if rec and rec.get("hi"):
        cand = _finish(rec["hi"])
        p = problems(official, cand, "hi")
        if not p:
            hi, out["by"]["hi"] = cand, "llm"
        else:
            out["why"]["hi"] = p
    if hi is None and deva:
        cand = _tidy(official)
        hi, out["by"]["hi"] = (cand, "rules") if cand != official else (None, None)
    out["hi"] = hi
    return out


def _finish(s: str) -> str:
    s = re.sub(r"\s+", " ", (s or "")).strip()
    s = s.replace("[Name withheld]", MARK).replace("[NAME WITHHELD]", MARK)
    return s


def plain_field(r: dict) -> dict | None:
    """The exported `title_plain` of a readable() result: {"en"?, "hi"?} with only what exists, or None."""
    d = {k: r[k] for k in LANGS if r.get(k)}
    return d or None


# ------------------------------------------------------------------------------------------------ one set of names
# The rules of title_mask read the cleaner English title better than the official one ("Vijay Gupta hous" is "Vijay
# Gupta house" there), so the names to withhold are worked out once from the official title and its English one and
# withheld in all three: a name the rules find in one is found in the others (the same letters, or in Hindi the same
# consonants) and withheld there too. A readable title that would then carry a different count of "[name withheld]"
# than the official one is dropped (the page shows the next one: Hindi -> English -> official), so the three never
# disagree about who is named.
_HON_WORDS = frozenset("shri shree sri sree sh smt shrimati srimati mr mrs ms late lt swargiya sv sva dr er adv ji jee "
                       "sahab saheb".split())
# what may follow a name in the same word: "Singhs field", "Biswalhouse", "panikatirahakeghar", "SEWARAMHOUSEAND"
_GLUED = re.compile(r"(?i)(?:s|ke|ki|ka)$|(?:s|ke|ki|ka)?(?:house|hous|hosue|houe|houst|home|ghar|makaan|makan)")


def _norm_index(text: str) -> tuple[str, list[int]]:
    chars, idx = [], []
    for i, ch in enumerate(text):
        if ch.isalnum():
            chars.append(ch.lower())
            idx.append(i)
    return "".join(chars), idx


def _locate(text: str, name: str) -> list[tuple[int, int]]:
    """Where a name withheld in another form of the title stands in `text`: the same letters, case, spaces and dots
    aside ("Prabhakar Biswal" in "Prabhakar Biswalhouse", "Gopal Prajapati" in "GOPALPRAJAPATI"), else a run of words
    with the same consonants ("Vijay Gupta" = "विजय गुप्ता"). [] when it is not there."""
    blank = text.replace(MARK, " " * len(MARK))
    words = [w for w in re.findall(r"[A-Za-z]+|[ऀ-ॣ०-ॿ]+", name) if w.lower() not in _HON_WORDS]
    if not words:
        return []
    out: list[tuple[int, int]] = []
    norm, idx = _norm_index(blank)
    for cand in dict.fromkeys(["".join(re.findall(r"[^\W_]", name)).lower(), "".join(words).lower()]):
        if len(cand) < 3:
            continue
        for m in re.finditer(re.escape(cand), norm):
            a, b = idx[m.start()], idx[m.end() - 1] + 1
            if a > 0 and blank[a - 1].isalnum():
                continue  # not the start of a word
            rest = re.match(r"[^\W_]*", blank[b:]).group(0)
            if rest and not _GLUED.match(rest):
                continue  # "Ram" in "Ramnagar", "Ramsingh"
            out.append((a, b))
        if out:
            return out
    # the same consonants: a name written in Devanagari, or spelt a little differently
    core = [w for w in words if len(w) > 1 or _DEVA.search(w)]
    want = re.sub(r"(.)\1+", r"\1", "".join(skeleton(w) for w in core))
    if len(want) < 3:
        return []
    toks = [(m.group(0), m.start(), m.end()) for m in _TOKEN.finditer(blank)]
    hits: list[tuple[int, int, int]] = []  # (distance, start, end)
    for n in range(max(1, len(core) - 1), len(core) + 3):
        for i in range(len(toks) - n + 1):
            win = toks[i:i + n]
            if any(_CONNECT.match(t) for t, _, _ in win) or all(_common(t) for t, _, _ in win):
                continue  # ("K.K. Shukla" is not "स्कूल", school: s-k-l both)
            sks = {""}
            for t, _, _ in win:
                sks = {x + y for x in sks for y in skeletons(t)}
            sks = {re.sub(r"(.)\1+", r"\1", x) for x in sks}
            if want in sks:
                hits.append((0, win[0][1], win[-1][2]))
            elif len(want) >= 5 and any(x[:1] == want[:1] and _close(x, want) for x in sks):
                hits.append((min(_lev(x, want) for x in sks), win[0][1], win[-1][2]))
    if not hits:
        return []
    best = min(h[0] for h in hits)  # the closest reading only ("अब्दुल रशीद भट", not "अब्दुल रशीद")
    for _, a, b in sorted(hits, key=lambda h: (h[1], -h[2])):
        if _ != best or any(a < y and x < b for x, y in out):
            continue
        lead = re.search(r"(?:(?:[A-Za-z]|[ऀ-ॿ]{1,3})\.\s*)+$", blank[:a])  # initials: "K.K." / "के.के."
        out.append((lead.start() if lead and len(words) > len(core) else a, b))
    return out


def _cut(text: str, spans: list[tuple[int, int]]) -> str:
    """`text` with each span replaced by the marker ("Fatte Singhs field" -> "[name withheld]'s field")."""
    merged: list[list[int]] = []
    for a, b in sorted(spans):
        if merged and a <= merged[-1][1] + (1 if text[merged[-1][1]:a].isspace() else 0):
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    out, last = [], 0
    for a, b in merged:
        out.append(text[last:a])
        rest = re.match(r"[^\W_]*", text[b:]).group(0)
        if rest.lower() == "s":
            out.append(MARK + "'s")
            b += 1
        else:
            out.append(MARK + (" " if rest else ""))
        last = b
    out.append(text[last:])
    return "".join(out)


@lru_cache(maxsize=65536)
def _withhold(official: str, en: str | None, hi: str | None) -> tuple[str, str | None, str | None]:
    from .title_mask import spans
    forms = {"title": official, "en": en, "hi": hi}
    forms = {k: v for k, v in forms.items() if v}
    for _ in range(8):
        # names from the official title and the English one (the rules read Latin letters; Hindi only receives)
        found = {k: spans(v) for k, v in forms.items() if k != "hi"}
        named = [(k, forms[k][a:b]) for k, sp in found.items() for a, b in sp]
        if not named:
            break
        new = {}
        for k, v in forms.items():
            cut = list(found.get(k, []))
            for k2, nm in named:
                if k2 != k:
                    cut += _locate(v, nm)
            new[k] = _cut(v, cut) if cut else v
        if new == forms:
            break
        forms = new
    title = forms["title"]
    n = title.count(MARK)
    out = {k: forms.get(k) for k in LANGS}
    for k in LANGS:
        if out[k] and (out[k].count(MARK) != n or k == "en" and out[k] == title):
            out[k] = None
    if en and out["en"] is None and not _DEVA.search(title):
        cand = clean_en(title)  # the English title was dropped: the rule-based cleanup of the title as now withheld
        if cand != title and cand.count(MARK) == n and not problems(title, cand, "en") and not spans(cand):
            out["en"] = cand
    return title, out["en"], out["hi"]


# the other languages of title_plain (contract 2.36, name_i18n.py): translated from the withheld English or Hindi title
OTHER_LANGS = ("bn", "mr", "te", "ta", "gu")


def withhold(official: str | None, plain: dict | None) -> tuple[str | None, dict | None]:
    """(official title, title_plain) with the same private names withheld in the official title and in each readable
    title, and the same count of "[name withheld]" in all of them (contract 2.34). Idempotent. The languages translated
    from a withheld title (bn, mr, te, ta, gu; contract 2.36) are kept only with the official title's count of the
    marker: a name withheld after they were made drops them (the page shows the English one)."""
    if not official:
        return official, plain
    title, en, hi = _withhold(official, (plain or {}).get("en"), (plain or {}).get("hi"))
    d = {k: v for k, v in (("en", en), ("hi", hi)) if v}
    n = title.count(MARK)
    for k in OTHER_LANGS:
        v = (plain or {}).get(k)
        if isinstance(v, str) and v and v.count(MARK) == n:
            d[k] = v
    return title, d or None


# ------------------------------------------------------------------------------------------------ the store
def load(conn) -> dict[str, dict]:
    """{title hash: {"en", "hi", "model", "prompt_version"}}: the newest stored rewrite of each title, this prompt
    version first."""
    from sqlalchemy import select
    t = db.tender_title_rewrites
    best: dict[str, tuple] = {}
    for r in conn.execute(select(t.c.title_hash, t.c.prompt_version, t.c.model, t.c.en, t.c.hi, t.c.created_at)):
        key = (r.prompt_version == PROMPT_VERSION, r.created_at or "")
        if r.title_hash not in best or key > best[r.title_hash][0]:
            best[r.title_hash] = (key, {"en": r.en, "hi": r.hi, "model": r.model, "prompt_version": r.prompt_version})
    return {h: v for h, (_, v) in best.items()}


_CACHE: dict[tuple, dict] = {}  # (official, en, hi) -> readable(): one export builds the tender rows more than once


def readable_all(conn, titles: list[str]) -> dict[str, dict]:
    """{official title: readable()} for a list of titles (each worked out once per process)."""
    try:
        store = load(conn)
    except Exception:  # noqa: BLE001 - a database without the table (an old copy): rules only
        store = {}
    out = {}
    for t in titles:
        if t in out:
            continue
        rec = store.get(title_hash(t))
        key = (t, (rec or {}).get("en"), (rec or {}).get("hi"))
        if key not in _CACHE:
            _CACHE[key] = readable(t, rec)
        out[t] = _CACHE[key]
    return out


def wanted_titles(conn) -> list[str]:
    """The titles that get a readable form: every stored transport tender's (the ones pages can show; non-transport
    tenders are counted, never listed)."""
    from sqlalchemy import select
    rows = conn.execute(select(db.tenders.c.title).join(db.tender_meta, db.tender_meta.c.tender_id == db.tenders.c.tender_id)
                        .where(db.tender_meta.c.sector != "non_transport")).fetchall()
    from .title_mask import mask
    seen, out = set(), []
    for (t,) in rows:
        t = mask(t) if t else t  # as exported: today's rules for private names (tender_export.build_rows)
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


# ------------------------------------------------------------------------------------------------ the LLM rewrite
def _abbr_lines() -> str:
    seen, lines = set(), []
    for pat, en, his in ABBREVIATIONS:
        show = re.sub(r"\(\?-i:([^)]*)\)", r"\1", pat).replace("\\.", ".").replace("\\s?", "").replace("\\s*", "")
        show = re.sub(r"\(\?=[^)]*\)", "", show).replace("?", "").replace("(?:", "(").replace("\\", "")
        key = (en, his[0])
        if key in seen:
            continue
        seen.add(key)
        lines.append(f"  {show} = {en} / {his[0]}")
    return "\n".join(lines)


SYSTEM = """You rewrite the titles of Indian government tenders (road, bridge, metro and rail works) so that ordinary \
readers understand them, in English and in Hindi. You only rewrite what the title says. A program checks every \
rewrite against the official title and throws away any that breaks a rule, so follow them exactly.

Rules for both languages:
1. Keep every number exactly as written: lengths, km and chainage (7.175, 12+300, 2/2, 0.000 to 3.500), ward, road, \
house, lot and package numbers, counts (02 Nos), years (2026-27), amounts, ids and codes. Same digits, 0-9 only: do not \
round, convert units, change "02" to "2", reformat years or ranges ("2026 27" and "2026 2027" stay as they are), \
spell a number in words, drop one, repeat one or add one. Exceptions: a lane count may be written in words (4L = \
four-lane), an ordinal in Hindi words (3rd call = तीसरी कॉल).
2. Keep every name: places, villages, roads, rivers, schemes, offices, institutions, temples, people's names that \
are part of a place name. Never translate, shorten, replace, explain or add a name. Fix the spelling of ordinary \
words (lenght = length, maintanance = maintenance, specail = special), never of names.
3. Add nothing the title does not say: no district, state, purpose, length or kind of work. If it says survey, do \
not write construction; if it says repair, do not write construction. Do not complete a title that is cut off \
("..."): keep the cut.
4. "[name withheld]" stands for a private person's name: copy it exactly, in both languages, as often as it appears.
5. Abbreviations: you may spell out only those in the list below. Keep every other abbreviation or code exactly as \
written, in Latin letters, in both languages (KNT, STMC, PHC, SITC, PDNA, FY, R/R, W-25, Sl.No. ...): never guess \
what one means. Keep Roman numerals (Phase II, Package-IV) as written.
6. Drop labels that only introduce the title ("Name of work:", "Sub:"), and the full stop at the end.

English:
- Translate Hindi words, in Devanagari or in Latin letters, into plain English (mukhya marg / मुख्य मार्ग = main road; \
se ... tak = from ... to; ke / ka / ki = of; me / mein = in; gram = village; nirman karya = construction; vishesh \
marammat = special repair; sampark marg = link road; chaudikaran = widening; sudridhikaran = strengthening; navinikaran \
= renewal; sarvekshan / सर्वे = survey; hote hue = via; ki aur / ki or / ki taraf = towards; avashesh / awashesh \
bhag = remaining part). Read the Hindi grammar carefully: "A se B tak" is from A to B; "X ke ghar tak" is up to X's \
house. Write Devanagari names in normal Latin spelling (रुद्रसेन = Rudrasen).
- Sentence case: capital letters for the first word and for names; NH, SH, MDR, ODR, PWD, CC, RCC, DGPS, BOQ, EPC and \
other abbreviations in capitals. Never ALL CAPS.
- Keep it close to the official title's order and length; use "from A to B", "A–B road".

Hindi:
- Natural, plain Hindi in Devanagari. Write names in Devanagari as they sound (Rudrasen = रुद्रसेन, Dongriguda = \
डोंगरीगुडा). Keep digits 0-9 and keep abbreviations in Latin capitals (except where the list gives Hindi words).

Abbreviations you may spell out (short form = English / Hindi):
{ABBR}

Example: "जोबा मुख्य मार्ग रुद्रसेन से dongriguda karanjipani marg lenght 7.175 me DGPS सर्वे कार्य" ->
  en: "DGPS survey of the Joba main road, Rudrasen to Dongriguda–Karanjipani road, length 7.175"
  hi: "जोबा मुख्य मार्ग, रुद्रसेन से डोंगरीगुडा–करंजीपानी मार्ग, लंबाई 7.175 में DGPS सर्वे कार्य"
Example: "SR OF JAHANGEERPUR SAMPARK MARG KM 2 TO 4.500" ->
  en: "Special repair of the Jahangeerpur link road, km 2 to 4.500"
  hi: "जहांगीरपुर संपर्क मार्ग की विशेष मरम्मत, किमी 2 से 4.500"

Return JSON: {"items": [{"id": <the title's number>, "en": "...", "hi": "..."}]}, one item per title, in order."""

SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {"id": {"type": "integer"}, "en": {"type": "string"}, "hi": {"type": "string"}},
        "required": ["id", "en", "hi"], "additionalProperties": False}}},
    "required": ["items"], "additionalProperties": False,
}


_HINDI_GRAMMAR = re.compile(r"(?i)(?<![a-z])(?:se|tak|ke|ka|ki|kee|me|mein|main|mai|ko|par|per|hetu|evam|avam|awam|"
                            r"hote|huye|hue|nirman|karya|karye|kary|marammat|maramat|sampark|gram|ghar|makan|wali|wale)"
                            r"(?![a-z])")


def model_for(title: str) -> str:
    """The model a title is sent to: Sonnet for Hindi (Devanagari, or at least two Hindi words in Latin letters),
    Haiku for the rest (unless TENDER_TITLES_MODEL names one for all)."""
    if MODEL:
        return MODEL
    if _DEVA.search(title or "") or len(_HINDI_GRAMMAR.findall(title or "")) >= 2:
        return MODEL_HI
    return MODEL_EN


def system_prompt() -> str:
    return SYSTEM.replace("{ABBR}", _abbr_lines())


def user_prompt(titles: list[str]) -> str:
    return "Rewrite these tender titles:\n" + "\n".join(f"{i}. {t}" for i, t in enumerate(titles, 1))


THINKING = os.environ.get("TENDER_TITLES_THINKING", "off")  # "off" (Haiku at low effort) | "adaptive"


def request_params(titles: list[str], model: str, thinking: str | None = None) -> dict:
    p = dict(model=model, max_tokens=16000, system=system_prompt(),
             messages=[{"role": "user", "content": user_prompt(titles)}],
             output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}})
    if (thinking or THINKING) == "off" and model.startswith("claude-haiku"):
        p["thinking"] = {"type": "disabled"}
    return p


def parse_items(text: str, titles: list[str]) -> dict[int, dict]:
    """{index in titles: {"en", "hi"}} from a response's JSON text (items whose id is out of range are dropped)."""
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
        if 0 <= i < len(titles) and i not in out:
            en = names.redact_people(str(it.get("en") or ""))
            hi = names.redact_people(str(it.get("hi") or ""))
            out[i] = {"en": en.strip(), "hi": hi.strip()}
    return out


def _price(model: str) -> tuple[float, float]:
    from .llm import PRICES
    return PRICES.get(model, (0.0, 0.0))


def _store(engine, titles: list[str], items: dict[int, dict], model: str, usage: tuple[int, int], batch: str | None):
    n = max(1, len(items))
    rows = []
    for i, it in items.items():
        rows.append({"title_hash": title_hash(titles[i]), "prompt_version": PROMPT_VERSION, "model": model,
                     "en": it["en"] or None, "hi": it["hi"] or None, "created_at": db.now_iso(),
                     "input_tokens": usage[0] // n, "output_tokens": usage[1] // n, "batch_id": batch})
    if rows:
        with engine.begin() as conn:
            db.upsert(conn, db.tender_title_rewrites, rows, ["title_hash", "prompt_version"],
                      ["model", "en", "hi", "created_at", "input_tokens", "output_tokens", "batch_id"])


def pending(engine, limit: int | None = None) -> list[str]:
    """Titles that have no rewrite for this prompt version yet."""
    from sqlalchemy import select
    with engine.connect() as conn:
        want = wanted_titles(conn)
        have = {r[0] for r in conn.execute(select(db.tender_title_rewrites.c.title_hash)
                                           .where(db.tender_title_rewrites.c.prompt_version == PROMPT_VERSION))}
    out = [t for t in want if title_hash(t) not in have]
    return out[:limit] if limit else out


def _chunks(titles: list[str], n: int) -> list[list[str]]:
    return [titles[i:i + n] for i in range(0, len(titles), n)]


def plan_requests(titles: list[str], per_request: int = PER_REQUEST) -> list[tuple[str, list[str]]]:
    """[(model, titles)]: the titles grouped by model (model_for), `per_request` to a request."""
    by: dict[str, list[str]] = {}
    for t in titles:
        by.setdefault(model_for(t), []).append(t)
    return [(m, ch) for m, ts in by.items() for ch in _chunks(ts, per_request)]


# rough tokens per title (input share of a 20-title request incl. the ~2,700-token prompt; output without thinking)
_EST_TOKENS = (200, 170)


def estimate_usd(plan: list[tuple[str, list[str]]], batch: bool) -> float:
    total = 0.0
    for m, ts in plan:
        pin, pout = _price(m)
        total += len(ts) * (_EST_TOKENS[0] * pin + _EST_TOKENS[1] * pout) / 1e6
    return total * (0.5 if batch else 1.0)


def client_from_env():
    """The paid Anthropic API client: only with TRACKER_LLM_BACKEND=api (the owner asked for the API); raises
    LLMUnavailable otherwise or without a key."""
    from .claude_cli import require_api
    from .llm import LLMUnavailable, load_api_key
    require_api()
    key = load_api_key()
    if not key:
        raise LLMUnavailable("no ANTHROPIC_API_KEY in the environment or ~/.config/infra-tracker/anthropic.env")
    import anthropic
    return anthropic.Anthropic(api_key=key, max_retries=3, timeout=300.0)


def _new_stats(n: int) -> dict:
    return {"pending": n, "sent": 0, "stored": 0, "requests": 0, "failed_requests": 0, "by_model": {},
            "cost_usd": 0.0, "batch": None, "stopped": None}


def _tally(stats: dict, model: str, usage: tuple[int, int], batch: bool) -> None:
    m = stats["by_model"].setdefault(model, {"requests": 0, "input_tokens": 0, "output_tokens": 0})
    m["requests"] += 1
    m["input_tokens"] += usage[0]
    m["output_tokens"] += usage[1]
    pin, pout = _price(model)
    stats["cost_usd"] = round(stats["cost_usd"] + (usage[0] * pin + usage[1] * pout) / 1e6 * (0.5 if batch else 1.0), 6)


DAILY_CALLS = 40  # Claude Code runs a day (800 titles)


def rewrite_pending(engine, *, client=None, budget_usd: float = 0.25, max_calls: int = DAILY_CALLS,
                    use_batch: bool | None = None, limit: int | None = None, per_request: int = PER_REQUEST,
                    workers: int = 4, parallel: int | None = None, minutes: float | None = None,
                    poll_s: float = 30.0, max_wait_s: float = 3 * 3600, state_dir: Path | None = None,
                    log: Callable[[str], None] = print) -> dict:
    """Send the titles that have no rewrite yet (this prompt version) to the model and store the answers.

    Headless Claude Code (the default, or a `claude_cli.ClaudeCLI` as `client`): at most `max_calls` requests,
    `parallel` at a time, none started after `minutes`; a usage limit stops the rest. The paid API (only with
    TRACKER_LLM_BACKEND=api, or an API client given): no more than `budget_usd` buys at the estimated rate (newest
    first is not needed: the store is keyed by title); large runs (more than 40 requests, or `use_batch`) go through
    the Message Batches API (half price; polled until done or `max_wait_s`, the request plan kept under `state_dir` so
    `collect` can finish it later); small daily runs are sent directly. A failed request is split in two once."""
    from . import claude_cli
    todo = pending(engine, limit)
    stats = _new_stats(len(todo))
    if not todo:
        return stats
    plan = plan_requests(todo, per_request)
    if isinstance(client, claude_cli.ClaudeCLI) or (client is None and not claude_cli.api_enabled()):
        if len(plan) > max_calls:
            stats["stopped"] = (f"call cap {max_calls} covers {sum(len(t) for _, t in plan[:max_calls])} of "
                                f"{len(todo)} titles; the rest go on a later run")
            plan = plan[:max_calls]
        if not plan:
            return stats
        client = client or claude_cli.ClaudeCLI.from_env()  # raises LLMUnavailable (claude_cli.Unavailable)
        stats["backend"] = "claude-cli"
        deadline = time.monotonic() + 60 * (claude_cli.STEP_MINUTES if minutes is None else minutes)
        _run_direct(engine, client, plan, stats, parallel or claude_cli.PARALLEL, log, deadline=deadline)
        return stats
    batch = use_batch if use_batch is not None else len(plan) > 40
    if estimate_usd(plan, batch) > budget_usd:
        kept, spent = [], 0.0
        for req in plan:
            c = estimate_usd([req], batch)
            if spent + c > budget_usd:
                break
            kept.append(req)
            spent += c
        stats["stopped"] = (f"budget ${budget_usd:.2f} covers {sum(len(t) for _, t in kept)} of {len(todo)} titles "
                            f"(estimate ${estimate_usd(plan, batch):.2f} for all)")
        plan = kept
    if not plan:
        return stats
    client = client or client_from_env()
    if batch:
        _run_batch(engine, client, plan, stats, poll_s, max_wait_s, state_dir, log)
    else:
        _run_direct(engine, client, plan, stats, workers, log)
    return stats


def _one(client, model: str, titles: list[str]):
    """One direct request: (items, usage, error). `client`: a claude_cli.ClaudeCLI or an Anthropic client."""
    from .claude_cli import ClaudeCLI
    if isinstance(client, ClaudeCLI):
        res = client.ask(system_prompt(), user_prompt(titles), SCHEMA, model=model)
        u = (res.input_tokens, res.output_tokens)
        if not res.ok:
            return None, u, ("limit: " if res.limit else "") + str(res.error)
        items = parse_items(res.text or "", titles)
        return (items or None), u, (None if items else "no items")
    try:
        resp = client.messages.create(**request_params(titles, model))
    except Exception as exc:  # noqa: BLE001
        return None, (0, 0), f"{type(exc).__name__}: {str(exc)[:160]}"
    u = (int(resp.usage.input_tokens or 0), int(resp.usage.output_tokens or 0))
    if resp.stop_reason != "end_turn":
        return None, u, f"stop_reason {resp.stop_reason}"
    text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
    items = parse_items(text, titles)
    return (items or None), u, (None if items else "no items")


def _run_direct(engine, client, plan, stats, workers, log, deadline: float | None = None):
    """The requests `workers` at a time. With a `deadline` (time.monotonic()), none starts after it; a usage limit
    (Claude Code) stops the requests not started (both count as "not_sent")."""
    from concurrent.futures import ThreadPoolExecutor

    from .claude_cli import ClaudeCLI, cli_model
    label = (lambda m: f"claude-code/{cli_model(m)}") if isinstance(client, ClaudeCLI) else (lambda m: m)
    halt: dict = {}

    def run(req, split=True):
        model, titles = req
        if halt or (deadline is not None and time.monotonic() > deadline):
            return [(model, titles, None, None, halt.get("why") or "time limit")]
        items, u, err = _one(client, model, titles)
        if err and err.startswith("limit: "):
            halt.setdefault("why", err)
        out = [(model, titles, items, u, err)]
        if err and not halt and split and len(titles) > 1:  # once: halves (a long answer cut off, a bad item)
            h = len(titles) // 2
            out += run((model, titles[:h]), False) + run((model, titles[h:]), False)
        return out

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for results in ex.map(run, plan):
            for model, titles, items, u, err in results:
                if u is None:  # not started
                    stats["not_sent"] = stats.get("not_sent", 0) + len(titles)
                    stats["stopped"] = stats["stopped"] or f"{err}: the rest go on a later run"
                    continue
                model = label(model)
                stats["requests"] += 1
                _tally(stats, model, u, False)
                if err:
                    stats["failed_requests"] += 1
                    log(f"[titles] {model}: {len(titles)} titles: {err}")
                    continue
                stats["sent"] += len(titles)
                _store(engine, titles, items, model, u, None)
                stats["stored"] += len(items)


def _state_file(state_dir: Path | None, batch_id: str) -> Path:
    from . import config
    d = Path(state_dir or config.DATA_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d / f"tender-titles-{batch_id}.json"


def _run_batch(engine, client, plan, stats, poll_s, max_wait_s, state_dir, log):
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request

    by_id = {f"t{i:05d}": {"model": m, "titles": ts} for i, (m, ts) in enumerate(plan)}
    reqs = [Request(custom_id=cid, params=MessageCreateParamsNonStreaming(**request_params(r["titles"], r["model"])))
            for cid, r in by_id.items()]
    b = client.messages.batches.create(requests=reqs)
    stats["batch"] = b.id
    _state_file(state_dir, b.id).write_text(json.dumps({"batch": b.id, "prompt_version": PROMPT_VERSION,
                                                        "requests": by_id}, ensure_ascii=False))
    log(f"[titles] batch {b.id}: {len(reqs)} requests, {sum(len(r['titles']) for r in by_id.values())} titles")
    t0 = time.monotonic()
    while True:
        b = client.messages.batches.retrieve(b.id)
        if b.processing_status == "ended":
            break
        if time.monotonic() - t0 > max_wait_s:
            stats["stopped"] = f"batch {b.id} still running after {max_wait_s:.0f}s: `tracker tenders titles --collect {b.id}`"
            return
        time.sleep(poll_s)
    collect(engine, client, b.id, stats, state_dir, log)


def collect(engine, client, batch_id: str, stats: dict | None = None, state_dir: Path | None = None,
            log: Callable[[str], None] = print) -> dict:
    """Store the results of an ended batch (its request plan is read from the state file written when it was sent)."""
    stats = stats if stats is not None else _new_stats(0)
    plan = json.loads(_state_file(state_dir, batch_id).read_text(encoding="utf-8"))["requests"]
    for res in client.messages.batches.results(batch_id):
        req = plan.get(res.custom_id)
        if req is None:
            continue
        stats["requests"] += 1
        titles, model = req["titles"], req["model"]
        if res.result.type != "succeeded":
            stats["failed_requests"] += 1
            continue
        msg = res.result.message
        u = (int(msg.usage.input_tokens or 0), int(msg.usage.output_tokens or 0))
        _tally(stats, model, u, True)
        if msg.stop_reason != "end_turn":
            stats["failed_requests"] += 1
            log(f"[titles] {res.custom_id}: stop_reason {msg.stop_reason}")
            continue
        text = next((b.text for b in msg.content if getattr(b, "type", "") == "text"), "")
        items = parse_items(text, titles)
        stats["sent"] += len(titles)
        if items:
            _store(engine, titles, items, model, u, batch_id)
            stats["stored"] += len(items)
        else:
            stats["failed_requests"] += 1
    return stats


def prune(engine) -> int:
    """Delete the stored rewrites of titles no tender has any more (a title masked again with newer rules, a tender
    removed): a rewrite of a title that named a private person must not stay in the store. Returns how many."""
    from sqlalchemy import delete, select
    with engine.connect() as conn:
        keep = {title_hash(t) for t in wanted_titles(conn)}
        if not keep:
            return 0  # no tenders (a fresh database): nothing to compare with
        have = {r[0] for r in conn.execute(select(db.tender_title_rewrites.c.title_hash))}
    gone = sorted(have - keep)
    with engine.begin() as conn:
        for i in range(0, len(gone), 500):
            conn.execute(delete(db.tender_title_rewrites).where(db.tender_title_rewrites.c.title_hash.in_(gone[i:i + 500])))
    return len(gone)


def dump(engine, path: Path) -> int:
    """Write every stored rewrite to a JSON-lines file (to carry a paid-for run to another copy of the database)."""
    from sqlalchemy import select
    n = 0
    with engine.connect() as conn, open(path, "w", encoding="utf-8") as f:
        for r in conn.execute(select(db.tender_title_rewrites)):
            f.write(json.dumps(dict(r._mapping), ensure_ascii=False) + "\n")
            n += 1
    return n


def import_file(engine, path: Path) -> int:
    """Store the rewrites of a `dump` file (upsert by title hash and prompt version); returns how many."""
    cols = {c.name for c in db.tender_title_rewrites.columns}
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = {k: v for k, v in json.loads(line).items() if k in cols}
            if r.get("title_hash") and r.get("prompt_version") and r.get("model"):
                rows.append(r)
    with engine.begin() as conn:
        db.upsert(conn, db.tender_title_rewrites, rows, ["title_hash", "prompt_version"],
                  [c for c in cols if c not in ("title_hash", "prompt_version")])
    return len(rows)


# ------------------------------------------------------------------------------------------------ measuring
def measure(conn, titles: list[str] | None = None) -> dict:
    """How the readable titles came out: counts per language and source, and the check's reasons."""
    titles = titles if titles is not None else wanted_titles(conn)
    res = readable_all(conn, titles)
    c: Counter = Counter()
    why: Counter = Counter()
    for t, r in res.items():
        c["titles"] += 1
        c["en_changed"] += bool(r["en"])
        c[f"en_by_{r['by']['en'] or 'official'}"] += 1
        c[f"hi_by_{r['by']['hi'] or 'english'}"] += 1
        for k, ps in r["why"].items():
            c[f"failed_{k}"] += 1
            for p in ps:
                why[f"{k}: {p.split(' [')[0].split(' missing')[0].split(' added')[0]}"] += 1
    return {"counts": dict(c), "reasons": dict(why.most_common())}
