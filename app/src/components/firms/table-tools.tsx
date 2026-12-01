'use client';
// Sorting and filtering for the agency and builder tables (components/firms/viz.css). The table, its rows and the
// sort buttons in its headings are server-rendered (every row a plain link, the page complete without JavaScript);
// this adds the behaviour after hydration and changes no React-rendered node of the table: it reorders the rows and
// sets `hidden` on those a filter leaves out. Filters scope every element with a row's data attributes inside
// `scope` (the table and its chart), so the figures always agree.
//   rows        [data-row] elements; data-kind, data-agencies (space list), data-states (space list of indexes into
//               `states`); the name is the row's first link (or label) text
//   sorting     <th data-key> with a <button class="fv-sort">; cells sort on data-v-<key> of the row (numbers,
//               largest first; -1 = not given, last), or the name for the name column (A first)
import {useEffect, useState} from 'react';
import {useT} from '../i18n-client';
import {num} from '@/i18n';

/** A row's name for search and sorting: its first link, else its bar label. */
const nameOf = (r: HTMLElement) => (r.querySelector('a, .fv-hlabel')?.textContent ?? '').trim().toLowerCase();
/** What a search matches: the row's own search text (data-q: a short and a long name) or its name. */
const searchOf = (r: HTMLElement) => (r.dataset.q ? r.dataset.q.toLowerCase() : nameOf(r));

type Opt = {value: string; label: string};
export function TableTools({table, scope, kinds, agencies, states, search, total, label, searchLabel, searchPh}: {table: string; scope?: string; kinds?: Opt[]; agencies?: Opt[]; states?: Opt[]; search?: boolean; total: number; label: string; searchLabel?: string; searchPh?: string}) {
  const t = useT();
  const [kind, setKind] = useState('');
  const [q, setQ] = useState('');
  const [ag, setAg] = useState('');
  const [st, setSt] = useState('');
  const [shown, setShown] = useState(total);

  // sorting: a click on a heading's button sorts by that column, again reverses it
  useEffect(() => {
    const el = document.getElementById(table);
    if (!el) return;
    const onClick = (e: Event) => {
      const b = (e.target as HTMLElement).closest('button.fv-sort') as HTMLButtonElement | null;
      if (!b) return;
      const th = b.closest('th');
      const key = th?.dataset.key;
      const body = el.querySelector('tbody');
      if (!th || !key || !body) return;
      const text = key === 'name';
      // numbers start with the largest, names with A; a second click reverses
      const was = th.getAttribute('aria-sort');
      const desc = text ? was === 'ascending' : was !== 'descending';
      el.querySelectorAll('thead th[data-key]').forEach((x) => x.setAttribute('aria-sort', 'none'));
      th.setAttribute('aria-sort', desc ? 'descending' : 'ascending');
      const val = (r: HTMLElement) => (text ? nameOf(r) : Number(r.getAttribute('data-v-' + key) ?? '-1'));
      const rows = [...body.querySelectorAll<HTMLElement>('tr[data-row]')];
      rows.sort((a, b2) => {
        const x = val(a), y = val(b2);
        const c = typeof x === 'string' ? x.localeCompare(y as string) : (x as number) - (y as number);
        return desc ? -c : c;
      });
      body.append(...rows);
    };
    el.addEventListener('click', onClick);
    return () => el.removeEventListener('click', onClick);
  }, [table]);

  // filters: every row-like element inside the scope (the table and its chart) follows the same choice. The count
  // is taken in the same pass that hides the rows, after every change of a filter (and once at hydration), so it
  // can never be left at "38 of 38" while rows are hidden (wave 2: it is also announced, and an empty result says so).
  const apply = (f: {kind: string; q: string; ag: string; st: string}) => {
    const root = document.getElementById(scope ?? table);
    if (!root) return;
    const needle = f.q.trim().toLowerCase();
    let n = 0;
    root.querySelectorAll<HTMLElement>('[data-row]').forEach((r) => {
      const ok =
        (!f.kind || r.dataset.kind === f.kind) &&
        (!needle || searchOf(r).includes(needle)) &&
        (!f.ag || (r.dataset.agencies ?? '').split(' ').includes(f.ag)) &&
        (!f.st || (r.dataset.states ?? '').split(' ').includes(f.st));
      r.hidden = !ok;
      if (ok && r.tagName === 'TR' && r.closest('#' + table)) n++;
    });
    // a chart left with no bars in this group says so (its rows are hidden, not removed)
    root.querySelectorAll<HTMLElement>('figure.fv-fig').forEach((fig) => {
      const rows = fig.querySelectorAll('[data-row]');
      if (!rows.length) return;
      fig.toggleAttribute('data-none', ![...rows].some((x) => !(x as HTMLElement).hidden));
      fig.dataset.noneText = t('w2h.tbl.chart_none');
    });
    document.getElementById(table)?.closest('.fv-scroll')?.toggleAttribute('data-none', n === 0);
    setShown(n);
  };
  const set = (patch: Partial<{kind: string; q: string; ag: string; st: string}>) => {
    const next = {kind, q, ag, st, ...patch};
    if (patch.kind !== undefined) setKind(patch.kind);
    if (patch.q !== undefined) setQ(patch.q);
    if (patch.ag !== undefined) setAg(patch.ag);
    if (patch.st !== undefined) setSt(patch.st);
    apply(next);
  };
  useEffect(() => {
    apply({kind, q, ag, st});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const filtered = !!(kind || q.trim() || ag || st);

  return (
    <div className="fv-tools" role="group" aria-label={label} data-slot="table-tools">
      {kinds?.length ? (
        <ul className="chips state-chips" aria-label={t('firms.v.filters_label')}>
          {[{value: '', label: t('firms.v.filter_all')}, ...kinds].map((k) => (
            <li key={k.value || 'all'}>
              <button type="button" className="chip-btn" aria-pressed={kind === k.value} onClick={() => set({kind: k.value})} data-kind-filter={k.value}>
                {k.label}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {search ? (
        <input type="search" value={q} onChange={(e) => set({q: e.target.value})} placeholder={searchPh ?? t('firms.v.search_ph')} aria-label={searchLabel ?? t('firms.v.search_label')} data-slot="table-search" />
      ) : null}
      {agencies?.length ? (
        <select value={ag} onChange={(e) => set({ag: e.target.value})} aria-label={t('firms.v.agency_any')} data-slot="table-agency">
          <option value="">{t('firms.v.agency_any')}</option>
          {agencies.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      ) : null}
      {states?.length ? (
        <select value={st} onChange={(e) => set({st: e.target.value})} aria-label={t('firms.v.state_any')} data-slot="table-state">
          <option value="">{t('firms.v.state_any')}</option>
          {states.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      ) : null}
      <span className="fv-count" aria-live="polite" data-slot="table-count">
        {t('firms.v.shown', {n: num(shown), total: num(total)})}
      </span>
      {filtered && !shown ? (
        <span className="hb-empty fv-none" data-slot="table-none">
          <strong>{t('w2h.tbl.none')}</strong>
          <button type="button" className="hb-clear" onClick={() => set({kind: '', q: '', ag: '', st: ''})}>
            {t('frame.list.clear')}
          </button>
        </span>
      ) : null}
    </div>
  );
}
