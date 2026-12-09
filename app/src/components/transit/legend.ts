// Map keys for the metro, rail and fast-train pages: swatches that mirror how ./fx.ts draws each stretch (DESIGN.md:
// legends are swatches, not sentences). Built on the server from the page's own TransitData.
import type {T} from '@/i18n';
import type {LegendItem} from '../project/overlay-map';
import type {TransitData} from '@/lib/transit';

export function transitLegend(d: TransitData, t: T): LegendItem[] {
  const out: LegendItem[] = [];
  const has = (k: string) => d.lines.some((l) => l.k === k);
  const one = new Set(d.lines.map((l) => l.c)).size === 1 ? d.lines[0]?.c : null;
  const col = (c: string | null | undefined) => (!c ? 'var(--ink-2)' : c.startsWith('--') ? `var(${c})` : c);
  const colour = d.fam === 'fast' ? 'var(--fast)' : col(one);
  if (d.fam === 'rail' && !d.fill) {
    // a state's rail projects: the national map's rail key (dashed = an approximate line, as most are)
    if (d.lines.some((l) => l.c === '--rail')) out.push({kind: 'dash', label: t('metro.status.under_construction'), colour: 'var(--rail)'});
    if (d.lines.some((l) => l.c === '--late')) out.push({kind: 'dash', label: t('w2t.legend.late'), colour: 'var(--late)'});
    if (d.lines.some((l) => l.k === 'done')) out.push({kind: 'dash', label: t('rail.status_short.commissioned'), colour: 'var(--done)'});
    if (d.lines.some((l) => l.c === '--notstarted-2')) out.push({kind: 'dot', label: t('w2t.legend.planned'), colour: 'var(--notstarted-2)'});
    if (d.lines.some((l) => l.f === 'fast')) out.push({kind: 'exact', label: t('w2t.legend.fast'), colour: 'var(--fast)'});
    return out;
  }
  if (d.fam === 'rail' || (d.fam === 'fast' && d.fill)) {
    const f = d.fill;
    const line = d.lines[0];
    if (f && f.frac > 0) out.push({kind: 'exact', label: t('w2t.legend.open_reported'), colour: d.fam === 'fast' ? colour : 'var(--open)'});
    if (line && (!f || f.frac < 1)) {
      const label = line.k === 'late' || line.c === '--late' ? t('w2t.legend.late') : line.k === 'plan' ? t('w2t.legend.planned') : line.k === 'unk' ? t('metro.status.not_confirmed') : t('metro.status.under_construction');
      out.push({kind: line.k === 'unk' ? 'dot' : 'dash', label, colour: col(line.c)});
    }
    if (line?.k === 'approx') out.push({kind: 'approx', label: t('map.legend_approx'), colour: col(line.c)});
    return out;
  }
  const pts = d.points?.features ?? [];
  // a line mapped station by station: solid wherever a drawing or OpenStreetMap gives the route, dashed only where we
  // estimated it; its stations are roundels (./fx.ts)
  const mapped = pts.some((f) => f.properties?.m === 1);
  if (has('drawn')) out.push({kind: 'exact', label: t('w2t.legend.drawn'), colour});
  if (has('track')) out.push({kind: 'exact', label: t('w2t.legend.track'), colour});
  if (has('works')) out.push({kind: mapped ? 'exact' : 'long', label: t('w2t.legend.works'), colour});
  if (has('est')) out.push({kind: 'dash', label: t('w2t.legend.est'), colour});
  if (has('open')) out.push({kind: 'exact', label: t('w2t.legend.open'), colour});
  if (has('build')) out.push({kind: 'dash', label: t('metro.status.under_construction'), colour});
  if (has('plan')) out.push({kind: 'dash', label: t('w2t.legend.planned'), colour});
  if (has('unk')) out.push({kind: 'dot', label: t('metro.status.not_confirmed'), colour});
  if (has('approx')) out.push({kind: 'approx', label: t('map.legend_approx'), colour});
  if (pts.some((f) => !f.properties?.mk)) out.push({kind: mapped ? 'roundel' : 'station', label: t('map.legend_station'), colour});
  // a line mapped station by station: stations placed by estimate; interchanges, ramps and depots are named on the
  // map itself (style v2: a short key)
  if (pts.some((f) => f.properties?.e === 1)) out.push({kind: mapped ? 'roundel-est' : 'station-est', label: t('w2t.legend.station_est'), colour});
  if (mapped) return out;
  if (pts.some((f) => Number(f.properties?.x ?? 0) === 1)) out.push({kind: 'interchange', label: t('w2t.legend.interchange'), colour});
  if (pts.some((f) => f.properties?.mk === 'ramp')) out.push({kind: 'ramp', label: t('w2t.legend.ramp')});
  if (pts.some((f) => f.properties?.mk === 'depot')) out.push({kind: 'depot', label: t('w2t.legend.depot')});
  return out;
}
