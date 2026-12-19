// The Pink Book's words and rules shared by the page (server), its list (client) and the rail page block
// (contract 2.46): names in the page's language, and when a work counts as "spent more than sanctioned".
import type {T} from '@/i18n';
import type {PinkBookRow} from './model-extra';

/** the list's anchor on /tenders/pink-book/ */
export const PB_LIST_ID = 'pb-list';
/** plan heads whose "sanctioned cost" is not a work's cost (lease payments to IRFC, investments): never "spent more" */
const NOT_A_COST = new Set(['22', '62']);

export const pbOver = (r: PinkBookRow) => !!r.cost && r.cost > 0 && (r.spent ?? 0) > r.cost && !NOT_A_COST.has(r.head ?? '');
/** a zonal railway or unit by its code in the book's file names (SER), in words */
export const unitName = (t: T, code: string) => (t.has('pinkbook.unit.' + code) ? t('pinkbook.unit.' + code) : code);
/** a plan head (budget head) by its number, in words */
export const headName = (t: T, no: string | null) => (no && t.has('pinkbook.head.h' + no) ? t('pinkbook.head.h' + no) : no ?? '');
