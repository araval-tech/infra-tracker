'use client';
// Every metro and Namo Bharat line in one list at full width: search as you type, filter by status and city, sort by
// lateness, cost or name (the shared ListBar and rows). The rows come with the page (about a hundred lines).
import {useEffect, useMemo, useState} from 'react';
import Link from '@/components/link';
import {useT} from '../i18n-client';
import {money, num, duration, dots} from '@/i18n';
import {addDays} from '@/lib/format';
import {metroHref} from '@/lib/paths';
import {MetroChip} from '../ui';
import {ListBar, latinless} from '../frame/list-bar';
import {RowsHead, RowCells} from '../frame/rows';
import {Official} from '../lang/official';

export type MetroListRow = {id: string; name: string; city: string; state: string; system: string; status: string; late: boolean; late_days: number | null; open_km: number | null; length_km: number | null; stations: number | null; colour: string | null; cost_cr: number | null; cost_scope: string | null; page: boolean};
type Sort = 'late' | 'cost' | 'name';
// Latin letters and digits, and the letters of the site's Indian scripts (names in the page's language, contract 2.36)
const fold = (s: string) => s.toLowerCase().normalize('NFKD').replace(/[^a-z0-9\u0900-\u0c7f]+/g, ' ').trim();
const STEP = 20; // rows shown at first; "Show more" adds the next 20

export function MetroList({rows, statuses, cities, asOf}: {rows: MetroListRow[]; statuses: string[]; cities: string[]; asOf: string}) {
  const t = useT();
  const [q, setQ] = useState('');
  const [status, setStatus] = useState('');
  const [city, setCity] = useState('');
  const [sort, setSort] = useState<Sort>('late');
  const [shown, setShown] = useState(STEP);
  useEffect(() => setShown(STEP), [q, status, city, sort]);
  // what the search looks through: name, city, state, system
  const hay = useMemo(() => new Map(rows.map((r) => [r.id, fold([r.name, t.named(r.name), r.city, t.place(r.city), r.state, t.place(r.state), r.system].join(' '))])), [rows, t]);
  const words = useMemo(() => fold(q).split(' ').filter(Boolean), [q]);
  // a query in another script finds the names in the page's language (the page hands them over, components/lang/
  // names.tsx); on English pages it finds nothing rather than everything
  const unreadable = latinless(q) && t.locale === 'en';
  const inArea = (r: MetroListRow) => !unreadable && (!city || r.city === city) && words.every((w) => hay.get(r.id)?.includes(w));
  // lines no source gives a status for stay out of the default list: one line after it brings them in
  const hideNoStatus = !status && !words.length;
  const noStatus = useMemo(() => (hideNoStatus ? rows.filter((r) => r.status === 'not_confirmed' && inArea(r)).length : 0), [rows, city, hideNoStatus]); // eslint-disable-line react-hooks/exhaustive-deps
  const list = useMemo(() => {
    const l = rows.filter((r) => (status ? r.status === status : !hideNoStatus || r.status !== 'not_confirmed') && inArea(r));
    if (sort === 'late') l.sort((a, b) => (b.late ? b.late_days ?? 0 : -1) - (a.late ? a.late_days ?? 0 : -1) || a.city.localeCompare(b.city) || a.name.localeCompare(b.name));
    if (sort === 'cost') l.sort((a, b) => (b.cost_cr ?? -1) - (a.cost_cr ?? -1));
    if (sort === 'name') l.sort((a, b) => a.name.localeCompare(b.name));
    return l;
  }, [rows, status, city, sort, words, hideNoStatus, unreadable]); // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = !!(q || status || city);
  const clear = () => {
    setQ('');
    setStatus('');
    setCity('');
  };
  return (
    <div className="f-list">
      <ListBar
        query={q}
        onQuery={setQ}
        placeholder={t('frame.metro.search_ph')}
        filters={[
          {key: 'status', label: t('rail.filter_status'), all: t('rail.all_statuses'), value: status, onChange: setStatus, options: statuses.map((s) => ({value: s, label: t('metro.status.' + s)}))},
          {key: 'city', label: t('frame.metro.filter_city'), all: t('frame.metro.all_cities'), value: city, onChange: setCity, options: cities.map((c) => ({value: c, label: t.place(c)}))},
        ]}
        sort={{value: sort, onChange: (v) => setSort(v as Sort), options: (['late', 'cost', 'name'] as const).map((k) => ({value: k, label: t('search.sort.' + k)}))}}
        // the headline counts every line; this list leaves out the ones with no status until asked: say so here,
        // beside the count, so "106 lines" above and "93 lines" here are seen to be the same lines
        count={dots(t, [t('search.metro_city_meta', {n: list.length}), noStatus ? t('frame.list.hidden_no_status', {n: noStatus}) : null])}
        onClear={dirty ? clear : null}
      />
      <RowsHead cols={[t('frame.list.col.line'), t('frame.list.col.status'), t('frame.list.col.late'), t('frame.list.col.cost'), t('frame.list.col.length')]} />
      {list.length ? (
        <ol className="f-rows">
          {list.slice(0, shown).map((r) => (
            <MetroRowItem key={r.id} r={r} t={t} asOf={asOf} />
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
          <button type="button" className="f-bar-clear" onClick={() => setStatus('not_confirmed')}>
            {t('frame.list.show_no_status')}
          </button>
        </p>
      ) : null}
    </div>
  );
}

function MetroRowItem({r, t, asOf}: {r: MetroListRow; t: ReturnType<typeof useT>; asOf: string}) {
  const late = r.late && !!r.late_days;
  const km = (n: number) => num(n, n % 1 ? 1 : 0);
  const cells = (
    <RowCells
      name={
        <>
          <span className="line-sw" style={{background: r.colour ?? 'var(--metro-neutral)'}} aria-hidden="true" /> {t.named(r.name)}
          <Official t={t} name={r.name} block />
        </>
      }
      sub={dots(t, [t.place(r.city), r.stations ? t('metro.stations_n', {n: r.stations}) : null, r.open_km !== null && r.length_km ? t('metro.open_km', {open: km(r.open_km), total: km(r.length_km)}) : null, !r.page ? t('search.not_in_preview') : null])}
      status={<MetroChip status={r.status} late={r.late} t={t} />}
      note={late ? duration(t, addDays(asOf, -(r.late_days ?? 0)), asOf) : null}
      noteLate={late}
      notePrefix={t('frame.list.col.late')}
      cost={r.cost_cr ? money(t, r.cost_cr * 1e7, true) : null}
      costNote={r.cost_cr && r.cost_scope === 'project' ? t('metro.cost_project_short') : r.cost_cr && r.cost_scope === 'part' ? t('metro.cost_part_short') : null}
      len={r.length_km ? t('frame.list.km', {km: km(r.length_km)}) : null}
      notKnown={t('frame.not_known')}
    />
  );
  return (
    <li>
      {r.page ? (
        <Link prefetch={false} className="f-row" href={metroHref(r.id)}>
          {cells}
        </Link>
      ) : (
        <div className="f-row">{cells}</div>
      )}
    </li>
  );
}
