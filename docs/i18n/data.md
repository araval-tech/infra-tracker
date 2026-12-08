# Names of data in the site's other languages

Written 06-Dec-2026 with data contract 2.36 (`src/infra_tracker/name_i18n.py`); contract 2.37, the same day, adds the
tender titles and what 2.36 left in English, translated and judged by Claude Code (`src/infra_tracker/i18n_cc.py`,
"Claude Code, not the API" below). The site's own words and the backend's
sentences are translated by the strings files ([site.md](site.md)); what still read in English on a Hindi, Bengali,
Marathi, Telugu, Tamil or Gujarati page was the data: "4L of Sonauli – Gorakhpur", "Gorakhpur", a tender's title. This
page says how those get a form in each language, how a wrong one is kept off the pages, and what it costs.

## What is translated, from what

| kind | what | source | model |
|---|---|---|---|
| place | states, districts, Lok Sabha constituencies, metro cities, the map's cities and towns | the English name; official names first (below) | Claude Sonnet 5.5, 40 a request |
| name | highway, state road, rail and metro project names, metro lines, corridors (and a corridor's short name), the works of metro contract awards | the official English name as the export writes it | Claude Sonnet 5.5, 12 a request |
| title | tender titles in bn, mr, te, ta, gu, and hi where `tender_titles.py` made no checked Hindi title (not exported: see below) | the readable English title (`title_plain.en`, else the official English title); for a title written in Hindi its Hindi form (`title_plain.hi`, else the official Devanagari) | Claude Haiku 5.5, 12 a request |

One request asks for every language at once (a text's input is paid once). That was the API run of 06-Dec-2026
(contract 2.36). Since contract 2.37 every new translation is made by Claude Code instead (below), one language per
call. Builder and company names, offices'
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

## Claude Code, not the API (contract 2.37)

No paid model API is called. `i18n_cc.py` runs headless Claude Code, the owner's logged-in `claude -p`, once per call,
through the daily steps' helper `claude_cli.ClaudeCLI`: no tools, no session kept, the user's customisations off
(`--safe-mode`), the prompt as its only system prompt, the answer as JSON checked against a schema, after checking that
Claude Code is logged in with a Claude subscription. The API-key and cloud-provider variables are taken out of the
child's environment, so a call can never fall back to a paid key.

For each language (Tamil first, then Bengali, Telugu, Marathi, Gujarati, Hindi) a run takes every place, name and tender
title the export wants and does not show (no translation that passes the check, the judge and the reject list) and
that Claude Code has not tried yet, then:

1. **translates** it: one language per call (50 titles, 50 names or 100 places), with the rules of the 2.36 prompts
   (`SYSTEM_NAME`, `SYSTEM_PLACE`, `SYSTEM_TITLE`: numbers, road numbers and codes as written, names transliterated not
   translated, nothing added or dropped, "[name withheld]" copied), the language's own words and spellings
   (`LANG_NOTES`), and for titles what the independent check of 06-Dec-2026 found wrong ("X road to Y link road" is
   one road, a count stays with what it counts, no district added, the kind of work kept, every aspirate kept) and the
   checked Hindi title as a guide to how the names sound. A name or place the 2.36 run translated but did not show is
   sent with that translation and the reason it was refused. Model: Sonnet (`I18N_CC_MODEL`). Stored in
   `name_translations` with prompt version `cc-2026-12-06.1` and model `claude-code/<model>`; titles go through
   `names.redact_people` like the Hindi rewrites;
2. puts it through **the same check** as 2.36 (`check_place`, `check_name`, `check_title`: numbers, road numbers,
   codes and the count of "[name withheld]" identical, the language's script only, every name found again by its
   consonants);
3. has it **judged by another, fresh Claude Code session** that never saw the translator's prompt: the 2.36 judge's
   rules (`SYSTEM_JUDGE`, version `.3`) for one language, and a verdict for every item, OK or WRONG with the concrete
   error. Model: Opus (`I18N_CC_JUDGE_MODEL`), another model than the translator. Stored in `name_judgements` with judge
   version `cc-2026-12-06.1`, which counts (`JUDGE_ACCEPTED`) and, being newest, decides;
4. in a language whose independent sample check found more than one wrong translation in 80 after that one low-effort
   judge pass (`CC_RECHECK_LANGS`: Tamil 6, Bengali 5 and Marathi 7 in the checks of 06/07-Dec-2026; Telugu had 1 and
   keeps it), the **strict reading** decides instead: another fresh Opus session at high effort, with the judge's rules
   plus what those checks found (`recheck_system`: doubled consonants and the state's own spelling of a place, long
   vowels added, Hindi words such as "me" or "पुलपहुंच मार्ग" written as names, English words left or only written in the
   script, Latin ordinals and "of", a word with another everyday meaning, a phase or an ODR number attached to the wrong
   thing). Judge version `cc-2026-12-06.2`; there only its OK shows a translation. Hindi and Gujarati, translated after
   those checks, go to the strict reading directly; Telugu joined on 08-Dec-2026, when a fresh check after the retries
   found 7 wrong in 80 after its one low-effort judge pass. Where the pooled fresh checks after the strict reading stay
   above 2.5 % wrong (Tamil and Bengali titles and names, Marathi titles), a second strict reading by another fresh
   session decides (`CC_SECOND_PASS`, judge version `cc-2026-12-06.4`);
5. translates once more, with the reason, what the check or a judge refused, and checks and judges the new one in
   fresh sessions (`--retries 1`); what is refused again stays English.

Calls are large (50 to 100 items) and, by default, one at a time (`--workers 1`): the plan's limits are shared with
the owner's daily pipeline and sessions. A usage limit stops the run at once (no retry loop); what is not done stays
English for the next run. `--retry-since <time>` picks up the retries of a run that stopped, `--shard i/n` splits a
language between runs.

`name_i18n.load` puts a key's Claude Code translation first and keeps the API's after it: the export shows the first that
passes the check, the reject list and a verdict that counts, so a name the 2.36 run showed keeps its translation.

The one-time run of 06 and 07-Dec-2026 (`tracker i18n cc --from <export>`, run per language) and its independent
checks (one fresh Claude Code session per language reading a sample of 40 shipped names and 40 shipped titles) are in
the pull request; its work lists, every call's items and every verdict are kept in
`~/Workspace/araval/reports/kaamchaluhai-data/i18n-full-2026-12-06/`, and the stored rows are carried to the server's
database with `tracker i18n import` (below).

## Tender titles (contract 2.37)

A language whose independent sample checks still find more than one wrong title in 40 after the strict reading keeps
its tender titles in English (`TITLES_HELD`; `I18N_TITLES_HELD` sets it; none since 08-Dec-2026): Marathi since 08-Dec-2026 (3, then 4 in a
fresh sample, mostly village names misspelt). Its names and places are shown. Its titles get a second strict reading
by another fresh session (`CC_SECOND_PASS`; judge version `cc-2026-12-06.3`, then `.4` with the prompt fixed for
village names that keep "Ka" or "Majra"; `I18N_CC_SECOND_PASS` overrides) and are shown only with its OK and when a
fresh check then finds at most one wrong title in 40. Gujarati's titles were held after a check found 3 wrong in 40 and
shown after a fresh sample found 1.

Tender titles in bn, mr, te, ta and gu, and in hi where `tender_titles.py` made no checked Hindi title, are exported
since 2.37 (`I18N_TITLES=0` turns them off): the Claude Code translation of the readable English title
(`title_plain.en`, else the official English title), or for a title written in Hindi of its Hindi form, when it passes
the check and its judge. A title written in Hindi is not translated into Hindi (the Hindi pages show it as published).
The API's Haiku translations of 06-Dec-2026 (10 of 120 sampled wrong) have no verdict that counts and are never shown.
`tender_titles.withhold` still drops a language whose count of "[name withheld]" differs from the official title's, and
the tender export check still fails on one. A title whose masked text changes (newer name masking) is a new source:
its old translations are deleted (`prune`) and the daily step translates it again.

## The store and the daily run

`name_translations`: one row per (kind, sha256 of the source text, language, prompt version), with the source text,
the output, its origin, the model and the tokens. The citizen export collects every place, name and title it is about
to write, takes the stored translations, checks them all, keeps those with a passing verdict that counts and not on
the reject list, and writes `i18n/names.<lang>.json`, `i18n/places.<lang>.json`, `title_plain` and the map's place
names.

**The daily run makes no model API call.** `scripts/daily.sh` runs the citizen export with `--i18n-cc-max 3000
--i18n-cc-minutes 45 --i18n-cc-workers 1` (I18N_CC_MAX, I18N_CC_MINUTES, I18N_CC_WORKERS): before choosing, the
export's i18n step deletes the title translations no tender has any more (`prune`), then translates and judges with
headless Claude Code what is new (a new tender's title, a title masked again, a new name or place): at most 3,000
translations of each kind, Tamil first, for at most 45 minutes, one call at a time. A usage limit stops it at once; a
missing `claude`, a failed call or the time limit leaves the rest in English for the next day. Nothing in it can fail the export. The translations and verdicts are in the two tables; the daily
log gets the counts per language only (no titles in the logs). `tracker i18n cc` does the same by hand on an export directory (`--dry-run --work-file` writes
the work list only). The LGD step (`tracker i18n lgd`) is a plain web-service read, not a model call, and stays in the
daily run.

The API paths stay in the code for when the owner asks for them, and are not run: `--i18n-budget <USD>` translates
and judges new texts first (three quarters of the budget to translating, a quarter to judging; an API failure or a
missing key leaves them in English and never fails the export). `tracker i18n translate --from <export> --batch` does the same for a large backlog through the
Message Batches API (half price); `tracker i18n judge --batch` gives the second reading to a backlog; `tracker i18n status` prints coverage and the
check's and the judge's reasons; `tracker i18n dump --version cc-2026-12-06.1` writes only what Claude Code made;
`tracker i18n repair` asks once
more, with Sonnet and the checker's reasons, for the translations the check refused (or, with `--wrong <file>`, for the
ones a reviewer found wrong) and replaces them; `tracker i18n dump` / `import` carry a paid run to another copy of the
database. Title translations whose source no tender has any more are
deleted (`prune`: a title masked again under newer rules).

## Measured, 06-Dec-2026

See the pull request for the before / after tables: coverage per language, English-only lines on one page per
language (`scripts/i18n/english_lines.py`), spend, and the independent check
(`~/Workspace/araval/reports/kaamchaluhai-data/reality-check-2026-12-05/verify-i18n-data.md`).
