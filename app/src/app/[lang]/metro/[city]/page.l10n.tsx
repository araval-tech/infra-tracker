// /metro/[city]/ in another language: the English page's own code with the language's strings (src/i18n/route.ts).
import Page, {generateMetadata as meta} from '@/app/(en)/metro/[city]/page';
import {l10n} from '@/i18n/route';

const r = l10n({page: Page, meta, path: (p) => `/metro/${p.city}/`, prefix: '/metro/', key: 'city'});
export const dynamicParams = false;
export const generateStaticParams = r.params;
export const generateMetadata = r.metadata;
export default r.Page;
