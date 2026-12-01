// "Where to go next" links shared by the record pages (build-time only): what else the site has for the same state.
import type {T} from '@/i18n';
import {getBrowse, getRoads, hasPage} from './data';
import {placeHref, stateRoadsHref, tendersHref} from './paths';

import {stepsWith, type Step, type StepData} from './next-steps-data';
export {stepsWith, type Step, type StepData};
const slug = (s: string) => s.toLowerCase().replace(/&/g, ' and ').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');

/** Lists for one state, each only when the page exists: highways, rail, state & city roads, live tenders, the map. */
type Skip = ('highways' | 'rail' | 'roads' | 'tenders' | 'map')[];
export function stateSteps(t: T, state: string | null | undefined, skip: Skip = []): Step[] {
  return stepsWith(t, stateStepData(state, skip));
}
export function stateStepData(state: string | null | undefined, skip: Skip = []): StepData[] {
  if (!state) return [];
  const b = getBrowse();
  const s = slug(state);
  const out: (StepData | null)[] = [
    !skip.includes('highways') && b.states.some((x) => x.slug === s) ? {href: `/highways/${s}/`, key: 'browse.state_h1', params: {state}} : null,
    !skip.includes('rail') && b.rail.states.some((x) => x.slug === s) ? {href: `/rail/${s}/`, key: 'browse.also_rail', params: {state}} : null,
    !skip.includes('roads') && getRoads().states.some((x) => x.slug === s) ? {href: stateRoadsHref(s), key: 'roads.state_h1', params: {state}} : null,
    !skip.includes('tenders') && hasPage('t', s) ? {href: tendersHref(s), key: 'browse.also_tenders', params: {state}} : null,
    !skip.includes('map') ? {href: placeHref('state', state), key: 'browse.next_map', params: {name: state}} : null,
  ];
  return out.filter((x): x is StepData => !!x);
}
