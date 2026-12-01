import {projectHref, corridorHref, metroHref, railHref} from '@/lib/paths';
/** The page of the project a tender is linked to (highway, corridor, metro line or rail project). */
export function projectLink(id: string) {
  if (id.startsWith('corridor-')) return corridorHref(id.replace(/^corridor-/, ''));
  if (id.startsWith('metro-') || id.startsWith('rrts-')) return metroHref(id);
  if (id.startsWith('rail-') || id.startsWith('hsr-') || id.startsWith('dfc-')) return railHref(id);
  return projectHref(id);
}
