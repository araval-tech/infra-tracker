import {existsSync, readFileSync} from 'node:fs';
import {join} from 'node:path';
import type {Metadata} from 'next';
import {getSummary, getMeta, getChanges, getRoads, getOfficialUc} from '@/lib/data';
import {ChangeList} from '@/components/changes/change-list';
import {HomeView} from '@/components/home/home-view';
import {SiteTop, SiteFooter} from '@/components/chrome';
import Link from '@/components/link';
import {pageMeta, pageLd, fixedDesc} from '@/lib/seo';
import {JsonLd} from '@/components/json-ld';
import {ArrowRight} from '@/components/icons';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';
import {getHubs} from '@/lib/hub';
import {WithNames} from '@/components/lang/names';
import {namesIn} from '@/i18n/server';

const t = pageT;

export async function generateMetadata({params}: {params: Promise<{lang?: string}>}): Promise<Metadata> {
  pageLocale((await params).lang);
  return pageMeta({titles: [t('seo.home_title')], description: fixedDesc(t('seo.home_description')), path: '/'});
}

function silhouette(): {d: string; viewBox: string} | null {
  const p = join(process.cwd(), '.data', 'silhouette.json');
  return existsSync(p) ? JSON.parse(readFileSync(p, 'utf8')) : null;
}

export default async function Home({params}: {params: Promise<{lang?: string}>}) {
  pageLocale((await params).lang);
  const s = getSummary();
  const meta = getMeta();
  const ch = getChanges();
  const roads = getRoads();
  // a short strip: the five newest headline changes (the full list is one link away)
  const chHome = ch.home.map((k) => ch.rows.find((r) => r.key === k)).filter((r) => !!r).slice(0, 5);
  return (
    <main id="main">
      <JsonLd data={pageLd({path: '/', name: t('seo.home_title'), description: fixedDesc(t('seo.home_description'))})} />
      {/* the names its first screen shows, in the page's language (components/lang/names.tsx; the rest load with the
          search index on first use) */}
      <WithNames locale={t.locale} names={namesIn(t.locale, s.cue_examples, s.cue_states)}>
      <HomeView
        summary={{
          as_of: s.as_of,
          total: s.total,
          counts: s.counts,
          uc_total: s.uc_total,
          uc_late: s.uc_late,
          late_median_days: s.late_median_days,
          cue_examples: s.cue_examples,
          // "Most late in": counted from the same rows as the state tiles below (lib/hub.ts), so the two agree
          cue_states: {...s.cue_states, late: getHubs().filter((h) => h.late.length).sort((a, x) => x.late.length - a.late.length || a.name.localeCompare(x.name)).slice(0, 5).map((h) => ({state: h.name, n: h.late.length}))},
          sources: s.sources,
          data_mode: s.data_mode,
          geometry: s.geometry,
          agencies: s.agencies,
          older: s.older,
          older_years: s.older_years,
          late_caveat: s.late_caveat,
          excluded: s.excluded ?? null,
          with_status: s.with_status ?? null,
          other_work: s.other_work ?? null,
          official_uc: s.official_uc ?? null,
          metro: s.metro ? {building: s.metro.building, building_late: s.metro.building_late, drawn: s.metro.drawn, lines: s.metro.lines, caveat: s.metro.caveat, by_status: s.metro.by_status, not_drawn: s.metro.not_drawn, as_of: s.metro.as_of} : null,
          rail: s.rail ? {projects: s.rail.projects, late: s.rail.late, with_target: s.rail.with_target, drawn: (s.rail.geometry?.exact ?? 0) + (s.rail.geometry?.approximate ?? 0), by_status: s.rail.by_status, approx: s.rail.geometry?.approximate ?? 0, exact: s.rail.geometry?.exact ?? 0, none: s.rail.geometry?.none ?? 0, as_of: s.rail.as_of} : null,
          map: s.map ?? null,
        }}
        changes={
          chHome.length ? (
            <section className="home-changes" aria-labelledby="chg-h">
              <h2 id="chg-h">{t('changes.strip_title')}</h2>
              <ChangeList rows={chHome} t={t} clip={80} />
              <Link prefetch={false} className="go-link" href="/changes/">
                {t('changes.all')}
                <ArrowRight />
              </Link>
            </section>
          ) : null
        }
        stateRoads={roads.total ? {n: roads.total, drawn: roads.mapped} : null}
        states={getHubs().map((h) => ({name: h.name, slug: h.slug, built: h.built.length, late: h.late.length, official: getOfficialUc()?.by_state[h.name]?.n ?? null}))}
        silhouette={silhouette()}
        header={<SiteTop t={t} here={here('/')} />}
        footer={<SiteFooter t={t} asOf={s.as_of} fixture={meta.data_mode === 'fixture'} noRoute={s.geometry.none} />}
      />
      </WithNames>
    </main>
  );
}
