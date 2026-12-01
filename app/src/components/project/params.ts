import type {T} from '@/i18n';
import {money, date, num, daySpan} from '@/i18n';

const DATE_KEYS = new Set(['date', 'from', 'to', 'opening']);
/** Format story params (amounts, dates, counts) for interpolation. Usable on server and client. */
export function fmtParamsClient(t: T, params?: Record<string, string | number>) {
  if (!params) return undefined;
  const out: Record<string, string | number> = {};
  for (const [k, v] of Object.entries(params)) {
    if (k === 'amount' && typeof v === 'number') out[k] = money(t, v);
    else if (DATE_KEYS.has(k) && typeof v === 'string') out[k] = v ? date(t, v) : '';
    else if ((k === 'n' || k === 'days') && typeof v === 'number') {
      out[k] = num(v);
      if (k === 'days') out.span = daySpan(t, v); // "350 days" reads as "11 months 20 days"
    }
    else out[k] = v;
  }
  return out;
}
