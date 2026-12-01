// One dated timeline for everything that has a date: registry dates, verified events, tenders, cost figures, today.
// `plain`: a dated list that is not one line of time (sections, contracts): no joining rule between the marks.
// Oldest first; solid marks happened, hollow is planned, the yellow stone is today, red is a missed date.
// A planned row also says "Planned" in words, so a future date never reads as something that happened.
import type {T} from '@/i18n';
import {date as fmtDate} from '@/i18n';
import type {Src} from '@/lib/model-extra';
import {SrcLinks} from '../evidence';

export type HistoryItem = {
  /** ISO date; '' when the source gives none (then `when`, if any, is shown in its place) */
  date: string;
  when?: string | null;
  precision?: 'day' | 'month' | 'datetime' | 'year';
  kind: 'actual' | 'reported' | 'planned' | 'now' | 'late';
  text: React.ReactNode;
  /** a short word in front of the text: "Tender", "Cost" */
  tag?: string | null;
  /** a figure set to the right: "₹1,465 crore" */
  figure?: string | null;
  /** one more line under the text */
  note?: string | null;
  sources?: Src[];
};

/** A long history shows its latest `keep` entries; the earlier ones stay in the page (crawlable, findable) in one
 *  "N earlier" fold above the list. */
const LONG = 8;
export function History({items, t, plain, keep = 6}: {items: HistoryItem[]; t: T; plain?: boolean; keep?: number}) {
  if (!items.length) return null;
  const early = items.length > LONG ? items.length - keep : 0;
  const cls = 'f-hist' + (plain ? ' is-plain' : '');
  return (
    <>
      {early ? (
        <details className="fold-line f-hist-more">
          <summary>{t('frame.history.earlier', {n: early})}</summary>
          <ol className={cls}>{items.slice(0, early).map((it, i) => <Row key={i} it={it} t={t} />)}</ol>
        </details>
      ) : null}
      <ol className={cls}>{items.slice(early).map((it, i) => <Row key={i} it={it} t={t} />)}</ol>
    </>
  );
}

function Row({it, t}: {it: HistoryItem; t: T}) {
  return (
    <li data-k={it.kind}>
      {it.date ? <time dateTime={it.date}>{fmtDate(t, it.date, it.precision === 'datetime' ? 'day' : it.precision)}</time> : <time>{it.when ?? ''}</time>}
      <span className="f-hist-mark" aria-hidden="true">
        <i />
      </span>
      <div className="f-hist-body">
        <p className="f-hist-text">
          {it.kind === 'planned' ? <span className="f-hist-tag" data-planned="true">{t('frame.history.planned_tag')}</span> : null}
          {it.tag ? <span className="f-hist-tag">{it.tag}</span> : null}
          {it.text}
          {it.kind === 'reported' ? <span className="sr-only"> ({t('frame.history.reported')})</span> : null} {it.sources?.length ? <SrcLinks sources={it.sources} t={t} max={3} /> : null}
        </p>
        {it.note ? <p className="f-hist-note">{it.note}</p> : null}
      </div>
      {it.figure ? <span className="f-hist-fig">{it.figure}</span> : null}
    </li>
  );
}
