// Map continuity across full page loads (docs/redesign/navigation.md). Every in-site link is a plain anchor, so each
// page has its own map; the camera is handed over in sessionStorage on `pagehide`, the next page's map starts AT that
// camera and then flies to its own intent, and a cross-document view transition morphs the map box between the two.

export type Camera = {center: [number, number]; zoom: number; bearing: number; pitch: number};
type Saved = Camera & {at: number; path: string; globe?: boolean};
const KEY = 'kch:camera';
/** a camera older than this is a new visit, not a continuation */
const FRESH_MS = 30 * 60 * 1000;

/** The address this document was loaded from (an in-page panel changes location, not the document). */
function docPath() {
  try {
    const nav = performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming | undefined;
    const u = new URL(nav?.name || location.href);
    return u.pathname + u.search;
  } catch {
    return location.pathname + location.search;
  }
}

export function saveCamera(cam: Camera, globe = false) {
  try {
    const v: Saved = {...cam, at: Date.now(), path: docPath(), globe};
    sessionStorage.setItem(KEY, JSON.stringify(v));
  } catch {}
}

/** The camera the previous page of this visit left, if any (not when this is a reload of the same page). */
export function previousCamera(): (Camera & {samePage: boolean; globe: boolean}) | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (!raw) return null;
    const v = JSON.parse(raw) as Saved;
    if (!v || !Array.isArray(v.center) || typeof v.zoom !== 'number' || Date.now() - v.at > FRESH_MS) return null;
    return {center: v.center, zoom: v.zoom, bearing: v.bearing || 0, pitch: v.pitch || 0, samePage: v.path === docPath(), globe: !!v.globe};
  } catch {
    return null;
  }
}

/** Whether the visit's opening shot has played (it plays once per tab). */
export function openingSeen(): boolean {
  try {
    return sessionStorage.getItem('kch:opening') === '1';
  } catch {
    return true;
  }
}
export function markOpeningSeen() {
  try {
    sessionStorage.setItem('kch:opening', '1');
  } catch {}
}
