'use client';
// The map on a state's rail list (/rail/<state>/): the state's projects that have a line, drawn in from the same
// national files the home map loads (d/rail.json, d/fast.json; no file per state), framed on the state. Most rail lines
// are approximate (straight between the named stations): dashed and faded, as everywhere. Hovering a project in the
// list lights its line; tapping a line opens its card.
import {useEffect, useState} from 'react';
import {useT} from '../i18n-client';
import type {OverlayCard} from '../project/overlay-map';
import {loadFastLayer, loadRailLayer} from '../map/layers';
import {TransitMap, transitHover} from './transit-map';
import {transitLegend} from './legend';
import type {FxKind, FxLine, LL, TransitData} from '@/lib/transit';

type BBox = [number, number, number, number];
const partsOf = (g: GeoJSON.Geometry): LL[][] => (g.type === 'LineString' ? [g.coordinates as LL[]] : g.type === 'MultiLineString' ? (g.coordinates as LL[][]) : []);

export function RailStateMap({ids, bbox, name, cards}: {ids: string[]; bbox: BBox | null; name: string; cards: Record<string, OverlayCard>}) {
  const t = useT();
  const [data, setData] = useState<TransitData | null>(null);
  useEffect(() => {
    let live = true;
    const want = new Set(ids);
    Promise.all([loadRailLayer(), loadFastLayer().catch(() => null)])
      .then(([rail, fast]) => {
        if (!live) return;
        const lines: FxLine[] = [];
        for (const f of rail.features) {
          const p = f.properties as {id: string; n: string; s: number; late: number; a: number};
          if (!want.has(p.id)) continue;
          // the national map's rail encoding: works being built dashed in --rail (nearly all are approximate
          // station-to-station lines, so dashed is how they always look), late ones --late, commissioned works
          // receding (thin, faint, dashed), sanctioned / no status dotted grey
          const c = p.late ? '--late' : p.s <= 1 ? '--rail' : p.s === 3 ? '--done' : '--notstarted-2';
          const k: FxKind = p.s === 3 ? 'done' : p.late ? 'late' : p.s <= 1 ? 'build' : 'unk';
          lines.push({id: p.id, k, c, parts: partsOf(f.geometry), tip: cards[p.id]?.title ?? p.n, o: p.late ? 0 : p.s <= 1 ? 1 : 2});
        }
        for (const f of fast?.lines.features ?? []) {
          const p = f.properties as {id: string; n: string; a: number; f: number; p: number};
          if (!want.has(p.id) || lines.some((l) => l.id === p.id)) continue;
          lines.push({id: p.id, k: p.a ? 'approx' : p.p || p.f ? 'plan' : 'build', c: '--fast', parts: partsOf(f.geometry), tip: cards[p.id]?.title ?? p.n, o: 1, f: 'fast'});
        }
        setData({fam: 'rail', lines, points: null});
      })
      .catch(() => live && setData({fam: 'rail', lines: [], points: null}));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return <TransitMap data={data} bbox={bbox} name={name} legend={data ? transitLegend(data, t) : []} cards={cards} />;
}

/** Lights the line of the project link under the pointer or the keyboard focus (lists drawn by other components). */
export function HoverZone({children}: {children: React.ReactNode}) {
  const idOf = (e: React.SyntheticEvent) => {
    const a = (e.target as HTMLElement).closest?.('a[href*="/r/"]');
    const m = a ? /\/r\/([^/?#]+)/.exec(a.getAttribute('href') ?? '') : null;
    return m ? decodeURIComponent(m[1]) : null;
  };
  return (
    <div onMouseOver={(e) => transitHover(idOf(e))} onMouseLeave={() => transitHover(null)} onFocus={(e) => transitHover(idOf(e))} onBlur={() => transitHover(null)}>
      {children}
    </div>
  );
}
