import type {Metadata} from 'next';
import {num, date} from '@/i18n';
import {getRoads, getMeta} from '@/lib/data';
import {pageMeta, pageLd, describe} from '@/lib/seo';
import {stateRoadsHref} from '@/lib/paths';
import {PageFrame, PageHead, Section, NextSteps, type AnswerPart} from '@/components/frame/frame';
import {CountChips, highwaysHref} from '@/components/browse/browse';
import {RoadList} from '@/components/roads/road-list';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {LiveLayout} from '@/components/w2p/live-layout';
import {NhLive, type TallyItem} from '@/components/w2p/nh-live';

// State highways and city roads (contract 2.15): the searchable list of every record, then one link per state to its
// static list page, so each record can be reached without JavaScript too (docs/seo.md).
const t = pageT;
const seo = () => {
  const r = getRoads();
  return {titles: [t('roads.seo_title'), t('roads.title')], description: describe(t('roads.seo_description', {n: num(r.total), states: num(r.states.filter((s) => s.name).length)}), [t('seo.tail')])};
};
export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({...seo(), path: stateRoadsHref(), image: 'og/state-roads.png'});
}

export default async function StateRoads({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const r = getRoads();
  const meta = getMeta();
  const answer: AnswerPart[] = r.total
    ? [{text: t('roads.count', {n: r.total})}, ...(r.building ? [{text: t('browse.being_built', {n: num(r.building)})}] : []), ...(r.late ? [{text: t('browse.late', {n: num(r.late)}), tone: 'late' as const}] : []), ...(r.done ? [{text: t('browse.done', {n: num(r.done)})}] : [])]
    : [];
  const tally: TallyItem[] = [
    {key: 'all', label: t('w2p.tally.records', {n: r.total}), n: r.total},
    {key: 'built', label: t('w2p.tally.built'), n: r.building},
    {key: 'late', label: t('w2p.tally.late_any'), n: r.late, s: 'uc_late' as const},
    {key: 'done', label: t('w2p.tally.done'), n: r.done, s: 'completed' as const},
  ].filter((x) => x.key === 'all' || x.n > 0);
  if (r.mapped < r.total) tally.push({key: 'drawn', label: t('w2p.tally.drawn', {n: r.mapped}), n: r.mapped});
  return (
    <PageFrame here={here(stateRoadsHref())} t={t} asOf={r.as_of || meta.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: stateRoadsHref(), name: t('roads.h1'), description: seo().description, crumbs: [{name: t('nav.highways'), path: highwaysHref()}], type: 'CollectionPage'})}>
      <LiveLayout
        kind="state-roads"
        head={
          <>
            <PageHead t={t} crumbs={[{slug: '', name: t('nav.highways'), href: highwaysHref()}]} here={t('roads.title')} title={t('roads.h1')} answer={answer} />
            <p className="f-lead">{t('roads.lede')}</p>
            <p className="f-small f-sec-lede">{t('roads.coverage', {date: date(t, r.as_of || meta.as_of)})}</p>
          </>
        }
        map={r.total ? <NhLive ids={[]} bbox={null} name={t('roads.h1')} layers="state" tally={tally} tallyLabel={t('w2p.tally.label', {name: t('roads.title')})} /> : null}
      >
        {r.total ? (
          <>
            <RoadList states={r.states.filter((s) => s.name).map((s) => s.name!)} asOf={r.as_of} />
            <Section id="b-states" title={t('roads.by_state')}>
              <CountChips items={r.states.map((s) => ({key: s.slug, href: stateRoadsHref(s.slug), label: s.name ? t.place(s.name) : t('browse.rail_other'), n: s.n}))} />
            </Section>
          </>
        ) : (
          <p className="f-list-msg">{t('roads.none')}</p>
        )}
        <NextSteps t={t} items={[{href: highwaysHref(), label: t('roads.next_national')}, {href: '/tenders/', label: t('roads.next_tenders')}, {href: '/', label: t('roads.next_map')}]} />
      </LiveLayout>
    </PageFrame>
  );
}
