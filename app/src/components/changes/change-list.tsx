// "What changed recently": one entry per change we recorded, newest first: the date of the change itself, then one
// line with the project (a link when it has a page), what changed in plain words, and the source it comes from. Server-rendered
// from .data/changes.json (the backend change feed's headline entries: official or verified sources only).
import Link from '@/components/link';
import type {T} from '@/i18n';
import {date} from '@/i18n';
import type {ChangeRow} from '@/lib/data';
import {External} from '../icons';

/** `clip`: cut each change's text to about this many characters (the home strip; the full line is on /changes/). */
export function ChangeList({rows, t, className = '', clip}: {rows: ChangeRow[]; t: T; className?: string; clip?: number}) {
  const cut = (s: string) => (clip && s.length > clip ? s.slice(0, clip - 1).replace(/[\s,:(-]+\S*$/, '').trimEnd() + '…' : s);
  return (
    <ol className={'chg-list ' + className}>
      {rows.map((r) => (
        <li key={r.key} data-type={r.type}>
          <time dateTime={r.date}>{date(t, r.date, r.date.length === 7 ? 'month' : 'day')}</time>
          <p className="chg-what">
            {r.href ? (
              <Link prefetch={false} className="chg-name" href={r.href}>
                {t.msg(r.name_msg ?? r.name)}
              </Link>
            ) : (
              <span className="chg-name">{t.msg(r.name_msg ?? r.name)}</span>
            )}
            <span className="chg-text">{cut(t.msg(r.msg))}</span>
            {/* the source at the end of the same line, not a line of its own */}
            <span className="chg-sep" aria-hidden="true">
              {t('list.dot')}
            </span>
            <a className="chg-src" href={r.url} target="_blank" rel="noopener noreferrer">
              <span className="sr-only">{t('changes.source_sr')} </span>
              {r.tier === 'reported' ? t('changes.reported_by', {outlet: r.host || t('changes.source')}) : r.host || t('changes.source')}
              <External />
            </a>
          </p>
        </li>
      ))}
    </ol>
  );
}
