import type {NextConfig} from 'next';
import {existsSync, readFileSync} from 'node:fs';
import {join} from 'node:path';

// Static export only: no server runtime. BASE_PATH lets the same build be served from a sub-path
// (e.g. a preview host); SITE_URL is the public origin used for absolute Open Graph image URLs.
const basePath = (process.env.BASE_PATH ?? '').replace(/\/$/, '');

// EXPORT_DIR (preview builds: out-preview) makes `next build` export there instead of out/, so a preview build never
// touches the full export a server may be serving.
const exportDir = process.env.EXPORT_DIR;

// NEXT_PUBLIC_LOCALES ("en,hi,…", default "en"): the languages this build contains (src/i18n/locales.ts). The pages of
// the other languages live in app/[lang]/ as `*.l10n.tsx` files, which are routes only when there is another language:
// an English-only build does not see them at all (`output: export` refuses a dynamic route with no pages).
const locales = (process.env.NEXT_PUBLIC_LOCALES ?? 'en').trim() || 'en';
const multi = locales.split(',').some((l) => l.trim() && l.trim() !== 'en');

// News in the section bar only while there are approved articles: the count scripts/prepare-news.mjs wrote (it runs
// before `next build` and `next dev`), as a flag the bar can read in the browser too
const newsFile = join(process.cwd(), '.data', 'news.json');
const newsCount = existsSync(newsFile) ? Number(JSON.parse(readFileSync(newsFile, 'utf8')).count ?? 0) : 0;

// The detail basemap (OpenStreetMap roads, railways, water and towns: `tracker basemap build`, in the data bundle as
// data/geo/detail.pmtiles): its sha256 (first 12) when the data has it, so the map asks for it only then, and a new
// file is a new address for the caches; '' without it (the map is drawn as before)
const detailInfo = join(process.cwd(), 'public', 'data', 'geo', 'detail.json');
const detailFile = join(process.cwd(), 'public', 'data', 'geo', 'detail.pmtiles');
let detailVersion = '';
try {
  if (existsSync(detailInfo) && existsSync(detailFile)) detailVersion = String(JSON.parse(readFileSync(detailInfo, 'utf8')).sha256 ?? '').slice(0, 12);
} catch {}

const config: NextConfig = {
  output: 'export',
  ...(exportDir ? {distDir: exportDir} : {}),
  trailingSlash: true,
  basePath: basePath || undefined,
  images: {unoptimized: true},
  poweredByHeader: false,
  reactStrictMode: true,
  pageExtensions: ['tsx', 'ts', 'jsx', 'js', ...(multi ? ['l10n.tsx'] : [])],
  env: {
    NEXT_PUBLIC_BASE_PATH: basePath,
    // a preview build (npm run build:preview exports to out-preview) leaves most pages out and says so
    NEXT_PUBLIC_PREVIEW: exportDir === 'out-preview' ? '1' : '',
    NEXT_PUBLIC_SITE_URL: process.env.SITE_URL ?? 'http://localhost:4173',
    NEXT_PUBLIC_LOCALES: locales,
    NEXT_PUBLIC_NEWS_ON: newsCount > 0 ? '1' : '',
    NEXT_PUBLIC_DETAIL_MAP: /^[0-9a-f]{12}$/.test(detailVersion) ? detailVersion : '',
  },
};

export default config;
