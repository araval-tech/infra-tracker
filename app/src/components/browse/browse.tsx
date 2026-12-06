// The plain list pages (/highways/…, /rail/<state>/): every project as an ordinary link, so each project page can be
// reached, by people and by search engines, without the map or the search box. Server components, no hooks.
import Link from '@/components/link';
import type {T} from '@/i18n';
import {num, dots} from '@/i18n';
import type {BrowseRow, BrowseRailRow} from '@/lib/data';
import {projectHref, railHref} from '@/lib/paths';
import {titleOf, officialOf} from '@/lib/titles';
import {OpenOnHash} from '@/components/open-on-hash';
import {isBuilding, isLate} from '@/lib/status';

export const highwaysHref = (slug?: string) => (slug ? `/highways/${slug}/` : '/highways/');
export const railStateHref = (slug: string) => `/rail/${slug}/`;

export type Counts = {n: number; built: number; late: number; done: number; older: number};
export function countRows(rows: BrowseRow[]): Counts {
  const c = {n: rows.length, built: 0, late: 0, done: 0, older: 0};
  for (const r of rows) {
    if (isBuilding(r.s, r.w)) c.built++;
    if (isLate(r.s, r.w)) c.late++;
    if (r.s === 'completed') c.done++;
    if (r.o) c.older++;
  }
  return c;
}
/** "12 being built (5 late), 30 done, 40 older records": only the counts that are not zero. */
export function countWords(c: Counts, t: T): string[] {
  return [c.built ? t(c.late ? 'browse.being_built_late' : 'browse.being_built', {n: num(c.built), late: num(c.late)}) : null, c.done ? t('browse.done', {n: num(c.done)}) : null, c.older ? t('browse.older', {n: c.older}) : null].filter((x): x is string => !!x);
}

const km = (t: T, n: number | null) => (n ? t('browse.km', {km: num(n, n % 1 ? 1 : 0)}) : null);
/** A list row's official English name, on its own small line under the translated one (data contract 2.36). */
function OfficialLine({name}: {t: T; name: string | null}) {
  return name ? (
    <span className="b-official" lang="en" dir="ltr" data-slot="official-name">
      {name}
    </span>
  ) : null;
}

export function ProjectLinks({rows, t, place}: {rows: BrowseRow[]; t: T; place?: 'district' | 'state'}) {
  return (
    <ul className="b-list">
      {rows.map((r) => (
        <li key={r.id}>
          {r.np ? (
            // a record only a register lists: counted here, no page of its own to link to
            <span className="b-row b-nolink">
              <span className="b-name">{titleOf(t, r.t, r.tk)}</span>
              <OfficialLine t={t} name={officialOf(t, r.t, r.tk)} />
              <span className="b-meta">
                <span className={r.s === 'uc_late' ? 'is-late' : undefined}>{t('status_short.' + r.s)}</span>
                {[km(t, r.km), place === 'state' ? r.st.map((x) => t.place(x)).join(t('list.comma')) : t.place(r.d), t('browse.register_only')].filter(Boolean).map((x) => t('list.dot') + x)}
              </span>
            </span>
          ) : (
            <Link prefetch={false} className="b-row" href={projectHref(r.id)}>
              <span className="b-name">{titleOf(t, r.t, r.tk)}</span>
              <OfficialLine t={t} name={officialOf(t, r.t, r.tk)} />
              <span className="b-meta">
                <span className={r.s === 'uc_late' ? 'is-late' : undefined}>{t('status_short.' + r.s)}</span>
                {[km(t, r.km), place === 'state' ? r.st.map((x) => t.place(x)).join(t('list.comma')) : t.place(r.d), r.o ? t('browse.older_tag') : null].filter(Boolean).map((x) => t('list.dot') + x)}
              </span>
            </Link>
          )}
        </li>
      ))}
    </ul>
  );
}

export function RailLinks({rows, t}: {rows: BrowseRailRow[]; t: T}) {
  return (
    <ul className="b-list">
      {rows.map((r) => (
        <li key={r.id}>
          <Link prefetch={false} className="b-row" href={railHref(r.id)}>
            <span className="b-name">{t.named(r.t)}</span>
            <OfficialLine t={t} name={t.official(r.t)} />
            <span className="b-meta">
              <span className={r.late ? 'is-late' : undefined}>{dots(t, [t('rail.status_short.' + r.s), r.late ? t('browse.late_word') : null])}</span>
              {[r.k ? t.msg(r.k) : null, km(t, r.km)].filter(Boolean).map((x) => t('list.dot') + x)}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** A wrap of links with a count each (states, NH numbers). */
export function CountChips({items}: {items: {key: string; href: string; label: string; n?: number; title?: string | null}[]}) {
  return (
    <ul className="chips state-chips">
      {items.map((x) => (
        <li key={x.key}>
          <Link prefetch={false} className="chip-btn" href={x.href} title={x.title ?? undefined}>
            {x.label}
            {x.n !== undefined ? <span className="count"> {num(x.n)}</span> : null}
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** Rows shown open in a long status-grouped list (a state's rail or state-road list) before the rest fold. */
export const OPEN_ROWS = 25;
/**
 * One status group of a long list. The first group shows its first OPEN_ROWS rows and folds the rest under
 * "Show N more"; every later group of a long list (`fold`) folds whole under its heading. Folded rows stay in the
 * page as plain links, so every record is still reachable by readers and crawlers; a jump link (#id) opens its fold.
 */
export function ListGroup<R>({id, title, rows, render, first, fold, t}: {id: string; title: React.ReactNode; rows: R[]; render: (rows: R[]) => React.ReactNode; first: boolean; fold: boolean; t: T}) {
  if (fold && !first)
    return (
      <details className="f-sec b-group b-fold" id={id}>
        <summary>
          <h2>{title}</h2>
        </summary>
        {render(rows)}
        <OpenOnHash id={id} hash={'#' + id} />
      </details>
    );
  const head = fold ? rows.slice(0, OPEN_ROWS) : rows;
  const rest = fold ? rows.slice(OPEN_ROWS) : [];
  return (
    <section className="f-sec b-group" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      {render(head)}
      {rest.length ? (
        <details className="fold-line">
          <summary>{t('search.more', {n: rest.length})}</summary>
          {render(rest)}
        </details>
      ) : null}
    </section>
  );
}
