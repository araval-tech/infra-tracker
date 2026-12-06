'use client';
// "Use my location": asks the browser for a position only when the button is tapped (never on load), finds the
// nearest town we hold (d/places.json, already shipped; the search index) and opens the same place view a search
// result opens. The coordinates never leave this function: no request carries them (the two files fetched are the
// same static files for everyone), nothing is written to storage or to the address bar, and they are not kept in
// component state.
import {useState} from 'react';
import type {SearchPlace} from '@/lib/model';
import {useT} from '../i18n-client';
import {loadSearch, ensureNear} from '../search/search-index';

// India with its islands, a little generous at the borders; a position outside it has nothing near it here
const INDIA = {w: 68.0, e: 97.6, s: 6.4, n: 37.3};
const MAX_KM = 120; // further than this from every town we hold: across a border or out at sea

export const kmBetween = (lon1: number, lat1: number, lon2: number, lat2: number) => {
  const R = 6371, rad = Math.PI / 180;
  const dLat = (lat2 - lat1) * rad, dLon = (lon2 - lon1) * rad;
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(a));
};
/** The nearest city or town to a point, with its distance in km; null when there is none. */
export function nearestPlace(places: SearchPlace[], lon: number, lat: number): {place: SearchPlace; km: number} | null {
  let best: SearchPlace | null = null, bestKm = Infinity;
  for (const p of places) {
    if (p.t !== 'city' || !p.c) continue;
    if (Math.abs(p.c[1] - lat) > 2 || Math.abs(p.c[0] - lon) > 2.5) continue;
    const km = kmBetween(lon, lat, p.c[0], p.c[1]);
    if (km < bestKm) (best = p), (bestKm = km);
  }
  return best ? {place: best, km: bestKm} : null;
}

type Msg = {kind: 'info' | 'error'; text: string} | null;

export function NearMe({onPlace}: {onPlace: (p: SearchPlace) => void}) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const fail = (key: string) => {
    setBusy(false);
    setMsg({kind: 'error', text: t('search.near.' + key)});
  };
  const locate = () => {
    if (busy) return;
    if (typeof navigator === 'undefined' || !navigator.geolocation) return fail('unsupported');
    setBusy(true);
    setMsg(null);
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const lon = pos.coords.longitude, lat = pos.coords.latitude;
        if (lon < INDIA.w || lon > INDIA.e || lat < INDIA.s || lat > INDIA.n) return fail('outside');
        try {
          const ix = await loadSearch(t.locale);
          const near = nearestPlace(ix.places, lon, lat);
          if (!near || near.km > MAX_KM) return fail(near ? 'outside' : 'unavailable');
          const place = await ensureNear(ix, near.place);
          setBusy(false);
          setMsg({kind: 'info', text: t('search.near.found', {place: place.n + (place.s ? ', ' + place.s : ''), km: Math.max(1, Math.round(near.km))})});
          onPlace(place);
        } catch {
          fail('unavailable');
        }
      },
      (err) => fail(err && err.code === 1 ? 'denied' : 'unavailable'),
      {enableHighAccuracy: false, timeout: 15000, maximumAge: 0},
    );
  };
  return (
    <div className="near-me">
      <button type="button" className="near-btn" onClick={locate} aria-busy={busy}>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <circle cx="12" cy="12" r="3" />
          <path d="M12 2v3m0 14v3M2 12h3m14 0h3" />
          <circle cx="12" cy="12" r="7" />
        </svg>
        {busy ? t('search.near.busy') : t('search.near.button')}
      </button>
      <p className="near-note">{t('search.near.privacy')}</p>
      <p className="near-msg" role="status" aria-live="polite" data-kind={msg?.kind}>
        {msg?.text ?? ''}
      </p>
    </div>
  );
}
