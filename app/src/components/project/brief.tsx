// The project page, answer first: the status chip, a one-line verdict, the cost and the work done, each fact once with
// one small source marker; then the dates as one timeline (registry dates and verified events), then the details.
// Server-rendered. Nothing unverified reaches these parts (DESIGN.md, "Evidence" and "Brevity").
import Link from '@/components/link';
import type {ProjectView, TimelineItem, SourceRef, Lead} from '@/lib/model';
import type {Src, EventRow} from '@/lib/model-extra';
import type {T} from '@/i18n';
import {money, date, duration, num, dots} from '@/i18n';
import {rich} from '../rich';
import {StatusChip, ProgressBar} from '../ui';
import {SrcLinks} from '../evidence';
import {Term} from '../term';
import {placeHref, corridorHref} from '@/lib/paths';
import {showsProgress} from '../project-card';

import {titleOf} from '@/lib/titles';

export const refSrc = (r: SourceRef | undefined | null): Src[] => (r ? [{label: r.label.split(':')[0].replace(/ \(.*\)$/, ''), url: r.url, kind: r.kind, date: r.as_of, title: r.deep_link ? null : r.label}] : []);
// a date never breaks across lines at its hyphens (word joiners are invisible)
const nb = (s: string) => s.replace(/-/g, '\u2060-\u2060');
const crore = (t: T, cr: number | null) => (cr === null ? '' : money(t, Math.round(cr * 1e7), cr >= 100));
const OPEN_TYPES = new Set(['opened_trial', 'opened', 'inauguration']);
/** "Package III" from NHAI's "Pkg III"; another label as given */
const pkgLabel = (t: T, label: string) => {
  const m = /^Pkg\s*0*(.+)$/i.exec(label);
  return m ? t('related.package_n', {n: m[1]}) : label;
};
/** the re-tender line: who made the lowest bid and for how much, when published */
const l1Text = (t: T, name: string | null | undefined, cr: number | null) =>
  t(name ? (cr !== null ? 'verdict.l1_named' : 'verdict.l1_named_noamount') : cr !== null ? 'verdict.l1' : 'verdict.l1_noamount', {name: name ?? '', amount: crore(t, cr)});
const MILESTONES = new Set([...OPEN_TYPES, 'award', 'bid_l1', 'retender', 'termination', 'foundation_stone', 'sanction', 'completion', 'appointed_date', 'cost_revision']);

/** "Delhi–Vadodara Expressway · Package 31", the end places, and the official name in small type. */
export function ProjectTitle({p, t}: {p: ProjectView; t: T}) {
  return (
    <div className="proj-title">
      <h1>{titleOf(t, p.title ?? p.name, p.title_k)}</h1>
      {p.subtitle ? <p className="proj-sub">{p.subtitle}</p> : null}
      {p.official && p.official !== p.title ? (
        <p className="official">
          <span>{t('project.official_name')}</span> {p.official}
        </p>
      ) : null}
    </div>
  );
}

function chipLabel(p: ProjectView, t: T): string | undefined {
  const L = p.lead;
  if (L?.kind === 'opened' && L.flip) return t('status.opened');
  if (L?.kind === 'completed') return t('status.reported_completed');
  if (L?.kind === 'reawarded') return t('status.reawarded');
  if (L?.kind === 'work_done') return t('project.work_done_chip', {pct: num(L.pct, L.pct % 1 ? 1 : 0)});
  return undefined;
}

/** The one-line answer to "is it done, is it late". */
function Verdict({p, t}: {p: ProjectView; t: T}) {
  const L = p.lead;
  const reg = refSrc(p.sources[p.status_source ?? '']);
  const sched = p.dates.scheduled_completion?.date ?? null;
  const dueSrc = refSrc(p.sources[p.dates.scheduled_completion?.source ?? ''] ?? null);
  const due = sched ? (
    <span key="due">
      {t('verdict.due', {date: nb(date(t, sched))})} <SrcLinks sources={dueSrc} t={t} />
    </span>
  ) : null;
  const parts: React.ReactNode[] = [];
  if (L?.kind === 'opened') {
    if (due) parts.push(due);
    const steps: React.ReactNode[] = [];
    if (L.trial) steps.push(<span key="tr">{t('verdict.opened_trial', {date: nb(date(t, L.trial))})} <SrcLinks sources={L.src.trial} t={t} /></span>);
    if (L.opened && L.opened !== L.trial) steps.push(<span key="op">{t(steps.length ? 'verdict.opened_also' : 'verdict.opened', {date: nb(date(t, L.opened))})} <SrcLinks sources={L.src.opened} t={t} /></span>);
    if (L.inaugurated) steps.push(<span key="in">{t(steps.length ? 'verdict.inaugurated_also' : 'verdict.inaugurated', {date: nb(date(t, L.inaugurated))})} <SrcLinks sources={L.src.inaugurated} t={t} /></span>);
    parts.push(<span key="o">{steps.reduce<React.ReactNode[]>((a, x, i) => (i ? [...a, t('list.comma'), x] : [x]), [])}</span>);
    if (L.delay !== null && sched)
      parts.push(
        L.delay > 30 ? (
          <span key="d" className="late">
            {t('verdict.opened_late', {duration: duration(t, sched, L.first, 'short', true)})}
          </span>
        ) : (
          <span key="d">{t('verdict.opened_on_time')}</span>
        ),
      );
  } else if (L?.kind === 'reawarded') {
    const extra = [L.amount_cr !== null ? crore(t, L.amount_cr) : null, L.months ? t('verdict.months', {n: L.months}) : null].filter(Boolean).join(t('list.comma'));
    const text = t(L.contractor ? 'verdict.reawarded_to' : 'verdict.reawarded', {name: L.contractor ?? '', date: nb(date(t, L.date))});
    parts.push(
      <span key="r">
        {extra ? t('list.paren', {text, note: extra}) : text} <SrcLinks sources={L.src} t={t} />
      </span>,
    );
  } else if (L?.kind === 'l1') {
    parts.push(
      <span key="l">
        {L.date_kind === 'reported'
          ? t('list.note', {text: l1Text(t, L.contractor, L.amount_cr), note: t('verdict.reported', {date: nb(date(t, L.date))})})
          : dots(t, [l1Text(t, L.contractor, L.amount_cr), nb(date(t, L.date))])}{' '}
        <SrcLinks sources={L.src} t={t} />
      </span>,
    );
  } else if (L?.kind === 'retendered') {
    parts.push(
      <span key="rt">
        {t('verdict.retendered', {date: nb(date(t, L.date))})} <SrcLinks sources={L.src} t={t} />
      </span>,
    );
  } else if (L?.kind === 'work_done') {
    if (sched) parts.push(<span key="w">{t(sched < p.as_of ? 'verdict.was_due' : 'verdict.due', {date: nb(date(t, sched))})} <SrcLinks sources={dueSrc} t={t} /></span>);
    parts.push(<span key="w2">{t('verdict.no_counter')}</span>);
  } else if (p.late) {
    if (due) parts.push(due);
    parts.push(
      <span key="late" className="late">
        {t('verdict.late', {duration: duration(t, p.late.since, p.late.as_of)})} <Term k="LATE" />
      </span>,
    );
  } else if (p.status === 'uc_on_time' && sched) {
    parts.push(due, <span key="left">{t('verdict.left', {duration: duration(t, p.as_of, sched)})}</span>);
  } else if (p.status === 'open_pending') {
    parts.push(<span key="o">{t('verdict.open_pending')} <Term k="PCC" /> <SrcLinks sources={reg} t={t} /></span>);
    if (sched) parts.push(<span key="w">{t('verdict.was_due', {date: nb(date(t, sched))})}</span>);
  } else if (p.status === 'completed') {
    parts.push(<span key="c">{t('verdict.completed')} <SrcLinks sources={reg} t={t} /></span>);
    if (sched) parts.push(<span key="w">{t('verdict.was_due', {date: nb(date(t, sched))})}</span>);
  } else if (p.status === 'awarded') {
    parts.push(<span key="a">{p.dates.loa ? t('verdict.awarded_on', {date: nb(date(t, p.dates.loa.date))}) : t('verdict.awarded')} <SrcLinks sources={reg} t={t} /></span>);
  } else if (p.status === 'approved') {
    parts.push(<span key="a">{p.ready.kind === 'floor' && p.ready.date ? t('verdict.approved_floor', {date: nb(date(t, p.ready.date))}) : t('verdict.approved')} <SrcLinks sources={refSrc(p.sources[p.ready.source ?? ''] ?? null)} t={t} /></span>);
  } else if (p.status === 'terminated') {
    parts.push(<span key="x">{t('verdict.terminated')} <SrcLinks sources={reg} t={t} /></span>);
    if (sched) parts.push(<span key="w">{t('verdict.was_due', {date: nb(date(t, sched))})}</span>);
  } else {
    parts.push(<span key="u">{t('verdict.unknown')}</span>);
  }
  return (
    <p className="verdict">
      {parts.filter(Boolean).reduce<React.ReactNode[]>((a, x, i) => (i ? [...a, <span key={'s' + i} className="dot" aria-hidden="true">{t('list.dot')}</span>, x] : [x]), [])}
    </p>
  );
}

/** One line when a source is newer than NHAI's record (or the records disagree): both shown, briefly. */
function NhaiNote({p, t}: {p: ProjectView; t: T}) {
  const L = p.lead;
  const reg = refSrc(p.sources[p.status_source ?? '']);
  // NHAI's status in plain words; its own wording ("Under Construction (AD issued)") stays in the tooltip
  const nhaiStatus = L && 'nhai' in L ? L.nhai.status : p.status;
  // the status as it reads mid-sentence ("still shows it as being built"); a language without its own mid-sentence
  // form uses its status label (no case to change)
  const status = t.first(['note.status.' + nhaiStatus, 'status.' + nhaiStatus]);
  const tip = p.status_raw ? t('note.nhai_wording', {raw: p.status_raw}) : undefined;
  let text: string | null = null;
  if (L?.kind === 'opened' && L.flip) text = t('note.nhai_still', {status, pct: L.nhai.pct !== null ? num(L.nhai.pct, 0) : '—', date: date(t, L.nhai.as_of)});
  else if (L?.kind === 'reawarded' && (L.nhai.status === 'uc_late' || L.nhai.status === 'uc_on_time')) text = t('note.nhai_old_contract', {pct: L.nhai.pct !== null ? L.nhai.pct.toFixed(L.nhai.pct % 1 ? 1 : 0) : '—', due: L.nhai.due ? date(t, L.nhai.due) : '—', date: date(t, L.nhai.as_of)});
  else if (L?.kind === 'l1' && L.nhai.status !== 'terminated') text = t('note.nhai_still_plain', {status, date: date(t, L.nhai.as_of)});
  if (text)
    return (
      <p className="lead-note" title={tip}>
        {text} <SrcLinks sources={reg} t={t} />
      </p>
    );
  // a verified source that disagrees with NHAI's list, not already said above
  const r = (p.recon ?? []).find((x) => x.firm && x.severity === 'conflict');
  if (r && !L)
    return (
      <p className="lead-note">
        {t.msg(r.msg)} <SrcLinks sources={r.sources} t={t} />
      </p>
    );
  if (p.mode_conflict) return <p className="lead-note">{t('flags.mode_conflict', {nhai: p.mode_conflict.raw ?? '', cabinet: 'BOT (Toll)'})}</p>;
  return null;
}

/** Chip, verdict, cost, work done: the answer, before anything else. */
export function ProjectLead({p, t}: {p: ProjectView; t: T}) {
  const head = p.cost.headline;
  const L = p.lead;
  const pct = p.progress?.physical_pct ?? null;
  const costSrc = refSrc(head ? p.sources[head.source ?? ''] : null);
  const newCost = L?.kind === 'reawarded' || L?.kind === 'l1' ? L.amount_cr : null;
  return (
    <section className="lead" aria-label={t('project.lead_label')}>
      <div className="chips">
        <StatusChip s={p.status} t={t} big label={chipLabel(p, t)} />
        {p.state_agency ? (
          <span className="chip big" title={p.agency_long ?? undefined}>
            {t('project.state_agency', {agency: p.agency_label ?? p.agency})}
          </span>
        ) : null}
      </div>
      <Verdict p={p} t={t} />
      <dl className="lead-facts">
        <div>
          <dt>{newCost !== null ? t('lead.cost_old') : t('lead.cost')}</dt>
          <dd>
            {head ? (
              <>
                <b>{money(t, head.amount_inr, true)}</b> {head.key !== 'sanctioned' && p.agency === 'NHAI' ? <Term k="TCC">{t('lead.tcc_short')}</Term> : null} <SrcLinks sources={costSrc} t={t} />
              </>
            ) : (
              t('money.unknown')
            )}
          </dd>
        </div>
        {newCost !== null ? (
          <div>
            <dt>{L?.kind === 'l1' ? t('lead.cost_l1') : t('lead.cost_balance')}</dt>
            <dd>
              <b>{crore(t, newCost)}</b> <span className="muted">{t('lead.not_compared')}</span> <SrcLinks sources={L && 'src' in L && Array.isArray(L.src) ? L.src : []} t={t} />
            </dd>
          </div>
        ) : null}
        {pct !== null && showsProgress(p.status, L?.kind) ? (
          <div className="lead-prog">
            <dt>{L?.kind === 'reawarded' ? t('lead.work_old') : t('lead.work')}</dt>
            <dd>
              <ProgressBar pct={pct} s={p.status} label={t('a11y.progress', {pct: pct.toFixed(0)})} />
              <span>
                <b>{t('lead.pct', {pct: pct % 1 ? pct.toFixed(1) : pct.toFixed(0)})}</b>
                {p.progress?.financial_pct !== null && p.progress?.financial_pct !== undefined ? <span className="muted">{t('list.dot')}{t('lead.paid', {pct: p.progress.financial_pct.toFixed(0)})}</span> : null}
                {p.state_agency && p.progress?.as_of ? <span className="muted">{t('list.dot')}{date(t, p.progress.as_of)}</span> : null} <SrcLinks sources={refSrc(p.sources[p.progress?.source ?? ''] ?? null)} t={t} />
              </span>
            </dd>
          </div>
        ) : null}
      </dl>
      <NhaiNote p={p} t={t} />
    </section>
  );
}

/**
 * One timeline for every date on the page: NHAI's (builder chosen, work began, scheduled completion), the verified
 * events (openings, awards, terminations, re-tenders…) and today, each with its source marker.
 */
export function projectTimeline(p: ProjectView, t: T): {items: TimelineItem[]; late: {since: string; as_of: string} | null; gapKey?: string} {
  const items: TimelineItem[] = p.timeline.map((it) => ({...it, srcs: it.source ? refSrc(p.sources[it.source]) : undefined}));
  // milestones only: progress reports and cost figures have their own places on the page
  const firm = (p.events_log ?? []).filter((e) => e.firm && e.date && MILESTONES.has(e.type));
  const seen = new Set<string>();
  for (const e of [...firm].sort((a, b) => String(a.date).localeCompare(String(b.date)))) {
    const day = String(e.date).slice(0, 10);
    const k = e.type + '|' + day.slice(0, 7);
    if (seen.has(k)) continue;
    seen.add(k);
    // the record's own row already says this (builder chosen, work began, scheduled completion): keep one row. When
    // the other source gives a different date for work starting or for the due date, the row says so in a note.
    const twinKeys = e.type === 'appointed_date' ? ['appointed'] : e.type === 'award' ? ['loa'] : e.type === 'completion' && e.date_kind === 'planned' ? ['planned_finish', 'planned_finish_was'] : [];
    const twin = items.find((it) => twinKeys.includes(it.key));
    if (twin) {
      const apart = Math.abs(Date.parse(day) - Date.parse(twin.date.slice(0, 10))) / 864e5;
      if (apart <= 31) continue;
      if (e.type !== 'award') {
        twin.note ??= t('frame.history.alt_date', {date: date(t, day)});
        twin.srcs = [...(twin.srcs ?? []), ...e.sources.slice(0, 1)];
        continue;
      }
    }
    items.push({date: day, precision: onCompletedList(e) ? 'month' : e.precision === 'datetime' ? 'day' : e.precision, kind: e.date_kind === 'planned' ? 'planned' : e.date_kind === 'reported' ? 'reported' : 'actual', key: 'event', msg: {text: eventText(e, t)}, source: null, srcs: e.sources.slice(0, 3)});
  }
  items.sort((a, b) => a.date.localeCompare(b.date) || (a.kind === 'now' ? 1 : b.kind === 'now' ? -1 : 0));
  const L = p.lead;
  const sched = p.dates.scheduled_completion?.date ?? null;
  if (L?.kind === 'opened' && sched && L.delay !== null && L.delay > 30) return {items, late: {since: sched, as_of: L.first}, gapKey: 'timeline.opened_gap'};
  return {items, late: p.late ? {since: p.late.since, as_of: p.late.as_of} : null};
}
/** NHAI's monthly completed / PCOD list dates the list, not the sign-off (05-Dec-2026: 965 pages said "Signed off as
 *  done" on the list's date, years after the work): such an item says it is on the list, as of the list's month. */
const onCompletedList = (e: EventRow) => e.type === 'completion' && e.date_kind === 'reported' && (e.sources ?? []).some((s) => s.kind === 'nhai_completed');
function eventText(e: EventRow, t: T) {
  const key = onCompletedList(e) ? 'event_short.on_completed_list' : e.type === 'completion' && e.date_kind === 'planned' ? 'event_short.completion_planned' : 'event_short.' + e.type;
  const base = t.has(key) ? t(key) : t.msg(e.bare ?? e.title);
  const text = dots(t, [base, e.section]);
  return e.date_kind === 'reported' && !OPEN_TYPES.has(e.type) && !onCompletedList(e) ? t('list.note', {text, note: t('event_short.reported')}) : text;
}

/** What, where, who: a short list, each row once. */
export function ProjectFacts({p, t}: {p: ProjectView; t: T}) {
  const lanes = p.lanes ? (t.has('project.lanes.' + p.lanes) ? t('project.lanes.' + p.lanes) : t('project.lanes.other', {lanes: p.lanes})) : '';
  const km = p.length_km ? num(p.length_km, p.length_km % 1 ? 1 : 0) : '';
  const whatLine = p.story?.find((s) => s.key === 'what')?.lines[0];
  const what = (whatLine ? t.msg(whatLine.msg) : null) || [km ? t('facts.km', {km}) : null, lanes].filter(Boolean).join(t('list.comma'));
  const reg = refSrc(p.sources[p.status_source ?? '']);
  const chain = p.crumbs ?? [];
  const corridor = chain[chain.length - 1];
  const modeText = p.mode.key ? t('mode.' + p.mode.key, {raw: p.mode.raw ?? ''}) : null;
  const m = modeText ? /^(.*)\(([^)]+)\)\s*$/.exec(modeText) : null;
  return (
    <section className="sec facts-sec" aria-labelledby="s-facts">
      <h2 id="s-facts">{t('facts.title')}</h2>
      <dl className="facts">
        {what ? (
          <>
            <dt>{t('facts.what')}</dt>
            <dd>
              {what} <SrcLinks sources={reg} t={t} />
            </dd>
          </>
        ) : null}
        {corridor && p.pkg && !p.official ? (
          <>
            <dt>{t('facts.part_of')}</dt>
            <dd>
              {(() => {
                const name =
                  corridor.page !== false ? (
                    <Link prefetch={false} href={corridorHref(corridor.slug)}>
                      {corridor.name}
                    </Link>
                  ) : (
                    corridor.name
                  );
                return p.pkg.label && p.pkg.of ? rich(t, 'project.package_of', {name}, {pkg: pkgLabel(t, p.pkg.label), n: p.pkg.of}) : name;
              })()}
            </dd>
          </>
        ) : null}
        {p.states.length ? (
          <>
            <dt>{t('facts.where')}</dt>
            <dd className="place-links">
              {p.districts.length
                ? p.districts.map((d) => (
                    <Link prefetch={false} key={d} href={placeHref('district', d)} title={t('project.see_place', {place: d})}>
                      {d}
                    </Link>
                  ))
                : p.states.map((s) => <span key={s}>{t.place(s)}</span>)}
            </dd>
          </>
        ) : null}
        {p.constituencies.length ? (
          <>
            <dt>{t('facts.mp_seats')}</dt>
            <dd className="place-links">
              {p.constituencies.map((c) => (
                <Link prefetch={false} key={c} href={placeHref('pc', c)} title={t('project.see_place', {place: c})}>
                  {c}
                </Link>
              ))}
            </dd>
          </>
        ) : null}
        {modeText ? (
          <>
            <dt>{t('facts.paid')}</dt>
            <dd>
              {m ? (
                <>
                  {m[1].trim()} (<Term k={t('mode_glossary.' + p.mode.key)}>{m[2]}</Term>)
                </>
              ) : (
                modeText
              )}{' '}
              <SrcLinks sources={refSrc(p.sources[p.mode.source ?? ''] ?? null)} t={t} />
            </dd>
          </>
        ) : null}
        {p.unit?.params?.piu ? (
          <>
            <dt>{t('facts.office')}</dt>
            <dd>{p.unit.params.ro ? t('facts.office_unit', {piu: String(p.unit.params.piu), ro: String(p.unit.params.ro)}) : String(p.unit.params.piu)}</dd>
          </>
        ) : null}
      </dl>
      {p.approx?.note ? <p className="sub approx-note">{t.msg(p.approx.note)}</p> : null}
    </section>
  );
}

/** "3 possible matches are not verified yet: see the event log" (one line, only when some are held back). */
export function HeldBack({p, t}: {p: ProjectView; t: T}) {
  const n = (p.events_log ?? []).filter((e) => !e.firm).length;
  if (!n) return null;
  return (
    <p className="held">
      <a href="#s-events">{t('story.held_short', {n})}</a> <Term k="POSSIBLE">{t('glossary.what')}</Term>
    </p>
  );
}

export type {Lead};
