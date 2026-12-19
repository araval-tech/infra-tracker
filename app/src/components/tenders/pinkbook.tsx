'use client';
// The Pink Book page's list (/tenders/pink-book/, contract 2.46): every itemised work of the Railway Board's works
// programme, searched and filtered in the browser. Filters, sort and page live in the URL (?zone=ser&head=15&flag=over
// &sort=spent&p=2&q=bhadrak), so a list can be shared and reloaded; the active filters show as removable chips. Every
// number on the page is a PbLink: it sets the URL and the list follows (no reload), or, without scripts, loads the
// page with that URL. Rows come from d/pinkbook.json (scripts/prepare-data.mjs, preparePinkBook), fetched once; until
// then the page's own biggest works are shown.
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import type {PinkBookRow} from '@/lib/model-extra';
import {useT} from '../i18n-client';
import {num, money, date} from '@/i18n';
import type {T} from '@/i18n';
import {asset, railHref} from '@/lib/paths';
import {PB_LIST_ID, pbOver, unitName, headName} from '@/lib/pinkbook';
import {ListBar, latinless} from '../frame/list-bar';
import {Close} from '../icons';
import Link from '../link';

export type PbZone = {code: string; url: string};
type Sort = 'cost' | 'spent' | 'outlay' | 'over' | 'book';
type Flag = '' | 'over' | 'pending' | 'new' | 'unspent' | 'linked';
type F = {q: string; zone: string; head: string; flag: Flag; sort: Sort; p: number};
const DEFAULT: F = {q: '', zone: '', head: '', flag: '', sort: 'cost', p: 1};
const SORTS: Sort[] = ['cost', 'spent', 'outlay', 'over', 'book'];
const FLAGS: Exclude<Flag, ''>[] = ['over', 'pending', 'new', 'unspent', 'linked'];
const PAGE = 20;
const LIST_ID = PB_LIST_ID;
const EVENT = 'pb:go';
const crore = (t: T, cr: number | null | undefined) => (cr === null || cr === undefined ? '' : money(t, cr * 1e7, true));

function readUrl(): F {
  const p = new URLSearchParams(location.search);
  const sort = p.get('sort') as Sort | null;
  const flag = p.get('flag') as Flag | null;
  const page = Number(p.get('p'));
  return {
    q: p.get('q') ?? '',
    zone: (p.get('zone') ?? '').toUpperCase(),
    head: p.get('head') ?? '',
    flag: flag && (FLAGS as string[]).includes(flag) ? flag : '',
    sort: sort && SORTS.includes(sort) ? sort : DEFAULT.sort,
    p: Number.isInteger(page) && page > 1 ? page : 1,
  };
}
/** The query string of a state (the page's own address keeps its path). */
export function pbQuery(f: Partial<F>): string {
  const p = new URLSearchParams();
  if (f.q?.trim()) p.set('q', f.q.trim());
  if (f.zone) p.set('zone', f.zone.toLowerCase());
  if (f.head) p.set('head', f.head);
  if (f.flag) p.set('flag', f.flag);
  if (f.sort && f.sort !== DEFAULT.sort) p.set('sort', f.sort);
  if (f.p && f.p > 1) p.set('p', String(f.p));
  const qs = p.toString();
  return qs ? '?' + qs : '';
}
const isDefault = (f: F) => !f.q.trim() && !f.zone && !f.head && !f.flag && f.sort === DEFAULT.sort && f.p === 1;

/** A number that opens the works behind it: the list below takes the filter in place (and the URL keeps it). */
export function PbLink({to, children, className, label}: {to: Partial<F>; children: React.ReactNode; className?: string; label?: string}) {
  const href = pbQuery(to) || '?';
  return (
    <a
      className={className}
      href={href + '#' + LIST_ID}
      aria-label={label}
      onClick={(e) => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
        e.preventDefault();
        history.pushState(null, '', (pbQuery(to) || location.pathname) + '#' + LIST_ID);
        window.dispatchEvent(new Event(EVENT));
        document.getElementById(LIST_ID)?.scrollIntoView({block: 'start'});
      }}
    >
      {children}
    </a>
  );
}

let rowsPromise: Promise<PinkBookRow[]> | null = null;
function loadRows(): Promise<PinkBookRow[]> {
  if (!rowsPromise)
    rowsPromise = fetch(asset('d/pinkbook.json'))
      .then((r) => {
        if (!r.ok) throw new Error('pinkbook ' + r.status);
        return r.json() as Promise<{rows: unknown[][]}>;
      })
      .then((d) =>
        d.rows.map((x) => {
          const [zone, item, head, stage, pending, title, km, cost, spent, prev, outlay, page, project] = x as [string, string, string | null, string | null, 0 | 1, string | null, number | null, number | null, number | null, number | null, number | null, number | null, string | null];
          return {zone, item, head, stage, pending: !!pending, title, km, cost, spent, prev, outlay, page, project};
        }),
      )
      .catch((e) => {
        rowsPromise = null;
        throw e;
      });
  return rowsPromise;
}

const fold = (s: string) => s.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

export function PinkBookList({zones, heads, initial, total, year, spentUpto}: {zones: PbZone[]; heads: string[]; initial: PinkBookRow[]; total: number; year: string; spentUpto: string}) {
  const t = useT();
  const [f, setF] = useState<F>(DEFAULT);
  const [qLive, setQLive] = useState('');
  const [rows, setRows] = useState<PinkBookRow[] | null>(null);
  const [state, setState] = useState<'idle' | 'loading' | 'error'>('idle');
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const zoneUrl = useMemo(() => new Map(zones.map((z) => [z.code, z.url])), [zones]);

  const load = useCallback(() => {
    setState('loading');
    loadRows()
      .then((r) => {
        setRows(r);
        setState('idle');
      })
      .catch(() => setState('error'));
  }, []);
  useEffect(() => {
    const sync = () => {
      const u = readUrl();
      setF(u);
      setQLive(u.q);
    };
    sync();
    load();
    window.addEventListener('popstate', sync);
    window.addEventListener(EVENT, sync);
    return () => {
      window.removeEventListener('popstate', sync);
      window.removeEventListener(EVENT, sync);
    };
  }, [load]);
  const update = (patch: Partial<F>) => {
    setF((cur) => {
      const next = {...cur, p: 1, ...patch};
      history.replaceState(null, '', (pbQuery(next) || location.pathname) + location.hash);
      return next;
    });
  };
  const onQuery = (v: string) => {
    setQLive(v);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => update({q: v}), 180);
  };

  const list = useMemo(() => {
    if (!rows) return null;
    const toks = fold(f.q).split(/[\s,]+/).filter(Boolean);
    const l = rows.filter((r) => {
      if (f.zone && r.zone !== f.zone) return false;
      if (f.head && r.head !== f.head) return false;
      if (f.flag === 'over' && !pbOver(r)) return false;
      if (f.flag === 'pending' && !r.pending) return false;
      if (f.flag === 'new' && r.stage !== 'new' && r.stage !== 'new_acquisition') return false;
      if (f.flag === 'unspent' && !(r.cost && !r.spent)) return false;
      if (f.flag === 'linked' && !r.project) return false;
      if (toks.length) {
        const hay = fold([r.title ?? '', r.zone, unitName(t, r.zone), headName(t, r.head), 'item ' + r.item].join(' '));
        return toks.every((x) => hay.includes(x));
      }
      return !latinless(f.q);
    });
    // missing figures last (a number, never -Infinity - -Infinity = NaN, which would break the sort)
    const by = (k: (r: PinkBookRow) => number | null) => (a: PinkBookRow, b: PinkBookRow) => (k(b) ?? -1e15) - (k(a) ?? -1e15);
    if (f.sort === 'cost') l.sort(by((r) => r.cost));
    if (f.sort === 'spent') l.sort(by((r) => r.spent));
    if (f.sort === 'outlay') l.sort(by((r) => r.outlay));
    if (f.sort === 'over') l.sort(by((r) => (pbOver(r) ? (r.spent ?? 0) - (r.cost ?? 0) : null)));
    // 'book': the book's own order (the file's: zone by zone, page by page)
    return l;
  }, [rows, f, t]);

  const pages = list ? Math.max(1, Math.ceil(list.length / PAGE)) : 1;
  const page = Math.min(f.p, pages);
  const view = list ? list.slice((page - 1) * PAGE, page * PAGE) : isDefault(f) ? initial : [];
  const clear = () => {
    setQLive('');
    update({...DEFAULT});
  };
  // the active filters as chips, each removable
  const chips: {key: string; label: string; off: Partial<F>}[] = [
    ...(f.zone ? [{key: 'zone', label: unitName(t, f.zone), off: {zone: ''}}] : []),
    ...(f.head ? [{key: 'head', label: headName(t, f.head), off: {head: ''}}] : []),
    ...(f.flag ? [{key: 'flag', label: t('pinkbook.flag.' + f.flag), off: {flag: '' as Flag}}] : []),
    ...(f.q.trim() ? [{key: 'q', label: t('pinkbook.searched', {q: f.q.trim()}), off: {q: ''}}] : []),
  ];
  return (
    <div className="f-list pb-list" data-slot="pinkbook-list">
      <ListBar
        query={qLive}
        onQuery={onQuery}
        label={t('pinkbook.search_label')}
        placeholder={t('pinkbook.search_placeholder')}
        filters={[
          {key: 'zone', label: t('pinkbook.zone_all'), all: t('pinkbook.zone_all'), value: f.zone, onChange: (v) => update({zone: v}), options: zones.map((z) => ({value: z.code, label: unitName(t, z.code)}))},
          {key: 'head', label: t('pinkbook.head_all'), all: t('pinkbook.head_all'), value: f.head, onChange: (v) => update({head: v}), options: heads.map((h) => ({value: h, label: headName(t, h)}))},
          {key: 'flag', label: t('pinkbook.flag_all'), all: t('pinkbook.flag_all'), value: f.flag, onChange: (v) => update({flag: v as Flag}), options: FLAGS.map((k) => ({value: k, label: t('pinkbook.flag.' + k)}))},
        ]}
        sort={{value: f.sort, onChange: (v) => update({sort: v as Sort}), options: SORTS.map((k) => ({value: k, label: t('pinkbook.sort.' + k)}))}}
        count={list ? t('pinkbook.count', {n: list.length}) : t('pinkbook.count', {n: total})}
        onClear={!isDefault(f) || qLive ? clear : null}
      />
      {chips.length ? (
        <ul className="chips pb-chips" aria-label={t('pinkbook.filters_on')}>
          {chips.map((c) => (
            <li key={c.key}>
              <button type="button" className="chip-btn pb-chip" onClick={() => {
                if (c.key === 'q') setQLive('');
                update(c.off);
              }} aria-label={t('pinkbook.remove', {label: c.label})}>
                {c.label}
                <Close />
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <div aria-busy={state === 'loading' || undefined}>
        {state === 'loading' && !rows ? <p role="status" className="f-list-msg">{t('pinkbook.loading')}</p> : null}
        {state === 'error' ? (
          <p role="alert" className="f-list-msg">
            {t('pinkbook.error')}{' '}
            <button type="button" className="f-bar-clear" onClick={load}>
              {t('pinkbook.retry')}
            </button>
          </p>
        ) : null}
        {view.length ? (
          <ol className="pb-rows">
            {view.map((r) => (
              <PbItem key={r.zone + '-' + r.item} r={r} t={t} url={zoneUrl.get(r.zone) ?? null} year={year} spentUpto={spentUpto} />
            ))}
          </ol>
        ) : list ? (
          <div className="f-list-msg pb-empty">
            <p>{latinless(f.q) ? t('i18n.search_latin') : t('pinkbook.none')}</p>
            <button type="button" className="chip-btn" onClick={clear}>
              {t('pinkbook.clear')}
            </button>
          </div>
        ) : null}
        {list && pages > 1 ? (
          <nav className="pb-pager" aria-label={t('pinkbook.page', {p: page, n: pages})}>
            <button type="button" className="chip-btn" disabled={page <= 1} onClick={() => update({p: page - 1})}>
              {t('pinkbook.prev')}
            </button>
            <span aria-live="polite">{t('pinkbook.page', {p: num(page), n: num(pages)})}</span>
            <button type="button" className="chip-btn" disabled={page >= pages} onClick={() => update({p: page + 1})}>
              {t('pinkbook.next')}
            </button>
          </nav>
        ) : null}
      </div>
    </div>
  );
}

/** One work: reference, railway, what it is (status), the key amounts; it opens our rail page or the book's page. */
export function PbItem({r, t, url, year, spentUpto}: {r: PinkBookRow; t: T; url: string | null; year: string; spentUpto: string}) {
  const pct = r.cost && r.spent ? Math.round((r.spent / r.cost) * 100) : null;
  const over = pbOver(r);
  const bookHref = url ? url + (r.page ? '#page=' + r.page : '') : null;
  const title = r.title ?? t('pinkbook.hindi_only');
  return (
    <li className="pb-row" data-over={over || undefined}>
      <p className="pb-ref">
        {t('pinkbook.ref', {zone: unitName(t, r.zone), item: r.item})}
        {r.head ? t('list.dot') + headName(t, r.head) : ''}
      </p>
      <h3 className="pb-title">
        {r.project ? (
          <Link prefetch={false} href={railHref(r.project)}>
            {title}
          </Link>
        ) : bookHref ? (
          <a href={bookHref} target="_blank" rel="noopener noreferrer">
            {title}
          </a>
        ) : (
          title
        )}
      </h3>
      <p className="pb-tags">
        {r.stage && t.has('pinkbook.stage.' + r.stage) ? <span className="pb-tag">{t('pinkbook.stage.' + r.stage)}</span> : null}
        {over ? <span className="pb-tag is-late">{t('pinkbook.flag.over')}</span> : null}
        {r.pending ? <span className="pb-tag is-warn">{t('pinkbook.flag.pending')}</span> : null}
      </p>
      <p className="pb-money">
        {r.cost ? <b>{t('pinkbook.row_cost', {amount: crore(t, r.cost)})}</b> : null}
        {r.cost ? t('list.comma') : null}
        <span className={over ? 'is-late' : undefined}>
          {r.spent ? t('pinkbook.row_spent', {amount: crore(t, r.spent), pct: pct === null ? '—' : num(pct), date: date(t, spentUpto)}) : t('pinkbook.row_spent_none', {date: date(t, spentUpto)})}
        </span>
        {r.outlay ? t('list.dot') + t('pinkbook.row_outlay', {year, amount: crore(t, r.outlay)}) : null}
      </p>
      <p className="pb-open">
        {r.project ? (
          <Link prefetch={false} className="go-link" href={railHref(r.project)}>
            {t('pinkbook.open_project')}
          </Link>
        ) : null}
        {bookHref ? (
          <a className="pb-book" href={bookHref} target="_blank" rel="noopener noreferrer">
            {t('pinkbook.open_book', {page: r.page ?? '—'})}
          </a>
        ) : null}
      </p>
    </li>
  );
}
