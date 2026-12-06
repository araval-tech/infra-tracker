'use client';
// Every state highway and city road record in one list: search as you type, filter by status, state and kind, sort
// by lateness, cost or name (the shared ListBar and rows). The rows (d/roads.json) load once the page is up.
import {useEffect, useMemo, useState} from 'react';
import Link from '@/components/link';
import {useT} from '../i18n-client';
import {num, duration, daySpan, dots} from '@/i18n';
import {addDays} from '@/lib/format';
import {asset, roadHref} from '@/lib/paths';
import {roadStatusKey, ROAD_STATUS_ORDER, type RoadRow} from '@/lib/roads';
import {StatusChip} from '../ui';
import {ListBar, latinless} from '../frame/list-bar';
import {RowsHead, RowCells} from '../frame/rows';
import {roadType, roadCost, roadPlace, kmText} from './labels';
import {Official} from '../lang/official';
import {loadNames} from '@/lib/names-client';

type Sort = 'late' | 'cost' | 'name';
let p: Promise<RoadRow[]> | null = null;
const load = () =>
  (p ??= fetch(asset('d/roads.json'))
    .then((r) => {
      if (!r.ok) throw new Error('roads ' + r.status);
      return r.json() as Promise<{rows: RoadRow[]}>;
    })
    .then((d) => d.rows ?? [])
    .catch((e) => {
      p = null;
      throw e;
    }));

// Latin letters and digits, and the letters of the site's Indian scripts (names in the page's language, contract 2.36)
const fold = (s: string) => s.toLowerCase().normalize('NFKD').replace(/[^a-z0-9\u0900-\u0c7f]+/g, ' ').trim();
const STEP = 12; // rows shown at first; "Show more" adds the next 12

/** `fixed`: the list of one state (its page): the state filter is left out. */
export function RoadList({states, asOf, fixed}: {states: string[]; asOf: string; fixed?: string | null}) {
  const t = useT();
  const [rows, setRows] = useState<RoadRow[] | null>(null);
  const [err, setErr] = useState(false);
  const [q, setQ] = useState('');
  const [st, setSt] = useState(fixed ?? '');
  const [status, setStatus] = useState('');
  const [kind, setKind] = useState('');
  const [sort, setSort] = useState<Sort>('late');
  const [shown, setShown] = useState(STEP);
  const fetchRows = () => {
    setErr(false);
    // the names in the page's language come with the rows (lib/names-client.ts; nothing on English pages)
    Promise.all([load(), loadNames(t.locale)])
      .then(([r]) => setRows(r))
      .catch(() => setErr(true));
  };
  useEffect(() => {
    const s = new URLSearchParams(location.search).get('state');
    if (s && !fixed && states.includes(s)) setSt(s);
    fetchRows();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => setShown(STEP), [q, st, status, kind, sort]);

  // what the search looks through: name, state, city, districts, agency, SH numbers, kind
  const hay = useMemo(() => new Map((rows ?? []).map((r) => [r.id, fold([r.n, t.named(r.n), r.sts.join(' '), r.sts.map((x) => t.place(x)).join(' '), r.ci ?? '', t.place(r.ci), r.di.join(' '), r.di.map((x) => t.place(x)).join(' '), r.ag ?? '', r.sh.map((n) => `sh ${n} sh${n}`).join(' '), roadType(t, r)].join(' '))])), [rows, t]);
  const words = useMemo(() => fold(q).split(' ').filter(Boolean), [q]);
  // a query in another script finds the names in the page's language; on English pages it finds nothing rather
  // than everything
  const unreadable = latinless(q) && t.locale === 'en';
  const kindOf = (r: RoadRow) => (r.l === 'cr' ? 'city' : r.k === 'programme' ? 'programme' : 'sh');
  const list = useMemo(() => {
    const l = (rows ?? []).filter((r) => !unreadable && (!st || r.sts.includes(st) || r.st === st) && (!status || r.s === status) && (!kind || kindOf(r) === kind) && words.every((w) => hay.get(r.id)?.includes(w)));
    const live = (r: RoadRow) => (r.s === 'under_construction' ? 0 : r.s === 'completed' ? 2 : 1);
    if (sort === 'late') l.sort((a, b) => b.late - a.late || (b.ld ?? -1) - (a.ld ?? -1) || live(a) - live(b) || (b.cr ?? 0) - (a.cr ?? 0) || a.n.localeCompare(b.n));
    if (sort === 'cost') l.sort((a, b) => (b.cr ?? -1) - (a.cr ?? -1) || (b.usd?.m ?? -1) - (a.usd?.m ?? -1));
    if (sort === 'name') l.sort((a, b) => a.n.localeCompare(b.n));
    return l;
  }, [rows, st, status, kind, sort, words, hay, unreadable]);
  const statuses = useMemo(() => {
    const have = new Set((rows ?? []).map((r) => r.s));
    return [...ROAD_STATUS_ORDER.filter((s) => have.has(s)), ...[...have].filter((s) => !ROAD_STATUS_ORDER.includes(s))];
  }, [rows]);
  const dirty = !!(q || (st && !fixed) || status || kind);
  const clear = () => {
    setQ('');
    setSt(fixed ?? '');
    setStatus('');
    setKind('');
  };
  return (
    <div className="f-list" data-slot="road-list">
      <ListBar
        query={q}
        onQuery={setQ}
        placeholder={t('roads.search_ph')}
        label={t('roads.search_label')}
        filters={[
          {key: 'status', label: t('rail.filter_status'), all: t('rail.all_statuses'), value: status, onChange: setStatus, options: statuses.map((s) => ({value: s, label: t.has('roads.status.' + s) ? t('roads.status.' + s) : s.replace(/_/g, ' ')}))},
          ...(fixed ? [] : [{key: 'state', label: t('rail.filter_state'), all: t('rail.all_states'), value: st, onChange: setSt, options: states.map((s) => ({value: s, label: t.place(s)}))}]),
          {key: 'kind', label: t('frame.list.filter_type'), all: t('frame.list.all_types'), value: kind, onChange: setKind, options: (['sh', 'city', 'programme'] as const).map((k) => ({value: k, label: t('roads.filter_kind.' + k)}))},
        ]}
        sort={{value: sort, onChange: (v) => setSort(v as Sort), options: (['late', 'cost', 'name'] as const).map((k) => ({value: k, label: t('search.sort.' + k)}))}}
        count={rows ? t('roads.count', {n: list.length}) : null}
        onClear={dirty ? clear : null}
      />
      {err ? (
        <p role="alert" className="f-list-msg">
          {t('roads.failed')}{' '}
          <button type="button" className="f-bar-clear" onClick={fetchRows}>
            {t('frame.list.retry')}
          </button>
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
                <li key={r.id}>
                  <Link className="f-row" href={roadHref(r.id)}>
                    <RowCells
                      name={
                        <>
                          {t.named(r.n)}
                          <Official t={t} name={r.n} block />
                        </>
                      }
                      sub={dots(t, [roadType(t, r), r.ag, roadPlace(r, !fixed, t)])}
                      status={<StatusChip s={roadStatusKey(r.s, !!r.late)} t={t} short label={r.sl ?? undefined} />}
                      note={r.late ? (r.ld && asOf ? (r.ld < 60 ? daySpan(t, r.ld) : duration(t, addDays(asOf, -r.ld), asOf)) : t('roads.late_no_days')) : null}
                      noteLate={!!r.late}
                      notePrefix={r.late && r.ld ? t('frame.list.col.late') : null}
                      cost={roadCost(t, r)}
                      costNote={!r.cr && r.usd ? t('roads.usd_short.' + r.usd.w) : null}
                      len={kmText(t, r.km)}
                      notKnown={t('frame.not_known')}
                    />
                  </Link>
                </li>
              ))}
            </ol>
          ) : (
            <p className="f-list-msg">
              {unreadable ? t('i18n.search_latin') : t('frame.list.none')}{' '}
              {dirty ? (
                <button type="button" className="f-bar-clear" onClick={clear}>
                  {t('frame.list.clear_all')}
                </button>
              ) : null}
            </p>
          )}
          {list.length > shown ? (
            <button type="button" className="more-btn" onClick={() => setShown((n) => n + STEP)}>
              {t('search.more', {n: Math.min(STEP, list.length - shown)})}
            </button>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
