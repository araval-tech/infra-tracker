// Before `next build`: the approved news articles (backend `tracker news export`, contract "news 2.4", in
// public/data/news/) into .data/ for the pages, the share images and the RSS feed.
//
//   .data/news.json            the index (rows newest first, by_project: project id -> article slugs)
//   .data/news/<slug>.json     one article
//   public/news/img/<id>.png   the article's share card (2.3: its traced map beside its facts), else its first
//                              picture, as a 1200 px PNG (Open Graph); the pages show the pictures themselves
//   public/news/rss.xml        RSS 2.0 of the newest 50 articles (SITE_URL)
// No export (or no approved article yet): an empty index and no public/news/ at all (no feed, no images); the pages
// then build only placeholders, and scripts/postbuild.mjs removes /news/ from the export, so the live site has no
// News section until the owner approves an article (`tracker news approve`). Project pages show "In the news" only
// for a project with an approved article.
import {existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync} from 'node:fs';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';
import sharp from 'sharp';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const SRC = join(ROOT, 'public', 'data', 'news');
const DATA = join(ROOT, '.data');
const PUB = join(ROOT, 'public', 'news');
const SITE = (process.env.SITE_URL ?? 'https://kaamchaluhai.in').replace(/\/$/, '');

const empty = {note: 'news 2.4', count: 0, rows: [], by_project: {}, by_builder: {}};
const index = existsSync(join(SRC, 'index.json')) ? JSON.parse(readFileSync(join(SRC, 'index.json'), 'utf8')) : empty;
mkdirSync(DATA, {recursive: true});
rmSync(join(DATA, 'news'), {recursive: true, force: true});
mkdirSync(join(DATA, 'news'), {recursive: true});
rmSync(PUB, {recursive: true, force: true});
writeFileSync(join(DATA, 'news.json'), JSON.stringify(index));
if (!index.rows.length) {
  console.log('prepare-news: no approved article: no /news/ pages, no feed');
  process.exit(0);
}
mkdirSync(join(PUB, 'img'), {recursive: true});

let images = 0;
for (const r of index.rows) {
  const f = join(SRC, 's', r.slug + '.json');
  if (!existsSync(f)) continue;
  const a = JSON.parse(readFileSync(f, 'utf8'));
  writeFileSync(join(DATA, 'news', r.slug + '.json'), JSON.stringify(a));
  const first = a.share ?? (a.pictures ?? [])[0];
  if (first) {
    const svg = join(ROOT, 'public', first.src);
    if (existsSync(svg)) {
      await sharp(readFileSync(svg), {density: 96}).resize({width: 1200}).png({compressionLevel: 9}).toFile(join(PUB, 'img', a.id + '.png'));
      images++;
    }
  }
}

const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const rfc822 = (d) => new Date((d ?? '').length === 10 ? d + 'T06:30:00+05:30' : Date.now()).toUTCString();
const items = index.rows.slice(0, 50).map((r) =>
  [
    '<item>',
    `<title>${esc(r.headline)}</title>`,
    `<link>${SITE}/news/${r.slug}/</link>`,
    `<guid isPermaLink="false">kch-news-${esc(r.id)}</guid>`,
    `<pubDate>${rfc822(r.published)}</pubDate>`,
    `<category>${esc(r.type_label)}</category>`,
    `<description>${esc(r.dek)}</description>`,
    '</item>',
  ].join(''),
);
const rss = `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>
<title>Kaam Chalu Hai: News</title><link>${SITE}/news/</link>
<atom:link href="${SITE}/news/rss.xml" rel="self" type="application/rss+xml"/>
<description>News about India's highway, metro and rail projects, from official records and our own analysis.</description>
<language>en-IN</language>
${items.join('\n')}
</channel></rss>
`;
writeFileSync(join(PUB, 'rss.xml'), rss);
console.log(`prepare-news: ${index.rows.length} article(s)${index.preview_drafts ? ' (LOCAL PREVIEW of drafts)' : ''}, ${images} share image(s), rss.xml`);
