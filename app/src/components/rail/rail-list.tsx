'use client';
// Every rail project in one list at full width: search as you type, filter by status, state and type, sort by
// lateness, cost or name (the shared ListBar). The rows (rail/projects.min.json, ~0.5 MB) load once the page is up.
import {useEffect, useMemo, useState} from 'react';
import Link from '@/components/link';
import {useT} from '../i18n-client';
import {money, num, duration, dots} from '@/i18n';
import {addDays} from '@/lib/format';
import {asset, railHref} from '@/lib/paths';
import {RailChip} from '../ui';
import {ListBar, latinless} from '../frame/list-bar';
import {RowsHead, RowCells} from '../frame/rows';
import {Official} from '../lang/official';
import {loadNames} from '@/lib/names-client';

type Row = {id: string; name: string; kind: string; status: string; late_by_days: number | null; state: string | null; states: string[]; districts?: string[]; length_km: number | null; cost_cr: number | null; sanctioned_cr: number | null; latest_cr: number | null; revision_pct: number | null; revision_comparable: boolean | null; target_completion: string | null; route: string | null; dq: boolean};
type Sort = 'late' | 'cost' | 'name';
let p: Promise<Row[]> | null = null;
const load = () =>
  (p ??= fetch(asset('data/rail/projects.min.json'))
    .then((r) => {
      if (!r.ok) throw new Error('rail ' + r.status);
      return r.json() as Promise<{rows: Row[]}>;
    })
    .then((d) => d.rows)
    .catch((e) => {
      p = null;
      throw e;
    }));

// Latin letters and digits, and the letters of the site's Indian scripts (names in the page's language, contract 2.36)
const fold = (s: string) => s.toLowerCase().normalize('NFKD').replace(/[^a-z0-9\u0900-\u0c7f]+/g, ' ').trim();
const STEP = 20; // rows shown at first; "Show more" adds the next 20

export function RailList({states, statuses, asOf, kinds}: {states: string[]; statuses: string[]; asOf: string; kinds: Record<string, string>}) {
  const t = useT();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [err, setErr] = useState(false);
  const [q, setQ] = useState('');
  const [st, setSt] = useState('');
  const [status, setStatus] = useState('');
  const [kind, setKind] = useState('');
  const [sort, setSort] = useState<Sort>('late');
  const [shown, setShown] = useState(STEP);
  useEffect(() => {
    const s = new URLSearchParams(location.search).get('state');
    if (s) setSt(s);
    // the names in the page's language come with the rows (lib/names-client.ts; nothing on English pages)
    Promise.all([load(), loadNames(t.locale)])
      .then(([r]) => setRows(r))
      .catch(() => setErr(true));
  }, [t.locale]);
  useEffect(() => setShown(STEP), [q, st, status, kind, sort]);

  // what the search looks through: name, states, districts, type
  const hay = useMemo(() => new Map((rows ?? []).map((r) => [r.id, fold([r.name, t.named(r.name), r.states.join(' '), r.states.map((x) => t.place(x)).join(' '), (r.districts ?? []).join(' '), (r.districts ?? []).map((x) => t.place(x)).join(' '), kinds[r.kind] ?? ''].join(' '))])), [rows, kinds, t]);
  const words = useMemo(() => fold(q).split(' ').filter(Boolean), [q]);
  // a query in another script finds the names in the page's language; on English pages it finds nothing rather
  // than everything
  const unreadable = latinless(q) && t.locale === 'en';
  const inArea = (r: Row) => !unreadable && (!st || r.states.includes(st)) && (!kind || r.kind === kind) && words.every((w) => hay.get(r.id)?.includes(w));
  // records with no published status stay out of the default list: one line after it brings them in
  const hideNoStatus = !status && !words.length;
  const noStatus = useMemo(() => (hideNoStatus ? (rows ?? []).filter((r) => r.status === 'not_published' && inArea(r)).length : 0), [rows, st, kind, hideNoStatus]); // eslint-disable-line react-hooks/exhaustive-deps
  const list = useMemo(() => {
    const l = (rows ?? []).filter((r) => (status ? r.status === status : !hideNoStatus || r.status !== 'not_published') && inArea(r));
    if (sort === 'late') l.sort((a, b) => (b.late_by_days ?? -1) - (a.late_by_days ?? -1) || (b.revision_comparable ? b.revision_pct ?? 0 : 0) - (a.revision_comparable ? a.revision_pct ?? 0 : 0) || (b.cost_cr ?? 0) - (a.cost_cr ?? 0));
    if (sort === 'cost') l.sort((a, b) => (b.cost_cr ?? -1) - (a.cost_cr ?? -1));
    if (sort === 'name') l.sort((a, b) => t.named(a.name).localeCompare(t.named(b.name), t.tag));
    return l;
  }, [rows, st, status, kind, sort, words, hideNoStatus, unreadable]); // eslint-disable-line react-hooks/exhaustive-deps
  const kindOptions = useMemo(() => {
    const have = new Set((rows ?? []).map((r) => r.kind));
    return Object.entries(kinds)
      .filter(([k]) => !rows || have.has(k))
      .map(([value, label]) => ({value, label}))
      .sort((a, b) => a.label.localeCompare(b.label));
  }, [rows, kinds]);
  const dirty = !!(q || st || status || kind);
  const clear = () => {
    setQ('');
    setSt('');
    setStatus('');
    setKind('');
  };
  return (
    <div className="f-list">
      <ListBar
        query={q}
        onQuery={setQ}
        placeholder={t('frame.rail.search_ph')}
        filters={[
          {key: 'status', label: t('rail.filter_status'), all: t('rail.all_statuses'), value: status, onChange: setStatus, options: statuses.map((s) => ({value: s, label: t('rail.status_short.' + s)}))},
          {key: 'state', label: t('rail.filter_state'), all: t('rail.all_states'), value: st, onChange: setSt, options: states.map((s) => ({value: s, label: t.place(s)}))},
          {key: 'kind', label: t('frame.list.filter_type'), all: t('frame.list.all_types'), value: kind, onChange: setKind, options: kindOptions},
        ]}
        sort={{value: sort, onChange: (v) => setSort(v as Sort), options: (['late', 'cost', 'name'] as const).map((k) => ({value: k, label: t('search.sort.' + k)}))}}
        count={rows ? dots(t, [t('rail.count', {n: list.length}), noStatus ? t('frame.list.hidden_no_status', {n: noStatus}) : null]) : null}
        onClear={dirty ? clear : null}
      />
      {err ? (
        <p role="alert" className="f-list-msg">
          {t('tenders.failed')}
        </p>
      ) : null}
      {!rows && !err ? (
        <p role="status" className="f-list-msg">
          {t('search.loading')}
        </p>
      ) : null}
      {rows ? (
        <>
          <RowsHead cols={[t('frame.list.col.project'), t('frame.list.col.status'), t('frame.list.col.late'), t('frame.list.col.cost'), t('frame.list.col.length')]} />
          {list.length ? (
            <ol className="f-rows">
              {list.slice(0, shown).map((r) => (
                <RailRow key={r.id} r={r} t={t} asOf={asOf} kinds={kinds} />
              ))}
            </ol>
          ) : (
            <p className="f-list-msg">{unreadable ? t('i18n.search_latin') : t('frame.list.none')}</p>
          )}
          {list.length > shown ? (
            <button type="button" className="more-btn" onClick={() => setShown((n) => n + STEP)}>
              {t('search.more', {n: Math.min(STEP, list.length - shown)})}
            </button>
          ) : null}
          {noStatus ? (
            <p className="f-list-msg">
              {t('fold.no_status', {n: noStatus})}{t('list.stop')}{' '}
              <button type="button" className="f-bar-clear" onClick={() => setStatus('not_published')}>
                {t('frame.list.show_no_status')}
              </button>
            </p>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function RailRow({r, t, asOf, kinds}: {r: Row; t: ReturnType<typeof useT>; asOf: string; kinds: Record<string, string>}) {
  const late = !!r.late_by_days && r.late_by_days > 0;
  const lateText = late ? duration(t, addDays(asOf, -(r.late_by_days ?? 0)), asOf) : null;
  return (
    <li>
      <Link prefetch={false} className="f-row" href={railHref(r.id)}>
        <RowCells
          name={
            <>
              {t.named(r.name)}
              <Official t={t} name={r.name} block />
            </>
          }
          sub={dots(t, [kinds[r.kind] ?? r.kind, r.states.map((x) => t.place(x)).join(t('list.comma'))])}
          status={<RailChip status={r.status} late={late} t={t} short />}
          note={lateText}
          noteLate={late}
          notePrefix={t('frame.list.col.late')}
          cost={r.cost_cr ? money(t, r.cost_cr * 1e7, true) : null}
          costNote={r.revision_comparable && r.revision_pct ? t('rail.since_sanction', {pct: r.revision_pct.toFixed(1)}) : null}
          len={r.length_km ? t('frame.list.km', {km: num(r.length_km)}) : null}
          notKnown={t('frame.not_known')}
        />
      </Link>
    </li>
  );
}
