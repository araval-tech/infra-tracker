import type {Metadata} from 'next';
import {pageMeta, pageLd, describe, sentence} from '@/lib/seo';
import {notFound} from 'next/navigation';
import {num, date} from '@/i18n';
import {getTenders, getPages, getMeta} from '@/lib/data';
import {AggCount} from '@/components/tenders/aggregator';
import {PageFrame, PageHead, AsOf, More, Fold, type AnswerPart, NextSteps} from '@/components/frame/frame';
import Link from '@/components/link';
import {stateSteps} from '@/lib/next-steps';
import {StateTenders} from '@/components/tenders/tenders-near';
import {tendersHref} from '@/lib/paths';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {HBars} from '@/components/firms/viz';
import {HubMotion} from '@/components/hubs/hub-motion';
import {WithOutage, mostlyUnread} from '@/components/tenders/outage-note';
import '@/components/hubs/hubs.css';
import '@/components/hubs/tenders.css';

export const dynamicParams = false;
const t = pageT;
export function generateStaticParams() {
  return getPages().t.map((state) => ({state}));
}
const stateOf = (slug: string) => getTenders()?.states.find((s) => s.slug === slug);
const seo = (state: string) => {
  const s = stateOf(state)!;
  return {
    titles: [t('seo.tenders_state_title', {state: s.name}), t('tenders.state_title', {state: s.name})],
    description: describe(t('seo.tenders_state_description', {live: num(s.live ?? 0), state: s.name, n: s.live ?? 0}), [(s.extended_live ?? s.extended) ? sentence(t('tenders.extended_count', {n: num(s.extended_live ?? s.extended)})) : null, t('seo.tenders_state_more')]),
  };
};
export async function generateMetadata({params}: {params: Promise<{state: string; lang?: string}>}): Promise<Metadata> {
  const {state, lang} = await params;
  pageLocale(lang);
  return pageMeta({...seo(state), path: tendersHref(state)});
}

export default async function StateTendersPage({params}: {params: Promise<{state: string; lang?: string}>}) {
  const {state, lang} = await params;
  pageLocale(lang);
  if (!getPages().t.includes(state)) notFound();
  const all = getTenders()!;
  const s = stateOf(state)!;
  const meta = getMeta();
  const live = s.live ?? 0;
  const districts = [...(s.districts ?? [])].filter((d) => d.live > 0).sort((a, x) => x.live - a.live);
  const closed = Math.max(0, s.tenders - live);
  // some of the state's tenders come from portals that are down (contract 2.29); most of them: the outage note and the
  // source line give the day they were last read; the live count is of the run date (contract 2.38, issue #65), so its
  // "as of" is the export's date
  const o = s.outage?.read ? s.outage : null;
  const out = mostlyUnread(o) ? o : null;
  const answer: AnswerPart[] = [{text: out ? t('tenders.count_read', {n: live, date: date(t, all.as_of)}) : t('tenders.count', {n: live})}, ...(closed ? [{text: t('frame.tenders.closed_recent', {n: num(closed), days: all.closed_days})}] : []), ...((s.extended_live ?? s.extended) ? [{text: t('tenders.extended_count', {n: num(s.extended_live ?? s.extended)}), tone: 'late' as const}] : [])];
  return (
    <PageFrame here={here(tendersHref(state))} t={t} asOf={all.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: tendersHref(state), name: t('tenders.state_title', {state: s.name}), description: seo(state).description, crumbs: [{name: t('nav.tenders'), path: '/tenders/'}], type: 'CollectionPage'})}>
      <PageHead t={t} crumbs={[{slug: '', name: t('nav.tenders'), href: '/tenders/'}]} here={s.name} title={t('tenders.state_title', {state: s.name})} answer={answer} />
      <HubMotion count="main .f-answer > span > span > span" />
      <WithOutage t={t} info={o}>
        <AsOf>
          {t('frame.source')}:{' '}
          <Link prefetch={false} href="/tenders/#t-portals">
            {t('frame.tenders.source')}
          </Link>
          {t('list.dot') + (out ? t('tenders.outage.last_read', {date: date(t, out.read)}) : t('frame.note.as_of', {date: date(t, all.as_of)}))}
        </AsOf>
      </WithOutage>
      {/* contract 2.45: how many of the state's live tenders came via FreeTender, and its licence */}
      {s.via_agg_live && all.aggregators?.[0] ? <AggCount n={s.via_agg_live} a={all.aggregators[0]} t={t} /> : null}
      {/* the state's own tender portal is not read (contract 2.35): the tenders here are the central portal's and the
          agencies' own sites we read, not all of the state's */}
      {s.own_portal_not_read ? (
        <p className="f-small" data-slot="own-portal">
          {t('tenders.coverage.line', {portal: s.own_portal_not_read.portal, why: t('tenders.coverage.why.' + s.own_portal_not_read.why)})}
        </p>
      ) : null}
      <section className="f-sec f-state-tenders" aria-label={t('tenders.search.label_state', {state: s.name})}>
        <StateTenders state={state} stateName={s.name} split={s.split} districts={s.districts} asOf={all.as_of} />
      </section>
      {/* where the open tenders are: the districts with the most, each a link to its list (?d=) */}
      {districts.length > 1 ? (
        <section className="f-sec" aria-label={t('hub.tenders_districts')}>
          <HBars id="c-districts" title={t('hub.tenders_districts')} rows={districts.slice(0, 10).map((d) => ({key: d.slug, label: d.name ? t.place(d.name) : t('tenders.district_unknown'), href: tendersHref(state, d.slug), value: d.live, text: num(d.live)}))} />
        </section>
      ) : null}
      <More t={t}>
        <Fold title={t('frame.more.notes')}>
          <ul className="f-notes">
            <li>{t('tenders.intro')}</li>
            <li>{t('tenders.caveat', {days: all.closed_days})}</li>
          </ul>
        </Fold>
      </More>
      <NextSteps t={t} items={[...stateSteps(t, s.name, ['tenders', 'map']), {href: '/tenders/', label: t('frame.next_tenders')}]} />
    </PageFrame>
  );
}
