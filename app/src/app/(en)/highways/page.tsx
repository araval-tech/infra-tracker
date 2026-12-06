import type {Metadata} from 'next';
import Link from '@/components/link';
import {num, date, duration} from '@/i18n';
import {getBrowse, getCorridorRows, getMeta, getRoads, hasPage} from '@/lib/data';
import {pageMeta, pageLd, describe} from '@/lib/seo';
import {corridorHref, stateRoadsHref} from '@/lib/paths';
import {ArrowRight} from '@/components/icons';
import {PageFrame, PageHead, Section, NextSteps} from '@/components/frame/frame';
import {ProjectLinks, CountChips, highwaysHref} from '@/components/browse/browse';
import {NhJump} from '@/components/browse/nh-jump';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {LiveLayout} from '@/components/w2p/live-layout';
import {OpeningWindow, HubLive, type WindowRow} from '@/components/w2p/opening-window';
import {openingWindow} from '@/lib/w2p-data';
import {titleOf} from '@/lib/titles';
import {addDays} from '@/lib/format';
import type {StatusKey} from '@/lib/status';
import {BName} from '@/components/lang/official';

// Every highway project as plain links: states and NH numbers here, the projects one click further (docs/seo.md).
const t = pageT;
const dots = (xs: (string | null)[]) => xs.filter(Boolean).join(t('list.dot')) || null;
const corridors = () => getCorridorRows().filter((c) => hasPage('c', c.slug)).sort((a, b) => a.name.localeCompare(b.name));
const seo = () => {
  const b = getBrowse();
  return {titles: [t('seo.hw_title'), t('browse.hw_h1')], description: describe(t('seo.hw_description', {n: num(b.rows.length), corridors: num(corridors().length)}))};
};
export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({...seo(), path: highwaysHref()});
}

export default async function HighwaysIndex({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const b = getBrowse();
  const meta = getMeta();
  const cs = corridors();
  const noState = b.rows.filter((r) => !r.st.length);
  const roads = getRoads();
  // NH numbers with project pages; the rest come from MoRTH's list of national highways alone (no project record yet)
  const withProjects = b.nhs.filter((x) => x.n > 0);
  const noProject = b.nhs.filter((x) => !x.n);
  const topNh = [...withProjects].sort((a, x) => x.n - a.n).slice(0, 18).sort((a, x) => b.nhs.indexOf(a) - b.nhs.indexOf(x));
  const xw = cs.filter((c) => c.kind === 'expressway');
  const corridorRow = (c: (typeof cs)[number]) => (
    <li key={c.slug}>
      <Link prefetch={false} className="b-row" href={corridorHref(c.slug)}>
        <BName t={t} name={c.name} />
        <span className="b-meta">{[c.kind_label ? t.msg(c.kind_label) : null, t('search.corridor_meta', {n: c.packages})].filter(Boolean).join(t('list.dot'))}</span>
      </Link>
    </li>
  );
  // the Opening window: verified openings, NHAI's scheduled dates in the next 12 months (targets, never openings),
  // and works with no published date (scripts/prepare-w2p.mjs)
  const w = openingWindow();
  const src = (x: {label: string; url: string | null; date: string | null} | null) => (x ? [{label: x.label.split(':')[0], url: x.url, date: x.date}] : []);
  const place = (st: string | null) => (st ? t.place(st) : null);
  const tabs = [
    {
      key: 'due' as const,
      label: t('w2p.win.due'),
      n: w.due.length,
      note: t('w2p.win.due_note', {date: w.horizon ? date(t, w.horizon) : ''}),
      more: t('w2p.win.more', {n: Math.max(0, w.due.length - 8)}),
      rows: w.due.map((r): WindowRow => ({id: r.id, title: titleOf(t, r.t, r.tk), where: place(r.st), when: date(t, r.d), note: dots([t('w2p.win.target_only'), r.pct !== null ? t('card.progress', {pct: r.pct % 1 ? r.pct.toFixed(1) : r.pct.toFixed(0)}) : null]), s: r.s as StatusKey, src: src(r.src)})),
    },
    {
      key: 'opened' as const,
      label: t('w2p.win.opened'),
      n: w.opened.length,
      note: t('w2p.win.opened_note', {date: w.since ? date(t, w.since) : ''}),
      more: t('w2p.win.more', {n: Math.max(0, w.opened.length - 8)}),
      rows: w.opened.map((r): WindowRow => ({id: r.id, title: titleOf(t, r.t, r.tk), where: place(r.st), when: date(t, r.d, r.p === 'month' || r.p === 'year' ? r.p : 'day'), note: dots([r.trial ? t('w2p.win.trial') : null, r.late !== null && r.late > 30 ? t('verdict.opened_late', {duration: duration(t, addDays(r.d, -r.late), r.d, 'short', true)}) : null]), late: r.late !== null && r.late > 30, s: 'completed', src: src(r.src)})),
    },
    {
      key: 'undated' as const,
      label: t('w2p.win.undated'),
      n: w.undated.length,
      note: t('w2p.win.undated_note'),
      more: t('w2p.win.more', {n: Math.max(0, w.undated.length - 8)}),
      rows: w.undated.map((r): WindowRow => ({id: r.id, title: titleOf(t, r.t, r.tk), where: place(r.st), when: null, note: t('status_short.' + r.s), s: r.s as StatusKey, src: []})),
    },
  ];
  return (
    <PageFrame here={here('/highways/')} t={t} asOf={b.as_of || meta.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: highwaysHref(), name: t('browse.hw_h1'), description: seo().description, type: 'CollectionPage'})}>
      <LiveLayout
        kind="hub"
        head={<PageHead t={t} crumbs={[]} here={t('browse.crumb')} title={t('browse.hw_h1')} answer={[{text: t('browse.hw_answer_total', {n: b.rows.length})}, {text: t('browse.hw_answer_states', {n: b.states.length})}]} />}
        map={<HubLive name={t('browse.hw_h1')} />}
      >
        <OpeningWindow tabs={tabs} title={t('w2p.win.title')} lede={t('w2p.win.lede')} label={t('w2p.win.kicker')} />
        <nav className="b-jump" aria-label={t('browse.jump_title')} data-slot="jump">
          <CountChips
            items={[
              {key: 's', href: '#b-states', label: t('browse.by_state')},
              ...(b.nhs.length ? [{key: 'n', href: '#b-nh', label: t('browse.by_nh')}] : []),
              ...(roads.total ? [{key: 'r', href: '#b-state-roads', label: t('roads.hub_title')}] : []),
              ...(cs.length ? [{key: 'c', href: '#b-corridors', label: t('browse.corridors')}] : []),
            ]}
          />
        </nav>
        <Section id="b-states" title={t('browse.by_state')}>
          <CountChips items={b.states.map((s) => ({key: s.slug, href: highwaysHref(s.slug), label: t.place(s.name), n: s.n}))} />
        </Section>
        {b.nhs.length ? (
          <Section id="b-nh" title={t('browse.by_nh')}>
            <NhJump nhs={b.nhs.map((x) => ({nh: x.nh, slug: x.slug}))} />
            <h3 className="b-sub">{t('browse.nh_top')}</h3>
            <CountChips items={topNh.map((x) => ({key: x.slug, href: highwaysHref(x.slug), label: x.label, n: x.n}))} />
            {/* folded, not removed: every NH list stays one plain link away for people and search engines */}
            <details className="b-fold" data-slot="nh-all">
              <summary>{t('browse.nh_all', {n: withProjects.length})}</summary>
              <p className="f-small f-sec-lede">{t('browse.by_nh_note', {n: b.nh_min})}</p>
              <CountChips items={withProjects.map((x) => ({key: x.slug, href: highwaysHref(x.slug), label: x.label, n: x.n}))} />
            </details>
            {noProject.length ? (
              <details className="b-fold" data-slot="nh-none">
                <summary>{t('browse.nh_none_all', {n: noProject.length})}</summary>
                <p className="f-small f-sec-lede">{t('browse.nh_none_note')}</p>
                <CountChips items={noProject.map((x) => ({key: x.slug, href: highwaysHref(x.slug), label: x.label}))} />
              </details>
            ) : null}
          </Section>
        ) : null}
        {roads.total ? (
          <Section id="b-state-roads" title={t('roads.hub_title')}>
            <p className="f-sec-lede">{t('roads.hub_body', {n: num(roads.total)})}</p>
            <Link prefetch={false} className="go-link" href={stateRoadsHref()} data-slot="state-roads-link">
              {t('roads.hub_link')}
              <ArrowRight />
            </Link>
          </Section>
        ) : null}
        {cs.length ? (
          <Section id="b-corridors" title={t('browse.corridors')}>
            <p className="f-small f-sec-lede">{t('browse.corridors_note')}</p>
            {xw.length ? (
              <>
                <h3 className="b-sub">{t('browse.xw_title')}</h3>
                <ul className="b-list b-cols">{xw.map(corridorRow)}</ul>
              </>
            ) : null}
            <details className="b-fold" data-slot="corridors-all" open={!xw.length}>
              <summary>{t('browse.corridors_all', {n: cs.length})}</summary>
              <ul className="b-list b-cols">{cs.map(corridorRow)}</ul>
            </details>
          </Section>
        ) : null}
        {noState.length ? (
          <Section id="b-nostate" title={t('browse.no_state')}>
            <ProjectLinks rows={noState} t={t} />
          </Section>
        ) : null}
        <NextSteps t={t} items={[{href: '/', label: t('roads.next_map')}, {href: '/changes/', label: t('changes.all')}, {href: '/tenders/', label: t('roads.next_tenders')}]} />
      </LiveLayout>
    </PageFrame>
  );
}
