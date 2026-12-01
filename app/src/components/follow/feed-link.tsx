// The RSS link and the row that holds Follow + RSS on a page. Server-renderable; the path comes from
// src/lib/feeds.ts (feedPath), which is null where the backend wrote no feed, and then nothing is shown.
import type {T} from '@/i18n';
import {asset} from '@/lib/paths';
import {FollowButton, type FollowProps} from './follow-button';
import styles from './follow.module.css';

const Rss = () => (
  <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" aria-hidden="true">
    <path d="M5 11a8 8 0 0 1 8 8" />
    <path d="M5 5a14 14 0 0 1 14 14" />
    <circle cx="6" cy="18" r="1.4" fill="currentColor" stroke="none" />
  </svg>
);

export function FeedLink({path, name, t}: {path: string | null; name: string; t: T}) {
  if (!path) return null;
  return (
    <a className={styles.rss} href={asset(path)} type="application/rss+xml" title={t('follow.rss_title', {name})} aria-label={t('follow.rss_title', {name})}>
      <Rss />
      {t('follow.rss')}
    </a>
  );
}

/** Follow (when this browser can store it) and the RSS link (when a feed exists), side by side. */
export function FollowRow({follow, feed, t}: {follow: FollowProps; feed?: string | null; t: T}) {
  return (
    <div className={styles.row}>
      <FollowButton {...follow} />
      <FeedLink path={feed ?? null} name={follow.title} t={t} />
    </div>
  );
}
