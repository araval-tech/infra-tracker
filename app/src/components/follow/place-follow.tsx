'use client';
// Follow for the place view ("near me"): a city, district or seat follows the records the view lists; a state also
// follows by state. The RSS link is the place's state feed, shown once a HEAD request finds it (the place view is
// client-side, so the build-time feed check in src/lib/feeds.ts cannot run here).
import {useEffect, useState} from 'react';
import type {T} from '@/i18n';
import {asset, placeHref} from '@/lib/paths';
import {FollowButton} from './follow-button';
import styles from './follow.module.css';

const slugOf = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
const known = new Map<string, boolean>();

const Rss = () => (
  <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" aria-hidden="true">
    <path d="M5 11a8 8 0 0 1 8 8" />
    <path d="M5 5a14 14 0 0 1 14 14" />
    <circle cx="6" cy="18" r="1.4" fill="currentColor" stroke="none" />
  </svg>
);

export function StateFeedLink({state, t}: {state: string; t: T}) {
  const path = `data/feeds/state/${slugOf(state)}.xml`;
  const [ok, setOk] = useState<boolean>(known.get(path) ?? false);
  useEffect(() => {
    if (known.has(path)) return setOk(known.get(path)!);
    let live = true;
    fetch(asset(path), {method: 'HEAD'})
      .then((r) => (known.set(path, r.ok), live && setOk(r.ok)))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [path]);
  if (!ok) return null;
  return (
    <a className={styles.rss} href={asset(path)} type="application/rss+xml" title={t('follow.rss_title', {name: state})}>
      <Rss />
      {t('follow.rss_state', {state})}
    </a>
  );
}

export function PlaceFollow({t, place, state, ids, asOf}: {t: T; place: {t: string; n: string}; state: string | null; ids: string[]; asOf: string}) {
  const states = place.t === 'state' && state ? [slugOf(state)] : [];
  return (
    <div className={styles.row}>
      <FollowButton id={`place-${place.t}-${slugOf(place.n)}`} kind="place" title={place.n} href={placeHref(place.t, place.n)} asOf={asOf} states={states} ids={ids} />
      {state ? <StateFeedLink state={state} t={t} /> : null}
      {state ? (
        <a className={styles.rss} href={asset(t.href('/changes/?state=' + slugOf(state)))} data-slot="place-changes">
          {t('changes.in_state', {state})}
        </a>
      ) : null}
    </div>
  );
}
