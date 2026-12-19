// The app's own view model, written by scripts/prepare-data.mjs from either the backend export
// (public/data/, see DATA_CONTRACT.md there) or app/fixtures/. Components only ever read these shapes.
import type {StatusKey, ModeKey} from './status';
import type {TitleParts} from './titles';
import type {StorySection, Recon, EventRow, CostLog, TenderRow, Crumb, MetroSummary, RailSummary, Milestones, Msg, Roster} from './model-extra';

export type SourceRef = {
  id: string;
  label: string;
  /** a label the site words (src.long.<kind>, en.json): pages print t(lk, lp); `label` is its English */
  lk?: string;
  lp?: Record<string, string>;
  kind: 'nhai' | 'cppp' | 'pib' | 'sansad' | 'news' | 'derived' | 'other';
  url: string | null;
  as_of: string | null;
  deep_link: boolean;
};

export type Dated = {date: string; precision: 'day' | 'month' | 'datetime' | 'year'; source: string | null};

export type TimelineItem = {
  date: string;
  precision: 'day' | 'month' | 'datetime' | 'year';
  kind: 'actual' | 'reported' | 'planned' | 'now' | 'floor';
  key: string; // i18n key under timeline.*
  params?: Record<string, string | number>;
  title?: string | null; // source wording, shown when no plain key fits
  source: string | null;
  msg?: Msg; // a sourced event's title (corridor timeline), used instead of the key
  note?: string | null; // one more line under the row ("Another source gives 25-May-2022")
  srcs?: {label: string; url: string | null; kind?: string | null; title?: string | null; date?: string | null}[]; // source markers
};

export type StoryItem = {
  date: string | null;
  precision: 'day' | 'month' | 'datetime' | 'year';
  key: string; // i18n key under happened.* / next.*
  params?: Record<string, string | number>;
  title?: Msg | null; // a registry change in the backend's words ("Length changed from 35.65 to 35.66")
  source: string | null;
  kind?: 'actual' | 'reported' | 'planned';
};

export type CostStep = {
  key: string; // i18n key under cost.kind.*
  amount_inr: number | null;
  basis: string | null; // backend basis key
  as_of: string | null;
  is_estimate: boolean;
  source: string | null;
  comparable_to_previous: boolean | null;
  note_key?: string | null;
  parts?: {key: string; amount_inr: number}[];
  agency?: string;
  also_nhai?: boolean;
};

/** `msg`: the backend's sentence (data-quality flags, location notes), shown instead of the site's flags.<key> */
export type Flag = {key: string; params?: Record<string, string | number>; source?: string | null; msg?: Msg | null};

export type Geometry =
  | {type: 'LineString'; coordinates: number[][]}
  | {type: 'MultiLineString'; coordinates: number[][][]}
  | {type: 'Point'; coordinates: number[]};

/** The drawn picture of a highway package, corridor or rail project (contract 2.44, backend route_pictures.py): the
 *  data path of its WebP, its size, and what the line is drawn from (nhai | approximate | osm_rail | straight). */
export type RoutePic = {src: string; w: number; h: number; basis: string};

export type ProjectView = {
  id: string;
  name: string;
  kind: 'highway' | 'metro';
  agency: string;
  upc: string | null;
  nh: string[];
  states: string[];
  districts: string[];
  constituencies: string[];
  length_km: number | null;
  lanes: string | null;
  field: string | null; // Brown Field / Green Field
  scheme: string | null;
  project_type: string | null;
  mode: {raw: string | null; key: ModeKey | null; source: string | null};
  mode_conflict: {raw: string; key: ModeKey | null; source: string | null} | null;
  status: StatusKey;
  status_raw: string | null;
  status_source: string | null;
  /** the status is read from a source other than the record's own registry (NHIDCL's monthly status report) */
  status_from?: {label: string; url: string | null; as_on: string | null; quote: string | null} | null;
  progress: {physical_pct: number | null; financial_pct: number | null; as_of: string | null; source: string | null} | null;
  dates: {
    loa: Dated | null;
    appointed: Dated | null;
    scheduled_completion: Dated | null;
    approved: Dated | null;
  };
  late: {days: number; since: string; as_of: string; source: string | null} | null;
  /** the kind of work (contract 2.22): construction, maintenance, safety, other */
  wc?: string | null;
  /** records on one stretch: this one leads (drawn; `others` listed) or another does (`lead_id`) */
  stretch?: {grp: string | null; lead: boolean; others: {id: string; name: string; work_class: string | null; status: string | null; year: number | null; agency?: string; /** this build has its page */ page?: boolean}[] | null; lead_id: string | null; lead_name: string | null; lead_wc: string | null; /** this build has the lead's page */ lead_page?: boolean} | null;
  ready: {kind: 'scheduled' | 'floor' | 'none' | 'done'; date: string | null; source: string | null; note_key?: string};
  slip: {extensions: number; days: number; worst_kind: string | null; tenders: number} | null;
  cost: {
    headline: CostStep | null;
    trail: CostStep[];
    comparable: boolean | null; // backend bases_comparable for the latest-vs-sanctioned comparison
    overrun_inr: number | null;
    overrun_pct: number | null;
    per_km_inr: number | null;
    compare?: {a_key: string; b_key: string; a: number; b: number; note: string | null};
  };
  timeline: TimelineItem[];
  happened: StoryItem[];
  next: StoryItem[];
  flags: Flag[];
  sources: Record<string, SourceRef>;
  geometry: Geometry | null;
  geometry_basis: 'route' | 'centroid' | 'constituency_centres' | 'endpoints' | 'none';
  bbox: [number, number, number, number] | null;
  /** contract 2.44: the drawn picture of the route, when there is one */
  picture?: RoutePic | null;
  rich: boolean;
  as_of: string;
  details: string | null; // public path of the lazy analyst view JSON
  /** the backend's "Managed by {piu} ({ro})" (key who.unit / who.unit_piu, params piu, ro) */
  unit?: Msg | null;
  contractor?: string | null;
  /** who is building it (company names only; scripts/prepare-data.mjs, builderOf): the remaining work's new builder,
   *  the record's own contractor field, or the contract signed on the record's award date in NHAI's award list */
  builder?: {name: string; was: string | null; basis: 'reawarded' | 'record' | 'award_list'; src: {label: string; url: string | null; kind?: string | null; title?: string | null; date?: string | null}[]} | null;
  alias?: string | null;
  canonical?: string;
  older?: boolean;
  /** a record without a status: the day its own registry last updated it, when it says */
  record_updated?: string | null;
  dq?: boolean;
  // contract 2.6
  story?: StorySection[];
  recon?: Recon[];
  events_log?: EventRow[];
  costs_log?: CostLog | null;
  tenders?: TenderRow[];
  /** "Where it stands" (contract 2.16, road_milestones.py): the road steps; null / absent on exports without it */
  milestones?: Milestones | null;
  crumbs?: Crumb[];
  pkg?: {label: string | null; km: [number | null, number | null]; chain: string; role: string | null; of: number | null} | null;
  /** a line where NHAI publishes none: approximate (dashed), or `traced` where the road runs (2.46, drawn solid) */
  approx?: {geometry: Geometry; note: Msg | null; method: string | null; bbox: [number, number, number, number] | null; traced?: boolean} | null;
  /** contract 2.30: the NH number comes from MoSPI's Flash Report, not the agency's record (the note and its source id) */
  nh_note?: {msg: Msg; source: string} | null;
  area?: {state: string | null; district: string | null; districts: string[]};
  // what the page leads with (scripts/prepare-data.mjs, deriveLead) and the human title
  lead?: Lead | null;
  title?: string;
  /** the short title's parts ("Delhi–Vadodara Expressway" · package 31): pages print it with titleOf (lib/titles.ts) */
  title_k?: TitleParts | null;
  subtitle?: string | null;
  official?: string | null;
  // contract 2.8: expressways built by state agencies (UPEIDA, HSIIDC, MSRDC …)
  agency_label?: string;
  agency_long?: string | null;
  state_agency?: boolean;
  pkg_parent?: boolean;
  /** contract 2.23: the contract packages published sources list (a state expressway) */
  roster?: Roster | null;
};

type LeadSrc = {label: string; url: string | null; kind?: string | null; title?: string | null; date?: string | null};
/** NHAI's own record, kept for the one-line note when a verified event is newer */
export type NhaiRecord = {status: string; raw: string | null; as_of: string; pct: number | null; due: string | null; late_days: number | null; agency?: string | null; updated?: string | null};
export type Lead =
  | {kind: 'opened'; flip: boolean; first: string; first_precision?: string; trial: string | null; opened: string | null; inaugurated: string | null; inherited: string | null; delay: number | null; src: {first: LeadSrc[]; trial: LeadSrc[]; opened: LeadSrc[]; inaugurated: LeadSrc[]}; nhai: NhaiRecord}
  /** a firm completion (Parliament answer, PIB, NHIDCL's register, a curated entry) on a record the agency does not show as open */
  | {kind: 'completed'; flip: boolean; date: string; precision?: string; delay: number | null; src: LeadSrc[]; nhai: NhaiRecord}
  /** a newer official periodic register's status (MoSPI's Flash Report, NHIDCL's register) on a stale record
   *  (lead-rules.mjs pickReportedStatus): `date` its month, `due` the same register's planned completion */
  | {kind: 'reported'; status: 'uc_late' | 'uc_on_time'; date: string; precision: string; due: string | null; target?: {date: string; late: boolean; since: string} | null; src: LeadSrc[]; nhai: NhaiRecord}
  | {kind: 'reawarded'; date: string; contractor: string | null; months: number | null; amount_cr: number | null; src: LeadSrc[]; nhai: NhaiRecord}
  | {kind: 'l1'; date: string; date_kind: string; contractor: string | null; amount_cr: number | null; src: LeadSrc[]; nhai: NhaiRecord}
  | {kind: 'retendered'; date: string; src: LeadSrc[]; nhai: NhaiRecord}
  | {kind: 'work_done'; pct: number; due: string | null; nhai: NhaiRecord};

/** One row of /d/search.json projects: compact tuple to keep the file small. */
export type SearchProject = [
  id: string,
  name: string,
  status: number, // index into STATUS_KEYS
  lateDays: number | null,
  costInr: number | null,
  progressPct: number | null,
  nh: string,
  state: string,
  page: 0 | 1, // 1 when /p/<id>/ is generated in this build
  dq: 0 | 1, // data-quality flags on the record
  older: 0 | 1, // MoRTH / NHIDCL record (last updated 2016–18)
  title: string, // short human title ("Delhi–Vadodara Expressway · Package 31"), '' when it is the name
  sub: string, // the package's end places ("Pratapnagar – Dodka"), or ''
  lead: '' | 'opened' | 'completed' | 'reawarded' | 'l1' | 'retendered' | 'work_done', // what the page leads with (deriveLead)
  openDelay: number | null, // opened: days from the scheduled date to the first verified opening
  x?: 0 | 1, // expressway package (NHAI or a state agency): the place view's Expressways group
  openDate?: string | null, // opened: the first verified opening (place view: "opened since …")
  wc?: '' | 'm' | 's' | 'o', // not a construction contract: maintenance, safety, other (contract 2.22)
  under?: string, // drawn under another record of its stretch: that record's id ('' when alone or the lead)
  year?: number | null, // award year (else the due year)
];

export type SearchPlace = {
  t: 'state' | 'district' | 'pc' | 'nh' | 'city';
  n: string; // display name
  s?: string; // state, for districts/constituencies/cities
  b: [number, number, number, number] | null;
  p: number[]; // indices into projects (cities: filled by ensureNear)
  // cities and towns only (from d/places.json)
  i?: number; // index into places
  c?: [number, number]; // lon, lat (cities; MP seats: NHAI's seat centre point)
  r?: number; // search radius, km
  k?: number; // 0 national capital, 1 state capital, 2 district HQ, 3 other
  cl?: number; // size: 0 national capital, 1 state capital, 2 city 1M+, 3 city 100k+, 4 town
  near?: boolean; // p has been worked out
};

/** corridors: [slug, name, aliases "|"-joined, kind, states, page, works packages, late, parent name] */
export type SearchCorridor = [slug: string, name: string, aliases: string, kind: string, states: string, page: 0 | 1, works: number, late: number, parent: string];
/** metro lines: [id, name, city, status, page, late, colour, system, cat, late days, last opening, open km, length km, city slug] */
export type SearchMetro = [id: string, name: string, city: string, status: string, page: 0 | 1, late: 0 | 1, colour: string, system: string, cat?: 'metro' | 'fast', lateDays?: number | null, lastOpened?: string | null, openKm?: number | null, lengthKm?: number | null, citySlug?: string];
/** metro cities: [slug, city, state, lines, page, systems "|"-joined] */
export type SearchCity = [slug: string, city: string, state: string, lines: number, page: 0 | 1, systems: string];
/** rail: [id, name, states, status, page, kind label, late days, cost ₹ crore (null for a combined approval), cat, districts "|"-joined] */
export type SearchRail = [id: string, name: string, states: string, status: string, page: 0 | 1, kind: string, lateDays: number | null, costCr?: number | null, cat?: 'rail' | 'fast', districts?: string];

/** d/near.json: contract awards for the place view. metro rows: [date, contractor, work, value ₹ crore, incl. GST,
 *  line id (with a page) or '', line name, source url, read on]; hw rows: [date, contractor, amount ₹ crore, source url,
 *  source label, source date] (award events that pass the evidence gate) */
export type NearAwards = {
  as_of: string;
  metro: {city: string; slug: string; page: 0 | 1; n: number; corp: string; rows: [string | null, string, string, number | null, boolean | null, string, string, string | null, string | null][]}[];
  hw: Record<string, [string, string | null, number | null, string | null, string | null, string | null][]>;
};

export type SearchIndex = {as_of: string; projects: SearchProject[]; places: SearchPlace[]; corridors?: SearchCorridor[]; metro?: SearchMetro[]; cities?: SearchCity[]; rail?: SearchRail[]};

export type Summary = {
  as_of: string;
  generated_at: string;
  data_mode: 'backend' | 'fixture';
  total: number;
  counts: Record<StatusKey, number>;
  uc_total: number;
  uc_late: number;
  /** under construction in NHAI's data but not counted (prepare-data.mjs, deriveLead) */
  excluded?: {opened: number; work_done: number; reawarded: number; l1?: number} | null;
  /** maintenance, safety and other contracts (contract 2.22): never counted as being built; `running` = with a being-built status */
  other_work?: {running: number; maintenance: number; safety: number; other: number; total: number} | null;
  /** MoRTH / NHIDCL records with a sourced status: in `counts` and on the map, not in the headline's two numbers */
  with_status?: {n: number; uc_total: number; uc_late: number} | null;
  /** NHAI's own counts, before the verified events had their say */
  nhai_only?: {uc_total: number | null; uc_late: number | null} | null;
  /** Parliament's count of national highway works under construction, all agencies (contract 2.35) */
  official_uc?: {n: number; km: number; source: {title: string; url: string; date: string; label: string}} | null;
  late_median_days: number | null;
  late_over_year: number;
  bbox: [number, number, number, number];
  cue_examples: Record<string, {id: string; name: string; lateDays: number | null; page: boolean}[]>;
  cue_states: Record<string, {state: string; n: number}[]>;
  sources: SourceRef[];
  seed_id: string;
  showcase: {id: string; name: string}[];
  geometry: {route: number; approximate: number; none: number};
  state_count?: number;
  agencies?: Record<string, number> | null;
  agency_freshness?: Record<string, {records_updated_from?: string; records_updated_to?: string}> | null;
  late_caveat?: string | null;
  all_total?: number;
  older?: number;
  older_years?: [number, number] | null;
  metro?: MetroSummary | null;
  rail?: Omit<RailSummary, 'states' | 'sources'> | null;
  tenders?: {as_of: string; live: number; extended: number; median_slip: number; states: number; top: {id: string; portal: string; state: string | null; org: string; title: string; sector: string; ext: number; slip: number; due0: string; due: string; project: string | null}[]} | null;
  corridors?: {count: number; top_level: number; approx: number};
  /** map filters (home chip bar): projects per category and how many are drawn on the national map */
  /** expressways also carry `units`: distinct expressways (corridors, or standalone packages) */
  map?: Record<'roads' | 'expressways' | 'rail' | 'metro' | 'fast', {n: number; drawn: number; units?: number}>;
}; 
