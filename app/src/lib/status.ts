// Plain-status vocabulary. Order = map draw-in order and legend order. Shared with the build scripts,
// so keep it erasable TypeScript (no enums, no imports).

export const STATUS_KEYS = [
  'uc_late',
  'uc_on_time',
  'open_pending',
  'completed',
  'awarded',
  'approved',
  'terminated',
  'unknown',
  // under construction in NHAI's data at >= 99% work done: not counted as late (scripts/prepare-data.mjs, deriveLead)
  'work_done',
] as const;

export type StatusKey = (typeof STATUS_KEYS)[number];

/** Story cues on the home page: each cue lights one or more statuses on the map. */
export const CUES: {key: string; statuses: StatusKey[]}[] = [
  {key: 'late', statuses: ['uc_late']},
  {key: 'on_time', statuses: ['uc_on_time']},
  {key: 'open', statuses: ['open_pending']},
  {key: 'not_started', statuses: ['awarded', 'approved']},
  {key: 'work_done', statuses: ['work_done']},
  {key: 'done', statuses: ['completed']},
  {key: 'stopped', statuses: ['terminated']},
  {key: 'unknown', statuses: ['unknown']},
];

/** NHAI's own status wording -> plain status (lateness is decided separately). */
export function statusFromNhai(raw: string | null | undefined): Exclude<StatusKey, 'uc_late' | 'uc_on_time'> | 'uc' {
  switch ((raw ?? '').trim()) {
    case 'Balance for Award':
      return 'approved';
    case 'Awarded, Not Appointed':
      return 'awarded';
    case 'Under Construction (AD issued)':
      return 'uc';
    case 'PCC Issued, CC Pending':
      return 'open_pending';
    case 'CC Issued & O&M by Construction Agency':
    case 'Under O&M through OMT/TOT/O&M Agency at Site':
    case 'Completed & Agency Demobilised (Civil/O&M)':
    case 'O&M on Project no more required':
      return 'completed';
    case 'Terminated':
      return 'terminated';
    default:
      return 'unknown';
  }
}

export type ModeKey = 'epc' | 'ham' | 'bot_toll' | 'bot_annuity' | 'dbfot' | 'item_rate' | 'omt' | 'tot' | 'other';

export function modeKey(raw: string | null | undefined): ModeKey | null {
  const s = (raw ?? '').toLowerCase();
  if (!s || s === 'tbd') return null;
  if (s.includes('dbfot')) return 'dbfot';
  if (s.includes('annuity')) return 'bot_annuity';
  if (s.includes('bot')) return 'bot_toll';
  if (s.includes('ham')) return 'ham';
  if (s.includes('epc')) return 'epc';
  if (s.includes('item')) return 'item_rate';
  if (s.includes('omt')) return 'omt';
  if (s.includes('tot')) return 'tot';
  return 'other';
}

/** The one definition of "being built" and "late" for highway records (home, hubs, agency pages): a construction
 *  contract whose status is being built (late: past its date). Maintenance, safety and other contracts (`wc` /
 *  browse `w`, contract 2.22) are never counted as being built, whatever their status. */
export const NOT_CONSTRUCTION = new Set(['maintenance', 'safety', 'other', 'm', 's', 'o']);
export const isBuilding = (status: string | null | undefined, wc?: string | null) => (status === 'uc_late' || status === 'uc_on_time') && !(wc && NOT_CONSTRUCTION.has(wc));
export const isLate = (status: string | null | undefined, wc?: string | null) => status === 'uc_late' && !(wc && NOT_CONSTRUCTION.has(wc));
