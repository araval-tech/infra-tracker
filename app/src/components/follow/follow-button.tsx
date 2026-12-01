'use client';
// Follow a project, corridor, metro line, rail project or place. Kept in this browser only (src/lib/follow.ts); with
// storage unavailable the button does not render. Opening a followed page marks its changes up to this page's data
// date as seen, so the home panel's "updates since your last visit" counts only what came after.
import {useEffect, useId, useState} from 'react';
import {useT} from '../i18n-client';
import {addFollow, FOLLOW_EVENT, markSeen, readFollows, removeFollow, type FollowKind} from '@/lib/follow';
import {track} from '@/lib/analytics';
import styles from './follow.module.css';

const Bell = ({on}: {on: boolean}) => (
  <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M6 16.5V11a6 6 0 1 1 12 0v5.5l1.5 2h-15Z" fill={on ? 'currentColor' : 'none'} />
    <path d="M10 20.5a2 2 0 0 0 4 0" />
  </svg>
);

export type FollowProps = {id: string; kind: FollowKind; title: string; href: string; asOf: string; states?: string[]; ids?: string[]};

export function FollowButton({id, kind, title, href, asOf, states, ids}: FollowProps) {
  const t = useT();
  const noteId = useId();
  const [state, setState] = useState<'unknown' | 'none' | 'off' | 'on'>('unknown');
  useEffect(() => {
    const sync = () => {
      const items = readFollows();
      setState(items === null ? 'none' : items.some((x) => x.id === id) ? 'on' : 'off');
    };
    sync();
    if (readFollows()?.some((x) => x.id === id)) markSeen(id, asOf);
    window.addEventListener(FOLLOW_EVENT, sync);
    window.addEventListener('storage', sync);
    return () => {
      window.removeEventListener(FOLLOW_EVENT, sync);
      window.removeEventListener('storage', sync);
    };
  }, [id, asOf]);
  if (state === 'unknown' || state === 'none') return null;
  const on = state === 'on';
  const toggle = () => {
    const ok = on ? removeFollow(id) : addFollow({id, kind, title, href, seen: asOf, ...(states?.length ? {states} : {}), ...(ids?.length ? {ids: ids.slice(0, 200)} : {})});
    if (!ok) setState('none');
    else track('follow', {action: on ? 'off' : 'on', kind});
  };
  return (
    <div className={styles.follow} data-follow={id}>
      <button type="button" className={`btn ${styles.button} ${on ? styles.on : ''}`} onClick={toggle} aria-describedby={noteId} title={on ? undefined : t('follow.note_off')}>
        <Bell on={on} />
        {on ? t('follow.button_on') : t('follow.button')}
      </button>
      <p id={noteId} className={styles.note} aria-live="polite" data-on={on || undefined}>
        {on ? t('follow.note_on') : t('follow.note_off')}
      </p>
    </div>
  );
}
