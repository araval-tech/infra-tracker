// /builder/[slug]/ in another language: the English page's own code with the language's strings
// (src/i18n/route.ts). Only a build with every page in every language has these (SITE_HOSTING=server, our own
// server: scripts/prepare-i18n.mjs); on Cloudflare Pages the page is re-rendered in place instead, and this route
// leaves one placeholder that scripts/postbuild.mjs removes.
import Page, {generateMetadata as meta} from '@/app/(en)/builder/[slug]/page';
import {l10n} from '@/i18n/route';

const r = l10n({page: Page, meta, path: (p) => `/builder/${p.slug}/`, prefix: '/builder/', key: 'slug'});
export const dynamicParams = false;
export const generateStaticParams = r.params;
export const generateMetadata = r.metadata;
export default r.Page;
