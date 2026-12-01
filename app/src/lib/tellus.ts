// "Tell us": where a reader's report goes. The ONE place that decides it is the build-time variable
// NEXT_PUBLIC_TELLUS_TARGET (inlined by `next build`; see app/TELLUS.md):
//   unset                     -> "/api/tellus" (the site's own Pages Function, POST JSON)
//   "/path" or "https://…"    -> POST JSON there (a relative path is on this site's origin)
//   "mailto:<address>"        -> open the reader's e-mail app with the report filled in
//   "" | "off" | "none"       -> no form at all
// Anything else also hides the form (a typo never sends reports somewhere unexpected).
export const TELLUS_DEFAULT = '/api/tellus';
const RAW = process.env.NEXT_PUBLIC_TELLUS_TARGET;

export type TellusMode = {kind: 'post'; url: string} | {kind: 'mailto'; address: string} | {kind: 'off'};

export function tellusMode(raw: string | undefined = RAW): TellusMode {
  const v = (raw === undefined ? TELLUS_DEFAULT : raw).trim();
  if (!v || v === 'off' || v === 'none') return {kind: 'off'};
  if (/^mailto:/i.test(v)) {
    const address = v.slice(7).split('?')[0];
    return /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(address) ? {kind: 'mailto', address} : {kind: 'off'};
  }
  if (v.startsWith('/') && !v.startsWith('//')) return {kind: 'post', url: v};
  if (/^https:\/\/[^\s/]+/i.test(v) || /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?\//i.test(v)) return {kind: 'post', url: v};
  return {kind: 'off'};
}

export const TELLUS_KINDS = ['open', 'stopped', 'finished', 'location', 'other'] as const;
export type TellusKind = (typeof TELLUS_KINDS)[number];
export const TEXT_MAX = 500;
export const LINK_MAX = 500;

/** The request body of POST /api/tellus: exactly these keys (the endpoint rejects any other). */
export type TellusPayload = {
  page_id: string;
  page_url: string;
  kind: TellusKind;
  since: string | null;
  link: string | null;
  text: string;
  data_date: string;
};

export const codePoints = (s: string) => [...s].length;

/** A link the endpoint accepts: http(s), a host, no spaces, no user:password, at most 500 characters. */
export function validLink(s: string): boolean {
  if (!s || /\s/.test(s) || codePoints(s) > LINK_MAX) return false;
  try {
    const u = new URL(s);
    return (u.protocol === 'http:' || u.protocol === 'https:') && !!u.hostname && !u.username && !u.password;
  } catch {
    return false;
  }
}

// The mailto body is also a small machine format: `tracker reports import` (src/infra_tracker/reports_inbox.py,
// parse_mail_body) reads these labels back, so they stay in English and in this order (documented in app/TELLUS.md).
export const MAIL_LABELS = {what: 'What I saw', since: 'Since', link: 'Link', details: 'Details', page: 'Page', pageId: 'Page id', kind: 'Kind', dataDate: 'Data date', notGiven: 'not given'};
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export function mailtoUrl(address: string, subject: string, p: TellusPayload, kindLabel: string, pageHref: string): string {
  const L = MAIL_LABELS;
  const since = p.since ? `${MONTHS[Number(p.since.slice(5, 7)) - 1]} ${p.since.slice(0, 4)}` : L.notGiven;
  const body = [
    `${L.what}: ${kindLabel}`,
    `${L.since}: ${since}`,
    `${L.link}: ${p.link ?? L.notGiven}`,
    `${L.details}:`,
    p.text || '',
    '',
    '--',
    `${L.page}: ${pageHref}`,
    `${L.pageId}: ${p.page_id}`,
    `${L.kind}: ${p.kind}`,
    `${L.dataDate}: ${p.data_date}`,
  ].join('\r\n');
  return `mailto:${address}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
}
