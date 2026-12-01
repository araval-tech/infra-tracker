// /highways/[slug]/ in another language: the English page's own code with the language's strings (src/i18n/route.ts).
import Page, {generateMetadata as meta} from '@/app/(en)/highways/[slug]/page';
import {l10n} from '@/i18n/route';

// a state's list (/highways/gujarat/) or an NH's (/highways/nh-48/); the state & city roads hub has its own route
const r = l10n({page: Page, meta, path: (p) => `/highways/${p.slug}/`, prefix: '/highways/', key: 'slug', exclude: ['state-roads']});
export const dynamicParams = false;
export const generateStaticParams = r.params;
export const generateMetadata = r.metadata;
export default r.Page;
