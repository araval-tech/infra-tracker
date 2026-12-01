'use client';
// In-page panels (docs/redesign/navigation.md): a tap on a route, or a search / near-me result, opens the item here,
// over the living map, with its real URL in the address bar. The panel is the page's head in short: kind, title,
// status, the one fact that goes with it, cost and work done, and the way to the full page (a plain link: a full
// load with a cross-document view transition; the title morphs into the page's h1).
//
// Evidence rule (DESIGN.md): the panel shows only what search, cards and share images may show: registry data and the
// status after the verified-event rules (d/search.json). It never fetches the raw per-project files, which carry
// unverified matches (and are served through Pages Functions from R2).
import {useEffect, useRef, useState} from 'react';
import type {SearchCorridor, SearchMetro, SearchProject, SearchRail} from '@/lib/model';
import {STATUS_KEYS} from '@/lib/status';
import {money, num} from '@/i18n';
import {useT} from '../i18n-client';
import {loadSearch, type Prepared} from '../search/search-index';
import {CardStatus, showsProgress, cancelledNoBar, StretchList, workOf} from '../project-card';
import {ProgressBar, MetroChip, RailChip} from '../ui';
import {ArrowRight, Close} from '../icons';
import {projectHref, corridorHref, metroHref, railHref} from '@/lib/paths';
import {loadLines} from '../map/lines';
import {loadMetroLayer, loadRailLayer} from '../map/layers';
import {loadShell} from '../map/timeline';
import Link from '../link';
import type {Picked} from '../map/india-map';

export type PanelTarget = {kind: 'project' | 'corridor' | 'metro' | 'rail'; id: string};
/** what the opener knows: whether the item has a page of its own (1), has none (0), or is not known yet (undefined:
 *  the panel shows at once and the address changes once the search index says) */
export type PanelView = {page?: 0 | 1} | null;
type BBox = [number, number, number, number];
type Cam = {fitTo: BBox | null; picked: Picked | null; focusIds: string[] | null};

export function panelHref(t: PanelTarget, view: PanelView | null): string | null {
  if (!view || view.page !== 1) return null;
  return t.kind === 'project' ? projectHref(t.id) : t.kind === 'corridor' ? corridorHref(t.id) : t.kind === 'metro' ? metroHref(t.id) : railHref(t.id);
}

function bboxOf(gs: GeoJSON.Geometry[]): BBox | null {
  let w = 180, s = 90, e = -180, n = -90, any = false;
  const add = (c: number[]) => {
    any = true;
    w = Math.min(w, c[0]);
    s = Math.min(s, c[1]);
    e = Math.max(e, c[0]);
    n = Math.max(n, c[1]);
  };
  for (const g of gs) {
    if (g.type === 'Point') add(g.coordinates);
    else if (g.type === 'LineString') g.coordinates.forEach(add);
    else if (g.type === 'MultiLineString') g.coordinates.forEach((l) => l.forEach(add));
  }
  return any ? [w, s, e, n] : null;
}
const mid = (b: BBox): [number, number] => [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];

/** where the camera goes and what lights up for a panel's item (data the map loads anyway) */
async function cameraFor(t: PanelTarget): Promise<Cam> {
  try {
    if (t.kind === 'project') {
      const lines = await loadLines();
      let f = lines.features.find((x) => x.properties.id === t.id);
      // a record on a stretch drawn as another record (stretch_groups.py, contract 2.22): that record's line
      if (!f) {
        const ix = await loadSearch().catch(() => null);
        const under = ix?.projects[ix.byId.get(t.id) ?? -1]?.[18];
        if (under) f = lines.features.find((x) => x.properties.id === under);
      }
      const b = f ? bboxOf([f.geometry]) : null;
      return {fitTo: b, picked: f && b ? {id: f.properties.id, kind: 'highway', at: mid(b)} : null, focusIds: null};
    }
    if (t.kind === 'corridor') {
      const [shell, lines] = await Promise.all([loadShell(), loadLines()]);
      const c = shell.cor[t.id];
      if (!c) return {fitTo: null, picked: null, focusIds: null};
      const ids = c[4].map((i) => lines.features[i]?.properties.id).filter(Boolean) as string[];
      const b = c[0] || c[2] ? ([c[0], c[1], c[2], c[3]] as BBox) : bboxOf(ids.map((id) => lines.features.find((f) => f.properties.id === id)!.geometry));
      return {fitTo: b, picked: null, focusIds: ids.length ? ids : null};
    }
    if (t.kind === 'metro') {
      const {lines} = await loadMetroLayer();
      const fs = lines.features.filter((x) => x.properties?.id === t.id);
      const b = bboxOf(fs.map((f) => f.geometry));
      return {fitTo: b, picked: b ? {id: t.id, kind: 'metro', at: mid(b)} : null, focusIds: null};
    }
    const fc = await loadRailLayer();
    const fs = fc.features.filter((x) => x.properties?.id === t.id);
    const b = bboxOf(fs.map((f) => f.geometry));
    return {fitTo: b, picked: b ? {id: t.id, kind: 'rail', at: mid(b)} : null, focusIds: null};
  } catch {
    return {fitTo: null, picked: null, focusIds: null};
  }
}

export function PanelHost({target, view, onClose, onCamera, reduced}: {target: PanelTarget | null; view: PanelView | null; onClose: () => void; onCamera: (c: Cam | null) => void; reduced: boolean}) {
  const t = useT();
  const [ix, setIx] = useState<Prepared | null>(null);
  const [shown, setShown] = useState<PanelTarget | null>(target);
  const [drawn, setDrawn] = useState<boolean | null>(null);
  const head = useRef<HTMLHeadingElement>(null);
  const key = target ? target.kind + ':' + target.id : '';

  // the panel stays on screen while it slides out
  useEffect(() => {
    if (target) setShown(target);
    else if (shown) {
      const id = setTimeout(() => setShown(null), reduced ? 0 : 260);
      return () => clearTimeout(id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  useEffect(() => {
    if (!target) {
      onCamera(null);
      return;
    }
    let live = true;
    loadSearch().then((x) => live && setIx(x)).catch(() => {});
    setDrawn(null);
    cameraFor(target).then((c) => {
      if (!live) return;
      setDrawn(!!c.fitTo);
      onCamera(c);
    });
    requestAnimationFrame(() => head.current?.focus({preventScroll: true}));
    // phones: the map sits above the text; bring it into view under the sheet
    if (matchMedia('(max-width: 1023px)').matches) document.querySelector('.map-slot')?.scrollIntoView({behavior: reduced ? 'auto' : 'smooth', block: 'start'});
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  useEffect(() => {
    if (!target) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !(e.target as HTMLElement | null)?.closest('input, textarea, select')) onClose();
    };
    addEventListener('keydown', onKey);
    return () => removeEventListener('keydown', onKey);
  }, [target, onClose]);

  const item = shown;
  if (!item) return null;
  const href = panelHref(item, view);
  const asOf = ix?.as_of ?? '';
  let kind = '';
  let title = '';
  let body: React.ReactNode = null;
  if (item.kind === 'project') {
    const p: SearchProject | undefined = ix ? ix.projects[ix.byId.get(item.id) ?? -1] : undefined;
    kind = t('search.type.project');
    if (p) {
      const [, name, si, , cost, pct, nh, state, , , , ttl, sub, lead] = p;
      const s = STATUS_KEYS[si];
      title = ttl || name;
      body = (
        <>
          {sub ? <p className="lm-sub">{sub}</p> : null}
          <CardStatus p={p} t={t} asOf={asOf} />
          <dl className="lm-facts">
            {nh ? (
              <div>
                <dt className="lm-tag">{t('panel.road')}</dt>
                <dd>
                  <span className="nh-badge">{t('card.nh', {nh: nh.replace(/,/g, ', ')})}</span>
                </dd>
              </div>
            ) : null}
            <div>
              <dt className="lm-tag">{t('panel.where')}</dt>
              <dd>{state}</dd>
            </div>
            <div>
              <dt className="lm-tag">{t('card.cost')}</dt>
              <dd className="lm-money">{money(t, cost, true)}</dd>
            </div>
          </dl>
          {pct !== null && showsProgress(s, lead) ? (
            <div className="pcard-prog lm-prog">
              {cancelledNoBar(s, lead) ? null : <ProgressBar pct={pct} s={s} label={t('a11y.progress', {pct: pct.toFixed(0)})} />}
              <span>{t(cancelledNoBar(s, lead) ? 'card.progress_cancelled' : 'card.progress', {pct: pct % 1 ? pct.toFixed(1) : pct.toFixed(0)})}</span>
            </div>
          ) : null}
          {/* not a construction contract (contract 2.22): never counted as being built or late */}
          {workOf(p) !== 'construction' ? (
            <p className="lm-line" data-slot="panel-work">
              {t('wc.' + workOf(p))}
            </p>
          ) : null}
          {/* records on one stretch, drawn under one line: the others under its lead, or the line it is drawn as */}
          {ix ? <StretchList p={p} t={t} others={ix.projects.filter((x) => x[18] === p[0])} lead={p[18] ? ix.projects[ix.byId.get(p[18]) ?? -1] ?? null : null} /> : null}
        </>
      );
    }
  } else if (item.kind === 'corridor') {
    const c: SearchCorridor | undefined = ix?.corridors?.find((x) => x[0] === item.id);
    kind = t('search.type.corridor');
    if (c) {
      title = c[1];
      body = (
        <>
          <p className="lm-sub">{c[4]}</p>
          <p className="lm-line">
            {t('panel.packages', {n: c[6], works: num(c[6])})}
            {c[7] ? (
              <>
                {t('list.dot')}
                <span className="late-by">{t('panel.late_packages', {n: c[7], late: num(c[7])})}</span>
              </>
            ) : null}
          </p>
        </>
      );
    }
  } else if (item.kind === 'metro') {
    const m: SearchMetro | undefined = ix?.metro?.find((x) => x[0] === item.id);
    kind = t('search.type.metro');
    if (m) {
      title = m[1];
      body = (
        <>
          <p className="lm-sub">{m[7] || m[2]}</p>
          <div className="pcard-top">
            <MetroChip status={m[3]} late={!!m[5]} t={t} />
          </div>
          {m[11] != null && m[12] ? <p className="lm-line">{t('panel.metro_open_km', {open: num(m[11], m[11] % 1 ? 1 : 0), length: num(m[12], m[12] % 1 ? 1 : 0)})}</p> : null}
        </>
      );
    }
  } else {
    const r: SearchRail | undefined = ix?.rail ? ix.rail[ix.railById.get(item.id) ?? -1] : undefined;
    kind = t('search.type.rail');
    if (r) {
      title = r[1];
      const st = r[3];
      body = (
        <>
          <p className="lm-sub">{[r[5], r[2]].filter(Boolean).join(t('list.dot'))}</p>
          <div className="pcard-top">
            <RailChip status={st} late={!!r[6]} t={t} />
          </div>
          {r[7] ? (
            <dl className="lm-facts">
              <div>
                <dt className="lm-tag">{t('card.cost')}</dt>
                <dd className="lm-money">{money(t, r[7] * 1e7, true)}</dd>
              </div>
            </dl>
          ) : null}
        </>
      );
    }
  }

  return (
    <aside className="lm-panel" data-open={target ? 'true' : 'false'} aria-labelledby="lm-panel-h" aria-label={title ? undefined : t('panel.label')}>
      <div className="lm-panel-in">
        <div className="lm-bar">
          <p className="lm-tag lm-kind">{kind}</p>
          <button type="button" className="icon-btn lm-close" onClick={onClose} aria-label={t('panel.close')} title={t('panel.close')}>
            <Close />
          </button>
        </div>
        <h2 id="lm-panel-h" ref={head} tabIndex={-1} data-vt-title="">
          {title || t('map.card_loading')}
        </h2>
        {body}
        {drawn === false ? <p className="note lm-note">{t('panel.no_route')}</p> : null}
        {href ? (
          <Link className="lm-open" href={href} data-vt-title-from="#lm-panel-h">
            {t('panel.open_page')}
            <ArrowRight />
          </Link>
        ) : null}
      </div>
    </aside>
  );
}
