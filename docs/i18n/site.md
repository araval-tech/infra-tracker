# The site in Indian languages: how it works

Written 2026-11-29 with the first multilingual build. The translations themselves, their review and the per-language
publish recommendations are in [notes.md](notes.md), [glossary.md](glossary.md) and
[review-2026-11.md](review-2026-11.md). This page is about the code.

## Switching a language on

A language is in the export only when the build is told so. `NEXT_PUBLIC_LOCALES` is a comma list, default `en`
(English only: the export is then the same as before languages existed, apart from the data contract's new files).
The live build has all seven (since 29-Nov-2026; Hindi alone from 28-Nov): the deploy workflow
(`.github/workflows/deploy.yml`, `docs/deploy.md`) sets

```
SITE_URL=https://kaamchaluhai.in SITE_INDEXABLE=1 NEXT_PUBLIC_LOCALES=en,hi,bn,mr,te,ta,gu NEXT_PUBLIC_GA_ID=G-...
```

`en,hi,bn,mr,te,ta,gu` builds all seven. Unknown codes are ignored; English is always in. A test build that leaves
`app/out` alone: `EXPORT_DIR=out-i18n NEXT_PUBLIC_LOCALES=en,hi npm run build` (`npm run build:i18n` uses `out-i18n`).

## Addresses

- English stays at the root, unchanged: `/c/delhi-mumbai-expressway/`. No redirects, no browser-language detection.
- Another language's copy of a page is at `/<lang>/` + the English path: `/hi/c/delhi-mumbai-expressway/`.
- Which pages a language gets is decided at build time by `app/scripts/prepare-i18n.mjs` (below), written to
  `app/.data/i18n.json`, and read by the routes in `app/src/app/[lang]/`.
- Long-tail pages (highway projects `/p/`, rail projects `/r/`, state and city roads `/s/`: about 5,500) are never
  copied, and neither are the builder pages (`/builders/`, `/builder/<slug>/`: firm names are their content). Their
  header switcher re-renders the page in place, in the browser, from the same data (`IN_PAGE` in
  `app/src/i18n/index.ts`); the address stays English with `?lang=hi` added so a shared link opens in the same
  language; the canonical stays the English page. The document follows the language too: `<html lang>` and `dir`,
  and the title the language's own copy of the page would have (made at build time, `inPageTitles` in
  `app/src/lib/seo.ts`); back to English restores both (since 01-Dec-2026).
- Links on a translated page go to that language's copy when it exists, to an in-place page with `?lang=…`, and to
  the English page otherwise (`t.href()` in `app/src/i18n/index.ts`; `components/link.tsx` applies it).

## The file budget

Cloudflare Pages takes **20,000 files** per site on the Free plan and **100,000** on paid plans (Pro, Business,
Enterprise; it needs `PAGES_WRANGLER_MAJOR_VERSION=4` set on the project), and **25 MiB** per file
([developers.cloudflare.com/pages/platform/limits/](https://developers.cloudflare.com/pages/platform/limits/),
checked 29-Nov-2026). Workers Static Assets has the same numbers: 20,000 files per version on Workers Free, 100,000
on Workers Paid (Wrangler 4.34.0 or later), 25 MiB per file
([developers.cloudflare.com/workers/platform/limits/#static-assets](https://developers.cloudflare.com/workers/platform/limits/#static-assets)).
The project deploys to Pages on the Free plan; `scripts/seo-audit.mjs` fails a build over **17,500** files to leave
room for growth, and `scripts/deploy-site.sh` refuses one over 20,000. (16,500 until 01-Dec-2026, when the NH pages and
the state & city roads lists got their translated copies, about 4,400 files: 2,500 files under the hard limit are
left for the English export to grow into, and the translated pages give way first when it does.)

`prepare-i18n.mjs` counts the English export (files in `public/`, one HTML file per page, Next's own files), keeps a
margin of 100, and shares what is left under 17,500 (`FILE_GUARD`) between the languages of the build in proportion to their
first-language speakers (`SPEAKERS`, Census 2011: hi 528 M, bn 97, mr 83, te 81, ta 69, gu 55). A language that needs
less than its share takes what it needs and the rest goes back to the others. Each language takes
pages in this order until its share is used:

1. the national pages: home, `/highways/`, `/state/`, `/metro/`, `/rail/`, `/tenders/`, `/changes/`, `/glossary/`,
   `/about/`, `/privacy/`, `/support/`, and the state & city roads hub `/highways/state-roads/`;
2. its own states' hub, highway list, state & city roads list, rail list and tender list (Hindi: Uttar Pradesh, Madhya Pradesh, Rajasthan,
   Bihar, Haryana, Delhi, Uttarakhand, Himachal Pradesh, Jharkhand, Chhattisgarh, Chandigarh; Bengali: West Bengal,
   Tripura; Marathi: Maharashtra, Goa; Telugu: Andhra Pradesh, Telangana; Tamil: Tamil Nadu, Puducherry; Gujarati:
   Gujarat, Dadra and Nagar Haveli and Daman and Diu);
3. every state hub (`/state/<state>/`);
4. its own states' metro cities, then their corridors (most packages first) and metro lines (longest first), three
   corridors to one line;
5. the other states' highway, state & city roads, rail and tender lists, then the other metro cities;
6. corridors and metro lines elsewhere, in the same order;
7. the NH pages (`/highways/nh-…/`, `/highways/ne-…/`): the NHs through its own states first, then the rest; in each,
   the NHs with projects (most first) before the ones from MoRTH's lists alone.

A page whose strings that language shows in English anyway (`src/i18n/fallback.json`, e.g. `privacy.`) is left out
for that language: it would only repeat the English page.

Agency pages (`/agencies/`, `/agency/<slug>/`, since 30-Nov-2026) come right after every state hub: the national and
rail bodies first, then the language's own states' bodies, then the rest. Builder pages (`/builders/`,
`/builder/<slug>/`) have no copy per language; since 01-Dec-2026 their switcher re-renders them in place like the
long-tail pages (before, it sent a reader to the language's home page), from their `firms.*` strings in
`src/i18n/<lang>.json`. Firm, project and agency names stay as the lists write them. The `firms.*` strings were
written in one pass on 30-Nov-2026 and have not had the blind review the other strings had.

NH number pages (`/highways/nh-…/`, `/highways/ne-…/`: 711 since 30-Nov-2026, every NH with a project and every other
NH in MoRTH's lists) and the state & city roads hub and its state lists have translated copies since 01-Dec-2026
(before, their switcher sent a reader to the language's highways hub). A thin NH page (`noindex` in English) is
`noindex` in every language and in no sitemap.

Measured counts are in the table at the end ("Measured, 29-Nov-2026").

**Server builds** (`SITE_HOSTING=server`, `app/scripts/hosting.mjs`; for our own server, [../deploy-server.md](../deploy-server.md),
not live yet): there is no budget. Every language gets every English page in the order above, then the tender detail
page, the builders' hub and pages, and the highway, rail and state/city road projects
(`app/src/app/[lang]/{p,r,s,builder,builders,tenders/t}/`). Nothing is re-rendered in place: the long-tail pages get
the plain body (`src/generated/long-tail.ts`), no page bodies go to the browser, `inPageTitles` is empty, a
language's page list in the browser is `["*"]` (every site page), and the switcher links each language's own copy
(`lib/lang-links.ts`), so "Not in <language> yet" never shows. The server redirects an old `?lang=hi` address of a
long-tail page to `/hi/...`.

## Strings

- Site strings: `app/src/i18n/<lang>.json` (English `en.json`; the six translations are maintained by the translation
  review). Backend sentences: `src/infra_tracker/strings/<lang>.json`, exported as `public/data/strings.<lang>.json`
  (data contract 2.19) and copied to `.data/strings/` by `prepare-i18n.mjs`.
- `t(key, {params})` everywhere; a key a language lacks shows the English for that string only, never the key.
  Plural forms are `{"one": …, "other": …}` chosen by `params.n` with `Intl.PluralRules`, except that 0 is "other"
  in every language (the backend does the same: "one" only for 1).
- `src/i18n/fallback.json` lists keys (or `prefix.` for a whole group) a language shows in English even though its
  file has them: the review's recommendations. Since [review-2026-11b.md](review-2026-11b.md) it is empty: the
  three "planned event" backend sentences left it once the backend filled them from the noun labels
  `enrich.ev_planned.<type>` ("Opening to traffic (planned)") and those were translated, and `privacy.` / `consent.`
  left Hindi, Marathi and Gujarati after a full review. Put a key back to show it in English again.
- Backend sentences arrive as `{key, params, args, count, text}`: `t.msg(field)` prints `text` on English pages and
  rebuilds the sentence from its key elsewhere, formatting dates with the language's month names, durations, lists and
  nested sentences from `args` (contract 2.19). A sentence whose key the language lacks shows its English `text`.
- Formatting: numbers keep Western digits with Indian grouping in every language (`num`); dates keep the site's
  day-month-year form with the language's month names (`date`, `locale.months`); lists use `Intl.ListFormat` (a
  language may set `locale.list` to `unit` for commas only); durations go through one helper per language
  (`duration`, `daySpan`, `movedBy`), with an oblique form (`duration.obl.*`) for languages that inflect a number
  before a postposition.
- A sentence with a link or a styled number in it is one string with a placeholder (`rich()` in
  `components/rich.tsx`); code never splits a sentence around a link or prints part of it outside the string.

## Pages

- `app/src/app/(en)/` holds every English page; `app/src/app/[lang]/**/page.l10n.tsx` are the other languages'
  routes, which render the English page's own code with the language's strings (`src/i18n/route.ts`). The `.l10n.tsx`
  files are routes only when the build has another language (`pageExtensions` in `next.config.ts`): Next's static
  export refuses a dynamic route with no pages.
- A page module uses `pageT` (`src/i18n/page.ts`), which looks up the language of the page being rendered, so its
  helpers work in every language. The page sets its language first thing: `pageLocale(lang)`.
- The root layout writes `<html lang="en-IN">`; `scripts/postbuild.mjs` writes each translated file's own
  (`lang="hi-IN"`, …) into the export. The `[lang]` layout also sets it while a page loads (for `next dev`).
- Client components get their language's strings from the `LocaleProvider`, which loads them as one chunk on that
  language's pages only (`src/generated/i18n-loaders.ts`, written by `prepare-i18n.mjs`); English pages load nothing
  new.
- In-place pages: `src/views/{project,rail,road,builder,builders}-body.tsx` are the page bodies, shared by the server
  render and the in-place re-render (`components/lang/long-tail.tsx`). They read no build files: the page puts
  everything they need into a model, which is also in the page's HTML for the browser (about a quarter more HTML on
  the long-tail pages; nothing on English-only builds), with the page's title in each other language (`titles`).
  The builder pages' data helpers that need no files are in `src/lib/firms-data.ts` for that reason.

## Every page in another language shows

- no machine-translation notice: removed on the owner's request (06-Dec-2026); the official English name shows under each translated name instead
- a Tell-us report records the language: a translated page's address (`/hi/…`), or `?lang=hi` added to `page_url`
  for a page shown in another language in place (`app/TELLUS.md`);
- the switcher, with each language's name in its own script (in the system font, so an English page downloads no
  Indic font for it).

## Tender titles (05-Dec-2026, contract 2.34)

Tender titles are data, not strings: each one is rewritten once per language by the backend
(`src/infra_tracker/tender_titles.py`, `title_plain` in the tender files; docs/architecture.md "Readable tender
titles"). Hindi pages show the Hindi title, in Devanagari with the place names in Devanagari too (an exception to
glossary rule 1, which is about the site's own sentences: a Hindi tender title reads as one Hindi sentence); when the
check refused the Hindi one they show the English one. Bengali, Marathi, Telugu, Tamil and Gujarati pages show the
English title: titles in those languages are made and checked by the backend (contract 2.36, `name_i18n.py`) but not
exported yet, because an independent check found too many of them wrong ([data.md](data.md)); the pages show any
`title_plain[<lang>]` the export carries (`components/tenders/title.ts`), so turning them on needs no change here.
Titles written in Hindi show the rule-based English cleanup on English pages (no English rewrite of them is shown). The official title stays on the details panel, under
the title on rows without one, and in the row's tooltip (`tenders.official_tip`, `tenders.detail.official_title`).
The tender searches read the official, English and Hindi titles: Devanagari queries match the Hindi titles (Hindi
pages load them from `d/tsearch-hi.json`).

## Search engines

- `<html lang>` per language, a self-referencing canonical, hreflang alternates on every page that exists in more than
  one language (on both sides, with `x-default` = English), titles and descriptions from the language's strings
  (a title is never the bare English name), JSON-LD `inLanguage`, and one sitemap per language
  (`sitemaps/<lang>.xml`, `scripts/sitemap.mjs`).
- **Share images in the page's language** where there is one (below, "Share images"). Page titles, descriptions and
  the sitemaps' pages use the names in the page's language (contract 2.36).

## Fonts

Self-hosted Noto Sans Devanagari (Hindi, Marathi), Bengali, Gujarati (one variable file each) and Telugu, Tamil (400,
600, 700), OFL, from `@fontsource`; declared in `src/app/indic.css` with each script's `unicode-range`, loaded only
where that script is on the page. `indic.css` also drops letter-spacing and capitals, raises line-height and small
sizes, and lets long words wrap (Tamil) for those languages only.

## Share images (06-Dec-2026)

The card a link shows on WhatsApp and elsewhere (Open Graph, `scripts/og-images.mjs`, `og/<name>.png`) has a copy in
each other language of the build, `og/<name>.<lang>.png`, for a page that language has whose name has its checked
translation (contract 2.36): the project, corridor and metro-line cards, and the shared cards (home, older records,
rail, state & city roads) where the language's own strings have their words. Any other page keeps the English card.
`.data/og.json` lists the cards each language has; `pageMeta` (`src/lib/seo.ts`, `ogImage`) points `og:image` and
`twitter:image` at the page's own, and the page's Share box previews it and shares the page's own address (`t.href`),
so a link shared from a Hindi page opens the Hindi page with the Hindi card.

- **Words**: what the page says: the translated name (a package as "<corridor> · पैकेज 2"), the status chip, the
  late line, cost and progress, the states and the stretch (only when translated). The brand, NH numbers and source
  names (NHAI Data Lake, PIB, Lok Sabha) stay in Latin letters, as on the pages; digits are Western with Indian
  grouping, as on the pages. `scripts/og-lang.mjs` makes the words the way `src/i18n/index.ts` does (Node cannot load
  that file): strings with English for a missing or `fallback.json` key, plurals, `t.named`, `t.place`, backend
  sentences by key.
- **Type**: the script's Noto Sans after Barlow, as in `indic.css`, in the static 400 / 600 / 700 of the same
  fontsource subsets (satori draws a variable font at its default weight only); no negative letter-spacing or capitals,
  taller lines. Each card's text column is measured (satori lays it out with no height) and set smaller in steps, down
  to 72%, when a long translation would not fit; a card that still does not fit is not made and its pages keep the
  English card.
- **Shaping**: satori 0.63 shapes text with HarfBuzz, so conjuncts, reordered vowel signs and reph come out as in a
  browser, but it puts a mark that HarfBuzz moves up or down on the wrong side (`cursorY + dy`; SVG's y runs down).
  Bengali হৃ, স্ত্র and দিল্লি came out broken. `loadSatori` runs a copy with the sign fixed (`.cache/og-satori/`) and stops
  the build when satori's code no longer has that line: after a satori upgrade, compare a Bengali card with the browser
  before adjusting it. With the fix, words in all five scripts match Chrome glyph for glyph (06-Dec-2026).
- **Cost**: see "Share cards" in `docs/deploy.md`.

## Search

Since 06-Dec-2026 (contract 2.36) a translated page's searches also find names written in its language: the site
search adds each place's and project's name in that language to its keys (`d/names-<lang>.json`, loaded with the
index on that language's pages only, `lib/names-client.ts`), the rail, metro and state-road lists search the names
they show, and the tender searches read the titles in the page's language (`d/tsearch-<lang>.json`). English names
still work everywhere. Only when a build has no names for the language do the search boxes still say "search in
English letters for now" (`i18n.search_latin`).

## Names of data (06-Dec-2026, contract 2.36)

Places, project / line / corridor names and the works of metro contract awards have a checked translation per
language in the export (`i18n/names.<lang>.json`; how they are made and checked: [data.md](data.md)). The pages print
them through `t.named(name)` (a project's, line's or corridor's name) and `t.place(name)` (a place: states from the
reviewed `state_name` strings first, then the export's places); params of `t()` and of backend sentences that are such
names are translated the same way. Lookups take the text the page would print: " - " and " – " are one spelling, and a
name the build cut to 140 characters ("…") is found by its start. A name with no checked translation stays English.

- **The official English name stays visible** wherever a translated name is shown: under the page title
  (`PageHead official`), on its own small line under a list row's name (`BName`, `.b-official`), under a metro award's
  work; `t.official(name)` returns it (null on English pages and for untranslated names). It carries `lang="en"`, as do
  quotes from sources (`quoteLang`), publishers' own names, builders' and offices' names: they stay as written.
- **Where the browser gets them.** The server registers every name (`src/i18n/server.ts` from `.data/names/<lang>.json`,
  written by `scripts/prepare-i18n.mjs`). The browser's chunk of a language holds its places except cities and towns;
  a page hands its client components the project names they show (`<WithNames names={namesIn(t.locale, data)}>`,
  `components/lang/names.tsx`); the lists and the search that load their rows in the browser load
  `d/names-<lang>.json` with them. The map's labels read `d/places-<lang>.json` (every city and town).
- **Tender titles** show `title_plain[<lang>]` when the export has one, else the English readable title, else the
  official one (see below).

## Visitor statistics

The address sent to Google keeps the language path (`/hi/c/x/`); it drops the query and fragment as always, so a
long-tail page shown in another language in place counts as its English address.

## Tests

- `npm run seo:audit` (any export): per-language `lang`, canonical, hreflang reciprocity and x-default, no raw string
  keys on any page, the answer line, summary and lead of a translated page in its language, a heading that is in the
  language or the English page's name, one sitemap per language, the file budget.
- `scripts/ui-audit.mjs` group `i18n` (runs when the export has a language): the switcher keeps the page both ways;
  Hindi home, corridor, metro line and state hub: `lang`, Devanagari font loaded, the notice, no raw keys, no
  sideways scroll at 390 px, no hydration or console errors; a Hindi NH page and the Tamil state & city roads hub; a
  project page and a builder page switched to Hindi in place, with `<html lang>` and the title in Hindi (and the
  project's Tell-us report says `?lang=hi`), and back, both restored; `page_view` from `/hi/` keeps the path; Tamil corridor tiles do not
  overflow at 390 px. `I18N_SHOTS=<dir>` saves the review screenshots.

## Measured, 29-Nov-2026

Export file counts (everything Cloudflare receives; `npm run seo:audit` prints the same number):

| Build (`NEXT_PUBLIC_LOCALES`) | Files | Pages per language | Translated pages |
|---|---|---|---|
| `en` (the daily default) | 14,984 (before this work: 14,975; +6 `data/strings.<lang>.json`, +3 Next chunks) | | 0 |
| `en,hi` | 15,647 | hi 596 (every candidate) | 596 |
| `en,hi,bn,mr,te,ta,gu`, equal shares | 16,373 | 217 each | 1,302 |
| `en,hi,bn,mr,te,ta,gu`, shares by readers | 16,378 | hi 597, bn 179, mr 153, te 149, ta 126, gu 101 | 1,305 |
| `en,hi,bn,mr,te,ta,gu`, per-project files in R2 (live from 30-Nov-2026, [../r2.md](../r2.md)) | 11,064 on Pages + 7,595 in R2 | 597 each (every candidate) | 3,582 |
| the same, with the agency pages (30-Nov-2026) | 11,869 on Pages + 7,595 in R2 | 636 each (every candidate) | 3,816 |
| the same, with the NH pages and the state & city roads hub and lists (01-Dec-2026; 11,915 on Pages before, same data) | 16,359 on Pages + 29,434 in R2 (R2 unchanged) | 1,372 each (every candidate) | 8,232 |

With all six, a language's 217 pages are: the national pages (10, with `/privacy/`; Hindi, Marathi and Gujarati had
9 until review 2026-11b); every state hub (35); then

| | highway lists | rail lists | tender lists | metro cities | corridors | metro lines |
|---|---|---|---|---|---|---|
| hi | 10 | 11 | 11 | 12 | 96 | 32 |
| bn | 33 | 33 | 36 | 25 | 32 | 13 |
| mr | 33 | 32 | 35 | 5 | 39 | 28 |
| te | 33 | 33 | 36 | 25 | 39 | 6 |
| ta | 33 | 33 | 36 | 25 | 38 | 7 |
| gu | 33 | 33 | 36 | 25 | 31 | 14 |

What a multilingual build adds besides pages: about 56 files once (Next's chunks for the language routes, the
in-place page bodies, the switcher) and about 4 per language (its strings and page list, its sitemap); the fonts are
9 files in all. Sizes: Noto Sans Devanagari 121 KB (one variable file, Hindi and Marathi), Bengali 108 KB, Gujarati
112 KB, Telugu 113 KB and Tamil 45 KB (three weights each); a page downloads only its own script's.
Long-tail pages carry their data for the in-place re-render in a multilingual build: projects 102 -> 127 KB of HTML
(15 -> 19 KB gzipped), rail projects 88 -> 111 KB, state and city roads 78 -> 104 KB; corridor and metro line pages
grow 7-8% (switcher, alternates, keyed sentences). An English-only build carries none of it.

## State names (29-Nov-2026)

State and union-territory names are shown in the page's script: `state_name.<slug>` in each `src/i18n/<lang>.json`
(English: the names as the data writes them). `t()` and `t.msg()` replace a param whose value is exactly a state's
English name (or a ", "-list of them) with the language's name; `t.place(name)` does the same for a name a component
prints directly (breadcrumbs, state chips and lists, filter options). Districts, cities, projects and corridors keep
their Latin names (glossary rule 1). The UI audit's `i18n` group checks the heading, breadcrumb and title of
`/hi/state/uttar-pradesh/` and `/gu/state/gujarat/`.

