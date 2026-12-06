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
| title | tender titles in bn, mr, te, ta, gu, and hi where `tender_titles.py` made no checked Hindi title (not exported: see below) | the readable English title (`title_plain.en`, else the official English title); for a title written in Hindi its Hindi form (`title_plain.hi`, else the official Devanagari) | Claude Haiku 5.5, 12 a request |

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
- A place's state, given to the model as context and shown in the table, is the one most rows give (a border project
  lists its neighbours' districts and seats too); the tender lists and the map's towns, which name a place's own
  state, count ten times.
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
- a sane length.

A text the source cut short ("… of Pune Metro Rail Proj…", the 200-character cut of some official names and titles) is
not translated at all: a translation has to guess the rest or move the "…", and the independent check found four such
translations wrong. The page shows it in English.

Places (`check_place`): the language's letters only (a constituency keeps "(SC)" / "(ST)"), each name word found again
by its consonants, nothing much added. Titles (`check_title`): the official title's count of "[name withheld]" in the
translation and in its source; Hindi titles go through `tender_titles.problems`, the check of the Hindi rewrites, against
the English title they were translated from. The export's `tender_titles.withhold` then drops a language whose count of
"[name withheld]" differs from the official title's (a name withheld after the translation was made).

The check cannot tell a wrong meaning that keeps every number, code and name ("survey" written as "construction").

## The second reading

So every checked translation is read once more by another request that only judges (`judge`, `name_judgements`,
Claude Sonnet 5.5 with adaptive thinking at low effort): it sees the source and the translations and lists the wrong
ones (meaning, a number counting something else, a name dropped, added, renamed or translated as a word, the kind of
work, a relation such as "X road to Y link road", "via", "across" a river or which road a section belongs to, anything
added or "corrected", English left over, a word whose everyday meaning differs). Since version `2026-12-06.2` it also
reads each name syllable by syllable as the language's readers would say it and refuses an added or dropped syllable,
consonant or aspirate, and a source misspelling quietly corrected. Version `2026-12-06.3` adds that what the script
cannot write (Tamil's one letter for k / g / kh / gh, Bengali's b for v) and the established spelling of the same name
in the language are not errors, and that a refusal must name a concrete error: `.2` refused 40 % of the Tamil names for
their script.

The versions that count are `JUDGE_ACCEPTED` (`.2`, `.3`); the newest verdict a translation has decides. On
06-Dec-2026 `.2` read every translation `.1` had passed, and `.3` read every one `.1` or `.2` refused (`.1` had refused
Allahabad as इलाहाबाद and Bulandshahar as बुलंदशहर for "spelling"); on the independent check's
second sample both flag the same 7 of its 8 wrong items (the eighth was a text cut short, no longer translated). A model
translation is exported only with a passing verdict that counts, for that exact text; a new one waits (in English)
until it is judged. With an `--i18n-budget` (not used by the daily run: below) the export gives a quarter of it to this
reading and does not read again what `.1` refused. `tracker i18n judge --passed-by <version>` / `--refused-by <version>` give
the current version's reading to what an older one passed or refused.

Translations a reviewer found wrong are listed in `config/i18n_rejected.toml` (language and English text) and never
exported, whatever the check and the judge say.

## Tender titles: made, not shown

Tender titles in bn, mr, te, ta and gu (and in hi where the Hindi rewrite was refused) are translated by Claude Haiku
5.5 and checked, but not exported (`I18N_TITLES=1` exports them; with an `--i18n-budget` the export then also translates new ones). The
independent check of 06-Dec-2026 found 10 of 120 sampled title translations wrong: link roads read as end points or
as another road, a count reassigned ("1000 mm and 2 Nos. 600 mm"), a district added, "construction" dropped, a cut
name completed, aspirates dropped in village names. A second reading caught 7 to 8 of the 10 (Sonnet) while refusing
40 to 50 % of all titles, which still left about 3 % wrong among those it passed. Translating them with Sonnet instead
was projected at about $22 for the 8,045 live titles ($56 for all 20,447) plus about $9 to $23 for their second
reading, and about $3 to $6 a day after that: over this run's $40 limit, so not done. The pages show the English
readable title (and the official one) until a decision; names and places in the tender rows are translated.

## The store and the daily run

`name_translations`: one row per (kind, sha256 of the source text, language, prompt version), with the source text,
the output, its origin, the model and the tokens. The citizen export collects every place, name and title it is about
to write, takes the stored translations, checks them all, keeps those with a passing verdict that counts and not on
the reject list, and writes `i18n/names.<lang>.json`, `i18n/places.<lang>.json`, `title_plain` and the map's place
names.

**The daily run makes no model API call.** LLM work is done with Claude Code (subagents, or headless `claude -p` for
scheduled jobs), not paid API calls, until the owner asks for the API. `scripts/daily.sh` runs the citizen export
without `--i18n-budget` (default 0), so a place or name new since the one-time run of 06-Dec-2026 is shown in English
until a later change translates and judges it with headless Claude Code and stores the result in the same tables. The
LGD step (`tracker i18n lgd`) is a plain web-service read, not a model call, and stays in the daily run.

The API paths stay in the code for when the owner asks for them, and are not run: `--i18n-budget <USD>` translates
and judges new texts first (three quarters of the budget to translating, a quarter to judging; an API failure or a
missing key leaves them in English and never fails the export). `tracker i18n translate --from <export> --batch` does the same for a large backlog through the
Message Batches API (half price); `tracker i18n judge --batch` gives the second reading to a backlog; `tracker i18n status` prints coverage and the
check's and the judge's reasons; `tracker i18n repair` asks once
more, with Sonnet and the checker's reasons, for the translations the check refused (or, with `--wrong <file>`, for the
ones a reviewer found wrong) and replaces them; `tracker i18n dump` / `import` carry a paid run to another copy of the
database. Title translations whose source no tender has any more are
deleted (`prune`: a title masked again under newer rules).

## Measured, 06-Dec-2026

See the pull request for the before / after tables: coverage per language, English-only lines on one page per
language (`scripts/i18n/english_lines.py`), spend, and the independent check
(`~/Workspace/araval/reports/kaamchaluhai-data/reality-check-2026-12-05/verify-i18n-data.md`).
