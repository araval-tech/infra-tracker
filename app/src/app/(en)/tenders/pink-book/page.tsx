import type {Metadata} from 'next';
import {pageMeta, pageLd, describe} from '@/lib/seo';
import {num, money, date} from '@/i18n';
import type {T} from '@/i18n';
import {getPinkBook, getMeta, getTenders, getSummary} from '@/lib/data';
import {PageFrame, PageHead, AsOf, Section, More, Fold, NextSteps} from '@/components/frame/frame';
import {PinkBookList, PbLink} from '@/components/tenders/pinkbook';
import {PB_LIST_ID as LIST_ID, unitName, headName} from '@/lib/pinkbook';
import type {PinkBookMoney, PinkBookSummary} from '@/lib/model-extra';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import '@/components/firms/viz.css';
import '@/components/tenders/pinkbook.css';

// The Railway Board's Pink Book 2024-25 (contract 2.46): the works it sanctions, reachable from /tenders/. Numbers
// first: the works that need attention, then the whole book, then the zonal railways and the kinds of work; every
// number opens the list below filtered to the works behind it (components/tenders/pinkbook.tsx, the state in the URL).
// The source is credited at the top and every work links its zone's PDF at its page.
const t = pageT;
const PATH = '/tenders/pink-book/';
const crore = (cr: number | null | undefined) => (cr === null || cr === undefined ? '' : money(t, cr * 1e7, true));
const tableCr = (cr: number) => num(cr, 0);

function seo(pb: PinkBookSummary | null) {
  if (!pb) return {titles: [t('pinkbook.title')], description: t('pinkbook.empty')};
  return {
    titles: [t('pinkbook.seo_title', {year: pb.year}), t('pinkbook.title')],
    description: describe(t('pinkbook.seo_description', {n: num(pb.totals.works), year: pb.year})),
  };
}
export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  const pb = getPinkBook();
  return pageMeta({...seo(pb), path: PATH, noindex: !pb});
}

/** One tile: a label, the number (it opens the works behind it), a note. */
function Tile({label, value, note, to, tone, k}: {label: string; value: string; note?: string | null; to: Parameters<typeof PbLink>[0]['to']; tone?: 'late' | 'warn'; k: string}) {
  return (
    <li className="pb-tile" data-tile={k} data-tone={tone}>
      <PbLink to={to} className="pb-tile-link">
        <span className="pb-tile-label">{label}</span>
        <span className="pb-tile-val">{value}</span>
        {note ? <span className="pb-tile-note">{note}</span> : null}
      </PbLink>
    </li>
  );
}

/** Counts and money of one group (a railway, a kind of work); every cell opens its works. */
function MoneyTable({rows, first, to, t, outlayYear, book}: {rows: (PinkBookMoney & {key: string; label: string; url?: string})[]; first: string; to: (key: string) => {zone?: string; head?: string}; t: T; outlayYear: string; book?: boolean}) {
  return (
    <div className="fv-scroll pb-table" tabIndex={0} role="region" aria-label={first}>
      <table className="fv-table">
        <thead>
          <tr>
            <th scope="col">{first}</th>
            <th scope="col">{t('pinkbook.col.works')}</th>
            <th scope="col">{t('pinkbook.col.cost')}</th>
            <th scope="col">{t('pinkbook.col.spent')}</th>
            <th scope="col">{t('pinkbook.col.outlay', {year: outlayYear})}</th>
            <th scope="col">{t('pinkbook.col.over')}</th>
            {book ? <th scope="col">{t('pinkbook.book')}</th> : null}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <th scope="row">
                <PbLink to={to(r.key)}>{r.label}</PbLink>
              </th>
              <td>
                <PbLink to={{...to(r.key), sort: 'book'}}>{num(r.works)}</PbLink>
              </td>
              <td>
                <PbLink to={{...to(r.key), sort: 'cost'}}>{tableCr(r.sanctioned_cr)}</PbLink>
              </td>
              <td>
                <PbLink to={{...to(r.key), sort: 'spent'}}>{tableCr(r.spent_cr)}</PbLink>
              </td>
              <td>
                <PbLink to={{...to(r.key), sort: 'outlay'}}>{tableCr(r.outlay_cr)}</PbLink>
              </td>
              <td className={r.over ? 'is-late' : undefined}>
                {r.over ? <PbLink to={{...to(r.key), flag: 'over', sort: 'over'}}>{num(r.over)}</PbLink> : num(0)}
              </td>
              {book ? (
                <td>
                  {r.url ? (
                    <a href={r.url} target="_blank" rel="noopener noreferrer">
                      PDF
                    </a>
                  ) : null}
                </td>
              ) : null}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default async function PinkBookPage({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const pb = getPinkBook();
  const meta = getMeta();
  const asOf = pb?.as_of ?? getTenders()?.as_of ?? getSummary().as_of;
  const crumbs = [{slug: '', name: t('nav.tenders'), href: '/tenders/'}];
  const ld = pageLd({path: PATH, name: t('pinkbook.title'), description: seo(pb).description, type: 'CollectionPage', crumbs: [{name: t('nav.tenders'), path: '/tenders/'}]});
  if (!pb) {
    return (
      <PageFrame here={here(PATH)} t={t} asOf={asOf} fixture={meta.data_mode === 'fixture'} ld={ld}>
        <PageHead t={t} crumbs={crumbs} here={t('pinkbook.crumb')} title={t('pinkbook.title')} answer={[]} />
        <div className="f-list-msg pb-empty" role="status">
          <p>
            <b>{t('pinkbook.empty_title')}</b>
          </p>
          <p>{t('pinkbook.empty')}</p>
        </div>
        <NextSteps t={t} items={[{href: '/tenders/', label: t('frame.next_tenders')}, {href: '/rail/', label: t('frame.next_rail')}]} />
      </PageFrame>
    );
  }
  const T = pb.totals;
  const spentOn = date(t, pb.spent_upto);
  const spentPct = T.sanctioned_cr ? Math.round((T.spent_cr / T.sanctioned_cr) * 100) : 0;
  const zones = pb.zones.filter((z) => z.kind === 'zone' || z.kind === 'metro');
  const units = pb.zones.filter((z) => z.kind !== 'zone' && z.kind !== 'metro');
  const zoneRows = (list: typeof pb.zones) => list.map((z) => ({...z, key: z.code, label: unitName(t, z.code)}));
  return (
    <PageFrame here={here(PATH)} t={t} asOf={pb.as_of} fixture={meta.data_mode === 'fixture'} ld={ld}>
      <PageHead
        t={t}
        crumbs={crumbs}
        here={t('pinkbook.crumb')}
        title={t('pinkbook.title')}
        answer={[{text: t('pinkbook.answer', {n: T.works, year: pb.year})}, {text: t('pinkbook.answer_money', {amount: crore(T.sanctioned_cr), spent: crore(T.spent_cr), date: spentOn})}]}
      />
      <AsOf>
        {t('pinkbook.source')}:{' '}
        <a href={pb.source_page ?? pb.zones[0]?.url} target="_blank" rel="noopener noreferrer">
          {pb.credit}
        </a>
        {pb.published ? t('list.dot') + t('pinkbook.published', {date: date(t, pb.published)}) : ''}
      </AsOf>
      <Section id="pb-attention" title={t('pinkbook.attention')}>
        <ul className="pb-tiles is-attention">
          <Tile k="over" tone="late" label={t('pinkbook.t.over')} value={num(T.over)} note={t('pinkbook.t.over_note', {amount: crore(T.over_cr), date: spentOn})} to={{flag: 'over', sort: 'over'}} />
          <Tile k="pending" tone="warn" label={t('pinkbook.t.pending')} value={num(T.pending)} note={t('pinkbook.t.pending_note', {amount: crore(T.pending_cr)})} to={{flag: 'pending'}} />
        </ul>
      </Section>
      <Section id="pb-overview" title={t('pinkbook.overview')}>
        <ul className="pb-tiles">
          <Tile k="works" label={t('pinkbook.t.works')} value={num(T.works)} note={t('pinkbook.t.works_note')} to={{sort: 'book'}} />
          <Tile k="cost" label={t('pinkbook.t.cost')} value={crore(T.sanctioned_cr)} note={t('pinkbook.t.cost_note')} to={{sort: 'cost'}} />
          <Tile k="spent" label={t('pinkbook.t.spent', {date: spentOn})} value={crore(T.spent_cr)} note={t('pinkbook.t.spent_note', {pct: num(spentPct)})} to={{sort: 'spent'}} />
          <Tile k="outlay" label={t('pinkbook.t.outlay', {year: pb.outlay_year})} value={crore(T.outlay_cr)} note={t('pinkbook.t.outlay_note', {year: pb.outlay_prev_year, amount: crore(T.outlay_prev_cr)})} to={{sort: 'outlay'}} />
          <Tile k="new" label={t('pinkbook.flag.new')} value={num(T.new)} to={{flag: 'new'}} />
          <Tile k="linked" label={t('pinkbook.t.linked')} value={num(T.linked)} note={t('pinkbook.t.linked_note', {n: num(T.line_works)})} to={{flag: 'linked'}} />
        </ul>
      </Section>
      <Section id="pb-zones" title={t('pinkbook.zones_title')}>
        <p className="pb-table-note">{t('pinkbook.table_note', {date: spentOn})}</p>
        <MoneyTable rows={zoneRows(zones)} first={t('pinkbook.col.zone')} to={(k) => ({zone: k})} t={t} outlayYear={pb.outlay_year} book />
        {units.length ? (
          <>
            <h3 className="pb-subhead">{t('pinkbook.units_title')}</h3>
            <MoneyTable rows={zoneRows(units)} first={t('pinkbook.col.zone')} to={(k) => ({zone: k})} t={t} outlayYear={pb.outlay_year} book />
          </>
        ) : null}
      </Section>
      <Section id="pb-heads" title={t('pinkbook.heads_title')}>
        <MoneyTable rows={pb.heads.map((h) => ({...h, key: h.no, label: headName(t, h.no)}))} first={t('pinkbook.col.kind')} to={(k) => ({head: k})} t={t} outlayYear={pb.outlay_year} />
      </Section>
      <Section id={LIST_ID} title={t('pinkbook.list_title')} className="pb-list-sec">
        <PinkBookList zones={pb.zones.map((z) => ({code: z.code, url: z.url}))} heads={pb.heads.map((h) => h.no)} initial={pb.top} total={T.works} year={pb.outlay_year} spentUpto={pb.spent_upto} />
      </Section>
      <More t={t}>
        <Fold id="pb-notes" title={t('pinkbook.notes_title')}>
          <ul className="f-notes">
            <li>{t('pinkbook.note_what')}</li>
            <li>{t('pinkbook.note_edition', {year: pb.year})}</li>
            <li>{t('pinkbook.note_small')}</li>
            <li>{t('pinkbook.note_totals')}</li>
            <li>{t('pinkbook.note_amounts')}</li>
            <li>{t('pinkbook.note_link')}</li>
            {pb.checks.heads_checked ? <li>{t('pinkbook.note_check', {ok: num(pb.checks.heads_matching), n: num(pb.checks.heads_checked)})}</li> : null}
          </ul>
        </Fold>
      </More>
      <NextSteps t={t} items={[{href: '/tenders/', label: t('frame.next_tenders')}, {href: '/rail/', label: t('frame.next_rail')}]} />
      <p className="pb-credit">
        {t('pinkbook.source')}: {pb.credit}
      </p>
    </PageFrame>
  );
}
