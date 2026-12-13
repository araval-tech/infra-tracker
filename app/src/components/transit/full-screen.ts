'use client';
// Full screen for a page's map (transit-map.tsx). CSS does the work (transit.css, html[data-map-full]): the map's box
// fills the window and the sheet, the bars, the consent banner and any panel are hidden (visibility: out of view, out
// of the tab order, out of what a screen reader reads). Not the Fullscreen API: iOS Safari has none for an element, and
// on Android the Back gesture would leave the browser's full screen without closing ours.
//
// The state is in the URL (?map=full): a reload or a shared link opens the map full screen. Entering pushes a history
// entry, so the Back gesture closes it; the page's own Close button and Esc go back the same way (or, when the page
// was opened full screen, take the parameter off in place).
import {useCallback, useEffect, useState} from 'react';

const PARAM = 'map';
const inUrl = () => typeof location !== 'undefined' && new URLSearchParams(location.search).get(PARAM) === 'full';
function urlWith(on: boolean) {
  const u = new URL(location.href);
  if (on) u.searchParams.set(PARAM, 'full');
  else u.searchParams.delete(PARAM);
  return u.pathname + u.search + u.hash;
}

export function useMapFull() {
  const [full, setFull] = useState(false);
  // from the URL once, then with back / forward
  useEffect(() => {
    if (inUrl()) setFull(true);
    const onPop = () => setFull(inUrl());
    addEventListener('popstate', onPop);
    return () => removeEventListener('popstate', onPop);
  }, []);
  const open = useCallback(() => {
    if (!inUrl()) history.pushState({kchMapFull: true}, '', urlWith(true));
    setFull(true);
  }, []);
  const close = useCallback(() => {
    // the entry this page pushed: going back closes it (popstate above)
    if (history.state?.kchMapFull && inUrl()) {
      history.back();
      return;
    }
    if (inUrl()) history.replaceState(history.state, '', urlWith(false));
    setFull(false);
  }, []);
  useEffect(() => {
    const root = document.documentElement;
    if (!full) return;
    root.setAttribute('data-map-full', '');
    return () => root.removeAttribute('data-map-full');
  }, [full]);
  return {full, open, close};
}
