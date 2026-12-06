# Names of data in the site's other languages

Written 06-Dec-2026 with data contract 2.36 (`src/infra_tracker/name_i18n.py`). The site's own words and the backend's
sentences are translated by the strings files ([site.md](site.md)); what still read in English on a Hindi, Bengali,
Marathi, Telugu, Tamil or Gujarati page was the data: "4L of Sonauli – Gorakhpur", "Gorakhpur", a tender's title. This
page says how those get a form in each language, how a wrong one is kept off the pages, and what it costs.

## What is translated, from what

| kind | what | source | model |
|---|---|---|---|
| place | states, districts, Lok Sabha constituencies, metro cities, the map's cities and towns | the English name; official names first (below) | Claude Sonnet 5.5, 40 a request |
| name | highway, state road, rail and metro project names, metro lines, corridors (and a corridor's short name), the works of metro contract awards | the official English name as the export writes it | Claude Sonnet 5.5, 12 a request |
| title | tender titles in bn, mr, te, ta, gu, and hi where `tender_titles.py` made no checked Hindi title | the readable English title (`title_plain.en`, else the official English title); for a title written in Hindi its Hindi form (`title_plain.hi`, else the official Devanagari) | Claude Haiku 5.5, 12 a request |

One request asks for every language at once (a text's input is paid once). Builder and company names, offices'
names, quotes from sources and publishers' names are not translated: they stay as written and are marked `lang="en"`.

Official names of places, where an official source gives them:

- **States** and union territories: the site's reviewed strings (`state_name` in `app/src/i18n/<lang>.json`), origin
  `strings`.
- **Districts**: the Local Government Directory (LGD, Ministry of Panchayati Raj): the web service
  `lgdirectory.gov.in/webservices/lgdws/districtList` gives each district's name in its state's own language
  (`districtNameLocal`). `tracker i18n lgd` reads it at most weekly (one POST per state through the polite client:
  robots.txt, the project's user agent `infra-tracker/0.1`, at least 2.5 s apart; no login, no captcha; the directory's
  download page is captcha-gated and is never used). A name is kept only in the language the state writes in
  (Maharashtra's Marathi names on Marathi pages, never on Hindi ones) and only when it is in that language's script:
  on 06-Dec-2026, 255 of 530 districts of the states concerned (Hindi 162: Madhya Pradesh, Chhattisgarh, Jharkhand,
  Bihar and a few in Rajasthan and Haryana; Marathi 36; Telugu 39; Bengali 8; Tamil 8; Gujarati 2; many states fill the
  field with the English name in capitals). Origin `lgd`, `ref` the LGD district code.
- Everything else is written in the language's script by the model and flagged so (origin `model`) in
  `i18n/places.<lang>.json`, the per-language table a reviewer reads. No official multilingual list of Lok Sabha
  constituencies or towns was found that is open without a captcha.

## The check

Nothing the model writes is shown unchecked; a text that fails is not exported and the page shows the English one.
`check_name` (names; titles go through it too):

- **numbers**: the same numbers as the source, as written (`tender_titles.numbers`: km and chainage, package numbers,
  lane counts written as "4L" or "four-lane", ordinals); the language's own digits are read as digits, and the site
  prints 0-9;
- **road numbers**: the same NH / SH / NE / MDR / ODR numbers;
- **codes**: every short form in capitals, Roman numeral and code with digits of the source ("ABP-I",
  "LMNHP-EW-II (WB)-4", "OMT-27A", "EPC") is in the output in Latin letters, or spelled with the language's letter
  names (CC as সিসি); only a short list may be written in words (4L, PS, Km, Pkg, Ch., No., Rly, Jn, state short forms);
- **names**: every word of the source that is no ordinary English or Hindi word (the word lists of
  `tender_title_words.py`, `name_words.txt`) is found again in the output by its consonants, read across scripts:
  Bengali, Gujarati, Tamil and Telugu letters are read as their Devanagari counterparts, Tamil's single letters for
  k / g, c / j / s, t / d, p / b and Bengali's b / v are folded, nasals are one, a case ending glued to a name is allowed
  ("கடமதிஹாவில்"), "-gaon" may be "-gav";
- **script**: letters of the language's script only, apart from those codes; no other Indian script;
- a sane length, and a name cut short with "…" stays cut.

Places (`check_place`): the language's letters only (a constituency keeps "(SC)" / "(ST)"), each name word found again
by its consonants, nothing much added. Titles (`check_title`): the official title's count of "[name withheld]" in the
translation and in its source; Hindi titles go through `tender_titles.problems`, the check of the Hindi rewrites, against
the English title they were translated from. The export's `tender_titles.withhold` then drops a language whose count of
"[name withheld]" differs from the official title's (a name withheld after the translation was made).

The check cannot tell a wrong meaning that keeps every number, code and name ("survey" written as "construction").
That is what the independent sample check below measures.

## The store and the daily run

`name_translations`: one row per (kind, sha256 of the source text, language, prompt version), with the source text,
the output, its origin, the model and the tokens. The citizen export (`tracker citizen-export --i18n-budget 0.6` in
`scripts/daily.sh`) collects every place, name and title it is about to write, translates the ones the store lacks
(at most the budget, direct requests; an API failure or a missing key leaves them in English and never fails the
export), checks them all, and writes `i18n/names.<lang>.json`, `i18n/places.<lang>.json`, `title_plain` and the
map's place names. `tracker i18n translate --from <export> --batch` does the same for a large backlog through the
Message Batches API (half price); `tracker i18n status` prints coverage and the check's reasons; `tracker i18n dump` /
`import` carry a paid run to another copy of the database. Title translations whose source no tender has any more are
deleted (`prune`: a title masked again under newer rules).

## Measured, 06-Dec-2026

See the pull request for the before / after tables: coverage per language, English-only lines on one page per
language (`scripts/i18n/english_lines.py`), spend, and the independent check
(`~/Workspace/araval/reports/kaamchaluhai-data/reality-check-2026-12-05/verify-i18n-data.md`).
