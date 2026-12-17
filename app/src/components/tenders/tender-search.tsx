'use client';
// The /tenders/ page's one list: search every exported tender (title, tender ID, organisation, place, NH / SH number,
// km text) with filters and sorts, the state of all of it in the URL (?q=…&state=…). The index (d/tsearch.json, one
// file built by scripts/prepare-extra.mjs) loads on the first focus of the bar or the first filter used; until then
// the list shows the biggest open tenders, rendered with the page. The controls are the shared ListBar.
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import type {Aggregator, TenderRow} from '@/lib/model-extra';
import {useT} from '../i18n-client';
import {num} from '@/i18n';
import {asset} from '@/lib/paths';
import {TenderItem} from './tender-list';
import {haystack, matches, tokens} from './search-text';
import {ListBar, latinless} from '../frame/list-bar';

type Index = {as_of: string; org: string[]; portal: string[]; url: (string | null)[]; sector: string[]; kind: string[]; state: string[]; district: string[]; basis: string[]; /** contract 2.45: the aggregators rows were read from (JSON) */ agg?: string[]; rows: unknown[][]};
/** d/tsearch-<lang>.json: the readable titles of one language in the index's row order (contract 2.34: hi, 2.36: bn mr
 *  te ta gu): `hi` in the Hindi file (as in 2.34), `titles` in the others */
type LocalTitles = {as_of: string; n: number; titles?: (string | 0)[]; hi?: (string | 0)[]};
type Row = TenderRow & {hay: string; stateSlug: string};

const slugOf = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
let indexPromise: Promise<Row[]> | null = null;
/** The titles in the page's language (not on English pages): null when the file is missing or does not match the
 *  index. */
const loadLocal = (locale: string, n: () => number): Promise<(string | 0)[] | null> =>
  locale === 'en'
    ? Promise.resolve(null)
    : fetch(asset(`d/tsearch-${locale}.json`))
        .then((r) => (r.ok ? (r.json() as Promise<LocalTitles>) : null))
        .then((h) => {
          const titles = h?.titles ?? h?.hi;
          return titles && titles.length === n() ? titles : null;
        })
        .catch(() => null);
/** The decoded search index (fetched once per page; on Hindi pages with the readable Hindi titles). */
export function loadTenderIndex(locale = 'en'): Promise<Row[]> {
  if (!indexPromise)
    indexPromise = fetch(asset('d/tsearch.json'))
      .then((r) => {
        if (!r.ok) throw new Error('tsearch ' + r.status);
        return r.json() as Promise<Index>;
      })
      .then(async (ix) => [ix, await loadLocal(locale, () => ix.rows.length)] as const)
      .then(([ix, localTitles]) => {
        const at = <X,>(a: X[], i: unknown) => (typeof i === 'number' && i >= 0 ? a[i] ?? null : null);
        const aggs = (ix.agg ?? []).map((j) => JSON.parse(j) as Aggregator);
        return ix.rows.map((x, i) => {
          const [id, tid, ref, title, org, portal, sector, kind, state, district, published, due0, due, ext, basis, corr, slip, cost, est, live, project, en, aggI, aggPage] = x as [string, string | 0, string | 0, string, number, number, number, number, number, number, string | 0, string | 0, string | 0, number | null, number, number | null, number | null, number | null, 0 | 1, 0 | 1, string | 0, string | 0 | undefined, number | undefined, string | 0 | undefined];
          // contract 2.45: a row read from FreeTender's open data, with its notice page there
          const aggBase = at(aggs, aggI);
          const agg: Aggregator | null = aggBase ? {...aggBase, page: aggPage || null} : null;
          const loc = localTitles?.[i];
          const row: TenderRow = {
            id,
            tid: tid || null,
            ref: ref || null,
            title,
            tp: en || loc ? {...(en ? {en} : {}), ...(loc ? {[locale]: loc} : {})} : null,
            org: at(ix.org, org),
            portal: at(ix.portal, portal),
            sector: at(ix.sector, sector),
            kind: at(ix.kind, kind),
            mode: null,
            state: at(ix.state, state),
            district: at(ix.district, district),
            published: published || null,
            due0: due0 || due || null,
            due: due || null,
            ext,
            ext_basis: at(ix.basis, basis),
            corr,
            slip,
            cost,
            est: !!est,
            status: live ? 'live' : 'closed',
            project: project || null,
            url: agg?.page ?? at(ix.url, portal),
            via: null,
            agg,
          };
          return {...row, hay: haystack(row), stateSlug: slugOf(row.state ?? '')};
        });
      })
      .catch((e) => {
        indexPromise = null;
        throw e;
      });
  return indexPromise;
}

type Sort = 'closing' | 'extended' | 'newest' | 'biggest';
type F = {q: string; state: string; sector: string; kind: string; status: string; ext: boolean; value: string; sort: Sort};
const DEFAULT: F = {q: '', state: '', sector: '', kind: '', status: 'open', ext: false, value: '', sort: 'biggest'};
const VALUES: Record<string, [number, number]> = {lt1: [0, 1], '1-10': [1, 10], '10-100': [10, 100], gt100: [100, Infinity]};
const SORTS: Sort[] = ['biggest', 'extended', 'closing', 'newest'];
const PAGE = 12;

function readUrl(): F {
  const p = new URLSearchParams(location.search);
  const sort = p.get('sort') as Sort | null;
  return {
    q: p.get('q') ?? '',
    state: p.get('state') ?? '',
    sector: p.get('sector') ?? '',
    kind: p.get('kind') ?? '',
    status: p.get('status') ?? DEFAULT.status,
    ext: p.get('ext') === '1',
    value: p.get('value') ?? '',
    sort: sort && SORTS.includes(sort) ? sort : DEFAULT.sort,
  };
}
function writeUrl(f: F) {
  const p = new URLSearchParams();
  if (f.q.trim()) p.set('q', f.q.trim());
  for (const k of ['state', 'sector', 'kind', 'value'] as const) if (f[k]) p.set(k, f[k]);
  if (f.status !== DEFAULT.status) p.set('status', f.status);
  if (f.ext) p.set('ext', '1');
  if (f.sort !== DEFAULT.sort) p.set('sort', f.sort);
  const qs = p.toString();
  history.replaceState(null, '', qs ? '?' + qs : location.pathname);
}
const isDefault = (f: F) => JSON.stringify({...f, q: f.q.trim()}) === JSON.stringify(DEFAULT);

export function TenderSearch({asOf, states, sectors, kinds, live, initial}: {asOf: string; states: {name: string; slug: string}[]; sectors: string[]; kinds: string[]; live: number; initial: TenderRow[]}) {
  const t = useT();
  const [f, setF] = useState<F>(DEFAULT);
  const [qLive, setQLive] = useState(''); // what the box shows; f.q follows it after a short pause
  const [rows, setRows] = useState<Row[] | null>(null);
  const [state, setState] = useState<'idle' | 'loading' | 'error'>('idle');
  const [shown, setShown] = useState(PAGE);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(() => {
    if (rows || state === 'loading') return;
    setState('loading');
    loadTenderIndex(t.locale)
      .then((r) => {
        setRows(r);
        setState('idle');
      })
      .catch(() => setState('error'));
  }, [rows, state, t.locale]);

  useEffect(() => {
    const u = readUrl();
    setF(u);
    setQLive(u.q);
    if (!isDefault(u)) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const update = (patch: Partial<F>) => {
    load();
    setF((cur) => {
      const next = {...cur, ...patch};
      writeUrl(next);
      return next;
    });
    setShown(PAGE);
  };
  const onQuery = (v: string) => {
    setQLive(v);
    load();
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => update({q: v}), 180);
  };

  const slugByName = useMemo(() => new Map(states.map((s) => [s.name, s.slug])), [states]);
  const list = useMemo(() => {
    if (!rows) return null;
    const toks = tokens(f.q);
    const v = VALUES[f.value];
    const open = (r: Row) => r.status === 'live'; // on the portal's live list: the headline's and the states' count
    const l = rows.filter(
      (r) =>
        (!f.state || r.stateSlug === f.state || slugByName.get(r.state ?? '') === f.state) &&
        (!f.sector || r.sector === f.sector) &&
        (!f.kind || r.kind === f.kind) &&
        (f.status === 'all' || (f.status === 'open' ? open(r) : !open(r))) &&
        (!f.ext || (r.ext ?? 0) > 0) &&
        (!v || (r.cost !== null && r.cost >= v[0] && r.cost < v[1])) &&
        (toks.length ? matches(r.hay, toks) : !latinless(f.q)),
    );
    if (f.sort === 'closing') l.sort((a, b) => Number((a.due ?? '') < asOf) - Number((b.due ?? '') < asOf) || String(a.due ?? '9').localeCompare(String(b.due ?? '9')));
    if (f.sort === 'extended') l.sort((a, b) => (b.ext ?? -1) - (a.ext ?? -1) || (b.slip ?? 0) - (a.slip ?? 0));
    if (f.sort === 'newest') l.sort((a, b) => String(b.published ?? '').localeCompare(String(a.published ?? '')));
    if (f.sort === 'biggest') l.sort((a, b) => (b.cost ?? -1) - (a.cost ?? -1));
    return l;
  }, [rows, f, asOf, slugByName]);

  const view = list ?? (isDefault({...f, q: ''}) ? initial : []);
  const clear = () => {
    setQLive('');
    update(DEFAULT);
  };
  return (
    <div className="f-list tsearch">
      <ListBar
        query={qLive}
        onQuery={onQuery}
        label={t('tenders.search.label')}
        placeholder={t('tenders.search.placeholder')}
        onTouch={load}
        filters={[
          {key: 'state', label: t('rail.filter_state'), all: t('tenders.search.state_all'), value: f.state, onChange: (v) => update({state: v}), options: states.map((x) => ({value: x.slug, label: t.place(x.name)}))},
          {key: 'sector', label: t('tenders.sector_all'), all: t('tenders.sector_all'), value: f.sector, onChange: (v) => update({sector: v}), options: sectors.map((x) => ({value: x, label: t('tenders.sector.' + x)}))},
          {key: 'kind', label: t('tenders.kind_all'), all: t('tenders.kind_all'), value: f.kind, onChange: (v) => update({kind: v}), options: kinds.map((x) => ({value: x, label: t('tenders.kind.' + x)}))},
          {key: 'status', label: t('tenders.search.status_label'), base: DEFAULT.status, value: f.status, onChange: (v) => update({status: v}), options: ['open', 'closed', 'all'].map((x) => ({value: x, label: t('tenders.search.status.' + x)}))},
          {key: 'value', label: t('tenders.search.value.all'), all: t('tenders.search.value.all'), value: f.value, onChange: (v) => update({value: v}), options: Object.keys(VALUES).map((k) => ({value: k, label: t('tenders.search.value.' + k)}))},
        ]}
        extra={
          <label className="check">
            <input type="checkbox" checked={f.ext} onChange={(e) => update({ext: e.target.checked})} />
            {t('tenders.extended_only')}
          </label>
        }
        sort={{value: f.sort, onChange: (v) => update({sort: v as Sort}), options: SORTS.map((k) => ({value: k, label: t('tenders.search.sort.' + k)}))}}
        count={list ? t('tenders.search.count', {n: list.length}) : t('tenders.search.teaser', {n: num(live)})}
        onClear={!isDefault(f) || qLive ? clear : null}
      />
      <div className="tenders" aria-busy={state === 'loading' || undefined}>
        {state === 'loading' ? <p role="status" className="f-list-msg">{t('tenders.search.loading')}</p> : null}
        {state === 'error' ? <p role="alert" className="f-list-msg">{t('tenders.failed')}</p> : null}
        {view.length ? (
          <ul className="tn-list">
            {view.slice(0, shown).map((r) => (
              <TenderItem key={r.id} r={r} t={t} asOf={asOf} short timeline />
            ))}
          </ul>
        ) : list ? (
          <p className="f-list-msg">{latinless(f.q) ? t('i18n.search_latin') : t('tenders.search.none')}</p>
        ) : null}
        {list && list.length > shown ? (
          <button type="button" className="more-btn" onClick={() => setShown((n) => n + PAGE)}>
            {t('tenders.more', {n: Math.min(PAGE, list.length - shown)})}
          </button>
        ) : null}
      </div>
    </div>
  );
}
