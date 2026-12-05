// /builders/ in another language: the English page's own code with the language's strings (src/i18n/route.ts). Only a
// build with every page in every language has it (SITE_HOSTING=server, our own server: scripts/prepare-i18n.mjs); on
// Cloudflare Pages the page is re-rendered in place instead.
import Page, {generateMetadata as meta} from '@/app/(en)/builders/page';
import {l10n} from '@/i18n/route';

const r = l10n({page: Page, meta, path: () => '/builders/'});
export const dynamicParams = false;
export const generateMetadata = r.metadata;
export default r.Page;
