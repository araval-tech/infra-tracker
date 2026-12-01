'use client';
// /state/: browse by state (docs/redesign/ui-ux-redesign.md). One ranked list of every state and union territory
// and the India map beside it, both shaded / ranked by what the reader picks (highways being built, late, rail,
// metro, live tenders). Pointing at a state on the map, or tapping it, lifts it and names its number; pointing at a
// row lifts its state. The list is complete without the map (and without JavaScript: every row is a plain link).
import {useEffect, useLayoutEffect, useMemo, useRef, useState} from 'react';
import {useT} from '../i18n-client';
import {num} from '@/i18n';
import {latinless} from '../frame/list-bar';
import {METRICS, type Metric} from './india-states';
import {motionOn} from './hub-motion';
import {ArrowRight} from '../icons';

export type DirRow = {slug: string; name: string; en: string; href: string; v: Record<Metric, number>; meta: string};

const VALUE_KEY: Record<Metric, string> = {built: 'hub.p_built', late: 'hub.p_late', rail: 'hub.p_rail', metro: 'hub.p_metro', tenders: 'hub.p_tenders'};
const LABEL_KEY: Record<Metric, string> = {built: 'w2h.sd.m_built', late: 'w2h.sd.m_late', rail: 'hub.rail_title', metro: 'hub.metro_title', tenders: 'hub.tenders_title'};
const norm = (s: string) => s.toLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/[^\p{L}\p{N}]+/gu, ' ').trim();

export function StateDirectory({rows, edges, w, h, map, max}: {rows: DirRow[]; edges: [string, string][]; w: number; h: number; map: React.ReactNode; max: Record<Metric, number>}) {
  const t = useT();
  const [metric, setMetric] = useState<Metric>('built');
  const [q, setQ] = useState('');
  const [hot, setHot] = useState<string | null>(null);
  const [pinned, setPinned] = useState(false);
  const lastPointer = useRef<string>('mouse');
  const listRef = useRef<HTMLOListElement>(null);
  const before = useRef<Map<string, DOMRect> | null>(null);

  // ?by=late keeps the choice in the address (shareable)
  useEffect(() => {
    const by = new URLSearchParams(location.search).get('by') as Metric | null;
    if (by && METRICS.includes(by)) setMetric(by);
  }, []);
  const pick = (m: Metric) => {
    // the rows move to their new places (FLIP): where each one is now, measured before React re-orders them
    if (motionOn() && listRef.current) {
      const r = new Map<string, DOMRect>();
      listRef.current.querySelectorAll<HTMLElement>('li[data-slug]').forEach((li) => r.set(li.dataset.slug!, li.getBoundingClientRect()));
      before.current = r;
    }
    setMetric(m);
    const p = new URLSearchParams(location.search);
    if (m === 'built') p.delete('by');
    else p.set('by', m);
    const qs = p.toString();
    history.replaceState(history.state, '', location.pathname + (qs ? '?' + qs : ''));
  };
  useLayoutEffect(() => {
    const old = before.current;
    before.current = null;
    if (!old || !listRef.current) return;
    listRef.current.querySelectorAll<HTMLElement>('li[data-slug]').forEach((li) => {
      const a = old.get(li.dataset.slug!);
      if (!a) return;
      const b = li.getBoundingClientRect();
      const dy = a.top - b.top;
      if (Math.abs(dy) < 1 || Math.abs(dy) > innerHeight * 1.5) return;
      li.animate([{transform: `translateY(${dy}px)`}, {transform: 'none'}], {duration: 460, easing: 'cubic-bezier(0.16, 1, 0.3, 1)'});
    });
  }, [metric]);

  const unreadable = latinless(q);
  const needle = norm(q);
  const shown = useMemo(() => {
    const hit = rows.filter((r) => !needle || norm(r.name).includes(needle) || norm(r.en).includes(needle) || r.slug.includes(needle.replace(/ /g, '-')));
    const ranked = [...hit].sort((a, b) => b.v[metric] - a.v[metric] || a.name.localeCompare(b.name));
    return {some: ranked.filter((r) => r.v[metric] > 0), none: ranked.filter((r) => !r.v[metric]).sort((a, b) => a.name.localeCompare(b.name))};
  }, [rows, needle, metric]);
  const hotRow = hot ? rows.find((r) => r.slug === hot) ?? null : null;
  const myEdges = useMemo(() => (hot ? edges.map((e, i) => (e[0] === hot || e[1] === hot ? i : -1)).filter((i) => i >= 0) : []), [hot, edges]);

  // the map: pointing lifts a state; a tap (touch) lifts it and shows its number and a link, a second tap opens it
  const slugAt = (e: React.SyntheticEvent) => ((e.target as Element).closest?.('[data-slug]') as HTMLElement | SVGElement | null)?.dataset.slug ?? null;
  const onOver = (e: React.PointerEvent) => {
    if (e.pointerType !== 'mouse' || pinned) return;
    setHot(slugAt(e));
  };
  const onLeave = (e: React.PointerEvent) => {
    if (e.pointerType === 'mouse' && !pinned) setHot(null);
  };
  const onClick = (e: React.MouseEvent) => {
    const s = slugAt(e);
    if (!s) {
      setHot(null);
      setPinned(false);
      return;
    }
    if (lastPointer.current !== 'mouse' && !(pinned && hot === s)) {
      e.preventDefault();
      setHot(s);
      setPinned(true);
    }
  };
  const valueText = (r: DirRow, m: Metric) => t(VALUE_KEY[m], {n: num(r.v[m])});
  const lvl = (k: number) => `calc(${k} * 17%)`;

  const row = (r: DirRow, none?: boolean) => (
    // a render function, not a component: rows keep their DOM nodes across renders (hover, focus, the FLIP)
    <li key={r.slug} data-slug={r.slug} data-hot={hot === r.slug || undefined} className={none ? 'is-none' : undefined}>
      <a
        className="sd-row"
        href={r.href}
        onPointerEnter={(e) => e.pointerType === 'mouse' && !pinned && setHot(r.slug)}
        onPointerLeave={(e) => e.pointerType === 'mouse' && !pinned && setHot(null)}
        onFocus={() => (setPinned(false), setHot(r.slug))}
        onBlur={() => setHot(null)}
      >
        <span className="sd-name" id={'sd-name-' + r.slug} data-vt-title="">
          {r.name}
        </span>
        <span className="sd-val">{none ? '–' : num(r.v[metric])}</span>
        {none ? null : (
          <span className="sd-bar" aria-hidden="true">
            <i style={{width: Math.max(2, (r.v[metric] / Math.max(1, max[metric])) * 100).toFixed(1) + '%'}} />
          </span>
        )}
        <span className="sd-meta">{r.meta}</span>
      </a>
    </li>
  );

  return (
    <div className="sd" data-metric={metric} data-hot={hot ? '' : undefined}>
      <div className="sd-mapcol">
        <figure className="sd-map" aria-labelledby="sd-cap">
          <svg
            className="sd-svg"
            viewBox={`0 0 ${w} ${h}`}
            aria-hidden="true"
            focusable="false"
            onPointerDown={(e) => (lastPointer.current = e.pointerType)}
            onPointerOver={onOver}
            onPointerLeave={onLeave}
            onClick={onClick}
          >
            {map}
            {hotRow ? (
              <g key={hotRow.slug} className="sd-lift" filter="url(#sd-shadow)">
                <g className="sd-lift-in">
                  <g clipPath="url(#sd-clip)">
                    <use href={'#sd-s-' + hotRow.slug} className="sd-lifted" />
                  </g>
                  {myEdges.map((i) => (
                    <use key={i} href={'#sd-e-' + i} className="sd-lift-edge" />
                  ))}
                </g>
              </g>
            ) : null}
          </svg>
          <figcaption id="sd-cap" className="sd-cap" aria-live="polite">
            {hotRow ? (
              <>
                <strong>{hotRow.name}</strong>
                <span className={metric === 'late' && hotRow.v.late ? 'is-late' : undefined}>{valueText(hotRow, metric)}</span>
                {pinned ? (
                  <a className="sd-open" href={hotRow.href} data-vt-title-from={'#sd-name-' + hotRow.slug}>
                    {t('w2h.sd.open', {state: hotRow.name})}
                    <ArrowRight />
                  </a>
                ) : null}
              </>
            ) : (
              <span className="sd-hint">{t('w2h.sd.hint')}</span>
            )}
          </figcaption>
          <div className="sd-legend" aria-hidden="true">
            <span>{t(LABEL_KEY[metric])}</span>
            <span className="sd-ramp">
              <span>0</span>
              {[1, 2, 3, 4].map((k) => (
                <i key={k} style={{background: `color-mix(in oklab, var(--map-land), var(--sd-tone) ${lvl(k)})`}} />
              ))}
              <span>{num(max[metric])}</span>
            </span>
          </div>
        </figure>
      </div>
      <div className="sd-listcol">
        <div className="hb-tools sd-tools">
          <div className="hb-chips" role="group" aria-label={t('w2h.sd.by')}>
            {METRICS.filter((m) => max[m] > 0).map((m) => (
              <button key={m} type="button" className="hb-chip" aria-pressed={metric === m} onClick={() => pick(m)} data-metric={m}>
                {t(LABEL_KEY[m])}
              </button>
            ))}
          </div>
          <input className="hb-input" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('w2h.sd.search_ph')} aria-label={t('w2h.sd.search_label')} data-slot="state-search" />
        </div>
        <p className="hb-count" role="status" data-slot="state-count">
          {t('w2h.sd.count', {n: shown.some.length + shown.none.length, by: t(LABEL_KEY[metric]).toLowerCase()})}
        </p>
        {shown.some.length + shown.none.length === 0 ? (
          <div className="hb-empty" data-slot="state-empty">
            <strong>{unreadable ? t('i18n.search_latin') : t('w2h.sd.none_match', {q: q.trim()})}</strong>
            <button type="button" className="hb-clear" onClick={() => setQ('')}>
              {t('frame.list.clear')}
            </button>
          </div>
        ) : null}
        <ol className="sd-list" ref={listRef}>
          {shown.some.map((r) => (
            row(r)
          ))}
        </ol>
        {shown.none.length ? (
          <details className="sd-none" open={!shown.some.length || undefined}>
            <summary>{t('w2h.sd.none_more', {n: shown.none.length, by: t(LABEL_KEY[metric]).toLowerCase()})}</summary>
            <ol className="sd-list">
              {shown.none.map((r) => (
                row(r, true)
              ))}
            </ol>
          </details>
        ) : null}
      </div>
    </div>
  );
}
