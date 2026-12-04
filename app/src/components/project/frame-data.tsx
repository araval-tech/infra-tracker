// The highway project page's data for the shared page frame (src/components/frame): the one-line answer, the key
// facts, the "Where it stands" steps, the dated history, the notes and the sources. Pure functions of ProjectView;
// nothing is invented: a missing fact is `null` (the frame shows "Not known") or the row is left out.
import type {ProjectView, Dated} from '@/lib/model';
import type {Src} from '@/lib/model-extra';
import type {StatusKey} from '@/lib/status';
import type {T} from '@/i18n';
import {money, date, duration, num, dots} from '@/i18n';
import type {AnswerPart, KeyFact} from '../frame/frame';
import type {Step} from '../frame/step-list';
import type {HistoryItem} from '../frame/history';
import {refSrc, projectTimeline} from './brief';
import {fmtParamsClient} from './params';
import {showsProgress, cancelledNoBar} from '../project-card';

const crore = (t: T, cr: number) => money(t, Math.round(cr * 1e7), cr >= 100);
const pctText = (n: number) => (n % 1 ? n.toFixed(1) : n.toFixed(0));
const day = (s: string) => s.slice(0, 10);
type Prec = 'day' | 'month' | 'year';
const prec = (s: string | undefined): Prec | undefined => (s === 'month' || s === 'year' || s === 'day' ? s : undefined);

/** "Being built · 5 yr 11 mo late · ₹1,245 crore" */
export function projectAnswer(p: ProjectView, t: T): {parts: AnswerPart[]; status: StatusKey} {
  const L = p.lead;
  const head = p.cost.headline;
  const cost: AnswerPart | null = head?.amount_inr ? {text: money(t, head.amount_inr, true)} : null;
  const sched = p.dates.scheduled_completion?.date ?? null;
  const pct = p.progress?.physical_pct ?? null;
  const parts: (AnswerPart | null)[] = [];
  if (L?.kind === 'opened') {
    parts.push({text: t(L.trial && L.trial === L.first ? 'verdict.opened_trial' : 'verdict.opened', {date: date(t, L.first, prec(L.first_precision))})});
    if (L.delay !== null && sched) parts.push(L.delay > 30 ? {text: t('verdict.late', {duration: duration(t, sched, L.first, 'short', true)}), tone: 'late'} : {text: t('verdict.opened_on_time')});
    parts.push(cost);
  } else if (L?.kind === 'completed') {
    parts.push({text: t('verdict.completed_on', {date: date(t, L.date, prec(L.precision))})});
    if (L.delay !== null && sched && L.delay > 30) parts.push({text: t('verdict.late', {duration: duration(t, sched, L.date, 'short', true)}), tone: 'late'});
    parts.push(cost);
  } else if (L?.kind === 'reported') {
    parts.push({text: t('frame.being_built')}, {text: t('frame.note.as_of', {date: date(t, L.date, 'month')})}, cost);
  } else if (L?.kind === 'reawarded') {
    parts.push({text: t(L.contractor ? 'frame.answer.reawarded_to' : 'frame.answer.reawarded', {name: L.contractor ?? ''}) + (L.amount_cr !== null ? ` (${crore(t, L.amount_cr)})` : '')});
  } else if (L?.kind === 'l1') {
    parts.push({text: t(L.contractor ? 'verdict.l1_named' : 'verdict.l1', {name: L.contractor ?? '', amount: L.amount_cr !== null ? crore(t, L.amount_cr) : ''}).replace(' ()', '')});
  } else if (L?.kind === 'retendered') {
    parts.push({text: t('verdict.retendered', {date: date(t, L.date)})}, cost);
  } else if (L?.kind === 'work_done') {
    parts.push({text: t('status.work_done')}, {text: t('frame.built', {pct: pctText(L.pct)})}, cost);
  } else if (p.status === 'uc_late' && p.late) {
    parts.push({text: t('frame.being_built')}, {text: t('verdict.late', {duration: duration(t, p.late.since, p.late.as_of)}), tone: 'late'}, cost);
  } else if (p.status === 'uc_on_time') {
    parts.push({text: t('frame.being_built')}, sched ? {text: t('frame.due', {date: date(t, sched)})} : null, cost);
  } else {
    parts.push({text: t('status.' + p.status)}, p.status === 'terminated' && pct !== null ? {text: t('frame.built', {pct: pctText(pct)})} : null, cost);
  }
  return {parts: parts.filter((x): x is AnswerPart => !!x), status: p.status};
}

/** Status, date, cost, work done: the same four on every project page (a row is dropped only when it cannot apply). */
export function projectKeyFacts(p: ProjectView, t: T): KeyFact[] {
  const L = p.lead;
  const head = p.cost.headline;
  const reg = refSrc(p.sources[p.status_source ?? '']);
  const sched = p.dates.scheduled_completion?.date ?? null;
  const pct = p.progress?.physical_pct ?? null;
  const facts: KeyFact[] = [];

  // status
  const from = p.status_from ?? null;
  const lead = (L?.kind === 'opened' && L.flip) || L?.kind === 'reawarded' || L?.kind === 'l1' || L?.kind === 'retendered';
  const leadSrc: Src[] = L?.kind === 'opened' ? L.src.first : L && 'src' in L && Array.isArray(L.src) ? L.src : [];
  // an opening a source reports is the date tile itself ("Opened 13-Apr-2026"): no separate "Status: Opened" tile. A
  // completion a source reports leads the box ("Completed 30-Sep-2024", the date tile first) and the agency's own
  // status stays beside it ("No update since 2018", "Cancelled"): both are shown
  const st = L?.kind === 'completed' ? L.nhai.status : p.status;
  const statusTile = (): KeyFact => ({
    key: 'status',
    label: t('frame.fact.status'),
    value:
      L?.kind === 'opened' && L.flip
        ? t('status_short.opened')
        : L?.kind === 'reawarded'
          ? t('status_short.reawarded')
          : L?.kind === 'l1' || L?.kind === 'retendered'
            ? t('card.retendered')
            : st === 'uc_late' || st === 'uc_on_time'
              ? t('frame.being_built')
              : p.record_updated
                ? t('frame.note.no_update', {year: p.record_updated.slice(0, 4)})
                : t('status_short.' + st),
    // a status read from another source than the record's own registry names that source and its date
    note: L?.kind === 'reawarded' ? [L.contractor ? t('frame.note.to', {name: L.contractor}) : null, date(t, L.date)].filter(Boolean).join(t('list.comma')) : from && !lead ? [t('frame.note.status_from', {source: from.label}), from.as_on ? t('frame.note.as_of', {date: date(t, from.as_on)}) : null].filter(Boolean).join(t('list.comma')) : p.record_updated ? t('frame.note.last_updated', {date: date(t, p.record_updated)}) : t('frame.note.as_of', {date: date(t, p.as_of)}),
    sources: lead ? leadSrc : from?.url ? [{label: from.label, url: from.url, date: from.as_on, quote: from.quote}] : reg,
  });
  if (L?.kind === 'reported') {
    // a newer official register's status leads ("Being built", as of Oct-2026, its source); the agency's own status
    // stays beside it ("No update since 2018", its record)
    facts.push({key: 'status', label: t('frame.fact.status'), value: t('frame.being_built'), note: t('frame.note.as_of', {date: date(t, L.date, 'month')}), sources: L.src});
    facts.push({...statusTile(), key: 'status_agency', label: t('frame.fact.agency_record', {agency: L.nhai.agency ?? 'NHAI'})});
  } else if (!(L?.kind === 'opened' && L.flip) && L?.kind !== 'completed') facts.push(statusTile());

  // the date that matters
  if (L?.kind === 'completed') {
    facts.push({
      key: 'date',
      label: t('frame.fact.completed'),
      value: date(t, L.date, prec(L.precision)),
      note: L.delay !== null && sched ? (L.delay > 30 ? t('frame.note.after_due', {duration: duration(t, sched, L.date, 'short', true)}) : t('frame.note.on_time')) : null,
      tone: L.delay !== null && L.delay > 30 ? 'late' : undefined,
      sources: L.src,
    });
    facts.push(statusTile());
  } else if (L?.kind === 'opened') {
    facts.push({
      key: 'date',
      label: t('frame.fact.opened'),
      value: date(t, L.first, prec(L.first_precision)),
      note: L.delay !== null && sched ? (L.delay > 30 ? t('frame.note.after_due', {duration: duration(t, sched, L.first, 'short', true)}) : t('frame.note.on_time')) : null,
      tone: L.delay !== null && L.delay > 30 ? 'late' : undefined,
      sources: L.src.first,
    });
  } else if (L?.kind === 'reported' && L.target) {
    // the agency publishes no completion date: the register's target month, its lateness worded against that target
    const tg = L.target;
    facts.push({
      key: 'date',
      label: t('frame.fact.target'),
      value: date(t, tg.date, 'month'),
      note: tg.late ? t('frame.note.late_vs_report', {duration: duration(t, tg.since, p.as_of)}) : t('frame.note.to_go', {duration: duration(t, p.as_of, tg.since)}),
      tone: tg.late ? 'late' : undefined,
      sources: L.src,
    });
  } else if (sched) {
    const onTime = p.status === 'uc_on_time' && sched > p.as_of;
    facts.push({
      key: 'date',
      label: t(sched < p.as_of ? 'frame.fact.was_due' : 'frame.fact.due'),
      value: date(t, sched),
      note: p.late ? t('frame.note.late_by', {duration: duration(t, p.late.since, p.late.as_of)}) : onTime ? t('frame.note.to_go', {duration: duration(t, p.as_of, sched)}) : L?.kind === 'reawarded' || L?.kind === 'l1' || L?.kind === 'retendered' ? t('frame.note.old_contract') : null,
      tone: p.late ? 'late' : undefined,
      sources: refSrc(p.sources[p.dates.scheduled_completion?.source ?? ''] ?? null),
    });
  } else {
    const floor = p.ready.kind === 'floor' && p.ready.date ? p.ready.date : null;
    facts.push({
      key: 'date',
      label: t('frame.fact.finish'),
      value: null,
      note: floor ? t('frame.answer.earliest', {date: date(t, floor)}) : t('frame.note.no_date'),
      sources: floor ? refSrc(p.sources[p.ready.source ?? ''] ?? null) : [],
    });
  }

  // cost
  const newCost = L?.kind === 'reawarded' || L?.kind === 'l1' ? L.amount_cr : null;
  facts.push({
    key: 'cost',
    label: t(newCost !== null ? 'frame.fact.cost_old' : 'frame.fact.cost'),
    value: head?.amount_inr ? money(t, head.amount_inr, true) : null,
    note: newCost !== null ? t(L?.kind === 'l1' ? 'frame.note.lowest_bid' : 'frame.note.remaining', {amount: crore(t, newCost)}) : head?.amount_inr && p.cost.per_km_inr ? t('frame.note.per_km', {amount: money(t, p.cost.per_km_inr, true)}) : null,
    sources: head ? refSrc(p.sources[head.source ?? ''] ?? null) : [],
  });

  // work done
  if (pct !== null && showsProgress(p.status, L?.kind)) {
    const fin = p.progress?.financial_pct;
    facts.push({
      key: 'work',
      label: t(L?.kind === 'reawarded' ? 'frame.fact.work_old' : cancelledNoBar(p.status, L?.kind) ? 'frame.fact.work_cancelled' : 'frame.fact.work'),
      value: pctText(pct) + '%',
      bar: cancelledNoBar(p.status, L?.kind) ? null : {pct, s: p.status},
      note: dots(t, [fin !== null && fin !== undefined ? t('frame.note.paid', {pct: fin.toFixed(0)}) : null, p.state_agency && p.progress?.as_of ? t('frame.note.as_of', {date: date(t, p.progress.as_of)}) : null]) || null,
      term: fin !== null && fin !== undefined ? 'PAID' : null,
      sources: refSrc(p.sources[p.progress?.source ?? ''] ?? null),
    });
  } else if (p.status === 'uc_late' || p.status === 'uc_on_time') {
    facts.push({key: 'work', label: t('frame.fact.work'), value: null});
  }
  return facts;
}

/**
 * STAND-IN for the "Where it stands" data another agent is producing (see src/components/frame/step-list.tsx).
 * Built only from what the record already says: NHAI's status and dates, and the verified lead event.
 */
export function projectSteps(p: ProjectView, t: T): Step[] {
  const L = p.lead;
  const s = p.status;
  const BUILT: StatusKey[] = ['uc_late', 'uc_on_time', 'work_done', 'open_pending', 'completed'];
  const CHOSEN: StatusKey[] = [...BUILT, 'awarded', 'terminated'];
  const src = (d: Dated | null) => (d ? refSrc(p.sources[d.source ?? ''] ?? null) : null);
  const reg = refSrc(p.sources[p.status_source ?? '']);
  const pct = p.progress?.physical_pct ?? null;
  const sched = p.dates.scheduled_completion?.date ?? null;
  const opened = L?.kind === 'opened';
  const rebid = L?.kind === 'reawarded' || L?.kind === 'l1' || L?.kind === 'retendered';

  type Raw = Omit<Step, 'state'> & {done: boolean};
  const raw: Raw[] = [
    {key: 'approved', label: t('frame.steps.approved'), done: s !== 'unknown' || !!p.dates.approved, date: p.dates.approved?.date, source: src(p.dates.approved)},
    {key: 'builder', label: t('frame.steps.builder'), done: CHOSEN.includes(s) || !!p.dates.loa, date: p.dates.loa?.date, source: src(p.dates.loa)},
    {key: 'work', label: t('frame.steps.work'), done: BUILT.includes(s) || (!!p.dates.appointed && p.dates.appointed.date <= p.as_of), date: p.dates.appointed?.date, source: src(p.dates.appointed)},
  ];
  if (L?.kind === 'reawarded') raw.push({key: 'reaward', label: t('frame.steps.reaward'), done: true, date: L.date, figure: [L.contractor, L.amount_cr !== null ? crore(t, L.amount_cr) : null].filter(Boolean).join(t('list.comma')) || null, source: L.src});
  else if (L?.kind === 'l1' || L?.kind === 'retendered') raw.push({key: 'rebid', label: t('frame.steps.rebid'), done: true, date: L.date, figure: L.kind === 'l1' && L.amount_cr !== null ? crore(t, L.amount_cr) : null, source: L.src});
  else if (s === 'terminated') raw.push({key: 'cancelled', label: t('status.terminated'), done: true, source: reg});
  raw.push(
    {key: 'open', label: t('frame.steps.open'), done: opened || s === 'open_pending' || s === 'completed', date: opened ? L.first : null, source: opened ? L.src.first : s === 'open_pending' || s === 'completed' ? reg : null},
    {key: 'done', label: t('frame.steps.done'), done: s === 'completed', source: s === 'completed' ? reg : null},
  );
  // a later step that is done means the earlier ones are too (their dates may still be unpublished)
  for (let i = raw.length - 1, seen = false; i >= 0; i--) {
    if (raw[i].done) seen = true;
    else if (seen && !(rebid && raw[i].key === 'work')) raw[i].done = true;
  }
  // what comes next is only known while the record is live
  const stuck = s === 'unknown' || (s === 'terminated' && !L);
  let next = false;
  return raw.map(({done, ...step}): Step => {
    if (done) return {...step, state: 'done'};
    if (stuck || (s === 'work_done' && step.key === 'open')) return {...step, state: 'unknown'};
    if (next) return {...step, state: 'todo'};
    next = true;
    const fig = step.key === 'open' && !rebid ? [pct !== null && showsProgress(s, L?.kind) ? t('frame.built', {pct: pctText(pct)}) : null, sched ? t('frame.due', {date: date(t, sched)}) : null].filter(Boolean).join(t('list.comma')) : '';
    return {...step, state: 'next', figure: fig || step.figure || null};
  });
}

/** Every dated thing on one line of time: NHAI's dates, verified events, tenders, verified cost figures, today. */
export function projectHistory(p: ProjectView, t: T): HistoryItem[] {
  const tl = projectTimeline(p, t);
  // "builder chosen" and "work began" are rows of the milestone tracker beside the map, with the same date and source:
  // the history keeps them only when the tracker does not show that date
  const msDays = new Set((p.milestones?.steps ?? []).filter((s) => s.date && s.basis !== 'implied').map((s) => s.date!.slice(0, 10)));
  const items: HistoryItem[] = tl.items.filter((it) => !((it.key === 'loa' || it.key === 'appointed') && msDays.has(day(it.date)))).map((it) => {
    const missed = !!tl.late && it.kind === 'planned' && (it.key === 'planned_finish' || it.key === 'planned_finish_was') && it.date === tl.late.since;
    return {
      date: day(it.date),
      precision: it.precision,
      kind: missed ? 'late' : it.kind === 'floor' ? 'planned' : it.kind,
      text: it.msg ? t.msg(it.msg) : t('timeline.' + it.key, fmtParamsClient(t, it.params)),
      // a missed date is marked red; how late it is, is already in the answer line and the date tile
      note: it.note ?? null,
      sources: it.srcs,
    };
  });
  const tagCost = t('frame.history.tag.cost');
  const tagTender = t('frame.history.tag.tender');
  if (p.rich && p.cost.trail.length > 1) {
    for (const c of p.cost.trail) {
      if (!c.as_of || !c.amount_inr || c.key === 'listed' || c.key === 'nhai_listed') continue;
      items.push({date: day(c.as_of), kind: 'actual', tag: tagCost, text: t('cost.kind.' + c.key, {agency: c.agency ?? p.agency}), figure: money(t, c.amount_inr, true), sources: refSrc(p.sources[c.source ?? ''] ?? null)});
    }
  } else {
    for (const c of p.costs_log?.rows ?? []) {
      if (!c.firm || c.registry || !c.as_of) continue;
      items.push({date: day(c.as_of), kind: 'actual', tag: tagCost, text: [t.has('costlog.kind.' + c.kind) ? t('costlog.kind.' + c.kind) : null, t.has('costlog.basis.' + c.basis) ? t('costlog.basis.' + c.basis) : null].filter(Boolean).join(t('list.comma')), figure: crore(t, c.amount_cr), sources: c.sources.filter((x) => x.firm).slice(0, 2)});
    }
  }
  // the seed project's own timeline already carries its tenders
  if (!p.rich) {
    for (const x of p.tenders ?? []) {
      const s: Src[] = x.url ? [{label: t('src.tender'), url: x.url, kind: 'tender'}] : [];
      // the full title is in the tender fold below; the history line only needs enough to tell tenders apart
      const title = x.title.length > 64 ? x.title.slice(0, 61).replace(/[\s,(-]+\S*$/, '').trimEnd() + '…' : x.title;
      if (x.published) items.push({date: day(x.published), kind: 'actual', tag: tagTender, text: t('frame.history.tender_published', {title}), sources: s});
      // a deadline still ahead is worth a row; a past one (and how often it moved) is in the tender fold below
      if (x.due && day(x.due) > p.as_of) items.push({date: day(x.due), kind: 'planned', tag: tagTender, text: x.ext && x.due0 ? t('frame.history.tender_due_moved', {n: x.ext, first: date(t, day(x.due0))}) : t('frame.history.tender_due'), sources: s});
    }
  }
  const rank = (k: HistoryItem['kind']) => (k === 'now' ? 1 : k === 'planned' ? 2 : 0);
  return items.sort((a, b) => a.date.localeCompare(b.date) || rank(a.kind) - rank(b.kind));
}

/** Caveats that used to sit above the facts: where NHAI's own record lags a verified source, and how the line was drawn. */
export function projectNotes(p: ProjectView, t: T): {text: string; sources: Src[]}[] {
  const out: {text: string; sources: Src[]}[] = [];
  const L = p.lead;
  const reg = refSrc(p.sources[p.status_source ?? '']);
  const nhaiStatus = L && 'nhai' in L ? L.nhai.status : p.status;
  const status = t.first(['note.status.' + nhaiStatus, 'status.' + nhaiStatus]);
  const wording = p.status_raw ? ' ' + t('note.nhai_wording', {raw: p.status_raw}) : '';
  if ((L?.kind === 'opened' || L?.kind === 'completed') && L.flip && L.nhai.status === 'unknown') {
    // an older record (no status published): say whose record it is and how old
    const agency = L.nhai.agency ?? 'NHAI';
    out.push({text: L.nhai.updated ? t('note.record_no_status', {agency, date: date(t, L.nhai.updated)}) : t('note.record_no_status_undated', {agency}), sources: reg});
  } else if (L?.kind === 'completed' && !L.flip) out.push({text: t('note.record_still', {agency: L.nhai.agency ?? 'NHAI', status, date: date(t, L.nhai.as_of)}), sources: reg});
  else if ((L?.kind === 'opened' || L?.kind === 'completed') && L.flip) out.push({text: t('note.nhai_still', {status, pct: L.nhai.pct !== null ? num(L.nhai.pct, 0) : '—', date: date(t, L.nhai.as_of)}) + wording, sources: reg});
  else if (L?.kind === 'reawarded' && (L.nhai.status === 'uc_late' || L.nhai.status === 'uc_on_time')) out.push({text: t('note.nhai_old_contract', {pct: L.nhai.pct !== null ? pctText(L.nhai.pct) : '—', due: L.nhai.due ? date(t, L.nhai.due) : '—', date: date(t, L.nhai.as_of)}) + wording, sources: reg});
  else if (L?.kind === 'l1' && L.nhai.status !== 'terminated') out.push({text: t('note.nhai_still_plain', {status, date: date(t, L.nhai.as_of)}) + wording, sources: reg});
  else {
    const r = (p.recon ?? []).find((x) => x.firm && x.severity === 'conflict');
    if (r && !L) out.push({text: t.msg(r.msg), sources: r.sources});
    else if (p.mode_conflict) out.push({text: t('flags.mode_conflict', {nhai: p.mode_conflict.raw ?? '', cabinet: 'BOT (Toll)'}), sources: []});
  }
  if (p.approx?.note) out.push({text: t.msg(p.approx.note), sources: []});
  // the NH number on the page is MoSPI's Flash Report's, the agency's record gives none (contract 2.30)
  if (p.nh_note) out.push({text: t.msg(p.nh_note.msg), sources: refSrc(p.sources[p.nh_note.source])});
  return out;
}

/** Every source the page's facts rest on, once each. */
export function projectSources(p: ProjectView, t: T): Src[] {
  const L = p.lead;
  const all: Src[] = [
    ...Object.values(p.sources).flatMap((r) => refSrc(r).map((s) => ({...s, label: r.lk ? t(r.lk, r.lp) : r.label}))),
    ...(L?.kind === 'opened' ? [...L.src.first, ...L.src.trial, ...L.src.opened, ...L.src.inaugurated] : L && 'src' in L && Array.isArray(L.src) ? L.src : []),
    ...(p.events_log ?? []).filter((e) => e.firm).flatMap((e) => e.sources),
  ];
  const seen = new Set<string>();
  return all.filter((s) => {
    const k = s.url ?? s.label;
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
}
