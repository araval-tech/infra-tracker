// /highways/state-roads/[area]/ in another language: the English page's own code with the language's strings
// (src/i18n/route.ts).
import Page, {generateMetadata as meta} from '@/app/(en)/highways/state-roads/[area]/page';
import {l10n} from '@/i18n/route';

const r = l10n({page: Page, meta, path: (p) => `/highways/state-roads/${p.area}/`, prefix: '/highways/state-roads/', key: 'area'});
export const dynamicParams = false;
export const generateStaticParams = r.params;
export const generateMetadata = r.metadata;
export default r.Page;
