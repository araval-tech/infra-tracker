// State highways and city road projects (contract 2.15; scripts/prepare-state-roads.mjs). Types and the few rules the
// list, the pages and the map share. No imports with side effects: used by server pages and client components alike.
import type {StatusKey} from './status';
import type {Milestones, Msg} from './model-extra';

/** One compact row (public/d/roads.json, .data/roads.json). */
export type RoadRow = {
  id: string;
  /** name */
  n: string;
  /** layer: state highway or city road */
  l: 'sh' | 'cr';
  /** programme | package | work (anything else is shown as a road work) */
  k: string;
  /** status key and the export's own label for it */
  s: string;
  sl: string | null;
  late: 0 | 1;
  /** days late, when the source gives a date to count from */
  ld: number | null;
  st: string | null;
  sts: string[];
  ci: string | null;
  di: string[];
  ag: string | null;
  km: number | null;
  /** ₹ crore */
  cr: number | null;
  /** a lender's US$ million figure, shown as published (never converted) */
  usd: {m: number; w: 'total' | 'loan'} | null;
  sh: string[];
  str: string | null;
  due: string | null;
  done: string | null;
  /** linked tenders */
  t: number;
  /** a line is mapped: exactly, or approximately */
  r: 'exact' | 'approx' | null;
  /** the programme this is part of */
  p: string | null;
};
export type RoadState = {name: string | null; slug: string; n: number; sh: number; cr: number; cities: string[]};
export type Roads = {as_of: string; total: number; sh: number; cr: number; building: number; late: number; done: number; mapped: number; rows: RoadRow[]; states: RoadState[]};

/** a backend sentence as exported ({key, params, args?, count?, text}): print it with t.msg */
type Line = {key?: string; params?: Record<string, string | number>; args?: Msg['args']; count?: number | null; text?: string | null};
type Fact = {field?: string; value?: unknown; as_of?: string | null; quote?: string | null; quote_verified?: boolean | null};
/** One record as exported (sh|cr/cards/<area>.json), read defensively: every field may be missing. */
export type RoadCard = {
  id: string;
  layer_key: 'sh' | 'cr';
  as_of: string;
  row: RoadRow;
  bbox: [number, number, number, number] | null;
  geometry: GeoJSON.LineString | GeoJSON.MultiLineString | null;
  geo_method: string | null;
  kind?: string | null;
  name?: string | null;
  package_name?: string | null;
  agency?: string | null;
  agency_label?: string | null;
  agency_long?: string | null;
  /** label, label_long, late_text: backend sentences (scripts/prepare-state-roads.mjs, cardView) */
  status?: {key?: string; label?: Msg | null; label_long?: Msg | null; late?: boolean | null; late_by_days?: number | null; late_text?: Msg | null; source_label?: string | null; as_of?: string | null} | null;
  /** where the status comes from when it is not the record's main source (read if the backend adds it) */
  status_source?: string | {label?: string | null; url?: string | null; as_of?: string | null} | null;
  data_quality?: {flagged?: boolean; headline?: Msg | null; flags?: (Line & {flag?: string})[]} | null;
  plain?: {
    what?: Line | null;
    where?: (Line & {state?: string | null; states?: string[]; districts?: string[]; constituencies_text?: Msg | null}) | null;
    who?: (Line & {contractor?: string | null; contractor_withheld?: boolean; lender?: Line | null; corridor?: string | null}) | null;
    cost?: (Line & {cost_cr?: number | null; lines?: Line[]}) | null;
    when?: {approved?: string | null; award?: string | null; start?: string | null; scheduled_completion?: string | null; completed?: string | null; progress_pct?: number | null; progress_as_of?: string | null; lines?: Line[]} | null;
  } | null;
  facts?: {length_km?: number | null; sh_numbers?: string[]; structure?: string | null; contractor?: string | null} | null;
  sources?: {source?: string; tier?: string | null; label?: string | null; label_i18n?: Msg | null; url?: string | null; title?: string | null; official?: boolean; facts?: Fact[]}[];
  events?: {date?: string | null; date_kind?: string | null; title?: Msg | null; source_label?: string | null; source_url?: string | null; evidence?: string | null; verified?: boolean | null}[];
  cost_lineage?: {kind?: string; cost_cr?: number | null; label?: Msg | null; as_of?: string | null; source_label?: string | null; source_url?: string | null; evidence?: string | null}[];
  cost_comparisons?: (Line & {comparable?: boolean})[];
  geometry_info?: {approximate?: boolean | null; method?: string | null; note?: Msg | null; text?: Msg | null; attribution?: Msg | null} | null;
  tenders?: {tender_id?: string; title?: string | null; org?: string | null; published_at?: string | null; closing_at?: string | null; status?: string | null; score?: number | null; reasons?: string[]}[];
  parent?: {id?: string; name?: string | null} | null;
  packages?: {id?: string; name?: string | null; status?: string | null; length_km?: number | null; cost_cr?: number | null; contractor?: string | null}[];
  lender?: {lenders?: string[]; amounts_usd_m?: Record<string, {lender?: string | null; usd_m?: number | null; url?: string | null; quote?: string | null} | null>; disbursed_pct?: number | null; disbursed_as_of?: string | null} | null;
  milestones?: Milestones | null;
  record?: {first_seen?: string | null; last_seen?: string | null; updated?: string | null; origin?: string | null; derived_from?: string | null} | null;
};

/** The export's status -> the site's status colours and icons. */
export function roadStatusKey(status: string | null | undefined, late: boolean): StatusKey {
  switch (status) {
    case 'under_construction':
      return late ? 'uc_late' : 'uc_on_time';
    case 'completed':
      return 'completed';
    case 'awarded_not_started':
      return 'awarded';
    case 'approved_not_awarded':
      return 'approved';
    case 'terminated':
      return 'terminated';
    case 'open_pending':
    case 'partly_open':
      return 'open_pending';
    default:
      return 'unknown';
  }
}
export const ROAD_STATUS_ORDER = ['under_construction', 'partly_open', 'awarded_not_started', 'approved_not_awarded', 'completed', 'terminated', 'not_published'];

/** A record known only from tender notices (no agency or lender page of its own): the page must say so. */
export function tenderDerived(c: RoadCard): boolean {
  const flags = (c.data_quality?.flags ?? []).map((f) => f.flag ?? '');
  if (flags.some((f) => /tender/.test(f))) return true;
  if (/tender/.test(c.record?.origin ?? '') || /tender/.test(c.record?.derived_from ?? '')) return true;
  const src = c.sources ?? [];
  return src.length > 0 && src.every((s) => /tender/.test(s.source ?? '') || /tender/.test(s.tier ?? ''));
}
