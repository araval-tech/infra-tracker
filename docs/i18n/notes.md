# Indian-language translations: findings

Written 2026-11-28 with the first translations of the two string files into Hindi (`hi`), Bengali (`bn`),
Marathi (`mr`), Telugu (`te`), Tamil (`ta`) and Gujarati (`gu`). The term list they follow is
[glossary.md](glossary.md).

**Status in one line:** the twelve locale files exist and pass the mechanical checks; nothing is wired into the
site yet, no native speaker has read any of it, and about one string in five cannot read fully naturally until
the code that assembles it changes.

**Update 2026-11-29:** reviewed in [review-2026-11.md](review-2026-11.md). The review found and fixed 186 meaning
errors and translated the drift keys listed below. The six app files now match the current `en.json` key set, plus
`i18n.machine_notice`. Every change is listed in `scripts/i18n/review-2026-11-changes.json`.

**Update 2026-11-29 (b):** the ~400 strings the English gained since (plural pairs, oblique durations, planned-event
nouns, source and cost labels) are translated and blind-checked in [review-2026-11b.md](review-2026-11b.md);
`app/src/i18n/fallback.json` is empty. Changes: `scripts/i18n/review-2026-11b-changes.json`.

## 1. What was translated, and from what

Translated from a snapshot of the English files taken at the start of the work:

| Snapshot of | sha256 |
|---|---|
| `app/src/i18n/en.json` | `99c009632f0eba291274ea363903285f06bc0201991da198b837a01e0105f626` |
| `src/infra_tracker/strings/en.json` | `8f3b15f701938861fd743911037e10eeb053dfdfa0e176d0b952e03a5b38abc9` |

| File | Strings | Translated | Copied unchanged by rule |
|---|---|---|---|
| `app/src/i18n/<lang>.json` | 1,920 | 1,884 | 36 (placeholder-only strings, `locale.dir`, `site.name`; `locale.name` is the language's own name) |
| `src/infra_tracker/strings/<lang>.json` | 1,068 (+ `_meta`) | 1,001 | 67 (agency short codes, placeholder-only strings; `agency.metro` is the native word) |

Each backend file carries the snapshot hash in `_meta.translated_from`.

**Drift already present.** While this work ran, `app/src/i18n/en.json` changed (1,931 strings at the time of
writing). Against the snapshot:

- 15 keys added (not translated; `t()` falls back to English): `tenders.name_withheld`,
  `summary.c.kind.*` (11 keys), `summary.s.tender`, `summary.s.tender_nowhere`, `faq.builder_one_some`.
- 4 keys removed (still present in the six files, harmless): `summary.p.work`, `summary.c.late.one`,
  `summary.c.late.other`, `summary.c.due_range`.
- 5 keys reworded in English (the translations follow the old wording): `summary.c.is_km`, `summary.c.is`,
  `summary.c.is_one_km`, `summary.c.is_one`, `summary.c.kind_default`.

`src/infra_tracker/strings/en.json` had not changed.

**Checks run** (script kept outside the repo; it compares each file with the snapshot): same key set and order,
same placeholder set per key, valid UTF-8 JSON, HTML tags byte-identical, no stray braces, edge spaces kept, no
native digits, no text in another language's script, and every backend string survives Python `str.format`.
All twelve files pass with 0 errors. The only strings still in English are the deliberate ones: proper nouns
(agency long names, the 18 railway zone names, World Bank / Asian Development Bank, OpenStreetMap, NHAI Data
Lake, data.gov.in), contract abbreviations, and `mode_glossary.*` (lookup ids, not text).

**How it was produced.** Glossary first; then each language was translated in three parts by separate AI
translators working from the glossary; then one AI sub-editor pass per language harmonised the three parts
(83 to 176 lines changed per language), resolved every key that exists in both files so it reads the same, and
re-read samples. No human and no translation service was involved.

## 2. Wiring that does not exist yet

The files are not loaded by anything. To serve a second language the site needs, at least:

- `app/src/i18n/index.ts`: `LOCALES = ['en']` and `DICTS = {en}` only; `Messages = typeof en` will reject a
  locale file whose key set differs (see the drift above).
- No locale route segment. 25 call sites use `getT(DEFAULT_LOCALE)`, most at module scope (for example
  `app/src/lib/seo.ts:9`, `app/src/app/p/[id]/page.tsx:29`, `app/src/app/layout.tsx:10`).
- `app/src/app/layout.tsx:31` hard-codes `<html lang="en-IN">`; `app/src/lib/seo.ts:77,84,106,136` hard-code
  `locale: 'en_IN'` and `inLanguage: 'en-IN'`; `app/scripts/seo-audit.mjs:73-74` fails any page whose lang is not
  `en-IN` and warns on `hreflang`.
- Backend: `plain.strings(locale)` can read another file, but `plain.t()` and `plain.plural()` always use
  English (`src/infra_tracker/plain.py:64-71`), and the export writes only `strings.en.json`
  (`src/infra_tracker/citizen_export.py:492-504`).

## 3. Strings that are not safely translatable as they stand

### Rough count

- The translators flagged **550 of the 2,988 strings (18%)** as not fully natural in at least one language
  because of how code assembles them; **218 (7%)** were flagged in three or more languages. Per language:
  Marathi 287, Tamil 272, Telugu 250, Gujarati 201, Bengali 167, Hindi 159.
- **213 strings carry a count but have no singular/plural pair** (156 site, 57 backend), against 98 that do.
- **313 strings are lower-case fragments** meant to be dropped into or after other text (169 site, 144 backend).
- In app code: 8 calls blank a placeholder and print the value outside the string, 2 split a sentence on a
  sentinel, about 12 glue a translated string to literal punctuation or another string, 91 `.join(' · ' | ', ')`
  lists, and about 10 helpers contain English words or English grammar.
- Outside the string files altogether: roughly 60 reader-facing English literals or English-pattern regexes in
  `app/scripts/*.mjs`, and roughly 15 in the Python backend.

### The worst 20

1. **Backend sentences reach the page as finished English.** Every exported plain field is `{key, params, text}`
   and the rail, metro and state-road pages print `text`: `app/src/app/r/[id]/page.tsx`,
   `app/src/app/m/[id]/page.tsx`, `app/src/app/s/[id]/page.tsx`, `app/src/lib/summary.ts`,
   `app/scripts/prepare-views.mjs:404` (about 40 uses of `.text` in 21 files). A locale file alone changes
   nothing on those pages. Either export once per locale, or re-render from `key` + `params` on the site.
2. **Code parses English backend text.** `app/src/app/r/[id]/page.tsx:34` does `r.late.text.split(' past ')`;
   `app/scripts/og-images.mjs:265` does `late_text.split(':')[0].replace(/ \(\d+ days\)/, '')`;
   `app/scripts/prepare-views.mjs:241` rewrites `^Reported complete` to `Due to be complete`. These break
   silently on translated text.
3. **Dates inside backend text are English.** `plain.fmt_date` uses `strftime('%d-%b-%Y')`
   (`src/infra_tracker/plain.py:125-130`), so backend sentences carry `30-Jan-2026` whatever the language, in a
   different format from the site's own dates (`locale.months` is translated and used only by the app).
4. **A date placeholder with one preposition.** `{date}` can be a day, a month or a year
   (`verdict.due`, `verdict.opened`, `when.*`, `metro.when.*`, `sh.when.*`, about 120 strings). No single
   postposition fits all three in any of the six languages, so every translator fell back to `label: {date}`.
   Correct, but clipped. A helper that returns the date already inflected ("30 Jan 2026 को", "Jan 2026 में")
   would let these be sentences.
5. **Durations are built in the nominative and then put before a postposition.** `duration.long.*`,
   `unit.*` + `human.join`, `delta.later/earlier`, `late.by_human`, `daySpan()` and `duration()` in
   `app/src/i18n/index.ts:83-110`. Telugu needs the oblique before తర్వాత ("3 నెలల తర్వాత"), Marathi and
   Gujarati similar; sixteen Telugu strings were recast around it. **Needs a per-language duration helper**
   (number agreement, oblique form, order, joiner).
6. **Short durations have no plural keys.** `duration.short.ym`, `.y`, `.m` ("{y} yr {m} mo"). Marathi
   `{m} महिने` is wrong after 1; Telugu and Gujarati use abbreviations (`సం.`, `నె.`, `માસ`) only to dodge this.
   **Needs plural variants or the same duration helper.**
7. **A second, English-only duration builder.** `movedBy()` in `app/src/lib/format.ts:122-127` writes
   "1 year and 9 months" with literal `year`, `month`, `day`, `s` and ` and `.
8. **Lists joined with a literal English "and".** `listAnd()` in `app/src/lib/summary.ts:16` (`' and '`),
   `app/src/components/search/search-box.tsx:17` (`search.kind.and`), `plain.join_list`
   (`src/infra_tracker/plain.py:79-83`, `list.sep` + `list.and`). Bengali, Telugu and Tamil lists normally use
   commas only or a clitic; the standalone word ("మరియు", "மற்றும்") reads as translationese.
9. **English articles and capitalisation applied in code.** `theName()` adds "the " by regex
   (`app/src/lib/summary.ts:20`); `lowerFirst()` (`summary.ts:11`); `.toLowerCase()` on translated status labels
   (`app/src/app/metro/[city]/page.tsx:30`, `components/project/frame-data.tsx:236`, `brief.tsx:136`);
   `charAt(0).toUpperCase()` in 5 places; `rollup_text.lower()` in `src/infra_tracker/enrich_export.py:484,489`.
   Harmless for scripts without case, but they mark places where one string is reused in two grammatical roles.
10. **A number printed outside its sentence.** `app/src/components/home/home-view.tsx:325` calls
    `t('home.metro_sentence', {late: ''})` and prints the number in a styled span before it, so the sentence
    must start with the count. All six languages want the total first ("of {total} lines, {late} are late").
    Same pattern: `components/evidence.tsx:328` (`costlog.also`), `components/project/story.tsx:374,376`
    (`project.package_of` with `name: ''` then a link appended).
11. **Sentence stubs that end where a link begins.** `facts.package_of` ("{pkg} of {n} in the"),
    `changes.feed_lead` ("The same list is available as an"), `about.*` and `privacy.contact_body` split on a
    sentinel (`app/src/app/about/page.tsx:16`, `app/src/app/privacy/page.tsx:21`). Verb-final languages need the
    link in the middle of the sentence. Pass the link as a placeholder instead.
12. **Status words dropped into a sentence.** `note.nhai_still` + `note.status.*` (ten fragments),
    `project.mode_conflict` and `flags.mode_conflict` (a whole `mode.*` phrase), `recon.corridor` (`{rollup}`).
    Flagged in all six languages; rendered after a colon to avoid agreement.
13. **Roll-up chips joined into one line.** `corridor.rollup.*`, `place.line.*`, `hub.p_*`, `frame.*.note.*`
    ("{n} late", "{n} done", "of {n} packages", "{count} being built, {late} late"). The verb or participle has
    to agree with a noun that is in another fragment, and "of {n}" must come before the number it qualifies in
    all six languages. About 90 strings.
14. **"Planned" wrapped around a past-tense event label.** `enrich.ev.planned`, `story.next.planned`,
    `metro.ev.*` with `{event}`: gives "उद्घाटन हुआ (योजना में)" (inaugurated (planned)). Needs noun forms of the
    event labels as separate keys.
15. **Case endings on Latin-script names.** `{state}`, `{place}`, `{name}`, `{agency}`, `{portal}` in about 150
    strings ("in {state}", "{agency}'s data", "part of {name}"). Hindi, Marathi and Gujarati write the
    postposition as a separate word and are fine. Bengali needs `-র` / `-এর` / `-য়` / `-তে` by the last sound
    of the name (85 strings were recast to avoid it; some remain). Telugu and Tamil attach endings and were
    recast with helper nouns ("{place} பகுதியில்", "{state} పరిధిలో"), which is loose for a union territory.
    Native-script names for states, districts and cities would remove most of this.
16. **One key, two roles.** `tenders.history.awarded` takes `{name}` that may be replaced by the phrase
    `tenders.history.withheld`; `who.mode_contractor` likewise with `contractor.withheld`. The sentence cannot
    be built around a company name and a clause at once.
17. **Nouns inserted into a frame that fixes their gender or classifier.** `cr.what.structure` /
    `cr.what.structure_km` ("A {km} km {structure} in {city}"), `summary.c.is_km` (`{kind}`),
    `project.what_body.widening` (`{nh}` and `{lanes}` spliced mid-phrase), `sh.what.on_sh` (" on SH-{sh}"
    appended with a leading space).
18. **English labels made in build scripts.** `SOURCE_LABELS` in `app/scripts/prepare-data.mjs:111-117`
    ("PIB press release", "Parliament answer…", "News report"); `'Package ' + …`, `'Section ' + …`,
    `'Phase ' + …` in `app/scripts/prepare-views.mjs:113-127` and `src/infra_tracker/changes_export.py:193`;
    `PORTAL_LABEL … + ' eProcurement'` in `app/src/components/tenders/tender-list.tsx:146,207`;
    `x.label.replace(/^Pkg\s*0*/i, …)` in `components/project/related.tsx:88`; `OLD_LABELS` in
    `app/src/lib/format.ts:103-119` (old English status words rewritten to new English ones).
19. **English labels made in the backend outside the strings file.** `SECTOR_LABELS` and `KIND_LABELS` in
    `src/infra_tracker/tender_export.py:55-57`; `timeline.py:24,241-243` ("{agency} Data Lake record: …",
    "bids close"); `registry.py:412,621` ("first observed …; NHAI does not date the figure");
    `enrich_export.py:936` ("sum of {n} packages"); `corridors.py:836` ("Spur to …"); stored event titles
    ("titles carry the wording of the day they were extracted", `enrich_export.py:245`).
20. **Plural selection differs between site and backend.** The site uses `Intl.PluralRules(locale)`
    (`app/src/i18n/index.ts:27-31`): for Hindi, Bengali and Gujarati that selects `one` for 0 as well as 1,
    so "0 महीना" appears where "0 महीने" is wanted. The backend uses `count == 1`
    (`src/infra_tracker/plain.py:70-71`). All six languages need only `one` and `other`, but they need them on
    the 213 count strings that have none today.

Also noted, smaller:

- `metro.late_caveat_prefix` ("Measured") is not referenced anywhere in `app/src` or `app/scripts`; it looks
  dead. Its translations are guesses.
- Numbers are formatted with `toLocaleString('en-IN')` in about 15 places: Western digits with Indian
  grouping, which is what the translations assume. Nothing to change.
- Text in images: the NH shield (`app/src/components/marks.tsx`) draws "NH" and a number, both kept Latin.
  Open Graph cards are the real problem: see fonts below.
- Content that is data, not strings, stays English by design: project and package names, descriptions, tender
  titles, contractor names, source titles and quotes, map place labels (GeoNames, Latin).
- `mode_glossary.*` values are lookup ids and must stay byte-identical in every locale file.

### Keys that need a per-language plural or ordering helper

`duration.short.ym`, `duration.short.y`, `duration.short.m`, `duration.long.ym`, `human.join`, `unit.*`,
`delta.later`, `delta.earlier`, `late.by_human`, `late.by_days.*`, `card.late_by`, `verdict.late`,
`verdict.left`, `verdict.opened_late`, `timeline.late_gap`, `timeline.opened_gap`, `hub.late_by`,
`hub.sum_worst`, `home.half_late`, `project.late_answer.*`, `list.and`, `list.sep`, `search.kind.and`,
`enrich.sources.join`, `corridor.rollup.sep`, and the helpers `daySpan()`, `duration()`, `movedBy()`,
`listAnd()`, `plain.human_days()`, `plain.human_delta()`, `plain.join_list()`.

## 4. Fonts

The site ships Barlow (400, 600, 700) and Barlow Condensed (600, 700) as Latin subsets of about 22 KB each, plus
a small symbols subset (`app/src/fonts`, `app/src/app/globals.css:5-18`). **Barlow has no glyphs for any of the
five scripts** needed here: Devanagari (Hindi, Marathi), Bengali, Telugu, Tamil, Gujarati. Today such text
falls through `--font` to `system-ui`: Noto Sans on Android, the system Indic faces on iOS, Nirmala UI on
Windows. That renders, but with different x-height and weight from Barlow, often no true 600, and no condensed
face where `--font-cond` is used (9 places).

Recommendation: self-host **Noto Sans Devanagari, Noto Sans Bengali, Noto Sans Telugu, Noto Sans Tamil and Noto
Sans Gujarati** (SIL Open Font Licence), the same three weights, each declared with its script's
`unicode-range` so a page downloads only the script it shows and English pages download nothing new. Put them
after Barlow in `--font` so Latin names, numbers and `₹` stay in Barlow.

Approximate size per weight, full script (conjuncts make finer subsetting unsafe). Estimated from the Noto
TTFs installed on this machine (gzip measured; woff2 is usually 15 to 25% smaller). Nothing was downloaded and
no woff2 was built, so treat these as estimates:

| Script | TTF | gzip (measured) | woff2 (expected) | Three weights |
|---|---|---|---|---|
| Devanagari | 229 KB | 96 KB | 75–90 KB | about 250 KB |
| Bengali | 202 KB | 96 KB | 75–90 KB | about 250 KB |
| Gujarati | 205 KB | 85 KB | 65–80 KB | about 220 KB |
| Telugu | 195 KB | 80 KB | 60–75 KB | about 200 KB |
| Tamil | 73 KB | 36 KB | 28–34 KB | about 95 KB |

Ways to cut that: ship 400 and 600 only and let 700 map to 600; or one variable file per script (not measured).
For the condensed headings, the Anek family (Anek Devanagari, Bangla, Telugu, Tamil, Gujarati; OFL, variable
width axis) is the nearest open match to Barlow Condensed; not evaluated here.

**Open Graph cards.** `app/scripts/og-images.mjs:40-48` loads only Barlow and renders with satori 0.63. Two
problems: no Indic glyphs, and satori does not apply the OpenType shaping these scripts need (conjuncts, vowel
reordering), so adding a Noto font is not enough. Localised cards need a renderer with real shaping (a headless
browser screenshot, or resvg/Pango with HarfBuzz). There are 2,361 cards today; six more languages multiplies
that unless cards stay English.

## 5. Line length and layout

Measured on the site file, counting visible characters (combining marks excluded):

| Language | All text vs English | Short labels, median | Short labels, 90th percentile | Labels more than 1.5× English |
|---|---|---|---|---|
| Hindi | 0.91 | 0.84 | 1.29 | 47 of 985 |
| Marathi | 0.94 | 0.86 | 1.30 | 45 of 985 |
| Gujarati | 0.88 | 0.85 | 1.21 | 32 of 986 |
| Bengali | 0.95 | 0.92 | 1.47 | 72 of 985 |
| Telugu | 0.84 | 0.88 | 1.40 | 68 of 986 |
| Tamil | 1.13 | 1.14 | 1.80 | 202 of 985 |

Character counts understate width: Indic letters are wider than Barlow's Latin at the same size (roughly 1.2 to
1.4 times, not measured on this site). So expect on screen: **Tamil about 50 to 60% longer** than English,
**Telugu and Bengali about 20 to 30% longer**, Hindi, Marathi and Gujarati about 10 to 20% longer. Tamil is the
language that will break layouts; one label in five is more than half again as long as the English.

Specific risks, with counts from `app/src/**/*.css`:

- **Long unbreakable words.** Tamil has single words of 18 to 20 letters (`செய்திக்குறிப்பிலிருந்து`,
  `பராமரிக்கப்படுகிறது`); Telugu and Marathi reach 14. In narrow tiles, chips and table headers these overflow
  or force a tile wider. 27 rules use `white-space: nowrap`, 3 use `text-overflow: ellipsis`, 4 clamp lines.
  The Tamil sub-editor already shortened status chips (`பணி நடக்கிறது`, `ஒப்பந்ததாரர் தேர்வு`); filter rows,
  the header nav and the "Where it stands" step labels still need a look on a 360 px screen.
- **Tight line-height.** Headings use `line-height: 1.15` (`globals.css:166`) and 7 rules are at 1.2 or less.
  Devanagari, Bengali and Gujarati stack marks above and below; Telugu and Tamil have deep descending vowel
  signs. Use about 1.4 for headings and 1.6 for body text in these locales or marks will touch or clip.
- **Letter-spacing.** 40 rules set `letter-spacing` (negative on headings). Any tracking breaks the joined
  headline of Devanagari and Bengali and looks wrong in all five scripts: set it to 0 for these locales.
- **`text-transform: uppercase`** (12 rules) does nothing to these scripts, so labels that rely on capitals for
  emphasis lose it; the small sizes that go with them (14 rules at 12 px or less) are too small for Indic
  text. Use 13 to 14 px minimum.
- **Widths in `ch`** (31 rules, for example `.hero h1 { max-width: 20ch }`) are tuned to Barlow's `0`; the
  same measure holds fewer Indic letters.
- **Condensed face.** `--font-cond` has no Indic fallback, so text there will be noticeably wider than designed.
- **Fragments that got longer for grammar.** "Due {date}" is a full clause in every language
  (`{date} तक पूरा होना है`, `{date}-এর মধ্যে শেষ হওয়ার কথা`); it sits in one-line answer rows.

## 6. Search

The index holds English (Latin-script) names only, so a Hindi or Tamil query finds nothing today.

- `norm()` in `app/src/components/search/search-core.ts:23-30` keeps U+0900 to U+0DFF, so native-script input
  survives normalising; there is simply nothing in the index to match it.
- The list filters do not: `fold()` in `components/metro/metro-list.tsx:16`, `roads/road-list.tsx:30`,
  `rail/rail-list.tsx:29`, `tenders/search-text.ts:10` and `tenders/tender-list.tsx:100` strip everything
  outside `a-z0-9`, so native-script input becomes an empty string.
- `ALIAS` (old and new city names), the typo-forgiving vocabulary and `Intl.Collator('en')` are English-only.

What native-script search would need:

1. **Native names in the index** for states, union territories, districts, cities and MP seats, per language.
   GeoNames (already the place source) carries alternate names by language; coverage for districts and seats
   would have to be checked and filled by hand. This also fixes the case-ending problem in section 3, item 15.
2. **A transliteration fallback** for everything else (project, corridor, contractor names stay Latin):
   romanise the query by rule and run it through the existing typo-forgiving match. Indian romanisation is
   loose (Thiruvananthapuram / Tiruvanantapuram), so match on a consonant skeleton as `tender-list.tsx:100`
   already does for English.
3. **Kind words** in each language mapped to the existing kinds ("मेट्रो", "எக்ஸ்பிரஸ்வே", "టెండర్").
4. **Normalising that is safe for the script**: NFC, strip ZWJ/ZWNJ, fold nukta variants (क़/क, ज़/ज), Bengali
   য়/য, Tamil and Telugu visually identical sequences; never strip combining vowel signs.
5. The example hints (`home.search_hint`) kept the English examples; they should show native examples once
   native names exist.

## 7. Confidence, honestly

No native speaker has read these files. Every translation and every review pass was done by an AI model. The
sub-editor pass graded all six "publishable after a native skim"; that grade comes from the same kind of model
that wrote them, so it is weak evidence. My own ranking, from re-reading samples of each:

| Language | Confidence | Why | Needs a native reviewer |
|---|---|---|---|
| Hindi | Highest | Plain newspaper Hindi; separate postpositions make Latin names easy. Weak spots: count chips without plural pairs, oblique plurals of loanwords (प्रोजेक्ट / प्रोजेक्टों) mixed. | Light skim |
| Marathi | Good | Real Marathi, no Hindi-isms found. Open choice on neuter plural for टेंडर / पॅकेज (`खुली टेंडर`); short durations wrong after 1. | Skim, plus that one decision |
| Gujarati | Good | Spelling normalised to ખૂલ-; gender handled. A few heavy loanwords; "On hold" is neuter while other statuses are masculine. | Skim |
| Bengali | Fair to good | Prose reads naturally; the weak point is endings on Latin names and classifiers (`{n}টি`), 85 strings recast. Uses West Bengal vocabulary (বরাত, দপ্তর), not Bangladesh. | Yes, for the recast strings |
| Telugu | Fair | Agglutinative endings on placeholders, oblique forms after durations, plural nouns after 1, "మరియు" as a list joiner. | **Yes, before publishing** |
| Tamil | Fair | Sandhi (doubling after certain words) is easy to get subtly wrong; labels are long; passive constructions can read stiff. | **Yes, before publishing** |

Glossary choices a reviewer is most likely to change: Hindi `ठेकेदार` for "builder" and `काम जारी` for "being
built"; Bengali `বরাত` and `কাজ শেষ`; Marathi `कंत्राटदार ठरला` (gendered); Telugu `అందుబాటులో ఉంది` for "open"
and `ఆధారం` for "source"; Tamil `விலைப்புள்ளி` for "bid" and `பேக்கேஜ்` for "package"; Gujarati `અખબારી યાદી`
for "press release". Agency long names, railway zones and World Bank / ADB were kept in English on the
"proper nouns stay Latin" rule; every translator independently said readers know the native names better
(मध्य रेलवे, বিশ্ব ব্যাঙ্ক, தெற்கு ரயில்வே). Worth revisiting.

## 8. The 30 strings per language we are least sure about

Picked by the translators themselves as the lines a native reviewer is least likely to accept, with their
reason. The translation shown is the final one in the file.

### Hindi (hi): 30 least-sure strings

| Key | English | Translation | Doubt |
|---|---|---|---|
| `tenders.gloss.pmgsy` | Pradhan Mantri Gram Sadak Yojana, the rural roads scheme | प्रधानमंत्री ग्राम सड़क योजना, गाँव की सड़कों की योजना | Scheme name written in Devanagari (प्रधानमंत्री ग्राम सड़क योजना) because it is originally a Hindi name; the brief's proper-noun rule may want it in Latin |
| `project.built_by` | Run by {agency}. How it's paid for: | ज़िम्मेदार एजेंसी: {agency}। भुगतान का तरीका: | "Run by {agency}. How it's paid for:" rendered as label form "ज़िम्मेदार एजेंसी: … भुगतान का तरीका:"; "Run by" could also mean the agency executing the work |
| `project.value` | Value | मान | "Value" (table header next to "Field") rendered as मान; could be मूल्य or जानकारी depending on what the column holds |
| `project.field` | Field | फ़ील्ड | "Field" kept as loanword फ़ील्ड; a reviewer may prefer a native label |
| `glossary.POSSIBLE.body` | A news item, press release or Parliament answer that our software thinks is about this project, but which no person has checked yet. It is listed in the event log and never used in the main story. | कोई ख़बर, प्रेस रिलीज़ या संसद में दिया गया जवाब, जिसे हमारा सॉफ़्टवेयर इस प्रोजेक्ट से जुड़ा मानता है, पर जिसे अभी किसी इंसान ने नहीं जाँचा। यह घटनाओं की सूची में दिखता है और मुख्य ब्योरे में कभी इस्तेमाल नहीं होता। | "main story" rendered as मुख्य ब्योरा (and "story" as ब्योरा in a0522/a0523); कहानी felt wrong for a factual summary |
| `events.why.confidence` | High confidence | ज़्यादा भरोसा | "High confidence" rendered as ज़्यादा भरोसा (and "confidence {pct}%" as भरोसा {pct}%); not a settled Hindi UI term |
| `home.linekey.state` | State & city roads (dashed: approximate line) | राज्य और शहर की सड़कें (कटी-कटी लाइन: अंदाज़न खींची गई) | "dashed" rendered as कटी-कटी लाइन (also a0471, a0511, a0521); alternatives: टूटी रेखा, डैश वाली लाइन |
| `corridor.spur` | Spur | शाखा सड़क | "Spur" rendered as शाखा सड़क; the engineering term has no common Hindi equivalent |
| `home.layers_hint` | Turn layers on or off. | लेयर चालू या बंद करें। | "layers" kept as loanword लेयर (also a0511); परत is the native option |
| `tenders.cost_est` | ≈ {amount} (estimate from the bid security) | ≈ {amount} (बोली की ज़मानत राशि से निकाला अनुमान) | "bid security" rendered as बोली की ज़मानत राशि; officialese is धरोहर राशि / EMD, which ordinary readers may not know |
| `roads.usd` | US$ {m} million | US$ {m} मिलियन | "US$ {m} मिलियन": "million" kept as a loanword; ordinary Hindi readers think in lakh/crore but the number cannot be converted in a string |
| `privacy.location_title` | “Use my location” | “मेरी लोकेशन इस्तेमाल करें” | “मेरी लोकेशन इस्तेमाल करें” must match the actual button label translated in another chunk; I could not see it |
| `consent.accept` | Accept | स्वीकार करें | Accept/Reject rendered as स्वीकार करें/अस्वीकार करें; a reviewer may prefer simpler "हाँ"/"नहीं" or मंज़ूर/नामंज़ूर; privacy prose quotes these labels |
| `consent.label` | Visitor statistics: your choice | विज़िट के आँकड़े: आपकी पसंद | "Visitor statistics" rendered as "विज़िट के आँकड़े" (visit figures); no settled everyday Hindi term |
| `verdict.completed` | Signed off as done by NHAI | NHAI ने काम पूरा होने की अंतिम मंज़ूरी दी | "Signed off as done by NHAI" rendered via glossary "अंतिम मंज़ूरी" (final approval); may read as approval of the project rather than completion sign-off |
| `place.h.late` | {n} late | {n} में देरी | "{n} late" as a count rendered "{n} में देरी" instead of the glossary's bare "देरी से", which reads badly after a number |
| `facts.package_of` | {pkg} of {n} in the | {n} में से {pkg}, इसका हिस्सा: | "{pkg} of {n} in the" fragment: guessed that a corridor name follows; rendered "{n} में से {pkg}, इसका हिस्सा:" |
| `summary.this` | This | यह प्रोजेक्ट | "This" rendered "यह प्रोजेक्ट" so it can stand in for {name} before a colon in the summary sentences; wrong if used elsewhere |
| `frame.metro.cost_scope` | A cost marked “whole project” is {note}. | जिस लागत पर “पूरा प्रोजेक्ट” लिखा है, वह {note} है। | "A cost marked “whole project” is {note}": {note} content unknown, sentence built as "...वह {note} है" |
| `hub.index_title` | India infrastructure projects by state: roads, rail, metro | भारत के इंफ्रास्ट्रक्चर प्रोजेक्ट, राज्य के हिसाब से: सड़क, रेल, मेट्रो | "infrastructure" rendered as loanword "इंफ्रास्ट्रक्चर" (search-friendly) rather than "बुनियादी ढाँचा" |
| `mode.ham` | Hybrid annuity (HAM) | हाइब्रिड एन्युटी (HAM) | "Hybrid annuity (HAM)" transliterated "हाइब्रिड एन्युटी"; no plain Hindi equivalent, the explain string carries the meaning |
| `rail.zone.cr` | Central Railway | Central Railway | Rail zone names (p0399-p0416) kept in English per the "agency names stay Latin" rule; Hindi readers know them by official Hindi names (मध्य रेलवे, उत्तर रेलवे ...), a reviewer may prefer those |
| `sh.source.lender_wb` | World Bank | World Bank | "World Bank" / "Asian Development Bank" (p0887) kept in Latin as agency names; Hindi papers always write विश्व बैंक / एशियाई विकास बैंक |
| `agency.upeida.long` | Uttar Pradesh Expressways Industrial Development Authority (Government of Uttar Pradesh) | Uttar Pradesh Expressways Industrial Development Authority (Uttar Pradesh सरकार) | "(Government of <State>)" bracket rendered as "(Uttar Pradesh सरकार)" with the state name left in Latin (p0599-p0609); mixed script looks odd, reviewer may want it fully English or fully Hindi |
| `field.phase` | Programme | कार्यक्रम | field.phase "Programme" rendered कार्यक्रम, not the glossary's योजना, because field.scheme (p0124) is already योजना and both labels sit in the same table |
| `enrich.ev.sanction` | Approved | मंज़ूर | Event "Approved" rendered मंज़ूर per glossary; as a timeline event मंज़ूरी मिली would read more naturally |
| `corridor.kind.national_corridor_efficiency` | National corridor, efficiency improvement (Bharatmala) | नेशनल कॉरिडोर, क्षमता सुधार (Bharatmala) | "efficiency improvement" (Bharatmala category) rendered क्षमता सुधार; meaning of the official category is not obvious to lay readers in either language |
| `story.cost.kind.emd_derived_estimate` | estimate from the bid security | बोली की ज़मानत राशि से निकाला गया अनुमान | "estimate from the bid security" rendered बोली की ज़मानत राशि से निकाला गया अनुमान; EMD term may be unfamiliar |
| `rail.late.full` | {late_by} past the official target ({target}), {caveat} | {late_by}: आधिकारिक लक्ष्य ({target}) निकल चुका है, {caveat} | rail.late.full restructured as "{late_by}: आधिकारिक लक्ष्य ({target}) निकल चुका है, {caveat}" because it is unclear whether {late_by} is a bare duration or a full "Late by ..." phrase |
| `sh.cost.usd` | US${usd} million ({what}, {lender}) | US${usd} मिलियन ({what}, {lender}) | "US$ ... million" rendered "US${usd} मिलियन"; Hindi readers think in lakh/crore, मिलियन is understood but not ideal |

### Bengali (bn): 30 least-sure strings

| Key | English | Translation | Doubt |
|---|---|---|---|
| `metro.late_caveat_prefix` | Measured | হিসাব করা হয়েছে | "Measured" is a prefix whose continuation is not visible in this chunk; rendered as a finished verb phrase, may not join the following text |
| `site.theme.system` | Match device | ডিভাইস অনুযায়ী | "Match device" rendered as "according to device"; a reviewer may prefer সিস্টেম or ফোনের মতো |
| `home.replay` | Replay intro | শুরুর অংশ আবার দেখুন | "Replay intro" rendered as "see the opening part again"; no context on what the intro is |
| `project.field` | Field | তথ্যের ঘর | "Field" (table header for a data field) rendered as তথ্যের ঘর; ফিল্ড is also common |
| `project.value` | Value | মান | "Value" (table header) rendered as মান; could be read as "quality" out of context |
| `events.why.confidence` | High confidence | মিলের সম্ভাবনা বেশি | "High confidence" rendered as "high likelihood of match" to stay plain; not literal |
| `corridor.spur` | Spur | শাখা রাস্তা | "Spur" rendered as শাখা রাস্তা (branch road); no established everyday Bengali term |
| `tenders.kind.consultancy` | Consultancy | পরামর্শ পরিষেবা | "Consultancy" rendered as পরামর্শ পরিষেবা; many readers say কনসালট্যান্সি |
| `tenders.gloss.wbm` | crushed-stone road layer | রাস্তার পাথরকুচির স্তর | WBM "crushed-stone road layer" rendered as পাথরকুচির স্তর; technical term, wording may vary by region |
| `glossary.LENDER.term` | Lender-funded programme | ঋণদাতার টাকায় চলা কর্মসূচি | "Lender-funded programme" rendered as "programme run on the lender's money"; a bit long for a term label |
| `ms.state.done` | Done | হয়ে গেছে | Step state "Done" rendered "হয়ে গেছে" (also a1307, a1262) instead of glossary "কাজ শেষ", because "কাজ শেষ" beside a step such as Announced or Survey reads as "the project is finished" |
| `verdict.completed` | Signed off as done by NHAI | কাজ শেষ, NHAI-এর চূড়ান্ত অনুমোদন মিলেছে | "Signed off as done" rendered as "কাজ শেষ, ... চূড়ান্ত অনুমোদন মিলেছে" (also a1109, a1306); built from the glossary's "চূড়ান্ত অনুমোদন" for sign-off, a reviewer may prefer a shorter label |
| `verdict.approved_floor` | Approved; no builder yet. Earliest finish {date} | অনুমোদিত; এখনও ঠিকাদার ঠিক হয়নি। সবচেয়ে তাড়াতাড়ি হলে শেষ {date}-এ | "Earliest finish {date}" rendered "সবচেয়ে তাড়াতাড়ি হলে শেষ {date}-এ" (also a1366); natural but slightly looser than the English |
| `frame.metro.cost_scope` | A cost marked “whole project” is {note}. | “গোটা প্রকল্প” লেখা খরচ হল {note}। | The quoted label “গোটা প্রকল্প” must match however the "whole project" cost label is translated in another chunk; {note} text is also from another chunk |
| `privacy.location_title` | “Use my location” | “আমার অবস্থান ব্যবহার করুন” | “আমার অবস্থান ব্যবহার করুন” must match the actual "Use my location" button text translated in another chunk (also inside a1708) |
| `consent.accept` | Accept | রাজি | Accept / Reject rendered "রাজি" / "রাজি নই"; privacy prose (a1686, a1696, a1705, a1712) refers to them in added curly quotes, which the English does not have |
| `consent.label` | Visitor statistics: your choice | ভিজিটের পরিসংখ্যান: সিদ্ধান্ত আপনার | "Visitor statistics" rendered "ভিজিটের পরিসংখ্যান" (also a1693, a1694); "ভিজিট" is a loanword, alternative would be a longer native phrase |
| `roads.usd` | US$ {m} million | {m} মিলিয়ন মার্কিন ডলার | "US$ {m} million" rendered "{m} মিলিয়ন মার্কিন ডলার"; Bengali readers think in lakh/crore but the number cannot be converted in a string |
| `place.note.no_point` | Rail and metro are matched around towns: search a town here to see them. | রেল ও মেট্রো মেলানো হয় শহর ধরে: সেগুলি দেখতে এখানে কোনও শহরের নাম দিয়ে খুঁজুন। | "town" rendered as plain "শহর" rather than glossary "ছোট শহর", because the search takes any town or city |
| `privacy.tellus_body` | The form asks for no name, phone number or e-mail address. When you send a report we store: the page it is about, the kind of report, the month you chose (if any), the link you gave (if any), your words (up to 500 characters), the date of the data you were looking at, and the hour the report arrived. We do not store your IP address, your browser details or any cookie with it. To stop misuse, a scrambled form of the sender's IP address that cannot be turned back into the address is kept briefly to count reports (five a minute at most), then deleted. Please do not put anyone's personal details in a report. | এই ফর্মে নাম, ফোন নম্বর বা ই-মেল ঠিকানা চাওয়া হয় না। আপনি রিপোর্ট পাঠালে আমরা জমা রাখি: রিপোর্টটি কোন পাতা নিয়ে, রিপোর্টের ধরন, আপনার বাছা মাস (যদি বেছে থাকেন), আপনার দেওয়া লিঙ্ক (যদি দিয়ে থাকেন), আপনার লেখা (সর্বোচ্চ 500 অক্ষর), আপনি যে তথ্য দেখছিলেন তার তারিখ, আর রিপোর্টটি কোন ঘণ্টায় এসেছে। এর সঙ্গে আমরা আপনার IP ঠিকানা, আপনার ব্রাউজারের বিবরণ বা কোনও কুকি জমা রাখি না। অপব্যবহার ঠেকাতে, প্রেরকের IP ঠিকানার একটি এলোমেলো করা রূপ, যা থেকে আসল ঠিকানা আর ফিরে পাওয়া যায় না, রিপোর্ট গোনার জন্য অল্প সময় রাখা হয় (মিনিটে সর্বোচ্চ পাঁচটি), তারপর মুছে ফেলা হয়। দয়া করে রিপোর্টে কারও ব্যক্তিগত তথ্য লিখবেন না। | "scrambled form of the IP address that cannot be turned back" rendered "এলোমেলো করা রূপ"; plain but not a technical term (hash) |
| `roads.structure.grade_separator` | Flyover or underpass at a junction | মোড়ে উড়ালপুল বা আন্ডারপাস | "Flyover or underpass at a junction" uses "মোড়ে" for junction; fine for city roads, slightly informal for a highway interchange |
| `field.phase` | Programme | কর্মসূচির পর্ব | "Programme" (key field.phase) rendered as "কর্মসূচির পর্ব" to avoid clashing with field.scheme, since the glossary gives কর্মসূচি for both scheme and programme |
| `enrich.source.curated` | curated correction | আমাদের করা সংশোধন | "curated correction" rendered as "আমাদের করা সংশোধন" (a correction made by us); no natural Bengali word for "curated" (also p0250, p0616, p0889) |
| `rail.zone.cr` | Central Railway | Central Railway | Railway zone names (p0399-p0416) kept in English as agency names; Bengali papers normally write পূর্ব রেল, দক্ষিণ-পূর্ব রেল etc. |
| `sh.source.lender_wb` | World Bank | World Bank | World Bank / Asian Development Bank (p0887) kept in Latin as organisation names so {lender} needs no ending; readers know them as বিশ্ব ব্যাঙ্ক / এশীয় উন্নয়ন ব্যাঙ্ক |
| `corridor.kind.national_corridor_efficiency` | National corridor, efficiency improvement (Bharatmala) | জাতীয় করিডর, যান চলাচল আরও সহজ করার কাজ (Bharatmala) | "efficiency improvement" paraphrased as "যান চলাচল আরও সহজ করার কাজ"; Bharatmala category name has no set Bengali form |
| `rail.unverified` | Unverified: this fact comes only from a community source and is not used in summaries | যাচাই হয়নি: এই তথ্য শুধু স্বেচ্ছাসেবীদের তৈরি একটি সূত্র থেকে পাওয়া, সারসংক্ষেপে ব্যবহার করা হয়নি | "community source" rendered as "স্বেচ্ছাসেবীদের তৈরি একটি সূত্র" (volunteer-made source) |
| `sx.who.grant` | The selected bidder quoted a grant of ₹{grant} crore (money the government pays the concessionaire; not the project cost) | বাছাই হওয়া দরদাতা ₹{grant} কোটি অনুদানের দর দিয়েছে (এই টাকা সরকার কনসেশন পাওয়া সংস্থাকে দেয়; এটি প্রকল্পের খরচ নয়) | "quoted a grant" rendered as "অনুদানের দর দিয়েছে"; "concessionaire" paraphrased as "কনসেশন পাওয়া সংস্থা" (also p0659, p0906) |
| `source.osm.attribution` | © OpenStreetMap contributors | © OpenStreetMap contributors | OpenStreetMap attribution "© OpenStreetMap contributors" left in English as a licence credit (also inside p0485, p0575) |
| `project.crumbs` | Where this sits | এটি কীসের অংশ | "Where this sits" (breadcrumb label) rendered as "what this falls under"; a reviewer may want something shorter (reworded in review) |

### Marathi (mr): 30 least-sure strings

| Key | English | Translation | Doubt |
|---|---|---|---|
| `metro.late_caveat_prefix` | Measured | मोजमाप | "Measured" is a prefix joined to an unknown following fragment; rendered as the noun "मोजमाप", which may not join grammatically |
| `home.top_states` | Most in | सर्वाधिक कुठे | "Most in" label rendered "सर्वाधिक कुठे"; depends on how the state list follows it |
| `home.linekey.metro_open` | Metro, open | मेट्रो, खुली | "Metro, open" rendered feminine "खुली" (agreeing with मेट्रो) while the glossary default for Open is masculine "खुला" |
| `project.field` | Field | रकाना | Table header "Field" rendered "रकाना" (column/box); some readers may expect "फील्ड" or "बाब" |
| `project.source_none` | Derived by us | आम्ही हिशेब करून काढलेले | "Derived by us" rendered "worked out by us by calculation"; the derivation may not always be a calculation |
| `glossary.ITEM_RATE.term` | Item rate | कामनिहाय दर (Item rate) | "Item rate" rendered "कामनिहाय दर (Item rate)", a descriptive coinage with the English kept in brackets |
| `glossary.LENDER.term` | Lender-funded programme | कर्जाच्या मदतीने चालणारी योजना | "Lender-funded programme" rendered "scheme run with the help of a loan"; drops the word lender to stay short |
| `tenders.cost_est` | ≈ {amount} (estimate from the bid security) | ≈ {amount} (बोलीच्या अनामत रकमेवरून अंदाज) | "bid security" rendered "बोलीची अनामत रक्कम"; tender notices also say "बयाणा रक्कम" or EMD |
| `tenders.gloss.pl` | providing and laying | साहित्य पुरवणे आणि टाकणे | "providing and laying" (tender jargon) rendered "supplying and laying material"; the object is implied |
| `privacy.location_title` | “Use my location” | “माझे ठिकाण वापरा” | "Use my location" button label is defined in another chunk; my rendering must match that chunk's wording |
| `frame.metro.cost_scope` | A cost marked “whole project” is {note}. | “संपूर्ण प्रकल्प” असे लिहिलेला खर्च म्हणजे {note}. | Quoted label “whole project” is defined elsewhere and the {note} content is unknown; the sentence may not join smoothly |
| `place.h.late` | {n} late | {n} उशिरा | "{n} late" as a count rendered with the adverbial form of the glossary word (ushira); a reviewer may prefer a fuller phrase with the noun |
| `place.line.built` | {n} being built | {n} चे काम सुरू | "{n} being built" rendered as bare number + "che kam suru"; natural only if the reader infers the noun from the heading above |
| `verdict.completed` | Signed off as done by NHAI | काम पूर्ण झाल्याची NHAI ची अंतिम मंजुरी मिळाली | "Signed off as done by NHAI" has no short equivalent; rendered as "NHAI's final approval that work is complete was received" |
| `privacy.stats_items.3` | a count when you use the search box (and whether it found anything, never the words you typed), tap a link to an outside source (only the website's name, such as “morth.nic.in”), tap Follow or Share, or send a “Tell us” report (never its text). | आपण शोध चौकट वापरता (त्यात काही सापडले की नाही एवढेच, आपण लिहिलेले शब्द कधीच नाही), बाहेरच्या स्रोताच्या लिंकवर टॅप करता (फक्त वेबसाइटचे नाव, जसे “morth.nic.in”), फॉलो करा किंवा शेअर करा हे बटण टॅप करता, किंवा “आम्हाला कळवा” मधून माहिती पाठवता (तिचा मजकूर कधीच नाही), तेव्हा त्याची मोजणी. | Button names Follow/Share/Tell us are referred to by their Marathi labels; long sentence restructured, reviewer should check it reads clearly |
| `privacy.tellus_body` | The form asks for no name, phone number or e-mail address. When you send a report we store: the page it is about, the kind of report, the month you chose (if any), the link you gave (if any), your words (up to 500 characters), the date of the data you were looking at, and the hour the report arrived. We do not store your IP address, your browser details or any cookie with it. To stop misuse, a scrambled form of the sender's IP address that cannot be turned back into the address is kept briefly to count reports (five a minute at most), then deleted. Please do not put anyone's personal details in a report. | या फॉर्ममध्ये नाव, फोन नंबर किंवा ई-मेल पत्ता विचारला जात नाही. आपण माहिती पाठवता तेव्हा आम्ही हे साठवतो: ती कोणत्या पानाबद्दल आहे, माहितीचा प्रकार, आपण निवडलेला महिना (असल्यास), आपण दिलेली लिंक (असल्यास), आपले शब्द (जास्तीत जास्त 500 अक्षरे), आपण पाहत असलेल्या माहितीची तारीख, आणि माहिती कोणत्या तासाला आली. त्यासोबत आम्ही आपला IP पत्ता, आपल्या ब्राउझरचा तपशील किंवा कोणतीही कुकी साठवत नाही. गैरवापर थांबवण्यासाठी, पाठवणाऱ्याच्या IP पत्त्याचे असे सांकेतिक रूप थोडा वेळ ठेवले जाते, ज्यावरून मूळ पत्ता परत मिळवता येत नाही; ते फक्त पाठवलेली माहिती मोजण्यासाठी (मिनिटाला जास्तीत जास्त पाच) वापरले जाते आणि मग पुसले जाते. कृपया पाठवलेल्या माहितीत कोणाचाही वैयक्तिक तपशील लिहू नका. | Longest prose; "scrambled form of the IP address" rendered as "sanketik rup" (coded form) - may sound technical |
| `mode.ham` | Hybrid annuity (HAM) | हायब्रीड ॲन्युइटी (HAM) | "Hybrid annuity" kept as transliterated English term; no everyday Marathi word exists |
| `seo.org_description` | An independent, free and non-commercial citizen project that tracks Indian highway, metro and rail projects from public government records. | सार्वजनिक सरकारी नोंदींच्या आधारे भारतातील महामार्ग, मेट्रो आणि रेल्वे प्रकल्पांचा मागोवा घेणारा स्वतंत्र, मोफत आणि बिगर-व्यावसायिक नागरिक उपक्रम. | "non-commercial citizen project" rendered "bigar-vyavasayik nagarik upakram"; slightly formal |
| `browse.nh_top` | Busiest NH numbers | सर्वाधिक प्रकल्प असलेले NH क्रमांक | "Busiest NH numbers" rendered as "NH numbers with the most projects" (meaning assumed, not literal) |
| `frame.tenders.note.portals` | {n} read in the last run | मागील फेरीत {n} पाहिली | "{n} read in the last run" - assumed to count portals; feminine plural verb chosen accordingly |
| `rail.zone.cr` | Central Railway | Central Railway | Railway zone names (p0399-p0416) left in English per the "agency names stay Latin" rule; Marathi readers normally see मध्य रेल्वे, पश्चिम रेल्वे etc. |
| `agency.upeida.long` | Uttar Pradesh Expressways Industrial Development Authority (Government of Uttar Pradesh) | Uttar Pradesh Expressways Industrial Development Authority (Uttar Pradesh सरकार) | "(Government of Uttar Pradesh)" bracket translated as "(Uttar Pradesh सरकार)" with the state name kept Latin (same for p0601-p0609); mixed-script look may not please a reviewer. |
| `rail.status.under_construction.long` | Being built (listed by the Ministry of Railways among projects taken up) | काम सुरू आहे (रेल्वे मंत्रालयाने हाती घेतलेल्या प्रकल्पांच्या यादीत आहे) | "Ministry of Railways" written as रेल्वे मंत्रालय in prose, while the agency label p0317 keeps the English official name. |
| `sh.what.programme` | A {lender}-assisted state road programme | {lender} अर्थसाहाय्यित राज्य रस्ते योजना | "{lender}-assisted" rendered with अर्थसाहाय्यित to avoid a case ending on the lender name; slightly formal newspaper word. |
| `hist.baseline` | First recorded by this tracker | या वेबसाइटने पहिल्यांदा नोंदवले | "this tracker" rendered as "या वेबसाइटने" (also p0458, p0459, p0484, p0618, p0672); there is no everyday Marathi word for tracker. |
| `enrich.source.curated` | curated correction | तपासून केलेली दुरुस्ती | "curated correction" rendered as "तपासून केलेली दुरुस्ती" (a checked correction); "curated" has no plain Marathi equivalent. "sourced correction" is "स्रोतासह दुरुस्ती". |
| `sx.who.concessionaire` | Concession to {contractor} from {agency} ({mode}) | {agency} कडून {contractor} कंपनीला सवलत करार (कन्सेशन) ({mode}) | "Concession / concessionaire" rendered as "सवलत करार (कन्सेशन)" and "सवलत करार मिळालेली कंपनी"; no common plain word exists (also p0660, p0906). |
| `rail.kind.freight_corridor` | Dedicated freight corridor | मालवाहतुकीसाठी स्वतंत्र कॉरिडॉर | "Dedicated freight corridor" rendered descriptively as "मालवाहतुकीसाठी स्वतंत्र कॉरिडॉर"; papers also use the English term. |
| `metro.kind.completion` | completion cost at approval | मंजुरीच्या वेळी दिलेला, काम पूर्ण होईपर्यंतचा खर्च | "completion cost at approval" paraphrased as the cost up to completion given at the time of approval; long for a bracketed kind. |
| `corridor.kind.feeder_route` | Feeder route (Bharatmala) | फीडर मार्ग (Bharatmala) | "Feeder route" kept as फीडर मार्ग and "Inter-corridor route" paraphrased as "दोन कॉरिडॉर जोडणारा मार्ग"; Bharatmala category names have no settled Marathi form. |

### Telugu (te): 30 least-sure strings

| Key | English | Translation | Doubt |
|---|---|---|---|
| `metro.late_caveat_prefix` | Measured | లెక్కించిన విధం | "Measured" is a prefix whose continuation I cannot see; rendered as a standalone label ("how it was measured"), may not join with what follows |
| `home.top_states` | Most in | ఎక్కువగా ఉన్న రాష్ట్రాలు | "Most in" has no object; assumed the list that follows is states and wrote "States with the most" |
| `search.kind.and` | and | మరియు | Bare "and" rendered as "మరియు", which newspapers avoid; Telugu normally joins lists with commas or vowel lengthening |
| `events.why.confidence` | High confidence | నమ్మకం స్థాయి ఎక్కువ | "High confidence" / a0614 "confidence {pct}%" rendered as "నమ్మకం స్థాయి"; a reviewer may prefer "విశ్వసనీయత" or "కచ్చితత్వం" |
| `events.quote` | Quoted words | ఆధారం నుంచి తీసుకున్న మాటలు | "Quoted words" rendered as "words taken from the source" to avoid the bookish "ఉటంకించిన"; same choice in a0603-a0605, a1030 |
| `corridor.spur` | Spur | అనుబంధ రోడ్డు | "Spur" rendered as "అనుబంధ రోడ్డు" (branch/attached road); no settled Telugu term, some would keep "స్పర్" |
| `home.linekey.state` | State & city roads (dashed: approximate line) | రాష్ట్ర, నగర రోడ్లు (తెగిన గీత: సుమారు గీత) | "Dashed" rendered as "తెగిన గీత" (broken line) to keep it distinct from dotted "చుక్కల గీత"; reviewer may prefer another word |
| `project.tenders_none` | No live tender is linked to this project. | ప్రస్తుతం నడుస్తున్న టెండర్ ఏదీ ఈ ప్రాజెక్టుకు అనుసంధానం కాలేదు. | "Linked" (tender to project) rendered with "అనుసంధానం", slightly formal; used consistently in a0353, a0686, a0687, a0939, a1026 |
| `tenders.cost_est` | ≈ {amount} (estimate from the bid security) | ≈ {amount} (బిడ్ సెక్యూరిటీ ఆధారంగా అంచనా) | "Bid security" kept as "బిడ్ సెక్యూరిటీ" with native "ధరావతు" added only in a0767; reviewer may want one term only |
| `site.theme.light` | Light | లేత | Theme names "Light/Dark" rendered as "లేత/ముదురు"; many Telugu phone UIs just say "లైట్/డార్క్" |
| `tenders.gloss_label` | Short forms | పొడి అక్షరాల అర్థాలు | "Short forms" rendered as "పొడి అక్షరాల అర్థాలు" (meanings of abbreviations); several rows below it are phrases (a0814 "maintenance of", a0815 "construction of") reduced to bare nouns |
| `privacy.location_title` | “Use my location” | “నా లొకేషన్ వాడండి” | "Use my location" rendered as “నా లొకేషన్ వాడండి”; must match the button label search.near.button translated in another chunk (also quoted in a1708) |
| `frame.metro.cost_scope` | A cost marked “whole project” is {note}. | “మొత్తం ప్రాజెక్టు” అని గుర్తించిన ఖర్చు: {note}. | Quoted “మొత్తం ప్రాజెక్టు” must match ms.note.whole_project from another chunk; {note} content unseen, so a colon is used instead of "is" |
| `facts.package_of` | {pkg} of {n} in the | {n}లో {pkg}. మార్గం: | Fragment "{pkg} of {n} in the" rendered "{n}లో {pkg}. మార్గం:" assuming the corridor name follows; guessed without seeing the code |
| `seo.org_description` | An independent, free and non-commercial citizen project that tracks Indian highway, metro and rail projects from public government records. | ప్రభుత్వ బహిరంగ రికార్డుల ఆధారంగా భారత్‌లోని హైవే, మెట్రో, రైలు ప్రాజెక్టులను గమనించే స్వతంత్ర, ఉచిత, వ్యాపార ప్రయోజనం లేని పౌరుల ప్రాజెక్టు. | "tracks" rendered "గమనించే" to match chunk 1 (గమనిస్తున్నాం); a reviewer may prefer another verb (also a1434, a1504, a1521, a1524, a1833, a1876) |
| `consent.accept` | Accept | అంగీకరించండి | Accept / Reject buttons as "అంగీకరించండి" / "తిరస్కరించండి"; correct but a little formal, and privacy prose (a1696, a1705, a1712, a1686) repeats them as button names |
| `frame.fact.was_due` | Was due | దాటిన గడువు | "Was due" label rendered "దాటిన గడువు" (deadline that has passed); short but slightly unusual wording |
| `privacy.tellus_body` | The form asks for no name, phone number or e-mail address. When you send a report we store: the page it is about, the kind of report, the month you chose (if any), the link you gave (if any), your words (up to 500 characters), the date of the data you were looking at, and the hour the report arrived. We do not store your IP address, your browser details or any cookie with it. To stop misuse, a scrambled form of the sender's IP address that cannot be turned back into the address is kept briefly to count reports (five a minute at most), then deleted. Please do not put anyone's personal details in a report. | ఈ ఫారం పేరు, ఫోన్ నంబర్, ఈ-మెయిల్ చిరునామా అడగదు. మీరు సమాచారం పంపినప్పుడు మేం నిల్వ చేసేవి: అది ఏ పేజీ గురించి, ఏ రకం సమాచారం, మీరు ఎంచుకున్న నెల (ఉంటే), మీరు ఇచ్చిన లింక్ (ఉంటే), మీ మాటలు (500 అక్షరాల వరకు), మీరు చూస్తున్న సమాచారం తేదీ, మీ సందేశం వచ్చిన గంట. దానితో పాటు మీ IP చిరునామా, బ్రౌజర్ వివరాలు, కుకీ ఏవీ నిల్వ చేయం. దుర్వినియోగాన్ని ఆపడానికి, పంపినవారి IP చిరునామాను తిరిగి అసలు చిరునామాగా మార్చలేని రూపంలోకి మార్చి, ఆ రూపాన్ని కొద్దిసేపు ఉంచుతాం. అది సందేశాలను లెక్కించడానికి మాత్రమే (నిమిషానికి గరిష్ఠంగా ఐదు); తర్వాత తొలగిస్తాం. దయచేసి ఎవరి వ్యక్తిగత వివరాలనూ ఇందులో రాయకండి. | Long privacy paragraph; "scrambled form of the IP address" paraphrased as a form that cannot be turned back into the address; "store" rendered "నిల్వ చేయడం" |
| `roads.coverage` | This list is not complete. It holds only what a state agency, a city body or a lender (World Bank, Asian Development Bank) publishes in a form we can read; many states publish nothing project by project. Records as on {date}. | ఈ జాబితా పూర్తి కాదు. రాష్ట్ర సంస్థ, నగర పాలక సంస్థ లేదా రుణదాత (World Bank, Asian Development Bank) మేం చదవగలిగే రూపంలో వెల్లడించినవి మాత్రమే ఇందులో ఉన్నాయి; చాలా రాష్ట్రాలు ప్రాజెక్టుల వారీగా ఏమీ వెల్లడించడం లేదు. {date} నాటి రికార్డులు. | World Bank / Asian Development Bank kept in Latin per the no-translation rule, though Telugu papers write ప్రపంచ బ్యాంకు; "city body" rendered "నగర పాలక సంస్థ" |
| `summary.p.is_nh_km` | {name} is a {km} km stretch of {nh} in {where}. | {name} అనేది {nh} పై {km} కి.మీ. భాగం. ప్రదేశం: {where}. | "{name} is a ... in {where}" split into two sentences with "ప్రదేశం: {where}" so the place phrase needs no case ending (same in a1725-a1729, a1767-a1770, a1780, a1804) |
| `who.unit` | Managed by {piu} ({ro}) | బాధ్యత వహించే కార్యాలయం: {piu} ({ro}) | "Managed by {piu}" rendered "బాధ్యత వహించే కార్యాలయం:" to avoid "నిర్వహణ", which the glossary uses for maintenance |
| `event_short.completion` | Signed off as done | పూర్తయినట్లు తుది ఆమోదం | "Signed off as done" rendered "పూర్తయినట్లు తుది ఆమోదం" (also a1306, a1058) built on the glossary's "తుది ఆమోదం" for sign-off |
| `list.and` | and | మరియు | Standalone "and" rendered as "మరియు"; newspapers avoid this word and join lists with commas instead, a reviewer may want it dropped |
| `field.phase` | Programme | కార్యక్రమం | "Programme" given as "కార్యక్రమం" to keep it distinct from field.scheme "పథకం", although the glossary maps both scheme and programme to "పథకం" |
| `agency.upeida.long` | Uttar Pradesh Expressways Industrial Development Authority (Government of Uttar Pradesh) | Uttar Pradesh Expressways Industrial Development Authority (Uttar Pradesh ప్రభుత్వం) | State name inside the explanatory bracket kept in Latin ("Uttar Pradesh ప్రభుత్వం") per rule 1; same for p0601-p0609; reads mixed |
| `enrich.source.curated` | curated correction | పరిశీలించి చేర్చిన సవరణ | "curated correction" rendered "పరిశీలించి చేర్చిన సవరణ" (correction added after checking); "sourced correction" rendered "ఆధారంతో చేసిన సవరణ"; no settled Telugu term |
| `story.cost.kind.emd_derived_estimate` | estimate from the bid security | బిడ్ ధరావతు ఆధారంగా వేసిన అంచనా | "bid security" rendered "బిడ్ ధరావతు" (the tender-notice word for EMD); ordinary readers may not know it |
| `story.cost.kind.anticipated` | anticipated | అంచనా వేస్తున్న ఖర్చు | "anticipated" cost rendered "అంచనా వేస్తున్న ఖర్చు", close to "estimate" (అంచనా); distinction is thin |
| `metro.kind.completion` | completion cost at approval | ఆమోదం సమయంలో చెప్పిన, పూర్తయ్యే నాటి ఖర్చు | "completion cost at approval" paraphrased as "the cost on completion, as stated at approval"; long for a bracket fragment |
| `sx.who.concessionaire` | Concession to {contractor} from {agency} ({mode}) | {agency} నుంచి కన్సెషన్ పొందినది: {contractor} ({mode}) | "Concession to X from Y" rendered with the loanword "కన్సెషన్"; no everyday Telugu equivalent |

### Tamil (ta): 30 least-sure strings

| Key | English | Translation | Doubt |
|---|---|---|---|
| `status.uc_late` | Being built · late | கட்டுமானப் பணி நடக்கிறது · தாமதம் | Glossary form "கட்டுமானப் பணி நடக்கிறது · தாமதம்" is long for a narrow tile; same text used for status_short (a0056/a0057) because the glossary gives no shorter form |
| `search.in` | in {state} | {state} | "in {state}" rendered as bare "{state}" to avoid a case ending on a Latin name and a wrong helper noun for union territories; reviewer may prefer a locative |
| `project.source_none` | Derived by us | நாங்கள் கணக்கிட்டது | "Derived by us" rendered "நாங்கள் கணக்கிட்டது" (calculated by us); may be too narrow if the value is inferred rather than computed |
| `glossary.ITEM_RATE.term` | Item rate | Item rate (பணிவாரி விலை) | "Item rate" kept in Latin with a Tamil gloss "(பணிவாரி விலை)"; the gloss is my coinage, not an established term |
| `glossary.LENDER.body` | A set of state roads paid for partly by a loan from the World Bank or the Asian Development Bank. The lender publishes the loan amount in US dollars and says when the loan opens and closes; “closed” means the loan ended, not that every road is finished. | உலக வங்கி (World Bank) அல்லது ஆசிய வளர்ச்சி வங்கி (Asian Development Bank) வழங்கும் கடனில் ஒரு பகுதிச் செலவு ஏற்கப்படும் மாநிலச் சாலைகளின் தொகுப்பு. கடன் வழங்கும் நிறுவனம் கடன் தொகையை அமெரிக்க டாலரில் வெளியிடுகிறது; கடன் எப்போது தொடங்குகிறது, எப்போது முடிகிறது என்றும் சொல்கிறது. “முடிந்தது” (closed) என்றால் கடன் முடிந்தது என்று பொருள்; எல்லாச் சாலைகளும் முடிந்துவிட்டன என்று அல்ல. | World Bank / Asian Development Bank given in Tamil with the Latin name in brackets, although the brief says agency names stay Latin; “closed” rendered as “முடிந்தது” (closed), unsure which form the page actually shows |
| `flags.awards_hidden` | Contract award results on the tender portal are behind a captcha, so we may learn of an award late. | டெண்டர் இணையதளத்தில் ஒப்பந்தம் வழங்கப்பட்ட முடிவுகள் கேப்ட்சா (captcha) தடைக்குப் பின்னால் உள்ளன; அதனால் ஒப்பந்தம் வழங்கப்பட்டதை நாங்கள் தாமதமாக அறிய நேரலாம். | "behind a captcha" rendered "கேப்ட்சா (captcha) தடைக்குப் பின்னால்"; ordinary readers may not know the word either way |
| `about.map_body` | India's outline and coastline are drawn from the Survey of India's official outline map (used under its notice for website use, non-commercial). We do not use any third-party map tiles, so no other border is drawn. State lines are internal boundaries only and are approximate. | இந்தியாவின் எல்லைக்கோடும் கடற்கரையும் Survey of India வெளியிட்ட அதிகாரப்பூர்வ எல்லை வரைபடத்திலிருந்து வரையப்பட்டவை (இணையதளப் பயன்பாட்டுக்கான அதன் அறிவிப்பின்படி, வணிக நோக்கமின்றிப் பயன்படுத்தப்படுகிறது). பிற நிறுவனங்களின் வரைபடப் படங்கள் (map tiles) எதையும் நாங்கள் பயன்படுத்துவதில்லை; அதனால் வேறு எந்த எல்லையும் வரையப்படவில்லை. மாநிலக் கோடுகள் உள்நாட்டு எல்லைகள் மட்டுமே; அவை தோராயமானவை. | "third-party map tiles" rendered "பிற நிறுவனங்களின் வரைபடப் படங்கள் (map tiles)"; no settled Tamil term |
| `tenders.cost_est` | ≈ {amount} (estimate from the bid security) | ≈ {amount} (முன்வைப்புத் தொகையிலிருந்து மதிப்பீடு) | "bid security" rendered "முன்வைப்புத் தொகை" (the usual Tamil tender-notice term for EMD); reviewer may want "விலைப்புள்ளி" in it for consistency with Bid |
| `tenders.gloss.wbm` | crushed-stone road layer | ஜல்லிக்கல் சாலை அடுக்கு | "crushed-stone road layer" (WBM) rendered "ஜல்லிக்கல் சாலை அடுக்கு"; colloquial but may read oddly |
| `tenders.search.status.open` | Open | நடப்பில் உள்ளவை | Tender status "Open" rendered "நடப்பில் உள்ளவை" (same as Live tender) rather than the status word "திறக்கப்பட்டுள்ளது", which means a road opened to traffic |
| `metro.late_caveat_prefix` | Measured | அளவீடு: | "Measured" is a prefix to a caveat I cannot see; rendered as the label "அளவீடு:" with a colon |
| `follow.rss` | RSS feed | RSS ஊட்டம் | "RSS feed" rendered as "RSS ஊட்டம்"; many Tamil readers simply say "RSS feed/ஃபீட்", and "செய்தியோடை" is another candidate (same term in a1177, a1441, a1467) |
| `follow.rss_title` | Get changes to {name} in a feed reader | {name} தொடர்பான மாற்றங்களை RSS ரீடர் செயலியில் பெறுங்கள் | "feed reader" rendered as "RSS ரீடர் செயலி" (transliteration); no settled Tamil term |
| `facts.package_of` | {pkg} of {n} in the | {n} பேக்கேஜ்களில் {pkg}; திட்டம்: | Fragment "{pkg} of {n} in the" + corridor name; reordered as "{n} பேக்கேஜ்களில் {pkg}; திட்டம்:" and may read oddly depending on what {pkg} holds |
| `note.nhai_still` | NHAI's list still shows it as {status} ({pct}% done) as of {date}. | {date} நிலவரப்படி NHAI பட்டியலில் இதன் நிலை இன்னும் இதுதான்: {status} ({pct}% பணி முடிந்தது). | "still shows it as {status}" restructured to "its status is still this: {status}" so the status fragment needs no quotative ending; reviewer may prefer "என்றே காட்டுகிறது" |
| `verdict.completed` | Signed off as done by NHAI | பணி முடிந்ததாக NHAI இறுதி ஒப்புதல் அளித்துள்ளது | "Signed off as done by NHAI" as "பணி முடிந்ததாக NHAI இறுதி ஒப்புதல் அளித்துள்ளது"; "sign-off" has no everyday Tamil word (also a1109, a1306) |
| `mode.ham` | Hybrid annuity (HAM) | கலப்புத் தவணை முறை (HAM) | "Hybrid annuity" rendered "கலப்புத் தவணை முறை"; a coined gloss, press usually just writes HAM |
| `mode.item_rate` | Government-funded, paid per item of work (item rate) | அரசு நிதி, ஒவ்வொரு பணி இனத்துக்கும் தனித் தொகை (ஐட்டம் ரேட்) | "item rate" transliterated as "ஐட்டம் ரேட்" and "item of work" as "பணி இனம்"; technical PWD usage, may be unfamiliar to ordinary readers |
| `roads.structure.ring_road` | Ring road | சுற்றுச்சாலை | "Ring road" as "சுற்றுச்சாலை"; "ரிங் ரோடு" / "வட்டச்சாலை" are equally common |
| `roads.structure.rob` | Bridge over a railway line | ரயில்வே மேம்பாலம் | "Bridge over a railway line" shortened to the usual newspaper term "ரயில்வே மேம்பாலம்" (and a1597 "ரயில்வே சுரங்கப்பாதை"); not a literal rendering |
| `privacy.location_title` | “Use my location” | “என் இருப்பிடத்தைப் பயன்படுத்து” | Button name “Use my location” guessed as “என் இருப்பிடத்தைப் பயன்படுத்து”; must match the actual button string translated in another chunk (same for Accept/Reject = ஏற்கிறேன்/மறுக்கிறேன் quoted in privacy text) |
| `frame.metro.note.median` | Half of the late ones are more than {duration} late | தாமதமானவற்றில் பாதியின் தாமதம் {duration} தாண்டிவிட்டது | "more than {duration} late" written as "தாமதம் {duration} தாண்டிவிட்டது" to avoid a case ending on the duration; slightly loose |
| `privacy.tellus_body` | The form asks for no name, phone number or e-mail address. When you send a report we store: the page it is about, the kind of report, the month you chose (if any), the link you gave (if any), your words (up to 500 characters), the date of the data you were looking at, and the hour the report arrived. We do not store your IP address, your browser details or any cookie with it. To stop misuse, a scrambled form of the sender's IP address that cannot be turned back into the address is kept briefly to count reports (five a minute at most), then deleted. Please do not put anyone's personal details in a report. | இந்தப் படிவம் பெயர், தொலைபேசி எண், மின்னஞ்சல் முகவரி எதையும் கேட்பதில்லை. நீங்கள் ஒரு தகவலை அனுப்பும்போது நாங்கள் சேமிப்பவை: அது எந்தப் பக்கம் பற்றியது, தகவலின் வகை, நீங்கள் தேர்ந்தெடுத்த மாதம் (இருந்தால்), நீங்கள் தந்த இணைப்பு (இருந்தால்), நீங்கள் எழுதியது (500 எழுத்துகள் வரை), நீங்கள் பார்த்துக்கொண்டிருந்த தரவின் தேதி, தகவல் வந்து சேர்ந்த மணி நேரம். உங்கள் IP முகவரி, உலாவி விவரங்கள், குக்கீ எதையும் அதனுடன் நாங்கள் சேமிப்பதில்லை. தவறான பயன்பாட்டைத் தடுக்க, அனுப்பியவரின் IP முகவரியின் உருமாற்றப்பட்ட வடிவம் (அதிலிருந்து முகவரியை மீண்டும் பெற முடியாது) தகவல்களை எண்ணுவதற்காகச் சிறிது நேரம் வைக்கப்பட்டு (ஒரு நிமிடத்துக்கு அதிகபட்சம் ஐந்து), பிறகு நீக்கப்படும். தயவுசெய்து யாருடைய தனிப்பட்ட விவரங்களையும் தகவலில் எழுத வேண்டாம். | Long privacy paragraph; "scrambled form of the IP address" rendered "உருமாற்றப்பட்ட வடிவம்", which is plain but not a technical term (hash) |
| `rail.zone.cr` | Central Railway | Central Railway | Railway zone names (p0399-p0416) kept in English as agency names per glossary rule 1; Tamil papers normally write தெற்கு ரயில்வே, மத்திய ரயில்வே etc., a reviewer may want them translated |
| `sh.source.lender_wb` | World Bank | World Bank | World Bank / Asian Development Bank (p0886, p0887, p0885) kept in Latin as organisation names; உலக வங்கி / ஆசிய வளர்ச்சி வங்கி is what readers know |
| `rail.status.under_construction.long` | Being built (listed by the Ministry of Railways among projects taken up) | கட்டுமானப் பணி நடக்கிறது (ரயில்வே அமைச்சகம் மேற்கொண்டுள்ள திட்டங்களின் பட்டியலில் உள்ளது) | Ministry of Railways rendered ரயில்வே அமைச்சகம் in running prose, but kept in English inside the agency long name p0317; inconsistent by design, reviewer may prefer one way |
| `field.phase` | Programme | செயல்திட்டம் | field.phase "Programme" rendered செயல்திட்டம் to keep it distinct from field.scheme திட்டம் (glossary gives திட்டம் for both, and for Project) |
| `enrich.source.curated` | curated correction | சரிபார்த்த திருத்தம் | "curated correction" rendered சரிபார்த்த திருத்தம் (checked correction) and "sourced correction" ஆதாரமுள்ள திருத்தம்; no settled Tamil term for "curated" |
| `cr.structure.grade_separator` | grade separator | பல்நிலை மேம்பாலம் (கிரேடு செப்பரேட்டர்) | grade separator rendered பல்நிலை மேம்பாலம் (கிரேடு செப்பரேட்டர்); no common Tamil word, may read as a multi-level flyover only |
| `sx.who.concessionaire` | Concession to {contractor} from {agency} ({mode}) | {agency} வழங்கிய சலுகை ஒப்பந்தம் பெற்றது: {contractor} ({mode}) | "Concession to {contractor}" rendered with சலுகை ஒப்பந்தம் and concessionaire as சலுகை ஒப்பந்ததாரர் (p0660, p0906); literal, not an everyday word |

### Gujarati (gu): 30 least-sure strings

| Key | English | Translation | Doubt |
|---|---|---|---|
| `home.key_hint` | Tap to light these up on the map | નકશા પર આ પ્રોજેક્ટ અલગ તરી આવે તે માટે ટેપ કરો | "Tap to light these up on the map" rendered freely as "tap so these projects stand out on the map"; no short idiom for "light up" |
| `home.replay` | Replay intro | શરૂઆતની ઝલક ફરી જુઓ | "Replay intro" rendered as "see the opening glimpse again"; reviewer may prefer a loanword (ઇન્ટ્રો) |
| `home.top_states` | Most in | સૌથી વધુ ક્યાં | "Most in" heading rendered as "Most where"; depends on the state list that follows it |
| `project.built_by` | Run by {agency}. How it's paid for: | સંચાલન: {agency}. પૈસા કેવી રીતે ચૂકવાય છે: | "Run by {agency}" rendered as "સંચાલન: {agency}"; could also mean implementing agency (અમલ કરનાર) |
| `cost.kind.anticipated` | Expected final | ધારેલો આખરી | "Expected final" (cost) as "ધારેલો આખરી"; terse label, may read oddly without the noun ખર્ચ |
| `glossary.LENDER.term` | Lender-funded programme | લોનથી ચાલતી યોજના | "Lender-funded programme" as "લોનથી ચાલતી યોજના" (loan-run scheme), not using glossary "લોન આપનાર સંસ્થા" in the label for brevity |
| `about.lead` | Kaam Chalu Hai (“work in progress”) is a free, independent website that shows where India's highway, metro and rail projects stand, in plain words. | Kaam Chalu Hai (“કામ ચાલુ છે”) એક મફત, સ્વતંત્ર વેબસાઇટ છે, જે ભારતના હાઈવે, મેટ્રો અને રેલ પ્રોજેક્ટનું કામ ક્યાં પહોંચ્યું તે સાદી ભાષામાં બતાવે છે. | gloss (“work in progress”) rendered in Gujarati script as “કામ ચાલુ છે”; glossary limits the native-script brand form to tagline keys, here it is used as the meaning gloss |
| `events.why.confidence` | High confidence | ઊંચો ભરોસો | "confidence" rendered as ભરોસો (also a0614); વિશ્વાસ or ખાતરી are alternatives |
| `corridor.spur` | Spur | ફાંટો | "Spur" (branch road) rendered as ફાંટો; engineers may just say સ્પર |
| `tenders.portal_status.open` | read | વંચાયું | portal status "read" as વંચાયું (and a0720 અમુક વંચાયું); very terse, meaning relies on the "Portals checked" heading |
| `tenders.gloss.wbm` | crushed-stone road layer | રસ્તાનું કપચીનું પડ | WBM gloss "crushed-stone road layer" as "રસ્તાનું કપચીનું પડ"; technical term (મેટલ રોડ) differs by region |
| `privacy.location_title` | “Use my location” | “મારું લોકેશન વાપરો” | “Use my location” is rendered “મારું લોકેશન વાપરો”; it must match the button label translated in another chunk (may be “મારું સ્થાન વાપરો” there). |
| `roads.usd` | US$ {m} million | US$ {m} મિલિયન | “million” kept as the loanword “મિલિયન”; many Gujarati readers think in lakh/crore, a reviewer may want “10 લાખ” explained. |
| `frame.metro.cost_scope` | A cost marked “whole project” is {note}. | “આખો પ્રોજેક્ટ” લખેલો ખર્ચ એટલે {note}. | {note} content is unknown to me; “… લખેલો ખર્ચ એટલે {note}.” assumes it is a noun phrase. |
| `summary.this` | This | આ પ્રોજેક્ટ | “This” rendered “આ પ્રોજેક્ટ” (not bare “આ”) because it replaces a long name as sentence subject; slightly odd before “… એ હાઈવે પ્રોજેક્ટ છે” and for metro lines. |
| `summary.p.is_nh_km` | {name} is a {km} km stretch of {nh} in {where}. | {name} એ {nh} નો {km} કિમીનો ભાગ છે. સ્થળ: {where}. | Used topic marker “એ” after a Latin name and moved the place to a second sentence “સ્થળ: {where}.” so {where} needs no case ending; reviewer may prefer one flowing sentence. |
| `faq.open_q` | Is {name} open? | {name} પર વાહનવ્યવહાર શરૂ થયો છે? | “Is {name} open?” rendered as “Has traffic started on {name}?” to avoid gender agreement with a Latin name; meaning is slightly narrower. |
| `place.h.late` | {n} late | {n}માં મોડું | “{n} late” rendered “{n}માં મોડું” (delay in n) to keep the glossary word મોડું without number/gender agreement; a reviewer may prefer “{n} મોડા”. |
| `verdict.completed` | Signed off as done by NHAI | NHAI એ પૂર્ણ થયાની આખરી મંજૂરી આપી | “Signed off as done by NHAI” rendered with “આખરી મંજૂરી” (final approval) following the glossary's sign-off term; may read as a fresh approval rather than a completion sign-off. |
| `roads.structure.grade_separator` | Flyover or underpass at a junction | ચાર રસ્તા પર ફ્લાયઓવર કે અંડરપાસ | “junction” rendered “ચાર રસ્તા” (crossroads); not every grade separator is at a four-way crossing. |
| `follow.button_on` | Following | ફોલો કરો છો | “Following” (button state) rendered “ફોલો કરો છો”; could also be “ફોલો કર્યું છે”. |
| `roads.filter_kind.programme` | Lender-funded programmes | લોનથી ચાલતી યોજનાઓ | “Lender-funded programmes” shortened to “લોનથી ચાલતી યોજનાઓ” (loan-run schemes) to fit a filter chip. |
| `field.phase` | Programme | કાર્યક્રમ | "Programme" rendered કાર્યક્રમ here (glossary gives યોજના for scheme/programme) only to avoid two adjacent identical labels with p0124 "Scheme"; sh.* programme strings use યોજના |
| `rail.zone.cr` | Central Railway | Central Railway | Railway zone names p0399-p0416 kept in Latin as agency proper nouns; Gujarati papers normally write પશ્ચિમ રેલવે, મધ્ય રેલવે etc. |
| `enrich.source.curated` | curated correction | તપાસીને કરેલો સુધારો | "curated correction" rendered "તપાસીને કરેલો સુધારો" (correction made after checking); no settled Gujarati term; "sourced correction" is "સ્ત્રોત સાથેનો સુધારો" |
| `story.cost.kind.awarded_bid` | awarded bid | જીતેલી બિડ | "awarded bid" rendered with the glossary's winning-bid term "જીતેલી બિડ" |
| `story.cost.kind.emd_derived_estimate` | estimate from the bid security | બિડની બાનાની રકમ પરથી કાઢેલો અંદાજ | "bid security" rendered "બિડની બાનાની રકમ" (earnest money); reviewer may prefer EMD in brackets |
| `story.cost.basis.civil_cost` | civil cost | બાંધકામ (સિવિલ) ખર્ચ | "civil cost" rendered "બાંધકામ (સિવિલ) ખર્ચ" |
| `rail.kind.freight_corridor` | Dedicated freight corridor | ડેડિકેટેડ ફ્રેઇટ કોરિડોર (માત્ર માલગાડીઓ માટે) | "Dedicated freight corridor" transliterated with a gloss "(માત્ર માલગાડીઓ માટે)"; glossary has માલ પરિવહન for freight but the project name is always said in English |
| `rail.unverified` | Unverified: this fact comes only from a community source and is not used in summaries | ચકાસ્યું નથી: આ હકીકત માત્ર લોકોએ મળીને બનાવેલા સ્ત્રોતમાંથી છે અને સારાંશમાં વપરાઈ નથી | "community source" rendered "લોકોએ મળીને બનાવેલા સ્ત્રોત"; a bit long |
