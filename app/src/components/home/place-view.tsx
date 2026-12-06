'use client';
// The place view ("near me"): one answer per place, every type. A searched place is one result even when it is a
// city, a district and an MP seat; a small switch picks the area (the city's surroundings by default). The list groups
// highways, expressways, rail works, metro lines and fast trains, each ordered being built (late first), being built
// on time, opened in the last two years, done; then live tenders and recent contract awards. Records with no
// published status are folded into one line at the end. Everything comes from the search index (d/search.json), the
// map's own line layers and d/near.json; nothing is generated per place.
import {useEffect, useMemo, useState} from 'react';
import Link from '@/components/link';
import type {SearchPlace, SearchProject, SearchRail, SearchMetro, NearAwards} from '@/lib/model';
import type {Src} from '@/lib/model-extra';
import {STATUS_KEYS, type StatusKey} from '@/lib/status';
import type {T} from '@/i18n';
import {date, money, num, duration, dots} from '@/i18n';
import {rich} from '../rich';
import {addDays} from '@/lib/format';
import {projectHref, railHref, metroHref, metroCityHref} from '@/lib/paths';
import {ProjectCard} from '../project-card';
import {RailChip, MetroChip} from '../ui';
import {SrcLinks} from '../evidence';
import {ArrowRight, Chevron} from '../icons';
import {TendersNear} from '../tenders/tenders-near';
import {loadTenderDir, findArea, type TenderDir} from '../tenders/tender-list';
import {loadNear, type Area, type Prepared} from '../search/search-index';
import {PlaceFollow} from '../follow/place-follow';

export type Group = 'hw' | 'xw' | 'rail' | 'metro' | 'fast';
export const GROUPS: Group[] = ['hw', 'xw', 'rail', 'metro', 'fast'];
/** ordering buckets: being built (late, then on time), work done, opened lately, open with work left, not started,
 *  stopped, done; `none` = no published status (folded, never counted) */
type Bucket = 'late' | 'ontime' | 'work_done' | 'opened' | 'open_left' | 'not_started' | 'stopped' | 'done' | 'none';
const RANK: Record<Bucket, number> = {late: 0, ontime: 1, work_done: 2, opened: 3, open_left: 4, not_started: 5, stopped: 6, done: 7, none: 8};
export type Item = {g: Group; id: string; bucket: Bucket; late: number; cost: number; name: string; hw?: SearchProject; rail?: SearchRail; metro?: SearchMetro; /** other records on its stretch, listed under this one (2.22) */ others?: number};

/** the first of the month two years before the data date: "opened since Nov-2024" */
export const recentCutoff = (asOf: string) => addDays(asOf, -730).slice(0, 8) + '01';

function hwBucket(p: SearchProject, cutoff: string): Bucket {
  const s = STATUS_KEYS[p[2]];
  if (s === 'unknown') return 'none';
  // a maintenance, safety or other contract is never "being built" (lib/status.ts isBuilding): the road it works on
  // is open, so it counts with the open ones
  if ((s === 'uc_late' || s === 'uc_on_time') && p[17]) return 'open_left';
  if (s === 'uc_late') return 'late';
  if (s === 'uc_on_time') return 'ontime';
  if (s === 'work_done') return 'work_done';
  if (p[13] === 'opened' && p[16] && p[16] >= cutoff) return 'opened';
  if (s === 'open_pending') return 'open_left';
  if (s === 'awarded' || s === 'approved') return 'not_started';
  if (s === 'terminated') return 'stopped';
  return 'done';
}
function railBucket(r: SearchRail): Bucket {
  const s = r[3];
  if (s === 'under_construction' || s === 'partly_commissioned') return (r[6] ?? 0) > 0 ? 'late' : 'ontime';
  if (s === 'sanctioned' || s === 'sanctioned_not_started') return 'not_started';
  if (s === 'commissioned') return 'done';
  return 'none';
}
function metroBucket(m: SearchMetro, cutoff: string): Bucket {
  const s = m[3];
  if (s === 'under_construction' || s === 'partly_open') return m[5] ? 'late' : 'ontime';
  if (s === 'fully_open') return m[10] && m[10] >= cutoff ? 'opened' : 'done';
  if (s === 'approved_not_started' || s === 'awaiting_approval') return 'not_started';
  if (s === 'on_hold') return 'stopped';
  return 'none';
}

/** every record in the area, grouped and ordered */
export function placeItems(ix: Prepared, area: Area, asOf: string): Item[] {
  const cutoff = recentCutoff(asOf);
  const out: Item[] = [];
  // one item per stretch: a record drawn under another one of the same stretch (stretch_groups.py, 2.22) is listed
  // under it when that one is here too
  const here = new Set(area.hw.map((i) => ix.projects[i]?.[0]).filter(Boolean));
  const under = new Map<string, number>();
  for (const i of area.hw) {
    const p = ix.projects[i];
    if (p?.[18] && here.has(p[18])) under.set(p[18], (under.get(p[18]) ?? 0) + 1);
  }
  for (const i of area.hw) {
    const p = ix.projects[i];
    if (!p || (p[18] && here.has(p[18]))) continue;
    out.push({g: p[15] ? 'xw' : 'hw', id: p[0], bucket: hwBucket(p, cutoff), late: p[3] ?? 0, cost: p[4] ?? 0, name: p[11] || p[1], hw: p, others: under.get(p[0])});
  }
  for (const i of area.rail) {
    const r = ix.rail?.[i];
    if (r) out.push({g: 'rail', id: r[0], bucket: railBucket(r), late: r[6] ?? 0, cost: (r[7] ?? 0) * 1e7, name: r[1], rail: r});
  }
  for (const i of area.metro) {
    const m = ix.metro?.[i];
    if (m) out.push({g: 'metro', id: m[0], bucket: metroBucket(m, cutoff), late: m[9] ?? 0, cost: 0, name: m[1], metro: m});
  }
  for (const f of area.fast) {
    if (f.src === 'rail') {
      const r = ix.rail?.[f.i];
      if (r) out.push({g: 'fast', id: r[0], bucket: railBucket(r), late: r[6] ?? 0, cost: (r[7] ?? 0) * 1e7, name: r[1], rail: r});
    } else {
      const m = ix.metro?.[f.i];
      if (m) out.push({g: 'fast', id: m[0], bucket: metroBucket(m, cutoff), late: m[9] ?? 0, cost: 0, name: m[1], metro: m});
    }
  }
  out.sort((a, b) => RANK[a.bucket] - RANK[b.bucket] || (a.bucket === 'late' ? b.late - a.late : 0) || b.cost - a.cost || a.name.localeCompare(b.name));
  return out;
}

export type Tally = {built: number; late: number; opened: number; done: number; money: number; byGroup: Partial<Record<Group, Record<Bucket, number>>>};
/** counts from the records with a status (NHAI's, or a verified event's); money: NHAI's own figures for the
 *  highways being built, added up (rail and metro figures are on other bases, so they are never added in) */
export function tally(items: Item[]): Tally {
  const t: Tally = {built: 0, late: 0, opened: 0, done: 0, money: 0, byGroup: {}};
  for (const it of items) {
    if (it.bucket === 'none') continue;
    const g = (t.byGroup[it.g] ??= {late: 0, ontime: 0, work_done: 0, opened: 0, open_left: 0, not_started: 0, stopped: 0, done: 0, none: 0});
    g[it.bucket]++;
    if (it.bucket === 'late' || it.bucket === 'ontime') {
      t.built++;
      if (it.bucket === 'late') t.late++;
      if ((it.g === 'hw' || it.g === 'xw') && it.id.startsWith('nhai-') && it.hw?.[4]) t.money += it.hw[4];
    }
    if (it.bucket === 'opened') t.opened++;
    if (it.bucket === 'done') t.done++;
  }
  return t;
}

const kindLabel = (t: T, p: SearchPlace, group: SearchPlace[]) => {
  if (p.t === 'city') return t('place.area.city');
  if (p.t === 'district') return t('place.area.district', {name: p.n});
  const seats = group.filter((g) => g.t === 'pc');
  return seats.length > 1 ? t('place.area.seat_named', {name: p.n.replace(/\s*\((SC|ST)\)$/, '')}) : t('place.area.seat');
};
/** "Near Vadodara", "Vadodara district", "Vadodara MP seat" */
export const placeLead = (t: T, p: SearchPlace) =>
  p.t === 'city' ? t('place.h.near', {place: p.n}) : p.t === 'district' ? t('place.h.district', {place: p.n}) : p.t === 'pc' ? t('place.h.seat', {place: p.n.replace(/\s*\((SC|ST)\)$/, '')}) : t('place.h.in', {place: p.n});

/** The local headline, as h1 content: "Near Vadodara: 4 projects being built, 1 late · 2 opened since 25-Nov-2024 · ₹X crore of highway work being built" */
export function PlaceHeadline({t, place, tl, asOf}: {t: T; place: SearchPlace; tl: Tally | null; asOf: string}) {
  const lead = placeLead(t, place);
  if (!tl) return <>{lead}</>;
  const parts: React.ReactNode[] = [];
  if (tl.built)
    parts.push(
      <span key="b">
        {t('place.h.built', {n: tl.built})}
        {tl.late ? (
          <>
            {t('list.comma')}
            <span className="num-late">{t('place.h.late', {n: tl.late})}</span>
          </>
        ) : null}
      </span>,
    );
  else parts.push(<span key="b">{t('place.h.none_built')}</span>);
  if (tl.opened) parts.push(<span key="o">{t('place.h.opened', {n: tl.opened, since: date(t, recentCutoff(asOf), 'month')})}</span>);
  if (tl.money)
    parts.push(
      <span key="m" title={t('place.h.money_tip')}>
        {t('place.h.money', {amount: money(t, tl.money, true)})}
      </span>,
    );
  if (!tl.opened && tl.done) parts.push(<span key="d">{t('place.h.done', {n: tl.done})}</span>);
  return (
    <>
      {rich(t, 'place.h.line', {parts: parts.reduce<React.ReactNode[]>((a, x, i) => (i ? [...a, <span key={'s' + i} className="dot">{t('list.dot')}</span>, x] : [x]), [])}, {lead})}
    </>
  );
}

/** The area switch: the city's surroundings, the district, the MP seat(s). */
export function AreaSwitch({t, place, group, onPick}: {t: T; place: SearchPlace; group: SearchPlace[]; onPick: (p: SearchPlace) => void}) {
  if (group.length < 2) return null;
  return (
    <div className="area-switch" role="group" aria-label={t('place.area.label')}>
      {group.map((g) => (
        <button key={g.t + g.n} type="button" className="chip-btn" aria-pressed={g === place} onClick={() => g !== place && onPick(g)}>
          {kindLabel(t, g, group)}
        </button>
      ))}
    </div>
  );
}

/** one line saying what the area is */
export function areaNote(t: T, area: Area): string {
  const p = area.place;
  if (p.t === 'state') return t('place.note.state', {place: p.n});
  if (p.t === 'nh') return t('place.note.nh', {place: p.n});
  const hw =
    p.t === 'city'
      ? area.hqDistrict
        ? t('place.note.city_hq', {km: area.radius, place: p.n, district: area.hqDistrict})
        : t('place.note.city', {km: area.radius, place: p.n})
      : p.t === 'district'
        ? t('place.note.district', {place: p.n})
        : t('place.note.seat', {place: p.n});
  if (p.t === 'city') return hw;
  if (!area.centre) return hw + t('summary.join') + t('place.note.no_point');
  const city = area.group.find((g) => g.t === 'city');
  return hw + t('summary.join') + (city ? t('place.note.others_city', {km: area.radius, place: city.n}) : t('place.note.others_seat', {km: area.radius}));
}

type AwardRow = {key: string; date: string | null; who: string | null; what: React.ReactNode; title?: string; value: string | null; src: Src[]};

export function PlaceView({t, ix, area, items, asOf, keyPick, hoverId, onHover, olderYears}: {t: T; ix: Prepared; area: Area; items: Item[]; asOf: string; keyPick: number | null; hoverId: string | null; onHover: (id: string | null) => void; olderYears?: [number, number] | null}) {
  const tl = useMemo(() => tally(items), [items]);
  const [dir, setDir] = useState<TenderDir | null>(null);
  const [near, setNear] = useState<NearAwards | null>(null);
  useEffect(() => {
    loadTenderDir().then(setDir).catch(() => {});
    loadNear().then(setNear).catch(() => {});
  }, []);
  const shownItems = items.filter((it) => it.bucket !== 'none' && (keyPick === null || ((it.g === 'hw' || it.g === 'xw') && it.hw?.[2] === keyPick)));
  const folded = items.filter((it) => it.bucket === 'none');
  const cutoff = recentCutoff(asOf);
  const since = date(t, cutoff, 'month');

  // tenders: the district's (or the state's) count from the directory, so the line can say it before the list loads
  const tArea = dir ? findArea(dir, area.state, area.district) : null;
  const tN = tArea ? (tArea.district ? tArea.district[2] : tArea.state.sp ? null : tArea.state.c) : null;
  const tX = tArea ? (tArea.district ? tArea.district[3] : tArea.state.x) : 0;
  const tPlace = tArea ? (tArea.district ? t('place.tenders_in_district', {place: tArea.district[0]}) : tArea.state.n) : null;

  // contract awards: the metro corporations' pages for the metro cities here, and verified highway award events
  const awards: AwardRow[] = useMemo(() => {
    if (!near) return [];
    const rows: AwardRow[] = [];
    for (const c of near.metro)
      if (area.metroCities.includes(c.city))
        for (const [d, who, what, cr, gst, line, lineName, url, readOn] of c.rows)
          rows.push({
            key: 'm' + c.slug + d + who + what,
            date: d,
            who,
            what: (
              <>
                {what}
                {line ? (
                  <>
                    {t('list.dot')}
                    <Link prefetch={false} href={metroHref(line)}>
                      {lineName}
                    </Link>
                  </>
                ) : null}
              </>
            ),
            value: cr ? (gst === true || gst === false ? t('list.note', {text: money(t, Math.round(cr * 1e7), true), note: t(gst ? 'metro.award_gst_incl' : 'metro.award_gst_excl')}) : money(t, Math.round(cr * 1e7), true)) : null,
            src: url ? [{label: t('src.corp_tenders'), url, kind: 'corp_tenders', date: readOn}] : [],
          });
    for (const it of items) {
      if (it.bucket === 'none' || !it.hw) continue;
      for (const [d, who, cr, url, label, sd] of near.hw[it.id] ?? [])
        rows.push({
          key: 'h' + it.id + d,
          date: d,
          who,
          what: it.hw[8] ? (
            <Link prefetch={false} href={projectHref(it.id)}>
              {t.named(it.name)}
            </Link>
          ) : (
            t.named(it.name)
          ),
          value: cr ? money(t, Math.round(cr * 1e7), true) : null,
          src: url ? [{label: label ?? t('project.source'), url, date: sd}] : [],
        });
    }
    return rows.sort((a, b) => String(b.date ?? '').localeCompare(String(a.date ?? '')));
  }, [near, area, items, t]);
  const metroAw = near?.metro.filter((c) => area.metroCities.includes(c.city)) ?? [];
  const awardsN = metroAw.reduce((a, c) => a + c.n, 0) + awards.filter((a) => a.key.startsWith('h')).length;

  const groups = GROUPS.map((g) => ({g, list: shownItems.filter((it) => it.g === g)})).filter((x) => x.list.length);
  const line = (g: Group) => {
    const c = tl.byGroup[g];
    if (!c) return null;
    const parts: React.ReactNode[] = [];
    const built = c.late + c.ontime;
    // a metro line or rail work that is partly open is still being built: the line says both
    const partly = items.some((it) => it.g === g && (it.bucket === 'late' || it.bucket === 'ontime') && (it.metro?.[3] === 'partly_open' || it.rail?.[3] === 'partly_commissioned'));
    const builtText = t(partly ? 'place.line.built_partly' : 'place.line.built', {n: built});
    if (built) parts.push(<span key="b">{c.late ? rich(t, 'list.note', {note: <span className="late">{t('place.line.late', {n: c.late})}</span>}, {text: builtText}) : builtText}</span>);
    if (c.work_done) parts.push(<span key="w">{t('place.line.work_done', {n: c.work_done})}</span>);
    if (c.opened) parts.push(<span key="o">{t('place.line.opened', {n: c.opened, since})}</span>);
    if (c.open_left) parts.push(<span key="l">{t('place.line.open_left', {n: c.open_left})}</span>);
    if (c.not_started) parts.push(<span key="n">{t('place.line.not_started', {n: c.not_started})}</span>);
    if (c.stopped) parts.push(<span key="s">{t(g === 'metro' ? 'place.line.on_hold' : 'place.line.stopped', {n: c.stopped})}</span>);
    if (c.done) parts.push(<span key="d">{t('place.line.done', {n: c.done})}</span>);
    return parts.reduce<React.ReactNode[]>((a, x, i) => (i ? [...a, t('list.dot'), x] : [x]), []);
  };

  return (
    <>
      <PlaceFollow t={t} place={area.place} state={area.state} ids={items.filter((it) => it.bucket !== 'none').map((it) => it.id)} asOf={asOf} />
      <ul className="place-lines">
        {GROUPS.filter((g) => tl.byGroup[g]).map((g) => (
          <li key={g}>
            <a href={'#pl-' + g}>{t('place.group.' + g)}</a>: {line(g)}
          </li>
        ))}
        {tN ? (
          <li>
            <a href="#pl-tenders">{t('place.group.tenders')}</a>:{' '}
            {tX ? rich(t, 'list.note', {note: <span className="late">{t('place.line.tenders_moved', {n: tX})}</span>}, {text: t('place.line.tenders', {n: tN, place: tPlace ?? ''})}) : t('place.line.tenders', {n: tN, place: tPlace ?? ''})}
          </li>
        ) : null}
        {awards.length ? (
          <li>
            <a href="#pl-awards">{t('place.group.awards')}</a>: {t('place.line.awards', {n: awardsN})}
          </li>
        ) : null}
        {!groups.length && !folded.length ? <li>{t('place.nothing')}</li> : null}
      </ul>
      {groups.map(({g, list}) => (
        <PlaceGroup key={g} g={g} list={list} t={t} asOf={asOf} hoverId={hoverId} onHover={onHover} olderYears={olderYears} />
      ))}
      <div id="pl-tenders" className="place-sec">
        <TendersNear key={area.place.t + area.place.n} state={area.state} district={area.district} asOf={asOf} headingLevel={2} title="place.tenders_title" />
      </div>
      {awards.length ? (
        <section id="pl-awards" className="place-sec" aria-labelledby="pl-awards-h">
          <h2 id="pl-awards-h" className="near-h">
            {t('place.group.awards')}
          </h2>
          <AwardRows rows={awards} t={t} />
          {metroAw
            .filter((c) => c.page && c.n > c.rows.length)
            .map((c) => (
              <Link key={c.slug} prefetch={false} className="go-link" href={metroCityHref(c.slug)}>
                {t('place.awards_all', {n: num(c.n), city: c.city})}
                <ArrowRight />
              </Link>
            ))}
        </section>
      ) : null}
      {folded.length ? <Folded list={folded} t={t} asOf={asOf} olderYears={olderYears} /> : null}
    </>
  );
}

const STEP = 10;
function PlaceGroup({g, list, t, asOf, hoverId, onHover, olderYears}: {g: Group; list: Item[]; t: T; asOf: string; hoverId: string | null; onHover: (id: string | null) => void; olderYears?: [number, number] | null}) {
  const [shown, setShown] = useState(STEP);
  return (
    <section id={'pl-' + g} className="place-sec" aria-labelledby={'pl-h-' + g}>
      <h2 id={'pl-h-' + g} className="near-h">
        {t('place.group.' + g)}
      </h2>
      <ul className="cards">
        {list.slice(0, shown).map((it) => (
          <li key={it.id}>
            <ItemCard it={it} t={t} asOf={asOf} hover={hoverId === it.id} onHover={onHover} olderYears={olderYears} />
          </li>
        ))}
      </ul>
      {list.length > shown ? (
        <button type="button" className="more-btn" onClick={() => setShown((n) => n + STEP * 2)}>
          {t('search.more', {n: Math.min(STEP * 2, list.length - shown)})}
        </button>
      ) : null}
    </section>
  );
}

function ItemCard({it, t, asOf, hover, onHover, olderYears}: {it: Item; t: T; asOf: string; hover?: boolean; onHover?: (id: string | null) => void; olderYears?: [number, number] | null}) {
  if (it.hw) return <ProjectCard p={it.hw} t={t} asOf={asOf} hover={hover} onHover={onHover} olderYears={olderYears} others={it.others} />;
  if (it.rail) return <RailItemCard r={it.rail} t={t} asOf={asOf} />;
  if (it.metro) return <MetroItemCard m={it.metro} t={t} asOf={asOf} />;
  return null;
}

/** A rail work (or the bullet train) in a list: status, late by, name, kind and states, cost. */
export function RailItemCard({r, t, asOf}: {r: SearchRail; t: T; asOf: string}) {
  const late = (r[6] ?? 0) > 0;
  const body = (
    <>
      <div className="pcard-top">
        <RailChip status={r[3]} late={late} t={t} short />
        {late ? <span className="late-by">{t('card.late_by', {duration: duration(t, addDays(asOf, -(r[6] ?? 0)), asOf)})}</span> : null}
      </div>
      <h3>{t.named(r[1])}</h3>
      <div className="pcard-row">
        <span>{dots(t, [r[5], r[2]])}</span>
        {r[7] ? <span className="cost">{money(t, Math.round(r[7] * 1e7), true)}</span> : null}
      </div>
      {!r[4] ? <span className="note">{t('search.not_in_preview')}</span> : null}
    </>
  );
  return r[4] ? (
    <Link prefetch={false} className="pcard" href={railHref(r[0])}>
      {body}
    </Link>
  ) : (
    <div className="pcard">{body}</div>
  );
}

/** A metro or Namo Bharat line in a list: status, late by, name, system and how much runs. */
export function MetroItemCard({m, t, asOf}: {m: SearchMetro; t: T; asOf: string}) {
  const late = !!m[5] && (m[9] ?? 0) > 0;
  const km = m[11] && m[12] ? t('metro.open_km', {open: num(m[11], m[11] % 1 ? 1 : 0), total: num(m[12], m[12] % 1 ? 1 : 0)}) : null;
  const body = (
    <>
      <div className="pcard-top">
        <MetroChip status={m[3]} late={!!m[5]} t={t} />
        {late ? <span className="late-by">{t('card.late_by', {duration: duration(t, addDays(asOf, -(m[9] ?? 0)), asOf)})}</span> : null}
      </div>
      <h3>
        <i className="s-sw" style={{background: m[6] || 'var(--metro-neutral)'}} aria-hidden="true" />
        {t.named(m[1])}
      </h3>
      <div className="pcard-row">
        <span>{dots(t, [m[7], km])}</span>
      </div>
      {!m[4] ? <span className="note">{t('search.not_in_preview')}</span> : null}
    </>
  );
  return m[4] ? (
    <Link prefetch={false} className="pcard" href={metroHref(m[0])}>
      {body}
    </Link>
  ) : (
    <div className="pcard">{body}</div>
  );
}

function AwardRows({rows, t}: {rows: AwardRow[]; t: T}) {
  const head = rows.slice(0, 5);
  const rest = rows.slice(5);
  const li = (a: AwardRow) => (
    <li key={a.key}>
      <time dateTime={a.date ?? undefined}>{a.date ? date(t, a.date) : '—'}</time>
      <p>
        {a.who ? <span className="aw-who">{a.who} · </span> : null}
        {a.what}
        {a.value ? <span className="aw-val">{t('list.dot')}{a.value}</span> : null} <SrcLinks sources={a.src} t={t} />
      </p>
    </li>
  );
  return (
    <>
      <ul className="story-list aw-list">{head.map(li)}</ul>
      {rest.length ? (
        <details className="aw-more">
          <summary>{t('place.awards_more', {n: rest.length})}</summary>
          <ul className="story-list aw-list">{rest.map(li)}</ul>
        </details>
      ) : null}
    </>
  );
}

/** "3 more records with no published status": one line, opens to their cards */
export function Folded({list, t, asOf, olderYears, open: initial = false}: {list: Item[]; t: T; asOf: string; olderYears?: [number, number] | null; open?: boolean}) {
  const [open, setOpen] = useState(initial);
  return (
    <div className="folded">
      <button type="button" className="caveat-btn" aria-expanded={open} onClick={() => setOpen(!open)}>
        {t('fold.no_status', {n: list.length})}
        <Chevron />
      </button>
      {open ? (
        <ul className="cards">
          {list.map((it) => (
            <li key={it.id}>
              <ItemCard it={it} t={t} asOf={asOf} olderYears={olderYears} />
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export type {StatusKey};
