// A rail project's line in the Railway Board's Pink Book 2024-25 (contract 2.46, sources/pinkbook.py): the work's
// sanctioned cost, what was spent on it by 31 March of the year before last, and the money for the year, with the
// book's credit and its zone's PDF at the page. No hooks and no build files: rail-body.tsx renders it on the server and,
// for another language, in the browser.
import {num, money, date} from '@/i18n';
import type {T} from '@/i18n';
import type {PinkBookCard} from '@/lib/model-extra';
import {Section} from '@/components/frame/frame';
import {unitName, headName} from '@/lib/pinkbook';
import '@/components/tenders/pinkbook.css';
import '@/components/firms/viz.css';

const crore = (t: T, cr: number | null | undefined) => (cr === null || cr === undefined ? t('frame.not_known') : money(t, cr * 1e7, true));

/** A funding line's source in words (the book's abbreviation where we do not know its meaning for sure). */
export function fundLabel(t: T, alloc: string | null): string {
  const a = (alloc ?? '').replace(/\s+/g, '').toUpperCase();
  const key =
    a === 'CAP.' || a === 'CAP'
      ? 'capital'
      : a === 'DRF'
        ? 'drf'
        : /^DF(\(\d\))?$/.test(a)
          ? 'df'
          : a === 'S.FUND' || a === 'SF'
            ? 'sf'
            : a === 'RRSK'
              ? 'rrsk'
              : a === 'C.FUND'
                ? 'cfund'
                : a === 'EBR(IF)'
                  ? 'ebr_if'
                  : a === 'EBR(P)'
                    ? 'ebr_p'
                    : a === 'EBR(IRFC)' || a === 'EBR(BOND)'
                      ? 'ebr_bond'
                      : a === 'DEPOSIT' || a.startsWith('DEP(') || a === 'DEP.'
                        ? 'deposit'
                        : null;
  return key ? t('pinkbook.fund.' + key) : t('list.paren', {text: t('pinkbook.fund.other'), note: t('pinkbook.rail.as_printed', {code: alloc ?? '—'})});
}

export function PinkBookBlock({pb, t}: {pb: PinkBookCard; t: T}) {
  const pct = pb.sanctioned_cr && pb.spent_cr ? Math.round((pb.spent_cr / pb.sanctioned_cr) * 100) : null;
  const book = pb.url + (pb.page ? '#page=' + pb.page : '');
  const spentOn = date(t, pb.spent_upto);
  return (
    <Section id="s-pinkbook" title={t('pinkbook.rail.title', {year: pb.year})} className="pbr">
      <p className="pbr-work">
        {t('pinkbook.rail.work', {zone: unitName(t, pb.zone), item: pb.item})}
        {pb.plan_head_no ? t('list.dot') + headName(t, pb.plan_head_no) : ''}: <b>{pb.title ?? t('pinkbook.hindi_only')}</b>
      </p>
      <dl className="pb-tiles" aria-label={t('pinkbook.rail.title', {year: pb.year})}>
        <div className="pb-tile">
          <dt className="pb-tile-label">{t('pinkbook.rail.cost')}</dt>
          <dd className="pb-tile-val">{crore(t, pb.sanctioned_cr)}</dd>
          {pb.stage && t.has('pinkbook.stage.' + pb.stage) ? <dd className="pb-tile-note">{t('pinkbook.stage.' + pb.stage)}</dd> : null}
        </div>
        <div className="pb-tile">
          <dt className="pb-tile-label">{t('pinkbook.rail.spent', {date: spentOn})}</dt>
          <dd className="pb-tile-val">{pb.spent_cr ? crore(t, pb.spent_cr) : money(t, 0, true)}</dd>
          {pct !== null ? <dd className={'pb-tile-note' + (pct > 100 ? ' is-late' : '')}>{t('pinkbook.rail.spent_note', {pct: num(pct)})}</dd> : null}
        </div>
        <div className="pb-tile">
          <dt className="pb-tile-label">{t('pinkbook.rail.outlay', {year: pb.outlay_year})}</dt>
          <dd className="pb-tile-val">{crore(t, pb.outlay_cr)}</dd>
          {pb.outlay_prev_cr !== null ? <dd className="pb-tile-note">{t('pinkbook.rail.outlay_note', {year: pb.outlay_prev_year, amount: crore(t, pb.outlay_prev_cr)})}</dd> : null}
        </div>
      </dl>
      {pb.pending ? <p className="pbr-src is-late">{t('pinkbook.flag.pending')}</p> : null}
      <p className="pbr-src">
        {t('pinkbook.source')}:{' '}
        <a href={book} target="_blank" rel="noopener noreferrer">
          {pb.credit}
        </a>
        {pb.page ? t('list.dot') + t('pinkbook.open_book', {page: pb.page}) : ''}
        {pb.published ? t('list.dot') + t('pinkbook.published', {date: date(t, pb.published)}) : ''}
      </p>
      {pb.lines.length > 1 ? (
        <details className="pbr-fund">
          <summary>{t('pinkbook.rail.funding')}</summary>
          <div className="fv-scroll">
            <table className="fv-table">
              <thead>
                <tr>
                  <th scope="col">{t('pinkbook.rail.fund_col')}</th>
                  <th scope="col">{t('pinkbook.col.cost')}</th>
                  <th scope="col">{t('pinkbook.col.spent')}</th>
                  <th scope="col">{t('pinkbook.col.outlay', {year: pb.outlay_year})}</th>
                </tr>
              </thead>
              <tbody>
                {pb.lines.map((l, i) => (
                  <tr key={i}>
                    <th scope="row">{fundLabel(t, l.alloc)}</th>
                    <td>{l.sanctioned_cr === null ? '—' : crore(t, l.sanctioned_cr)}</td>
                    <td>{l.spent_cr === null ? '—' : crore(t, l.spent_cr)}</td>
                    <td>{l.outlay_cr === null ? '—' : crore(t, l.outlay_cr)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      ) : null}
    </Section>
  );
}
