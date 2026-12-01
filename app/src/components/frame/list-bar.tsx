'use client';
// The bar above every index list: search as you type, filters, sort, and the count of what is shown.
// Controlled: the page's list component owns the state and does the filtering.
import {useId} from 'react';
import {useT} from '../i18n-client';
import {SearchIcon, Close} from '../icons';

/** Whether a search typed only in another script (Devanagari, Bengali, Tamil …, no Latin letter or digit): the
 *  lists hold English names only, so such a query finds nothing (and says why) rather than matching everything. */
export const latinless = (q: string | null | undefined) => /\p{L}/u.test(q ?? '') && !/[a-z0-9]/i.test((q ?? '').normalize('NFKD'));

/** `all`: the label of the empty choice (left out when every choice is a real one); `base`: the value that counts as "not set". */
export type ListFilter = {key: string; label: string; value: string; all?: string | null; base?: string; options: {value: string; label: string}[]; onChange: (v: string) => void};

export function ListBar({
  query,
  onQuery,
  placeholder,
  filters,
  sort,
  count,
  onClear,
  onTouch,
  extra,
  label,
}: {
  query: string;
  onQuery: (q: string) => void;
  placeholder: string;
  filters: ListFilter[];
  /** left out on a list with one fixed order */
  sort?: {value: string; options: {value: string; label: string}[]; onChange: (v: string) => void} | null;
  /** "412 projects": announced politely as it changes */
  count: string | null;
  /** shown when a filter or the search is set */
  onClear?: (() => void) | null;
  onTouch?: () => void;
  /** one more control after the filters (a checkbox) */
  extra?: React.ReactNode;
  /** the search box's accessible name, when "Search" alone is not enough */
  label?: string;
}) {
  const t = useT();
  const id = useId();
  return (
    <div className="f-bar" onFocus={onTouch} onPointerEnter={onTouch} data-wrap={filters.length > 3 ? 'true' : undefined}>
      <div className="f-bar-search" role="search">
        <label className="sr-only" htmlFor={id + 'q'}>
          {label ?? t('frame.list.search')}
        </label>
        <SearchIcon />
        <input id={id + 'q'} type="search" value={query} onChange={(e) => onQuery(e.target.value)} placeholder={placeholder} autoComplete="off" spellCheck={false} enterKeyHint="search" />
        {query ? (
          <button type="button" className="icon-btn" onClick={() => onQuery('')} aria-label={t('search.clear')}>
            <Close />
          </button>
        ) : null}
      </div>
      {/* the lists are searched by their English names: say so on a page in another language */}
      {t.locale !== 'en' ? <p className="f-bar-hint">{t('i18n.search_latin')}</p> : null}
      {filters.length || sort || extra ? (
      <div className="f-bar-filters">
        {filters.map((f) => (
          <select key={f.key} className="select" value={f.value} onChange={(e) => f.onChange(e.target.value)} aria-label={f.label} data-on={f.value !== (f.base ?? '') ? 'true' : undefined}>
            {f.all != null ? <option value="">{f.all}</option> : null}
            {f.options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        ))}
        {extra}
        {sort ? (
          <label className="f-bar-sort">
            <span>{t('frame.list.sort')}</span>
            <select className="select" value={sort.value} onChange={(e) => sort.onChange(e.target.value)}>
              {sort.options.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          </label>
        ) : null}
      </div>
      ) : null}
      {count || onClear ? (
      <p className="f-bar-count">
        <span aria-live="polite">{count}</span>
        {onClear ? (
          <button type="button" className="f-bar-clear" onClick={onClear}>
            {t('frame.list.clear')}
          </button>
        ) : null}
      </p>
      ) : null}
    </div>
  );
}
