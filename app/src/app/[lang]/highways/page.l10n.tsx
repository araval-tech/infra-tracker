// /highways/ in another language: the English page's own code with the language's strings (src/i18n/route.ts).
import Page, {generateMetadata as meta} from '@/app/(en)/highways/page';
import {l10n} from '@/i18n/route';

const r = l10n({page: Page, meta, path: (p) => '/highways/'});
export const dynamicParams = false;
export const generateMetadata = r.metadata;
export default r.Page;
