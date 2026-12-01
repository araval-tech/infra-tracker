// The agency and builder pages' data (contract 2.21; scripts/prepare-firms.mjs writes .data/agencies.json and
// .data/builders.json). Build-time only. Words come from en.json `firms.*`; every figure keeps its source and date.
import {existsSync, readFileSync} from 'node:fs';
import {join} from 'node:path';
import type {T} from '@/i18n';
import {date} from '@/i18n';
import type {Src} from './model-extra';
import type {TitleParts} from './titles';

const DIR = join(process.cwd(), '.data');
const cache = new Map<string, unknown>();
function readOpt<X>(name: string, fallback: X): X {
  if (!cache.has(name)) cache.set(name, existsSync(join(DIR, name)) ? JSON.parse(readFileSync(join(DIR, name), 'utf8')) : fallback);
  return cache.get(name) as X;
}

export type Bucket = 'building' | 'not_started' | 'open' | 'done' | 'cancelled' | 'planned' | 'unknown' | 'awarded' | 'other_work';
/** the order buckets are shown in */
export const BUCKETS: Bucket[] = ['building', 'not_started', 'open', 'done', 'cancelled', 'awarded', 'planned', 'unknown', 'other_work'];
export type PageLink = {href: string; t: string | null; tk?: TitleParts | null} | null;
export type AgencySource = {key: string; label: string; url: string | null; as_of: string | null};
export type Agency = {
  slug: string;
  label: string;
  long: string;
  kind: 'road' | 'state' | 'metro' | 'rail';
  state: string | null;
  /** the records' agency keys (config/agencies.toml) */
  match: string[];
  records: number;
  by_status: Partial<Record<Bucket, number>>;
  km: {km: number | null; n: number};
  late: {late: number; of: number; median_days: number | null; over_a_year: number; bins?: Record<'on_time' | 'lt_6m' | 'm6_12' | 'y1_2' | 'y2_5' | 'gt_5y', number>; /** 'views': counted from the highway views like the home page (scripts/prepare-firms.mjs) */ basis?: string};
  cost: {cr: number | null; n: number; of: number};
  states: {name: string; n: number}[];
  terminated: {id: string; page: string; name: string | null; link: PageLink}[];
  late_list: {id: string; page: string; name: string | null; days: number; link: PageLink}[];
  lines: {id: string; name: string; status: string; bucket: Bucket; city: string | null; late: number | null; km: number | null; link: PageLink}[];
  tenders: {seen: number; live: number; extended: number; est_cr: number | null; est_n: number; by_state: {name: string; n: number}[]; as_of: string | null} | null;
  sources: AgencySource[];
  contracts: {with_page?: number; held?: number; orders?: number; years?: Record<string, {n: number; cr: number | null; n_cr: number}>} | null;
  builders: {slug: string; name: string; n: number}[];
  nhai_lists?: {
    awarded_not_started?: {n: number; km: number | null; cr: number | null; url: string; as_of: string; median_days_since_award: number | null; over_a_year: number};
    under_implementation?: {n: number; url: string; as_of: string; median_award_to_start_days: number | null; award_to_start_n: number};
    balance_for_award?: {n: number; km: number | null; url: string; as_of: string};
  };
  register?: {n: number; building: number; building_with_dates: number; likely_late: number; median_slip_days: number | null; url: string; as_of: string};
};
export type Agencies = {as_of: string; older: {morth?: {records: number; from: string; to: string} | null}; rows: Agency[]};
export const getAgencies = () => readOpt<Agencies>('agencies.json', {as_of: '', older: {}, rows: []});
export const getAgency = (slug: string) => getAgencies().rows.find((a) => a.slug === slug) ?? null;
/** the agency page of a record's agency key ("NHAI", a metro corp "DMRC"), when there is one */
export function agencyOf(kind: Agency['kind'][], key: string | null | undefined): Agency | null {
  if (!key) return null;
  return getAgencies().rows.find((a) => kind.includes(a.kind) && a.match.includes(key)) ?? null;
}

export type BuilderItem = {
  agency: string;
  project: string | null;
  id: string | null;
  page: string | null;
  status: Bucket;
  km: number | null;
  cr: number | null;
  mode: string | null;
  work: 'works' | 'small';
  date: string | null;
  states: string[];
  jv: boolean;
  partners: string[];
  partners_other: number;
  src: string;
  url: string | null;
  as_of: string | null;
  late?: number | null;
  link: PageLink;
};
export type Builder = {
  slug: string;
  name: string;
  also_written: string[];
  project_companies: string[];
  contracts: number;
  by_status: Partial<Record<Bucket, number>>;
  km: {km: number | null; n: number};
  value: {cr: number | null; n: number};
  agencies: {key: string; n: number}[];
  states: {name: string; n: number}[];
  jv: number;
  small: number;
  orders: {n: number; cr: number | null; agencies: {key: string; n: number}[]};
  items: BuilderItem[];
  terminated: number[];
  sources: string[];
  late?: {late: number; of: number};
};
export type Builders = {
  as_of: string;
  settings: {min_contracts: number; builder_lateness: boolean; person_named_registered: boolean};
  totals: {contracts: number; builders: number; all_contracts: number; orders?: number};
  held_back: {firms: Record<string, number>; contracts: Record<string, number>; left_out: Record<string, number>};
  sources: Record<string, {label: string; publisher: string | null; url: string | null; as_of: string | null}>;
  rows: Builder[];
  by_project: Record<string, string[]>;
  names: Record<string, string>;
};
export const getBuilders = () =>
  readOpt<Builders>('builders.json', {as_of: '', settings: {min_contracts: 3, builder_lateness: false, person_named_registered: false}, totals: {contracts: 0, builders: 0, all_contracts: 0}, held_back: {firms: {}, contracts: {}, left_out: {}}, sources: {}, rows: [], by_project: {}, names: {}});
export const getBuilder = (slug: string) => getBuilders().rows.find((b) => b.slug === slug) ?? null;

export const agencyHref = (slug?: string) => (slug ? `/agency/${slug}/` : '/agencies/');
export const builderHref = (slug?: string) => (slug ? `/builder/${slug}/` : '/builders/');

/** "4 being built · 2 done": the buckets that are not zero, in order. */
export function bucketParts(t: T, by: Partial<Record<Bucket, number>>, only?: Bucket[]): string[] {
  return BUCKETS.filter((b) => (by[b] ?? 0) > 0 && (!only || only.includes(b))).map((b) => t('firms.b.' + b, {n: by[b]!}));
}

/** The agency's record source(s) as links (the site's own pages for metro / rail / tender sources). */
export function agencySources(t: T, a: Agency): Src[] {
  return a.sources.map((s) => {
    if (s.key === 'metro') return {label: t('firms.src.metro_sources'), url: null, date: s.as_of, kind: 'site'};
    if (s.key === 'rail') return {label: t('firms.src.rail_sources'), url: null, date: s.as_of, kind: 'site'};
    if (s.key === 'tenders') return {label: t('firms.src.tenders'), url: null, date: s.as_of, kind: 'site'};
    if (s.key === 'agency_site') return {label: t('firms.src.agency_site', {agency: a.label}), url: s.url, date: s.as_of, kind: null, title: s.label};
    return {label: t('firms.src.' + s.key), url: s.url, date: s.as_of, kind: null, title: s.label};
  });
}
/** "as of 30-Nov-2026": the latest date of a set of sources. */
export const latestDate = (dates: (string | null | undefined)[]) => dates.filter((d): d is string => !!d).map((d) => d.slice(0, 10)).sort().pop() ?? null;
export const asOfText = (t: T, d: string | null) => (d ? t('frame.note.as_of', {date: date(t, d)}) : '');

/** The builder page for the builder a project page names: one of the builders whose contracts include this project,
 *  whose name starts like the one the page shows ("Dilip Buildcon Ltd" for "M/s Dilip Buildcon Limited, Bhopal"). */
export function builderFor(projectId: string, shown: string | null | undefined): {slug: string; name: string} | null {
  if (!shown) return null;
  const B = getBuilders();
  const slugs = B.by_project[projectId] ?? [];
  const first = (x: string) => x.toLowerCase().replace(/^\s*(?:m\s*\/\s*s\.?|messrs)\s*/i, '').replace(/[^a-z0-9 ]+/g, ' ').trim().split(/\s+/)[0] ?? '';
  const want = first(shown);
  for (const slug of slugs) {
    const b = getBuilder(slug);
    if (b && want && [b.name, ...b.also_written].some((n) => first(n) === want)) return {slug, name: b.name};
  }
  return null;
}

/** A builder's figures for the leaderboard: works being built, done, cancelled, and the published value of the
 *  works being built. */
export function builderStats(b: Builder) {
  const building = b.items.filter((i) => i.status === 'building');
  const cr = building.reduce((s, i) => s + (i.cr ?? 0), 0);
  return {building: b.by_status.building ?? 0, done: b.by_status.done ?? 0, open: b.by_status.open ?? 0, cancelled: b.by_status.cancelled ?? 0, km: b.km.km, crBuilding: cr || null, crN: building.filter((i) => i.cr).length};
}
/** Contracts per year of award (a builder's own list). */
export function perYear(items: {date: string | null; cr: number | null}[]) {
  const out: Record<string, {n: number; cr: number | null; n_cr: number}> = {};
  for (const i of items) {
    const y = (i.date ?? '').slice(0, 4);
    if (!/^\d{4}$/.test(y)) continue;
    const o = (out[y] ??= {n: 0, cr: null, n_cr: 0});
    o.n++;
    if (i.cr) (o.cr = (o.cr ?? 0) + i.cr), o.n_cr++;
  }
  return out;
}

/** The last `n` years of a per-year series (up to the data year): counts and values per year, how many came before,
 *  how many in all, and how many of those in range give a value. */
export function yearSeries(years: Record<string, {n: number; cr: number | null; n_cr: number}>, asOf: string, n = 10) {
  const last = Number((asOf || '').slice(0, 4)) || Math.max(0, ...Object.keys(years).map(Number));
  const first = last - n + 1;
  const keys = Array.from({length: n}, (_, i) => String(first + i));
  return {
    keys,
    first,
    count: (y: string) => years[y]?.n ?? 0,
    value: (y: string) => years[y]?.cr ?? 0,
    before: Object.entries(years).filter(([y]) => Number(y) < first).reduce((s, [, v]) => s + v.n, 0),
    total: Object.values(years).reduce((s, v) => s + v.n, 0),
    withValue: keys.reduce((s, y) => s + (years[y]?.n_cr ?? 0), 0),
    inRange: keys.reduce((s, y) => s + (years[y]?.n ?? 0), 0),
  };
}
