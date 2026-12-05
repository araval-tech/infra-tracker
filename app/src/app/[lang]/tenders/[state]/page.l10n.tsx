// /tenders/[state]/ in another language: the English page's own code with the language's strings (src/i18n/route.ts).
import Page, {generateMetadata as meta} from '@/app/(en)/tenders/[state]/page';
import {l10n} from '@/i18n/route';

// the tender detail page /tenders/t/ has its own route (in a build with every page in every language)
const r = l10n({page: Page, meta, path: (p) => `/tenders/${p.state}/`, prefix: '/tenders/', key: 'state', exclude: ['t']});
export const dynamicParams = false;
export const generateStaticParams = r.params;
export const generateMetadata = r.metadata;
export default r.Page;
