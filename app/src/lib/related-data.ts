// The pages around a highway project page (components/project/related.tsx draws them), worked out at build time from
// the build files. Words are left as keys + params so the page's `t` fills them: a project page can be rendered again
// in another language in the browser (src/views/project-body.tsx).
import {getBrowse, getCorridor, getTenders, hasPage, type BrowseRow} from './data';
import {corridorHref, projectHref, stateHref, slugOf, tendersHref} from './paths';
import type {ProjectView} from './model';

export type RelItem = {href: string; key?: string; params?: Record<string, string>; /** a name shown as it is */ label?: string; /** status_short.<s> */ status?: string; /** a package: its number ("Pkg 03" -> "3"; worded "Package 3" by the page's language) or its label as published,
 *  then its short description */ pkg?: {n: string | null; label: string | null; text: string | null}};
export type RelatedData = {up: RelItem[]; sisters: RelItem[]; corridorName: string | null; near: RelItem[]; nearTitle: {key: string; params: Record<string, string>} | null};

let byDistrict: Map<string, BrowseRow[]> | null = null;
let byNhState: Map<string, BrowseRow[]> | null = null;
function index() {
  if (byDistrict) return;
  byDistrict = new Map();
  byNhState = new Map();
  for (const r of getBrowse().rows) {
    if (r.np) continue; // no page of its own: never a related link
    if (r.d && r.st[0]) byDistrict.set(r.st[0] + '|' + r.d, [...(byDistrict.get(r.st[0] + '|' + r.d) ?? []), r]);
    for (const n of r.nh) for (const s of r.st) byNhState.set(n + '|' + s, [...(byNhState.get(n + '|' + s) ?? []), r]);
  }
}
const rank = (r: BrowseRow) => (r.s === 'uc_late' ? 0 : r.s === 'uc_on_time' ? 1 : r.o ? 3 : 2);
const MAX = 6;

export function relatedData(p: ProjectView): RelatedData | null {
  index();
  const b = getBrowse();
  const id = p.canonical ?? p.id;
  const me = b.rows.find((r) => r.id === id);
  const state = p.area?.state ?? p.states?.[0] ?? null;
  const sslug = state ? slugOf(state) : null;
  const district = p.area?.district ?? null;

  // up
  const up: RelItem[] = [];
  for (const c of [...(p.crumbs ?? [])].reverse()) if (c.page !== false) up.push({href: corridorHref(c.slug), key: 'related.corridor', params: {name: c.name}});
  for (const n of me?.nh ?? []) {
    const nh = b.nhs.find((x) => x.nh === n);
    if (nh) up.push({href: `/highways/${nh.slug}/`, key: 'related.nh', params: {nh: nh.label, n: String(nh.n)}});
  }
  if (state && sslug) {
    if (b.hubs?.some((h) => h.slug === sslug)) up.push({href: stateHref(sslug), key: 'related.state', params: {state}});
    if (b.states.some((s) => s.slug === sslug)) up.push({href: `/highways/${sslug}/`, key: 'browse.state_h1', params: {state}});
    if (hasPage('t', sslug)) {
      const d = district ? getTenders()?.states.find((s) => s.slug === sslug)?.districts.find((x) => x.name && x.name.toLowerCase() === district.toLowerCase() && x.live) : null;
      up.push(d ? {href: tendersHref(sslug, d.slug), key: 'related.tenders_district', params: {district: d.name!, n: String(d.live)}} : {href: tendersHref(sslug), key: 'browse.also_tenders', params: {state}});
    }
  }

  // sister packages: the nearest along the road, in the corridor the package sits in
  const sisters: RelItem[] = [];
  const last = p.crumbs?.length ? p.crumbs[p.crumbs.length - 1] : null;
  let corridorName: string | null = null;
  if (last && last.page !== false && hasPage('c', last.slug)) {
    const c = getCorridor(last.slug);
    const pk = c.groups.flatMap((g) => g.packages).filter((x) => x.page && x.role === 'works');
    const at = pk.findIndex((x) => x.id === id);
    if (at >= 0 && pk.length > 1) {
      corridorName = c.name;
      const from = Math.max(0, Math.min(at - MAX / 2, pk.length - MAX - 1));
      for (const x of pk.slice(from, from + MAX + 1)) {
        if (x.id === id) continue;
        // "Pkg 03" -> the package number, worded by the page's language (related.package_n)
        const n = x.label ? (/^Pkg\s*0*(.+)$/i.exec(x.label)?.[1] ?? null) : null;
        sisters.push({href: projectHref(x.id), pkg: {n, label: n ? null : x.label ?? null, text: x.sub ?? x.short ?? null}, label: x.name, status: x.status});
      }
    }
  }
  const taken = new Set([id, ...sisters.map((x) => x.href.split('/')[2])]);

  // neighbours: same district, else same NH in the same state
  let near: BrowseRow[] = district && state ? byDistrict!.get(state + '|' + district) ?? [] : [];
  let nearTitle: RelatedData['nearTitle'] = district ? {key: 'related.near_district', params: {district}} : null;
  if (near.filter((r) => !taken.has(r.id)).length < 2 && me?.nh[0] && state) {
    near = byNhState!.get(me.nh[0] + '|' + state) ?? [];
    const nh = b.nhs.find((x) => x.nh === me.nh[0]);
    nearTitle = {key: 'related.near_nh', params: {nh: nh?.label ?? 'NH ' + me.nh[0], state}};
  }
  const neighbours: RelItem[] = near
    .filter((r) => !taken.has(r.id))
    .sort((a, b2) => rank(a) - rank(b2) || a.t.localeCompare(b2.t))
    .slice(0, MAX)
    .map((r) => ({href: projectHref(r.id), label: r.t, status: r.s}));

  if (!up.length && !sisters.length && !neighbours.length) return null;
  return {up, sisters, corridorName, near: neighbours, nearTitle};
}
