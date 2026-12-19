// View models for contract 2.6 (corridors, sourced story, evidence, tenders, metro, rail), written by
// scripts/prepare-extra.mjs and scripts/prepare-views.mjs. Components only read these shapes.
import type {StatusKey} from './status';
import type {Geometry, TimelineItem, RoutePic} from './model';
import type {BeMsg} from '@/i18n';

/** A sentence the backend wrote (contract 2.19): {key, params, args?, count?, text}. Pages print it with t.msg(msg) in
 *  the reader's language; `text` is the English as exported (code that needs the English reads it, nothing parses it). */
export type Msg = BeMsg;

export type Src = {label: string; url: string | null; kind?: string | null; title?: string | null; date?: string | null; quote?: string | null; note?: string | null; firm?: boolean};

export type StoryLine = {key: string; msg: Msg; sources: Src[]; late?: boolean; recon?: boolean; note?: boolean};
export type StoryKey = 'what' | 'where' | 'status' | 'when_ready' | 'late' | 'cost' | 'happened' | 'next';
/** One of the 8 sections; `held` = sentences held back by the evidence gate (they are in the event log). */
export type StorySection = {key: StoryKey; label: string; lines: StoryLine[]; held: number; gap: boolean};

export type Recon = {kind: string; severity: 'conflict' | 'info'; msg: Msg; key: string | null; note: string | null; date: string | null; firm: boolean; sources: Src[]};

export type EventRow = {
  id: string;
  date: string | null;
  precision: 'day' | 'month' | 'datetime' | 'year';
  title: Msg;
  /** the title says itself that the event is planned ("Opened to traffic (planned)"): no "planned" tag beside it */
  planned_title?: boolean;
  /** the title without its "(planned)" ("Inaugurated"), for a title that ends with it */
  bare?: Msg;
  type: string;
  date_kind: 'actual' | 'planned' | 'reported';
  date_basis: string | null;
  scope: string;
  section: string | null;
  confidence: number | null;
  extractor: string | null;
  curated: boolean;
  inherited: string | null;
  firm: boolean;
  why: string | null;
  quote: string | null;
  quote_verified: boolean | null;
  sources: Src[];
  /** a reconciliation note that rests on this (unverified) event: shown here only, never up top */
  recon_note?: Msg;
};

export type CostRow = {
  id: string;
  kind: string;
  basis: string;
  amount_cr: number;
  as_of: string | null;
  observed: string | null;
  registry: boolean;
  packages: [number, number] | null;
  scope_note: string | null;
  note: Msg | null;
  firm: boolean;
  why: string | null;
  ids: string[];
  sources: (Src & {firm: boolean})[];
};
export type CostLog = {rows: CostRow[]; compare: {a: string; b: string; comparable: boolean; a_cr: number; b_cr: number; delta_cr: number; pct: number; note: Msg | null}[]; note: Msg | null};

export type TenderRow = {
  id: string;
  tid: string | null;
  ref: string | null;
  title: string;
  /** contract 2.34: the readable title per language (absent when the official title is shown as it is) */
  tp?: Partial<Record<'en' | 'hi' | 'bn' | 'mr' | 'te' | 'ta' | 'gu', string>> | null;
  org: string | null;
  portal: string | null;
  sector: string | null;
  kind: string | null;
  mode: string | null;
  state: string | null;
  district: string | null;
  published: string | null;
  due0: string | null;
  due: string | null;
  ext: number | null;
  ext_basis: string | null;
  corr: number | null;
  slip: number | null;
  cost: number | null;
  est: boolean;
  status: string;
  project: string | null;
  url: string | null;
  via: string | null;
  /** contract 2.45: read from an aggregator's open data (FreeTender), not from the portal itself; absent otherwise */
  agg?: Aggregator | null;
  /** a project's tender history entry (contract 2.12); absent on the state / district tender lists */
  h?: TenderHist;
};

/** Contract 2.45: who gave a tender we could not read on its portal (FreeTender's open data, CC BY 4.0). */
export type Aggregator = {
  name: string;
  /** the aggregator's site (https://freetender.net) */
  site: string;
  licence: string;
  licence_url: string;
  credit?: string;
  /** the tender's notice page there (it links the portal's notice) */
  page: string | null;
  /** the portal the aggregator read it from */
  origin: string | null;
  /** the day we last read the aggregator's file that holds it (absent in the stable detail files) */
  read?: string | null;
  /** always false: we could not check it against the portal (the portal shows us a captcha) */
  checked: boolean;
  /** the aggregator's closing dates follow the portals' corrigenda (false: "closing date passed, per … as last read") */
  corrigenda: boolean;
};

/** One row of a project's tender history: a tender, a contract from NHAI's award lists, or a curated award. */
export type TenderHist = {
  entry: 'tender' | 'award' | 'curated';
  date: string | null;
  /** an undated contract: the month (YYYY-MM) NHAI's list first showed it */
  since: string | null;
  work: string | null;
  km: [number, number] | null;
  outcome: {key: string; date: string | null; contractor: string | null; /** a builder is named in the list but not shown: it may be an individual's own name */ withheld?: boolean; amount_cr: number | null; /** closing_passed (contract 2.45): the day the aggregator's copy was last read */ read?: string | null} | null;
  sources: {label: string | null; url: string}[];
};

export type Crumb = {slug: string; name: string; page?: boolean};

export type RollupPart = {k: string; n: number; late?: number};

export type CorridorPackage = {
  id: string;
  page: boolean;
  label: string | null;
  no: number | null;
  km: [number | null, number | null];
  /** km worked out from the neighbouring packages, not stated on the record */
  km_approx?: boolean;
  order?: number | null;
  /** the spur this package is on ("Spur", "Spur to Samruddhi Mahamarg") */
  branch?: string | null;
  chain: string;
  role: string;
  /** the kind of work (contract 2.22): construction, maintenance, safety or other; only construction packages build
   *  the road (counted as works, being built or late) */
  wc?: string | null;
  section: string | null;
  section_name: string | null;
  status: StatusKey;
  late_days: number | null;
  sched: string | null;
  len: number | null;
  cost_cr: number | null;
  pct: number | null;
  route: 'exact' | 'approx' | 'none';
  approx_note: Msg | null;
  places: string | null;
  short: string;
  /** a package named only by its phase: the number ("I"), printed as corridor.phase instead of `short` */
  phase?: string;
  name: string;
  /** what the package's page leads with (a verified opening, a re-award, …) */
  lead: {kind: string; delay: number | null; date: string | null; contractor: string | null} | null;
  sub: string | null;
};

/** A contract package as published sources list it (contract 2.24; scripts/prepare-views.mjs rosterView). */
export type RosterPackage = {
  label: string;
  place: string | null;
  km: [number, number][];
  len: number | null;
  src: Src[];
  /** no official or company source names it */
  news: boolean;
  /** the kinds of its sources that are not the government's: exchange_filing, contractor_filing, rating */
  kinds: string[];
  builder: string | null;
  awarded: string | null;
  cost_cr: number | null;
  /** concession agreement; construction began */
  agreement: string | null;
  started: string | null;
  /** another document's packages on the same km */
  parts: {label: string; place: string; km: [number, number]}[];
};
export type RosterMissing = RosterPackage & {
  /** listed: a source says what it waits for (`listed`, as of `listed_on`); none: no status data found */
  state: 'listed' | 'none';
  why: string | null;
  /** completed: the builder says so (`listed_by`: the kind of its source), not counted; completed_list: NHAI's list does */
  listed: string | null;
  listed_on: string | null;
  listed_by: string | null;
  tender: string | null;
};
export type Roster = {
  listed: number;
  /** every total a source states; whole: of this road (not of a part of it); table: it lists them one by one (`not_in`:
   *  the packages here it leaves out); unexplained: it does not say which packages it counts */
  totals: {n: number; whole: boolean; quote: string; more: string[]; src: Src[]; parts: {name: string; count: number}[]; table: boolean; not_in: string[]; unexplained: boolean}[];
  differ: boolean;
  no_total: boolean;
  missing: RosterMissing[];
  found: (RosterPackage & {id: string; page: boolean})[];
};

export type CorridorView = {
  id: string;
  slug: string;
  name: string;
  kind: string;
  kind_label: Msg | null;
  aliases: string[];
  programme: string | null;
  upc: string | null;
  nh: string[];
  states: string[];
  parent: (Crumb & {page?: boolean}) | null;
  children: {slug: string; name: string; packages: number; rollup: RollupPart[] | null; page?: boolean}[];
  rollup: {parts: RollupPart[]; other: number; works: number; all_complete: boolean; late: number; text: string | null};
  /** MoRTH's listed length and status (contract 2.35; Lok Sabha Q.3258 Annexure-I) */
  official_length?: {km: number; status: string | null; note: string | null; listed_as: string; source: string | null; url: string | null} | null;
  length_km: number | null;
  length_overlap: boolean;
  cost: {cost_cr: number | null; basis: string | null; packages: number; missing: number; mixed_bases: boolean; packages_of: number | null} | null;
  scheduled_first: string | null;
  scheduled_last: string | null;
  groups: {section: string | null; name: string | null; slug: string | null; page?: boolean; packages: CorridorPackage[]}[];
  package_count: number;
  off_map: {id: string; label: string | null; places: string | null; short: string; name: string; page: boolean; reason: 'no_km' | 'no_neighbours'}[];
  map: GeoJSON.FeatureCollection<Geometry, {id: string; s: number; a: number; l: string; k: string}>;
  bbox: [number, number, number, number] | null;
  /** contract 2.44: the drawn picture of the corridor's packages, when there is one */
  picture?: RoutePic | null;
  approx_label: string | null;
  timeline: (TimelineItem & {src?: Src | null})[];
  story: StorySection[];
  recon: Recon[];
  events: EventRow[];
  costs: CostLog | null;
  tenders: TenderRow[];
  /** "Where it stands" (road_milestones.py rollup_block): each step counted over the works packages; null on exports without it */
  milestones?: Milestones | null;
  /** the contract packages published sources list; null on exports without it and on roads without a roster */
  roster?: Roster | null;
  source: {label: string; url: string; snapshot_date: string} | null;
  as_of: string;
};

export type MSrc = {kind: string | null; tier?: string | null; url: string | null; title: string | null; date: string | null; as_of?: string | null; quote?: string | null} | null;

export type MetroLine = {
  id: string;
  name: string;
  short: string;
  kind: string;
  city: string;
  city_slug: string;
  city_page?: boolean;
  state: string;
  system: string;
  corp: string | null;
  corp_long: string | null;
  colour: string | null;
  colour_word: string | null;
  status: {
    key: string;
    label: Msg | null;
    long: Msg | null;
    late: boolean;
    late_days: number | null;
    late_text: Msg | null;
    /** how late, as its own sentence ("Late by 11 months (333 days)"), when the line is late */
    late_by?: Msg | null;
    caveat: Msg | null;
    /** a target date has passed but the line is not counted late (how much is open is not confirmed) */
    past?: boolean;
    src: MSrc;
  };
  what: Msg[];
  what_src: MSrc;
  where: Msg | null;
  who: Msg | null;
  who_lines: {msg: Msg; src: MSrc}[];
  funding: string[];
  cost: {msg: Msg; cost_cr: number | null; scope: string | null; project_name?: string | null; src: MSrc; revision: {msg: Msg; cost_cr: number; pct: number; src: MSrc} | null; lineage: {cost_cr: number; kind: string; basis: Msg | null; as_of: string | null; src: MSrc; vs_first: {delta_cr: number; pct: number} | null; repeated: number}[]} | null;
  when: {msg: Msg; src: MSrc}[];
  facts: {length_km: number | null; stations: number | null; open_km: number | null; /** 2.33: official | news (the page says "about") */ open_tier?: string | null; termini: string[]; progress_pct: number | null; progress_as_of: string | null; /** 2.33: the part a work-done figure covers ("Phase I (Thane–Bhiwandi)"), when it is not the whole line */ progress_part?: string | null; target: string | null; /** set when the target date is a whole project's (a phase of several lines), not this line's own */ target_project?: string | null; construction: string | null; sanctioned: unknown[]};
  sections: {date: string | null; fy: string | null; from: string | null; to: string | null; km: number | null; src: MSrc}[];
  targets: {date: string; text: string | null; basis: string | null; stated_on: string | null; moved: number | null; src: MSrc; repeated: number}[];
  stations: {name: string; status: string}[];
  route: {
    status: 'osm' | 'approximate' | 'corridor' | 'none';
    label: string | null;
    km: number | null;
    /** a drawn corridor: parts from the agency's tender drawings (solid), our estimate and OpenStreetMap contributors'
     *  proposed line (both dashed) */
    corridor?: {
      official: [number, number][][];
      estimate: [number, number][][];
      osm?: [number, number][][];
      agency: string | null;
      /** a line mapped station by station (backend corridor_mapped.py): finished track as OpenStreetMap maps it */
      track?: [number, number][][];
      /** the open stretch: OpenStreetMap's route of it, which the drawing replaced (corridor_lines.merge) */
      open?: [number, number][][];
      /** its stations in order: conf 'official' | 'osm' | 'estimate' (where the position comes from), x the lines it
       *  meets (an interchange) */
      stations?: {name: string; lon: number; lat: number; conf: string | null; km: number | null; x: string[]}[];
      /** ramps (tunnel to viaduct) and depots, where official documents give them */
      marks?: {id: string; kind: 'ramp' | 'depot'; name: string; lon: number; lat: number; on_line: boolean}[];
      /** contract packages: their ends, drawn length, contractor and box (the close-up view) */
      packages?: MappedPackage[];
      /** the streets and locality names around the line (data path, fetched by the map) */
      context?: string | null;
      /** contract 2.41: a picture of each contract package {code: data path of a PNG} */
      pictures?: Record<string, string>;
    } | null;
  };
  unverified: {field: string; value: string; note: Msg | null; kind: string | null; url: string | null}[];
  dq: {headline: Msg | null; flags: Msg[]} | null;
  sources: {kind: string; tier: string; url: string; title: string; date: string}[];
  events: {date: string; type: string; title: Msg; kind: string; url: string | null; date_kind: string}[];
  geometry: Geometry | null;
  stations_geo: [number, number, string, number][];
  bbox: [number, number, number, number] | null;
  parent: {id: string; name: string; page?: boolean} | null;
  children: {id: string; name: string; page?: boolean}[];
  tenders: TenderRow[];
  /** contracts the metro corporation's awarded-tenders page lists for this line (contract 2.9), newest first */
  awards: MetroAward[];
  /** how many more awards are recorded for the line's whole project / system (shown on the city page) */
  awards_wider: {project: number; system: number} | null;
  /** the line's contract packages (contract 2.13; listed only, never counted); the awards above are not repeated here */
  packages: MetroPackage[];
  /** "Where it stands" (milestones.py); null on exports without it */
  milestones: Milestones | null;
  as_of: string;
};

/** One contract award read from a metro corporation's awarded-tenders page (metro/awards.json, card metro.awards). */
export type MetroAward = {
  id: string;
  date: string | null;
  date_kind: string | null;
  contractor: string;
  what: string;
  value_inr: number | null;
  incl_gst: boolean | null;
  basis: string | null;
  line: string | null;
  scope: 'line' | 'project' | 'system';
  src: MSrc;
};

/** One contract package of a line (metro/packages.json, card metro.packages). `tier`: who states it. */
export type PackageTier = 'official' | 'filing' | 'specialist';
export type MetroPackage = {
  id: string;
  code: string | null;
  kind: BeMsg | null;
  status: 'awarded' | 'tendered' | 'tender_closed';
  status_label: BeMsg | null;
  title: string;
  contractor: string | null;
  /** a builder is named but not shown: it may be a person's own name */
  withheld: boolean;
  date: string | null;
  date_kind: string | null;
  value_inr: number | null;
  value_kind: string | null;
  incl_gst: boolean | null;
  /** the source's own words for a value that is not one rupee figure */
  value_text: string | null;
  closing: string | null;
  /** id of the tender's own page */
  tender: string | null;
  tier: PackageTier;
  src: MSrc;
  /** other sources that state the same package, also where they disagree */
  also: {contractor: string | null; withheld: boolean; value_inr: number | null; tier: PackageTier; src: MSrc}[];
};

export type MetroRow = {
  id: string;
  name: string;
  short: string;
  city: string;
  city_slug: string;
  state: string;
  system: string;
  status: string;
  long: Msg | null;
  late: boolean;
  late_days: number | null;
  open_km: number | null;
  length_km: number | null;
  stations: number | null;
  colour: string | null;
  route: string;
  cost_cr: number | null;
  cost_scope: string | null;
  target: string | null;
  parent: string | null;
  tenders: number;
};
export type MetroCity = {city: string; slug: string; state: string; lines: number; by_status: Record<string, number>; late: number; open_km: number; /** 2.33: km of open_km measured on OpenStreetMap (no sourced length): shown as "about" */ open_km_approx?: number; ids: string[]; systems: string[]; awards?: {count: number; with_value: number; corps: string[]; rows: MetroAward[]} | null};
export type MetroSummary = {
  as_of: string;
  lines: number;
  cities: number;
  by_status: Record<string, number>;
  building: number;
  building_late: number;
  late_all: number | null;
  late_median: number | null;
  caveat: string | null;
  drawn: number;
  not_drawn: number;
  attribution: string;
  licence: string;
  statuses: {key: string; label: string}[];
};

/** "Where it stands": one step per stage of a project (src/infra_tracker/milestones.py `build`, docs/milestones.md). */
export type MilestoneState = 'done' | 'partial' | 'not_yet' | 'unknown';
/** a tender (tenders step) or a contract (awarded step) behind a step */
export type MilestoneItem = {
  tender_id?: string | null;
  title: string;
  published_at?: string | null;
  closing_at?: string | null;
  status?: string | null;
  value_cr?: number | null;
  org?: string | null;
  contractor?: string | null;
  date?: string | null;
  url?: string | null;
};
export type MilestoneStep = {
  key: string;
  label: Msg | null;
  state: MilestoneState;
  state_label?: string | null;
  date: string | null;
  date_kind?: string | null;
  figure: number | null;
  unit: string | null;
  figure_text: Msg | null;
  note: Msg | null;
  source: string | null;
  source_label: Msg | null;
  url: string | null;
  quote: string | null;
  quote_verified?: boolean | null;
  tier?: string | null;
  /** source = its own evidence; implied = filled from the step named in implied_by (no date of its own); none = no evidence */
  basis: 'source' | 'implied' | 'none';
  implied_by: string | null;
  items: MilestoneItem[] | null;
  count: number | null;
};
export type Milestones = {model: number; mode: string; steps: MilestoneStep[]; next: string | null; badge?: {key: string; kind: 'now' | 'next'} | null; reached: string | null; counts: Partial<Record<MilestoneState, number>>};

export type RailView = {
  id: string;
  name: string;
  agency: string;
  agency_label: string | null;
  kind: string;
  kind_label: Msg | null;
  zone: string | null;
  status: {key: string; label: Msg | null; long: Msg | null; story: Msg | null; as_of: string | null; url: string | null};
  /** late_by: how late, as its own sentence ("Late by 1 year and 5 months (517 days)") */
  late: {days: number; msg: Msg | null; late_by: Msg | null; caveat: Msg | null} | null;
  late_text: Msg | null;
  what: Msg | null;
  where: Msg | null;
  where_note: Msg | null;
  states: string[];
  districts: string[];
  who: Msg[];
  cost: {
    lines: {key: string; msg: Msg}[];
    cost_cr: number | null;
    sanctioned_cr: number | null;
    latest_cr: number | null;
    revision: {delta_cr: number; pct: number; comparable: boolean; note: Msg | null} | null;
    combined: {cost_cr: number; n: number | string | null; date: string | null; label: string | null; url: string | null; quote: string | null} | null;
  };
  when: Msg[];
  facts: {length_km: number | null; target: string | null; expected?: {date: string; url: string | null; label: string | null; as_of: string | null; quote: string | null} | null; sanction_date: string | null; sanction_fy: string | null; commissioned_km: number | null; progress_pct: number | null; executing: string | null; approving: string | null};
  sections: {name: string; km: number | null; status: string | null; raw: string | null; as_of: string | null; url: string | null}[];
  progress: {item: string; km: number | null; as_of: string | null; url: string | null; quote: string | null}[];
  lineage: {kind: string; cost_cr: number; basis: string | null; as_of: string | null; last: string | null; source: string; label: string; url: string | null; quote: string | null; header: string | null; combined: boolean; scope_note: string | null; verified: boolean | null; repeated: number}[];
  dq: {headline: Msg | null; flags: {flag: string; msg: Msg}[]} | null;
  sources: {label: Msg; kind: string; url: string; title: string | null; date: string | null; facts: {field: string; quote: string | null; ok: boolean}[]}[];
  geometry_info: {approximate: boolean | null; method: string | null; text: Msg | null; note: Msg | null; stations: string[]; attribution: Msg | null} | null;
  geometry: Geometry | null;
  /** contract 2.44: the drawn picture of the line (along the railway as OpenStreetMap maps it, or a straight line) */
  picture?: RoutePic | null;
  bbox: [number, number, number, number] | null;
  events: {date: string; type: string; title: Msg; label: string; url: string | null; date_kind: string}[];
  tenders: TenderRow[];
  /** "Where it stands" (milestones.py); null on exports without it */
  milestones: Milestones | null;
  /** contract 2.46: the linked work of the Railway Board's Pink Book 2024-25 (sources/pinkbook.py); null without one */
  pink_book?: PinkBookCard | null;
  as_of: string;
};
/** One work of the Pink Book on a rail page (contract 2.46): ₹ crore exact to the book's thousand. */
export type PinkBookCard = {
  year: string;
  zone: string;
  zone_name: string | null;
  item: string;
  title: string | null;
  plan_head: string | null;
  plan_head_no: string | null;
  stage: string | null;
  pending: boolean;
  sanctioned_cr: number | null;
  spent_cr: number | null;
  spent_upto: string;
  outlay_prev_cr: number | null;
  outlay_prev_year: string;
  outlay_cr: number | null;
  outlay_year: string;
  lines: {alloc: string | null; sanctioned_cr: number | null; spent_cr: number | null; outlay_cr: number | null}[];
  url: string;
  page: number | null;
  published: string | null;
  credit: string;
  source_page: string | null;
};
/** The Pink Book page's numbers (.data/pinkbook.json, from pinkbook/index.json, contract 2.46). */
export type PinkBookMoney = {works: number; sanctioned_cr: number; spent_cr: number; outlay_cr: number; linked: number; over: number; pending: number; new: number};
export type PinkBookSummary = {
  as_of: string;
  year: string;
  edition: string;
  outlay_year: string;
  outlay_prev_year: string;
  spent_upto: string;
  published: string | null;
  credit: string;
  title: string;
  publisher: string;
  source_page: string | null;
  totals: PinkBookMoney & {outlay_prev_cr: number; line_works: number; unspent: number; over_cr: number; pending_cr: number};
  zones: (PinkBookMoney & {code: string; name: string; kind: string; url: string})[];
  heads: (PinkBookMoney & {no: string; label: string})[];
  checks: {heads_checked: number; heads_matching: number};
  /** the biggest works, rendered with the page (the list's default view before its file loads) */
  top: PinkBookRow[];
};
/** One row of d/pinkbook.json (and of `top`). */
export type PinkBookRow = {zone: string; item: string; head: string | null; stage: string | null; pending: boolean; title: string | null; km: number | null; cost: number | null; spent: number | null; prev: number | null; outlay: number | null; page: number | null; project: string | null};
export type RailRow = {id: string; name: string; kind: string; kind_label: Msg | null; status: string; states: string[]; late_days: number | null; length_km: number | null; cost_cr: number | null; combined: boolean; revision: number | null; route: 'exact' | 'approx' | 'none'; target: string | null};
export type RailSummary = {
  as_of: string;
  projects: number;
  by_status: Record<string, number>;
  by_kind: Record<string, number>;
  late: number;
  late_median: number | null;
  with_target: number;
  geometry: {exact?: number; approximate?: number; none?: number};
  costs: Record<string, number>;
  attribution: string[];
  statuses: {key: string; label: string}[];
  kinds: {key: string; label: string}[];
  states: {name: string; slug: string; projects: number; late: number; by_status: Record<string, number>}[];
  sources: {key: string; label: string; status: string; note: string | null; documents: number}[];
};

/** contract 2.29: some of a list's tenders come from portals that are down (tender_export.reading). Absent on older
 *  exports. read: the day most of those tenders were last read; others: the other tenders in the list (metro
 *  corporations' own sites, portals that are up), read on others_read or later. */
export type TenderOutageInfo = {reason: 'maintenance' | 'unread'; read: string; tenders: number; others: number; others_read: string | null};
export type TenderState = {name: string; slug: string; split: boolean; tenders: number; live: number; extended: number; /** pushed back, live ones only (contract 2.35) */ extended_live?: number; /** the state's own tender portal, not read (contract 2.35) */ own_portal_not_read?: {portal: string; url: string | null; why: string} | null; est_cr: number; by_sector: Record<string, number>; linked: number; districts: {name: string | null; slug: string; n: number; live: number}[]; outage?: TenderOutageInfo | null; /** contract 2.45: of the live ones, read via FreeTender's open data */ via_agg_live?: number};
export type TenderSummary = {
  as_of: string;
  /** contract 2.29: whether the portals are down for most of the open tenders (absent on older exports) */
  outage?: TenderOutageInfo | null;
  totals: {tenders: number; live: number; non_transport: number; by_sector: Record<string, number>; by_kind: Record<string, number>; extended: number; extended_live?: number; extensions_verified: number; days_slipped_median: number; with_est_cost: number; est_cost_estimated: number; est_cost_cr_total: number; linked: number; /** contract 2.45: of these, read via FreeTender's open data */ via_aggregator?: number; via_aggregator_live?: number};
  sectors: {key: string; label: string}[];
  kinds: {key: string; label: string}[];
  closed_days: number;
  states: TenderState[];
  /** last_read, outage: contract 2.29 (absent on older exports); outage set while the portal is down */
  portals: {key: string; name: string; state: string | null; url: string; status: string; reason: string | null; tenders: number; enabled: boolean; last_read?: string | null; outage?: 'maintenance' | 'unread' | null}[];
  most_extended: {id: string; portal: string; state: string | null; org: string; title: string; tp?: Partial<Record<'en' | 'hi' | 'bn' | 'mr' | 'te' | 'ta' | 'gu', string>> | null; sector: string; ext: number; slip: number; due0: string; due: string; project: string | null; /** contract 2.45 */ agg?: Aggregator | null}[];
  /** contract 2.45: the aggregators some rows were read from (FreeTender), for the count lines' attribution */
  aggregators?: (Omit<Aggregator, 'page' | 'origin' | 'read' | 'checked'> & {key: string; last_read?: string | null})[];
  /** the 20 open tenders closing soonest (the /tenders/ list before its search index loads) */
  closing_soon?: TenderRow[];
  /** the 20 biggest open tenders: the /tenders/ list before its search index loads */
  biggest?: TenderRow[];
};

export type CorridorRow = {slug: string; name: string; kind: string; kind_label: Msg | null; parent: string | null; states: string[]; packages: number; works: number; parts: RollupPart[]; late: number; recon: boolean; aliases: string[]};

export type Pages = {p: string[]; c: string[]; m: string[]; mc: string[]; r: string[]; t: string[]};

/** One contract package of a line mapped station by station (map.route.corridor.packages). */
export type MappedPackage = {
  code: string;
  title: string | null;
  from: string | null;
  to: string | null;
  km: number | null;
  record_km: number | null;
  contractor: string | null;
  stations: string[];
  bbox: [number, number, number, number];
  ends: [number, number][];
  parts: [number, number][][];
};
