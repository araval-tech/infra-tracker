import type {Metadata} from 'next';
import {notFound} from 'next/navigation';
import {list, MULTI} from '@/i18n';
import {getMeta} from '@/lib/data';
import {pageMeta, pageLd, describe, inPageTitles, inPageNames} from '@/lib/seo';
import {getBuilders, getBuilder, getAgencies, builderHref, bucketParts, type Builder} from '@/lib/firms';
import {getHub} from '@/lib/hub';
import {newsForBuilder} from '@/lib/news';
import {slugOf, stateHref} from '@/lib/paths';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import BuilderBody, {type BuilderModel} from '@/views/builder-body';
import {LongTail} from '@/generated/long-tail';

// One builder (contract 2.21, builders_export.py): the page body is src/views/builder-body.tsx. No copy per language
// (firm names are the content; docs/i18n/site.md): with other languages in the build, the header's language choice
// renders the body again in the reader's language, in place, from the model (components/lang/long-tail.tsx).
export const dynamicParams = false;
const t = pageT;

export function generateStaticParams() {
  // an export without builder data still needs one path: a placeholder 404 that scripts/postbuild.mjs removes
  const rows = getBuilders().rows.map((b) => ({slug: b.slug}));
  return rows.length ? rows : [{slug: '_none'}];
}

const agencyLabel = (k: string) => getAgencies().rows.find((r) => r.slug === k)?.label ?? k;
function seo(b: Builder) {
  const parts = [t('firms.contracts', {n: b.contracts}), ...bucketParts(t, b.by_status, ['building', 'done'])];
  return {
    titles: [t('firms.builder_title', {name: b.name}), t('firms.builder_title_short', {name: b.name}), b.name],
    description: describe(t('firms.builder_desc', {name: b.name, parts: list(t, parts), agencies: list(t, b.agencies.slice(0, 3).map((a) => agencyLabel(a.key)))})),
  };
}

export async function generateMetadata({params}: {params: Promise<{slug: string; lang?: string}>}): Promise<Metadata> {
  const {slug, lang} = await params;
  pageLocale(lang);
  const b = getBuilder(slug);
  if (!b) return {};
  return pageMeta({...seo(b), path: builderHref(slug)});
}

/** Everything the page body shows, worked out here at build time (the body itself reads no build files). */
function builderModel(b: Builder): BuilderModel {
  const B = getBuilders();
  const meta = getMeta();
  const keys = new Set([...b.agencies.map((a) => a.key), ...b.items.map((i) => i.agency)]);
  const agencies = Object.fromEntries(getAgencies().rows.filter((a) => keys.has(a.slug)).map((a) => [a.slug, a.label]));
  const states = Object.fromEntries(
    b.states.map((s) => {
      const sl = slugOf(s.name);
      return [s.name, getHub(sl)?.total ? stateHref(sl) : null];
    }),
  );
  const srcKeys = new Set([...b.sources, ...b.items.map((i) => i.src)]);
  const partners = new Set(b.items.flatMap((i) => i.partners));
  return {
    b,
    sources: Object.fromEntries(Object.entries(B.sources).filter(([k]) => srcKeys.has(k))),
    names: Object.fromEntries(Object.entries(B.names).filter(([k]) => partners.has(k))),
    settings: B.settings,
    asOf: B.as_of,
    agencies,
    states,
    meta: {as_of: meta.as_of, data_mode: meta.data_mode},
    ld: pageLd({path: builderHref(b.slug), name: b.name, description: seo(b).description, crumbs: [{name: t('firms.nav_builders'), path: builderHref()}], type: 'CollectionPage'}),
    here: here(builderHref(b.slug)),
    news: newsForBuilder(b.slug),
  };
}

export default async function BuilderPage({params}: {params: Promise<{slug: string; lang?: string}>}) {
  const {slug, lang} = await params;
  pageLocale(lang);
  const b = getBuilder(slug);
  if (!b) notFound();
  const m = builderModel(b);
  const body = <BuilderBody m={m} t={t} />;
  return MULTI ? (
    <LongTail kind="builder" model={{...m, ld: null}} names={inPageNames(m)} titles={inPageTitles(() => seo(b).titles)}>
      {body}
    </LongTail>
  ) : (
    body
  );
}
