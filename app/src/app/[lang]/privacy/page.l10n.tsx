// /privacy/ in another language: the English page's own code with the language's strings (src/i18n/route.ts).
import Page, {generateMetadata as meta} from '@/app/(en)/privacy/page';
import {l10n} from '@/i18n/route';

const r = l10n({page: Page, meta, path: (p) => '/privacy/'});
export const dynamicParams = false;
export const generateMetadata = r.metadata;
export default r.Page;
