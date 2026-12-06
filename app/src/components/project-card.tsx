import Link from '@/components/link';
import type {SearchProject} from '@/lib/model';
import {STATUS_KEYS} from '@/lib/status';
import type {T} from '@/i18n';
import {money, duration} from '@/i18n';
import {addDays} from '@/lib/format';
import {StatusChip, ProgressBar} from './ui';
import {projectHref, NO_PAGE} from '@/lib/paths';
import {ArrowRight} from './icons';

/** The status chip and the one fact that goes with it: "Late by 3 yr", "Opened 2 yr 11 mo late", "Not marked complete". */
export function CardStatus({p, t, asOf}: {p: SearchProject; t: T; asOf: string}) {
  const [, , si, lateDays, , , , , , , , , , lead, openDelay] = p;
  const s = STATUS_KEYS[si];
  const label = lead === 'opened' && s === 'open_pending' ? 'opened' : lead === 'completed' ? 'reported_completed' : lead === 'reawarded' ? 'reawarded' : null;
  const span = (days: number, round = false) => duration(t, addDays(asOf, -days), asOf, 'short', round);
  const extra =
    lead === 'opened' && openDelay !== null
      ? openDelay > 30
        ? <span className="late-by">{t('card.opened_late', {duration: span(openDelay, true)})}</span>
        : <span className="meta">{t('card.opened_on_time')}</span>
      : lead === 'work_done'
        ? <span className="meta">{t('card.not_marked_complete')}</span>
        : lead === 'l1' || lead === 'retendered'
          ? <span className="meta">{t('card.retendered')}</span>
          : lateDays
            ? <span className="late-by">{t('card.late_by', {duration: span(lateDays)})}</span>
            : null;
  return (
    <div className="pcard-top">
      <StatusChip s={s} t={t} short label={label ? t('status_short.' + label) : undefined} />
      {extra}
    </div>
  );
}

/** a work-done figure goes with work under way (or an ended contract); never with a project that is open or done,
 *  nor with one whose builder isn't at work yet */
/** A cancelled contract gets no progress bar (a live-looking bar beside "Cancelled" reads as work going on): the
 * figure is kept in words, "95.3% built before the contract was cancelled". A re-awarded one keeps its bar. */
export const cancelledNoBar = (s: string, lead?: string | null) => s === 'terminated' && lead !== 'reawarded';
export const showsProgress = (s: string, lead?: string | null) => lead !== 'opened' && lead !== 'completed' && (s === 'uc_late' || s === 'uc_on_time' || s === 'work_done' || s === 'terminated' || s === 'unknown' || lead === 'reawarded');

/** `go`: end with a visible "View project →" line (the card a map tap opens, where nothing else says it is a link). */
/** a search row's kind of work (contract 2.22): construction unless the row says m / s / o */
export const workOf = (p: SearchProject) => ({m: 'maintenance', s: 'safety', o: 'other'})[p[17] as 'm' | 's' | 'o'] ?? 'construction';

/** The other records on a stretch drawn under one line (stretch_groups.py, contract 2.22): under the lead's card, each
 *  with its kind, status and year, linked when it has a page; under another record's card, the line it is drawn as. */
export function StretchList({p, t, others, lead}: {p: SearchProject; t: T; others: SearchProject[]; lead?: SearchProject | null}) {
  if (lead) {
    return (
      <p className="pcard-stretch" data-slot="stretch-lead">
        {t('card.stretch_under')}{' '}
        {lead[8] ? (
          <Link prefetch={false} href={projectHref(lead[0])}>
            {lead[11] || lead[1]}
          </Link>
        ) : (
          lead[11] || lead[1]
        )}
      </p>
    );
  }
  if (!others.length) return null;
  return (
    <div className="pcard-stretch" data-slot="stretch-others" data-id={p[0]}>
      <p>{t('card.stretch_others', {n: others.length})}</p>
      <ul>
        {others.map((o) => {
          const text = [t('wc.' + workOf(o)), t('status.' + STATUS_KEYS[o[2]]), o[19] ? String(o[19]) : null].filter(Boolean).join(t('list.dot'));
          return <li key={o[0]}>{o[8] ? <Link prefetch={false} href={projectHref(o[0])}>{text}</Link> : text}</li>;
        })}
      </ul>
    </div>
  );
}

export function ProjectCard({p, t, asOf, hover, onHover, olderYears, go, others}: {p: SearchProject; t: T; asOf: string; hover?: boolean; onHover?: (id: string | null) => void; olderYears?: [number, number] | null; go?: boolean; /** other records on its stretch (a place's list groups them under this one) */ others?: number}) {
  const [id, name, si, , cost, pct, nh, state, page, , older, title, sub, lead] = p;
  const s = STATUS_KEYS[si];
  const body = (
    <>
      <CardStatus p={p} t={t} asOf={asOf} />
      {/* in another language the official name's translation when there is one (contract 2.36), else the short title */}
      <h3>{t.official(name) ? t.named(name) : title || name}</h3>
      {sub ? <p className="pcard-sub">{t.named(sub)}</p> : null}
      <div className="pcard-row">
        <span>
          {nh ? t('card.nh', {nh: nh.replace(/,/g, ', ')}) + t('list.dot') : ''}
          {state ? state.split(', ').map((x) => t.place(x)).join(t('list.comma')) : state}
        </span>
        <span className="cost">{money(t, cost, true)}</span>
      </div>
      {/* no progress on what is open or done: NHAI leaves 0% on many old completed records, and a figure there only
          contradicts the status (DESIGN.md, "Hide contradictions") */}
      {pct !== null && showsProgress(s, lead) ? (
        <div className="pcard-prog">
          {cancelledNoBar(s, lead) ? null : <ProgressBar pct={pct} s={s} label={t('a11y.progress', {pct: pct.toFixed(0)})} />}
          <span>{t(cancelledNoBar(s, lead) ? 'card.progress_cancelled' : 'card.progress', {pct: pct % 1 ? pct.toFixed(1) : pct.toFixed(0)})}</span>
        </div>
      ) : null}
      {older && olderYears ? <span className="note">{t('card.older', {from: olderYears[0], to: olderYears[1]})}</span> : null}
      {!page ? <span className="note">{t(NO_PAGE)}</span> : null}
      {others ? <span className="note" data-slot="stretch-count">{t('card.stretch_others', {n: others})}</span> : null}
      {go && page ? (
        <span className="pcard-go pcard-view">
          {t('card.view')}
          <ArrowRight />
        </span>
      ) : null}
    </>
  );
  const handlers = onHover ? {onMouseEnter: () => onHover(id), onMouseLeave: () => onHover(null), onFocus: () => onHover(id), onBlur: () => onHover(null)} : {};
  return page ? (
    <Link prefetch={false} className="pcard" href={projectHref(id)} data-hover={hover ? 'true' : undefined} {...handlers}>
      {body}
    </Link>
  ) : (
    <div className="pcard" data-hover={hover ? 'true' : undefined} {...handlers}>
      {body}
    </div>
  );
}
