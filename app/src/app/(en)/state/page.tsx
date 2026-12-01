import type {Metadata} from 'next';
import Link from '@/components/link';
import {withBase} from '@/components/link';
import {num, dots} from '@/i18n';
import {getBrowse, getMeta} from '@/lib/data';
import {getHubs, hubParts, type Hub} from '@/lib/hub';
import {getHubsMap} from '@/lib/hubs-data';
import {pageMeta, pageLd, describe} from '@/lib/seo';
import {stateHref} from '@/lib/paths';
import {PageFrame, PageHead, NextSteps} from '@/components/frame/frame';
import {IndiaStates, METRICS, type Metric} from '@/components/hubs/india-states';
import {StateDirectory, type DirRow} from '@/components/hubs/state-directory';
import '@/components/hubs/hubs.css';
import '@/components/hubs/states.css';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';

// Every state and union territory, each a link to its hub (/state/<slug>/), as one ranked list beside an India map
// (living map, wave 2): the reader picks what to rank and shade by (highways being built, late, rail, metro, live
// tenders); pointing at a state lifts it on the map. The list works without the map and without JavaScript.
const t = pageT;
const description = () => describe(t('hub.index_description', {n: num(getHubs().length)}));
export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({titles: [t('hub.index_title'), t('hub.index_h1')], description: description(), path: stateHref()});
}

const values = (h: Hub): Record<Metric, number> => ({built: h.built.length, late: h.late.length, rail: h.rail.length, metro: h.lines.length, tenders: h.tenders?.live ?? 0});
/** 0 = none; 1–4 by the square root of the share of the largest (a few big states would flatten a linear scale) */
const level = (v: number, max: number) => (v > 0 && max > 0 ? Math.min(4, Math.max(1, Math.ceil(4 * Math.sqrt(v / max)))) : 0);

export default async function StateIndex({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const hubs = getHubs();
  const meta = getMeta();
  const b = getBrowse();
  const map = getHubsMap();
  const vals = new Map(hubs.map((h) => [h.slug, values(h)]));
  const max = Object.fromEntries(METRICS.map((m) => [m, Math.max(0, ...hubs.map((h) => vals.get(h.slug)![m]))])) as Record<Metric, number>;
  const rows: DirRow[] = hubs.map((h) => ({slug: h.slug, name: t.place(h.name), en: h.name, href: withBase(t.href(stateHref(h.slug))), v: vals.get(h.slug)!, meta: dots(t, hubParts(h, t))}));
  const levels = Object.fromEntries(hubs.map((h) => [h.slug, Object.fromEntries(METRICS.map((m) => [m, level(vals.get(h.slug)![m], max[m])]))]));
  const has = new Set(hubs.map((h) => h.slug));
  const slugByName = new Map((map?.states ?? []).map((s) => [s.name, s.slug]));
  const edges = (map?.edges ?? []).map((e) => [slugByName.get(e.a) ?? e.a, slugByName.get(e.b) ?? e.b] as [string, string]);
  return (
    <PageFrame here={here(stateHref())} t={t} asOf={b.as_of || meta.as_of} fixture={meta.data_mode === 'fixture'} ld={pageLd({path: stateHref(), name: t('hub.index_h1'), description: description(), type: 'CollectionPage'})}>
      {/* wide screens: the head and the list in one column, the map beside them from the top (states.css) */}
      <div className="sd-page">
      <div className="sd-head">
        <PageHead t={t} crumbs={[]} here={t('hub.crumb')} title={t('hub.index_h1')} answer={[{text: t('hub.index_answer', {n: num(hubs.length)})}]} />
        <p className="f-summary">{t('hub.index_lede')}</p>
      </div>
      <section className="f-sec b-group sd-sec" aria-labelledby="s-states" data-slot="states">
        <h2 id="s-states" className="sr-only">
          {t('hub.col_state')}
        </h2>
        {map ? (
          <StateDirectory rows={rows} edges={edges} w={map.w} h={map.h} max={max} map={<IndiaStates map={map} levels={levels} href={(s) => (has.has(s) ? withBase(t.href(stateHref(s))) : null)} />} />
        ) : (
          // no map files in this build: the plain list
          <ul className="b-list hub-index">
            {hubs.map((h) => (
              <li key={h.slug}>
                <Link className="b-row" href={stateHref(h.slug)}>
                  <span className="b-name">{t.place(h.name)}</span>
                  <span className="b-meta">{dots(t, hubParts(h, t))}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
      </div>
      <NextSteps t={t} items={[{href: '/highways/', label: t('browse.footer_link')}, {href: '/', label: t('roads.next_map')}]} />
    </PageFrame>
  );
}
