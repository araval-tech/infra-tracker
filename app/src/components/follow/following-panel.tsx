'use client';
// Home: "Following 3 · 2 updates since your last visit". Lists what changed on the followed pages (from
// data/changes/recent.json, loaded only when this browser follows something), with links, sources and "Unfollow".
// Nothing renders when nothing is followed or storage is unavailable.
import {useEffect, useMemo, useState} from 'react';
import {useT} from '../i18n-client';
import {date} from '@/i18n';
import {External} from '../icons';
import {asset} from '@/lib/paths';
import {changeHref, changeMsg, FOLLOW_EVENT, loadChanges, markSeen, matches, readFollows, removeFollow, type ChangeEntry, type ChangeFile, type FollowItem} from '@/lib/follow';
import styles from './follow.module.css';

const SHOW = 3;
const host = (u: string) => {
  try {
    return new URL(u).hostname.replace(/^www\./, '');
  } catch {
    return u;
  }
};
const byNewest = (a: ChangeEntry, b: ChangeEntry) => (b.date + b.seen).localeCompare(a.date + a.seen);

export function FollowingPanel() {
  const t = useT();
  const [items, setItems] = useState<FollowItem[] | null>(null);
  const [data, setData] = useState<ChangeFile | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const sync = () => setItems(readFollows());
    sync();
    window.addEventListener(FOLLOW_EVENT, sync);
    window.addEventListener('storage', sync);
    return () => {
      window.removeEventListener(FOLLOW_EVENT, sync);
      window.removeEventListener('storage', sync);
    };
  }, []);
  const oldest = items?.length ? items.reduce((m, x) => (x.seen < m ? x.seen : m), items[0].seen) : null;
  useEffect(() => {
    if (!oldest || data || failed) return;
    let live = true;
    loadChanges(oldest)
      .then((f) => live && setData(f))
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [oldest, data, failed]);

  const rows = useMemo(
    () =>
      (items ?? []).map((it) => {
        const all = data ? data.entries.filter((e) => matches(it, e)) : [];
        const fresh = new Set(all.filter((e) => e.seen > it.seen).map((e) => e.key));
        const list = [...all].sort((a, b) => Number(fresh.has(b.key)) - Number(fresh.has(a.key)) || byNewest(a, b));
        return {it, list, fresh};
      }),
    [items, data],
  );
  if (!items?.length) return null;
  const updates = new Set(rows.flatMap((r) => [...r.fresh])).size;
  const status = data ? (updates ? t('follow.updates', {n: updates}) : t('follow.no_updates')) : failed ? null : t('follow.checking');

  return (
    <section className={styles.panel} id="following" aria-labelledby="following-h" data-updates={data ? updates : undefined}>
      <div className={styles.head}>
        <h2 id="following-h" className={styles.title}>
          {t('follow.panel_title', {n: items.length})}
          {status ? (
            <span className={`${styles.count} ${updates ? styles.fresh : ''}`} aria-live="polite">
              {t('list.dot')}
              {status}
            </span>
          ) : null}
        </h2>
      </div>
      {failed ? <p className={styles.quiet}>{t('follow.load_failed')}</p> : null}
      <ul className={styles.items}>
        {rows.map(({it, list, fresh}) => (
          <li key={it.id} className={styles.item} data-follow-item={it.id}>
            <div className={styles.itemHead}>
              <a href={asset(t.href(it.href))}>{it.title}</a>
              {fresh.size ? <span className={styles.badge}>{t('follow.new_count', {n: fresh.size})}</span> : null}
              <button type="button" className={styles.unfollow} onClick={() => removeFollow(it.id)} aria-label={t('follow.unfollow_label', {name: it.title})}>
                {t('follow.unfollow')}
              </button>
            </div>
            {data && list.length ? (
              <ul className={styles.changes}>
                {list.slice(0, SHOW).map((e) => (
                  <li key={e.key} className={styles.change}>
                    <time dateTime={e.date}>{date(t, e.date)}</time>
                    <span>
                      {fresh.has(e.key) ? <span className={styles.newTag}>{t('follow.new')}</span> : null}
                      {e.id !== it.id ? (
                        <a className={styles.pkg} href={asset(t.href(changeHref(e.kind, e.id)))}>
                          {t.msg(e.name_i18n ?? e.name)}
                        </a>
                      ) : null}
                      {e.id !== it.id ? ': ' : null}
                      {t.msg(changeMsg(e))}{' '}
                      <a className="src-mark" href={e.url} target="_blank" rel="noopener noreferrer" title={t('src.mark', {label: host(e.url)})} aria-label={t('list.note', {text: t('src.mark', {label: host(e.url)}), note: t('a11y.external')})}>
                        <External />
                      </a>
                    </span>
                  </li>
                ))}
                {list.length > SHOW ? (
                  <li className={styles.more}>
                    <a href={asset(t.href(it.href))}>{t('follow.more', {n: list.length - SHOW})}</a>
                  </li>
                ) : null}
              </ul>
            ) : data ? (
              <p className={styles.quiet}>{t('follow.nothing_recent', {days: data.window_days})}</p>
            ) : null}
          </li>
        ))}
      </ul>
      <div className={styles.foot}>
        <p className={styles.quiet}>{t('follow.device_only')}</p>
        {data && updates ? (
          <button type="button" className={`btn ${styles.seenBtn}`} onClick={() => markSeen(null, data.today)}>
            {t('follow.mark_seen')}
          </button>
        ) : null}
      </div>
    </section>
  );
}
