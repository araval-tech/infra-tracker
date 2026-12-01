// Shapes of the living-map highway pages' extra data (scripts/prepare-w2p.mjs writes them; pages pass them down as
// plain data). No imports from server code: client components use these too.
import type {Src} from '@/lib/model-extra';
import type {TitleParts} from '@/lib/titles';

/** one bid-deadline change: [published on, old due, new due] (ISO, minutes) */
export type W2Move = [on: string | null, old: string, nu: string];
/** a corridor's fly-through: the camera path along the alignment and each package's place on it (0..1) */
export type W2Corridor = {path: [number, number][]; km: number; u: Record<string, number>};
type WRow = {id: string; t: string; tk: TitleParts | null; st: string | null; s: string};
export type W2Window = {
  as_of: string;
  horizon: string;
  since: string;
  /** verified openings (the evidence gate's `lead`), newest first */
  opened: (WRow & {d: string; p: string; trial: boolean; late: number | null; src: {label: string; url: string | null; date: string | null} | null})[];
  /** being built, on time, with NHAI's scheduled date in the next 12 months: a target, never an opening */
  due: (WRow & {d: string; src: {label: string; url: string | null; date: string | null} | null; pct: number | null})[];
  /** being built, contract signed or approved, with no published date */
  undated: WRow[];
};

/** A dated value that changed: one moving-deadline lane ("Completion target", "Bid deadline · works"). */
export type LanePoint = {
  /** the value: the date promised at this point (YYYY-MM-DD) */
  date: string;
  precision?: 'day' | 'month' | 'year';
  /** when it was said (the corrigendum's date, the source's date); null for the starting value */
  on: string | null;
  src: Src[];
  /** the change receipt's anchor (none for the starting value) */
  id: string | null;
  /** the starting value's words ("Scheduled (NHAI)", "First due") */
  label?: string;
};
export type Lane = {
  key: string;
  kind: 'target' | 'bids';
  title: string;
  /** a second line under the title (the tender's ID) */
  sub?: string;
  points: LanePoint[];
  /** how many times it moved (an aggregate lane knows only the count, not each move) */
  times: number;
  /** last minus first, days (negative: brought forward) */
  net: number;
  aggregate: boolean;
  /** one sentence: the lane in words, for screen readers and no-JS (the graphic is decorative) */
  summary: string;
};

/** One row of the cost ledger, in the lineage's order. `cmp` is against the row before (or NHAI's own figure). */
export type LedgerRow = {
  key: string;
  label: string;
  when: string | null;
  /** ₹ */
  amount: number;
  basis: string;
  src: Src[];
  cmp: null | {same: boolean; delta: number; pct: number | null; words: string};
  id: string | null;
};

/** A change receipt: one dated change, the value before and after, each with its own source. */
export type Receipt = {
  id: string;
  date: string;
  /** false: only the first and the latest values are on record, so `date` is the record's date ("by …") */
  dated?: boolean;
  what: string;
  sub?: string | null;
  before: {value: string; src: Src[]; note?: string | null};
  after: {value: string; src: Src[]; note?: string | null};
  delta?: string | null;
  /** what the change does not tell ("Only the bid deadline changed…") */
  caveat?: string | null;
};
