// The agency and builder pages' data (contract 2.21; scripts/prepare-firms.mjs writes .data/agencies.json and
// .data/builders.json). Build-time only; the types and the rules that need no files are in ./firms-data (client-safe).
import {existsSync, readFileSync} from 'node:fs';
import {join} from 'node:path';
import type {Agency, Agencies, Builders} from './firms-data';

export * from './firms-data';

const DIR = join(process.cwd(), '.data');
const cache = new Map<string, unknown>();
function readOpt<X>(name: string, fallback: X): X {
  if (!cache.has(name)) cache.set(name, existsSync(join(DIR, name)) ? JSON.parse(readFileSync(join(DIR, name), 'utf8')) : fallback);
  return cache.get(name) as X;
}

export const getAgencies = () => readOpt<Agencies>('agencies.json', {as_of: '', older: {}, rows: []});
export const getAgency = (slug: string) => getAgencies().rows.find((a) => a.slug === slug) ?? null;
/** the agency page of a record's agency key ("NHAI", a metro corp "DMRC"), when there is one */
export function agencyOf(kind: Agency['kind'][], key: string | null | undefined): Agency | null {
  if (!key) return null;
  return getAgencies().rows.find((a) => kind.includes(a.kind) && a.match.includes(key)) ?? null;
}

export const getBuilders = () =>
  readOpt<Builders>('builders.json', {as_of: '', settings: {min_contracts: 3, builder_lateness: false, person_named_registered: false}, totals: {contracts: 0, builders: 0, all_contracts: 0}, held_back: {firms: {}, contracts: {}, left_out: {}}, sources: {}, rows: [], by_project: {}, names: {}});
export const getBuilder = (slug: string) => getBuilders().rows.find((b) => b.slug === slug) ?? null;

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
