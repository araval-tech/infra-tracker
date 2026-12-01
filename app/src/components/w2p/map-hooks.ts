'use client';
// Small helpers for a page's own layers and camera on the shell's map (components/shell/map-shell.tsx). The shell
// owns the map; a page reaches the MapLibre instance through the map API (`raw`) once the map is ready, adds what it
// needs, and removes it again on the way out. Colours come from the theme tokens and follow a theme switch.
import {useEffect, useRef} from 'react';
import type * as ML from 'maplibre-gl';
import {useShell} from '../shell/map-shell';
import type {MapApi} from '../map/india-map';

export const cssVar = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || '#888';

/** Run `setup` with the map once it is ready (again if the map is recreated); its return value cleans up. */
export function useRawMap(setup: (map: ML.Map, api: MapApi) => void | (() => void), deps: unknown[]) {
  const shell = useShell();
  const fn = useRef(setup);
  fn.current = setup;
  useEffect(() => {
    if (!shell) return;
    let clean: void | (() => void);
    let cur: ML.Map | null = null;
    const off = shell.onApi((api) => {
      const map = api?.raw?.() ?? null;
      if (map === cur) return;
      if (clean) clean();
      clean = undefined;
      cur = map;
      if (map && api) clean = fn.current(map, api);
    });
    return () => {
      off();
      if (clean) {
        try {
          clean();
        } catch {}
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shell, ...deps]);
}

/** Re-run `paint` when the theme changes (the toggle's event, or the system's scheme). */
export function onThemeChange(paint: () => void): () => void {
  // a switch inside the theme's view transition (components/shell/bar.tsx) repaints at once, so the new picture has
  // the new colours; the system's own switch waits for the next frame
  const f = (e?: Event) => ((e as CustomEvent | undefined)?.detail?.sync ? paint() : requestAnimationFrame(paint));
  window.addEventListener('themechange', f);
  const mq = matchMedia('(prefers-color-scheme: dark)');
  mq.addEventListener('change', f);
  return () => {
    window.removeEventListener('themechange', f);
    mq.removeEventListener('change', f);
  };
}

type Pt = number[];
const km = (a: Pt, b: Pt) => {
  const kx = Math.cos((((a[1] + b[1]) / 2) * Math.PI) / 180) * 111.32;
  return Math.hypot((b[0] - a[0]) * kx, (b[1] - a[1]) * 110.57);
};
/** Lines cut at a share of their total length: [the first `frac` of it, the rest]. */
export function sliceLines(parts: Pt[][], frac: number): [Pt[][], Pt[][]] {
  const lens = parts.map((l) => l.slice(1).reduce((s, p, i) => s + km(l[i], p), 0));
  const total = lens.reduce((a, b) => a + b, 0);
  let want = total * Math.max(0, Math.min(1, frac));
  const done: Pt[][] = [], rest: Pt[][] = [];
  parts.forEach((l, k) => {
    if (want <= 0) return rest.push(l);
    if (want >= lens[k]) {
      want -= lens[k];
      return done.push(l);
    }
    const a: Pt[] = [l[0]];
    for (let i = 1; i < l.length; i++) {
      const d = km(l[i - 1], l[i]);
      if (want > d) {
        want -= d;
        a.push(l[i]);
        continue;
      }
      const f = d ? want / d : 0;
      const cut = [l[i - 1][0] + (l[i][0] - l[i - 1][0]) * f, l[i - 1][1] + (l[i][1] - l[i - 1][1]) * f];
      a.push(cut);
      done.push(a);
      rest.push([cut, ...l.slice(i)]);
      want = 0;
      return;
    }
    done.push(a);
  });
  return [done, rest];
}
export const multi = (parts: Pt[][]): GeoJSON.FeatureCollection => ({
  type: 'FeatureCollection',
  features: parts.filter((l) => l.length > 1).map((l) => ({type: 'Feature', properties: {}, geometry: {type: 'LineString', coordinates: l}})),
});
export const widthAt = (w: number) => ['interpolate', ['exponential', 1.6], ['zoom'], 3, w * 1.35, 6, w * 1.7, 10, w * 2.6, 13, w * 3.6] as unknown as ML.ExpressionSpecification;
