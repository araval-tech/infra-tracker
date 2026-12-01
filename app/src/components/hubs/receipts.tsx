'use client';
// /changes/ as Change Receipts (docs/redesign/infra-wireframes.html, "Change Receipt"; wave 2): each change is a
// receipt with what changed, the previous value and the latest one, each with its own dated record and source, so
// a reader can check both in context. A status or work-done change has both sides (NHAI's record before and after:
// scripts/prepare-hubs.mjs reads the project's own history); an event or a new tender is one dated record. Filters:
// the kind of change and the state (`?show=`, `?state=`), month headings, 30 at a time, a no-results state. Receipts
// slide in as they scroll into view (hub-motion.tsx: [data-hm]); the old value is struck through as it arrives.
import {useEffect, useMemo, useState} from 'react';
import {useT} from '../i18n-client';
import {date, num, type BeMsg, type BeSpec} from '@/i18n';
import type {ChangeRow} from '@/lib/data';
import type {Receipt} from '@/lib/hubs-data';
import {External} from '../icons';
import './receipts.css';

type Show = 'main' | 'status' | 'progress' | 'schedule' | 'event' | 'tender' | 'all';
const STEP = 30;
const SHOWS: Show[] = ['main', 'status', 'progress', 'schedule', 'event', 'tender', 'all'];
const fits = (r: ChangeRow, s: Show) => (s === 'all' ? true : s === 'main' ? r.type !== 'tender' : r.type === s);

type Msg = BeMsg & {args?: Record<string, BeSpec> | null};
/** one side of a change ("old" / "new") as its own message, in this language */
function side(m: Msg, k: 'old' | 'new'): BeMsg | null {
  const arg = m.args?.[k];
  const text = m.params?.[k];
  if (arg && typeof arg === 'object') return {...(arg as object), text: String(text ?? '')} as BeMsg;
  return text !== undefined && text !== null ? {text: String(text)} : null;
}

function ReceiptRow({r, rc, t, stateName}: {r: ChangeRow; rc: Receipt | undefined; t: ReturnType<typeof useT>; stateName: (s: string) => string}) {
  const m = r.msg as Msg;
  const two = (r.type === 'status' || r.type === 'progress' || r.type === 'schedule') && m.params && 'old' in m.params && 'new' in m.params;
  const pct = (v: unknown) => t('w2h.chg.pct', {n: num(Number(v), Number(v) % 1 ? 1 : 0)});
  const val = (k: 'old' | 'new') => (r.type === 'progress' ? pct(m.params?.[k]) : t.msg(side(m, k)));
  const host = r.host || t('changes.source');
  const srcName = rc?.src ?? host;
  const tag = [t('w2h.chg.k_' + r.kind), ...(r.st ?? []).slice(0, 2).map(stateName)].join(' · ');
  const srcLink = (when: string, label: string) => (
    <a className="chg-src rc-src" href={r.url} target="_blank" rel="noopener noreferrer">
      <span className="sr-only">{t('changes.source_sr')} </span>
      {label} · {date(t, when, when.length === 7 ? 'month' : 'day')}
      <External />
    </a>
  );
  return (
    <li className="rc" data-type={r.type} data-hm="" data-two={two ? '' : undefined}>
      <div className="rc-head">
        <span className="hb-tag">{tag}</span>
        <time dateTime={r.date}>{date(t, r.date, r.date.length === 7 ? 'month' : 'day')}</time>
      </div>
      <h3 className="rc-name">
        {r.href ? (
          <a className="chg-name" href={r.href}>
            {t.msg(r.name_msg ?? r.name)}
          </a>
        ) : (
          <span className="chg-name">{t.msg(r.name_msg ?? r.name)}</span>
        )}
      </h3>
      <p className="rc-what">{t('w2h.chg.t_' + r.type)}</p>
      {two ? (
        <dl className="rc-vals">
          <div className="rc-prev">
            <dt>{t('w2h.chg.prev')}</dt>
            <dd>
              <span className="rc-v" title={rc?.raw?.[0] ? t('w2h.chg.raw', {words: rc.raw[0]}) : undefined}>
                <del>{val('old')}</del>
              </span>
              {rc ? (
                <span className="rc-srcline">
                  {srcName} · {date(t, rc.prev)}
                </span>
              ) : (
                <span className="rc-srcline">{t('w2h.chg.prev_unknown')}</span>
              )}
            </dd>
          </div>
          <div className="rc-arrow" aria-hidden="true">
            <svg viewBox="0 0 24 24">
              <path d="M5 12h14m-6-6 6 6-6 6" />
            </svg>
          </div>
          <div className="rc-next">
            <dt>{t('w2h.chg.next')}</dt>
            <dd>
              <span className="rc-v" title={rc?.raw?.[1] ? t('w2h.chg.raw', {words: rc.raw[1]}) : undefined}>
                <ins>{val('new')}</ins>
              </span>
              {srcLink(rc?.at ?? r.date, srcName)}
            </dd>
          </div>
        </dl>
      ) : (
        <dl className="rc-vals is-one">
          <div className="rc-next">
            <dt>{r.type === 'tender' ? t('w2h.chg.new_tender') : t('w2h.chg.recorded')}</dt>
            <dd>
              <span className="rc-v rc-text">{t.msg(r.msg)}</span>
              {srcLink(r.date, r.tier === 'reported' ? t('changes.reported_by', {outlet: host}) : host)}
            </dd>
          </div>
        </dl>
      )}
    </li>
  );
}

export function Receipts({rows, receipts, states}: {rows: ChangeRow[]; receipts: Record<string, Receipt>; states: {slug: string; name: string}[]}) {
  const t = useT();
  const hasMain = rows.some((r) => r.type !== 'tender');
  const base: Show = hasMain ? 'main' : 'all';
  const [show, setShow] = useState<Show>(base);
  const [st, setSt] = useState('');
  const [shown, setShown] = useState(STEP);
  useEffect(() => {
    const q = new URLSearchParams(location.search);
    const s = q.get('state');
    if (s && states.some((x) => x.slug === s)) setSt(s);
    const w = q.get('show');
    if (w && (SHOWS as string[]).includes(w)) setShow(w as Show);
  }, [states]);
  const set = (next: {show?: Show; st?: string}) => {
    const s = next.show ?? show, state = next.st ?? st;
    if (next.show) setShow(next.show);
    if (next.st !== undefined) setSt(next.st);
    setShown(STEP);
    const q = new URLSearchParams();
    if (state) q.set('state', state);
    if (s !== base) q.set('show', s);
    history.replaceState(history.state, '', location.pathname + (q.toString() ? '?' + q : ''));
  };
  const nameOf = useMemo(() => new Map(states.map((s) => [s.slug, t.place(s.name)])), [states, t]);
  const inState = useMemo(() => rows.filter((r) => !st || (r.st ?? []).includes(st)), [rows, st]);
  const n = (s: Show) => inState.filter((r) => fits(r, s)).length;
  const list = useMemo(() => inState.filter((r) => fits(r, show)), [inState, show]);
  // the kinds of change this feed has, each a chip (with "status, dates and contracts" first and "all" last)
  const chips = SHOWS.filter((s) => (s === 'main' ? hasMain : s === 'all' ? true : rows.some((r) => r.type === s)));
  const groups: {month: string; rows: ChangeRow[]}[] = [];
  for (const r of list.slice(0, shown)) {
    const m = r.date.slice(0, 7);
    if (groups[groups.length - 1]?.month !== m) groups.push({month: m, rows: []});
    groups[groups.length - 1].rows.push(r);
  }
  return (
    <div className="chg-browse rc-browse" data-slot="changes-browser">
      <div className="chg-bar">
        <div className="chips hb-chips" role="group" aria-label={t('changes.filter_label')}>
          {chips.map((s) => (
            <button key={s} type="button" className="hb-chip" aria-pressed={show === s} data-show={s} onClick={() => set({show: s})}>
              {s === 'main' || s === 'tender' || s === 'all' ? t('changes.filter.' + s) : t('w2h.chg.f_' + s)}
              <span className="count"> {num(n(s))}</span>
            </button>
          ))}
        </div>
        {states.length > 1 ? (
          <label className="chg-state">
            <span>{t('changes.state_label')}</span>
            <select className="select" value={st} onChange={(e) => set({st: e.target.value})}>
              <option value="">{t('changes.all_states')}</option>
              {states.map((s) => (
                <option key={s.slug} value={s.slug}>
                  {t.place(s.name)}
                </option>
              ))}
            </select>
          </label>
        ) : null}
      </div>
      <p className="f-bar-count" role="status">
        <span>{t('changes.count', {n: list.length})}</span>
      </p>
      {groups.length ? (
        groups.map((g) => (
          <section key={g.month} className="chg-month" aria-labelledby={'m-' + g.month}>
            <h2 id={'m-' + g.month}>{date(t, g.month, 'month')}</h2>
            <ol className="chg-list rc-list">
              {g.rows.map((r) => (
                <ReceiptRow key={r.key} r={r} rc={receipts[r.key]} t={t} stateName={(s) => nameOf.get(s) ?? s} />
              ))}
            </ol>
          </section>
        ))
      ) : (
        <div className="hb-empty" data-slot="changes-empty">
          <strong>{t('changes.none_filtered')}</strong>
          <button type="button" className="hb-clear" onClick={() => set({show: 'all', st: ''})}>
            {t('changes.show_all')}
          </button>
        </div>
      )}
      {list.length > shown ? (
        <button type="button" className="more-btn" onClick={() => setShown((x) => x + STEP)}>
          {t('changes.more', {n: Math.min(STEP, list.length - shown)})}
        </button>
      ) : null}
    </div>
  );
}
