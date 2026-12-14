// Build-time data access for server components (static export: runs during `next build` only).
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {existsSync} from 'node:fs';
import type {ProjectView, Summary} from './model';
import type {TitleParts} from './titles';
import type {CorridorView, MetroLine, MetroRow, MetroCity, MetroSummary, RailView, RailRow, RailSummary, TenderSummary, TenderRow, CorridorRow, Pages, Msg} from './model-extra';

const DIR = join(process.cwd(), '.data');
const cache = new Map<string, unknown>();
function read<X>(name: string): X {
  if (!cache.has(name)) cache.set(name, JSON.parse(readFileSync(join(DIR, name), 'utf8')));
  return cache.get(name) as X;
}

export const getSummary = () => read<Summary>('summary.json');
export const getPageIds = () => read<string[]>('ids.json');
export const getMeta = () => read<{preview: boolean; data_mode: string; as_of: string; pages: number}>('meta.json');
export function getProject(id: string): ProjectView {
  return JSON.parse(readFileSync(join(DIR, 'projects', id + '.json'), 'utf8')) as ProjectView;
}

const readOpt = <X>(name: string, fallback: X): X => (existsSync(join(DIR, name)) ? read<X>(name) : fallback);
export const getPages = () => readOpt<Pages>('pages.json', {p: [], c: [], m: [], mc: [], r: [], t: []});
let pageSets: Record<keyof Pages, Set<string>> | null = null;
/** Whether a page of this kind exists in this build (a preview builds only some). */
export function hasPage(kind: keyof Pages, id: string): boolean {
  if (!pageSets) {
    const p = getPages();
    pageSets = {p: new Set(p.p), c: new Set(p.c), m: new Set(p.m), mc: new Set(p.mc), r: new Set(p.r), t: new Set(p.t)};
  }
  return pageSets[kind].has(id);
}
export const getCorridor = (slug: string) => JSON.parse(readFileSync(join(DIR, 'corridors', slug + '.json'), 'utf8')) as CorridorView;
export const getCorridorRows = () => readOpt<CorridorRow[]>('corridors.json', []);
export const getMetroLine = (id: string) => JSON.parse(readFileSync(join(DIR, 'metro', id + '.json'), 'utf8')) as MetroLine;
export const getMetro = () => readOpt<{summary: MetroSummary; cities: MetroCity[]; lines: MetroRow[]} | null>('metro.json', null);
export const getRailProject = (id: string) => JSON.parse(readFileSync(join(DIR, 'rail', id + '.json'), 'utf8')) as RailView;
export const getRail = () => readOpt<{summary: RailSummary; rows: RailRow[]} | null>('rail.json', null);
export type ChangeRow = {key: string; date: string; type: 'status' | 'schedule' | 'cost' | 'progress' | 'event' | 'tender'; kind: string; name: string; /** the name's structure, when the export gives one */ name_msg?: Msg; /** the entry's sentence ("changes.*"), rendered with t.msg */ msg: Msg; href: string | null; url: string; host: string; tier: string; /** state slugs ("madhya-pradesh") */ st?: string[]};
/** "What changed recently": the change feed's headline entries, newest first (scripts/prepare-data.mjs) */
export const getChanges = () => readOpt<{as_of: string; since: string | null; window_days: number | null; total: number; home: string[]; rows: ChangeRow[]; /** contract 2.18: reported by a news outlet, not yet confirmed officially; shown only in their own list on /changes/ */ reported?: ChangeRow[]}>('changes.json', {as_of: '', since: null, window_days: null, total: 0, home: [], rows: [], reported: []});
export const getTenders = () => readOpt<TenderSummary | null>('tenders.json', null);
/** Parliament's count of national highway works under construction, all agencies (contract 2.35, index.official) */
export type OfficialUc = {total: {n: number; km: number}; by_state: Record<string, {n: number; km: number}>; source: {title: string; url: string; date: string; label: string}};
export const getOfficialUc = () => readOpt<OfficialUc | null>('official.json', null);
export const getMetroCity = (slug: string) => JSON.parse(readFileSync(join(DIR, 'metro-city', slug + '.json'), 'utf8')) as MetroCity & {lines: (MetroLine & {page: boolean})[]};

// ---- search-engine build files (scripts/prepare-seo.mjs; docs/seo.md) ----
export type BrowseRow = {id: string; t: string; nh: string[]; st: string[]; s: string; km: number | null; d: string | null; o: 0 | 1; /** days late, for a project being built past its date */ ld?: number | null; /** the short title's parts (lib/titles.ts) */ tk?: TitleParts; /** not a construction contract: m maintenance, s safety, o other (lib/status.ts isBuilding) */ w?: 'm' | 's' | 'o'; /** a record only a register lists (NHIDCL's register, MoSPI's report): counted, no page of its own */ np?: 1};
/** k: the kind's label, a backend sentence (rendered with t.msg) */
export type BrowseRailRow = {id: string; t: string; st: string[]; s: string; k: Msg | null; km: number | null; late: 0 | 1};
export type Browse = {
  as_of: string;
  nh_min: number;
  rows: BrowseRow[];
  states: {name: string; slug: string; n: number}[];
  /** every NH with a project page, and every NH in MoRTH's lists (contract 2.20): n = project pages (0: none names
   *  it), tn = live tenders that name it, st = the states the lists give (absent for an NH the lists do not hold) */
  nhs: {nh: string; label: string; slug: string; n: number; tn?: number; st?: string[]}[];
  /** every state or union territory any layer names: the state hubs (/state/<slug>/) */
  hubs?: {name: string; slug: string}[];
  no_state: number;
  rail: {rows: BrowseRailRow[]; states: {name: string | null; slug: string; n: number}[]};
};
export const getBrowse = () => readOpt<Browse>('browse.json', {as_of: '', nh_min: 0, rows: [], states: [], nhs: [], no_state: 0, rail: {rows: [], states: []}});
/** MoRTH's NH lists (contract 2.20, scripts/prepare-extra.mjs nhList): one row per NH number, keyed "48", "NE4". */
export type NhSource = {title: string | null; publisher: string | null; url: string | null; as_of: string | null; retrieved: string | null};
export type NhRow = {
  lists: string[];
  /** the 2019 list's description, verbatim */
  route: string | null;
  route_source: string | null;
  /** the sum of the 2019 list's lengths by state */
  km: number | null;
  km_source: string | null;
  /** as the 2019 list gives them (the states of 2019) */
  lengths: {state: string; km: number | null}[];
  /** the states it runs through: the 2024-25 list's when it names the NH, else the 2019 list's */
  states: string[];
  states_source: string | null;
  tenders: TenderRow[];
};
export const getNhList = () => readOpt<{as_of: string; sources: Record<string, NhSource>; rule: string | null; rows: Record<string, NhRow>} | null>('nh.json', null);
export const getSeo = () => readOpt<{as_of: string; lastmod: Record<string, string>; distinct: Record<string, string>}>('seo.json', {as_of: '', lastmod: {}, distinct: {}});
/** The share cards made in each language besides English, by card name (a project or metro line id, "c-<slug>", "home", "rail"; scripts/og-images.mjs). */
export const getOg = () => readOpt<{langs: Record<string, string[]>}>('og.json', {langs: {}});

// ---- state highways and city roads (scripts/prepare-state-roads.mjs) ----
import type {Roads, RoadCard} from './roads';
export const getRoads = () => readOpt<Roads>('roads.json', {as_of: '', total: 0, sh: 0, cr: 0, building: 0, late: 0, done: 0, mapped: 0, rows: [], states: []});
export const getRoad = (id: string) => JSON.parse(readFileSync(join(DIR, 'roads', id + '.json'), 'utf8')) as RoadCard;
