'use client';
// Live tenders: one list with filters (kind of work, contract type, deadline pushed back) and sorting (most extended,
// closing soon, biggest, newest). Rows come inline (a project's linked tenders) or are fetched lazily from the
// per-state / per-district files the first time the list nears the viewport.
import {useEffect, useMemo, useRef, useState} from 'react';
import {officialIfRewritten, tenderTitle, type TitlePlain} from './title';
import {OfficialLine} from './official-line';
import Link from '@/components/link';
import type {TenderRow} from '@/lib/model-extra';
import {useT} from '../i18n-client';
import {date, money, num, daySpan, dots} from '@/i18n';
import {rich} from '../rich';
import {latinless} from '../frame/list-bar';
import {asset} from '@/lib/paths';
import {projectLink} from './project-link';
import {haystack, matches, roadNo, tokens} from './search-text';
import {glossOf} from './gloss';
import {External} from '../icons';
import {DeadlineSlide} from '../hubs/deadline-slide';
import {TenderDetailToggle} from './tender-detail';
import {ListOutageNote} from './outage';
import {PORTAL_LABEL, OWN_PAGE} from '@/lib/tender-portals';
import {AggLine, AggCount, aggClosed, aggOf} from './aggregator';
import type {Aggregator} from '@/lib/model-extra';

/** c and d[][2] count LIVE tenders (the files also list those closed in the last 60 days) */
type DirState = {n: string; s: string; sp: 0 | 1; c: number; x: number; d: [name: string, slug: string, live: number, x: number, file: 0 | 1][]};
/** np: linked projects that have no page of their own (no link is drawn to them) */
export type TenderDir = {as_of: string; sectors: string[]; kinds: string[]; states: DirState[]; np?: string[]};

let dirPromise: Promise<TenderDir> | null = null;
export function loadTenderDir(): Promise<TenderDir> {
  if (!dirPromise)
    dirPromise = fetch(asset('d/tenders.json'))
      .then((r) => {
        if (!r.ok) throw new Error('tenders ' + r.status);
        return r.json() as Promise<TenderDir>;
      })
      .catch((e) => {
        dirPromise = null;
        throw e;
      });
  return dirPromise;
}

type Raw = Record<string, unknown> & {id: string; title: string};
const toRow = (r: Raw): TenderRow => ({
  id: r.id,
  tid: (r.tender_id as string) ?? null,
  ref: (r.ref as string) ?? null,
  title: r.title,
  tp: (r.title_plain as TitlePlain) ?? null,
  org: (r.org as string) ?? null,
  portal: (r.portal as string) ?? null,
  sector: (r.sector as string) ?? null,
  kind: (r.kind as string) ?? null,
  mode: (r.mode as string) ?? null,
  state: (r.state as string) ?? null,
  district: (r.district as string) ?? null,
  published: (r.published as string) ?? null,
  due0: (r.closing_original as string) ?? null,
  due: (r.closing_current as string) ?? null,
  ext: (r.extensions as number) ?? null,
  ext_basis: (r.extensions_basis as string) ?? null,
  corr: (r.corrigenda_seen as number) ?? null,
  slip: (r.days_slipped as number) ?? null,
  // crore; from the rupee amount when there is one (est_cost_cr has 2 decimals: a ₹8.50 lakh works would read ₹9 lakh)
  cost: typeof r.est_cost_inr === 'number' ? r.est_cost_inr / 1e7 : ((r.est_cost_cr as number) ?? null),
  est: !!r.est_cost_is_estimate,
  status: (r.status as string) ?? 'live',
  project: (r.project as string) ?? null,
  url: (r.url as string) ?? null,
  via: null,
  // contract 2.45: read from FreeTender's open data (who gave it, its licence, the portal it read it from)
  agg: (r.aggregator as Aggregator) ?? null,
});
const fileCache = new Map<string, Promise<TenderRow[]>>();
function loadFile(path: string) {
  if (!fileCache.has(path))
    fileCache.set(
      path,
      fetch(asset(path))
        .then((r) => {
          if (!r.ok) throw new Error(path + ' ' + r.status);
          return r.json() as Promise<{rows: Raw[]}>;
        })
        .then(async (d) => {
          const np = new Set((await loadTenderDir().catch(() => null))?.np ?? []);
          return (d.rows ?? []).map(toRow).map((r) => (r.project && np.has(r.project) ? {...r, project: null} : r));
        })
        .catch((e) => {
          fileCache.delete(path);
          throw e;
        }),
    );
  return fileCache.get(path)!;
}
/** A state's rows, or one district's (split states keep each district in its own file). */
export async function loadTenderRows(state: string, district?: string | null): Promise<TenderRow[]> {
  const dir = await loadTenderDir();
  const st = dir.states.find((s) => s.s === state);
  if (!st) return [];
  if (st.sp) {
    if (!district) return [];
    const d = st.d.find((x) => x[1] === district);
    return d && d[4] ? loadFile(`data/tenders/${state}/${district}.json`) : [];
  }
  const rows = await loadFile(`data/tenders/${state}.json`);
  if (!district) return rows;
  const d = st.d.find((x) => x[1] === district);
  return rows.filter((r) => (district === 'district-unknown' ? !r.district : d && r.district === d[0]));
}

const skeleton = (s: string) => s.toLowerCase().replace(/[^a-z]/g, '').replace(/[aeiouyh]/g, '').replace(/(.)\1+/g, '$1');
/** Find a state (and district) in the tender directory from display names; district spellings vary (Jagtial / Jagitial). */
export function findArea(dir: TenderDir, state: string | null | undefined, district?: string | null) {
  if (!state) return null;
  const st = dir.states.find((s) => s.n.toLowerCase() === state.toLowerCase());
  if (!st) return null;
  if (!district) return {state: st, district: null};
  const k = skeleton(district);
  const d = st.d.find((x) => x[0] && skeleton(x[0]) === k) ?? null;
  return {state: st, district: d};
}

export {projectLink};

type Sort = 'extended' | 'closing' | 'biggest' | 'newest';
// the GePNIC hint only for a portal row (lib/tender-portals.ts: the agencies' own pages are found by reference)
const idHint = (t: ReturnType<typeof useT>, r: TenderRow) => (r.tid && !OWN_PAGE.has(r.portal ?? '') ? t('tenders.portal_hint', {id: r.tid}) : undefined);

/** A portal's name: its own for the ones we know, else "<ID> eProcurement" */
const portalName = (t: ReturnType<typeof useT>, id: string | null | undefined) => (id ? PORTAL_LABEL[id] ?? t('tenders.portal_generic', {portal: id.toUpperCase()}) : null);

/** The readable title in the page's language (contract 2.34), two lines at most (CSS). The tooltip holds the whole
 *  title, the official one as published when it differs, and the short forms the official one uses ("4L = 4-lane"). */
function TenderTitle({r, t}: {r: TenderRow; t: ReturnType<typeof useT>}) {
  const text = tenderTitle(t, r.title, r.tp);
  const official = officialIfRewritten(t, r.title, r.tp);
  const g = glossOf(r.title);
  const tip = [text.length > 100 ? text : null, official ? t('tenders.official_tip', {title: official}) : null, g.length ? dots(t, g.map(([shown, key]) => `${shown} = ${t('tenders.gloss.' + key)}`)) : null].filter(Boolean).join('\n');
  return (
    <h3 className="tn-title tn-title-2" title={tip || undefined}>
      {text}
    </h3>
  );
}

/** The agencies that publish most tenders, by the short name readers know (the full name stays in the link's title). */
const ORG_SHORT: Record<string, string> = {
  'National Highways Authority of India': 'NHAI',
  'Ministry of Road Transport and Highways': 'MoRTH',
  'National Highways and Infrastructure Development Corporation': 'NHIDCL',
  'National Highways & Infrastructure Development Corporation Limited': 'NHIDCL',
  'National Highways and Infrastructure Development Corporation Limited': 'NHIDCL',
};
const orgShort = (org: string | null | undefined) => (org ? ORG_SHORT[org.trim()] ?? org : null);

/** The short row (the tender pages): place / NH · kind of work · value, then the deadline and how often it moved. */
function TenderItemShort({r, t, asOf, names, timeline}: {r: TenderRow; t: ReturnType<typeof useT>; asOf: string; names?: Record<string, string>; timeline?: boolean}) {
  const due = r.due?.slice(0, 10) ?? null;
  const place = r.district ? t('tenders.where', {district: r.district, state: r.state ?? ''}) : t.place(r.state);
  const cost = r.cost !== null && r.cost !== undefined ? (r.est ? t('tenders.history.est', {amount: money(t, r.cost * 1e7, true)}) : money(t, r.cost * 1e7, true)) : null;
  const lead = dots(t, [place, roadNo(r.title), r.sector ? t('tenders.sector.' + r.sector) : null, cost]);
  const portal = portalName(t, r.portal);
  return (
    <li className="tn tn-short" data-slot="tender-row" data-link={r.url ? 'true' : undefined} data-ext={r.ext && r.ext > 0 ? 'true' : undefined}>
      <p className="tn-lead">{lead}</p>
      <TenderTitle r={r} t={t} />
      {/* one muted line: the deadline and how often it moved, who put it out, where to open it (the tender ID is in
          the link's tooltip), and the project page when there is one */}
      <p className="tn-meta tn-src">
        {/* a closing date passed on the export's run date: bids closed, whatever the source last said (issue #65) */}
        {due ? <span className="tn-due">{due < asOf ? aggClosed(t, r.agg, due) ?? t('tenders.history.bids_closed', {date: date(t, due)}) : t('tenders.due', {date: date(t, due)})}</span> : null}
        {r.ext && r.ext > 0 ? (
          <>
            {due ? t('list.dot') : ''}
            <span className="tn-moved is-moved">{t('tenders.pushed_short', {n: r.ext})}</span>
          </>
        ) : null}
        {r.org ? (
          <>
            {due || (r.ext && r.ext > 0) ? t('list.dot') : ''}
            <span title={orgShort(r.org) !== r.org ? r.org : undefined} lang="en">
              {orgShort(r.org)}
            </span>
          </>
        ) : null}
        {r.url ? (
          <>
            {t('list.dot')}
            {/* the whole row opens this link (its ::after covers the row; the row's other controls sit above it) */}
            <a className="src tn-open" href={r.url} target="_blank" rel="noopener noreferrer" title={idHint(t, r)}>
              {portal ? t('tenders.open_on', {portal}) : t('tenders.open_on_portal')}
              <External />
              <span className="sr-only">{t('a11y.external')}</span>
            </a>
          </>
        ) : r.tid ? (
          <span className="tn-id"> {r.tid}</span>
        ) : null}
        {r.project ? (
          <>
            {t('list.dot')}
            <Link prefetch={false} href={projectLink(r.project)}>
              {names?.[r.project] ? t('tenders.linked', {name: names[r.project]}) : t('tenders.linked_open')}
            </Link>
          </>
        ) : null}
      </p>
      {/* contract 2.45: read via FreeTender's open data, not from the portal (which shows us a captcha) */}
      {r.agg ? <AggLine a={r.agg} t={t} /> : null}
      {/* the tender hubs (wave 2): the deadline's slide from its first date to now, drawn */}
      {timeline && r.ext && r.ext > 0 && r.due0 && r.due && r.due0 !== r.due ? <DeadlineSlide t={t} published={r.published} due0={r.due0} due={r.due} ext={r.ext} slip={r.slip} asOf={asOf} /> : null}
      {/* the tender's details (contract 2.22), fetched when opened: every listed tender has a file */}
      <TenderDetailToggle id={r.id} estimate={r.cost !== null && r.cost !== undefined ? {cr: r.cost, est: r.est} : null} />
    </li>
  );
}

export function TenderItem({r, t, asOf, names, short, timeline}: {r: TenderRow; t: ReturnType<typeof useT>; asOf: string; names?: Record<string, string>; short?: boolean; /** the tender hubs: draw a pushed-back deadline's slide (short rows) */ timeline?: boolean}) {
  if (short) return <TenderItemShort r={r} t={t} asOf={asOf} names={names} timeline={timeline} />;
  const due = r.due?.slice(0, 10) ?? null;
  const due0 = r.due0?.slice(0, 10) ?? null;
  const moved =
    r.ext && r.ext > 0
      ? t('tenders.pushed', {n: r.ext, span: daySpan(t, r.slip ?? 0)})
      : r.ext === 0
        ? t('tenders.not_moved')
        : r.ext_basis === 'detail_titles' && r.corr
          ? t('tenders.moves_seen', {n: r.corr})
          : t('tenders.unknown_moves');
  const cost = r.cost !== null && r.cost !== undefined ? (r.est ? t('tenders.cost_est', {amount: money(t, r.cost * 1e7, true)}) : money(t, r.cost * 1e7, true)) : t('tenders.cost_none');
  const portal = portalName(t, r.portal);
  return (
    <li className="tn" data-ext={r.ext && r.ext > 0 ? 'true' : undefined}>
      <div className="tn-top">
        {r.sector ? <span className="tag">{t('tenders.sector.' + r.sector)}</span> : null}
        {r.kind ? <span className="tag">{t('tenders.kind.' + r.kind)}</span> : null}
        <span className={'tn-moved' + (r.ext && r.ext > 0 ? ' is-moved' : '')}>{moved}</span>
      </div>
      <h3 className="tn-title">{tenderTitle(t, r.title, r.tp)}</h3>
      {/* no Details panel on these rows: the official title is on the row itself (phones have no tooltip) */}
      <OfficialLine t={t} title={r.title} tp={r.tp} />
      <p className="tn-meta">
        <span lang="en">{r.org}</span>
        {r.district || r.state ? t('list.dot') + (r.district ? t('tenders.where', {district: r.district, state: r.state ?? ''}) : t.place(r.state)) : ''}
      </p>
      <p className="tn-meta">
        {due0 && due0 !== due
          ? rich(t, 'list.paren', {text: <span className="tn-due">{due ? t('tenders.due', {date: date(t, due)}) : ''}</span>}, {note: t('tenders.due_first', {date: date(t, due0)})})
          : <span className="tn-due">{due ? t('tenders.due', {date: date(t, due)}) : ''}</span>}
        {due && due < asOf ? t('list.dot') + (aggClosed(t, r.agg, due) ?? t('tenders.bids_closed')) : ''}
        {t('list.dot')}
        <span className="tn-cost">{cost}</span>
      </p>
      {r.agg ? <AggLine a={r.agg} t={t} /> : null}
      <p className="tn-meta">
        {r.url ? (
          <a className="src" href={r.url} target="_blank" rel="noopener noreferrer" title={idHint(t, r)}>
            {portal ?? t('tenders.portal_word')}
            <External />
            <span className="sr-only">{t('a11y.external')}</span>
          </a>
        ) : null}
        {r.tid ? <span className="tn-id"> {r.tid}</span> : null}
        {r.project ? (
          <>
            {t('list.dot')}
            <Link prefetch={false} href={projectLink(r.project)}>
              {names?.[r.project] ? t('tenders.linked', {name: names[r.project]}) : t('tenders.linked_open')}
            </Link>
          </>
        ) : null}
      </p>
    </li>
  );
}

/** The count line, with the outage note over it while some rows come from portals that are down. One slot in the
 *  list's tree, as the count line alone was: the rows' Details ids (useId) stay what they were. */
function CountLine({note, rows, counted, children}: {note: boolean; rows: TenderRow[]; /** the rows the count line counts */ counted: TenderRow[]; children: React.ReactNode}) {
  const t = useT();
  const a = aggOf(counted);
  return (
    <>
      {note ? <ListOutageNote rows={rows} /> : null}
      {children}
      {/* contract 2.45: how many of the rows counted came via FreeTender */}
      {a ? <AggCount n={counted.filter((r) => r.agg).length} a={a} t={t} /> : null}
    </>
  );
}

export function TenderList({
  rows: inline,
  source,
  exclude,
  asOf,
  limit = 8,
  filters = true,
  initialSort = 'extended',
  sector,
  names,
  emptyText,
  onCount,
  query,
  short,
  placeholder,
  openOnly,
  timeline,
  outageNote = true,
}: {
  rows?: TenderRow[];
  source?: {state: string; district?: string | null} | null;
  exclude?: string[];
  asOf: string;
  limit?: number;
  filters?: boolean;
  initialSort?: Sort;
  sector?: string;
  names?: Record<string, string>;
  emptyText?: string;
  onCount?: (n: number) => void;
  /** search words (AND): title, tender ID, organisation, district / state, NH / SH numbers (search-text.ts) */
  query?: string;
  /** the short row (tender pages) */
  short?: boolean;
  /** say "Loading…" from the start, before the lazy load begins (a folded panel must never open empty) */
  placeholder?: boolean;
  /** list the open tenders only (the count every district and state shows), with a tick box for those closed recently */
  openOnly?: boolean;
  /** the tender hubs: a pushed-back deadline's slide under each such row */
  timeline?: boolean;
  /** a line over the rows while some come from portals that are down (off where the page says it already) */
  outageNote?: boolean;
}) {
  const t = useT();
  const box = useRef<HTMLDivElement>(null);
  const [loaded, setLoaded] = useState<TenderRow[] | null>(inline ?? null);
  const [state, setState] = useState<'idle' | 'loading' | 'error'>('idle');
  const [fSector, setSector] = useState(sector ?? '');
  const [fKind, setKind] = useState('');
  const [onlyExt, setOnlyExt] = useState(false);
  const [withClosed, setWithClosed] = useState(false);
  const [sort, setSort] = useState<Sort>(initialSort);
  const [shown, setShown] = useState(limit);
  const key = source ? source.state + '/' + (source.district ?? '') : '';
  useEffect(() => {
    if (inline) return setLoaded(inline);
    if (!source) return;
    setLoaded(null);
    const el = box.current;
    let done = false;
    const go = () => {
      if (done) return;
      done = true;
      setState('loading');
      loadTenderRows(source.state, source.district)
        .then((r) => {
          setLoaded(r);
          setState('idle');
        })
        .catch(() => setState('error'));
    };
    if (!el || !('IntersectionObserver' in window)) return go();
    const io = new IntersectionObserver((es) => es.some((e) => e.isIntersecting) && (go(), io.disconnect()), {rootMargin: '600px 0px'});
    io.observe(el);
    return () => io.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, inline]);
  useEffect(() => setShown(limit), [key, fSector, fKind, onlyExt, withClosed, sort, limit, query]);

  const ex = useMemo(() => new Set(exclude ?? []), [exclude]);
  const hay = useMemo(() => new Map((loaded ?? []).map((r) => [r.id, haystack(r)])), [loaded]);
  const toks = useMemo(() => tokens(query ?? ''), [query]);
  // a query in another script finds nothing (the titles are English), rather than everything
  const unreadable = latinless(query);
  const all = useMemo(() => (loaded ?? []).filter((r) => !ex.has(r.id) && (toks.length ? matches(hay.get(r.id) ?? '', toks) : !unreadable)), [loaded, ex, toks, hay, unreadable]);
  const sectors = useMemo(() => [...new Set(all.map((r) => r.sector).filter(Boolean) as string[])], [all]);
  const kinds = useMemo(() => [...new Set(all.map((r) => r.kind).filter(Boolean) as string[])], [all]);
  const list = useMemo(() => {
    let l = all.filter((r) => (!openOnly || withClosed || r.status === 'live') && (!fSector || r.sector === fSector) && (!fKind || r.kind === fKind) && (!onlyExt || (r.ext ?? 0) > 0));
    l = [...l];
    if (sort === 'extended') l.sort((a, b) => (b.ext ?? -1) - (a.ext ?? -1) || (b.slip ?? 0) - (a.slip ?? 0));
    if (sort === 'closing') l.sort((a, b) => Number((a.due ?? '') < asOf) - Number((b.due ?? '') < asOf) || String(a.due ?? '9').localeCompare(String(b.due ?? '9')));
    if (sort === 'biggest') l.sort((a, b) => (b.cost ?? -1) - (a.cost ?? -1));
    if (sort === 'newest') l.sort((a, b) => String(b.published ?? '').localeCompare(String(a.published ?? '')));
    return l;
  }, [all, fSector, fKind, onlyExt, sort, asOf, openOnly, withClosed]);
  const nClosed = useMemo(() => (openOnly ? all.filter((r) => r.status !== 'live').length : 0), [all, openOnly]);
  const nOpenShown = useMemo(() => list.filter((r) => r.status === 'live').length, [list]);

  useEffect(() => {
    if (loaded) onCount?.(list.length);
  }, [loaded, list.length, onCount]);
  return (
    <div ref={box} className="tenders" aria-busy={state === 'loading' || undefined}>
      {state === 'loading' || (placeholder && state === 'idle' && !loaded) ? <p role="status" className="sub">{t('tenders.loading')}</p> : null}
      {state === 'error' ? <p role="alert" className="sub">{t('tenders.failed')}</p> : null}
      {loaded ? (
        all.length ? (
          <>
            {filters && (all.length > 3 || nClosed > 0) ? (
              <fieldset className="tn-filters">
                <legend className="sr-only">{t('tenders.filters')}</legend>
                {sectors.length > 1 ? (
                  <select className="select" value={fSector} onChange={(e) => setSector(e.target.value)} aria-label={t('tenders.sector_all')}>
                    <option value="">{t('tenders.sector_all')}</option>
                    {sectors.map((s) => (
                      <option key={s} value={s}>
                        {t('tenders.sector.' + s)}
                      </option>
                    ))}
                  </select>
                ) : null}
                {kinds.length > 1 ? (
                  <select className="select" value={fKind} onChange={(e) => setKind(e.target.value)} aria-label={t('tenders.kind_all')}>
                    <option value="">{t('tenders.kind_all')}</option>
                    {kinds.map((s) => (
                      <option key={s} value={s}>
                        {t('tenders.kind.' + s)}
                      </option>
                    ))}
                  </select>
                ) : null}
                <label className="check">
                  <input type="checkbox" checked={onlyExt} onChange={(e) => setOnlyExt(e.target.checked)} />
                  {t('tenders.extended_only')}
                </label>
                {nClosed > 0 ? (
                  <label className="check" data-slot="tenders-with-closed">
                    <input type="checkbox" checked={withClosed} onChange={(e) => setWithClosed(e.target.checked)} />
                    {t('tenders.with_closed', {n: num(nClosed)})}
                  </label>
                ) : null}
                <select className="select" value={sort} onChange={(e) => setSort(e.target.value as Sort)} aria-label={t('tenders.sort_label')}>
                  {(['extended', 'closing', 'biggest', 'newest'] as const).map((k) => (
                    <option key={k} value={k}>
                      {t('tenders.sort.' + k)}
                    </option>
                  ))}
                </select>
              </fieldset>
            ) : null}
            {list.length ? (
              <>
                <CountLine note={outageNote} rows={all} counted={list}>
                  <p className="tn-count" aria-live="polite" data-slot="tenders-count">
                    {openOnly
                      ? withClosed && list.length > nOpenShown
                        ? t('tenders.shown_all', {shown: num(Math.min(shown, list.length)), n: num(list.length), open: num(nOpenShown), closed: num(list.length - nOpenShown)})
                        : t('tenders.shown_open', {shown: num(Math.min(shown, list.length)), n: num(list.length)})
                      : t('tenders.shown', {shown: num(Math.min(shown, list.length)), n: num(list.length)})}
                  </p>
                </CountLine>
                <ul className="tn-list">
                  {list.slice(0, shown).map((r) => (
                    <TenderItem key={r.id} r={r} t={t} asOf={asOf} names={names} short={short} timeline={timeline} />
                  ))}
                </ul>
                {list.length > shown ? (
                  <button type="button" className="more-btn" onClick={() => setShown((n) => n + 20)}>
                    {t('tenders.more', {n: Math.min(20, list.length - shown)})}
                  </button>
                ) : null}
              </>
            ) : (
              <p className="gap">{unreadable ? t('i18n.search_latin') : openOnly && !withClosed && nClosed > 0 && !toks.length ? t('tenders.none_open') : t('tenders.none')}</p>
            )}
          </>
        ) : (
          <p className="gap">{unreadable ? t('i18n.search_latin') : emptyText ?? t('tenders.none')}</p>
        )
      ) : null}
    </div>
  );
}
