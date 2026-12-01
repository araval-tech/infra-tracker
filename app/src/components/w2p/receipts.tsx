// Change receipts (docs/redesign/infra-wireframes.html #3): every dated change on its own anchor, the value before
// and after, each with its own source, and a link to share that one change. The newest few show; the rest stay in the
// page in one fold that opens when a link points into it. Server-renderable (the copy button is a small client part).
import type {T} from '@/i18n';
import {date} from '@/i18n';
import {SrcLinks} from '../evidence';
import type {Receipt} from './types';
import {CopyLink, OpenTarget} from './receipt-link';

const KEEP = 3;

function One({r, t}: {r: Receipt; t: T}) {
  return (
    <li id={r.id} className="w2-rcpt" data-slot="receipt">
      <div className="w2-rcpt-head">
        <p className="lm-tag">
          <time dateTime={r.date}>{r.dated === false ? t('w2p.rcpt.by_date', {date: date(t, r.date)}) : date(t, r.date)}</time>
        </p>
        <h3>{r.what}</h3>
        {r.sub ? <p className="w2-rcpt-sub">{r.sub}</p> : null}
      </div>
      <dl className="w2-rcpt-vals">
        <div data-side="before">
          <dt>{t('w2p.rcpt.before')}</dt>
          <dd>
            <del>{r.before.value}</del>
            {r.before.note ? <span className="w2-rcpt-note">{r.before.note}</span> : null}
            <SrcLinks sources={r.before.src} t={t} max={1} label />
          </dd>
        </div>
        <div data-side="after">
          <dt>{t('w2p.rcpt.after')}</dt>
          <dd>
            <ins>{r.after.value}</ins>
            {r.after.note ? <span className="w2-rcpt-note">{r.after.note}</span> : null}
            <SrcLinks sources={r.after.src} t={t} max={1} label />
          </dd>
        </div>
      </dl>
      {r.delta ? <p className="w2-rcpt-delta">{r.delta}</p> : null}
      {r.caveat ? <p className="w2-rcpt-caveat">{r.caveat}</p> : null}
      <p className="w2-rcpt-link">
        <a href={'#' + r.id}>{t('w2p.rcpt.link')}</a>
        <CopyLink id={r.id} />
      </p>
    </li>
  );
}

/** An earlier change, folded: one line with the same facts (date, what, before → after, both sources, its link). */
function Line({r, t}: {r: Receipt; t: T}) {
  return (
    <li id={r.id} className="w2-rcpt w2-rcpt-line" data-slot="receipt">
      <span className="w2-rcpt-when">
        <time dateTime={r.date}>{r.dated === false ? t('w2p.rcpt.by_date', {date: date(t, r.date)}) : date(t, r.date)}</time>
      </span>
      <span className="w2-rcpt-what">
        <b>{r.what}</b>
        {r.sub ? <span className="w2-rcpt-sub">{r.sub}</span> : null}
      </span>
      <span className="w2-rcpt-move">
        <span className="sr-only">{t('w2p.rcpt.before')}: </span>
        <del>{r.before.value}</del> <SrcLinks sources={r.before.src} t={t} max={1} />
        <span aria-hidden="true"> → </span>
        <span className="sr-only">{t('w2p.rcpt.after')}: </span>
        <ins>{r.after.value}</ins> <SrcLinks sources={r.after.src} t={t} max={1} />
        {r.delta ? <span className="w2-rcpt-d">{r.delta}</span> : null}
      </span>
      <a className="w2-rcpt-a" href={'#' + r.id}>
        {t('w2p.rcpt.link')}
      </a>
    </li>
  );
}

export function Receipts({items, t}: {items: Receipt[]; t: T}) {
  if (!items.length) return null;
  const head = items.slice(0, KEEP);
  const rest = items.slice(KEEP);
  return (
    <section className="f-sec w2-receipts" aria-labelledby="s-changes" data-slot="receipts">
      <p className="lm-tag">{t('w2p.rcpt.kicker')}</p>
      <h2 id="s-changes">{t('w2p.rcpt.title')}</h2>
      <p className="w2-lede">{t('w2p.rcpt.lede')}</p>
      <ol className="w2-rcpts">
        {head.map((r) => (
          <One key={r.id} r={r} t={t} />
        ))}
      </ol>
      {rest.length ? (
        // a link to an earlier receipt opens this fold in the browser itself (before React hydrates): not a mismatch
        <details className="fold-line w2-rcpt-more" data-slot="receipts-more" suppressHydrationWarning>
          <summary>{t('w2p.rcpt.more', {n: rest.length})}</summary>
          <ol className="w2-rcpts w2-rcpt-lines">
            {rest.map((r) => (
              <Line key={r.id} r={r} t={t} />
            ))}
          </ol>
        </details>
      ) : null}
      <OpenTarget prefix="chg-" />
    </section>
  );
}
