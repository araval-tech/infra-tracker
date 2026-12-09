// Overlay and legend for metro pages (a line, or a city's lines): each line in its own colour, dashed while being
// built, faded when the route is approximate; stations as dots. Built on the server, passed to the client map.
import type {T} from '@/i18n';
import type {MetroLine} from '@/lib/model-extra';
import type {Overlay} from '../map/india-map';
import type {LegendItem} from '../project/overlay-map';

const stnNorm = (s: string) =>
  s
    .toLowerCase()
    .split('(')[0]
    .replace(/\b(metro|station|stn|dead end|depot|gam)\b/g, ' ')
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();
/** The line's end stations: the stations named like its termini, else (or as well) the two farthest apart. */
export function terminalNames(l: MetroLine): Set<string> {
  const st = l.stations_geo;
  const out = new Set<string>();
  if (st.length < 2) return out;
  for (const term of l.facts.termini ?? []) {
    const tn = stnNorm(term);
    if (tn.length < 3) continue;
    const hit = st.find(([, , n]) => {
      const sn = stnNorm(n);
      return sn === tn || (sn.length >= 4 && tn.length >= 4 && (tn.includes(sn) || sn.includes(tn)));
    });
    if (hit) out.add(hit[2]);
  }
  if (out.size < 2) {
    let best: [number, number] = [0, 1];
    let far = -1;
    for (let i = 0; i < st.length; i++)
      for (let j = i + 1; j < st.length; j++) {
        const d = (st[i][0] - st[j][0]) ** 2 + (st[i][1] - st[j][1]) ** 2;
        if (d > far) (far = d), (best = [i, j]);
      }
    out.add(st[best[0]][2]);
    out.add(st[best[1]][2]);
  }
  return out;
}

export function metroOverlay(lines: MetroLine[], t: T): Overlay {
  const features: GeoJSON.Feature[] = [];
  const points: GeoJSON.Feature[] = [];
  const seen = new Map<string, GeoJSON.Feature>();
  for (const l of lines) {
    if (l.route.status === 'corridor' && l.route.corridor) {
      // a drawn corridor: the agency's tender-drawing parts drawn plain, our estimate as an approximate line
      const tip = [l.short, t('metro.status.' + l.status.key)].join(t('list.dot'));
      const official = [...l.route.corridor.official, ...(l.route.corridor.track ?? [])];
      const estimate = [...l.route.corridor.estimate, ...(l.route.corridor.osm ?? [])];
      if (official.length) features.push({type: 'Feature', properties: {id: l.id, c: l.colour ?? '', a: 0, d: 1, tip}, geometry: {type: 'MultiLineString', coordinates: official}});
      if (estimate.length) features.push({type: 'Feature', properties: {id: l.id, c: l.colour ?? '', a: 1, d: 1, tip: [tip, t('map.approx_tip')].join(t('list.dot'))}, geometry: {type: 'MultiLineString', coordinates: estimate}});
    } else if (l.geometry && l.route.status !== 'none') {
      const d = l.status.key === 'partly_open' || l.status.key === 'fully_open' ? 0 : 1;
      features.push({type: 'Feature', properties: {id: l.id, c: l.colour ?? '', a: l.route.status === 'approximate' ? 1 : 0, d, tip: [l.short, t('metro.status.' + l.status.key), l.route.status === 'approximate' ? t('map.approx_tip') : null].filter(Boolean).join(t('list.dot'))}, geometry: l.geometry});
    }
    const ends = terminalNames(l);
    const mapped = l.route.status === 'corridor' ? l.route.corridor : null;
    if (mapped?.stations?.length) {
      // a line mapped station by station: its own stations in order (m: drawn as roundels; interchanges ringed,
      // estimated positions paler with a small ≈), then its ramps and depots
      const st = mapped.stations;
      // a station keeps its open state: the line's own station (OpenStreetMap's, with its status) within 250 m
      const isOpen = (x: number, y: number) => l.stations_geo.some(([sx, sy, , so]) => so === 1 && Math.hypot((sx - x) * 0.92, sy - y) < 0.0023);
      st.forEach((s, i) => {
        const end = i === 0 || i === st.length - 1;
        points.push({type: 'Feature', properties: {n: s.name, c: l.colour ?? '', o: isOpen(s.lon, s.lat) ? 1 : 0, ln: l.short, lc: l.colour ?? '', lid: l.id, t: end ? 1 : 0, x: s.x.length ? 1 : 0, xs: s.x.join('|'), e: s.conf === 'estimate' ? 1 : 0, m: 1}, geometry: {type: 'Point', coordinates: [s.lon, s.lat]}});
      });
      for (const m of mapped.marks ?? []) points.push({type: 'Feature', properties: {n: m.name, c: l.colour ?? '', o: 0, ln: l.short, lc: l.colour ?? '', lid: l.id, t: 0, mk: m.kind}, geometry: {type: 'Point', coordinates: [m.lon, m.lat]}});
      continue;
    }
    for (const [x, y, n, o] of l.stations_geo) {
      // one dot per station: an interchange lists every line it serves (hover / tap shows them)
      const k = n.toLowerCase() + '|' + x.toFixed(2) + '|' + y.toFixed(2);
      const at = seen.get(k);
      if (at) {
        const pr = at.properties as Record<string, string | number>;
        pr.ln += '|' + l.short;
        pr.lc += '|' + (l.colour ?? '');
        pr.lid += '|' + l.id;
        if (o) pr.o = 1;
        if (ends.has(n)) pr.t = 1;
        continue;
      }
      // t: an end station of one of its lines (labelled, with the interchanges, from the city view)
      // a corridor drawn from the agency's drawings (Ahmedabad Phase 3): its stations are roundels too (style v2)
      const f: GeoJSON.Feature = {type: 'Feature', properties: {n, c: l.colour ?? '', o, ln: l.short, lc: l.colour ?? '', lid: l.id, t: ends.has(n) ? 1 : 0, ...(l.route.status === 'corridor' ? {m: 1} : {})}, geometry: {type: 'Point', coordinates: [x, y]}};
      seen.set(k, f);
      points.push(f);
    }
  }
  return {colour: 'own', lines: {type: 'FeatureCollection', features}, points: {type: 'FeatureCollection', features: points}, attribution: t('map.osm_credit')};
}
export function metroLegend(lines: MetroLine[], t: T): LegendItem[] {
  const out: LegendItem[] = [];
  const colour = lines.length === 1 ? lines[0].colour ?? 'var(--metro-neutral)' : 'var(--ink-2)';
  if (lines.some((l) => l.geometry && l.route.status === 'osm' && (l.status.key === 'partly_open' || l.status.key === 'fully_open'))) out.push({kind: 'exact', label: t('metro.status.partly_open') + ' / ' + t('metro.status.fully_open').toLowerCase(), colour});
  if (lines.some((l) => l.geometry && l.route.status === 'osm' && !(l.status.key === 'partly_open' || l.status.key === 'fully_open'))) out.push({kind: 'dash', label: t('metro.status.under_construction'), colour});
  if (lines.some((l) => l.geometry && (l.route.status === 'approximate' || (l.route.status === 'corridor' && (l.route.corridor?.estimate.length || l.route.corridor?.osm?.length))))) out.push({kind: 'approx', label: t('map.legend_approx'), colour});
  if (lines.some((l) => l.stations_geo.length)) out.push({kind: 'station', label: t('map.legend_station'), colour});
  return out;
}

