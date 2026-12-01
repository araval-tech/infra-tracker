# Translation review, November 2026 (b): the pending strings

The English grew after the first review ([review-2026-11.md](review-2026-11.md)). This round translated what was
pending ([pending-keys-app.md](pending-keys-app.md), [pending-keys-py.md](pending-keys-py.md)) into Hindi, Bengali,
Marathi, Telugu, Tamil and Gujarati, checked it with the same blind method, and render-checked the built pages. Done
2026-11-29. Every change, before and after, is in `scripts/i18n/review-2026-11b-changes.json`; the scan reports are
in `scripts/i18n/scan-2026-11b/`.

**In one paragraph.** All 357 pending items are translated in all six languages: 191 site items (64 new strings, 13
new count pairs, 105 count strings that gained a singular form, 9 whose English changed) and 166 backend items (161
new, 5 changed). The blind back-translation and comparison found **18 meaning errors** in the new text (Telugu 8,
Tamil 6, Hindi 2, Bengali 1, Marathi 1, Gujarati 0) and 47 grammar, glossary and clarity problems; all are
fixed and the fixes were back-translated blind again. No string now tells a reader that something happened that did
not: every "planned" sentence, re-awarded contract, lowest bid and not-yet-signed contract came back right. The
privacy page and cookie banner were reviewed in full for Hindi, Marathi and Gujarati (42 strings each). As a result
**`fallback.json` is now empty**: the three planned-event sentences read correctly in all six languages, and Hindi,
Marathi and Gujarati show their own privacy and consent text. All twelve files pass the checker. On the built pages,
English left over from the string files went from **3.0-7.0% of text segments to 0**; what English remains
(0.7-0.9%, nearly all of it on long-tail pages) comes from code, not from the translations. Recommendation:
**go, as a labelled beta, for all six**.

## Summary

| | Hindi | Bengali | Marathi | Telugu | Tamil | Gujarati |
|---|---|---|---|---|---|---|
| Pending items translated (site + backend) | 191 + 166 | 191 + 166 | 191 + 166 | 191 + 166 | 191 + 166 | 191 + 166 |
| Strings written (new, changed, singular forms) | 370 | 370 | 370 | 370 | 370 | 370 |
| Reviewed plural text changed (by translator or review) | 0 | 1 | 2 | 4 | 9 | 3 |
| Distinct texts back-translated blind | 344 | 293 | 340 | 310 | 317 | 335 |
| of which privacy / consent (full review) | 42 | – | 42 | – | – | 42 |
| Meaning errors found and fixed | 2 | 1 | 1 | 8 | 6 | 0 |
| Other fixes (grammar, glossary, clarity, existing strings) | 10 | 3 | 9 | 11 | 8 | 6 |
| Leftover English from strings, built pages: before → after | 6.96% → 0% | 2.96% → 0% | 6.23% → 0% | 3.10% → 0% | 3.04% → 0% | 5.67% → 0% |
| Any English UI text, built pages: before → after | 6.66% → 0.70% | 3.07% → 0.82% | 6.09% → 0.69% | 3.36% → 0.85% | 3.28% → 0.84% | 5.65% → 0.80% |
| `fallback.json` entries before → after | 5 → 0 | 3 → 0 | 5 → 0 | 3 → 0 | 3 → 0 | 5 → 0 |
| Recommendation | go (beta) | go (beta) | go (beta) | go (beta) | go (beta) | go (beta) |

"Strings written" counts 225 new, 14 changed, 118 singular (`one`) forms and 13 plural forms of new count strings.
The other 105 plural forms are the reviewed translations, kept, except the ones in the third row (and the
`{y}`/`{m}` → `{n}` rename in `duration.short.*`, which is mechanical). "Other fixes" counts every accepted change
except meaning errors, including those to existing keys that the new strings made wrong (oblique durations, the
district tender line, the planned templates). Hindi's 2 meaning errors include one I found while writing the
glossary (`costnote.rail_combined_corridors`, the same error the reviewers found in three other languages).

## How it was done

1. **Translation.** One agent per language, from the glossary, the November review and the code. Each pending item
   came with its English (old and new), the reviewed translation where one existed, grep hits of the key, existing
   translations of the same English, and neighbouring keys. Separators, joiners, oblique durations and sentence
   frames were checked against the code that assembles them. A validator checked placeholders per plural form, edge
   spaces, HTML, script, digits, `str.format` and the edge-placeholder rule.
2. **Blind back-translation.** A separate agent per language got only the target text under opaque ids (no keys, no
   English, no repository) and translated it back literally, flagging ambiguity, tense, negation and agreement:
   1,939 distinct texts, 313 flagged.
3. **Comparison.** A fresh agent per language saw English, translation, back-translation and code, and proposed
   fixes by severity and confidence. I read every proposal: high-confidence ones were applied unless wrong,
   medium ones only after reading. I also ran cross-checks (same English → same word across the two files, backend
   months = site months, a crude scan for status, tense and negation words that the back-translation added or
   dropped) and added a few fixes of my own (below, marked "main").
4. **Verification.** Every changed string (56 texts) was back-translated blind again; no new meaning error. The
   planned-event sentences were also assembled as a reader sees them (3 templates × 4 labels × 6 languages = 72
   lines, real dates and source) and back-translated blind: all 72 read as planned or as a target, none as done.
5. **Checker.** `scripts/i18n/app.en.json` and `py.en.json` are now copies of the current English files.
   `python3 scripts/i18n/check_all.py`: **all twelve PASS, 0 errors, 0 missing keys.** The warnings are the
   deliberate English (railway zones, ADB / World Bank, "© OpenStreetMap contributors"). Two checker changes: the
   edge-placeholder rule now also applies to the plural forms of `home.metro_sentence` and `project.package_of*`
   (they became plural objects and would have escaped it), and a new rule requires the backend's `month.1-12` to
   equal the site's `locale.months`.
6. **Render check.** Below.

No translation service or other network call was used. Nothing was committed.

## Render check

**Build.** The all-language test export was built into `app/out-i18n` with the same steps as `npm run build:i18n`
and `NEXT_PUBLIC_LOCALES=en,hi,bn,mr,te,ta,gu`, plus one step after `prepare-i18n`: the build reads the backend
strings from `public/data/strings.<lang>.json`, the backend export, which still holds the old files until the next
export runs; so `.data/strings/<lang>.json` were written from the new `src/infra_tracker/strings/<lang>.json`
(flattened the same way). `app/out` was not touched; `src/generated/*.ts` and `.data/` were put back to the
English-only state afterwards (`prepare-i18n` with the default locale). `npm run seo:audit` on the export: PASS, as
before. The "before" figures are from the export of the same morning, built from the old files, rebuilt once more
to the same result for the second measure.

**What was scanned.** All 1,302 translated pages (217 per language), plus 28 long-tail pages per language (18
highway projects chosen by status and the new strings they show, 5 rail, 5 state roads) rendered in place with
`?lang=` in headless Chromium, because those pages exist in a language only after the browser re-renders them.
`scripts/i18n/scan_built.py` (new) cuts each page into text segments at block boundaries (plus title, meta
description and aria-label / title / alt) and counts:

- **Leftover English from the string files**: a segment equal to, or containing a stretch of, an English string
  that the language's file lacks or shows in English through `fallback.json`. This is what translation controls.
- **Any English UI text** (`--any`): the same for every English string, translated or not, so it also catches
  English that reaches the page by another path. Quoted source sentences are excluded as data; a few data titles
  still match by chance.
- **Raw keys**: a segment that is a string key. None before, none after.

| Language | From strings: before → after | Any English UI: before → after | of which translated pages | of which long-tail sample |
|---|---|---|---|---|
| Hindi | 3,427 / 49,222 = 6.96% → 0 | 6.66% → 0.70% | 6.89% → 0.26% | 5.24% → 3.50% |
| Bengali | 1,386 / 46,834 = 2.96% → 0 | 3.07% → 0.82% | 2.84% → 0.38% | 4.41% → 3.49% |
| Marathi | 2,741 / 43,976 = 6.23% → 0 | 6.09% → 0.69% | 6.24% → 0.19% | 5.26% → 3.49% |
| Telugu | 1,371 / 44,225 = 3.10% → 0 | 3.36% → 0.85% | 3.18% → 0.38% | 4.41% → 3.51% |
| Tamil | 1,360 / 44,770 = 3.04% → 0 | 3.28% → 0.84% | 3.08% → 0.37% | 4.40% → 3.49% |
| Gujarati | 2,609 / 46,019 = 5.67% → 0 | 5.65% → 0.80% | 5.72% → 0.34% | 5.24% → 3.50% |

Before, the English came from the language switcher (`i18n.*`, on every page), the cookie banner and privacy link
(Hindi, Marathi, Gujarati: fallback), the corridor roll-up chips with one package, source labels, tender portal names
and planned-event labels. After, what is left is the same in every language and comes from code (next section): the
long-tail chrome (skip link, cookie banner, page title, map label), English source labels exported as text ("NHAI MIS:
projects under implementation (2026-10)", "NHIDCL monthly project status report (as on …)"), "name withheld (may be
an individual)" in tender rows, and a few data labels ("Strengthening work", "State expressways"). Not counted, and
English by design: project, corridor, contractor and place names, tender titles, quoted source sentences.

## `fallback.json` changes

- **`story.next.planned`, `story.when.planned`, `enrich.ev.planned` out of `*`** (all six). The backend now fills
  `{event}` with `enrich.ev_planned.<type>` (21 noun labels, all translated as verbal or action nouns, glossary rule
  11), not the past-tense `enrich.ev.<type>`. I checked the code paths: `enrich_extract.planned_label` covers all 21
  event types; the export's `title_i18n` and story lines carry `enrich.ev_planned.*` (1,371 planned-event fields in
  today's project files); the site's fallback rebuild in `prepare-extra.mjs` uses the past-tense label only when it matches the
  exported English title, which with today's data it never does. Bengali and Telugu `story.when.planned` were
  reordered to "Target: by {date} {event}", which now reads as one phrase. All 72 assembled lines came back from the
  blind reader as planned or target.
- **`privacy.` and `consent.` out of `hi`, `mr`, `gu`**. All 42 strings in each language were back-translated blind
  and compared clause by clause; no statement about data handling was wrong. Five were made more precise (Hindi and
  Marathi: what "cut the same way" removes from the referring address; Hindi: the five-a-minute limit sits next to the
  report count, not the kept IP form; Gujarati: what "stop" stops, and "we do not sell or share data" as a plain
  statement) and verified blind again. These languages now also get a `/privacy/` page (one other page leaves their
  217 to make room).

`fallback.json` is now `{"*": []}` with a note. It stays the place to switch a key back to English.

## Problems in code that block natural text

None of these can be fixed in the translation files. The first one affects the live English site.

| # | Where | Keys | Problem | Effect |
|---|---|---|---|---|
| 1 | `app/scripts/og-images.mjs:35-36` | `duration.short.y`, `duration.short.m` | Still passes `{y}` / `{m}`; the English strings now use `{n}` | **English share cards** for a project late by whole years or whole months print a literal "Late by {n} mo" (the daily build renders them) |
| 2 | English, `tender-history.tsx:34` | `tenders.history.awarded*`, `glossary.LOA.term`, `ms.desc.loa` | The dated tender outcomes still say "Contract signed …"; the undated fallback, the glossary term and the change feed now say "awarded" | The same event reads "signed" or "awarded" by whether a date is known, in every language |
| 3 | source labels (`SrcLinks`, metro and rail source rows) | `py:tender.list.*`, `src.nhai_mis_list*`, `src.nhidcl_report*`, `src.exchange_filing`, `src.ihmcl*`, `src.datagov_table`, `sh.source.tender` | Translated in the backend file, but the site prints the exported English `label`; `{list}` of `src.nhai_mis_list*` is filled with English from `nhai_awards.py`, `{question}` / `{title}` / `{house}` with English titles | The largest block of English left on translated pages (55 segments on the Hindi pages alone) |
| 4 | tender rows, metro award rows | `py:contractor.withheld` | The export's English "name withheld (may be an individual)" is printed as text | English phrase in tender lists in every language (80-86 segments in bn, te, ta, gu, mostly on the tender pages) |
| 5 | long-tail pages (`/p/`, `/r/`, `/s/`) | `site.skip`, `consent.*`, `seo.tail`, `a11y.map_region` | The in-place re-render changes the page body only; the skip link, cookie banner, `<title>` and map label stay English | 233 of ~6,660 segments (3.5%) on the 28 sample pages, every language |
| 6 | `prepare-views.mjs:257` | `timeline.due_complete`, `timeline.due_complete_section` | Tests the inner key `enrich.ev.completion`; planned events now carry `enrich.ev_planned.completion` | The "Due to be complete" row is never drawn; a planned completion shows "Completion" with the Planned tag (correct, but the two keys are dead) |
| 7 | `views/rail-body.tsx:34` | `metro.late_by` | Fills `{duration}` with `movedBy()` in the long form, not `obl` as `hub.late_by` does | Hindi "1 महीना की देरी" (should be "1 महीने") for a delay of exactly one month; Telugu, Gujarati similar |
| 8 | `fmtParams` for `{span}` | `project.late_answer.slip`, `flags.deadline_moved`, `happened.extended_*` | `{span}` comes in the long form, but these frames put a postposition after it | Gujarati "1 વર્ષ 1 મહિનો જેટલી", Telugu similar, when the month part is exactly 1 |
| 9 | `c/[slug]/page.tsx:290` | `corridor.cost_of` | The plural form is picked by the total `{n}`; the noun follows `{k}` | "for 1 packages" can still occur in Telugu; Tamil recast to avoid the noun |
| 10 | `place-view.tsx:211, 292-294` | `place.line.tenders`, `place.tenders_in_district` | The label and a colon are printed before the string, and `{place}` is the phrase "{place} district" or a state | No case ending can follow both; recast to "{n} ({place})" in bn, mr, ta, gu; Hindi uses the oblique "{place} ज़िले" (its only use) |
| 11 | `hub.ts`, state hub | `hub.sum_rail`, `hub.sum_tenders`, `hub.tenders_line` | One count picks the form, another count in the same sentence ({built}, {open}, {moved}) is often 1 | Telugu recast as count labels; elsewhere a plural noun can follow 1 |
| 12 | `summary.ts:109`, `search-box.tsx:18` | `summary.c.bare.*`, `search.kind_first.*` | Exist only for the English article and capital; the checker requires every key | Each language carries exact copies of `summary.c.*` / `search.kind.*` (harmless) |

Still open from the November review and not repeated here: `list.and`, `theName()`, `rail.cost.estimate_combined`,
`metro.what.type`, `tenders.open_on` with "the portal", `seo.ts` sentence end, `summary.m.is`, `metro.late_caveat_prefix`.
Fixed in the code since then and now used: plural pairs on the count strings, `duration.obl.*`, `list.stop` (Hindi and
Bengali meta descriptions now end with a danda), planned-event nouns, "Old contract terminated" in the English.

## Hindi (hi)

- **Translated:** 357 items (370 strings). The reviewed plural texts were all kept.
- **Back-translated blind:** 344 texts (incl. 42 privacy / consent), 69 flagged; 2 meaning errors, 10 other fixes.
- **Fallback:** the three planned keys, `privacy.`, `consent.` removed.

| # | Key | English | Before | After | Why |
|---|---|---|---|---|---|
| 1 | `py:costnote.loa_value` | LoA value | LoA में दी गई रकम | LoA में दर्ज रकम | meaning: "दी गई रकम" beside a rupee figure reads as money paid out; it is the value written in the Letter of Award |
| 2 | `py:costnote.rail_combined_corridors` | … the cost of one corridor alone is not published | …; अकेले एक कॉरिडोर की लागत सार्वजनिक नहीं की गई | …; किसी एक कॉरिडोर की अलग लागत सार्वजनिक नहीं की गई | meaning (main): can read "just one corridor's cost was not published", as if the others were |
| 3 | `app:hub.sum_worst` (existing) | The longest-running delay is {name}, {duration} past its date. | …, जो अपनी तारीख़ से {duration} पीछे है। | …: अपनी तारीख़ से {duration} की देरी। | grammar: the duration now arrives in the oblique form, which needs a postposition |
| 4 | `app:place.tenders_in_district` (existing) | {place} district | {place} ज़िला | {place} ज़िले | grammar (main): its only use is before में: "Pune ज़िले में 3" |
| 5 | `app:i18n.not_here` | … opens the nearest {name} page | {name} का सबसे नज़दीकी पेज खुलेगा | {name} में सबसे नज़दीकी पेज खुलेगा | grammar: "the nearest page of Tamil" → "the nearest page in Tamil" |
| 6 | `app:frame.tenders.note.portals.one` | {n} read in the last run | पिछली बार {n} पोर्टल पढ़े गए | पिछली बार {n} पोर्टल पढ़ा गया | grammar: plural verb after 1 |
| 7 | `app:privacy.stats_items.1` (privacy) | the site you came from, cut the same way; | वह साइट जहाँ से आप आए, उसी तरह काटकर; | आप जिस साइट से आए उसका पता, उसी तरह “?” के बाद का हिस्सा हटाकर; | clarity: said the site itself was "cut"; it is the address, trimmed after "?" |
| 8 | `app:privacy.tellus_body` (privacy) | … kept briefly to count reports (five a minute at most), then deleted … | … सूचनाएँ गिनने के लिए थोड़ी देर रखा जाता है (एक मिनट में ज़्यादा से ज़्यादा पाँच) … | … थोड़ी देर रखा जाता है ताकि सूचनाएँ गिनी जा सकें (एक मिनट में ज़्यादा से ज़्यादा पाँच सूचनाएँ) … | clarity: the limit read as one on stored addresses |
| 9 | `py:tender.sector.other_transport` (+ `app:tenders.sector.other_transport`) | Other transport (…) | दूसरा परिवहन (…) | अन्य परिवहन (…) | naturalness: दूसरा reads "a second"; category labels take अन्य |
| 10 | `py:tender.work.other` (+ `app:tenders.work.other`) | Other work | दूसरा काम | अन्य काम | naturalness: same |

**Remaining doubts.** `hub.sum_tenders` one form drops "of them" (harmless: only one tender). Short months (`अप्रै`,
`दिस`, in `locale.months` and now `py:month.*`) are non-standard; decide the set once. "Section {n}" is `हिस्सा {n}`
(glossary) where papers write `सेक्शन`. "Administrative approval" and "Administrative sanction" are both
`प्रशासनिक मंज़ूरी`. "Combined figure" is `मिला-जुला आँकड़ा` (reviewed term), which a reader can take as "mixed";
`संयुक्त` would be plainer, across five strings at once. Planned labels use the transitive `खोलना` ("opening") as the
reviewed "what's next" lines do.

## Bengali (bn)

- **Translated:** 357 items. Reviewed plural text changed in 1 key (`place.line.tenders`, below).
- **Back-translated blind:** 293 texts, 23 flagged; 1 meaning error, 3 other fixes.
- **Fallback:** the three planned keys removed.

| # | Key | English | Before | After | Why |
|---|---|---|---|---|---|
| 1 | `py:costnote.rail_combined_corridors` | … the cost of one corridor alone is not published | …; শুধু একটি করিডরের খরচ আলাদা করে প্রকাশ করা হয়নি | …; কোনও একটি করিডরের খরচ আলাদা করে প্রকাশ করা হয়নি | meaning: "only one corridor's cost was not published", implying the rest were |
| 2 | `py:story.when.planned` (existing, was in fallback) | Target: {event} by {date} ({sources}) | লক্ষ্য: {event}, {date}-এর মধ্যে ({sources}) | লক্ষ্য: {date}-এর মধ্যে {event} ({sources}) | grammar: with a noun event the natural order is "by DATE, EVENT" |
| 3 | `app:place.line.tenders` (one, other) | {n} in {place} | {place}: {n}টি | {n}টি ({place}) | grammar (main): printed after "চালু টেন্ডার:", the old text gave "চালু টেন্ডার: Pune জেলা: 12টি" |

Also done at translation time, by design: the 7 award strings now say বরাত দেওয়া হয়েছে (awarded), not চুক্তি সই
(signed); the 8 re-award strings say পুরনো চুক্তি বাতিল (cancelled), not শেষ (the Done word), which settles the
November doubt on `frame.steps.reaward`. Planned labels are verbal nouns (কাজ শুরু করা, কাজ শেষ করা), because the short
forms are the past-tense labels.

**Remaining doubts.** `glossary.LOA.term` is now a verb phrase as a heading. "Administrative approval" and "sanction"
are both প্রশাসনিক অনুমোদন. "Phase {n}" is পর্যায় {n} (ফেজ is common in metro news). `enrich.ev_planned.bid_l1`
"সবচেয়ে কম দর ঘোষণা করা" adds "declaring" so it names an event.

## Marathi (mr)

- **Translated:** 357 items. Reviewed plural text changed in 2 keys (below).
- **Back-translated blind:** 340 texts (incl. 42 privacy / consent), 46 flagged; 1 meaning error, 9 other fixes.
- **Fallback:** the three planned keys, `privacy.`, `consent.` removed.

| # | Key | English | Before | After | Why |
|---|---|---|---|---|---|
| 1 | `py:costnote.rail_combined_corridors` | … the cost of one corridor alone is not published | …; फक्त एका कॉरिडॉरचा खर्च जाहीर केलेला नाही | …; एकेका कॉरिडॉरचा वेगळा खर्च जाहीर केलेला नाही | meaning: "only one corridor's cost is unpublished" |
| 2 | `app:tenders.pick_district` (one, other) | {state} has {n} open tender(s), listed district by district. | … ते जिल्हानिहाय दिले आहे. | … ते जिल्हावार दाखवले आहे. | clarity: दिले is the award word; the tender read as "given" |
| 3 | `app:corridor.rollup.open_to_traffic.one` | {n} open, some work left | {n} खुला, … | {n} खुले, … | grammar: counts packages (पॅकेज, neuter) |
| 4 | `app:place.line.on_hold.one` | {n} on hold | {n} थांबलेले | {n} थांबलेला | grammar: used only for metro lines (मार्ग, masculine), singular |
| 5 | `app:place.line.not_started.one` | {n} not started | {n} सुरू झाले नाही | {n} सुरू झाला नाही | grammar: singular for 1 project or line |
| 6 | `app:place.line.tenders` (one, other) | {n} in {place} | {place} मध्ये {n} | {n} ({place}) | grammar (main): gave "Pune जिल्हा मध्ये 3" |
| 7 | `app:privacy.stats_items.1` (privacy) | the site you came from, cut the same way; | … ती साइट, तशाच प्रकारे कापून; | … तिचा पत्ता, त्याच प्रकारे “?” नंतरचा भाग वगळून; | clarity: says what is sent and what is dropped |
| 8 | `py:geo.note.rail_stations` | straight lines between the end stations … | … शेवटच्या स्थानकांमधील … | … दोन टोकांच्या स्थानकांमधील … | clarity: "the last stations" → the two end stations |

Done at translation time: "Old contract terminated" is जुने कंत्राट रद्द केले (was संपले, "ended"); "Contract awarded"
is कंत्राट दिले (was कंत्राटावर सही, "signed"); `duration.short.m` one is `{n} महिना`, which closes the November doubt
("1 महिने").

**Remaining doubts.** `duration.obl.*` copy the nominative: Marathi's oblique is written joined to its
postposition, so `home.half_late` keeps a colloquial "6 महिने पेक्षा". `corridor.rollup.open_to_traffic` other keeps
the reviewed masculine `खुले` (neuter plural would be `खुली`). "Administrative approval" and "sanction" are both
`प्रशासकीय मंजुरी` (Maharashtra writes `प्रशासकीय मान्यता`). `changes.event.award.with` "{contractor} कंपनीला" assumes a
company.

## Telugu (te)

- **Translated:** 357 items. Reviewed plural text changed in 4 keys, to keep a plural noun away from a count that
  is often 1 (`corridor.rollup.re_awarded`, `hub.sum_rail`, `hub.sum_tenders`, `hub.tenders_line`).
- **Back-translated blind:** 310 texts, 100 flagged (most were singular nouns in `one` forms, which are right);
  8 meaning errors, 11 other fixes.
- **Fallback:** the three planned keys removed.

| # | Key | English | Before | After | Why |
|---|---|---|---|---|---|
| 1 | `app:timeline.due_complete` | Due to be complete | పూర్తి కావాల్సి ఉంది | పూర్తి కావాల్సిన గడువు | meaning: "still has to be completed", shown beside dates long past |
| 2 | `app:timeline.due_complete_section` | Due to be complete: {section} | పూర్తి కావాల్సి ఉంది: {section} | పూర్తి కావాల్సిన గడువు: {section} | meaning: same |
| 3 | `app:faq.open_none.one` | No. Its one package is not open to traffic yet, … | … దీని ఒక్క ప్యాకేజీ ఇంకా … అందుబాటులోకి రాలేదు. | … దీని ఏకైక ప్యాకేజీ ఇంకా … అందుబాటులోకి రాలేదు. | meaning: ఒక్క ప్యాకేజీ also reads "one of its packages", implying others are open |
| 4 | `app:faq.open_all.one` | Yes. Its one package is open to traffic, … | … దీని ఒక్క ప్యాకేజీ … అందుబాటులో ఉంది. | … దీని ఏకైక ప్యాకేజీ … అందుబాటులో ఉంది. | meaning: "Yes, one package is open" reads as partly open |
| 5 | `app:faq.finish_done.one` | Its one package is marked done … | … దీని ఒక్క ప్యాకేజీ పూర్తయినట్లు ఉంది. | … దీని ఏకైక ప్యాకేజీ పూర్తయినట్లు ఉంది. | meaning: "one of its packages is done" |
| 6 | `app:faq.finish_past.one` | … Its one package was scheduled to finish by {last}, … | … దీని ఒక్క ప్యాకేజీ {last} నాటికి … | … దీని ఏకైక ప్యాకేజీ {last} నాటికి … | meaning: same family |
| 7 | `app:faq.finish_future.one` | Its one package is scheduled to finish by {last}, … | … దీని ఒక్క ప్యాకేజీ … | … దీని ఏకైక ప్యాకేజీ … | meaning: same family |
| 8 | `app:faq.cost_all.one` | {amount}: the cost of its one package … | … దీని ఒక్క ప్యాకేజీ ఖర్చు. | … దీని ఏకైక ప్యాకేజీ ఖర్చు. | meaning: the total read as one package's cost |
| 9 | `app:project.late_answer.late` (existing) | Yes. It is {duration} past its scheduled completion date of {date}. | … తేదీ ({date}) దాటి {duration} అయింది. | … తేదీ ({date}) కంటే ఇప్పటికి {duration} ఆలస్యం. | grammar: with the new genitive duration ("3 నెలల") the old frame broke; also `hub.sum_worst`, `home.half_late`, `frame.metro.note.median`, `summary.p.late` |
| 10 | `app:metro.late_caveat_full` | … it may have been revised since. | … ఆ తర్వాత అది సవరించి ఉండవచ్చు. | … ఆ తర్వాత దాన్ని సవరించి ఉండవచ్చు. | grammar: "it may have revised (something)" → the date may have been revised |

Also: `story.when.planned` lost the dash that only separated the old past-tense label; `tenders.shown_open` and
`tenders.pick_district` one forms no longer read "open tender no. 1"; `geo.note.osm_structure*` use కట్టడం
(structure), not నిర్మాణం (the being-built word). "Old contract terminated" is పాత కాంట్రాక్టు రద్దయింది in all
eight re-award strings (was ముగిసింది, "finished").

**Remaining doubts.** Register, as in November: some labels are long or bookish (`రవాణాయేతర` for "Not transport",
`ఏకమొత్తానికి లీజు`). `corridor.cost_of` can still give "1 ప్యాకేజీలకు" (code, row 9). `{house}` arrives in English
("Lok Sabha సమాధానం"). A native skim of the status chips, the home page and the project summary remains the first
thing to do after launch.

## Tamil (ta)

- **Translated:** 357 items. Reviewed plural text changed in 9 keys: plural verbs in `corridor.rollup.*` and
  `ms.summary`, `corridor.cost_of` recast, and the fixes below.
- **Back-translated blind:** 317 texts, 29 flagged; 6 meaning errors, 8 other fixes.
- **Fallback:** the three planned keys removed.

| # | Key | English | Before | After | Why |
|---|---|---|---|---|---|
| 1 | `app:hub.sum_metro_city.one` | {city} ({n} line, {late} late) | {city} (பாதை {n}, தாமதமானது {late}) | {city} ({n} பாதை, தாமதமானது {late}) | meaning: "பாதை 1" reads as a named line ("Line 1") |
| 2 | `app:hub.sum_metro_city_ok.one` | {city} ({n} line) | {city} (பாதை {n}) | {city} ({n} பாதை) | meaning: same |
| 3 | `py:costnote.rail_combined_corridors` | … the cost of one corridor alone is not published | …; ஒரு வழித்தடத்தின் செலவு மட்டும் தனியாக வெளியிடப்படவில்லை | …; எந்த ஒரு வழித்தடத்தின் செலவும் தனியாக வெளியிடப்படவில்லை | meaning: "only one corridor's cost was not published" |
| 4 | `py:costnote.loa_value` | LoA value | ஒப்பந்தக் கடிதத்தில் (LoA) உள்ள மதிப்பு | ஒப்பந்தம் வழங்கும் கடிதத்தில் (LoA) உள்ள மதிப்பு | meaning: "contract letter" reads as the signed contract, a later step |
| 5 | `app:hub.sum_hw_idle` (one, other) | None of the highway projects is being built at present, …; {done} is done. | … எதுவும் தற்போது கட்டப்படவில்லை; … | … எதிலும் தற்போது கட்டுமானப் பணி நடக்கவில்லை; … | meaning: tense-less negative read "none has been built", against the done count beside it |
| 6 | `app:frame.tenders.closed_recent` (one, other) | {n} closed in the last {days} days | கடந்த {days} நாட்களில் முடிந்தது: {n} | கடந்த {days} நாட்களில் விலைப்புள்ளி பெறுவது முடிந்த டெண்டர்: {n} | glossary rule 10: a closed tender with the Done word alone read as works completed |
| 7 | `app:frame.metro.answer_late` (one, other) | {n} late | {n} தாமதம் | தாமதமானது: {n} / தாமதமானவை: {n} | grammar: "a delay of {n}"; label form as in the rail chips |
| 8 | `app:place.line.tenders` (one, other) | {n} in {place} | {place} பகுதியில் {n} | {n} ({place}) | grammar (main): "Coimbatore மாவட்டம் பகுதியில் 12" |
| 9 | `py:tender.list.awarded_in_fy` | NHAI MIS: projects awarded in the year | … அந்த ஆண்டில் … | … நிதியாண்டில் … | clarity: "in that year", a year never named |
| 10 | `py:tender.sector.non_transport` | Not transport | போக்குவரத்து அல்லாதவை | போக்குவரத்து அல்லாதது | glossary (main): same English as the site key, one word |

**Remaining doubts.** "{state} மாநிலத்தில்" still calls a union territory a state (21 keys, now a few more; one
decision for all). Closed tenders are still "சமீபத்தில் முடிந்தவை" in `tenders.shown_all` and `tenders.with_closed`
(rule 10 tension, the tender noun is in the sentence). The "{n} தாமதம்" chips in six keys read to the blind reader as
"a delay of {n}"; change all six together or none. Labels remain the longest of the six languages.

## Gujarati (gu)

- **Translated:** 357 items. Reviewed plural text changed in 3 keys: `hub.sum_tenders` and `hub.tenders_line` (a
  live tender is ચાલુ, never ખુલ્લાં, the open-road word: the last two strings that broke the glossary rule) and
  `place.line.tenders`.
- **Back-translated blind:** 335 texts (incl. 42 privacy / consent), 46 flagged; 0 meaning errors, 6 other fixes.
- **Fallback:** the three planned keys, `privacy.`, `consent.` removed.

| # | Key | English | Before | After | Why |
|---|---|---|---|---|---|
| 1 | `app:privacy.not_items.1` (privacy) | No advertising, no ad trackers, and no selling or sharing of data. | … અને ડેટા વેચવાનો કે બીજાને આપવાનો નહીં. | … અને અમે ડેટા વેચતા નથી કે બીજાને આપતા નથી. | grammar: an elliptical form that half-reads "not going to sell" |
| 2 | `app:consent.now_granted` (consent) | … Tap Reject to stop and remove the cookies. | … બંધ કરવા અને કૂકીઝ હટાવવા … | … મુલાકાતોની ગણતરી બંધ કરવા અને કૂકીઝ હટાવવા … | clarity: "stop" had no object (close the banner?) |
| 3 | `app:place.line.tenders` (one, other) | {n} in {place} | {place} માં {n} | {n} ({place}) | grammar (main): "Pune જિલ્લો માં 3" |
| 4 | `app:i18n.not_here` | … opens the nearest {name} page | {name} નું સૌથી નજીકનું પેજ ખૂલશે | {name} માં હોય એવું સૌથી નજીકનું પેજ ખૂલશે | clarity: "the nearest page of Hindi" |
| 5 | `py:geo.note.osm_structure_place` | … matched on its place name | … તેના સ્થળના નામ પરથી મેળવેલું | … તેના સ્થળના નામ પરથી મેળ બેસાડ્યો છે | clarity: "obtained", not "matched" |

**Remaining doubts.** `duration.obl.m` one is the oblique "1 મહિના", right before પછી / થી / કરતાં but colloquial in
the four "{duration} મોડું" frames (only when the delay is exactly one month). `place.line.on_hold` one is masculine
`અટકેલો` for a metro line (feminine), following the reviewed masculine plural; part of the open "On hold" question.
"Administrative approval" and "sanction" are both `વહીવટી મંજૂરી`. `બાંધકામ` for "structure" in two geo notes can also
mean construction work. The spelling સ્ત્રોત / સ્રોત is still open.

## Publish recommendation

**Go, as a labelled beta, for all six languages**, with `fallback.json` empty. No known meaning error remains in the
new strings, the planned-event sentences and the privacy and consent text are checked, and no translated page shows a
raw key or English from a missing string. Before or soon after launch, outside the translation files: fix
`og-images.mjs` (row 1, it already affects English), key the source labels and the withheld-name text (rows 3-4), and
re-render the page chrome on long-tail pages (row 5). Confidence is unchanged from November: highest for Hindi,
Marathi and Gujarati, then Bengali; Telugu and Tamil still want a native skim first. No native speaker has read any of
this: every pass was done by AI models of the same family.

## Files

- Changed: `app/src/i18n/{hi,bn,mr,te,ta,gu}.json`, `src/infra_tracker/strings/{hi,bn,mr,te,ta,gu}.json` (in `en.json`
  key order; `_meta.translated_from` = the current English sha256), `app/src/i18n/fallback.json`,
  `scripts/i18n/app.en.json` and `py.en.json` (copies of the current English), `scripts/i18n/check_all.py`,
  `docs/i18n/glossary.md` (rules 11-12, new rows), `docs/i18n/site.md`, `docs/i18n/notes.md`, the two pending-key lists.
- Added: this file; `scripts/i18n/review-2026-11b-changes.json` (2,267 changed strings: language, file, key, English,
  before, after, kind, source, severity, reason); `scripts/i18n/scan_built.py` (the render scan);
  `scripts/i18n/render_longtail.mjs` (renders long-tail pages in a language with a local server and headless
  Chromium; needs `PLAYWRIGHT_CORE`); `scripts/i18n/scan-2026-11b/` (scan reports before and after, the long-tail page
  sample).
- Not touched: both `en.json`, all code, `app/out`. `app/out-i18n` holds the test export (rebuilt; not deployed).
