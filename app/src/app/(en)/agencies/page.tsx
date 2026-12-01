import type {Metadata} from 'next';
import Link from '@/components/link';
import {num, date} from '@/i18n';
import {getMeta} from '@/lib/data';
import {pageMeta, pageLd, fixedDesc} from '@/lib/seo';
import {PageFrame, PageHead, AsOf, NextSteps, More, Fold} from '@/components/frame/frame';
import {HBars, StatusBar, StatusKey, segments, SEGMENTS, type Segment} from '@/components/firms/viz';
import {TableTools} from '@/components/firms/table-tools';
import {getAgencies, agencyHref, builderHref, getBuilders, type Agency} from '@/lib/firms';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {HubMotion} from '@/components/hubs/hub-motion';
import '@/components/hubs/hubs.css';

// Every agency with a page (/agency/<slug>/), compared: one table with a row per agency (sortable, filtered by group)
// with its status split as a bar, and one chart of the share of works being built that are past the due date. The
// words are notes under them. MoRTH's older records are a note outside every figure.
const t = pageT;
const GROUPS: Agency['kind'][] = ['road', 'state', 'metro', 'rail'];
const LATE_MIN = 10; // the chart shows agencies with at least this many works being built that have a due date
const description = () => fixedDesc(t('firms.agencies_desc', {n: num(getAgencies().rows.length)}));

export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({titles: [t('firms.agencies_title'), t('firms.agencies_h1')], description: description(), path: agencyHref()});
}

const crore = (cr: number | null) => (cr ? num(Math.round(cr)) : '–');
const pctLate = (a: Agency) => (a.late.of ? Math.round((a.late.late / a.late.of) * 100) : null);

export default async function AgenciesIndex({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const A = getAgencies();
  const meta = getMeta();
  const projects = A.rows.reduce((s, a) => s + a.records, 0);
  const late = A.rows.reduce((s, a) => s + a.late.late, 0);
  const morth = A.older.morth;
  const hasBuilders = getBuilders().rows.length > 0;
  const rows = [...A.rows].sort((x, y) => y.records - x.records || x.label.localeCompare(y.label));
  const used = new Set<Segment>();
  for (const a of rows) for (const s of segments(a.by_status, a.late.late)) used.add(s.s);
  const lateRows = rows
    .filter((a) => a.late.of >= LATE_MIN)
    .sort((x, y) => (pctLate(y) ?? 0) - (pctLate(x) ?? 0) || y.late.of - x.late.of)
    .map((a) => ({key: a.slug, label: a.label, href: agencyHref(a.slug), value: pctLate(a) ?? 0, text: t('firms.v.pct_of', {pct: num(pctLate(a) ?? 0), late: num(a.late.late), of: num(a.late.of)}), tone: 'late' as const, attrs: {'data-row': '', 'data-kind': a.kind, 'data-q': a.label + ' ' + a.long}}));
  const cols: {key: string; label: string}[] = [
    {key: 'records', label: t('firms.v.col_projects')},
    {key: 'building', label: t('firms.v.col_building')},
    {key: 'late', label: t('firms.v.col_late')},
    {key: 'late_pct', label: t('firms.v.col_late_pct')},
    {key: 'done', label: t('firms.v.col_done')},
    {key: 'cancelled', label: t('firms.v.col_cancelled')},
    {key: 'km', label: t('firms.v.col_km')},
    {key: 'cost', label: t('firms.v.col_cost')},
  ];
  const val = (a: Agency, k: string): number | null =>
    k === 'records' ? a.records : k === 'building' ? a.by_status.building ?? 0 : k === 'late' ? a.late.late : k === 'late_pct' ? pctLate(a) : k === 'done' ? a.by_status.done ?? 0 : k === 'cancelled' ? a.by_status.cancelled ?? 0 : k === 'km' ? a.km.km : a.cost.cr;
  return (
    <PageFrame here={here(agencyHref())} t={t} asOf={A.as_of || meta.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: agencyHref(), name: t('firms.agencies_h1'), description: description(), type: 'CollectionPage'})}>
      <PageHead
        t={t}
        crumbs={[]}
        here={t('firms.nav_agencies')}
        title={t('firms.agencies_h1')}
        answer={[{text: t('firms.agencies_count', {n: A.rows.length})}, {text: t('firms.projects', {n: projects})}, ...(late ? [{text: t('browse.late', {n: num(late)}), tone: 'late' as const}] : [])]}
      />
      <HubMotion count="main .f-answer > span > span > span" />
      <AsOf>{t('browse.list_note', {date: date(t, A.as_of)})}</AsOf>
      <div id="agencies-scope">
        <TableTools table="agencies-table" scope="agencies-scope" total={rows.length} label={t('firms.v.filters_label')} search searchLabel={t('w2h.tbl.agency_search')} searchPh={t('w2h.tbl.agency_ph')} kinds={GROUPS.filter((g) => rows.some((a) => a.kind === g)).map((g) => ({value: g, label: t('firms.group_' + g)}))} />
        <div className="fv-grid">
          <HBars
            id="late-share"
            title={t('firms.v.late_chart')}
            rows={lateRows}
            max={100}
            scale="pct"
            note={t('firms.v.late_chart_note', {min: num(LATE_MIN)})}
          />
        </div>
        <section className="f-sec" aria-labelledby="s-table" data-slot="agencies-table">
          <h2 id="s-table">{t('firms.v.col_agency')}</h2>
          <StatusKey t={t} segs={SEGMENTS.filter((s) => used.has(s))} />
          <div className="fv-scroll" role="region" tabIndex={0} aria-label={t('firms.v.table_scroll', {name: t('firms.v.col_agency')})}>
            <table className="fv-table" id="agencies-table">
              <thead>
                <tr>
                  <th scope="col" data-key="name" aria-sort="none">
                    <button type="button" className="fv-sort">
                      {t('firms.v.col_agency')}
                    </button>
                  </th>
                  {cols.map((c) => (
                    <th key={c.key} scope="col" data-key={c.key} aria-sort={c.key === 'records' ? 'descending' : 'none'}>
                      <button type="button" className="fv-sort">
                        {c.label}
                      </button>
                    </th>
                  ))}
                  <th scope="col" className="fv-wide">
                    {t('firms.v.col_status')}
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((a) => {
                  const attrs: Record<string, string> = {};
                  for (const c of cols) attrs['data-v-' + c.key] = String(Math.round(val(a, c.key) ?? -1));
                  const p = pctLate(a);
                  return (
                    <tr key={a.slug} data-row="" data-kind={a.kind} data-q={a.label + ' ' + a.long} {...attrs}>
                      <td>
                        <Link prefetch={false} href={agencyHref(a.slug)}>
                          {a.label}
                        </Link>
                        {a.label !== a.long ? <span className="fv-sub">{a.long}</span> : null}
                      </td>
                      <td>{num(a.records)}</td>
                      <td>{num(a.by_status.building ?? 0)}</td>
                      <td className={a.late.late ? 'is-late' : undefined}>{num(a.late.late)}</td>
                      <td className={p ? 'is-late' : undefined}>{p === null ? '–' : num(p) + '%'}</td>
                      <td>{num(a.by_status.done ?? 0)}</td>
                      <td>{num(a.by_status.cancelled ?? 0)}</td>
                      <td>{a.km.km ? num(a.km.km) : '–'}</td>
                      <td>{crore(a.cost.cr)}</td>
                      <td className="fv-wide">
                        <StatusBar t={t} segs={segments(a.by_status, a.late.late)} thin />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="fv-note">{t('firms.v.sort_hint')}</p>
          {morth ? (
            <p className="fv-note" data-slot="older-morth">
              {t('firms.older', {n: num(morth.records), from: morth.from, to: morth.to})}{' '}
              <Link prefetch={false} href="/highways/">
                {t('browse.footer_link')}
              </Link>
            </p>
          ) : null}
        </section>
      </div>
      <More t={t}>
        <Fold title={t('frame.more.notes')}>
          <ul className="f-notes">
            <li>{t('firms.agencies_lede')}</li>
            <li>{t('firms.v.late_chart_note', {min: num(LATE_MIN)})}</li>
          </ul>
        </Fold>
      </More>
      <NextSteps t={t} items={[hasBuilders ? {href: builderHref(), label: t('firms.next_builders')} : null, {href: '/highways/', label: t('browse.footer_link')}, {href: '/metro/', label: t('nav.metro')}, {href: '/rail/', label: t('nav.rail')}]} />
    </PageFrame>
  );
}
