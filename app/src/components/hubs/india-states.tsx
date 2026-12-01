// The state directory's India map (server component; scripts/prepare-hubs.mjs makes the paths). Drawn in layers:
// the Survey of India land (the ONLY outer boundary and coast), each state's shape as a fill clipped to that land
// (never stroked, so no other source draws the coast or the border), then the internal state lines, then the SoI
// outline. Each state with a hub is a link (out of the tab order: the list beside the map is the keyboard's way in);
// its shade comes from the metric the reader picks (CSS: --lvl per metric, inline as --b --l --r --m --t, 0–4).
import type {HubsMap} from '@/lib/hubs-data';

export type Metric = 'built' | 'late' | 'rail' | 'metro' | 'tenders';
export const METRICS: Metric[] = ['built', 'late', 'rail', 'metro', 'tenders'];
const VAR: Record<Metric, string> = {built: '--b', late: '--l', rail: '--r', metro: '--m', tenders: '--t'};

export function IndiaStates({map, levels, href}: {map: HubsMap; levels: Record<string, Partial<Record<Metric, number>>>; href: (slug: string) => string | null}) {
  return (
    <>
      <defs>
        <path id="sd-land" d={map.land} />
        <clipPath id="sd-clip">
          <use href="#sd-land" />
        </clipPath>
        <filter id="sd-shadow" x="-30%" y="-30%" width="160%" height="170%" colorInterpolationFilters="sRGB">
          <feDropShadow dx="0" dy="10" stdDeviation="6" floodColor="#000" floodOpacity="0.42" />
        </filter>
      </defs>
      <use href="#sd-land" className="sd-landfill" />
      <g clipPath="url(#sd-clip)">
        {map.states.map((s) => {
          const lv = levels[s.slug];
          const style = Object.fromEntries(Object.entries(lv ?? {}).map(([k, v]) => [VAR[k as Metric], v])) as React.CSSProperties;
          const to = href(s.slug);
          const path = <path id={'sd-s-' + s.slug} className={'sd-st' + (to ? '' : ' is-none')} d={s.d} style={style} data-slug={to ? s.slug : undefined} />;
          return to ? (
            <a key={s.slug} href={to} tabIndex={-1} data-slug={s.slug} data-vt-title-from={'#sd-name-' + s.slug}>
              {path}
            </a>
          ) : (
            <g key={s.slug}>{path}</g>
          );
        })}
      </g>
      {map.edges.map((e, i) => (
        <path key={i} id={'sd-e-' + i} className="sd-edge" d={e.d} />
      ))}
      <use href="#sd-land" className="sd-outline" />
    </>
  );
}
