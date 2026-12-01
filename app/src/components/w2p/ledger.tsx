'use client';
// The rising cost ledger: every verified figure on one ₹ scale, typeset row by row through the lineage (each figure
// counts up from the one before it, then its comparison is set). A rise is marked as a rise (an arrow, an ink
// underline and the words) only when the backend says both figures are on the same basis; a different basis is said
// in words and never compared. Terracotta stays for "late" alone. Final values are in the HTML.
import {useEffect, useRef} from 'react';
import {useT} from '../i18n-client';
import {date, money} from '@/i18n';
import {DUR, ease, frameLoop, seg} from '@/lib/motion';
import {SrcLinks} from '../evidence';
import {Reset} from '../icons';
import type {LedgerRow} from './types';
import {useOnceInView} from './use-play';

export function CostLedger({rows, note}: {rows: LedgerRow[]; note?: string | null}) {
  const t = useT();
  const {ref, state, run, replay, allowed} = useOnceInView<HTMLElement>();
  const list = useRef<HTMLOListElement | null>(null);
  const max = Math.max(...rows.map((r) => r.amount), 1);
  useEffect(() => {
    const el = list.current;
    if (!el || state === 'static') return;
    const items = [...el.querySelectorAll<HTMLElement>(':scope > li')];
    // the words stay readable throughout; each row's figure is typeset in turn (counting up from the one before),
    // then its comparison is set
    const STEP = DUR.page / 1000;
    const apply = (tt: number) => {
      items.forEach((li, i) => {
        const t0 = 0.1 + i * STEP;
        const on = seg(tt, t0, t0 + 0.25);
        li.style.opacity = (0.45 + 0.55 * on).toFixed(3);
        const from = i ? rows[i - 1].amount : 0;
        const k = ease.out(seg(tt, t0, t0 + DUR.page / 1000));
        const amt = li.querySelector<HTMLElement>('[data-amt]');
        if (amt) amt.textContent = money(t, Math.round(from + (rows[i].amount - from) * k), true);
        const bar = li.querySelector<HTMLElement>('[data-bar]');
        if (bar) bar.style.transform = `scaleX(${((from + (rows[i].amount - from) * k) / max).toFixed(4)})`;
        const cmp = li.querySelector<HTMLElement>('[data-cmp]');
        if (cmp) cmp.style.opacity = (0.25 + 0.75 * seg(tt, t0 + 0.4, t0 + 0.6)).toFixed(3);
      });
    };
    if (state === 'armed') {
      apply(0);
      return;
    }
    const end = 0.1 + rows.length * STEP + 0.6;
    let tt = 0;
    const loop = frameLoop(
      (dt) => {
        tt += dt;
        apply(Math.min(tt, end));
        return tt < end;
      },
      {el},
    );
    apply(0);
    loop.wake();
    return () => {
      loop.destroy();
      apply(end);
    };
  }, [state, run, rows, max, t]);
  if (rows.length < 2) return null;
  return (
    <section ref={ref} className="f-sec w2-ledger" aria-labelledby="s-cost-ledger" data-slot="cost-ledger" id="s-cost">
      <div className="w2-sec-head">
        <div>
          <p className="lm-tag">{t('w2p.ledger.kicker')}</p>
          <h2 id="s-cost-ledger">{t('w2p.ledger.title')}</h2>
        </div>
      </div>
      <div className="w2-lede-row">
        <p className="w2-lede">{t('w2p.ledger.lede')}</p>
        {allowed ? (
          <button type="button" className="w2-replay-btn" onClick={replay}>
            <Reset />
            {t('w2p.ledger.play')}
          </button>
        ) : null}
      </div>
      <ol ref={list} className="w2-ledger-rows">
        {rows.map((r) => (
          <li key={r.key} data-cmp-kind={r.cmp ? (r.cmp.same ? (r.cmp.delta > 0 ? 'rise' : r.cmp.delta < 0 ? 'fall' : 'same') : 'differ') : 'first'}>
            <div className="w2-ledger-top">
              <span className="w2-ledger-label">
                <b>{r.label}</b>
                <span className="w2-ledger-when">{r.when ? date(t, r.when) : t('costlog.not_dated')}</span>
              </span>
              <span className="w2-ledger-amt" data-amt>
                {money(t, r.amount, true)}
              </span>
            </div>
            <div className="w2-ledger-track" aria-hidden="true">
              <span data-bar style={{transform: `scaleX(${(r.amount / max).toFixed(4)})`}} />
            </div>
            <p className="w2-ledger-basis">
              {r.basis} <SrcLinks sources={r.src} t={t} max={1} />
            </p>
            {r.cmp ? (
              <p className="w2-ledger-cmp" data-cmp>
                <b aria-hidden="true">{r.cmp.same ? (r.cmp.delta > 0 ? '▲' : r.cmp.delta < 0 ? '▼' : '=') : '≠'}</b>
                {r.cmp.words}
              </p>
            ) : null}
          </li>
        ))}
      </ol>
      {note ? <p className="w2-ledger-note">{note}</p> : null}
    </section>
  );
}
