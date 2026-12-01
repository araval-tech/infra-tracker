// Small presentational pieces shared by server and client components (no hooks here).
import type {StatusKey} from '@/lib/status';
import type {SourceRef} from '@/lib/model';
import type {T} from '@/i18n';
import {date as fmtDate} from '@/i18n';
import {StatusIcon, External} from './icons';

export function StatusChip({s, t, big = false, short = false, label}: {s: StatusKey; t: T; big?: boolean; short?: boolean; label?: string}) {
  return (
    <span className={'chip' + (big ? ' big' : '')} data-s={s}>
      <StatusIcon s={s} />
      {label ?? t((short ? 'status_short.' : 'status.') + s)}
    </span>
  );
}

/** A registry source as a small marker (the label, date and "not a deep link" note live in its tooltip). */
export function SourceLink({src, t}: {src: SourceRef | undefined | null; t: T; compact?: boolean}) {
  if (!src) return null;
  const label = src.label.split(':')[0].replace(/ \(.*\)$/, '');
  const name = src.as_of ? t('src.mark_dated', {label, date: fmtDate(t, src.as_of)}) : t('src.mark', {label});
  if (!src.url)
    return (
      <span className="src-mark is-plain" title={name} role="note" aria-label={name}>
        <i aria-hidden="true" />
      </span>
    );
  return (
    <a className="src-mark" href={src.url} target="_blank" rel="noopener noreferrer" title={src.deep_link ? name : name + t('list.stop') + t('summary.join') + t('project.not_deep')} aria-label={t('list.note', {text: name, note: t('a11y.external')})}>
      <External />
    </a>
  );
}

export function ProgressBar({pct, s, label}: {pct: number; s: StatusKey; label: string}) {
  const cls = s === 'uc_late' ? 'late' : s === 'uc_on_time' ? 'ontime' : s === 'open_pending' ? 'open' : '';
  const v = Math.max(0, Math.min(100, pct));
  return (
    <div className={'bar ' + cls} role="img" aria-label={label}>
      <span style={{transform: `scaleX(${v / 100})`}} />
    </div>
  );
}

/** Metro status as a stone tablet, reusing the highway encodings: being built (late or not), open, approved, unknown. */
export function metroStatusKey(status: string, late: boolean): StatusKey {
  if (status === 'under_construction' || status === 'approved_not_started') return late ? 'uc_late' : status === 'under_construction' ? 'uc_on_time' : 'approved';
  if (status === 'partly_open') return late ? 'uc_late' : 'open_pending';
  if (status === 'fully_open') return 'completed';
  if (status === 'awaiting_approval') return 'approved';
  if (status === 'on_hold') return 'terminated';
  return 'unknown';
}
export function MetroChip({status, late, t, big = false}: {status: string; late: boolean; t: T; big?: boolean}) {
  const s = metroStatusKey(status, late);
  return (
    <span className={'chip' + (big ? ' big' : '')} data-s={s}>
      <StatusIcon s={s} />
      {t('metro.status.' + status)}
    </span>
  );
}
export function railStatusKey(status: string, late: boolean): StatusKey {
  if (status === 'under_construction') return late ? 'uc_late' : 'uc_on_time';
  if (status === 'partly_commissioned') return late ? 'uc_late' : 'open_pending';
  if (status === 'commissioned') return 'completed';
  if (status === 'sanctioned' || status === 'sanctioned_not_started') return 'approved';
  return 'unknown';
}
export function RailChip({status, late, t, big = false, short = false}: {status: string; late: boolean; t: T; big?: boolean; short?: boolean}) {
  const s = railStatusKey(status, late);
  return (
    <span className={'chip' + (big ? ' big' : '')} data-s={s}>
      <StatusIcon s={s} />
      {t((short ? 'rail.status_short.' : 'rail.status.') + status)}
    </span>
  );
}
