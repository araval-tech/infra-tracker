import type {Metadata} from 'next';
import {notFound} from 'next/navigation';
import {date, num, money} from '@/i18n';
import {getRailProject, getPages, getMeta} from '@/lib/data';
import {pageMeta, pageLd, describe, sentence, facets, distinctName, inPageTitles, inPageNames} from '@/lib/seo';
import {STATUS_KEYS} from '@/lib/status';
import type {RailView} from '@/lib/model-extra';
import {RailChip, railStatusKey} from '@/components/ui';
import {SrcLinks, Quote} from '@/components/evidence';
import {RailMark} from '@/components/marks';
import {OverlayMap, type LegendItem} from '@/components/project/overlay-map';
import {Share} from '@/components/project/share';
import {TenderList} from '@/components/tenders/tender-list';
import {TendersNear} from '@/components/tenders/tenders-near';
import {railHref} from '@/lib/paths';
import type {Overlay} from '@/components/map/india-map';
import {FollowRow} from '@/components/follow/feed-link';
import {TellUs} from '@/components/tellus/tell-us';
import {WhereItStands} from '@/components/rail/where-it-stands';
import {PageFrame, PageHead, KeyFacts, Section, More, Fold, Actions, FrameMap, About, NextSteps, type AnswerPart, type KeyFact} from '@/components/frame/frame';
import {stateStepData} from '@/lib/next-steps';
import RailBody, {crore, lateShort, type RailModel} from '@/views/rail-body';
import {LongTail} from '@/generated/long-tail';
import {MULTI} from '@/i18n';
import {History, type HistoryItem} from '@/components/frame/history';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {agencyOf, agencyHref} from '@/lib/firms';
import type {StepData} from '@/lib/next-steps-data';
import {newsFor} from '@/lib/news';

/** "All NHSRCL projects": the agency's page (contract 2.21). */
const agencyStep = (key: string | null | undefined): StepData[] => {
  const a = agencyOf(['rail'], key);
  return a ? [{href: agencyHref(a.slug), key: 'firms.next_agency', params: {agency: a.label}}] : [];
};

export const dynamicParams = false;
const t = pageT;

export function generateStaticParams() {
  return getPages().r.map((id) => ({id}));
}
/** Title and description from the page's own facts: status, target, cost, what it is and where. */
function seo(id: string) {
  const r = getRailProject(id);
  const name = distinctName('r', id, t.named(r.name));
  const known = r.status.key !== 'not_published';
  const what = !known ? '' : facets(['status', r.facts.target ? 'target' : null, r.cost.cost_cr ? 'cost' : null]);
  const titles = what ? [`${name}: ${what}`, `${name}: ${t('seo.facet.status')}`, name] : [t('seo.r_record', {name}), name];
  const statusWord = t('rail.status.' + r.status.key);
  const late = r.late ? lateShort(r, t) : null;
  const description = describe(`${name}: ${sentence([statusWord, late].filter(Boolean).join(t('list.comma')))}`, [
    r.what && r.where && r.states.length ? sentence(t('seo.r_what_where', {what: t.msg(r.what), where: t.msg(r.where)})) : r.what ? sentence(t.msg(r.what)) : null,
    r.facts.target && !late ? sentence(t('seo.target', {date: date(t, r.facts.target)})) : null,
    r.cost.cost_cr ? sentence(crore(t, r.cost.cost_cr)) : null,
    t('seo.tail'),
  ]);
  return {r, name, titles, description};
}

export async function generateMetadata({params}: {params: Promise<{id: string; lang?: string}>}): Promise<Metadata> {
  const {id, lang} = await params;
  pageLocale(lang);
  const {titles, description} = seo(id);
  return pageMeta({titles, description, path: railHref(id), image: 'og/rail.png', type: 'article'});
}

export default async function RailPage({params}: {params: Promise<{id: string; lang?: string}>}) {
  const {id, lang} = await params;
  pageLocale(lang);
  if (!getPages().r.includes(id)) notFound();
  const r = getRailProject(id);
  const meta = getMeta();
  const m: RailModel = {
    id,
    r,
    meta: {as_of: meta.as_of, data_mode: meta.data_mode},
    ld: pageLd({path: railHref(id), name: r.name, description: seo(id).description, crumbs: [{name: t('nav.rail'), path: '/rail/'}], about: {name: r.name, description: r.what ? t.msg(r.what) : null, region: r.states.length === 1 ? r.states[0] : null}}),
    next: [[...stateStepData(r.states[0], ['highways', 'roads', 'tenders', 'map']), ...agencyStep(r.agency)], stateStepData(r.states[0], ['rail', 'roads', 'tenders', 'map'])],
    here: here(railHref(id)),
    news: newsFor(id),
  };
  const body = <RailBody m={m} t={t} />;
  return MULTI ? (
    <LongTail kind="r" model={{...m, ld: null}} names={inPageNames(m)} titles={inPageTitles(() => seo(id).titles)}>
      {body}
    </LongTail>
  ) : (
    body
  );
}
