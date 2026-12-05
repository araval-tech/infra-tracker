'use client';
// "Tenders near you": the live tenders of a state or district, worked out from display names (a searched place, or a
// project's state and district), loaded lazily. Also the state tender page's district switcher (?d=<district>).
import {useEffect, useRef, useState} from 'react';
import Link from '@/components/link';
import {useT} from '../i18n-client';
import {num} from '@/i18n';
import {tendersHref} from '@/lib/paths';
import {loadTenderDir, findArea, TenderList, type TenderDir} from './tender-list';
import {loadTenderIndex} from './tender-search';
import {ArrowRight} from '../icons';
import {ListBar} from '../frame/list-bar';
import type {TenderRow} from '@/lib/model-extra';

export function TendersNear({
  state,
  district,
  asOf,
  exclude,
  title,
  sector,
  limit = 5,
  headingLevel = 3,
  inFold = false,
}: {
  state: string | null | undefined;
  district?: string | null;
  asOf: string;
  exclude?: string[];
  /** i18n key with {place} for the heading (functions can't cross into client components) */
  title?: string;
  sector?: string;
  limit?: number;
  headingLevel?: 2 | 3;
  /** inside a folded panel that is always shown: say so when there is nothing to list, instead of rendering nothing */
  inFold?: boolean;
}) {
  const t = useT();
  const [dir, setDir] = useState<TenderDir | null>(null);
  const [n, setN] = useState<number | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    loadTenderDir().then(setDir).catch(() => setFailed(true));
  }, []);
  const area = dir ? findArea(dir, state, district) : null;
  if (!area)
    return inFold ? (
      <p className="sub" role={dir || failed ? undefined : 'status'}>
        {failed ? t('tenders.failed') : dir ? t('frame.tenders.none_near') : t('tenders.loading')}
      </p>
    ) : null;
  const st = area.state;
  const d = area.district;
  const place = d ? d[0] : st.n;
  const H = headingLevel === 2 ? 'h2' : 'h3';
  const href = tendersHref(st.s, d ? d[1] : undefined);
  // a split state lists its rows per district: without a district there is nothing small enough to show inline
  if (st.sp && !d)
    return (
      <div className="near-tenders">
        <H className="near-h">{title ? t(title, {place}) : t('search.tenders_title')}</H>
        <p className="sub">{t('tenders.pick_district', {state: st.n, n: num(st.c)})}</p>
        <Link prefetch={false} className="go-link" href={href}>
          {t('tenders.see_all', {place: st.n})}
          <ArrowRight />
        </Link>
      </div>
    );
  return (
    <div className="near-tenders" hidden={(n === 0 && !inFold) || undefined}>
      <H className="near-h">{title ? t(title, {place}) : t('search.tenders_title')}</H>
      <TenderList source={{state: st.s, district: d ? d[1] : null}} exclude={exclude} asOf={asOf} limit={limit} filters={false} sector={sector} onCount={setN} emptyText={inFold ? t('frame.tenders.none_near') : undefined} placeholder={inFold} />
      {n ? (
        <Link prefetch={false} className="go-link" href={href}>
          {t('tenders.see_all', {place})}
          <ArrowRight />
        </Link>
      ) : null}
    </div>
  );
}

/** The state tender page body: a search box and a district list in one bar, then the list with filters;
 * the district lives in ?d= and the search in ?q=. A split state (rows in per-district files) searched with no
 * district picked uses the site-wide tender index (d/tsearch.json), cut to this state. */
export function StateTenders({state, stateName, split, districts, asOf}: {state: string; stateName: string; split: boolean; districts: {name: string | null; slug: string; n: number; live: number}[]; asOf: string}) {
  const t = useT();
  const [d, setD] = useState<string | null>(null);
  const [q, setQ] = useState('');
  const [qLive, setQLive] = useState('');
  const [ready, setReady] = useState(false);
  const [stateRows, setStateRows] = useState<TenderRow[] | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    const read = () => {
      const p = new URLSearchParams(location.search);
      setD(p.get('d'));
      setQ(p.get('q') ?? '');
      setQLive(p.get('q') ?? '');
    };
    read();
    setReady(true);
    addEventListener('popstate', read);
    return () => removeEventListener('popstate', read);
  }, []);
  const url = (dist: string | null, query: string) => {
    const p = new URLSearchParams();
    if (dist) p.set('d', dist);
    if (query.trim()) p.set('q', query.trim());
    const qs = p.toString();
    return qs ? '?' + qs : location.pathname;
  };
  const pick = (slug: string | null) => {
    setD(slug);
    history.pushState(null, '', url(slug, q));
    // the results sit right under the bar: bring the district list to the top of the screen with the results under
    // it (focus stays on the control, so arrow keys in the district list keep working; the count under the heading
    // is announced as it changes)
    requestAnimationFrame(() => document.getElementById('tn-h')?.scrollIntoView({block: 'start', behavior: 'smooth'}));
  };
  const onQuery = (v: string) => {
    setQLive(v);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      setQ(v);
      history.replaceState(null, '', url(d, v));
    }, 180);
  };
  const wide = split && !d && q.trim().length > 0;
  useEffect(() => {
    if (!wide || stateRows) return;
    loadTenderIndex(t.locale)
      .then((rows) => setStateRows(rows.filter((r) => r.stateSlug === state || r.state === stateName)))
      .catch(() => setStateRows([]));
  }, [wide, stateRows, state, stateName, t.locale]);
  const cur = districts.find((x) => x.slug === d) ?? null;
  return (
    <>
      {/* search and the district list in one bar; the results come straight after it. Districts with no open tender
          are left out of the list (their recently closed tenders are still found by the search). */}
      <ListBar
        query={qLive}
        onQuery={onQuery}
        label={t('tenders.search.label_state', {state: stateName})}
        placeholder={t('tenders.search.placeholder')}
        filters={[
          {
            key: 'district',
            label: t('tenders.district_label'),
            all: split ? t('tenders.district_pick') : t('tenders.district_all'),
            value: d ?? '',
            onChange: (v) => pick(v || null),
            options: districts.filter((x) => x.live > 0 || x.slug === d).map((x) => ({value: x.slug, label: t('tenders.district_option', {district: x.name ?? t('tenders.district_unknown'), n: num(x.live)})})),
          },
        ]}
        count={null}
      />
      <h2 className="tn-h" id="tn-h" data-slot="tenders-results">
        {cur ? (cur.name ? t('tenders.district_title', {district: cur.name}) : t('tenders.district_unknown')) : t('tenders.state_title', {state: stateName})}
      </h2>
      {ready ? (
        wide ? (
          stateRows ? (
            <TenderList rows={stateRows} asOf={asOf} limit={12} query={q} short openOnly initialSort="biggest" timeline outageNote={false} />
          ) : (
            <p role="status" className="sub">
              {t('tenders.search.loading')}
            </p>
          )
        ) : split && !d ? (
          <p className="sub">
            {t('tenders.pick_district', {state: stateName, n: num(districts.reduce((a, x) => a + x.live, 0))})} {t('tenders.pick_hint')}
          </p>
        ) : (
          <TenderList source={{state, district: d}} asOf={asOf} limit={12} query={q} short openOnly initialSort="biggest" timeline outageNote={false} />
        )
      ) : null}
    </>
  );
}
