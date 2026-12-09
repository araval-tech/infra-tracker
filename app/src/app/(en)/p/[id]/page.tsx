import type {Metadata} from 'next';
import {notFound} from 'next/navigation';
import {num, date, MULTI} from '@/i18n';
import {pageMeta, pageLd, describe, sentence, facets, distinctName, inPageTitles, inPageNames} from '@/lib/seo';
import {getPageIds, getProject, getMeta} from '@/lib/data';
import {projectAnswer} from '@/components/project/frame-data';
import {isThin} from '@/components/project/related';
import {relatedData} from '@/lib/related-data';
import {stateStepData} from '@/lib/next-steps';
import {feedPath} from '@/lib/feeds';
import {projectHref, corridorHref} from '@/lib/paths';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import ProjectBody, {type ProjectModel} from '@/views/project-body';
import {LongTail} from '@/generated/long-tail';
import {titleOf} from '@/lib/titles';
import {agencyOf, builderFor, agencyHref, builderHref} from '@/lib/firms';
import type {StepData} from '@/lib/next-steps-data';
import {movesFor} from '@/lib/w2p-data';
import {newsFor} from '@/lib/news';

/** "All NHAI projects": the agency's page, when it has one (contract 2.21). */
const agencyStep = (key: string | null | undefined): StepData[] => {
  const a = agencyOf(['road', 'state'], key);
  return a ? [{href: agencyHref(a.slug), key: 'firms.next_agency', params: {agency: a.label}}] : [];
};
const builderHrefFor = (id: string, name: string | null | undefined) => {
  const b = builderFor(id, name);
  return b ? builderHref(b.slug) : null;
};

export const dynamicParams = false;
const t = pageT;

export function generateStaticParams() {
  return getPageIds().map((id) => ({id}));
}

/** Title and description from what the page itself shows: the name, its NH and state, the answer line, the length. */
function seo(id: string) {
  const p = getProject(id);
  const pid = p.canonical ?? id;
  const plain = titleOf(t, p.title ?? p.name, p.title_k);
  const name = distinctName('p', pid, plain);
  const nhTag = p.nh[0] && /^\d/.test(p.nh[0]) && !new RegExp('\\b0*' + p.nh[0] + '\\b').test(plain) ? 'NH ' + p.nh[0] : null;
  const state = p.area?.state ?? null;
  const place = [p.area?.district, state].filter((x): x is string => !!x).map((x) => t.place(x)).join(t('list.comma'));
  const opened = p.lead?.kind === 'opened';
  const what = p.status === 'unknown' ? '' : facets(['status', opened ? 'opening' : (p.dates.scheduled_completion || p.ready.date) && p.status !== 'completed' ? 'completion' : null, p.cost.headline && 'cost']);
  const named = nhTag ? `${name} (${nhTag})` : name;
  const titles = what
    ? [state && !plain.includes(t.place(state)) ? `${named}, ${t.place(state)}: ${what}` : null, `${named}: ${what}`, `${name}: ${what}`, `${name}: ${t('seo.facet.status')}`, name]
    : [state && !plain.includes(t.place(state)) ? t('seo.p_record', {name: `${named}, ${t.place(state)}`}) : null, t('seo.p_record', {name: named}), t('seo.p_record', {name}), name];
  const answer = projectAnswer(p, t).parts.map((x) => x.text).join(t('list.comma'));
  const sched = p.dates.scheduled_completion?.date;
  const km = p.length_km ? Math.round(p.length_km * 10) / 10 : null;
  const paren = [nhTag, place && !name.includes(place) ? (state && name.includes(`(${t.place(state)})`) ? t.place(p.area?.district) || null : place) : null].filter(Boolean).join(', ');
  const description = describe(`${name}${paren ? ` (${paren})` : ''}: ${sentence(answer)}`, [
    km ? sentence(t('frame.list.km', {km: num(km, km % 1 ? 1 : 0)})) : null,
    p.status === 'uc_late' && sched ? sentence(t('seo.was_due', {date: date(t, sched)})) : null,
    p.older ? t('seo.p_older', {agency: p.agency_label ?? p.agency}) : null,
    t('seo.tail'),
  ]);
  return {p, pid, name, plain, state, titles, description};
}

export async function generateMetadata({params}: {params: Promise<{id: string; lang?: string}>}): Promise<Metadata> {
  const {id, lang} = await params;
  pageLocale(lang);
  const {p, pid, titles, description} = seo(id);
  return pageMeta({titles, description, path: projectHref(pid), image: p.older ? 'og/older.png' : `og/${pid}.png`, type: 'article', noindex: isThin(p)});
}

/** Everything the page body shows, worked out here at build time (the body itself reads no build files). */
function projectModel(id: string): ProjectModel {
  const p = getProject(id);
  const meta = getMeta();
  const pid = p.canonical ?? id;
  const name = titleOf(t, p.title ?? p.name, p.title_k);
  return {
    id,
    p,
    meta: {as_of: meta.as_of, data_mode: meta.data_mode},
    ld:
      id === pid
        ? pageLd({
            path: projectHref(pid),
            name,
            description: seo(id).description,
            crumbs: (p.crumbs ?? []).map((c) => ({name: c.name, path: c.page !== false ? corridorHref(c.slug) : null})),
            about: {name, alternateName: p.official && p.official !== name ? [p.official] : [], region: p.area?.state},
          })
        : null,
    related: relatedData(p),
    next: [...stateStepData(p.states?.[0], ['rail', 'roads']), ...agencyStep(p.agency)],
    builderHref: builderHrefFor(pid, p.builder?.name),
    feed: p.state_agency ? feedPath('c', pid) : null,
    here: here(projectHref(id)),
    // the living map: each moved tender's bid-deadline changes (scripts/prepare-w2p.mjs)
    news: newsFor(pid, ...(p.crumbs ?? []).map((c) => 'corridor-' + c.slug)),
    w2: {moves: movesFor((p.tenders ?? []).filter((x) => (x.ext ?? 0) > 0).map((x) => x.id))},
  };
}

export default async function ProjectPage({params}: {params: Promise<{id: string; lang?: string}>}) {
  const {id, lang} = await params;
  pageLocale(lang);
  if (!getPageIds().includes(id)) notFound();
  const m = projectModel(id);
  const body = <ProjectBody m={m} t={t} />;
  // with other languages in the build, the reader can have this page in theirs, rendered in place from `m`
  return MULTI ? (
    <LongTail kind="p" model={{...m, ld: null}} names={inPageNames(m)} titles={inPageTitles(() => seo(id).titles)}>
      {body}
    </LongTail>
  ) : (
    body
  );
}
