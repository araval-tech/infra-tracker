import type {Metadata} from 'next';
import {num} from '@/i18n';
import {getRail, getMeta, getBrowse} from '@/lib/data';
import {railStateHref} from '@/components/browse/browse';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {pageMeta, pageLd, describe, sentence} from '@/lib/seo';
import type {Src} from '@/lib/model-extra';
import {RailList} from '@/components/rail/rail-list';
import {RailMark} from '@/components/marks';
import {PageFrame, PageHead, Section, More, Fold} from '@/components/frame/frame';
import {HubFacts} from '@/components/transit/hub-facts';
import {HubOverview, type HubRow} from '@/components/transit/hub';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';

const t = pageT;
const seo = () => {
  const r = getRail();
  return {titles: [t('seo.rail_title'), t('rail.title')], description: r ? describe(t('rail.intro', {n: num(r.summary.projects)})) : t('rail.title')};
};
export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({...seo(), path: '/rail/', image: 'og/rail.png'});
}
const ORDER = ['under_construction', 'partly_commissioned', 'commissioned', 'sanctioned', 'sanctioned_not_started', 'dpr', 'survey', 'announced', 'dropped', 'not_published'];

export default async function RailIndex({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const r = getRail();
  const meta = getMeta();
  if (!r)
    return (
      <PageFrame here={here('/rail/')} t={t} asOf={meta.as_of} fixture={meta.data_mode === 'fixture'}>
        <PageHead t={t} crumbs={[]} title={t('rail.title')} answer={[{text: t('home.layer.rail_soon')}]} />
      </PageFrame>
    );
  const s = r.summary;
  const browse = getBrowse();
  const n = (k: string) => s.by_status[k] ?? 0;
  const kinds = Object.fromEntries(s.kinds.map((k) => [k.key, k.label]));
  const states = s.states.map((x) => x.name).filter(Boolean).sort();
  // where the counts come from (the backend's rail sources publish no single link for a count)
  const from: Src[] = [
    {label: t('src.rail_pib'), url: null},
    {label: t('src.rail_sansad'), url: null},
  ];
  const approved = n('sanctioned') + n('sanctioned_not_started');
  // announced or at project-report stage: not approved yet
  const early = n('dpr') + n('announced');
  // listed among the surveys taken up (status survey, 06-Dec-2026): not a work, not approved
  const survey = n('survey');
  // one row per state (most projects first): what is being built and how much is late, the state's box for the camera
  // (public/geo/states.json, the same file the map's state labels use)
  const boxes = new Map<string, [number, number, number, number]>();
  try {
    for (const x of JSON.parse(readFileSync(join(process.cwd(), 'public/geo/states.json'), 'utf8')) as {name: string; bbox: [number, number, number, number]}[]) boxes.set(x.name, x.bbox);
  } catch {}
  const byName = new Map(s.states.map((x) => [x.name, x]));
  const stateRows: HubRow[] = [...browse.rail.states]
    .sort((a, b) => Number(!a.name) - Number(!b.name) || b.n - a.n || (a.name ?? '').localeCompare(b.name ?? ''))
    .map((x) => {
      const st = x.name ? byName.get(x.name) : null;
      const built = st?.by_status.under_construction ?? 0;
      return {
        key: x.slug,
        name: x.name ? t.place(x.name) : t('browse.rail_other'),
        href: railStateHref(x.slug),
        bbox: x.name ? boxes.get(x.name) ?? null : null,
        meta: [t('w2t.hub.projects', {n: x.n, count: num(x.n)}), built ? t('browse.being_built', {n: num(built)}) : null].filter(Boolean).join(t('list.dot')),
        late: st?.late ? t('browse.late', {n: num(st.late)}) : null,
        state: x.name,
      };
    });
  return (
    <PageFrame here={here('/rail/')} t={t} asOf={s.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: '/rail/', name: t('rail.title'), description: seo().description, type: 'CollectionPage'})}>
      <PageHead
        t={t}
        crumbs={[]}
        here={t('nav.rail')}
        mark={<RailMark label={t('nav.rail')} />}
        title={t('rail.title')}
        /* the tiles below carry every count: no answer line repeating them */
        answer={[]}
      />
      <HubFacts
        t={t}
        sources={from}
        facts={[
          {key: 'built', label: t('frame.rail.fact.built'), n: n('under_construction')},
          {key: 'open', label: t('frame.rail.fact.open'), n: n('commissioned'), note: n('partly_commissioned') ? t('frame.rail.note.partly', {n: num(n('partly_commissioned'))}) : null},
          {key: 'approved', label: t('frame.rail.fact.approved'), n: approved, note: [early ? t('frame.rail.note.early', {n: num(early)}) : null, survey ? t('frame.rail.note.survey', {n: num(survey)}) : null, n('not_published') ? t('frame.rail.note.no_status', {n: num(n('not_published'))}) : null].filter(Boolean).join(t('list.stop') + t('summary.join')) || null},
          {key: 'late', label: t('frame.rail.fact.late'), n: s.late, note: t('frame.rail.note.late', {n: num(s.with_target)}) + t('list.stop') + t('summary.join') + t('frame.rail.note.no_target', {n: num(s.projects - s.with_target)})},
        ]}
      />
      {/* the national overview: point at a state and the map eases there, its edges lit; the list is plain links */}
      {stateRows.length ? (
        <Section id="r-states" title={t('browse.rail_by_state')}>
          <HubOverview kind="rail" rows={stateRows} label={t('w2t.hub.rail_map')} hint={t('w2t.hub.hint_state')} />
        </Section>
      ) : null}
      <Section id="r-list" title={t('rail.list_title')}>
        <RailList states={states} statuses={ORDER.filter((k) => s.by_status[k])} asOf={s.as_of} kinds={kinds} />
      </Section>
      <More t={t}>
        <Fold title={t('frame.more.notes')}>
          <ul className="f-notes">
            <li>{t('frame.rail.sources')}</li>
            <li>{t('rail.no_line_n', {n: num(s.geometry.none ?? 0)})}</li>
            {s.attribution.map((a) => (
              <li key={a}>{a}</li>
            ))}
          </ul>
        </Fold>
      </More>
    </PageFrame>
  );
}
