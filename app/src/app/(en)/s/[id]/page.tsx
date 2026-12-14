import type {Metadata} from 'next';
import {notFound} from 'next/navigation';
import {MULTI, type BeMsg} from '@/i18n';
import {getRoad, getRoads, getMeta, hasPage} from '@/lib/data';
import {pageMeta, pageLd, describe, sentence, facets, distinctName, inPageTitles, inPageNames, ogImage} from '@/lib/seo';
import {STATUS_KEYS} from '@/lib/status';
import {roadStatusKey, tenderDerived, type RoadCard} from '@/lib/roads';
import {roadHref, stateRoadsHref, tendersHref} from '@/lib/paths';
import Link from '@/components/link';
import {SrcLinks, Quote} from '@/components/evidence';
import {RoadMark} from '@/components/marks';
import {OverlayMap, type LegendItem} from '@/components/project/overlay-map';
import {Share} from '@/components/project/share';
import type {Overlay} from '@/components/map/india-map';
import {TellUs} from '@/components/tellus/tell-us';
import {WhereItStands} from '@/components/rail/where-it-stands';
import {PageFrame, PageHead, KeyFacts, Section, More, Fold, Actions, FrameMap, About, NextSteps, type AnswerPart, type KeyFact} from '@/components/frame/frame';
import {History, type HistoryItem} from '@/components/frame/history';
import {roadType, usd, roadDate, kmText} from '@/components/roads/labels';
import type {Src} from '@/lib/model-extra';
import {pageT, pageLocale} from '@/i18n/page';
import {here} from '@/lib/lang-links';

import RoadBody, {roadView, type RoadModel} from '@/views/road-body';
import {LongTail} from '@/generated/long-tail';
import {agencyOf, agencyHref} from '@/lib/firms';

const agencyLink = (key: string | null | undefined) => {
  const a = agencyOf(['state'], key);
  return a ? {href: agencyHref(a.slug), label: a.label} : null;
};

export const dynamicParams = false;
const t = pageT;
const slug = (s: string) => s.toLowerCase().replace(/&/g, ' and ').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');

export function generateStaticParams() {
  const rows = getRoads().rows;
  // `output: export` needs at least one path: an export without these layers builds one placeholder that is a 404
  return rows.length ? rows.map((r) => ({id: r.id})) : [{id: '_none'}];
}

function seo(id: string) {
  const v = roadView(getRoad(id), t);
  const name = distinctName('s', id, v.name);
  const what = facets(['status', v.costText ? 'cost' : null]);
  const titles = [`${name}: ${what}`, `${name}: ${t('seo.facet.status')}`, name];
  const description = describe(`${name}: ${sentence(v.statusWord)}`, [
    v.place ? sentence(t('roads.seo_what_where', {what: v.c.plain?.what?.text ? t.msg(v.c.plain.what as BeMsg) : v.type, where: v.place})) : null,
    v.costText ? sentence(v.costText) : null,
    t('seo.tail'),
  ]);
  return {...v, titles, description};
}

export async function generateMetadata({params}: {params: Promise<{id: string; lang?: string}>}): Promise<Metadata> {
  const {id, lang} = await params;
  pageLocale(lang);
  if (!getRoads().rows.some((r) => r.id === id)) return {title: t('notfound.title'), robots: {index: false}};
  const {titles, description} = seo(id);
  return pageMeta({titles, description, path: roadHref(id), image: 'og/state-roads.png', type: 'article'});
}

export default async function RoadPage({params}: {params: Promise<{id: string; lang?: string}>}) {
  const {id, lang} = await params;
  pageLocale(lang);
  const roads = getRoads();
  if (!roads.rows.some((r) => r.id === id)) notFound();
  const {c, r, name, description} = seo(id);
  const meta = getMeta();
  const sr = roads.states.find((s) => s.name === r.st) ?? null;
  const crumbs = [
    {name: t('nav.highways'), path: '/highways/'},
    {name: t('roads.title'), path: stateRoadsHref()},
    ...(sr ? [{name: sr.name ?? t('browse.rail_other'), path: stateRoadsHref(sr.slug)}] : []),
  ];
  const ids = new Set(roads.rows.map((x) => x.id));
  const m: RoadModel = {
    id,
    c,
    meta: {as_of: meta.as_of, data_mode: meta.data_mode},
    ld: pageLd({path: roadHref(id), name, description, crumbs, about: {name, description: c.plain?.what?.text ? t.msg(c.plain.what as BeMsg) : null, region: r.st}}),
    stateRow: sr ? {name: sr.name ?? null, slug: sr.slug} : null,
    pages: [c.parent?.id, ...(c.packages ?? []).map((p) => p.id)].filter((x): x is string => !!x && ids.has(x)),
    tState: r.st && hasPage('t', slug(r.st)) ? slug(r.st) : null,
    here: here(roadHref(id)),
    agency: agencyLink(r.ag),
    og: ogImage('og/state-roads.png'),
  };
  const body = <RoadBody m={m} t={t} />;
  return MULTI ? (
    <LongTail kind="s" model={{...m, ld: null}} names={inPageNames(m)} titles={inPageTitles(() => seo(id).titles)}>
      {body}
    </LongTail>
  ) : (
    body
  );
}
