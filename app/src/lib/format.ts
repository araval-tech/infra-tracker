// Locale-aware formatting shared by the app and the build scripts (Node runs this file with type stripping,
// so keep it to erasable TypeScript: no enums, no namespaces, no imports).

export type Precision = 'day' | 'month' | 'datetime' | 'year';

const MONTHS_EN = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** Indian digit grouping: 12,34,56,789. */
export function groupIndian(n: number, decimals = 0): string {
  const neg = n < 0;
  const fixed = Math.abs(n).toFixed(decimals);
  const [int, frac] = fixed.split('.');
  let head = int;
  let tail = '';
  if (int.length > 3) {
    tail = ',' + int.slice(-3);
    head = int.slice(0, -3);
    head = head.replace(/\B(?=(\d{2})+(?!\d))/g, ',');
  }
  return (neg ? '−' : '') + head + tail + (frac ? '.' + frac : '');
}

export type MoneyParts = {value: string; unit: 'crore' | 'lakh' | 'rupees'};

/** Whole rupees -> ₹ crore (2 dp) at ₹1 crore and above, ₹ lakh (2 dp) at ₹1 lakh and above. */
export function moneyParts(inr: number): MoneyParts {
  const abs = Math.abs(inr);
  if (abs >= 1e7) return {value: groupIndian(inr / 1e7, 2), unit: 'crore'};
  if (abs >= 1e5) return {value: groupIndian(inr / 1e5, 2), unit: 'lakh'};
  return {value: groupIndian(inr, 0), unit: 'rupees'};
}

/** Short headline form: ₹2,151 crore (no decimals above ₹100 crore). */
export function moneyShortParts(inr: number): MoneyParts {
  const abs = Math.abs(inr);
  if (abs >= 1e9) return {value: groupIndian(inr / 1e7, 0), unit: 'crore'};
  return moneyParts(inr);
}

/** Parse an ISO date (YYYY, YYYY-MM, YYYY-MM-DD, YYYY-MM-DDTHH:MM) into parts. */
export function parseIso(s: string | null | undefined): {y: number; m: number | null; d: number | null; precision: Precision} | null {
  if (!s) return null;
  const m = /^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?(T\d{2}:\d{2})?/.exec(s);
  if (!m) return null;
  const y = Number(m[1]);
  const mo = m[2] ? Number(m[2]) : null;
  const d = m[3] ? Number(m[3]) : null;
  return {y, m: mo, d, precision: m[4] ? 'datetime' : d ? 'day' : mo ? 'month' : 'year'};
}

/** DD-MMM-YYYY, MMM-YYYY for month precision. Month names come from the locale's list. */
export function formatDate(s: string | null | undefined, months: string[] = MONTHS_EN, precision?: Precision): string {
  const p = parseIso(s);
  if (!p) return '';
  const prec = precision ?? p.precision;
  if (prec === 'year' || p.m === null) return String(p.y);
  const mon = months[p.m - 1];
  if (prec === 'month' || p.d === null) return `${mon}-${p.y}`;
  return `${String(p.d).padStart(2, '0')}-${mon}-${p.y}`;
}

export function toUtcDay(s: string): number {
  const p = parseIso(s);
  if (!p) return NaN;
  return Date.UTC(p.y, (p.m ?? 1) - 1, p.d ?? 1);
}

export function daysBetween(a: string, b: string): number {
  return Math.round((toUtcDay(b) - toUtcDay(a)) / 86400000);
}

/** Calendar years + months from a to b (b later). */
export function yearsMonths(a: string, b: string): {years: number; months: number; days: number} {
  const pa = parseIso(a)!;
  const pb = parseIso(b)!;
  let months = (pb.y - pa.y) * 12 + ((pb.m ?? 1) - (pa.m ?? 1));
  if ((pb.d ?? 1) < (pa.d ?? 1)) months -= 1;
  const days = daysBetween(a, b);
  return {years: Math.floor(months / 12), months: months % 12, days};
}

/** Like yearsMonths, to the nearest month ("about 2 years and 11 months"): for a delay that has ended (an opening). */
export function yearsMonthsRounded(a: string, b: string): {years: number; months: number; days: number} {
  const pa = parseIso(a)!;
  const pb = parseIso(b)!;
  let months = (pb.y - pa.y) * 12 + ((pb.m ?? 1) - (pa.m ?? 1));
  if ((pb.d ?? 1) < (pa.d ?? 1)) months -= 1;
  const y = pa.y + Math.floor(((pa.m ?? 1) - 1 + months) / 12);
  const m = (((pa.m ?? 1) - 1 + months) % 12) + 1;
  const d = Math.min(pa.d ?? 1, 28);
  const anchor = `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
  if (daysBetween(anchor, b) >= 15) months += 1;
  return {years: Math.floor(months / 12), months: months % 12, days: daysBetween(a, b)};
}

export function addDays(iso: string, n: number): string {
  const t = new Date(toUtcDay(iso) + n * 86400000);
  return t.toISOString().slice(0, 10);
}

// Event titles stored by the backend keep the status words of the day they were recorded ("Status changed from
// “Under construction” to “Completed”", "Sanctioned by the Union Cabinet"). These are our own words, not a source's
// quote, so they are shown in today's plain words. Source titles and quotes are never passed through this.
const OLD_LABELS: [string, string][] = [
  ['Under construction, late', 'Being built · late'],
  ['Under construction, on time', 'Being built · on time'],
  ['Open to traffic, final completion pending', 'Open, some work left'],
  ['Builder chosen, work not started', 'Builder chosen, not started'],
  ['Approved, builder not chosen yet', 'Approved, no builder yet'],
  ['Sanctioned, start of work not reported', 'Approved, no work reported yet'],
  ['Sanctioned, work not started', 'Approved, not started'],
  ['Work done, not marked complete', 'Work done, awaiting sign-off'],
  ['Contract terminated', 'Contract cancelled'],
  ['Status not published', 'No status given'],
  ['Status not confirmed', 'No status given'],
  ['Partly commissioned', 'Partly open'],
  ['Under construction', 'Being built'],
  ['Commissioned', 'Open'],
  ['Completed', 'Done'],
];
/** 640 -> "1 year and 9 months"; 40 -> "1 month"; 12 -> "12 days" (the backend's plain.human_days). */
export function movedBy(days: number): string {
  const y = Math.floor(days / 365);
  const m = Math.floor((days % 365) / 30);
  const parts = [y ? `${y} year${y === 1 ? '' : 's'}` : '', m ? `${m} month${m === 1 ? '' : 's'}` : ''].filter(Boolean);
  return parts.length ? parts.join(' and ') : `${days} day${days === 1 ? '' : 's'}`;
}
export function plainTitle(s: string | null | undefined): string {
  let out = String(s ?? '');
  for (const [a, b] of OLD_LABELS) out = out.split('“' + a + '”').join('“' + b + '”');
  return out
    .replace(/^Sanctioned by /, 'Approved by ')
    .replace(/^Sanctioned cost /, 'Approved cost ')
    .replace(/ reported commissioned$/, ' reported open')
    .replace(/^Start date \(appointed date\)/, 'Work start date')
    // history lines stored before the wording changed: "(+640 days)" -> "(1 year and 9 months later)"
    .replace(/\(([+-])(\d+) days\)/, (_m, sign, d) => `(${movedBy(Number(d))} ${sign === '-' ? 'earlier' : 'later'})`)
    .replace(/^(?:status|reported) under construction(: )?/i, (_m, c) => (c ? 'Being built: ' : 'Reported being built'));
}
