import type {Metadata} from 'next';
import {pageMeta, pageLd, describe, sentence} from '@/lib/seo';
import {num, duration} from '@/i18n';
import {getMetro, getMeta, getMetroCity, hasPage} from '@/lib/data';
import {addDays} from '@/lib/format';
import type {Src} from '@/lib/model-extra';
import {MetroMark} from '@/components/marks';
import {MetroList} from '@/components/metro/metro-list';
import {PageFrame, PageHead, Section, More, Fold} from '@/components/frame/frame';
import {HubFacts} from '@/components/transit/hub-facts';
import {HubOverview, type HubRow} from '@/components/transit/hub';
import {unionBox} from '@/lib/transit';
import {metroCityHref} from '@/lib/paths';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {WithNames} from '@/components/lang/names';
import {namesFor} from '@/i18n/server';

const t = pageT;
const seo = () => {
  const m = getMetro();
  return {titles: [t('seo.metro_title'), t('metro.title')], description: m ? describe(t('seo.metro_description', {n: m.lines.length, cities: m.cities.length})) : t('metro.title')};
};
export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({...seo(), path: '/metro/'});
}

const STATUS_ORDER = ['under_construction', 'partly_open', 'fully_open', 'approved_not_started', 'awaiting_approval', 'on_hold', 'not_confirmed'];

export default async function MetroIndex({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const m = getMetro();
  const meta = getMeta();
  if (!m)
    return (
      <PageFrame here={here('/metro/')} t={t} asOf={meta.as_of} fixture={meta.data_mode === 'fixture'}>
        <PageHead t={t} crumbs={[]} title={t('metro.title')} answer={[{text: t('story.none')}]} />
      </PageFrame>
    );
  const s = m.summary;
  const n = (k: string) => s.by_status[k] ?? 0;
  const cities = [...m.cities].sort((a, b) => b.lines - a.lines || a.city.localeCompare(b.city));
  // where the statuses come from (no single link backs a count; each line's page links its own sources)
  const from: Src[] = [
    {label: t('src.metro_corp'), url: null},
    {label: t('src.pib'), url: null},
    {label: t('src.sansad'), url: null},
    {label: t('src.news'), url: null},
  ];
  const notStarted = n('approved_not_started') + n('awaiting_approval') + n('on_hold');
  const median = s.late_median ? duration(t, addDays(s.as_of, -s.late_median), s.as_of, 'obl') : null;
  // one row per city, biggest networks first, each with the box around its drawn lines (the camera's target)
  const cityRows: HubRow[] = cities.map((c) => {
    const box = hasPage('mc', c.slug) ? unionBox(getMetroCity(c.slug).lines.map((l) => l.bbox)) : null;
    return {
      key: c.slug,
      name: c.city,
      href: hasPage('mc', c.slug) ? metroCityHref(c.slug) : null,
      bbox: box,
      meta: [t('search.metro_city_meta', {n: c.lines}), c.open_km ? t(c.open_km_approx ? 'w2t.hub.running_about' : 'w2t.hub.running', {km: num(c.open_km, 0)}) : null].filter(Boolean).join(t('list.dot')),
      late: c.late ? t('search.late_count', {n: c.late}) : null,
    };
  });
  return (
    <PageFrame here={here('/metro/')} t={t} asOf={s.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: '/metro/', name: t('metro.title'), description: seo().description, type: 'CollectionPage'})}>
      <PageHead
        t={t}
        crumbs={[]}
        here={t('nav.metro')}
        mark={<MetroMark colour={null} label={t('nav.metro')} />}
        title={t('metro.title')}
        /* the tiles below carry every count: no answer line repeating them */
        answer={[]}
      />
      <HubFacts
        t={t}
        sources={from}
        facts={[
          {key: 'built', label: t('frame.rail.fact.built'), n: n('under_construction')},
          {key: 'open', label: t('frame.rail.fact.open'), n: n('fully_open'), note: n('partly_open') ? t('frame.rail.note.partly', {n: num(n('partly_open'))}) : null},
          {key: 'approved', label: t('frame.metro.fact.not_started'), n: notStarted, note: [n('awaiting_approval') ? t('frame.metro.note.awaiting', {n: num(n('awaiting_approval'))}) : null, n('not_confirmed') ? t('frame.rail.note.no_status', {n: num(n('not_confirmed'))}) : null].filter(Boolean).join(t('list.stop') + t('summary.join')) || null},
          {key: 'late', label: t('frame.rail.fact.late'), n: s.building_late, note: t('frame.metro.note.late', {n: num(s.building)}) + (median ? t('list.stop') + t('summary.join') + t('frame.metro.note.median', {duration: median}) : '')},
        ]}
      />
      {/* the national overview: point at a city and the map eases there; the list is plain links */}
      <Section id="m-cities" title={t('metro.cities_title')}>
        <HubOverview kind="metro" rows={cityRows} label={t('w2t.hub.metro_map')} hint={t('w2t.hub.hint_city')} />
      </Section>
      <Section id="m-list" title={t('frame.metro.list_title')}>
        {/* the lines' names in the page's language for the list (a client component: components/lang/names.tsx) */}
        <WithNames locale={t.locale} names={namesFor(t.locale, [...m.lines.flatMap((l) => [l.name, l.city, l.state]), ...m.cities.map((c) => c.city)])}>
        <MetroList
          asOf={s.as_of}
          statuses={STATUS_ORDER.filter((k) => s.by_status[k])}
          cities={[...m.cities].map((c) => c.city).sort()}
          rows={m.lines.map((l) => ({id: l.id, name: l.name, city: l.city, state: l.state, system: l.system, status: l.status, late: l.late, late_days: l.late_days, open_km: l.open_km, length_km: l.length_km, stations: l.stations, colour: l.colour, cost_cr: l.cost_cr, cost_scope: l.cost_scope, page: hasPage('m', l.id)}))}
        />
        </WithNames>
      </Section>
      <More t={t}>
        <Fold title={t('frame.more.notes')}>
          <ul className="f-notes">
            <li>{t('metro.intro', {lines: num(s.lines), cities: num(s.cities)})}</li>
            {s.caveat ? <li>{t('metro.late_short')}</li> : null}
            <li>{t('metro.not_drawn', {n: s.not_drawn})}</li>
            <li>{t('metro.osm_credit')}</li>
          </ul>
        </Fold>
      </More>
    </PageFrame>
  );
}
