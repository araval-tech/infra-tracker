// News articles (build time only): the approved articles that scripts/prepare-news.mjs copied into .data/.
import {existsSync, readFileSync} from 'node:fs';
import {join} from 'node:path';
import type {NewsRow, NewsArticle} from './news-types';

export type {NewsRow, NewsArticle, NewsSection} from './news-types';
export {SECTOR_WORD} from './news-types';

const DIR = join(process.cwd(), '.data');

type NewsIndex = {count: number; rows: NewsRow[]; by_project: Record<string, string[]>; by_builder?: Record<string, string[]>; preview_drafts?: boolean};

let cache: NewsIndex | null = null;
export function getNews(): NewsIndex {
  if (!cache) {
    const f = join(DIR, 'news.json');
    cache = existsSync(f) ? (JSON.parse(readFileSync(f, 'utf8')) as NewsIndex) : {count: 0, rows: [], by_project: {}};
  }
  return cache;
}
export function getNewsArticle(slug: string): NewsArticle | null {
  const f = join(DIR, 'news', slug + '.json');
  return existsSync(f) ? (JSON.parse(readFileSync(f, 'utf8')) as NewsArticle) : null;
}
/** The approved articles about one project (a highway package, corridor, metro line or rail project). */
export function newsFor(...ids: (string | null | undefined)[]): NewsRow[] {
  const n = getNews();
  const slugs = new Set(ids.flatMap((id) => (id ? n.by_project[id] ?? [] : [])));
  return n.rows.filter((r) => slugs.has(r.slug));
}
/** The approved articles that name one builder (contract news 2.1, index.by_builder). */
export function newsForBuilder(slug: string): NewsRow[] {
  const n = getNews();
  const slugs = new Set(n.by_builder?.[slug] ?? []);
  return n.rows.filter((r) => slugs.has(r.slug));
}
