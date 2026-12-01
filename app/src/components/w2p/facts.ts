// The living-map project page's facts, arranged for motion (docs/redesign/, wave 2). Pure functions of the page's
// model and `t`: the server renders them in English and the in-page language choice renders them again in the
// browser from the same data. Nothing here is new evidence:
//   - deadline lanes: NHAI's scheduled date, completion targets from verified events (the evidence gate's `firm`), and
//     tender-portal corrigenda (tender records pass the gate); an unverified target never moves a lane;
//   - the cost ledger follows the live page's comparison rule: the backend's `comparable_to_previous` for the rich
//     record's trail, else the cost log's comparisons against NHAI's own figure; a rise is a rise only on the same basis;
//   - receipts are the same changes, one per anchor, with the source of the value before and after.
import type {T} from '@/i18n';
import {date, duration, money, num} from '@/i18n';
import type {ProjectView, SourceRef} from '@/lib/model';
import type {Src, TenderRow} from '@/lib/model-extra';
import type {Lane, LanePoint, LedgerRow, Receipt, W2Move} from './types';

const day = (s: string | null | undefined) => (s ? s.slice(0, 10) : '');
/** a month-precision date ("2027-07") placed on the 1st for the axis */
const full = (s: string) => (s.length === 7 ? s + '-01' : s.length === 4 ? s + '-01-01' : s.slice(0, 10));
export const daysBetween = (a: string, b: string) => Math.round((Date.parse(full(b) + 'T00:00:00Z') - Date.parse(full(a) + 'T00:00:00Z')) / 864e5);
const refSrc = (r: SourceRef | undefined | null): Src[] => (r ? [{label: r.label.split(':')[0].replace(/ \(.*\)$/, ''), url: r.url, kind: r.kind, date: r.as_of, title: r.deep_link ? null : r.label}] : []);
const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
const prec = (s: string | undefined | null): 'day' | 'month' | 'year' => (s === 'month' || s === 'year' ? s : 'day');

/** "+370 days" / "30 days earlier" */
export function netWords(t: T, days: number): string {
  return days >= 0 ? t('w2p.lane.later', {n: num(days), span: days}) : t('w2p.lane.earlier', {n: num(-days)});
}
const workWord = (t: T, x: TenderRow) => (x.kind && t.has('tenders.kind.' + x.kind) ? t('tenders.kind.' + x.kind).toLowerCase() : t('w2p.lane.work_other'));

/** Every lane on the page: the completion target first, then each tender whose bid deadline moved. */
export function deadlineLanes(p: ProjectView, moves: Record<string, W2Move[]>, t: T): Lane[] {
  const lanes: Lane[] = [];
  // ---- the completion target: NHAI's scheduled date, then each verified target in the order the sources gave them
  const sched = p.dates.scheduled_completion;
  const said = (p.events_log ?? [])
    .filter((e) => e.firm && e.type === 'completion' && e.date_kind === 'planned' && e.date && e.scope !== 'section')
    .map((e) => {
      const src = e.sources.filter((s) => (s as Src & {firm?: boolean}).firm !== false).slice(0, 2);
      return {date: full(e.date!), precision: prec(e.precision), on: day(src[0]?.date ?? null) || null, src};
    })
    .filter((x) => x.on)
    .sort((a, b) => a.on!.localeCompare(b.on!));
  const pts: LanePoint[] = [];
  if (sched?.date) pts.push({date: day(sched.date), on: null, src: refSrc(p.sources[sched.source ?? '']), id: null, label: t('w2p.lane.first_target')});
  for (const s of said) {
    const prev = pts[pts.length - 1];
    if (prev && Math.abs(daysBetween(prev.date, s.date)) < 15) continue;
    if (!prev) {
      pts.push({...s, id: null, label: t('w2p.lane.first_said')});
      continue;
    }
    pts.push({...s, id: `chg-target-${pts.length}`});
  }
  if (pts.length >= 2) {
    const net = daysBetween(pts[0].date, pts[pts.length - 1].date);
    const times = pts.length - 1;
    lanes.push({
      key: 'target',
      kind: 'target',
      title: t('w2p.lane.target'),
      points: pts,
      times,
      net,
      aggregate: false,
      summary: t('w2p.lane.summary_target', {n: times, first: date(t, pts[0].date, pts[0].precision), now: date(t, pts[pts.length - 1].date, pts[pts.length - 1].precision), net: netWords(t, net)}),
    });
  }
  // ---- each tender whose bid deadline was pushed back (CPPP corrigenda)
  for (const x of p.tenders ?? []) {
    if (!x.tid || !x.due0 || !x.due || !(x.ext && x.ext > 0)) continue;
    const ms = moves[x.id] ?? [];
    const src: Src[] = x.url ? [{label: t('w2p.src.tender'), url: x.url, kind: 'tender', title: x.tid}] : [];
    const first: LanePoint = {date: day(x.due0), on: day(x.published) || null, src, id: null, label: t('w2p.lane.first_bids')};
    const base = `chg-${slug(x.tid)}-`;
    let points: LanePoint[];
    let aggregate = false;
    if (ms.length) {
      points = [first, ...ms.map(([on, , nu], i) => ({date: day(nu), on: day(on) || null, src: src.map((s) => ({...s, label: t('w2p.src.corrigendum', {n: i + 1}), date: day(on) || null})), id: base + (i + 1)}))];
    } else {
      aggregate = true;
      points = [first, {date: day(x.due), on: null, src, id: base + 'all'}];
    }
    const net = daysBetween(points[0].date, points[points.length - 1].date);
    const times = ms.length || x.ext;
    const work = workWord(t, x);
    lanes.push({
      key: x.id,
      kind: 'bids',
      title: t('w2p.lane.bids', {work}),
      sub: t('w2p.lane.tender_id', {id: x.tid}),
      points,
      times,
      net,
      aggregate,
      summary: t('w2p.lane.summary_bids', {n: times, work, first: date(t, points[0].date), now: date(t, points[points.length - 1].date), net: netWords(t, net)}),
    });
  }
  return lanes;
}

/** The verified cost figures in order, each compared with the one before on the backend's own rule. */
export function ledgerRows(p: ProjectView, t: T): LedgerRow[] {
  const pct = (a: number, b: number) => (a ? Math.round(((b - a) / a) * 1000) / 10 : null);
  const words = (same: boolean, delta: number, pc: number | null, vsNhai: boolean) => {
    if (!same) return t(vsNhai ? 'w2p.ledger.differ_nhai' : 'w2p.ledger.differ');
    if (!delta) return t('w2p.ledger.same');
    const params = {amount: money(t, Math.abs(delta), true), pct: pc === null ? '' : `${pc > 0 ? '+' : '−'}${num(Math.abs(pc), 1)}%`};
    return t(delta > 0 ? (vsNhai ? 'w2p.ledger.rise_nhai' : 'w2p.ledger.rise') : vsNhai ? 'w2p.ledger.fall_nhai' : 'w2p.ledger.fall', params);
  };
  // the rich record's trail (the live page's CostTrail): each figure against the one before it
  if (p.rich && p.cost.trail.length > 1) {
    return p.cost.trail
      .filter((s) => s.amount_inr)
      .map((s, i, all) => {
        const prev = i ? all[i - 1] : null;
        const same = !!prev && s.comparable_to_previous === true;
        const delta = prev ? s.amount_inr! - prev.amount_inr! : 0;
        return {
          key: 'c' + i,
          label: t('cost.kind.' + s.key, {agency: s.agency ?? 'NHAI'}),
          when: s.as_of ? day(s.as_of) : null,
          amount: s.amount_inr!,
          basis:
            (s.parts?.length
              ? t('cost.basis_parts', {basis: t('cost.basis.' + (s.basis ?? 'unknown')), parts: s.parts.map((x) => t('cost.part_amount', {part: t('cost.part.' + x.key), amount: money(t, x.amount_inr)})).join(t('list.comma'))})
              : t('cost.basis.' + (s.basis ?? 'unknown'))) +
            (s.is_estimate ? t('list.dot') + t('cost.estimate') : '') +
            (s.also_nhai ? t('list.dot') + t('cost.also_nhai') : ''),
          src: refSrc(p.sources[s.source ?? '']),
          cmp: prev ? {same, delta, pct: pct(prev.amount_inr!, s.amount_inr!), words: words(same, delta, pct(prev.amount_inr!, s.amount_inr!), false)} : null,
          id: prev ? `chg-cost-${i}` : null,
        };
      });
  }
  // the cost log (CostLineage): NHAI's figure first, every other verified figure against it
  const log = p.costs_log;
  if (!log) return [];
  const rows = [...log.rows].filter((r) => r.firm).sort((a, b) => Number(b.registry) - Number(a.registry) || String(a.as_of ?? '').localeCompare(String(b.as_of ?? '')));
  if (rows.length < 2) return [];
  const reg = rows.find((r) => r.registry) ?? null;
  return rows.map((r, i) => {
    const vs = reg && r !== reg ? reg : i ? rows[i - 1] : null;
    const c = vs ? log.compare.find((x) => r.ids.includes(x.a) && vs.ids.includes(x.b)) : null;
    const same = vs ? (reg ? !!c?.comparable : vs.basis === r.basis && r.basis !== 'unknown' && !r.scope_note && !vs.scope_note) : false;
    const delta = vs ? Math.round((r.amount_cr - vs.amount_cr) * 1e7) : 0;
    const pc = vs ? (c?.pct ?? pct(vs.amount_cr, r.amount_cr)) : null;
    const lead = r.sources.find((s) => s.firm) ?? r.sources[0];
    return {
      key: r.id,
      label: r.registry ? (r.packages && r.packages[1] > 1 ? t('costlog.registry_sum', {k: r.packages[0], n: r.packages[1]}) : t('costlog.registry')) : lead?.label ?? t('project.source'),
      when: r.as_of ? day(r.as_of) : null,
      amount: Math.round(r.amount_cr * 1e7),
      basis: [!r.registry && t.has('costlog.kind.' + r.kind) ? t('costlog.kind.' + r.kind) : null, t.has('costlog.basis.' + r.basis) ? t('costlog.basis.' + r.basis) : r.basis].filter(Boolean).join(t('list.comma')),
      src: r.sources.filter((s) => s.firm || !r.firm).slice(0, 1),
      cmp: vs ? {same, delta, pct: pc, words: words(same, delta, pc, !!reg)} : null,
      id: vs ? `chg-cost-${slug(r.id).slice(0, 12)}` : null,
    };
  });
}

/** Every change on its own receipt, newest first. */
export function receipts(p: ProjectView, lanes: Lane[], ledger: LedgerRow[], t: T): Receipt[] {
  const out: Receipt[] = [];
  for (const L of lanes) {
    for (let i = 1; i < L.points.length; i++) {
      const a = L.points[i - 1], b = L.points[i];
      if (!b.id) continue;
      const span = daysBetween(a.date, b.date);
      out.push({
        id: b.id,
        // a move whose date is not on record (only the first and latest values are) is dated "by" the record's date
        date: L.aggregate ? day(p.as_of) : b.on ?? a.on ?? day(p.as_of),
        dated: !L.aggregate && !!(b.on ?? a.on),
        what: L.kind === 'target' ? t('w2p.rcpt.target_what') : L.title,
        sub: L.sub ?? null,
        before: {value: date(t, a.date, a.precision), src: a.src, note: a.label ?? null},
        after: {value: date(t, b.date, b.precision), src: b.src, note: L.aggregate ? t('w2p.rcpt.aggregate', {n: L.times}) : b.on ? t(L.kind === 'target' ? 'w2p.rcpt.said_on' : 'w2p.rcpt.published_on', {date: date(t, b.on)}) : null},
        delta: span ? netWords(t, span) : null,
        caveat: L.kind === 'target' ? t('w2p.rcpt.target_caveat') : t('w2p.rcpt.bids_caveat'),
      });
    }
  }
  for (let i = 1; i < ledger.length; i++) {
    const r = ledger[i];
    if (!r.id || !r.cmp) continue;
    const vs = p.rich ? ledger[i - 1] : ledger[0];
    out.push({
      id: r.id,
      date: r.when ?? day(p.as_of),
      dated: !!r.when,
      what: t('w2p.rcpt.cost_what'),
      before: {value: money(t, vs.amount, true), src: vs.src, note: vs.label},
      after: {value: money(t, r.amount, true), src: r.src, note: r.label},
      delta: r.cmp.words,
      caveat: r.cmp.same ? null : t('w2p.rcpt.cost_caveat'),
    });
  }
  // a verified opening against NHAI's own record; a re-award against the old contract
  const L = p.lead;
  const reg = refSrc(p.sources[p.status_source ?? '']);
  if (L?.kind === 'opened' && L.flip) {
    out.push({
      id: 'chg-opened',
      date: day(L.first),
      what: t('w2p.rcpt.opened_what'),
      before: {value: t('status.' + L.nhai.status), src: reg, note: t('frame.note.nhai_as_of', {date: date(t, L.nhai.as_of)})},
      after: {value: t(L.trial && L.trial === L.first ? 'verdict.opened_trial' : 'verdict.opened', {date: date(t, L.first, prec(L.first_precision))}), src: L.src.first},
      caveat: null,
    });
  } else if (L?.kind === 'reawarded') {
    out.push({
      id: 'chg-builder',
      date: day(L.date),
      what: t('w2p.rcpt.builder_what'),
      before: {value: p.builder?.was ?? t('w2p.rcpt.old_contract'), src: reg},
      after: {value: L.contractor ?? t('frame.not_known'), src: L.src, note: L.amount_cr !== null ? t('frame.note.remaining', {amount: money(t, Math.round(L.amount_cr * 1e7), true)}) : null},
      caveat: null,
    });
  }
  return out.sort((a, b) => b.date.localeCompare(a.date) || a.id.localeCompare(b.id));
}

/** The work-done share's words: "56.5% of the work is done, in NHAI's figures (30-Nov-2026)…" */
export function fillCaption(p: ProjectView, t: T): string | null {
  const pct = p.progress?.physical_pct;
  if (pct === null || pct === undefined) return null;
  return t('w2p.fill.caption', {pct: pct % 1 ? pct.toFixed(1) : pct.toFixed(0), date: date(t, p.progress?.as_of ?? p.as_of)});
}

/** How late, in words, for the lead's target tile: only a confirmed delay (still being built after the date). */
export function delayWords(p: ProjectView, t: T): string | null {
  if (!p.late || p.status !== 'uc_late') return null;
  return t('w2p.lead.delay', {span: duration(t, p.late.since, p.late.as_of)});
}
