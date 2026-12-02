export const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? '';
/** the public repository (the footer, the About page's "Contribute") */
export const REPO_URL = 'https://github.com/araval-tech/infra-tracker';
export const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL ?? '').replace(/\/$/, '');

/** Path for a static asset or data file, honouring the base path. */
export const asset = (p: string) => `${BASE}/${p.replace(/^\//, '')}`;
/** The words for a record with no page of its own: in a preview build most pages are left out; in the full build only
 *  the projects that a register lists and nothing else describes. */
export const NO_PAGE = process.env.NEXT_PUBLIC_PREVIEW ? 'search.not_in_preview' : 'search.list_only';
export const projectHref = (id: string) => `/p/${id}/`;
export const placeHref = (t: string, n: string) => `/?place=${encodeURIComponent(t + ':' + n)}`;
export const corridorHref = (slug: string) => `/c/${slug}/`;
export const metroHref = (id: string) => `/m/${id}/`;
export const metroCityHref = (slug: string) => `/metro/${slug}/`;
export const railHref = (id: string) => `/r/${id}/`;
export const tendersHref = (state?: string, district?: string) => (state ? `/tenders/${state}/` + (district ? `?d=${encodeURIComponent(district)}` : '') : '/tenders/');
/** state highways and city roads: the hub, one state's list, one record */
export const stateRoadsHref = (slug?: string) => (slug ? `/highways/state-roads/${slug}/` : '/highways/state-roads/');
export const roadHref = (id: string) => `/s/${id}/`;
/** one state's hub: its highways, expressways, state and city roads, rail, metro and tenders together */
export const stateHref = (slug?: string) => (slug ? `/state/${slug}/` : '/state/');
export const slugOf = (s: string) => s.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/&/g, ' and ').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
export const glossaryHref = (key?: string) => '/glossary/' + (key ? '#term-' + key.toLowerCase().replace(/_/g, '-') : '');
